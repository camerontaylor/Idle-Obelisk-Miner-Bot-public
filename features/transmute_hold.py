# features/transmute_hold.py - slow-fire the Transmuter while Plenty auto-fires
"""
Owner 2026-12-11 (setting TRANSMUTE_HOLD): like the mine holds, but the
background input fires the Transmuter Bomb in the bomb panel's slow fire mode
while the game's own auto-fire runs Bomb of Plenty. If it works, variations of
it replace plain Plenty or Transmuter auto-fire. Variants to compare
(the "long" continuous hold was removed on owner request 2026-12-26,
"Remove long as a mechanism, for simplicity. Just pulse now."; a saved
"long" reads as "pulse", features/policy/hold_bands.RETIRED):
  pulse      one Fire tap every TRANSMUTE_HOLD_TAP_EVERY_MS;
             With TRANSMUTE_HOLD_PULSE_TIMING phase timed from the auto-fire
             bar (_pulse_phase), with react from the emulator's pushed frames
             (_pulse_react, docs/TRANSMUTE_REACT_PLAN.md);
  alternate  one Fire tap, then a mine-field hold of TRANSMUTE_HOLD_MINE_MS,
             once per TRANSMUTE_HOLD_CYCLE_MS (a variant for hard floors).
  inverted   (docs/INVERTED_HOLD.md, off by default) the Transmuter on
             auto-fire and the hand bomb (Plenty or the Veinmorpher,
             TRANSMUTE_HOLD_HAND_BOMB) pressed for
             TRANSMUTE_HOLD_HAND_PRESS_MS: with TRANSMUTE_HOLD_HAND_TIMING
             mark when the press frame shows the set Transmuter-marked
             (features/transmute_marks.py), or after
             TRANSMUTE_HOLD_HAND_EVERY_MS without one; with interval once
             per TRANSMUTE_HOLD_HAND_EVERY_MS; with phase timed from the
             auto-fire timer bar so the hand bomb lands
             TRANSMUTE_HOLD_PHASE_OFFSET_MS after the Transmuter
             (features/hold_phase.py, docs/INVERTED_HOLD.md 12).
             Every press needs its own fresh frame showing the hand bomb
             selected, the slow icon (rapid, Fire All or unreadable: no
             press) and the Transmuter on auto-fire with Stop, and the drones
             as the floor wants them (`_drone_gate`) - the "precaution
             shot" rule. The documented exception (owner 2026-12-13,
             docs/INVERTED_HOLD.md 12 "Exception: phase pressing"): with
             phase timing a scheduler thread presses on the clock,
             authorised by the last frame that passed every gate within
             GATE_VALID_S, with only non-frame checks before each press.

Which variant runs is the read floor's band (TRANSMUTE_HOLD_BANDS, or the
legacy TRANSMUTE_HOLD from TRANSMUTE_HOLD_MIN_FLOOR), resolved by
features/policy/hold_bands.py like the bomb table; TRANSMUTE_HOLD is the
master switch.

With an actuated combo row on the fresh decision (`Decision.combo`,
docs/COMBO_ROWS_PLAN.md 11.4), the row decides instead: its `pulse` and
`extra.clicks` are resolved on this worker's own exact floor with
`combos.resolve(row, floor, True)`, so floor steps take effect on the next
tick. The old TRANSMUTE_HOLD settings are then not read. A row that does not
validate sends nothing out. Without an actuated row (no fresh decision, or
`actuated` false) the old settings above decide.

Owner 2026-12-11: a single Fire tap fires one charge; held in slow mode Fire
fires one per 1.25 s, the same rate as auto-fire (so a hold doubles the
marking: Plenty from auto-fire, the Transmuter from the hold); held in rapid
mode it fires hundreds per second - never hold outside slow mode.

The bomb itself is not decided here since phase 3c: `step()` reads the
background input the last decision carries (`floors.last_decision[...].hand`,
features/policy/autofire.py `hand`): `{"bomb": "transmuter", "style":
"hold"}` while Plenty is on auto-fire, `{"bomb": "plenty" | "veinmorph",
"style": "press"}` while the inverted hold has the Transmuter there. Only
the pairs in `HANDS` are actuated; a decision older than `HAND_MAX_AGE_S`
counts as none. What the frame must still show (on the mine, the panel, the
bomb selected, slow mode, charges left) is checked here.

Rules, as for the mine holds:
  - only while the decision names a background input (the hold it used to
    read off the slot: Bomb of Plenty on auto-fire), the mine HUD is up, the
    floor is known (and at least TRANSMUTE_HOLD_MIN_FLOOR), the bot is not
    paused, the action lock is free and no workflow waits. A rainbow or star
    shower changes nothing (owner 2026-12-12: it only means more ore for that
    tick); presses on a rainbow frame are counted in the summary;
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
"pulse:holding"); the five-minute summary logs taps and the Transmuter /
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

SLOT = "transmute_hold_scr"
MODES = ("pulse", "alternate", "inverted")
FIRE = (658, 1413)                 # Fire / Fire All button (docs/AUTOPLAY.md bomb panel)
MODE_BTN = (658, 1328)             # fire-mode button: Fire All / rapid / slow
MODE_ROI = (590, 1290, 740, 1370)
SLOW_TPL = "workflows/bomb_interface/mode/slow_mode_tpl.png"
TRANSMUTER = (681, 1231)           # floors.AF_BOMBS["transmuter"]
SLOTS = {"transmuter": TRANSMUTER, "plenty": (320, 1231), "veinmorph": (591, 1131)}   # floors.AF_BOMBS
NAMES = {"transmuter": "Transmuter", "plenty": "Plenty", "veinmorph": "Veinmorpher"}
# the fire-mode icon (docs/AUTOPLAY.md bomb panel; config_workflows bomb_fire_all_mode)
MODE_TPLS = {"slow": SLOW_TPL, "rapid": "workflows/bomb_interface/mode/rapid_mode_tpl.png",
             "fireall": "workflows/bomb_interface/mode/fireall_mode_tpl.png"}
MODE_THR = 0.8
TRANSMUTER_TPL = "workflows/bomb_interface/transmute_bomb_tpl.png"
BOMB_ROI = (100, 1080, 740, 1290)  # floors.BOMB_ROI
TAP_MS = 100                       # one Fire tap
IDLE_S = 2.0
SETTLE_S = 0.6
SETUP_RETRY_S = 20.0
# Owner 2026-12-19: free Cherry stacks (every panel count green) go to a
# Battery Fire All, not to the slow Fire taps or hand presses of the hold:
# the hold stops and queues CHERRY_SPEND_WORKFLOW. Owner 2026-12-28: "No timer
# after fire all, if it is just run when cherry charges exist", so once the
# counts were white the next stack is spent at once; CHERRY_RETRY_S only gives a
# queued run (~4 s) time to finish. After CHERRY_MAX_TRIES spends that leave the
# counts green (or with the Battery empty) the hold presses on until they turn
# white again.
# Same day: a stack below 5 is spent by the worker itself (_cherry_inline):
# select the Battery, one Fire per charge, select the Transmuter.
CHERRY_SPEND_WORKFLOW = "bomb_spend_cherry"
CHERRY_RETRY_S = 6.0
CHERRY_INLINE_MAX = 4
CHERRY_SHOW_S = 0.25               # a selection or a spent charge shows within this (33-47 ms measured)
CHERRY_MAX_TRIES = 3
BATTERY = (320, 1131)               # workflows._BOMB_SLOTS["battery"]
# the spend workflow wants the lock: a yield like a waiting workflow (no
# restore of drones / Chain, not logged as a wait; the queue line says it)
CHERRY_WAIT = "free Cherry charges: waiting for the Battery Fire All"
SUMMARY_EVERY_S = 300.0
# pulse / alternate: no frame reuse (coordinator 2026-12-12, tap safety): the
# bomb rotation and other workflows can switch the fire mode (Fire All spends
# the whole stock) or the selection without a tapper input this worker sees,
# so every Fire tap needs "Transmuter selected + slow" on a fresh frame.
# (Was REUSE_S = 3.0: a verified frame reused for up to 3 s.)
WAIT_SETTLE_S = 3.0                # a new blocking reason is logged once it held this long
MARK_POLL_S = 0.02                 # timing mark: the next frame is captured almost at once

CHAIN = (232, 1231)                # the Chain bomb slot (docs/AUTOPLAY.md bomb panel)
READY_MIN_S = 5.0                  # pressing_recently: at least this window (worker steps <= IDLE_S apart)

_thread = None
_stop_evt = threading.Event()
_wait_wake = threading.Event()     # set by stop_pressing(): ends a phase wait at once
_resume_wake = threading.Event()   # set by wake_resume() (lock released): ends the worker's wait
REPAUSE_RETRY_S = 2.0              # a failed re-pause (lock busy, toggle not confirmed) retries after
_status = "off"
_ready_ts = 0.0                    # last inverted step that passed the frame gates (or pressed)
_ready_seq = 0                     # counts those marks (step() tells a ready step by it)
_ROW_MALFORMED = object()          # the decision actuates a row that does not validate
_ROW_NONE = object()               # the decision has no row in charge (forced prestige)
_bad_row_msg = None                # the last malformed row logged (once per message)
_UNSET = object()                  # argument omitted: read the fresh decision / known floor


class _Host:
    def __init__(self):
        self.reason = None        # last blocked reason (logged on change)
        self.reason_ts = 0.0      # when `reason` was first seen
        self.logged_reason = None # the reason the log shows now
        self.phase = "idle"
        self.repause_ts = 0.0     # last re-pause attempt (the resume transition)
        self.repauses = 0         # re-pauses done by the worker (since the last summary)
        self.setup_ts = 0.0
        self.cherry_ts = -1e9     # last Battery Fire All queued for free Cherry stacks
        self.cherry_tries = 0     # ... queued or spent by hand since the counts were last seen white
        self.cherry_inline = self.cherry_failed = self.cherry_spent = self.cherry_fireall = 0   # summary
        self.cherry_s = 0.0       # ... time the worker's own spends took
        self.taps = 0
        self.presses = 0          # inverted: hand presses
        self.presses_mark = 0     # ... of them on a Transmuter-marked frame (timing mark)
        self.presses_fallback = 0  # ... after TRANSMUTE_HOLD_HAND_EVERY_MS without a mark (timing mark)
        self.presses_rainbow = 0   # ... whose frame showed a rainbow / star shower (logged only)
        self.rainbow_frame = False  # this step's frame showed a rainbow
        self.last_press_ts = 0.0  # inverted: last press (the mark timing's fallback clock)
        self.last_press_kind = None   # "mark" | "fallback" | "interval" | "phase"
        self.presses_phase = 0    # ... timed from the auto-fire bar (timing phase)
        self.phase_clock = None   # hold_phase.PhaseClock (timing phase), made on first use
        self.phase_set_ready = None   # the set is back (refill after the last hand clear)
        self.phase_pending = None     # (tap_start, lo_ts, fresh_seen): a press whose clear is not seen yet
        self.phase_obs = {}       # (unused since the shadow observer; kept for old callers)
        self.phase_shadow = []    # trace only: open landing observations, one per press (_shadow_frame)
        self.phase_last = None    # trace only: (arrival, field, extras) of the last synced frame
        self.phase_seen = 0       # presses whose clear was seen (latency resync)
        self.phase_busy_skips = 0  # phase landings skipped: input busy or the pacing gap too late
        self.tap_start = 0.0      # clock just before the last press's tap call
        self.tap_return = 0.0     # ... and right after it returned (trace: the call's duration)
        self.phase_late = 0.0     # how much earlier the scheduler calls a tap (integral of its lateness)
        self.phase_gate_until = 0.0   # the press scheduler is armed until (monotonic; 0 = disarmed)
        self.phase_gate_since = 0.0   # the arming frame's pre-capture time (the passive tap's since)
        self.phase_bar_at = -1e9  # last bar read (monotonic)
        self.phase_last_press = -1e9  # last phase press (monotonic)
        self.phase_fresh = False  # the last synced frame showed the rock set fresh
        self.phase_field = None   # ... its field_state ("fresh" | "cleared" | None; trace)
        self.phase_rainbow = False    # the last frame showed a rainbow (logged per press)
        self.phase_floor = None
        self.phase_synced = False # this step reached the sync point
        self.frame_capture_s = None
        self.frame_source = None  # "stream" (star stream frame) | "own" (this worker's capture)
        self.stream_ts = 0.0      # the last stream frame used (wall clock)
        self.stream_live = False  # the last stream wait got a frame (else: probe without waiting)
        self.sched_reason = None
        self.frame_arrival = None  # clock when this step's frame arrived (phase timing)
        self.in_pressing = False  # the last step marked the worker ready (inverted)
        self.wake_ts = -1e9       # last floor_manager wake on leaving the pressing phase
        self.wakes = 0
        self.yielded = False       # left pressing to give way to another feature (no wake)
        self.step_why = ""         # the last step's reason (_note), yields included
        self.restores = 0         # restore attempts when the hold stopped
        self.pressing = None      # inverted: the hand bomb being pressed (log lines)
        self.mine_holds = 0
        self.skipped = 0
        self.setups = 0
        self.last_fire_ts = 0.0   # last Fire tap (cycle timing)
        self.cycle_sum = 0.0      # Fire-to-Fire intervals in the window (pulse / alternate)
        self.cycle_n = 0
        self.counts_first = {}    # bomb -> first count read in the window
        self.counts_last = {}
        self.summary_ts = time.time()
        # pulse with TRANSMUTE_HOLD_PULSE_TIMING phase (owner 2026-12-16): its own clock
        self.speed_floor = None   # (floor, factor) the speed factor was last taken from
        self.speed_factor = 1.0   # the floor's share of GAME_SPEED (_clock_period)
        self.pulse_clock = None   # hold_phase.PhaseClock for the pulsed Transmuter
        self.pulse_bar_at = -1e9  # last bar read on a pulse frame (monotonic)
        self.pulse_last_landing = -1e9   # the auto landing the last phase pulse was timed against
        self.pulse_late = 0.0     # lateness integral (as phase_late, for the pulse taps)
        self.pulse_phase = 0      # phase-timed pulse taps (since the last summary)
        self.pulse_fallback = 0   # ... interval taps while the bar was unreadable
        self.pulse_skips = 0      # ... planned taps skipped (busy input, interrupted wait)
        self.pulse_late_sum = 0.0
        # pulse clicks (docs/PULSE_CLICKS.md): rapid manual mine presses after
        # each phase pulse's auto landing (TRANSMUTE_HOLD_CLICKS, gRPC only)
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
    """The combo row the fresh decision actuates, or None.

    None when there is no fresh decision, no `combo` on it, `combo` is not a
    dict or its `actuated` is not true (the old settings decide then). An
    actuated decision with no row (`row_value` is None, e.g. a forced prestige
    bomb) returns `_ROW_NONE`: nothing goes out and this is not a malformed
    row. A row that does not validate returns `_ROW_MALFORMED` and logs once:
    it reads as nothing goes out, never as the old settings."""
    global _bad_row_msg
    decision = _decision(now)
    if decision is None:
        return None
    combo = getattr(decision, "combo", None)
    if not isinstance(combo, dict) or combo.get("actuated") is not True:
        return None
    from features.policy import combos
    if combo.get("row_value") is None:
        # A forced prestige bomb (or a paused decision) actuates no row: the
        # worker sends nothing and this is not a malformed-row error.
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
    (base or a step), else "off". Malformed or no-row reads as "off"."""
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
    """TRANSMUTE_HOLD, the master switch (off or a mode), or with an actuated
    combo row "pulse" when the row uses the pulse at any floor else "off"."""
    if row is _UNSET:
        row = _row(now)
    if row is not None:
        return _row_mode(row)
    from features.policy import hold_bands
    m = hold_bands.canon(getattr(s, "TRANSMUTE_HOLD", "off"))
    return m if m in MODES else "off"


