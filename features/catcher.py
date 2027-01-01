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
from config.screens import BUFF_COLUMN_BOTTOM
from core.file_logger import bot_log

# Tuned 2026-12-05 with tools/eval_catcher.py on tests/data/stars (64 labelled
# sets, 43 stars, 24 sets without one): recall 43/43, 0 false hits; the old
# spec (hue (22, 34), val 230, area (600, 7000), cluster 50, tol 12 px / 0.35,
# area ratio 0.5-2, speed 40-600, none of the options below) found 13/43
# with 3 false hits (taps on a falling Founders crate). Stars are hue 28
# with an orange rim (hue 20) and come apart into body, glyph-cut parts and
# a trailing sparkle that cluster within 70 px; 5 of 43 were caught only in
# the last two frames (edge_pairs); 12 needed static_drop (rainbow-floor
# decor, lava, ore grids). Guards against false hits: target_area (ore and
# crate-emblem blobs 1400-2500 px, stars 2800-6600), core_min (stars have
# 1000+ px of hue 24-34; the drifting sand of Cloud floors, hue 14-20, has
# none), speed (stars 54-146 px/s; ore-lattice and loot-list fakes 175-370)
# and skip_crate. Dropping any one guard leaves at most one false hit.
STAR = {"hue": (16, 34), "sat": 110, "val": 200, "area": (400, 9000), "cluster": 70,
        "target_area": 2500, "core_hue": (24, 34), "core_min": 400,
        "tol_px": 40.0, "tol_rel": 0.35, "area_ratio": (0.3, 3.3), "speed": (40.0, 200.0),
        "static_drop": True, "edge_pairs": True, "skip_crate": True,
        "field": (150, 150, 780, 1060)}            # mine: below the top bar, above the bomb panel
# Second pass on the star body's colour alone (2026-12-15, floor 36): that
# zone's drifting sand, hue 12-20 at sat 120-160 / val 230+, fills ~40 % of the
# field inside STAR's colour band and never reaches hue 24. A star touching it
# grows past STAR's area cap, or two stars ~110 px apart chain through it and
# the sparkle into one blob, and the star is found late or never (live 16:04-
# 16:07: 4 of 13 stars untapped, 4 more 1.3-4 s late). STAR_CORE sees only the
# bodies there. star_targets() adds its movers to STAR's; on tests/data/stars
# the union keeps 43/43 with 0 false hits (STAR_CORE alone finds 39).
STAR_CORE = dict(STAR, hue=STAR["core_hue"], area=(300, 9000), target_area=1200)
# Loose super-star logger spec (2026-12-03, before the look was known): any
# star-sized drifting sprite that is not gold. Logged and saved only, no tap.
# The tappable detector is SUPER_STAR + SUPER_RIM below (2026-12-06).
SUPER = {"not_hue": (18, 38), "sat": 120, "val": 200, "area": (900, 9000), "cluster": 50,
         "hue_tol": 15,                             # rock swaps (pink Quartz -> blue Lapis) change colour
         "field": (150, 280, 780, 1060)}            # below the World 2 floor modifier box
# Tappable super star (owner photo 2026-12-06 06:08 + two saved sets: tests/data/
# stars super_120411 and super_20261205_213702): a large pale blue star (body
# hue ~100-105, sat ~75-85, val 230+) with a saturated violet rim (hue 118-128,
# sat 120+), about 140 px across, drifting 100-250 px/s. The pale body alone
# also matches ice-floor rocks and Cloud banners (a rock swap looks like
# motion), so SUPER_RIM requires the rim around the target in all 3 frames
# (real: 285-767 px; ice-floor rock swaps: frame 2 only; Space->Cloud banner: 0)
# and moving (a swapped-in violet flower stays put).
# Snow floors (57-59, 2026-12-11): the snow ground, HSV (108, 66-88, 220-235),
# lies inside this body mask and fills ~60 % of the field; falling flakes,
# miner and rock swaps leave moving ground fragments, and the ice flowers
# (Icebloom rocks) have violet petal tips, so a respawning flower passed the
# rim test 56 times in 80 saved sets (0 real). The sprites use palette colours:
# the real rim is (120, 155, 216) inside the rim hue band, the flower violets
# there are (122, 125, 235) and (123, 125, 194). Rim sat 140 splits them:
# 17 of 17 real super stars kept, 0 of 56 flower hits (tests/test_super_star.py).
SUPER_STAR = {"hue": (95, 128), "sat": 45, "val": 170, "area": (150, 30000), "cluster": 90,
              "target_area": 3000, "core_hue": (100, 128), "core_min": 800,
              "tol_px": 60.0, "tol_rel": 0.5, "area_ratio": (0.3, 3.3), "speed": (40.0, 400.0),
              "static_drop": True, "edge_pairs": True, "skip_crate": True,
              "field": (150, 150, 780, 1060)}
