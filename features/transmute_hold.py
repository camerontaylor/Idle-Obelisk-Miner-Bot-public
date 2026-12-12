# features/transmute_hold.py - slow-fire the Transmuter while Plenty auto-fires
"""
Owner 2026-12-11 (setting TRANSMUTE_HOLD): like the mine holds, but the
background input fires the Transmuter Bomb in the bomb panel's slow fire mode
while the game's own auto-fire runs Bomb of Plenty. If it works, variations of
it replace plain Plenty or Transmuter auto-fire. Three variants to compare:

  long       hold Fire until anything else needs the screen: the finger stays
             down (core.tapper.hold_until) until the action lock is taken, a
             workflow waits for it, any other input is queued (a star tap),
             the bot pauses, or TRANSMUTE_HOLD_MAX_S passes (then the screen
             is checked again and the next hold starts);
  pulse      one Fire tap every TRANSMUTE_HOLD_TAP_EVERY_MS;
  alternate  one Fire tap, then a mine-field hold of TRANSMUTE_HOLD_MINE_MS,
             once per TRANSMUTE_HOLD_CYCLE_MS (a variant for hard floors).

Owner 2026-12-11: a single Fire tap fires one charge; held in slow mode Fire
fires one per 1.25 s, the same rate as auto-fire (so a hold doubles the
marking: Plenty from auto-fire, the Transmuter from the hold); held in rapid
mode it fires hundreds per second - never hold outside slow mode.

The bomb itself is not decided here since phase 3c: `step()` reads the
background input the last decision carries (`floors.last_decision[...].hand`,
features/policy/autofire.py `hand`). Today that is `{"bomb": "transmuter",
"style": "hold"}` while Plenty is on auto-fire; an inverted hold (designed
on saturn-autoplay, not built here) would name a pressed bomb instead. Only
the pairs in `HANDS` are actuated; a decision older than `HAND_MAX_AGE_S`
counts as none. What the frame must still show (on the mine, the panel, the
bomb selected, slow mode, charges left) is checked here.

Rules, as for the mine holds:
  - only while the decision names a background input (the hold it used to
    read off the slot: Bomb of Plenty on auto-fire), the mine HUD is up, the
    floor is known (and at least TRANSMUTE_HOLD_MIN_FLOOR), no rainbow shows,
    the bot is not paused, the action lock is free and no workflow waits;
  - the holds and taps are passive inputs: they go out only if no other input
    was sent since the frame they were checked on, and never take the lock;
  - every Fire input needs the frame to show the Transmuter selected (gold
    frame) and the fire mode on slow. In Fire All mode two Fire taps would
    fire every charge, and a hold in rapid mode fires hundreds per second,
    so nothing is sent without both.

Setup (select the Transmuter, cycle the fire mode to slow, open the panel if
closed) changes the UI, so it takes the action lock, without waiting for it,
at most every SETUP_RETRY_S. The bomb rotation sets Fire All again and
selects other bombs; the next setup puts the Transmuter back.

Measurement: features/resource_panel.py tags its rows with status() (e.g.
"long:holding"); the five-minute summary logs holds, seconds held, taps and
the Transmuter / Plenty counts read from the frames.
"""
import threading
import time

import cv2

import config.app_state as state
import config.settings as s
from core.file_logger import bot_log

SLOT = "transmute_hold_scr"
MODES = ("long", "pulse", "alternate")
FIRE = (658, 1413)                 # Fire / Fire All button (docs/AUTOPLAY.md bomb panel)
MODE_BTN = (658, 1328)             # fire-mode button: Fire All / rapid / slow
MODE_ROI = (590, 1290, 740, 1370)
SLOW_TPL = "workflows/bomb_interface/mode/slow_mode_tpl.png"
TRANSMUTER = (681, 1231)           # floors.AF_BOMBS["transmuter"]
TRANSMUTER_TPL = "workflows/bomb_interface/transmute_bomb_tpl.png"
BOMB_ROI = (100, 1080, 740, 1290)  # floors.BOMB_ROI
TAP_MS = 100                       # one Fire tap
# v2.2.62 patch notes: "Use Item / Fire Bomb must be pressed before holding
# works" - the long variant taps Fire once before each hold.
PRIME_TAP = True
IDLE_S = 2.0
SETTLE_S = 0.6
SETUP_RETRY_S = 20.0
SUMMARY_EVERY_S = 300.0
# pulse / alternate: no frame reuse (coordinator 2026-12-12, tap safety): the
# bomb rotation and other workflows can switch the fire mode (Fire All spends
# the whole stock) or the selection without a tapper input this worker sees,
# so every Fire tap needs "Transmuter selected + slow" on a fresh frame.
# (Was REUSE_S = 3.0: a verified frame reused for up to 3 s.)
WAIT_LOG_EVERY_S = 60.0

