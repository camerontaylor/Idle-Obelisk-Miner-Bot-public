# features/transmute_hold.py - slow-fire the Transmuter while Plenty auto-fires
"""
The Transmuter pulse (owner 2026-12-11, then the combo rows of
docs/COMBO_ROWS_PLAN.md): while the game's own auto-fire runs the row's bomb,
a background input fires the Transmuter Bomb in the bomb panel's slow fire
mode, one Fire tap per auto tick, so the set is marked just before the auto
bomb clears it. With clicks on the row, rapid mine presses follow each landing
(docs/PULSE_CLICKS.md).

How a tap is timed is TRANSMUTE_HOLD_PULSE_TIMING:
  interval   one Fire tap per auto-fire period, not aligned to it (`_fire`);
  phase      timed from the auto-fire timer bar (`_pulse_phase`,
             features/hold_phase.py);
  react      from the emulator's pushed frames (`_pulse_react`,
             docs/TRANSMUTE_REACT_PLAN.md), phase where it cannot run.

Whether there is a pulse at all is the combo row's answer, not a setting. The
worker reads the row from the fresh decision (`Decision.combo["row_value"]`,
plan section 11.4) and resolves its `pulse` and `extra.clicks` on its own
exact floor with `combos.resolve(row, floor, True)`, so a floor step takes
effect on the next tick. No fresh decision, a decision without a row (a forced
prestige bomb, a row error) or a row that does not validate: nothing goes out.
The other hold modes (alternate, transmute+pulse with its press scheduler, and
before them the long hold) are gone (PR 5 of the plan).

Owner 2026-12-11: a single Fire tap fires one charge; held in slow mode Fire
fires one per 1.25 s, the same rate as auto-fire; held in rapid mode it fires
hundreds per second - never hold outside slow mode.

The bomb itself is not decided here: `_step()` reads the background input the
last decision carries (`floors.S.last_decision[...].hand`), `{"bomb":
"transmuter", "style": "hold"}`. A decision older than `HAND_MAX_AGE_S` counts
as none. What the frame must still show (on the mine, the panel, the bomb
selected, slow mode, charges left) is checked here.

Rules, as for the mine holds:
  - only while the decision names the hand, the mine HUD is up, the bot is not
    paused, the action lock is free and no workflow waits. A rainbow or star
    shower changes nothing (owner 2026-12-12: it only means more ore for that
    tick);
  - the taps are passive inputs: they go out only if no other input was sent
    since the frame they were checked on, and never take the lock;
  - every Fire input needs the frame to show the Transmuter selected (gold
    frame) and the fire mode on slow. In Fire All mode two Fire taps would
    fire every charge, and a hold in rapid mode fires hundreds per second,
    so nothing is sent without both.

Setup (select the Transmuter, cycle the fire mode to slow, open the panel if
closed) changes the UI, so it takes the action lock, without waiting for it,
at most every SETUP_RETRY_S after one that failed. The bomb rotation sets Fire All again and
selects other bombs; the next setup puts the Transmuter back.

Measurement: features/resource_panel.py tags its rows with status() (e.g.
"pulse:tapping"); the five-minute summary logs taps and the Transmuter /
Plenty counts read from the frames.
"""
import json
import os
import threading
import time

import cv2

import config.app_state as state
import config.settings as s
from core.file_logger import bot_log
from features import pulse_react, pulse_record
from game.bombs import BOMB_NAMES

SLOT = "transmute_hold_scr"
FIRE = (658, 1413)                 # Fire / Fire All button (docs/AUTOPLAY.md bomb panel)
MODE_BTN = (658, 1328)             # fire-mode button: Fire All / rapid / slow
MODE_ROI = (590, 1290, 740, 1370)
SLOW_TPL = "workflows/bomb_interface/mode/slow_mode_tpl.png"
TRANSMUTER = (681, 1231)           # floor_slot.AF_BOMBS["transmuter"]
# the fire-mode icon (docs/AUTOPLAY.md bomb panel; config_workflows bomb_fire_all_mode)
MODE_TPLS = {"slow": SLOW_TPL, "rapid": "workflows/bomb_interface/mode/rapid_mode_tpl.png",
             "fireall": "workflows/bomb_interface/mode/fireall_mode_tpl.png"}
MODE_THR = 0.8
TRANSMUTER_TPL = "workflows/bomb_interface/transmute_bomb_tpl.png"
BOMB_ROI = (100, 1080, 740, 1290)  # floors.BOMB_ROI
TAP_MS = 100                       # one Fire tap
IDLE_S = 2.0
SETTLE_S = 0.6
SETUP_RETRY_S = 20.0               # after a setup whose taps did not work
SETUP_AGAIN_S = 2.0                # after one that worked: a workflow may undo it at once
SETUP_NO_INPUT = ("busy", "not on the mine")   # a setup that sent nothing: no wait of its own
# Owner 2026-12-19: free Cherry stacks (every panel count green) go to a
# Battery Fire All, not to the slow Fire taps of the pulse:
# the hold stops and queues CHERRY_SPEND_WORKFLOW. Owner 2026-12-28: "No timer
# after fire all, if it is just run when cherry charges exist", so once the
# counts were white the next stack is spent at once; CHERRY_RETRY_S only gives a
# queued run (~4 s) time to finish. After CHERRY_MAX_TRIES spends that leave the
# counts green (or with the Battery empty) the pulse goes on until they turn
# white again.
# Same day: a stack below 5 is spent by the worker itself (_cherry_inline):
# select the Battery, one Fire per charge, select the Transmuter.
CHERRY_SPEND_WORKFLOW = "bomb_spend_cherry"
CHERRY_RETRY_S = 6.0
CHERRY_INLINE_MAX = 4
CHERRY_SHOW_S = 0.25               # a selection or a spent charge shows within this (33-47 ms measured)
CHERRY_MAX_TRIES = 3
BATTERY = (320, 1131)               # workflows._BOMB_SLOTS["battery"]
# the spend workflow wants the lock: a yield like a waiting workflow (not
# logged as a wait; the queue line says it)
CHERRY_WAIT = "free Cherry charges: waiting for the Battery Fire All"
SUMMARY_EVERY_S = 300.0
# No frame reuse (coordinator 2026-12-12, tap safety): the
# bomb rotation and other workflows can switch the fire mode (Fire All spends
# the whole stock) or the selection without a tapper input this worker sees,
# so every Fire tap needs "Transmuter selected + slow" on a fresh frame.
# (Was REUSE_S = 3.0: a verified frame reused for up to 3 s.)
WAIT_SETTLE_S = 3.0                # a new blocking reason is logged once it held this long
_thread = None
_stop_evt = threading.Event()
_status = "off"
_ROW_MALFORMED = object()          # the decision's row does not validate
_ROW_NONE = object()               # the decision has no row in charge (forced prestige, row error)
_bad_row_msg = None                # the last malformed row logged (once per message)
_UNSET = object()                  # argument omitted: read the fresh decision / known floor


