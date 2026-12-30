# features/drone_suits.py - wear the drone suits the combo row names
"""Main menu -> Drones -> Suits tab: read the suit grid and wear the suits the
decision's combo row names (docs/COMBO_ROWS_PLAN.md; the grid reader and the
retry rules are from phase 4d, docs/DRONE_SUIT_PROTOCOL.md).

Live frames in tests/data/drones/. Two suits can be equipped at a time, three
with the third drone (owner 2026-12-22; "Drone Slots Available: N/2" or N/3).
The slot count is not read from the header: "Capped!" on the other owned tiles
means every slot is full, so the grid itself says it (`slots_full`). "Pair" in
the names below dates from two slots; it is the wanted suits, up to
MAX_SUITS in priority order (two slots: the first two). The grid holds five tiles per row at fixed x
and rows ROW_PITCH apart: row 1 Bomb Bear, Chain Bomber, Midas, Frogger,
Veinseeker (Veinseeker bought 2026-12-09 for 1.00e6 drone points); row 2
Starburst, Elixir, Void, Angler, Prism; row 3 Minotaur. An equipped tile has
a white border (about 560 px on its ring, 0 on any other tile). Tapping an
equipped suit frees its slot; tapping another owned suit fills a free slot.
With all slots full every other owned tile shows "Capped!" and ignores taps.

The reader is the whole grid anchored on the panel's top border, so Elixir in
row 2 cannot be mistaken for a free slot.

One actuator: `settle`, called once per auto-fire check with the suits of
that check's decision. The suit protocols, the interim pair switcher that
chose suits from the bomb in the slot, and their switches SUIT_SWITCH and
SUIT_PROTOCOL_ACTUATE went with PR 5 of the plan.

Callers hold the action lock (this navigates).
"""
import os
import time

import numpy as np

from config import strategies
from core.poll import poll_frames
from features import floors, pins, ui_nav

