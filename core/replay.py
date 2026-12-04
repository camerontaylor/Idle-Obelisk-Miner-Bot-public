"""Replay seam: run feature code against saved frames, inputs recorded not sent.

Experiment (docs/DEVELOPMENT_NOTES.md, "Flight recorder & replay").

FrameSource yields saved frames (an incident bundle, a directory of PNGs or a
list of files/arrays). Replay installs it as the frame source of
core/screen_cache (get_screen / capture_screen return the next frame,
get_cached_screen the current one) and an input sink in core/tapper (tap,
send_input, path and passive_tap record and never reach ADB), points
settings.TEMP_DIR at a scratch directory, replaces time.time with a virtual
clock, and offers screen/tap/sleep/log/hold callables for functions that take
them (features/floors.grainbow_mark, manage_autofire, targets.tick ...).

Virtual clock: sleep() advances it. Frames from a bundle carry their capture
time: a screen() returns the newest unserved frame captured by "now" (frames
captured while the feature slept are skipped), or, when none is due yet, the
next one with the clock moved forward to its capture time. Frames without
times are served in order. A bundle with several capture slots needs a slot.

When the frames run out the next screen() raises FramesExhausted; run()
catches it and reports the taps made so far. Replay refuses to start in a
process where the bot runs: the seams are process-wide.
"""
import glob
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.settings as s

_active_lock = threading.Lock()


class FramesExhausted(Exception):
    """The replay ran out of frames."""


class FrameSource:
    def __init__(self, frames, loop_last=False, times=None):
        """`frames`: PNG paths and/or BGR/gray arrays, in replay order.
        `times`: capture times (one per frame) for timed serving.
        `loop_last`: keep returning the last frame instead of raising."""
        self._frames = list(frames)
        self._times = list(times) if times is not None else None
        if self._times is not None and len(self._times) != len(self._frames):
            raise ValueError("one time per frame")
        self._pos = 0
        self._current = None
        self.loop_last = loop_last
        self.used = []                 # labels of the frames handed out
        self.skipped = 0               # timed frames passed over while the feature slept
        self.clock = None              # set by Replay: object with .now and .advance_to(ts)

    @classmethod
    def from_path(cls, path, slot=None, loop_last=False):
        """An incident bundle (manifest order and capture times; `slot`
        required when it holds several slots), a directory of PNGs (name
        order, `slot` filters names) or one PNG file."""
        p = Path(path)
        if p.is_file():
            return cls([str(p)], loop_last)
        manifest = p / "manifest.json"
        if manifest.is_file():
            data = json.loads(manifest.read_text(encoding="utf-8"))
            frames = data.get("frames", [])
            slots = sorted({f.get("slot") for f in frames})
            if slot is None and len(slots) > 1:
                raise ValueError(f"bundle holds several capture slots {slots}: choose one with slot")
            picked = [f for f in frames if slot is None or f.get("slot") == slot]
            return cls([str(p / f["file"]) for f in picked], loop_last, times=[float(f["ts"]) for f in picked])
        pattern = "*.png" if slot is None else f"*{slot}*.png"
        return cls(sorted(glob.glob(str(p / pattern))), loop_last)

    def __len__(self):
        return len(self._frames)

    @property
    def timed(self):
        return self._times is not None and bool(self._times)

    def first_time(self):
        return self._times[0] if self.timed else None

    def _load(self, item):
        if isinstance(item, np.ndarray):
            return item, "<array>"
        img = cv2.imread(str(item), cv2.IMREAD_COLOR)
        if img is None:
            raise FramesExhausted(f"unreadable frame {item}")
        return img, os.path.basename(str(item))

    def _pick(self):
        j = self._pos
        if self.timed and self.clock is not None:
            now = self.clock.now
            while j + 1 < len(self._frames) and self._times[j + 1] <= now:
                j += 1
            if self._times[j] > now:
                self.clock.advance_to(self._times[j])
            self.skipped += j - self._pos
        self._pos = j + 1
        return j

    def next(self, color=True):
        if self._pos >= len(self._frames):
            if self.loop_last and self._current is not None:
                return self._as(self._current, color)
            raise FramesExhausted(f"no frame after {self._pos}")
        self._current, label = self._load(self._frames[self._pick()])
        self.used.append(label)
        return self._as(self._current, color)

    def current(self, color=True):
        if self._current is None:
            return self.next(color)
        return self._as(self._current, color)

    @staticmethod
    def _as(img, color):
        if color:
            return img if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def bot_running() -> bool:
    """True when this process runs the bot (bot_app sets state.cfg; the web
    server marks its bot thread started)."""
    import config.app_state as state
    if getattr(state, "cfg", None) is not None:
        return True
    web = sys.modules.get("web.app")
    return bool(getattr(web, "_bot_started", False))