class _Host:
    def __init__(self):
        self.reason = None        # last blocked reason (logged on change)
        self.reason_ts = 0.0      # when `reason` was first seen
        self.logged_reason = None # the reason the log shows now
        self.phase = "idle"
        self.setup_ts = 0.0
        self.setup_wait = SETUP_RETRY_S   # the next setup waits this long after setup_ts
        self.cherry_ts = -1e9     # last Battery Fire All queued for free Cherry stacks
        self.cherry_tries = 0     # ... queued or spent by hand since the counts were last seen white
        self.cherry_inline = self.cherry_failed = self.cherry_spent = self.cherry_fireall = 0   # summary
        self.cherry_s = 0.0       # ... time the worker's own spends took
        self.taps = 0
        self.rainbow_frame = False  # this step's frame showed a rainbow (trace only)
        self.tap_start = 0.0      # clock just before the last tap call
        self.frame_capture_s = None
        self.frame_arrival = None  # clock when this step's frame arrived (phase timing)
        self.step_why = ""         # the last step's reason (_note), yields included
        self.asked_ts = -1e9      # monotonic: the last request for a fresh decision
        self.skipped = 0
        self.setups = 0
        self.last_fire_ts = 0.0   # last Fire tap (cycle timing)
        self.cycle_sum = 0.0      # Fire-to-Fire intervals in the window
        self.cycle_n = 0
        self.counts_first = {}    # bomb -> first count read in the window
        self.counts_last = {}
        self.summary_ts = time.time()
        # TRANSMUTE_HOLD_PULSE_TIMING phase (owner 2026-12-16): the pulse's clock
        self.speed_floor = None   # (floor, factor) the speed factor was last taken from
        self.speed_factor = 1.0   # the floor's share of GAME_SPEED (_clock_period)
        self.pulse_clock = None   # hold_phase.PhaseClock for the pulsed Transmuter
        self.pulse_bar_at = -1e9  # last bar read on a pulse frame (monotonic)
        self.pulse_last_landing = -1e9   # the auto landing the last phase pulse was timed against
        self.pulse_late = 0.0     # how much earlier a tap is called (integral of its lateness)
        self.pulse_phase = 0      # phase-timed pulse taps (since the last summary)
        self.pulse_fallback = 0   # ... interval taps while the bar was unreadable
        self.pulse_skips = 0      # ... planned taps skipped (busy input, interrupted wait)
        self.pulse_late_sum = 0.0
        # pulse clicks (docs/PULSE_CLICKS.md): rapid manual mine presses after
        # each phase pulse's auto landing (the row's clicks, gRPC only)
        self.clicks_sent = 0      # presses sent (since the last summary)
        self.clicks_skipped = 0   # burst attempts skipped (interrupted wait, gate, busy, failed tap)
        self.click_bursts = 0     # bursts that sent at least one press
        self.click_gate_off = 0   # bursts skipped by the marks gate
        self.click_refreshes = 0  # fresh frames taken mid-burst (the pulse frame aged out)
        # pulse timing react (features/pulse_react.py)
        self.react = None         # the open frame stream (pulse_record.Watch)
        self.react_mem = None     # pulse_react.Memory
        self.react_used = -1e9    # last time the loop ran (monotonic)
        self.react_off_until = 0.0    # back on the clock until then (monotonic)
        self.react_off = False    # ... and that was logged


def _row(now=None):
    """The combo row of the fresh decision.

    None when there is no fresh decision. `_ROW_NONE` when the decision has no
    row in charge (`combo` missing or carrying no `row_value`: a forced
    prestige bomb, or a check whose rows could not decide). `_ROW_MALFORMED`,
    logged once, when the row does not validate. Each of the three means that
    nothing goes out."""
    global _bad_row_msg
    decision = _decision(now)
    if decision is None:
        return None
    combo = getattr(decision, "combo", None)
    from features.policy import combos
    if not isinstance(combo, dict) or combo.get("row_value") is None:
        _bad_row_msg = None
        return _ROW_NONE
    try:
        row = combos.validate_row(combo.get("row_value"))
    except Exception as exc:
        msg = f"{type(exc).__name__}: {exc}"
        if msg != _bad_row_msg:
            _bad_row_msg = msg
            try:
                bot_log(f"[TRANSMUTE_HOLD] malformed combo row: {msg}", "TXT")
            except Exception:
                pass
        return _ROW_MALFORMED
    _bad_row_msg = None
    return row


def _row_mode(row):
    """A combo row's mode: "pulse" when it uses the pulse at any floor
    (base or a step), else "off". No row and a malformed row read as "off"."""
    if row is None or row is _ROW_MALFORMED or row is _ROW_NONE:
        return "off"
    if row["pulse"] == "transmuter":
        return "pulse"
    if any(step.get("pulse") == "transmuter" for step in (row.get("steps") or ())):
        return "pulse"
    return "off"


def _row_parts(row, floor):
    """The row's exact parts on this floor, or None (no row, malformed row).
    Unknown floor (None): the parts of combos.resolve for a guessed floor, a
    pulse only when every step has it and then the most clicks any step names
    (owner 2026-12-27: "Do send pulse clicks if in doubt.")."""
    if row is None or row is _ROW_MALFORMED or row is _ROW_NONE or isinstance(floor, bool):
        return None
    if floor is None:
        from features.policy import combos
        return combos.resolve(row, None, False)
    try:
        number = int(floor)
    except (TypeError, ValueError):
        return None
    from features.policy import combos
    return combos.resolve(row, number, True)


def mode(row=_UNSET, now=None):
    """"pulse" when the fresh decision's row uses the pulse at any floor,
    else "off"."""
    if row is _UNSET:
        row = _row(now)
    return _row_mode(row)


def floor_mode(floor, row=_UNSET, now=None):
    """"pulse" or "off" on this floor, from combos.resolve(row, floor, True).
    An unknown floor (None) takes the row's answer for a guessed floor: a
    pulse only when the row has it on every floor."""
    if row is _UNSET:
        row = _row(now)
    parts = _row_parts(row, floor)
    if parts is None:
        return "off"
    return "pulse" if parts["pulse"] == "transmuter" else "off"


def _known_floor():
    from features import detect_floor
    return detect_floor.known_floor()


def status():
    """Short tag for logs and the resource panel log, e.g. "pulse:tapping" or
    "pulse@react+taps:tapping" (the timing, then the phase)."""
    return _status


def _set_status(host, phase, tag=None, row=_UNSET, now=None):
    """`tag` replaces the mode part (the clocked pulses name their timing and
    clicks so tools/resource_rates.py separates every trial point)."""
    global _status
    host.phase = phase
    if row is _UNSET:
        row = _row(now)
    m = mode(row)
    _status = m if m == "off" else f"{tag or m}:{phase}"


def busy():
    """Another feature has or wants the game ("" when not). A rainbow is never
    a reason (owner 2026-12-12: it only means more ore that tick)."""
    if getattr(state, "automation_paused", False):
        return "paused"
    lock = state.ingame_action_lock
    if lock.locked():
        return "action lock busy"
    if getattr(state, "workflows_waiting", None):
        return "a workflow waits for the lock"
    return ""


def blocked(floor=_UNSET, row=_UNSET, now=None):
    """Why nothing may go out now ("" when it may), before any capture."""
    if row is _UNSET:
        row = _row(now)
    if row is None:
        return STALE
    if row is _ROW_MALFORMED:
        return "the combo row is malformed"
    if row is _ROW_NONE:
        return "no combo row in charge now"
    if mode(row) == "off":
        return "off"
    if getattr(state, "emulator_restarting", False):
        return "emulator restarting"
    if not getattr(state, "game_running", False):
        return "game not running"
    hand = _hand()
    if not hand:
        return "no background input in the decision"
    if (hand.get("bomb"), hand.get("style")) != HAND:
        return f"hand {hand.get('style')} {hand.get('bomb')} not supported"
    if floor is _UNSET:
        floor = _known_floor()
    if floor_mode(None if floor is None else int(floor), row) == "off":
        if floor is None:
            return "floor unknown"      # a row with the same pulse everywhere goes on
        return f"the row has no pulse on floor {int(floor)}"
    return busy()


# The one background input this worker actuates: the pulsed Transmuter. (The
# style is still called "hold": the journal and the decision keep the name the
# first variant had.)
HAND = ("transmuter", "hold")
STALE = "no fresh decision"
ASK_AGAIN_S = 10.0           # a fresh decision is asked for this often at most
HAND_MAX_AGE_S = 90.0        # a decision older than this is not acted on (the
                             # auto-fire check refreshes it every few seconds)


def _decision(now=None):
    """The last auto-fire decision while it is fresh (HAND_MAX_AGE_S), or
    None. Read only: the worker does not decide which bomb fires. A decision
    older than HAND_MAX_AGE_S counts as none: nothing has
    refreshed the bomb since, so acting on it would act on a stale picture."""
    try:
        from features import floors
        last = getattr(floors.S, "last_decision", None)
        decision = last[0] if last else None
        made = float(getattr(floors.S, "last_decision_ts", 0.0) or 0.0)
        if decision is None or not made or (time.time() if now is None else now) - made > HAND_MAX_AGE_S:
            return None
        return decision
    except Exception:
        return None


def _mine_seen(host):
    """The newest frame, of the pulse's stream or of the frame loop, shows the mine."""
    if host.react is not None:
        return host.react.on_mine()
    from core import frames
    frame = frames.latest(max_age=1.0)
    return frame is not None and bool(frame.on_mine)


def _may_ask(host):
    """The decision went stale behind a menu (nothing refreshes it there) and the mine is
    back. Not without any decision: then the check itself had none, and asking again
    would change nothing."""
    from features import floors
    return (getattr(floors.S, "last_decision", None) is not None and not busy()
            and time.monotonic() - host.asked_ts >= ASK_AGAIN_S and _mine_seen(host))


def _ask_decision(host):
    """Run the auto-fire check now, not at its next timer up to 30 s away (owner
    2027-01-01: pick up at once when the mine is back). As a watcher's run: it
    respects the workflow's Auto switch."""
    if not _may_ask(host):
        return
    host.asked_ts = time.monotonic()
    from features import buff_zone, workflows
    workflows.queue_run(buff_zone.FLOOR_WORKFLOW, priority="urgent", expires_s=60.0, origin="watcher",
                        source="transmute hold (the decision went stale off the mine)")


