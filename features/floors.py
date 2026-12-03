# features/floors.py - floor-aware helpers: Exp Bomb auto-fire and star floors
"""Two owner requests (2026-12-03), run as workflow steps under the action
lock (features/workflows.py: `exp_autofire`, `star_floor`):

Exp Bomb auto-fire
    Only worth it on the deepest floor (most exp per rock), i.e. in the last
    stretch of a run when floors no longer advance and only levels are left.
    After a prestige every floor must be cleared again, so the HUD's counter
    box (shown instead of the down arrow until the floor is cleared) does not
    mean "deepest". A down arrow does mean "not deepest"; otherwise the floor
    panel decides: it opens on the current world, and the deepest floor is the
    green (current) button being the last floor of the last unlocked world
    tab (checked at most every PANEL_RECHECK_S). So: deepest ->
    Exp Bomb in the auto-fire slot with auto-fire on (green Stop); not deepest
    (after a prestige, on a contract or star floor) -> auto-fire off (red
    Auto). The slot takes the selected bomb while auto-fire is off.

Star floors
    While the Auto-catch buff (star icon in the left buff column) runs, move
    to a World 1 floor with a zodiac sign (teal icon beside the floor in the
    floor panel) and stay: the buff catches the falling sign stars. The floor
    Auto guard is suspended meanwhile (`state.star_floor_active`); when the
    buff ends the guard switches Auto back on and the miner descends again.
"""
import time

import cv2
import numpy as np

import config.app_state as state
from core.file_logger import bot_log
from core.vision import find_template

HUD_UP = "workflows/hud/floor_up_arrow_tpl.png"          # visible whenever the mine HUD is
HUD_DOWN = "workflows/hud/floor_down_arrow_tpl.png"      # only while a deeper floor exists
HUD_ROI = (760, 640, 900, 900)
TELESCOPE = "workflows/hud/star_floor_telescope_tpl.png"  # HUD box on a zodiac floor
TELESCOPE_ROI = (0, 480, 140, 620)
AUTOCATCH = "workflows/hud/autocatch_buff_tpl.png"
AUTOCATCH_ROI = (0, 480, 150, 1000)
PANEL_BUTTON = (840, 660)        # opens Floor Select
PANEL_TITLE = "workflows/hud/floor_select_title_tpl.png"
PANEL_TITLE_ROI = (60, 100, 400, 170)
WORLD1_TAB = (582, 134)
PANEL_CLOSE = (450, 1296)
FLOOR_ROW0_Y, FLOOR_PITCH, FLOOR_ROWS = 186.0, 51.5, 21
FLOOR_X = (341, 691)             # odd floors left, even floors right
SIGN_X = ((190, 290), (745, 845))

BOMB_CLOSED = "workflows/bomb_interface/bombinterface_closed_tpl.png"
BOMB_OPENED = "workflows/bomb_interface/bombinterface_opened_tpl.png"
BOMB_TOGGLE_ROI = (740, 1206, 893, 1469)
EXP_BOMB = "workflows/bomb_interface/exp_bomb_tpl.png"
BOMB_ROI = (100, 1080, 740, 1290)
AF_STOP = "workflows/bomb_interface/autofire_stop_tpl.png"
AF_AUTO = "workflows/bomb_interface/autofire_auto_tpl.png"
AF_ROI = (60, 1040, 200, 1110)
AF_SLOT_EXP = "workflows/bomb_interface/autofire_slot_exp_tpl.png"
AF_SLOT_ROI = (60, 970, 160, 1050)

_exp_applied = None    # last auto-fire state this bot set (None = unknown)
_panel_checked = 0.0   # when the floor panel last said "not deepest"
PANEL_RECHECK_S = 120.0
_buff_misses = 0


def reset_after_prestige():
    """A prestige puts the miner back on floor 1: re-evaluate everything."""
    global _exp_applied, _panel_checked
    _exp_applied = None
    _panel_checked = 0.0


def _found(gray, tpl, roi, thr):
    return find_template(gray, tpl, roi=roi, threshold=thr)


def on_mine(gray):
    return _found(gray, HUD_UP, HUD_ROI, 0.85)["found"]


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


def floor_button(floor):
    row, col = (floor - 1) // 2, (floor - 1) % 2
    return FLOOR_X[col], int(round(FLOOR_ROW0_Y + row * FLOOR_PITCH))


