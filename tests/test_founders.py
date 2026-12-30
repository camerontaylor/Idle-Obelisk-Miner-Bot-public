"""Founders crate detection and claim action, without ADB or a running bot."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

import cv2

from tests.frame_helpers import make_frame
import warnings

ROOT = Path(__file__).resolve().parent.parent


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FoundersActionTests(unittest.TestCase):
    def setUp(self):
        self.settings = types.SimpleNamespace(
            FOUNDERS_MAX_CLAIMS_PER_CYCLE=3, FOUNDERS_DETECT_ROI=(10, 20, 30, 40),
            FOUNDERS_TAP_JITTER_PX=2, WORKFLOWS_OWN_SCREEN_SLOT="wf_scr",
            FOUNDERS_LOG_LEVEL="FULL")
        stubs = {}
        for name, attrs in {
            "core.file_logger": {"bot_log": Mock()},
            "core.screen_cache": {"get_screen": Mock(return_value=(object(), 900, 1600))},
            "core.vision": {"find_template": Mock()},
            "core.tapper": {"tap": Mock(return_value=True)},
            "core.stuck_guard": {"name_next": Mock()},
        }.items():
            module = types.ModuleType(name)
            module.__dict__.update(attrs)
            stubs[name] = module
        with patch.dict(sys.modules, stubs):
            self.feature = load_module("founders_under_test", "features/founders.py")
        self.feature.s = self.settings
        self.feature.get_screen = Mock(return_value=(object(), 900, 1600))
        self.feature.tap = Mock(return_value=True)
        self.feature.bot_log = Mock()
        self.feature._menu_open = Mock(return_value=False)
        self.real_guard = self.feature._guard
        self.feature._guard = Mock(return_value={"found": True, "score": 0.99, "cx": 21, "cy": 22})
        self.real_queue_followup = self.feature._queue_followup
        self.feature._queue_followup = Mock()

    def test_claim_uses_fresh_frames_and_counts_only_successful_taps(self):
        self.feature._guard.side_effect = [
            {"found": True, "score": 0.99, "cx": 21, "cy": 22}, None]
        self.assertEqual(self.feature.claim(), 1)
        self.feature.tap.assert_called_once_with(21, 22, jitter=2)
        self.feature._queue_followup.assert_called_once_with(log=None)
        self.assertEqual(self.feature.get_screen.call_count, 2)
        for call in self.feature.get_screen.call_args_list:
            self.assertEqual(call.args, ("wf_scr",))
            self.assertEqual(call.kwargs, {"max_age": 0.0, "force": True, "color": True})

    def test_claim_is_bounded_and_queues_the_followup_per_tap(self):
        self.settings.FOUNDERS_MAX_CLAIMS_PER_CYCLE = 2
        self.assertEqual(self.feature.claim(), 2)
        self.assertEqual(self.feature.tap.call_count, 2)
        self.assertEqual(self.feature.get_screen.call_count, 2)
        self.assertEqual(self.feature._queue_followup.call_count, 2)

    def test_missing_frame_and_failed_tap_do_not_count(self):
        self.feature.get_screen.return_value = (None, 0, 0)
        self.assertEqual(self.feature.claim(), 0)
        self.feature.tap.assert_not_called()
        self.feature.get_screen.return_value = (object(), 900, 1600)
        self.feature.tap.return_value = False
        self.assertEqual(self.feature.claim(), 0)
        self.feature._queue_followup.assert_not_called()

    def test_failed_second_bundle_tap_counts_only_the_first(self):
        self.feature.tap.side_effect = [True, False]
        self.assertEqual(self.feature.claim(), 1)
        self.assertEqual(self.feature.tap.call_count, 2)
        self.feature._queue_followup.assert_called_once_with(log=None)

    def test_missing_second_frame_never_counts_or_reuses_a_frame(self):
        self.feature.get_screen.side_effect = [
            (object(), 900, 1600), (None, 0, 0)]
        self.assertEqual(self.feature.claim(), 1)
        self.feature.tap.assert_called_once()
        self.assertEqual(self.feature.get_screen.call_count, 2)

    def test_cancellation_after_a_claim_stops_before_the_next_bundle(self):
        flag = {"cancelled": False}

        def click(*args, **kwargs):
            flag["cancelled"] = True
            return True

        self.feature.tap.side_effect = click
        self.assertEqual(self.feature.claim(cancelled=lambda: flag["cancelled"]), 1)
        self.feature.tap.assert_called_once()
        self.feature._queue_followup.assert_called_once_with(log=None)

    def test_cancellation_during_the_guard_stops_before_the_tap(self):
        flag = {"cancelled": False}

        def guard(img):
            flag["cancelled"] = True
            return {"found": True, "score": 0.99, "cx": 1, "cy": 2}

        self.feature._guard.side_effect = guard
        self.assertEqual(self.feature.claim(cancelled=lambda: flag["cancelled"]), 0)
        self.feature.tap.assert_not_called()

    def test_no_crate_and_cancellation_stop_without_tapping(self):
        self.feature._guard.return_value = None
        self.assertEqual(self.feature.claim(), 0)
        self.feature.tap.assert_not_called()
        self.feature._guard.return_value = {"found": True, "score": 0.99, "cx": 1, "cy": 2}
        self.assertEqual(self.feature.claim(cancelled=lambda: True), 0)
        self.feature.tap.assert_not_called()

    def test_claim_queues_the_whole_bomb_rotation_urgently(self):
        wf = types.ModuleType("features.workflows")
        wf.queue_run = Mock(return_value=True)
        pkg = types.ModuleType("features")
        pkg.workflows = wf
        with patch.dict(sys.modules, {"features": pkg, "features.workflows": wf}):
            self.real_queue_followup()
        wf.queue_run.assert_called_once_with("bomb_basic_rotation_all", priority="urgent")

    def test_watcher_check_reads_a_frame_and_guard_rejects_an_open_menu(self):
        frame = types.SimpleNamespace(img="frame")
        with patch.object(self.feature, "_guard", return_value={"cx": 3, "cy": 4}):
            self.assertIn("founders crate", self.feature.check(frame))
        with patch.object(self.feature, "_guard", return_value=None):
            self.assertIsNone(self.feature.check(frame))
        img = cv2.imread(str(ROOT / "tests/data/founders/founders_crate_beach.png"))
        self.assertIsNotNone(img)
        self.settings.FOUNDERS_DETECT_ROI = (0, 0, img.shape[1], img.shape[0])
        self.assertIsNotNone(self.real_guard(img))
        self.feature._menu_open.return_value = True
        self.assertIsNone(self.real_guard(img))

    def test_color_detection_finds_real_crates(self):
        img = cv2.imread(str(ROOT / "tests/data/founders/founders_crate_beach.png"))
        if img is None:
            self.skipTest("founders fixture missing")
        roi = (0, 0, img.shape[1], img.shape[0])
        self.assertTrue(self.feature._find_crate_by_color(img, roi)["found"])
        self.assertTrue(self.feature.find_crates_by_color(img, roi))

    def test_watcher_check_real_bgr_crate_hits_and_plain_mine_misses(self):
        crate = cv2.imread(str(ROOT / "tests/data/founders/founders_crate_beach.png"))
        mine = cv2.imread(str(ROOT / "tests/data/freebies/mine_gauge_empty.png"))
        self.settings.FOUNDERS_DETECT_ROI = (0, 0, crate.shape[1], crate.shape[0])
        with patch.object(self.feature, "_guard", self.real_guard):
            hit = self.feature.check(make_frame(crate, gray=cv2.cvtColor(crate, cv2.COLOR_BGR2GRAY)))
            self.assertIsNotNone(hit)
            self.assertIn("founders crate", hit)
            self.assertIsNone(self.feature.check(
                make_frame(mine, gray=cv2.cvtColor(mine, cv2.COLOR_BGR2GRAY))))

    def test_watcher_check_lets_guard_errors_propagate(self):
        crate = cv2.imread(str(ROOT / "tests/data/founders/founders_crate_beach.png"))
        frame = make_frame(crate, gray=cv2.cvtColor(crate, cv2.COLOR_BGR2GRAY))
        with patch.object(self.feature, "_guard", side_effect=RuntimeError("guard failed")):
            with self.assertRaisesRegex(RuntimeError, "guard failed"):
                self.feature.check(frame)


class FoundersWorkflowTests(unittest.TestCase):
    def test_shipped_workflow_and_watcher(self):
        from config import config_workflows as cw
        from features import watch_list
        wf = cw.WORKFLOWS["founders"]
        self.assertEqual(wf["steps"][0]["type"], "claim_founders")
        self.assertEqual(wf["triggers"], [{"watcher": "founders_crate"}])
        w = watch_list.get("founders_crate")
        self.assertEqual((w.every_s, w.needs_mine), (10, False))
        self.assertTrue(callable(w.check))


class LegacyFoundersSettingsTests(unittest.TestCase):
    def test_founders_enabled_is_ignored_without_a_warning(self):
        from config.user_overrides import normalize_user_settings
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            result = normalize_user_settings({
                "founders": {"FOUNDERS_ENABLED": True, "FOUNDERS_TAP_JITTER_PX": 3}})
        self.assertEqual(caught, [])
        self.assertEqual(result, {"founders": {"FOUNDERS_TAP_JITTER_PX": 3}})

    def test_lootbug_founders_snapshots_surviving_overrides_and_drops_retired(self):
        from config.user_overrides import normalize_user_settings, apply_overrides_to_settings
        raw = {
            "lootbug": {"LOOTBUG_TAP_JITTER_PX": 7, "LOOTBUG_LOG_LEVEL_CLICK": "TXT"},
            "lootbug_founders": {
                "LOOTBUG_FOUNDERS_ENABLED": True,
                "LOOTBUG_FOUNDERS_CHECK_INTERVAL_S": 90,
                "LOOTBUG_FOUNDERS_TAP_JITTER_PX": 3,
                "LOOTBUG_FOUNDERS_LOG_LEVEL": "UI",
            },
            "founders": {"FOUNDERS_TAP_JITTER_PX": 5},
        }
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            result = normalize_user_settings(raw)
        self.assertEqual(caught, [])
        self.assertNotIn("lootbug_founders", result)
        # The per-event click level is retired (one level per component): the
        # inherited Lootbug one is dropped with it, not carried over.
        self.assertEqual(result["founders"], {
            "FOUNDERS_TAP_JITTER_PX": 5,
            "FOUNDERS_LOG_LEVEL": "UI",
        })
        self.assertEqual(result["lootbug"], {"LOOTBUG_TAP_JITTER_PX": 7})
        settings = {}
        apply_overrides_to_settings(settings, raw)
        self.assertEqual(settings["FOUNDERS_TAP_JITTER_PX"], 5)
        self.assertEqual(settings["FOUNDERS_LOG_LEVEL"], "UI")
        self.assertNotIn("FOUNDERS_LOG_LEVEL_CLICK", settings)


if __name__ == "__main__":
    unittest.main()