def _hand(now=None):
    """The background input the last decision carries, or None (no fresh
    decision, or one that names no hand). There is no fallback to a held
    Transmuter (review follow-up 1, B1): without a decision the worker idles,
    so an expired decision can never leave Fire held on its own."""
    decision = _decision(now)
    return getattr(decision, "hand", None) if decision is not None else None


def _slot_bomb(now=None):
    """The bomb the decision put on auto-fire, or None. The worker fires
    nothing unless the panel shows this bomb on auto-fire (`_step`)."""
    decision = _decision(now)
    return getattr(decision, "bomb", None) if decision is not None else None


def _found(gray, tpl, roi, thr):
    from features import floors
    return floors._found(gray, tpl, roi, thr)


def fire_mode(gray):
    """The fire-mode icon: "slow" | "rapid" | "fireall" | "unknown" (none or
    more than one icon above MODE_THR). Only "slow" lets a press out."""
    seen = [name for name, tpl in MODE_TPLS.items() if _found(gray, tpl, MODE_ROI, MODE_THR)["found"]]
    return seen[0] if len(seen) == 1 else "unknown"


def read(img):
    """What the frame shows: dict(on_mine, rainbow, panel, selected, slow,
    fire_mode, counts, auto, slot). `selected`: the gold frame is on the
    Transmuter's slot. `slot` is the bomb on auto-fire, None when auto-fire
    is off or the icon is unsure. Pure apart from template matching."""
    from features import bomb_select, catcher, floors
    from features import floor_slot
    out = {"on_mine": False, "rainbow": False, "panel": False,
           "selected": False, "slow": False, "fire_mode": "unknown", "counts": {},
           "auto": False, "slot": None, "cherry": None, "stack": None}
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
        out["fire_mode"] = fire_mode(gray)
        out["auto"] = bool(_found(gray, floors.AF_STOP, floors.AF_ROI, 0.85)["found"])
        if out["auto"]:
            out["slot"] = floor_slot.slot_bomb(gray)     # None: the icon is unsure
        for name in ("transmuter", "plenty"):
            n = floor_slot._bomb_count(img, name)
            if n is not None:
                out["counts"][name] = n
        out["cherry"] = floor_slot.cherry_pending(img)
        out["stack"] = floor_slot.cherry_stack(img) if out["cherry"] else None
        n = _read_count(img, BATTERY)
        if n is not None:
            out["counts"]["battery"] = n
    return out


def _read_count(img, slot):
    from core.digit_reader import read_int
    cx, cy = slot
    return read_int(img, (cx - 38, cy + 22, cx + 42, cy + 46), "cnt")


def _cherry_spend(host, view, now, log):
    """Owner 2026-12-19: free Cherry stacks pending on this frame (the panel
    counts green) are spent by a Battery Fire All (CHERRY_SPEND_WORKFLOW,
    queued urgent), not by the pulse's slow Fire taps. Returns
    the reason the pulse waits, "" when it may fire: no stacks, an empty or
    unread Battery, or CHERRY_MAX_TRIES spends that left the counts green."""
    pending = view.get("cherry")
    if pending is False:
        host.cherry_tries = 0
        host.cherry_ts = 0.0
    if not pending:
        return ""
    battery = view["counts"].get("battery")
    if not battery or host.cherry_tries >= CHERRY_MAX_TRIES:
        return ""
    if now - host.cherry_ts < CHERRY_RETRY_S:
        return CHERRY_WAIT
    try:
        from features import workflows
        queued = workflows.queue_run(CHERRY_SPEND_WORKFLOW, priority="urgent", source="transmute hold")
    except Exception as exc:
        log(f"[TRANSMUTE_HOLD] could not queue '{CHERRY_SPEND_WORKFLOW}': {exc}")
        return ""
    if not queued:
        return ""
    host.cherry_ts = now
    host.cherry_tries += 1
    host.cherry_fireall += 1
    log(f"[TRANSMUTE_HOLD] free Cherry charges pending (counts green, Battery {battery}): "
        f"queued '{CHERRY_SPEND_WORKFLOW}' (Battery Fire All), try {host.cherry_tries}/{CHERRY_MAX_TRIES}")
    return CHERRY_WAIT


def _cherry_small(host, view):
    """A pending stack the worker spends itself."""
    from core import tapper
    return bool(view.get("cherry") and view.get("stack") and view["stack"] <= CHERRY_INLINE_MAX
                and view["counts"].get("battery") and host.cherry_tries < CHERRY_MAX_TRIES
                and tapper.input_method() == "grpc")


def _cherry_inline(host, io, ts, stack, log):
    """Spend a small stack on the Battery, on a frame that showed the
    Transmuter selected in slow mode: select the Battery, one Fire tap per
    charge, each seen to land before the next, then the Transmuter again.
    Under the action lock (not waited for), so that no workflow changes the
    selection in between. Returns the charges spent."""
    from features import bomb_select
    from features import floor_slot
    lock = state.ingame_action_lock
    if busy():
        return 0
    if not lock.acquire(blocking=False):
        return 0
    mono, press_ms = _mono(io), int(getattr(s, "TAP_HOLD_MS", 40))
    began, taps, left, selected = mono(), 0, stack, False

    def shown(test):
        """The first frame within CHERRY_SHOW_S that passes `test`."""
        nonlocal ts
        end = mono() + CHERRY_SHOW_S
        while mono() < end:
            img, ts = io["screen"]()
            if img is None or not test(img):
                io["sleep"](0.01)
                continue
            return True
        return False

    def fewer(img):
        nonlocal left
        pending = floor_slot.cherry_pending(img)
        n = 0 if pending is False else floor_slot.cherry_stack(img) if pending else None
        if n is None or n >= left:
            return False
        left = n
        return True
    try:
        host.cherry_tries += 1
        if io["ptap"](*BATTERY, ts, press_ms) != "tapped":
            return 0
        selected = True
        if shown(lambda img: bomb_select.selected_at(img, *BATTERY)[0]
                 and fire_mode(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)) == "slow"):
            while left and taps < stack + 2 and io["ptap"](*FIRE, ts, press_ms) == "tapped":
                taps += 1
                shown(fewer)
    finally:
        if selected:
            io["ptap"](*TRANSMUTER, ts, press_ms)
        host.setup_ts = 0.0                # a selection that did not come back is set up at once
        _release(lock)
        if not left:
            host.cherry_tries = 0
        took = mono() - began
        host.cherry_inline += 1
        host.cherry_failed += bool(left)
        host.cherry_spent += stack - left
        host.cherry_s += took
        log(f"[TRANSMUTE_HOLD] free Cherry charges: {stack - left} of {stack} spent on the Battery "
            f"({taps} tap(s), {took * 1000:.0f} ms)")
    return stack - left


_YIELDS = ("action lock busy", "a workflow waits for the lock", CHERRY_WAIT)
# Reasons not worth a line on the worker's first step: the row has no pulse,
# or the first auto-fire check has not run yet.
QUIET_FIRST = ("off", "no fresh decision")


def _note(host, reason, log, row=_UNSET):
    """Log each change of reason (start, stop, what it waits for); giving
    way to another feature is counted in the summary, not logged. A start and
    a stop are logged at once. Another reason while stopped is logged when it
    has held for WAIT_SETTLE_S: a menu a workflow flips open stays silent, and
    the last line always names what really blocks (2026-12-29: a limit of one
    line a minute left "not on the mine" standing long after the mine was back)."""
    host.step_why = reason                 # this step's reason, yields included
    if reason:
        _trace(host, "refused", reason=reason)
    else:
        pulse_record.note("armed")
    if reason in _YIELDS:
        return
    now = time.time()
    if reason == host.reason:
        if reason and reason != host.logged_reason and now - host.reason_ts >= WAIT_SETTLE_S:
            host.logged_reason = reason
            log(f"[TRANSMUTE_HOLD] waiting: {reason}")
        return
    if not reason:
        log(f"[TRANSMUTE_HOLD] pulse: firing the Transmuter (slow) while "
            f"{BOMB_NAMES.get(_slot_bomb(), _slot_bomb())} auto-fires")
    elif host.reason == "":
        log(f"[TRANSMUTE_HOLD] stopped: {reason}")
    elif host.reason is None:              # the worker's first step
        if reason not in QUIET_FIRST:
            log(f"[TRANSMUTE_HOLD] waiting: {reason}")
    else:                                  # still stopped, another reason: logged once it settles
        host.reason, host.reason_ts = reason, now
        return
    host.reason, host.reason_ts, host.logged_reason = reason, now, reason


