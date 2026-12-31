# features/floor_auto.py - keep the floor Auto toggle (auto-descend) switched on
"""
The floor Auto toggle below the Floor Select HUD button is bright green when on
and dark red when off; it does not move. The game sometimes switches it off
(picking a floor by hand, possibly other events), and then the miner stays on
its floor.

Every FLOOR_AUTO_CHECK_INTERVAL_S this worker reads `frames.latest` (no
capture, no action lock). After `wake()` it waits for a frame captured after
the wake with `frames.wait_after(wake time)`, so a frame from before the
park cannot show the old floor. Only when the toggle reads "off" it takes
the action lock, confirms on a fresh frame and taps the toggle once, then
verifies it turned green.

Never acts while the owner's pause is set or the button is not visible (a menu
or popup is open).

Phase S5d of docs/SIMPLIFY_PLAN.md (shadow first): the plan is that the guard
stops tapping and asks for an urgent `floor_manager` run instead, whose floor
actuator switches Auto on for a free floor anyway. Each time Auto is first
read off the guard records whether such a request was possible
(`would_request`, stage `floor_auto` in temp/decisions.jsonl) and, when Auto
is on again, how long that took and by which path. With
`FLOOR_AUTO_GUARD_REQUEST` (default off) it really requests the run and taps
only when the run cannot come (floor_manager's Auto is off, the queue refused)
or Auto is still off after REQUEST_GRACE_S.
"""
import threading
import time

import cv2

import config.app_state as state
import config.settings as s
from core import frames
from core.file_logger import bot_log
from core.game_state import is_game_running
from core.poll import poll_frames
from core.screen_cache import get_screen
from core.tapper import tap

_SLOT = "floor_auto_scr"
_thread = None
_thread_started = False
_stop_evt = threading.Event()
_wake_evt = threading.Event()
_urgent_until = 0.0
_wake_ts = 0.0
WAKE_RETRY_S = 1.0     # after a wake: retry a busy lock this often ...
WAKE_WINDOW_S = 60.0   # ... for this long
# 2026-12-13 07:03/07:13: 5 s after every restart the guard found Auto off (a
# star floor hold from before the restart) and switched it on; the miner
# climbed 60 -> 72 for ~40 s until the first floor claim moved it back. After a
# start the guard now waits for the floor actuator's first claim, at most
# BOOT_CLAIM_WAIT_S (workflows off: no claim ever comes, so it acts as before).
BOOT_CLAIM_WAIT_S = 180.0
_started_ts = None
_target_restored = False
REQUEST_WORKFLOW = "floor_manager"
REQUEST_GRACE_S = 20.0  # request mode: Auto still off this long after the request -> tap
# One "Auto reads off" episode: from the first read "off" until it reads "on".
_episode = None        # {"since", "would_request", "requested", "tapped"}


def _manager_runs() -> bool:
    """floor_manager may run by itself (its Auto switch is on). With it off a
    request would never be served, so the guard has to tap."""
    try:
        rt = (getattr(state, "workflows", None) or {}).get(REQUEST_WORKFLOW)
        return bool(rt and rt.get("enabled"))
    except Exception:
        return False


def _journal(record):
    try:
        from features import arbiter
        arbiter.write_journal(record)
    except Exception:
        pass


def _request() -> bool:
    """Queue one urgent floor check. `origin="watcher"`: the run re-checks
    floor_manager's Auto switch at its start, like any detector's trigger."""
    try:
        from features import workflows
        return bool(workflows.queue_run(REQUEST_WORKFLOW, priority="urgent", expires_s=REQUEST_GRACE_S,
                                        source="the floor Auto guard", origin="watcher"))
    except Exception as exc:
        _log(f"[FLOOR_AUTO] request failed: {type(exc).__name__}: {exc}", "FULL")
        return False


