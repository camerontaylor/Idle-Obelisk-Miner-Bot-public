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
    is the row top when known (row_top finds it otherwise)."""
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
