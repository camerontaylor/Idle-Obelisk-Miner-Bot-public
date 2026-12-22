"""The one watch list (features/watch_list.py, PR 3): table values, order,
shipped trigger names, real-list wiring and the new gating (stars off,
paused, game off, gap)."""
import contextlib
import inspect
import unittest
from unittest.mock import Mock, patch

import config.app_state as state
from config import config_workflows as cw
from features import watch_list, watchers
from tests.frame_helpers import make_frame

ORDER = (
    "game_running", "stars", "floor_banner", "sign_rotation", "floor_look",
    "level", "prestige_level",
    "star_buff_start", "star_buff_end", "exp_buff", "buff_bomb_recharge",
    "starburst_buff", "resource_panel", "buff_zone_capture", "drone_pause",
    "super_star_log", "rainbow", "stats_panel_closed",
    "challenge_ready", "freebie_gauge",
)
EVERY_S = {
    "game_running": 1.5,
    "stars": 0.0, "floor_banner": 0.0, "sign_rotation": 0.0,
    "floor_look": 1.0, "level": 5.0, "prestige_level": 5.0,
    "star_buff_start": 0.0, "star_buff_end": 0.0,
    "exp_buff": 0.0, "buff_bomb_recharge": 0.0, "starburst_buff": 0.0,
    "resource_panel": 0.0, "buff_zone_capture": 1.0, "drone_pause": 2.0,
    "super_star_log": 2.0, "rainbow": 2.0, "stats_panel_closed": 30.0,
    "challenge_ready": 30.0, "freebie_gauge": 10.0,
}
CHECKS = {
    "game_running": ("core.game_state", "check", 1.5, False),
    "stars": ("features.stars", "check", 0.0, False),
    "floor_banner": ("features.detect_floor", "offer_frame", 0.0, False),
    "sign_rotation": ("features.floors", "sign_rotation_check", 0.0, True),
    "floor_look": ("features.detect_floor", "floor_look", 1.0, True),
    "level": ("features.detect_level", "level_detect", 5.0, True),
    "prestige_level": ("features.detect_level", "prestige_level_detect", 5.0, True),
    "star_buff_start": ("features.buff_zone", "star_buff_start_detect", 0.0, True),
    "star_buff_end": ("features.floors", "star_buff_end_detect", 0.0, True),
    "exp_buff": ("features.buff_zone", "exp_buff_detect", 0.0, True),
    "buff_bomb_recharge": ("features.buff_zone", "recharge_detect", 0.0, True),
    "starburst_buff": ("features.buff_zone", "starburst_detect", 0.0, True),
    "resource_panel": ("features.resource_panel", "log_detect", 0.0, True),
    "buff_zone_capture": ("features.buff_zone", "capture_detect", 1.0, True),
    "drone_pause": ("features.drone_pause", "detect", 2.0, True),
    "super_star_log": ("features.catcher", "super_star_detect", 2.0, True),
    "rainbow": ("features.catcher", "rainbow_detect", 2.0, True),
    "stats_panel_closed": ("features.buff_zone", "panel_closed_detect", 30.0, True),
    "challenge_ready": ("features.challenges", "detect", 30.0, True),
    # Temporary wrapper until the freebies workflow carries the row in PR 5.
    "freebie_gauge": ("features.watch_list", "_freebie_gauge", 10.0, True),
}


