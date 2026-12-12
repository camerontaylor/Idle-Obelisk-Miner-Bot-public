# features/drone_suits.py - swap drone suits (Chain Bomber for golden clears)
"""Main menu -> Drones -> Suits tab (2026-12-06, live frames in
tests/data/drones/). Two suits can be equipped at a time ("Drone Slots
Available: N/2"); the grid's first row holds the unlocked suits at fixed
places: #1 Bomb Bear, #2 Chain Bomber, #3 Midas, #4 Frogger, #5 Veinseeker
(bought 2026-12-09 for 1.00e6 drone points; +14% vein spawn rate, fuel
effect +50% Golden Vein Multi). An equipped
tile has a white border (about 560 px on its ring, 0 on any other tile).
Tapping an equipped suit frees its slot; tapping another suit fills a free
slot. With both slots full the others show "Capped!" and ignore taps.

Owner 2026-12-06: the Chain Bomber's fuel effect is +100% Golden Floor
Multiplier. Fuel burns only while the suit is equipped (1 fuel = 2:49;
it stayed at 6:56 while unequipped), so the Grainbow run equips it for the
clear of a golden floor only (setting GRAINBOW_CHAIN_SUIT names the suit it
replaces) and puts the other suit back afterwards.

Callers hold the action lock (this navigates).
"""
import os
import time

import numpy as np
import time

import config.app_state as state
import config.settings as s
from config import strategies
from features import floors, pins, ui_nav

SUITS = strategies.SUITS   # grid order, first row (x 114..786); shared with the strategy rows
# The panel's height on the page varies (2026-12-06: row top y 398 until
# ~18:00, then 197 with the panel drawn higher), so the row is found per
# frame from an equipped tile's white border (row_top); only x is fixed.
TILE_X0, TILE_DX = 114, 168                            # tile centres (x)
TILE_HALF_W, TILE_H, TILE_MID = 78, 102, 50            # border ring box: top .. top + TILE_H
TILE_TOP = 398                                         # the row top of the first frames (fixtures)
ROW_SEARCH = (150, 1000)                               # y range searched for the border lines
BORDER_LINE_PX = 120                                   # white px of a border line in a tile's band
RING_PX = 4
EQUIPPED_MIN_PX = 300                                  # 560 when equipped, 0 otherwise

MAIN_MENU_TPL = "workflows/menu/main_menu_tpl.png"
MAIN_MENU_ROI = (375, 1451, 528, 1574)
DRONES_TPL = "workflows/menu/permanent/drones_tpl.png"
DRONES_ROI = (180, 184, 788, 524)
SUITS_TAB_TPL = "workflows/menu/permanent/drones/nav/Suits_tpl.png"
SUITS_TAB_ROI = (248, 1317, 635, 1505)
SLOTS_HEADER_TPL = "workflows/menu/permanent/drones/nav/suit_slots_header_tpl.png"   # "Drone Slots Available:"
SLOTS_HEADER_ROI = (200, 90, 700, 170)


# Owner 2026-12-12 (interim suit switching, aligned with PR #9 docs/DRONE_SUIT_PROTOCOL.md):
# the whole grid, anchored on the panel's top border (BGR 98,97,127 under a
# black band; 387 / 385 / 185 measured), rows ROW_PITCH apart. Frames
# 2026-12-12 20:07 (~/scratch/obs/suits, tests/data/drones/suits_row2_*).
GRID = (SUITS,
        ("starburst", "elixir", "void", "angler", "prism"),
        ("minotaur",))
PANEL_EDGE = (98, 97, 127)
PANEL_XS = (30, 300, 450)          # the right edge can be covered by the drone points box
ROW_DY, ROW_PITCH = 11, 107        # row 1 top = panel top + 11 (397/398/197 measured)
LOCK_MIN_PX = 300                  # orange padlock px: ~680-760 locked, 0 owned
CAPPED_MIN_PX = 200                # white "Capped!" px: 250-310 capped, <= 60 otherwise


def panel_top(img):
    """y of the suit panel's top border, or None (not the Suits tab)."""
    if img is None or getattr(img, "ndim", 0) != 3 or img.shape[0] < 1000:
        return None
    ref = np.array(PANEL_EDGE)
    for y in range(100, 1000):
        if all(np.abs(img[y, x].astype(int) - ref).max() <= 12 for x in PANEL_XS) \
                and all(img[y - 1, x].max() <= 12 for x in PANEL_XS):
            return y
    return None


