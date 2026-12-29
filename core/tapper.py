# core/tapper.py - Humanlike tap primitive and the shared input gate
"""
Central tap helper. Adds ±jitter to coordinates so taps don't land on the
exact same pixel every time. Use `tap(x, y)` everywhere instead of calling
`adb input tap` / `input swipe` directly.

Why `input swipe x y x y <ms>` instead of `input tap`:
    Idle Obelisk Miner (like many games) ignores the ultra-brief DOWN/UP
    that `input tap` emits. A zero-distance swipe with a real duration
    produces a proper press-and-release the game registers.

    Every press is such a swipe of at least the backend's minimum press
    (min_press_ms(): MIN_EFFECTIVE_PRESS_MS, 100 ms, over adb, the known
    effective press; GRPC_MIN_PRESS_MS, 20 ms, over gRPC, where the game
    reads touch state once per frame): hold_ms None, 0 or anything shorter
    sends the minimum; longer holds go out as given. Never a plain
    `input tap`. See docs/DEVELOPMENT_NOTES.md "How to click" and "Touch
    timing is per frame".

    Default holds use bounded triangular variation when TAP_HUMANIZE_ENABLED
    is enabled (never below the minimum). Explicit hold_ms values are never
    varied.

Input gate:
    Every `adb shell input` command goes through `send_input`, which holds a
    small process-wide lock for the duration of that one command, so two
    touches never overlap (a tap sent during a 500 ms hold would break the
    hold). This is not the action lock: it only serialises single commands.

    `passive_tap` is for taps that never change the UI (a moving star on the
    mine is never behind a button), sent by a worker that does not hold the
    action lock. It taps only when no other ("active") input was sent since
    `since_ts - settle_s`, i.e. the frames it aimed from still show the
    screen as it is, and otherwise drops the tap.

    `hold_until` (features/transmute_hold.py) keeps one finger down for as
    long as nothing else wants to send input: every sender registers as a
    waiter before it queues on the gate (`input_wanted`), and the hold lifts
    within one poll when one appears.

Backend (INPUT_METHOD, docs/GRPC_MODE.md):
    "adb" (default) sends `adb shell input ...`. "grpc" sends presses,
    swipes, `path` and holds as touch down / move / up events over the
    Android Studio emulator's gRPC API (core/emu_grpc.py); `keyevent` and
    every other `input` command stay on adb. The backend sits below the gate,
    the waiter count, the flight recorder notes and the replay sink, which
    stay as they are. A gRPC call that fails may still have landed, so it
    reports failure and is never re-sent over adb (a second press could buy
    twice); the process then switches to adb for later input, after lifting
    the finger both ways.
"""
import contextlib
import random
import re
import threading
import time

from core import emu_grpc, flight_recorder, stuck_guard
from core.adb_helper import adb
import config.settings as s

_input_lock = threading.Lock()
_waiters = 0                  # senders queued on _input_lock (hold_until gives way to them)
_waiters_lock = threading.Lock()
_last_active_input_ts = 0.0   # end of the last input that may have changed the UI
_active_inputs = 0            # active inputs sent so far (send_input, path), any thread
_own = threading.local()      # .down: monotonic start of this thread's last gRPC touch (last_down_at)
_last_lift = 0.0              # monotonic end of the last touch of any kind (INPUT_MIN_GAP_MS)
# Replay seam (core/replay.py): while set, inputs go to sink(kind, args) and
# never reach ADB.
_input_sink = None


def set_input_sink(sink):
    global _input_sink
    _input_sink = sink


# ---------------------------------------------------------------- gRPC backend