SUPER_RIM = {"hue": (118, 128), "sat": 140, "val": 150, "radius": 90, "min_px": 200, "move_px": 30}
FLAKE = {"hue": (92, 103), "sat": (100, 190), "val": 150, "area": (700, 4000),
         "field": (130, 300, 770, 1180),            # event Fight field
         "fall": 30.0}                              # px/s down: rising coin text, ice-blast bubbles are not flakes
# Golden snowflake (wiki Events Guide: Golden x5+ of a normal one; seen
# 2026-12-04): a ~60 px orange-gold burst, HSV ~(19, 218, 251), with a white
# centre. Gold ores are static and coin text rises, so the fall test
# separates them. Rainbow flakes and the corrupted stage's purple ones: see
# features/event_collect.py.
GOLD_FLAKE = {"hue": (15, 35), "sat": 110, "val": 200, "area": (700, 4000),
              "field": FLAKE["field"], "fall": 30.0}
# Never tap here on the mine (boxes include about 25 px margin for the aim-ahead):
# the buff column and notices on the left, the ore counters top right, and the
# bomb panel's cauldron icon plus its Auto / pause / tab row, which reach into
# the field while the panel is open (measured on a 900x1600 frame, 2026-12-03).
# A tap there would change the UI under a running workflow.
STAR_EXCLUDE = [(0, 480, 150, BUFF_COLUMN_BOTTOM),      # buff column, notices
                (715, 100, 900, 225),     # ore / shard counters
                (60, 955, 180, 1060),     # bomb cauldron icon, Auto toggle
                (60, 1025, 745, 1060)]    # bomb panel tab row (panel open)
DT = 0.25          # seconds between the two frames
LEAD = 0.20        # seconds to aim ahead (frame age at the tap): the adb default of STAR_CATCH_LEAD_MS


def lead_s() -> float:
    """The aim-ahead for the capture + tap latency, read at call time
    (STAR_CATCH_LEAD_MS; ~0.20 s over adb, less over gRPC input)."""
    try:
        return max(0.0, float(getattr(s, "STAR_CATCH_LEAD_MS", LEAD * 1000.0))) / 1000.0
    except (TypeError, ValueError):
        return LEAD
MIN_MOVE, MAX_MOVE = 6, 140  # px: "same place" radius; near-miss logging range
MIN_SPEED, MAX_SPEED = 40.0, 600.0  # px/s (stars ~75 px/s, faster on scrolling space floors)
STATIC_PX = 12                # a blob this close to one in another frame has not moved
TOL_PX, TOL_REL = 12.0, 0.35  # constant-velocity fit: allowed frame-0 miss
AREA_RATIO = (0.5, 2.0)       # a blob's area between frames (same sprite)
CRATE_ROI = (110, 201, 753, 1021)   # "skip_crate": where the Founders watcher looks for the crate
CRATE_BOX = (110, 300, 60)          # px around its emblem: half width, canopy above, below
EDGE_PX, EDGE_NEAR_PX = 15, 45  # "edge_pairs": star entering the field (see moving_targets)
EDGE_GROW = 0.9               # an entering star does not shrink (frame-2 area / frame-1 area)
DEDUP_PX = 70                 # one tap per star (two blobs of one star left unmerged)
CLUSTER_MIN_AREA = 150        # px: smaller specks are not merged into a star
DEBUG_EVERY_S = 60.0         # at most one saved near-miss per minute
DEBUG_KEEP = 240             # newest files kept per kind in temp/catch_debug
SUPER_EVERY_S = 120.0        # at most one saved super-star candidate set per 2 min
_debug_saved = 0.0
_super_saved = 0.0
_burst_saved = 0.0
_rainbow_since = None        # capture time of the first of the three rainbow frames
_rainbow_reported = False
RAINBOW_FLOOR_S = 8.0        # rainbow in every frame this long = a rainbow floor?
RAINBOW_RECENT_S = 3.0       # the three frames must span at most this
BURST_ROI = (115, 269, 813, 1041)   # the Rainbow-Floor Bombs workflow's ROI
GALACTIC_CRIMSON_MIN = 9000  # px in BURST_ROI; see galactic_burst()
GALACTIC_TEAL_MIN = 2500
GALACTIC_GAP_S = 1.5         # shorter misses (a bomb flash) do not end the floor
GALACTIC_KEEP = 60           # saved frames kept, one per floor
_galactic_since = None       # capture time of the floor's first galactic frame
_galactic_seen = 0.0         # capture time of its newest galactic frame
_last = None                 # (frames, capture times) of the latest observe()


