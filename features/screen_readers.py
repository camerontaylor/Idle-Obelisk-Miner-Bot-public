# features/screen_readers.py - read pixel-font numbers and the floor Auto toggle
"""Small readers of game frames shared by workflow steps and watcher features.

Numbers: the game draws text at half resolution and upscales it, so glyph
pixels shift by one between positions. Glyphs are segmented as connected
components of a gray frame and classified by coarse 3x5 ink zones against the
reference variants images/screen_readers/digits/<0-9|slash>_<n>.png. A glyph is
accepted only if its nearest reference is clearly closer than any other
character; any unknown glyph or stray blob (e.g. "1.2k") rejects the whole
number instead of guessing. Used by features/skill_tree.py (points),
features/freebies.py (the banked pack count) and the workflow step
`read_number` (features/workflows.py).

Floor Auto toggle: the HUD button that opens Floor Select
(images/screen_readers/floors/floor_button.png) sits at a fixed place and the
toggle is AUTO_OFFSET_Y below it. Bright green is on, dark red off; an unknown
colour (a menu or popup over it) is None. Used by features/floor_auto.py.
"""
import glob
import os

import cv2
import numpy as np

import config.settings as s
from core.image_io import read_image
from core.vision import find_template

_TPL_DIR = "screen_readers"

# ============================================================
#  Number reading
# ============================================================

_GLYPH_MIN_H, _GLYPH_MAX_H, _GLYPH_MAX_W = 12, 28, 18
_GLYPH_CORE_FRACTION = 0.45  # brightness share above background that counts as ink
_GLYPH_MAX_DIST = 0.7        # correct glyphs measured <= 0.56; misreads ~1.0+
_GLYPH_MAX_RATIO = 0.75      # accept a digit only if clearly nearest; lower = stricter

_glyphs = []   # [(char, zone feature vector)] - several variants per char


def load_templates(img_dir=None) -> int:
    """Load the digit glyphs. Returns the number of distinct characters."""
    global _glyphs
    base = os.path.join(str(img_dir or s.IMG_DIR), _TPL_DIR)
    glyphs = []
    for path in sorted(glob.glob(os.path.join(base, "digits", "*.png"))):
        name = os.path.splitext(os.path.basename(path))[0].split("_")[0]
        img = read_image(path, cv2.IMREAD_GRAYSCALE)
        if img is not None and (name.isdigit() and len(name) == 1 or name == "slash"):
            glyphs.append(("/" if name == "slash" else name, glyph_features(img > 0)))
    _glyphs = glyphs
    return len({char for char, _v in glyphs})


def segment_glyphs(gray_roi):
    """Return glyph masks left to right, or None if the ROI holds a blob that
    is not glyph-sized (e.g. '.' or a suffix). Components touching the ROI
    edge (box borders, icons) are ignored."""
    if gray_roi is None or gray_roi.size == 0:
        return []
    low, high = float(np.percentile(gray_roi, 5)), float(gray_roi.max())
    if high - low < 40:
        return []
    # Relative threshold keeps only the glyph core; the grey drop shadow is
    # excluded consistently (Otsu included it depending on the ROI content).
    binary = gray_roi > low + _GLYPH_CORE_FRACTION * (high - low)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(binary.astype(np.uint8), 8)
    h_roi, w_roi = binary.shape
    parts = []
    for i in range(1, count):
        x, y, w, h, area = stats[i]
        if x == 0 or y == 0 or x + w >= w_roi or y + h >= h_roi:
            continue
        if not (_GLYPH_MIN_H <= h <= _GLYPH_MAX_H) or w > _GLYPH_MAX_W:
            if area >= 4:
                return None
            continue
        parts.append([x, y, x + w, y + h, [i]])
    parts.sort(key=lambda p: p[0])
    merged = []
    for part in parts:  # glyphs made of several components overlap in x
        if merged and part[0] < merged[-1][2]:
            last = merged[-1]
            last[:4] = [min(last[0], part[0]), min(last[1], part[1]),
                        max(last[2], part[2]), max(last[3], part[3])]
            last[4] += part[4]
        else:
            merged.append(part)
    masks = []
    for x1, y1, x2, y2, ids in merged:
        masks.append(np.isin(labels[y1:y2, x1:x2], ids))
    return masks