GRPC_SWIPE_STEP_S = 0.008       # move events about every 8 ms during a swipe
_GRPC_NEUTRAL_LIFT = (450, 800)  # lift position when no gRPC touch was sent yet
_grpc_input_disabled = False     # set after a gRPC failure: adb until gRPC is confirmed back
_grpc_input_gen = 0              # emu_grpc.generation() when input left gRPC
_grpc_seen_gen = 0               # the generation whose client got the start-up lift
_grpc_lifted_devices = set()     # devices that got the start-up lift
_grpc_last_xy = None             # last gRPC touch position (where a start-up lift goes)
_grpc_down = None                # (client, x, y, device) while a gRPC finger may be down
GRPC_LIFT_ATTEMPTS = 3           # gRPC lifts tried when switching to adb with a finger down


def _log(message):
    try:
        from core.file_logger import bot_log
        bot_log(f"[INPUT] {message}", "TXT")
    except Exception:
        pass


def input_method() -> str:
    """"grpc" while INPUT_METHOD is grpc and gRPC has not failed, else "adb"."""
    if (str(getattr(s, "INPUT_METHOD", "adb")) == "grpc" and not _grpc_input_disabled
            and not emu_grpc.awaiting_confirm()):
        # (A recovered client waits for its adb audit, also when this
        # process's input never saw the fallback: CodeRabbit, PR #135.)
        return "grpc"
    return "adb"


def _grpc_touch(client, x, y, down):
    """One touch event. A down (or move) counts as a finger down before the
    call (a failed call may have landed); only a lift that returned, on the
    same emulator, clears it (a start-up lift on another device must not)."""
    global _grpc_last_xy, _grpc_down
    _grpc_last_xy = (int(x), int(y))
    if down:
        if _grpc_down is None or _grpc_down[0] is not client:      # not a move
            _own.down = time.monotonic()
        device = getattr(getattr(client, "endpoint", None), "device", None)
        _grpc_down = (client, int(x), int(y), device)
    client.touch(int(x), int(y), down)
    if not down and _grpc_down is not None and _grpc_down[0] is client:
        _grpc_down = None


def _gesture_at(client):
    """(x, y, device) of the gesture `client` was sending when it failed:
    its last attempted touch position, on its emulator."""
    x, y = _grpc_last_xy or _GRPC_NEUTRAL_LIFT
    return x, y, getattr(getattr(client, "endpoint", None), "device", None)


def _grpc_switch_to_adb(reason, at=None):
    """Use adb for every later input of this process. Lift the finger both
    ways first: the emulator's touch slot needs the gRPC lift, the gesture
    on screen ends with an adb UP. `at` = (x, y, device) of a gesture that
    failed: it gets the adb UP there even when the gesture's own gRPC lift
    succeeded. A setup failure (no gesture, `at` None) with no finger
    recorded down sends nothing."""
    global _grpc_input_disabled, _grpc_down, _grpc_input_gen
    if _grpc_input_disabled:
        return
    _grpc_input_disabled = True
    _grpc_input_gen = emu_grpc.generation()
    # Owner 2026-12-22: capture and input come back together, after a fresh
    # client passed its health check and an adb audit (core/screen_cache).
    emu_grpc.disable(f"gRPC input failed: {reason}")
    _log(f"gRPC input failed -> using adb until gRPC is confirmed back: {reason}")
    if _grpc_down is not None:
        client, x, y, device = _grpc_down
        # Only a gRPC lift frees the emulator's touch slot (an adb UP ends the
        # gesture on screen, but the slot stays held): try it a few times.
        for attempt in range(GRPC_LIFT_ATTEMPTS):
            try:
                client.touch(x, y, False)   # the same emulator the finger went down on
                _grpc_down = None
                break
            except Exception:
                time.sleep(0.2)
        else:
            _log(f"gRPC lift at ({x}, {y}) failed {GRPC_LIFT_ATTEMPTS}x: the emulator may hold "
                 "that finger down until its next gRPC touch or a restart")
    elif at is not None:
        x, y, device = at
    else:
        return   # no gesture and no finger down: nothing to lift
    try:
        # Pinned to the emulator the finger went down on: after a device
        # switch the UP must not land on the new one (adb raises instead).
        pin = {"device": device} if device else {}
        adb("shell", "input", "motionevent", "UP", str(x), str(y), **pin)
    except Exception:
        pass


