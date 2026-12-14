# core/poll.py - read-only waits on fresh frames
"""
Poll a caller's `screen()` until a predicate holds or a timeout passes.

Why this module exists:
    Fixed sleeps after a navigation tap ("sleep 1.2 s, the page is open by
    then") are either too long (the page opened in 0.2 s) or too short (the
    page was slow). A fresh frame costs about 6-40 ms over gRPC
    (docs/GRPC_MODE.md), so waiting for the element that proves the page is
    open is cheaper and adapts to the game. This is the same pattern as
    features/event_collect.arrive and drone_suits._poll; the wait is READ
    ONLY - it never taps and never fails a workflow. A timeout returns the
    last frame, so the caller continues exactly as after its old sleep.

    A fixed wait is still right where the game's answer is a colour, an
    animation or a server round-trip with no template to look for; use this
    only when a frame can tell.

API:
    poll_frames(screen, predicate, timeout_s, step_s=0.1, sleep=time.sleep,
                now=time.monotonic, cancelled=None)
        -> (last_frame, matched)
        `cancelled` (an optional callable) ends the wait early: a caller whose
        sleep was cancel-aware before keeps that exit.
"""
import math
import time


def poll_frames(screen, predicate, timeout_s, step_s=0.1, sleep=time.sleep, now=time.monotonic,
                cancelled=None):
    """Fresh frames every `step_s` until `predicate(frame)` is true.

    `screen()` returns a frame or None (a failed capture is skipped, never
    replaced by an older frame). The wait ends on a deadline, and the last sleep
    is shortened to land exactly on it, so the poll never ends before the old
    fixed sleep it replaced (review P3-a: a floored poll count stopped a 0.6 s
    wait after 0.5 s) and never sleeps past it. A slow capture therefore costs
    the old `sleep(timeout_s)` plus at most one capture. The poll count is also
    capped at `timeout_s / step_s` (rounded up, plus one), so a caller whose
    `sleep` does not advance `now` (a mocked sleep in a test) ends instead of
    spinning; with a real clock the deadline binds first. `cancelled` is checked
    once per step, so a cancelled run stops within one poll. Returns the last
    captured frame and whether the predicate matched.
    """
    timeout_s = max(0.0, float(timeout_s))
    step_s = max(0.01, float(step_s))
    if timeout_s <= 0:
        return None, False
    deadline = now() + timeout_s
    last = None
    for _ in range(max(1, math.ceil(timeout_s / step_s)) + 1):
        if cancelled is not None and cancelled():
            break                      # cancelled: return what was read, the caller decides
        remaining = deadline - now()
        if remaining <= 0:
            break                      # the old wait is spent
        sleep(step_s if step_s < remaining else remaining)
        frame = screen()
        if frame is not None:
            last = frame
            if predicate(frame):
                return frame, True
    return last, False
