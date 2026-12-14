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
                now=time.monotonic)
        -> (last_frame, matched)
"""
import time


def poll_frames(screen, predicate, timeout_s, step_s=0.1, sleep=time.sleep, now=time.monotonic):
    """Fresh frames every `step_s` until `predicate(frame)` is true.

    `screen()` returns a frame or None (a failed capture is skipped, never
    replaced by an older frame). The number of polls is capped by
    `timeout_s / step_s`, so a virtual clock (tools/replay.py, tests) ends on
    schedule instead of spinning, and the wall clock stops a slow capture from
    stretching the wait: the last wait starts no later than `timeout_s`, so the
    cost is the old `sleep(timeout_s)` plus at most one capture. Returns the
    last captured frame and whether the predicate matched.
    """
    timeout_s = max(0.0, float(timeout_s))
    step_s = max(0.01, float(step_s))
    if timeout_s <= 0:
        return None, False
    start = now()
    last = None
    # floor, not ceil: the sleeps never add up to more than the old fixed wait
    for _ in range(max(1, int(timeout_s / step_s))):
        if now() - start + step_s > timeout_s:
            break                      # the next sleep would overrun the old wait
        sleep(step_s)
        frame = screen()
        if frame is not None:
            last = frame
            if predicate(frame):
                return frame, True
    return last, False