def _maybe_resume_grpc():
    """Back to gRPC input once a recovery was confirmed after input left it
    (emu_grpc.generation), at the start of a new gesture and only with no
    gRPC finger recorded down; the device gets its start-up lift again."""
    global _grpc_input_disabled, _grpc_seen_gen
    if str(getattr(s, "INPUT_METHOD", "adb")) != "grpc" or _grpc_down is not None:
        return
    if (emu_grpc.disabled_reason() is not None
            and str(getattr(s, "SCREENSHOT_CAPTURE_METHOD", "")) != "grpc"):
        # Capture is not on gRPC, so no capture audit will confirm a recovery
        # (CodeRabbit, PR #135): the health check of a fresh client is the test.
        try:
            from core.adb_helper import get_active_device
            if emu_grpc.try_recover(get_active_device()):
                emu_grpc.confirm()
        except Exception:
            pass
    gen = emu_grpc.generation()
    if gen != _grpc_seen_gen and emu_grpc.disabled_reason() is None:
        _grpc_seen_gen = gen
        _grpc_lifted_devices.clear()    # a new client: the start-up lift again
    if (not _grpc_input_disabled or emu_grpc.disabled_reason() is not None
            or gen <= _grpc_input_gen):
        return
    _grpc_input_disabled = False
    _grpc_lifted_devices.clear()
    _log("gRPC input back (gRPC capture was confirmed by an adb audit)")


def _grpc_client():
    """The gRPC client while input goes over gRPC, else None. gRPC that
    cannot be set up switches to adb before anything was sent. The first use
    per device in a process lifts identifier 0: a finger an earlier process left down
    stays down until its lift (or the next touch after 120 s)."""
    _maybe_resume_grpc()
    if input_method() != "grpc":
        return None
    try:
        from core.adb_helper import get_active_device
        device = get_active_device()
        client = emu_grpc.get_client(device)
        if device not in _grpc_lifted_devices:
            _grpc_touch(client, *(_grpc_last_xy or _GRPC_NEUTRAL_LIFT), False)
            _grpc_lifted_devices.add(device)
            _log(f"input over gRPC ({client.endpoint!r})")
        return client
    except Exception as exc:
        _grpc_switch_to_adb(f"{type(exc).__name__}: {exc}")
        return None


def _grpc_swipe(client, x1, y1, x2, y2, ms):
    """Down at (x1, y1), moves along the line for `ms`, up at (x2, y2), like
    `input swipe`. A zero-distance swipe is a plain press: down, wait, up.
    The lift is in a finally, so no finger stays down after an error."""
    ms = int(ms)
    duration = (300 if ms < 0 else ms) / 1000.0     # `input swipe`: a negative duration means 300 ms
    _grpc_touch(client, x1, y1, True)
    try:
        if (x1, y1) == (x2, y2):
            time.sleep(duration)
        else:
            start = time.monotonic()
            while True:
                elapsed = time.monotonic() - start
                if elapsed >= duration:
                    break
                alpha = elapsed / duration
                _grpc_touch(client, round(x1 + (x2 - x1) * alpha), round(y1 + (y2 - y1) * alpha), True)
                time.sleep(GRPC_SWIPE_STEP_S)
            if duration > 0:
                _grpc_touch(client, x2, y2, True)   # a zero-duration swipe jumps with its UP
    finally:
        _grpc_touch(client, x2, y2, False)


def _grpc_path(client, pts):
    _grpc_touch(client, pts[0][0], pts[0][1], True)
    try:
        for i, (x, y, ms) in enumerate(pts):
            if i:
                _grpc_touch(client, x, y, True)
            time.sleep(ms / 1000.0)
    finally:
        _grpc_touch(client, pts[-1][0], pts[-1][1], False)