SUITS = strategies.SUITS   # grid order (five per row); shared with the combo rows
MAX_SUITS = strategies.MAX_SUITS
# The panel's height on the page varies (2026-12-06: row top y 398 until
# ~18:00, then 197 with the panel drawn higher), so the grid is anchored per
# frame on the panel's top border; only x is fixed.
TILE_X0, TILE_DX = 114, 168                            # tile centres (x)
TILE_HALF_W, TILE_H, TILE_MID = 78, 102, 50            # border ring box: top .. top + TILE_H
RING_PX = 4                                            # ring thickness sampled per tile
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
PER_ROW = 5
GRID = tuple(tuple(SUITS[i:i + PER_ROW]) for i in range(0, len(SUITS), PER_ROW))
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
    at most MAX_SUITS equipped; with all slots full every owned, unequipped
    tile shows "Capped!", with a free slot none does. Two equipped is full on
    a two-slot account and one short on a three-slot one, so there all or
    none may be capped."""
    if grid is None:
        return "Suits grid not read"
    eq = grid_equipped(grid)
    if len(eq) > MAX_SUITS:
        return f"{len(eq)} suits read as equipped"
    free_tiles = [n for n, v in grid.items() if n != "_pt" and not v["equipped"] and not v["locked"]]
    capped = [n for n in free_tiles if grid[n]["capped"]]
    full = len(eq) == MAX_SUITS or (len(eq) == 2 and capped)
    if full and len(capped) < len(free_tiles):
        return f"slots full but not capped: {sorted(set(free_tiles) - set(capped))}"
    if len(eq) < 2 and capped:
        return f"a slot is free but {sorted(capped)} show Capped!"
    return ""


def slots_full(grid):
    """No slot is free (on a grid without a `grid_problem`): MAX_SUITS worn,
    or the other owned tiles show "Capped!" (a two-slot account)."""
    return (len(grid_equipped(grid)) >= MAX_SUITS
            or any(v["capped"] for n, v in grid.items() if n != "_pt" and not v["equipped"]))


def _gray(img):
    import cv2
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def on_suits(img):
    """The Drones page shows the Suits tab: its "Drone Slots Available:"
    header (the Fuel and Upgrades tabs share the bottom tab buttons) and one
    to MAX_SUITS bordered tiles."""
    if not _header(img):
        return False
    return 1 <= len(equipped(img)) <= MAX_SUITS


def _header(img):
    return (img is not None and img.ndim == 3
            and floors._found(_gray(img), SLOTS_HEADER_TPL, SLOTS_HEADER_ROI, 0.85)["found"])


def equipped(img):
    """Names of the bordered (equipped) suits on a Suits tab frame, from the
    whole grid (2026-12-12: Starburst + Elixir in row 2 read as Bomb Bear +
    Chain by the first-row-only reader)."""
    grid = read_grid(img)
    return grid_equipped(grid) if grid else set()


def _poll(screen, sleep, pred, timeout_s, step_s=0.3):
    """Fresh frames every step_s until pred(img) holds or timeout_s passes.
    Returns (img, matched). Fixed waits missed a slow page (2026-12-06:
    14 of 128 swaps, "Drones tile not found" after 0.8 s)."""
    rounds = max(1, int(round(timeout_s / step_s)))
    elapsed = [0.0]

    def stepped_sleep(seconds):
        sleep(seconds)
        elapsed[0] += seconds

    return poll_frames(screen, pred, rounds * step_s, step_s=step_s,
                       sleep=stepped_sleep, now=lambda: elapsed[0])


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


# ------------------------------------------------------------- the actuator
# Owner 2026-12-16: a changed set of suits is swapped at once, in the same
# floor check (no hold before a swap, no wait after a successful one). Only a
# failed visit waits RETRY_S, and repeated failures back off to BACKOFF_MAX_S,
# so a broken menu is not reopened on every floor check. Suits already in
# place are checked again after RECHECK_S.

RETRY_S = 120.0              # after a failed visit only
BACKOFF_MAX_S = 1800.0       # repeated failures back off to 30 min
RECHECK_S = 1800.0           # a pair in place is checked again after this
_state = {"want": None, "since": 0.0, "next_ts": 0.0, "fails": 0,
          "done": None, "done_ts": 0.0}


def status():
    return dict(_state)


def reset():
    """Forget the retry clock and the suits in place (tests, restarts)."""
    _state.update(want=None, since=0.0, next_ts=0.0, fails=0, done=None, done_ts=0.0)


def resume(now=None):
    """Owner pause -> running (bot_app's resume command, the auto-resume included):
    forget the suits the actuator wore, so a manual suit change during the
    pause is re-read instead of trusted for RECHECK_S (CodeRabbit F5 on PR
    #13). The failure back-off stays: a pause is no reason to hammer a
    rejected tap."""
    _state.update(done=None, done_ts=0.0, since=time.time() if now is None else now)


SETTLE_S = 1.5        # a grid read right after a tap can be mid-redraw
FAIL_DIR = os.path.join("temp", "suits_fail")
FAIL_KEEP = 8
_last_img = [None]    # the frame behind the last _fresh_grid read


def _save_fail(img, problem):
    """Keep the last FAIL_KEEP frames whose grid stayed inconsistent
    (live 1364c36: the frames show what the reader saw)."""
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
    the frame right after a tap, gone a moment later). Every protocol read
    from a caller that has `sleep` goes through here, so no single frame after
    a tap decides anything."""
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
    """Open Suits, equip the wanted suits one slot at a time (a suit is freed
    only when no slot is free, and its slot is refilled at once), back to the
    mine. With two slots only the first two owned suits of `want` are worn.
    Returns (ok, note)."""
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
            if len(targets) > len(eq) == 2 and slots_full(grid):
                # Two worn and the rest capped: a two-slot account. Confirmed on
                # a second frame, or a mid-redraw read would skip the third suit.
                sleep(0.3)
                grid, problem = _fresh_grid(screen, sleep)
                if problem:
                    ok, note = False, problem
                else:
                    eq = grid_equipped(grid)
            slots = MAX_SUITS
            for _ in range(MAX_SUITS if ok else 0):
                if len(eq) == 2 and slots_full(grid):
                    slots = 2
                    targets = targets[:slots]
                name = next((n for n in targets if n not in eq), None)
                if name is None:
                    break
                dropped = None
                if len(eq) >= slots:
                    dropped = next((e for e in sorted(eq) if e not in targets), None)
                    if dropped is None:
                        ok, note = False, f"no slot to free for {name} (equipped {sorted(eq)})"
                        break
                    if not _toggle(screen, tap, sleep, log, dropped, False):
                        ok, note = False, f"{dropped} did not unequip"
                        break
                    eq.discard(dropped)
                if _toggle(screen, tap, sleep, log, name, True):
                    # read again: a two-slot account shows "Capped!" from here
                    grid, problem = _fresh_grid(screen, sleep)
                    if problem:
                        ok, note = False, problem
                        break
                    eq = grid_equipped(grid)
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


def settle(screen, tap, sleep, log, want, now=None, blocked=""):
    """Apply the wanted suits (a tuple of one to MAX_SUITS names, or None to
    leave the suits as they are) and return the record for the journal:
    {"status", "want", "hold_s", "fails", "why"}.

    `blocked` names why the menu must not open (paused, prestige); the suits
    keep their clock meanwhile. An exception inside the visit is a failure
    like any other: the back-off is stamped and nothing propagates."""
    now = time.time() if now is None else now
    if want is not None:
        want = tuple(name for name in want if name in SUITS)
        if not want or len(want) > MAX_SUITS or len(set(want)) != len(want):
            return {"status": "invalid", "want": None, "hold_s": 0.0, "fails": _state["fails"],
                    "why": "unknown or repeated suit"}
    changed = _state["want"] != want
    if want is not None and changed:
        _state.update(want=want, since=now)
    rec = {"status": "", "want": want, "fails": _state["fails"], "why": "",
           "hold_s": round(now - _state["since"], 1) if _state["want"] else 0.0}
    if want is None:
        rec["status"] = "leave"               # does not restart the clock
        return rec
    if _state["done"] == want and now - _state["done_ts"] < RECHECK_S:
        rec["status"] = "in place"
        return rec
    if now < _state["next_ts"]:               # set only by a failed visit
        rec["status"] = "wait"
        rec["hold_s"] = round(_state["next_ts"] - now, 1)
        return rec
    if blocked:
        rec["status"] = f"blocked ({blocked})"
        return rec
    try:
        ok, note = _apply_pair(want, screen, tap, sleep, log)
    except Exception as exc:                 # a visit must never escape: the back-off is the fix
        ok, note = False, f"error: {type(exc).__name__}: {exc}"
        log(f"[SUITS] {'+'.join(want)} visit raised ({note}); treated as a failed attempt")
    rec["why"] = note
    if ok:
        _state.update(done=want, done_ts=now, fails=0, next_ts=0.0)
        log(f"[SUITS] {'+'.join(want)} worn" + (f" ({note})" if note else ""))
        rec["status"] = "switched"
        return rec
    _state["fails"] += 1
    wait = RETRY_S if _state["fails"] < 3 else min(
        BACKOFF_MAX_S, RETRY_S * 2 ** (_state["fails"] - 2))
    _state.update(next_ts=now + wait, done=None)
    log(f"[SUITS] {'+'.join(want)} failed ({note}); next try in {wait:.0f} s"
        + (" - notice: backed off to 30 min" if wait >= BACKOFF_MAX_S else ""))
    rec.update(status="failed", fails=_state["fails"])
    return rec