def _summary(host, now, log, row=_UNSET):
    if now - host.summary_ts < SUMMARY_EVERY_S:
        return
    if (host.taps or host.setups or host.skipped
            or host.clicks_sent or host.click_bursts or host.clicks_skipped):
        spent = " ".join(f"{k} {host.counts_first[k]}->{host.counts_last[k]}"
                         for k in sorted(host.counts_first) if k in host.counts_last)
        cyc = (f", cycle {host.cycle_sum / host.cycle_n:.2f}s avg over {host.cycle_n}"
               if host.cycle_n else "")
        clicks = (f", clicks {host.clicks_sent} in {host.click_bursts} bursts "
                  f"(avg {(host.clicks_sent / host.click_bursts) if host.click_bursts else 0.0:.1f}/tick, "
                  f"{host.clicks_skipped} skipped, {host.click_refreshes} fresh frame(s))"
                  if host.clicks_sent or host.click_bursts or host.clicks_skipped else "")
        log(f"[TRANSMUTE_HOLD] pulse: {host.taps} Fire tap(s)"
            + (f" ({host.pulse_phase} on phase {_pulse_offset_ms():+d} ms, {host.pulse_fallback} fallback, "
               f"{host.pulse_skips} skipped"
               + (f", late {host.pulse_late_sum / host.pulse_phase * 1000:+.0f} ms avg" if host.pulse_phase else "")
               + ")" if host.pulse_phase or host.pulse_fallback or host.pulse_skips else "") + clicks + ", "
            f"{host.skipped} skipped, "
            f"{host.setups} setup(s) in the last {(now - host.summary_ts) / 60:.0f} min{cyc}"
            + (f"; counts {spent}" if spent else ""))
    if host.cherry_inline or host.cherry_fireall:
        log(f"[TRANSMUTE_HOLD] free Cherry charges in the last {(now - host.summary_ts) / 60:.0f} min: "
            f"{host.cherry_inline} small stack(s) spent by hand ({host.cherry_spent} charge(s), "
            f"{host.cherry_failed} not finished, {host.cherry_s / max(1, host.cherry_inline) * 1000:.0f} ms avg), "
            f"{host.cherry_fireall} Battery Fire All")
    host.cherry_inline = host.cherry_failed = host.cherry_spent = host.cherry_fireall = 0
    host.cherry_s = 0.0
    host.taps = host.skipped = host.setups = 0
    host.pulse_phase = host.pulse_fallback = host.pulse_skips = 0
    host.pulse_late_sum = 0.0
    host.clicks_sent = host.clicks_skipped = host.click_bursts = host.click_gate_off = 0
    host.click_refreshes = 0
    host.cycle_sum, host.cycle_n = 0.0, 0
    host.counts_first, host.counts_last = {}, {}
    host.summary_ts = now


def _release(lock):
    """Give the action lock back. A workflow that found it taken retries only after
    WORKFLOWS_BUSY_RETRY_S, and the pulse gives way to it until then (`busy`), so
    it is called now."""
    lock.release()
    if getattr(state, "workflows_waiting", None):
        from features import workflows
        workflows.retry_waiting_now()


def _setup(screen, tap, sleep, log):
    """Under the action lock (not waited for): open the panel, select the
    Transmuter, cycle the fire mode to slow. Returns "ok" or why not."""
    from features import bomb_select, floors
    lock = state.ingame_action_lock
    if busy():
        return "busy"
    if not lock.acquire(blocking=False):
        return "busy"
    try:
        if not _hand():
            return "no background input in the decision"
        img = screen()
        view = read(img)
        if not view["on_mine"]:
            return "not on the mine"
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
        log("[TRANSMUTE_HOLD] setup: Transmuter selected, fire mode slow")
        return "ok"
    finally:
        _release(lock)


def _default_io():
    from core import tapper
    from core.screen_cache import get_screen

    def screen():
        before = time.time()
        img, _w, _h = get_screen(SLOT, max_age=0.0, force=True, color=True)
        return img, before

    def tap(x, y, name=None):          # active input (setup, under the action lock)
        return tapper.tap(x, y, jitter=3, name=name)

    def ptap(x, y, since, ms):         # passive tap
        return tapper.passive_tap(x, y, since, SETTLE_S, 3, hold_ms=ms)

    def cptap(x, y, since, ms, gap_ms):   # pulse clicks: passive press with the clicks' own gap
        return tapper.passive_tap(x, y, since, SETTLE_S, 3, hold_ms=ms, gap_ms=gap_ms)

    def chold(x, y, since, stop, max_s):  # pulse react: a mine press that ends on the frame of the death
        return tapper.hold_until(x, y, since, stop, max_s, SETTLE_S, 3, poll_s=0.004)

    return {"screen": screen, "tap": tap, "ptap": ptap, "sleep": _stop_evt.wait,
            "mono": time.monotonic, "clock": time.time,
            "free_at": tapper.next_free_at,
            "wanted": tapper.input_wanted, "cptap": cptap, "click_free_at": tapper.next_free_at,
            "last_active": tapper.last_active_input_ts, "down_at": tapper.last_down_at,
            "chold": chold, "react_open": _react_open}


def step(host, io=None, log=None, now=None):
    """One frame and one round of the pulse. Returns seconds to wait. `io`
    (tests): screen() -> (img, ts), tap(x, y, name), ptap(x, y, since, ms) ->
    "tapped"|"skipped"|"failed", sleep(s)."""
    log = log or (lambda m: bot_log(m, "TXT"))
    host.step_why = ""
    try:
        return _step(host, io, log, now)
    finally:
        _react_tidy(host, io)


def _step(host, io, log, now):
    io = io or _default_io()
    clock = io.get("clock", time.time)
    start = clock()                     # the cycle runs from here (capture included)
    now = start if now is None else now
    row = _row(now)                     # one row for this whole step
    floor = _known_floor()
    _summary(host, now, log, row=row)
    reason = blocked(floor, row=row)
    if reason:
        if reason == STALE:
            _ask_decision(host)
        _note(host, reason, log, row=row)
        _set_status(host, "off" if mode(row) == "off" else "blocked", row=row)
        return IDLE_S
    # Review follow-up 1 (B2): no frame is reused. The bomb rotation (Fire All
    # every 10 min) changes the fire mode and the selection with no input of
    # ours, so a frame older than this cycle cannot vouch for either: every
    # Fire input below follows a capture that just showed the Transmuter
    # selected and the mode on slow.
    if not _hand():                        # blocked() read it, but it can expire
        _note(host, "no background input in the decision", log, row=row)   # meanwhile
        _set_status(host, "waiting", row=row)
        return IDLE_S
    img, ts = _react_frame(host, clock) or io["screen"]()
    # phase timing stamps the frame at its arrival, on the monotonic clock;
    # `ts` (wall, before the capture) stays the passive tap's `since`
    host.frame_arrival = _mono(io)()
    host.frame_capture_s = clock() - ts
    view = read(img)
    if img is not None and view["on_mine"]:
        # the right drone toggle's real look on this frame: an unverified
        # toggle tap (drone_pause "verify": False) that did not land shows here
        from features import floor_drones
        floor_drones._note_drones(img)
    for name, n in view["counts"].items():
        host.counts_first.setdefault(name, n)
        host.counts_last[name] = n
    host.rainbow_frame = bool(view.get("rainbow"))   # traced per tap only (owner: not a stop)
    if view.get("cherry") is False:
        # A white panel ends the Cherry spend attempts on this frame, also when
        # a gate below refuses it (CodeRabbit, PR #120): an exhausted counter
        # must not skip the next stack's Battery Fire All.
        host.cherry_tries = 0
    why = ("no frame" if img is None else "not on the mine" if not view["on_mine"]
           else "Transmuter empty" if view["counts"].get("transmuter") == 0 else "")
    if not why:
        # Review follow-up 1 (B1): refuse unless the panel shows the decision's
        # own slot bomb on auto-fire. Firing while the slot runs another bomb
        # or nothing would spend the Transmuter for no reason.
        slot_want = _slot_bomb()
        if slot_want is None:                  # fail closed: no slot, no Fire
            why = "the decision names no auto-fire slot"
        elif view["slot"] == "transmuter":
            # rule 5: the pulse is off while the auto-fire slot shows the Transmuter
            why = "auto-fire shows transmuter, the pulse is off on its slot"
        elif not (view["auto"] and view["slot"] == slot_want):
            why = (f"auto-fire shows {view['slot'] or 'nothing'}, the decision put {slot_want} in the slot"
                   if view["auto"] else f"auto-fire is off, the decision put {slot_want} in the slot")
    if why:
        _note(host, why, log, row=row)
        _set_status(host, "waiting", row=row)
        return IDLE_S
    # The tap gate: this frame, captured for this tap, must show the Transmuter
    # selected and the slow icon.
    ready = view["panel"] and view["selected"] and view["slow"]
    small = _cherry_small(host, view)
    if small and ready:
        _cherry_inline(host, io, ts, view["stack"], log)
        return 0.02
    # a small stack waits for the setup below, never for the Fire All
    cherry = "" if small else _cherry_spend(host, view, now, log)
    if cherry:
        _note(host, cherry, log, row=row)
        _set_status(host, "waiting", row=row)
        return IDLE_S
    if not ready:
        if now - host.setup_ts < host.setup_wait:
            _set_status(host, "waiting", row=row)
            return IDLE_S
        host.setup_ts = now
        _set_status(host, "setup", row=row)
        result = _setup(lambda: io["screen"]()[0], io["tap"], io["sleep"], log)
        host.setup_wait = (SETUP_AGAIN_S if result == "ok" else 0.0 if result in SETUP_NO_INPUT
                           else SETUP_RETRY_S)
        if result != "ok":
            _note(host, f"setup: {result}", log, row=row)
        else:
            host.setups += 1
        return 0.3
    _note(host, "", log, row=row)
    if pulse_timing() == "react" and _react_ready(host, io, floor, log):
        return _pulse_react(host, io, img, ts, floor, row, log)
    if pulse_timing() in CLOCKED:
        return _pulse_phase(host, io, img, ts, start, clock, row=row, floor=floor)
    return _fire(host, io, ts, start, clock, row=row)


