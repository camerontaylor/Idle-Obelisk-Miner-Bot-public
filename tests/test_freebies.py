"""Freebie Store visits, FIRST/SLOW scheduling, logs and configuration without game access."""
import copy
import json
from pathlib import Path
import tempfile
import sys
import threading
import unittest
from unittest.mock import patch

from flask import Flask

import config.app_state as state
from config.user_overrides import normalize_user_settings, apply_overrides_to_settings
import test_action_results as action_results
import test_screenshot_consumers as consumers
from test_founders import ROOT, load_module


class FreebieScheduleTests(unittest.TestCase):
    def setUp(self):
        action_results.FreebieResultTests.setUp(self)
        self.state.freebies_enabled = True
        self.state.freebies_next_check_ts = 0
        self.state.ingame_action_lock = threading.Lock()
        self.feature.is_game_running.return_value = True
        self.feature._visit_requested = True       # these tests start with a requested visit

    def packs(self, banked):
        action_results.FreebieResultTests.packs(self, banked)

    def test_disable_or_reactivation_during_a_claim_stops_further_taps(self):
        for reactivate in (False, True):
            with self.subTest(reactivate=reactivate):
                self.state.freebies_enabled = True
                self.feature.tap.reset_mock()
                self.packs([2, 1, 0])

                def disable(*args, **kwargs):
                    self.feature.toggle()
                    if reactivate:
                        self.feature.toggle()
                    return True
                self.feature.tap.side_effect = disable
                self.assertFalse(self.feature._run_claim_cycle())
                self.feature.tap.assert_called_once()
                self.assertEqual(self.state.freebies_claimed_count, 0)

    def test_disable_during_long_wait_stops_before_closing(self):
        self.packs([0])
        self.feature.s.FREEBIES_POST_CLAIM_DELAY_S = 60

        def disable(seconds):
            self.assertLessEqual(seconds, 0.1)
            self.feature.toggle()
        self.feature.time.sleep.side_effect = disable
        self.assertFalse(self.feature._run_claim_cycle())
        self.feature.time.sleep.assert_called_once()
        self.feature.tap.assert_not_called()

    def test_navigation_opens_menu_then_store(self):
        miss = {"found": False, "score": .1}
        menu = {"found": True, "score": 1, "cx": 450, "cy": 1512, "x": 0, "y": 0}
        tile = {"found": True, "score": 1, "cx": 166, "cy": 400, "x": 0, "y": 0}
        # store?, menu ready?, main menu button, menu ready (poll), store tile, store (poll), close
        self.feature.find_template.side_effect = [miss, miss, menu, menu, tile, self.hit, self.hit]
        self.packs([0])
        self.assertTrue(self.feature._run_claim_cycle())
        self.assertEqual([c.args[:2] for c in self.feature.tap.call_args_list],
                         [(450, 1512), (166, 400), (20, 30)])

    def test_store_tile_missing_aborts_without_claim(self):
        miss = {"found": False, "score": .1}
        self.feature.find_template.side_effect = [miss, self.hit, miss]   # store?, menu ready, tile
        self.assertFalse(self.feature._run_claim_cycle())
        self.feature.tap.assert_not_called()
        self.assertFalse(self.feature._last_visit_ok)

    def test_disabled_statistics_does_not_track_enabled_freebies(self):
        self.state.gem_statistics_enabled = False
        self.feature._sync_statistics(True)
        self.stats.get_gem_statistics.return_value.set_active.assert_called_once_with(False)
        self.feature._run_claim_cycle()
        self.stats.get_gem_statistics.return_value.record_claim.assert_not_called()

    def run_checks(self, count=1):
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == count + 1:
                self.feature._stop_evt.set()

        with patch.object(self.feature, "_sleep_interruptible", side_effect=sleep):
            self.feature._worker()
        return sleeps

    def messages(self):
        return [call.args[0] for call in self.feature.bot_log.call_args_list]

    def test_requested_visit_then_only_the_safety_net_is_scheduled(self):
        self.assertEqual(self.run_checks(), [3, 10800])
        self.assertEqual(self.state.freebies_next_check_ts, 10900)
        self.assertEqual(self.state.freebies_claimed_count, 2)
        self.assertFalse(self.feature._visit_requested)
        self.assertFalse(self.state.ingame_action_lock.locked())
        self.assertIn("[FREEBIES] worker thread started (enabled=True, gauge trigger=75%, safety net=10800s)",
                      self.messages())
        self.assertIn("[FREEBIES] next check in 10800s (reason=ok)", self.messages())
        self.feature._stop_evt.clear()
        self.feature._visit_requested = True
        self.feature.find_template.return_value = {"found": False, "score": .1}   # no Store, no menu
        self.assertEqual(self.run_checks(), [3, 10800])     # retries come from the gauge watcher
        self.assertIn("[FREEBIES] next check in 10800s (reason=visit_failed)", self.messages())

    def test_no_periodic_visits_without_a_request(self):
        """Owner 2026-12-05: no Store navigation unless the gauge, a toggle or the safety net asks."""
        self.feature._visit_requested = False
        self.feature._next_safety_ts = 0
        clock = [100.0]
        self.feature.time.time = lambda: clock[0]
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            clock[0] += seconds
            if len(sleeps) == 3:
                self.feature._stop_evt.set()

        with patch.object(self.feature, "_sleep_interruptible", side_effect=sleep):
            self.feature._worker()
        # start delay, wait for the gauge until the safety net, the safety-net visit, next wait
        self.assertEqual(sleeps, [3, 10797, 10800])
        self.assertEqual(self.feature.tap.call_count, 3)      # only the safety-net visit: 2 claims, close
        self.assertIn("[FREEBIES] next check in 10797s (reason=waiting for the gauge)", self.messages())

    def test_missing_screenshot_is_a_failed_visit(self):
        self.feature._last_visit_ok = True
        self.feature.get_screen.return_value = (None, 0, 0)
        self.assertFalse(self.feature._run_claim_cycle())
        self.assertFalse(self.feature._last_visit_ok)
        self.feature.tap.assert_not_called()

    def test_toggle_resets_phase_countdown_and_wakes_worker(self):
        self.feature._run_claim_cycle()
        self.assertTrue(self.feature._last_visit_ok)
        self.state.freebies_next_check_ts = 1000
        self.assertFalse(self.feature.toggle())
        self.assertEqual(self.state.freebies_next_check_ts, 0)
        self.feature._wake_evt.clear()
        self.assertTrue(self.feature.toggle())
        self.assertTrue(self.feature._wake_evt.is_set())
        self.assertTrue(self.feature._visit_requested)
        self.stats.get_gem_statistics.return_value.set_active.assert_called_with(True)
        self.assertIn("[FREEBIES] toggled -> ON (checking now)", self.messages())
        self.assertIn("[FREEBIES] toggled -> OFF", self.messages())

    def test_start_resets_phase_once_and_keeps_statistics_hook(self):
        self.feature._last_visit_ok = True
        with patch.object(self.feature.threading, "Thread") as thread:
            self.feature.start()
            self.feature.start()
        thread.assert_called_once()
        thread.return_value.start.assert_called_once()
        self.assertFalse(hasattr(self.feature, "register_watcher"))
        self.assertFalse(self.feature._last_visit_ok)
        self.assertFalse(self.feature._visit_requested)     # no visit at startup: the gauge decides
        self.assertEqual(self.feature._next_safety_ts, 100 + 10800)
        self.stats.get_gem_statistics.return_value.set_active.assert_called_once_with(True)

    def test_game_absent_retries_remain_short(self):
        self.feature.is_game_running.return_value = False
        for slow in (False, True):
            with self.subTest(slow=slow):
                self.feature._stop_evt.clear()
                self.feature._last_visit_ok = slow
                self.assertEqual(self.run_checks(), [3, 30])
                self.assertEqual(self.state.freebies_next_check_ts, 130)
                self.assertIn("[FREEBIES] next check in 30s (reason=no_game)", self.messages())
        self.feature.get_screen.assert_not_called()

    def test_disabled_worker_never_captures_or_clicks(self):
        self.state.freebies_enabled = False
        self.assertEqual(self.run_checks(), [3, 5])
        self.assertEqual(self.state.freebies_next_check_ts, 0)
        self.feature.get_screen.assert_not_called()
        self.feature.tap.assert_not_called()

    def test_waiting_for_lock_is_logged_and_disable_prevents_queued_claim(self):
        feature = self.feature

        class BusyLock:
            def locked(self):
                return True

            def __enter__(self):
                feature.state.freebies_enabled = False

            def __exit__(self, *args):
                return False

        self.state.ingame_action_lock = BusyLock()
        self.assertEqual(self.run_checks(), [3, 5])        # disabled while waiting: no visit
        self.assertIn("[FREEBIES] another feature is busy -> waiting for action lock", self.messages())
        self.feature.get_screen.assert_not_called()
        self.assertEqual(self.state.freebies_next_check_ts, 0)

    def test_pause_waits_without_lock_and_a_pause_during_the_lock_wait_skips_the_claim(self):
        self.state.automation_paused = True
        self.assertEqual(self.run_checks(), [3, 10])
        self.assertIn("[FREEBIES] automation paused -> waiting", self.messages())
        self.feature.get_screen.assert_not_called()
        feature = self.feature

        class PausingLock:
            def locked(self):
                return True

            def __enter__(self):
                feature.state.automation_paused = True   # pause requested while waiting

            def __exit__(self, *args):
                return False

        self.state.automation_paused = False
        self.state.ingame_action_lock = PausingLock()
        self.feature._stop_evt.clear()
        self.assertEqual(self.run_checks(), [3, 10])
        self.feature.get_screen.assert_not_called()
        self.feature.tap.assert_not_called()