def floor_mode(floor, row=_UNSET, now=None):
    """The hold mode on this read floor (TRANSMUTE_HOLD_BANDS, or the legacy
    TRANSMUTE_HOLD from TRANSMUTE_HOLD_MIN_FLOOR), or with an actuated row
    "pulse" / "off" from combos.resolve(row, floor, True)."""
    if row is _UNSET:
        row = _row(now)
    if row is not None:
        parts = _row_parts(row, floor)
        if parts is None:
            return "off"
        return "pulse" if parts["pulse"] == "transmuter" else "off"
    from features import floors
    return floors.transmute_hold_mode(floor)


def _mode_at(floor, row):
    """floor_mode for a floor that may be unknown: "off" by the old settings,
    the row's answer for a guessed floor with an actuated row."""
    if floor is None:
        return "off" if row is None else floor_mode(None, row)
    return floor_mode(int(floor), row)


def row_mode_for(row, floor=None, exact=True):
    """The hold mode a combo row gives this floor: "pulse" or "off".
    A guessed/unknown floor uses the row's stable pulse answer (combos.resolve
    with exact False: pulse only when every floor in the row uses it), matching
    the old hold bands' stable-band rule. Malformed rows read "off"."""
    if row is None or row is _ROW_MALFORMED or row is _ROW_NONE:
        return "off"
    if exact and floor is not None:
        parts = _row_parts(row, floor)
    else:
        from features.policy import combos
        try:
            parts = combos.resolve(row, None, False)
        except Exception:
            return "off"
    return "pulse" if parts is not None and parts.get("pulse") == "transmuter" else "off"


def _known_floor():
    from features import detect_floor
    return detect_floor.known_floor()


def status():
    """Short tag for logs and the resource panel log, e.g. "pulse:holding" or
    "transmute+pulse:plenty@750:pressing" (mode, hand bomb, interval, phase);
    "...:pressing:drones-running" where the drones run on purpose."""
    return _status


def _set_status(host, phase, tag=None, row=_UNSET, now=None):
    """`tag` replaces the mode part (the inverted hold names its hand bomb and
    interval so tools/resource_rates.py separates every sweep point)."""
    global _status
    host.phase = phase
    if row is _UNSET:
        row = _row(now)
    m = mode(row)
    from features.policy import hold_bands
    _status = m if m == "off" else f"{tag or hold_bands.label(m)}:{phase}"


TIMINGS = ("mark", "interval", "phase")


def timing():
    """TRANSMUTE_HOLD_HAND_TIMING: "mark" (press on the Transmuter mark, the
    EVERY_MS fallback), "interval" (a fixed gap) or "phase" (timed from the
    auto-fire timer bar, features/hold_phase.py); unknown reads as mark."""
    value = str(getattr(s, "TRANSMUTE_HOLD_HAND_TIMING", "mark")).strip().lower()
    return value if value in TIMINGS else "mark"


def _every_s():
    return int(getattr(s, "TRANSMUTE_HOLD_HAND_EVERY_MS", 1200)) / 1000.0


def effective_timing(floor):
    """The timing used on this read floor: "mark", "interval", or
    "interval(uncalibrated)" where mark timing is set but the mark detector
    is not calibrated for the floor's zone (or the floor is unknown;
    features/transmute_marks.calibrated, Stone only for now). There
    HAND_EVERY_MS is the fixed gap. "phase" reads the timer bar, which is
    the same on every zone (only its clear resync is Stone-calibrated)."""
    if timing() == "phase":
        return "phase"
    if timing() != "mark":
        return "interval"
    from features import transmute_marks
    return "mark" if transmute_marks.calibrated(floor) else "interval(uncalibrated)"


def _inverted_tag(bomb, floor=None):
    """"transmute+pulse:plenty@mark", "transmute+pulse:plenty@1200" (timing
    interval), "transmute+pulse:plenty@phase+60" (timing phase, the landing
    offset in ms) or "transmute+pulse:plenty@interval(uncalibrated)" (mark timing set, floor outside
    the detector's calibrated zones)."""
    eff = effective_timing(floor)
    if eff == "interval":
        every = int(getattr(s, "TRANSMUTE_HOLD_HAND_EVERY_MS", 1200))
        return f"transmute+pulse:{bomb}@{every}"
    if eff == "phase":
        return f"transmute+pulse:{bomb}@phase+{_phase_offset_ms()}"
    return f"transmute+pulse:{bomb}@{eff}"


def _mark_ready():
    global _ready_ts, _ready_seq
    _ready_ts = time.time()
    _ready_seq += 1


_yield_open = False                # the hold gave way to another feature and has not resumed or ended
_yield_open_ts = 0.0               # the last worker step that kept it open
YIELD_OPEN_MAX_S = 30.0            # steps run at most IDLE_S apart: older means the worker stopped stepping


def hold_active(now=None):
    """Pressing now, or given way to another feature and not resumed or
    ended yet (floors: the acquire hook marks the restore due for either).
    The given-way state expires YIELD_OPEN_MAX_S after the last worker step
    that kept it (review P3, PR #32: a worker that stopped stepping)."""
    now = time.time() if now is None else now
    if _yield_open and now - _yield_open_ts <= YIELD_OPEN_MAX_S:
        return True
    return pressing_recently(now)


def pressing_recently(now=None):
    """The inverted worker pressed, or passed every frame gate and waits only
    for the drone / Chain pause, within max(2 x TRANSMUTE_HOLD_HAND_EVERY_MS,
    READY_MIN_S). floors.inverted_hold_here asks it (CodeRabbit F1, PR #11):
    drones and Chain stay paused for the inverted hold only while its presses
    are the clear; a blocked worker stops refreshing it and the normal rules
    come back. Read only."""
    now = time.time() if now is None else now
    return bool(_ready_ts) and now - _ready_ts <= max(2 * _every_s(), READY_MIN_S)


def busy(ignore_rainbow=False, waiters=True):
    """Another feature has or wants the game. A rainbow is never a reason
    (owner 2026-12-12: it only means more ore that tick, logged per press);
    `ignore_rainbow` is kept for the phase path's callers and changes nothing.
    `waiters` False (the transmute+pulse presses, owner 2026-12-13): a
    workflow waiting for the lock is no reason, because a press holds only
    the input gate, never the action lock; the waiter takes the lock on its
    retry and the acquire hook stops the presses then. Lock takes of the
    worker's own (setup, re-pause) still give way to waiters."""
    if getattr(state, "automation_paused", False):
        return "paused"
    lock = state.ingame_action_lock
    if lock.locked():
        return "action lock busy"
    if waiters and getattr(state, "workflows_waiting", None):
        return "a workflow waits for the lock"
    return ""