def _blobs(img, spec):
    return [(p[0], p[1]) for p in _blob_list(img, spec)]


def _colour_mask(img, spec):
    """(mask, hue, ox, oy): pixels of the spec's colour inside its field, on
    the field crop plus a 2 px margin whose top-left is (ox, oy)."""
    x1, y1, x2, y2 = spec["field"]
    ox, oy = max(0, x1 - 2), max(0, y1 - 2)
    img = img[oy:y2 + 2, ox:x2 + 2]
    x1, y1, x2, y2 = x1 - ox, y1 - oy, x2 - ox, y2 - oy
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = (hsv[..., i].astype(np.int16) for i in range(3))
    sat = spec["sat"]
    if "hue" in spec:
        lo, hi = spec["hue"]
        mask = (h >= lo) & (h <= hi)
    else:                       # any colour but this hue range
        lo, hi = spec["not_hue"]
        mask = (h < lo) | (h > hi)
    mask &= v >= spec["val"]
    mask &= (s >= sat[0]) & (s <= sat[1]) if isinstance(sat, tuple) else (s >= sat)
    field = np.zeros(mask.shape, bool)
    field[y1:y2, x1:x2] = True
    return mask & field, h, ox, oy


_HUE_LUT_SIZE = 256          # covers any uint8 hue; OpenCV hue is 0-179
_HUE_ANG = np.arange(_HUE_LUT_SIZE, dtype=np.float32) * (np.pi / 90.0)
_HUE_SIN, _HUE_COS = np.sin(_HUE_ANG), np.cos(_HUE_ANG)


def _blob_list(img, spec, colour=None):
    """[(x, y, area, hue, core)] of the blobs of the spec's colour and size
    in its field; hue is the blob's circular mean OpenCV hue (0-179), core
    the number of its colour pixels with a hue in spec "core_hue" (0 without
    it). Works on the field plus a margin of the dilation radius (same
    result as the whole frame, about a third of the pixels). `colour` may
    pass a _colour_mask result (possibly with pixels removed)."""
    mask, h, ox, oy = colour if colour is not None else _colour_mask(img, spec)
    if spec.get("core_hue"):
        lo, hi = spec["core_hue"]
        core_px = (mask & (h >= lo) & (h <= hi)).astype(np.float64)
    else:
        core_px = None
    mask = mask.astype(np.uint8)
    mask = cv2.dilate(mask, np.ones((5, 5), np.uint8))  # join a sprite split by its symbol
    count, labels, stats, cents = cv2.connectedComponentsWithStats(mask, 8)
    a_lo, a_hi = spec["area"]
    # Only pixels inside a blob carry weight (a few thousand of ~580k in the
    # star field), and the hue is an integer 0-179, so the sine/cosine come
    # from a table: 12.7 -> 1.5 ms per frame on saturn (2026-12-13), same
    # per-pixel float32 values and summation order as the whole-field sums.
    nz = np.flatnonzero(mask)
    lab = labels.ravel()[nz]
    hh = np.asarray(h).ravel()[nz]
    if hh.dtype.kind in "iu" and (hh.size == 0 or (hh.min() >= 0 and hh.max() < _HUE_LUT_SIZE)):
        s_w, c_w = _HUE_SIN[hh], _HUE_COS[hh]
    else:
        ang = hh.astype(np.float32) * (np.pi / 90.0)
        s_w, c_w = np.sin(ang), np.cos(ang)
    sin = np.bincount(lab, weights=s_w, minlength=count)
    cos = np.bincount(lab, weights=c_w, minlength=count)
    hues = (np.degrees(np.arctan2(sin, cos)) % 360.0) / 2.0
    cores = (np.bincount(lab, weights=core_px.ravel()[nz], minlength=count) if core_px is not None
             else np.zeros(count))
    parts = [(float(cents[i][0]) + ox, float(cents[i][1]) + oy, int(stats[i][4]), float(hues[i]), int(cores[i]))
             for i in range(1, count)]
    if spec.get("cluster"):
        min_part = spec.get("cluster_min", CLUSTER_MIN_AREA)
        parts = _cluster([p for p in parts if p[2] >= min_part], spec["cluster"])
    return [p for p in parts if a_lo <= p[2] <= a_hi]