_thread = None
_stop_evt = threading.Event()
_status = "off"


class _Host:
    def __init__(self):
        self.reason = None        # last blocked reason (logged on change)
        self.wait_log_ts = 0.0    # last "waiting" line (at most one a minute)
        self.phase = "idle"
        self.setup_ts = 0.0
        self.holds = 0            # since the last summary
        self.held_s = 0.0
        self.taps = 0
        self.mine_holds = 0
        self.skipped = 0
        self.yields = 0           # a hold lifted for another input / the lock
        self.setups = 0
        self.last_fire_ts = 0.0   # last Fire tap (cycle timing)
        self.cycle_sum = 0.0      # Fire-to-Fire intervals in the window (pulse / alternate)
        self.cycle_n = 0
        self.counts_first = {}    # bomb -> first count read in the window
        self.counts_last = {}
        self.summary_ts = time.time()


def mode():
    m = str(getattr(s, "TRANSMUTE_HOLD", "off")).strip().lower()
    return m if m in MODES else "off"


def status():
    """Short tag for logs and the resource panel log, e.g. "long:holding"."""
    return _status


def _set_status(host, phase):
    global _status
    host.phase = phase
    m = mode()
    _status = m if m == "off" else f"{m}:{phase}"


def busy():
    """Another feature has or wants the game, or a rainbow is showing."""
    if getattr(state, "automation_paused", False):
        return "paused"
    lock = state.ingame_action_lock
    if lock.locked():
        return "action lock busy"
    if getattr(state, "workflows_waiting", None):
        return "a workflow waits for the lock"
    try:
        from features import catcher
        if catcher.rainbow_lasting() > 0:
            return "rainbow floor"
    except Exception:
        pass
    return ""


def blocked(floor=None):
    """Why nothing may go out now ("" when it may), before any capture."""
    if mode() == "off":
        return "off"
    if getattr(state, "emulator_restarting", False):
        return "emulator restarting"
    if not getattr(state, "game_running", False):
        return "game not running"
    hand = _hand()
    if not hand:
        return "no background input in the decision"
    if (hand.get("bomb"), hand.get("style")) not in HANDS:
        return f"hand {hand.get('style')} {hand.get('bomb')} not supported"
    if floor is None:
        from features import detect_floor
        floor = detect_floor.known_floor()
    if floor is None:
        return "floor unknown"
    lowest = int(getattr(s, "TRANSMUTE_HOLD_MIN_FLOOR", 0) or 0)
    if lowest > 0 and int(floor) < lowest:
        return f"floor {int(floor)} above TRANSMUTE_HOLD_MIN_FLOOR {lowest}"
    return busy()


HANDS = {("transmuter", "hold")}                        # (bomb, style) pairs this worker actuates
HAND_MAX_AGE_S = 90.0        # a decision older than this is not acted on (the
                             # auto-fire check refreshes it every few seconds)


def _decision(now=None):
    """The last auto-fire decision while it is fresh (HAND_MAX_AGE_S), or
    None. Read only: the worker no longer decides which bomb to fire (phase
    3c). A decision older than HAND_MAX_AGE_S counts as none: nothing has
    refreshed the bomb since, so acting on it would act on a stale picture."""
    try:
        from features import floors
        last = getattr(floors, "last_decision", None)
        decision = last[0] if last else None
        made = float(getattr(floors, "last_decision_ts", 0.0) or 0.0)
        if decision is None or not made or (time.time() if now is None else now) - made > HAND_MAX_AGE_S:
            return None
        return decision
    except Exception:
        return None


def _hand(now=None):
    """The background input the last decision carries, or None (no fresh
    decision, or one that names no hand). There is no fallback to a held
    Transmuter (review follow-up 1, B1): without a decision the worker idles,
    so an expired decision can never leave Fire held on its own."""
    decision = _decision(now)
    return getattr(decision, "hand", None) if decision is not None else None