class WatchListTableTest(unittest.TestCase):
    def test_stars_row_has_the_gap_hook_wired_to_stars_on_gap(self):
        from features import stars
        with patch.object(stars, "on_gap") as gap, \
                patch.object(watch_list, "_LIST", None):
            w = watch_list.get("stars")
            self.assertTrue(callable(w.check))
            w.on_gap()
        gap.assert_called_once_with()

    def test_one_table_in_run_order_with_game_running_then_stars(self):
        ws = watch_list.watchers()
        self.assertEqual(tuple(w.name for w in ws), ORDER)
        self.assertEqual([w.name for w in ws[:2]], ["game_running", "stars"])
        self.assertEqual(watch_list.names(), ORDER)
        self.assertEqual(len(set(ORDER)), len(ORDER))
        self.assertFalse(hasattr(watchers, "NAMES"))
        self.assertFalse(hasattr(watch_list, "WATCHERS"))

    def test_every_row_names_its_detector_every_s_and_needs_mine(self):
        import importlib
        for w in watch_list.watchers():
            with self.subTest(name=w.name):
                module_name, attr, every_s, needs_mine = CHECKS[w.name]
                module = importlib.import_module(module_name)
                self.assertIs(w.check, getattr(module, attr))
                self.assertEqual(w.every_s, EVERY_S[w.name])
                self.assertEqual(w.every_s, every_s)
                self.assertIs(w.needs_mine, needs_mine)
                self.assertTrue(w.says)

    def test_every_check_takes_a_frame_and_the_old_api_is_gone(self):
        for w in watch_list.watchers():
            self.assertTrue(callable(w.check), w.name)
            params = list(inspect.signature(w.check).parameters.values())
            self.assertEqual(len(params), 1, w.name)
        for gone in ("act", "fast", "observe_only", "error_log"):
            self.assertFalse(hasattr(watch_list.watchers()[0], gone), gone)
        for gone in ("register", "registered", "_registry"):
            self.assertFalse(hasattr(watchers, gone), gone)

    def test_every_watcher_named_in_a_shipped_trigger_exists(self):
        named = set()
        for wf in cw.WORKFLOWS.values():
            for trigger in wf.get("triggers") or []:
                if isinstance(trigger, dict) and "watcher" in trigger:
                    named.add(trigger["watcher"])
        self.assertTrue(named)
        self.assertEqual(named - set(watch_list.names()), set())
        sign = next(t for t in cw.WORKFLOWS["floor_manager"]["triggers"]
                    if t.get("watcher") == "sign_rotation")
        self.assertEqual((sign["priority"], sign["expires_s"]), ("urgent", 60.0))