def _grid_pos(name):
    for r, row in enumerate(GRID):
        if name in row:
            return r, row.index(name)
    raise ValueError(name)


def tile_at(name, pt):
    """Tap point of suit `name` with the panel top at `pt`."""
    r, c = _grid_pos(name)
    return TILE_X0 + TILE_DX * c, pt + ROW_DY + ROW_PITCH * r + TILE_MID


def _ring_at(img, cx, top):
    best = 0
    for dy in (-1, 0, 1):
        x1, x2, y1, y2 = cx - TILE_HALF_W, cx + TILE_HALF_W, top + dy, top + dy + TILE_H
        r = RING_PX
        ring = np.concatenate([img[y1:y1 + r, x1:x2].reshape(-1, 3), img[y2 - r:y2, x1:x2].reshape(-1, 3),
                               img[y1:y2, x1:x1 + r].reshape(-1, 3), img[y1:y2, x2 - r:x2].reshape(-1, 3)])
        best = max(best, int((ring.min(axis=1) >= 170).sum()))
    return best


def _lock_px(img, cx, top):
    t = img[top + 50:top + 100, cx - 28:cx + 28].astype(int)
    b, g, r = t[..., 0], t[..., 1], t[..., 2]
    return int(((r >= 70) & (r <= 170) & (g >= 30) & (g <= 110) & (b <= 45) & (r - g >= 25)).sum())


def _capped_px(img, cx, top):
    return int((img[top + 62:top + 90, cx - 55:cx + 55].min(axis=2) >= 225).sum())


def read_grid(img):
    """{name: {"equipped", "locked", "capped"}} for every tile, or None when
    the frame is not the Suits tab (no slots header or no panel border)."""
    if img is None or not _header(img):
        return None
    pt = panel_top(img)
    if pt is None:
        return None
    out = {}
    for r, row in enumerate(GRID):
        top = pt + ROW_DY + ROW_PITCH * r
        for c, name in enumerate(row):
            cx = TILE_X0 + TILE_DX * c
            out[name] = {"equipped": _ring_at(img, cx, top) >= EQUIPPED_MIN_PX,
                         "locked": _lock_px(img, cx, top) >= LOCK_MIN_PX,
                         "capped": _capped_px(img, cx, top) >= CAPPED_MIN_PX}
    out["_pt"] = pt
    return out


def grid_equipped(grid):
    return {n for n, v in grid.items() if n != "_pt" and v["equipped"]}


def grid_problem(grid):
    """"" when the grid reads consistently, else why not (then no tap):
    at most 2 equipped; with both slots full every owned, unequipped tile
    shows "Capped!", with a free slot none does."""
    if grid is None:
        return "Suits grid not read"
    eq = grid_equipped(grid)
    if len(eq) > 2:
        return f"{len(eq)} suits read as equipped"
    free_tiles = [n for n, v in grid.items() if n != "_pt" and not v["equipped"] and not v["locked"]]
    capped = [n for n in free_tiles if grid[n]["capped"]]
    if len(eq) == 2 and len(capped) < len(free_tiles):
        return f"slots full but not capped: {sorted(set(free_tiles) - set(capped))}"
    if len(eq) < 2 and capped:
        return f"a slot is free but {sorted(capped)} show Capped!"
    return ""


def row_top(img):
    """y of the suit row's border top: an equipped tile shows two full-width
    white lines TILE_H apart (398/500 or 197/298 measured). None without an
    equipped tile."""
    if img is None or img.ndim != 3:
        return None
    y0, y1 = ROW_SEARCH
    white = img[y0:y1].min(axis=2) >= 170
    for i in range(len(SUITS)):
        cx = TILE_X0 + TILE_DX * i
        lines = np.where(white[:, cx - TILE_HALF_W:cx + TILE_HALF_W].sum(axis=1) >= BORDER_LINE_PX)[0]
        for a in lines:
            if any(TILE_H - 4 <= b - a <= TILE_H for b in lines):
                return int(a) + y0
    return None


