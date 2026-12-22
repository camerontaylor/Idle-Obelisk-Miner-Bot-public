"""Freebies gauge watcher and bounded Store visit, without ADB or a bot."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

import cv2

from tests.frame_helpers import make_frame
import test_screenshot_consumers as consumers

ROOT = Path(__file__).resolve().parent.parent


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def real_shop_fill(img):
    x1, y1, x2, y2 = 717, 1474, 732, 1552
    if getattr(img, "ndim", 0) != 3 or img.shape[0] < 1600 or img.shape[1] < 900:
        return None
    b, g, r = (img[y1:y2, x1:x2, i].astype(int) for i in range(3))
    green = (((g > 120) & (g > r + 50) & (g > b + 50)).mean(axis=1) > 0.6).sum()
    red = (((r > 120) & (r > g + 50) & (r > b + 30)).mean(axis=1) > 0.6).sum()
    return None if green + red < 40 else float(green) / float(green + red)


class FreebiesActionTests(unittest.TestCase):
    def setUp(self):
        self.state = types.SimpleNamespace(
            gem_statistics_enabled=True, freebies_claimed_count=0,
            freebies_diamonds_total=0, freebies_last_claim_ts=0.0,
            freebies_gauge_full_count=0)
        self.settings = types.SimpleNamespace(
            BASE_DIR=ROOT, WORKFLOWS_OWN_SCREEN_SLOT="wf_scr",
            FREEBIES_GAUGE_TRIGGER=0.75, FREEBIES_DIAMONDS_PER_CLAIM=28,
            FREEBIES_TAP_JITTER_PX=4, FREEBIES_POST_OPEN_DELAY_S=1.0,
            FREEBIES_POST_CLAIM_DELAY_S=1.0, FREEBIES_MATCH_THRESHOLD=0.8,
            FREEBIES_SCROLL_ATTEMPTS=4, FREEBIES_SCROLL_TO_TOP_COUNT=6,
            FREEBIES_CLAIM_ROI=(645, 175, 835, 1472),
            FREEBIES_CLOSE_ROI=(3, 1472, 898, 1547),
            FREEBIES_CLOSE_TEMPLATE="close_menu.png",
            FREEBIES_LOG_LEVEL="TXT", FREEBIES_LOG_LEVEL_CLAIMED="FULL")
        self.stats = types.ModuleType("features.gem_statistics")
        self.stats.get_gem_statistics = Mock()
        self.stats_patch = patch.dict(sys.modules, {"features.gem_statistics": self.stats})
        self.stats_patch.start()
        self.addCleanup(self.stats_patch.stop)
        stubs = {"features.gem_statistics": self.stats}
        for name, attrs in {
            "config.settings": self.settings.__dict__,
            "config.app_state": self.state.__dict__,
            "core.file_logger": {"bot_log": Mock()},
            "core.screen_cache": {"get_screen": Mock(return_value=(object(), 900, 1600))},
            "core.vision": {"find_template": Mock()},
            "core.tapper": {"tap": Mock(return_value=True)},
            "core.stuck_guard": {"name_next": Mock()},
            "core.scroll": {"scroll_up": Mock(return_value=True),
                            "scroll_down": Mock(return_value=True)},
        }.items():
            module = types.ModuleType(name)
            module.__dict__.update(attrs)
            stubs[name] = module
        with patch.dict(sys.modules, stubs):
            self.feature = load_module("freebies_under_test", "features/freebies.py")
        self.feature.s = self.settings
        self.feature.state = self.state
        self.feature.find_template = Mock()
        self.feature.tap = Mock(return_value=True)
        self.feature.bot_log = Mock()
        self.feature._dump = Mock()
        self.feature._leave_store = Mock()
        self.feature._close_menu = Mock(return_value=True)
        self.real_open_store = self.feature._open_store
        self.feature._open_store = Mock(return_value=object())
        self.feature._cycle_wait = Mock(return_value=True)
        self.feature.read_pack = Mock()
        self.hit = {"found": True, "score": 1.0, "cx": 20, "cy": 30}
        self.miss = {"found": False, "score": .1}

    def pack(self, banked, lit=None):
        return {"banked": banked, "lit": (banked > 0) if lit is None else lit,
                "claim": (747, 1020)}

    def script_pack(self, banked):
        wrapper = self

        def find_pack(img, generation):
            return object(), wrapper.pack(banked[0])

        self.feature._find_pack = Mock(side_effect=find_pack)
        self.feature.read_pack.side_effect = [self.pack(n) for n in banked]

    def test_one_tap_draining_the_bank_counts_every_pack_and_gem_stats(self):
        self.script_pack([13, 0])
        self.assertEqual(self.feature.claim(), "claimed")
        self.feature.tap.assert_called_once_with(747, 1020, jitter=4)
        self.assertEqual(self.state.freebies_claimed_count, 13)
        self.assertEqual(self.state.freebies_diamonds_total, 13 * 28)
        self.stats.get_gem_statistics.return_value.record_claim.assert_called_once_with(
            "gem", amount=13 * 28, in_flight=True)
        self.feature._leave_store.assert_called_once()

    def test_partial_drain_keeps_tapping_until_empty(self):
        self.script_pack([13, 10, 0])
        self.assertEqual(self.feature.claim(), "claimed")
        self.assertEqual(self.feature.tap.call_count, 2)
        self.assertEqual(self.state.freebies_claimed_count, 13)

    def test_claim_taps_are_bounded(self):
        self.script_pack(list(range(40, 0, -1)))
        self.assertEqual(self.feature.claim(), "claimed")
        self.assertEqual(self.feature.tap.call_count, self.feature._MAX_CLAIM_TAPS)
        self.assertEqual(self.state.freebies_claimed_count, self.feature._MAX_CLAIM_TAPS)

    def test_unconfirmed_second_tap_stops_and_keeps_the_first(self):
        self.script_pack([13, 5, 5, 5, 5, 5, 5, 5])
        self.assertEqual(self.feature.claim(), "claimed")
        self.assertEqual(self.state.freebies_claimed_count, 8)
        self.feature._dump.assert_called_once()

    def test_failed_claim_tap_does_not_record_reward(self):
        self.script_pack([2])
        self.feature.tap.return_value = False
        self.assertEqual(self.feature.claim(), "tap_failed")
        self.assertEqual(self.state.freebies_claimed_count, 0)
        self.stats.get_gem_statistics.assert_not_called()

    def test_cancellation_stops_before_claim_counting(self):
        self.script_pack([2, 0])
        self.feature._cycle_wait.return_value = False
        self.assertEqual(self.feature.claim(), "cancelled")
        self.assertEqual(self.state.freebies_claimed_count, 0)
        self.feature._leave_store.assert_called_once()

    def test_disabled_gem_statistics_does_not_record(self):
        self.state.gem_statistics_enabled = False
        self.script_pack([2, 0])
        self.assertEqual(self.feature.claim(), "claimed")
        self.assertEqual(self.state.freebies_claimed_count, 2)
        self.stats.get_gem_statistics.assert_not_called()

    def test_full_gauge_without_a_claim_logs_failure_and_dumps(self):
        def open_store(generation):
            self.feature._ctx["visit_fill"] = 1.0
            return object()
        self.feature._open_store = open_store
        self.script_pack([0])
        self.assertEqual(self.feature.claim(), "full_not_claimed")
        self.feature._dump.assert_called_once()
        self.assertTrue(any("full freebie bank" in c.args[0]
                            for c in self.feature.bot_log.call_args_list))

    def test_partial_gauge_without_a_claim_is_a_normal_visit(self):
        def open_store(generation):
            self.feature._ctx["visit_fill"] = 0.5
            return object()
        self.feature._open_store = open_store
        self.script_pack([0])
        self.assertEqual(self.feature.claim(), "visited")
        self.feature._dump.assert_not_called()

    def test_navigation_opens_menu_then_store_on_fresh_wf_frames(self):
        self.feature.find_template.side_effect = [
            self.miss, self.miss,
            {"found": True, "score": 1, "cx": 450, "cy": 1512},
            {"found": True, "score": 1, "cx": 100, "cy": 900},
            {"found": True, "score": 1, "cx": 166, "cy": 400},
            self.hit,
        ]
        self.assertIsNotNone(self.real_open_store(None))
        self.assertEqual([c.args[:2] for c in self.feature.tap.call_args_list],
                         [(450, 1512), (166, 400)])
        self.feature.get_screen.assert_called_with(
            "wf_scr", max_age=0.0, force=True, color=True)

    def test_store_scrolls_stay_in_the_left_margin_strip(self):
        self.feature._scroll_to_top(None)
        calls = self.feature.scroll_down.call_args_list
        self.assertTrue(calls)
        for call in calls:
            x1, y1, x2, _y2 = call.kwargs["area"]
            self.assertTrue(0 <= x1 <= x2 <= 30)
            self.assertGreater(y1, 158)

    def test_scroll_to_top_swipes_start_below_the_loot_tables_button(self):
        x1, y1, x2, y2 = self.settings.FREEBIES_CLAIM_ROI
        self.assertGreater(y1 + 20, 158)
        self.feature.scroll_down.return_value = True
        self.assertTrue(self.feature._scroll_to_top(None))
        calls = self.feature.scroll_down.call_args_list
        self.assertTrue(calls)
        for call in calls:
            self.assertGreaterEqual(call.kwargs["area"][1], 160)

    def test_cut_off_row_scrolls_on_from_here_and_claims(self):
        self.feature.find_template.return_value = self.hit
        self.feature.scroll_up.return_value = True
        self.feature.read_pack.side_effect = [
            None, None, self.pack(13), self.pack(0)]
        self.assertEqual(self.feature.claim(), "claimed")
        self.feature.scroll_down.assert_not_called()
        self.feature.scroll_up.assert_called_once()
        self.assertEqual(self.state.freebies_claimed_count, 13)

    def test_error_after_a_tap_still_leaves_the_store(self):
        baseline = dict(self.feature._ctx)

        def cycle():
            self.assertTrue(self.feature._click_with_log(1, 2, "claim"))
            raise RuntimeError("boom")

        self.feature._run_claim_cycle = Mock(side_effect=cycle)
        with self.assertRaises(RuntimeError):
            self.feature.claim()
        self.feature._leave_store.assert_called_once()
        self.feature._ctx.clear()
        self.feature._ctx.update(baseline)

    def test_error_before_any_tap_does_not_leave_the_store(self):
        self.feature._run_claim_cycle = Mock(side_effect=RuntimeError("boom"))
        with self.assertRaises(RuntimeError):
            self.feature.claim()
        self.feature._leave_store.assert_not_called()

    def test_lock_at_first_tap_does_not_leave_store_and_restores_context(self):
        from features.workflows import _LockAtInput
        self.feature._open_store = self.real_open_store
        baseline = dict(self.feature._ctx)
        outer_cancelled = lambda: False
        outer_log = Mock()
        for why in ("busy", "paused", "rerun"):
            with self.subTest(why=why):
                self.feature._ctx.update({
                    "cancelled": outer_cancelled, "log": outer_log,
                    "visit_fill": 0.25, "tapped": True})
                expected = dict(self.feature._ctx)
                self.feature.tap.reset_mock()
                self.feature.tap.side_effect = _LockAtInput(why)
                self.feature._leave_store.reset_mock()
                self.feature.find_template.side_effect = [
                    self.miss,   # Store not open: another menu is visible
                    self.miss,   # main menu not ready yet
                    self.hit,    # main menu button
                ]
                with self.assertRaises(_LockAtInput) as raised:
                    self.feature.claim(cancelled=lambda: False, log=Mock())
                self.assertEqual(raised.exception.why, why)
                self.feature.tap.assert_called_once()
                self.feature._leave_store.assert_not_called()
                self.assertEqual(self.feature._ctx, expected)
        self.feature.tap.side_effect = None
        self.feature._ctx.clear()
        self.feature._ctx.update(baseline)

    def test_lock_exception_from_leave_store_still_restores_context(self):
        from features.workflows import _LockAtInput
        baseline = dict(self.feature._ctx)
        outer = {"cancelled": Mock(), "log": Mock(), "visit_fill": 0.25, "tapped": True}
        self.feature._ctx.update(outer)
        expected = dict(self.feature._ctx)

        def cycle():
            self.assertTrue(self.feature._click_with_log(1, 2, "claim"))
            return "claimed"

        self.feature._run_claim_cycle = Mock(side_effect=cycle)
        self.feature._leave_store = Mock(side_effect=_LockAtInput("busy"))
        with self.assertRaises(_LockAtInput):
            self.feature.claim()
        self.feature._leave_store.assert_called_once()
        self.assertEqual(self.feature._ctx, expected)
        self.feature._ctx.clear()
        self.feature._ctx.update(baseline)

    def test_cancel_after_opening_store_still_runs_store_exit(self):
        self.feature._open_store = self.real_open_store
        self.feature.read_pack.return_value = None
        state = {"cancelled": False}

        def find_pack(img, generation):
            state["cancelled"] = True
            return None, None

        self.feature._find_pack = Mock(side_effect=find_pack)
        self.feature.find_template.side_effect = [
            self.miss,   # Store not yet open
            self.hit,    # main menu ready
            self.hit,    # Store tile
            self.hit,    # Store opened
        ]
        self.assertEqual(self.feature.claim(cancelled=lambda _g=None: state["cancelled"]),
                         "cancelled")
        self.feature.tap.assert_called_once()
        self.feature._leave_store.assert_called_once()


class FreebiesStoreFrameTests(unittest.TestCase):
    """Live Store frames: Freebie Pack row reading and the shop-button gauge."""
    def setUp(self):
        import cv2
        import core.vision as vision
        import test_smart_craft
        consumers.ConsumerSlotTests.setUp(self)
        self.feature = self.freebies
        self.feature.find_template = vision.find_template
        fixture = test_smart_craft.SmartCraftBase()
        fixture.setUp()
        self.sc = fixture.feature
        self.img = cv2.imread(str(ROOT / "tests/data/freebies/store_freebie_pack.png"))

    def read(self, img):
        import features
        with patch.dict(sys.modules, {"features.smart_craft": self.sc}), \
             patch.object(features, "smart_craft", self.sc, create=True):
            return self.feature.read_pack(img)

    def test_reads_banked_count_and_dark_claim(self):
        self.assertEqual(self.read(self.img), {"banked": 0, "lit": False, "claim": (747, 1020)})
        self.assertTrue(self.feature._store_open(self.img))

    def test_lit_claim_is_detected(self):
        img = self.img.copy()
        img[985:1055, 690:805] = (40, 40, 170)
        self.assertFalse(self.read(img)["lit"])            # red is not the lit colour

    def test_live_frame_with_two_banked_and_green_claim(self):
        import cv2
        img = cv2.imread(str(ROOT / "tests/data/freebies/store_banked_lit.png"))
        self.assertEqual(self.read(img), {"banked": 2, "lit": True, "claim": (747, 277)})

    def test_row_cut_off_at_the_bottom_is_not_used(self):
        self.assertIsNotNone(self.read(self.img[:1100]))   # Claim box ends at y 1055
        self.assertIsNone(self.read(self.img[:1040]))      # label visible, Claim cut off

    def test_row_under_the_bottom_toolbar_is_not_used(self):
        """Live 2026-12-05 08:44: label at y 1445, Claim hidden under the toolbar,
        "Banked: 13/13" with the '/' running into it (read as '1313')."""
        import cv2
        img = cv2.imread(str(ROOT / "tests/data/freebies/store_row_cut_full_13.png"))
        self.assertTrue(self.feature._label(self.feature._gray(img))["found"])
        self.assertIsNone(self.read(img))

    def test_row_after_a_claim_reads_zero_of_thirteen(self):
        """Live 2026-12-05 09:00:34, right after one tap took all 13 packs."""
        import cv2
        img = cv2.imread(str(ROOT / "tests/data/freebies/store_after_claim_0_13.png"))
        self.assertEqual(self.read(img), {"banked": 0, "lit": False, "claim": (747, 592)})
        self.assertEqual(self.feature.shop_fill(img), 0.0)

    def test_shop_button_gauge_reads_the_banked_share(self):
        import cv2
        fill = {name: self.feature.shop_fill(cv2.imread(str(ROOT / f"tests/data/freebies/{name}.png")))
                for name in ("mine_gauge_full", "mine_gauge_partial", "mine_gauge_empty",
                             "store_row_cut_full_13")}
        self.assertGreaterEqual(fill["mine_gauge_full"], self.feature._SHOP_FILL_FULL)
        self.assertGreaterEqual(fill["store_row_cut_full_13"], self.feature._SHOP_FILL_FULL)
        self.assertTrue(0.1 < fill["mine_gauge_partial"] < 0.3)
        self.assertEqual(fill["mine_gauge_empty"], 0.0)
        self.assertIsNone(self.feature.shop_fill(self.img[:1500]))
        self.assertIsNone(self.feature.shop_fill(object()))


class FreebiesLeaveStoreTests(unittest.TestCase):
    def setUp(self):
        consumers.ConsumerSlotTests.setUp(self)
        self.feature = self.freebies
        self.nav = types.ModuleType("features.ui_nav")
        self.nav.where = Mock(return_value="menu_page")
        self.nav.back_to_mine = Mock(return_value="mine")
        import features
        for p in (patch.dict(sys.modules, {"features.ui_nav": self.nav}),
                  patch.object(features, "ui_nav", self.nav, create=True)):
            p.start()
            self.addCleanup(p.stop)

    def test_leave_store_closes_the_store(self):
        self.feature._leave_store()
        self.nav.back_to_mine.assert_called_once()

    def test_leave_store_on_the_mine_does_nothing_more(self):
        self.nav.where.return_value = "mine"
        self.feature._leave_store()
        self.nav.back_to_mine.assert_not_called()


class FreebiesGaugeWatcherTests(unittest.TestCase):
    def setUp(self):
        action = FreebiesActionTests()
        action.setUp()
        self.feature = action.feature
        self.feature._gauge_failures = 0
        self.feature._gauge_fail_log_ts = 0.0
        self.feature._gauge_full_episode = False
        self.fill = None
        self.feature.shop_fill = lambda img: self.fill

    def test_triggers_at_the_threshold_not_below(self):
        for fill, hit in ((0.74, False), (0.75, True), (1.0, True)):
            self.fill = fill
            with self.subTest(fill=fill):
                self.assertEqual(bool(self.feature.check(types.SimpleNamespace(img=object(), ts=0))), hit)

    def test_real_frames_full_gauge_hits_partial_does_not(self):
        self.feature.shop_fill = real_shop_fill
        for name, expected in (("mine_gauge_full", True), ("mine_gauge_partial", False),
                               ("mine_gauge_empty", False)):
            img = cv2.imread(str(ROOT / f"tests/data/freebies/{name}.png"))
            frame = make_frame(img, gray=cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), ts=0)
            self.assertEqual(bool(self.feature.check(frame)), expected)

    def test_watcher_errors_are_not_swallowed(self):
        self.feature.shop_fill = Mock(side_effect=RuntimeError("gauge reader failed"))
        with self.assertRaisesRegex(RuntimeError, "gauge reader failed"):
            self.feature.check(make_frame(object(), gray=object(), ts=0))

    def test_full_gauge_logs_error_once_per_episode(self):
        for fill in (0.97, 0.98, 1.0, 1.0):
            self.fill = fill
            self.assertTrue(self.feature.check(types.SimpleNamespace(img=object(), ts=0)))
        errors = [c for c in self.feature.bot_log.call_args_list if "ERROR gauge full" in c.args[0]]
        self.assertEqual(len(errors), 1)
        self.assertIn("possible overflow", errors[0].args[0])
        self.assertEqual(errors[0].args[1], "FULL")
        self.assertEqual(self.feature.state.freebies_gauge_full_count, 1)
        self.fill = 0.2
        self.feature.check(types.SimpleNamespace(img=object(), ts=0))
        self.fill = 1.0
        self.feature.check(types.SimpleNamespace(img=object(), ts=0))
        errors = [c for c in self.feature.bot_log.call_args_list if "ERROR gauge full" in c.args[0]]
        self.assertEqual(len(errors), 2)

    def test_unreadable_gauge_is_counted_and_logged_rate_limited(self):
        self.fill = None
        for now in (1000.0, 1010.0, 1020.0):
            self.assertIsNone(self.feature.check(types.SimpleNamespace(img=object(), ts=now)))
        self.assertIsNone(self.feature.check(types.SimpleNamespace(img=object(), ts=1700.0)))
        logs = [c.args[0] for c in self.feature.bot_log.call_args_list if "gauge unreadable" in c.args[0]]
        self.assertEqual(len(logs), 2)
        self.assertIn("on 1 mine frame(s)", logs[0])
        self.assertIn("on 3 mine frame(s)", logs[1])


class FreebiesWorkflowTests(unittest.TestCase):
    def test_workflow_triggers_step_and_seed(self):
        from config import config_workflows as cw
        from features import workflows, watch_list
        wf = cw.WORKFLOWS["freebies"]
        self.assertEqual(wf["triggers"], [
            {"watcher": "freebie_gauge", "cooldown_s": 300},
            {"every_s": 10800},
        ])
        self.assertEqual(wf["steps"][0]["type"], "claim_freebies")
        self.assertIn("claim_freebies", workflows._STEP_EXECUTORS)
        self.assertEqual(workflows.WORKER_AUTO_SEEDS["freebies"], ("freebies_enabled", False))
        w = watch_list.get("freebie_gauge")
        self.assertEqual((w.every_s, w.needs_mine), (10, True))

    def test_statistics_follow_the_workflow_switch(self):
        from features import workflows
        import config.app_state as state
        with patch.object(state, "workflows", {"freebies": {"enabled": True}}), \
             patch("features.freebies.sync_statistics") as sync:
            workflows.sync_freebies_statistics()
        sync.assert_called_once_with(True)


class FreebiesSettingsTests(unittest.TestCase):
    def test_retired_worker_keys_are_removed_by_normalization(self):
        from config.user_overrides import normalize_user_settings
        result = normalize_user_settings({
            "startup_defaults": {"freebies_enabled": True},
            "freebies": {
                "FREEBIES_CHECK_INTERVAL_S": 75,
                "FREEBIES_CHECK_INTERVAL_S_FIRST": 300,
                "FREEBIES_CHECK_INTERVAL_S_SLOW": 900,
                "FREEBIES_SAFETY_INTERVAL_S": 10800,
                "FREEBIES_GAUGE_TRIGGER": 0.8,
            }})
        self.assertNotIn("startup_defaults", result)
        self.assertEqual(result["freebies"], {"FREEBIES_GAUGE_TRIGGER": 0.8})


if __name__ == "__main__":
    unittest.main()