def blocked(floor=_UNSET, row=_UNSET, now=None):
    """Why nothing may go out now ("" when it may), before any capture."""
    if row is _UNSET:
        row = _row(now)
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
    if (hand.get("bomb"), hand.get("style")) not in HANDS:
        return f"hand {hand.get('style')} {hand.get('bomb')} not supported"
    if floor is _UNSET:
        floor = _known_floor()
    if floor is None and (row is None or floor_mode(None, row) == "off"):
        return "floor unknown"      # a row with the same pulse everywhere goes on
    fm = floor_mode(None if floor is None else int(floor), row)
    if fm == "off":
        if row is not None:
            return f"the row has no pulse on floor {int(floor)}"
        if str(getattr(s, "TRANSMUTE_HOLD_BANDS", "") or "").strip():
            return f"floor {int(floor)} has no TRANSMUTE_HOLD_BANDS band"
        lowest = int(getattr(s, "TRANSMUTE_HOLD_MIN_FLOOR", 0) or 0)
        return f"floor {int(floor)} below TRANSMUTE_HOLD_MIN_FLOOR {lowest}"
    style = "press" if fm == "inverted" else "hold"
    if hand.get("style") != style:
        if row is not None:
            return f"hand {hand.get('style')} {hand.get('bomb')} does not fit the row's pulse"
        return f"hand {hand.get('style')} {hand.get('bomb')} does not fit the {fm} band"
    return busy(ignore_rainbow=style == "press" and timing() == "phase", waiters=style != "press")


# (bomb, style) pairs this worker actuates: the held Transmuter (pulse /
# alternate) and the pressed hand bomb of the inverted hold
HANDS = {("transmuter", "hold"), ("plenty", "press"), ("veinmorph", "press")}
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


def fire_mode(gray):
    """The fire-mode icon: "slow" | "rapid" | "fireall" | "unknown" (none or
    more than one icon above MODE_THR). Only "slow" lets a press out."""
    seen = [name for name, tpl in MODE_TPLS.items() if _found(gray, tpl, MODE_ROI, MODE_THR)["found"]]
    return seen[0] if len(seen) == 1 else "unknown"


def read(img, bomb="transmuter"):
    """What the frame shows: dict(on_mine, rainbow, panel, selected, slow,
    fire_mode, counts, auto, slot). `selected`: the gold frame is on `bomb`'s
    slot (the hand's bomb). `slot` is the bomb on auto-fire, None when
    auto-fire is off or the icon is unsure. Pure apart from template
    matching."""
    from features import bomb_select, catcher, floors
    out = {"on_mine": False, "rainbow": False, "panel": False,
           "selected": False, "slow": False, "fire_mode": "unknown", "counts": {},
           "auto": False, "slot": None, "floor_auto": None, "cherry": None, "stack": None}
    if img is None:
        return out
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    out["on_mine"] = bool(floors.on_mine(gray))
    if not out["on_mine"]:
        return out
    out["rainbow"] = bool(catcher.rainbow_burst(img)[0])
    try:   # floor Auto toggle on the mine HUD: True / False / None (not recognised)
        from features import floor_auto
        out["floor_auto"] = floor_auto._read(img)[0]
    except Exception:
        out["floor_auto"] = None
    out["panel"] = bool(_found(gray, TRANSMUTER_TPL, BOMB_ROI, 0.8)["found"])
    if out["panel"]:
        out["selected"] = bool(bomb_select.selected_at(img, *SLOTS.get(bomb, TRANSMUTER))[0])
        out["slow"] = bool(_found(gray, SLOW_TPL, MODE_ROI, 0.8)["found"])
        out["fire_mode"] = fire_mode(gray)
        out["auto"] = bool(_found(gray, floors.AF_STOP, floors.AF_ROI, 0.85)["found"])
        if out["auto"]:
            out["slot"] = floors.slot_bomb(gray)     # None: the icon is unsure
        for name in ("transmuter", "plenty"):
            n = floors._bomb_count(img, name)
            if n is not None:
                out["counts"][name] = n
        out["cherry"] = floors.cherry_pending(img)
        out["stack"] = floors.cherry_stack(img) if out["cherry"] else None
        n = _read_count(img, BATTERY)
        if n is not None:
            out["counts"]["battery"] = n
        if bomb == "veinmorph":
            n = floors.vein_count(img, gray)
            if n is not None:
                out["counts"]["veinmorph"] = n
    return out


def _read_count(img, slot):
    from core.digit_reader import read_int
    cx, cy = slot
    return read_int(img, (cx - 38, cy + 22, cx + 42, cy + 46), "cnt")


