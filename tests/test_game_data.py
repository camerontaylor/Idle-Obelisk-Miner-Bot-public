"""Shared game data (features/game_data.py) and the targets' use of it
(owner 2026-12-19: progress from the stats export and the Currencies panel,
the page opened only to buy; one data grab shared by every reader)."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2

import config.app_state as state
from features import currency_panel, game_data, targets, workflows
from tests.target_helpers import make_cfg, queue_patch

DATA = Path(__file__).resolve().parents[1] / "tests/data/targets"
VOLCANO_TPL = "workflows/targets/research_volcano_veins_tpl.png"
VOLCANO = make_cfg(name="volcano", page="construct_research", row_template=VOLCANO_TPL,
                   costs=["Jungle veins", "Infernite", "Blood-Onyx"], min_charges=1700)

_PANEL_KEYS = ("currency_panel", "currency_panel_ts", "currency_panel_tabs",
               "currency_panel_tab_ts", "currency_panel_last_error")


class PanelStateMixin:
    def setUp(self):
        saved = {k: getattr(state, k, None) for k in _PANEL_KEYS}
        self.addCleanup(lambda: [setattr(state, k, v) for k, v in saved.items()])
        state.currency_panel, state.currency_panel_ts, state.currency_panel_tabs = None, 0.0, []
        state.currency_panel_tab_ts, state.currency_panel_last_error = {}, ""

    def panel(self, tabs, age=10.0, now=None):
        now = time.time() if now is None else now
        state.currency_panel = dict(tabs)
        state.currency_panel_tab_ts = {tab: now - age for tab in tabs}


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "latest.json"
        for patcher in (mock.patch.object(game_data, "_EXPORT_PATH", self.path),
                        mock.patch.object(targets, "_PROGRESS", Path(self.tmp.name) / "targets.json")):
            patcher.start()
            self.addCleanup(patcher.stop)
        game_data.reset_export_cache()
        self.addCleanup(game_data.reset_export_cache)

    def write(self, stats):
        self.path.write_text(json.dumps({"stats": stats, "time": 46010.4}))

    def test_values_and_arrays(self):
        self.write({"vein_researched_array": 10.0, "workshop_array": [1.0, 16.0], "flag": True})
        with mock.patch.object(game_data, "after_prestige", return_value=False):   # an old run's export
            self.assertIsNone(game_data.export_value("vein_researched_array"))
            self.assertEqual(game_data.export_value("vein_researched_array", permanent=True), 10.0)
        self.assertEqual(game_data.export_value("vein_researched_array"), 10.0)
        self.assertEqual(game_data.export_value("workshop_array[1]"), 16.0)
        self.assertIsNone(game_data.export_value("workshop_array[5]"))
        self.assertIsNone(game_data.export_value("flag"))          # a bool is no count
        self.assertIsNone(game_data.export_value("missing"))

    def test_world3_statues_are_counted_from_their_stages(self):
        # 2026-12-29: one statue built by hand; the bot still said 0 and put the
        # amounts of statue 2 beside the bars of statue 1.
        stages = {f"statue_{i}_set{s}": v for i in range(9) for s, v in ((1, 3.0), (2, 0.0), (3, 0.0))}
        self.write(stages)
        self.assertEqual(targets.level_of("build_w3_statues"), 0)
        self.write({**stages, "statue_0_set2": 1.0, "statue_4_set2": 3.0})     # a later stage is one statue too
        game_data.reset_export_cache()
        self.assertEqual(game_data.export_value("statue_*_set2>=1"), 2.0)
        self.assertEqual(targets.level_of("build_w3_statues"), 2)
        self.write({"other": 1.0})
        game_data.reset_export_cache()
        self.assertIsNone(game_data.export_value("statue_*_set2>=1"))

    def test_no_export_is_none(self):
        self.assertIsNone(game_data.export())
        self.assertIsNone(game_data.export_value("vein_researched_array"))

    def test_the_export_marks_a_target_done(self):
        self.write({"vein_researched_array": 10.0})
        self.assertEqual(targets.level_of("unlock_volcano_veins"), 0)
        self.write({"vein_researched_array": 11.0})
        game_data.reset_export_cache()        # same mtime granularity in a fast test
        self.assertEqual(targets.level_of("unlock_volcano_veins"), 1)
        self.assertTrue(targets.target_done(dict(VOLCANO, name="unlock_volcano_veins")))


class BalanceTest(PanelStateMixin, unittest.TestCase):
    def test_names_map_to_their_tab(self):
        self.assertEqual(game_data.resource_source("Blood-Onyx"), ("ores_w2", "blood_onyx", "bars"))
        self.assertEqual(game_data.resource_source("Tin"), ("ores_w1", "tin", "bars"))
        self.assertEqual(game_data.resource_source("Jungle veins"), ("chests", "jungle_veins", "value"))
        self.assertEqual(game_data.resource_source("Volcano veins"), ("chests", "volcano_veins", "value"))
        self.assertIsNone(game_data.resource_source("gems"))
        self.assertEqual(game_data.tabs_for(["Jungle veins", "Infernite", "Tin"]), ["chests", "ores_w1", "ores_w2"])

    def test_fresh_stale_and_failed(self):
        self.panel({"ores_w2": {"infernite": {"ore": 1.0, "bars": 9e9}}, "chests": {"jungle_veins": 600e3}})
        self.assertEqual(game_data.balance("Infernite", max_age_s=60), 9e9)
        self.assertEqual(game_data.balance("Jungle veins", max_age_s=60), 600e3)
        self.assertIsNone(game_data.balance("Infernite", max_age_s=5))       # 10 s old
        state.currency_panel_last_error = "the Currencies panel did not open"
        self.assertIsNone(game_data.balance("Infernite", max_age_s=60))

    def test_scan_merges_tabs_with_their_own_time(self):
        state.currency_panel = {"chests": {"jungle_veins": 5.0}}
        state.currency_panel_tab_ts = {"chests": 100.0}
        result = {"ok": True, "dataset": {"ores_w2": {"lapis": {"ore": 1.0, "bars": 2.0}}},
                  "tabs": ["ores_w2"], "requested": ["ores_w2"], "error": None}
        currency_panel._publish(result, time.monotonic(), lambda m: None)
        self.assertEqual(set(state.currency_panel), {"chests", "ores_w2"})
        self.assertEqual(state.currency_panel_tab_ts["chests"], 100.0)
        self.assertGreater(state.currency_panel_tab_ts["ores_w2"], 100.0)
        # a failed scan drops the time of every tab it asked for
        failed = {"ok": False, "dataset": {}, "tabs": [], "requested": ["chests"], "error": "x"}
        currency_panel._publish(failed, time.monotonic(), lambda m: None)
        self.assertNotIn("chests", state.currency_panel_tab_ts)
        self.assertIn("ores_w2", state.currency_panel_tab_ts)

    def test_refresh_reads_only_stale_tabs(self):
        self.panel({"ores_w2": {}}, age=10.0)
        calls = []

        def scan(screen, tap, sleep, log=None, tabs=None, cancelled=None):
            calls.append(tuple(tabs))
            state.currency_panel_tab_ts = dict(state.currency_panel_tab_ts, **{t: time.time() for t in tabs})
        with mock.patch.object(currency_panel, "scan", side_effect=scan):
            self.assertEqual(game_data.refresh(["ores_w2"], 60, None, None, None), [])
            self.assertEqual(calls, [])                     # fresh: shared, not read
            self.assertEqual(game_data.refresh(["chests", "ores_w2"], 60, None, None, None), [])
        self.assertEqual(calls, [("chests",)])

    def test_a_failed_scan_makes_every_tab_stale(self):
        # CodeRabbit PR #120: balances are untrusted after a failed scan, so a
        # fresh-looking tab must be read again, not shared.
        self.panel({"ores_w2": {}}, age=10.0)
        self.assertEqual(game_data.stale_tabs(["ores_w2"], 60), [])
        state.currency_panel_last_error = "tab 6 (stars) did not select"
        self.assertEqual(game_data.stale_tabs(["ores_w2"], 60), ["ores_w2"])

    def test_the_step_shares_a_fresh_read(self):
        self.panel({"ores_w2": {}}, age=10.0)
        with mock.patch.object(workflows, "_game_io", return_value=(None, None, None)), \
                mock.patch.object(currency_panel, "scan") as scan:
            ok = workflows._step_read_currency_panel({"tabs": "ores_w2", "max_age_s": 60}, {"name": "w"})
        self.assertTrue(ok)
        scan.assert_not_called()
        with mock.patch.object(workflows, "_game_io", return_value=(None, None, None)), \
                mock.patch.object(currency_panel, "scan",
                                  return_value={"ok": True, "dataset": {"ores_w2": {}}, "tabs": ["ores_w2"]}) as scan:
            workflows._step_read_currency_panel({"tabs": "ores_w2", "max_age_s": 5}, {"name": "w"})
        self.assertEqual(scan.call_args.kwargs["tabs"], ("ores_w2",))


class TargetDataTest(PanelStateMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(targets, "_PROGRESS", Path(self.tmp.name) / "targets.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        targets._last_page.clear()
        self.addCleanup(targets._last_page.clear)

    def test_needs_are_read_off_the_row(self):
        # 2026-12-12 14:03: Jungle veins 38/585e3, Infernite 234e6/8.55e9, Blood-Onyx 772e6/8.55e9
        img = cv2.imread(str(DATA / "research_jungle_spawn_rate_unmet.png"))
        row = targets.read_row(img, VOLCANO_TPL, "construct_research")
        self.assertEqual([round(v) for v in targets.read_needs(img, row, "construct_research")],
                         [585000, 8550000000, 8550000000])
        # an amount that disagrees with the box colour is not kept
        row = dict(row, met=[True, False, False])
        self.assertEqual([v and round(v) for v in targets.read_needs(img, row, "construct_research")],
                         [None, 8550000000, 8550000000])

    def test_needs_belong_to_the_purchase_count(self):
        targets._note_needs("x", [1.0, 2.0])
        self.assertEqual(targets.stored_needs("x"), [1.0, 2.0])
        self.panel({"ores_w2": {}}, age=1.0)
        targets._add_bought("x")
        self.assertIsNone(targets.stored_needs("x"))       # the next level may cost more
        # the purchase spent from the panel: nobody shares the old balances
        self.assertEqual(game_data.stale_tabs(["ores_w2"], 60), ["ores_w2"])

    def test_given_amounts_fill_what_the_page_read_leaves_empty(self):
        # 2026-12-30: "48.91e12/5.500e15" runs into "(0.89%)", the read gives None.
        targets._note_needs("x", [1700.0, None, None])
        targets.give_needs("x", [None, 350.5e12, 350.5e12])
        self.assertEqual(targets.stored_needs("x"), [1700.0, 350.5e12, 350.5e12])
        targets._note_needs("x", [1800.0, None, 9.0])       # the next page read keeps them; a read wins
        self.assertEqual(targets.stored_needs("x"), [1800.0, 350.5e12, 9.0])
        targets.give_needs("y", [250.5e6, 5.5e15, 5.5e15])  # never read yet
        self.assertEqual(targets.stored_needs("y"), [250.5e6, 5.5e15, 5.5e15])
        targets.give_needs("y", [])
        self.assertEqual(targets.stored_needs("y"), [None, None, None])
        targets._add_bought("x")                            # they belong to the level
        targets._note_needs("x", [1900.0, None, None])
        self.assertEqual(targets.stored_needs("x"), [1900.0, None, None])

    def test_a_page_read_merges_the_given_amounts_inside_its_own_write(self):
        # An amount given, or taken back, between a page read and its write must stand.
        targets._note_needs("x", [1700.0, None])
        real = targets._editing

        def late(*a, **k):
            targets._editing = real
            targets.give_needs("x", [None, 5.0])        # lands just before the read is written
            return real(*a, **k)
        targets._editing = late
        try:
            targets._note_needs("x", [1800.0, None])
        finally:
            targets._editing = real
        self.assertEqual(targets.stored_needs("x"), [1800.0, 5.0])

    def test_unseen_gems_do_not_open_the_page(self):
        # The bars are farmed while gems are short, so gems nobody has read do
        # not matter; an unread bar or vein cost still needs the page.
        gild = make_cfg(name="g", page="construct_statues", costs=["Jungle veins", "Infernite", "gems"])
        targets._note_needs("g", [1.0, 8.55e9, 1300.0])
        targets._last_page["g"] = time.time()
        self.panel({"chests": {"jungle_veins": 5.0}, "ores_w2": {"infernite": {"ore": 1.0, "bars": 1.0}}})
        with mock.patch.object(currency_panel, "scan"):
            out = targets._data_check(None, None, None, lambda m: None, gild)
            self.assertEqual(out[1]["met"], [True, False, None])
            targets._note_needs("g", [None, 8.55e9, 1300.0])
            self.assertIsNone(targets._data_check(None, None, None, lambda m: None, gild))

    def test_a_cost_the_panel_republished_without_opens_the_page(self):
        """2026-12-23 live: a half-drawn ores_w3 frame was published without
        Tricerastone and Duelysium. A dropped row is unknown, never the value
        from before it, so the target opens its page instead of deciding."""
        targets._note_needs(VOLCANO["name"], [585e3, 8.55e9, 8.55e9])
        targets._last_page[VOLCANO["name"]] = time.time()
        out, _scan = self._check(veins=200e3, infernite=9e9)
        self.assertIn("short by the data", out[0])
        self.panel({"chests": {"jungle_veins": 200e3}, "ores_w2": {"blood_onyx": {"ore": 1.0, "bars": 9e9}}})
        self.assertIsNone(game_data.balance("Infernite", max_age_s=300))
        with mock.patch.object(currency_panel, "scan"):
            self.assertIsNone(targets._data_check(None, None, None, lambda m: None, VOLCANO))

    def test_buying_off_keeps_the_page_closed_once_collected(self):
        cfg = dict(VOLCANO, buy=False)
        targets._note_needs(cfg["name"], [585e3, 8.55e9, 8.55e9])
        targets._last_page[cfg["name"]] = time.time()
        self.panel({"chests": {"jungle_veins": 600e3},
                    "ores_w2": {"infernite": {"ore": 1.0, "bars": 9e9}, "blood_onyx": {"ore": 1.0, "bars": 9e9}}})
        with mock.patch.object(currency_panel, "scan"):
            result, row = targets._data_check(None, None, None, lambda m: None, cfg)
        self.assertTrue(result.startswith("collected ("), result)
        self.assertEqual(targets._nothing_to_farm(cfg, row["met"]), "buying is off")

    def _check(self, veins, infernite, onyx=9e9, age=10.0):
        self.panel({"chests": {"jungle_veins": veins},
                    "ores_w2": {"infernite": {"ore": 1.0, "bars": infernite},
                                "blood_onyx": {"ore": 1.0, "bars": onyx}}}, age=age)
        with mock.patch.object(currency_panel, "scan") as scan:
            out = targets._data_check(None, None, None, lambda m: None, VOLCANO)
        return out, scan

    def test_short_by_the_data_keeps_the_page_closed(self):
        targets._note_needs(VOLCANO["name"], [585e3, 8.55e9, 8.55e9])
        targets._last_page[VOLCANO["name"]] = time.time()
        out, scan = self._check(veins=200e3, infernite=9e9)
        scan.assert_not_called()                            # both tabs fresh: shared
        result, row = out
        self.assertEqual(row["met"], [False, True, True])
        self.assertIn("short by the data", result)
        self.assertIn("Jungle veins 200e3/585e3", result)

    def test_the_page_opens_to_buy_or_when_unknown(self):
        name = VOLCANO["name"]
        self.assertIsNone(self._check(veins=1.0, infernite=1.0)[0])   # amounts never read
        targets._note_needs(name, [585e3, 8.55e9, 8.55e9])
        targets._last_page[name] = time.time()
        self.assertIsNone(self._check(veins=600e3, infernite=9e9)[0])  # all met: buy visit
        self.assertIsNone(self._check(veins=1.0, infernite=1.0, age=900.0)[0])  # stale: page
        targets._last_page[name] = time.time() - targets.PAGE_RECHECK_S - 1
        self.assertIsNone(self._check(veins=1.0, infernite=1.0)[0])   # the backstop visit

    def test_tick_uses_the_data_and_sees_the_veins_short(self):
        name = VOLCANO["name"]
        targets._note_needs(name, [585e3, 8.55e9, 8.55e9])
        targets._last_page[name] = time.time()
        self.panel({"chests": {"jungle_veins": 200e3},
                    "ores_w2": {"infernite": {"ore": 1.0, "bars": 9e9}, "blood_onyx": {"ore": 1.0, "bars": 9e9}}})
        mine = cv2.imread(str(DATA / "mine_bombs_1029.png"))
        logs = []
        saved = (targets._armed, targets._last_check)
        self.addCleanup(lambda: (targets.release(), targets._vein_farm.clear(), targets._vein_short.clear()))
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        with mock.patch.object(targets, "check_page") as page, \
                mock.patch.object(targets, "_read_charges"), \
                mock.patch.object(targets.floors, "target_yield", return_value=""), \
                queue_patch(VOLCANO):
            targets._armed = True
            targets._last_check = 0.0
            targets.tick(lambda: mine, lambda *a: None, lambda s: None, logs.append, dict(VOLCANO))
        page.assert_not_called()
        self.assertEqual(targets._vein_short.get(name), "Jungle")
        self.assertTrue(any("short by the data" in m for m in logs), logs)
        del saved


if __name__ == "__main__":
    unittest.main()


class PrestigeCutoffTest(PanelStateMixin, unittest.TestCase):
    """Owner 2026-12-19: data read before the last prestige counts as missing."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(game_data, "prestiged_at", return_value=0.0)
        self.prestige = patcher.start()
        self.addCleanup(patcher.stop)
        saved = dict(game_data._hud)
        self.addCleanup(lambda: (game_data._hud.clear(), game_data._hud.update(saved)))

    def test_panel_hud_and_needs_before_the_prestige_are_missing(self):
        now = time.time()
        self.panel({"ores_w2": {"cyrogem": {"ore": 1.0, "bars": 5e9}}}, age=100.0, now=now)
        game_data._hud.update(gold=(1.5e16, now - 100.0), gems=(495.0, now - 100.0))
        self.assertEqual(game_data.balance("Cyrogem", max_age_s=300), 5e9)
        self.assertEqual(game_data.balance("gems", max_age_s=300), 495.0)
        self.prestige.return_value = now - 50.0          # prestiged after those reads
        self.assertIsNone(game_data.balance("Cyrogem", max_age_s=300))
        self.assertIsNone(game_data.balance("gems", max_age_s=300))
        self.assertEqual(game_data.stale_tabs(["ores_w2"], 300), ["ores_w2"])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.object(targets, "_PROGRESS", Path(tmp.name) / "t.json"):
            self.prestige.return_value = 0.0
            targets._note_needs("x", [1.0])
            self.assertEqual(targets.stored_needs("x"), [1.0])
            self.prestige.return_value = time.time() + 1
            self.assertIsNone(targets.stored_needs("x"))

    def test_an_export_from_before_the_prestige_is_missing(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "latest.json"
        path.write_text(json.dumps({"stats": {"vein_2x_spawn_array": 10.0}}))   # no `time`: file time
        with mock.patch.object(game_data, "_EXPORT_PATH", path):
            game_data.reset_export_cache()
            self.addCleanup(game_data.reset_export_cache)
            self.assertEqual(game_data.export_value("vein_2x_spawn_array"), 10.0)
            self.assertLess(game_data.export_age_s(), 60)
            self.prestige.return_value = time.time() + 1
            self.assertIsNone(game_data.export_value("vein_2x_spawn_array"))
            self.assertIsNone(game_data.export_age_s())

    def test_run_tracker_keeps_the_prestige_time(self):
        from features import run_tracker
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(run_tracker.s, "TEMP_DIR", Path(d)), \
                mock.patch.object(run_tracker, "bot_log", lambda *a, **k: None):
            run_tracker.reset_for_tests()
            run_tracker.note_level(150, 1000.0)          # first reading: no prestige
            self.assertEqual(run_tracker.prestiged_at(), 0.0)
            run_tracker.mark_prestige()
            self.assertGreater(run_tracker.prestiged_at(), 0.0)
            run_tracker.reset_for_tests()


class HudAndExportTest(PanelStateMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        saved = dict(game_data._hud)
        self.addCleanup(lambda: (game_data._hud.clear(), game_data._hud.update(saved)))
        patcher = mock.patch.object(game_data, "prestiged_at", return_value=0.0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_gold_and_gems_off_the_mine_hud(self):
        # HUD of 2026-12-19: gold 15.3e15, gems 419
        img = cv2.imread(str(DATA / "research_volcano_spawn_rate_unmet.png"))
        self.assertEqual(game_data.read_hud(img), {"gold": 1.53e16, "gems": 419.0})
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)       # the level scan's cached frame is gray
        self.assertEqual(game_data.read_hud(gray), {"gold": 1.53e16, "gems": 419.0})
        self.assertEqual(game_data.balance("gold", max_age_s=60), 1.53e16)

    def test_ensure_export_runs_only_when_needed(self):
        from features import stats_export
        with mock.patch.object(game_data, "export_age_s", return_value=100.0), \
                mock.patch.object(stats_export, "export") as ex:
            self.assertTrue(game_data.ensure_export(3600, None, None, None))
        ex.assert_not_called()
        ages = iter([None, 1.0])
        with mock.patch.object(game_data, "export_age_s", side_effect=lambda: next(ages)), \
                mock.patch.object(stats_export, "export", return_value={"ok": True}) as ex:
            self.assertTrue(game_data.ensure_export(3600, None, None, None, log=lambda m: None))
        ex.assert_called_once()

    def test_the_export_step_shares_a_young_export(self):
        from features import stats_export
        with mock.patch.object(workflows, "_game_io", return_value=(None, None, None)), \
                mock.patch.object(game_data, "export_age_s", return_value=120.0), \
                mock.patch.object(stats_export, "export") as ex:
            self.assertTrue(workflows._step_stats_export({"max_age_s": 3600}, {"name": "w"}))
        ex.assert_not_called()


class ReadNeedsTest(unittest.TestCase):
    def test_platinize_9_amounts_are_not_clipped(self):
        # 2026-12-19 13:46 crop: the laid-out box read "3.47e1" (34.7) for Frostbite
        # and "3.08e1" for Pinguinus; every amount must read in full.
        import numpy as np
        crop = cv2.imread(str(DATA / "platinize_9_row_crop.png"))
        img = np.zeros((1600, 900, 3), np.uint8)
        img[500:500 + crop.shape[0], 80:80 + crop.shape[1]] = crop
        row = targets.read_row(img, "workflows/targets/statues_gem_icon_tpl.png", "construct_platinize")
        needs = targets.read_needs(img, row, "construct_platinize")
        self.assertEqual([float(f"{v:.3g}") for v in needs], [850e3, 10e15, 3.47e12, 3.33e12, 3.08e12, 4500.0])


class PageOpenTest(unittest.TestCase):
    def test_a_tile_tap_that_does_not_take_is_page_did_not_open(self):
        menu = cv2.imread(str(DATA / "main_menu.png"))
        taps = []
        with mock.patch.object(targets, "_close_page"):
            out = targets._open_page(lambda: menu, lambda *a: taps.append(a), lambda s: None,
                                     "construct_research", row_tpl=VOLCANO_TPL)
        self.assertIsNone(out)
        self.assertEqual(len(taps), 3)          # menu button, tile, tile again; no tab tap

    def test_tick_stays_armed_after_a_failed_open(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = dict(VOLCANO, name="o")
        mine = cv2.imread(str(DATA / "mine_bombs_1029.png"))
        logs = []
        with mock.patch.object(targets, "_PROGRESS", Path(tmp.name) / "t.json"), \
                queue_patch(cfg), \
                mock.patch.object(targets, "check_page", return_value=("page did not open", None, False)), \
                mock.patch.object(targets, "_read_charges",
                                  side_effect=lambda _i: targets._charges.update(plenty=1029, transmuter=1029)), \
                mock.patch.object(targets.floors, "target_yield", return_value=""):
            try:
                for i in range(targets.PAGE_OPEN_TRIES - 1):
                    targets._last_check = 0.0
                    r = targets.tick(lambda: mine, lambda *a: None, lambda s: None, logs.append, cfg)
                    self.assertEqual(r, "page did not open")
                    self.assertTrue(targets._armed)
                    self.assertNotIn("o", targets._blocked_until)
                targets._last_check = 0.0
                targets.tick(lambda: mine, lambda *a: None, lambda s: None, logs.append, cfg)
                self.assertFalse(targets._armed)               # the fifth: released as before
                self.assertIn("o", targets._blocked_until)
            finally:
                targets.release()
                targets._open_fails.clear()
                targets._blocked_until.clear()
                targets._charges.clear()


class UpgradesDataTest(PanelStateMixin, unittest.TestCase):
    CFG = make_cfg(name="u", page="upgrades", row="w2_rainbow_vein_chance", level=15, costs=["Cyrogem"])

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for patcher in (mock.patch.object(targets, "_PROGRESS", Path(tmp.name) / "t.json"),
                        mock.patch.object(game_data, "prestiged_at", return_value=0.0)):
            patcher.start()
            self.addCleanup(patcher.stop)
        saved = dict(game_data._hud)
        self.addCleanup(lambda: (game_data._hud.clear(), game_data._hud.update(saved)))
        self.addCleanup(targets._levels.clear)
        self.addCleanup(targets._last_page.clear)

    def check(self, bars, gold):
        self.panel({"ores_w2": {"cyrogem": {"ore": 1.0, "bars": bars}}})
        game_data._hud["gold"] = (gold, time.time())
        with mock.patch.object(currency_panel, "scan") as scan:
            out = targets._upgrades_data_check(None, None, None, lambda m: None, self.CFG)
        scan.assert_not_called()
        return out

    def test_short_by_the_data_keeps_the_page_closed(self):
        targets._note_level("u", 12)
        targets._note_upgrade_needs("u", 12, 1.56e9, 620e9)
        targets._last_page["u"] = time.time()
        result, info = self.check(bars=1e9, gold=1e15)
        self.assertEqual((result, info["bar_met"], info["gold_met"], info["source"]), ("bar short", False, True, "data"))
        result, info = self.check(bars=2e9, gold=1e11)
        self.assertEqual(result, "gold short")
        self.assertIsNone(self.check(bars=2e9, gold=1e15))            # both met: buy on the page
        # a higher level (Buy All) never costs less: short of the old amount is
        # short; covering it says nothing about the new one
        targets._note_level("u", 13)
        self.assertEqual(self.check(bars=1e9, gold=1e15)[0], "bar short")
        self.assertIsNone(self.check(bars=2e9, gold=1e15))
        pickaxe = dict(self.CFG, row="all_upgrade_pickaxe")              # another bar per level
        self.assertIsNone(targets._upgrades_data_check(None, None, None, lambda m: None, pickaxe))

    def test_after_a_restart_the_age_of_the_amounts_counts(self):
        targets._note_level("u", 12)
        targets._note_upgrade_needs("u", 12, 1.56e9, 620e9)              # just read, _last_page is empty
        self.assertEqual(self.check(bars=1e9, gold=1e15)[0], "bar short")
        with mock.patch.object(targets, "PAGE_RECHECK_S", -1):
            self.assertIsNone(self.check(bars=1e9, gold=1e15))

    def test_the_export_gives_run_levels_of_this_run_only(self):
        name = "galactic_rainbow_chance"
        with mock.patch.object(game_data, "export_value", side_effect=lambda key, permanent=False:
                               None if permanent else {"regular_upgrades_array[60]": 23.0}.get(key)):
            self.assertEqual(targets.level_read(name), 23)
            targets._note_level(name, 24)                                # bought since the export
            self.assertEqual(targets.level_read(name), 24)
            self.assertIsNone(targets.level_read("omega_crit"))          # no known place in the export
        with mock.patch.object(game_data, "export_value", return_value=None):   # from before the prestige
            targets._levels.clear()
            with mock.patch.object(targets, "_load", return_value={}):
                self.assertIsNone(targets.level_read(name))


class ReviewFixesTest(unittest.TestCase):
    """CodeRabbit, PR #121."""

    def test_an_identical_read_after_a_prestige_renews_the_amounts(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.object(targets, "_PROGRESS", Path(tmp.name) / "t.json"), \
                mock.patch.object(game_data, "prestiged_at", return_value=0.0) as pa:
            targets._note_needs("x", [5.0])
            targets._note_upgrade_needs("u", 3, 10.0, 20.0)
            data = json.loads((Path(tmp.name) / "t.json").read_text())
            data["_needs"]["x"]["ts"] = data["_needs"]["u"]["ts"] = 100
            (Path(tmp.name) / "t.json").write_text(json.dumps(data))
            pa.return_value = 200.0                      # prestiged after those reads
            self.assertIsNone(targets.stored_needs("x"))
            targets._note_needs("x", [5.0])              # the same amounts, read again
            targets._note_upgrade_needs("u", 3, 10.0, 20.0)
            self.assertEqual(targets.stored_needs("x"), [5.0])
            data = json.loads((Path(tmp.name) / "t.json").read_text())
            self.assertGreater(data["_needs"]["u"]["ts"], 200)

    def test_a_gem_waiting_target_only_looks_while_another_is_armed(self):
        cfg = dict(VOLCANO, name="g")
        saved = getattr(state, "target_hold", "")
        self.addCleanup(lambda: setattr(state, "target_hold", saved))
        state.target_hold = "other"
        targets._collected.add("g")
        self.addCleanup(targets._collected.discard, "g")
        with mock.patch.object(targets, "_armed_saved", return_value="other"), \
                mock.patch.object(targets, "_armed", True), \
                mock.patch.object(targets, "level_of", return_value=0), \
                mock.patch.object(targets, "_collected_tick", return_value="waiting for gems") as look, \
                mock.patch.object(targets, "release") as rel:
            r = targets.tick(None, None, None, lambda m: None, cfg)
        self.assertEqual(r, "waiting for gems")
        look.assert_called_once()
        rel.assert_not_called()
        self.assertEqual(state.target_hold, "other")
