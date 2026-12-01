#!/usr/bin/env python3
"""
bundle_maker - author a new Pocket Mortys asset bundle, without Unity.

Why this exists
---------------
Replacing art inside a shipped bundle is a different job from adding art the
game has never seen. Adding needs a bundle of its own, and four other files
have to be told about it, or the game loads nothing and says nothing - every
DebugLogError body in this build is empty, so a mistake here is silent.

How a bundle gets built here
----------------------------
By cloning a donor bundle rather than writing a UnityFS archive from nothing.
The donor supplies the serialized-file scaffolding, the type trees and the
object ids; this module overwrites the sprite/texture pairs inside it. ``ep310``
is the usual donor: 150 pairs, 0.3 MB, no audio.

The one thing that makes this possible is giving up on tight sprite meshes.
Vanilla sprites carry a hull baked from their own alpha - 6 to 90 vertices -
and reusing a donor's hull clips whatever new art falls outside the old
silhouette. Measured on one real mod, that was every single sprite, up to 24%
of the visible area. Regenerating a hull is Unity importer work. A full-rect
four-vertex quad clips nothing and is completely determined by the texture
size, so it can be written exactly. That is what :func:`quad_vertex_data`
produces.

Everything the layout depends on was read off the shipped sprites. See
``MODDING-GUIDE.md`` Part 5; the values are pinned in the tests.

A warning worth repeating
-------------------------
UnityPy writing a bundle and UnityPy reading it back proves only that it is
self-consistent. It does not prove Unity's loader accepts it. Two real faults -
a duplicate serialized-file name and wrong archive flags - were both invisible
to that round trip. Only the device settles it.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import struct
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PIL import Image

import bundle_io

__all__ = [
    "SPRITE_SUFFIXES",
    "PIXELS_TO_UNITS",
    "NewSprite",
    "BuildResult",
    "quad_vertex_data",
    "quad_index_buffer",
    "texture_pixels",
    "container_path",
    "asset_id_of",
    "sprite_set_report",
    "make_bundle",
    "AvatarSpec",
    "Companion",
    "plan_companions",
    "apply_companions",
    "manifest_entry",
    "manifest_entries",
    "bundle_version",
]

#: Pixels per unit. Every shipped sprite uses 100, and uvTransform is derived
#: from it, so this is not a knob.
PIXELS_TO_UNITS = 100.0

#: What AssetBundleDefs.GetSpriteAssetResource asks for, in the order the game
#: tries them. A character needs all fifteen; FrontFlipped falls back to Front
#: and BackFlipped to Back, so neither is required.
SPRITE_SUFFIXES: Tuple[str, ...] = (
    "Icon", "Front", "Back",
    "Down_1", "Down_2", "Down_3", "Down_4",
    "Up_1", "Up_2", "Up_3", "Up_4",
    "Side_1", "Side_2", "Side_3", "Side_4",
)

#: Longest first, so "Down_1" is stripped before "Down".
_SUFFIX_RE = re.compile(
    "(" + "|".join(sorted((re.escape(s) for s in SPRITE_SUFFIXES),
                          key=len, reverse=True)) + ")$",
    re.IGNORECASE,
)

#: Texture2D format 4 is RGBA32. Vanilla ships format 2 (ARGB4444) streamed out
#: of a .resS beside the serialized file. Writing RGBA32 inline means the .resS
#: never has to be rebuilt, and four bits per channel become eight.
TEXTURE_FORMAT_RGBA32 = 4


@dataclass
class NewSprite:
    """One picture to put in the bundle, under the name the game will ask for."""
    name: str
    image: Image.Image

    @classmethod
    def from_png(cls, name: str, data: bytes) -> "NewSprite":
        img = Image.open(io.BytesIO(data))
        img.load()
        return cls(name=name, image=img.convert("RGBA"))


@dataclass
class BuildResult:
    """What came out of a build, and what still has to be told about it."""
    bundle_id: str
    payload: bytes
    sprites: List[str] = field(default_factory=list)
    asset_ids: List[str] = field(default_factory=list)
    donor: str = ""
    cab: str = ""
    emptied: int = 0
    warnings: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# The geometry
# ---------------------------------------------------------------------------

def quad_vertex_data(width: int, height: int) -> bytes:
    """
    Vertex data for a full-rect quad, in the layout the shipped sprites use.

    Two streams, not one interleaved block. Channel 0 is position, three floats
    at offset 0 of stream 0, and the stream is padded to a 16-byte boundary
    before channel 4 - uv0, two floats - begins stream 1. That reconciles every
    m_DataSize observed in the game: 4 vertices give 48 + 32 = 80 bytes, 5 give
    64 + 40 = 104, 7 give 96 + 56 = 152, 10 give 128 + 80 = 208. An interleaved
    stride of 20 fits none of them.

    The stored UVs are all zeros, exactly as vanilla has them: Unity rebuilds
    them from uvTransform, so writing real ones would be ignored at best.

    Positions are in units about a centre pivot, hence w/200 rather than w/100.
    """
    half_w = width / (2 * PIXELS_TO_UNITS)
    half_h = height / (2 * PIXELS_TO_UNITS)
    corners = (
        (-half_w, -half_h),   # 0 bottom left
        (-half_w, +half_h),   # 1 top left
        (+half_w, +half_h),   # 2 top right
        (+half_w, -half_h),   # 3 bottom right
    )

    stream0 = b"".join(struct.pack("<fff", x, y, 0.0) for x, y in corners)
    pad = (-len(stream0)) % 16
    stream1 = b"\x00" * (8 * len(corners))
    return stream0 + b"\x00" * pad + stream1


def quad_index_buffer() -> bytes:
    """Two triangles over the quad, wound clockwise in Y-up like vanilla.

    The sprite shader is Cull Off, so the winding is not load-bearing - it is
    matched because there is no reason not to.
    """
    return struct.pack("<6H", 0, 1, 2, 2, 3, 0)


def texture_pixels(image: Image.Image) -> bytes:
    """
    RGBA32 bytes for a Texture2D, bottom-up.

    Unity texture space starts at the bottom row; PIL's starts at the top. Get
    this wrong and every sprite in the game is upside down, which at least is
    the one mistake here that is obvious on sight.
    """
    rgba = image.convert("RGBA")
    return rgba.transpose(Image.FLIP_TOP_BOTTOM).tobytes()


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

def asset_id_of(sprite_name: str) -> str:
    """``CharacterBillCipherDown_2`` -> ``CharacterBillCipher``."""
    return _SUFFIX_RE.sub("", sprite_name)


def container_path(bundle_id: str, sprite_name: str) -> str:
    """
    The m_Container key for a sprite, shaped the way the shipped bundles are.

    Both the Sprite and its Texture2D sit under the same .png path, which is
    how Unity records a sprite imported from an image, and how every vanilla
    bundle does it - 150 assets, 300 entries.
    """
    return (f"assets/resourceassetbundles/{bundle_id}/characters/"
            f"{asset_id_of(sprite_name).lower()}/{sprite_name.lower()}.png")


def sprite_set_report(names: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """
    Group sprite names by character and say what each one is missing.

    LoadSprites walks ``_1`` upward and stops at the first gap, so a missing
    Down_2 silently truncates the walk cycle rather than failing. Worth
    knowing before the bundle is built rather than after it is on a phone.
    """
    out: Dict[str, Dict[str, Any]] = {}
    for name in names:
        out.setdefault(asset_id_of(name), {"have": set()})["have"].add(
            name[len(asset_id_of(name)):])
    for asset_id, info in out.items():
        have = {s.lower() for s in info["have"]}
        missing = [s for s in SPRITE_SUFFIXES if s.lower() not in have]
        info["have"] = sorted(info["have"])
        info["missing"] = missing
        info["complete"] = not missing
    return out


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------

def _pairs(env) -> List[Tuple[Any, Any]]:
    """Every (Sprite, its Texture2D) in the donor, in a stable order.

    Pairing is through m_RD.texture rather than by name, because the pair is
    what has to stay together: writing a sprite's geometry against someone
    else's pixels is the kind of mistake that still loads.
    """
    sprites, textures = [], {}
    for obj in env.objects:
        kind = bundle_io.type_name(obj)
        if kind == "Sprite":
            sprites.append(obj)
        elif kind == "Texture2D":
            textures[obj.path_id] = obj

    pairs = []
    for spr in sprites:
        tree = spr.read_typetree()
        tex_id = (tree.get("m_RD") or {}).get("texture", {}).get("m_PathID", 0)
        tex = textures.get(tex_id)
        if tex is not None:
            pairs.append((spr, tex))
    pairs.sort(key=lambda p: p[0].path_id)
    return pairs


def _write_texture(tex, name: str, image: Image.Image) -> None:
    tree = tex.read_typetree()
    width, height = image.size
    tree["m_Name"] = name
    tree["m_Width"] = width
    tree["m_Height"] = height
    tree["m_TextureFormat"] = TEXTURE_FORMAT_RGBA32
    tree["m_MipCount"] = 1
    tree["m_CompleteImageSize"] = width * height * 4
    tree["m_ImageCount"] = 1
    tree["m_TextureDimension"] = 2
    # Pixels go inline, so nothing is left pointing into the donor's .resS -
    # which is then dropped from the archive entirely.
    tree["m_PlatformBlob"] = []
    tree["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
    tree["image data"] = texture_pixels(image)
    tex.save_typetree(tree)


def _write_sprite(spr, name: str, width: int, height: int) -> None:
    tree = spr.read_typetree()
    tree["m_Name"] = name
    tree["m_Rect"] = {"x": 0.0, "y": 0.0, "width": float(width), "height": float(height)}
    tree["m_Offset"] = {"x": 0.0, "y": 0.0}
    tree["m_Border"] = {"x": 0.0, "y": 0.0, "z": 0.0, "w": 0.0}
    tree["m_PixelsToUnits"] = PIXELS_TO_UNITS
    tree["m_Pivot"] = {"x": 0.5, "y": 0.5}
    tree["m_Extrude"] = 1
    tree["m_IsPolygon"] = False
    # Avatars do not build polygon colliders, and an inherited hull would be
    # the donor's silhouette, not this art's.
    tree["m_PhysicsShape"] = []

    rd = tree["m_RD"]
    rd["textureRect"] = {"x": 0.0, "y": 0.0,
                         "width": float(width), "height": float(height)}
    rd["textureRectOffset"] = {"x": 0.0, "y": 0.0}
    rd["atlasRectOffset"] = {"x": -1.0, "y": -1.0}
    rd["settingsRaw"] = 64
    rd["downscaleMultiplier"] = 1.0
    # Unity rebuilds the UVs from this, which is why the stored ones are zeros.
    rd["uvTransform"] = {"x": PIXELS_TO_UNITS, "y": width / 2.0,
                         "z": PIXELS_TO_UNITS, "w": height / 2.0}
    rd["m_IndexBuffer"] = quad_index_buffer()
    rd["m_VertexData"] = {
        "m_VertexCount": 4,
        "m_Channels": rd["m_VertexData"]["m_Channels"],
        "m_DataSize": quad_vertex_data(width, height),
    }
    rd["m_SubMeshes"] = [{
        "firstByte": 0, "indexCount": 6, "topology": 0,
        "baseVertex": 0, "firstVertex": 0, "vertexCount": 4,
        "localAABB": {"m_Center": {"x": 0.0, "y": 0.0, "z": 0.0},
                      "m_Extent": {"x": 0.0, "y": 0.0, "z": 0.0}},
    }]
    spr.save_typetree(tree)


_BLANK = Image.new("RGBA", (1, 1), (0, 0, 0, 0))


def make_bundle(bundle_id: str, sprites: Sequence[NewSprite], donor_path: str,
                index: Optional[bundle_io.FileIndex] = None) -> BuildResult:
    """
    Build a new bundle called ``bundle_id`` holding ``sprites``.

    The donor is cloned and its pairs overwritten. Pairs left over are emptied
    to 1x1 rather than removed: deleting objects means rewriting the preload
    table and every id that points into it, and nothing resolves to them
    anyway, since BundleAssetAssignment only ever names the new asset ids.
    """
    if not bundle_id or not re.fullmatch(r"[A-Za-z0-9_]+", bundle_id):
        raise ValueError("bundle id must be letters, digits or underscores "
                         f"- got {bundle_id!r}")
    if not sprites:
        raise ValueError("no sprites given, so there would be nothing in the bundle")

    seen = set()
    for s in sprites:
        key = s.name.lower()
        if key in seen:
            raise ValueError(f"{s.name} appears twice; LoadAsset matches names "
                             "case-insensitively, so the game could not tell "
                             "them apart")
        seen.add(key)

    env = bundle_io.open_bundle(donor_path, index)
    pairs = _pairs(env)
    if len(sprites) > len(pairs):
        raise ValueError(
            f"{donor_path} has {len(pairs)} sprite/texture pairs and you asked "
            f"for {len(sprites)}. Clone a bigger donor.")

    for pair, new in zip(pairs, sprites):
        spr, tex = pair
        width, height = new.image.size
        _write_texture(tex, new.name, new.image)
        _write_sprite(spr, new.name, width, height)

    # Everything the new art did not claim, flattened. Their names are left
    # alone; nothing looks them up.
    for spr, tex in pairs[len(sprites):]:
        tree = tex.read_typetree()
        _write_texture(tex, tree.get("m_Name") or "unused", _BLANK)
        _write_sprite(spr, (spr.read_typetree().get("m_Name") or "unused"), 1, 1)

    cab = _retag(env, bundle_id, sprites, len(pairs))
    payload = _save(env)

    report = sprite_set_report(s.name for s in sprites)
    warnings = [
        f"{asset_id} is missing {', '.join(info['missing'])}"
        for asset_id, info in sorted(report.items()) if info["missing"]
    ]
    return BuildResult(
        bundle_id=bundle_id, payload=payload,
        sprites=[s.name for s in sprites],
        asset_ids=sorted(report), donor=donor_path, cab=cab,
        emptied=len(pairs) - len(sprites), warnings=warnings,
    )


def _retag(env, bundle_id: str, sprites: Sequence[NewSprite], total: int) -> str:
    """Rename the bundle, rewrite its container, and give it its own CAB.

    The CAB rename is not cosmetic. Unity identifies serialized files by name,
    and a clone keeps the donor's, so the moment both are in one tag the loader
    refuses the second with "another AssetBundle with the same files is already
    loaded". All 158 internal names across the 155 shipped bundles are unique.
    """
    bundle_obj = None
    for obj in env.objects:
        if bundle_io.type_name(obj) == "AssetBundle":
            bundle_obj = obj
            break
    if bundle_obj is None:
        raise ValueError("the donor has no AssetBundle object to rename")

    tree = bundle_obj.read_typetree()
    tree["m_Name"] = bundle_id
    tree["m_AssetBundleName"] = bundle_id

    # Two container entries per asset, the Sprite and the Texture2D under one
    # .png path. Entries are tuples, so the list is rebuilt rather than poked.
    container = list(tree.get("m_Container") or [])
    rebuilt = []
    for position, (path, info) in enumerate(container):
        slot = position // 2
        if slot < len(sprites):
            path = container_path(bundle_id, sprites[slot].name)
        else:
            path = f"assets/resourceassetbundles/{bundle_id}/unused/{slot}.png"
        rebuilt.append((path, info))
    tree["m_Container"] = rebuilt
    bundle_obj.save_typetree(tree)

    # 32 hex digits like the real ones, derived from the bundle id so the same
    # id always gets the same CAB and two different ids never collide.
    cab = "CAB-" + hashlib.md5(bundle_id.encode("utf-8")).hexdigest()
    bundle_file = next(iter(env.files.values()))
    renamed = {}
    for name, item in bundle_file.files.items():
        if name.endswith(".resS"):
            continue        # every m_StreamData is cleared, so nothing reads it
        if hasattr(item, "name"):
            item.name = cab
        renamed[cab] = item
    bundle_file.files = renamed
    return cab


# ---------------------------------------------------------------------------
# Telling the rest of the game the bundle exists
# ---------------------------------------------------------------------------
#
# A new bundle on its own does nothing. Five things have to agree before a new
# avatar shows up, and every one of them fails silently:
#
#   1. the sprites, named <assetid><suffix>              - the bundle above
#   2. appdata/BundleAssetAssignment  assetid -> bundle  - or LoadSprite
#                                                          returns null
#   3. spdata/PlayerAvatarInfo        the def entry      - or nothing lists it
#   4. text/<language>  PlayerAvatar  keyed by def id    - or it has no name
#   5. manifest.json                  the bundle listed  - or it never loads
#
# Points 2 to 4 are edits to shipped bundles and are planned here. Point 5 is
# a file inside the APK, so it comes out as something to merge by hand.

#: Where the finished bundle is meant to end up. The two are not variations
#: on a theme - they are different install routes with different consequences.
#:
#:   EXTERNAL  the bundle joins the ones the game used to download, living in
#:             Unity's cache. Nothing is recompiled; the files are copied onto
#:             the device. This is the route that is known to work.
#:   INTERNAL  the bundle is packed into the APK at
#:             assets/AssetBundles/Android/, which is where the local-manifest
#:             path reads from. It needs the APK rebuilt and re-signed, and
#:             the loader has to actually reach stage 1 to look there - which
#:             on a save that already holds a server manifest, it does not.
EXTERNAL = "external"
INTERNAL = "internal"
TARGETS = (EXTERNAL, INTERNAL)


@dataclass
class AvatarSpec:
    """One new avatar, in the terms the game's own tables use."""
    def_id: str                      # "AvatarBillCipher" - what text is keyed by
    asset_id: str                    # "CharacterBillCipher" - what sprites are named
    name: str                        # what the player sees
    category: str = "Rick"           # only "" and "Rick" exist in vanilla
    cost: str = "0"
    currency: str = "coin"           # "coin" is schmeckles; "coupon" is unverified
    in_gacha: bool = True
    display_order: Optional[int] = None   # None = after the last vanilla one
    kind: str = "avatar"


