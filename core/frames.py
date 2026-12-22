# core/frames.py - the newest frame shared by the watch loop and its consumers
"""One frame store for the whole process (docs/WATCHERS_PROPOSAL.md).

features/watch_loop.py captures every ~0.43 s, computes gray and on_mine once
and publishes a Frame. Consumers read the newest one, wait for one captured
after a timestamp, or check the frame's age. Nothing here imports features/.

`before` is the time just before the capture (core.tapper.passive_tap needs it
as `since`); `ts` is just after it. The image is shared and read-only: callers
must not draw on it.
"""
import collections
import threading
import time
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Frame:
    """One captured screen. img is BGR and read-only."""
    img: Any
    gray: Any
    on_mine: bool
    before: float
    ts: float


_cond = threading.Condition()
_latest = None          # the newest Frame (wall clock)
_off_mine_ts = 0.0      # `before` of the last frame off the mine (menu, popup)
_recent = collections.deque(maxlen=3)   # newest three published frames, oldest first


def publish(frame: Frame) -> None:
    """Make `frame` the newest one and keep it in the recent three; an
    off-mine frame also marks the mine left."""
    global _latest, _off_mine_ts
    with _cond:
        _latest = frame
        _recent.append(frame)
        if not frame.on_mine:
            _off_mine_ts = max(_off_mine_ts, float(frame.before))
        _cond.notify_all()


def latest(max_age=None):
    """The newest Frame, or None when there is none or it is older than
    `max_age` seconds (the loop stopped or is restarting the emulator)."""
    with _cond:
        frame = _latest
    if frame is None:
        return None
    if max_age is not None and time.time() - frame.ts > float(max_age):
        return None
    return frame


def wait_after(after_ts, timeout, max_age=None):
    """The newest Frame that arrived after `after_ts` (wall clock) and, with
    `max_age`, is at most that many seconds old, waiting up to `timeout` s
    for one: a Frame or None. A frame older than max_age (the loop stopped:
    a restart, a long workflow) is never returned (review PR #12). Read only;
    the image is shared, callers must not draw on it."""
    end = time.time() + max(0.0, timeout)

    def usable():
        if _latest is None or _latest.ts <= after_ts:
            return False
        return max_age is None or time.time() - _latest.ts <= max_age
    with _cond:
        while not usable():
            left = end - time.time()
            if left <= 0:
                return None
            _cond.wait(left)
        return _latest


def age() -> float:
    """Seconds since the newest frame arrived (inf before the first frame)."""
    with _cond:
        frame = _latest
    return float("inf") if frame is None else time.time() - frame.ts


def recent(n=3) -> list:
    """The newest up to `n` published frames, oldest first (at most three)."""
    n = max(0, int(n))
    if n == 0:
        return []
    with _cond:
        return list(_recent)[-n:]


def off_mine_since(ts) -> bool:
    """A frame captured after `ts` was off the mine (a menu or popup, also one
    opened by hand): features/transmute_hold.py drops its reused verified
    frame then."""
    with _cond:
        return _off_mine_ts > float(ts)