def _int_args(values):
    """The values as ints if each is an integer (int, integral float or an
    integer string as Java parses it) within Java's int range, else None:
    such a swipe goes to adb unchanged."""
    out = []
    for value in values:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            out.append(value)
        elif isinstance(value, float) and value.is_integer():
            out.append(int(value))
        elif isinstance(value, str):
            # Only what Java's Integer.parseInt accepts (no spaces or "_"),
            # so both backends agree on which swipes are valid.
            if not re.fullmatch(r"[+-]?[0-9]+", value):
                return None
            try:
                out.append(int(value))
            except ValueError:          # beyond Python's digit limit
                return None
        else:
            return None
    if any(not -2**31 <= v < 2**31 for v in out):
        return None                     # outside Java's int: `input` decides
    return out


def _send_input_command(args):
    """One `input` command over the configured backend (caller holds the
    gate). Raises on failure; a failed gRPC press is never re-sent. Returns
    the args as sent (an adb press may be raised to the adb minimum)."""
    numbers = _int_args(args[1:]) if args[:1] == ("swipe",) and len(args) == 6 else None
    if numbers is not None and isinstance(args[5], float):
        numbers = None      # `input swipe` parses the duration as an int ("100.0" fails): adb decides
    if numbers is not None:
        client = _grpc_client()
        if client is not None:
            try:
                _grpc_swipe(client, *numbers)
            except Exception as exc:
                _grpc_switch_to_adb(f"{type(exc).__name__}: {exc}", _gesture_at(client))
                raise
            return args
    args = _adb_press_floor(args, numbers)
    adb("shell", "input", *[str(a) for a in args])
    return args


def _adb_press_floor(args, numbers):
    """A press (zero-distance swipe) that ends up on adb goes out at least
    MIN_EFFECTIVE_PRESS_MS long. Its hold was chosen for the backend in use
    when the tap was built (gRPC: 20 ms floor); gRPC that fails to set up
    switches to adb inside the send, so the adb floor is applied here too.
    Swipes that move keep their duration."""
    if numbers is None or numbers[0] != numbers[2] or numbers[1] != numbers[3]:
        return args
    if not 0 <= numbers[4] < MIN_EFFECTIVE_PRESS_MS:   # negative: adb's own default, unchanged
        return args
    return tuple(args[:5]) + (MIN_EFFECTIVE_PRESS_MS,)


def _hold_target(x, y):
    """(gRPC client or None, device serial or None) of a new hold, resolved
    once before its DOWN: the DOWN, the UP and every UP retry go to that
    backend and device, even if the active device changes or gRPC fails in
    between (a failed DOWN may have landed and is lifted the same way).
    A point outside Java's int goes to adb (protobuf int32 would wrap)."""
    client = _grpc_client() if _int_args([x, y]) is not None else None
    if client is not None:
        return client, getattr(getattr(client, "endpoint", None), "device", None)
    try:
        from core.adb_helper import get_active_device
        return None, get_active_device()
    except Exception:
        return None, None


def _touch(x, y, down, target):
    """One touch down or up of a hold (hold_until) on its `target`. Raises
    on failure. After a gRPC failure the rest of the hold goes over adb,
    pinned to the same device."""
    client, device = target
    pin = {"device": device} if device else {}
    # While this hold's own gRPC finger is recorded down, an UP retry tries
    # the gRPC lift again (only it frees the emulator's touch slot), even
    # after gRPC was turned off for new gestures; a DOWN is never replayed.
    owns_finger = (not down and client is not None and _grpc_down is not None
                   and _grpc_down[0] is client)
    if client is not None and (input_method() == "grpc" or owns_finger):
        try:
            _grpc_touch(client, x, y, down)
        except Exception as exc:
            if input_method() == "grpc":
                _grpc_switch_to_adb(f"{type(exc).__name__}: {exc}", _gesture_at(client))
            else:
                try:
                    adb("shell", "input", "motionevent", "UP", str(x), str(y), **pin)
                except Exception:
                    pass
            raise
        return
    adb("shell", "input", "motionevent", "DOWN" if down else "UP", str(x), str(y), **pin)


