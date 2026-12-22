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
    "challenge_ready", "freebie_gauge", "lootbug_visible", "founders_crate",
    "notice_visible",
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
    "lootbug_visible": 2.0, "founders_crate": 10.0, "notice_visible": 30.0,
}
NEEDS_MINE = {name: name not in ("game_running", "stars", "floor_banner",
                                 "lootbug_visible", "founders_crate",
                                 "notice_visible") for name in ORDER}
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
    "freebie_gauge": ("features.freebies", "check", 10.0, True),
    "lootbug_visible": ("features.lootbug", "check", 2.0, False),
    "founders_crate": ("features.founders", "check", 10.0, False),
    "notice_visible": ("features.notices", "check", 30.0, False),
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

    def test_game_running_row_has_the_gap_hook_wired_to_game_state_on_gap(self):
        from core import game_state
        with patch.object(game_state, "on_gap") as gap, \
                patch.object(watch_list, "_LIST", None):
            w = watch_list.get("game_running")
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
        "freebie_gauge": ("features.freebies", "check"),
        "lootbug_visible": ("features.lootbug", "check"),
        "founders_crate": ("features.founders", "check"),
        "notice_visible": ("features.notices", "check"),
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


class RealWatchListFrameTest(unittest.TestCase):
    """The real watch list on real 1600x900 BGR frames covers every row at
    once (review PR #140: the game_running row gave the BGR frame.img to a
    gray template match and raised on every real frame)."""

    def test_real_watch_list_runs_every_row_at_its_cadence_on_real_bgr_frames(self):
        import collections
        import tempfile
        from pathlib import Path

        import cv2

        import config.settings as s
        from core import frames, game_state
        from features import (buff_zone, detect_floor, detect_level, floors, founders,
                              freebies, lootbug, stars, workflows)

        saved_state = {k: v for k, v in vars(state).items() if not k.startswith("__")}

        def restore_state():
            for key in list(vars(state)):
                if not key.startswith("__") and key not in saved_state:
                    delattr(state, key)
            for key, value in saved_state.items():
                setattr(state, key, value)

        self.addCleanup(restore_state)

        root = Path(__file__).resolve().parent.parent
        data = root / "tests" / "data"
        # Real mine frame with the HUD game-running badge, star buff icon and
        # zodiac telescope box, plus real crops/templates for the converted
        # Freebies, Lootbug, Founders and Notices watcher rows.
        img = cv2.imread(str(data / "targets" / "mine_hud_virgo_floor12.png"))
        self.assertIsNotNone(img)
        self.assertEqual(img.shape, (1600, 900, 3))
        gauge = cv2.imread(str(data / "freebies" / "mine_gauge_full.png"))
        self.assertIsNotNone(gauge)
        x1, y1, x2, y2 = freebies._SHOP_FILL_STRIP
        img[y1:y2, x1:x2] = gauge[y1:y2, x1:x2]
        crate = cv2.imread(str(data / "founders" / "founders_crate_beach.png"))
        self.assertIsNotNone(crate)
        m = founders._find_crate_by_color(crate, (110, 201, 753, 1021))
        self.assertTrue(m["found"], m)
        cx, cy = int(m["cx"]), int(m["cy"])
        img[cy - 80:cy + 80, cx - 80:cx + 80] = crate[cy - 80:cy + 80, cx - 80:cx + 80]
        tpl = cv2.imread(str(root / "images" / "Lootbug" / "lootbug_tpl_1.png"))
        self.assertIsNotNone(tpl)
        h, w = tpl.shape[:2]
        img[750:750 + h, 540:540 + w] = tpl
        notice = cv2.imread(str(root / "images" / "Notices" / "level_frame.png"))
        self.assertIsNotNone(notice)
        img[772:772 + notice.shape[0], :notice.shape[1]] = notice

        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        self.assertTrue(game_state._match(gray)[0]["found"])
        self.assertTrue(floors.star_buff(gray))
        self.assertIsNotNone(floors.hud_sign_crop(img, gray))

        with contextlib.ExitStack() as stack:
            tmp = stack.enter_context(tempfile.TemporaryDirectory())
            stack.enter_context(patch.object(state, "star_floor_active", True, create=True))
            for target, name, value in (
                    (s, "TEMP_DIR", Path(tmp)),
                    (state, "game_running", False),
                    (state, "emulator_restarting", False),
                    (state, "automation_paused", False),
                    (state, "star_catcher_enabled", True),
                    (state, "detect_level_enabled", True),
                    (state, "detect_floor_enabled", True),
                    (state, "current_level", None),
                    (state, "current_level_ts", 0.0),
                    (state, "current_floor", 17),
                    (state, "current_floor_stale", False),
                    (state, "current_floor_source", "look"),
                    (state, "current_floor_ts", 100.0),
                    (state, "detect_floor_next_check_ts", 0.0),
                    (state, "watcher_status", []),
                    (watch_list, "_LIST", None),
                    (frames, "_latest", None),
                    (frames, "_off_mine_ts", 0.0),
                    (frames, "_recent", collections.deque(maxlen=3)),
                    (stars, "_host", stars._Host()),
                    (stars, "bot_log", lambda *a, **k: None),
                    (detect_level, "_started", False),
                    (detect_level, "_digit_templates", detect_level._digit_templates),
                    (detect_level, "_last_error_log_ts", 0.0),
                    (detect_level, "_last_error_reason", ""),
                    (detect_floor, "_pending", None),
                    (detect_floor, "_candidate", None),
                    (detect_floor, "_misses", 0),
                    (detect_floor, "_profiles", detect_floor._profiles),
                    (detect_floor, "_shipped", detect_floor._shipped),
                    (detect_floor, "_learned", detect_floor._learned),
                    (detect_floor, "bot_log", lambda *a, **k: None),
                    (detect_level, "bot_log", lambda *a, **k: None),
                    (buff_zone, "bot_log", lambda *a, **k: None),
                    (floors, "_parked_floor", 17),
                    (floors, "_parked_final", False),
                    (floors, "_hud_sign", {
                        "floor": None, "ref": None, "cand": None,
                        "misses": 0, "frame_ts": 0.0, "rotated": False}),
                    (floors, "_buff_misses", 0),
                    (floors, "_buff_miss_since", 0.0),
                    (floors, "_buff_eval_ts", 0.0),
                    (floors, "bot_log", lambda *a, **k: None),
                    (lootbug, "_grainbow_floor", lambda: False),
                    (freebies, "_gauge_failures", 0),
                    (freebies, "_gauge_fail_log_ts", 0.0),
                    (freebies, "_gauge_full_episode", False),
                    (freebies, "bot_log", lambda *a, **k: None),
                    (founders, "bot_log", lambda *a, **k: None),
                    (workflows, "on_watcher_hit", Mock())):
                stack.enter_context(patch.object(target, name, value))
            buff_zone.reset()
            try:
                detect_level.start()
                detect_floor.load_profiles()
                ws = watch_list.watchers()
                times = [100.0 + i for i in range(32)]
                for t in times:
                    frame = make_frame(img, ts=t, on_mine=True, gray=gray)
                    frames.publish(frame)
                    watch_list.run(frame, now=t)
            finally:
                buff_zone.reset()

            self.assertTrue(state.game_running)
            self.assertTrue(floors._hud_sign["ref"] is not None)
            self.assertFalse(floors._hud_sign["rotated"])
            self.assertEqual(floors._buff_eval_ts, times[-1])
            self.assertTrue(state.star_floor_active)
            hit_names = {c.args[0] for c in workflows.on_watcher_hit.call_args_list}
            for name in ("lootbug_visible", "founders_crate",
                         "freebie_gauge", "notice_visible"):
                self.assertIn(name, hit_names)
            for w in ws:
                with self.subTest(name=w.name):
                    self.assertEqual(w.errors, 0, w.last_error)
                    last = 0.0
                    expected = 0
                    seq = times if w.name == "game_running" else times[1:]
                    for t in seq:
                        if w.every_s <= 0 or t - last >= w.every_s:
                            expected += 1
                            last = t
                    self.assertEqual(w.runs, expected)


if __name__ == "__main__":
    unittest.main()
