"""On-rock Transmuter-mark detector, command line (read only).

The detector itself is features/transmute_marks.py (count_marks, classify,
MARKED_MIN and its calibration); this tool only runs it over saved frames.

Usage:
  python tools/mark_detector.py count FRAME.png [...]
  python tools/mark_detector.py presses CAPTURE_DIR
      CAPTURE_DIR holds <ts>.png frames and <ts>.press markers (written by
      the fast-test driver); for every press the last frame before it is
      classified as marked / unmarked (the set that press cleared).
"""
import argparse
import glob
import os
import sys
from collections import Counter
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from features.transmute_marks import (  # noqa: E402  (after the path fix)
    AREA, HUE, MARKED_MIN, ROI, SAT_MIN, TWICE_MIN, VAL_MIN, classify, count_marks)

__all__ = ["AREA", "HUE", "MARKED_MIN", "ROI", "SAT_MIN", "TWICE_MIN", "VAL_MIN", "classify", "count_marks",
           "presses", "main"]


def presses(directory):
    """[(press ts, last frame ts before it, count, class)] for a capture dir."""
    frames = sorted(float(os.path.basename(f)[:-4]) for f in glob.glob(os.path.join(directory, "*.png")))
    marks = sorted(float(os.path.basename(f)[:-6]) for f in glob.glob(os.path.join(directory, "*.press")))
    out = []
    for p in marks:
        before = [f for f in frames if f <= p]
        if not before:
            continue
        img = cv2.imread(os.path.join(directory, f"{before[-1]:.3f}.png"))
        c = count_marks(img)
        out.append((p, before[-1], c, classify(c)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("count")
    c.add_argument("frames", nargs="+")
    p = sub.add_parser("presses")
    p.add_argument("directory")
    args = ap.parse_args(argv)
    if args.cmd == "count":
        for f in args.frames:
            n = count_marks(cv2.imread(f))
            print(f"{n:3d} {classify(n):9s} {f}")
        return
    res = presses(args.directory)
    for ts, fts, n, cls in res:
        print(f"press {ts:.3f}  frame -{ts - fts:.2f}s  {n:3d}  {cls}")
    counts = Counter("unmarked" if r[3] == "unmarked" else "marked" for r in res)
    gaps = [b[0] - a[0] for a, b in zip(res, res[1:])]
    if res:
        print(f"\n{len(res)} presses, mean gap {sum(gaps) / max(1, len(gaps)):.2f} s: "
              f"marked {counts['marked']} ({counts['marked'] / len(res):.0%}), "
              f"unmarked {counts['unmarked']} ({counts['unmarked'] / len(res):.0%})")


if __name__ == "__main__":
    sys.exit(main())
