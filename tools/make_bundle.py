#!/usr/bin/env python3
"""
Build a new Pocket Mortys bundle from a folder of PNGs, and wire it up.

A new bundle on its own does nothing. Four other files have to agree before
the game will show a new avatar, and every one of them fails silently, so this
does all of it in one go and tells you what it changed.

    python tools/make_bundle.py MyPack art/ --avatar AvatarZed:CharacterZed:"Zed"

``art/`` holds one PNG per sprite, named exactly as the game asks for them -
``CharacterZed`` plus one of Icon, Front, Back, Down_1..4, Up_1..4, Side_1..4.
Export from AssetStudio's ``Texture2D/`` folder, never ``Sprite/``: the Sprite
export is cropped to the original art's alpha, so anything your art does
outside the old silhouette is already gone before you start.

What comes out, in ``out/``:

    <id>.assetbundle              the new bundle
    game-files/                   everything laid out where the game reads it
    game-files/INSTALL.txt        how to put it on a device
    manifest-additions.json       the line to merge into the APK's manifest

Nothing is written to the game, and nothing in the bundle folder is modified.

    --dry-run       say what would be built, build nothing
    --donor ep310   clone a different bundle (needs >= one pair per sprite)
    --cache PATH    the device's UnityCache/Shared, so version folders are real
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import bundle_io          # noqa: E402
import bundle_maker       # noqa: E402


def load_art(folder: Path) -> list:
    """Every PNG in the folder, as sprites named after their filenames."""
    pngs = sorted(p for p in folder.iterdir()
                  if p.suffix.lower() in (".png", ".webp"))
    if not pngs:
        raise SystemExit(f"error: no PNGs in {folder}")
    return [bundle_maker.NewSprite.from_png(p.stem, p.read_bytes()) for p in pngs]


def parse_avatar(text: str) -> bundle_maker.AvatarSpec:
    """``AvatarZed:CharacterZed:Zed`` or ``AvatarZed:CharacterZed:Zed:500``."""
    parts = text.split(":")
    if len(parts) < 3:
        raise SystemExit(
            f"error: --avatar wants def_id:asset_id:name[:cost], got {text!r}")
    def_id, asset_id, name = parts[0], parts[1], parts[2]
    cost = parts[3] if len(parts) > 3 else "0"
    if not asset_id.startswith("Character"):
        raise SystemExit(f"error: asset id {asset_id!r} must start with "
                         "'Character' - the loader builds sprite names from it")
    return bundle_maker.AvatarSpec(def_id=def_id, asset_id=asset_id,
                                   name=name, cost=cost)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Build a new Pocket Mortys bundle and wire it up.")
    ap.add_argument("bundle_id", help="name for the new bundle, e.g. MyPack")
    ap.add_argument("art", help="folder of PNGs, one per sprite")
    ap.add_argument("--avatar", action="append", default=[],
                    metavar="DEF:ASSET:NAME[:COST]",
                    help="an avatar to add; repeat for several")
    ap.add_argument("-b", "--bundles", default="AssetBundles",
                    help="the folder holding the game's bundles")
    ap.add_argument("--donor", default="ep310",
                    help="bundle to clone for scaffolding (default ep310)")
    ap.add_argument("-o", "--out", default="", help="where to write (default exports/<id>)")
    ap.add_argument("--target", default="external",
                    choices=["external", "internal"],
                    help="external: into Unity's cache, the route that works. "
                         "internal: into the APK's StreamingAssets, which also "
                         "needs the APK rebuilt and the loader patched.")
    ap.add_argument("--cache", default="",
                    help="the device's UnityCache/Shared, pulled with adb")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    art_dir = Path(args.art).expanduser().resolve()
    if not art_dir.is_dir():
        raise SystemExit(f"error: {art_dir} is not a folder")
    bundles = Path(args.bundles).expanduser().resolve()
    if not bundles.is_dir():
        raise SystemExit(f"error: {bundles} is not a folder")

    sprites = load_art(art_dir)
    report = bundle_maker.sprite_set_report(s.name for s in sprites)
    print(f"{len(sprites)} sprites across {len(report)} character(s):")
    for asset_id, info in sorted(report.items()):
        state = "complete" if info["complete"] else \
                f"missing {', '.join(info['missing'])}"
        print(f"  {asset_id:<28} {len(info['have']):>2} sprites, {state}")

    avatars = [parse_avatar(a) for a in args.avatar]
    for spec in avatars:
        if spec.asset_id not in report:
            print(f"\nerror: --avatar names {spec.asset_id}, but no sprite in "
                  f"{art_dir.name} is called {spec.asset_id}<suffix>.", file=sys.stderr)
            return 2

    if args.dry_run:
        print("\n--dry-run, nothing built.")
        return 0

    index = bundle_io.FileIndex(str(bundles))
    donor = index.resolve_in_dir(f"{args.donor}.assetbundle")
    if not donor:
        raise SystemExit(f"error: donor {args.donor}.assetbundle is not in {bundles}")

    out = Path(args.out).expanduser().resolve() if args.out \
        else bundles.parent / "exports" / args.bundle_id
    out.mkdir(parents=True, exist_ok=True)

    print(f"\nbuilding {args.bundle_id} from {args.donor} ...")
    built = bundle_maker.make_bundle(args.bundle_id, sprites, donor, index)
    (out / f"{args.bundle_id}.assetbundle").write_bytes(built.payload)
    print(f"  {len(built.payload):,} bytes, cab {built.cab}, "
          f"{built.emptied} donor pairs emptied")
    for w in built.warnings:
        print(f"  warning: {w}")

    items = [(f"{args.bundle_id}.assetbundle", built.payload)]

    if avatars:
        print(f"\nwiring up {len(avatars)} avatar(s) ...")
        plans, warnings = bundle_maker.plan_companions(
            args.bundle_id, avatars, index)
        for c in plans:
            print(f"  {c.bundle:<8} {c.asset:<16} {c.summary}")
        for w in warnings:
            print(f"  warning: {w}")
        print("  rebuilding the bundles those live in ...")
        items.extend(bundle_maker.apply_companions(plans, index))
    else:
        print("\nno --avatar given, so nothing was told about the new bundle. "
              "It will sit there unused.")

    # The new bundle has never been cached, so no folder exists to match -
    # but we are the ones declaring its version in the manifest, so the folder
    # name follows from that and the two cannot drift apart.
    version = bundle_maker.bundle_version(built.payload)
    tree = bundle_io.install_tree(items, str(out / "game-files"),
                                  args.cache or None,
                                  versions={args.bundle_id: version},
                                  target=args.target)
    print(f"\nlaid out {len(tree['placed'])} file(s) for the game:")
    for p in tree["placed"]:
        ver = (f"  v{p['version']}" if p["version"] is not None
               else ("  version from manifest.json" if p["where"] == "streamingassets"
                     else "  version unknown"))
        print(f"  {p['bundle_id']:<24} {p['path']}{ver}")

    manifest = bundle_maker.manifest_entries(items, args.target)
    (out / "manifest-additions.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\nmanifest line written to {out / 'manifest-additions.json'}")
    for bid, row in manifest["entry"].items():
        print(f"  {bid:<24} version {row['version']}")
    print(f"  tags {', '.join(manifest['tags'])}")
    print(f"\nEverything is in {out}")
    print("Read game-files/INSTALL.txt before copying anything across.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
