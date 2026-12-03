# features/floors.py - floor-aware helpers: Exp Bomb auto-fire and star floors
"""Two owner requests (2026-12-03), run as workflow steps under the action
lock (features/workflows.py: `exp_autofire`, `star_floor`):

Auto-fire bomb (owner policy 2026-12-03, replaces "Exp Bomb only on the
deepest floor")
    Until the run has reached floor EXP_FROM_FLOOR (38): the Bomb of Plenty
    (10x ores) or the Transmuter Bomb (10x bars), whichever has more charges,
    so more contracts complete during the climb. From floor 38 on, and when
    parked on a star floor for the rest of the run: the Exp Bomb. The deepest
    floor reached comes from the floor panel (it lists only reached floors;
    rechecked every PANEL_RECHECK_S until 38), so a contract-floor jump back
    up does not switch bombs. The slot takes the selected bomb only while
    auto-fire is off (red Auto); slot icons are dimmed while off.

Star floors
    While the Auto-catch buff (star icon in the left buff column) runs, move
    to a World 1 floor with a zodiac sign (teal icon beside the floor in the
    floor panel) and stay: the buff catches the falling sign stars. The floor
    Auto guard is suspended meanwhile (`state.star_floor_active`, and only
    while the HUD shows the zodiac telescope); when the buff ends the guard
    switches Auto back on and the miner descends again.
    Mode "immediate" moves as soon as the buff shows. Mode "after_world1"
    (owner request 2026-12-03, Auto-catch now nearly permanent; veins exist
    only in World 1) first lets floor Auto clear World 1 (floor 42), then
    parks on the deepest World 1 sign floor for the rest of the run, with the
    Exp Bomb on auto-fire there (the final stretch of the run).

World 1 cleared
    The floor panel lists only the floors reached this run; its World 2 tab
    reads "Clear Floor 42 To Proceed" and has no floor buttons until World 1
    is cleared. Checked every WORLD1_RECHECK_S until true, then logged once
    per run as the metric world1_clear_min (minutes since the prestige).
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
WORLD2_TAB = (658, 134)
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
AF_SLOT = {name: f"workflows/bomb_interface/autofire_slot_{name}_tpl.png"
           for name in ("exp", "plenty", "transmuter")}   # cut with auto-fire on (icon dimmed when off)
AF_BOMBS = {"exp": (412, 1231), "plenty": (320, 1231), "transmuter": (681, 1231)}
AF_NAMES = {"exp": "Exp Bomb", "plenty": "Bomb of Plenty", "transmuter": "Transmuter Bomb"}
EARLY_BOMBS = ("plenty", "transmuter")
EXP_FROM_FLOOR = 38
AF_SLOT_ROI = (60, 970, 160, 1050)

_applied = None        # bomb this bot put on auto-fire (None = unknown)
_max_floor = None      # deepest floor reached in this run (floor panel)
_floor_checked = 0.0
PANEL_RECHECK_S = 120.0
_buff_misses = 0
_world1_done = False   # World 1 cleared in this run
_world1_checked = 0.0
WORLD1_RECHECK_S = 180.0
_parked_final = False  # parked on a star floor for the rest of the run (after_world1)


def reset_after_prestige():
    """A prestige puts the miner back on floor 1: re-evaluate everything."""
    global _applied, _max_floor, _floor_checked, _world1_done, _world1_checked, _parked_final, _buff_misses
    _applied = None
    _max_floor = None
    _floor_checked = 0.0
    _world1_done = False
    _world1_checked = 0.0
    _parked_final = False
    _buff_misses = 0
    # Without this the floor Auto guard stayed suspended on floor 1 after a
    # prestige until the buff ran out (8 minutes lost, 2026-12-03 11:42).
    state.star_floor_active = False


def final_stretch():
    """True once the run's last stretch has begun: World 1 is cleared (the
    rest is World 2's few floors), or the miner is parked on a star floor for
    the rest of the run. Before that, levels can still speed up (the Exp Bomb
    from floor 38 on), so the prestige check waits longer."""
    return _world1_done or _parked_final


def on_star_floor(gray):
    """The HUD shows the telescope + sign box (only on a zodiac floor)."""
    return _found(gray, TELESCOPE, TELESCOPE_ROI, 0.85)["found"]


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
    adds 42 (World 1 is floors 1-42)."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    red = ((r > 130) & (r > g + 70) & (r > b + 70)).astype(np.uint8)
    sel = _blobs(green, (540, 115, 860, 155), w=(25, 70), h=(25, 45), area=500)
    buttons = _blobs(red, (280, 160, 780, 1270)) + _blobs(green, (280, 160, 780, 1270))
    if not sel or not buttons:
        return None
    floors = [2 * int(round((y - FLOOR_ROW0_Y) / FLOOR_PITCH)) + 1 + (1 if x > 500 else 0) for x, y in buttons]
    world = 1 + int(round((sel[0][0] - WORLD1_TAB[0]) / float(WORLD2_TAB[0] - WORLD1_TAB[0])))
    return max(floors) + 42 * (world - 1)


def _read_max_floor(screen, tap, sleep):
    global _max_floor, _floor_checked
    _floor_checked = time.time()
    img = _open_panel(screen, tap, sleep)
    if img is None:
        return None
    value = panel_max_floor(img)
    tap(*PANEL_CLOSE)
    sleep(0.6)
    if value is not None:
        _max_floor = max(_max_floor or 0, value)
    return value


def _bomb_count(img, name):
    from core.digit_reader import read_int
    cx, cy = AF_BOMBS[name]
    return read_int(img, (cx - 38, cy + 22, cx + 42, cy + 46), "cnt")


def wanted_bomb(exp_from_floor=EXP_FROM_FLOOR):
    """'exp' once the run reached exp_from_floor or the miner is parked for
    the rest of the run, else 'early' (Plenty or Transmuter, decided on the
    bomb panel); None while the deepest floor is unknown."""
    if _parked_final:
        return "exp"
    if _max_floor is None:
        return None
    return "exp" if _max_floor >= exp_from_floor else "early"


def manage_autofire(screen, tap, sleep, log, exp_from_floor=EXP_FROM_FLOOR):
    """One check of the auto-fire slot; returns a short result. Owner policy
    (2026-12-03): until the run reaches floor `exp_from_floor`, auto-fire the
    Bomb of Plenty or the Transmuter Bomb (whichever has more charges) so more
    contracts complete on the way down; from there on, and when parked on a
    star floor for the rest of the run, the Exp Bomb."""
    global _applied
    img = screen()
    if img is None:
        return "no screenshot"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if not on_mine(gray):
        return "skip (mine HUD not visible)"
    if not _parked_final and (_max_floor is None or _max_floor < exp_from_floor) \
            and time.time() - _floor_checked >= PANEL_RECHECK_S:
        if _read_max_floor(screen, tap, sleep) is None:
            return "floor panel unreadable"
        img = screen()
        if img is None:
            return "no screenshot"
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    want = wanted_bomb(exp_from_floor)
    if want is None:
        return "deepest floor unknown"
    if want == _applied or (want == "early" and _applied in EARLY_BOMBS):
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
        if want == "early":
            counts = {name: _bomb_count(img, name) for name in EARLY_BOMBS}
            want = max(EARLY_BOMBS, key=lambda n: counts[n] if counts[n] is not None else -1)
        else:
            counts = None
        stop = _found(gray, AF_STOP, AF_ROI, 0.85)
        if stop["found"] and _found(gray, AF_SLOT[want], AF_SLOT_ROI, 0.8)["found"]:
            _applied = want
            return f"{want} already on auto-fire"
        if stop["found"]:  # turn it off first: the slot only follows the selection while off
            tap(stop["cx"], stop["cy"])
            sleep(0.7)
        tap(*AF_BOMBS[want])
        sleep(0.6)
        img = screen()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        auto = _found(gray, AF_AUTO, AF_ROI, 0.85)
        if not auto["found"]:
            return "Auto button not found"
        tap(auto["cx"], auto["cy"])
        sleep(0.8)
        img = screen()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        if _found(gray, AF_STOP, AF_ROI, 0.85)["found"] and _found(gray, AF_SLOT[want], AF_SLOT_ROI, 0.8)["found"]:
            _applied = want
            why = f"run reached floor {_max_floor}" if want == "exp" and not _parked_final else \
                ("parked on a star floor" if want == "exp" else f"charges {counts}")
            log(f"[FLOORS] auto-fire: {AF_NAMES[want]} ({why})")
            return f"switched to {want}"
        return "switch not confirmed"
    finally:
        if opened:
            img = screen()
            if img is not None:
                m = _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), BOMB_OPENED, BOMB_TOGGLE_ROI, 0.85)
                if m["found"]:
                    tap(m["cx"], m["cy"])
                    sleep(0.4)


def _open_panel(screen, tap, sleep):
    tap(*PANEL_BUTTON)
    sleep(1.2)
    img = screen()
    if img is None or not _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), PANEL_TITLE, PANEL_TITLE_ROI, 0.85)["found"]:
        return None
    return img


def _check_world1(screen, tap, sleep, log):
    """Open the floor panel and look at the World 2 tab; closes the panel.
    Returns True/False, or None when the panel did not open."""
    global _world1_done, _world1_checked
    _world1_checked = time.time()
    if _open_panel(screen, tap, sleep) is None:
        return None
    tap(*WORLD2_TAB)
    sleep(0.8)
    img = screen()
    done = img is not None and world_has_floors(img)
    tap(*PANEL_CLOSE)
    sleep(0.5)
    if done:
        _world1_done = True
        minutes = None
        try:
            from features import run_tracker
            run_s = run_tracker.snapshot().get("run_s")
            minutes = round(run_s / 60.0, 1) if run_s else None
        except Exception:
            pass
        if minutes is not None:
            from features import metrics
            metrics.record("world1_clear_min", minutes)
        log(f"[FLOORS] World 1 cleared ({minutes} min after the prestige)")
    return done


def manage_star_floor(screen, tap, sleep, log, mode="immediate"):
    """One check; returns a short result."""
    global _buff_misses, _parked_final
    img = screen()
    if img is None:
        return "no screenshot"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if not on_mine(gray):
        return "skip (mine HUD not visible)"
    if not _world1_done and time.time() - _world1_checked >= WORLD1_RECHECK_S:
        if _check_world1(screen, tap, sleep, log) is None:
            return "floor panel did not open"
        img = screen()
        if img is None:
            return "no screenshot"
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    buff = _found(gray, AUTOCATCH, AUTOCATCH_ROI, 0.74)["found"]
    on_sign = on_star_floor(gray)
    active = getattr(state, "star_floor_active", False)
    if not buff:
        _buff_misses += 1
        # A notice banner can hide the buff column for a moment: two misses.
        if active and _buff_misses >= 2:
            state.star_floor_active = False
            _parked_final = False
            log("[FLOORS] Auto-catch ended -> leaving the star floor to the floor Auto guard")
            return "buff ended"
        return "no Auto-catch buff"
    _buff_misses = 0
    if mode == "after_world1" and not _world1_done:
        if active:
            state.star_floor_active = False
        return "Auto-catch running; clearing World 1 first"
    if on_sign:
        if not active:
            state.star_floor_active = True
            _parked_final = mode == "after_world1"
            log("[FLOORS] Auto-catch running on a star floor -> staying")
        return "on a star floor"
    if _open_panel(screen, tap, sleep) is None:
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
    _parked_final = mode == "after_world1"
    log(f"[FLOORS] Auto-catch active -> moved to star floor {target} (signs on {floors})")
    return f"moved to floor {target}"


def log_line(msg):
    bot_log(msg, "FULL")
