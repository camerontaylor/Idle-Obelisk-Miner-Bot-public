# core/hang_watch.py - stack dumps for hangs, and a watch on the action lock
"""Diagnostics for a thread that stops (automator 2026-12-15).

On 2026-12-15 04:11 the workflows thread stopped after tapping the event
button and kept the action lock for 9 minutes; every other workflow waited,
and nothing showed where it was stuck. Two aids:

- Stack dumps (faulthandler) to logs/stacks.log: of every thread on SIGUSR1
  (`kill -USR1 <bot pid>`, not on Windows), and on a fatal error (SIGSEGV,
  SIGABRT, ...). The file stays open for the life of the process.
- A watch thread: when one thread has held state.ingame_action_lock for
  LOCK_WARN_S, it logs the holder and its Python stack to bot.log and writes
  every thread's stack to logs/stacks.log; again every LOCK_WARN_S while that
  same hold lasts. It only reports. A Python thread cannot be stopped from
  outside, and one stuck inside a C call (a gRPC or socket call) would not
  see a cancel flag either; a restart is the remedy, and the log says where
  it was stuck.
"""
import datetime
import faulthandler
import os
import signal
import sys
import threading
import time
import traceback

LOCK_WARN_S = 300.0     # longer than any normal hold (Smart Craft runs a few minutes)
CHECK_S = 30.0
STACKS_FILE = "stacks.log"

_file = None
_started = False


def _log(message):
    try:
        from core.file_logger import bot_log
        bot_log(f"[HANG] {message}", "FULL")
    except Exception:
        pass


def install(log_dir):
    """Enable the stack dumps and start the lock watch (once per process).
    Never raises: diagnostics must not stop the bot from starting."""
    global _file, _started
    if _started:
        return
    _started = True
    try:
        os.makedirs(log_dir, exist_ok=True)
        _file = open(os.path.join(log_dir, STACKS_FILE), "a", encoding="utf-8")
        faulthandler.enable(file=_file, all_threads=True)
        if hasattr(signal, "SIGUSR1"):
            faulthandler.register(signal.SIGUSR1, file=_file, all_threads=True, chain=False)
    except Exception as exc:
        _log(f"stack dumps not available: {type(exc).__name__}: {exc}")
    threading.Thread(target=_watch, name="hang-watch", daemon=True).start()


def dump_all(reason):
    """Every thread's stack to logs/stacks.log under a dated header."""
    if _file is None:
        return
    try:
        _file.write(f"\n=== {datetime.datetime.now().isoformat(timespec='seconds')} {reason}\n")
        _file.flush()
        faulthandler.dump_traceback(file=_file, all_threads=True)
        _file.flush()
    except Exception:
        pass


def thread_stack(thread):
    """The Python stack of a live thread as text ("" if it has none)."""
    frame = sys._current_frames().get(thread.ident)
    return "".join(traceback.format_stack(frame)) if frame is not None else ""


def check(lock, now, reported):
    """One watch step. `reported` maps a hold (thread ident, acquire time) to
    the time it was last reported. Returns the message logged, or None."""
    holder = getattr(lock, "holder", lambda: None)()
    if holder is None:
        reported.clear()
        return None
    thread, since = holder
    held = now - since
    key = (thread.ident, since)
    if held < LOCK_WARN_S or now - reported.get(key, -LOCK_WARN_S) < LOCK_WARN_S:
        return None
    reported.clear()
    reported[key] = now
    message = (f"action lock held {held:.0f} s by thread {thread.name!r}; its stack:\n"
               f"{thread_stack(thread).rstrip()}")
    _log(message)
    dump_all(f"action lock held {held:.0f} s by {thread.name!r}")
    return message


def _watch():
    from config import app_state as state
    reported = {}
    while True:
        time.sleep(CHECK_S)
        try:
            check(state.ingame_action_lock, time.monotonic(), reported)
        except Exception:
            pass