def tile(name, top=TILE_TOP):
    i = SUITS.index(name)
    return TILE_X0 + TILE_DX * i, top + TILE_MID


def _ring_px(img, i, top=TILE_TOP):
    cx = TILE_X0 + TILE_DX * i
    x1, x2, y1, y2 = cx - TILE_HALF_W, cx + TILE_HALF_W, top, top + TILE_H
    r = RING_PX
    ring = np.concatenate([img[y1:y1 + r, x1:x2].reshape(-1, 3), img[y2 - r:y2, x1:x2].reshape(-1, 3),
                           img[y1:y2, x1:x1 + r].reshape(-1, 3), img[y1:y2, x2 - r:x2].reshape(-1, 3)])
    return int((ring.min(axis=1) >= 170).sum())


def _gray(img):
    import cv2
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def on_suits(img):
    """The Drones page shows the Suits tab: its "Drone Slots Available:"
    header (the Fuel and Upgrades tabs share the bottom tab buttons) and one
    or two bordered tiles."""
    if not _header(img):
        return False
    return 1 <= len(equipped(img)) <= 2


def _header(img):
    return (img is not None and img.ndim == 3
            and floors._found(_gray(img), SLOTS_HEADER_TPL, SLOTS_HEADER_ROI, 0.85)["found"])


def equipped(img, top=None):
    """Names of the bordered (equipped) suits on a Suits tab frame; `top`
    is the first row's top when known. Without it the whole grid is read
    from the panel border (2026-12-12: Starburst + Elixir in row 2 read as
    Bomb Bear + Chain by the first-row-only reader)."""
    if top is None:
        grid = read_grid(img)
        if grid is not None:
            return grid_equipped(grid)
    top = row_top(img) if top is None else top
    if top is None:
        return set()
    return {n for i, n in enumerate(SUITS) if _ring_px(img, i, top) >= EQUIPPED_MIN_PX}


def replaced_suit():
    """The suit the Chain Bomber replaces (GRAINBOW_CHAIN_SUIT), or None (off)."""
    v = str(getattr(s, "GRAINBOW_CHAIN_SUIT", "off")).strip().lower()
    return v if v in SUITS and v != "chain" else None


def _poll(screen, sleep, pred, timeout_s, step_s=0.3):
    """Fresh frames every step_s until pred(img) holds or timeout_s passes.
    Returns (img, matched). Fixed waits missed a slow page (2026-12-06:
    14 of 128 swaps, "Drones tile not found" after 0.8 s)."""
    img = None
    for _ in range(max(1, int(round(timeout_s / step_s)))):
        sleep(step_s)
        img = screen()
        if img is not None and pred(img):
            return img, True
    return img, False


def _drones_page(img):
    return on_suits(img) or floors._found(_gray(img), SUITS_TAB_TPL, SUITS_TAB_ROI, 0.85)["found"]


def _open_suits(screen, tap, sleep, log):
    """Drones pin (when pinned) or main menu -> Drones, then the Suits tab.
    Returns the Suits frame or None."""
    img = screen()
    if img is None:
        return None
    pin = pins.find(img, "drones")
    if pin is not None:
        tap(*pin)          # straight to the Drones page (owner 2026-12-06)
    else:
        m = floors._found(_gray(img), MAIN_MENU_TPL, MAIN_MENU_ROI, 0.8)
        if not m["found"]:
            log("[SUITS] main menu button not found")
            return None
        tap(m["cx"], m["cy"])
        img, ok = _poll(screen, sleep, lambda i: floors._found(_gray(i), DRONES_TPL, DRONES_ROI, 0.8)["found"], 2.0)
        if not ok:
            log("[SUITS] Drones tile not found")
            return None
        m = floors._found(_gray(img), DRONES_TPL, DRONES_ROI, 0.8)
        tap(m["cx"], m["cy"])
    img, ok = _poll(screen, sleep, _drones_page, 2.0)
    if not ok:
        log("[SUITS] Drones page did not open" + (" (pin)" if pin is not None else ""))
        return None
    if not on_suits(img):
        m = floors._found(_gray(img), SUITS_TAB_TPL, SUITS_TAB_ROI, 0.85)
        tap(m["cx"], m["cy"])
        img, ok = _poll(screen, sleep, on_suits, 1.5)
    return img if ok else None


