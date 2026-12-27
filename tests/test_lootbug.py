"""Lootbug detection and bounded Buy action, without ADB or a running bot."""
import importlib.util
from pathlib import Path
import sys
import threading
import types
import unittest
from unittest.mock import Mock, patch

import cv2

from tests.frame_helpers import make_frame

ROOT = Path(__file__).resolve().parent.parent


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LootbugActionTests(unittest.TestCase):
    def setUp(self):
        self.settings = types.SimpleNamespace(
            BASE_DIR=ROOT, LOOTBUG_TEMPLATE_GLOB="Lootbug/lootbug_tpl_*.png",
            LOOTBUG_TEMPLATE="Lootbug/lootbug_tpl_lootbug.png",
            LOOTBUG_MATCH_THRESHOLD=0.8, LOOTBUG_DETECT_ROI=(323, 730, 665, 877),
            LOOTBUG_TAP_JITTER_PX=2, LOOTBUG_POST_CLICK_DELAY_S=1.2,
            LOOTBUG_BONUS_BUY_TEMPLATE="Lootbug/lootbug_buy_bonus.png",
            LOOTBUG_BONUS_BUY_ROI=(310, 370, 505, 672),
            LOOTBUG_BONUS_TAP_JITTER_PX=3, LOOTBUG_BUY_RETRY_S=3.0,
            LOOTBUG_BUY_MAX_ATTEMPTS=2, LOOTBUG_CLOSE_POPUP=False,
            LOOTBUG_POPUP_CLOSE_TEMPLATE="Lootbug/lootbug_popup_close.png",
            LOOTBUG_POPUP_CLOSE_ROI=(380, 960, 520, 1110),
            LOOTBUG_BANK_TEMPLATE="Lootbug/lootbug_bank_all.png",
            LOOTBUG_BANK_ROI=(0, 480, 160, 1000), LOOTBUG_BANK_THRESHOLD=0.85,
            WORKFLOWS_OWN_SCREEN_SLOT="wf_scr", LOOTBUG_LOG_LEVEL="FULL",
            LOOTBUG_LOG_LEVEL_DETECT="FULL", LOOTBUG_LOG_LEVEL_CLICK="FULL",
            LOOTBUG_LOG_LEVEL_BUSY="FULL", LOOTBUG_LOG_LEVEL_BONUS="FULL")
        stubs = {}
        for name, attrs in {
            "core.file_logger": {"bot_log": Mock()},
            "core.screen_cache": {"get_screen": Mock(return_value=(object(), 900, 1600))},
            "core.vision": {"find_template": Mock(), "to_gray": Mock()},
            "core.tapper": {"tap": Mock(return_value=True)},
            "core.stuck_guard": {"name_next": Mock()},
        }.items():
            module = types.ModuleType(name)
            module.__dict__.update(attrs)
            stubs[name] = module
        with patch.dict(sys.modules, stubs):
            self.feature = load_module("lootbug_under_test", "features/lootbug.py")
        self.feature.s = self.settings
        self.feature.get_screen = Mock(return_value=(object(), 900, 1600))
        self.feature.find_template = Mock()
        self.feature.tap = Mock(return_value=True)
        self.feature.bot_log = Mock()
        self.feature._menu_open = Mock(return_value=False)
        self.feature._find_any_template = Mock(return_value={"found": False, "score": .1})
        self.feature._sleep_interruptible = Mock(return_value=True)
        self.hit = {"found": True, "score": .99, "cx": 400, "cy": 500}
        self.miss = {"found": False, "score": .1}

    def test_no_lootbug_uses_one_fresh_frame_and_never_taps(self):
        self.feature.find_template.return_value = self.miss
        self.assertEqual(self.feature.buy(), "no_lootbug")
        self.feature.get_screen.assert_called_once_with(
            "wf_scr", max_age=0.0, force=True)
        self.feature.tap.assert_not_called()

    def test_missing_initial_screenshot_does_not_tap(self):
        self.feature.get_screen.return_value = (None, 0, 0)
        self.assertEqual(self.feature.buy(), "no_screenshot")
        self.feature.tap.assert_not_called()

    def test_buy_dialog_is_resumed_verified_and_counted_once(self):
        self.feature.find_template.side_effect = [
            dict(self.hit), dict(self.hit), dict(self.miss)]
        self.assertEqual(self.feature.buy(), "bought")
        self.assertEqual(self.feature.tap.call_count, 1)
        self.assertEqual(self.feature._sleep_interruptible.call_args_list[0].args, (3.0, self.feature.buy.__defaults__[0]))

    def test_missing_verification_frame_never_counts(self):
        self.settings.LOOTBUG_BUY_MAX_ATTEMPTS = 1
        self.feature.find_template.return_value = dict(self.hit)
        with patch.object(self.feature, "_fresh_own_screen",
                          side_effect=[object(), object(), None]):
            self.assertEqual(self.feature.buy(), "exhausted")
        self.assertEqual(self.feature.tap.call_count, 1)

    def test_obscured_buy_box_retries_and_counts_once_verified(self):
        self.settings.LOOTBUG_BUY_MAX_ATTEMPTS = 2
        self.feature.find_template.side_effect = [
            dict(self.hit), self.miss, dict(self.hit), self.miss]
        with patch.object(self.feature, "_fresh_own_screen",
                          side_effect=[object(), object(), object(), object()]):
            self.assertEqual(self.feature.buy(), "bought")
        self.assertEqual(self.feature.tap.call_count, 1)

    def test_missed_tap_re_taps_the_lootbug_while_no_dialog_ever_opens(self):
        """A tap that misses its target (a floor change under it, the critter
        having moved) never opens a dialog on its own: retry by re-tapping the
        Lootbug itself, not by polling an empty Buy box until exhaustion. The
        last attempt has no further check to see whether a re-tap landed, so
        it is left alone rather than spent on a blind re-tap (CodeRabbit on
        PR #260)."""
        self.settings.LOOTBUG_BUY_MAX_ATTEMPTS = 3
        self.feature.find_template.return_value = self.miss
        self.feature._find_any_template.return_value = dict(self.hit)
        self.assertEqual(self.feature.buy(), "exhausted")
        self.assertEqual(self.feature.tap.call_count, 3)
        self.assertEqual(self.feature.tap.call_args_list[-1].args, (400, 500))

    def test_last_attempt_never_re_taps_since_nothing_would_check_it(self):
        """Only the final Buy attempt opens the dialog after a re-tap: the
        fix must not re-tap on that last attempt (there is no attempt left to
        notice it worked), so the run still ends exhausted and the dialog the
        re-tap would have opened is never suppressed by _close_popup."""
        self.settings.LOOTBUG_BUY_MAX_ATTEMPTS = 2
        self.feature.find_template.return_value = self.miss
        self.feature._find_any_template.return_value = dict(self.hit)
        with patch.object(self.feature, "_close_popup") as close_popup:
            self.assertEqual(self.feature.buy(), "exhausted")
        self.assertEqual(self.feature.tap.call_count, 2)
        close_popup.assert_called_once()

    def test_banked_counter_still_visible_is_never_mistaken_for_a_re_tap(self):
        """A bank match must not be treated as a re-tappable Lootbug: the
        banked-lootbugs counter is a different control than the critter."""
        self.settings.LOOTBUG_BUY_MAX_ATTEMPTS = 1
        self.feature.find_template.return_value = self.miss
        self.feature._find_any_template.return_value = {
            "found": True, "score": .99, "cx": 50, "cy": 60, "bank": True, "template": "bank"}
        self.assertEqual(self.feature._buy_when_visible(0.8), "exhausted")
        self.feature.tap.assert_not_called()

    def test_failed_tap_and_still_visible_retry_until_bounded_exhaustion(self):
        self.feature.find_template.side_effect = [
            dict(self.hit), dict(self.hit), dict(self.hit), dict(self.hit)]
        self.feature.tap.side_effect = [False, True]
        self.assertEqual(self.feature.buy(), "exhausted")
        self.assertEqual(self.feature.tap.call_count, 2)

    def test_all_successful_buy_taps_with_visible_box_never_count(self):
        self.settings.LOOTBUG_BUY_MAX_ATTEMPTS = 2
        self.feature.find_template.return_value = dict(self.hit)
        self.assertEqual(self.feature.buy(), "exhausted")
        self.assertEqual(self.feature.tap.call_count, 2)

    def test_verified_after_retry_counts_once(self):
        self.feature.find_template.side_effect = [
            dict(self.hit), dict(self.hit), dict(self.hit), dict(self.hit), dict(self.miss)]
        self.assertEqual(self.feature.buy(), "bought")

    def test_missing_popup_screenshot_is_retried(self):
        self.settings.LOOTBUG_BUY_MAX_ATTEMPTS = 2
        self.feature._find_any_template.return_value = dict(self.hit)
        self.feature.find_template.side_effect = [dict(self.hit), self.miss]
        with patch.object(self.feature, "_fresh_own_screen",
                          side_effect=[object(), None, object(), object()]) as fresh:
            self.assertEqual(self.feature.buy(), "bought")
        self.assertEqual(fresh.call_count, 4)
        self.assertEqual(self.feature.tap.call_count, 2)

    def test_opt_in_close_after_exhausted_attempts_and_not_when_gone(self):
        self.settings.LOOTBUG_CLOSE_POPUP = True
        self.settings.LOOTBUG_BUY_MAX_ATTEMPTS = 1
        close = {"found": True, "score": .95, "cx": 450, "cy": 1036}
        self.feature.find_template.side_effect = [
            dict(self.hit), self.miss, close, self.miss]
        self.assertEqual(self.feature.buy(), "exhausted")
        self.assertEqual(self.feature.tap.call_count, 1)
        self.assertEqual(self.feature.tap.call_args.args, (450, 1036))
        self.feature.tap.reset_mock()
        self.feature.find_template.side_effect = [
            dict(self.hit), self.miss, self.miss]
        self.assertEqual(self.feature.buy(), "exhausted")
        self.feature.tap.assert_not_called()

    def test_cancellation_after_lootbug_click_skips_buy(self):
        flag = {"cancelled": False}
        self.feature._find_any_template.return_value = dict(self.hit)

        def click(*args, **kwargs):
            flag["cancelled"] = True
            return True

        self.feature.tap.side_effect = click
        self.assertEqual(self.feature.buy(cancelled=lambda: flag["cancelled"]), "cancelled")
        self.feature.tap.assert_called_once()

    def test_cancellation_stops_bank_chain_and_buy_without_tapping(self):
        self.feature._find_any_template.return_value = {
            "found": True, "score": .99, "cx": 50, "cy": 60, "bank": True, "template": "bank"}
        stop = []
        self.feature.tap.side_effect = lambda *a, **k: stop.append(1) or True
        self.feature._sleep_interruptible.side_effect = lambda seconds, c: not bool(stop)
        def cancelled():
            return bool(stop)
        self.assertEqual(self.feature.buy(cancelled=cancelled), "cancelled")
        self.assertEqual(self.feature.tap.call_count, 1)

    def test_bank_tap_counts_after_two_taps_and_runs_bounded_buy(self):
        self.feature._find_any_template.return_value = {
            "found": True, "score": .99, "cx": 50, "cy": 60, "bank": True, "template": "bank"}
        self.feature.find_template.side_effect = [self.miss, self.hit, self.miss]
        self.assertEqual(self.feature.buy(), "banked")
        self.assertEqual(self.feature.tap.call_count, 3)

    def test_cancellation_during_detection_skips_the_bank_tap(self):
        flag = {"cancelled": False}
        def detect(*args, **kwargs):
            flag["cancelled"] = True
            return {"found": True, "score": .99, "cx": 50, "cy": 60,
                    "bank": True, "template": "bank"}
        self.feature._find_any_template.side_effect = detect
        self.assertEqual(self.feature.buy(cancelled=lambda: flag["cancelled"]), "cancelled")
        self.feature.tap.assert_not_called()

    def test_cancellation_after_first_all_tap_skips_the_confirm_tap(self):
        flag = {"cancelled": False}
        self.feature._find_any_template.return_value = {
            "found": True, "score": .99, "cx": 50, "cy": 60, "bank": True, "template": "bank"}
        def click(*args, **kwargs):
            flag["cancelled"] = True
            return True
        self.feature.tap.side_effect = click
        self.feature._sleep_interruptible.return_value = True
        self.assertEqual(self.feature.buy(cancelled=lambda: flag["cancelled"]), "cancelled")
        self.assertEqual(self.feature.tap.call_count, 1)

    def test_cancellation_before_the_lootbug_tap_skips_the_click(self):
        flag = {"cancelled": False}
        self.feature._find_any_template.return_value = dict(self.hit)
        real_log = self.feature._log
        def log(msg, *args, **kwargs):
            if "-> clicking" in msg:
                flag["cancelled"] = True
            return real_log(msg, *args, **kwargs)
        with patch.object(self.feature, "_log", side_effect=log):
            self.assertEqual(self.feature.buy(cancelled=lambda: flag["cancelled"]), "cancelled")
        self.feature.tap.assert_not_called()

    def test_cancellation_before_the_popup_close_tap_skips_the_click(self):
        self.settings.LOOTBUG_CLOSE_POPUP = True
        flag = {"cancelled": False}
        close = {"found": True, "score": .95, "cx": 450, "cy": 1036}
        def match(*args, **kwargs):
            flag["cancelled"] = True
            return dict(close)
        self.feature.find_template.side_effect = match
        self.assertFalse(self.feature._close_popup(
            0.8, "test", cancelled=lambda: flag["cancelled"]))
        self.feature.tap.assert_not_called()

    def test_exhausted_banked_run_also_hides_the_buy_dialog(self):
        clock = [3000.0]
        self.feature.time = types.SimpleNamespace(time=lambda: clock[0])
        self.settings.LOOTBUG_BUY_MAX_ATTEMPTS = 1
        self.feature._find_any_template.return_value = {
            "found": True, "score": .99, "cx": 50, "cy": 60, "bank": True, "template": "bank"}
        self.feature.find_template.return_value = self.miss
        self.assertEqual(self.feature.buy(), "banked")
        self.feature._find_any_template.return_value = self.miss
        self.feature.find_template.return_value = dict(self.hit)
        frame = types.SimpleNamespace(img=object(), gray=object())
        self.assertIsNone(self.feature.check(frame))
        clock[0] += 60.1
        self.assertIn("open Buy dialog", self.feature.check(frame))

    def test_close_after_verified_buy_is_opt_in_and_fresh_verified(self):
        self.settings.LOOTBUG_CLOSE_POPUP = True
        self.feature.find_template.side_effect = [
            dict(self.hit),                            # existing Buy dialog
            dict(self.hit), dict(self.miss),          # buy, verify
            {"found": True, "score": .95, "cx": 450, "cy": 1000},  # close button
            self.miss]                               # close verification
        self.assertEqual(self.feature.buy(), "bought")
        self.assertEqual(self.feature.tap.call_count, 2)

    def test_watcher_check_reports_lootbug_buy_and_bank_without_clicking(self):
        frame = types.SimpleNamespace(img=object(), gray=object())
        self.feature._find_any_template.return_value = dict(self.hit)
        self.assertIn("lootbug at", self.feature.check(frame))
        self.feature._find_any_template.return_value = self.miss
        self.feature.find_template.return_value = dict(self.hit)
        self.assertIn("Buy dialog", self.feature.check(frame))
        self.feature.find_template.return_value = self.miss
        self.feature._menu_open.return_value = False
        self.feature.find_template.side_effect = [self.miss, dict(self.hit)]
        self.assertIn("banked lootbugs", self.feature.check(frame))
        self.feature.tap.assert_not_called()

    def test_exhausted_buy_dialog_is_hidden_from_watcher_for_60s_only(self):
        clock = [1000.0]
        self.feature.time = types.SimpleNamespace(time=lambda: clock[0])
        self.settings.LOOTBUG_BUY_MAX_ATTEMPTS = 1
        self.feature.find_template.return_value = dict(self.hit)
        self.assertEqual(self.feature.buy(), "exhausted")
        frame = types.SimpleNamespace(img=object(), gray=object())
        self.feature._detect = Mock(side_effect=[
            (self.miss, dict(self.hit)),
            (dict(self.hit), None),
            (dict(self.hit, bank=True), None),
            (self.miss, dict(self.hit)),
        ])
        clock[0] += 59.9
        self.assertIsNone(self.feature.check(frame))
        self.assertIn("lootbug at", self.feature.check(frame))
        self.assertIn("banked lootbugs", self.feature.check(frame))
        clock[0] += 0.2
        self.assertIn("open Buy dialog", self.feature.check(frame))

    def test_exhausted_after_clicking_a_lootbug_also_hides_the_dialog(self):
        clock = [2000.0]
        self.feature.time = types.SimpleNamespace(time=lambda: clock[0])
        self.settings.LOOTBUG_BUY_MAX_ATTEMPTS = 1
        self.feature._find_any_template.return_value = dict(self.hit)
        self.feature.find_template.return_value = dict(self.hit)
        self.assertEqual(self.feature.buy(), "exhausted")
        self.feature._find_any_template.return_value = self.miss
        frame = types.SimpleNamespace(img=object(), gray=object())
        self.assertIsNone(self.feature.check(frame))
        clock[0] += 60.1
        self.assertIn("open Buy dialog", self.feature.check(frame))


