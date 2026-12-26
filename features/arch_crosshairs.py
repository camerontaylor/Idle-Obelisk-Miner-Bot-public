# features/arch_crosshairs.py - find the crosshairs on the Archaeology Digsite
"""Detector for the red crosshairs on the Digsite's 6 x 4 dig grid.

Detection only: nothing here taps, and nothing in the bot calls it yet. It is
the first part of the crosshair mode (owner 2026-12-26); the rest waits for the
answer to "does a crosshair tap cost stamina?" (docs/DEVELOPMENT_NOTES.md,
"Digsite crosshairs").

`find` returns nothing unless the frame itself proves the Digsite TAB is open.
The usual Archaeology marker is the tab strip, which every tab draws, and on
the Upgrades tab the grid's own coordinates are the stat "-"/"+" buttons and
the fragment and gem cost buttons. So a target only ever comes with that proof.

Colour, measured on the three frames in tests/data/archaeology/digsite_*.png:
a crosshair has 1029-1157 matching px in its cell at any spin angle, the worst
cell without one 245 (the red HP bar), bare dirt 0. Do not loosen the hue or
saturation limits: hue <= 15 or >= 165 with saturation >= 80 matches about
8,000 px of a BARE DIRT cell, more than it does on many crosshairs.

Gold crosshairs are not detected yet. The only picture of one is an owner JPEG
(2026-12-26), good enough to say what it looks like (a ring as big as the red
one, hue about 17-22) but not to set limits from. Its hue is also that of the
gold "XP" and energy mod icons, so it needs a PNG frame first.
"""
from typing import NamedTuple

import cv2
import numpy as np

from features import floors

DIGSITE_TPL = "workflows/archaeology/banked_seconds_tpl.png"   # the "Banked Seconds:" label
DIGSITE_ROI = (430, 540, 805, 610)
DIGSITE_THRESHOLD = 0.9        # 1.0 on Digsite frames, <= 0.454 on 29 frames of the other tabs

COLUMNS = (183, 290, 397, 503, 610, 717)
ROWS = (710, 817, 924, 1031)
CELL_HALF = 45

HUE_LOW, HUE_HIGH = 5, 170     # red wraps: hue <= 5 or >= 170
SAT_MIN, VAL_MIN = 170, 150
MIN_PX = 600
MIN_SPAN = 50                  # px wide and high; a crosshair is ~70, the HP bar 13 high


class Crosshair(NamedTuple):
    x: int                     # the cell's centre: a crosshair sits within 2 px of it
    y: int
    col: int
    row: int
    px: int


def on_digsite(img) -> bool:
    """Does this frame show Archaeology's Digsite tab (not just the page)?"""
    if img is None:
        return False
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    return bool(floors._found(gray, DIGSITE_TPL, DIGSITE_ROI, DIGSITE_THRESHOLD)["found"])


def _red(img):
    h, s, v = cv2.split(cv2.cvtColor(img, cv2.COLOR_BGR2HSV))
    return ((h <= HUE_LOW) | (h >= HUE_HIGH)) & (s >= SAT_MIN) & (v >= VAL_MIN)


def _span(hits) -> int:
    at = np.flatnonzero(hits)
    return int(at[-1] - at[0] + 1) if at.size else 0


def find(img) -> list:
    """The red crosshairs of a BGR frame, row by row; [] off the Digsite tab."""
    if img is None or img.ndim != 3 or not on_digsite(img):
        return []
    x0, y0 = COLUMNS[0] - CELL_HALF, ROWS[0] - CELL_HALF
    mask = _red(img[y0:ROWS[-1] + CELL_HALF, x0:COLUMNS[-1] + CELL_HALF])
    found = []
    for row, y in enumerate(ROWS):
        for col, x in enumerate(COLUMNS):
            top, left = y - CELL_HALF - y0, x - CELL_HALF - x0
            cell = mask[top:top + 2 * CELL_HALF, left:left + 2 * CELL_HALF]
            px = int(cell.sum())
            if px >= MIN_PX and min(_span(cell.any(axis=0)), _span(cell.any(axis=1))) >= MIN_SPAN:
                found.append(Crosshair(x, y, col, row, px))
    return found