def _tap_until(screen, tap, sleep, name, want_on, top=TILE_TOP):
    """Tap suit `name` until it is (want_on) or is not equipped; two taps,
    each followed by up to 1.2 s of frames (a second tap before the first
    showed would toggle the suit back). `top`: the row found before the
    taps (the row stays put; with no suit left equipped it cannot be found)."""
    for _ in range(2):
        tap(*tile(name, top))
        _img, ok = _poll(screen, sleep, lambda i: _header(i) and ((name in equipped(i, top)) == want_on), 1.2)
        if ok:
            return True
    return False


def swap(screen, tap, sleep, log, on, off):
    """Equip `on` instead of `off` and return to the mine. True when `on`
    is equipped afterwards (already, or after the swap). `on` None: only
    unequip `off` (True when it is off afterwards). A free slot is used
    without unequipping `off`."""
    if not actuate_enabled():
        # The deepest gate: no path opens the Drones menu while the setting
        # is off (SUIT_ACTUATE, Tuning, default off).
        log("[SUITS] SUIT_ACTUATE off: shadow only, no Drones menu")
        return False
    img = _open_suits(screen, tap, sleep, log)
    ok = False
    if img is None:
        log("[SUITS] Suits tab not reached")
    else:
        top = row_top(img)
        eq = equipped(img, top)
        if on is None:
            ok = off not in eq or _tap_until(screen, tap, sleep, off, False, top)
            if not ok:
                log(f"[SUITS] {off} did not unequip")
        elif on in eq:
            ok = True
        elif len(eq) < 2:
            ok = _tap_until(screen, tap, sleep, on, True, top)
            if not ok:
                log(f"[SUITS] {on} did not equip")
        elif off in eq:
            # Both slots are full: free `off`, then equip `on`.
            ok = _tap_until(screen, tap, sleep, off, False, top)
            if not ok:
                log(f"[SUITS] {off} did not unequip")
            else:
                ok = _tap_until(screen, tap, sleep, on, True, top)
                if not ok:
                    log(f"[SUITS] {on} did not equip")
        elif len(eq) >= 2 and off not in eq:
            # The configured replacement moved out (a manual change): free the
            # suit the actuator remembers instead (review follow-up 1, F6).
            alt = _current if _current in eq and _current != on else None
            if alt is None:
                log(f"[SUITS] {off} is not equipped (equipped: {sorted(eq)}): no slot to free")
            else:
                log(f"[SUITS] {off} is not equipped; freeing the remembered suit {alt}")
                ok = _tap_until(screen, tap, sleep, alt, False, top)
                if not ok:
                    log(f"[SUITS] {alt} did not unequip")
                else:
                    ok = _tap_until(screen, tap, sleep, on, True, top)
                    if not ok:
                        log(f"[SUITS] {on} did not equip")
    page = ui_nav.back_to_mine(screen, tap, sleep, log)
    return ok and page == "mine"


def chain_on(screen, tap, sleep, log):
    """Chain Bomber in place of the replaced suit (golden clear)."""
    off = replaced_suit()
    if off is None:
        return False
    ok = swap(screen, tap, sleep, log, "chain", off)
    state.chain_suit_on = ok or getattr(state, "chain_suit_on", False)
    return ok


def restore():
    """GRAINBOW_CHAIN_SUIT_RESTORE: put the replaced suit back after the
    clear (on) or leave its slot free for the next Chain Bomber (off; owner
    2026-12-06: at this rate of rainbow floors Frogger is not worth it)."""
    return str(getattr(s, "GRAINBOW_CHAIN_SUIT_RESTORE", "on")).strip().lower() != "off"


def chain_off(screen, tap, sleep, log):
    """The Chain Bomber off after the clear, and the replaced suit back when
    restore() is on. Leaves state.chain_suit_on set when that fails (the
    next run retries)."""
    back = (replaced_suit() or "frogger") if restore() else None
    ok = swap(screen, tap, sleep, log, back, "chain")
    state.chain_suit_on = not ok
    return ok


