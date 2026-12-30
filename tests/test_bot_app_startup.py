"""bot_app.run() startup: settings defaults, live feature starts, no ADB."""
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
import config.settings as settings

ROOT = Path(__file__).resolve().parents[1]

LIVE_FEATURES = (
    "workflows", "detect_level", "detect_floor", "floor_auto",
    "items", "emulator_restart", "watch_loop", "mine_holds", "transmute_hold",
    "overlay_guard",
)
REMOVED_FEATURES = ("freebies", "lootbug", "founders", "notices")
# Retired outright (docs/SIMPLIFY_PLAN.md, S6): the module itself is gone.
DELETED_FEATURES = ("smart_craft",)


class BotAppStartupTests(unittest.TestCase):
    def test_run_applies_settings_and_starts_only_live_feature_modules(self):
        # import_module reads sys.modules, as bot_app's own imports do. The package
        # attribute (`from core import x`) can be another copy after a test that
        # loaded a feature with stubbed modules.
        game_state = importlib.import_module("core.game_state")
        self.assertFalse(hasattr(game_state, "start"))

        # Import the features before their core modules are stubbed, so that this
        # file also passes when it runs alone.
        for name in LIVE_FEATURES + REMOVED_FEATURES + ("watch_list",):
            importlib.import_module(f"features.{name}")

        logger = types.ModuleType("core.file_logger")
        logger.file_log = Mock()
        logger.log_exception = Mock()
        logger.bot_log = Mock()
        adb = types.ModuleType("core.adb_helper")
        adb.ensure_connected = Mock(return_value=True)
        adb.get_active_device = Mock(return_value="emulator-test")
        web_app = types.ModuleType("web.app")
        web_app.command_queue = queue.Queue()

        stack = patch.dict(sys.modules, {
            "core.adb_helper": adb, "core.file_logger": logger, "web.app": web_app,
        })
        stack.start()
        self.addCleanup(stack.stop)

        starts = {}
        for name in LIVE_FEATURES:
            module = importlib.import_module(f"features.{name}")
            start = Mock()
            p = patch.object(module, "start", start)
            p.start()
            self.addCleanup(p.stop)
            starts[name] = start
        for name in REMOVED_FEATURES:
            module = importlib.import_module(f"features.{name}")
            self.assertFalse(hasattr(module, "start"), name)
        for name in DELETED_FEATURES:
            with self.subTest(feature=name), self.assertRaises(ModuleNotFoundError):
                importlib.import_module(f"features.{name}")

        had_cfg = hasattr(state, "cfg")
        saved_cfg = getattr(state, "cfg", None)
        saved_state = {
            name: getattr(state, name, None)
            for name in ("detect_level_enabled",
                         "detect_floor_enabled", "star_catcher_enabled",
                         "gem_statistics_enabled", "screenshot_visible")
        }
        saved_suppress = runtime_flags.SUPPRESS_EXCEPTIONS
        self.addCleanup(lambda: setattr(runtime_flags, "SUPPRESS_EXCEPTIONS", saved_suppress))
        for name, value in saved_state.items():
            p = patch.object(state, name, getattr(state, name, None), create=True)
            p.start()
            self.addCleanup(p.stop)

        auto_resume = importlib.import_module("features.auto_resume")
        strategy = importlib.import_module("features.policy.strategy")
        flight_recorder = importlib.import_module("core.flight_recorder")
        stuck_guard = importlib.import_module("core.stuck_guard")
        with (
            patch.object(auto_resume, "startup_pause_requested", return_value=False),
            patch.object(auto_resume, "due", return_value=None),
            patch.object(settings, "DETECT_LEVEL_ENABLED", True),
            patch.object(settings, "DETECT_FLOOR_ENABLED", False),
            patch.object(settings, "STAR_CATCHER_ENABLED", True),
            patch.object(settings, "GEM_STATISTICS_ENABLED_DEFAULT", False),
            patch.object(settings, "SCREENSHOT_VISIBLE_DEFAULT", True),
            patch.object(strategy, "current") as current,
            patch.object(flight_recorder, "log_startup") as recorder,
            patch.object(stuck_guard, "start") as guard,
            patch.object(game_state, "is_game_running", return_value=True) as running,
        ):
            spec = importlib.util.spec_from_file_location("bot_app_under_test", ROOT / "bot_app.py")
            bot_app = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(bot_app)
            sleep = Mock(side_effect=KeyboardInterrupt)
            bot_app.time = types.SimpleNamespace(sleep=sleep)
            with patch("builtins.print", create=True):
                bot_app.run()

        try:
            for name, start in starts.items():
                with self.subTest(feature=name):
                    start.assert_called_once_with()
            current.assert_called_once_with()
            recorder.assert_called_once_with()
            guard.assert_called_once_with()
            running.assert_called_once_with()
            sleep.assert_called_once_with(settings.MAIN_LOOP_TICK)
            self.assertTrue(state.detect_level_enabled)
            self.assertFalse(state.detect_floor_enabled)
            self.assertTrue(state.star_catcher_enabled)
            self.assertFalse(state.gem_statistics_enabled)
            self.assertTrue(state.screenshot_visible)
            self.assertFalse(hasattr(state, "freebies_enabled"))
            self.assertFalse(hasattr(state, "lootbug_enabled"))
            self.assertFalse(hasattr(state, "founders_enabled"))
            self.assertFalse(hasattr(state, "notices_enabled"))
            self.assertFalse(hasattr(state, "smart_craft_enabled"))
        finally:
            for name, value in saved_state.items():
                if hasattr(state, name):
                    setattr(state, name, value)
            if had_cfg:
                state.cfg = saved_cfg
            elif hasattr(state, "cfg"):
                delattr(state, "cfg")


if __name__ == "__main__":
    unittest.main()