def _off_seen(now) -> bool:
    """Auto reads off and nothing holds the floor. Opens the episode and
    records the shadow answer once. Returns True when the guard must NOT tap
    now, because the requested floor check is still on its way."""
    global _episode
    wanted = bool(getattr(s, "FLOOR_AUTO_GUARD_REQUEST", False))
    if _episode is None:
        would = _manager_runs()
        _episode = {"since": now, "would_request": would, "requested": False, "tapped": False}
        if would:
            state.floor_auto_would_request = getattr(state, "floor_auto_would_request", 0) + 1
        if wanted and would and _request():
            _episode["requested"] = True
            state.floor_auto_requested = getattr(state, "floor_auto_requested", 0) + 1
        mode = "request" if _episode["requested"] else "tap"
        _log(f"[FLOOR_AUTO] floor Auto is off: {mode}"
             + ("" if _episode["requested"] else
                f" (would request an urgent floor check: {'yes' if would else 'no, floor_manager is off'})"), "TXT")
        _journal({"ts": now, "stage": "floor_auto", "event": "off", "would_request": would,
                  "mode": mode, "setting": wanted})
    if not _episode["requested"] or _episode["tapped"]:
        return False
    if now - _episode["since"] >= REQUEST_GRACE_S or not _manager_runs():
        _log(f"[FLOOR_AUTO] the requested floor check did not switch Auto on within "
             f"{REQUEST_GRACE_S:.0f} s -> the guard taps", "FULL")
        return False
    return True


def _on_seen(now, by=""):
    """Auto reads on: close the episode and record how long it was off."""
    global _episode
    episode, _episode = _episode, None
    if episode is None:
        return
    if not by:
        by = "request" if episode["requested"] and not episode["tapped"] else "other"
    after = round(max(0.0, now - episode["since"]), 2)
    _log(f"[FLOOR_AUTO] floor Auto on again after {after:.1f} s (by {by})", "TXT")
    _journal({"ts": now, "stage": "floor_auto", "event": "on", "after_s": after, "by": by,
              "would_request": episode["would_request"], "requested": episode["requested"]})


def wake():
    """Check now (a star-buff park ended: floor_buffs.release_buff_park). While
    the action lock is busy the check retries every WAKE_RETRY_S for
    WAKE_WINDOW_S instead of the usual cadence."""
    global _urgent_until, _wake_ts
    _wake_ts = time.time()
    _urgent_until = _wake_ts + WAKE_WINDOW_S
    _wake_evt.set()


def _log(msg: str, level: str = "TXT"):
    bot_log(msg, level)


def _reader():
    from features import screen_readers  # owns the toggle reader and template
    return screen_readers


def _read(img):
    """(on: True/False/None, tap position) for a color frame."""
    if img is None:
        return None, None
    return _reader().floor_auto_state(img, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))


def restore_target_once() -> bool:
    """Publish a saved target hold as a claim once, before the first floor
    decision of a fresh process.

    The in-memory holds are empty right after a restart, and the guard used to
    switch Auto on 15 s in, so the miner climbed 17 -> 32 before the target
    step's first tick (2026-12-03 21:25). Called by `check_once` and, first of
    all, by the top of `workflows._step_star_floor` before its snapshot (audit
    N2): after a start `check_once` reads `_blocked()` as "waiting for the
    first floor claim" for the whole `BOOT_CLAIM_WAIT_S`, so it never reached
    this call, and the first claim on a restart was `climb` with Auto on.
    Never called from the `_blocked` predicate (audit B7): the restore writes
    the claim state, and `_blocked` is also read by the arbiter's journal, so
    a predicate could briefly publish a hold the policy had not chosen.

    Returns True when the one-time restore is settled: the hold was published,
    or there was nothing left to publish. False while it is still pending, and
    then nothing is latched: a trip or the owner's pause outranks it (as
    before), and so does another activity's claim on the floor (CodeRabbit
    review 2026-12-13), which publishes nothing, so the saved hold still comes
    back when that claim ends, as it did when `_blocked()` retried on every
    check.
    """
    global _target_restored
    if _target_restored:
        return False
    if getattr(state, "automation_paused", False):
        return False
    settled = True
    try:
        from features import targets
        # `is not False`, not a truth test: only an explicit "nothing
        # published, try again" defers the latch.
        settled = targets.restore_after_restart() is not False
    except Exception:
        pass
    if settled:
        _target_restored = True
    return settled


def _blocked() -> str:
    # Pure read (audit B7): the saved target is restored by
    # `restore_target_once`, from `check_once` and the star step, not from
    # this predicate.
    # Review follow-up 1 (Muse M4): the pause outranks the claim hold, so the
    # reverse shadow sees the real reason and never reports a pause as a floor
    # claim.
    if getattr(state, "automation_paused", False):
        return "automation paused"
    # Phase 4b: one value from the floor actuator. The legacy star, contract
    # and target flags are views now; the guard must not compete with them.
    if getattr(state, "floor_claim_hold", False):
        activity = getattr(state, "floor_claim_activity", "") or "claim"
        return f"holding the floor for {activity}"
    if (not getattr(state, "floor_claim_published", False) and _started_ts is not None
            and time.time() - _started_ts < BOOT_CLAIM_WAIT_S):
        return "waiting for the first floor claim after the start"
    return ""


