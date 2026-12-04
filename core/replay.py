"""Replay seam: run feature code against saved frames, inputs recorded not sent.

Experiment (docs/DEVELOPMENT_NOTES.md, "Flight recorder & replay").

FrameSource yields saved frames in order (an incident bundle, a directory of
PNGs or a list of files/arrays). Replay installs it as the frame source of
core/screen_cache (get_screen / capture_screen return the next frame,
get_cached_screen the current one) and an input sink in core/tapper (tap,
send_input, path and passive_tap record and never reach ADB), points
settings.TEMP_DIR at a scratch directory, and offers screen/tap/sleep/log/hold
callables for functions that take them (features/floors.grainbow_mark,
manage_autofire, targets.tick ...). sleep() advances a virtual clock only.

When the frames run out the next screen() raises FramesExhausted; run()
catches it and reports the taps made so far.
"""
import glob
import json
import os
import tempfile
import threading
from pathlib import Path

import cv2
import numpy as np

import config.settings as s

_active_lock = threading.Lock()


class FramesExhausted(Exception):
    """The replay ran out of frames."""


class FrameSource:
    def __init__(self, frames, loop_last=False):
        """`frames`: PNG paths and/or BGR/gray arrays, in replay order.
        `loop_last`: keep returning the last frame instead of raising."""
        self._frames = list(frames)
        self._pos = 0
        self._current = None
        self.loop_last = loop_last
        self.used = []                 # labels of the frames handed out

    @classmethod
    def from_path(cls, path, slot=None, loop_last=False):
        """An incident bundle (manifest.json order, optional `slot` filter),
        a directory of PNGs (name order) or one PNG file."""
        p = Path(path)
        if p.is_file():
            return cls([str(p)], loop_last)
        manifest = p / "manifest.json"
        if manifest.is_file():
            data = json.loads(manifest.read_text(encoding="utf-8"))
            files = [str(p / f["file"]) for f in data.get("frames", [])
                     if slot is None or f.get("slot") == slot]
            return cls(files, loop_last)
        pattern = "*.png" if slot is None else f"*{slot}*.png"
        return cls(sorted(glob.glob(str(p / pattern))), loop_last)

    def __len__(self):
        return len(self._frames)

    def _load(self, item):
        if isinstance(item, np.ndarray):
            return item, "<array>"
        img = cv2.imread(str(item), cv2.IMREAD_COLOR)
        if img is None:
            raise FramesExhausted(f"unreadable frame {item}")
        return img, os.path.basename(str(item))

    def next(self, color=True):
        if self._pos >= len(self._frames):
            if self.loop_last and self._current is not None:
                return self._as(self._current, color)
            raise FramesExhausted(f"no frame after {self._pos}")
        self._current, label = self._load(self._frames[self._pos])
        self._pos += 1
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


class Replay:
    """Context manager installing a FrameSource and an input recorder."""

    def __init__(self, source, scratch_dir=None):
        self.source = source if isinstance(source, FrameSource) else FrameSource(source)
        self.inputs = []               # {"kind", "args", "t"}
        self.logs = []
        self.clock = 0.0               # virtual seconds slept
        self._scratch = scratch_dir
        self._tmp = None
        self._saved_temp = None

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
        self.clock += max(0.0, float(seconds))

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
        _active_lock.acquire()
        if self._scratch is None:
            self._tmp = tempfile.TemporaryDirectory(prefix="replay_")
            self._scratch = self._tmp.name
        self._saved_temp = s.TEMP_DIR
        s.TEMP_DIR = Path(self._scratch)
        screen_cache.set_frame_source(self.source)
        tapper.set_input_sink(self._sink)
        return self

    def __exit__(self, *exc):
        from core import screen_cache, tapper
        try:
            screen_cache.set_frame_source(None)
            tapper.set_input_sink(None)
            s.TEMP_DIR = self._saved_temp
            if self._tmp is not None:
                self._tmp.cleanup()
        finally:
            _active_lock.release()
        return False


def run(func, source, *args, pass_io=True, with_hold=False, scratch_dir=None, **kwargs):
    """Run `func` against `source`. With pass_io the replay's
    (screen, tap, sleep, log) are passed first; with_hold adds hold=. Returns a dict with
    result, inputs, taps, logs, frames used, virtual seconds and whether
    the frames ran out."""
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
                "frames_used": list(rp.source.used), "virtual_s": rp.clock, "exhausted": exhausted}