def _slot_bomb(now=None):
    """The bomb the decision put on auto-fire (the hand is the other one), or
    None. The worker fires nothing unless the panel shows this bomb on
    auto-fire (`step`): otherwise it could hold Fire while the slot runs Exp,
    the Veinmorpher or nothing at all."""
    decision = _decision(now)
    return getattr(decision, "bomb", None) if decision is not None else None


def _found(gray, tpl, roi, thr):
    from features import floors
    return floors._found(gray, tpl, roi, thr)


def read(img):
    """What the frame shows: dict(on_mine, rainbow, panel, selected, slow,
    counts, auto, slot). `slot` is the bomb on auto-fire, None when auto-fire
    is off or the icon is unsure. Pure apart from template matching."""
    from features import bomb_select, catcher, floors
    out = {"on_mine": False, "rainbow": False, "panel": False,
           "selected": False, "slow": False, "counts": {},
           "auto": False, "slot": None}
    if img is None:
        return out
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    out["on_mine"] = bool(floors.on_mine(gray))
    if not out["on_mine"]:
        return out
    out["rainbow"] = bool(catcher.rainbow_burst(img)[0])
    out["panel"] = bool(_found(gray, TRANSMUTER_TPL, BOMB_ROI, 0.8)["found"])
    if out["panel"]:
        out["selected"] = bool(bomb_select.selected_at(img, *TRANSMUTER)[0])
        out["slow"] = bool(_found(gray, SLOW_TPL, MODE_ROI, 0.8)["found"])
        out["auto"] = bool(_found(gray, floors.AF_STOP, floors.AF_ROI, 0.85)["found"])
        if out["auto"]:
            out["slot"] = floors.slot_bomb(gray)     # None: the icon is unsure
        for name in ("transmuter", "plenty"):
            n = floors._bomb_count(img, name)
            if n is not None:
                out["counts"][name] = n
    return out


_YIELDS = ("action lock busy", "a workflow waits for the lock")


def _note(host, reason, log):
    """Log each change of reason (start, stop, what it waits for); giving
    way to another feature is counted in the summary, not logged."""
    if reason in _YIELDS or reason == host.reason:
        return
    now = time.time()
    if not reason:
        log(f"[TRANSMUTE_HOLD] {mode()}: firing the Transmuter (slow) while Plenty auto-fires")
    elif host.reason == "":
        log(f"[TRANSMUTE_HOLD] stopped: {reason}")
    elif not (reason == "off" and host.reason is None):
        # what it waits for flips with every menu a workflow opens: at most one line a minute
        if now - host.wait_log_ts < WAIT_LOG_EVERY_S:
            host.reason = reason
            return
        log(f"[TRANSMUTE_HOLD] waiting: {reason}")
    host.wait_log_ts = now if reason else host.wait_log_ts
    host.reason = reason


def _summary(host, now, log):
    if now - host.summary_ts < SUMMARY_EVERY_S:
        return
    if host.holds or host.taps or host.mine_holds or host.setups or host.skipped:
        spent = " ".join(f"{k} {host.counts_first[k]}->{host.counts_last[k]}"
                         for k in sorted(host.counts_first) if k in host.counts_last)
        cyc = (f", cycle {host.cycle_sum / host.cycle_n:.2f}s avg over {host.cycle_n}"
               if host.cycle_n else "")
        log(f"[TRANSMUTE_HOLD] {mode()}: {host.holds} hold(s) {host.held_s:.0f}s, {host.taps} Fire tap(s), "
            f"{host.mine_holds} mine hold(s), {host.skipped} skipped, gave way {host.yields} time(s), "
            f"{host.setups} setup(s) in the last {(now - host.summary_ts) / 60:.0f} min{cyc}"
            + (f"; counts {spent}" if spent else ""))
    host.holds = host.taps = host.mine_holds = host.skipped = host.yields = host.setups = 0
    host.held_s = 0.0
    host.cycle_sum, host.cycle_n = 0.0, 0
    host.counts_first, host.counts_last = {}, {}
    host.summary_ts = now


