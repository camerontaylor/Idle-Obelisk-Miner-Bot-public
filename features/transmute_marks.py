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


# --- Zone-independent detector: the Transmuter value labels (2026-12-16) ---
#
# The blob count above is calibrated for Stone only. Every Transmuter mark also
# puts a value label above its rock ("25", "33.9e9", "1.61e15"): near-white
# glyphs with a dark one-pixel drop shadow, and the mark icon (saturated blue
# and pink/maroon) under the label's left end. Neither depends on the rock art
# or the floor background, so counting labels that have the icon under them works on
# every zone tried (tests/data/mark_detector: Stone, Jungle flowers and robot
# heads, Valley ice; also checked on desert and lava screenshots). Unmarked
# sets score 0, marked sets 9-16 (one per visible marked rock, a label under
# the floor banner is lost). The icon check rejects the floor banner and the
# Modifiers strip; menus with bomb icons beside white numbers (the stats
# panel) do score, so callers score mine frames only.
LABEL_ROI = (125, 180, 715, 1000)    # rock field without the left HUD edge, right counters and bomb panel
LABEL_WHITE_MIN, LABEL_WHITE_SPREAD = 200, 30   # glyph: every channel >= 200, channels within 30
LABEL_SHADOW_MAX = 70                # shadow pixel (below / right / diagonal): max channel <= 70
LABEL_GLUE = (15, 3)                 # dilation that joins the glyphs of one label ("1" + ".61e15")
LABEL_W, LABEL_H, LABEL_PX_MIN = (8, 120), (8, 28), 15
ICON_BOX = (-36, 22, 0, 20)          # icon search below the box: x-36..x+22, y+h..y+h+20 (starting
                                     # higher accepts the Modifiers gem beside "20%")
ICON_SAT_MIN, ICON_VAL_MIN, ICON_PX_MIN = 110, 90, 3   # the icon's maroon is V ~119
LABELS_MARKED_MIN = 3                # >= 3 labels: the set carries Transmuter marks


def _label_mask(field):
    px = field.astype(np.int16)
    lo, hi = px.min(axis=2), px.max(axis=2)
    white = (lo >= LABEL_WHITE_MIN) & (hi - lo <= LABEL_WHITE_SPREAD)
    dark = hi <= LABEL_SHADOW_MAX
    shadow = np.zeros_like(white)
    shadow[:-1, :] |= dark[1:, :]
    shadow[:, :-1] |= dark[:, 1:]
    shadow[:-1, :-1] |= dark[1:, 1:]
    return (white & shadow).astype(np.uint8)


def _has_icon(field, x, y, h):
    """The Transmuter icon (saturated blue and pink/red) under the label's left end."""
    height, width = field.shape[:2]
    dx0, dx1, dy0, dy1 = ICON_BOX
    box = field[max(0, y + h + dy0):min(height, y + h + dy1), max(0, x + dx0):min(width, x + dx1)]
    if box.size == 0:
        return False
    hsv = cv2.cvtColor(box, cv2.COLOR_BGR2HSV)
    hue = hsv[..., 0]
    sat = (hsv[..., 1] >= ICON_SAT_MIN) & (hsv[..., 2] >= ICON_VAL_MIN)
    blue = int((sat & (hue >= 95) & (hue <= 130)).sum())
    pink = int((sat & ((hue >= 140) | (hue <= 8))).sum())
    return blue >= ICON_PX_MIN and pink >= ICON_PX_MIN


def label_boxes(img, roi=LABEL_ROI):
    """[(x, y, w, h)] of the Transmuter value labels in the rock field, in
    field coordinates. A full 900x1600 frame is cropped to `roi`; any other
    size is taken as the field itself. None gives []."""
    if img is None:
        return []
    if roi is not None and img.shape[:2] == (1600, 900):
        x1, y1, x2, y2 = roi
        img = img[y1:y2, x1:x2]
    mask = _label_mask(img)
    glued = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_RECT, LABEL_GLUE))
    n, labels, stats, _c = cv2.connectedComponentsWithStats(glued, 8)
    out = []
    for i in range(1, n):
        x, y, w, h = (int(v) for v in stats[i, :4])
        if not (LABEL_W[0] <= w <= LABEL_W[1] and LABEL_H[0] <= h <= LABEL_H[1]):
            continue
        if int(mask[labels == i].sum()) < LABEL_PX_MIN:
            continue
        if _has_icon(img, x, y, h):
            out.append((x, y, w, h))
    # one label split into two components ("1" beside "1.61e15"): keep the wider box
    out.sort(key=lambda b: -b[2])
    kept = []
    for x, y, w, h in out:
        if not any(x < kx + kw and kx < x + w and y < ky + kh and ky < y + h for kx, ky, kw, kh in kept):
            kept.append((x, y, w, h))
    return sorted(kept, key=lambda b: (b[1], b[0]))


def count_labels(img, roi=LABEL_ROI):
    """Transmuter value labels on the rock field (any zone; see above)."""
    return len(label_boxes(img, roi))


def labels_marked(count):
    """The set carries Transmuter marks (count_labels >= LABELS_MARKED_MIN)."""
    return count >= LABELS_MARKED_MIN
