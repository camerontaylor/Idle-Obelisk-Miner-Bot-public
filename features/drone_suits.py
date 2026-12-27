# features/drone_suits.py - swap the drone suits the strategy's protocol names
"""Main menu -> Drones -> Suits tab: read the suit grid and wear the pair the
strategy's protocol names (phase 4d, docs/DRONE_SUIT_PROTOCOL.md).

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

Before 4d the reader found only row 1 and the Chain Bomber path replaced one
named suit for a golden clear (GRAINBOW_CHAIN_SUIT). The reader is now the
whole grid anchored on the panel's top border (the live interim since
2026-12-12 ~20:07); the protocol's pair replaces the single suit, so Elixir
in row 2 can no longer be mistaken for a free slot.

Two actuators, never both on one pass: the live interim pair switcher
(`manage_pair` / `queue_when_due`, SUIT_SWITCH) acts while
SUIT_PROTOCOL_ACTUATE is off, and `settle` (the strategy's protocol) acts
with it on. See "interim suit pairs (live)" below.

Callers hold the action lock (this navigates).
"""
import os
import time

import numpy as np

import config.app_state as state
import config.settings as s
from config import strategies
from features import floors, pins, ui_nav

SUITS = strategies.SUITS   # grid order (five per row); shared with the protocol rows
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


# ------------------------------------------------- interim suit pairs (live)
# LIVE on saturn-autoplay since 6108d3e / 79ae57f, restored unchanged in phase
# 4d (`docs/DRONE_SUIT_PROTOCOL.md` section 8): SUIT_SWITCH (Floors, default
# off) swaps the suits to the pair of the bomb in the auto-fire slot, and a
# failed visit queues `floor_manager` for when its retry wait ends.
#
# The two actuators are mutually exclusive and never both act on one call:
# SUIT_PROTOCOL_ACTUATE off -> this path is the only one that opens the
# Drones menu, and the protocol's settle() only journals its decision;
# SUIT_PROTOCOL_ACTUATE on -> settle() acts and every caller skips this path.
# Each keeps its own clock on purpose: the interim's is live and must not be
# reset by a shadowed protocol decision (and vice versa after a cutover).
# Owner 2026-12-16: Midas only with Plenty; every bomb that is not Plenty
# wears Elixir + Starburst (was Void + Elixir for the Veinmorpher). The
# protocol's stars_gold rows (config/strategies.py) say the same. Owner
# 2026-12-16: "I want the swap triggered and enacted immediately" - no hold
# before a swap and no wait after a successful one; only a failed visit waits
# (PAIR_RETRY_S, doubling to PAIR_BACKOFF_MAX_S).
# Owner 2026-12-20: Starburst only on a star park (the protocol's star_parked
# row); this bomb-only interim cannot see a park, so it names the other pair.
# Third suits (2026-12-22): as in the protocol rows.
PAIRS = {"plenty": ("chain", "midas", "elixir"), "veinmorph": ("elixir", "void", "veinseeker")}
PAIR_OTHER = ("elixir", "void", "veinseeker")   # every other known slot (exp, transmuter, off, ...)
PAIR_RETRY_S = 120.0         # after a failed visit only
PAIR_BACKOFF_MAX_S = 1800.0  # repeated failures back off to 30 min
PAIR_RECHECK_S = 1800.0      # a pair in place is checked again after this
_pair = {"want": None, "since": 0.0, "next_ts": 0.0, "fails": 0,
         "done": None, "done_ts": 0.0, "queued_at": 0.0}


def switching_allowed():
    """The strategy's `drones.switching` (owner toggle 2026-12-13): off means no
    suit changes from either actuator. The protocol reads it through the suit
    policy; the interim reads it here. An unreadable strategy allows (the
    interim keeps its own SUIT_SWITCH)."""
    try:
        from features.policy import strategy
        return strategy.current().drones.switching is not False
    except Exception:
        return True


def switch_enabled():
    """settings SUIT_SWITCH (Floors, live, default off) and the strategy's
    `drones.switching`: the interim pair switcher acts. Live key: read here at
    call time, never at import time."""
    return (str(getattr(s, "SUIT_SWITCH", "off")).strip().lower() == "on"
            and switching_allowed())