class Replay:
    """Context manager installing a FrameSource, an input recorder and a
    virtual clock."""

    def __init__(self, source, scratch_dir=None):
        self.source = source if isinstance(source, FrameSource) else FrameSource(source)
        self.inputs = []               # {"kind", "args", "t"}
        self.logs = []
        self._elapsed = 0.0            # virtual seconds since the start
        self._t0 = 0.0
        self._scratch = scratch_dir
        self._tmp = None
        self._saved_temp = None
        self._time_patch = None

    # -- virtual clock ----------------------------------------------------
    @property
    def now(self):
        return self._t0 + self._elapsed

    @property
    def clock(self):
        """Virtual seconds since the start of the replay."""
        return self._elapsed

    def advance_to(self, ts):
        self._elapsed = max(self._elapsed, float(ts) - self._t0)

    # -- callables for feature functions ---------------------------------
    def screen(self):
        return self.source.next(color=True)

    def gray_screen(self):
        return self.source.next(color=False)

    def tap(self, x, y, *_a, **_k):
        self.inputs.append({"kind": "tap", "args": [int(x), int(y)], "t": self.clock})
        return True

    def hold(self, x, y, ms):
        self.inputs.append({"kind": "hold", "args": [int(x), int(y), int(ms)], "t": self.clock})
        return True

    def sleep(self, seconds):
        self._elapsed += max(0.0, float(seconds))

    def log(self, msg):
        self.logs.append(str(msg))

    @property
    def taps(self):
        """(x, y) of tap/hold inputs, including taps sent through core/tapper."""
        out = []
        for e in self.inputs:
            if e["kind"] in ("tap", "hold", "passive_tap"):
                out.append(tuple(e["args"][:2]))
            elif e["kind"] == "input" and e["args"][:1] in (["tap"], ["swipe"]):
                out.append((int(e["args"][1]), int(e["args"][2])))
        return out

    # -- seams in core/ ------------------------------------------------------
    def _sink(self, kind, args):
        self.inputs.append({"kind": kind, "args": list(args), "t": self.clock})

    def __enter__(self):
        from core import screen_cache, tapper
        if bot_running():
            raise RuntimeError("replay refused: the bot runs in this process (the seams are process-wide)")
        if not _active_lock.acquire(blocking=False):
            raise RuntimeError("replay refused: another replay is active")
        try:
            if self._scratch is None:
                self._tmp = tempfile.TemporaryDirectory(prefix="replay_")
                self._scratch = self._tmp.name
            self._t0 = self.source.first_time() or time.time()
            self._elapsed = 0.0
            self.source.clock = self
            self._saved_temp = s.TEMP_DIR
            s.TEMP_DIR = Path(self._scratch)
            screen_cache.set_frame_source(self.source)
            tapper.set_input_sink(self._sink)
            self._time_patch = mock.patch("time.time", lambda: self.now)
            self._time_patch.start()
        except BaseException:
            self._restore()
            raise
        return self

    def _restore(self):
        from core import screen_cache, tapper
        try:
            if self._time_patch is not None:
                self._time_patch.stop()
                self._time_patch = None
            screen_cache.set_frame_source(None)
            tapper.set_input_sink(None)
            if self._saved_temp is not None:
                s.TEMP_DIR = self._saved_temp
            self.source.clock = None
            if self._tmp is not None:
                self._tmp.cleanup()
                self._tmp = None
        finally:
            _active_lock.release()

    def __exit__(self, *exc):
        self._restore()
        return False


def run(func, source, *args, pass_io=True, with_hold=False, scratch_dir=None, **kwargs):
    """Run `func` against `source`. With pass_io the replay's
    (screen, tap, sleep, log) are passed first; with_hold adds hold=. Returns
    a dict with result, inputs, taps, logs, frames used and skipped, virtual
    seconds and whether the frames ran out."""
    with Replay(source, scratch_dir) as rp:
        exhausted = False
        try:
            io = (rp.screen, rp.tap, rp.sleep, rp.log) if pass_io else ()
            if with_hold:
                kwargs["hold"] = rp.hold
            result = func(*io, *args, **kwargs)
        except FramesExhausted as exc:
            result, exhausted = f"frames exhausted: {exc}", True
        return {"result": result, "inputs": rp.inputs, "taps": rp.taps, "logs": rp.logs,
                "frames_used": list(rp.source.used), "frames_skipped": rp.source.skipped,
                "virtual_s": rp.clock, "exhausted": exhausted}
