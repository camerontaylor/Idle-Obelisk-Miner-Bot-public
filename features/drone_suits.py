# features/drone_suits.py - swap drone suits (Chain Bomber for golden clears)
"""Main menu -> Drones -> Suits tab (2026-12-06, live frames in
tests/data/drones/). Two suits can be equipped at a time ("Drone Slots
Available: N/2"); the grid's first row holds the unlocked suits at fixed
places: #1 Bomb Bear, #2 Chain Bomber, #3 Midas, #4 Frogger. An equipped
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

import config.app_state as state
import config.settings as s
from features import floors, pins, ui_nav

SUITS = ("bombbear", "chain", "midas", "frogger")      # grid order, first row
TILE_X0, TILE_DX, TILE_Y = 114, 168, 448               # tile centres
TILE_HALF_W, TILE_TOP, TILE_BOTTOM = 78, 398, 500       # border ring box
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


def tile(name):
    i = SUITS.index(name)
    return TILE_X0 + TILE_DX * i, TILE_Y


def _ring_px(img, i):
    cx = TILE_X0 + TILE_DX * i
    x1, x2, y1, y2 = cx - TILE_HALF_W, cx + TILE_HALF_W, TILE_TOP, TILE_BOTTOM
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
    if img is None or img.ndim != 3:
        return False
    if not floors._found(_gray(img), SLOTS_HEADER_TPL, SLOTS_HEADER_ROI, 0.85)["found"]:
        return False
    return 1 <= len(equipped(img)) <= 2


def equipped(img):
    """Names of the bordered (equipped) suits on a Suits tab frame."""
    return {n for i, n in enumerate(SUITS) if _ring_px(img, i) >= EQUIPPED_MIN_PX}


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


def _tap_until(screen, tap, sleep, name, want_on):
    """Tap suit `name` until it is (want_on) or is not equipped; two taps,
    each followed by up to 1.2 s of frames (a second tap before the first
    showed would toggle the suit back)."""
    for _ in range(2):
        tap(*tile(name))
        _img, ok = _poll(screen, sleep, lambda i: on_suits(i) and ((name in equipped(i)) == want_on), 1.2)
        if ok:
            return True
    return False


def swap(screen, tap, sleep, log, on, off):
    """Equip `on` instead of `off` and return to the mine. True when `on`
    is equipped afterwards (already, or after the swap). `on` None: only
    unequip `off` (True when it is off afterwards). A free slot is used
    without unequipping `off`."""
    img = _open_suits(screen, tap, sleep, log)
    ok = False
    if img is None:
        log("[SUITS] Suits tab not reached")
    else:
        eq = equipped(img)
        if on is None:
            ok = off not in eq or _tap_until(screen, tap, sleep, off, False)
            if not ok:
                log(f"[SUITS] {off} did not unequip")
        elif on in eq:
            ok = True
        elif len(eq) < 2:
            ok = _tap_until(screen, tap, sleep, on, True)
            if not ok:
                log(f"[SUITS] {on} did not equip")
        elif len(eq) >= 2 and off not in eq:
            log(f"[SUITS] {off} is not equipped (equipped: {sorted(eq)}): no slot to free")
        elif off in eq and not _tap_until(screen, tap, sleep, off, False):
            log(f"[SUITS] {off} did not unequip")
        elif not _tap_until(screen, tap, sleep, on, True):
            log(f"[SUITS] {on} did not equip")
        else:
            ok = True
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