GATE_VALID_S = 0.6        # a frame that passed every gate vouches for a clocked tap or click this long
                          # from its arrival: the selection and the slow mode it showed are at most
                          # its capture time + 0.6 s old when the input goes out
PHASE_TAP_LATE_S = 0.04   # phase: a tap this late for its landing still goes out (a late wake-up)
PHASE_LATE_GAIN = 0.2     # phase: integral gain on a tap's lateness against its plan
PHASE_LATE_MAX_S = 0.1    # ... bounded
AUTO_FIRE_BASE_S = 1.25   # auto-fire period at 1x game speed (measured: 2.08x 600 ms, 2.06x 607, 2.03x 617)


def auto_fire_period_s(factor=1.0):
    """The auto-fire period in seconds, 1.25 s / (GAME_SPEED x the floor's
    speed factor), read live (owner 2026-12-16: the game speed replaced
    TRANSMUTE_HOLD_PHASE_PERIOD_MS)."""
    return AUTO_FIRE_BASE_S / (float(getattr(s, "GAME_SPEED", 2.08)) * factor)


def _clock_period(host, clk):
    """The period for a phase clock on the current floor (owner 2026-12-28:
    the overall speed times the wiki's floor modifiers). While the floor is
    unknown the last factor stays. The floor can be misread (84 as 79, 96 as
    90 that day), so the timer bar decides when it clearly shows another
    floor's speed."""
    from features import hold_phase, ore_map
    floor = _known_floor()
    factor = ore_map.speed_factor(floor)
    if factor is not None and (floor, factor) != host.speed_floor:
        host.speed_floor, host.speed_factor = (floor, factor), factor
        if clk is not None:
            clk.seen.clear()                # readings of the floor before
    if clk is not None:
        by_period = {auto_fire_period_s(f): f for f in ore_map.SPEED_FACTORS}
        now = auto_fire_period_s(host.speed_factor)
        seen = by_period.get(hold_phase.best_period(clk.seen, now, by_period), host.speed_factor)
        if seen != host.speed_factor:
            bot_log(f"[TRANSMUTE_HOLD] the timer bar runs at {seen:g}x the overall speed, not {host.speed_factor:g}x "
                    f"(floor {floor}): using it", "TXT")
            host.speed_factor = seen
    return auto_fire_period_s(host.speed_factor)


def _mono(io):
    """The monotonic clock of an io (tests: their simulated clock)."""
    return io.get("mono") or io.get("clock") or time.monotonic


def _trace(host, event, **fields):
    """Per-step debug trace (coordinator 2026-12-12): one JSON line per
    event to the file named by the environment variable
    OBELISK_PHASE_TRACE, else nothing (one dict lookup). Events: pulse (the
    DOWN time, planned tap, landing, offset, lateness and its control, the
    clock's latency and period, the frame's age, rainbow), pulse-fallback,
    pulse-skipped (reason), clicks (the burst: landing, window, gate, labels,
    each press, why it ended), click, refused (the frame gates' reasons,
    including the silent yields). Every event also goes to the pulse record
    (features/pulse_record.py)."""
    pulse_record.note(event, **fields)
    path = os.environ.get("OBELISK_PHASE_TRACE")
    if not path:
        return
    row = {"t": time.time(), "event": event, "taps": host.taps, **fields}
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, default=str) + "\n")
    except OSError:
        pass


def _note_fire(host, at):
    """Fire-to-Fire interval for the summary (consecutive cycles only)."""
    if host.last_fire_ts and at - host.last_fire_ts < 3.0:
        host.cycle_sum += at - host.last_fire_ts
        host.cycle_n += 1
    host.last_fire_ts = at


def pulse_timing():
    """TRANSMUTE_HOLD_PULSE_TIMING: "interval" (a Transmuter tap every
    auto-fire period, unaligned), "phase" (timed from the auto-fire timer
    bar against the auto-fire Plenty) or "react" (from what the emulator's frames
    show, phase where it cannot run); unknown reads as interval."""
    value = str(getattr(s, "TRANSMUTE_HOLD_PULSE_TIMING", "interval")).strip().lower()
    return value if value in ("interval", *CLOCKED) else "interval"


CLOCKED = ("phase", "react")    # timings under which _pulse_phase may tap


def _pulse_offset_ms():
    return int(getattr(s, "TRANSMUTE_HOLD_PULSE_OFFSET_MS", -60))


def _pulse_clock(host):
    """The pulse's PhaseClock, with the period (GAME_SPEED and the floor's
    speed factor) and the latency (TRANSMUTE_HOLD_PHASE_LATENCY_MS) read from
    their live settings on every call."""
    from features import hold_phase
    latency = int(getattr(s, "TRANSMUTE_HOLD_PHASE_LATENCY_MS", 235)) / 1000.0
    period = _clock_period(host, host.pulse_clock)
    if host.pulse_clock is None:
        host.pulse_clock = hold_phase.PhaseClock(period_s=period, latency_s=latency)
    host.pulse_clock.latency = latency
    host.pulse_clock.set_period(period)
    return host.pulse_clock


PULSE_LEAD_S = 0.01        # phase pulse: a tap planned closer than this to now takes the next landing
PULSE_RECAPTURE_S = 0.15   # ... the next step's capture starts this long before the next planned tap
CLICK_MARKS = "marks"       # TRANSMUTE_HOLD_CLICKS_GATE values: off | marks


def _row_clicks(row, floor):
    """Clicks per tick from the row's resolved extra on this floor (0 when
    the pulse is off here or the row/floor does not resolve)."""
    parts = _row_parts(row, floor)
    if parts is None or parts["pulse"] != "transmuter":
        return 0
    try:
        return max(0, int(parts["extra"]["clicks"]))
    except (KeyError, TypeError, ValueError):
        return 0


def _clicks_n(floor=_UNSET, row=_UNSET, now=None):
    """Presses per auto tick on this floor (0 = off): the row's resolved
    `extra.clicks`, which carries the card's clicks default."""
    if row is _UNSET:
        row = _row(now)
    if floor is _UNSET:
        floor = _known_floor()
    return _row_clicks(row, floor)


def _clicks_delay_ms():
    return int(getattr(s, "TRANSMUTE_HOLD_CLICKS_DELAY_MS", 40))


def _clicks_window_ms():
    return int(getattr(s, "TRANSMUTE_HOLD_CLICKS_WINDOW_MS", 360))


def _clicks_press_ms():
    """Press duration: TRANSMUTE_HOLD_CLICKS_PRESS_MS, 0 = TAP_HOLD_MS."""
    ms = int(getattr(s, "TRANSMUTE_HOLD_CLICKS_PRESS_MS", 0) or 0)
    return ms if ms > 0 else int(getattr(s, "TAP_HOLD_MS", 40))