class LootbugWatcherFrameTests(unittest.TestCase):
    def test_real_bgr_frames_hit_lootbug_buy_and_bank_and_miss_a_plain_mine(self):
        from features import lootbug

        base = cv2.imread(str(ROOT / "tests/data/freebies/mine_gauge_empty.png"))
        self.assertIsNotNone(base)
        plain = make_frame(base, gray=cv2.cvtColor(base, cv2.COLOR_BGR2GRAY))
        self.assertIsNone(lootbug.check(plain))
        for label, template, x, y in (
            ("lootbug", "images/Lootbug/lootbug_tpl_1.png", 400, 750),
            ("Buy dialog", "images/Lootbug/lootbug_buy_bonus.png", 330, 390),
            ("banked lootbugs", "images/Lootbug/lootbug_bank_all.png", 50, 600),
        ):
            with self.subTest(target=label):
                image = base.copy()
                tpl = cv2.imread(str(ROOT / template))
                image[y:y + tpl.shape[0], x:x + tpl.shape[1]] = tpl
                frame = make_frame(image, gray=cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
                hit = lootbug.check(frame)
                self.assertIsNotNone(hit)
                self.assertIn(label, hit)

    def test_watcher_errors_are_not_swallowed(self):
        from features import lootbug
        image = cv2.imread(str(ROOT / "tests/data/freebies/mine_gauge_empty.png"))
        frame = make_frame(image, gray=cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
        with patch.object(lootbug, "_detect", side_effect=RuntimeError("matcher failed")):
            with self.assertRaisesRegex(RuntimeError, "matcher failed"):
                lootbug.check(frame)


class LootbugWorkflowTests(unittest.TestCase):
    def test_workflow_watcher_and_step(self):
        from config import config_workflows as cw
        from features import watch_list, workflows
        wf = cw.WORKFLOWS["lootbug"]
        self.assertEqual(wf["triggers"], [{"watcher": "lootbug_visible", "expires_s": 45}])
        self.assertEqual(wf["steps"][0]["type"], "buy_lootbug")
        self.assertIn("buy_lootbug", workflows._STEP_EXECUTORS)
        w = watch_list.get("lootbug_visible")
        self.assertEqual((w.every_s, w.needs_mine), (2, False))


class LootbugStepEngineTests(unittest.TestCase):
    def setUp(self):
        import test_screenshot_consumers as consumers
        consumers.WorkflowScreenshotTests.setUp(self)
        self.w = self.workflow
        self.w.state = types.SimpleNamespace(
            workflows_lock=threading.RLock(), workflows={}, workflows_running=None,
            ingame_action_lock=threading.Lock(), workflows_reload_status="idle",
            workflows_reload_error="", workflows_waiting={})
        self.w.cfg_wf = types.SimpleNamespace(WORKFLOWS={}, load_workflow_definitions=Mock())
        self.w.is_game_running.return_value = True
        self.w.tap.return_value = True
        self.w.scroll.return_value = True
        self.w._push_toast = Mock()

    def _run_buy_lootbug(self, outcome):
        with patch("features.lootbug.buy", return_value=outcome) as buy, \
             patch.object(self.w, "_incident") as incident, \
             patch.object(self.w, "_note_hit") as hit, \
             patch.object(self.w, "_log_step"):
            result = self.w._run_workflow(
                "lootbug", {"steps": [{"type": "buy_lootbug"}]}, manual=True)
        return result, incident, hit, buy

    def test_normal_outcomes_finish_without_error_or_incident(self):
        for outcome in ("no_lootbug", "cancelled"):
            with self.subTest(outcome=outcome):
                result, incident, hit, buy = self._run_buy_lootbug(outcome)
                self.assertEqual(result, "ok")
                incident.assert_not_called()
                hit.assert_not_called()
                buy.assert_called_once()

    def test_failure_outcomes_still_abort_with_an_incident(self):
        for outcome in ("exhausted", "tap_failed", "no_screenshot"):
            with self.subTest(outcome=outcome):
                result, incident, hit, _buy = self._run_buy_lootbug(outcome)
                self.assertEqual(result, "error")
                incident.assert_called_once_with(
                    "lootbug", 1, "buy_lootbug", "step reported failure -> abort")
                hit.assert_not_called()


class LootbugRewardChoiceTests(unittest.TestCase):
    """LOOTBUG_REWARD_*: reading and setting the checkboxes on real popup frames."""
    DATA = ROOT / "tests/data/lootbug"
    STAR, CATCH = "LOOTBUG_REWARD_STAR_SPAWN", "LOOTBUG_REWARD_AUTO_CATCH"

    def setUp(self):
        from features import lootbug
        self.f = lootbug
        self.ticked = self._load("popup_arch_checked.png")[704:728, 78:102].copy()
        self.empty = self._load("popup_two_unchecked.png")[704:728, 78:102].copy()
        self.screen = self._load("popup_star_spawn.png")   # rows: Star Spawn, Auto-Catch
        self.taps, self.dead, self.frames = [], False, None
        for name, value in (("_fresh_own_screen", self._frame), ("tap", self._tap),
                            ("_sleep_interruptible", lambda *_a, **_k: True), ("_log", Mock())):
            patcher = patch.object(lootbug, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _load(self, name):
        return cv2.imread(str(self.DATA / name), cv2.IMREAD_GRAYSCALE)

    def _frame(self):
        if self.frames:
            return self.frames.pop(0)
        return self.screen.copy()

    def _set(self, cy, on):
        self.screen[cy - 12:cy + 12, 78:102] = self.ticked if on else self.empty

    def _tap(self, x, y, jitter=0):
        self.taps.append((x, y))
        if y > 680 and not self.dead:
            self._set(y, not self.f._checkbox_state(self.screen, y))
        elif y < 680:
            self.screen[:] = 0          # Buy Checked closes the popup
        return True

    def _choose(self, **choices):
        for key, value in choices.items():
            patcher = patch.object(self.f.s, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _buy(self):
        return self.f._buy_when_visible(0.8)

    def test_reads_rewards_and_ticks_of_real_popups(self):
        def read(name):
            return [(r.reward and r.reward.removeprefix("LOOTBUG_REWARD_"), r.checked)
                    for r in self.f.read_reward_rows(self._load(name))]
        self.assertEqual(read("popup_star_spawn.png"), [("STAR_SPAWN", False), ("AUTO_CATCH", False)])
        self.assertEqual(read("popup_two_unchecked.png"), [("ITEM_CHEST", False), ("GAME_SPEED", False)])
        self.assertEqual(read("popup_arch_checked.png"), [("ARCH_SECONDS", True)])
        # Live 2026-12-27 15:07 popup: the third row is Fishing Ticks (+19), first
        # seen in game that day; before its template it read as an unknown row.
        self.assertEqual(read("popup_fishing_ticks.png"),
                         [("ORE_INCOME", True), ("ARCH_SECONDS", True), ("FISHING_TICKS", True)])
        # A loot message dims the first row: its checkbox is unreadable, not "unticked".
        self.assertEqual(read("bank_popup_overlay.png"), [
            ("ORE_INCOME", None), ("RELIC_CHEST", False), ("ITEM_CHEST", False),
            ("GAME_SPEED", True), ("CHERRY_CHARGES", False), ("STAR_SPAWN", False)])

    def test_every_reward_has_a_template_and_a_live_three_state_setting(self):
        from config import registry
        for key, _name in registry.LOOTBUG_REWARDS:
            with self.subTest(key=key):
                self.assertTrue((ROOT / "images" / self.f._reward_template(key)).is_file())
                self.assertIn(key, registry.LIVE_KEYS)
                self.assertEqual(registry.by_key(key).choices, ("ignore", "check", "uncheck"))
                self.assertEqual(registry.by_key(key).default, "ignore")

    def test_ignore_everywhere_only_taps_buy(self):
        self._set(716, True)
        self.assertEqual(self._buy(), "bought")
        self.assertEqual(self.taps, [(409, 617)])

    def test_uncheck_clears_the_tick_before_buy_and_leaves_ignored_rows(self):
        self._set(716, True)
        self._set(793, True)
        self._choose(**{self.STAR: "uncheck"})
        self.assertEqual(self._buy(), "bought")
        self.assertEqual(self.taps, [(90, 716), (409, 617)])

    def test_check_sets_the_tick_and_a_correct_box_is_not_tapped(self):
        self._choose(**{self.STAR: "uncheck", self.CATCH: "check"})
        self.assertEqual(self._buy(), "bought")
        self.assertEqual(self.taps, [(90, 793), (409, 617)])

    def test_a_box_that_stays_ticked_blocks_buy(self):
        self._set(716, True)
        self.dead = True
        self._choose(**{self.STAR: "uncheck"})
        with patch.object(self.f.s, "LOOTBUG_BUY_MAX_ATTEMPTS", 2):
            self.assertEqual(self._buy(), "exhausted")
        self.assertEqual(self.taps, [(90, 716)] * 4)

    def test_a_box_that_cannot_be_ticked_does_not_block_buy(self):
        self.dead = True
        self._choose(**{self.STAR: "check"})
        self.assertEqual(self._buy(), "bought")
        self.assertEqual(self.taps, [(90, 716), (90, 716), (409, 617)])

    def test_waits_for_a_row_under_a_loot_message(self):
        self._set(716, True)
        dimmed = self.screen.copy()
        dimmed[690:745] = dimmed[690:745] // 3
        self._choose(**{self.STAR: "uncheck"})
        self.frames = [dimmed.copy() for _ in range(3)]
        self.assertEqual(self._buy(), "bought")
        self.assertEqual(self.taps, [(90, 716), (409, 617)])

    def test_unreadable_checkbox_blocks_buy_only_for_uncheck(self):
        self.screen[704:728, 78:102] = 120          # Star Spawn icon stays recognisable
        for choice, result in (("uncheck", "exhausted"), ("check", "bought")):
            with self.subTest(choice=choice), patch.object(self.f.s, self.STAR, choice), \
                    patch.object(self.f.s, "LOOTBUG_BUY_MAX_ATTEMPTS", 1):
                self.taps.clear()
                self.assertEqual(self._buy(), result)
                self.assertEqual(self.taps, [(409, 617)] if result == "bought" else [])

    def test_ticked_reward_whose_icon_gets_hidden_blocks_buy(self):
        self._set(716, True)
        ticked = self.screen.copy()
        self.screen[690:745, 130:190:2] = 0         # icon no longer recognisable
        self.assertIsNone(self.f.read_reward_rows(self.screen)[0].reward)
        self.dead = True
        self._choose(**{self.STAR: "uncheck"})
        self.frames = [ticked.copy(), ticked.copy()]   # Buy search, first row read
        with patch.object(self.f.s, "LOOTBUG_BUY_MAX_ATTEMPTS", 2):
            self.assertEqual(self._buy(), "exhausted")
        self.assertEqual(self.taps, [(90, 716)])

    def test_cancel_during_the_last_attempt_is_cancelled_not_exhausted(self):
        self._set(716, True)
        self._choose(**{self.STAR: "uncheck"})
        with patch.object(self.f.s, "LOOTBUG_BUY_MAX_ATTEMPTS", 1):
            self.assertEqual(self.f._buy_when_visible(0.8, lambda: bool(self.taps)), "cancelled")
        self.assertEqual(self.taps, [(90, 716)])

    def test_popup_gone_or_cancelled_never_taps(self):
        self._choose(**{self.STAR: "uncheck"})
        self._set(716, True)
        self.assertEqual(self.f._apply_reward_choices(0.8, lambda: True), "cancelled")
        self.screen[:] = 0
        self.assertEqual(self.f._apply_reward_choices(0.8), "gone")
        self.assertEqual(self.taps, [])

    def test_failed_capture_while_reading_rows_retries_and_buys(self):
        """A failed capture is not a closed popup: the next attempt buys."""
        self._choose(**{self.STAR: "uncheck"})
        self._set(716, False)
        popup = self.screen.copy()
        shots = iter([popup, None])      # Buy search, failed row read, then live frames
        with patch.object(self.f, "_fresh_own_screen",
                          side_effect=lambda: next(shots, self.screen)):
            self.assertEqual(self._buy(), "bought")
        messages = [c.args[0] for c in self.f._log.call_args_list]
        self.assertIn("[LOOTBUG] buy attempt 2/5", messages)
        self.assertFalse(any("popup closed while" in m for m in messages))

    def test_popup_without_reward_rows_still_allows_buy(self):
        self.screen[680:1400, 109:792] = 93
        self._choose(**{self.STAR: "uncheck"})
        self.assertEqual(self._buy(), "bought")

    def _gray(self, name):
        return cv2.imread(str(self.DATA / name), cv2.IMREAD_GRAYSCALE)

    def _without_fishing_ticks(self):
        from config import registry
        patcher = patch.object(self.f.registry, "LOOTBUG_REWARDS", tuple(
            row for row in registry.LOOTBUG_REWARDS if row[0] != "LOOTBUG_REWARD_FISHING_TICKS"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_1507_popup_reads_all_three_rows_and_buys_on_one_frame(self):
        """Live frame 2026-12-27 15:07 (tests/data/lootbug/popup_fishing_ticks.png):
        Ore Income, Arch Banked Seconds and Fishing Ticks +19, all ticked. With
        the Fishing Ticks template every row is read on the first frame, so the
        Buy tap follows at once (three frames: Buy search, rows, verification)."""
        self._choose(**{self.STAR: "uncheck"})
        popup = self._gray("popup_fishing_ticks.png")
        self.screen = popup
        self.frames = [popup.copy(), popup.copy(),
                       self._gray("../freebies/mine_gauge_empty.png")]
        self.assertEqual(self._buy(), "bought")
        self.assertEqual(self.taps, [(409, 617)])
        self.assertEqual(len(self.frames), 0)
        messages = [c.args[0] for c in self.f._log.call_args_list]
        self.assertTrue(any(m.startswith("[LOOTBUG] buy box detected") and "(409,617)" in m
                            for m in messages))
        self.assertNotIn("[LOOTBUG] reward row at y=", " ".join(messages))

    def test_popup_closing_while_an_unknown_row_is_waited_out_ends_the_run(self):
        """Live 2026-12-27 15:07: with Fishing Ticks unknown (no template yet) the
        loop waited out the row; the popup then closed, its three checked
        rewards bought (66 gems, 12+22+32). The old code called that "reward
        checkboxes not as set", retried four times on the empty mine (scores
        0.283-0.274) and reported exhausted with an incident. It must end the
        run as "no_lootbug" at the first frame without the popup: no tap, no
        retry, no "not as set"."""
        self._without_fishing_ticks()
        self._choose(**{self.STAR: "uncheck"})
        popup = self._gray("popup_fishing_ticks.png")
        mine = self._gray("../freebies/mine_gauge_empty.png")
        self.screen = popup
        self.frames = [popup.copy(), popup.copy()] + [mine.copy() for _ in range(12)]
        self.assertEqual(self._buy(), "no_lootbug")
        self.assertEqual(self.taps, [])
        self.assertEqual(len(self.frames), 11)     # Buy search, first read, gone read
        messages = [c.args[0] for c in self.f._log.call_args_list]
        self.assertIn("[LOOTBUG] popup closed while reading reward rows -> nothing left to set",
                      messages)
        self.assertIn("buy attempt 1/5", " ".join(messages))
        self.assertNotIn("[LOOTBUG] reward checkboxes not as set -> retrying", messages)
        self.assertFalse(any("buy attempt 2/" in m for m in messages))


class LootbugSettingsTests(unittest.TestCase):
    def test_retired_worker_keys_are_removed_by_normalization(self):
        from config.user_overrides import normalize_user_settings
        result = normalize_user_settings({
            "startup_defaults": {"lootbug_enabled": True},
            "lootbug": {
                "LOOTBUG_CHECK_INTERVAL_S": 15, "LOOTBUG_INTERVAL_VARIANCE_PCT": 15,
                "LOOTBUG_BUSY_RETRY_S": 15, "LOOTBUG_LOCK_WAIT_S": 45,
                "LOOTBUG_SCREEN_REUSE_AGE_S": 5, "LOOTBUG_SHARED_SCREEN_SLOT": "game_scr",
                "LOOTBUG_OWN_SCREEN_SLOT": "lootbug_scr",
                "LOOTBUG_TRIGGER_FOUNDERS_ON_BUY_FAILURE": True,
                "LOOTBUG_FOUNDERS_LOOKAHEAD_S": 5, "LOOTBUG_BUY_MAX_ATTEMPTS": 4,
            }})
        self.assertNotIn("lootbug_enabled", result.get("startup_defaults", {}))
        self.assertEqual(result["lootbug"], {"LOOTBUG_BUY_MAX_ATTEMPTS": 4})


if __name__ == "__main__":
    unittest.main()
