"""Star catcher: passive taps never overlap other input and drop stale aims;
the worker only taps on the mine, never while off or paused; settings round trip."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import Mock, patch

import numpy as np
from flask import Flask

from config.user_overrides import apply_overrides_to_settings, normalize_user_settings
from test_founders import load_module

ROOT = Path(__file__).resolve().parents[1]


class PassiveTapTests(unittest.TestCase):
    def setUp(self):
        adb_stub = types.ModuleType("core.adb_helper")
        adb_stub.adb = Mock()
        with patch.dict(sys.modules, {"core.adb_helper": adb_stub}):
            self.tapper = load_module("isolated_tapper_passive", "core/tapper.py")
        self.tapper.s = types.SimpleNamespace(TAP_JITTER_PX=0, TAP_HOLD_MS=100,
                                              TAP_HUMANIZE_ENABLED=False, TAP_HOLD_VARIANCE_PCT=0)
        self.adb = adb_stub.adb

    def test_taps_when_no_other_input_since_the_frames(self):
        self.assertEqual(self.tapper.passive_tap(300, 400, since_ts=time.time(), jitter=0), "tapped")
        self.adb.assert_called_once_with("shell", "input", "swipe", "300", "400", "300", "400", "100")

    def test_skips_after_active_input_within_settle_window(self):
        self.tapper.send_input("tap", 1, 2)
        since = time.time() + 0.3   # frames started 0.3 s after the tap: inside a 0.6 s settle window
        self.adb.reset_mock()
        self.assertEqual(self.tapper.passive_tap(300, 400, since_ts=since, settle_s=0.6), "skipped")
        self.adb.assert_not_called()
        self.assertEqual(self.tapper.passive_tap(300, 400, since_ts=since + 1.0, settle_s=0.6), "tapped")

    def test_passive_taps_do_not_count_as_active_input(self):
        since = time.time()
        for _ in range(3):
            self.assertEqual(self.tapper.passive_tap(300, 400, since_ts=since, settle_s=0.0), "tapped")
        self.assertEqual(self.tapper.last_active_input_ts(), 0.0)

    def test_failed_active_input_still_counts_and_failed_passive_reports(self):
        self.adb.side_effect = RuntimeError("adb down")
        self.assertFalse(self.tapper.tap(1, 2))
        self.assertGreater(self.tapper.last_active_input_ts(), 0.0)
        self.assertEqual(self.tapper.passive_tap(5, 6, since_ts=time.time() + 5), "failed")

    def test_never_overlaps_a_running_input_and_drops_the_stale_aim(self):
        spans = []

        def slow_adb(*args):
            start = time.time()
            time.sleep(0.2 if "999" in args else 0.0)  # a 200 ms hold from a workflow
            spans.append((start, time.time(), args))

        self.adb.side_effect = slow_adb
        since = time.time()
        hold = threading.Thread(target=self.tapper.send_input, args=("swipe", 999, 999, 999, 999, 200))
        hold.start()
        time.sleep(0.05)   # the passive tap arrives while the hold is in progress
        result = self.tapper.passive_tap(300, 400, since_ts=since, settle_s=0.0)
        hold.join()
        self.assertEqual(result, "skipped")   # the hold may have changed the screen
        self.assertEqual(len(spans), 1)

    def test_tap_and_scroll_and_wiggle_share_the_gate(self):
        for path in ("core/scroll.py", "features/workflows.py"):
            source = (ROOT / path).read_text(encoding="utf-8")
            self.assertNotIn('adb("shell", "input"', source, path)
            self.assertIn("send_input(", source, path)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.state = types.SimpleNamespace(star_catcher_enabled=True, automation_paused=False,
                                           emulator_restarting=False, game_running=True,
                                           star_catcher_taps=0, star_catcher_skipped=0,
                                           star_catcher_last_tap_ts=0.0)
        self.settings = types.SimpleNamespace(STAR_CATCHER_INTERVAL_S=2.0, STAR_CATCHER_SETTLE_S=0.6)
        frame = np.zeros((1600, 900, 3), np.uint8)
        self.screen = Mock(return_value=(frame, 900, 1600))
        self.passive = Mock(return_value="tapped")
        self.catcher = types.SimpleNamespace(STAR={}, STAR_EXCLUDE=[], observe=Mock(return_value=([], None)))
        self.floors = types.SimpleNamespace(on_mine=Mock(return_value=True), BUFF_WATCH_EVERY_S=4.0,
                                            star_buff_end_detect=Mock(return_value=None))
        self.drone_pause = types.SimpleNamespace(watch=Mock(return_value="off"))
        stubs = {
            "config.app_state": self.state, "config.settings": self.settings,
            "core.file_logger": types.SimpleNamespace(bot_log=Mock()),
            "core.screen_cache": types.SimpleNamespace(get_screen=self.screen),
            "core.tapper": types.SimpleNamespace(passive_tap=self.passive),
            "features.catcher": self.catcher, "features.floors": self.floors,
            "features.drone_pause": self.drone_pause,
        }
        with patch.dict(sys.modules, stubs):   # the real watcher host, with the stubbed state and log
            self.watchers = load_module("watchers_under_test", "features/watchers.py")
        stubs["features"] = types.SimpleNamespace(catcher=self.catcher, floors=self.floors,
                                                  drone_pause=self.drone_pause, watchers=self.watchers)
        stubs["features.watchers"] = self.watchers
        spec = importlib.util.spec_from_file_location("star_catcher_under_test", ROOT / "features/star_catcher.py")
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, stubs):
            spec.loader.exec_module(module)
        module.state, module.s = self.state, self.settings
        module.get_screen, module.passive_tap = self.screen, self.passive
        module.catcher, module.floors = self.catcher, self.floors
        module.drone_pause, module.watchers = self.drone_pause, self.watchers
        self.log = Mock()
        module._log = self.log
        self.watchers.state, self.watchers.bot_log = self.state, self.log
        self.w = module

    def _loggers(self, calls):
        """Give the stubs the piggybacked checks, recording their order."""
        self.catcher.log_super_candidates = Mock(side_effect=lambda **_k: calls.append("super") or [])
        self.catcher.log_rainbow_burst = Mock(side_effect=lambda: calls.append("burst") or False)
        self.drone_pause._last_mode = "off"
        self.drone_pause.watch = Mock(side_effect=lambda img, panel: calls.append(("watch", img)) or "off")

    def test_piggybacked_checks_run_as_watchers_after_the_frames_in_order(self):
        calls = []
        self._loggers(calls)
        self.catcher.observe.side_effect = lambda *_a, **_k: calls.append("observe") or ([], None)
        self.assertEqual(self.w.check_once(), "watching")
        frame = self.screen.return_value[0]
        self.assertEqual(calls[0:3], ["observe", "super", "burst"])
        self.assertEqual(calls[3][0], "watch")
        self.assertIs(calls[3][1], frame)                       # the shared (first) frame
        self.assertEqual(self.catcher.log_super_candidates.call_args.kwargs, {"exclude": []})
        names = [w["name"] for w in self.state.watcher_status]
        self.assertEqual(names, ["super_star_log", "rainbow_burst_log", "drone_pause", "grainbow",
                                 "star_buff_end"])
        self.w.check_once()
        self.assertEqual(self.catcher.log_rainbow_burst.call_count, 2)   # every check, as before

    def test_not_on_the_mine_runs_no_watcher(self):
        calls = []
        self._loggers(calls)
        self.floors.on_mine.return_value = False
        self.assertEqual(self.w.check_once(), "not on the mine")
        self.assertEqual(calls, [])

    def test_a_failing_logger_keeps_the_catcher_and_logs_the_old_text(self):
        calls = []
        self._loggers(calls)
        self.catcher.log_super_candidates.side_effect = RuntimeError("boom")
        self.catcher.observe.return_value = ([(400, 500)], 1.0)
        self.assertEqual(self.w.check_once(), "caught")
        self.log.assert_any_call("[STARS] super-star logger error: RuntimeError: boom", "FULL")
        status = {w["name"]: w for w in self.state.watcher_status}
        self.assertEqual(status["super_star_log"]["last_error"], "RuntimeError: boom")

    def test_grainbow_hit_queues_through_the_watcher_and_sets_the_status(self):
        calls = []
        self._loggers(calls)
        self.drone_pause._last_mode = "grainbow"
        self.drone_pause.watch.side_effect = lambda img, panel: "grainbow"
        self.catcher.paused_rainbow = Mock(return_value=(True, 12))
        self.catcher.rainbow_lasting = Mock(return_value=3.0)
        queued = []
        with patch.object(self.w, "_grainbow", side_effect=queued.append):
            self.assertEqual(self.w.check_once(), "rainbow floor: Grainbow queued")
        self.assertEqual(queued, ["rainbow floor frozen (motion 12 px), pause mode grainbow"])
        with patch.object(self.w, "_grainbow", side_effect=queued.append):
            self.assertTrue(self.w.grainbow_check())             # the old entry point still works
        self.assertEqual(len(queued), 2)

    def test_off_paused_restarting_or_no_game_take_no_frame(self):
        for attr, value, expected in (("star_catcher_enabled", False, "off"),
                                      ("automation_paused", True, "paused"),
                                      ("emulator_restarting", True, "emulator restarting"),
                                      ("game_running", False, "game not running")):
            with self.subTest(attr=attr):
                original = getattr(self.state, attr)
                setattr(self.state, attr, value)
                self.assertEqual(self.w.check_once(), expected)
                setattr(self.state, attr, original)
        self.screen.assert_not_called()
        self.passive.assert_not_called()

    def test_not_on_the_mine_takes_one_frame_and_never_taps(self):
        self.floors.on_mine.return_value = False
        self.assertEqual(self.w.check_once(), "not on the mine")
        self.assertEqual(self.screen.call_count, 1)
        self.catcher.observe.assert_not_called()
        self.passive.assert_not_called()

    def test_targets_are_tapped_passively_from_the_first_frame_time(self):
        self.catcher.observe.return_value = ([(400, 500), (420, 300)], 123.0)
        self.passive.side_effect = ["tapped", "skipped"]
        self.assertEqual(self.w.check_once(), "caught")
        first = self.catcher.observe.call_args.kwargs["first"]
        self.assertIs(first[0], self.screen.return_value[0])   # reuses the mine frame
        self.assertEqual([c.args for c in self.passive.call_args_list], [(400, 500, 123.0), (420, 300, 123.0)])
        self.assertEqual(self.passive.call_args.kwargs["settle_s"], 0.6)
        self.assertEqual((self.state.star_catcher_taps, self.state.star_catcher_skipped), (1, 1))
        self.assertGreater(self.state.star_catcher_last_tap_ts, 0.0)

    def test_skipped_check_looks_again_with_new_frames_once(self):
        self.settings.STAR_CATCHER_SETTLE_S = 0.0
        self.catcher.observe.side_effect = [([(400, 500)], 1.0), ([(410, 480)], 2.0)]
        self.passive.side_effect = ["skipped", "tapped"]
        self.assertEqual(self.w.check_once(), "caught")
        self.assertEqual([c.args for c in self.passive.call_args_list], [(400, 500, 1.0), (410, 480, 2.0)])
        self.assertEqual(self.screen.call_count, 2)   # a fresh first frame for the retry
        self.assertEqual((self.state.star_catcher_taps, self.state.star_catcher_skipped), (1, 1))

    def test_retry_runs_no_second_watcher_tick(self):
        # The watchers (super/burst loggers, drone pause, Grainbow) run once
        # per check, after the first observe; the retry only re-aims. Its
        # taps go through passive_tap (never tapper.tap, so the stuck guard
        # never sees them; its thread is an excluded scope anyway).
        calls = []
        self._loggers(calls)
        self.settings.STAR_CATCHER_SETTLE_S = 0.0
        self.catcher.observe.side_effect = [([(400, 500)], 1.0), ([(410, 480)], 2.0)]
        self.passive.side_effect = ["skipped", "tapped"]
        self.assertEqual(self.w.check_once(), "caught")
        self.assertEqual(self.catcher.observe.call_count, 2)
        self.assertEqual((calls.count("super"), calls.count("burst")), (1, 1))
        self.assertEqual(sum(1 for c in calls if isinstance(c, tuple) and c[0] == "watch"), 1)
        self.assertEqual(self.passive.call_count, 2)

    def test_retry_skipped_again_stops_after_one_retry(self):
        self.settings.STAR_CATCHER_SETTLE_S = 0.0
        self.catcher.observe.side_effect = [([(400, 500)], 1.0), ([(410, 480)], 2.0)]
        self.passive.side_effect = ["skipped", "skipped"]
        self.assertEqual(self.w.check_once(), "skipped (other input)")
        self.assertEqual(self.catcher.observe.call_count, 2)
        self.assertEqual(self.state.star_catcher_skipped, 2)

    def test_no_retry_once_paused(self):
        self.settings.STAR_CATCHER_SETTLE_S = 0.0
        self.catcher.observe.side_effect = [([(400, 500)], 1.0)]

        def skipped(*_args, **_kwargs):
            self.state.automation_paused = True   # "Pause after current" set meanwhile
            return "skipped"
        self.passive.side_effect = skipped
        self.assertEqual(self.w.check_once(), "skipped (other input)")
        self.assertEqual((self.catcher.observe.call_count, self.screen.call_count), (1, 1))

    def test_no_target_means_no_tap(self):
        self.assertEqual(self.w.check_once(), "watching")
        self.passive.assert_not_called()

    def test_pause_during_the_frames_drops_the_taps(self):
        def observe(*_args, **_kwargs):
            self.state.automation_paused = True
            return [(400, 500)], 1.0
        self.catcher.observe.side_effect = observe
        self.assertEqual(self.w.check_once(), "paused")
        self.passive.assert_not_called()

    def test_toggle_flips_the_state(self):
        self.assertFalse(self.w.toggle())
        self.assertTrue(self.w.toggle())


class CatcherObserveTests(unittest.TestCase):
    def test_since_is_before_the_first_capture_and_catch_still_taps(self):
        from features import catcher
        frames = iter([np.zeros((1600, 900, 3), np.uint8)] * 6)
        with patch.object(catcher, "moving_targets", return_value=[(300, 400)]), \
                patch.object(catcher, "burst_on_mine", return_value=True):   # blank frames have no HUD
            before = time.time()
            targets, since = catcher.observe(lambda: next(frames), lambda _s: None, catcher.STAR)
            self.assertEqual(targets, [(300, 400)])
            self.assertTrue(before <= since <= time.time())
            tap = Mock(return_value=True)
            self.assertEqual(catcher.catch(lambda: next(frames), tap, lambda _s: None, catcher.STAR), 1)
            tap.assert_called_once_with(300, 400)

    def test_failed_capture_returns_no_targets(self):
        from features import catcher
        self.assertEqual(catcher.observe(lambda: None, lambda _s: None, catcher.STAR), ([], None))

    def test_hud_buttons_in_the_field_are_excluded(self):
        from features import catcher
        # aims are clamped into the field, which ends above the panel's Auto / pause buttons (y 1055-1090)
        self.assertLessEqual(catcher.STAR["field"][3], 1060)
        # bomb cauldron icon, the top of the Auto toggle and the tab row, the ore counters
        for x, y in ((120, 1015), (120, 1055), (490, 1050), (800, 150)):
            with self.subTest(point=(x, y)):
                self.assertTrue(any(x1 <= x <= x2 and y1 <= y <= y2
                                    for x1, y1, x2, y2 in catcher.STAR_EXCLUDE))


class StarSettingsTests(unittest.TestCase):
    def test_invalid_values_rejected(self):
        for section, key, value in (("star_catcher", "STAR_CATCHER_INTERVAL_S", 0.1),
                                    ("star_catcher", "STAR_CATCHER_INTERVAL_S", 601),
                                    ("star_catcher", "STAR_CATCHER_SETTLE_S", -1),
                                    ("star_catcher", "STAR_CATCHER_SETTLE_S", 6),
                                    ("startup_defaults", "STAR_CATCHER_ENABLED", 1)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                normalize_user_settings({section: {key: value}})

    def test_api_save_read_and_runtime_application(self):
        api = load_module("star_config_api", "web/config_api.py")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        values = {"STAR_CATCHER_INTERVAL_S": 3.0, "STAR_CATCHER_SETTLE_S": 0.4}
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            root = Path(folder)
            (root / "config").mkdir()
            with patch.object(api, "BASE_DIR", root), patch.object(api, "_push_log"):
                client = app.test_client()
                defaults = client.get("/api/config/settings").json
                self.assertEqual(defaults["star_catcher"], {"STAR_CATCHER_INTERVAL_S": 2.0,
                                                            "STAR_CATCHER_SETTLE_S": 0.6})
                self.assertTrue(defaults["startup_defaults"]["STAR_CATCHER_ENABLED"])
                response = client.post("/api/config/settings", json={
                    "star_catcher": values, "startup_defaults": {"STAR_CATCHER_ENABLED": False}})
                self.assertEqual(response.status_code, 200, response.json)
                self.assertEqual(client.get("/api/config/settings").json["star_catcher"], values)
        runtime = {}
        apply_overrides_to_settings(runtime, {"star_catcher": values,
                                              "startup_defaults": {"STAR_CATCHER_ENABLED": False}})
        self.assertEqual(runtime, dict(values, STAR_CATCHER_ENABLED=False))


if __name__ == "__main__":
    unittest.main()
