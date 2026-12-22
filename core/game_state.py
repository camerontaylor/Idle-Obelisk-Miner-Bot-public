# core/game_state.py - Game-running detection
"""
The `game_running` watcher matches `images/game_running.png` in a small ROI
on each Frame the frame loop publishes and records the result in
`config.app_state.game_running`. It is the only watcher that runs while the
game is not running (features/watchers.py), so it can turn tracking back on.

`is_game_running()` is a read of that recorded fact. It does not capture:
it returns False when the newest Frame is older than 15 s (the loop stopped
or is restarting the emulator). `force=True` still captures a fresh
`game_scr` and updates the fact, which the emulator restart needs.

A template miss while the game is considered running is tolerated for
45 s (the HUD icon can be briefly covered or animated); a hit clears the
streak and a persistent miss marks the game stopped.
"""
import threading
import time

import config.app_state as state
import config.settings as s
from core import frames
from core.screen_cache import get_screen
from core.vision import find_template
from core.file_logger import bot_log


_GAME_SCR_SLOT = "game_scr"
_check_lock = threading.Lock()
_MISS_GRACE_S = 45.0    # a miss must persist this long before a running game is marked stopped
_FRAME_MAX_AGE_S = 15.0  # is_game_running() is False when the newest frame is older
_first_miss_ts = None   # frame time of the first template miss in the current streak


def _match(img):
    roi = tuple(getattr(s, "RUNNING_ROI", (8, 3, 48, 43)))
    threshold = float(getattr(s, "RUNNING_MATCH_THRESHOLD", 0.8))
    tpl = getattr(s, "RUNNING_TEMPLATE", "game_running.png")
    return find_template(img, tpl, roi=roi, threshold=threshold), threshold


def _apply(m, now, source, threshold):
    """Apply one template match with the miss grace. Caller holds _check_lock."""
    global _first_miss_ts
    running = bool(m["found"])
    if running:
        _first_miss_ts = None
    elif state.game_running:
        if _first_miss_ts is None:
            _first_miss_ts = float(now)
        if float(now) - _first_miss_ts < _MISS_GRACE_S:
            return True
    else:
        _first_miss_ts = None

    if running != state.game_running:
        level = getattr(s, "RUNNING_LOG_LEVEL", "FULL")
        bot_log(
            f"[RUNNING] state change: {state.game_running} -> {running} "
            f"(score={m['score']:.3f} thr={threshold} source={source})",
            level,
        )
    state.game_running = running
    return running


def check(frame):
    """Watcher check: record whether the game is running from one Frame.

    Never captures and returns None (a recorded fact). The frame loop runs
    this watcher also while the recorded fact is False, so it can turn
    tracking back on at the first start or after an emulator restart."""
    if getattr(state, "emulator_restarting", False):
        state.game_running = False
        return None
    if frame is None or getattr(frame, "img", None) is None:
        return None
    m, threshold = _match(frame.gray)
    with _check_lock:
        _apply(m, frame.ts, "frame", threshold)
    return None


def on_gap():
    """No frame: mark stopped only after 15 s without a new Frame.

    A single failed capture keeps the newest Frame younger than 15 s and
    changes nothing (the miss streak is kept too).
    """
    global _first_miss_ts
    if frames.age() <= _FRAME_MAX_AGE_S:
        return
    with _check_lock:
        _first_miss_ts = None
        if state.game_running:
            state.game_running = False
            bot_log(
                f"[RUNNING] no frame for more than {_FRAME_MAX_AGE_S:g} s "
                f"-> state change: True -> False",
                getattr(s, "RUNNING_LOG_LEVEL", "FULL"),
            )


def is_game_running(force: bool = False) -> bool:
    """The recorded game-running fact, or a fresh check with force=True.

    Without force there is no capture: False when the newest Frame is older
    than 15 s. force pulls a fresh game_scr capture and updates the fact.
    """
    if getattr(state, "emulator_restarting", False):
        state.game_running = False   # emulator is being restarted: no captures, no ADB retries
        return False
    if not force:
        if frames.latest(max_age=_FRAME_MAX_AGE_S) is None:
            return False
        return bool(getattr(state, "game_running", False))
    with _check_lock:
        return _check_game_running()


def _check_game_running() -> bool:
    global _first_miss_ts
    level = getattr(s, "RUNNING_LOG_LEVEL", "FULL")
    img, _, _ = get_screen(_GAME_SCR_SLOT, max_age=0.0, force=True)
    if img is None:
        if state.game_running:
            bot_log("[RUNNING] screenshot capture failed after retries -> marking STOPPED "
                    "(game stop unconfirmed; see [SCREENSHOT] failure details)", level)
        _first_miss_ts = None
        state.game_running = False
        return False
    m, threshold = _match(img)
    return _apply(m, time.time(), "fresh:game_scr", threshold)