@dataclass
class MortySpec:
    """
    One new Morty. More moving parts than an avatar, because a Morty is a
    creature with stats and a place in the dex rather than a costume.

    Defaults are a middle-of-the-road division 1 Morty. ``stattotal`` is
    computed, since nothing in the shipped data disagrees with the sum.
    """
    def_id: str                      # "MortyZed"
    asset_id: str = ""               # defaults to def_id, as 560 of 564 do
    name: str = ""
    description: str = ""
    characteristic: str = ""
    number: Optional[int] = None     # None = after the last vanilla one
    gender: str = "MALE"             # only MALE and FEMALE exist
    elementtype: str = "Rock"        # Rock, Paper, Scissors, or "" for none
    division: str = "1"
    badgereq: str = "0"              # 0 always available; -1 never spawns
    evolution: str = ""
    evolutiontier: str = "1"
    height: str = ""
    weight: str = ""
    defeatedxp: str = "100"
    hpbase: int = 80
    attackbase: int = 80
    defencebase: int = 80
    speedbase: int = 80
    in_gacha: bool = True
    attacks: str = ""                # "AttackX:1, AttackY:5, …" level-ordered
    kind: str = "morty"

    def __post_init__(self):
        if not self.asset_id:
            self.asset_id = self.def_id
        if not self.name:
            self.name = self.def_id.replace("Morty", "", 1) or self.def_id


