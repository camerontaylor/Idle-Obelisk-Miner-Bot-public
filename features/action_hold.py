# features/action_hold.py - a short hold of the action lock for a time-critical sighting
"""
Owner 2026-12-05: Grainbow runs that waited for the action lock found the
rainbow gone in 52% of 1-3 s waits and 77% of 4-9 s waits (0% when they
started at once): consecutive workflows leave only a short mine flash. So
the star stream takes state.ingame_action_lock on the first rainbow frame
(with the green drone pause visible) and keeps it until the rainbow is
confirmed or ruled out. Every other feature already treats a held lock as
busy and postpones, so no new work starts in between. A running workflow is
not interrupted (the lock is only taken when free).

  try_hold(owner, max_s)    take the lock without waiting; False when it is
                            busy or "Pause after current" is set
  reserve(owner, slug, s)   the sighting is confirmed and `slug` is queued:
                            keep the lock for that workflow for up to s
  take_reserved(slug)       features/workflows.py: the queued workflow takes
                            the held lock over instead of acquiring it (so a
                            feature waiting on the lock cannot slip in)
  release(owner, why)       ruled out: give the lock back at once
  expire()                  give back a hold past its deadline (called by
                            the stream every frame and by the workflow runner)

A threading.Lock may be released by any thread, so ownership simply passes.
The metadata lock (_meta) is never held during ADB calls or waits.
"""
import threading
import time

import config.app_state as state
from core.file_logger import bot_log

_meta = threading.Lock()
_owner = None        # who holds the action lock through this module
_since = 0.0
_deadline = 0.0
_for_slug = None     # reserved for this workflow


def _clear():
    global _owner, _since, _deadline, _for_slug
    _owner, _since, _deadline, _for_slug = None, 0.0, 0.0, None


def holder():
    return _owner


def try_hold(owner, max_s, now=None):
    """Take the action lock for `owner` if it is free; True on success."""
    global _owner, _since, _deadline, _for_slug
    if getattr(state, "automation_paused", False):
        return False
    lock = state.ingame_action_lock
    with _meta:
        if _owner is not None:
            return _owner == owner
        if not lock.acquire(blocking=False):
            return False
        now = time.time() if now is None else now
        _owner, _since, _deadline, _for_slug = owner, now, now + float(max_s), None
    return True


def reserve(owner, slug, max_s, now=None):
    """Keep the held lock for workflow `slug` for up to max_s more seconds."""
    global _deadline, _for_slug
    with _meta:
        if _owner != owner:
            return False
        _for_slug = slug
        _deadline = (time.time() if now is None else now) + float(max_s)
    return True


def take_reserved(slug):
    """The workflow `slug` takes over the lock held for it; True if it did
    (the caller then owns the lock and releases it as usual)."""
    with _meta:
        if _owner is None or _for_slug != slug:
            return False
        held = time.time() - _since
        _clear()
    bot_log(f"[HOLD] action lock handed to '{slug}' after {held:.2f}s", "TXT")
    return True


def release(owner, why=""):
    """Give the lock back if `owner` holds it; True if it did."""
    with _meta:
        if _owner != owner:
            return False
        held = time.time() - _since
        _clear()
        state.ingame_action_lock.release()
    bot_log(f"[HOLD] {owner}: action lock released after {held:.2f}s ({why})", "TXT")
    return True


def expire(now=None):
    """Release a hold that is past its deadline (never left stale)."""
    with _meta:
        if _owner is None or (time.time() if now is None else now) <= _deadline:
            return False
        owner, slug, held = _owner, _for_slug, time.time() - _since
        _clear()
        state.ingame_action_lock.release()
    bot_log(f"[HOLD] {owner}: hold expired after {held:.2f}s"
            + (f" ('{slug}' did not start)" if slug else ""), "TXT")
    return True
