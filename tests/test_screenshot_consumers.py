"""Screenshot consumers and config integration, without starting bot workers."""
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

import config
from flask import Flask
import numpy as np

from config.user_overrides import apply_overrides_to_settings, normalize_user_settings
from test_screen_cache import load, ROOT, png


class WorkflowScreenshotTests(unittest.TestCase):
    def setUp(self):
        settings = types.ModuleType("config.settings")
        state = types.ModuleType("config.app_state")
        stubs = {"config.settings": settings, "config.app_state": state}
        for name, attrs in {
            "core.screen_cache": {"get_screen": Mock(return_value=(None, 0, 0))},
            "core.file_logger": {"bot_log": Mock()},
            "core.vision": {"find_template": Mock()},
            "core.rotation_cache": {"find_template_rotating": Mock()},
            "core.tapper": {"tap": Mock()},
            "core.scroll": {"scroll": Mock()},
            "core.adb_helper": {"adb": Mock()},
            "core.game_state": {"is_game_running": Mock()},
            "config.config_workflows": {"WORKFLOWS": {}},
        }.items():
            module = types.ModuleType(name)
            module.__dict__.update(attrs)
            stubs[name] = module
        with patch.dict(sys.modules, stubs), \
             patch.object(config, "settings", settings, create=True), \
             patch.object(config, "app_state", state, create=True):
            self.workflow = load("workflow_capture_under_test", "features/workflows.py")

    def test_rainbow_failed_capture_never_reads_old_png(self):
        with patch.object(self.workflow.cv2, "imread") as imread:
            self.assertFalse(self.workflow._step_rainbow_check({"roi": [0, 0, 12, 8]}, {}))
        self.workflow.get_screen.assert_called_once_with("wf_scr", max_age=0.0, force=True, color=True)
        imread.assert_not_called()

    def test_rainbow_uses_validated_color_snapshot_and_retains_cache_option(self):
        self.workflow.get_screen.return_value = (np.full((8, 12, 3), 50, dtype=np.uint8), 12, 8)
        self.assertTrue(self.workflow._step_rainbow_check(
            {"roi": [0, 0, 12, 8], "use_prev_screenshot": True, "optional": True}, {}))
        self.workflow.get_screen.assert_called_once_with("wf_scr", max_age=2.0, force=False, color=True)

    def test_template_rotating_and_if_keep_workflow_slot(self):
        self.assertFalse(self.workflow._step_click_template({"template": "x"}, {}))
        self.assertFalse(self.workflow._step_click_rotating({"template": "x"}, {}))
        self.assertEqual(self.workflow._eval_condition(
            {"kind": "template_not_visible", "template": "x"}, {}, False, "false"), (False, False))
        self.assertEqual(self.workflow.get_screen.call_count, 3)
        for call in self.workflow.get_screen.call_args_list:
            self.assertEqual(call.args, ("wf_scr",))
            self.assertTrue(call.kwargs["force"])
        self.workflow.tap.assert_not_called()


class ConsumerSlotTests(unittest.TestCase):
    def setUp(self):
        self.settings = types.ModuleType("config.settings")
        self.settings.FREEBIES_CHECK_INTERVAL_S_FIRST = 300
        self.settings.FREEBIES_CHECK_INTERVAL_S_SLOW = 900
        self.settings.FREEBIES_SAFETY_INTERVAL_S = 10800
        self.settings.FREEBIES_GAUGE_TRIGGER = 0.75
        state = types.ModuleType("config.app_state")
        self.cache = types.ModuleType("core.screen_cache")
        self.cache.get_screen = Mock(return_value=(None, 0, 0))
        self.cache.get_latest_cached_screen = Mock(return_value=(None, 0, 0, None, None))
        stubs = {"config.settings": self.settings, "config.app_state": state,
                 "core.screen_cache": self.cache}
        for name, attrs in {
            "core.file_logger": {"bot_log": Mock()},
            "core.vision": {"find_template": Mock()},
            "core.tapper": {"tap": Mock()},
            "core.scroll": {"scroll_up": Mock(), "scroll_down": Mock()},
            "core.game_state": {"is_game_running": Mock()},
        }.items():
            module = types.ModuleType(name)
            module.__dict__.update(attrs)
            stubs[name] = module
        with patch.dict(sys.modules, stubs), \
             patch.object(config, "settings", self.settings, create=True), \
             patch.object(config, "app_state", state, create=True):
            self.freebies = load("freebies_capture_under_test", "features/freebies.py")
            self.level = load("level_capture_under_test", "features/detect_level.py")

    def test_freebies_always_requests_fresh_own_full_screenshot(self):
        self.assertIsNone(self.freebies._fresh_screen())
        self.cache.get_screen.assert_called_once_with("freebie_scr", max_age=0.0, force=True, color=True)
        self.freebies.tap.assert_not_called()

    def test_level_uses_only_cache_before_capturing_own_slot(self):
        self.assertEqual(self.level._get_screen_for_scan(), (None, "level_scr"))
        self.cache.get_latest_cached_screen.assert_called_once_with(["level_scr"], 15.0)
        self.cache.get_screen.assert_called_once_with("level_scr", max_age=0.0, force=True)

    def test_level_reuses_shared_frame_without_capture(self):
        image = np.zeros((8, 12), dtype=np.uint8)
        self.cache.get_latest_cached_screen.return_value = (image, 12, 8, "freebie_scr", 1.5)
        result, slot = self.level._get_screen_for_scan()
        self.assertIs(result, image)
        self.assertEqual(slot, "freebie_scr")
        self.cache.get_screen.assert_not_called()