def _cluster(parts, radius):
    """Merge parts whose centroids are within `radius` px (single link) into
    one blob: area-weighted centroid, summed area. A zodiac star's gold body
    is cut by its grey glyph into 2-3 parts, with a sparkle trailing ~45 px
    behind; seen apart, their centroids jump between frames."""
    groups = []
    for p in parts:
        near = [g for g in groups if any((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 <= radius ** 2 for q in g)]
        merged = [p] + [q for g in near for q in g]
        groups = [g for g in groups if g not in near] + [merged]
    out = []
    for g in groups:
        area = sum(q[2] for q in g)
        sin = sum(np.sin(np.radians(q[3] * 2)) * q[2] for q in g)
        cos = sum(np.cos(np.radians(q[3] * 2)) * q[2] for q in g)
        hue = float((np.degrees(np.arctan2(sin, cos)) % 360.0) / 2.0)
        out.append((sum(q[0] * q[2] for q in g) / area, sum(q[1] * q[2] for q in g) / area, area, hue,
                    sum(q[4] for q in g)))
    return out


def _nearest(points, x, y):
    if not points:
        return None, 1e9
    px, py = min(points, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)
    return (px, py), ((px - x) ** 2 + (py - y) ** 2) ** 0.5


def frame_blobs(frames, spec, colours=None):
    """_blob_list of each frame. With spec "static_drop", colour pixels that
    are set in every frame are removed first: a pixel-still ore, lava pool
    or rainbow-floor decor then no longer merges with a star passing over
    it (2026-12-04: pale stars over rainbow decor came out as one 10000 px
    blob). A star moves about 35 px between frames, so little of it is set
    in all three. `colours` may pass the frames' _colour_mask results
    (features/stars.py computes each frame's mask once)."""
    if colours is None:
        colours = [_colour_mask(img, spec) for img in frames]
    if not spec.get("static_drop"):
        return [_blob_list(img, spec, colour=c) for img, c in zip(frames, colours)]
    static = colours[0][0] & colours[1][0] & colours[2][0]
    return [_blob_list(img, spec, colour=(m & ~static, h, ox, oy))
            for img, (m, h, ox, oy) in zip(frames, colours)]


def core_colour(colour, spec=STAR_CORE):
    """STAR_CORE's _colour_mask result from STAR's (same field, sat and val;
    hue narrowed to the core band), without a second HSV conversion."""
    mask, h, ox, oy = colour
    lo, hi = spec["hue"]
    return mask & (h >= lo) & (h <= hi), h, ox, oy


def star_targets(frames, dt=DT, lead=LEAD, exclude=(), times=None, colours=None, detail=False):
    """moving_targets on STAR plus those on STAR_CORE that are not within
    DEDUP_PX of a STAR target (see STAR_CORE). `colours` may pass the frames'
    STAR _colour_mask results."""
    if colours is None:
        colours = [_colour_mask(img, STAR) for img in frames]
    found = moving_targets(frames, STAR, dt=dt, lead=lead, exclude=exclude, times=times,
                           blobs=frame_blobs(frames, STAR, colours=colours), detail=True)
    cores = [core_colour(c) for c in colours]
    for t in moving_targets(frames, STAR_CORE, dt=dt, lead=lead, exclude=exclude, times=times,
                            blobs=frame_blobs(frames, STAR_CORE, colours=cores), detail=True):
        if all((t["x"] - u["x"]) ** 2 + (t["y"] - u["y"]) ** 2 > DEDUP_PX ** 2 for u in found):
            found.append(t)
    return found if detail else [(t["x"], t["y"]) for t in found]


def moving_targets(frames, spec, dt=DT, lead=LEAD, exclude=(), times=None, blobs=None, detail=False):
    """Aim points [(x, y)] for blobs moving at a steady velocity through three
    frames; `times` are their capture times (default: dt apart).

    For every pair (blob in frame 1, blob in frame 2) moving between MIN_SPEED
    and MAX_SPEED, the frame-0 position is predicted at constant velocity and
    must match a frame-0 blob within TOL_PX or TOL_REL of the step; the best
    fit wins. Nearest-neighbour pairing failed on stars (2026-12-03, space
    floors): the star's trailing sparkle, a body split by its glyph and
    scrolling space rings sit about one step away and hijacked the match.
    A blob whose spot is still occupied one frame earlier is static (lava
    glow, blinking background dots) and skipped. A target within DEDUP_PX
    of a bigger one (the sparkle behind its star) is dropped. A spec with
    "fall" only accepts blobs moving down at least that many px/s. `blobs`
    may pass the three frames' _blob_list results (cached by the caller).
    With `detail`, each target is a dict: aim point x, y, velocity vx, vy
    (px/s), frame-2 position px, py and frame-2 area (features/stars.py tracks).

    Optional spec keys (defaults: the module constants): "tol_px",
    "tol_rel", "area_ratio", "speed" (px/s range), "target_area" (least
    frame-2 area of a target), "core_min" (least frame-2 pixels of hue
    "core_hue"), "static_drop" (see frame_blobs), "skip_crate" (see
    _off_crate) and "edge_pairs": a frame-1/frame-2 pair with no frame-0 partner is also a
    target when the star just entered the field: its frame-0 position,
    extrapolated back, lies within EDGE_PX of the field border or outside
    it, its frame-1 blob touches that border (within EDGE_NEAR_PX), it moves
    inward and does not shrink (EDGE_GROW)."""
    f0, f1, f2 = blobs if blobs is not None else frame_blobs(frames, spec)
    if times is None:
        g0 = g1 = float(dt)
    else:
        g0, g1 = max(0.05, times[1] - times[0]), max(0.05, times[2] - times[1])

    def occupied(points, x, y):
        return any((p[0] - x) ** 2 + (p[1] - y) ** 2 < STATIC_PX ** 2 for p in points)

    hue_tol = spec.get("hue_tol")
    r_lo, r_hi = spec.get("area_ratio", AREA_RATIO)
    tol_px, tol_rel = spec.get("tol_px", TOL_PX), spec.get("tol_rel", TOL_REL)
    v_lo, v_hi = spec.get("speed", (MIN_SPEED, MAX_SPEED))
    min_target = spec.get("target_area", 0)
    min_core = spec.get("core_min", 0)
    fx1, fy1, fx2, fy2 = spec["field"]

    def border(x, y):           # px inside the field border (< 0: outside)
        return min(x - fx1, fx2 - x, y - fy1, fy2 - y)

    def similar(p, q):
        if not r_lo <= p[2] / q[2] <= r_hi:
            return False
        if hue_tol is None:
            return True
        d = abs(p[3] - q[3]) % 180.0
        return min(d, 180.0 - d) <= hue_tol   # a rock swap changes colour

    found = []
    for b2 in f2:
        x2, y2, area = b2[0], b2[1], b2[2]
        if area < min_target or (min_core and b2[4] < min_core) \
                or occupied(f1, x2, y2) or occupied(f0, x2, y2):
            continue
        best = None
        entering = None
        for b1 in f1:
            x1, y1 = b1[0], b1[1]
            speed = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5 / g1
            if not (v_lo <= speed <= v_hi) or not similar(b1, b2) \
                    or occupied(f0, x1, y1) or occupied(f2, x1, y1):
                continue
            vx, vy = (x2 - x1) / g1, (y2 - y1) / g1
            if spec.get("fall") is not None and vy < spec["fall"]:
                continue
            px, py = x1 - vx * g0, y1 - vy * g0
            tol = max(tol_px, tol_rel * speed * g0)
            near0 = False
            for b0 in f0:
                x0, y0 = b0[0], b0[1]
                if ((x0 - px) ** 2 + (y0 - py) ** 2) ** 0.5 <= tol:
                    near0 = True
                if not similar(b0, b1) or occupied(f1, x0, y0) or occupied(f2, x0, y0):
                    continue
                fit = ((x0 - px) ** 2 + (y0 - py) ** 2) ** 0.5 / tol
                if fit <= 1.0 and (best is None or fit < best[0]):
                    best = (fit, vx, vy)
            if spec.get("edge_pairs") and not near0 and border(px, py) <= EDGE_PX \
                    and border(x1, y1) <= EDGE_NEAR_PX and border(x2, y2) > border(x1, y1) \
                    and b2[2] >= EDGE_GROW * b1[2] \
                    and (entering is None or speed < entering[0]):
                entering = (speed, vx, vy)
        if best is None and entering is not None:
            best = entering
        if best is None:
            continue
        _fit, vx, vy = best
        ax, ay = x2 + vx * lead, y2 + vy * lead
        ax, ay = int(min(max(ax, fx1), fx2 - 1)), int(min(max(ay, fy1), fy2 - 1))
        if any(ex1 <= ax <= ex2 and ey1 <= ay <= ey2 for ex1, ey1, ex2, ey2 in exclude):
            continue
        found.append((area, ax, ay, vx, vy, x2, y2))
    if found and spec.get("skip_crate"):
        found = _off_crate(frames[2], found)
    targets, kept = [], []
    for area, ax, ay, vx, vy, x2, y2 in sorted(found, reverse=True):
        if all((ax - tx) ** 2 + (ay - ty) ** 2 > DEDUP_PX ** 2 for tx, ty in targets):
            targets.append((ax, ay))
            kept.append({"x": ax, "y": ay, "vx": vx, "vy": vy, "px": x2, "py": y2, "area": area})
    return kept if detail else targets


def _off_crate(img, found):
    """Drop targets on a falling Founders crate: its gold emblem drifts down
    like a star (2026-12-04: 3 of the 7 false hits of a looser spec), and a
    tap on the crate opens its reward dialog, which the lock-free star watcher
    must never do. Uses the Founders watcher's colour test; the canopy (about
    200 px wide, up to 280 px above the emblem) is gold-striped too."""
    if img is None:
        return found
    from features.founders import find_crates_by_color
    half, above, below = CRATE_BOX
    for crate in find_crates_by_color(img, CRATE_ROI):   # every crate: two can fall at once (2026-12-05)
        cx, cy = crate["cx"], crate["cy"]
        found = [f for f in found if not (abs(f[1] - cx) <= half and cy - above <= f[2] <= cy + below)]
    return found


def burst_on_mine(frames):
    """True when every frame of the burst shows the mine HUD. A burst that
    crosses a screen change (mine -> event Fight screen, menu, popup) makes
    everything "move"; 2026-12-05 00:51 a gold event object on the Fight
    screen was a false hit. Such a burst must never be tapped."""
    from features import floors
    return all(floors.on_mine(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)) for f in frames)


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
    # Aim ahead by the capture/tap latency plus the time since the last frame.
    lead = lead_s() + max(0.0, time.time() - stamps[2])
    _remember(frames, stamps)
    if not burst_on_mine(frames):
        bot_log("[CATCH] burst discarded: not every frame shows the mine screen", "TXT")
        return [], since
    if spec is STAR:
        targets = star_targets(frames, dt=dt, lead=lead, exclude=exclude, times=stamps)
    else:
        targets = moving_targets(frames, spec, dt=dt, lead=lead, exclude=exclude, times=stamps)
    if not targets:
        _save_near_miss(frames, spec, dt)
    return targets, since