@dataclass
class Companion:
    """An edit that has to land in a shipped bundle for the new one to work."""
    bundle: str          # "appdata"
    asset: str           # "BundleAssetAssignment"
    payload: bytes
    summary: str


def bundle_version(payload: bytes) -> int:
    """
    A version number derived from the bundle's own content.

    Unity's cache is keyed on (name, version), so shipping changed bytes under
    an unchanged version means the device keeps serving the copy it already
    has - and the change appears to do nothing at all. Deriving the version
    from the content means it moves whenever the bundle does.

    Masked to 30 bits because the manifest is parsed by SimpleJSON, whose
    AsInt is a signed 32-bit read: a CRC with the top bit set comes back
    negative.
    """
    import zlib
    return zlib.crc32(payload) & 0x3FFFFFFF


def _read_json_asset(env, name: str) -> Any:
    for obj in env.objects:
        if bundle_io.type_name(obj) != "TextAsset":
            continue
        data = obj.read()
        if data.m_Name != name:
            continue
        raw = data.m_Script
        if isinstance(raw, str):
            raw = raw.encode("utf-8", "surrogateescape")
        return json.loads(bytes(raw).decode("utf-8-sig"))
    raise KeyError(f"{name} is not in this bundle")


def _dump(value: Any) -> bytes:
    """Compact UTF-8, the way the shipped files are written."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def requirements(bundle_id: str, specs: Sequence[Any],
                 target: str = EXTERNAL) -> List[Dict[str, str]]:
    """
    Everything that has to change for this bundle to be used, and why.

    This is the part people get wrong, and it cannot be discovered by trying:
    a sprite in a bundle nothing points at simply never loads, and the game
    says nothing, because every DebugLogError body in this build is empty.
    So the list is produced up front, before a byte is written, and says for
    each item whether the tool does it for you.

    Nothing here is guesswork - each line is something the loader is known to
    read, traced in MODDING-GUIDE.md Part 3.
    """
    avatars = [s for s in specs if getattr(s, "kind", "") == "avatar"]
    mortys = [s for s in specs if getattr(s, "kind", "") == "morty"]
    rows: List[Dict[str, str]] = [{
        "what": f"The bundle {bundle_id} itself",
        "where": "a new file",
        "why": "Holds the sprites, named so the loader can build each name "
               "from the asset id plus a suffix.",
        "auto": "yes",
    }]

    if avatars or mortys:
        rows.append({
            "what": "BundleAssetAssignment",
            "where": "inside the appdata bundle",
            "why": "GetBundleIdForAssetId reads this to find out which bundle "
                   "an asset id lives in. An id missing from it resolves to "
                   "nothing and LoadSprite returns null, silently.",
            "auto": "yes",
        })
    if avatars:
        rows.append({
            "what": "PlayerAvatarInfo",
            "where": "inside the spdata bundle",
            "why": "The list the avatar shop is built from. Without an entry "
                   "the avatar exists but is never offered.",
            "auto": "yes",
        })
    if mortys:
        rows.append({
            "what": "MortyInfo",
            "where": "inside the spdata bundle",
            "why": "Stats, division, badge requirement and attack list. "
                   "Without an entry the Morty cannot be caught or battled.",
            "auto": "yes",
        })
    if avatars or mortys:
        section = "PlayerAvatar" if avatars else "Morty"
        rows.append({
            "what": f"the {section} section of every language",
            "where": "inside the text bundle, 11 languages",
            "why": "Names are keyed by the def id, not the asset id. Missing "
                   "here means a blank label in the UI.",
            "auto": "yes",
        })

    if target == INTERNAL:
        rows += [{
            "what": f"{bundle_id}.assetbundle",
            "where": "assets/AssetBundles/Android/ inside the APK",
            "why": "The local stage reads bundles from StreamingAssets. The "
                   "APK has to be rebuilt and re-signed.",
            "auto": "laid out for you, but you rebuild the APK",
        }, {
            "what": "manifest.json",
            "where": "assets/AssetBundles/Android/ inside the APK",
            "why": "The local manifest has to list the bundle, and declare a "
                   "manifest version of at least 1011 or the save's stored "
                   "version wins and the local stage is skipped.",
            "auto": "a merge-in fragment is written for you",
        }, {
            "what": "AssetBundleController.Load, in libil2cpp.so",
            "where": "a binary patch",
            "why": "On any save that already holds a server manifest the "
                   "local stage never runs at all, so an in-APK bundle is "
                   "never looked for. This route is not verified.",
            "auto": "no - see PATCH-PLAN.md",
        }]
    else:
        rows += [{
            "what": "the edited bundles, in Unity's cache",
            "where": "UnityCache/Shared/<id>/<version>/__data on the device",
            "why": "A downloaded bundle is only ever read out of the cache, "
                   "never as a loose file, and the cache stores it "
                   "uncompressed.",
            "auto": "yes",
        }, {
            "what": "manifest.json",
            "where": "assets/AssetBundles/Android/ inside the APK",
            "why": "Only needed if you want the new bundle requested by name "
                   "rather than just sitting in the cache beside the others.",
            "auto": "a merge-in fragment is written for you",
        }]
    return rows


def plan_companions(bundle_id: str, specs: Sequence[Any],
                    index: Optional[bundle_io.FileIndex] = None,
                    languages: Optional[Sequence[str]] = None,
                    ) -> Tuple[List[Companion], List[str]]:
    """
    Work out every edit the shipped bundles need, without writing anything.

    Returns the edits and any warnings. Nothing is applied here on purpose:
    these are changes to the game's own data files, and they are worth looking
    at before they land.
    """
    warnings: List[str] = []
    out: List[Companion] = []
    avatars = [s for s in specs if getattr(s, "kind", "") == "avatar"]
    mortys = [s for s in specs if getattr(s, "kind", "") == "morty"]
    if not specs:
        return out, warnings

    # ── appdata: which bundle each asset id lives in ──────────────
    appdata = bundle_io.open_bundle(_find(index, "appdata"), index)
    assign = _read_json_asset(appdata, "BundleAssetAssignment")
    for spec in specs:
        if spec.asset_id in assign:
            warnings.append(
                f"{spec.asset_id} is already assigned to "
                f"{assign[spec.asset_id].get('version')}; it will now point at {bundle_id}")
        assign[spec.asset_id] = {"id": spec.asset_id, "version": bundle_id}
    out.append(Companion("appdata", "BundleAssetAssignment", _dump(assign),
                         f"{len(specs)} asset id(s) pointed at {bundle_id}"))

    # ── spdata: the defs themselves ───────────────────────────────
    spdata = bundle_io.open_bundle(_find(index, "spdata"), index)

    if avatars:
        table = _read_json_asset(spdata, "PlayerAvatarInfo")
        nxt = max((int(v.get("displayorder", 0)) for v in table.values()), default=0) + 1
        for spec in avatars:
            if spec.def_id in table:
                warnings.append(f"{spec.def_id} already exists in PlayerAvatarInfo "
                                "and will be overwritten")
            order = spec.display_order if spec.display_order is not None else nxt
            nxt = max(nxt, order) + 1
            table[spec.def_id] = {
                "id": spec.def_id, "assetid": spec.asset_id,
                "category": spec.category, "councilmemberreq": "-1",
                "currency": spec.currency, "cost": str(spec.cost),
                "includeingacha": "TRUE" if spec.in_gacha else "FALSE",
                "displayorder": str(order),
            }
            if spec.currency != "coin":
                warnings.append(
                    f"{spec.def_id} uses currency {spec.currency!r}. Nothing shipped "
                    "uses anything but 'coin', so this is a guess - try one first.")
        out.append(Companion("spdata", "PlayerAvatarInfo", _dump(table),
                             f"{len(avatars)} avatar def(s) added"))

    if mortys:
        table = _read_json_asset(spdata, "MortyInfo")
        nxt = max((int(v["number"]) for v in table.values()
                   if str(v.get("number", "")).lstrip("-").isdigit()), default=0) + 1
        for spec in mortys:
            if spec.def_id in table:
                warnings.append(f"{spec.def_id} already exists in MortyInfo "
                                "and will be overwritten")
            number = spec.number if spec.number is not None else nxt
            nxt = max(nxt, number) + 1
            total = spec.hpbase + spec.attackbase + spec.defencebase + spec.speedbase
            table[spec.def_id] = {
                "id": spec.def_id, "assetid": spec.asset_id,
                "number": str(number), "gender": spec.gender,
                "evolution": spec.evolution, "evolutiontier": spec.evolutiontier,
                "height": spec.height, "weight": spec.weight,
                "badgereq": str(spec.badgereq), "division": str(spec.division),
                "includeingacha": "TRUE" if spec.in_gacha else "FALSE",
                "elementtype": spec.elementtype,
                "defeatedxp": str(spec.defeatedxp),
                "hpbase": str(spec.hpbase), "attackbase": str(spec.attackbase),
                "defencebase": str(spec.defencebase), "speedbase": str(spec.speedbase),
                "stattotal": str(total),
                "attacks": spec.attacks,
            }
            if not spec.attacks:
                warnings.append(
                    f"{spec.def_id} has no attacks. Nothing shipped is like that, "
                    "so it will walk into a battle with nothing to do.")
            if spec.elementtype not in ("Rock", "Paper", "Scissors", ""):
                warnings.append(
                    f"{spec.def_id} has elementtype {spec.elementtype!r}; the game "
                    "only knows Rock, Paper and Scissors.")
        out.append(Companion("spdata", "MortyInfo", _dump(table),
                             f"{len(mortys)} Morty def(s) added"))

    # ── text: the names, keyed by def id in every language ────────
    text = bundle_io.open_bundle(_find(index, "text"), index)
    langs = list(languages) if languages else [
        bundle_io.asset_name(o) for o in text.objects
        if bundle_io.type_name(o) == "TextAsset"]
    for lang in sorted(langs):
        table = _read_json_asset(text, lang)
        if avatars:
            section = table.setdefault("PlayerAvatar", {})
            for spec in avatars:
                section[spec.def_id] = {"name": spec.name}
        if mortys:
            section = table.setdefault("Morty", {})
            for spec in mortys:
                section[spec.def_id] = {
                    "name": spec.name,
                    "description": spec.description,
                    "characteristic": spec.characteristic,
                }
        out.append(Companion("text", lang, _dump(table),
                             f"{len(specs)} name(s) added to {lang}"))
    if langs:
        warnings.append(
            f"The same English text was written into all {len(langs)} languages. "
            "Translate them if you care; the game will not mind either way.")
    return out, warnings


def apply_companions(companions: Sequence[Companion],
                     index: Optional[bundle_io.FileIndex] = None,
                     pack: str = "none") -> List[Tuple[str, bytes]]:
    """
    Rebuild each shipped bundle with its planned edits applied.

    Returns ``(file name, bytes)`` pairs, the same shape
    :func:`bundle_io.build_changed` uses, so the result can go straight to
    :func:`bundle_io.install_tree`.

    ``pack="none"`` by default because these are downloaded bundles, and the
    game reads those only out of its cache, where everything is stored
    uncompressed.
    """
    by_bundle: Dict[str, List[Companion]] = {}
    for c in companions:
        by_bundle.setdefault(c.bundle, []).append(c)

    built: List[Tuple[str, bytes]] = []
    for bundle, edits in by_bundle.items():
        env = bundle_io.open_bundle(_find(index, bundle), index)
        wanted = {c.asset: c for c in edits}
        for obj in env.objects:
            if bundle_io.type_name(obj) != "TextAsset":
                continue
            name = bundle_io.asset_name(obj)
            edit = wanted.pop(name, None)
            if edit is not None:
                bundle_io.import_asset(obj, edit.payload, f"{name}.json")
        if wanted:
            raise KeyError(f"{bundle} has no " + ", ".join(sorted(wanted)))
        built.extend(bundle_io.build_changed(env, pack))
    return built


def _find(index: Optional[bundle_io.FileIndex], name: str) -> str:
    path = index.resolve_in_dir(f"{name}.assetbundle") if index else None
    if not path:
        raise FileNotFoundError(
            f"{name}.assetbundle is not in the bundle folder, and the new "
            f"bundle cannot be wired up without it")
    return path


def manifest_entries(items: Sequence[Tuple[str, bytes]],
                     target: str = EXTERNAL) -> Dict[str, Any]:
    """
    Manifest lines for everything this build produced, not only the new bundle.

    This matters most on the internal route. appdata, spdata and text are
    edited too, and the manifest version is what the cache is keyed on, so
    leaving their versions alone means the device keeps serving the copies it
    already has and the edits appear to do nothing - the same trap that cost
    two rounds of "tested, no change". Every rebuilt bundle therefore gets a
    version derived from its new content.
    """
    entry = {}
    for name, payload in items:
        bundle_id = os.path.splitext(os.path.basename(name))[0]
        entry[bundle_id] = {
            "id": bundle_id,
            "crc": "0",                 # never checked - crc is passed as 0
            "version": str(bundle_version(payload)),
        }
    return {
        "entry": entry,
        "tags": ["preload", "everything"],
        "note": ("Merge these into assets/AssetBundles/Android/manifest.json "
                 "inside the APK and add each id to the preload and everything "
                 "tags. The manifest's own \"version\" must be 1011 or higher."
                 if target == INTERNAL else
                 "Only needed if you want these requested by name. On the "
                 "cache route the files are already in place."),
    }


def manifest_entry(bundle_id: str, payload: bytes) -> Dict[str, Any]:
    """
    The manifest.json line for a new bundle, and the tags it belongs in.

    The manifest lives in the APK at assets/AssetBundles/Android/manifest.json,
    not in any bundle, so this is something to merge in by hand. The bundle has
    to appear in ``preload`` as well as ``everything``: ``post_tutorial`` starts
    on its own the moment ``preload`` succeeds, and a bundle missing from the
    tag that is actually loaded fails the whole load.
    """
    return {
        "entry": {bundle_id: {"id": bundle_id,
                              "crc": "0",          # never checked - crc is passed as 0
                              "version": str(bundle_version(payload))}},
        "tags": ["preload", "everything"],
    }


def _save(env) -> bytes:
    """Serialise the bundle, keeping the donor's archive flags.

    ``packer="original"`` keeps LZ4HC and BlockInfoNeedPaddingAtStart, which is
    what the shipped bundles carry (0x243). ``"lz4"`` writes 0xc2 and roughly
    doubles the size. Not known to be a correctness problem - but the archive
    flags were one of the two faults a UnityPy round trip could not see, so
    matching vanilla costs nothing and rules it out.
    """
    bundle_file = next(iter(env.files.values()))
    bundle_file.mark_changed()
    return bundle_file.save(packer="original")