class ScreenshotConfigTests(unittest.TestCase):
    def test_valid_overrides_roundtrip_and_defaults_do_not_require_json_migration(self):
        values = {"SCREENSHOT_CAPTURE_ATTEMPTS": 3, "SCREENSHOT_RETRY_DELAY_S": 0.4,
                  "SCREENSHOT_LOG_LEVEL": "FULL", "SCREENSHOT_LOG_CACHE_HITS": True}
        target = {}
        apply_overrides_to_settings(target, {"screenshot_capture": values})
        self.assertEqual(target, values)
        self.assertEqual(normalize_user_settings({}), {})

    def test_invalid_values_are_rejected(self):
        for key, values in {
            "SCREENSHOT_CAPTURE_ATTEMPTS": [0, 6, 1.5, True, "2", float("nan")],
            "SCREENSHOT_RETRY_DELAY_S": [-0.1, 11, True, "0.2", float("inf"), float("nan")],
            "SCREENSHOT_LOG_LEVEL": ["DEBUG", None],
            "SCREENSHOT_LOG_CACHE_HITS": ["false", 1, None],
        }.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    normalize_user_settings({"screenshot_capture": {key: value}})

    def test_api_exposes_options_saves_and_rejects_invalid_without_overwrite(self):
        api = load("screenshot_config_api_under_test", "web/config_api.py")
        # Keep this independent of the user's future screenshot overrides.
        from config import settings as runtime_settings
        settings = types.ModuleType("config.settings")
        settings.__dict__.update(vars(runtime_settings))
        settings.SCREENSHOT_CAPTURE_ATTEMPTS = 2
        settings.SCREENSHOT_RETRY_DELAY_S = 0.2
        settings.SCREENSHOT_LOG_LEVEL = "TXT"
        settings.SCREENSHOT_LOG_CACHE_HITS = False
        settings.SCREENSHOT_CAPTURE_METHOD = "exec_out"
        (ROOT / "temp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "temp", prefix="screenshot-api-tests-") as folder:
            root = Path(folder)
            (root / "config").mkdir()
            path = root / "config/user_settings.json"
            path.write_text("{}", encoding="utf-8")
            app = Flask(__name__)
            app.register_blueprint(api.config_bp)
            with patch.object(api, "BASE_DIR", root), patch.object(api, "_push_log"), \
                 patch.object(config, "settings", settings, create=True):
                client = app.test_client()
                response = client.get("/api/config/settings")
                self.assertEqual(response.status_code, 200)
                options = response.get_json()["screenshot_capture"]
                self.assertEqual(options, {"SCREENSHOT_CAPTURE_ATTEMPTS": 2, "SCREENSHOT_RETRY_DELAY_S": 0.2,
                                           "SCREENSHOT_LOG_LEVEL": "TXT", "SCREENSHOT_LOG_CACHE_HITS": False,
                                           "SCREENSHOT_CAPTURE_METHOD": "exec_out"})
                options["SCREENSHOT_CAPTURE_ATTEMPTS"] = 3
                self.assertEqual(client.post("/api/config/settings", json={"screenshot_capture": options}).status_code, 200)
                original = path.read_bytes()
                options["SCREENSHOT_CAPTURE_ATTEMPTS"] = 0
                self.assertEqual(client.post("/api/config/settings", json={"screenshot_capture": options}).status_code, 400)
                self.assertEqual(path.read_bytes(), original)
                options["SCREENSHOT_CAPTURE_ATTEMPTS"] = 3
                options["SCREENSHOT_CAPTURE_METHOD"] = "ftp"
                self.assertEqual(client.post("/api/config/settings", json={"screenshot_capture": options}).status_code, 400)
                self.assertEqual(path.read_bytes(), original)


class ViewerRouteTests(unittest.TestCase):
    def test_response_streams_owned_bytes_without_starting_bot_or_using_adb(self):
        cache = types.ModuleType("core.screen_cache")
        cache.latest_cached_png = Mock(return_value=(png(), "game_scr.png"))
        # Importing web.app defines routes; it does not call run_server.
        web = load("screenshot_web_under_test", "web/app.py")
        with patch.dict(sys.modules, {"core.screen_cache": cache}), \
             patch.object(web, "enforce_dashboard_access_policy", return_value=None):
            client = web.app.test_client()
            response = client.get("/api/screenshot")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data, png())
            self.assertEqual(response.mimetype, "image/png")
            self.assertEqual(response.cache_control.max_age, 0)
            cache.latest_cached_png.return_value = (None, None)
            self.assertEqual(client.get("/api/screenshot").status_code, 404)
        self.assertIsNone(web._bot_thread)


if __name__ == "__main__":
    unittest.main()
