"""Flight recorder, incident bundles and the replay harness (experiment):
saved frames replay through real feature code with taps recorded, never sent;
the recorder is bounded and inert when off; bundles round-trip into replay;
settings and the dashboard endpoint follow the usual rules."""
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

import cv2
from flask import Flask

import config.settings as settings
from config.user_overrides import apply_overrides_to_settings, normalize_user_settings
from core import flight_recorder, replay, screen_cache, tapper
from test_founders import load_module

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data"


def _no_adb(*_a, **_k):
    raise AssertionError("ADB must not be called during a replay")


class ReplayHarnessTests(unittest.TestCase):
    def test_grainbow_mark_replays_fixture_frames(self):
        """The paused Golden Rainbow fixtures through floors.grainbow_mark:
        Transmuter 0.6 s, Plenty 0.6 s, the floor clears -> no Infinity. The
        fixture's pause button shows the G.Rainbow mode and its first frame is
        rainbow, so the run is kept as a golden sample (owner 2026-12-06),
        without any extra frame."""
        from features import floors
        g = DATA / "grainbow"
        clear = DATA / "floors" / "autofire_on_mega.png"
        frames = [g / "paused_0.png",                                          # detect shot (no re-check)
                  g / "paused_0.png", g / "paused_0.png",                      # stage shots
                  clear,                                                       # 2b: back from the suit menu
                  clear, clear,                                                # rainbow gone
                  clear, clear]                                                # after shots
        with mock.patch.object(screen_cache, "adb", _no_adb), mock.patch.object(tapper, "adb", _no_adb), \
                mock.patch.object(settings, "SUIT_PROTOCOL_ACTUATE", True, create=True), \
                mock.patch("features.drone_suits.settle",
                           return_value={"status": "switched", "want": ("chain", "midas"),
                                         "hold_s": 0.0, "fails": 0, "why": ""}), \
                mock.patch("features.metrics.record") as rec:
            out = replay.run(floors.grainbow_mark, replay.FrameSource(frames), with_hold=True)
        self.assertFalse(out["exhausted"], out["result"])
        self.assertEqual(out["result"].split(" (")[0], "marked, cleared by Plenty")
        B, AF = floors.AF_BOMBS, floors.AF_BUTTON
        # ...; after the (mocked) suit swap Plenty is selected again, then it fires
        self.assertEqual(out["taps"], [B["transmuter"], AF, B["plenty"], AF, B["plenty"], AF,
                                       B["infinity"], AF])
        self.assertEqual(len(out["frames_used"]), len(frames))
        # 2 x FARM_PULSE_ON_S, the 0.2 s after re-selecting Plenty, 0.7 s after-shots
        self.assertAlmostEqual(out["virtual_s"], 2 * floors.FARM_PULSE_ON_S + 0.9)
        self.assertEqual([c.args[0] for c in rec.call_args_list], ["grainbow", "rainbow_sample"])
        self.assertEqual(rec.call_args_list[1].args[1].split("|")[1], "golden")
        self.assertIsNone(screen_cache._frame_source)
        self.assertIsNone(tapper._input_sink)
        self.assertEqual(settings.TEMP_DIR, ROOT / "temp")          # scratch dir restored

    def test_grainbow_mark_replays_with_the_suit_menu_closed(self):
        """Phase 4d: SUIT_PROTOCOL_ACTUATE is off by default, so the same
        fixtures run without the suit menu visit: no '2b' back frame and Plenty
        is still selected, so it fires without the re-tap."""
        from features import floors
        g = DATA / "grainbow"
        clear = DATA / "floors" / "autofire_on_mega.png"
        frames = [g / "paused_0.png",                                          # detect shot
                  g / "paused_0.png", g / "paused_0.png",                      # stage shots
                  clear, clear, clear, clear]                                  # gone, after shots
        with mock.patch.object(screen_cache, "adb", _no_adb), mock.patch.object(tapper, "adb", _no_adb), \
                mock.patch.object(settings, "SUIT_PROTOCOL_ACTUATE", False, create=True), \
                mock.patch("features.drone_suits.settle") as settle, \
                mock.patch("features.metrics.record"):
            out = replay.run(floors.grainbow_mark, replay.FrameSource(frames), with_hold=True)
        self.assertFalse(out["exhausted"], out["result"])
        self.assertEqual(out["result"].split(" (")[0], "marked, cleared by Plenty")
        self.assertTrue(any("shadowed (SUIT_PROTOCOL_ACTUATE off)" in m for m in out["logs"]), out["logs"])
        settle.assert_not_called()
        B, AF = floors.AF_BOMBS, floors.AF_BUTTON
        self.assertEqual(out["taps"], [B["transmuter"], AF, B["plenty"], AF, AF,
                                       B["infinity"], AF])
        self.assertEqual(out["taps"].count(B["plenty"]), 1, out["taps"])

    def test_seams_redirect_core_capture_and_input(self):
        img = cv2.imread(str(DATA / "grainbow" / "paused_0.png"))
        with mock.patch.object(screen_cache, "adb", _no_adb), mock.patch.object(tapper, "adb", _no_adb):
            with replay.Replay([img, img]) as rp:
                got, w, h = screen_cache.get_screen("wf_scr", force=True, color=True)
                self.assertEqual((w, h), (img.shape[1], img.shape[0]))
                gray, _, _ = screen_cache.get_cached_screen("wf_scr", color=False)
                self.assertEqual(gray.ndim, 2)                                    # current frame, not advanced
                self.assertTrue(tapper.tap(100, 200, jitter=0, hold_ms=0))
                self.assertEqual(tapper.passive_tap(300, 400, since_ts=time.time() + 10, jitter=0), "tapped")
                self.assertTrue(tapper.path([(1, 2, 50), (3, 4, 50)], jitter=0))
                screen_cache.get_screen("wf_scr", force=True)
                with self.assertRaises(replay.FramesExhausted):
                    screen_cache.get_screen("wf_scr", force=True)
            self.assertEqual(rp.taps, [(100, 200), (300, 400)])
            self.assertEqual([e["kind"] for e in rp.inputs], ["input", "passive_tap", "path"])

    def test_virtual_clock_and_timed_bundle_frames(self):
        """time.time() is the virtual clock; timed frames skip what was
        captured while the feature slept, or move the clock to the next frame."""
        imgs = [cv2.imread(str(DATA / "grainbow" / f"paused_{i}.png")) for i in range(3)] * 2
        src = replay.FrameSource(imgs, times=[100.0, 100.5, 101.0, 101.5, 102.0, 109.0])
        seen = []

        def feature(screen, tap, sleep, log):
            screen()
            seen.append(time.time())        # 100.0: the first frame's capture time
            sleep(1.2)                      # 101.2: 100.5 and 101.0 are due -> 101.0, 100.5 skipped
            screen()
            seen.append(time.time())
            screen()                        # 101.5 not due yet -> clock moves to it
            seen.append(time.time())
            return "done"
        out = replay.run(feature, src)
        self.assertEqual(out["result"], "done")
        self.assertEqual(seen, [100.0, 101.2, 101.5])
        self.assertEqual(out["frames_skipped"], 1)
        self.assertAlmostEqual(out["virtual_s"], 1.5)
        self.assertNotEqual(time.time(), 101.5)           # real clock restored

    def test_refuses_in_a_bot_process(self):
        import config.app_state as state
        with mock.patch.object(state, "cfg", object()):
            with self.assertRaises(RuntimeError):
                replay.Replay([]).__enter__()
        self.assertIsNone(screen_cache._frame_source)
        with replay.Replay([]):                            # lock released again
            pass

    def test_targets_files_follow_the_scratch_temp_dir(self):
        from features import targets
        self.assertEqual(targets._progress_path(), ROOT / "temp" / "targets.json")   # live path unchanged
        with replay.Replay([]) as rp:
            targets._add_bought("X")
            self.assertTrue(Path(rp._scratch, "targets.json").is_file())
        self.assertEqual(targets._crops_dir(), ROOT / "temp" / "targets")

    def test_exhausted_frames_end_the_run(self):
        img = cv2.imread(str(DATA / "grainbow" / "paused_0.png"))

        def feature(screen, tap, sleep, log):
            while True:
                screen()
                tap(1, 2)
        out = replay.run(feature, [img, img, img])
        self.assertTrue(out["exhausted"])
        self.assertEqual(len(out["taps"]), 3)


class FlightRecorderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.multiple(settings, create=True, TEMP_DIR=Path(self.tmp.name),
                                            FLIGHT_RECORDER_ENABLED=True, FLIGHT_RECORDER_SECONDS=90.0,
                                            FLIGHT_RECORDER_MAX_FRAMES=3, FLIGHT_RECORDER_MAX_MB=50.0,
                                            FLIGHT_RECORDER_AUTO_DUMP=True, FLIGHT_RECORDER_INCIDENTS_KEEP=2)]
        for p in self.patches:
            p.start()
        flight_recorder.clear()
        flight_recorder._last_auto_dump = 0.0

    def tearDown(self):
        for p in self.patches:
            p.stop()
        flight_recorder.clear()
        self.tmp.cleanup()

    def png(self):
        return (DATA / "grainbow" / "paused_0.png").read_bytes()

    def test_off_records_nothing(self):
        settings.FLIGHT_RECORDER_ENABLED = False
        flight_recorder.note_frame("wf_scr", self.png())
        flight_recorder.note_input("input", ("tap", 1, 2))
        flight_recorder.note_log("x")
        self.assertEqual(flight_recorder.stats(), {"enabled": False, "frames": 0, "frame_mb": 0.0,
                                                   "inputs": 0, "logs": 0})
        self.assertIsNone(flight_recorder.dump_incident("abort", auto=True))

    def test_ring_bounded_by_count_and_bytes(self):
        data = self.png()
        for _ in range(5):
            flight_recorder.note_frame("wf_scr", data)
        self.assertEqual(flight_recorder.stats()["frames"], 3)
        settings.FLIGHT_RECORDER_MAX_MB = len(data) * 1.5 / 1048576
        flight_recorder.note_frame("wf_scr", data)
        self.assertEqual(flight_recorder.stats()["frames"], 1)

    def test_bundle_round_trips_into_replay(self):
        flight_recorder.note_frame("wf_scr", self.png(), 900, 1600)
        flight_recorder.note_frame("star_stream_scr", self.png(), 900, 1600)
        tapper_args = ("swipe", 5, 6, 5, 6, 100)
        flight_recorder.note_input("input", tapper_args)
        from core.file_logger import bot_log
        with mock.patch("core.file_logger._write_to_file"), mock.patch("core.file_logger._push_to_webui"):
            bot_log("[TEST] something happened")
        path = flight_recorder.dump_incident("wf abort/step 3", "detail", wait=True)
        self.assertTrue(os.path.basename(path).endswith("_wf_abort_step_3"))
        manifest = json.loads(Path(path, "manifest.json").read_text())
        self.assertEqual([f["slot"] for f in manifest["frames"]], ["wf_scr", "star_stream_scr"])
        inputs = [json.loads(ln) for ln in Path(path, "inputs.jsonl").read_text().splitlines()]
        self.assertEqual(inputs[0]["args"], [str(a) for a in tapper_args])
        self.assertIn("caller", inputs[0])
        logs = Path(path, "log.jsonl").read_text()
        self.assertIn("something happened", logs)
        self.assertIn("test_replay.py", logs)                       # the calling code is named
        self.assertIn("game_running", json.loads(Path(path, "state.json").read_text()))
        with self.assertRaises(ValueError):                         # two slots: one must be chosen
            replay.FrameSource.from_path(path)
        src = replay.FrameSource.from_path(path, slot="star_stream_scr")
        self.assertEqual(len(src), 1)
        self.assertEqual(src.next().shape[:2], (1600, 900))

    def test_auto_dump_rate_limited_and_pruned(self):
        self.assertTrue(os.path.basename(flight_recorder.dump_incident("a", auto=True, wait=True)).endswith("_auto_a"))
        self.assertIsNone(flight_recorder.dump_incident("b", auto=True))          # global gap
        with mock.patch.object(flight_recorder, "AUTO_DUMP_GAP_S", 0):
            self.assertIsNone(flight_recorder.dump_incident("a", auto=True))      # same reason: own gap
            for i in range(4):
                time.sleep(0.002)
                self.assertIsNotNone(flight_recorder.dump_incident(f"wf{i}", auto=True, wait=True))
        time.sleep(0.002)
        flight_recorder.dump_incident("manual", wait=True)
        time.sleep(0.002)
        flight_recorder.dump_incident("auto_spoof", wait=True)                     # manual quota
        names = sorted(os.listdir(flight_recorder.incidents_dir()))
        auto = [n for n in names if "_auto_" in n]
        self.assertEqual([n.rsplit("_", 1)[1] for n in auto], ["wf2", "wf3"])   # KEEP=2 per quota
        self.assertEqual(len(names) - len(auto), 2)                               # manual ones survive

    def test_wait_for_bundle_joins_the_writer(self):
        """dump_incident returns its path while a daemon thread writes the
        bundle, so a caller that needs the files joins that thread instead of
        sleeping for a guessed time (a loaded Windows 3.14 runner starved the
        writer past the old 5 s budget in test_incident_endpoint)."""
        gate = threading.Event()
        written = []

        def slow(path, *_args):
            gate.wait()                                        # the test releases it, never a timeout
            os.makedirs(path)
            written.append(path)
        try:
            with mock.patch.object(flight_recorder, "_write_bundle", slow):
                path = flight_recorder.dump_incident("manual")
                self.assertFalse(flight_recorder.wait_for_bundle(0))         # still writing
                self.assertFalse(os.path.exists(path))
                gate.set()
                self.assertTrue(flight_recorder.wait_for_bundle(10))
        finally:
            gate.set()                                         # a failed assertion never leaves it blocked
        self.assertEqual(written, [path])

    def test_snapshot_while_other_threads_append(self):
        stop = threading.Event()

        def spam():
            while not stop.is_set():
                flight_recorder.note_log("x")
                flight_recorder.note_input("input", ("tap", 1, 2))
        workers = [threading.Thread(target=spam) for _ in range(2)]
        for w in workers:
            w.start()
        try:
            for i in range(3):
                flight_recorder.dump_incident(f"race{i}", wait=True)
        finally:
            stop.set()
            for w in workers:
                w.join()

    def test_coverage_logged_once_when_the_ring_first_drops(self):
        with mock.patch.object(flight_recorder, "_bot_log") as log:
            for _ in range(5):
                flight_recorder.note_frame("wf_scr", self.png())
        log.assert_called_once()
        self.assertIn("frames limit", log.call_args.args[0])

    def test_workflow_abort_dumps_a_bundle(self):
        from features import workflows
        with mock.patch.object(workflows, "_STEP_EXECUTORS", {"fail": lambda step, wf: False}), \
                mock.patch.object(workflows, "_log_step"), mock.patch.object(workflows, "_log"), \
                mock.patch.object(flight_recorder, "dump_incident", return_value="p") as dump:
            out = workflows._run_step_list("demo", {}, [{"type": "fail"}], 0, [True])
        self.assertEqual(out, "error")
        dump.assert_called_once()
        self.assertEqual(dump.call_args.args[0], "wf_demo_step1_fail")
        self.assertTrue(dump.call_args.kwargs["auto"])


