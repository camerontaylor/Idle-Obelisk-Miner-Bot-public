# features/watch_loop.py - one thread captures, publishes and hands over the frame
"""
Owner 2026-12-22 (docs/WATCHERS_PROPOSAL.md): the one frame loop. Every 0.43 s
(from one capture start to the next) it takes a screenshot into the
`star_stream_scr` slot, computes gray and on_mine once, publishes a
core.frames.Frame and runs the watch list (features/watch_list.py). It always
runs, also with stars switched off, while paused and while the game is not
running; only an emulator restart stops the captures.

The rainbow hold asks for the next frame at once with hurry(). A failed
capture publishes nothing and the next one starts 2 s later, as the old star
stream did. No lock is held here; action_hold.expire() runs on every pass so
a hold cannot stay past its deadline (also after a failed capture).
"""
import threading
import time

import cv2

import config.app_state as state
from core import frames
from core.file_logger import bot_log
from core.frames import Frame
from core.screen_cache import get_screen
from features import action_hold, floors, watch_list

PERIOD_S = 0.43        # capture start to capture start: the labelled sets' spacing
SLOT = "star_stream_scr"
RETRY_S = 2.0          # after a failed capture, an error or during an emulator restart
START_DELAY_S = 5.0    # let the emulator settle after the bot starts (as before)

_thread = None
_stop_evt = threading.Event()
_hurry_evt = threading.Event()


def hurry():
    """Ask for the next frame at once (the rainbow hold is confirming)."""
    _hurry_evt.set()


def _capture():
    """The next Frame, or None when the capture or its preparation failed."""
    before = time.time()
    try:
        img, _w, _h = get_screen(SLOT, max_age=0.0, force=True, color=True)
        ts = time.time()
        if img is None:
            return None
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        on_mine = bool(floors.on_mine(gray))
        img.setflags(write=False)      # shared with every consumer, read only
        return Frame(img, gray, on_mine, before, ts)
    except Exception as exc:
        bot_log(f"[STREAM] error: {type(exc).__name__}: {exc}", "FULL")
        return None


def tick() -> float:
    """One pass: capture, publish, run the consumer. Returns seconds to wait
    before the next capture start."""
    action_hold.expire()
    frame = None if getattr(state, "emulator_restarting", False) else _capture()
    if frame is None:
        watch_list.run(None)       # on_gap ends a hold at once and resets star state
        return RETRY_S
    frames.publish(frame)
    try:
        watch_list.run(frame)
    except Exception as exc:       # the list handles its own errors; safety net
        bot_log(f"[STREAM] error: {type(exc).__name__}: {exc}", "FULL")
        wait = RETRY_S
    else:
        wait = PERIOD_S - (time.time() - frame.before)
    if _hurry_evt.is_set():
        _hurry_evt.clear()
        wait = 0.0
    return max(0.0, wait)


def _worker():
    bot_log("[STREAM] frame loop started", "TXT")
    _stop_evt.wait(START_DELAY_S)
    while not _stop_evt.is_set():
        try:
            wait = tick()
        except Exception as exc:
            bot_log(f"[STREAM] error: {type(exc).__name__}: {exc}", "FULL")
            wait = RETRY_S
        _stop_evt.wait(wait)


def start():
    """Start the loop (idempotent)."""
    global _thread
    if _thread is not None:
        return
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="watch-loop")
    _thread.start()
