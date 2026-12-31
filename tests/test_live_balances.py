"""Balances read off the mine once a second (owner 2026-12-31): the totals of
the resource panel (features/resource_panel.py note_totals) and gold, gems, XP
and level from the HUD (features/game_data.py hud_detect, detect_level)."""
import re
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from core.two_reads import TwoReads
from features import currency_panel, detect_level, game_data, resource_panel as rp, run_tracker, star_levels, targets
from tests.frame_helpers import isolate_temp, make_frame

DATA = Path(__file__).resolve().parents[1] / "tests" / "data"
STEAM = ("ores_w3", "steamstone", "ore")
VEIN = ("chests", "industrial_veins", "value")


def panel_frame(name="industrial_floor_5rows.png"):
    band = cv2.imread(str(DATA / "resource_panel" / name))
    img = np.zeros((1600, 900, 3), np.uint8)
    img[90:90 + band.shape[0], :band.shape[1]] = band
    return img


class LiveCase(unittest.TestCase):
    def setUp(self):
        isolate_temp(self)
        rp.reset()
        self.addCleanup(rp.reset)
        run_tracker.reset_for_tests()
        self.addCleanup(run_tracker.reset_for_tests)
        for target, name, value in (
                (state, "currency_panel", None), (state, "currency_panel_ts", 0.0),
                (state, "currency_panel_tabs", []), (state, "currency_panel_tab_ts", {}),
                (state, "currency_panel_value_ts", {}), (state, "currency_panel_seen_ts", {}),
                (state, "currency_panel_spent_ts", {}),
                (state, "currency_panel_last_error", ""), (state, "detect_level_enabled", True),
                (state, "current_level", None), (state, "current_level_ts", 0.0),
                (game_data, "_hud", {}), (game_data, "_hud_agreed", TwoReads()),
                (detect_level, "_last_note_ts", None), (detect_level, "_last_xp_record_ts", None),
                (s, "RESOURCE_PANEL_LOG", "off"), (s, "RESOURCE_PANEL_INTERVAL_S", 1.0)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def scan(self, dataset, now, ok=True):
        with mock.patch.object(currency_panel.time, "time", return_value=now):
            currency_panel._publish({"ok": ok, "dataset": dataset, "tabs": list(dataset), "requested": list(dataset),
                                     "error": None if ok else "did not close"}, 0.0, lambda m: None)


class LastReadingTests(LiveCase):
    """`last` and `age_s` of a target's cost: what the dashboard shows when no
    decision may use the balance any more."""

    CFG = {"name": "x", "page": "construct_research", "costs": ["Steamstone", "gems", "Ransomite"], "buy": True}

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(game_data, "prestiged_at", return_value=0.0)
        self.prestige = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(targets, "stored_needs", return_value=[1.0, 1.0, 1.0])
        patcher.start()
        self.addCleanup(patcher.stop)
        self.now = time.time()
        self.scan({"ores_w3": {"steamstone": {"ore": 1.0, "bars": 5e12}}}, self.now - 100)
        game_data._hud["gems"] = (813.0, self.now - 50)

    def test_a_trusted_balance_has_no_last(self):
        steam, gems, never = targets.cost_status(self.CFG)
        self.assertEqual(steam, {"resource": "Steamstone", "have": 5e12, "need": 1.0, "met": True,
                                 "last": None, "age_s": None})
        self.assertEqual((gems["have"], gems["last"]), (813.0, None))
        self.assertEqual((never["have"], never["last"], never["age_s"]), (None, None, None))

    def check_shown_but_unknown(self):
        """Everything a decision reads stays unknown, although the amount would be enough."""
        steam, gems, _never = targets.cost_status(self.CFG)
        self.assertEqual((steam["have"], steam["met"], steam["last"]), (None, None, 5e12))
        self.assertAlmostEqual(steam["age_s"], 100, delta=5)
        self.assertIsNone(game_data.balance("Steamstone"))
        self.assertIsNone(targets.data_progress(self.CFG, 1e9)[0][0])
        return gems

    def test_after_a_purchase_the_old_balance_decides_nothing(self):
        game_data.invalidate(["ores_w3"])
        self.check_shown_but_unknown()

    def test_after_a_failed_scan_the_old_balance_decides_nothing(self):
        state.currency_panel_last_error = "did not close"
        self.check_shown_but_unknown()

    def test_after_a_prestige_the_old_balance_decides_nothing(self):
        self.prestige.return_value = self.now - 10
        gems = self.check_shown_but_unknown()
        self.assertEqual((gems["have"], gems["met"], gems["last"]), (None, None, 813.0))

    def test_only_the_dashboard_reads_the_last_reading(self):
        root = Path(__file__).resolve().parents[1]
        users = {path.relative_to(root).as_posix() for folder in ("features", "core", "web")
                 for path in (root / folder).rglob("*.py")
                 if re.search(r"\blast_reading\(|\bcost_status\(", path.read_text(encoding="utf-8"))}
        self.assertEqual(users, {"features/game_data.py", "features/targets.py", "features/target_queue.py"})
        text = (root / "features/targets.py").read_text(encoding="utf-8")
        self.assertEqual(text.count("last_reading("), 1)          # in cost_status
        self.assertEqual(text.count("cost_status("), 1)           # its definition: describe() is the only caller


class IconKeyTests(unittest.TestCase):
    def test_every_library_icon_names_one_recorded_balance(self):
        names = set(rp.load_icons().names)
        keys = {name: rp.balance_key(name) for name in names}
        self.assertEqual([n for n, key in keys.items() if key is None], [])
        self.assertEqual(len(set(keys.values())), len(names))        # no two icons share a balance
        self.assertEqual(set(rp.ICON_SLUGS) - names, set())

    def test_every_resource_the_panel_can_show_has_an_icon(self):
        have = {rp.balance_key(name) for name in rp.load_icons().names}
        want = {(tab, slug, field) for tab in currency_panel.ORE_TABS
                for slug, _name in currency_panel.TAB_ROWS[tab] for field in ("ore", "bars")}
        want |= {("chests", slug, "value") for slug, _name in currency_panel.TAB_ROWS["chests"]
                 if slug.endswith("_veins")}
        want |= {("stars", slug, "value") for slug, _name in currency_panel.TAB_ROWS["stars"]}
        self.assertEqual(want - have, set())

    def test_keys(self):
        for icon, key in (("bar_blue", ("ores_w1", "mithril", "bars")), ("ore_steamstone", STEAM),
                          ("vein_skull", ("chests", "stone_veins", "value")),
                          ("star_super", ("stars", "super_stars", "value")), ("star_leo", ("stars", "leo", "value")),
                          ("u13406", None), ("", None), (None, None)):
            self.assertEqual(rp.balance_key(icon), key, icon)


class PanelTotalsTests(LiveCase):
    def test_two_reads_record_ores_bars_and_veins_with_the_log_off(self):
        img = panel_frame()
        rp.log_detect(make_frame(img, ts=1000.0))
        self.assertIsNone(state.currency_panel)                      # one read is not enough
        rp.log_detect(make_frame(img, ts=1001.0))
        self.assertEqual(state.currency_panel["ores_w3"]["steamstone"], {"ore": 11.35e9, "bars": 608.2e12})
        self.assertEqual(state.currency_panel["chests"], {"industrial_veins": 909818.0})
        self.assertEqual(game_data.balance("Industrial veins", max_age_s=5, now=1002.0), 909818.0)
        self.assertIsNone(game_data.balance("Industrial veins", max_age_s=5, now=1010.0))
        self.assertFalse(Path(rp.csv_path()).exists())

    def test_a_star_total_is_recorded(self):
        for ts in (1000.0, 1001.0):
            rp.log_detect(make_frame(panel_frame("snow_ore_vein_star.png"), ts=ts))
        self.assertEqual(list(state.currency_panel["stars"].values()), [475.0])

    def test_only_a_change_is_written_but_an_equal_total_stays_fresh(self):
        self.assertEqual(game_data.note_totals({VEIN: 5.0}, 1000.0), [VEIN])
        before = state.currency_panel
        self.assertEqual(game_data.note_totals({VEIN: 5.0}, 1001.0), [])
        self.assertIs(state.currency_panel, before)
        self.assertEqual(game_data.value_ts("chests", "industrial_veins"), 1001.0)
        self.assertEqual(game_data.note_totals({VEIN: 6.0}, 1002.0), [VEIN])
        self.assertEqual(before["chests"]["industrial_veins"], 5.0)  # a published dict never changes

    def row(self, total, y=113, dist=0.0, icon="vein_industrial"):
        return rp.Row(0, y, 700, None, False, total, "", icon, "vein", known_icon=True, icon_dist=dist)

    def test_a_covered_digit_a_doubtful_icon_and_a_low_row_are_not_recorded(self):
        for ts, total in ((1000.0, 61297.0), (1001.0, 6.1356), (1002.0, 61359.0)):
            rp.note_totals([self.row(total)], ts)
        self.assertIsNone(state.currency_panel)
        for ts in (1003.0, 1004.0):
            rp.note_totals([self.row(7e4, dist=15.0), self.row(7e4, y=395)], ts)
        self.assertIsNone(state.currency_panel)
        for ts in (1005.0, 1006.0):
            rp.note_totals([self.row(7e4, y=348)], ts)               # the sixth row counts
        self.assertEqual(state.currency_panel["chests"]["industrial_veins"], 7e4)


    def test_a_fast_delve_confirms_on_the_next_frame_or_by_the_recorded_balance(self):
        img = panel_frame()
        rp.log_detect(make_frame(img, ts=1000.0))
        rp.log_detect(make_frame(img, ts=1000.43))                   # inside the one-second interval
        self.assertEqual(state.currency_panel["chests"]["industrial_veins"], 909818.0)
        rp.reset()                                                   # a single sighting later on
        rp.note_totals([self.row(950000.0)], 2000.0)
        self.assertEqual(state.currency_panel["chests"]["industrial_veins"], 950000.0)
        rp.note_totals([self.row(9.5)], 3000.0)                      # covered digits: nothing vouches for it
        self.assertEqual(state.currency_panel["chests"]["industrial_veins"], 950000.0)


class FreshnessTests(LiveCase):
    def test_a_live_value_does_not_freshen_the_rest_of_its_tab(self):
        self.scan({"chests": {"industrial_veins": 5.0, "roman_veins": 9.0}}, 1000.0)
        game_data.note_totals({VEIN: 7.0}, 1100.0)
        self.assertEqual(game_data.panel_value("chests", "industrial_veins", max_age_s=30, now=1110.0), 7.0)
        self.assertIsNone(game_data.panel_value("chests", "roman_veins", max_age_s=30, now=1110.0))
        self.assertEqual(game_data.stale_tabs(["chests"], 30, now=1110.0), ["chests"])

    def test_a_scan_replaces_live_values_and_older_frames_are_ignored(self):
        game_data.note_totals({VEIN: 7.0}, 1000.0)
        self.scan({"chests": {"industrial_veins": 8.0}}, 1010.0)
        self.assertEqual(state.currency_panel_value_ts, {})
        self.assertEqual(game_data.note_totals({VEIN: 7.0}, 1009.0), [])
        self.assertEqual(game_data.panel_value("chests", "industrial_veins"), 8.0)

    def test_a_purchase_forgets_live_values_until_the_next_read(self):
        game_data.note_totals({VEIN: 7.0, STEAM: 3.0}, 1000.0)
        with mock.patch.object(game_data.time, "time", return_value=1002.0):
            game_data.invalidate(["chests"])
        self.assertIsNone(game_data.panel_value("chests", "industrial_veins"))
        self.assertEqual(game_data.panel_value("ores_w3", "steamstone", "ore"), 3.0)
        self.assertEqual(game_data.note_totals({VEIN: 7.0}, 1001.9), [])     # captured before the purchase
        self.assertIsNone(game_data.panel_value("chests", "industrial_veins"))
        with mock.patch.object(game_data.time, "time", return_value=1003.0):
            game_data.invalidate()
        self.assertIsNone(game_data.panel_value("ores_w3", "steamstone", "ore"))
        self.assertEqual(game_data.note_totals({STEAM: 3.0}, 1002.5), [])
        self.assertIsNone(game_data.panel_value("ores_w3", "steamstone", "ore"))
        game_data.note_totals({VEIN: 2.0}, 1005.0)
        self.assertEqual(game_data.panel_value("chests", "industrial_veins"), 2.0)

    def test_a_failed_scan_is_not_trusted_but_a_later_live_value_is(self):
        self.scan({"chests": {"industrial_veins": 5.0, "roman_veins": 9.0}}, 1000.0, ok=False)
        self.assertIsNone(game_data.panel_value("chests", "industrial_veins"))
        game_data.note_totals({VEIN: 7.0}, 1001.0)
        self.assertEqual(game_data.panel_value("chests", "industrial_veins"), 7.0)
        self.assertIsNone(game_data.panel_value("chests", "roman_veins"))

    def test_a_prestige_makes_live_values_missing(self):
        game_data.note_totals({VEIN: 7.0}, 1000.0)
        with mock.patch.object(run_tracker, "prestiged_at", return_value=1001.0):
            self.assertIsNone(game_data.panel_value("chests", "industrial_veins"))

    def test_a_live_star_is_a_balance_but_not_a_rate(self):
        star_levels.reset()
        self.addCleanup(star_levels.reset)
        self.scan({"stars": {"leo": 100.0}}, 1000.0)
        star_levels._take_panel()
        game_data.note_totals({("stars", "leo", "value"): 400.0}, 1100.0)
        self.assertEqual(star_levels._take_panel(), 1000.0)          # still the tab's read time
        self.assertEqual(star_levels._balance["leo"], (400.0, 1100.0))
        self.assertNotIn("leo", star_levels._rate)


class HudTests(LiveCase):
    def setUp(self):
        super().setUp()
        self.gray = cv2.imread(str(DATA / "metrics" / "bomb_panel_counts.png"), cv2.IMREAD_GRAYSCALE)

    def test_gold_gems_and_xp_need_two_reads(self):
        state.current_level, state.current_level_ts = 140, 1000.0
        game_data.hud_detect(make_frame(None, ts=1000.0, gray=self.gray))
        self.assertEqual((game_data._hud, run_tracker.latest_xp()), ({}, None))
        game_data.hud_detect(make_frame(None, ts=1001.0, gray=self.gray))
        self.assertEqual(game_data.hud_reading("gold"), (1.34e8, 1001.0))
        self.assertEqual(game_data.hud_reading("gems"), (2872.0, 1001.0))
        self.assertEqual(run_tracker.latest_xp(), (1001.0, 140, 2.53e13, 3.04e13))
        self.assertEqual(run_tracker._xp, [])                        # the rate keeps its own readings

    def test_the_level_switch_stops_it(self):
        state.detect_level_enabled = False
        for ts in (1000.0, 1001.0):
            game_data.hud_detect(make_frame(None, ts=ts, gray=self.gray))
        self.assertEqual(game_data._hud, {})

    def test_the_minute_sample_does_not_hide_a_newer_live_xp(self):
        run_tracker.note_live_xp(140, 5.0, 9.0, 1010.0)
        run_tracker.note_xp(140, 4.0, 9.0, "exp", ts=1000.0)
        self.assertEqual(run_tracker.latest_xp(), (1010.0, 140, 5.0, 9.0))
        run_tracker.note_xp(140, 6.0, 9.0, "exp", ts=1060.0)
        self.assertEqual(run_tracker.latest_xp(), (1060.0, 140, 6.0, 9.0))

    def test_level_every_second_but_the_run_tracker_every_five(self):
        with mock.patch.object(detect_level, "parse_level", side_effect=[(140 + i, "") for i in range(11)]), \
                mock.patch.object(detect_level, "_record_xp"), \
                mock.patch.object(run_tracker, "note_level") as noted:
            for i in range(11):
                detect_level.level_detect(make_frame(self.gray, ts=1000.0 + i, gray=self.gray))
                self.assertEqual((state.current_level, state.current_level_ts), (140 + i, 1000.0 + i))
        self.assertEqual([call.args for call in noted.call_args_list],
                         [(140, 1000.0), (145, 1005.0), (150, 1010.0)])

    def test_three_low_seconds_are_not_a_prestige(self):
        reads = [140] * 11 + [14] * 3 + [140] * 6
        with mock.patch.object(detect_level, "parse_level", side_effect=[(lv, "") for lv in reads]), \
                mock.patch.object(detect_level, "_record_xp"), \
                mock.patch.object(run_tracker, "_save"), mock.patch.object(run_tracker, "reset_features") as reset:
            for i in range(len(reads)):
                detect_level.level_detect(make_frame(self.gray, ts=1000.0 + i, gray=self.gray))
        reset.assert_not_called()
        self.assertEqual(run_tracker.snapshot()["best_level"], 140)


if __name__ == "__main__":
    unittest.main()
