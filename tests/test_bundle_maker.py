"""
Tests for bundle_maker - authoring a new bundle rather than editing one.

The numbers pinned here were read off the game's own sprites, and most of them
are the kind that go wrong silently: a vertex layout that parses but renders
nothing, a texture written top-down, a CAB name that collides with the donor's
and takes the whole tag down with it. None of that shows up as an error.

The geometry and naming tests need nothing but Pillow. The build test needs the
donor bundle, and skips without it.

    python -m pytest -q
"""

from __future__ import annotations

import io
import json
import struct
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bundle_io      # noqa: E402
import bundle_maker   # noqa: E402

BUNDLES = Path(__file__).resolve().parents[1] / "AssetBundles"
DONOR = "ep310.assetbundle"


def art(width: int, height: int, tint=(40, 170, 220, 255)) -> Image.Image:
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    for x in range(width):
        for y in range(height):
            if (x + y) % 3:
                image.putpixel((x, y), tint)
    # An asymmetric corner, so a vertical flip cannot pass unnoticed.
    for x in range(min(6, width)):
        for y in range(min(3, height)):
            image.putpixel((x, y), (255, 0, 0, 255))
    return image


# -- Geometry ----------------------------------------------------------------

@pytest.mark.parametrize("verts,expected", [(4, 80), (5, 104), (7, 152), (10, 208)])
def test_the_two_stream_layout_explains_every_observed_data_size(verts, expected):
    # Positions padded to 16 bytes, then UVs. An interleaved stride of 20 fits
    # none of these; this is why the layout is two streams.
    positions = verts * 12
    padded = positions + (-positions % 16)
    assert padded + verts * 8 == expected


def test_quad_vertex_data_is_eighty_bytes():
    assert len(bundle_maker.quad_vertex_data(126, 162)) == 80


@pytest.mark.parametrize("width,height", [(90, 90), (126, 162), (1, 1)])
def test_quad_corners_sit_on_a_centre_pivot(width, height):
    data = bundle_maker.quad_vertex_data(width, height)
    flat = [v for i in range(4)
            for v in struct.unpack_from("<fff", data, i * 12)[:2]]
    half_w, half_h = width / 200, height / 200
    assert flat == pytest.approx([-half_w, -half_h, -half_w, half_h,
                                  half_w, half_h, half_w, -half_h])


def test_stored_uvs_are_zero_like_vanilla():
    # Unity rebuilds them from uvTransform; vanilla stores zeros.
    assert bundle_maker.quad_vertex_data(126, 162)[48:] == b"\x00" * 32


def test_index_buffer_is_two_triangles():
    assert struct.unpack("<6H", bundle_maker.quad_index_buffer()) == (0, 1, 2, 2, 3, 0)


def test_texture_pixels_are_bottom_up():
    image = Image.new("RGBA", (1, 2))
    image.putpixel((0, 0), (1, 2, 3, 4))      # top row
    image.putpixel((0, 1), (9, 8, 7, 6))      # bottom row
    assert bundle_maker.texture_pixels(image) == bytes([9, 8, 7, 6, 1, 2, 3, 4])


# -- Names -------------------------------------------------------------------

@pytest.mark.parametrize("name,asset_id", [
    ("CharacterZedIcon", "CharacterZed"),
    ("CharacterZedDown_1", "CharacterZed"),
    ("CharacterZedSide_4", "CharacterZed"),
    ("CharacterZedFront", "CharacterZed"),
    ("CharacterSummerGlorzobackicon", "CharacterSummerGlorzoback"),  # vanilla ep407
    ("CharacterZed", "CharacterZed"),
])
def test_asset_id_strips_the_suffix(name, asset_id):
    assert bundle_maker.asset_id_of(name) == asset_id


def test_container_path_matches_the_shape_vanilla_uses():
    assert bundle_maker.container_path("MyPack", "CharacterZedDown_1") == (
        "assets/resourceassetbundles/MyPack/characters/characterzed/characterzeddown_1.png")


def test_sprite_set_report_names_what_is_missing():
    report = bundle_maker.sprite_set_report(
        ["CharacterZedIcon", "CharacterZedFront", "CharacterZedBack"])
    assert not report["CharacterZed"]["complete"]
    assert "Down_1" in report["CharacterZed"]["missing"]


def test_sprite_set_report_is_happy_with_a_full_set():
    names = [f"CharacterZed{s}" for s in bundle_maker.SPRITE_SUFFIXES]
    assert bundle_maker.sprite_set_report(names)["CharacterZed"]["complete"]


def test_bundle_version_stays_a_positive_int_for_simplejson():
    # SimpleJSON's AsInt is a signed 32-bit read, so the top bits are masked.
    for payload in (b"", b"x", b"\xff" * 1000, bytes(range(256)) * 97):
        assert 0 <= bundle_maker.bundle_version(payload) <= 0x3FFFFFFF


def test_bundle_version_moves_when_the_bundle_does():
    # Trap 1: an unchanged version means the device keeps its cached copy.
    assert bundle_maker.bundle_version(b"one") != bundle_maker.bundle_version(b"two")