class WatchListWiringTest(unittest.TestCase):
    """The real table calls the feature detectors, including the two
    needs_mine=False rows and the floor banner's on_mine flag."""

    SPEC = {
        "game_running": ("core.game_state", "check"),
        "stars": ("features.stars", "check"),
        "floor_banner": ("features.detect_floor", "offer_frame"),
        "sign_rotation": ("features.floors", "sign_rotation_check"),
        "floor_look": ("features.detect_floor", "floor_look"),
        "level": ("features.detect_level", "level_detect"),
        "prestige_level": ("features.detect_level", "prestige_level_detect"),
        "star_buff_start": ("features.buff_zone", "star_buff_start_detect"),
        "star_buff_end": ("features.floors", "star_buff_end_detect"),
        "exp_buff": ("features.buff_zone", "exp_buff_detect"),
        "buff_bomb_recharge": ("features.buff_zone", "recharge_detect"),
        "starburst_buff": ("features.buff_zone", "starburst_detect"),
        "resource_panel": ("features.resource_panel", "log_detect"),
        "buff_zone_capture": ("features.buff_zone", "capture_detect"),
        "drone_pause": ("features.drone_pause", "detect"),
        "super_star_log": ("features.catcher", "super_star_detect"),
        "rainbow": ("features.catcher", "rainbow_detect"),
        "stats_panel_closed": ("features.buff_zone", "panel_closed_detect"),
        "challenge_ready": ("features.challenges", "detect"),
        "freebie_gauge": ("features.freebies", "gauge_detect"),
    }

    def build_mocked(self, errors=None):
        errors = errors or {}
        import importlib
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(state, "game_running", True))
        stack.enter_context(patch.object(watch_list, "_LIST", None))
        mocks = {}
        for key, (module_name, attr) in self.SPEC.items():
            mod = importlib.import_module(module_name)
            mock = Mock(return_value=None, side_effect=errors.get(key))
            stack.enter_context(patch.object(mod, attr, mock))
            mocks[key] = mock
        return mocks, watch_list.watchers()

    def test_every_real_row_calls_its_check_with_the_frame(self):
        mocks, ws = self.build_mocked()
        frame = make_frame(object(), ts=100.0)
        watch_list.run(frame, now=100.0)
        for w in ws:
            self.assertTrue(callable(w.check), w.name)
        for w in ws:
            mock = mocks[w.name]
            if w.name == "freebie_gauge":
                mock.assert_called_once_with(frame.img, frame.gray, frame.ts)
            else:
                mock.assert_called_once_with(frame)

    def test_each_frame_is_offered_to_the_floor_tracker(self):
        mocks, _ws = self.build_mocked()
        frames = [make_frame(object(), ts=100.0 + 0.43 * i) for i in range(3)]
        for frame in frames:
            watch_list.run(frame, now=frame.ts)
        self.assertEqual(mocks["floor_banner"].call_args_list,
                         [unittest.mock.call(f) for f in frames])

    def test_off_mine_reaches_the_floor_banner_with_false_and_skips_mine_checks(self):
        mocks, _ws = self.build_mocked()
        frame = make_frame(object(), ts=100.0, on_mine=False)
        watch_list.run(frame, now=100.0)
        self.assertEqual(mocks["stars"].call_args.args, (frame,))
        self.assertEqual(mocks["floor_banner"].call_args.args, (frame,))
        self.assertFalse(mocks["floor_banner"].call_args.args[0].on_mine)
        for w in watch_list.watchers():
            if w.needs_mine:
                mocks[w.name].assert_not_called()

    def test_hud_frame_is_offered_only_on_mine_frames(self):
        mocks, _ws = self.build_mocked()
        on = [make_frame(object(), ts=t, on_mine=True) for t in (100.0, 102.0)]
        off = make_frame(object(), ts=101.0, on_mine=False)
        for frame in (on[0], off, on[1]):
            watch_list.run(frame, now=frame.ts)
        self.assertEqual(mocks["sign_rotation"].call_args_list,
                         [unittest.mock.call(on[0]), unittest.mock.call(on[1])])
        self.assertEqual([c.args[0].on_mine for c in mocks["floor_banner"].call_args_list],
                         [True, False, True])

    def test_a_floor_tracker_error_does_not_stop_the_watch_list(self):
        mocks, _ws = self.build_mocked(errors={"floor_banner": RuntimeError("boom")})
        frame = make_frame(object(), ts=100.0)
        watch_list.run(frame, now=100.0)
        self.assertEqual(mocks["stars"].call_args.args, (frame,))
        self.assertEqual(mocks["sign_rotation"].call_args.args, (frame,))
        self.assertEqual(watch_list.get("floor_banner").errors, 1)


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
        self.fake = fake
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
            watch_list.run(make_frame(object()), now=1.0)
        self.assertEqual(self.seen, ["stars", "other"])

    def test_paused_still_runs_checks(self):
        with patch.object(state, "automation_paused", True):
            watch_list.run(make_frame(object()), now=1.0)
        self.assertEqual(self.seen, ["stars", "other"])

    def test_game_not_running_runs_no_check_only_gap_hooks(self):
        with patch.object(state, "game_running", False):
            watch_list.run(make_frame(object()), now=1.0)
        self.assertEqual(self.seen, [])
        self.assertEqual(self.gaps, ["stars", "other"])

    def test_no_frame_runs_no_check_only_gap_hooks(self):
        watch_list.run(None, now=1.0)
        self.assertEqual(self.seen, [])
        self.assertEqual(self.gaps, ["stars", "other"])

    def test_first_start_runs_only_game_running_then_the_next_frame_resumes(self):
        calls = []

        def game_check(frame):
            calls.append("game_running")
            state.game_running = True

        fake = [watchers.Watcher("game_running", game_check, every_s=1.5, needs_mine=False)] + self.fake
        with patch.object(state, "game_running", False), \
                patch.object(watch_list, "_LIST", fake):
            frame = make_frame(object(), on_mine=False)
            watch_list.run(frame, now=100.0)
            self.assertEqual(calls, ["game_running"])
            self.assertEqual(self.seen, [])
            self.assertEqual(self.gaps, ["stars", "other"])
            watch_list.run(make_frame(object(), ts=102.0), now=102.0)
        self.assertEqual(calls, ["game_running", "game_running"])
        self.assertEqual(self.seen, ["stars", "other"])

    def test_emulator_restart_turns_game_running_back_on_after_a_frame_returns(self):
        calls = []

        def game_check(frame):
            calls.append("game_running")
            state.game_running = True

        fake = [watchers.Watcher("game_running", game_check, every_s=1.5, needs_mine=False)] + self.fake
        with patch.object(state, "game_running", False), \
                patch.object(watch_list, "_LIST", fake):
            watch_list.run(None, now=99.0)          # no capture during restart
            self.assertEqual(calls, [])
            self.assertEqual(self.gaps, ["stars", "other"])
            self.gaps.clear()
            watch_list.run(make_frame(object(), on_mine=False), now=100.0)
            self.assertEqual(calls, ["game_running"])
            watch_list.run(make_frame(object(), ts=102.0), now=102.0)
        self.assertEqual(calls, ["game_running", "game_running"])
        self.assertEqual(self.seen, ["stars", "other"])


if __name__ == "__main__":
    unittest.main()
