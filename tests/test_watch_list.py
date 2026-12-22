"""The one watch list (features/watch_list.py, PR 3): table values, order,
shipped trigger names and the new gating (stars off, paused, game off, gap)."""
import inspect
import types
import unittest
from unittest.mock import Mock, patch

import config.app_state as state
from config import config_workflows as cw
from core.frames import Frame
from features import watch_list, watchers

ORDER = (
    "stars", "floor_banner", "sign_rotation", "prestige_level",
    "star_buff_start", "star_buff_end", "exp_buff", "buff_bomb_recharge",
    "starburst_buff", "resource_panel", "buff_zone_capture", "drone_pause",
    "super_star_log", "rainbow_burst_log", "stats_panel_closed",
    "challenge_ready", "freebie_gauge", "lootbug_visible",
    "founders_crate", "notice_visible",
)
EVERY_S = {
    "stars": 0.0, "floor_banner": 0.0, "sign_rotation": 0.0,
    "prestige_level": 5.0, "star_buff_start": 0.0, "star_buff_end": 0.0,
    "exp_buff": 0.0, "buff_bomb_recharge": 0.0, "starburst_buff": 0.0,
    "resource_panel": 0.0, "buff_zone_capture": 1.0, "drone_pause": 2.0,
    "super_star_log": 2.0, "rainbow_burst_log": 2.0, "stats_panel_closed": 30.0,
    "challenge_ready": 30.0, "freebie_gauge": 10.0,
    "lootbug_visible": 2.0,
    "founders_crate": 10.0,
    "notice_visible": 300.0,
}
NEEDS_MINE = {name: name not in ("stars", "floor_banner", "lootbug_visible", "founders_crate",
                                 "notice_visible") for name in ORDER}


def frame(on_mine=True, ts=100.0):
    return Frame(object(), object(), on_mine, ts - 0.1, ts)


class WatchListTableTest(unittest.TestCase):
    def test_stars_row_has_the_gap_hook_wired_to_stars_on_gap(self):
        from features import stars
        w = watch_list.get("stars")
        self.assertTrue(callable(w.check))
        with patch.object(stars, "on_gap") as gap:
            w.on_gap()
        gap.assert_called_once_with()

    def test_one_table_in_run_order_with_stars_first(self):
        ws = watch_list.WATCHERS
        self.assertEqual(tuple(w.name for w in ws), ORDER)
        self.assertEqual(ws[0].name, "stars")
        self.assertEqual(watchers.NAMES, ORDER)
        self.assertEqual(len(set(ORDER)), len(ORDER))

    def test_every_table_value_every_s_and_needs_mine(self):
        for w in watch_list.WATCHERS:
            with self.subTest(name=w.name):
                self.assertEqual(w.every_s, EVERY_S[w.name])
                self.assertIs(w.needs_mine, NEEDS_MINE[w.name])
                self.assertTrue(w.says)

    def test_every_check_takes_a_frame_and_the_old_api_is_gone(self):
        for w in watch_list.WATCHERS:
            params = list(inspect.signature(w.check).parameters.values())
            self.assertEqual(len(params), 1, w.name)
        for gone in ("act", "fast", "observe_only", "error_log"):
            self.assertFalse(hasattr(watch_list.WATCHERS[0], gone), gone)
        for gone in ("register", "registered", "_registry"):
            self.assertFalse(hasattr(watchers, gone), gone)

    def test_every_watcher_named_in_a_shipped_trigger_exists(self):
        named = set()
        for wf in cw.WORKFLOWS.values():
            for trigger in wf.get("triggers") or []:
                if isinstance(trigger, dict) and "watcher" in trigger:
                    named.add(trigger["watcher"])
        self.assertTrue(named)
        self.assertEqual(named - set(watchers.NAMES), set())
        sign = next(t for t in cw.WORKFLOWS["floor_manager"]["triggers"]
                    if t.get("watcher") == "sign_rotation")
        self.assertEqual((sign["priority"], sign["expires_s"]), ("urgent", 60.0))


class WatchListGatingTest(unittest.TestCase):
    def setUp(self):
        self.seen = []
        self.gaps = []
        fake = [
            watchers.Watcher("stars", lambda f: self.seen.append("stars"), needs_mine=False,
                             on_gap=lambda: self.gaps.append("stars")),
            watchers.Watcher("other", lambda f: self.seen.append("other"),
                             on_gap=lambda: self.gaps.append("other")),
        ]
        for target, name, value in ((state, "game_running", True),
                                    (state, "star_catcher_enabled", True),
                                    (state, "automation_paused", False)):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(watch_list, "_LIST", fake)
        p.start()
        self.addCleanup(p.stop)

    def test_stars_off_still_runs_every_other_watcher(self):
        with patch.object(state, "star_catcher_enabled", False):
            watch_list.run(frame(), now=1.0)
        self.assertEqual(self.seen, ["stars", "other"])

    def test_paused_still_runs_checks(self):
        with patch.object(state, "automation_paused", True):
            watch_list.run(frame(), now=1.0)
        self.assertEqual(self.seen, ["stars", "other"])

    def test_game_not_running_runs_no_check_only_gap_hooks(self):
        with patch.object(state, "game_running", False):
            watch_list.run(frame(), now=1.0)
        self.assertEqual(self.seen, [])
        self.assertEqual(self.gaps, ["stars", "other"])

    def test_no_frame_runs_no_check_only_gap_hooks(self):
        watch_list.run(None, now=1.0)
        self.assertEqual(self.seen, [])
        self.assertEqual(self.gaps, ["stars", "other"])


if __name__ == "__main__":
    unittest.main()