# ---------------------------------------------------------------- the actuator
# Phase 4c's table-driven actuator (design 7.4); off by default behind
# SUIT_ACTUATE. The live interim pair switcher below (SUIT_SWITCH) is the
# other actuator: this branch keeps both as each came, and phase 4d makes them
# mutually exclusive (one gate for both). Never enable both here.
"""The table-driven actuator (phase 4c, design 7.4). The table decides the
wanted suit; one memory remembers what the actuator last equipped, so a row
that keeps its answer does not open the Drones page again. The minimum time
between automatic changes is SUIT_SWAP_MIN_INTERVAL_S (Tuning); the golden
clear is time-critical and passes urgent=True."""

_current = None          # the suit the actuator last equipped (None: unknown)
_last_change_ts = 0.0


def actuate_enabled():
    """SUIT_ACTUATE (Tuning, default off): the suit table runs in shadow and
    nothing opens the Drones menu until this is on.

    Off is deliberate (owner 2026-12-12, suit-protocol design review): the
    grid read only finds the first Suits row and Elixir sits in the second,
    so with Elixir plus another suit worn swap() sees a "free" slot, taps a
    suit the game rejects ("Capped!"), and the failed swap used to leave the
    120 s interval unstarted, reopening the menu on every floor check. The
    full protocol (whole-grid read, slot header check, protocols as strategy
    rows) is phase 4d (docs/DRONE_SUIT_PROTOCOL.md on PR #9).

    Live key: read here at call time, never at import time."""
    return bool(getattr(s, "SUIT_ACTUATE", False))


def reset_actuator():
    """Forget the remembered suit and the last change time (tests, restarts)."""
    global _current, _last_change_ts
    _current = None
    _last_change_ts = 0.0


def current_suit():
    return _current


def ensure(screen, tap, sleep, log, on, off=None, urgent=False, now=None):
    """Make `on` the suit the actuator manages, taking `off`'s place when both
    slots are full. True when `on` is equipped afterwards (or already was).
    `urgent` ignores the minimum interval (the golden-clear row). Returns
    False without navigating when SUIT_ACTUATE is off or the interval holds
    the change."""
    global _current, _last_change_ts
    if on not in SUITS:
        return False
    if not actuate_enabled():
        return False
    now = time.time() if now is None else now
    if _current == on:
        return True
    gap = float(getattr(s, "SUIT_SWAP_MIN_INTERVAL_S", 120.0) or 0.0)
    if not urgent and gap > 0 and _last_change_ts and now - _last_change_ts < gap:
        log(f"[SUITS] {on} held: {now - _last_change_ts:.0f}s since the last change "
            f"(minimum {gap:.0f}s)")
        return False
    target_off = off if off in SUITS and off != on else (
        _current if _current in SUITS and _current != on else None)
    ok = swap(screen, tap, sleep, log, on, target_off)
    if ok:
        _current = on
        _last_change_ts = now
    else:
        _current = None       # the attempt changed the page: memory may be stale
        _last_change_ts = now  # a failed attempt also starts the interval: no menu loop
    return ok


def unequip(screen, tap, sleep, log, name="chain", now=None):
    """Unequip `name` and leave its slot free (the old restore-off)."""
    global _current, _last_change_ts
    if not actuate_enabled():
        return False
    now = time.time() if now is None else now
    ok = swap(screen, tap, sleep, log, None, name)
    if ok:
        if _current == name:
            _current = None
        _last_change_ts = now
    else:
        _current = None
        _last_change_ts = now  # a failed attempt also starts the interval: no menu loop
    return ok

# ---------------------------------------------------------------- suit pairs
# Owner 2026-12-12 ~20:05 (interim, before the redesign's phase 4d; pairs as
# PR #9 head 5144693): Plenty in use -> Chain Bomber + Midas, Veinmorpher in
# use -> Void + Starburst, anything else -> leave the suits as they are.
# Owner 2026-12-12 ~22:15: while star chasing (the Veinmorpher pair) Elixir
# replaces Starburst; Void stays.
PAIRS = {"plenty": ("chain", "midas"), "veinmorph": ("void", "elixir")}
PAIR_HOLD_S = 75.0           # a new pair must hold this long before a swap
PAIR_INTERVAL_S = 120.0      # after every attempt
PAIR_BACKOFF_MAX_S = 1800.0  # repeated failures back off to 30 min
PAIR_RECHECK_S = 1800.0      # a pair in place is checked again after this
_pair = {"want": None, "since": 0.0, "next_ts": 0.0, "fails": 0, "done": None, "done_ts": 0.0, "queued_at": 0.0}


