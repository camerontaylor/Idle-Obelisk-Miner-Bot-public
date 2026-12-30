# features/floor_panel.py - what a Floor Select frame shows: floors, world tabs and the star signs
"""Moved out of features/floors.py as they were (docs/SIMPLIFY_PLAN.md S7): the
pure readers of the Floor Select panel and of the HUD's floor arrows. Each
takes a frame and returns what it shows; none of them taps, waits or
remembers. The wait for a drawn panel (`settled_sign_frame`) and the visits
that open the panel and keep what was read (`_read_max_floor`,
`refresh_sign_floors`) stay in features/floors.py.
"""
import cv2
import numpy as np
from game.zones import world_offset
from features.floor_base import HUD_ROI, _found


HUD_DOWN = "workflows/hud/floor_down_arrow_tpl.png"      # only while a deeper floor exists
WORLD1_TAB = (582, 134)
WORLD2_TAB = (658, 134)
WORLD3_TAB = (734, 134)            # 2026-12-20 frame: tab "3" at (733, 131)
WORLD_TABS = (WORLD1_TAB, WORLD2_TAB, WORLD3_TAB)
FLOOR_ROW0_Y, FLOOR_PITCH, FLOOR_ROWS = 186.0, 51.5, 21
FLOOR_X = (341, 691)             # odd floors left, even floors right
SIGN_X = ((190, 290), (745, 845))


def deepest_floor(gray):
    return not _found(gray, HUD_DOWN, HUD_ROI, 0.85)["found"]


