"""Tap duration, compatibility and settings round trips without real ADB."""
import json
import random
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from flask import Flask
from config.user_overrides import apply_overrides_to_settings, normalize_user_settings
from test_founders import ROOT, load_module


class TapperTests(unittest.TestCase):
    def setUp(self):
        adb_stub = types.ModuleType("core.adb_helper")
        adb_stub.adb = Mock()
        with patch.dict(sys.modules, {"core.adb_helper": adb_stub}):
            self.tapper = load_module("isolated_tapper", "core/tapper.py")
        self.tapper.s = types.SimpleNamespace(
            TAP_JITTER_PX=4, TAP_HOLD_MS=100,
            TAP_HUMANIZE_ENABLED=True, TAP_HOLD_VARIANCE_PCT=30)
        self.tapper.random = random.Random(42)
        self.adb = adb_stub.adb

    def test_varied_holds_and_positions_stay_in_bounds(self):
        for _ in range(300):
            self.assertTrue(self.tapper.tap(100, 200))
        durations = set()
        for call in self.adb.call_args_list:
            args = call.args
            self.assertEqual(args[:3], ("shell", "input", "swipe"))
            x, y, end_x, end_y, hold = map(int, args[3:])
            self.assertTrue(96 <= x <= 104 and 196 <= y <= 204)
            self.assertEqual((x, y), (end_x, end_y))
            self.assertTrue(100 <= hold <= 130)        # never below the minimum effective press
            durations.add(hold)
        self.assertGreater(len(durations), 20)

    def test_short_or_missing_presses_send_the_minimum_effective_press(self):
        # docs/DEVELOPMENT_NOTES.md "How to click": `input tap` is ignored by the game.
        for hold in (None, 0, 1, 49, 99, 100):
            with self.subTest(hold=hold):
                self.adb.reset_mock()
                self.tapper.s.TAP_HUMANIZE_ENABLED = False
                self.assertTrue(self.tapper.tap(100, 200, jitter=0, hold_ms=hold))
                self.adb.assert_called_once_with("shell", "input", "swipe", "100", "200", "100", "200",
                                                 str(self.tapper.MIN_EFFECTIVE_PRESS_MS))

    def test_longer_holds_stay_exact(self):
        for hold in (101, 250, 1500):
            with self.subTest(hold=hold):
                self.adb.reset_mock()
                self.assertTrue(self.tapper.tap(100, 200, jitter=0, hold_ms=hold))
                self.adb.assert_called_once_with("shell", "input", "swipe", "100", "200", "100", "200",
                                                 str(hold))

    def test_a_setting_of_zero_or_any_variance_never_sends_a_plain_tap(self):
        for enabled, variance, base in ((False, 30, 100), (True, 0, 100), (True, 100, 0),
                                        (True, 100, 1), (True, 30, 250)):
            with self.subTest(enabled=enabled, variance=variance, base=base):
                self.tapper.s.TAP_HUMANIZE_ENABLED = enabled
                self.tapper.s.TAP_HOLD_VARIANCE_PCT = variance
                self.tapper.s.TAP_HOLD_MS = base
                for _ in range(30):
                    self.adb.reset_mock()
                    self.assertTrue(self.tapper.tap(10, 20, jitter=0))
                    args = self.adb.call_args.args
                    self.assertEqual(args[2], "swipe")
                    self.assertGreaterEqual(int(args[-1]), self.tapper.MIN_EFFECTIVE_PRESS_MS)
                if not enabled or not variance:
                    self.assertEqual(int(args[-1]), max(base, self.tapper.MIN_EFFECTIVE_PRESS_MS))

    def test_passive_taps_follow_the_same_rule(self):
        for hold in (None, 0, 250):
            with self.subTest(hold=hold):
                self.adb.reset_mock()
                self.tapper.s.TAP_HUMANIZE_ENABLED = False
                self.assertEqual(self.tapper.passive_tap(5, 6, 1e12, jitter=0, hold_ms=hold), "tapped")
                args = self.adb.call_args.args
                self.assertEqual(args[:3], ("shell", "input", "swipe"))
                self.assertEqual(args[-1], str(250 if hold == 250 else 100))

    def test_adb_failure_is_reported(self):
        self.adb.side_effect = RuntimeError("simulated input failure")
        self.assertFalse(self.tapper.tap(10, 20))


class TapSettingsTests(unittest.TestCase):
    def test_invalid_values_rejected(self):
        for key, value in (("TAP_HUMANIZE_ENABLED", 1), ("TAP_HOLD_MS", -1),
                           ("TAP_HOLD_MS", 2001), ("TAP_HOLD_MS", 1.5),
                           ("TAP_HOLD_VARIANCE_PCT", 101),
                           ("TAP_HOLD_VARIANCE_PCT", float("nan")),
                           ("TAP_JITTER_PX", -1), ("TAP_JITTER_PX", 101)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                normalize_user_settings({"tapping": {key: value}})

    def test_a_saved_zero_press_loads_and_keeps_every_other_override(self):
        from config.user_overrides import load_user_settings
        saved = {"tapping": {"TAP_HOLD_MS": 0, "TAP_JITTER_PX": 7}}
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "config").mkdir()
            (Path(d) / "config" / "user_settings.json").write_text(json.dumps(saved))
            self.assertEqual(load_user_settings(Path(d)), saved)

    def test_old_configs_need_no_migration(self):
        self.assertEqual(normalize_user_settings({"freebies": {"FREEBIES_TAP_JITTER_PX": 7}}),
                         {"freebies": {"FREEBIES_TAP_JITTER_PX": 7}})

    def test_api_save_read_and_runtime_application(self):
        api = load_module("tap_config_api", "web/config_api.py")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        values = dict(TAP_HUMANIZE_ENABLED=False, TAP_HOLD_MS=120,
                      TAP_HOLD_VARIANCE_PCT=25, TAP_JITTER_PX=6)
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            root = Path(folder)
            (root / "config").mkdir()
            with patch.object(api, "BASE_DIR", root), patch.object(api, "_push_log"):
                client = app.test_client()
                defaults = client.get("/api/config/settings")
                self.assertEqual(defaults.status_code, 200)
                self.assertIn("TAP_HUMANIZE_ENABLED", defaults.json["tapping"])
                response = client.post("/api/config/settings", json={"tapping": values})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json["apply"], "restart")
                self.assertEqual(client.get("/api/config/settings").json["tapping"], values)
                runtime = {}
                apply_overrides_to_settings(runtime, {"tapping": values})
                self.assertEqual(runtime, values)
