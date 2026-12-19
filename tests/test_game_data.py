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

DATA = Path(__file__).resolve().parents[1] / "tests/data/targets"
VOLCANO_TPL = "workflows/targets/research_volcano_veins_tpl.png"
VOLCANO = {"name": "Unlock Volcano Zone Veins", "page": "construct_research", "row_template": VOLCANO_TPL,
           "costs": [None, "Infernite", "Blood-Onyx"], "veins": "Jungle", "purchases": 1,
           "min_charges": 1700, "check_every_s": 300, "export_key": "vein_researched_array",
           "export_done_at": 11}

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
        patcher = mock.patch.object(game_data, "_EXPORT_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        game_data.reset_export_cache()
        self.addCleanup(game_data.reset_export_cache)

    def write(self, stats):
        self.path.write_text(json.dumps({"stats": stats, "time": 46010.4}))

    def test_values_and_arrays(self):
        self.write({"vein_researched_array": 10.0, "workshop_array": [1.0, 16.0], "flag": True})
        self.assertEqual(game_data.export_value("vein_researched_array"), 10.0)
        self.assertEqual(game_data.export_value("workshop_array[1]"), 16.0)
        self.assertIsNone(game_data.export_value("workshop_array[5]"))
        self.assertIsNone(game_data.export_value("flag"))          # a bool is no count
        self.assertIsNone(game_data.export_value("missing"))

    def test_no_export_is_none(self):
        self.assertIsNone(game_data.export())
        self.assertIsNone(game_data.export_value("vein_researched_array"))

    def test_the_export_marks_a_target_done(self):
        self.write({"vein_researched_array": 10.0})
        self.assertFalse(targets.export_done(VOLCANO))
        self.write({"vein_researched_array": 11.0})
        game_data.reset_export_cache()        # same mtime granularity in a fast test
        self.assertTrue(targets.export_done(VOLCANO))
        self.assertTrue(targets.step_done(dict(VOLCANO, costs="-,Infernite,Blood-Onyx")))
        self.assertFalse(targets.export_done(dict(VOLCANO, export_key="")))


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

    def test_an_unknown_required_cost_opens_the_page(self):
        # CodeRabbit PR #120: a gild with short bars and unseen gems must reach
        # the page (short gems release the hold); with gems_short_ok they do not count.
        gild = {"name": "g", "page": "construct_statues", "costs": [None, "Infernite", None],
                "veins": "Jungle", "purchases": 1, "check_every_s": 300}
        targets._note_needs("g", [1.0, 8.55e9, 1300.0])
        targets._last_page["g"] = time.time()
        self.panel({"chests": {"jungle_veins": 5.0}, "ores_w2": {"infernite": {"ore": 1.0, "bars": 1.0}}})
        with mock.patch.object(currency_panel, "scan"):
            self.assertIsNone(targets._data_check(None, None, None, lambda m: None, gild))
            out = targets._data_check(None, None, None, lambda m: None, dict(gild, gems_short_ok=True))
        self.assertEqual(out[1]["met"], [True, False, None])

    def test_nested_targets_keep_their_bars(self):
        wf = {"steps": [{"type": "if", "branches": [{"condition": {}, "steps": [
                  {"type": "target_upgrade", "name": "n1", "costs": "Cyrogem", "purchases": 1}]}],
                         "else_steps": [{"type": "target_upgrade", "name": "n2", "costs": "-,Pinnaclite",
                                         "purchases": 1}]},
                        {"type": "if", "_disabled": True, "branches": [{"steps": [
                            {"type": "target_upgrade", "name": "n3", "costs": "Lapis", "purchases": 1}]}]}]}
        from config import config_workflows as cw
        with mock.patch.object(cw, "WORKFLOWS", {"w": wf}):
            self.assertEqual(targets.bars_still_needed(), ["Cyrogem", "Pinnaclite"])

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
        self.assertIn("Jungle veins 2e5/5.85e5", result)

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
                mock.patch.object(targets, "_find_target_step", return_value=dict(VOLCANO)):
            targets._armed = True
            targets._last_check = 0.0
            targets.tick(lambda: mine, lambda *a: None, lambda s: None, logs.append, dict(VOLCANO))
        page.assert_not_called()
        self.assertEqual(targets._vein_short.get(name), "Jungle")
        self.assertTrue(any("short by the data" in m for m in logs), logs)
        del saved


if __name__ == "__main__":
    unittest.main()