def _remember(frames, stamps):
    global _last
    _last = (frames, stamps)


def clear_last():
    """Forget the last star set (used by the super-star logger), not the
    rainbow time: the rainbow watcher owns that from the published frames."""
    global _last
    _last = None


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
    name = _save_set("", frames)
    if name:
        bot_log(f"[CATCH] near miss: moved blobs {moved} (dt {dt:.2f}s, blobs per frame "
                f"{[len(_blobs(f, spec)) for f in frames]}) -> saved temp/catch_debug/{name}_*.png", "TXT")


def _save_set(prefix, frames, keep=None):
    """Write three frames to temp/catch_debug/<prefix><stamp>_<i>.png and keep
    only the newest DEBUG_KEEP files of that prefix (the folder reached 219 MB
    in a day; `keep` overrides it for one prefix). Returns the set name, or "" on a write error."""
    try:
        out = s.TEMP_DIR / "catch_debug"
        out.mkdir(parents=True, exist_ok=True)
        name = prefix + time.strftime("%Y%m%d_%H%M%S")
        for i, img in enumerate(frames):
            cv2.imwrite(str(out / f"{name}_{i}.png"), img)
        mine = sorted((f for f in out.glob(f"{prefix}2*.png")), key=lambda f: f.name)
        for old in mine[:-(keep or DEBUG_KEEP)]:
            old.unlink()
        return name
    except OSError:
        return ""


