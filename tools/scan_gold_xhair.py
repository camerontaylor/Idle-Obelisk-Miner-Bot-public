#!/usr/bin/env python3
"""Exploratory scan for GOLD crosshairs in a digsite_record folder.

Read only, offline: takes saved PNG frames and reports, per grid cell, how many
pixels fall in a WIDE gold hue window plus the blob's span. Wide on purpose -
the point is to find candidates and then measure the separation against bare
dirt and the gold XP/energy icons, not to confirm a limit picked in advance.
Reports the red count for the same cell so a red crosshair cannot be mistaken
for a gold one.

    uv run python -B tools/scan_gold_xhair.py FOLDER [--from T] [--to T]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
import numpy as np

from features import arch_crosshairs as xh

GOLD_LOW, GOLD_HIGH = 8, 38      # wide: the owner JPEG suggested 17-22
GOLD_SAT, GOLD_VAL = 100, 140


def cell_stats(hsv, cx, cy):
    h = xh.CELL_HALF
    cut = hsv[max(0, cy - h):cy + h, max(0, cx - h):cx + h]
    hue, sat, val = cut[:, :, 0], cut[:, :, 1], cut[:, :, 2]
    gold = ((hue >= GOLD_LOW) & (hue <= GOLD_HIGH) &
            (sat >= GOLD_SAT) & (val >= GOLD_VAL))
    red = (((hue <= xh.HUE_LOW) | (hue >= xh.HUE_HIGH)) &
           (sat >= xh.SAT_MIN) & (val >= xh.VAL_MIN))
    ys, xs = np.nonzero(gold)
    span = (0, 0) if not len(xs) else (xs.max() - xs.min() + 1, ys.max() - ys.min() + 1)
    return int(gold.sum()), int(red.sum()), span


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--from", dest="lo", type=float, default=0.0)
    ap.add_argument("--to", dest="hi", type=float, default=1e9)
    ap.add_argument("--min-px", type=int, default=300)
    args = ap.parse_args()
    folder = Path(args.folder)
    rows = [json.loads(l) for l in open(folder / "frames.jsonl")]
    rows = [r for r in rows if args.lo <= r["t"] <= args.hi]
    print(f"{len(rows)} frame(s) in t=[{args.lo}, {args.hi}]")
    found = []
    for r in rows:
        img = cv2.imread(str(folder / r["file"]))
        if img is None:
            continue
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        for ci, cx in enumerate(xh.COLUMNS):
            for ri, cy in enumerate(xh.ROWS):
                g, red, span = cell_stats(hsv, cx, cy)
                if g >= args.min_px:
                    found.append((r["t"], r["file"], ci, ri, g, red, span))
    for t, f, ci, ri, g, red, span in found:
        kind = "RED" if red > g else "gold?"
        print(f"t={t:7.2f} {f} cell=({ci},{ri}) gold_px={g:5d} red_px={red:5d} "
              f"span={span[0]}x{span[1]} {kind}")
    print(f"\n{len(found)} candidate cell-sightings, "
          f"{len({f for _, f, *_ in found})} distinct frame(s)")


if __name__ == "__main__":
    main()