def _clicks_gap_ms():
    """TRANSMUTE_HOLD_CLICKS_GAP_MS: the gap before each click (0 = INPUT_MIN_GAP_MS)."""
    ms = int(getattr(s, "TRANSMUTE_HOLD_CLICKS_GAP_MS", 0) or 0)
    return ms if ms > 0 else int(getattr(s, "INPUT_MIN_GAP_MS", 40))


def _clicks_reserve_s(host):
    """The lead the burst leaves before the next Transmuter tap for the next
    pulse step's capture and checks: TRANSMUTE_HOLD_CLICKS_RESERVE_MS, or
    with 0 the step's own lead (frame capture + PULSE_RECAPTURE_S)."""
    ms = int(getattr(s, "TRANSMUTE_HOLD_CLICKS_RESERVE_MS", 0) or 0)
    if ms > 0:
        return ms / 1000.0
    return (host.frame_capture_s or 0.05) + PULSE_RECAPTURE_S


def _clicks_style():
    """TRANSMUTE_HOLD_CLICKS_STYLE: "taps" (CLICKS presses) or "hold" (one
    press held over the window, owner 2026-12-20: compare with taps)."""
    value = str(getattr(s, "TRANSMUTE_HOLD_CLICKS_STYLE", "taps")).strip().lower()
    return value if value in ("taps", "hold") else "taps"


def _clicks_gate():
    """TRANSMUTE_HOLD_CLICKS_GATE: "off" or "marks"."""
    value = str(getattr(s, "TRANSMUTE_HOLD_CLICKS_GATE", "off")).strip().lower()
    return value if value in ("off", CLICK_MARKS) else "off"


def _clicks_on(floor=None, row=_UNSET, now=None):
    """The row's clicks on this floor are above 0 while its pulse is on here.
    The input backend is checked by _click_burst (and the status tag)."""
    if row is _UNSET:
        row = _row(now)
    if floor is None:
        floor = _known_floor()
    return _row_clicks(row, floor) > 0


def _clicks_tag(floor=None, row=_UNSET, now=None):
    """The status tag's click suffix "+c{n}d{delay}w{window}{g|x}" (g marks
    gate, x off) when clicks are configured here over gRPC, else ""."""
    from core import tapper
    if row is _UNSET:
        row = _row(now)
    if floor is None:
        floor = _known_floor()
    if not _clicks_on(floor, row) or tapper.input_method() != "grpc":
        return ""
    tag = (f"+c{_clicks_n(floor, row)}d{_clicks_delay_ms()}w{_clicks_window_ms()}"
           f"{'g' if _clicks_gate() == CLICK_MARKS else 'x'}")
    # the fast-click keys only when set (keeps the trial-1 tags unchanged)
    press = int(getattr(s, "TRANSMUTE_HOLD_CLICKS_PRESS_MS", 0) or 0)
    gap = int(getattr(s, "TRANSMUTE_HOLD_CLICKS_GAP_MS", 0) or 0)
    reserve = int(getattr(s, "TRANSMUTE_HOLD_CLICKS_RESERVE_MS", 0) or 0)
    tag += (f"p{press}" if press else "") + (f"q{gap}" if gap else "") + (f"r{reserve}" if reserve else "")
    return tag + ("h" if _clicks_style() == "hold" else "")


def _click_burst(host, io, ts, arrived, landing, clk, next_tap, row=_UNSET, floor=_UNSET):
    """Rapid manual mine presses after a phase pulse's auto landing
    (docs/PULSE_CLICKS.md). Called from _pulse_phase after the Transmuter tap
    returned "tapped": waits to landing + CLICKS_DELAY_MS, optionally gates
    on a fresh frame's Transmuter labels (CLICKS_GATE marks), then sends up
    to CLICKS presses at mine_holds.HOLDS[0] through io["ptap"] until CLICKS
    were sent, the window end or next_tap less the next step's capture
    reserve (frame capture + PULSE_RECAPTURE_S; the clamp keeps the
    Transmuter timing untouched), the pulse frame's GATE_VALID_S,
    busy() or an input want (star taps interleave, never suppressed).
    Passive inputs: never takes the action lock, never a leave-mine point.
    `clk` is the pulse's PhaseClock (kept in the signature for the trace)."""
    from core import tapper
    from features import mine_holds
    if row is _UNSET:
        row = _row()
    if floor is _UNSET:
        floor = _known_floor()
    if (not _clicks_on(floor, row)
            or tapper.input_method() != "grpc"):
        return
    mono = _mono(io)
    now = mono()
    delay = _clicks_delay_ms() / 1000.0
    window = _clicks_window_ms() / 1000.0
    gap_ms = _clicks_gap_ms()
    gap = gap_ms / 1000.0
    # the next pulse step must still capture and check its frame before the
    # next Transmuter tap: keep its lead (TRANSMUTE_HOLD_CLICKS_RESERVE_MS, or
    # frame capture + PULSE_RECAPTURE_S), at least the input gap
    # ... and the Transmuter tap itself waits INPUT_MIN_GAP_MS after the last
    # click lifts, so never less than that (CodeRabbit, PR #129)
    reserve = max(gap, float(getattr(s, "INPUT_MIN_GAP_MS", 40)) / 1000.0, _clicks_reserve_s(host))
    start = landing + delay
    end = min(landing + window, next_tap - reserve)
    gate = _clicks_gate()
    press_ms = _clicks_press_ms()
    press_s = max(press_ms, tapper.min_press_ms()) / 1000.0   # what the tapper sends
    if start + press_s > end:
        # no press fits (delay past the window or the clamp): do not wait
        # into the next pulse step's capture reserve (CodeRabbit, PR #127)
        host.clicks_skipped += 1
        _trace(host, "clicks", landing=landing, start=start, end=end, gate=gate, labels=None,
               presses=[], reason="no room")
        return
    wait = io.get("pulse_wait") or _pulse_wait
    if start > now and not wait(start - now):
        host.clicks_skipped += 1
        _trace(host, "clicks", landing=landing, start=start, end=end, gate=gate, labels=None,
               presses=[], reason="wait interrupted")
        return
    # after the wait: live re-checks, as the phase tap does before it fires
    why = (blocked(floor, row=row)
           or ("not a pulse floor" if floor_mode(floor, row) != "pulse" else "")
           or ("not phase timing" if pulse_timing() not in CLOCKED else "")
           or ("clicks off here" if not _clicks_on(floor, row) else "")
           or ("input is " + tapper.input_method() if tapper.input_method() != "grpc" else ""))
    if why:
        host.clicks_skipped += 1
        _trace(host, "clicks", landing=landing, start=start, end=end, gate=gate, labels=None,
               presses=[], reason=why)
        return
    labels = None
    if gate == CLICK_MARKS:
        img2 = None
        try:
            img2, _ts2 = io["screen"]()
        except Exception:
            img2 = None
        from features import transmute_marks
        labels = transmute_marks.count_icons(img2)
        if not transmute_marks.icons_marked(labels):
            host.clicks_skipped += 1
            host.click_gate_off += 1
            _trace(host, "clicks", landing=landing, start=start, end=end, gate=gate, labels=labels,
                   presses=[], reason="unmarked")
            return
    style = _clicks_style()
    n = 1 if style == "hold" else _clicks_n(floor, row)
    point = mine_holds.HOLDS[0]
    cptap = io.get("cptap")
    if cptap is not None:
        free_at = (lambda: (io.get("click_free_at") or (lambda _g=None: 0.0))(gap_ms))
        press = (lambda ms: cptap(point[0], point[1], ts, ms, gap_ms))
    else:                                   # test io: the plain passive tap and pacing
        free_at = io.get("free_at") or (lambda: 0.0)
        press = (lambda ms: io["ptap"](point[0], point[1], ts, ms))
    wanted = io.get("wanted") or tapper.input_wanted
    presses = []
    sent = 0
    reason = "count"
    refreshes = 0
    refreshed = False
    while sent < n:
        now = mono()
        down = max(now, free_at())          # the press goes out after the input gap
        if down + press_s > end:
            reason = "window"
            break
        short = down + press_s > arrived + GATE_VALID_S          # the frame cannot cover this press
        if short or (style == "hold" and not refreshed and end > arrived + GATE_VALID_S):
            # the frame no longer vouches for this press: a fresh frame (gRPC,
            # ~7 ms) that shows the mine does (owner 2026-12-20: fill the
            # window up to the next Transmuter tap). One refresh per press:
            # a fresh frame that still does not cover it ends the burst
            # (CodeRabbit, PR #129: no capture loop).
            # (a hold whose frame covers only part of the window takes one
            # fresh frame first, to use the whole window)
            # A refresh that fails (no frame, or not the mine: a menu may be
            # open) ends the burst, for a hold too.
            if refreshed and not short:
                pass                           # a hold after its one refresh: capped below
            else:
                fresh = None if refreshed else _click_refresh(io)
                if fresh is None:
                    reason = "frame expired"
                    host.clicks_skipped += 1
                    break
                ts, arrived = fresh
                refreshes += 1
                refreshed = True
                host.click_refreshes += 1
                continue                       # re-plan this press on the fresh frame
        refreshed = False
        if _stop_evt.is_set():
            reason = "stop"
            host.clicks_skipped += 1
            break
        busy_why = busy()
        if busy_why:
            reason = busy_why
            host.clicks_skipped += 1
            break
        if wanted():
            reason = "input wanted"
            host.clicks_skipped += 1
            break
        t_down = mono()
        # a hold runs to the window end, but no longer than its frame vouches
        # for (GATE_VALID_S from the frame's arrival)
        hold_end = min(end, arrived + GATE_VALID_S)
        ms = press_ms if style == "taps" else max(press_ms, int((hold_end - down) * 1000))
        result = press(ms)
        presses.append([t_down, result] if style == "taps" else [t_down, result, ms])
        if result == "tapped":
            pulse_record.note("click", down=_down_at(io, t_down))
            sent += 1
            host.clicks_sent += 1
        else:
            host.clicks_skipped += 1
            reason = str(result)
            break
    if sent:
        host.click_bursts += 1
    _trace(host, "clicks", landing=landing, start=start, end=end, gate=gate, labels=labels,
           presses=presses, reason=reason, style=style, refreshes=refreshes)