def switch_enabled():
    """settings SUIT_SWITCH (live): "on" swaps the suits to the bomb's pair."""
    return str(getattr(s, "SUIT_SWITCH", "off")).strip().lower() == "on"


def pair_status():
    return dict(_pair)


def reset_pairs():
    _pair.update(want=None, since=0.0, next_ts=0.0, fails=0, done=None, done_ts=0.0, queued_at=0.0)


SETTLE_S = 1.5        # a grid read right after a tap can be mid-redraw
FAIL_DIR = os.path.join("temp", "suits_fail")
FAIL_KEEP = 8
_last_img = [None]    # the frame behind the last _fresh_grid read


def _save_fail(img, problem):
    """Keep the last FAIL_KEEP frames whose grid stayed inconsistent."""
    try:
        if img is None or os.environ.get("OBELISK_NO_DEVICE"):
            return              # tests: no frames written
        import cv2
        os.makedirs(FAIL_DIR, exist_ok=True)
        tag = "".join(ch if ch.isalnum() else "_" for ch in problem)[:40]
        cv2.imwrite(os.path.join(FAIL_DIR, f"{time.strftime('%Y%m%d-%H%M%S')}_{tag}.png"), img)
        old = sorted(os.listdir(FAIL_DIR))
        for f in old[:-FAIL_KEEP]:
            os.remove(os.path.join(FAIL_DIR, f))
    except Exception:
        pass


def _fresh_grid(screen, sleep=None, settle_s=SETTLE_S):
    """A fresh frame's grid and its problem. With `sleep`, frames are re-read
    every 0.3 s for up to `settle_s` until the grid reads consistently (live
    2026-12-12/13: "Suits grid not read" and "slots full but not capped" on
    the frame right after a tap, gone a moment later)."""
    img = screen()
    grid = read_grid(img)
    problem = grid_problem(grid)
    waited = 0.0
    while problem and sleep is not None and waited < settle_s:
        sleep(0.3)
        waited += 0.3
        img = screen()
        grid = read_grid(img)
        problem = grid_problem(grid)
    _last_img[0] = img
    if problem:
        _save_fail(img, problem)
    return grid, problem


def _toggle(screen, tap, sleep, log, name, want_on):
    """One verified tap on suit `name`: a fresh frame must read the grid
    consistently with `name` in the other state before the tap; then up to
    1.2 s of frames for the change (a second tap only after that)."""
    for attempt in range(2):
        grid, problem = _fresh_grid(screen, sleep)
        if problem:
            log(f"[SUITS] no tap on {name}: {problem}")
            return False
        if grid[name]["equipped"] == want_on:
            return True
        if grid[name]["locked"] and grid[name]["equipped"]:
            # A worn suit is owned: the padlock read is wrong (live 2026-12-13
            # 02:17, Midas worn read as locked) - keep the frame, tap anyway.
            _save_fail(_last_img[0], f"{name} worn but read locked")
        elif grid[name]["locked"]:
            log(f"[SUITS] {name} is locked (not owned)")
            return False
        tap(*tile_at(name, grid["_pt"]))
        _img, ok = _poll(screen, sleep, lambda i: (lambda g: g is not None and g[name]["equipped"] == want_on)(read_grid(i)), 1.2)
        if ok:
            return True
    return False