RAINBOW_GREEN_BUCKET = 3     # hue 45-60 of the 12 rainbow_burst buckets
RAINBOW_GREEN_MIN = 3000     # px; rainbow frames 5600+, floor 40 / Founders crates 700 or less


def rainbow_burst(img, roi=BURST_ROI):
    """(found, saturated px, active hue buckets, hue entropy) with the
    Rainbow-Floor Bombs thresholds (sat 180, val 150, 40000 px, 5 of 12
    buckets with 200 px, entropy 1.5). Floor sweep 2026-12-03: no floor 1-44
    is rainbow by itself; it fires on a brief diagonal shower of rainbow
    stars (one frame, then gone), seen on floors 16, 17 and 27.

    Also needs RAINBOW_GREEN_MIN px in the green bucket (hue 45-60): every
    rainbow star has a pure green stripe (5600+ px on all 400+ saved rainbow
    frames, 2026-12-05), while floor 40's flower ores are yellow-green (hue
    30-45) and a Founders crate's parachute is blue and orange (both 700 px
    or less). Floor 40 alone is already near the thresholds (6 buckets,
    entropy 1.2-1.4); a Founders crate on it read as rainbow (7 buckets,
    entropy 1.8), so two Grainbow runs chased it for 60 s (05:05, 08:44).

    A Galactic Rainbow floor is a rainbow floor too (owner 2026-12-28), but
    its stars have no green stripe: galactic_burst() finds it."""
    x1, y1, x2, y2 = roi
    hsv = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    mask = (hsv[..., 1] >= 180) & (hsv[..., 2] >= 150)
    counts, _ = np.histogram(hsv[..., 0][mask], bins=np.linspace(0, 180, 13))
    total = int(counts.sum())
    active = int((counts >= 200).sum())
    entropy = 0.0
    if total:
        p = counts[counts > 0] / total
        entropy = float(-(p * np.log2(p)).sum())
    found = total >= 40000 and active >= 5 and entropy >= 1.5 and counts[RAINBOW_GREEN_BUCKET] >= RAINBOW_GREEN_MIN
    found = found or galactic_burst(img, roi)[0]
    return bool(found), total, active, round(entropy, 2)