def last_active_input_ts() -> float:
    return _last_active_input_ts


def input_wanted() -> bool:
    """Another sender is queued on the input gate (a hold should lift)."""
    return _waiters > 0


def _pace(gap_ms=None):
    """Wait out INPUT_MIN_GAP_MS since the last finger lift (caller holds
    the gate). The game drops a touch that follows another at once: over
    gRPC the drone toggle and the next tap went out back to back and the
    second was lost (craft_and_buy misses 2026-12-13). gRPC input only: an
    adb command's own start-up (~200 ms before its DOWN) already parts two
    touches, and the lift is stamped after the command returns, so pacing
    adb would add the whole gap to every tap (review P2, PR #43).
    Trade-off: a time-critical touch (transmute pulse, star catch) queued
    right behind another input goes out up to the gap later."""
    if _input_sink is not None or input_method() != "grpc":
        return
    gap = _gap_s(gap_ms)
    if gap <= 0:
        return
    wait = _last_lift + gap - time.monotonic()
    if wait > 0:
        time.sleep(min(wait, gap))


def _gap_s(gap_ms=None) -> float:
    """The pacing gap in seconds: `gap_ms` when given and > 0 (the pulse
    clicks' own TRANSMUTE_HOLD_CLICKS_GAP_MS), else INPUT_MIN_GAP_MS."""
    if gap_ms is not None and float(gap_ms) > 0:
        return float(gap_ms) / 1000.0
    return float(getattr(s, "INPUT_MIN_GAP_MS", 40)) / 1000.0


def next_free_at(gap_ms=None) -> float:
    """When (time.monotonic) the next touch may go out without a pacing wait:
    the last lift + INPUT_MIN_GAP_MS over gRPC, else 0. For timed senders
    (the transmute phase press) that plan around the gap instead of queueing."""
    if _input_sink is not None or input_method() != "grpc":
        return 0.0                      # as _pace(): no pacing under the sink or over adb
    gap = _gap_s(gap_ms)
    return _last_lift + gap if gap > 0 else 0.0


def last_down_at() -> float:
    """When (time.monotonic) the calling thread's last gRPC touch DOWN was sent, 0.0
    before any. A tap call can wait for the gate and the gap first, so its start is
    not it; and another sender may touch as soon as the call lets the gate go."""
    return getattr(_own, "down", 0.0)


def input_busy() -> bool:
    """Another sender holds the input gate or waits for it: a press sent now
    would queue behind it (its touch, then its pacing)."""
    return _input_lock.locked() or _waiters > 0


def _lifted():
    global _last_lift
    _last_lift = time.monotonic()


@contextlib.contextmanager
def _gate():
    """The input gate, with the caller counted as a waiter until it has it."""
    global _waiters
    with _waiters_lock:
        _waiters += 1
    try:
        _input_lock.acquire()
    finally:
        with _waiters_lock:
            _waiters -= 1
    try:
        yield
    finally:
        _input_lock.release()


def send_input(*args, gap_ms=None) -> None:
    """Send one `adb shell input <args>` command (raises on ADB failure).

    The command counts as active input: it may change what is on screen.
    `gap_ms` replaces INPUT_MIN_GAP_MS before it, as in passive_tap."""
    global _last_active_input_ts, _active_inputs
    _lock_for_input()
    _before_input()
    with _gate():
        result = "failed"
        _pace(gap_ms)
        try:
            if _input_sink is not None:
                _input_sink("input", args)
            else:
                args = _send_input_command(args)   # as sent: the recorder notes that
            result = "sent"
        finally:
            _lifted()
            _last_active_input_ts = time.time()
            _active_inputs += 1
            flight_recorder.note_input("input", args, result)


MIN_EFFECTIVE_PRESS_MS = 100   # adb: a zero-distance swipe this long fires; `input tap` does not
# gRPC: the game samples touch state once per frame (~17 ms at 58 fps); a
# 20.5 ms press registered 98% unloaded (tools/frame_stream_probe.py,
# docs/DEVELOPMENT_NOTES.md "Touch timing is per frame"). Floor only: the
# default press is TAP_HOLD_MS (40 ms).
GRPC_MIN_PRESS_MS = 20