# -- Refusals ----------------------------------------------------------------

def test_make_bundle_refuses_a_name_the_filesystem_would_mangle():
    with pytest.raises(ValueError, match="letters, digits"):
        bundle_maker.make_bundle("my pack/../x", [object()], "donor")


def test_make_bundle_refuses_two_sprites_that_differ_only_in_case():
    # LoadAsset matches case-insensitively, so the game could not tell them apart.
    sprites = [bundle_maker.NewSprite("CharacterZedIcon", art(4, 4)),
               bundle_maker.NewSprite("characterzedicon", art(4, 4))]
    with pytest.raises(ValueError, match="case-insensitively"):
        bundle_maker.make_bundle("MyPack", sprites, "donor")


def test_make_bundle_refuses_an_empty_set():
    with pytest.raises(ValueError, match="nothing in the bundle"):
        bundle_maker.make_bundle("MyPack", [], "donor")


# -- A real build ------------------------------------------------------------

@pytest.fixture(scope="module")
def index():
    if not (BUNDLES / DONOR).is_file():
        pytest.skip(f"donor not checked out: {DONOR}")
    return bundle_io.FileIndex(str(BUNDLES))


@pytest.fixture(scope="module")
def built(index):
    sizes = {"Icon": (90, 90)}
    sprites = [
        bundle_maker.NewSprite(f"CharacterZed{s}", art(*sizes.get(s, (126, 162))))
        for s in bundle_maker.SPRITE_SUFFIXES
    ]
    return bundle_maker.make_bundle(
        "ZedTestPack", sprites, index.resolve_in_dir(DONOR), index), sprites


def test_a_built_bundle_carries_its_own_name(built):
    import UnityPy
    result, _ = built
    env = UnityPy.load(io.BytesIO(result.payload))
    names = [o.read_typetree() for o in env.objects if o.type.name == "AssetBundle"]
    assert names[0]["m_Name"] == "ZedTestPack"
    assert names[0]["m_AssetBundleName"] == "ZedTestPack"


def test_a_built_bundle_does_not_reuse_the_donors_cab(built, index):
    # Trap 3: two bundles with the same serialized-file name cannot both load.
    import UnityPy
    result, _ = built
    donor = UnityPy.load(index.resolve_in_dir(DONOR))
    donor_cab = next(iter(next(iter(donor.files.values())).files))
    mine = UnityPy.load(io.BytesIO(result.payload))
    my_cab = next(iter(next(iter(mine.files.values())).files))
    assert my_cab != donor_cab
    assert my_cab == result.cab


def test_a_built_bundle_has_no_resS_left_to_point_at(built):
    # Every m_StreamData is cleared, so the donor's stream file is dropped.
    import UnityPy
    result, _ = built
    env = UnityPy.load(io.BytesIO(result.payload))
    inner = next(iter(env.files.values())).files
    assert not [n for n in inner if n.endswith(".resS")]


def test_every_sprite_survives_the_round_trip_pixel_for_pixel(built):
    import UnityPy
    result, sprites = built
    env = UnityPy.load(io.BytesIO(result.payload))
    textures = {o.read_typetree()["m_Name"]: o
                for o in env.objects if o.type.name == "Texture2D"}
    for source in sprites:
        got = textures[source.name].read().image.convert("RGBA")
        assert got.size == source.image.size, source.name
        assert got.tobytes() == source.image.tobytes(), source.name


def test_geometry_follows_the_texture_size(built):
    import UnityPy
    result, sprites = built
    env = UnityPy.load(io.BytesIO(result.payload))
    trees = {o.read_typetree()["m_Name"]: o.read_typetree()
             for o in env.objects if o.type.name == "Sprite"}
    for source in sprites:
        width, height = source.image.size
        rd = trees[source.name]["m_RD"]
        assert (rd["uvTransform"]["x"], rd["uvTransform"]["y"],
                rd["uvTransform"]["z"], rd["uvTransform"]["w"]) == (
                    100.0, width / 2, 100.0, height / 2), source.name
        assert rd["m_VertexData"]["m_VertexCount"] == 4
        assert rd["m_SubMeshes"][0]["indexCount"] == 6
        assert rd["textureRect"]["width"] == width
        assert rd["textureRectOffset"] == {"x": 0.0, "y": 0.0}


def test_the_container_names_both_the_sprite_and_its_texture(built):
    import UnityPy
    result, sprites = built
    env = UnityPy.load(io.BytesIO(result.payload))
    tree = [o.read_typetree() for o in env.objects if o.type.name == "AssetBundle"][0]
    paths = [p for p, _ in tree["m_Container"]]
    for source in sprites:
        want = bundle_maker.container_path("ZedTestPack", source.name)
        assert paths.count(want) == 2, source.name


def test_asking_for_more_sprites_than_the_donor_holds_says_so(index):
    sprites = [bundle_maker.NewSprite(f"CharacterZed_{i}", art(2, 2))
               for i in range(400)]
    with pytest.raises(ValueError, match="bigger donor"):
        bundle_maker.make_bundle("TooBig", sprites,
                                 index.resolve_in_dir(DONOR), index)


