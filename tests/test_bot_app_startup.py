"""bot_app.run() startup wiring without ADB, feature workers or the UI."""
import importlib
import importlib.util
import queue
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import config.app_state as state
import config.runtime_flags as runtime_flags

ROOT = Path(__file__).resolve().parents[1]

FEATURES = (
    "freebies", "lootbug", "founders", "notices", "workflows", "detect_level",
    "detect_floor", "smart_craft", "floor_auto", "items", "emulator_restart",
    "watch_loop", "mine_holds", "transmute_hold", "overlay_guard",
)


class BotAppStartupTests(unittest.TestCase):
    def test_run_arms_features_without_starting_converted_threads(self):
        from core import game_state

        self.assertFalse(hasattr(game_state, "start"))
        logger = types.ModuleType("core.file_logger")
        logger.file_log = Mock()
        logger.log_exception = Mock()
        logger.bot_log = Mock()
        adb = types.ModuleType("core.adb_helper")
        adb.ensure_connected = Mock(return_value=True)
        adb.get_active_device = Mock(return_value="emulator-test")
        web_app = types.ModuleType("web.app")
        web_app.command_queue = queue.Queue()

        starts = {}
        stack = patch.dict(sys.modules, {
            "core.adb_helper": adb, "core.file_logger": logger, "web.app": web_app,
        })
        stack.start()
        self.addCleanup(stack.stop)
        for name in FEATURES:
            module = importlib.import_module(f"features.{name}")
            start = Mock()
            p = patch.object(module, "start", start)
            p.start()
            self.addCleanup(p.stop)
            starts[name] = start
        from features import auto_resume
        for target, name, value in (
                (auto_resume, "startup_pause_requested", Mock(return_value=False)),
                (state, "cfg", getattr(state, "cfg", None)),
                (runtime_flags, "SUPPRESS_EXCEPTIONS", runtime_flags.SUPPRESS_EXCEPTIONS)):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        for name in ("freebies_enabled", "lootbug_enabled", "founders_enabled",
                     "notices_enabled", "smart_craft_enabled", "detect_level_enabled",
                     "detect_floor_enabled", "star_catcher_enabled",
                     "gem_statistics_enabled", "screenshot_visible"):
            p = patch.object(state, name, getattr(state, name, None))
            p.start()
            self.addCleanup(p.stop)
        from features.policy import strategy
        from core import flight_recorder, stuck_guard
        with patch.object(strategy, "current") as current, \
                patch.object(flight_recorder, "log_startup") as recorder, \
                patch.object(stuck_guard, "start") as guard:
            spec = importlib.util.spec_from_file_location("bot_app_under_test", ROOT / "bot_app.py")
            bot_app = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(bot_app)
            sleep = Mock(side_effect=KeyboardInterrupt)
            bot_app.time = types.SimpleNamespace(sleep=sleep)
            with patch("builtins.print"):
                bot_app.run()
        for name, start in starts.items():
            with self.subTest(feature=name):
                start.assert_called_once_with()
        current.assert_called_once_with()
        recorder.assert_called_once_with()
        guard.assert_called_once_with()
        sleep.assert_called()


if __name__ == "__main__":
    unittest.main()
