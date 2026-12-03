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

import config.settings as s
from core.file_logger import bot_log

STAR = {"hue": (22, 34), "sat": 110, "val": 230, "area": (600, 5000),
        "field": (150, 150, 780, 1060)}            # mine: below the top bar, above the bomb panel
FLAKE = {"hue": (92, 103), "sat": (100, 190), "val": 150, "area": (700, 4000),
         "field": (130, 300, 770, 1180)}            # event Fight field
# Never tap here on the mine (boxes include about 25 px margin for the aim-ahead):
# the buff column and notices on the left, the ore counters top right, and the
# bomb panel's cauldron icon plus its Auto / pause / tab row, which reach into
# the field while the panel is open (measured on a 900x1600 frame, 2026-12-03).
# A tap there would change the UI under a running workflow.
STAR_EXCLUDE = [(0, 480, 150, 1000),      # buff column, notices
                (715, 100, 900, 225),     # ore / shard counters
                (60, 955, 180, 1060),     # bomb cauldron icon, Auto toggle
                (60, 1025, 745, 1060)]    # bomb panel tab row (panel open)
DT = 0.25          # seconds between the two frames
LEAD = 0.20        # seconds to aim ahead (frame age at the tap)
MIN_MOVE, MAX_MOVE = 6, 140  # px between the frames (static pools do not move; 90 was too tight
                             # for the real frame gap of ~0.4 s and faster stars)
DEBUG_EVERY_S = 60.0         # at most one saved near-miss per minute
_debug_saved = 0.0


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


def observe(screen, sleep, spec, exclude=(), first=None):
    """Take three frames DT apart and return (targets, since_ts): aim points of
    steadily moving targets, and the time just before the first capture
    started (any input after it may have changed what the frames show).
    `first` may pass an already captured (frame, since_ts). Returns ([], None)
    when a capture failed."""
    frames, stamps = [], []
    since = None
    if first is not None:
        frames.append(first[0])
        since = first[1]
        stamps.append(time.time())
    while len(frames) < 3:
        if frames:
            sleep(DT)
        before = time.time()
        img = screen()
        if img is None:
            return [], None
        if since is None:
            since = before
        frames.append(img)
        stamps.append(time.time())
    dt = max(0.05, (stamps[2] - stamps[0]) / 2)
    targets = moving_targets(frames, spec, dt=dt, exclude=exclude)
    if not targets:
        _save_near_miss(frames, spec, dt)
    return targets, since


def catch(screen, tap, sleep, spec, exclude=()):
    """Take three frames DT apart and tap steadily moving targets; returns
    the number of taps."""
    targets, _since = observe(screen, sleep, spec, exclude=exclude)
    taps = 0
    for x, y in targets:
        if tap(x, y):
            taps += 1
    return taps


def _save_near_miss(frames, spec, dt):
    """Owner saw stars missed (2026-12-03): when a coloured blob moved between
    the frames but no target came out, keep the three frames for tuning
    (temp/catch_debug/, at most one set per DEBUG_EVERY_S)."""
    global _debug_saved
    if time.time() - _debug_saved < DEBUG_EVERY_S:
        return
    f1, f2 = _blobs(frames[1], spec), _blobs(frames[2], spec)
    moved = []
    for x2, y2 in f2:
        p1, d1 = _nearest(f1, x2, y2)
        if p1 is not None and MIN_MOVE <= d1 <= 300:
            moved.append(((int(x2), int(y2)), round(d1)))
    if not moved:
        return
    _debug_saved = time.time()
    try:
        out = s.TEMP_DIR / "catch_debug"
        out.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        for i, img in enumerate(frames):
            cv2.imwrite(str(out / f"{stamp}_{i}.png"), img)
        bot_log(f"[CATCH] near miss: moved blobs {moved} (dt {dt:.2f}s, blobs per frame "
                f"{[len(_blobs(f, spec)) for f in frames]}) -> saved temp/catch_debug/{stamp}_*.png", "TXT")
    except OSError:
        pass
