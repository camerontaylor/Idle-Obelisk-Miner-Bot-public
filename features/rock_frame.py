# features/rock_frame.py - what one pushed frame says about the rock set
"""The detector of the reactive Transmuter pulse (docs/TRANSMUTE_REACT_PLAN.md).

`RockFrame.feed(ts, rgb)` takes every frame of `emu_grpc.ScreenshotStream` as it
comes (raw RGB, no conversion, well under 1 ms) and returns a `Seen`. Pure: no
device, no clock, no settings. Measured on clips of floors 20 (dark ground), 84, 87,
95 and 96 (vein portals, banners). The field is a grid of 64 rows of 49 pixels:

- the whole set comes back in one frame, and all over the field: at least 29 rows
  lose two dark pixels or more, and the dark share drops by 0.015 or more (on light
  ground 0.06). Anything else touches at most 18 rows: a banner darkens whole rows
  but only 2-7, a portal flickers in its own. Only this edge is usable: the level
  of a dead field differs from set to set;
- a rock's death adds 0.014 or more in at least 13 rows; flicker above 0.012 stays
  in 6 rows;
- the Transmuter icon's key colour is on no other pixel of the field, 11-14
  pixels an icon.
"""
from collections import namedtuple

import cv2
import numpy as np

from features import hold_phase, transmute_marks, transmute_stats

# ts: when the emulator drew the frame. on_mine: the bomb panel is uncovered.
# gap: frames are missing before this one, so nothing before it counts.
# icons: Transmuter icons, None when not read. rise: the dark share gained when rocks died
# on this frame, else 0 (a dead vein portal can flicker by 0.012-0.018 too).
# pressed: the Fire button is down (True), up (False), unreadable (None).
Seen = namedtuple("Seen", "ts on_mine gap refill icons landing rise pressed",
                  defaults=(True, False, False, None, False, 0.0, None))

# (x, y, RGB) on the bomb panel's fixed parts, no bomb icon, count or text: the face
# of the red button, the description box, the panel itself. All 573 mine frames have
# all of them, none of 431 menu frames has (2026-12-29).
PANEL = ((632, 1326, (166, 30, 42)), (104, 1406, (15, 20, 25)), (560, 1300, (105, 80, 81)))
PANEL_TOL = 6
STEP = 12                    # every 12th pixel each way of transmute_stats.DARK_ROI
ROW_CAP = 12                 # a row counts for at most this many pixels: a banner fills all 49
REFILL_DROP, REFILL_ROWS = 0.012, 24   # dark share lost in one frame, rows that lose ROW_MIN or more
RISE, RISE_ROWS = 0.012, 10  # ... gained: at least one rock died
ROW_MIN = 2
APART_S = 0.2                # two refills are never closer (a set's return alone takes 0.3 s at 3.3x)
BARE_FRAMES = (2, 40)        # icons are not read from the 2nd frame without one (the set is dead) to the 40th
GAP_S = 0.05                 # a longer hole between two frames forgets the last dark share
ICON_PX = 13                 # key-colour pixels of one icon (so the count is right to one or two in a full set)
_KEY = transmute_marks.ICON_KEY[::-1]
_KEY_LO = tuple(c - transmute_marks.ICON_TOL for c in _KEY)
_KEY_HI = tuple(min(255, c + transmute_marks.ICON_TOL) for c in _KEY)


def on_mine(rgb):
    return all(abs(int(rgb[y, x, c]) - colour[c]) <= PANEL_TOL for x, y, colour in PANEL for c in range(3))


def dark_rows(rgb):
    """Dark pixels in each row of the grid."""
    x1, y1, x2, y2 = transmute_stats.DARK_ROI
    grid = np.ascontiguousarray(rgb[y1:y2:STEP, x1:x2:STEP])
    return np.count_nonzero(cv2.inRange(grid, (0, 0, 0), (transmute_stats.DARK_MAX,) * 3), axis=1)


def change(before, now):
    """(refill, rise) between the dark rows of two frames in a row."""
    x1, _y1, x2, _y2 = transmute_stats.DARK_ROI
    diff = now - before
    share = np.minimum(np.maximum(diff, -ROW_CAP), ROW_CAP).sum() / (len(diff) * len(range(x1, x2, STEP)))
    if share <= -REFILL_DROP:
        return bool(np.count_nonzero(diff <= -ROW_MIN) >= REFILL_ROWS), 0.0
    return False, float(share) if share >= RISE and np.count_nonzero(diff >= ROW_MIN) >= RISE_ROWS else 0.0


def count_icons(rgb):
    x1, y1, x2, y2 = transmute_marks.ICON_ROI
    pixels = cv2.countNonZero(cv2.inRange(rgb[y1:y2, x1:x2], _KEY_LO, _KEY_HI))
    return max(1, round(pixels / ICON_PX)) if pixels else 0


class RockFrame:
    """feed(ts, rgb) -> Seen."""

    def __init__(self):
        self.ts = None               # the last mine frame
        self.dark = self.fill = None
        self.came = -1e9             # the last refill
        self._look()

    def _look(self):
        self.had_icons, self.bare = False, 0

    def feed(self, ts, rgb):
        if not on_mine(rgb):
            self.ts = self.dark = self.fill = None
            self._look()
            return Seen(ts, on_mine=False)
        gap = self.ts is None or not 0 < ts - self.ts <= GAP_S
        dark = dark_rows(rgb)
        bgr = rgb[..., ::-1]         # a view: the two readers below take BGR and touch few pixels
        fill = hold_phase.read_fill(bgr)
        refill, rise = (False, 0.0) if gap else change(self.dark, dark)
        if refill and ts - self.came >= APART_S:
            self.came = ts
        else:
            refill = False           # an event's flash, right after the real one
        landing = not gap and None not in (fill, self.fill) and fill < self.fill - 0.5
        if gap or refill:
            self._look()
        icons = None
        if not BARE_FRAMES[0] <= self.bare < BARE_FRAMES[1]:     # the dark time; later the refill was missed
            icons = count_icons(rgb)
            self.had_icons = self.had_icons or icons > 0
        self.bare = 0 if icons or not self.had_icons else self.bare + 1
        self.ts, self.dark = ts, dark
        self.fill = fill if gap or fill is not None else self.fill
        return Seen(ts, True, gap, refill, icons, landing, rise, transmute_stats.fire_pressed(bgr))