def rainbow_detect(frame):
    """Watcher check (features/watch_list.py): judge the three newest
    published frames. Fewer than three frames, a frame off the mine or more
    than RAINBOW_RECENT_S between the first and last leave the state as it is.
    All three rainbow start or keep the rainbow time; otherwise it ends.
    Logs/saves a shower and returns a short hit text when rainbow shows."""
    global _burst_saved, _rainbow_since, _rainbow_reported
    from core import frames as frame_store
    recent = frame_store.recent(3)
    if len(recent) < 3:
        return None
    if any(not f.on_mine for f in recent):
        return None
    if recent[-1].ts - recent[0].ts > RAINBOW_RECENT_S:
        return None
    imgs = [f.img for f in recent]
    results = [rainbow_burst(img) for img in imgs]
    hits = [r for r in results if r[0]]
    # A rainbow floor (Grainbow research) should stay rainbow; the shower
    # lasts a frame or two. Track how long every frame has been rainbow.
    started = _rainbow_since is None and len(hits) == len(imgs)
    if len(hits) == len(imgs):
        if started:
            _rainbow_since = float(recent[0].ts)
        lasting = time.time() - _rainbow_since
        if lasting >= RAINBOW_FLOOR_S and not _rainbow_reported:
            _rainbow_reported = True
            name = _save_set("rainbowfloor_", imgs)
            bot_log(f"[CATCH] rainbow for {lasting:.0f}s: a rainbow floor? -> saved "
                    f"temp/catch_debug/{name}_*.png", "TXT")
    else:
        _rainbow_since, _rainbow_reported = None, False
    if not hits:
        return None
    _found, total, active, entropy = hits[0]
    if time.time() - _burst_saved >= SUPER_EVERY_S:
        _burst_saved = time.time()
        name = _save_set("rainbow_", imgs)
        bot_log(f"[CATCH] rainbow burst on the mine (sat_px {total}, buckets {active}, "
                f"entropy {entropy}) -> saved temp/catch_debug/{name}_*.png", "TXT")
    else:
        bot_log(f"[CATCH] rainbow burst on the mine (sat_px {total}, buckets {active}, entropy {entropy})", "FULL")
    return "rainbow start" if started else "rainbow burst"


def rainbow_lasting():
    """Seconds the newest three frames have been rainbow (0 when not now)."""
    return 0.0 if _rainbow_since is None else time.time() - _rainbow_since


def galactic_burst(img, roi=BURST_ROI):
    """(found, crimson px, teal px): does this mine frame show a Galactic
    Rainbow floor? Its backdrop has solid crimson, yellow and teal stars at a
    fixed place on the screen, not the striped stars of a plain rainbow.
    rainbow_burst() counts these floors as rainbow through this check.

    Both colours are needed. 12,700 saved frames, 2026-12-28: galactic floors
    in three biomes 21000+ crimson and 4400+ teal (13948 / 4936 while fading
    in or out); the nearest other frame 7586 / 1340. Alone each is common:
    golden rainbow floors reach 11757 crimson (teal 0), gold screens 15171
    teal (crimson 148). The violet rings around ore nodes are no sign of it:
    plain floors have them too. The overlay pulses, so the saturation limits
    stay well below its colours."""
    x1, y1, x2, y2 = roi
    hsv = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    crimson = cv2.countNonZero(cv2.inRange(hsv, (168, 150, 190), (179, 255, 255)))
    teal = cv2.countNonZero(cv2.inRange(hsv, (76, 100, 140), (89, 255, 255)))
    return crimson >= GALACTIC_CRIMSON_MIN and teal >= GALACTIC_TEAL_MIN, crimson, teal