_last_result = None


def _held() -> str:
    """The floor is held (or paused): Auto off is wanted now, so an open
    "Auto is off" episode is over without a result."""
    global _episode
    _episode = None
    return "blocked"


def check_once() -> str:
    """One check. Returns on | unknown | blocked | busy | requested | restored | failed | no_game."""
    if not is_game_running():
        return "no_game"
    from features import floor_view
    if _blocked() and not floor_view.star_active():
        return _held()
    restore_target_once()
    interval = float(getattr(s, "FLOOR_AUTO_CHECK_INTERVAL_S", 5.0))
    if time.time() < _urgent_until and _wake_ts:
        # A frame captured before wake() may still show the old floor.
        frame = frames.wait_after(_wake_ts, timeout=WAKE_RETRY_S, max_age=interval)
    else:
        frame = frames.latest(max_age=interval)
    img = frame.img if frame is not None else None
    if img is None:
        return "unknown (no frame)"
    if _blocked():
        return _held()
    on, _pos = _read(img)
    if on is not False:
        if on:
            _on_seen(time.time())
        return "on" if on else "unknown (toggle not visible)"
    if _off_seen(time.time()):
        return "requested"
    lock = state.ingame_action_lock
    if not lock.acquire(blocking=False):
        return "busy"
    try:
        reason = _blocked()  # a trip may have started while we looked
        if reason:
            return _held()
        img, _w, _h = get_screen(_SLOT, max_age=0.0, force=True, color=True)
        on, pos = _read(img)
        if on is not False:
            if on:
                _on_seen(time.time())
            return "on" if on else "unknown"
        if _episode is not None:
            _episode["tapped"] = True
        _log(f"[FLOOR_AUTO] floor Auto is off -> switching it on at {pos}", "FULL")
        if not tap(int(pos[0]), int(pos[1]), jitter=3):
            _log("[FLOOR_AUTO] tap failed", "FULL")
            return "failed"
        # 2026-12-14: poll the toggle (0.8 s in all before); the action lock is
        # held during this wait, so the usual 0.2-0.3 s is worth it.
        result = {"on": None}

        def _switched(img):
            if img is None:
                return False
            result["on"], _p = _read(img)
            return result["on"] is True

        poll_frames(lambda: get_screen(_SLOT, max_age=0.0, force=True, color=True)[0],
                    _switched, 0.8, sleep=time.sleep)
        on = result["on"]
        if on:
            state.floor_auto_restored = getattr(state, "floor_auto_restored", 0) + 1
            _log("[FLOOR_AUTO] floor Auto is on again", "FULL")
            _on_seen(time.time(), by="tap")
            return "restored"
        _log(f"[FLOOR_AUTO] floor Auto still not on after the tap (read: {on})", "FULL")
        return "failed"
    finally:
        lock.release()


def _worker():
    global _last_result, _urgent_until, _started_ts
    _started_ts = time.time()
    _log("[FLOOR_AUTO] worker thread started")
    _stop_evt.wait(5.0)
    while not _stop_evt.is_set():
        interval = float(getattr(s, "FLOOR_AUTO_CHECK_INTERVAL_S", 5.0))
        try:
            if getattr(s, "FLOOR_AUTO_GUARD", True):
                result = check_once()
                # 2026-12-04 03:20-03:32: Auto stayed off 12 min after a prestige with
                # no log line saying why. Log every change of the check result.
                why = _blocked() if result == "blocked" else ""
                label = f"{result} ({why})" if why else result
                if label != _last_result:
                    _log(f"[FLOOR_AUTO] check: {label} (was {_last_result})", "TXT")
                    _last_result = label
                if result in ("on", "restored"):
                    _urgent_until = 0.0
                elif time.time() < _urgent_until or result == "requested":
                    interval = WAKE_RETRY_S   # woken: busy lock, a menu over the toggle; or a run is on its way
                if result == "busy":
                    interval = min(interval, 10.0)
                elif result == "failed":
                    interval = max(interval, 120.0)  # do not hammer a toggle that does not react
        except Exception as exc:
            _log(f"[FLOOR_AUTO] check error: {type(exc).__name__}: {exc}", "FULL")
        _wake_evt.wait(interval)
        _wake_evt.clear()


def start():
    """Start the background worker (idempotent)."""
    global _thread, _thread_started
    if _thread_started:
        return
    _thread_started = True
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="floor-auto-worker")
    _thread.start()
