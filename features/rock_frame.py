# features/rock_frame.py - what one pushed frame says about the rock set
"""The detector of the reactive Transmuter pulse (docs/TRANSMUTE_REACT_PLAN.md).

`RockFrame.feed(ts, rgb)` takes every frame of `emu_grpc.ScreenshotStream` as it
comes (raw RGB, no conversion, well under 1 ms) and returns a `Seen`. Pure: no
device, no clock, no settings. Measured on clips of floors 84, 87 and 95:

- the whole set comes back in one frame, which takes 0.029-0.143 off the dark
  share; anything else on the mine moves it by at most 0.007 a frame. Only this
  edge is usable: the level of a dead field differs from set to set;
- the Transmuter icon's key colour is on no other pixel of the field, 11-14
  pixels an icon.
"""
from collections import namedtuple

import cv2
import numpy as np

from features import hold_phase, transmute_marks, transmute_stats

# ts: when the emulator drew the frame. on_mine: the bomb panel is uncovered.
# gap: frames are missing before this one, so nothing before it counts.
# icons: Transmuter icons, None when not read. rise: rocks died on this frame.
# pressed: the Fire button is down (True), up (False), unreadable (None).
Seen = namedtuple("Seen", "ts on_mine gap refill icons landing rise pressed",
                  defaults=(True, False, False, None, False, False, None))

# (x, y, RGB) in the bomb panel: 617 of 617 mine frames (0.997 for the third) have
# them, none of 431 menu frames has a single one (2026-12-29).
PANEL = ((123, 1233, (59, 67, 78)), (705, 1212, (242, 218, 146)), (312, 1143, (139, 197, 248)))
PANEL_TOL = 6
STEP = 12                    # every 12th pixel each way of transmute_stats.DARK_ROI
RISE = 0.01                  # dark share gained in one frame: at least one rock died
BARE_FRAMES = (2, 40)        # icons are not read from the 2nd frame without one (the set is dead) to the 40th
GAP_S = 0.05                 # a longer hole between two frames forgets the last dark share
ICON_PX = 13                 # key-colour pixels of one icon (so the count is right to one or two in a full set)
_KEY = transmute_marks.ICON_KEY[::-1]
_KEY_LO = tuple(c - transmute_marks.ICON_TOL for c in _KEY)
_KEY_HI = tuple(min(255, c + transmute_marks.ICON_TOL) for c in _KEY)


def on_mine(rgb):
    return all(abs(int(rgb[y, x, c]) - colour[c]) <= PANEL_TOL for x, y, colour in PANEL for c in range(3))


def dark_share(rgb):
    x1, y1, x2, y2 = transmute_stats.DARK_ROI
    grid = np.ascontiguousarray(rgb[y1:y2:STEP, x1:x2:STEP])
    return cv2.countNonZero(cv2.inRange(grid, (0, 0, 0), (transmute_stats.DARK_MAX,) * 3)) / (grid.size // 3)


def count_icons(rgb):
    x1, y1, x2, y2 = transmute_marks.ICON_ROI
    pixels = cv2.countNonZero(cv2.inRange(rgb[y1:y2, x1:x2], _KEY_LO, _KEY_HI))
    return max(1, round(pixels / ICON_PX)) if pixels else 0


class RockFrame:
    """feed(ts, rgb) -> Seen."""

    def __init__(self):
        self.ts = None               # the last mine frame
        self.dark = self.fill = None
        self._look()

    def _look(self):
        self.had_icons, self.bare = False, 0

    def feed(self, ts, rgb):
        if not on_mine(rgb):
            self.ts = self.dark = self.fill = None
            self._look()
            return Seen(ts, on_mine=False)
        gap = self.ts is None or not 0 < ts - self.ts <= GAP_S
        dark = dark_share(rgb)
        bgr = rgb[..., ::-1]         # a view: the two readers below take BGR and touch few pixels
        fill = hold_phase.read_fill(bgr)
        change = 0.0 if gap else dark - self.dark
        landing = not gap and None not in (fill, self.fill) and fill < self.fill - 0.5
        refill = change <= -transmute_stats.REFILL_DROP
        if gap or refill:
            self._look()
        icons = None
        if not BARE_FRAMES[0] <= self.bare < BARE_FRAMES[1]:     # the dark time; later the refill was missed
            icons = count_icons(rgb)
            self.had_icons = self.had_icons or icons > 0
        self.bare = 0 if icons or not self.had_icons else self.bare + 1
        self.ts, self.dark = ts, dark
        self.fill = fill if gap or fill is not None else self.fill
        return Seen(ts, True, gap, refill, icons, landing, change >= RISE, transmute_stats.fire_pressed(bgr))
