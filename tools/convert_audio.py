#!/usr/bin/env python3
"""
Re-encode the published audio as Ogg Vorbis, and convert a site already built.

Why
---
Unity stores compressed audio and UnityPy hands it back as WAV, so the
published site carried 312 WAV files at 173 MB - a fifth of the whole thing,
for 0.4% of the files. GitHub Pages refuses to serve a site over 1 GB, and
with the cut content included the site had reached 927 MB. Vorbis at the
quality used here gives back roughly 150 MB of that, and every browser plays
it, so nothing is lost but bytes.

The original WAV is already a decode of a lossy Unity clip, so this is a
second lossy pass. At q0.6 that is inaudible against source material that was
compressed for a phone game in the first place. Anyone who wants the exact
bytes Unity shipped should use the desktop version, which never touches them.

Usage
-----
    python tools/convert_audio.py site              # convert in place
    python tools/convert_audio.py site --dry-run    # report, change nothing
    python tools/convert_audio.py site --quality .8

Importable: :func:`to_ogg` is what tools/prerender.py calls so that new
renders are Ogg from the start and never write a WAV at all.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path

#: Vorbis quality, -1 to 1. 0.6 is roughly 128 kbps for this material and
#: survives a second encode of already-lossy audio without audible damage.
DEFAULT_QUALITY = 0.6

#: Frames per write. Anything much larger than this and libsndfile's Vorbis
#: encoder overflows its stack on the longer tracks.
BLOCK = 65536


def available() -> bool:
    """Whether anything here can run. soundfile ships libsndfile with it."""
    try:
        import soundfile  # noqa: F401
    except ImportError:
        return False
    try:
        import soundfile as sf
        return "OGG" in sf.available_formats()
    except Exception:
        return False


def to_ogg(wav: bytes, quality: float = DEFAULT_QUALITY) -> bytes:
    """One WAV in, one Ogg Vorbis out, through memory only.

    Raises ImportError if soundfile is missing, so a caller can fall back to
    writing the WAV rather than publishing nothing.
    """
    import soundfile as sf

    data, rate = sf.read(io.BytesIO(wav), always_2d=True)
    out = io.BytesIO()
    with sf.SoundFile(out, "w", samplerate=rate, channels=data.shape[1],
                      format="OGG", subtype="VORBIS") as handle:
        try:
            handle.set_compression_level(1.0 - max(0.0, min(1.0, quality)))
        except Exception:
            pass          # older libsndfile: take the default
        # In blocks, not in one call. Handing libsndfile's Vorbis encoder a
        # whole clip at once overflows the stack and kills the process -
        # exit 0xC00000FD, no exception, no traceback, nothing to catch. It
        # only shows on the longer music tracks, so a handful of short clips
        # convert happily and then the run dies without saying why.
        for start in range(0, len(data), BLOCK):
            handle.write(data[start:start + BLOCK])
    return out.getvalue()


def human(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(num) < 1024:
            return f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} TB"


def convert_site(site: Path, quality: float, dry_run: bool) -> int:
    wavs = sorted(site.joinpath("assets").rglob("*.wav"))
    if not wavs:
        print(f"no WAV files under {site / 'assets'} - nothing to do")
        return 0

    before = sum(w.stat().st_size for w in wavs)
    print(f"{len(wavs)} WAV files, {human(before)}")
    if dry_run:
        print("\n--dry-run, nothing changed.")
        return 0
    if not available():
        print("error: soundfile is not installed, or its libsndfile has no "
              "Ogg support.\n  python -m pip install soundfile", file=sys.stderr)
        return 2

    after = 0
    failed: list[tuple[str, str]] = []
    for position, wav in enumerate(wavs, 1):
        try:
            ogg = to_ogg(wav.read_bytes(), quality)
        except Exception as exc:
            failed.append((wav.name, f"{type(exc).__name__}: {exc}"))
            continue
        wav.with_suffix(".ogg").write_bytes(ogg)
        after += len(ogg)
        wav.unlink()
        if position % 25 == 0 or position == len(wavs):
            print(f"  {position}/{len(wavs)}  {human(after)} so far", flush=True)

    # The viewer builds every URL from previews.json, so the extension
    # recorded there is what decides whether the page asks for a file that is
    # no longer on disk.
    index = site / "previews.json"
    changed = 0
    if index.is_file():
        data = json.loads(index.read_text(encoding="utf-8"))
        for assets in (data.get("bundles") or {}).values():
            for entry in assets.values():
                if entry.get("e") == "wav":
                    entry["e"] = "ogg"
                    changed += 1
        index.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    print(f"\n{len(wavs) - len(failed)} converted, {human(before)} -> {human(after)}"
          f"  ({100 * (1 - after / before):.0f}% smaller)")
    print(f"previews.json: {changed} entries now say ogg")
    if failed:
        print(f"\n{len(failed)} could not be converted and were left as WAV:")
        for name, why in failed[:10]:
            print(f"  {name}: {why}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Re-encode a built site's audio as Ogg.")
    ap.add_argument("site", nargs="?", default="site")
    ap.add_argument("--quality", type=float, default=DEFAULT_QUALITY)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    site = Path(args.site).expanduser().resolve()
    if not site.is_dir():
        raise SystemExit(f"error: {site} is not a folder")
    return convert_site(site, args.quality, args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
