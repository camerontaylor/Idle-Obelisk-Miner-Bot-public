"""On-rock Transmuter-mark detector for the inverted hold tests (read only).

A Transmuter mark shows as a small rainbow bomb icon at the upper left of a
rock (with a number beside it); marks stack (a rock marked twice shows two
icons). The icons carry strongly saturated blue and pink, which neither the
rocks (copper, grey) nor the lava cracks (yellow, orange) have, so the
detector counts saturated blue blobs in the rock field.

Calibrated on floor 2, 2026-12-12 (tests/data/mark_detector):
  fresh unmarked set      1 blob (a fixed background speck)
  every rock marked once  ~20 blobs
  every rock marked twice ~32 blobs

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

import cv2
import numpy as np

ROI = (110, 180, 770, 1040)       # rock field on a 900x1600 frame (left HUD and bomb panel excluded)
HUE = (95, 130)                   # OpenCV hue: blue
SAT_MIN, VAL_MIN = 150, 150
AREA = (6, 400)
MARKED_MIN = 10                   # >= 10 blobs: the set carries Transmuter marks
TWICE_MIN = 28


def count_marks(img, roi=ROI):
    """Saturated blue blobs in the rock field (see the module docstring)."""
    if img is None:
        return 0
    if roi is not None and img.shape[:2] == (1600, 900):
        x1, y1, x2, y2 = roi
        img = img[y1:y2, x1:x2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = ((hsv[..., 0] >= HUE[0]) & (hsv[..., 0] <= HUE[1])
            & (hsv[..., 1] >= SAT_MIN) & (hsv[..., 2] >= VAL_MIN)).astype(np.uint8)
    n, _labels, stats, _c = cv2.connectedComponentsWithStats(mask, 8)
    return sum(1 for i in range(1, n) if AREA[0] <= stats[i, cv2.CC_STAT_AREA] <= AREA[1])


def classify(count):
    return "twice" if count >= TWICE_MIN else "marked" if count >= MARKED_MIN else "unmarked"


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