def _setup(view, screen, tap, sleep, log, hand=None):
    """Under the action lock (not waited for): open the panel, select the
    hand's bomb, cycle the fire mode to slow. Returns "ok" or why not."""
    from features import bomb_select, floors
    lock = state.ingame_action_lock
    if busy() or not lock.acquire(blocking=False):
        return "busy"
    try:
        img = screen()
        view = read(img)
        if not view["on_mine"]:
            return "not on the mine"
        hand = hand or _hand()
        if not hand:
            return "no background input in the decision"
        if not view["panel"]:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            m = _found(gray, floors.BOMB_CLOSED, floors.BOMB_TOGGLE_ROI, 0.8)
            if not m["found"]:
                return "bomb panel not found"
            tap(m["cx"], m["cy"], "bomb panel")
            sleep(0.6)
            view = read(img := screen())
            if not view["panel"]:
                return "bomb panel did not open"
        if not view["selected"]:
            tap(*TRANSMUTER, "transmuter slot")
            sleep(0.5)
            img = screen()
            if not bomb_select.selected_at(img, *TRANSMUTER)[0]:
                return "Transmuter not selected"
            view = read(img)
        for _ in range(3):
            if view["slow"]:
                break
            tap(*MODE_BTN, "fire mode")
            sleep(0.6)
            view = read(screen())
        if not view["slow"]:
            return "slow fire mode not reached"
        if not view["selected"]:
            return "Transmuter not selected"
        log(f"[TRANSMUTE_HOLD] setup: {hand['bomb'].capitalize()} selected, fire mode slow")
        return "ok"
    finally:
        lock.release()


def _default_io():
    from core import tapper
    from core.screen_cache import get_screen

    def screen():
        before = time.time()
        img, _w, _h = get_screen(SLOT, max_age=0.0, force=True, color=True)
        return img, before

    def tap(x, y, name=None):          # active input (setup, under the action lock)
        return tapper.tap(x, y, jitter=3, name=name)

    def ptap(x, y, since, ms):         # passive tap / hold
        return tapper.passive_tap(x, y, since, SETTLE_S, 3, hold_ms=ms)

    def hold(x, y, since, stop, max_s):
        return tapper.hold_until(x, y, since, stop, max_s, SETTLE_S, 3)

    return {"screen": screen, "tap": tap, "ptap": ptap, "hold": hold, "sleep": _stop_evt.wait,
            "clock": time.time}


def step(host, io=None, log=None, now=None):
    """One frame and one round of the current variant. Returns seconds to
    wait. `io` (tests): screen() -> (img, ts), tap(x, y, name), ptap(x, y,
    since, ms) -> "tapped"|"skipped"|"failed", hold(x, y, since, stop, max_s)
    -> (result, held_s, why), sleep(s)."""
    log = log or (lambda m: bot_log(m, "TXT"))
    io = io or _default_io()
    clock = io.get("clock", time.time)
    start = clock()                     # the cycle runs from here (capture included)
    now = start if now is None else now
    _summary(host, now, log)
    m = mode()
    reason = blocked()
    if reason:
        _note(host, reason, log)
        _set_status(host, "off" if m == "off" else "blocked")
        return IDLE_S
    # Review follow-up 1 (B2): no frame is reused. The bomb rotation (Fire All
    # every 10 min) changes the fire mode and the selection with no input of
    # ours, so a frame older than this cycle cannot vouch for either: every
    # Fire tap below follows a capture that just showed the Transmuter
    # selected and the mode on slow.
    img, ts = io["screen"]()
    view = read(img)
    for name, n in view["counts"].items():
        host.counts_first.setdefault(name, n)
        host.counts_last[name] = n
    hand = _hand()                         # blocked() read it, but it can expire
    if not hand:                           # meanwhile: never fire on a stale one
        _note(host, "no background input in the decision", log)
        _set_status(host, "waiting")
        return IDLE_S
    why = ("no frame" if img is None else "not on the mine" if not view["on_mine"]
           else "rainbow floor" if view["rainbow"]
           else "Transmuter empty" if view["counts"].get(hand["bomb"]) == 0 else "")
    if not why:
        # Review follow-up 1 (B1): refuse unless the panel shows the decision's
        # own slot bomb on auto-fire. Holding Fire while the slot runs Exp, the
        # Veinmorpher or nothing would spend the held Transmuter for no reason.
        slot_want = _slot_bomb()
        if slot_want is None:                  # fail closed: no slot, no Fire
            why = "the decision names no auto-fire slot"
        elif not (view["auto"] and view["slot"] == slot_want):
            why = (f"auto-fire shows {view['slot'] or 'nothing'}, the decision put {slot_want} in the slot"
                   if view["auto"] else f"auto-fire is off, the decision put {slot_want} in the slot")
    if why:
        _note(host, why, log)
        _set_status(host, "waiting")
        return IDLE_S
    if not (view["panel"] and view["selected"] and view["slow"]):
        if now - host.setup_ts < SETUP_RETRY_S:
            _set_status(host, "waiting")
            return IDLE_S
        host.setup_ts = now
        _set_status(host, "setup")
        result = _setup(view, lambda: io["screen"]()[0], io["tap"], io["sleep"], log)
        if result != "ok":
            _note(host, f"setup: {result}", log)
        else:
            host.setups += 1
        return 0.3
    _note(host, "", log)
    if m in ("pulse", "alternate"):
        return _fire(host, io, m, ts, start, clock)
    if m == "long":
        _set_status(host, "holding")
        max_s = float(getattr(s, "TRANSMUTE_HOLD_MAX_S", 20.0))
        if PRIME_TAP:
            if io["ptap"](FIRE[0], FIRE[1], ts, TAP_MS) != "tapped":
                host.skipped += 1
                return 0.3
            host.taps += 1
        result, held, lifted = io["hold"](FIRE[0], FIRE[1], ts,
                                          lambda: bool(busy()) or mode() != "long", max_s)
        if result == "held":
            host.holds += 1
            host.held_s += held
            if lifted in ("input", "stop"):
                host.yields += 1
        else:
            host.skipped += 1
        return 0.05
    return 0.05