class FreebieCutRowAndGaugeTests(unittest.TestCase):
    def setUp(self):
        action_results.FreebieResultTests.setUp(self)

    def packs(self, banked, lit=None):
        action_results.FreebieResultTests.packs(self, banked, lit)

    def test_cut_off_row_scrolls_on_from_here_and_claims(self):
        self.packs([None, None, 13, 0])           # cut row (first frame, re-read), one slow scroll: 13 lit
        self.feature.scroll_up.return_value = True
        self.assertTrue(self.feature._run_claim_cycle())
        self.feature.scroll_down.assert_not_called()          # no scroll back to the top
        self.feature.scroll_up.assert_called_once()
        self.assertEqual(self.state.freebies_claimed_count, 13)  # one tap took the whole bank
        self.assertTrue(self.feature._last_visit_ok)

    def test_scroll_to_top_swipes_start_below_the_loot_tables_button(self):
        """v2.2.62 2026-12-10: the Store's "Loot Tables" button (690-830 x
        108-158) sat under the scroll-to-top swipe's start (740, 127): every
        swipe opened the loot table window."""
        import config.settings as settings
        x1, y1, x2, y2 = settings.FREEBIES_CLAIM_ROI
        self.assertGreater(y1 + 20, 158)          # core.scroll starts a fast "down" swipe 20 px inside
        self.feature.scroll_down.return_value = True
        with patch.object(self.feature, "_cycle_wait", return_value=True), \
                patch.object(self.feature, "_cycle_active", return_value=True):
            self.assertTrue(self.feature._scroll_to_top(0))
        for call in self.feature.scroll_down.call_args_list:
            self.assertGreaterEqual(call.kwargs["area"][1], 160)

    def test_scrolls_stay_in_the_left_margin_strip(self):
        """2026-12-11 23:20: the scrolls ran down x=740 (the Store's price-button
        column) and one opened a real-money Google Play purchase. Every scroll
        (to the top and the slow search) must stay in x 5-25."""
        self.packs([None, None, None, None, None, None])     # row never found: every scroll runs
        self.feature.scroll_up.return_value = True
        self.feature.scroll_down.return_value = True
        with patch.object(self.feature, "_cycle_wait", return_value=True), \
                patch.object(self.feature, "_cycle_active", return_value=True):
            self.feature._find_pack(self.feature._fresh_screen(), 0)
        calls = self.feature.scroll_down.call_args_list + self.feature.scroll_up.call_args_list
        self.assertTrue(calls)
        for call in calls:
            x1, _y1, x2, _y2 = call.kwargs["area"]
            self.assertTrue(0 <= x1 <= x2 <= 30, call.kwargs["area"])

    def test_one_tap_draining_the_bank_counts_every_pack(self):
        """Live 2026-12-05 09:00: one tap, Banked 13/13 -> 0/13."""
        self.packs([13, 0])
        self.assertTrue(self.feature._run_claim_cycle())
        self.assertEqual(self.feature.tap.call_count, 2)          # claim, close
        self.assertEqual(self.state.freebies_claimed_count, 13)
        self.assertEqual(self.state.freebies_diamonds_total, 13 * 28)
        self.assertTrue(any("claimed 13 of 13 banked in 1 tap(s) (confirmed)" in c.args[0]
                            for c in self.feature.bot_log.call_args_list))

    def test_partial_drain_keeps_tapping_until_empty(self):
        self.packs([13, 10, 0])
        self.assertTrue(self.feature._run_claim_cycle())
        self.assertEqual(self.feature.tap.call_count, 3)          # two claims, close
        self.assertEqual(self.state.freebies_claimed_count, 13)

    def test_claim_taps_are_bounded(self):
        self.packs(list(range(40, 0, -1)))                        # one pack per tap, never empty
        self.assertTrue(self.feature._run_claim_cycle())
        self.assertEqual(self.feature.tap.call_count, self.feature._MAX_CLAIM_TAPS + 1)
        self.assertEqual(self.state.freebies_claimed_count, self.feature._MAX_CLAIM_TAPS)

    def test_unconfirmed_second_tap_stops_and_keeps_the_first(self):
        self.packs([13, 5, 5])
        self.assertTrue(self.feature._run_claim_cycle())
        self.assertEqual(self.state.freebies_claimed_count, 8)
        self.feature._dump.assert_called_once()

    def test_full_gauge_without_a_claim_is_a_failed_visit(self):
        self.feature.shop_fill = lambda img: 1.0
        self.packs([0], lit=False)
        self.assertTrue(self.feature._run_claim_cycle())       # menu closed
        self.feature._dump.assert_called_once()
        self.assertFalse(self.feature._last_visit_ok)
        self.assertTrue(any("full freebie bank" in c.args[0] for c in self.feature.bot_log.call_args_list))

    def test_partial_gauge_without_a_claim_is_a_normal_visit(self):
        self.feature.shop_fill = lambda img: 0.5
        self.packs([0], lit=False)
        self.assertTrue(self.feature._run_claim_cycle())
        self.feature._dump.assert_not_called()
        self.assertTrue(self.feature._last_visit_ok)


