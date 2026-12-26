#!/usr/bin/env python3
"""Record the game screen for a few minutes, read only.

Polls the dashboard's /api/screenshot (the newest frame the bot already took,
about one every 0.43 s) and saves every new one. Never taps, never pauses the
bot and never opens a page: somebody else shows the screen that is wanted.
Standard library only.

    python3 tools/digsite_record.py --seconds 240 --name stamina_test

Files: temp/digsite_record/<time>_<name>/NNNN.png and frames.jsonl with one
line per frame: file, seconds since the start (a monotonic clock, so a system
clock change cannot stretch or cut the run short), wall clock. The time is when
the frame was fetched; it was captured up to about 0.5 s earlier.
About 100 MB per minute.
"""
import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_URL = os.environ.get("OBELISK_URL", "http://localhost:6001")
OUT = Path(__file__).resolve().parent.parent / "temp" / "digsite_record"
POLL_S = 0.15
MAX_S = 900.0


def fetch(url):
    with urllib.request.urlopen(url.rstrip("/") + "/api/screenshot", timeout=5) as answer:
        return answer.read()


def record(get, folder, seconds, clock=time.monotonic, sleep=time.sleep, wall=time.time):
    """Save each new frame of `get()` for `seconds`. Returns (frames, errors)."""
    folder.mkdir(parents=True)
    start, last, saved, errors = clock(), None, 0, 0
    with open(folder / "frames.jsonl", "w") as index:
        while clock() - start < seconds:
            try:
                data = get()
            except (urllib.error.URLError, OSError):
                errors += 1
                sleep(1.0)
                continue
            now, digest = clock(), hashlib.md5(data).digest()
            if digest != last:
                last = digest
                name = f"{saved:04d}.png"
                (folder / name).write_bytes(data)
                index.write(json.dumps({"file": name, "t": round(now - start, 3),
                                        "wall": round(wall(), 3)}) + "\n")
                index.flush()
                saved += 1
            sleep(POLL_S)
    return saved, errors


def main(argv=None):
    parser = argparse.ArgumentParser(description="Record the game screen, read only.")
    parser.add_argument("--seconds", type=float, default=240.0, help=f"at most {MAX_S:.0f}")
    parser.add_argument("--name", default="digsite")
    parser.add_argument("--url", default=DEFAULT_URL)
    args = parser.parse_args(argv)
    if not 0 < args.seconds <= MAX_S:
        parser.error(f"--seconds must be above 0 and at most {MAX_S:.0f}")
    if not args.name.replace("_", "").replace("-", "").isalnum():
        parser.error("--name: letters, digits, - and _ only")
    folder = OUT / f"{time.strftime('%Y%m%d_%H%M%S')}_{args.name}"
    print(f"recording {args.seconds:.0f} s to {folder}", file=sys.stderr, flush=True)
    saved, errors = record(lambda: fetch(args.url), folder, args.seconds)
    print(json.dumps({"folder": str(folder), "frames": saved, "errors": errors}))
    return 0 if saved else 1


if __name__ == "__main__":
    sys.exit(main())
