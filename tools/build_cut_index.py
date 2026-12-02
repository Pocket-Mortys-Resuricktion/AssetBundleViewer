#!/usr/bin/env python3
"""
Turn a pm_apk_scan cut-content scrape into something the viewer can show.

The scrape already exists: pm_apk_scan.py walked 102 builds, and pm_merge.py
sorted everything from 1.0 to 2.40.2 that is not also in 2.41.0 into

    scan_out/_cut_and_modified/
        index.jsonl    one line per file - where it came from, why it is here,
                       and every other build that shipped the same bytes
        cut/           nothing with this id or name exists in 2.41.0
        modified/      it exists in 2.41.0, but this copy differs

This reads that and writes ``cut_content.json`` plus the files worth looking
at, laid out the way the viewer already serves things.

What it leaves out, and why
---------------------------
Not everything in ``cut/`` is cut Pocket Mortys content. 145 MB of it is raw
Mesh ``.resource`` streams, which are not viewable and not interesting on
their own, and a good share of ``loose_assets`` is advertising-SDK scaffolding
that shipped with every mobile game of the period - Appboy, MRAID, a WebView
bridge. Those are still indexed, and ``--all`` copies them too, but by default
they are flagged ``noise`` so the viewer can keep them out of the way. Calling
an ad SDK cut content would be wrong.

Usage:
    python tools/build_cut_index.py <scan_out/_cut_and_modified>
    python tools/build_cut_index.py ... --all        # copy everything
    python tools/build_cut_index.py ... --dry-run
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import bundle_io  # noqa: E402

#: Types worth a thumbnail and a place in the grid.
IMAGE_TYPES = {"Sprite", "Texture2D", "icons"}

#: Copied so you can open them; everything else is indexed but left behind
#: unless --all, because the bytes are either enormous or unreadable.
COPY_TYPES = IMAGE_TYPES | {"TextAsset", "AudioClip", "Font", "Shader"}

#: Not Pocket Mortys content. These shipped inside the APK but came from
#: somebody else's SDK, or are Unity's own built-in resources.
NOISE = re.compile(
    r"appboy|braze|mraid|webviewjavascriptbridge|facebook|unityads|vungle"
    r"|ironsource|applovin|adcolony|chartboost|tapjoy|moat|omsdk"
    r"|unity[ _]default[ _]resources|unitysplash|gradle|proguard",
    re.IGNORECASE,
)

#: Build folders are named "<version>_<code>", sometimes with a packaging
#: suffix after that - "2.39.0_478_apkm", "2.41.0external". Take the leading
#: version number and nothing else; splitting on the last underscore leaves
#: "2.39.0_478" behind and quietly produces a second copy of every version.
_VERSION = re.compile(r"^(\d+(?:\.\d+)*)")

#: hashed_assets names carry an 8-hex disambiguator the scanner added.
_HASH8 = re.compile(r"-[0-9a-f]{8}$")

THUMB_MAX = 192


def version_key(text: str):
    """Sort 2.10.0 after 2.9.0, which a plain string sort does not."""
    return tuple(int(p) if p.isdigit() else 0
                 for p in re.split(r"[._]", text)[:4])


def clean_name(filename: str, version: str) -> str:
    """``1.0.5_backStatic1-7e18f6f4.png`` -> ``backStatic1``."""
    stem = Path(filename).stem
    if stem.startswith(version + "_"):
        stem = stem[len(version) + 1:]
    return _HASH8.sub("", stem) or stem


def classify(row: dict, kind: str) -> bool:
    """True when this is somebody else's file rather than cut game content."""
    return bool(NOISE.search(row.get("relpath", "")) or NOISE.search(row.get("to", "")))


def read_merged(root: Path) -> dict[str, str]:
    """
    The cut JSON objects, which are no longer files of their own.

    pm_changelog.py folded every JSON object into one .jsonl per type and
    deleted the originals, so 1,083 of the cut entries - all the MonoScripts,
    GameObjects and the rest of the scene furniture - point at paths that are
    not there any more. They are the interesting half: a cut MonoScript is the
    name of a class somebody removed. Each line carries the original text, so
    they can be put back exactly.
    """
    merged: dict[str, str] = {}
    folder = root / "json_merged" / "cut"
    if not folder.is_dir():
        return merged
    for path in sorted(folder.glob("*.jsonl")):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("file") and row.get("text") is not None:
                    merged[row["file"].replace("\\", "/")] = row["text"]
    return merged