def _note_fire(host, at):
    """Fire-to-Fire interval for the summary (consecutive cycles only)."""
    if host.last_fire_ts and at - host.last_fire_ts < 3.0:
        host.cycle_sum += at - host.last_fire_ts
        host.cycle_n += 1
    host.last_fire_ts = at


def _fire(host, io, m, ts, start, clock):
    """One pulse / alternate cycle on a verified frame (captured at `ts`).
    The cycle (TRANSMUTE_HOLD_TAP_EVERY_MS / _CYCLE_MS) runs from `start`,
    the beginning of the step, so the capture and checks are inside it."""
    if m == "pulse":
        _set_status(host, "tapping")
        if io["ptap"](FIRE[0], FIRE[1], ts, TAP_MS) == "tapped":
            host.taps += 1
            _note_fire(host, clock())
        else:
            host.skipped += 1
            return 0.3
        every = int(getattr(s, "TRANSMUTE_HOLD_TAP_EVERY_MS", 1250)) / 1000.0
        return max(0.02, every - (clock() - start))
    # alternate: Fire tap, then a mine-field hold, once per cycle
    _set_status(host, "alternating")
    if io["ptap"](FIRE[0], FIRE[1], ts, TAP_MS) != "tapped":
        host.skipped += 1
        return 0.3
    host.taps += 1
    _note_fire(host, clock())
    if busy():
        return 0.05
    from features import mine_holds
    mx, my = mine_holds.HOLDS[0]
    mine_ms = int(getattr(s, "TRANSMUTE_HOLD_MINE_MS", 700))
    if io["ptap"](mx, my, ts, mine_ms) == "tapped":
        host.mine_holds += 1
    else:
        host.skipped += 1
    cycle = int(getattr(s, "TRANSMUTE_HOLD_CYCLE_MS", 1250)) / 1000.0
    return max(0.02, cycle - (clock() - start))


def _worker():
    bot_log("[TRANSMUTE_HOLD] worker started", "TXT")
    host = _Host()
    _stop_evt.wait(5.0)
    while not _stop_evt.is_set():
        try:
            wait = step(host)
        except Exception as exc:
            bot_log(f"[TRANSMUTE_HOLD] error: {type(exc).__name__}: {exc}", "FULL")
            wait = IDLE_S
        _stop_evt.wait(wait)


def start():
    """Start the worker (idempotent); it idles while TRANSMUTE_HOLD is off."""
    global _thread
    if _thread is not None:
        return
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="transmute-hold-worker")
    _thread.start()
