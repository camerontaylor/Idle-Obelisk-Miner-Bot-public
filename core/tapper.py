# core/tapper.py - Humanlike tap primitive and the shared input gate
"""
Central tap helper. Adds ±jitter to coordinates so taps don't land on the
exact same pixel every time. Use `tap(x, y)` everywhere instead of calling
`adb input tap` / `input swipe` directly.

Why `input swipe x y x y <ms>` instead of `input tap`:
    Idle Obelisk Miner (like many games) ignores the ultra-brief DOWN/UP
    that `input tap` emits. A zero-distance swipe with a real duration
    produces a proper press-and-release the game registers.

    Every press is such a swipe of at least MIN_EFFECTIVE_PRESS_MS (100 ms,
    the known effective press): hold_ms None, 0 or anything shorter sends
    the minimum; longer holds go out as given. Never a plain `input tap`.
    See docs/DEVELOPMENT_NOTES.md "How to click".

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
"""
import contextlib
import random
import threading
import time

from core import flight_recorder, stuck_guard
from core.adb_helper import adb
import config.settings as s

_input_lock = threading.Lock()
_waiters = 0                  # senders queued on _input_lock (hold_until gives way to them)
_waiters_lock = threading.Lock()
_last_active_input_ts = 0.0   # end of the last input that may have changed the UI
# Replay seam (core/replay.py): while set, inputs go to sink(kind, args) and
# never reach ADB.
_input_sink = None


def set_input_sink(sink):
    global _input_sink
    _input_sink = sink


def last_active_input_ts() -> float:
    return _last_active_input_ts


def input_wanted() -> bool:
    """Another sender is queued on the input gate (a hold should lift)."""
    return _waiters > 0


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


def send_input(*args) -> None:
    """Send one `adb shell input <args>` command (raises on ADB failure).

    The command counts as active input: it may change what is on screen."""
    global _last_active_input_ts
    _before_input()
    with _gate():
        result = "failed"
        try:
            if _input_sink is not None:
                _input_sink("input", args)
            else:
                adb("shell", "input", *[str(a) for a in args])
            result = "sent"
        finally:
            _last_active_input_ts = time.time()
            flight_recorder.note_input("input", args, result)


MIN_EFFECTIVE_PRESS_MS = 100   # a zero-distance swipe this long fires; `input tap` does not


def _tap_args(x: int, y: int, jitter: int = None, hold_ms: int = None) -> tuple:
    j = int(jitter) if jitter is not None else int(getattr(s, "TAP_JITTER_PX", 4))
    hold = int(hold_ms) if hold_ms is not None else int(getattr(s, "TAP_HOLD_MS", 100))
    if hold_ms is None and hold > 0 and getattr(s, "TAP_HUMANIZE_ENABLED", True):
        variance = float(getattr(s, "TAP_HOLD_VARIANCE_PCT", 30.0)) / 100.0
        if variance > 0:
            # Bounded variation, with most durations near the configured base.
            hold = max(1, round(random.triangular(
                hold * (1.0 - variance), hold * (1.0 + variance), hold)))

    hold = max(MIN_EFFECTIVE_PRESS_MS, hold)   # None / 0 / short -> the minimum effective press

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


def tap(x: int, y: int, jitter: int = None, hold_ms: int = None, name: str = None) -> bool:
    """Tap at (x, y) with +/- jitter px, held for `hold_ms` ms.

    `name` (template, button or feature label) identifies the target for the
    stuck guard (core/stuck_guard.py); unnamed taps are keyed by scope and
    position there. A tap that leaves the mine screen runs the leave hook
    first (paused drones go back on). The input hook runs before it, so a
    restore due from the action lock happens once, first (review P2, PR #32)."""
    _before_input()
    _before_tap(x, y)
    try:
        send_input(*_tap_args(x, y, jitter, hold_ms))
    except Exception:
        return False
    stuck_guard.note_tap(x, y, name)
    return True


def path(points, jitter: int = 4) -> bool:
    """One finger pressed at points[0], moved to each following point and
    lifted at the last: points are (x, y, dwell_ms), the finger rests
    dwell_ms on each. MOVE jumps (nothing in between is touched). Sent as one
    `adb shell` script under the input gate. If the script fails, an UP is
    sent so no finger stays down. Returns False on an ADB error."""
    global _last_active_input_ts
    if not points:
        return True
    pts = [(int(x) + random.randint(-jitter, jitter), int(y) + random.randint(-jitter, jitter),
            max(0, int(ms))) for x, y, ms in points]
    cmds = []
    for i, (x, y, ms) in enumerate(pts):
        cmds.append(f"input motionevent {'DOWN' if i == 0 else 'MOVE'} {x} {y}")
        cmds.append(f"sleep {ms / 1000:.3f}")
    cmds.append(f"input motionevent UP {pts[-1][0]} {pts[-1][1]}")
    _before_input()
    with _gate():
        if _input_sink is not None:
            _input_sink("path", pts)
            _last_active_input_ts = time.time()
            return True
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
            _last_active_input_ts = time.time()


def passive_tap(x: int, y: int, since_ts: float, settle_s: float = 0.6, jitter: int = 3,
                hold_ms: int = None) -> str:
    """Tap only if no active input was sent since `since_ts - settle_s`.

    Returns "tapped", "skipped" (another input may have changed the screen
    since the caller's frames) or "failed" (ADB error). Does not count as
    active input, so several passive taps from one set of frames all go out.
    `hold_ms` (features/mine_holds.py) holds the touch that long."""
    args = _tap_args(x, y, jitter, hold_ms)
    with _gate():
        if _last_active_input_ts > float(since_ts) - float(settle_s):
            flight_recorder.note_input("passive_tap", args, "skipped")
            return "skipped"
        if _input_sink is not None:
            _input_sink("passive_tap", args[1:3])
            return "tapped"
        try:
            adb("shell", "input", *[str(a) for a in args])
        except Exception:
            flight_recorder.note_input("passive_tap", args, "failed")
            return "failed"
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
        start = time.time()
        sink = _input_sink
        try:
            if sink is not None:
                sink("hold_down", (tx, ty))
            else:
                adb("shell", "input", "motionevent", "DOWN", str(tx), str(ty))
        except Exception:
            flight_recorder.note_input("hold", args, "failed")
            _lift(tx, ty, sink)
            return "failed", 0.0, ""
        why = "max"
        try:
            while time.time() - start < float(max_s):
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
            ok = _lift(tx, ty, sink)
        held = time.time() - start
    flight_recorder.note_input("hold", args + (round(held, 2), why), "held" if ok else "failed")
    return ("held" if ok else "failed"), held, why


def _lift(x, y, sink) -> bool:
    """Lift the finger of hold_until (one retry: a finger left down would
    block every other touch)."""
    for _ in range(2):
        try:
            if sink is not None:
                sink("hold_up", (x, y))
            else:
                adb("shell", "input", "motionevent", "UP", str(x), str(y))
            return True
        except Exception:
            time.sleep(0.1)
    return False