def manage_exp_autofire(screen, tap, sleep, log):
    """One check; returns a short result. `screen()` -> fresh BGR frame."""
    global _exp_applied
    img = screen()
    if img is None:
        return "no screenshot"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if not on_mine(gray):
        return "skip (mine HUD not visible)"
    global _panel_checked
    if getattr(state, "star_floor_active", False) or not deepest_floor(gray):
        want = False  # a deeper floor is open, or we sit on a star floor
    elif _exp_applied is True:
        want = True   # still no down arrow: still on the deepest floor
    elif time.time() - _panel_checked < PANEL_RECHECK_S:
        return "not the deepest floor (panel checked recently)"
    else:
        tap(*PANEL_BUTTON)
        sleep(1.2)
        panel = screen()
        title = panel is not None and _found(cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY), PANEL_TITLE,
                                              PANEL_TITLE_ROI, 0.85)["found"]
        deepest = panel_deepest(panel) if title else None
        if title:
            tap(*PANEL_CLOSE)
            sleep(0.6)
        if deepest is None:
            return "floor panel unreadable"
        if not deepest:
            _panel_checked = time.time()
        want = deepest
        img = screen()
        if img is None:
            return "no screenshot"
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if want == _exp_applied:
        return "unchanged"
    opened = False
    closed = _found(gray, BOMB_CLOSED, BOMB_TOGGLE_ROI, 0.85)
    if closed["found"]:
        tap(closed["cx"], closed["cy"])
        sleep(1.0)
        opened = True
    try:
        img = screen()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
        if gray is None or not _found(gray, EXP_BOMB, BOMB_ROI, 0.85)["found"]:
            return "bomb panel not visible"
        stop = _found(gray, AF_STOP, AF_ROI, 0.85)
        exp_in_slot = _found(gray, AF_SLOT_EXP, AF_SLOT_ROI, 0.75)["found"]
        if want and stop["found"] and exp_in_slot:
            _exp_applied = True
            return "Exp Bomb auto-fire already on"
        if not want and not stop["found"]:
            _exp_applied = False
            return "auto-fire already off"
        if stop["found"]:  # turn it off first (also when another bomb is in the slot)
            tap(stop["cx"], stop["cy"])
            sleep(0.7)
        if want:
            exp = _found(gray, EXP_BOMB, BOMB_ROI, 0.85)
            tap(exp["cx"], exp["cy"])
            sleep(0.6)
            img = screen()
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            auto = _found(gray, AF_AUTO, AF_ROI, 0.85)
            if not auto["found"]:
                return "Auto button not found"
            tap(auto["cx"], auto["cy"])
            sleep(0.7)
        img = screen()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        now_on = _found(gray, AF_STOP, AF_ROI, 0.85)["found"]
        if now_on == want:
            _exp_applied = want
            log(f"[FLOORS] Exp Bomb auto-fire {'ON (deepest floor)' if want else 'OFF (not on the deepest floor)'}")
            return "switched on" if want else "switched off"
        return "switch not confirmed"
    finally:
        if opened:
            img = screen()
            if img is not None:
                m = _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), BOMB_OPENED, BOMB_TOGGLE_ROI, 0.85)
                if m["found"]:
                    tap(m["cx"], m["cy"])
                    sleep(0.4)


def manage_star_floor(screen, tap, sleep, log):
    """One check; returns a short result."""
    global _buff_misses
    img = screen()
    if img is None:
        return "no screenshot"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if not on_mine(gray):
        return "skip (mine HUD not visible)"
    buff = _found(gray, AUTOCATCH, AUTOCATCH_ROI, 0.74)["found"]
    on_sign = _found(gray, TELESCOPE, TELESCOPE_ROI, 0.85)["found"]
    active = getattr(state, "star_floor_active", False)
    if not buff:
        _buff_misses += 1
        # A notice banner can hide the buff column for a moment: two misses.
        if active and _buff_misses >= 2:
            state.star_floor_active = False
            log("[FLOORS] Auto-catch ended -> leaving the star floor to the floor Auto guard")
            return "buff ended"
        return "no Auto-catch buff"
    _buff_misses = 0
    if on_sign:
        if not active:
            state.star_floor_active = True
            log("[FLOORS] Auto-catch running on a star floor -> staying")
        return "on a star floor"
    tap(*PANEL_BUTTON)
    sleep(1.2)
    img = screen()
    if img is None or not _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), PANEL_TITLE, PANEL_TITLE_ROI, 0.85)["found"]:
        return "floor panel did not open"
    tap(*WORLD1_TAB)
    sleep(0.8)
    img = screen()
    floors = sign_floors(img) if img is not None else []
    if not floors:
        tap(*PANEL_CLOSE)
        sleep(0.5)
        return "no zodiac floor in World 1"
    target = floors[-1]  # deepest sign floor
    tap(*floor_button(target))
    sleep(1.5)
    state.star_floor_active = True
    log(f"[FLOORS] Auto-catch active -> moved to star floor {target} (signs on {floors})")
    return f"moved to floor {target}"


def log_line(msg):
    bot_log(msg, "FULL")