def min_press_ms() -> int:
    """Shortest press the current input backend sends."""
    return GRPC_MIN_PRESS_MS if input_method() == "grpc" else MIN_EFFECTIVE_PRESS_MS


def _tap_args(x: int, y: int, jitter: int = None, hold_ms: int = None) -> tuple:
    j = int(jitter) if jitter is not None else int(getattr(s, "TAP_JITTER_PX", 4))
    hold = int(hold_ms) if hold_ms is not None else int(getattr(s, "TAP_HOLD_MS", 40))
    if hold_ms is None and hold > 0 and getattr(s, "TAP_HUMANIZE_ENABLED", True):
        variance = float(getattr(s, "TAP_HOLD_VARIANCE_PCT", 30.0)) / 100.0
        if variance > 0:
            # Bounded variation, with most durations near the configured base.
            hold = max(1, round(random.triangular(
                hold * (1.0 - variance), hold * (1.0 + variance), hold)))

    hold = max(min_press_ms(), hold)   # None / 0 / short -> the backend's minimum press

    tx = int(x) + random.randint(-j, j)
    ty = int(y) + random.randint(-j, j)
    # Zero-distance swipe = press-and-release with duration (never `input tap`).
    return ("swipe", tx, ty, tx, ty, hold)


# Owner 2026-12-12 ("We must turn on drones when any workflow needs to move
# away from the mine screen. Otherwise it does nothing but waste transmute
# while away"): taps that leave the mine screen. One hook here instead of one
# per workflow: every feature taps through tap(). Boxes (x1, y1, x2, y2):
# the bottom bar (pins, main menu, Store; the X there only shows on menus),
# the item bag button and the Event button on the mine HUD.
LEAVE_MINE_BOXES = ((0, 1470, 900, 1600), (770, 1355, 870, 1450), (790, 975, 895, 1090))
_leave_hook = None
_in_leave_hook = threading.local()


def set_leave_mine_hook(fn):
    """fn(x, y) runs before a tap inside LEAVE_MINE_BOXES (features/floors.py
    resumes paused drones there); its own taps do not re-enter it."""
    global _leave_hook
    _leave_hook = fn


_lock_hook = None


def set_lock_hook(fn):
    """fn() runs first before every active input (tap, send_input, path) of
    any thread, before the input hook (features/workflows.py: a workflow that
    runs its checks without the action lock takes it at its first input).
    Unlike the other hooks its exceptions propagate: it may stop the input
    (a BaseException, so `tap()`'s own `except Exception` lets it through)."""
    global _lock_hook
    _lock_hook = fn


def _lock_for_input():
    hook = _lock_hook
    if hook is not None:
        hook()


def active_inputs() -> int:
    """How many active inputs any thread has sent (a workflow compares it
    before and after its lock-free checks)."""
    return _active_inputs


_input_hook = None
_in_input_hook = threading.local()


def set_input_hook(fn):
    """fn() runs before every active input (send_input, path) of any thread,
    outside the input gate (features/floors.py: a restore the action-lock
    acquire hook marked due runs before the holder's first input); its own
    inputs do not re-enter it. Passive taps and holds do not call it."""
    global _input_hook
    _input_hook = fn


def _before_input():
    hook = _input_hook
    # not inside the leave-mine hook either: its routine is the same restore,
    # and a second one would read the toggle before the first tap went out
    # and tap it back (review P2, PR #32)
    if hook is None or getattr(_in_input_hook, "on", False) or getattr(_in_leave_hook, "on", False):
        return
    _in_input_hook.on = True
    try:
        hook()
    except Exception:
        pass
    finally:
        _in_input_hook.on = False