def _click_refresh(io):
    """A fresh frame for the rest of a click burst: (ts, arrival) when it
    shows the mine HUD, else None. read() is the worker's own frame check."""
    try:
        img, ts = io["screen"]()
    except Exception:
        return None
    if img is None or not read(img).get("on_mine"):
        return None
    return ts, _mono(io)()


def _pulse_phase(host, io, img, ts, start, clock, row=_UNSET, floor=None):
    """One pulse on a verified frame (captured at `ts`, arrived at
    host.frame_arrival on the monotonic clock) with
    TRANSMUTE_HOLD_PULSE_TIMING phase (owner 2026-12-16). Plenty is on
    auto-fire; the auto bomb lands on the timer bar's reset (period
    1250 ms / GAME_SPEED) and the set is back ~0.48 s after a
    clear, so a Transmuter landing TRANSMUTE_HOLD_PULSE_OFFSET_MS (-60)
    against the next Plenty landing marks the fresh set just before Plenty
    clears it. The bar on this frame syncs the pulse's PhaseClock; the tap
    goes out at landing + offset - latency if that is within GATE_VALID_S of
    this frame's arrival (the frame vouches for the selection and slow mode
    that long), else the step returns
    early enough for the next capture to land just before it. One tap per
    auto-fire tick, at any game speed (owner 2026-12-31). An unreadable bar
    falls back to the interval tap."""
    from features import hold_phase
    if row is _UNSET:
        row = _row()
    if floor is None:
        floor = _known_floor()
    mono = _mono(io)
    arrived = host.frame_arrival if host.frame_arrival is not None else mono()
    clk = _pulse_clock(host)
    if clk.observe(arrived, hold_phase.read_fill(img)):
        host.pulse_bar_at = arrived
    now = mono()
    offset = _pulse_offset_ms() / 1000.0
    tag = f"pulse@phase{_pulse_offset_ms():+d}" + _clicks_tag(floor, row)
    if clk.anchor is None or now - host.pulse_bar_at > GATE_VALID_S:
        host.pulse_fallback += 1
        _trace(host, "pulse-fallback", reason="no bar read")
        return _fire(host, io, ts, start, clock, row=row)
    not_before = host.pulse_last_landing + clk.period / 2      # the next tick, never the same one
    tap_at, landing = clk.plan(now + PULSE_LEAD_S + host.pulse_late, offset, not_before)
    due = tap_at - host.pulse_late          # the lateness correction: call this much earlier
    if due - arrived > GATE_VALID_S:
        _set_status(host, "tapping", tag, row=row)
        return max(0.02, due - now - (host.frame_capture_s or 0.05) - PULSE_RECAPTURE_S)
    wait = io.get("pulse_wait") or _pulse_wait
    if due > now and not wait(due - now):
        host.pulse_skips += 1               # the worker stopping, the bot paused, the lock taken
        return 0.05
    # after the wait (CodeRabbit, PR #97): the live switch, the decision and
    # the floor band must still authorise a phase pulse, and the tap must still
    # be on time and within GATE_VALID_S of its frame (a late wake-up skips it)
    why = (blocked(floor, row=row)
           or ("not a pulse floor" if floor_mode(floor, row) != "pulse" else "")
           or ("not phase timing" if pulse_timing() not in CLOCKED else ""))
    free_at = (io.get("free_at") or (lambda: 0.0))()
    now = mono()
    if not why:
        why = ("late" if now - due > PHASE_TAP_LATE_S else
               "frame expired" if now - arrived > GATE_VALID_S else
               "input busy" if free_at - due > PHASE_TAP_LATE_S else "")
    if why:
        host.pulse_skips += 1
        _trace(host, "pulse-skipped", reason=why, tap_at=tap_at, landing=landing, free_at=free_at)
        return 0.05
    _set_status(host, "tapping", tag, row=row)
    press_ms = int(getattr(s, "TRANSMUTE_HOLD_HAND_PRESS_MS", 100))
    host.tap_start = mono()
    if io["ptap"](FIRE[0], FIRE[1], ts, press_ms) != "tapped":
        host.skipped += 1
        return 0.3
    late = host.tap_start - tap_at
    host.pulse_late = min(max(host.pulse_late + PHASE_LATE_GAIN * late, -PHASE_LATE_MAX_S), PHASE_LATE_MAX_S)
    host.taps += 1
    host.pulse_phase += 1
    host.pulse_late_sum += late
    host.pulse_last_landing = landing
    _note_fire(host, clock())
    _trace(host, "pulse", down=_down_at(io, host.tap_start), tap_at=tap_at, landing=landing, offset=offset, late=late,
           late_ctl=host.pulse_late, latency=clk.latency, period=clk.period,
           frame_age=host.tap_start - arrived, rainbow=host.rainbow_frame)
    nxt = landing + clk.period + offset - clk.latency - host.pulse_late
    if _clicks_n(floor, row) > 0:
        _click_burst(host, io, ts, arrived, landing, clk, nxt, row=row, floor=floor)
    return max(0.02, nxt - mono() - (host.frame_capture_s or 0.05) - PULSE_RECAPTURE_S)


def _down_at(io, called):
    """When the DOWN of a tap called at `called` was sent (it may have waited for
    the gate and the gap first)."""
    return max(called, (io.get("down_at") or (lambda: 0.0))())


# ---------------------------------------------------- pulse timing react
# features/pulse_react.py decides from the emulator's pushed frames; here is what
# ties it to this worker: the stream, the full gate's frame, the checks before
# every tap, the taps. docs/TRANSMUTE_REACT_PLAN.md

REACT_CLOSE_S = 5.0       # the stream closes when the loop has not run for this long


def _react_open():
    from core import emu_grpc
    from core.adb_helper import get_active_device
    device = get_active_device()
    return pulse_record.Watch(emu_grpc.get_client(device), device=device)


def _react_elsewhere(host):
    """The open stream shows another device than the one that gets the taps."""
    from core.adb_helper import get_active_device
    return host.react is not None and host.react.device != get_active_device()


def _react_from():
    return int(getattr(s, "TRANSMUTE_REACT_FROM", 73))


def _react_ready(host, io, floor, log):
    """The reactive pulse can run on this step: gRPC input, a known floor from
    TRANSMUTE_REACT_FROM on, not in its fallback minute, and an open stream."""
    from core import tapper
    now = _mono(io)()
    if floor is None or int(floor) < _react_from() or tapper.input_method() != "grpc" or now < host.react_off_until:
        return False
    if host.react_off:
        host.react_off = False
        log("[TRANSMUTE_HOLD] react: trying the reactive pulse again")
    if host.react is None:
        try:
            host.react = io["react_open"]()
        except Exception as exc:
            _react_fall_back(host, now, f"no frame stream: {type(exc).__name__}: {exc}", log)
            return False
        host.react_mem = host.react_mem or pulse_react.Memory()
        host.react_mem.st = pulse_react.Rocks()      # nothing goes out before a frame of this stream
        host.react_used = now
    return True


