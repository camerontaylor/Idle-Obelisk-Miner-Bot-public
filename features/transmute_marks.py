# features/transmute_marks.py - on-rock Transmuter marks on one frame
"""Is the current rock set Transmuter-marked? A pure function of one frame
(no capture, no state), used by the inverted hold's "press on mark" timing
(features/transmute_hold.py, TRANSMUTE_HOLD_HAND_TIMING mark) and by the CLI
tools/mark_detector.py. Ported from feat/tick-recorder 55ca658.

A Transmuter mark shows as a small rainbow bomb icon at the upper left of a
rock (with a number beside it); marks stack (a rock marked twice shows two
icons). The icons carry strongly saturated blue and pink, which neither the
rocks (copper, grey) nor the lava cracks (yellow, orange) have, so the
detector counts saturated blue blobs in the rock field.

Calibration (floor 2, 2026-12-12, tests/data/mark_detector):
  fresh unmarked set      ~1 blob (a fixed background speck)
  every rock marked once  ~20 blobs
  every rock marked twice ~32 blobs
MARKED_MIN (10) sits between the fresh set and a set marked once. It is a
game fact of this detector, not a user setting; recalibrate it here (with the
test frames) if the field or the icons change.

Zone-aware (coordinator 2026-12-12): calibrated for the Stone zone only
(floors 1-8, features/ore_map.VEIN_ZONES; the frames are floor 2). Outside it
the rock art differs: on Jungle (floor 66) the automator saw every frame
counted unmarked although marks were visible, and zones with saturated-blue
rock art (e.g. Deepsea / ice) may show false marks. So `mark_state` answers
"unknown" on any floor outside CALIBRATED_ZONES and on an unknown floor, and
the inverted hold's worker then uses interval timing
(TRANSMUTE_HOLD_HAND_EVERY_MS as the fixed gap, tag
"@interval(uncalibrated)") instead of press on mark. The same answer guards
any future "tap when unmarked" variant, which would otherwise tap on every
frame there. Calibrating more zones needs capture sessions on those floors
(frames, thresholds and tests per zone): later work.
"""
import cv2
import numpy as np

ROI = (110, 180, 770, 1040)       # rock field on a 900x1600 frame (left HUD and bomb panel excluded)
HUE = (95, 130)                   # OpenCV hue: blue
SAT_MIN, VAL_MIN = 150, 150
AREA = (6, 400)                   # blob area in pixels
MARKED_MIN = 10                   # >= 10 blobs: the set carries Transmuter marks
TWICE_MIN = 28                    # >= 28 blobs: marked twice


def count_marks(img, roi=ROI):
    """Saturated blue blobs in the rock field (see the module docstring).
    A full 900x1600 frame is cropped to `roi`; any other size is taken as
    the field itself. None counts 0."""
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
    """"twice" | "marked" | "unmarked" for a blob count."""
    return "twice" if count >= TWICE_MIN else "marked" if count >= MARKED_MIN else "unmarked"


def marked(count):
    """The set carries Transmuter marks (count >= MARKED_MIN)."""
    return count >= MARKED_MIN


CALIBRATED_ZONES = ("stone",)     # features/ore_map.VEIN_ZONES names with a calibration above


def zone_of(floor):
    """The vein zone of a floor ("stone", "jungle", ...), or None."""
    if floor is None:
        return None
    from features import ore_map
    try:
        floor = int(floor)
    except (TypeError, ValueError):
        return None
    for zone, (first, last) in ore_map.VEIN_ZONES.items():
        if first <= floor <= last:
            return zone
    return None


def calibrated(floor):
    """The detector is calibrated for this read floor's zone."""
    return zone_of(floor) in CALIBRATED_ZONES


def mark_state(img, floor):
    """"marked" | "unmarked" | "unknown" for the press frame on this read
    floor: "unknown" on an uncalibrated zone or an unknown floor (the count
    there means nothing), else the count against MARKED_MIN."""
    if not calibrated(floor):
        return "unknown"
    return "marked" if marked(count_marks(img)) else "unmarked"


# --- Zone-independent detector: the bomb icons (2026-12-28) ---
#
# Every bomb that marks a rock puts its own small icon at the rock's upper left;
# the icons stack downwards (gold, Plenty, Transmuter). They are fixed pixel art
# drawn without blending, so a few exact palette colours close together name the
# icon, whatever the rock art or the floor. The rarest colour is looked for
# first: a field without marks costs one colour test.
#
# This replaces count_labels (2026-12-16), which took any white value label with
# blue and pink pixels below it. Plenty's icon has both, so Plenty hits counted
# as Transmuter marks, and the four-digit notation ("37.69e21") splits the label,
# so real marks were missed (floor 84: 9 for a set only Plenty had marked, 2 for
# a set with the Transmuter icon on 12 rocks).
ICON_ROI = (125, 180, 715, 1000)     # rock field without the left HUD edge, right counters and bomb panel
ICON_TOL = 6                         # per channel; PNG and gRPC frames carry the same colours
ICON_REACH = 16                      # px around the key colour's centre that hold the rest of the icon
ICONS_MARKED_MIN = 3                 # >= 3 icons: the set carries Transmuter marks
ICON_KEY = (132, 141, 246)           # BGR: salmon, on no other bomb's icon
ICON_NEAR = (((167, 236, 179), 1), ((97, 158, 61), 4), ((223, 135, 67), 3))   # and least pixels around it


def _colour(field, bgr):
    return cv2.inRange(field, tuple(max(0, c - ICON_TOL) for c in bgr), tuple(min(255, c + ICON_TOL) for c in bgr))


def icon_points(img, roi=ICON_ROI):
    """[(x, y)] of the Transmuter icons on the rocks, in field coordinates. A full
    900x1600 BGR frame is cropped to `roi`; any other size is taken as the
    field itself. None gives []."""
    if img is None:
        return []
    if roi is not None and img.shape[:2] == (1600, 900):
        x1, y1, x2, y2 = roi
        img = img[y1:y2, x1:x2]
    mask = _colour(img, ICON_KEY)
    if not cv2.countNonZero(mask):
        return []
    n, _labels, _stats, centres = cv2.connectedComponentsWithStats(cv2.dilate(mask, np.ones((5, 5), np.uint8)), 8)
    near = [(_colour(img, colour), least) for colour, least in ICON_NEAR]
    out = []
    for cx, cy in centres[1:n]:
        x, y = int(cx), int(cy)
        if any(abs(x - px) < ICON_REACH and abs(y - py) < ICON_REACH for px, py in out):
            continue                     # another spot of the same icon
        box = np.s_[max(0, y - ICON_REACH):y + ICON_REACH + 1, max(0, x - ICON_REACH):x + ICON_REACH + 1]
        if all(cv2.countNonZero(m[box]) >= least for m, least in near):
            out.append((x, y))
    return out


def count_icons(img, roi=ICON_ROI):
    """Rocks that carry the Transmuter icon (any zone; see above)."""
    return len(icon_points(img, roi))


def icons_marked(count):
    """The set carries Transmuter marks (count_icons >= ICONS_MARKED_MIN)."""
    return count >= ICONS_MARKED_MIN
