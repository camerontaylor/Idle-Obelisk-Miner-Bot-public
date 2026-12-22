"""Capture/cache regression tests using real PNGs, fake ADB and temporary files.

No emulator connection, bot startup or game input is performed.
"""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import Mock, patch

import config
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_SHARED_GRAY_LUT = []


def shared_gray_lut(cache):
    """The sRGB gray table (built once for the whole test run, ~0.4 s)."""
    if not _SHARED_GRAY_LUT:
        _SHARED_GRAY_LUT.append(cache._build_gray_lut())
    return _SHARED_GRAY_LUT[0]


def png(value=80):
    image = np.full((8, 12, 3), value, dtype=np.uint8)
    image[0, 0] = (10, 40, 200)
    ok, data = cv2.imencode(".png", image)
    assert ok
    return data.tobytes()


class CaptureTests(unittest.TestCase):
    def setUp(self):
        # Use the workspace: Windows sandbox temp permits writes but can deny
        # atomic rename, which is the operation these tests must exercise.
        (ROOT / "temp").mkdir(exist_ok=True)
        self.folder = tempfile.TemporaryDirectory(prefix="screenshot-tests-", dir=ROOT / "temp")
        self.addCleanup(self.folder.cleanup)
        self.settings = types.ModuleType("config.settings")
        self.settings.BASE_DIR = Path(self.folder.name)
        self.settings.REMOTE_SCREEN = "/sdcard/__scr.png"
        self.settings.LOCAL_SCREEN = str(Path(self.folder.name) / "legacy.png")
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 2
        self.settings.SCREENSHOT_RETRY_DELAY_S = 0
        self.settings.SCREENSHOT_LOG_LEVEL = "TXT"
        self.settings.SCREENSHOT_LOG_CACHE_HITS = False
        self.settings.SCREENSHOT_CAPTURE_METHOD = "pull"   # these tests cover the pull pipeline
        self.device = "emulator-A"
        self.remote = {}
        self.guard = threading.Lock()
        self.pull_hook = None
        self.capture_hook = None
        self.cleanup_hook = None
        self.payload = png()
        self.log = Mock()
        adb_stub = types.ModuleType("core.adb_helper")
        adb_stub.adb = Mock(side_effect=self.fake_adb)
        adb_stub.get_active_device = lambda: self.device
        logger_stub = types.ModuleType("core.file_logger")
        logger_stub.bot_log = self.log
        with patch.dict(sys.modules, {"config.settings": self.settings,
                                      "core.adb_helper": adb_stub,
                                      "core.file_logger": logger_stub}), \
             patch.object(config, "settings", self.settings, create=True):
            self.cache = load("screen_cache_under_test", "core/screen_cache.py")
        self.adb = adb_stub.adb

    def fake_adb(self, *args, device=None, log_fn=None, binary=False):
        if args == ("exec-out", "screencap", "-p"):
            self.assertTrue(binary)
            if self.capture_hook:
                self.capture_hook(args, device)
            return self.payload
        if args[:3] == ("shell", "screencap", "-p"):
            with self.guard:
                self.remote[(device, args[3])] = self.payload
            if self.capture_hook:
                self.capture_hook(args, device)
        elif args[0] == "pull":
            with self.guard:
                data = self.remote[(device, args[1])]
            if self.pull_hook:
                return self.pull_hook(args, device, data)
            Path(args[2]).write_bytes(data)
        elif args[:3] == ("shell", "rm", "-f"):
            if self.cleanup_hook:
                self.cleanup_hook(args, device)
            with self.guard:
                self.remote.pop((device, args[3]), None)
        else:
            raise AssertionError((args, device))
        return ""

    def test_exec_out_capture_is_one_call_without_remote_file(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "exec_out"
        gray, w, h = self.cache.get_screen("game_scr", force=True)
        self.assertEqual((w, h), (12, 8))
        self.assertEqual([c.args for c in self.adb.call_args_list], [("exec-out", "screencap", "-p")])
        self.assertEqual(Path(self.cache.screen_path("game_scr")).read_bytes(), self.payload)
        self.assertFalse(list(Path(self.folder.name).rglob("*.part")))
        self.assertIn("method=exec_out", self.messages())

    def test_exec_out_failure_retries_with_pull_and_stays_on_pull(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "exec_out"
        def fail_exec_out(args, device):
            if args[0] == "exec-out":
                raise RuntimeError("exec-out unsupported")
        self.capture_hook = fail_exec_out
        gray, w, h = self.cache.get_screen("game_scr", force=True)
        self.assertEqual((w, h), (12, 8))                      # attempt 2 used pull: a new capture
        kinds = [c.args[0] if c.args[0] != "shell" else c.args[1] for c in self.adb.call_args_list]
        self.assertEqual(kinds, ["exec-out", "screencap", "pull", "rm"])
        self.assertIn("using screencap + pull", self.messages())
        self.adb.reset_mock()
        self.cache.get_screen("game_scr", force=True)
        self.assertEqual(self.adb.call_args_list[0].args[:2], ("shell", "screencap"))

    def test_invalid_exec_out_png_never_replaces_the_cache(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "exec_out"
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 1
        old = self.write_cache("game_scr", age=100)
        self.payload = b"not a png"
        img, w, h = self.cache.get_screen("game_scr", force=True)
        self.assertIsNone(img)
        self.assertEqual(old.read_bytes(), png())

    def write_cache(self, slot, data=None, age=0):
        path = Path(self.cache.screen_path(slot))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.payload if data is None else data)
        timestamp = time.time() - age
        os.utime(path, (timestamp, timestamp))
        return path

    def messages(self):
        return "\n".join(call.args[0] for call in self.log.call_args_list)

    def grpc_client(self, frame=None, error=None):
        client = Mock()
        if error is not None:
            client.screenshot.side_effect = error
        else:
            client.screenshot.return_value = frame if frame is not None else self.grpc_frame()
        self.cache.emu_grpc = types.SimpleNamespace(
            get_client=Mock(return_value=client), disable=Mock(), retry_in=Mock(return_value=120.0),
            disabled_reason=Mock(return_value="off"), try_recover=Mock(return_value=False),
            confirm=Mock())
        self.cache._grpc_last_audit = {self.device: time.monotonic()}   # the adb audit is not due
        if self.cache._gray_lut is None:
            self.cache._gray_lut = shared_gray_lut(self.cache)
        self.cache.flight_recorder = Mock()
        self.addCleanup(self.cache.flush_publications)
        return client

    def gate_encode(self):
        """Hold the publisher's PNG encode until the returned event is set."""
        release = threading.Event()
        started = threading.Event()
        encode = self.cache.encode_png_srgb

        def gated(img):
            started.set()
            self.assertTrue(release.wait(5))
            return encode(img)
        self.cache.encode_png_srgb = gated
        self.addCleanup(release.set)
        return release, started

    @staticmethod
    def grpc_frame():
        frame = np.full((8, 12, 3), 80, dtype=np.uint8)
        frame[0, 0] = (10, 40, 200)
        return frame

    def test_grpc_capture_publishes_an_srgb_png_and_seeds_both_variants(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        client = self.grpc_client()
        gray, w, h = self.cache.get_screen("game_scr", force=True)
        self.assertEqual((w, h, gray.ndim), (12, 8, 2))
        self.cache.emu_grpc.get_client.assert_called_once_with(self.device)
        client.screenshot.assert_called_once()
        self.adb.assert_not_called()
        self.assertTrue(self.cache.flush_publications())
        data = Path(self.cache.screen_path("game_scr")).read_bytes()
        self.assertEqual(data[33:46], b"\x00\x00\x00\x01sRGB\x00\xae\xce\x1c\xe9")
        self.assertEqual(gray.tolist(), self.cache._decode(data, False).tolist())
        self.cache._decode = Mock(side_effect=AssertionError("seeded variants need no decode"))
        color, _, _ = self.cache.get_cached_screen("game_scr", color=True)
        self.assertEqual(color[0, 0].tolist(), [10, 40, 200])
        self.assertEqual(color.tolist(), cv2.imdecode(np.frombuffer(data, np.uint8),
                                                      cv2.IMREAD_COLOR).tolist())
        self.assertEqual(self.cache.get_cached_screen("game_scr")[0].tolist(), gray.tolist())
        self.assertIn("method=grpc", self.messages())
        self.cache.flight_recorder.note_frame.assert_called_once()
        args, kwargs = self.cache.flight_recorder.note_frame.call_args
        self.assertEqual((args[0], args[1], args[2], args[3]), ("game_scr", data, 12, 8))
        self.assertEqual(kwargs["thread"], threading.current_thread().name)

    def test_grpc_frame_returns_before_its_png_and_reads_serve_it_meanwhile(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.grpc_client()
        old = self.write_cache("game_scr", age=1)
        release, started = self.gate_encode()
        before = time.time()
        gray, _, _ = self.cache.get_screen("game_scr", force=True)
        self.assertTrue(started.wait(5))                         # the encode runs after the return
        self.assertEqual(old.read_bytes(), self.payload)         # the file is not replaced yet
        self.assertGreaterEqual(self.cache.slot_time("game_scr"), before)
        pending, _, _ = self.cache.get_cached_screen("game_scr")
        self.assertEqual(pending.tolist(), gray.tolist())
        color, _, _ = self.cache.get_cached_screen("game_scr", color=True)
        self.assertEqual(color.tolist(), self.grpc_frame().tolist())
        _, _, _, slot, _ = self.cache.get_latest_cached_screen(["other_scr", "game_scr"], 5.0)
        self.assertEqual(slot, "game_scr")
        gray[:] = 0                                              # the caller owns its copy
        self.assertNotEqual(self.cache.get_cached_screen("game_scr")[0].tolist(), gray.tolist())
        wall = self.cache.slot_time("game_scr")
        release.set()
        self.assertTrue(self.cache.flush_publications())
        published = Path(self.cache.screen_path("game_scr"))
        self.assertNotEqual(published.read_bytes(), self.payload)
        self.assertAlmostEqual(published.stat().st_mtime, wall, delta=0.01)   # age from the capture
        self.assertEqual(self.cache._pending, {})
        self.assertFalse(list(Path(self.folder.name).rglob("*.part")))

    def test_a_pending_frame_older_than_max_age_is_not_served(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.grpc_client()
        self.write_cache("game_scr", age=0)                      # fresh, but older than the frame
        release, _ = self.gate_encode()
        self.cache.get_screen("game_scr", force=True)
        time.sleep(0.05)
        img, _, _ = self.cache.get_cached_screen("game_scr", max_age=0.01)
        self.assertIsNone(img)
        release.set()

    def test_an_adb_capture_after_a_queued_grpc_frame_keeps_the_file(self):
        # The audit (or an adb fallback) publishes while the gRPC frame of the
        # same slot is still queued: the older gRPC PNG must not replace it.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.grpc_client()
        release, started = self.gate_encode()
        self.cache.get_screen("game_scr", force=True)            # gRPC, queued
        self.assertTrue(started.wait(5))
        self.cache._grpc_last_audit = {}
        adb_gray, _, _ = self.cache.get_screen("game_scr", force=True)   # the audit, published now
        self.assertEqual(Path(self.cache.screen_path("game_scr")).read_bytes(), self.payload)
        self.assertEqual(self.cache.get_cached_screen("game_scr")[0].tolist(), adb_gray.tolist())
        release.set()
        self.assertTrue(self.cache.flush_publications())
        self.assertEqual(Path(self.cache.screen_path("game_scr")).read_bytes(), self.payload)
        calls = self.cache.flight_recorder.note_frame.call_args_list
        self.assertEqual([sorted(c.kwargs) for c in calls],        # adb frame, then the gRPC frame:
                         [[], ["at", "thread"]])                  # the recorder keeps both

    def test_a_newer_grpc_frame_wins_over_an_older_queued_one(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        client = self.grpc_client()
        release, started = self.gate_encode()
        self.cache.get_screen("game_scr", force=True)
        self.assertTrue(started.wait(5))
        newer = self.grpc_frame()
        newer[:] = 200
        client.screenshot.return_value = newer
        self.cache.get_screen("game_scr", force=True)
        release.set()
        self.assertTrue(self.cache.flush_publications())
        data = Path(self.cache.screen_path("game_scr")).read_bytes()
        self.assertEqual(cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR).tolist(),
                         newer.tolist())
        self.assertEqual(self.cache.flight_recorder.note_frame.call_count, 2)

    def test_a_dropped_pending_frame_does_not_hide_a_newer_published_slot(self):
        # CodeRabbit queue: slot A was ranked by a pending frame that was
        # dropped before the read; A's file is older than B's, so B wins.
        self.write_cache("a_scr", age=3)
        self.write_cache("b_scr", data=png(150), age=1)
        a_path = self.cache._key(self.cache.screen_path("a_scr"))
        self.cache._pending_wall = lambda path: time.time() if self.cache._key(path) == a_path else None
        img, _, _, slot, age = self.cache.get_latest_cached_screen(["a_scr", "b_scr"], 10.0)
        self.assertEqual(slot, "b_scr")
        self.assertLess(age, 2)

    def test_a_slightly_older_file_does_not_end_the_search_for_a_newer_slot(self):
        # A ranked pending frame was dropped; its file is 30 ms older than the
        # rank (inside the 50 ms clock tolerance), and slot B holds a newer frame.
        a = self.write_cache("a_scr")
        b = self.write_cache("b_scr", data=png(150))
        base = time.time()                                       # one clock reading for every time
        os.utime(a, (base - 0.04, base - 0.04))
        os.utime(b, (base - 0.02, base - 0.02))
        a_path = self.cache._key(self.cache.screen_path("a_scr"))
        ranked = base - 0.01                                     # A's dropped pending frame: newest,
                                                                 # 30 ms after A's file, after B's
        self.cache._pending_wall = lambda path: ranked if self.cache._key(path) == a_path else None
        self.assertEqual([slot for _, slot in self.cache._ranked_slots(["a_scr", "b_scr"])],
                         ["a_scr", "b_scr"])                     # A is read first, finds its older file
        _, _, _, slot, _ = self.cache.get_latest_cached_screen(["a_scr", "b_scr"], 10.0)
        self.assertEqual(slot, "b_scr")

    def test_a_slow_decode_does_not_make_an_older_frame_look_newer(self):
        # CodeRabbit queue: capture times come with the read, not now - age
        # after decoding (a 50 ms decode once made A look newer than B).
        a = self.write_cache("a_scr")
        b = self.write_cache("b_scr", data=png(150))
        base = time.time()                                       # one clock reading for every time
        os.utime(a, (base - 0.04, base - 0.04))
        os.utime(b, (base - 0.02, base - 0.02))
        a_path = self.cache._key(self.cache.screen_path("a_scr"))
        ranked = base                                            # A ranked by a dropped pending frame
        self.cache._pending_wall = lambda path: ranked if self.cache._key(path) == a_path else None
        decode = self.cache._decode

        def slow(data, color=False):
            time.sleep(0.05)
            return decode(data, color)
        self.cache._decode = slow
        _, _, _, slot, _ = self.cache.get_latest_cached_screen(["a_scr", "b_scr"], 10.0)
        self.assertEqual(slot, "b_scr")
        self.assertLess(a.stat().st_mtime, ranked)

    def test_the_capture_time_is_taken_when_the_frame_arrives(self):
        # CodeRabbit queue: not after the gray conversion or the checks.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.grpc_client()
        to_gray = self.cache.srgb_gray

        def slow(bgr):
            time.sleep(0.05)
            return to_gray(bgr)
        self.cache.srgb_gray = slow
        release, _ = self.gate_encode()
        self.cache.get_screen("game_scr", force=True)
        done = time.time()
        self.assertLess(self.cache.slot_time("game_scr"), done - 0.04)
        release.set()

    def test_a_busy_slot_does_not_hold_up_the_other_slots(self):
        # CodeRabbit queue: a capture holding slot A's path lock (an adb audit
        # takes ~0.2 s) must not block slot B's deferred write behind it.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.grpc_client()
        release, started = self.gate_encode()
        self.cache.get_screen("a_scr", force=True)              # A's encode is held
        self.assertTrue(started.wait(5))
        holding, let_go = threading.Event(), threading.Event()

        def hold_a():
            with self.cache._path_lock(self.cache.screen_path("a_scr")):
                holding.set()
                let_go.wait(5)
        holder = threading.Thread(target=hold_a)
        holder.start()
        self.addCleanup(holder.join)
        self.addCleanup(let_go.set)
        self.assertTrue(holding.wait(5))
        self.cache.get_screen("b_scr", force=True)
        release.set()
        b, a = Path(self.cache.screen_path("b_scr")), Path(self.cache.screen_path("a_scr"))
        deadline = time.time() + 3
        while not b.exists() and time.time() < deadline:
            time.sleep(0.01)
        self.assertTrue(b.exists())                              # B written while A is busy
        self.assertFalse(a.exists())
        let_go.set()
        self.assertTrue(self.cache.flush_publications())
        self.assertTrue(a.exists())                              # then A
        self.assertEqual(self.cache.flight_recorder.note_frame.call_count, 2)   # each recorded once

    def test_an_incident_bundle_waits_for_queued_frames(self):
        # CodeRabbit queue: a frame still waiting for its PNG must reach the
        # recorder before dump_incident copies the ring.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.grpc_client()
        release, started = self.gate_encode()
        self.cache.get_screen("game_scr", force=True)
        self.assertTrue(started.wait(5))
        threading.Timer(0.1, release.set).start()
        self.cache._flush_for_incident()
        self.cache.flight_recorder.note_frame.assert_called_once()

    def test_dump_incident_bundles_what_the_hook_recorded(self):
        # The hook runs before the copy: a frame it records is in the bundle.
        from core import flight_recorder as fr
        settings = types.SimpleNamespace(FLIGHT_RECORDER_ENABLED=True, FLIGHT_RECORDER_SECONDS=90.0,
                                         FLIGHT_RECORDER_MAX_FRAMES=120, FLIGHT_RECORDER_MAX_MB=24.0)
        written = []
        with patch.object(fr, "s", settings), \
                patch.object(fr, "_before_dump", lambda: fr.note_frame("queued_scr", b"png")), \
                patch.object(fr, "incidents_dir", return_value=self.folder.name), \
                patch.object(fr, "_write_bundle", lambda *args: written.append(args)):
            fr.clear()
            self.addCleanup(fr.clear)
            fr.dump_incident("test", wait=True)
        self.assertEqual([f[1] for f in written[0][2]], ["queued_scr"])     # frames argument

    def test_a_failed_synchronous_rename_keeps_the_pending_frame(self):
        # The sequence number is taken after the rename succeeds.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 1
        self.grpc_client()
        release, started = self.gate_encode()
        self.cache.get_screen("game_scr", force=True)            # pending gRPC frame
        self.assertTrue(started.wait(5))
        self.cache._grpc_last_audit = {}                         # the audit goes over exec_out
        real_replace = self.cache.os.replace

        def failing_replace(src, dst):
            raise OSError("rename failed")
        with patch.object(self.cache.os, "replace", failing_replace):
            img, _, _ = self.cache.get_screen("game_scr", force=True)
        self.assertIsNone(img)
        self.assertIn(self.cache._key(self.cache.screen_path("game_scr")), self.cache._pending)
        release.set()
        self.assertTrue(self.cache.flush_publications())
        self.assertTrue(Path(self.cache.screen_path("game_scr")).exists())  # the pending frame lands
        self.assertIs(self.cache.os.replace, real_replace)

    def hold_path_locks(self, *slots):
        """Hold the path locks of `slots` on another thread until the
        returned event is set (a capture of those slots in progress)."""
        holding, let_go = threading.Event(), threading.Event()

        def hold():
            locks = [self.cache._path_lock(self.cache.screen_path(s)) for s in slots]
            for lock in locks:
                lock.acquire()
            holding.set()
            let_go.wait(5)
            for lock in reversed(locks):
                lock.release()
        holder = threading.Thread(target=hold)
        holder.start()
        self.addCleanup(holder.join)
        self.addCleanup(let_go.set)
        self.assertTrue(holding.wait(5))
        return let_go

    def test_every_queued_slot_busy_waits_instead_of_spinning(self):
        # DeepSeek P3 on #30: two queued frames, both slots busy.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.grpc_client()
        self.cache.PUBLISH_BUSY_RETRY_S = 0.02
        release, started = self.gate_encode()
        self.cache.get_screen("a_scr", force=True)
        self.assertTrue(started.wait(5))
        self.cache.get_screen("b_scr", force=True)
        let_go = self.hold_path_locks("a_scr", "b_scr")
        attempts = []                                            # monotonic time of each attempt
        publish = self.cache._publish_deferred
        self.cache._publish_deferred = lambda frame: attempts.append(time.monotonic()) or publish(frame)
        release.set()
        started_at = time.monotonic()                            # after the release: a stall before
        time.sleep(0.3)                                          # it cannot empty the window
        in_window = [a for a in attempts if a - started_at <= 0.3]   # a late wake-up adds no count
        self.assertLess(len(in_window), 60)                      # ~2 per 20 ms pass, not thousands
        let_go.set()
        self.assertTrue(self.cache.flush_publications())
        self.assertTrue(Path(self.cache.screen_path("a_scr")).exists())
        self.assertTrue(Path(self.cache.screen_path("b_scr")).exists())

    def test_a_requeued_busy_frame_keeps_the_backlog_cap(self):
        # DeepSeek P3 on #30: the requeue drops (and logs) the oldest queued frame.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.grpc_client()
        self.cache.PUBLISH_BACKLOG_MAX = 1
        release, started = self.gate_encode()
        self.cache.get_screen("a_scr", force=True)              # taken by the worker, encode held
        self.assertTrue(started.wait(5))
        self.cache.get_screen("b_scr", force=True)              # queued: the backlog is full
        let_go = self.hold_path_locks("a_scr")
        release.set()                                            # A busy -> requeued -> B dropped
        b_key = self.cache._key(self.cache.screen_path("b_scr"))
        deadline = time.time() + 3
        # The worker logs the drop, then removes B's pending entry: wait for both.
        while (("backlog full" not in self.messages() or b_key in self.cache._pending)
               and time.time() < deadline):
            time.sleep(0.01)
        self.assertIn("slot=b_scr phase=deferred_publish backlog full (1)", self.messages())
        self.assertNotIn(b_key, self.cache._pending)
        let_go.set()
        self.assertTrue(self.cache.flush_publications())
        self.assertTrue(Path(self.cache.screen_path("a_scr")).exists())

    def test_a_publisher_that_cannot_start_takes_its_frame_back(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 1
        self.grpc_client()

        class NoThread:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                raise RuntimeError("can't start new thread")
        real = self.cache.threading
        self.cache.threading = types.SimpleNamespace(Thread=NoThread, current_thread=real.current_thread,
                                                     Lock=real.Lock, RLock=real.RLock)
        img, _, _ = self.cache.get_screen("game_scr", force=True)
        self.assertIsNone(img)
        self.assertEqual((self.cache._pending, list(self.cache._publish_queue), self.cache._publisher),
                         ({}, [], None))
        started = time.monotonic()
        self.assertTrue(self.cache.flush_publications(timeout=5.0))   # nothing left to wait for
        self.assertLess(time.monotonic() - started, 1.0)
        self.cache.threading = real                              # a later capture starts one
        img, _, _ = self.cache.get_screen("game_scr", force=True)
        self.assertIsNotNone(img)
        self.assertTrue(self.cache.flush_publications())
        self.assertTrue(Path(self.cache.screen_path("game_scr")).exists())

    def test_without_the_gray_table_grpc_frames_publish_before_the_return(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.grpc_client()
        self.cache._gray_lut = False                             # the table build failed
        gray, _, _ = self.cache.get_screen("game_scr", force=True)
        data = Path(self.cache.screen_path("game_scr")).read_bytes()   # no flush needed
        self.assertEqual(gray.tolist(), self.cache._decode(data, False).tolist())
        self.assertEqual(self.cache._pending, {})

    def test_srgb_gray_matches_screencap_gray_on_recorded_frames(self):
        # The table is libpng's own conversion: equal to the gray of the
        # original screencap PNG (which carries the sRGB chunk) on every pixel.
        self.cache._gray_lut = shared_gray_lut(self.cache)
        for name in ("metrics/stats_pages_1.png", "metrics/contracts_exp_gain_6_6.png"):
            with self.subTest(frame=name):
                original = (ROOT / "tests" / "data" / name).read_bytes()
                color = cv2.imdecode(np.frombuffer(original, np.uint8), cv2.IMREAD_COLOR)
                gray = cv2.imdecode(np.frombuffer(original, np.uint8), cv2.IMREAD_GRAYSCALE)
                self.assertEqual(self.cache.srgb_gray(color).tolist(), gray.tolist())
        rng = np.random.default_rng(7)
        noise = rng.integers(0, 256, size=(64, 96, 3), dtype=np.uint8)
        expected = self.cache._decode(self.cache.encode_png_srgb(noise), False)
        self.assertEqual(self.cache.srgb_gray(noise).tolist(), expected.tolist())

    def test_srgb_png_of_a_recorded_frame_decodes_to_the_same_gray(self):
        # docs/GRPC_MODE.md "Frame parity": screencap PNGs (RGBA + sRGB chunk)
        # decode to linear-light gray; the gRPC PNG must give the same gray.
        for name in ("metrics/stats_pages_1.png", "metrics/contracts_exp_gain_6_6.png"):
            with self.subTest(frame=name):
                original = (ROOT / "tests" / "data" / name).read_bytes()
                self.assertIn(b"sRGB", original[:200])
                color = cv2.imdecode(np.frombuffer(original, np.uint8), cv2.IMREAD_COLOR)
                gray = cv2.imdecode(np.frombuffer(original, np.uint8), cv2.IMREAD_GRAYSCALE)
                encoded = self.cache.encode_png_srgb(color)
                self.assertEqual(self.cache._decode(encoded, False).tolist(), gray.tolist())
                self.assertEqual(self.cache._decode(encoded, True).tolist(), color.tolist())
                self.assertFalse(np.array_equal(cv2.cvtColor(color, cv2.COLOR_BGR2GRAY), gray))

    def test_grpc_failure_switches_to_exec_out_with_a_full_new_capture(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 1
        self.grpc_client(error=RuntimeError("heartbeat stalled"))
        gray, w, h = self.cache.get_screen("game_scr", force=True)
        self.assertEqual((w, h), (12, 8))                        # the extra adb attempt
        self.assertEqual([c.args for c in self.adb.call_args_list], [("exec-out", "screencap", "-p")])
        self.assertIn("gRPC capture failed -> using exec_out", self.messages())
        self.cache.emu_grpc.disable.assert_called_once()          # input follows to adb
        self.adb.reset_mock()
        self.cache.get_screen("game_scr", force=True)            # stays on exec_out
        self.assertEqual(self.adb.call_args.args, ("exec-out", "screencap", "-p"))

    def test_an_adb_audit_capture_runs_first_and_then_every_interval(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        client = self.grpc_client()
        self.cache._grpc_last_audit = {}
        self.cache.get_screen("game_scr", force=True)            # audit: exec_out
        self.assertEqual([c.args for c in self.adb.call_args_list], [("exec-out", "screencap", "-p")])
        self.assertIn("grpc_audit=1", self.messages())
        client.screenshot.assert_not_called()
        self.cache.get_screen("game_scr", force=True)            # then gRPC
        client.screenshot.assert_called_once()
        self.cache._grpc_last_audit[self.device] -= self.cache.GRPC_AUDIT_S
        self.cache.get_screen("game_scr", force=True)            # audit due again
        self.assertEqual(len(self.adb.call_args_list), 2)
        self.assertEqual(self.cache._capture_method(), "grpc")

    def test_captures_stay_on_adb_while_an_audit_runs_and_only_success_counts(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        client = self.grpc_client()
        self.cache._grpc_last_audit = {}
        self.cache._grpc_audit_pending.add(self.device)          # another slot's audit is running
        self.cache.get_screen("game_scr", force=True)
        client.screenshot.assert_not_called()
        self.assertIn("grpc_audit=pending", self.messages())
        self.assertEqual(self.cache._grpc_last_audit, {})        # a pending-route capture is no audit
        self.cache._grpc_audit_pending.clear()
        self.capture_hook = lambda args, device: (_ for _ in ()).throw(RuntimeError("x"))
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 1
        self.cache.get_screen("game_scr", force=True)            # the audit fails
        self.assertEqual(self.cache._grpc_last_audit, {})
        self.assertEqual(self.cache._grpc_audit_pending, set())

    def test_a_successful_audit_counts_from_its_start_not_its_cleanup(self):
        # A slow remote cleanup (pull method) must not push the next audit out.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.grpc_client()
        self.cache._grpc_last_audit = {}
        self.cache._exec_out_disabled = True                     # the audit goes over pull
        self.cache._exec_out_retry_at = float("inf")             # (its back-off still runs)
        clock = [1000.0]
        self.cache.time = types.SimpleNamespace(monotonic=lambda: clock[0], time=time.time,
                                                sleep=time.sleep)

        def slow_cleanup(args, device):
            clock[0] += 50.0                                     # cleanup takes 50 s
        self.cleanup_hook = slow_cleanup
        self.cache.get_screen("game_scr", force=True)
        self.assertIn("grpc_audit=1", self.messages())
        self.assertEqual(self.cache._grpc_last_audit[self.device], 1000.0)

    def test_an_audit_that_fails_at_pull_turns_grpc_capture_off(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 1
        client = self.grpc_client()
        self.cache._grpc_last_audit = {}
        self.cache._exec_out_failed()                            # the audit goes over pull
        self.pull_hook = lambda args, device, data: (_ for _ in ()).throw(RuntimeError("pull failed"))
        self.cache.get_screen("game_scr", force=True)
        self.assertIn("adb audit failed at pull", self.messages())
        self.assertTrue(self.cache._grpc_capture_disabled)
        client.screenshot.assert_not_called()
        self.cache.emu_grpc.disable.assert_called_once_with("gRPC capture gave up (pull)")

    def test_a_grpc_frame_in_flight_when_an_audit_fails_is_not_published(self):
        # CodeRabbit queue: another slot's audit turned gRPC off while this
        # frame was in flight; it retries over adb instead of publishing.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 1
        client = self.grpc_client()

        def frame_then_audit_fails():
            self.cache._grpc_capture_disabled = True
            return self.grpc_frame()
        client.screenshot.side_effect = frame_then_audit_fails
        gray, w, h = self.cache.get_screen("game_scr", force=True)
        self.assertEqual([c.args for c in self.adb.call_args_list], [("exec-out", "screencap", "-p")])
        self.assertEqual(Path(self.cache.screen_path("game_scr")).read_bytes(), self.payload)
        self.assertIn("phase=grpc_check failed", self.messages())

    def test_an_audit_cancelled_by_a_device_switch_keeps_grpc_on(self):
        # The active device changed during A's audit: a cancelled audit, not a
        # frozen guest. gRPC stays on and B gets its own audit next.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 1
        self.grpc_client()
        self.cache._grpc_last_audit = {}

        def switch(args, device):
            self.device = "emulator-B"
        self.capture_hook = switch
        img, _, _ = self.cache.get_screen("game_scr", force=True)
        self.assertIsNone(img)
        self.assertIn("adb audit cancelled", self.messages())
        self.assertFalse(self.cache._grpc_capture_disabled)
        self.assertEqual((self.cache._grpc_last_audit, self.cache._grpc_audit_pending), ({}, set()))
        self.capture_hook = None
        self.adb.reset_mock()
        self.cache.get_screen("game_scr", force=True)            # B's own first audit
        self.assertEqual([c.args for c in self.adb.call_args_list], [("exec-out", "screencap", "-p")])
        self.assertIn("emulator-B", self.cache._grpc_last_audit)

    def test_a_failed_adb_capture_while_an_audit_runs_turns_grpc_off(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 1
        client = self.grpc_client()
        self.cache._grpc_audit_pending.add(self.device)          # another slot's audit is running
        self.capture_hook = lambda args, device: (_ for _ in ()).throw(RuntimeError("timed out"))
        self.cache.get_screen("game_scr", force=True)
        self.assertTrue(self.cache._grpc_capture_disabled)
        self.assertIn("adb capture during an audit failed at capture", self.messages())
        self.assertEqual(self.cache._grpc_audit_pending, {self.device})   # still the audit's own
        client.screenshot.assert_not_called()

    def test_grpc_turned_off_after_the_device_check_still_stops_publication(self):
        # The off-check sits with the rename, after every other check.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 1
        self.grpc_client()
        calls = []

        def active_device():
            calls.append(1)
            if len(calls) == 2:                                  # the device check of the gRPC attempt
                self.cache._grpc_capture_disabled = True
            return self.device
        self.cache.get_active_device = active_device
        self.cache.get_screen("game_scr", force=True)
        self.assertIn("phase=grpc_check failed", self.messages())
        self.assertEqual(Path(self.cache.screen_path("game_scr")).read_bytes(), self.payload)

    def test_an_adb_reconnect_to_another_device_cancels_the_audit(self):
        # The capture itself fails (the pinned adb saw another emulator): a
        # cancelled audit as well, not a frozen guest.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 1
        self.grpc_client()
        self.cache._grpc_last_audit = {}

        def reconnect(args, device):
            self.device = "emulator-B"
            raise RuntimeError("reconnect selected another emulator")
        self.capture_hook = reconnect
        self.cache.get_screen("game_scr", force=True)
        self.assertIn("adb audit cancelled", self.messages())
        self.assertFalse(self.cache._grpc_capture_disabled)

    def test_each_device_gets_its_own_first_audit(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        client = self.grpc_client()                              # audit not due for emulator-A
        self.cache.get_screen("game_scr", force=True)
        client.screenshot.assert_called_once()
        self.device = "emulator-B"                               # reconnect to another device
        self.cache.get_screen("game_scr", force=True)
        self.assertEqual([c.args for c in self.adb.call_args_list], [("exec-out", "screencap", "-p")])
        client.screenshot.assert_called_once()                   # B's first capture was its audit

    def test_a_recovered_grpc_is_audited_over_adb_then_confirmed(self):
        # Owner 2026-12-22: gRPC comes back after a health check and one adb audit.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        client = self.grpc_client()
        self.cache._grpc_capture_disabled = True
        img, _, _ = self.cache.get_screen("game_scr", force=True)       # not due: adb
        self.assertIsNotNone(img)
        client.screenshot.assert_not_called()
        self.cache.emu_grpc.confirm.assert_not_called()
        self.assertTrue(self.cache._grpc_capture_disabled)
        self.cache.emu_grpc.try_recover.return_value = True
        img, _, _ = self.cache.get_screen("game_scr", force=True)       # due: the audit
        self.assertIsNotNone(img)
        client.screenshot.assert_not_called()                           # the audit went over adb
        self.assertFalse(self.cache._grpc_capture_disabled)
        self.cache.emu_grpc.confirm.assert_called_once()
        self.assertIn("gRPC confirmed back by the adb audit", self.messages())
        self.cache.get_screen("game_scr", force=True)
        client.screenshot.assert_called_once()                          # gRPC again

    def test_a_failed_recovery_audit_turns_grpc_off_again_unconfirmed(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        client = self.grpc_client()
        self.cache._grpc_capture_disabled = True
        self.cache.emu_grpc.try_recover.return_value = True
        self.capture_hook = lambda args, device: (_ for _ in ()).throw(RuntimeError("timed out"))
        self.cache.get_screen("game_scr", force=True)
        client.screenshot.assert_not_called()
        self.assertTrue(self.cache._grpc_capture_disabled)
        self.cache.emu_grpc.confirm.assert_not_called()
        self.cache.emu_grpc.disable.assert_called()

    def test_an_audit_older_than_the_recovery_does_not_confirm_it(self):
        # CodeRabbit, PR #135: only an audit that started after the recovery counts.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        client = self.grpc_client()
        self.cache._grpc_last_audit = {}
        self.cache._grpc_confirm_pending[self.device] = time.monotonic() + 3600
        self.cache.get_screen("game_scr", force=True)                  # the audit (adb)
        self.cache.emu_grpc.confirm.assert_not_called()
        self.assertNotIn(self.device, self.cache._grpc_last_audit)      # audits again next time
        client.screenshot.assert_not_called()

    def test_a_recovery_moves_to_a_new_device_after_its_audit_and_health_check(self):
        # crq, PR #135: a device change must not leave the confirmation behind.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.grpc_client()
        self.cache._grpc_confirm_pending["emulator-OLD"] = time.monotonic() - 1
        self.cache._grpc_last_audit = {}
        img, _, _ = self.cache.get_screen("game_scr", force=True)
        self.assertIsNotNone(img)
        self.cache.emu_grpc.get_client.assert_called_with(self.device)  # its own health check
        self.cache.emu_grpc.confirm.assert_called_once()
        self.assertEqual(self.cache._grpc_confirm_pending, {})

    def test_exec_out_is_retried_after_a_doubling_back_off(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "exec_out"
        self.assertEqual(self.cache._exec_out_failed(), self.cache.EXEC_OUT_RETRY_BASE_S)
        self.assertEqual(self.cache._capture_method(), "pull")
        self.cache._exec_out_retry_at = 0.0                           # the back-off passed
        self.assertEqual(self.cache._capture_method(), "exec_out")
        self.assertIn("exec-out capture: retrying", self.messages())
        self.assertEqual(self.cache._exec_out_failed(), 2 * self.cache.EXEC_OUT_RETRY_BASE_S)

    def test_a_lasting_fallback_warns_once_and_clears(self):
        # Owner 2026-12-22: "Watcher should warn on such regression too".
        from core import tapper
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.settings.INPUT_METHOD = "grpc"
        self.grpc_client()
        self.cache._grpc_capture_disabled = True
        with patch.object(tapper, "input_method", return_value="adb"):
            self.cache._backend_watch()
            st = self.cache.backend_status()
            self.assertEqual((st["capture_actual"], st["input_actual"], st["warn"]), ("exec_out", "adb", False))
            self.cache._backend_since -= self.cache.BACKEND_WARN_S
            self.cache._backend_watch()
            self.cache._backend_watch()
            self.assertEqual(self.messages().count("[BACKEND] WARNING"), 1)
            self.assertTrue(self.cache.backend_status()["warn"])
        self.cache._grpc_capture_disabled = False
        with patch.object(tapper, "input_method", return_value="grpc"):
            self.cache._backend_watch()
            self.assertIn("[BACKEND] recovered", self.messages())
            self.assertIsNone(self.cache.backend_status()["degraded_s"])

    def test_a_failed_audit_turns_grpc_capture_off(self):
        # A frozen guest: gRPC would still return the host's last frame.
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        client = self.grpc_client()
        self.cache._grpc_last_audit = {}
        self.capture_hook = lambda args, device: (_ for _ in ()).throw(RuntimeError("timed out"))
        img, _, _ = self.cache.get_screen("game_scr", force=True)
        self.assertIsNone(img)                                   # never a gRPC frame instead
        client.screenshot.assert_not_called()
        self.assertIn("adb audit", self.messages())
        self.assertIn("-> using pull until gRPC passes a health check", self.messages())
        self.assertEqual(self.cache._capture_method(), "pull")   # exec_out failed too

    def test_grpc_failure_never_returns_an_old_frame(self):
        self.settings.SCREENSHOT_CAPTURE_METHOD = "grpc"
        self.settings.SCREENSHOT_CAPTURE_ATTEMPTS = 1
        old = self.write_cache("game_scr", age=100)
        self.grpc_client(error=RuntimeError("UNAVAILABLE"))
        self.capture_hook = lambda args, device: (_ for _ in ()).throw(RuntimeError("adb down"))
        img, w, h = self.cache.get_screen("game_scr", force=True)
        self.assertIsNone(img)
        self.assertEqual(old.read_bytes(), png())

    def test_fresh_capture_is_full_color_png_with_gray_and_color_returns(self):
        gray, w, h = self.cache.get_screen("game_scr", force=True)
        self.assertEqual((w, h, gray.ndim), (12, 8, 2))
        color, _, _ = self.cache.get_screen("game_scr", color=True)
        self.assertEqual(color[0, 0].tolist(), [10, 40, 200])
        self.assertEqual(Path(self.cache.screen_path("game_scr")).read_bytes(), self.payload)
        calls = self.adb.call_args_list
        self.assertEqual(len(calls), 3)  # second call was cache-only
        remote = calls[0].args[3]
        self.assertIn("__obelisk_game_scr_", remote)
        self.assertEqual(calls[1].args[1], remote)
        self.assertEqual(calls[2].args[3], remote)
        self.assertNotEqual(calls[1].args[2], self.cache.screen_path("game_scr"))
        self.assertTrue(all(call.kwargs["device"] == "emulator-A" for call in calls))
        self.assertTrue(all(callable(call.kwargs["log_fn"]) for call in calls))
        self.assertFalse(self.remote)
        self.assertFalse(list(Path(self.folder.name).rglob("*.part")))
        for field in ("request=", "capture=", "device=emulator-A", "attempt=1/2", "thread=",
                      "phase=complete", "size=12x8", "bytes=", "elapsed="):
            self.assertIn(field, self.messages())

    def test_quiet_slot_success_is_not_logged(self):
        """The star stream captures ~2.4 frames/s; its successful captures stay out of bot.log."""
        slot = next(iter(self.cache.QUIET_SLOTS))
        img, w, h = self.cache.get_screen(slot, force=True)
        self.assertEqual((w, h), (12, 8))
        self.assertNotIn(f"slot={slot}", self.messages())
        self.cache.get_screen("game_scr", force=True)
        self.assertIn("slot=game_scr", self.messages())

    def test_retry_after_partial_pull_uses_new_capture_and_cleans_staging(self):
        pulls = []

        def pull(args, device, data):
            pulls.append(args)
            Path(args[2]).write_bytes(data[:20] if len(pulls) == 1 else data)
            if len(pulls) == 1:
                raise RuntimeError("simulated interrupted transfer")

        self.pull_hook = pull
        self.assertIsNotNone(self.cache.get_screen("lootbug_scr", force=True)[0])
        self.assertEqual(len(pulls), 2)
        self.assertNotEqual(pulls[0][1], pulls[1][1])
        self.assertIn("phase=pull failed", self.messages())
        self.assertIn("recovered=True", self.messages())
        self.assertFalse(self.remote)
        self.assertFalse(list(Path(self.folder.name).rglob("*.part")))

    def test_empty_truncated_and_invalid_pngs_never_replace_old_cache(self):
        for bad in (b"", b"not a PNG", self.payload[:-8],
                    b"\x89PNG\r\n\x1a\ninvalid\x00\x00\x00\x00IEND\xaeB`\x82"):
            with self.subTest(data=bad[:16]):
                path = self.write_cache("freebie_scr")
                old_mtime = path.stat().st_mtime_ns
                old = path.read_bytes()
                self.payload = bad
                self.assertEqual(self.cache.get_screen("freebie_scr", force=True), (None, 0, 0))
                self.assertEqual(path.read_bytes(), old)
                self.assertEqual(path.stat().st_mtime_ns, old_mtime)
                self.payload = png()
        self.assertIn("phase=decode failed", self.messages())
        self.assertIn("exhausted attempts=2", self.messages())
        self.assertFalse(self.remote)
        self.assertFalse(list(Path(self.folder.name).rglob("*.part")))

    def test_stale_cache_is_not_fallback_on_failure_and_cache_read_never_captures(self):
        path = self.write_cache("game_scr", age=60)
        self.assertEqual(self.cache.get_cached_screen("game_scr", max_age=15), (None, 0, 0))
        self.assertEqual(self.cache.get_cached_screen("missing"), (None, 0, 0))
        self.adb.assert_not_called()
        self.capture_hook = lambda *args: (_ for _ in ()).throw(RuntimeError("offline"))
        self.assertEqual(self.cache.get_screen("game_scr", max_age=15), (None, 0, 0))
        self.assertTrue(path.is_file())
        self.assertEqual(len([c for c in self.adb.call_args_list if c.args[1:2] == ("screencap",)]), 2)

    def test_corrupt_newest_slot_is_skipped_for_next_valid_fresh_slot(self):
        self.write_cache("valid", age=2)
        self.write_cache("stale", age=90)
        self.write_cache("broken", b"broken", age=1)
        result = self.cache.get_latest_cached_screen(["broken", "valid", "stale", "missing"], 15)
        self.assertEqual(result[3], "valid")
        self.assertEqual(result[1:3], (12, 8))
        self.adb.assert_not_called()
        self.assertIn("slot=broken phase=cache_read failed", self.messages())

    def test_small_future_mtime_remains_readable_by_cache_and_viewer(self):
        path = self.write_cache("game_scr")
        now = 1700000000.0
        for lead in (0.000001, 0.005, 0.04):
            with self.subTest(lead=lead):
                os.utime(path, (now + lead, now + lead))
                with patch.object(self.cache, "time", types.SimpleNamespace(time=lambda: now)):
                    result = self.cache.get_latest_cached_screen(["game_scr"], max_age=5)
                    self.assertIsNotNone(result[0])
                    self.assertEqual(result[3:], ("game_scr", 0.0))
                    self.assertEqual(self.cache.latest_cached_png(["game_scr.png"]),
                                     (self.payload, "game_scr.png"))
        self.adb.assert_not_called()

    def test_timestamp_tolerance_does_not_accept_far_future_or_expired_frames(self):
        path = self.write_cache("game_scr")
        now = 1700000000.0
        for offset, max_age in ((0.25, 5), (-5, 5), (-5.01, 5), (0.005, 0)):
            with self.subTest(offset=offset, max_age=max_age):
                os.utime(path, (now + offset, now + offset))
                with patch.object(self.cache, "time", types.SimpleNamespace(time=lambda: now)):
                    self.assertEqual(self.cache.get_cached_screen("game_scr", max_age),
                                     (None, 0, 0))
        self.adb.assert_not_called()

    def test_frame_age_boundaries(self):
        now = 1000.0
        tol = self.cache._FUTURE_MTIME_TOLERANCE_S
        self.assertEqual(tol, 0.05)
        cases = (
            # (mtime offset from now, max_age, expected fresh, expected age or None = unclamped check)
            (tol - 0.001, 5, True, 0.0),        # just inside the future tolerance: clamped to 0
            (0.01, 5, True, 0.0),               # small negative age clamped to 0
            (-4.999, 5, True, 4.999),           # just under max_age
            (-5.0, 5, False, 5.0),              # age == max_age is expired
            (0.0, 0, False, 0.0),               # max_age 0 never reuses a frame
            (0.01, 0, False, 0.0),              # clamped age is still not < 0
        )
        with patch.object(self.cache, "time", types.SimpleNamespace(time=lambda: now)):
            for offset, max_age, fresh, age in cases:
                with self.subTest(offset=offset, max_age=max_age):
                    got = self.cache._frame_age(types.SimpleNamespace(st_mtime=now + offset), max_age)
                    self.assertEqual(got[0], fresh)
                    self.assertAlmostEqual(got[1], age, places=9)
            # Just beyond the tolerance: not fresh, age returned unclamped (negative).
            fresh, age = self.cache._frame_age(types.SimpleNamespace(st_mtime=now + tol + 0.001), 5)
            self.assertFalse(fresh)
            self.assertAlmostEqual(age, -(tol + 0.001), places=9)

    def test_cleanup_failure_does_not_repeat_or_invalidate_success(self):
        self.cleanup_hook = lambda *args: (_ for _ in ()).throw(RuntimeError("cleanup unavailable"))
        self.assertIsNotNone(self.cache.get_screen("founders_scr", force=True)[0])
        self.assertEqual(len(self.adb.call_args_list), 3)
        self.assertIn("phase=remote_cleanup", self.messages())

    def test_publish_failure_preserves_previous_image_and_removes_staging(self):
        path = self.write_cache("game_scr")
        old = path.read_bytes()
        with patch.object(self.cache.os, "replace", side_effect=PermissionError("file in use")):
            self.assertEqual(self.cache.get_screen("game_scr", force=True), (None, 0, 0))
        self.assertEqual(path.read_bytes(), old)
        self.assertIn("phase=publish failed", self.messages())
        self.assertFalse(self.remote)
        self.assertFalse(list(path.parent.glob("*.part")))

    def test_device_change_restarts_whole_capture_and_cleans_original_device(self):
        def change_once(args, device, data):
            Path(args[2]).write_bytes(data)
            self.device = "emulator-B"

        self.pull_hook = change_once
        self.assertIsNotNone(self.cache.get_screen("level_scr", force=True)[0])
        devices = [call.kwargs["device"] for call in self.adb.call_args_list]
        self.assertEqual(devices, ["emulator-A"] * 3 + ["emulator-B"] * 3)
        self.assertIn("phase=device_check failed", self.messages())
        self.assertIn("recovered=True", self.messages())
        self.assertFalse(self.remote)

    def test_different_slots_can_capture_concurrently_with_distinct_remote_paths(self):
        barrier = threading.Barrier(2)
        self.capture_hook = lambda *args: barrier.wait(timeout=3)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda slot: self.cache.get_screen(slot, force=True),
                                    ["game_scr", "freebie_scr"]))
        self.assertTrue(all(result[0] is not None for result in results))
        remotes = [call.args[3] for call in self.adb.call_args_list
                   if call.args[:3] == ("shell", "screencap", "-p")]
        self.assertEqual(len(set(remotes)), 2)
        self.assertFalse(self.remote)

    def test_same_slot_captures_are_serial_and_readers_see_complete_new_frame(self):
        entered = threading.Event()
        release = threading.Event()
        reading = threading.Event()
        self.write_cache("game_scr")
        self.payload = png(120)

        def pause_pull(args, device, data):
            Path(args[2]).write_bytes(data[:20])
            entered.set()
            self.assertTrue(release.wait(3))
            Path(args[2]).write_bytes(data)

        self.pull_hook = pause_pull

        def read():
            reading.set()
            return self.cache.latest_cached_png(["game_scr.png"])

        with ThreadPoolExecutor(max_workers=3) as pool:
            first = pool.submit(self.cache.get_screen, "game_scr", 0, True)
            self.assertTrue(entered.wait(3))
            second = pool.submit(self.cache.get_screen, "game_scr", 0, True)
            reader = pool.submit(read)
            self.assertTrue(reading.wait(3))
            self.assertEqual(len([c for c in self.adb.call_args_list
                                  if c.args[:3] == ("shell", "screencap", "-p")]), 1)
            release.set()
            self.assertIsNotNone(first.result(timeout=3)[0])
            self.assertIsNotNone(second.result(timeout=3)[0])
            self.assertEqual(reader.result(timeout=3), (self.payload, "game_scr.png"))
        self.assertFalse(self.remote)

    def test_viewer_returns_snapshot_skips_corruption_and_rejects_paths(self):
        self.write_cache("good", age=5)
        self.write_cache("bad", b"invalid")
        data, name = self.cache.latest_cached_png(["../good.png", "bad.png", "good.png",
                                                  "good.png.tmp", "C:\\outside.png"])
        self.assertEqual((data, name), (self.payload, "good.png"))
        self.write_cache("good", png(100))
        self.assertEqual(data, self.payload)  # independent immutable response
        self.adb.assert_not_called()

    def test_invalid_slots_fail_before_any_adb_or_directory_creation(self):
        for slot in ("../game", "a/b", "a\\b", "", "bad name", "x;rm", "CON", None):
            with self.subTest(slot=slot), self.assertRaises(ValueError):
                self.cache.get_screen(slot, force=True)
        self.adb.assert_not_called()
        self.assertFalse(Path(self.cache.TEMP_DIR).exists())

    def test_verbose_cache_logging_is_opt_in(self):
        self.write_cache("game_scr")
        self.cache.get_cached_screen("game_scr")
        self.log.assert_not_called()
        self.settings.SCREENSHOT_LOG_CACHE_HITS = True
        self.cache.get_cached_screen("game_scr")
        self.assertIn("slot=game_scr cache_hit age=", self.messages())

    def test_legacy_helper_uses_same_atomic_pipeline(self):
        with patch.dict(sys.modules, {"core.screen_cache": self.cache,
                                      "config.settings": self.settings}), \
             patch.object(config, "settings", self.settings, create=True):
            legacy = load("legacy_screenshot_under_test", "core/screenshot.py")
        self.assertIs(legacy.s, self.settings)
        self.assertIsNotNone(legacy.screenshot_gray()[0])
        self.assertTrue(Path(self.settings.LOCAL_SCREEN).is_file())
        self.assertIn("__obelisk_manual_scr_", self.adb.call_args_list[0].args[3])

    def test_decode_failure_without_existing_cache_returns_none(self):
        self.payload = b""
        self.assertEqual(self.cache.get_screen("new_slot", force=True), (None, 0, 0))
        self.assertFalse(Path(self.cache.screen_path("new_slot")).exists())
        self.assertFalse(self.remote)

    def test_capture_failure_is_logged_with_phase_and_remote_is_cleaned(self):
        self.capture_hook = lambda *args: (_ for _ in ()).throw(RuntimeError("screencap failed"))
        self.assertEqual(self.cache.get_screen("game_scr", force=True), (None, 0, 0))
        self.assertIn("phase=capture failed: RuntimeError: screencap failed", self.messages())
        self.assertFalse(self.remote)

    def test_waiting_nonforced_same_slot_request_reuses_completed_capture(self):
        entered = threading.Event()
        release = threading.Event()

        def pause(args, device, data):
            entered.set()
            self.assertTrue(release.wait(3))
            Path(args[2]).write_bytes(data)

        self.pull_hook = pause
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.cache.get_screen, "game_scr")
            self.assertTrue(entered.wait(3))
            second = pool.submit(self.cache.get_screen, "game_scr")
            release.set()
            self.assertIsNotNone(first.result(timeout=3)[0])
            self.assertIsNotNone(second.result(timeout=3)[0])
        self.assertEqual(len(self.adb.call_args_list), 3)


    # --- decoded-frame cache (2026-12-13) ---

    def counting_decode(self):
        real = self.cache._decode
        counter = Mock(side_effect=real)
        return patch.object(self.cache, "_decode", counter), counter

    def test_cached_reads_decode_an_unchanged_file_once_per_colour_mode(self):
        self.write_cache("game_scr")
        patcher, decode = self.counting_decode()
        with patcher:
            first, w, h = self.cache.get_cached_screen("game_scr")
            second, _, _ = self.cache.get_cached_screen("game_scr")
            self.assertEqual(decode.call_count, 1)
            np.testing.assert_array_equal(first, second)
            self.assertEqual((w, h), (12, 8))
            color, _, _ = self.cache.get_cached_screen("game_scr", color=True)
            self.cache.get_cached_screen("game_scr", color=True)
            self.assertEqual(decode.call_count, 2)
            self.assertEqual(color[0, 0].tolist(), [10, 40, 200])
        self.adb.assert_not_called()

    def test_capture_seeds_the_cache_for_its_colour_mode(self):
        captured, _, _ = self.cache.get_screen("game_scr", force=True, color=True)
        patcher, decode = self.counting_decode()
        with patcher:
            cached, _, _ = self.cache.get_cached_screen("game_scr", color=True)
            self.assertEqual(decode.call_count, 0)
            np.testing.assert_array_equal(cached, captured)
            self.cache.get_cached_screen("game_scr")          # gray: decoded once
            self.assertEqual(decode.call_count, 1)

    def test_a_new_file_is_never_served_from_the_old_decode(self):
        self.write_cache("game_scr", png(80))
        old, _, _ = self.cache.get_cached_screen("game_scr", color=True)
        self.assertEqual(old[1, 1].tolist(), [80, 80, 80])
        # In-place rewrite with the same size: the mtime differs.
        path = self.write_cache("game_scr", png(81), age=1)
        self.assertEqual(len(png(80)), len(png(81)))
        new, _, _ = self.cache.get_cached_screen("game_scr", color=True)
        self.assertEqual(new[1, 1].tolist(), [81, 81, 81])
        # A new capture publishes a new file (atomic replace).
        self.payload = png(90)
        self.cache.get_screen("game_scr", force=True)
        newest, _, _ = self.cache.get_cached_screen("game_scr", color=True)
        self.assertEqual(newest[1, 1].tolist(), [90, 90, 90])
        # Corruption after a cached decode is still detected.
        path.write_bytes(b"broken")
        self.assertEqual(self.cache.get_cached_screen("game_scr"), (None, 0, 0))

    def test_callers_get_independent_copies(self):
        captured, _, _ = self.cache.get_screen("game_scr", force=True)
        captured[:] = 0                                  # a caller drawing on its frame
        first, _, _ = self.cache.get_cached_screen("game_scr")
        self.assertNotEqual(int(first.max()), 0)
        first[:] = 255
        second, _, _ = self.cache.get_cached_screen("game_scr")
        np.testing.assert_array_equal(second, cv2.imdecode(np.frombuffer(self.payload, np.uint8),
                                                           cv2.IMREAD_GRAYSCALE))

    def test_age_limit_still_applies_to_a_cached_decode(self):
        self.write_cache("game_scr")
        self.assertIsNotNone(self.cache.get_cached_screen("game_scr", max_age=5)[0])
        later = time.time() + 10
        with patch.object(self.cache, "time", types.SimpleNamespace(time=lambda: later)):
            self.assertEqual(self.cache.get_cached_screen("game_scr", max_age=5), (None, 0, 0))

    def test_decoded_cache_is_bounded(self):
        for i in range(self.cache.DECODED_CACHE_MAX + 5):
            self.write_cache(f"slot{i}")
            self.cache.get_cached_screen(f"slot{i}")
        self.assertEqual(len(self.cache._decoded), self.cache.DECODED_CACHE_MAX)
        self.cache.clear_decoded_cache()
        self.assertEqual(len(self.cache._decoded), 0)

class PinnedAdbTests(unittest.TestCase):
    def setUp(self):
        # subprocess.run is mocked in every test here, so lift the
        # OBELISK_NO_DEVICE guard (tools/run_tests.sh sets it) for this class
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("OBELISK_NO_DEVICE", None)
        self.adb = load("adb_helper_under_test", "core/adb_helper.py")
        self.adb._active_device = "A"
        self.adb.ADB_MAX_RETRIES = 2

    def test_pinned_device_is_used_even_for_cleanup_after_active_device_change(self):
        self.adb._active_device = "B"
        with patch.object(self.adb.subprocess, "run", return_value=types.SimpleNamespace(
                returncode=0, stdout="ok", stderr="")) as run:
            self.assertEqual(self.adb.adb("shell", "rm", "-f", "/sdcard/owned.png", device="A"), "ok")
        self.assertEqual(run.call_args.args[0][1:3], ["-s", "A"])

    def test_reconnect_switch_never_retries_pull_on_another_emulator(self):
        def reconnect(error):
            self.adb._active_device = "B"
            return True

        with patch.object(self.adb.subprocess, "run", return_value=types.SimpleNamespace(
                returncode=1, stdout="", stderr="device offline")) as run, \
             patch.object(self.adb, "_reconnect_if_needed", side_effect=reconnect):
            with self.assertRaisesRegex(RuntimeError, "device changed"):
                self.adb.adb("pull", "/sdcard/owned.png", "local.png", device="A")
        self.assertEqual(run.call_count, 1)

    def test_reconnect_same_device_retries_and_unpinned_calls_keep_existing_behavior(self):
        failed = types.SimpleNamespace(returncode=1, stdout="", stderr="offline")
        good = types.SimpleNamespace(returncode=0, stdout="ok", stderr="")
        with patch.object(self.adb.subprocess, "run", side_effect=[failed, good]) as run, \
             patch.object(self.adb, "_reconnect_if_needed", return_value=True):
            self.assertEqual(self.adb.adb("pull", "remote", "local", device="A"), "ok")
        self.assertEqual([c.args[0][2] for c in run.call_args_list], ["A", "A"])

        def reconnect(error):
            self.adb._active_device = "B"
            return True

        with patch.object(self.adb.subprocess, "run", side_effect=[failed, good]) as run, \
             patch.object(self.adb, "_reconnect_if_needed", side_effect=reconnect):
            self.assertEqual(self.adb.adb("shell", "input", "tap", "1", "2"), "ok")
        self.assertEqual([c.args[0][2] for c in run.call_args_list], ["A", "B"])

    def test_timeout_reconnect_switch_is_pinned_too(self):
        def reconnect(error):
            self.adb._active_device = "B"
            return True

        with patch.object(self.adb.subprocess, "run", side_effect=subprocess.TimeoutExpired("adb", 30)) as run, \
             patch.object(self.adb, "_reconnect_if_needed", side_effect=reconnect):
            with self.assertRaisesRegex(RuntimeError, "device changed"):
                self.adb.adb("shell", "screencap", "-p", "remote", device="A")
        self.assertEqual(run.call_count, 1)

    def test_reconnect_diagnostics_report_error_and_device(self):
        failed = types.SimpleNamespace(returncode=1, stdout="", stderr="device offline")
        good = types.SimpleNamespace(returncode=0, stdout="ok", stderr="")
        log = Mock()
        with patch.object(self.adb.subprocess, "run", side_effect=[failed, good]), \
             patch.object(self.adb, "_reconnect_if_needed", return_value=True):
            self.adb.adb("pull", "remote", "local", device="A", log_fn=log)
        messages = "\n".join(call.args[0] for call in log.call_args_list)
        self.assertIn("adb_attempt=1/2", messages)
        self.assertIn("device offline", messages)
        self.assertIn("adb_reconnect=True active_device=A pinned_device=A", messages)



class FlightRecorderOrderTests(unittest.TestCase):
    """Deferred gRPC frames reach the recorder late: capture-time order."""

    def test_a_late_frame_is_stored_in_capture_order_and_cannot_evict_newer(self):
        from core import flight_recorder as fr
        settings = types.SimpleNamespace(FLIGHT_RECORDER_ENABLED=True, FLIGHT_RECORDER_SECONDS=90.0,
                                         FLIGHT_RECORDER_MAX_FRAMES=2, FLIGHT_RECORDER_MAX_MB=24.0)
        with patch.object(fr, "s", settings):
            fr.clear()
            self.addCleanup(fr.clear)
            now = time.time()
            fr.note_frame("a", b"1", at=now - 0.02)
            fr.note_frame("b", b"2", at=now)
            fr.note_frame("late", b"3", at=now - 0.01)             # published after b
            self.assertEqual([f[1] for f in fr._frames], ["late", "b"])   # oldest capture dropped
            self.assertEqual(fr._frames[0][0], now - 0.01)

    def test_an_expired_late_frame_into_an_empty_ring_does_not_raise(self):
        from core import flight_recorder as fr
        settings = types.SimpleNamespace(FLIGHT_RECORDER_ENABLED=True, FLIGHT_RECORDER_SECONDS=90.0,
                                         FLIGHT_RECORDER_MAX_FRAMES=120, FLIGHT_RECORDER_MAX_MB=24.0)
        with patch.object(fr, "s", settings), patch.object(fr, "_coverage_logged", False):
            fr.clear()
            self.addCleanup(fr.clear)
            fr.note_frame("late", b"1", at=time.time() - 1000)       # beyond the 90 s window
            self.assertEqual(len(fr._frames), 0)

if __name__ == "__main__":
    unittest.main()