def galactic_detect(frame):
    """Watcher check, every mine frame: "galactic rainbow floor" once when a
    floor starts, else None. Only records, logs and saves the first frame;
    a workflow can name the watcher in its triggers. Two galactic floors
    within GALACTIC_GAP_S of each other count as one. Frames off the mine do
    not get here, so a longer menu visit ends the floor too: coming back to
    the same one hits again, which beats missing a new one."""
    global _galactic_since, _galactic_seen
    found, crimson, teal = galactic_burst(frame.img)
    if _galactic_since is not None and frame.ts - _galactic_seen > GALACTIC_GAP_S:
        bot_log(f"[CATCH] galactic rainbow floor over after {_galactic_seen - _galactic_since:.1f}s", "TXT")
        _galactic_since = None
    if not found:
        return None
    _galactic_seen = frame.ts
    if _galactic_since is not None:
        return None
    _galactic_since = frame.ts
    name = _save_set("galactic_", [frame.img], keep=GALACTIC_KEEP)
    bot_log(f"[CATCH] galactic rainbow floor (crimson {crimson} px, teal {teal} px)"
            + (f" -> saved temp/catch_debug/{name}_0.png" if name else ""), "TXT")
    return "galactic rainbow floor"


def galactic_lasting():
    """Seconds the floor has been galactic, as of the newest mine frame that
    showed it (at least 0.001 while one is on); 0 when not on one."""
    return 0.0 if _galactic_since is None else max(0.001, _galactic_seen - _galactic_since)


def _rim(img, x, y, rim=SUPER_RIM):
    """(violet rim pixels, their centre) within rim["radius"] of (x, y)."""
    r = rim["radius"]
    x0, y0 = max(0, x - r), max(0, y - r)
    crop = img[y0:y + r, x0:x + r]
    if crop.size == 0:
        return 0, None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    ys, xs = np.nonzero((h >= rim["hue"][0]) & (h < rim["hue"][1]) & (s >= rim["sat"]) & (v >= rim["val"]))
    if not len(xs):
        return 0, None
    return int(len(xs)), (x0 + float(xs.mean()), y0 + float(ys.mean()))


def super_targets(frames, lead=LEAD, exclude=(), times=None, detail=False):
    """Super stars in three frames: SUPER_STAR movers whose violet rim
    (SUPER_RIM) shows around the predicted position in every frame and moves
    at least SUPER_RIM["move_px"] from frame 0 to frame 2 (2026-12-06 06:20: an
    ice-floor rock swapped into a static violet-rimmed flower)."""
    found = moving_targets(frames, SUPER_STAR, lead=lead, exclude=exclude, times=times, detail=True)
    ts = list(times) if times else [0.0, DT, 2 * DT]
    out = []
    for t in found:
        at = [(int(t["px"] - t["vx"] * (ts[2] - ti)), int(t["py"] - t["vy"] * (ts[2] - ti))) for ti in ts]
        rims = [_rim(img, x, y) for img, (x, y) in zip(frames, at)]
        if any(n < SUPER_RIM["min_px"] for n, _c in rims):
            continue
        (ax, ay), (bx, by) = rims[0][1], rims[2][1]
        if ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5 < SUPER_RIM["move_px"]:
            continue
        out.append(dict(t, kind="super") if detail else (t["x"], t["y"]))
    return out


def log_super_candidates(exclude=()):
    """Loose super-star logger (owner 2026-12-03: super stars, the most
    valuable stars, are never caught; nobody documents their look; the
    wiki's currency icon is pale blue with a violet rim). Runs the SUPER spec
    (any bright colour but gold, star-sized, steady drift) on the frames of
    the last observe(); logs candidates with their hue and saves the frames
    as temp/catch_debug/super_* at most every SUPER_EVERY_S. No tap. Returns
    the candidates."""
    global _super_saved
    if _last is None:
        return []
    frames, stamps = _last
    found = moving_targets(frames, SUPER, lead=0.0, exclude=exclude, times=stamps)
    if not found or time.time() - _super_saved < SUPER_EVERY_S:
        return found
    _super_saved = time.time()
    hsv = cv2.cvtColor(frames[2], cv2.COLOR_BGR2HSV)
    hues = [int(hsv[max(0, y - 6):y + 6, max(0, x - 6):x + 6, 0].mean()) for x, y in found]
    name = _save_set("super_", frames)
    bot_log(f"[CATCH] super-star candidate(s) at {found}, hue {hues} -> saved temp/catch_debug/{name}_*.png", "TXT")
    return found


def super_star_detect(frame):
    """Watcher check: the super-star logger on the last star set; a short hit
    when a candidate is on the mine (no trigger names it)."""
    found = log_super_candidates(exclude=STAR_EXCLUDE)
    if not found:
        return None
    x, y = found[0]
    return f"super star at ({x:.0f}, {y:.0f})"