def _cherry_spend(host, view, now, log):
    """Owner 2026-12-19: free Cherry stacks pending on this frame (the panel
    counts green) are spent by a Battery Fire All (CHERRY_SPEND_WORKFLOW,
    queued urgent), not by the hold's slow Fire taps or hand presses. Returns
    the reason the hold waits, "" when it may fire: no stacks, an empty or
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
    from features import bomb_select, floors
    lock = state.ingame_action_lock
    if busy():
        return 0
    with state.action_lock_hook_suppressed():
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
        pending = floors.cherry_pending(img)
        n = 0 if pending is False else floors.cherry_stack(img) if pending else None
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
        lock.release()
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


def _note(host, reason, log, row=_UNSET):
    """Log each change of reason (start, stop, what it waits for); giving
    way to another feature is counted in the summary, not logged. A start and
    a stop are logged at once. Another reason while stopped is logged when it
    has held for WAIT_SETTLE_S: a menu a workflow flips open stays silent, and
    the last line always names what really blocks (2026-12-29: a limit of one
    line a minute left "not on the mine" standing long after the mine was back)."""
    host.step_why = reason                 # this step's reason, yields included (step())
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
    if row is _UNSET:
        row = _row()
    if not reason:
        if getattr(host, "pressing", None):
            log(f"[TRANSMUTE_HOLD] transmute+pulse: pressing {NAMES.get(host.pressing, host.pressing)} (slow) "
                f"while the Transmuter auto-fires")
        else:
            log(f"[TRANSMUTE_HOLD] {mode(row)}: firing the Transmuter (slow) while "
                f"{NAMES.get(_slot_bomb(), _slot_bomb())} auto-fires")
    elif host.reason == "":
        log(f"[TRANSMUTE_HOLD] stopped: {reason}")
    elif host.reason is None:              # the worker's first step
        if reason != "off":
            log(f"[TRANSMUTE_HOLD] waiting: {reason}")
    else:                                  # still stopped, another reason: logged once it settles
        host.reason, host.reason_ts = reason, now
        return
    host.reason, host.reason_ts, host.logged_reason = reason, now, reason


def _summary(host, now, log, row=_UNSET):
    if now - host.summary_ts < SUMMARY_EVERY_S:
        return
    if row is _UNSET:
        row = _row(now)
    if (host.taps or host.presses or host.mine_holds or host.setups or host.skipped
            or host.phase_busy_skips or host.clicks_sent or host.click_bursts or host.clicks_skipped):
        spent = " ".join(f"{k} {host.counts_first[k]}->{host.counts_last[k]}"
                         for k in sorted(host.counts_first) if k in host.counts_last)
        cyc = (f", cycle {host.cycle_sum / host.cycle_n:.2f}s avg over {host.cycle_n}"
               if host.cycle_n else "")
        clicks = (f", clicks {host.clicks_sent} in {host.click_bursts} bursts "
                  f"(avg {(host.clicks_sent / host.click_bursts) if host.click_bursts else 0.0:.1f}/tick, "
                  f"{host.clicks_skipped} skipped, {host.click_refreshes} fresh frame(s))"
                  if host.clicks_sent or host.click_bursts or host.clicks_skipped else "")
        log(f"[TRANSMUTE_HOLD] {mode(row)}: {host.taps} Fire tap(s), "
            f"{host.presses} hand press(es)"
            + (f" ({host.presses_mark} on mark, {host.presses_fallback} fallback)"
               if host.presses_mark or host.presses_fallback else "")
            + (f" ({host.presses_phase} on phase, {host.phase_seen} clear(s) seen"
               + (f", {host.phase_busy_skips} skipped for busy input" if host.phase_busy_skips else "")
               + "; "
               f"latency {host.phase_clock.latency * 1000:.0f} ms, "
               f"period {host.phase_clock.period * 1000:.0f} ms"
               + (f", frames imply {host.phase_clock.fit_period * 1000:.0f} ms"
                  if host.phase_clock.fit_period is not None else "") + ")"
               if (host.presses_phase or host.phase_busy_skips) and host.phase_clock is not None else "")
            + (f" ({host.presses_rainbow} on a rainbow frame)" if host.presses_rainbow else "")
            + (f" ({host.pulse_phase} on phase {_pulse_offset_ms():+d} ms, {host.pulse_fallback} fallback, "
               f"{host.pulse_skips} skipped"
               + (f", late {host.pulse_late_sum / host.pulse_phase * 1000:+.0f} ms avg" if host.pulse_phase else "")
               + ")" if host.pulse_phase or host.pulse_fallback or host.pulse_skips else "") + clicks + ", "
            f"{host.mine_holds} mine hold(s), {host.skipped} skipped, "
            f"{host.setups} setup(s) in the last {(now - host.summary_ts) / 60:.0f} min{cyc}"
            + (f"; counts {spent}" if spent else ""))
    if host.cherry_inline or host.cherry_fireall:
        log(f"[TRANSMUTE_HOLD] free Cherry charges in the last {(now - host.summary_ts) / 60:.0f} min: "
            f"{host.cherry_inline} small stack(s) spent by hand ({host.cherry_spent} charge(s), "
            f"{host.cherry_failed} not finished, {host.cherry_s / max(1, host.cherry_inline) * 1000:.0f} ms avg), "
            f"{host.cherry_fireall} Battery Fire All")
    host.cherry_inline = host.cherry_failed = host.cherry_spent = host.cherry_fireall = 0
    host.cherry_s = 0.0
    host.taps = host.presses = host.mine_holds = host.skipped = host.setups = 0
    host.presses_mark = host.presses_fallback = host.presses_rainbow = 0
    host.presses_phase = host.phase_seen = host.phase_busy_skips = 0
    host.pulse_phase = host.pulse_fallback = host.pulse_skips = 0
    host.pulse_late_sum = 0.0
    host.clicks_sent = host.clicks_skipped = host.click_bursts = host.click_gate_off = 0
    host.click_refreshes = 0
    host.cycle_sum, host.cycle_n = 0.0, 0
    host.counts_first, host.counts_last = {}, {}
    host.summary_ts = now


def _pause_chain(screen, tap, sleep, log, floor):
    """Inverted setup, under the action lock: the Chain toggle shows only
    while the Chain bomb is selected, so select it, read the toggle, record
    it (floors.note_chain_look) and, when the floor wants it paused, pause it
    (verified). Returns "ok" or why not (CodeRabbit F3, PR #11)."""
    from features import bomb_select, drone_pause, floors
    tap(*CHAIN, "chain slot")
    sleep(0.5)
    img = screen()
    if not bomb_select.selected_at(img, *CHAIN)[0]:
        return "Chain not selected"
    look = drone_pause.toggle_state("chain", img)
    floors.note_chain_look(look)
    if look is None:
        return "Chain toggle unreadable"
    if look == "running":
        if floors.hold_table_wants(floor, assume_ready=True)[0] != "paused":   # the #6 Chain table
            return "Chain wanted running here"
        tap(*drone_pause.TOGGLES["chain"]["button"], "chain toggle")
        floors.note_chain_held(True)           # ours to put back when the hold stops
        sleep(0.8)
        look = drone_pause.toggle_state("chain", screen())
        floors.note_chain_look(look)
        if look != "paused":
            return "Chain pause not confirmed"
        log("[TRANSMUTE_HOLD] setup: Chain bomb paused (transmute+pulse)")
    return "ok"


def _setup(view, screen, tap, sleep, log, hand=None, floor=None):
    """Under the action lock (not waited for): open the panel, (inverted:
    confirm the Chain paused first), select the hand's bomb, cycle the fire
    mode to slow. Returns "ok" or why not."""
    from features import bomb_select, floors
    lock = state.ingame_action_lock
    if busy():
        return "busy"
    with state.action_lock_hook_suppressed():  # its own take: no acquire hook
        if not lock.acquire(blocking=False):
            return "busy"
    try:
        hand = hand or _hand()
        if not hand:
            return "no background input in the decision"
        bomb = hand["bomb"]
        img = screen()
        view = read(img, bomb)
        if not view["on_mine"]:
            return "not on the mine"
        if not view["panel"]:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            m = _found(gray, floors.BOMB_CLOSED, floors.BOMB_TOGGLE_ROI, 0.8)
            if not m["found"]:
                return "bomb panel not found"
            tap(m["cx"], m["cy"], "bomb panel")
            sleep(0.6)
            view = read(img := screen(), bomb)
            if not view["panel"]:
                return "bomb panel did not open"
        if hand.get("style") == "press" and not floors.chain_paused():
            why = _pause_chain(screen, tap, sleep, log, floor)
            if why != "ok":
                return why
            view = read(img := screen(), bomb)      # the Chain is selected now
        if not view["selected"]:
            tap(*SLOTS[bomb], f"{bomb} slot")
            sleep(0.5)
            img = screen()
            if not bomb_select.selected_at(img, *SLOTS[bomb])[0]:
                return f"{NAMES[bomb]} not selected"
            view = read(img, bomb)
        for _ in range(3):
            if view["slow"]:
                break
            tap(*MODE_BTN, "fire mode")
            sleep(0.6)
            view = read(screen(), bomb)
        if not view["slow"]:
            return "slow fire mode not reached"
        if not view["selected"]:
            return f"{NAMES[bomb]} not selected"
        log(f"[TRANSMUTE_HOLD] setup: {NAMES.get(hand['bomb'], hand['bomb'])} selected, fire mode slow")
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

    def cptap(x, y, since, ms, gap_ms):   # pulse clicks: passive press with the clicks' own gap
        return tapper.passive_tap(x, y, since, SETTLE_S, 3, hold_ms=ms, gap_ms=gap_ms)

    def chold(x, y, since, stop, max_s):  # pulse react: a mine press that ends on the frame of the death
        return tapper.hold_until(x, y, since, stop, max_s, SETTLE_S, 3, poll_s=0.004)

    return {"screen": screen, "tap": tap, "ptap": ptap, "hold": hold, "sleep": _stop_evt.wait,
            "wait": _phase_wait, "mono": time.monotonic, "default": True,
            "clock": time.time, "input_busy": tapper.input_busy, "free_at": tapper.next_free_at,
            "wanted": tapper.input_wanted, "cptap": cptap, "click_free_at": tapper.next_free_at,
            "last_active": tapper.last_active_input_ts, "down_at": tapper.last_down_at,
            "chold": chold, "react_open": _react_open}


WAKE_WORKFLOW = "floor_manager"   # the auto-fire / floor check (buff_zone.FLOOR_WORKFLOW)
WAKE_COOLDOWN_S = 30.0            # at most one wake per this long (a flapping block cannot flood)
EMPTY_WAKE_REASON = "Transmuter empty"   # the stop that switches the pulsed bomb to auto-fire


def _wake_floor_manager(log, why="drones / Chain back to the normal rules"):
    """Queue an urgent floor_manager run, the path the buff watchers use
    (watchers -> workflows.queue_run, star_buff_start). True when queued."""
    try:
        from features import workflows
        queued = workflows.queue_run(WAKE_WORKFLOW, priority="urgent", expires_s=60.0,
                                     source="transmute hold left pressing")
    except Exception:
        queued = False
    log(f"[TRANSMUTE_HOLD] transmute+pulse: stopped pressing -> {WAKE_WORKFLOW} "
        f"{'queued' if queued else 'not queued'} ({why})")
    return queued


def step(host, io=None, log=None, now=None):
    """One frame and one round of the current variant. Returns seconds to
    wait. `io` (tests): screen() -> (img, ts), tap(x, y, name), ptap(x, y,
    since, ms) -> "tapped"|"skipped"|"failed", hold(x, y, since, stop, max_s)
    -> (result, held_s, why), sleep(s).

    Coordinator 2026-12-12 (residual a of CodeRabbit F1): on the edge from
    the pressing phase (a step that marked the worker ready) to a step that
    did not (blocked for any reason), queue one urgent auto-fire check, so
    drones and Chain go back to the normal rules at once instead of at the
    next scheduled check. Once per edge, at most every WAKE_COOLDOWN_S."""
    log = log or (lambda m: bot_log(m, "TXT"))
    before = _ready_seq
    host.phase_synced = False
    host.step_why = ""
    try:
        wait = _step(host, io, log, now)
    finally:
        if not host.phase_synced:
            # owner 2026-12-12 (clock-driven presses): any step that did not
            # pass the whole gate chain - a refusal, a yield, a setup, another
            # mode, an exception - stops the press scheduler at once
            _disarm(host)
        _react_tidy(host, io)
    ready = _ready_seq != before
    if host.in_pressing and not ready and _held_by_hold_decider():
        # the auto-fire check (floor_manager) holds the lock to make the
        # hold's own drone / Chain decision: the worker stays ready for it
        _mark_ready()
        ready = True
    at = time.time() if now is None else now
    if ready:
        host.yielded = False
    elif host.yielded and not host.in_pressing and host.step_why == EMPTY_WAKE_REASON:
        # the Transmuter ran out while another feature had the game: the
        # pulsed bomb still goes on auto-fire at once
        host.yielded = False
        host.wake_ts = at
        host.wakes += 1
        _wake_floor_manager(log, why="the Transmuter is empty: the pulsed bomb goes on auto-fire")
    elif (host.yielded and not host.in_pressing and host.step_why and host.step_why not in _YIELDS
          and _left_held() and at - host.wake_ts >= WAKE_COOLDOWN_S):
        # review P3 (PR #31): the lock holder's restore did not put drones /
        # Chain back and the hold has not resumed: the old retry, the floor
        # check, once
        host.yielded = False
        host.wake_ts = at
        host.wakes += 1
        _wake_floor_manager(log, why="drones / Chain still paused after the interruption")
    elif host.yielded and not host.in_pressing and _hold_ended(host.step_why) and not _left_held():
        # the decision ended the hold meanwhile and nothing it paused is
        # left; with something left, the retry above fires once the cooldown
        # has passed (CodeRabbit, PR #32)
        host.yielded = False
    if host.in_pressing and not ready:
        _clear_ready()                     # the floor rules are the normal ones from now
        if host.step_why in _YIELDS:
            # Owner 2026-12-13: transmute+pulse is an ongoing state that only
            # gives way to an interruption, and checks that take the lock must
            # be unobtrusive. Another feature has or wants the lock: no floor
            # check is queued (it only interrupted the hold again, 27 in an
            # hour) and nothing is put back here. Drones and a held Chain go
            # back on right before the lock holder's first input
            # (floors._before_input); a holder that sends none changes
            # nothing, and its release wakes the worker.
            host.yielded = True
        else:
            done = _restore(host, io or _default_io(), log)
            if host.reason == EMPTY_WAKE_REASON:
                # owner 2026-12-13: when the Transmuter runs out, the pulsed bomb
                # goes on auto-fire at once (autofire._pulsed_on_auto): the check
                # that switches it is queued now, whatever the drones did and
                # without the cooldown. Once per edge; the switch takes the
                # Transmuter off the slot, so pressing cannot resume until it has
                # stocks.start again.
                host.wake_ts = at
                host.wakes += 1
                _wake_floor_manager(log, why="the Transmuter is empty: the pulsed bomb goes on auto-fire")
            elif not done and at - host.wake_ts >= WAKE_COOLDOWN_S:
                # not put back now: the auto-fire check puts drones (normal rules)
                # and a held Chain (its flag) back; queue it at once
                host.wake_ts = at
                host.wakes += 1
                _wake_floor_manager(log)
    _set_yield_open(host.yielded)
    host.in_pressing = ready
    return wait


def _set_yield_open(on):
    global _yield_open, _yield_open_ts
    _yield_open = bool(on)
    _yield_open_ts = time.time() if on else 0.0


def _hold_ended(why):
    """A step reason from `blocked` that means the decision ended the hold
    (not a pause in it): mode off, no hand, a hand or floor band that does
    not fit."""
    return (why in ("off", "no background input in the decision",
                    "no combo row in charge now")
            or why.startswith("hand ") or (why.startswith("floor ") and why != "floor unknown")
            or why.startswith("the row has no pulse")
            or why.startswith("the combo row is malformed"))


def _left_held():
    """Drones or a Chain the hold paused are still flagged paused."""
    from features import floors
    return bool(floors._drones_paused or floors.chain_held())


def _held_by_hold_decider():
    """The action lock is held by the auto-fire check workflow that decides
    drones and Chain for the hold (floors.HOLD_DECIDERS)."""
    from features import floors
    lock = state.ingame_action_lock
    # workflow_lock_holder, not workflows_running: a run checks without the
    # lock until its first input (review P2, PR #39)
    return bool(lock.locked()) and getattr(state, "workflow_lock_holder", None) in floors.HOLD_DECIDERS


def _clear_ready():
    global _ready_ts
    _ready_ts = 0.0


def stop_pressing():
    """Another feature took the action lock (floors._acquire_hook): the hold
    stops pressing at once. Its readiness is cleared, so the floor rules are
    the normal ones; the worker sees the lock busy on its next step, and the
    acquiring thread puts back drones and the held Chain. The phase press
    scheduler is disarmed and woken at once (its sleep is `_phase_wait`); it
    holds no lock while it sleeps, so the acquiring thread never waits for
    it."""
    _clear_ready()
    if _phase_host is not None:
        _disarm(_phase_host)
    _wait_wake.set()


def _restore(host, io, log):
    """Coordinator 2026-12-12 (PR #11): the hold stopped on the mine (a
    workflow wants the lock, the owner's pause, no hand, ...), so
    put back what it paused: drones running and a Chain it paused running,
    each verified on a fresh frame (floors.resume_drones_for_leaving, the
    leave-the-mine hook's own routine, which also selects back the slot's
    bomb). Under the action lock taken without waiting; a rainbow does not
    defer it (owner 2026-12-12). On the owner's "Pause after current"
    edge this is the worker finishing its current action, so it runs then and
    nothing after it. Returns True when nothing paused by the hold is left;
    otherwise the flags stay for the next auto-fire check (and the leave hook
    covers a workflow that leaves the mine first)."""
    from features import floors
    if not (floors._drones_paused or floors.chain_held()):
        return True
    lock = state.ingame_action_lock
    with state.action_lock_hook_suppressed():  # its own take: no acquire hook
        if not lock.acquire(blocking=False):
            return False
    try:
        host.restores += 1
        floors.resume_drones_for_leaving(
            log, lambda: io["screen"]()[0], lambda x, y: io["tap"](x, y, "restore after the hold"),
            io["sleep"], why="the transmute+pulse hold stopped", owner_pause_ok=True)
        return not (floors._drones_paused or floors.chain_held())
    finally:
        lock.release()


def _step(host, io, log, now):
    io = io or _default_io()
    clock = io.get("clock", time.time)
    start = clock()                     # the cycle runs from here (capture included)
    now = start if now is None else now
    row = _row(now)                     # one row for this whole step
    floor = _known_floor()
    _summary(host, now, log, row=row)
    m = mode(row)
    reason = blocked(floor, row=row)
    if reason:
        _note(host, reason, log, row=row)
        _set_status(host, "off" if m == "off" else "blocked", row=row)
        return IDLE_S
    # Review follow-up 1 (B2): no frame is reused. The bomb rotation (Fire All
    # every 10 min) changes the fire mode and the selection with no input of
    # ours, so a frame older than this cycle cannot vouch for either: every
    # Fire input below follows a capture that just showed the hand's bomb
    # selected and the mode on slow.
    hand = _hand()                         # blocked() read it, but it can expire
    if not hand:                           # meanwhile: never fire on a stale one
        _note(host, "no background input in the decision", log, row=row)
        _set_status(host, "waiting", row=row)
        return IDLE_S
    bomb = hand["bomb"]
    fm = _mode_at(floor, row)
    pressing = hand.get("style") == "press"
    host.pressing = bomb if pressing else None
    tag = _inverted_tag(bomb, floor) if pressing else (fm if fm != "off" else None)
    phase_sync = pressing and effective_timing(floor) == "phase"
    shared = _stream_frame(host, io) if phase_sync else None
    if shared is not None:
        # phase sync on the star stream's frame (one every ~0.43 s): no
        # capture of our own (docs/INVERTED_HOLD.md 12, frame source)
        img, ts, arrived_wall = shared
        host.frame_arrival = _mono(io)() - (clock() - arrived_wall)
        host.frame_capture_s = arrived_wall - ts
        host.frame_source = "stream"
    else:
        img, ts = _react_frame(host, clock) or io["screen"]()
        # phase timing stamps the frame at its arrival, on the monotonic clock
        # (docs/INVERTED_HOLD.md 12); `ts` (wall, before the capture) stays the
        # passive tap's `since`
        host.frame_arrival = _mono(io)()
        host.frame_capture_s = clock() - ts
        host.frame_source = "own"
    view = read(img, bomb)
    if img is not None and view["on_mine"]:
        # the right drone toggle's real look on this frame: an unverified
        # toggle tap (drone_pause "verify": False) that did not land shows here
        from features import floors as _floors
        _floors._note_drones(img)
    for name, n in view["counts"].items():
        host.counts_first.setdefault(name, n)
        host.counts_last[name] = n
    host.phase_rainbow = bool(view["rainbow"])
    host.rainbow_frame = bool(view.get("rainbow"))   # logged per press only (owner: not a stop)
    if view.get("cherry") is False:
        # A white panel ends the Cherry spend attempts on this frame, also when
        # a gate below refuses it (CodeRabbit, PR #120): an exhausted counter
        # must not skip the next stack's Battery Fire All.
        host.cherry_tries = 0
    why = ("no frame" if img is None else "not on the mine" if not view["on_mine"]
           else f"{NAMES.get(bomb, bomb)} empty" if view["counts"].get(bomb) == 0
           else "Transmuter empty" if pressing and view["counts"].get("transmuter") == 0
           # coordinator 2026-12-12: a press needs floor Auto off on its frame,
           # so no game-side floor step can happen during the hold
           else ("floor Auto on" if view.get("floor_auto") else "floor Auto not recognised")
           if pressing and view.get("floor_auto") is not False else "")
    if not why:
        # Review follow-up 1 (B1): refuse unless the panel shows the decision's
        # own slot bomb on auto-fire. Holding Fire while the slot runs Exp, the
        # Veinmorpher or nothing would spend the held Transmuter for no reason.
        slot_want = _slot_bomb()
        if slot_want is None:                  # fail closed: no slot, no Fire
            why = "the decision names no auto-fire slot"
        elif row is not None and view["slot"] == "transmuter":
            # rule 5: the pulse is off while the auto-fire slot shows the Transmuter
            why = "auto-fire shows transmuter, the pulse is off on its slot"
        elif not (view["auto"] and view["slot"] == slot_want):
            why = (f"auto-fire shows {view['slot'] or 'nothing'}, the decision put {slot_want} in the slot"
                   if view["auto"] else f"auto-fire is off, the decision put {slot_want} in the slot")
    if why:
        _note(host, why, log, row=row)
        _set_status(host, "waiting", tag, row=row)
        return IDLE_S
    # The press gate (coordinator 2026-12-12, hard gate): this frame, captured
    # for this press, must show the hand bomb selected and the slow icon (not
    # rapid, Fire All or unreadable). The hold variants keep their slow check.
    ready = view["panel"] and view["selected"] and (view["fire_mode"] == "slow" if pressing else view["slow"])
    small = not pressing and _cherry_small(host, view)
    if small and ready:
        _cherry_inline(host, io, ts, view["stack"], log)
        return 0.02
    # a small stack waits for the setup below, never for the Fire All
    cherry = "" if small else _cherry_spend(host, view, now, log)
    if cherry:
        _note(host, cherry, log, row=row)
        _set_status(host, "waiting", tag, row=row)
        return IDLE_S
    if not ready:
        if pressing and view["panel"] and view["selected"]:
            _note(host, f"fire mode {view['fire_mode']}, not slow: no press", log, row=row)
        if now - host.setup_ts < SETUP_RETRY_S:
            _set_status(host, "waiting", tag, row=row)
            return IDLE_S
        host.setup_ts = now
        _set_status(host, "setup", tag, row=row)
        result = _setup(view, lambda: io["screen"]()[0], io["tap"], io["sleep"], log, hand=hand, floor=floor)
        if result != "ok":
            _note(host, f"setup: {result}", log, row=row)
        else:
            host.setups += 1
        return 0.3
    if pressing:
        from features import floors
        # Review (PR #12): ready only where the Chain table lets the hold
        # pause the Chain (asked as if ready, the same answer _setup refuses
        # on). On a crit floor the table keeps the Chain running, so the
        # worker never marks itself ready there and hold_fact never reads
        # "inverted" (it would pause the drones below the pause floor while
        # nothing presses).
        if floors.hold_table_wants(floor, assume_ready=True)[0] != "paused":
            _note(host, "Chain wanted running here (Chain table)", log, row=row)
            _set_status(host, "waiting", tag, row=row)
            return IDLE_S
        # CodeRabbit F1 (PR #11): every frame gate passed, so the worker is
        # ready; floors keeps drones and Chain paused for the hold only while
        # this is fresh (pressing_recently). Marked before the drone gate so
        # start-up cannot deadlock: ready -> the auto-fire check pauses the
        # drones -> the next step presses.
        _mark_ready()
        if not floors.chain_paused():
            # CodeRabbit F3: no press until the Chain is confirmed paused
            # (its toggle shows only with the Chain selected: setup reads and
            # pauses it, rate-limited like any setup).
            _note(host, "Chain bomb not confirmed paused", log, row=row)
            if now - host.setup_ts < SETUP_RETRY_S:
                _set_status(host, "waiting", tag, row=row)
                return IDLE_S
            host.setup_ts = now
            _set_status(host, "setup", tag, row=row)
            result = _setup(view, lambda: io["screen"]()[0], io["tap"], io["sleep"], log, hand=hand, floor=floor)
            if result != "ok":
                _note(host, f"setup: {result}", log, row=row)
            else:
                host.setups += 1
            return 0.3
        why, drones = _drone_gate(floor)
        if why and drones == "paused" and not floors.drones_paused():
            # The resume transition (owner 2026-12-13: "It is a distinct
            # transitionary mechanism"): the interrupting activity is done and
            # the leave-mine rule left the drones on, so the worker pauses
            # them again itself, on this frame, and presses at once.
            if _repause(host, io, img, log, now):
                return 0.0
        if why:
            _note(host, why, log, row=row)
            _set_status(host, "waiting", tag, row=row)
            return IDLE_S
        _note(host, "", log, row=row)
        # coordinator 2026-12-12: presses with the drones running on purpose
        # (e.g. floor 65) are marked so their resource-panel rows separate
        phase = "pressing:drones-running" if drones == "running" else "pressing"
        if not host.phase.startswith("pressing"):
            host.last_press_ts = clock()       # the fallback clock starts when pressing may start
        kind = "interval"
        if effective_timing(floor) == "phase":
            return _phase_sync(host, io, img, ts, floor, view, row=row)
        if effective_timing(floor) == "mark":
            # Press on mark (coordinator 2026-12-12): this same fresh frame,
            # already checked for the selection, the slow icon and the slot,
            # must show the set Transmuter-marked, or the fallback timeout
            # (TRANSMUTE_HOLD_HAND_EVERY_MS since the last press) has passed.
            # Only on a zone the detector is calibrated for (Stone); elsewhere
            # effective_timing is interval and HAND_EVERY_MS the fixed gap.
            from features import transmute_marks
            if transmute_marks.mark_state(img, floor) == "marked":
                kind = "mark"
            elif clock() - host.last_press_ts >= _every_s():
                kind = "fallback"
            else:
                _set_status(host, phase, tag, row=row)
                return MARK_POLL_S
        return _press(host, io, ts, start, clock, tag, phase, kind, row=row)
    _note(host, "", log, row=row)
    # the variant is the floor's band mode (TRANSMUTE_HOLD is then only "on")
    if fm == "pulse" and pulse_timing() == "react" and _react_ready(host, io, floor, log):
        return _pulse_react(host, io, img, ts, floor, row, log)
    if fm == "pulse" and pulse_timing() in CLOCKED:
        return _pulse_phase(host, io, img, ts, start, clock, row=row, floor=floor)
    if fm in ("pulse", "alternate"):
        return _fire(host, io, fm, ts, start, clock, row=row)
    return 0.05


def wake_resume():
    """The action lock was released (floors._release_hook) on an inverted
    floor with the drones waiting to be paused again: end the worker's wait so
    its next step runs the resume transition at once."""
    _resume_wake.set()


def _repause(host, io, img, log, now):
    """The resume transition: pause the right drone toggle again under the
    action lock (taken without waiting, own take: no acquire hook) on the
    step's fresh frame, verified (drone_pause.fix_toggle re-reads it), and
    note the paused look for the drone gate. True when the drones are paused
    now. Rate-limited to REPAUSE_RETRY_S between attempts."""
    from features import drone_pause, floors
    if now - host.repause_ts < REPAUSE_RETRY_S:
        return False
    host.repause_ts = now
    if drone_pause.right_state(img) != "running":
        return False
    if busy():
        # a waiting workflow comes first: pausing now would only be undone by
        # its first input
        return False
    lock = state.ingame_action_lock
    with state.action_lock_hook_suppressed():
        if not lock.acquire(blocking=False):
            return False
    try:
        screen = lambda: io["screen"]()[0]  # noqa: E731
        ok = drone_pause.fix_toggle("right", screen, lambda x, y: io["tap"](x, y, "re-pause after an interruption"),
                                    io["sleep"], img, log, want="paused")
        if ok:
            # owner 2026-12-13: one click, trusted; this worker's next frame
            # (_note_drones in _step) corrects it if the tap did not land
            floors.note_drones_look("paused")
    finally:
        lock.release()
    if ok and floors.drones_paused():
        host.repauses += 1
        log("[TRANSMUTE_HOLD] transmute+pulse: drones paused again after the interruption (resume transition)")
        return True
    return False


def _drone_gate(floor):
    """(why, wanted): why no press may go out for the drones ("" when it
    may) and the drone table's answer (floors.hold_table_wants), without a
    capture (docs/INVERTED_HOLD.md 6): a "paused" answer needs the toggle last
    seen paused (a resume by the leave-mine hook means the re-pause is
    pending: the drones would clear the set, no press); "running" means
    drones run here on purpose (DRONE_PAUSE_BELOW_FLOOR), so presses go out as
    on floor 65; None (no read floor): no press."""
    from features import floors
    wanted = floors.hold_table_wants(floor)[1]                  # the #6 drone table, as actuated
    if wanted is None:
        return "drone state unknown (floor not read)", wanted
    if wanted == "paused" and not floors.drones_paused():
        return "drones not paused yet (re-pause pending)", wanted
    return "", wanted


def _press(host, io, ts, start, clock, tag, phase="pressing", kind="interval", row=_UNSET):
    """One hand press of TRANSMUTE_HOLD_HAND_PRESS_MS on Fire, passive input
    checked against the frame captured at `ts` for this press. `kind`: "mark"
    or "fallback" (timing mark: the next step captures at once and waits for
    the next mark) or "interval" (the cycle of TRANSMUTE_HOLD_HAND_EVERY_MS
    runs from `start`, the beginning of the step, capture and checks
    included)."""
    _set_status(host, phase, tag, row=row)
    press_ms = int(getattr(s, "TRANSMUTE_HOLD_HAND_PRESS_MS", 100))
    host.tap_start = clock()               # the phase timing's latency runs from here
    result = io["ptap"](FIRE[0], FIRE[1], ts, press_ms)
    host.tap_return = clock()              # trace: when the tap call returned
    if result != "tapped":
        host.skipped += 1
        return 0.3
    at = clock()
    host.presses += 1
    if host.rainbow_frame:
        host.presses_rainbow += 1          # owner 2026-12-12: more ore for that tick, nothing else
    if kind not in ("phase", "phase-fallback"):
        host.last_press_ts = at            # (the phase scheduler keeps its own, on the monotonic clock)
    _mark_ready()
    host.last_press_kind = kind
    if kind == "mark":
        host.presses_mark += 1
    elif kind in ("fallback", "phase-fallback"):
        host.presses_fallback += 1
    elif kind == "phase":
        host.presses_phase += 1
    _note_fire(host, at)
    if kind != "interval":
        return MARK_POLL_S
    return max(0.02, _every_s() - (clock() - start))


GATE_VALID_S = 0.6        # phase: a frame that passed every gate arms the press scheduler this long from
                          # its arrival (owner 2026-12-12/13, the documented exception in
                          # docs/INVERTED_HOLD.md 12): one star stream period (0.43 s) plus slack for a
                          # late frame, so the authorising frame is at most its capture time + 0.6 s old
PHASE_TAP_LATE_S = 0.04   # phase: the scheduler still presses for a landing this late (a late wake-up)
SCHED_IDLE_S = 0.05       # phase: scheduler re-check while not armed
SCHED_MAX_SLEEP_S = 0.25  # ... and at most this long between plans while armed
PHASE_LATE_GAIN = 0.2     # phase: integral gain on a press's lateness against its schedule
PHASE_LATE_MAX_S = 0.1    # ... bounded
PHASE_OBS_LO_MAX_S = 0.45  # phase: no clear by then after a tap -> that press's observation is dropped
PHASE_OBSERVE_MAX_S = 1.0  # ... given up after this long (the clear was missed)
PHASE_REFILL_MARGIN_S = 0.03   # the set is taken as back this long after the predicted refill


def _phase_offset_ms():
    return int(getattr(s, "TRANSMUTE_HOLD_PHASE_OFFSET_MS", 60))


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


def _phase_clock(host):
    """The host's PhaseClock with the period and the latency from their live
    settings, read on every call (owner 2026-12-13: both fixed, no live
    correction; the period from GAME_SPEED, TRANSMUTE_HOLD_PHASE_LATENCY_MS).
    The latency runs from the tap call, so it includes the press when the
    game fires on release."""
    from features import hold_phase
    latency = int(getattr(s, "TRANSMUTE_HOLD_PHASE_LATENCY_MS", 235)) / 1000.0
    period = _clock_period(host, host.phase_clock)
    if host.phase_clock is None:
        host.phase_clock = hold_phase.PhaseClock(period_s=period, latency_s=latency)
    host.phase_clock.latency = latency
    host.phase_clock.set_period(period)
    return host.phase_clock


PERIOD_NOTE_FRAC = 0.05   # phase trace: flag a logged period fit this far off the setting (no action)


def _trace_on():
    return bool(os.environ.get("OBELISK_PHASE_TRACE"))


def _bar_rows(img):
    """Trace only: the bar rows of the collected-resources panel on this
    frame, [[icon, gain, per_min, total], ...] (features/resource_panel,
    ~1 ms on the frame already captured, no capture of its own)."""
    try:
        from features import resource_panel
        return [[r.icon, r.gain, r.per_min, r.total] for r in resource_panel.read_panel(img)
                if str(r.kind).startswith("bar")]
    except Exception:
        return None


def _bars_gained(before, after):
    """Sum of the bar totals' rise between two panel reads, per icon seen in
    both with a total (None when no icon pairs up)."""
    if not before or not after:
        return None
    lo = {r[0]: r[3] for r in before if r[3] is not None}
    pairs = [(lo[r[0]], r[3]) for r in after if r[3] is not None and r[0] in lo]
    return sum(b - a for a, b in pairs) if pairs else None


def _phase_resync(host, clk, img, ts, floor, started=None, extras=None, defer=None):
    """Presence observation (owner 2026-12-12: detection calibrates, it does
    not trigger; owner 2026-12-13: the latency stays the setting, the bracket
    is logged only): after a phase press, a frame showing the set fresh (the
    press frame or a later one) and then the first frame showing it cleared
    bracket the landing between the two; the refill of that clear gates the
    next press. A cleared frame before any fresh one is the previous clear
    (at one press per auto tick the refill comes only ~0.07 s before the
    auto landing) and is not used. Only frames whose capture STARTED after
    the tap count (`started`, on the same clock as `ts`): a frame imaged
    before the tap can still show the previous clear. Only where the field
    detector is calibrated (Stone, as the mark detector).

    With OBELISK_PHASE_TRACE each observation ends in one "landing" event:
    the bracket (absolute and after the tap), the latency setting and
    whether it lies inside, the marks on the last fresh frame before the
    clear (transmute_marks.mark_state), the field states seen after the tap,
    and the bar rows of the resource panel on the last fresh and the clear
    frame with the bars gained between them. `extras` ({"marks", "bars"} of
    this frame) and `defer` (a list collecting the landing rows) let the sync
    read the frame and write the trace outside the phase lock."""
    from features import hold_phase, transmute_marks
    if host.phase_pending is None:
        return
    tap, lo, fresh_seen = host.phase_pending
    if started is not None and started < tap:
        return
    obs = getattr(host, "phase_obs", None)
    if obs is None:
        obs = host.phase_obs = {}
    tracing = _trace_on()
    if tracing and extras is None:
        extras = {"marks": transmute_marks.mark_state(img, floor), "bars": _bar_rows(img)}
    if ts - tap > PHASE_OBSERVE_MAX_S or not transmute_marks.calibrated(floor):
        host.phase_pending = None
        return
    look = hold_phase.field_state(img)
    if tracing:
        obs.setdefault("fields", []).append([round(ts - tap, 4), look])
    if look == "fresh" and ts - tap > PHASE_OBS_LO_MAX_S:
        # no clear this long after the tap: the press did not clear at once
        # (an empty field, a missed press); not a landing bracket
        host.phase_pending = None
    elif look == "fresh":
        host.phase_pending = (tap, max(lo, ts), True)
        if tracing:
            obs["marks"] = extras["marks"]
            obs["bars_lo"] = extras["bars"]
    elif look == "cleared" and fresh_seen:
        clk.observe_clear(tap, lo, ts)             # counts the clear (logged); the latency stays the setting
        # the refill gate keeps predicting the clear from the latency, held
        # inside what the frames saw
        clear = min(max(tap + clk.latency, lo), ts)
        host.phase_set_ready = clk.refill_at(clear) + PHASE_REFILL_MARGIN_S
        host.phase_seen += 1
        host.phase_pending = None


STREAM_SLACK_S = 0.1      # phase: wait for the stream's next frame until its period plus this


SHADOW_MAX = 4   # open shadow observations kept (one per press; the oldest closes as missed)
SHADOW_LATE_S = 0.1   # a "no-clear" frame must be imaged this long after the predicted landing


def _shadow_press(host, clk, tap, out):
    """Trace only (logging fix 2026-12-13, live part b: at ~0.4 s between
    frames and one press per 0.6 s tick, the next press replaced the
    observation before any frame came, so 421 of 511 presses had no landing
    event and none was "clear"). Opens one landing observation per press,
    independent of `phase_pending` (which drives the refill gate and is
    unchanged): the set is back from the previous clear at `ready` (the
    refill gate before this press); the last synced frame that did not show
    the set cleared is its "before" frame. No timing input reads this."""
    last = getattr(host, "phase_last", None)
    # (arrival, marks, bars, capture start): the frame was imaged in between
    pre = ((last[0], last[2].get("marks"), last[2].get("bars"), last[3] if len(last) > 3 else None)
           if last and last[1] != "cleared" else None)
    host.phase_shadow.append({"press": host.presses, "tap": tap, "ready": host.phase_set_ready,
                              "landing": tap + clk.latency, "pre": pre, "fresh": None,
                              "fields": []})
    while len(host.phase_shadow) > SHADOW_MAX:
        # into `out`: the caller holds the phase lock and writes after it
        _shadow_close(host, clk, host.phase_shadow.pop(0), "missed", None, None, out)


def _shadow_frame(host, clk, ts, started, look, extras, out, floor):
    """One synced frame (arrival `ts`, capture start `started`, field
    `look`) for every open observation. A frame imaged before a tap only
    refreshes that press's before frame. After the tap: a non-cleared frame
    imaged before the predicted landing is the before frame; a fresh frame
    is the bracket's low end; a cleared frame closes the observation -
    "clear" when a fresh frame after the tap was seen (observed bracket),
    "clear-inferred" when the frame's capture began after the set was back
    from the previous clear (`ready`; a frame captured earlier can show
    that clear and is skipped) and it arrived after the predicted landing;
    "no-clear" only when a fresh frame proves it (imaged after the
    predicted landing plus SHADOW_LATE_S and before a clear there could
    have refilled); a fresh frame later than PHASE_OBS_LO_MAX_S without
    that proof: "unseen" (a clear may have fallen between frames);
    PHASE_OBSERVE_MAX_S: "missed". Off the calibrated zone the field reads
    nothing and observations close as missed."""
    from features import transmute_marks
    keep = []
    start = started if started is not None else ts
    for o in getattr(host, "phase_shadow", []):
        tap = o["tap"]
        if start < tap:
            if look != "cleared" and (o["pre"] is None or ts > o["pre"][0]):
                o["pre"] = (ts, extras.get("marks"), extras.get("bars"), started)
            keep.append(o)
            continue
        o["fields"].append([round(ts - tap, 4), look])
        if ts - tap > PHASE_OBSERVE_MAX_S or not transmute_marks.calibrated(floor):
            _shadow_close(host, clk, o, "missed", None, None, out)
            continue
        if look == "cleared":
            if o["fresh"] is not None:
                _shadow_close(host, clk, o, "clear", o["fresh"][0], (ts, extras.get("bars")), out)
                continue
            # the set was surely back (`ready`) before this frame's capture
            # began and it shows cleared again: a clear after the return,
            # attributed to the press aimed there (it arrived after the
            # predicted landing). Without a known return, the capture must
            # begin after the predicted landing.
            back = start >= o["ready"] if o["ready"] is not None else start >= o["landing"]
            # and a frame showed the set back (not cleared) within one tick
            # before the tap or after it: a field that never shows the set
            # (an empty field, an unread one) infers nothing
            seen_back = o["pre"] is not None and o["pre"][0] >= tap - clk.period
            if back and seen_back and ts >= o["landing"]:
                lo = max(tap, o["ready"] or tap, _pre_start(o["pre"]) if o["pre"] else tap)
                _shadow_close(host, clk, o, "clear-inferred", lo, (ts, extras.get("bars")), out)
                continue
            keep.append(o)                    # the previous clear still showing
            continue
        if look == "fresh" and start >= o["landing"] + SHADOW_LATE_S \
                and ts <= o["landing"] + clk.refill_at(0.0):
            # imaged after the predicted landing (with a margin for a late
            # press) and before a clear there could have refilled: the
            # press did not clear the set
            _shadow_close(host, clk, o, "no-clear", None, None, out)
            continue
        if look == "fresh" and ts - tap > PHASE_OBS_LO_MAX_S:
            # the set is back and no frame caught it cleared: a clear may
            # have fallen between frames (not shown either way)
            _shadow_close(host, clk, o, "unseen", None, None, out)
            continue
        if look == "fresh":
            o["fresh"] = (ts, extras.get("marks"), extras.get("bars"))
        if start < o["landing"] and look != "cleared":
            o["pre"] = (ts, extras.get("marks"), extras.get("bars"), started)
        keep.append(o)
    host.phase_shadow = keep


def _pre_start(pre):
    """A before frame's capture start (its arrival when unknown)."""
    return pre[3] if len(pre) > 3 and pre[3] is not None else pre[0]


def _shadow_close(host, clk, o, outcome, lo, hi, out):
    """One "landing" trace event for a closed shadow observation: the
    bracket (absolute and after the tap) with `inferred` saying whether its
    low end was seen fresh or inferred from the model, the latency setting
    and whether it lies inside, the marks and bar rows of the before frame
    (the fresh one for an observed bracket), the bars at the clear and the
    bars gained, and the field states seen after the tap."""
    tap = o["tap"]
    before = o["fresh"] if outcome == "clear" else o["pre"]
    hi_ts, bars_hi = hi if hi else (None, None)
    row = {"outcome": outcome, "inferred": outcome == "clear-inferred", "press": o["press"],
           "tap_start": tap, "lo": lo, "hi": hi_ts,
           "lo_rel": None if lo is None else lo - tap, "hi_rel": None if hi_ts is None else hi_ts - tap,
           "latency": clk.latency, "marks": before[1] if before else None, "fields": o["fields"],
           "bars_lo": before[2] if before else None, "bars_hi": bars_hi}
    if lo is not None and hi_ts is not None:
        row["inside"] = lo - tap <= clk.latency <= hi_ts - tap
        row["bars_gained"] = _bars_gained(row["bars_lo"], bars_hi)
    if outcome == "clear-inferred":
        # the before frame was imaged between its capture start and arrival:
        # the bracket's low end is its capture start (review PR #21: the
        # arrival could sit after the true landing); both are recorded
        row["lo_source"] = "frame" if o["pre"] and lo == _pre_start(o["pre"]) else "model"
        if o["pre"]:
            row["pre_arrival"], row["pre_start"] = o["pre"][0], _pre_start(o["pre"])
    if out is not None:
        out.append(row)
    else:
        _trace(host, "landing", **row)


def _stream_frame(host, io):
    """The next frame-loop frame for the phase sync, newer than the last one
    used and at most GATE_VALID_S old: (img, before, arrived) on the wall
    clock, or None (the worker captures itself). While the loop delivers,
    the wait ends when its next frame is due (the last one's arrival +
    features.watch_loop.PERIOD_S + STREAM_SLACK_S); once it missed, the
    worker captures itself and only probes the loop, without waiting, on
    every step until a fresh frame is there again (review PR #12: a fixed
    0.6 s wait lapsed the gates on every retry). io "stream" (tests) or
    core.frames.wait_after."""
    from core import frames
    from features import watch_loop
    wait = io.get("stream")
    if wait is None:
        if io.get("screen") is not None and io.get("default") is not True:
            return None                    # a test io without a stream: its own screen
        wait = frames.wait_after
    now = time.time()
    if host.stream_live:
        timeout = max(0.0, host.stream_ts + watch_loop.PERIOD_S + STREAM_SLACK_S - now)
    else:
        timeout = 0.0
    got = wait(host.stream_ts, timeout, GATE_VALID_S)
    if got is None:
        host.stream_live = False
        return None
    img, before, ts = got.img, got.before, got.ts
    host.stream_ts = ts
    host.stream_live = True
    return img, before, ts


_phase_lock = threading.Lock()   # the PhaseClock and the arming, shared by the sync and the scheduler
_phase_host = None               # the host the scheduler presses for (set by the first sync)


def _mono(io):
    """The monotonic clock of an io (tests: their simulated clock)."""
    return io.get("mono") or io.get("clock") or time.monotonic


def _disarm(host):
    host.phase_gate_until = 0.0


def _phase_sync(host, io, img, ts, floor, view, row=_UNSET):
    """TRANSMUTE_HOLD_HAND_TIMING phase, the sync half (owner 2026-12-12:
    "It should be using a screenshot to be aware of where in the cycle it is
    and sending the press accordingly"). Called only after every gate of
    `_step` passed on this frame (on the mine, hand bomb stocked, Transmuter
    stocked, floor Auto off, the decision's slot on auto-fire with Stop, the
    hand bomb selected, the slow icon only, Chain confirmed paused, the drone
    gate): updates the PhaseClock from the timer bar (and the clear resync),
    and arms the press scheduler for GATE_VALID_S from this frame's arrival,
    with this frame's pre-capture time as the passive tap's `since`. It
    presses nothing; the captures run back to back. A step that does not get
    here disarms at once (`step`)."""
    from features import hold_phase
    global _phase_host
    arrived = host.frame_arrival
    fill = hold_phase.read_fill(img)
    extras, landings = None, []
    if _trace_on():
        # trace only, read before the phase lock (the scheduler takes it)
        from features import transmute_marks
        extras = {"marks": transmute_marks.mark_state(img, floor), "bars": _bar_rows(img)}
    with _phase_lock:
        clk = _phase_clock(host)
        started = arrived - host.frame_capture_s if host.frame_capture_s is not None else None
        _phase_resync(host, clk, img, arrived, floor, started, extras, landings)
        if extras is not None:
            look = hold_phase.field_state(img)
            _shadow_frame(host, clk, arrived, started, look, extras, landings, floor)
            host.phase_last = (arrived, look, extras, started)
        if clk.observe(arrived, fill):
            host.phase_bar_at = arrived
        host.phase_gate_until = arrived + GATE_VALID_S
        host.phase_gate_since = ts
        host.phase_field = hold_phase.field_state(img)
        host.phase_fresh = host.phase_field == "fresh"
        host.phase_floor = floor
        host.phase_synced = True
        _phase_host = host
        fit = clk.fit_period
        anchor = (clk.anchor, clk.anchor_n, clk.anchor_spread, clk.anchor_full, fit, clk.fit_rms)
    for landed in landings:
        _trace(host, "landing", **landed)
    if extras is not None:
        _trace(host, "sync", source=getattr(host, "frame_source", None), arrival=arrived,
               capture=host.frame_capture_s, fill=fill,
               rainbow=host.phase_rainbow, period=clk.period, latency=clk.latency,
               anchor=anchor[0], anchor_n=anchor[1], anchor_sd=anchor[2], anchor_full=anchor[3],
               period_fit=fit, fit_rms=anchor[5],
               period_off=(fit is not None and abs(fit / clk.period - 1.0) > PERIOD_NOTE_FRAC),
               field=host.phase_field, marks=extras["marks"], bars=extras["bars"])
    _set_status(host, "pressing", _inverted_tag(host.pressing, floor), row=row)
    return 0.0


def _sched_block(host, now, row=_UNSET):
    """Why the scheduler may not press now ("" when it may): the cheap
    checks with no frame (owner 2026-12-12). The worker's stop event, the
    TRANSMUTE_HOLD master switch, emulator / game, the owner's pause, the
    action lock and a waiting workflow (busy, rainbows ignored), the
    decision's hand still the pressed bomb on phase timing, the gates armed
    by a frame no older than GATE_VALID_S, no frame off the mine since the
    arming frame (core.frames.off_mine_since, lock-free), and the
    readiness the acquire hook clears. The hard guarantee behind all of
    them is core/tapper.passive_tap's since rule: the press is dropped if any
    bot input went out after the arming frame's capture."""
    if _stop_evt.is_set():
        return "worker stopping"
    if row is _UNSET:
        row = _row()
    if mode(row) == "off":
        return "off"
    if getattr(state, "emulator_restarting", False) or not getattr(state, "game_running", False):
        return "game not available"
    why = busy(ignore_rainbow=True, waiters=False)   # a press takes no action lock
    if why:
        return why
    hand = _hand()
    if not hand or hand.get("style") != "press" or hand.get("bomb") != host.pressing:
        return "hand changed"
    if timing() != "phase":
        return "not phase timing"
    if now > getattr(host, "phase_gate_until", 0.0):
        return "gates not armed (no frame passed them within GATE_VALID_S)"
    try:
        from core import frames
        if frames.off_mine_since(host.phase_gate_since):
            # a frame captured after the arming frame was off the mine (a menu,
            # a popup): no press until a frame passes the gates
            return "a stream frame was off the mine after the arming frame"
    except Exception:
        pass
    if not pressing_recently():
        return "readiness cleared"
    return ""


def _sched_tick(host, io, log=None):
    """One round of the press scheduler. Returns seconds to sleep (the
    thread sleeps interruptibly). Plans the next tap at predicted auto
    landing + TRANSMUTE_HOLD_PHASE_OFFSET_MS - latency, minus the lateness
    correction, on the monotonic clock; the refill gate skips a landing whose
    rock set is not back. Presses when the time has come (up to
    PHASE_TAP_LATE_S late), on the passive tapper with the last armed frame's
    pre-capture `since` (dropped if any input went out since). With no bar
    read for GATE_VALID_S it presses on the TRANSMUTE_HOLD_HAND_EVERY_MS
    fallback."""
    mono = _mono(io)
    now = mono()
    row = _row()
    why = _sched_block(host, now, row=row)
    if why:
        if why != getattr(host, "sched_reason", None):
            host.sched_reason = why
            _trace(host, "sched-blocked", reason=why)
        return SCHED_IDLE_S
    host.sched_reason = ""
    offset = _phase_offset_ms() / 1000.0
    with _phase_lock:
        clk = host.phase_clock
        bar_fresh = clk is not None and now - getattr(host, "phase_bar_at", -1e9) <= GATE_VALID_S
        plan = clk.plan(now - PHASE_TAP_LATE_S + host.phase_late, offset, host.phase_set_ready) \
            if bar_fresh else None
        since = host.phase_gate_since
    tag = _inverted_tag(host.pressing, getattr(host, "phase_floor", None))
    if plan is None:
        if now - host.phase_last_press < _every_s():
            return SCHED_IDLE_S
        kind, target = "phase-fallback", now
    else:
        target = plan[0]
        due = target - host.phase_late          # the lateness correction: call this much earlier
        if due - now > 0.002:
            return min(due - now, SCHED_MAX_SLEEP_S)
        kind = "phase"
        # Automator 2026-12-14 (pr30b trace): behind another sender the press
        # queued for its touch and both pacing waits (INPUT_MIN_GAP_MS) and
        # landed 0.16-0.29 s late. A late press is worse than none: wait out
        # the gap when that still lands within PHASE_TAP_LATE_S, else skip
        # this landing (the next one is a period away).
        # Measured against `due` (the call time after the lateness
        # correction): the re-plan above keeps a landing while now <= due +
        # PHASE_TAP_LATE_S, so a gap waited out within that is still pressed.
        busy = io.get("input_busy")
        free_at = (io.get("free_at") or (lambda: 0.0))()
        if (busy is not None and busy()) or free_at - due > PHASE_TAP_LATE_S:
            host.phase_busy_skips += 1
            _trace(host, "press-skipped-busy", tap_at=target, due=due, free_at=free_at,
                   busy=bool(busy and busy()))
            return max(PHASE_TAP_LATE_S + 0.005, due + PHASE_TAP_LATE_S - now + 0.005)
        if free_at > now:
            return free_at - now                # the gap ends in time: press then (re-planned)
    pressed = host.presses
    _press(host, io, since, now, mono, tag, "pressing", kind, row=row)
    if host.presses == pressed:
        _trace(host, "press-skipped", kind=kind, tap_at=target, tap_start=host.tap_start,
               tap_return=host.tap_return, tap_dur=host.tap_return - host.tap_start)
        return SCHED_IDLE_S
    host.phase_last_press = host.tap_start
    _note_late(host, host.tap_start - target if kind == "phase" else 0.0)
    rainbow = host.phase_rainbow
    try:
        from features import catcher
        rainbow = rainbow or catcher.rainbow_lasting() > 0
    except Exception:
        pass
    landings = []
    with _phase_lock:
        _after_phase_press(host, host.phase_clock, host.phase_fresh, landings)
    for landed in landings:                # written after the lock (no file I/O on the press path's lock)
        _trace(host, "landing", **landed)
    _trace(host, "press", kind=kind, tap_at=target, late=host.tap_start - target, late_ctl=host.phase_late,
           rainbow=rainbow, landing=plan[1] if plan else None, tap_start=host.tap_start,
           tap_return=host.tap_return, tap_dur=host.tap_return - host.tap_start,
           field=getattr(host, "phase_field", None))
    return 0.0


SCHED_ERROR_LOG_S = 60.0   # a repeating scheduler error is logged at most this often
_sched_err = {"msg": None, "ts": 0.0, "repeats": 0}


def _log_sched_error(exc):
    """Log a scheduler error when it changes, else at most every
    SCHED_ERROR_LOG_S with the repeat count (the loop runs every 0.05 s)."""
    msg = f"{type(exc).__name__}: {exc}"
    now = time.time()
    if msg == _sched_err["msg"] and now - _sched_err["ts"] < SCHED_ERROR_LOG_S:
        _sched_err["repeats"] += 1
        return False
    extra = f" (repeated {_sched_err['repeats']} more time(s))" if _sched_err["repeats"] else ""
    bot_log(f"[TRANSMUTE_HOLD] scheduler error: {msg}{extra}", "FULL")
    _sched_err.update(msg=msg, ts=now, repeats=0)
    return True


def _scheduler():
    """The press scheduler thread: idles until a sync armed it, presses on
    the clock, sleeps interruptibly (the stop event, stop_pressing)."""
    io = _default_io()
    while not _stop_evt.is_set():
        host = _phase_host
        try:
            wait = _sched_tick(host, io) if host is not None else SCHED_IDLE_S
        except Exception as exc:
            _log_sched_error(exc)
            wait = SCHED_IDLE_S
        _wait_wake.clear()
        if wait > 0:
            _phase_wait(wait)


def _note_late(host, late):
    """Integral control of the press timing: `late` is how late this
    press's tap call came against its planned tap (s; negative = early),
    with the scheduler already calling `host.phase_late` early. Accumulating
    it drives the mean lateness to zero whatever constant delay sits between
    the wake-up and the tap call; bounded to +-PHASE_LATE_MAX_S. (Live trial
    2: an EWMA settled at a third of the delay.)"""
    host.phase_late += PHASE_LATE_GAIN * late
    host.phase_late = min(max(host.phase_late, -PHASE_LATE_MAX_S), PHASE_LATE_MAX_S)


def _phase_wait(seconds):
    """The scheduler's sleep: interruptible by the worker's stop event and by
    stop_pressing() (the action-lock acquire hook), polled every 10 ms. True
    when it ran the whole time."""
    end = time.time() + max(0.0, seconds)
    while True:
        left = end - time.time()
        if left <= 0:
            return True
        if _stop_evt.wait(min(0.01, left)) or _wait_wake.is_set():
            return False


def _trace(host, event, **fields):
    """Per-step debug trace (coordinator 2026-12-12): one JSON line per
    event to the file named by the environment variable
    OBELISK_PHASE_TRACE, else nothing (one dict lookup). Events: sync
    (frame source, arrival, capture time, bar fill, rainbow, period and
    latency settings, the anchor with its frame count and spread, the period
    the frames imply and whether it is off the setting, field state, marks,
    bar rows), press (kind, planned tap, lateness, lateness control,
    rainbow, landing, tap call start / return / duration, field state),
    press-skipped, press-skipped-busy (planned tap, due, free_at, busy: a
    landing skipped for busy input), landing (the clear observation of a press: bracket,
    marks, fields, bars), sched-blocked (reason, on change), refused (the
    frame gates' reasons, including the silent yields)."""
    pulse_record.note(event, **fields)
    path = os.environ.get("OBELISK_PHASE_TRACE")
    if not path:
        return
    row = {"t": time.time(), "event": event, "presses": host.presses, **fields}
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, default=str) + "\n")
    except OSError:
        pass