def glyph_features(mask):
    """Ink share in a 3x5 grid plus aspect ratio; tolerant of 1 px shifts."""
    h, w = mask.shape
    ink = mask.astype(float)
    zones = [ink[round(r * h / 5):round((r + 1) * h / 5), round(c * w / 3):round((c + 1) * w / 3)].mean()
             for r in range(5) for c in range(3)]
    return np.array(zones + [w / h])


def classify_glyph(mask):
    """Return the character, or None unless the nearest reference is clearly
    closer than the nearest reference of any other character."""
    if not _glyphs:
        return None
    vec = glyph_features(mask)
    best = {}
    for char, ref in _glyphs:
        dist = float(np.linalg.norm(vec - ref))
        best[char] = min(dist, best.get(char, dist))
    ranked = sorted(best.items(), key=lambda item: item[1])
    if len(ranked) == 1:
        return ranked[0][0]
    (char, dist), (_other, other_dist) = ranked[0], ranked[1]
    return char if dist <= _GLYPH_MAX_DIST and dist <= _GLYPH_MAX_RATIO * other_dist else None


def read_text(gray, roi):
    """Read digits and '/' inside roi. Returns the string, or None if any
    glyph is unknown or nothing was found."""
    x1, y1, x2, y2 = (max(0, int(v)) for v in roi)
    masks = segment_glyphs(gray[y1:y2, x1:x2])
    if not masks:
        return None
    chars = [classify_glyph(mask) for mask in masks]
    return None if None in chars else "".join(chars)


def parse_int(text):
    return int(text) if text and text.isdigit() else None


# ============================================================
#  Floor Auto toggle (the panel button and the colour below it)
# ============================================================

FLOOR_BUTTON_ROI = (760, 600, 900, 720)   # right-side HUD button that opens the panel
FLOOR_BUTTON_TEMPLATE = f"{_TPL_DIR}/floors/floor_button.png"
AUTO_OFFSET_Y = 209                       # floor Auto toggle below the panel button
_BUTTON_THRESHOLD = 0.8                   # find_template score a button must reach


def find_button(gray, template, roi):
    """find_template at the button threshold: {"found", "cx", "cy", ...}."""
    return find_template(gray, template, roi=roi, threshold=_BUTTON_THRESHOLD)


def patch_kind(img, cx, cy, half_w=30, half_h=8):
    """'green' / 'red' / None for the button colour around (cx, cy)."""
    patch = img[max(0, cy - half_h):cy + half_h, max(0, cx - half_w):cx + half_w].reshape(-1, 3).astype(int)
    if not len(patch):
        return None
    b, g, r = patch[:, 0], patch[:, 1], patch[:, 2]
    if ((g > 140) & (r < 120) & (b < 120)).mean() > 0.5:
        return "green"
    if ((r > 130) & (g < 70) & (b < 80)).mean() > 0.5:
        return "red"
    return None


def auto_kind(img, cx, cy, half_w=26, half_h=15):
    """True (green, on) / False (dark red, off) / None for the floor Auto toggle.
    Off is a dark maroon (median BGR about (8, 4, 41), seen 2026-11-24), far
    darker than the red floor buttons, so it gets its own check."""
    kind = patch_kind(img, cx, cy, half_w=half_w, half_h=half_h)
    if kind == "green":
        return True
    patch = img[max(0, cy - half_h):cy + half_h, max(0, cx - half_w):cx + half_w].reshape(-1, 3).astype(int)
    if kind == "red" or (len(patch) and ((patch[:, 2] >= 25) & (patch[:, 2] > patch[:, 1] + 15)
                                         & (patch[:, 2] > patch[:, 0] + 15)).mean() > 0.5):
        return False
    return None


def floor_auto_state(img, gray):
    """Read the floor Auto toggle on a mine frame: (on: True/False/None, position).

    The toggle's position comes from the Floor Select HUD button above it: the
    whole button is tapped (its label covers the centre), at the button's
    centre plus AUTO_OFFSET_Y. The colour there is read on the colour frame."""
    button = find_button(gray, FLOOR_BUTTON_TEMPLATE, FLOOR_BUTTON_ROI)
    if not button["found"]:
        return None, None
    pos = (button["cx"], button["cy"] + AUTO_OFFSET_Y)
    return auto_kind(img, *pos), pos