class FreebieGaugeWatcherTests(unittest.TestCase):
    """Passive trigger: the shop-button gauge on the Stars worker's mine frames."""
    def setUp(self):
        import cv2
        action_results.FreebieResultTests.setUp(self)
        self.state.freebies_enabled = True
        self.feature._visit_requested = False
        self.feature._visit_request_ts = 0.0
        self.feature._wake_evt.clear()
        self.feature._stop_evt.clear()
        self.feature._gauge_failures = 0
        self.feature._gauge_fail_log_ts = 0.0
        self.frame = lambda name: cv2.imread(str(ROOT / f"tests/data/freebies/{name}.png"))
        from core.frames import Frame
        from features import watch_list, watchers, workflows
        import features as features_pkg
        self.Frame = Frame
        self.watchers = watchers
        self.watcher = watch_list.get("freebie_gauge")
        self.watcher.last_run_ts = 0.0
        for p in (patch.object(state, "game_running", True),
                  patch.object(features_pkg, "freebies", self.feature, create=True),
                  patch.object(workflows, "on_watcher_hit", return_value=None)):
            p.start()
            self.addCleanup(p.stop)

    def packs(self, banked, lit=None):
        action_results.FreebieResultTests.packs(self, banked, lit)

    def test_real_frames_full_gauge_hits_partial_does_not(self):
        self.assertIn("100%", self.feature.gauge_detect(self.frame("mine_gauge_full"), None, 0))
        self.assertIsNone(self.feature.gauge_detect(self.frame("mine_gauge_partial"), None, 0))
        self.assertIsNone(self.feature.gauge_detect(self.frame("mine_gauge_empty"), None, 0))

    def test_triggers_at_the_threshold_not_below(self):
        for fill, hit in ((0.74, False), (0.75, True), (1.0, True)):
            with self.subTest(fill=fill):
                self.feature.shop_fill = lambda img, f=fill: f
                self.assertEqual(bool(self.feature.gauge_detect(object(), None, 0)), hit)

    def test_full_gauge_logs_an_error_once_per_episode_and_counts_it(self):
        self.state.freebies_gauge_full_count = 0
        self.feature._gauge_full_episode = False

        def errors():
            return [c.args for c in self.feature.bot_log.call_args_list if "ERROR gauge full" in c.args[0]]
        for fill in (0.97, 0.98, 1.0, 1.0):           # one episode
            self.feature.shop_fill = lambda img, f=fill: f
            self.assertTrue(self.feature.gauge_detect(object(), None, 0))
        self.assertEqual(len(errors()), 1)
        self.assertEqual(errors()[0][1], "FULL")
        self.assertIn("possible overflow", errors()[0][0])
        self.assertEqual(self.state.freebies_gauge_full_count, 1)
        for fill in (0.2, 1.0):                       # drops after a claim, fills again: new episode
            self.feature.shop_fill = lambda img, f=fill: f
            self.feature.gauge_detect(object(), None, 0)
        self.assertEqual(len(errors()), 2)
        self.assertEqual(self.state.freebies_gauge_full_count, 2)
        self.feature._gauge_full_episode = False
        self.feature.shop_fill = lambda img: None     # unreadable does not end or start an episode
        self.feature.gauge_detect(object(), None, 0)
        self.assertEqual(self.state.freebies_gauge_full_count, 2)

    def test_disabled_freebies_never_hit(self):
        self.state.freebies_enabled = False
        self.assertIsNone(self.feature.gauge_detect(self.frame("mine_gauge_full"), None, 0))

    def test_unreadable_gauge_is_counted_and_logged_rate_limited(self):
        for now in (1000.0, 1010.0, 1020.0):
            self.assertIsNone(self.feature.gauge_detect(object(), None, now))
        self.assertIsNone(self.feature.gauge_detect(object(), None, 1700.0))
        logs = [c.args[0] for c in self.feature.bot_log.call_args_list if "gauge unreadable" in c.args[0]]
        self.assertEqual(len(logs), 2)
        self.assertIn("on 1 mine frame(s)", logs[0])
        self.assertIn("on 3 mine frame(s)", logs[1])

    def test_watcher_requests_a_visit_once_per_cooldown_and_only_on_the_mine(self):
        watcher = self.watcher
        self.assertEqual((watcher.every_s, watcher.needs_mine), (10, True))
        full = self.frame("mine_gauge_full")
        with patch.object(self.feature.time, "time", side_effect=[1000.0, 1030.0, 1300.0]):
            self.watchers.run([watcher], self.Frame(full, None, False, 999.9, 1000.0), now=1000.0)
            self.assertFalse(self.feature._visit_requested)
            self.watchers.run([watcher], self.Frame(full, None, True, 999.9, 1000.0), now=1000.0)
            self.assertTrue(self.feature._visit_requested)
            self.assertTrue(self.feature._wake_evt.is_set())
            self.feature._visit_requested = False
            self.watchers.run([watcher], self.Frame(full, None, True, 1029.9, 1030.0), now=1030.0)
            self.assertFalse(self.feature._visit_requested)
            self.watchers.run([watcher], self.Frame(full, None, True, 1299.9, 1300.0), now=1300.0)
            self.assertTrue(self.feature._visit_requested)

    def test_partial_gauge_never_requests(self):
        for now in (1000.0, 1030.0, 1400.0):
            img = self.frame("mine_gauge_partial")
            self.watchers.run([self.watcher], self.Frame(img, None, True, now - 0.1, now), now=now)
        self.assertFalse(self.feature._visit_requested)