def _after_phase_press(host, clk, fresh, landings=None):
    """After a press under phase timing (a timed one or the unreadable-bar
    fallback): start the clear observation and set the refill gate.
    `fresh`: the last synced frame showed the set fresh."""
    tap = host.tap_start
    # the bracket waits for a fresh frame captured after the tap (frames
    # imaged before it say nothing about this press)
    host.phase_pending = (tap, tap, False)
    host.phase_obs = {"press": host.presses}     # trace: ties the landing event to this press
    if _trace_on():
        out = landings if landings is not None else []
        _shadow_press(host, clk, tap, out)
        if landings is None:               # a caller without a list: written here
            for row in out:
                _trace(host, "landing", **row)
    # until the clear is seen: the set is back one refill after the predicted landing
    host.phase_set_ready = clk.refill_at(tap + clk.latency) + PHASE_REFILL_MARGIN_S


def _note_fire(host, at):
    """Fire-to-Fire interval for the summary (consecutive cycles only)."""
    if host.last_fire_ts and at - host.last_fire_ts < 3.0:
        host.cycle_sum += at - host.last_fire_ts
        host.cycle_n += 1
    host.last_fire_ts = at


def pulse_timing():
    """TRANSMUTE_HOLD_PULSE_TIMING: "interval" (a Transmuter tap every
    TRANSMUTE_HOLD_TAP_EVERY_MS), "phase" (timed from the auto-fire timer
    bar against the auto-fire Plenty) or "react" (from what the emulator's frames
    show, phase where it cannot run); unknown reads as interval."""
    value = str(getattr(s, "TRANSMUTE_HOLD_PULSE_TIMING", "interval")).strip().lower()
    return value if value in ("interval", *CLOCKED) else "interval"