def pair_status():
    return dict(_pair)


def reset_pairs():
    _pair.update(want=None, since=0.0, next_ts=0.0, fails=0, done=None, done_ts=0.0, queued_at=0.0)


def interim_pair(applied):
    """The interim's pair for the slot: Plenty's, else the non-Plenty pair
    for any known slot (CodeRabbit on PR #96: Exp after Plenty must not keep
    Chain + Midas); None (an unknown slot) leaves the suits."""
    if applied is None:
        return None
    return PAIRS.get(applied, PAIR_OTHER)


def manage_pair(applied, screen, tap, sleep, log, now=None, blocked=""):
    """Interim (live): suits for the bomb in use (`applied`: the auto-fire
    slot after the floor manager's check). Returns a short status for the log.
    `blocked` names why the menu must not open (paused, prestige)."""
    now = time.time() if now is None else now
    if not switch_enabled():
        return "off"
    want = interim_pair(applied)
    if want is None:
        return "leave"                  # does not restart the pair clock
    if _pair["want"] != want:
        _pair.update(want=want, since=now)
    if _pair["done"] == want and now - _pair["done_ts"] < PAIR_RECHECK_S:
        return "in place"
    if now < _pair["next_ts"]:
        return f"next try in {_pair['next_ts'] - now:.0f} s"
    if blocked:
        return f"blocked ({blocked})"
    ok, note = _apply_pair(want, screen, tap, sleep, log)
    if ok:
        _pair.update(done=want, done_ts=now, fails=0, next_ts=0.0)
        log(f"[SUITS] {'+'.join(want)} for {applied}" + (f" ({note})" if note else ""))
        return "switched"
    _pair["fails"] += 1
    wait = PAIR_RETRY_S if _pair["fails"] < 3 else min(
        PAIR_BACKOFF_MAX_S, PAIR_RETRY_S * 2 ** (_pair["fails"] - 2))
    _pair.update(next_ts=now + wait, done=None)
    log(f"[SUITS] {'+'.join(want)} for {applied} failed ({note}); next try in {wait:.0f} s"
        + (" - notice: backed off to 30 min" if wait >= PAIR_BACKOFF_MAX_S else ""))
    return "failed"


def pair_due_at():
    """When the interim's wanted pair may be swapped next (a failed visit's retry wait),
    or None (no want, or the pair in place). The live branch calls this
    `due_at`; 4d names both clocks explicitly."""
    if _pair["want"] is None or (_pair["done"] == _pair["want"]):
        return None
    return _pair["next_ts"]


def queue_when_due(queue, now=None, timer=None):
    """Owner 2026-12-12 (interim): a bomb change queues the swap. One timer
    per due time calls `queue()` (a floor manager run) when the retry wait
    ends. Returns the delay or None."""
    import threading
    now = time.time() if now is None else now
    due = pair_due_at()
    if due is None or due <= now or abs(_pair["queued_at"] - due) < 1.0:
        return None
    _pair["queued_at"] = due
    t = (timer or threading.Timer)(due - now + 1.0, queue)
    t.daemon = True
    t.start()
    return due - now + 1.0


# ------------------------------------------------------------- the protocol
"""The protocol actuator (phase 4d, docs/DRONE_SUIT_PROTOCOL.md). The
strategy's protocol row names the wanted pair (features/policy/drones.suit);
this module only applies it. Owner 2026-12-16: a changed pair is swapped at
once, in the same floor check (no hold before a swap, no wait after a
successful one). Only a failed visit waits RETRY_S, and repeated failures
back off to BACKOFF_MAX_S, so a broken menu is not reopened on every floor
check. A pair already in place is checked again after RECHECK_S. The golden
clear that passed urgent=True (to skip the failure wait) went with Grainbow
(PR 1 of docs/COMBO_ROWS_PLAN.md), so no caller is urgent today.

The actuator is a shadow until SUIT_PROTOCOL_ACTUATE (Tuning, default off) is
on: the decision is journaled, the menu stays closed, and the interim pair
switcher above (SUIT_SWITCH) does the switching. With SUIT_PROTOCOL_ACTUATE
on this one acts and every caller skips the interim."""