def leaves_mine(x, y) -> bool:
    return any(x1 <= x <= x2 and y1 <= y <= y2 for x1, y1, x2, y2 in LEAVE_MINE_BOXES)


def _before_tap(x, y):
    hook = _leave_hook
    if hook is None or getattr(_in_leave_hook, "on", False) or not leaves_mine(x, y):
        return
    _in_leave_hook.on = True
    try:
        hook(x, y)
    except Exception:
        pass
    finally:
        _in_leave_hook.on = False


def tap(x: int, y: int, jitter: int = None, hold_ms: int = None, name: str = None,
        gap_ms: int = None) -> bool:
    """Tap at (x, y) with +/- jitter px, held for `hold_ms` ms, at least
    `gap_ms` (default INPUT_MIN_GAP_MS) after the last lift.

    `name` (template, button or feature label) identifies the target for the
    stuck guard (core/stuck_guard.py); unnamed taps are keyed by scope and
    position there. A tap that leaves the mine screen runs the leave hook
    first (paused drones go back on). The input hook runs before it, so a
    restore due from the action lock happens once, first (review P2, PR #32).
    A workflow that runs without the lock takes it here first (the lock
    hook); its exception is not caught here."""
    _lock_for_input()
    _before_input()
    _before_tap(x, y)
    try:
        send_input(*_tap_args(x, y, jitter, hold_ms), **({} if gap_ms is None else {"gap_ms": gap_ms}))
    except Exception:
        return False
    stuck_guard.note_tap(x, y, name)
    return True


def path(points, jitter: int = 4) -> bool:
    """One finger pressed at points[0], moved to each following point and
    lifted at the last: points are (x, y, dwell_ms), the finger rests
    dwell_ms on each. MOVE jumps (nothing in between is touched). Sent as one
    `adb shell` script under the input gate (or as gRPC touches). If the
    script fails, an UP is sent so no finger stays down. Returns False on an
    error."""
    global _last_active_input_ts, _active_inputs
    if not points:
        return True
    pts = [(int(x) + random.randint(-jitter, jitter), int(y) + random.randint(-jitter, jitter),
            max(0, int(ms))) for x, y, ms in points]
    cmds = []
    for i, (x, y, ms) in enumerate(pts):
        cmds.append(f"input motionevent {'DOWN' if i == 0 else 'MOVE'} {x} {y}")
        cmds.append(f"sleep {ms / 1000:.3f}")
    cmds.append(f"input motionevent UP {pts[-1][0]} {pts[-1][1]}")
    _lock_for_input()
    _before_input()
    with _gate():
        _active_inputs += 1     # counted before it goes out: a failed path may have landed
        _pace()
        if _input_sink is not None:
            _input_sink("path", pts)
            _last_active_input_ts = time.time()
            return True
        # Every point within Java's int, or the whole path goes to adb (no
        # partial gesture over gRPC; protobuf int32 would wrap).
        on_grpc = _int_args([c for x, y, _ms in pts for c in (x, y)]) is not None
        client = _grpc_client() if on_grpc else None
        if client is not None:
            try:
                _grpc_path(client, pts)
                flight_recorder.note_input("path", pts, "sent")
                return True
            except Exception as exc:
                _grpc_switch_to_adb(f"{type(exc).__name__}: {exc}", _gesture_at(client))
                flight_recorder.note_input("path", pts, "failed")
                return False
            finally:
                _lifted()
                _last_active_input_ts = time.time()
        try:
            adb("shell", "; ".join(cmds))
            flight_recorder.note_input("path", pts, "sent")
            return True
        except Exception:
            flight_recorder.note_input("path", pts, "failed")
            try:
                adb("shell", "input", "motionevent", "UP", str(pts[-1][0]), str(pts[-1][1]))
            except Exception:
                pass
            return False
        finally:
            _lifted()
            _last_active_input_ts = time.time()