class FreebieStoreFrameTests(unittest.TestCase):
    """Live Store frame (2026-11-27): Freebie Pack row with "Banked: 0/2" and a dark Claim."""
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


class FreebieConfigTests(unittest.TestCase):
    def test_legacy_migration_preserves_input_and_explicit_new_values(self):
        old = {"freebies": {"FREEBIES_CHECK_INTERVAL_S": 75}}
        original = copy.deepcopy(old)
        migrated = normalize_user_settings(old)
        self.assertEqual(old, original)
        self.assertEqual(migrated, {"freebies": {"FREEBIES_CHECK_INTERVAL_S_FIRST": 75}})
        self.assertEqual(normalize_user_settings(migrated), migrated)
        old["freebies"].update(FREEBIES_CHECK_INTERVAL_S_FIRST=12,
                              FREEBIES_CHECK_INTERVAL_S_SLOW=2700)
        settings = {}
        apply_overrides_to_settings(settings, old)
        self.assertEqual(settings, {"FREEBIES_CHECK_INTERVAL_S_FIRST": 12,
                                    "FREEBIES_CHECK_INTERVAL_S_SLOW": 2700})

    def test_api_migrates_saves_and_validates_both_intervals(self):
        api = load_module("freebie_config_api_under_test", "web/config_api.py")
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            root = Path(folder)
            (root / "config").mkdir()
            path = root / "config/user_settings.json"
            path.write_text(json.dumps({"freebies": {"FREEBIES_CHECK_INTERVAL_S": 75}}), encoding="utf-8")
            app = Flask(__name__)
            app.register_blueprint(api.config_bp)
            with patch.object(api, "BASE_DIR", root), patch.object(api, "_push_log"):
                client = app.test_client()
                response = client.get("/api/config/settings")
                self.assertEqual(response.status_code, 200)
                data = response.get_json()
                self.assertEqual(data["freebies"]["FREEBIES_CHECK_INTERVAL_S_FIRST"], 75)
                self.assertEqual(data["freebies"]["FREEBIES_CHECK_INTERVAL_S_SLOW"], 900)
                self.assertNotIn("FREEBIES_CHECK_INTERVAL_S", data["freebies"])
                data["freebies"]["FREEBIES_CHECK_INTERVAL_S_SLOW"] = 2800
                self.assertEqual(client.post("/api/config/settings", json=data).status_code, 200)
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(saved["freebies"], data["freebies"])
                for key in ("FREEBIES_CHECK_INTERVAL_S_FIRST", "FREEBIES_CHECK_INTERVAL_S_SLOW"):
                    for invalid in (0, -1, True, "45", None, float("inf")):
                        bad = copy.deepcopy(data)
                        bad["freebies"][key] = invalid
                        self.assertEqual(client.post("/api/config/settings", json=bad).status_code, 400)
                        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), saved)