def read_index(root: Path) -> list[dict]:
    rows = []
    with open(root / "index.jsonl", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def build(root: Path, out: Path, copy_all: bool, dry_run: bool) -> dict:
    rows = read_index(root)
    merged = read_merged(root)
    print(f"{len(rows):,} indexed files in {root}")
    if merged:
        print(f"{len(merged):,} cut JSON objects recovered from json_merged/")

    items, skipped = [], Counter()
    for row in rows:
        if row.get("status") != "cut":
            skipped["modified or unverified"] += 1
            continue
        # "_cut_and_modified/cut/Sprite/1.0.5_name.png" -> type is the 3rd part
        parts = (row.get("to") or "").split("/")
        if len(parts) < 4:
            skipped["no destination"] += 1
            continue
        kind = parts[2]
        source = root / Path(*parts[1:])
        text = None
        if not source.is_file():
            text = merged.get("/".join(parts[1:]))
            if text is None:
                skipped["file missing"] += 1
                continue

        version = row.get("version", "")
        builds = [row.get("build", "")] + list(row.get("alsoIn") or [])
        versions = sorted({_VERSION.match(b).group(1) for b in builds
                           if b and _VERSION.match(b)}, key=version_key)
        items.append({
            "name": clean_name(source.name, version),
            "type": kind,
            "ext": "json" if text is not None else source.suffix.lower().lstrip("."),
            "size": source.stat().st_size if text is None
                    else len(text.encode("utf-8")),
            "first": versions[0] if versions else version,
            "last": versions[-1] if versions else version,
            "builds": len(builds),
            "why": row.get("why", ""),
            "source": row.get("relpath", ""),
            "noise": classify(row, kind),
            "_src": source,
            "_text": text,
        })

    items.sort(key=lambda i: (i["noise"], i["type"], i["name"].lower()))
    print(f"{len(items):,} cut files    skipped: {dict(skipped)}")
    by_type = Counter(i["type"] for i in items)
    noise = sum(1 for i in items if i["noise"])
    print(f"  of those, {noise:,} are SDK or Unity built-ins, flagged as noise")
    for kind, n in by_type.most_common():
        print(f"  {kind:<16} {n:>5}")

    if dry_run:
        print("\n--dry-run, nothing written.")
        return {"items": len(items)}

    files_dir = out / "cut" / "files"
    thumbs_dir = out / "cut" / "thumbs"
    files_dir.mkdir(parents=True, exist_ok=True)
    thumbs_dir.mkdir(parents=True, exist_ok=True)

    try:
        from PIL import Image
    except ImportError:
        Image = None
        print("warning: Pillow is missing, so no thumbnails will be made")

    copied = thumbed = 0
    used: set[str] = set()
    for position, item in enumerate(items):
        source = item.pop("_src")
        text = item.pop("_text")
        wanted = copy_all or text is not None or (
            item["type"] in COPY_TYPES and not item["noise"])
        if not wanted:
            item["file"] = ""
            continue

        # The first build that shipped it is part of the name, because the
        # same asset can appear cut from several versions.
        stem = bundle_io.safe_filename(
            f"{item['first']}_{item['name']}", f"asset{position}")
        target_name = f"{stem}.{item['ext']}" if item["ext"] else stem
        if target_name.lower() in used:
            target_name = f"{stem}-{position}.{item['ext']}"
        used.add(target_name.lower())

        if text is not None:
            (files_dir / target_name).write_text(text, encoding="utf-8")
        else:
            shutil.copy2(source, files_dir / target_name)
        item["file"] = f"cut/files/{target_name}"
        copied += 1

        if Image and text is None and item["type"] in IMAGE_TYPES:
            try:
                with Image.open(source) as img:
                    img = img.convert("RGBA")
                    item["w"], item["h"] = img.size
                    img.thumbnail((THUMB_MAX, THUMB_MAX))
                    thumb = f"{stem}.webp"
                    img.save(thumbs_dir / thumb, "WEBP", quality=82, method=4)
                    item["thumb"] = f"cut/thumbs/{thumb}"
                    thumbed += 1
            except Exception as exc:
                print(f"  could not read {source.name}: {exc}")

    payload = {
        "generated_from": str(root),
        "baseline": "2.41.0",
        "count": len(items),
        "copied": copied,
        "types": dict(by_type),
        "versions": sorted({i["first"] for i in items}, key=version_key),
        "items": items,
    }
    target = out / "cut_content.json"
    target.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")

    print(f"\ncopied {copied:,} files, {thumbed:,} thumbnails")
    print(f"wrote {target} ({target.stat().st_size/1e6:.2f} MB)")
    return payload


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("scrape", help="the _cut_and_modified folder")
    ap.add_argument("-o", "--out", default="cutcontent",
                    help="where cut_content.json and cut/ go. The default is "
                         "cutcontent/, which is committed, so prerender picks "
                         "it up and every published site has the Cut tab.")
    ap.add_argument("--all", action="store_true",
                    help="copy every cut file, SDK leftovers and meshes included")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    root = Path(args.scrape).expanduser().resolve()
    if not (root / "index.jsonl").is_file():
        raise SystemExit(f"error: no index.jsonl in {root}")
    out = Path(args.out).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    build(root, out, args.all, args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