class RecorderSettingsTests(unittest.TestCase):
    VALUES = {"FLIGHT_RECORDER_ENABLED": True, "FLIGHT_RECORDER_SECONDS": 60.0,
              "FLIGHT_RECORDER_MAX_FRAMES": 80, "FLIGHT_RECORDER_MAX_MB": 16.0,
              "FLIGHT_RECORDER_AUTO_DUMP": False, "FLIGHT_RECORDER_INCIDENTS_KEEP": 5}

    def test_invalid_values_rejected(self):
        for key, value in (("FLIGHT_RECORDER_ENABLED", 1), ("FLIGHT_RECORDER_SECONDS", 1),
                           ("FLIGHT_RECORDER_MAX_FRAMES", 1.5), ("FLIGHT_RECORDER_MAX_MB", 0),
                           ("FLIGHT_RECORDER_INCIDENTS_KEEP", 0)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                normalize_user_settings({"flight_recorder": {key: value}})

    def test_api_round_trip_and_runtime_application(self):
        api = load_module("recorder_config_api", "web/config_api.py")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            root = Path(folder)
            (root / "config").mkdir()
            with mock.patch.object(api, "BASE_DIR", root), mock.patch.object(api, "_push_log"):
                client = app.test_client()
                self.assertFalse(client.get("/api/config/settings").json["flight_recorder"]["FLIGHT_RECORDER_ENABLED"])
                response = client.post("/api/config/settings", json={"flight_recorder": self.VALUES})
                self.assertEqual(response.status_code, 200, response.json)
                self.assertEqual(client.get("/api/config/settings").json["flight_recorder"], self.VALUES)
        runtime = {}
        apply_overrides_to_settings(runtime, {"flight_recorder": self.VALUES})
        self.assertEqual(runtime, self.VALUES)

    def test_incident_endpoint(self):
        web = load_module("incident_web_under_test", "web/app.py")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(web, "enforce_dashboard_access_policy", return_value=None), \
                mock.patch.object(settings, "TEMP_DIR", Path(tmp)), \
                mock.patch.object(web, "push_log"):
            response = web.app.test_client().post("/api/incident", json={"reason": "manual"})
            self.assertEqual(response.status_code, 200, response.json)
            self.assertTrue(response.json["ok"])
            # The endpoint returns while the bundle is still being written on
            # its daemon thread (core/flight_recorder._write_bundle). Join that
            # thread instead of sleeping for a guessed time: Windows 3.14 once
            # starved it past the old 5 s budget and failed this assertion.
            self.assertTrue(flight_recorder.wait_for_bundle(30))
            self.assertEqual(len(list(Path(tmp, "incidents").glob("*_manual/manifest.json"))), 1)
        self.assertIsNone(web._bot_thread)


if __name__ == "__main__":
    unittest.main()