def _apply_pair(want, screen, tap, sleep, log):
    """Open Suits, equip the pair one slot at a time (never two empty slots),
    back to the mine. Returns (ok, note)."""
    img = _open_suits(screen, tap, sleep, log)
    ok, note = False, ""
    if img is None:
        note = "Suits tab not reached"
    else:
        grid, problem = _fresh_grid(screen, sleep)
        if problem:
            note = problem
        else:
            # Live 2026-12-13 (`0a29c50`): the padlock read is only trusted for
            # a suit that is not worn. A worn suit is owned, so a locked read
            # there is a misread - it must stay in the target list, or it would
            # be dropped as "not wanted" by the slot search below.
            unowned = [n for n in want if grid[n]["locked"] and not grid[n]["equipped"]]
            worn_locked = [n for n in want if grid[n]["locked"] and grid[n]["equipped"]]
            if worn_locked:
                log(f"[SUITS] {', '.join(worn_locked)} worn but read locked: treated as owned")
                _save_fail(_last_img[0], f"{worn_locked[0]} worn but read locked")
            if unowned:
                log(f"[SUITS] notice: {', '.join(unowned)} not owned - skipped")
            targets = [n for n in want if n not in unowned]
            eq = grid_equipped(grid)
            ok, note = True, ""
            for name in targets:
                if name in eq:
                    continue
                dropped = None
                if len(eq) >= 2:
                    dropped = next((e for e in sorted(eq) if e not in targets), None)
                    if dropped is None:
                        ok, note = False, f"no slot to free for {name} (equipped {sorted(eq)})"
                        break
                    if not _toggle(screen, tap, sleep, log, dropped, False):
                        ok, note = False, f"{dropped} did not unequip"
                        break
                    eq.discard(dropped)
                if _toggle(screen, tap, sleep, log, name, True):
                    eq.add(name)
                    continue
                ok, note = False, f"{name} did not equip"
                if dropped is not None and _toggle(screen, tap, sleep, log, dropped, True):
                    note += f" ({dropped} put back)"
                break
            if ok:
                grid, problem = _fresh_grid(screen, sleep)
                if problem or not set(targets) <= grid_equipped(grid):
                    ok, note = False, f"final check: {problem or sorted(grid_equipped(grid))}"
    page = ui_nav.back_to_mine(screen, tap, sleep, log)
    if page != "mine":
        ok, note = False, (note + "; " if note else "") + f"not back on the mine ({page})"
    return ok, note


def manage_pair(applied, screen, tap, sleep, log, now=None, blocked=""):
    """Suits for the bomb in use (`applied`: the auto-fire slot after the
    floor manager's check). Returns a short status for the log."""
    import time as _time
    now = _time.time() if now is None else now
    if not switch_enabled():
        return "off"
    want = PAIRS.get(applied)
    if want is None:
        return "leave"                  # does not restart the pair clock
    if _pair["want"] != want:
        _pair.update(want=want, since=now)
    if now - _pair["since"] < PAIR_HOLD_S:
        return f"holding ({now - _pair['since']:.0f}/{PAIR_HOLD_S:.0f} s)"
    if _pair["done"] == want and now - _pair["done_ts"] < PAIR_RECHECK_S:
        return "in place"
    if now < _pair["next_ts"]:
        return f"next try in {_pair['next_ts'] - now:.0f} s"
    if blocked:
        return f"blocked ({blocked})"
    ok, note = _apply_pair(want, screen, tap, sleep, log)
    if ok:
        _pair.update(done=want, done_ts=now, fails=0, next_ts=now + PAIR_INTERVAL_S)
        log(f"[SUITS] {'+'.join(want)} for {applied}" + (f" ({note})" if note else ""))
        return "switched"
    _pair["fails"] += 1
    wait = PAIR_INTERVAL_S if _pair["fails"] < 3 else min(PAIR_BACKOFF_MAX_S, PAIR_INTERVAL_S * 2 ** (_pair["fails"] - 2))
    _pair.update(next_ts=now + wait, done=None)
    log(f"[SUITS] {'+'.join(want)} for {applied} failed ({note}); next try in {wait:.0f} s"
        + (" - notice: backed off to 30 min" if wait >= PAIR_BACKOFF_MAX_S else ""))
    return "failed"


def due_at():
    """When the wanted pair may be swapped next (hold and interval), or None."""
    if _pair["want"] is None or (_pair["done"] == _pair["want"]):
        return None
    return max(_pair["since"] + PAIR_HOLD_S, _pair["next_ts"])


def queue_when_due(queue, now=None, timer=None):
    """Owner 2026-12-12: a bomb change queues the swap (interim; the redesign
    makes it an immediate flow). One timer per due time calls `queue()` (a
    floor manager run) when the hold / interval ends. Returns the delay or None."""
    import threading
    import time as _time
    now = _time.time() if now is None else now
    due = due_at()
    if due is None or due <= now or abs(_pair["queued_at"] - due) < 1.0:
        return None
    _pair["queued_at"] = due
    t = (timer or threading.Timer)(due - now + 1.0, queue)
    t.daemon = True
    t.start()
    return due - now + 1.0