class LeaveStoreTests(unittest.TestCase):
    """Owner 2026-12-12 ("add hardening"): a visit never leaves the Store open."""
    def packs(self, banked):
        action_results.FreebieResultTests.packs(self, banked)

    def setUp(self):
        action_results.FreebieResultTests.setUp(self)
        import types
        from unittest.mock import Mock
        self.nav = types.ModuleType("features.ui_nav")
        self.nav.where = Mock(return_value="menu_page")
        self.nav.back_to_mine = Mock(return_value="mine")
        import features
        for p in (patch.dict(sys.modules, {"features.ui_nav": self.nav}),
                  patch.object(features, "ui_nav", self.nav, create=True)):
            p.start()
            self.addCleanup(p.stop)

    def test_failed_visit_closes_the_store(self):
        from unittest.mock import Mock
        self.feature._run_claim_cycle = Mock(return_value=False)
        self.assertFalse(self.feature._visit())
        self.nav.back_to_mine.assert_called_once()

    def test_visit_on_the_mine_does_nothing_more(self):
        from unittest.mock import Mock
        self.nav.where.return_value = "mine"
        self.feature._run_claim_cycle = Mock(return_value=True)
        self.assertTrue(self.feature._visit())
        self.nav.back_to_mine.assert_not_called()

    def test_an_error_in_the_visit_still_closes(self):
        from unittest.mock import Mock
        self.feature._run_claim_cycle = Mock(side_effect=RuntimeError("boom"))
        with self.assertRaises(RuntimeError):
            self.feature._visit()
        self.nav.back_to_mine.assert_called_once()