def _react_fall_back(host, now, why, log):
    _react_close(host)
    host.react_off, host.react_off_until = True, now + pulse_react.FALLBACK_S
    log(f"[TRANSMUTE_HOLD] react: {why}; the clock (phase) taps for {pulse_react.FALLBACK_S:.0f} s")


def _react_close(host):
    watch, host.react = host.react, None
    if watch is not None:
        watch.close()


def _react_tidy(host, io):
    """Close the stream once the reactive pulse has stopped."""
    if host.react is not None and (pulse_timing() != "react"
                                   or _mono(io or {})() - host.react_used > REACT_CLOSE_S):
        _react_close(host)


def _react_frame(host, clock):
    """The full gate's frame from the open stream, (img, wall time). None: capture one
    (no stream, or it has shown nothing new for GATE_VALID_S)."""
    if host.react is None or pulse_timing() != "react":
        return None
    if _react_elsewhere(host):
        _react_close(host)                       # _react_ready opens the new device's
        return None
    got = host.react.frame()
    return got if got is not None and clock() - got[1] <= GATE_VALID_S else None


def _react_wait(host, wait):
    """The worker's wait after a step. With the reactive pulse, a wait for a menu
    or another feature to end stops once it did, not at the next IDLE_S. So does one for
    the auto-fire slot: a lootbug dialog or a rainbow covers it for a moment."""
    slot, stale = host.step_why.startswith("auto-fire"), host.step_why == STALE
    if wait < IDLE_S or pulse_timing() != "react" or not (busy() or slot or stale
                                                          or host.step_why == "not on the mine"):
        return wait
    from core import frames
    began, end = time.time(), time.monotonic() + wait
    while time.monotonic() < end and not _stop_evt.wait(0.02):
        if busy():
            continue
        if stale:
            if _decision() is not None or _may_ask(host):
                break
            continue
        if host.react is not None:
            here = host.react.on_mine()
        else:
            frame = frames.latest(max_age=1.0)
            here = frame is not None and frame.ts > began and frame.on_mine
        if here and (not slot or _slot_back(host)):
            break
    return 0.0


def _slot_back(host):
    """The newest frame shows the decision's bomb on auto-fire: what `_step` asks for."""
    from core import frames
    from features import floor_slot, floors
    if host.react is not None:
        got = host.react.frame()
        gray = None if got is None else cv2.cvtColor(got[0], cv2.COLOR_BGR2GRAY)
    else:
        frame = frames.latest(max_age=1.0)
        gray = frame and frame.gray
    want = _slot_bomb()
    return (gray is not None and want not in (None, "transmuter")
            and bool(_found(gray, floors.AF_STOP, floors.AF_ROI, 0.85)["found"])
            and floor_slot.slot_bomb(gray) == want)


def _react_refusal(host, io, floor, row, since, until):
    """Why no reactive input may go out now ("" when it may), from memory only."""
    from core import tapper
    if _stop_evt.is_set():
        return "stopping"
    if (io.get("wanted") or tapper.input_wanted)():
        return "input wanted"
    if (io.get("last_active") or tapper.last_active_input_ts)() > since:
        return "another input since the gate"
    if _mono(io)() > until:
        return "gate expired"
    if _known_floor() != floor:
        return "the floor changed"
    if _react_elsewhere(host):
        return "the device changed"
    if _row() != row:
        return "the combo row changed"
    if pulse_timing() != "react" or tapper.input_method() != "grpc":
        return "not react timing"
    return blocked(floor, row=row)


def _pulse_react(host, io, img, ts, floor, row, log):
    """One rock set, on a frame (`ts`, wall clock) that passed the whole gate of
    `_step`. Returns to `_step` for a new gate when the set is dead or anything
    refuses. The rules are in pulse_react.decide."""
    from core import tapper
    from features import hold_phase, mine_holds
    mono = _mono(io)
    clk = _pulse_clock(host)                 # for the period: GAME_SPEED and the floor, checked on the bar
    clk.observe(host.frame_arrival, hold_phase.read_fill(img))
    clicks, style = _clicks_on(floor, row), _clicks_style()
    predict = str(getattr(s, "TRANSMUTE_REACT_PREDICT", "off")).strip().lower() == "on"
    rules = host.react_mem.rules(
        clk.period, clicks=clicks, predict=predict, touch=host.react.rec.touch(),
        repeat=pulse_react.repeat_after(host.react.rec.touch(0.95)),
        aim=int(getattr(s, "TRANSMUTE_REACT_AIM_MS", 15)) / 1000.0,
        click_aim=int(getattr(s, "TRANSMUTE_REACT_CLICK_AIM_MS", 15)) / 1000.0)
    pulse_record.note("rules", rules=rules)
    _set_status(host, "tapping", "pulse@react" + (f"+{style}" if clicks else "") + ("+predict" if predict else ""),
                row=row)
    gate = (io.get("to_mono") or pulse_react.mono_of)(ts)
    until = gate + pulse_react.GATE_S
    fire_ms, click_ms, gap_ms = (int(getattr(s, "TRANSMUTE_HOLD_HAND_PRESS_MS", 100)), _clicks_press_ms(),
                                 _clicks_gap_ms())
    mine = mine_holds.HOLDS[0]

    def send(act, going):
        called = mono()
        if act.kind == "fire":
            result = io["ptap"](*FIRE, ts, fire_ms)
        elif style == "hold":
            result = io["chold"](*mine, ts, lambda: not going(), max(0.0, until - called))[0]
            result = "tapped" if result == "held" else result
        else:
            result = io["cptap"](*mine, ts, click_ms, gap_ms)
        down = _down_at(io, called)
        if result != "tapped":
            host.skipped += 1
        elif act.kind == "fire":
            host.taps += 1
            _note_fire(host, io.get("clock", time.time)())
            _trace(host, "pulse", down=down, why=act.why)
        else:
            host.clicks_sent += 1
            _trace(host, "click", down=down, why=act.why)
        return result, down

    def free_at(kind):
        if kind == "click" and style == "taps":
            return (io.get("click_free_at") or tapper.next_free_at)(gap_ms)
        return (io.get("free_at") or tapper.next_free_at)()
    why, fall_back = pulse_react.run(host.react, host.react_mem, rules, gate,
                                     lambda: _react_refusal(host, io, floor, row, ts, until), send,
                                     state.ingame_action_lock.locked, free_at, mono)
    host.react_used = mono()
    if fall_back:
        _react_fall_back(host, host.react_used, why, log)
    elif why not in ("dead", "gate due"):
        _trace(host, "pulse-skipped", reason=why)
        return 0.0 if why == "gate expired" else 0.005
    return 0.0


def _pulse_wait(seconds):
    """The phase pulse's wait for its tap: polled every 10 ms, ended early
    (False) by the worker's stop event or anything `busy` names (the owner's
    pause, the action lock, a waiting workflow)."""
    end = time.monotonic() + max(0.0, seconds)
    while True:
        left = end - time.monotonic()
        if left <= 0:
            return True
        if _stop_evt.wait(min(0.01, left)) or busy():
            return False


def _fire(host, io, ts, start, clock, row=_UNSET):
    """One interval pulse on a verified frame (captured at `ts`). The cycle,
    the calculated auto-fire period (game speed and floor), runs from `start`,
    the beginning of the step, so the capture and checks are inside it."""
    _set_status(host, "tapping", row=row)
    if io["ptap"](FIRE[0], FIRE[1], ts, TAP_MS) == "tapped":
        host.taps += 1
        _note_fire(host, clock())
    else:
        host.skipped += 1
        return 0.3
    return max(0.02, _clock_period(host, host.pulse_clock) - (clock() - start))


def _worker():
    bot_log("[TRANSMUTE_HOLD] worker started", "TXT")
    host = _Host()
    _stop_evt.wait(5.0)
    try:
        while not _stop_evt.is_set():
            try:
                wait = _react_wait(host, step(host))
            except Exception as exc:
                bot_log(f"[TRANSMUTE_HOLD] error: {type(exc).__name__}: {exc}", "FULL")
                wait = IDLE_S
            _stop_evt.wait(wait)
    finally:
        _react_close(host)


def start():
    """Start the worker (idempotent); it idles while no row asks for the pulse."""
    global _thread
    if _thread is not None:
        return
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="transmute-hold-worker")
    _thread.start()


