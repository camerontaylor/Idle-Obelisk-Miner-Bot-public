# features/catcher.py - tap moving pickups (falling stars, snowflakes)
"""Detect pickups that move across the screen and tap where they will be.

Measured 2026-12-03 (900 x 1600 emulator, PNG screencap ~180 ms, tap ~50 ms):
  - zodiac stars on a sign floor: gold, about 45 px, cross the mine
    diagonally at about 75 px/s and stay about 11 s;
  - event snowflakes: light blue, about 45 px, fall about 90 px/s with some
    sway for about 8 s ("Snowflakes fall on every Event tab").
Gold and lava pools are yellow too, and the event field is white, so a target
must be a blob of the right colour and size that moved between two frames
taken DT apart. The tap aims at the position extrapolated by the capture and
tap latency.
"""
import time

import cv2
import numpy as np

STAR = {"hue": (22, 34), "sat": 110, "val": 230, "area": (600, 5000),
        "field": (150, 150, 780, 1060)}            # mine: below the top bar, above the bomb panel
FLAKE = {"hue": (92, 103), "sat": (100, 190), "val": 150, "area": (700, 4000),
         "field": (130, 300, 770, 1180)}            # event Fight field
# Never tap here on the mine: the buff column and notices on the left.
STAR_EXCLUDE = [(0, 480, 150, 1000)]
DT = 0.25          # seconds between the two frames
LEAD = 0.20        # seconds to aim ahead (frame age at the tap)
MIN_MOVE, MAX_MOVE = 6, 90   # px between the frames (static pools do not move)


def _blobs(img, spec):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = (hsv[..., i].astype(np.int16) for i in range(3))
    lo, hi = spec["hue"]
    sat = spec["sat"]
    mask = (h >= lo) & (h <= hi) & (v >= spec["val"])
    mask &= (s >= sat[0]) & (s <= sat[1]) if isinstance(sat, tuple) else (s >= sat)
    x1, y1, x2, y2 = spec["field"]
    field = np.zeros(mask.shape, bool)
    field[y1:y2, x1:x2] = True
    mask = (mask & field).astype(np.uint8)
    mask = cv2.dilate(mask, np.ones((5, 5), np.uint8))  # join a sprite split by its symbol
    count, _labels, stats, cents = cv2.connectedComponentsWithStats(mask, 8)
    a_lo, a_hi = spec["area"]
    return [(float(cents[i][0]), float(cents[i][1])) for i in range(1, count)
            if a_lo <= stats[i][4] <= a_hi]


def _nearest(points, x, y):
    if not points:
        return None, 1e9
    px, py = min(points, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)
    return (px, py), ((px - x) ** 2 + (py - y) ** 2) ** 0.5


def moving_targets(frames, spec, dt=DT, lead=LEAD, exclude=()):
    """Aim points [(x, y)] for blobs moving steadily through three frames
    taken dt apart: both steps between MIN_MOVE and MAX_MOVE px, same
    direction (cosine >= 0.7) and similar speed (ratio 0.5-2). Animated glows
    (lava, gold, the miner) wobble in place and fail the direction test."""
    f0, f1, f2 = (_blobs(img, spec) for img in frames)
    targets = []
    for x2, y2 in f2:
        p1, d1 = _nearest(f1, x2, y2)
        if p1 is None or not (MIN_MOVE <= d1 <= MAX_MOVE):
            continue
        p0, d0 = _nearest(f0, *p1)
        if p0 is None or not (MIN_MOVE <= d0 <= MAX_MOVE):
            continue
        v0 = (p1[0] - p0[0], p1[1] - p0[1])
        v1 = (x2 - p1[0], y2 - p1[1])
        cos = (v0[0] * v1[0] + v0[1] * v1[1]) / (d0 * d1)
        if cos < 0.7 or not (0.5 <= d1 / d0 <= 2.0):
            continue
        ax, ay = x2 + v1[0] / dt * lead, y2 + v1[1] / dt * lead
        x1, y1, x2b, y2b = spec["field"]
        ax, ay = int(min(max(ax, x1), x2b - 1)), int(min(max(ay, y1), y2b - 1))
        if any(ex1 <= ax <= ex2 and ey1 <= ay <= ey2 for ex1, ey1, ex2, ey2 in exclude):
            continue
        targets.append((ax, ay))
    return targets


def catch(screen, tap, sleep, spec, exclude=()):
    """Take three frames DT apart and tap steadily moving targets; returns
    the number of taps."""
    frames, stamps = [], []
    for i in range(3):
        if i:
            sleep(DT)
        img = screen()
        if img is None:
            return 0
        frames.append(img)
        stamps.append(time.time())
    dt = max(0.05, (stamps[2] - stamps[0]) / 2)
    taps = 0
    for x, y in moving_targets(frames, spec, dt=dt, exclude=exclude):
        if tap(x, y):
            taps += 1
    return taps