def sign_floors(img_bgr):
    """Floors with a zodiac icon on the open World 1 floor panel."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    teal = (np.abs(b - 128) <= 20) & (np.abs(g - 128) <= 20) & (r <= 40)
    floors = []
    for col, (x1, x2) in enumerate(SIGN_X):
        for row in range(FLOOR_ROWS):
            y = int(round(FLOOR_ROW0_Y + row * FLOOR_PITCH))
            if int(teal[y - 25:y + 25, x1:x2].sum()) >= 150:
                floors.append(2 * row + 1 + col)
    return sorted(floors)


def sign_map(img_bgr, offset=0, unknown=None):
    """{floor + offset: sign name or None} for the zodiac icons on the open
    floor panel tab (features/zodiac.py reads the glyph). `unknown` (a list)
    collects the floors whose glyph has no labelled crop; their crops are kept
    for labelling."""
    from features import zodiac
    mask = zodiac.teal_mask(img_bgr)
    out = {}
    for col, (x1, x2) in enumerate(SIGN_X):
        for row in range(FLOOR_ROWS):
            y = int(round(FLOOR_ROW0_Y + row * FLOOR_PITCH))
            crop = zodiac.icon(img_bgr, x1, x2, y, mask)
            if crop is None:
                continue
            floor = 2 * row + 1 + col + offset
            name, _score = zodiac.classify(crop)
            out[floor] = name
            if name is None:
                zodiac.save_unknown(crop, floor)
                if unknown is not None:
                    unknown.append(floor)
    return out


# The floor panel's tab content animates in: the tab button turns green (and
# `_show_tab` returns) before the list has finished drawing. On such a frame
# another element overlaps a sign box, a box is clipped to a sliver, or a box
# is missing altogether. Live 2026-12-25: 10 of 43 sign reads had unread
# glyphs, the overlaid ones scoring 0.61-0.76 against the right sign where a
# settled glyph scores >= 0.97, and two of those reads listed 13 star floors
# instead of 14. The Currencies panel behaves the same way and already waits
# for a settled frame (features/currency_panel.py settled_frame).
SIGN_SCAN_Y = (int(FLOOR_ROW0_Y) - 25, int(FLOOR_ROW0_Y + FLOOR_ROWS * FLOOR_PITCH) + 25)
SIGN_SETTLE_S = 1.0        # at most; then the last frame is read as before
SIGN_SETTLE_STEP_S = 0.12


def sign_columns_same(a, b):
    """True when two frames draw the sign columns identically (the strips the
    zodiac boxes live in, not the whole panel: the zone banners next to them
    hold animated artwork)."""
    if a is None or b is None or a.shape != b.shape:
        return False
    y1, y2 = SIGN_SCAN_Y
    return all(np.array_equal(a[y1:y2, x1:x2], b[y1:y2, x1:x2]) for x1, x2 in SIGN_X)


def _blobs(mask, roi, w=(60, 130), h=(30, 50), area=1500):
    x1, y1, x2, y2 = roi
    sub = np.zeros(mask.shape, np.uint8)
    sub[y1:y2, x1:x2] = mask[y1:y2, x1:x2]
    count, _l, stats, cents = cv2.connectedComponentsWithStats(sub, 8)
    return [(int(cents[i][0]), int(cents[i][1])) for i in range(1, count)
            if w[0] <= stats[i][2] <= w[1] and h[0] <= stats[i][3] <= h[1] and stats[i][4] >= area]


def panel_deepest(img_bgr):
    """On the open floor panel: True when the current floor (green button)
    is the last floor of the last unlocked world tab, False when not, None
    when the current floor is not on the shown tab."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    red = ((r > 130) & (r > g + 70) & (r > b + 70)).astype(np.uint8)
    dark = ((r < 60) & (g < 40) & (b < 30) & (r > b)).astype(np.uint8)  # locked tabs (11, 8, 42 BGR)
    tabs_roi = (540, 115, 860, 155)
    sel = _blobs(green, tabs_roi, w=(25, 70), h=(25, 45), area=500)
    open_tabs = _blobs(red, tabs_roi, w=(25, 70), h=(25, 45), area=500) + sel
    if not sel:
        return None
    grid = (280, 160, 780, 1270)
    current = _blobs(green, grid)
    buttons = _blobs(red, grid) + current
    if not current:
        return None
    last = max(buttons, key=lambda p: (p[1] // 20, p[0]))
    return sel[0][0] >= max(x for x, _y in open_tabs) and current[0] == last


def tab_open(img_bgr, world):
    """On the open floor panel: the `world` tab is unlocked (a red or green
    tab button; a locked tab is near-black)."""
    if world < 1 or world > len(WORLD_TABS):
        return False
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    red = ((r > 130) & (r > g + 70) & (r > b + 70)).astype(np.uint8)
    tabs_roi = (540, 115, 860, 155)
    x = WORLD_TABS[world - 1][0]
    return any(abs(cx - x) <= 20 for cx, _cy in
               _blobs(red, tabs_roi, w=(25, 70), h=(25, 45), area=500)
               + _blobs(green, tabs_roi, w=(25, 70), h=(25, 45), area=500))


def world_has_floors(img_bgr):
    """On the open floor panel: the shown world tab has floor buttons (False
    on a locked world: "Clear Floor 42 To Proceed")."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    red = ((r > 130) & (r > g + 70) & (r > b + 70)).astype(np.uint8)
    grid = (280, 160, 780, 1270)
    return bool(_blobs(red, grid) or _blobs(green, grid))


def floor_button(floor):
    row, col = (floor - 1) // 2, (floor - 1) % 2
    return FLOOR_X[col], int(round(FLOOR_ROW0_Y + row * FLOOR_PITCH))


def panel_max_floor(img_bgr):
    """On the open floor panel: the deepest floor reached in this run (the
    panel lists only reached floors), or None when unreadable. A World 2 tab
    adds 42 (World 1 is floors 1-42), a World 3 tab 72 (2026-12-20: the old
    "42 per world" put floor 74 at 86)."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    red = ((r > 130) & (r > g + 70) & (r > b + 70)).astype(np.uint8)
    sel = _blobs(green, (540, 115, 860, 155), w=(25, 70), h=(25, 45), area=500)
    buttons = _blobs(red, (280, 160, 780, 1270)) + _blobs(green, (280, 160, 780, 1270))
    if not sel or not buttons:
        return None
    floors = [2 * int(round((y - FLOOR_ROW0_Y) / FLOOR_PITCH)) + 1 + (1 if x > 500 else 0) for x, y in buttons]
    return max(floors) + world_offset(_tab_world(sel[0][0]))


def panel_current_floor(img_bgr):
    """On the open floor panel: the current floor (green button) on the
    shown world tab, or None when it is on another tab."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    sel = _blobs(green, (540, 115, 860, 155), w=(25, 70), h=(25, 45), area=500)
    current = _blobs(green, (280, 160, 780, 1270))
    if not sel or not current:
        return None
    x, y = current[0]
    floor = 2 * int(round((y - FLOOR_ROW0_Y) / FLOOR_PITCH)) + 1 + (1 if x > 500 else 0)
    return floor + world_offset(_tab_world(sel[0][0]))


def panel_world(img_bgr):
    """On the open floor panel: the world of the shown tab (1, 2 or 3), or None
    when the tab selection is unreadable. Same formula as panel_max_floor."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    sel = _blobs(green, (540, 115, 860, 155), w=(25, 70), h=(25, 45), area=500)
    if not sel:
        return None
    return _tab_world(sel[0][0])


def _tab_world(x):
    """The world of the selected (green) tab at x: the tabs are 76 px apart."""
    return 1 + int(round((x - WORLD1_TAB[0]) / float(WORLD2_TAB[0] - WORLD1_TAB[0])))