RETRY_S = 120.0              # after a failed visit only
BACKOFF_MAX_S = 1800.0       # repeated failures back off to 30 min
RECHECK_S = 1800.0           # a pair in place is checked again after this
_state = {"want": None, "since": 0.0, "next_ts": 0.0, "fails": 0,
          "done": None, "done_ts": 0.0, "shadow_key": "unset"}


def protocol_actuate_enabled():
    """SUIT_PROTOCOL_ACTUATE (Tuning, default off): the protocol acts and the
    interim pair switcher (SUIT_SWITCH) is skipped. Off, the protocol is a
    shadow and the interim path above remains the only actuator.

    Off is deliberate (shadow before control, ARCHITECTURE_IMPLEMENTATION_PLAN
    section 1): the interim is what runs on saturn, and this actuator differs in
    how it holds and retries. Live key: read here at call time, never at import
    time."""
    if bool(getattr(s, "SUIT_PROTOCOL_ACTUATE", False)):
        return True
    # PR 3 of docs/COMBO_ROWS_PLAN.md: with COMBO_ROWS_ACTUATE on the combo
    # row's suits are applied by this one actuator and the interim pair
    # switcher is skipped.
    try:
        from features.policy import strategy
        return bool(strategy.combo_rows_actuate())
    except Exception:
        return False


def status():
    return dict(_state)


def reset_protocol():
    """Forget the retry clock and the pair in place (tests, restarts)."""
    _state.update(want=None, since=0.0, next_ts=0.0, fails=0, done=None, done_ts=0.0,
                  shadow_key="unset")


def resume_protocol(now=None):
    """Owner pause -> running (bot_app's resume command, the auto-resume included):
    forget the pair the actuator wore, so a manual suit change during the
    pause is re-read instead of trusted for RECHECK_S (CodeRabbit F5 on PR
    #13). The failure back-off stays: a pause is no reason to hammer a
    rejected tap. The interim's clock is left alone."""
    _state.update(done=None, done_ts=0.0, since=time.time() if now is None else now, shadow_key="unset")


def protocol_due_at():
    """When the protocol's wanted pair may be swapped next (a failed visit's retry wait),
    or None (no want, or the pair is in place)."""
    if _state["want"] is None or _state["done"] == _state["want"]:
        return None
    return _state["next_ts"]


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


def settle(screen, tap, sleep, log, want, now=None, urgent=False, blocked=""):
    """Apply the wanted suits (a tuple of one to MAX_SUITS names, or None to
    leave the suits as they are) and return the record for the journal:
    {"status", "want", "hold_s", "fails", "why"}.

    `urgent` skips the failure back-off check (the golden clear that used it
    is gone, PR 1 of docs/COMBO_ROWS_PLAN.md; no caller passes it now).
    `blocked` names why the menu
    must not open (paused, prestige); the pair keeps its clock meanwhile, and
    it is honoured for an urgent call too (a golden clear during a prestige
    leaves the suits alone). An exception inside the visit is a failure like
    any other: the back-off is stamped and nothing propagates."""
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
    if not protocol_actuate_enabled():
        rec["status"] = "shadow"
        if _state.get("shadow_key") != want:   # once per decision, not on every floor check
            _state["shadow_key"] = want
            log("[SUITS] SUIT_PROTOCOL_ACTUATE off: shadow only, no Drones menu"
                + (f" (would wear {'+'.join(want)})" if want else " (leave)"))
        return rec
    if want is None:
        rec["status"] = "leave"               # does not restart the pair clock
        return rec
    if _state["done"] == want and now - _state["done_ts"] < RECHECK_S:
        rec["status"] = "in place"            # also an urgent call: no needless menu visit
        return rec
    if not urgent and now < _state["next_ts"]:   # set only by a failed visit
        rec["status"] = "wait"
        rec["hold_s"] = round(_state["next_ts"] - now, 1)
        return rec
    if blocked:                              # also for an urgent call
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