# -- Content kinds and install routes ----------------------------------------

def test_a_morty_defaults_its_asset_id_and_name_from_its_id():
    spec = bundle_maker.MortySpec(def_id="MortyZed")
    assert spec.asset_id == "MortyZed"   # 560 of 564 shipped Mortys do this
    assert spec.name == "Zed"


def test_requirements_name_the_tables_each_kind_needs():
    avatar = bundle_maker.AvatarSpec("AvatarZed", "CharacterZed", "Zed")
    morty = bundle_maker.MortySpec(def_id="MortyZed")
    what = lambda rows: [r["what"] for r in rows]

    only_avatar = what(bundle_maker.requirements("P", [avatar]))
    assert "PlayerAvatarInfo" in only_avatar
    assert "MortyInfo" not in only_avatar

    only_morty = what(bundle_maker.requirements("P", [morty]))
    assert "MortyInfo" in only_morty
    assert "PlayerAvatarInfo" not in only_morty

    both = what(bundle_maker.requirements("P", [avatar, morty]))
    assert "BundleAssetAssignment" in both
    assert {"PlayerAvatarInfo", "MortyInfo"} <= set(both)


def test_the_internal_route_admits_it_needs_a_binary_patch():
    # The local stage is skipped on any save holding a server manifest, so an
    # in-APK bundle is never looked for. Saying otherwise would be a lie.
    rows = bundle_maker.requirements(
        "P", [bundle_maker.AvatarSpec("A", "CharacterA", "A")], bundle_maker.INTERNAL)
    patch = [r for r in rows if "libil2cpp" in r["what"]]
    assert patch and patch[0]["auto"].startswith("no")
    assert not [r for r in bundle_maker.requirements(
        "P", [bundle_maker.AvatarSpec("A", "CharacterA", "A")], bundle_maker.EXTERNAL)
        if "libil2cpp" in r["what"]]


def test_internal_puts_bundles_in_streamingassets_not_the_cache(tmp_path):
    out = bundle_io.install_tree([("anime101.assetbundle", b"UnityFS")],
                                 str(tmp_path / "g"), target="internal")
    assert out["placed"][0]["where"] == "streamingassets"
    assert (tmp_path / "g" / "apk" / "assets" / "AssetBundles" / "Android"
            / "anime101.assetbundle").read_bytes() == b"UnityFS"
    assert not (tmp_path / "g" / "UnityCache").exists()


def test_every_rebuilt_bundle_gets_its_own_manifest_version():
    # Trap 1 again: leaving appdata's version alone means the device keeps
    # the copy it already has and the edit appears to do nothing.
    entries = bundle_maker.manifest_entries(
        [("MyPack.assetbundle", b"a"), ("appdata.assetbundle", b"b"),
         ("spdata.assetbundle", b"c")], bundle_maker.INTERNAL)["entry"]
    assert set(entries) == {"MyPack", "appdata", "spdata"}
    versions = [e["version"] for e in entries.values()]
    assert len(set(versions)) == 3
    assert all(0 <= int(v) <= 0x3FFFFFFF for v in versions)


# -- Publishing audio --------------------------------------------------------

def test_wav_becomes_a_much_smaller_ogg():
    import math, struct, wave, io as _io, sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import convert_audio
    if not convert_audio.available():
        pytest.skip("soundfile has no Ogg support here")

    buf = _io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
        w.writeframes(b"".join(
            struct.pack("<h", int(12000 * math.sin(i / 14.0)))
            for i in range(22050)))
    wav = buf.getvalue()

    ogg = convert_audio.to_ogg(wav)
    assert ogg[:4] == b"OggS"
    # A second of a tone is the easiest thing in the world to compress; if
    # this is not several times smaller, the encoder is not doing its job.
    assert len(ogg) < len(wav) / 3


def test_converting_a_site_rewrites_what_the_viewer_asks_for(tmp_path):
    # The viewer builds every URL from previews.json. Leave the extension
    # saying wav and the page asks for a file that is no longer there.
    import math, struct, wave, sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import convert_audio
    if not convert_audio.available():
        pytest.skip("soundfile has no Ogg support here")

    assets = tmp_path / "assets" / "7"
    assets.mkdir(parents=True)
    with wave.open(str(assets / "42.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 9.0)))
                               for i in range(8000)))
    (tmp_path / "previews.json").write_text(json.dumps(
        {"bundles": {"7": {"42": {"e": "wav", "t": "AudioClip"},
                           "43": {"e": "png", "t": "Texture2D"}}}}), encoding="utf-8")

    assert convert_audio.convert_site(tmp_path, 0.6, False) == 0
    assert (assets / "42.ogg").is_file()
    assert not (assets / "42.wav").exists()
    after = json.loads((tmp_path / "previews.json").read_text(encoding="utf-8"))
    assert after["bundles"]["7"]["42"]["e"] == "ogg"
    assert after["bundles"]["7"]["43"]["e"] == "png"   # untouched