def passive_tap(x: int, y: int, since_ts: float, settle_s: float = 0.6, jitter: int = 3,
                hold_ms: int = None, gap_ms: int = None) -> str:
    """Tap only if no active input was sent since `since_ts - settle_s`.

    Returns "tapped", "skipped" (another input may have changed the screen
    since the caller's frames) or "failed" (ADB error). Does not count as
    active input, so several passive taps from one set of frames all go out.
    `hold_ms` (features/mine_holds.py) holds the touch that long; `gap_ms`
    replaces INPUT_MIN_GAP_MS before this touch (the pulse clicks)."""
    args = _tap_args(x, y, jitter, hold_ms)
    with _gate():
        if _last_active_input_ts > float(since_ts) - float(settle_s):
            flight_recorder.note_input("passive_tap", args, "skipped")
            return "skipped"
        if _input_sink is not None:
            _input_sink("passive_tap", args[1:3])
            return "tapped"
        _pace(gap_ms)
        try:
            args = _send_input_command(args)   # as sent: the recorder notes that
        except Exception:
            flight_recorder.note_input("passive_tap", args, "failed")
            return "failed"
        finally:
            _lifted()
    flight_recorder.note_input("passive_tap", args, "tapped")
    return "tapped"


def hold_until(x: int, y: int, since_ts: float, stop, max_s: float, settle_s: float = 0.6,
               jitter: int = 3, poll_s: float = 0.05) -> tuple:
    """Press at (x, y) and keep the finger down until `stop()` is true,
    another sender queues on the input gate (`input_wanted`) or `max_s`
    passes; then lift. Passive like `passive_tap`: it goes out only if no
    active input was sent since `since_ts - settle_s`, and it does not count
    as active input. The gate is held for the whole hold, so nothing else
    can touch the screen in between (a second touch would break the hold).

    Returns (result, held_s, why): result "held" | "skipped" | "failed",
    why "stop" | "input" | "max" (the reason the finger lifted)."""
    tx = int(x) + random.randint(-int(jitter), int(jitter))
    ty = int(y) + random.randint(-int(jitter), int(jitter))
    args = ("hold", tx, ty, round(float(max_s), 2))
    with _gate():
        if _last_active_input_ts > float(since_ts) - float(settle_s):
            flight_recorder.note_input("hold", args, "skipped")
            return "skipped", 0.0, ""
        sink = _input_sink
        _pace()
        target = _hold_target(tx, ty) if sink is None else (None, None)
        start = time.monotonic()       # after the target: its setup is no hold time
        try:
            if sink is not None:
                sink("hold_down", (tx, ty))
            else:
                _touch(tx, ty, True, target)
        except Exception:
            flight_recorder.note_input("hold", args, "failed")
            _lift(tx, ty, sink, target)
            _lifted()          # the failed DOWN may have landed (review P3, PR #43)
            return "failed", 0.0, ""
        why = "max"
        try:
            while time.monotonic() - start < float(max_s):
                if _waiters > 0:
                    why = "input"
                    break
                try:
                    if stop():
                        why = "stop"
                        break
                except Exception:
                    why = "stop"
                    break
                time.sleep(poll_s)
        finally:
            ok = _lift(tx, ty, sink, target)
            _lifted()
        held = time.monotonic() - start
    flight_recorder.note_input("hold", args + (round(held, 2), why), "held" if ok else "failed")
    return ("held" if ok else "failed"), held, why


def _lift(x, y, sink, target) -> bool:
    """Lift the finger of hold_until on its target (one retry: a finger left
    down would block every other touch)."""
    for _ in range(2):
        try:
            if sink is not None:
                sink("hold_up", (x, y))
                return True
            _touch(x, y, False, target)
            # An adb UP after a failed gRPC lift ends the gesture on screen,
            # but the emulator's gRPC slot may still hold this hold's finger:
            # that is no successful release. An adb hold is judged by its own
            # DOWN and UP only (an earlier hold's stale finger is not its own).
            client = target[0]
            return client is None or _grpc_down is None or _grpc_down[0] is not client
        except Exception:
            time.sleep(0.1)
    return False