CLOCKED = ("phase", "react")    # timings under which _pulse_phase may tap


def _pulse_offset_ms():
    return int(getattr(s, "TRANSMUTE_HOLD_PULSE_OFFSET_MS", -60))


def _pulse_clock(host):
    """The pulse's own PhaseClock (the transmute+pulse scheduler keeps
    `phase_clock`), with the period and latency read from their live
    settings on every call, as `_phase_clock`."""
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
    """TRANSMUTE_HOLD_CLICKS: presses per auto tick (0 = off), or with an
    actuated row the resolved extra's clicks on this floor."""
    if row is _UNSET:
        row = _row(now)
    if row is not None:
        if floor is _UNSET:
            floor = _known_floor()
        return _row_clicks(row, floor)
    try:
        return max(0, int(getattr(s, "TRANSMUTE_HOLD_CLICKS", 0) or 0))
    except (TypeError, ValueError):
        return 0


def _clicks_min_floor(row=_UNSET, now=None):
    if row is _UNSET:
        row = _row(now)
    if row is not None:
        return 0                    # rows decide per floor; the setting is not read
    return int(getattr(s, "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR", 73))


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
    """Clicks configured (TRANSMUTE_HOLD_CLICKS > 0) and the read floor at
    least TRANSMUTE_HOLD_CLICKS_MIN_FLOOR, or with an actuated row the
    resolved extra's clicks > 0 while the pulse is on here. The input backend
    is checked by _click_burst (and the status tag)."""
    if row is _UNSET:
        row = _row(now)
    if row is not None:
        if floor is None:
            floor = _known_floor()
        return _row_clicks(row, floor) > 0
    if _clicks_n(row=None) <= 0:
        return False
    if floor is None:
        floor = _known_floor()
    return floor is not None and int(floor) >= _clicks_min_floor(row=None)


