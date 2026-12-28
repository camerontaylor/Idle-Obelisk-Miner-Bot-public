# features/arch_crosshairs_fast.py - the crosshair mode at the game's frame rate
"""Tap Digsite crosshairs a few ms after the frame that shows them.

Owner 2026-12-28, for spending banked seconds: "the bot clicking near instantly
on the crosshairs as they are quickly generated". Spending runs 60 banked
seconds a second (recorded that day), so crosshairs come and go within the
0.43 s between two frames of the shared loop that `arch_crosshairs` watches.

`watch` is the frame loop of `arch_crosshairs.session`; navigation, the stop
reasons and the way back to the mine are the session's. Differences:
- no slices: it holds the action lock until it is done (owner 2026-12-28).
  LEFT_S off the Digsite ends it for good, which is also its off switch;
- frames are pushed by the emulator (`emu_grpc.ScreenshotStream`), and only the
  newest one is looked at;
- every tap has its own frame. After a tap the newest frame is read again, so
  no tap rests on a tab check made before another tap;
- a tapped cell is free again as soon as a later frame shows it clear. While
  its crosshair stays, the tap is repeated after RETRY_S, then at growing
  intervals. No cell is given up: at this speed the crosshair that is "still
  there" is often a new one.

What remains is not ours to remove: the emulator delivers a frame ~4 ms after
it was drawn, and the game reads touches once per frame. One finger can tap
once per HOLD_MS + GAP_MS, which only matters with several crosshairs at once.
"""
import time

from core import emu_grpc, tapper
from features import arch_crosshairs as xh

# The game samples touches once per 16.7 ms frame. 25 ms down and 25 ms up
# registered 60 of 60, 20 ms lost up to 6 % (docs/DEVELOPMENT_NOTES.md "Touch
# timing is per frame"). Neither delays the first tap on a frame.
HOLD_MS = 25
GAP_MS = 25
RETRY_S = 0.1                  # a hit shows 33-47 ms after the touch
RETRY_MAX_S = 1.0
POLL_S = 0.25                  # how often a stop is noticed without a frame
# Off the Digsite this long: somebody left. In 2,207 recorded frames the label
# dropped out 7 times while the tab was open, each time for one frame (< 0.9 s).
LEFT_S = 1.0
DEFAULT_MINUTES = 15.0         # 54,000 banked seconds at 60 a second


def unavailable():
    """Why the mode cannot run now, or None."""
    if tapper.input_method() != "grpc":
        return "it needs gRPC input (INPUT_METHOD grpc, and gRPC working)"
    return None


def _active_device():
    from core.adb_helper import get_active_device
    return get_active_device()


def _open_stream():
    return emu_grpc.get_client(_active_device()).screenshot_stream()


def _pick(hits, tapped, ts):
    """The crosshair to tap now, or None: new ones before retries, gold (worth
    more) before red."""
    due = []
    for hit in hits:
        at, tries = tapped.get((hit.col, hit.row), (0.0, 0))
        if not tries or ts - at >= min(RETRY_MAX_S, RETRY_S * 2 ** (tries - 1)):
            due.append((tries, hit.kind != "gold", hit.row, hit.col, hit))
    return min(due)[-1] if due else None


def _ms(values, q):
    values = sorted(values)
    return 1000.0 * values[min(len(values) - 1, int(q * len(values)))]


def watch(out, why_stop, tap, log, open_stream=_open_stream, now=time.time):
    """Tap until `why_stop()` gives a reason; returns the reason. Counts into
    the session's record `out`."""
    tapped = {}                # (col, row) -> (time of the last tap, taps so far)
    reaction = []              # frame drawn -> tap call, s
    stale = 0
    try:
        with open_stream() as stream:
            number, last_frame, proven_at = 0, now(), now()
            while True:
                got = stream.next(after=number, timeout=POLL_S)
                # After the wait: a frame that arrived during a pause must not
                # authorise a tap.
                reason = why_stop()
                if reason:
                    return reason
                if got is None:
                    if stream.error or now() - last_frame > xh.FRAME_WAIT_S:
                        log(f"[XHAIR] frame stream: {stream.error or 'no new frame'}")
                        return "no fresh frame"
                    continue
                number, img, ts = got
                last_frame = now()
                out["frames"] += 1
                hits = xh.find_fast(img)
                if hits is None:           # not proven: no tap on this frame
                    out["unproven"] += 1
                    if last_frame - proven_at > LEFT_S:
                        return "the screen left the Digsite"
                    continue
                proven_at = last_frame
                here = {(h.col, h.row) for h in hits}
                for cell in [c for c, (at, _n) in tapped.items() if c not in here and ts > at]:
                    del tapped[cell]
                hit = _pick(hits, tapped, ts)
                if hit is None:
                    continue
                at = now()
                if at - ts > xh.TAP_WINDOW_S:
                    stale += 1
                    continue
                # The frame proves the screen of the stream's emulator only.
                if _active_device() != stream.device:
                    return "the active device changed"
                if not tap(hit.x, hit.y, name="arch_crosshair"):
                    return "the tap failed"
                reaction.append(at - ts)
                cell = (hit.col, hit.row)
                tries = tapped.get(cell, (0.0, 0))[1]
                tapped[cell] = (at, tries + 1)
                out["taps"] += 1
                if tries:
                    out["retapped"] += 1
                else:
                    out["seen"] += 1
                    out["gold"] += hit.kind == "gold"
    except (emu_grpc.GrpcUnavailable, emu_grpc.GrpcCallError) as exc:
        return f"the frame stream did not open: {exc}"
    finally:
        if reaction:
            log(f"[XHAIR] frame to tap: median {_ms(reaction, 0.5):.1f} ms, p95 {_ms(reaction, 0.95):.1f}, "
                f"max {_ms(reaction, 1.0):.1f}")
        if stale:
            log(f"[XHAIR] {stale} frame(s) with a crosshair were over {xh.TAP_WINDOW_S} s old and not used")
