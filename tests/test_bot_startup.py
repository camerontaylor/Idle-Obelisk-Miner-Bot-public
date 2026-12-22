"""bot_app.run() startup must read the settings module, not the config package."""
import importlib
import queue
import sys
import types
import unittest
from unittest.mock import patch

import config.settings as settings
from config import app_state as state


STARTS = (
    "features.workflows.start",
    "features.detect_level.start",
    "features.detect_floor.start",
    "features.smart_craft.start",
    "features.floor_auto.start",
    "features.items.start",
    "features.emulator_restart.start",
    "features.watch_loop.start",
    "features.mine_holds.start",
    "features.transmute_hold.start",
    "features.overlay_guard.start",
)


class BotStartupTest(unittest.TestCase):
    def test_run_applies_startup_defaults_and_starts_features(self):
        saved_state = {
            key: getattr(state, key)
            for key in ("smart_craft_enabled", "detect_level_enabled",
                        "detect_floor_enabled", "star_catcher_enabled",
                        "gem_statistics_enabled", "screenshot_visible")
        }
        had_cfg = hasattr(state, "cfg")
        saved_cfg = getattr(state, "cfg", None)
        fake_web_app = types.ModuleType("web.app")
        fake_web_app.command_queue = queue.Queue()
        old_bot_app = sys.modules.pop("bot_app", None)
        try:
            with (
                patch("core.adb_helper.ensure_connected", return_value=True),
                patch("core.adb_helper.get_active_device", return_value="test-device"),
                patch("core.file_logger.file_log"),
                patch("core.file_logger.log_exception"),
                patch("core.file_logger.bot_log"),
            ):
                bot_app = importlib.import_module("bot_app")

            patches = [
                patch("features.auto_resume.startup_pause_requested", return_value=False),
                patch("features.policy.strategy.current", return_value=None),
                patch("core.flight_recorder.log_startup"),
                patch("core.stuck_guard.start"),
                patch("core.game_state.is_game_running", side_effect=KeyboardInterrupt),
                patch.dict(sys.modules, {"web.app": fake_web_app}),
                patch.object(settings, "SMART_CRAFT_ENABLED", False),
                patch.object(settings, "DETECT_LEVEL_ENABLED", True),
                patch.object(settings, "DETECT_FLOOR_ENABLED", True),
                patch.object(settings, "STAR_CATCHER_ENABLED", True),
                patch.object(settings, "GEM_STATISTICS_ENABLED_DEFAULT", True),
                patch.object(settings, "SCREENSHOT_VISIBLE_DEFAULT", True),
                patch.object(bot_app, "file_log"),
                patch.object(bot_app, "bot_log"),
            ]
            starts = []
            for target in STARTS:
                p = patch(target, side_effect=lambda target=target: starts.append(target))
                patches.append(p)
            with patches[0]:
                for p in patches[1:]:
                    p.start()
                try:
                    bot_app.run()
                finally:
                    for p in reversed(patches[1:]):
                        p.stop()

            self.assertEqual(starts, list(STARTS))
            self.assertFalse(state.smart_craft_enabled)
            self.assertTrue(state.detect_level_enabled)
            self.assertTrue(state.detect_floor_enabled)
            self.assertTrue(state.star_catcher_enabled)
            self.assertTrue(state.gem_statistics_enabled)
            self.assertTrue(state.screenshot_visible)
        finally:
            for key, value in saved_state.items():
                setattr(state, key, value)
            if had_cfg:
                state.cfg = saved_cfg
            elif hasattr(state, "cfg"):
                del state.cfg
            sys.modules.pop("bot_app", None)
            if old_bot_app is not None:
                sys.modules["bot_app"] = old_bot_app


if __name__ == "__main__":
    unittest.main()