def _clicks_tag(floor=None, row=_UNSET, now=None):
    """The status tag's click suffix "+c{n}d{delay}w{window}{g|x}" (g marks
    gate, x off) when clicks are configured here over gRPC, else ""."""
    from core import tapper
    if row is _UNSET:
        row = _row(now)
    if row is not None and floor is None:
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
           or ("not a pulse floor" if _mode_at(floor, row) != "pulse" else "")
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
    that long, as for the transmute+pulse presses), else the step returns
    early enough for the next capture to land just before it. Taps keep
    TRANSMUTE_HOLD_TAP_EVERY_MS rounded to whole ticks. An unreadable bar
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
        return _fire(host, io, "pulse", ts, start, clock, row=row)
    every = int(getattr(s, "TRANSMUTE_HOLD_TAP_EVERY_MS", 1250)) / 1000.0
    ticks = max(1, round(every / clk.period))
    not_before = host.pulse_last_landing + ticks * clk.period - clk.period / 2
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
           or ("not a pulse floor" if _mode_at(floor, row) != "pulse" else "")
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
    nxt = landing + ticks * clk.period + offset - clk.latency - host.pulse_late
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
    or another feature to end stops once it did, not at the next IDLE_S."""
    if wait < IDLE_S or pulse_timing() != "react" or not (busy() or host.step_why == "not on the mine"):
        return wait
    from core import frames
    began, end = time.time(), time.monotonic() + wait
    while time.monotonic() < end and not _stop_evt.wait(0.02):
        if busy():
            continue
        if host.react is not None:
            here = host.react.on_mine()
        else:
            frame = frames.latest(max_age=1.0)
            here = frame is not None and frame.ts > began and frame.on_mine
        if here:
            break
    return 0.0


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


def _fire(host, io, m, ts, start, clock, row=_UNSET):
    """One pulse / alternate cycle on a verified frame (captured at `ts`).
    The cycle (TRANSMUTE_HOLD_TAP_EVERY_MS / _CYCLE_MS) runs from `start`,
    the beginning of the step, so the capture and checks are inside it."""
    if m == "pulse":
        _set_status(host, "tapping", row=row)
        if io["ptap"](FIRE[0], FIRE[1], ts, TAP_MS) == "tapped":
            host.taps += 1
            _note_fire(host, clock())
        else:
            host.skipped += 1
            return 0.3
        every = int(getattr(s, "TRANSMUTE_HOLD_TAP_EVERY_MS", 1250)) / 1000.0
        return max(0.02, every - (clock() - start))
    # alternate: Fire tap, then a mine-field hold, once per cycle
    _set_status(host, "alternating", row=row)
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
    try:
        while not _stop_evt.is_set():
            try:
                wait = _react_wait(host, step(host))
            except Exception as exc:
                bot_log(f"[TRANSMUTE_HOLD] error: {type(exc).__name__}: {exc}", "FULL")
                wait = IDLE_S
            _resume_wake.wait(wait)   # a lock release on an inverted floor ends it early
            _resume_wake.clear()
    finally:
        _react_close(host)


def start():
    """Start the worker (idempotent); it idles while TRANSMUTE_HOLD is off."""
    global _thread
    if _thread is not None:
        return
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="transmute-hold-worker")
    _thread.start()
    threading.Thread(target=_scheduler, daemon=True, name="transmute-hold-scheduler").start()
