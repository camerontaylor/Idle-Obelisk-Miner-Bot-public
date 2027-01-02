"""Owner 2027-01-01: the armed Hamburger Bonus stayed on floor 95 with 954e12 of
36e12 Manhattite while Dynamite, still short, showed no balance at all. The next
look at the costs comes when the farmed one is covered, a page visit reads the
balances nobody has, and amounts under a toast get a second read."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.app_state as state
from features import game_data, targets
from game import upgrade_catalog as catalog
from tests.target_helpers import make_cfg, queue_patch

MINE = cv2.imread(str(Path(__file__).parent / "data/targets/mine_bombs_1029.png"))
BURGER = make_cfg(name="burger", page="workshop", min_charges=0, costs=["Dynamite", "Manhattite", "Vaporium"])
NEEDS = [48.12e12, 36.12e12, 24.12e12]


def w3(**bars):
    return {"ores_w3": {slug: {"ore": 1.0, "bars": value} for slug, value in bars.items()}}


class RecheckCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.scans, self.panel = [], w3(dynamite=20e12, manhattite=954e12, vaporium=129e12)
        for target, name, value in (
                (targets, "_PROGRESS", Path(tmp.name) / "t.json"), (targets, "_armed", True),
                (targets, "_pick", None), (targets, "_unmet", None), (targets, "_early_look", None),
                (targets, "_last_check", 0.0), (targets, "_last_page", {}), (targets, "_open_fails", {}),
                (targets, "_charges", {"plenty": 1029, "transmuter": 1029}),
                (targets, "_read_charges", lambda _img: None),
                (targets.floors, "target_yield", lambda: ""), (targets.floors.S, "_max_floor", 102),
                (game_data, "prestiged_at", lambda: 0.0), (game_data, "refresh", self.refresh),
                (state, "currency_panel", None), (state, "currency_panel_tab_ts", {}),
                (state, "currency_panel_value_ts", {}), (state, "currency_panel_seen_ts", {}),
                (state, "currency_panel_spent_ts", {}), (state, "currency_panel_last_error", "")):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(targets.release)
        self.page = {"met": [False, False, True], "lit": False, "cy": 800, "buy": (700, 800)}

    def refresh(self, tabs, *_args):
        self.scans.append(list(tabs))
        state.currency_panel = {**(state.currency_panel or {}), **self.panel}
        state.currency_panel_tab_ts = {tab: time.time() for tab in tabs}
        return []

    def live(self, slug, value):
        """A total the mine's resource panel shows."""
        game_data.note_totals({("ores_w3", slug, "bars"): value}, time.time())

    def tick(self, cfg=BURGER):
        with queue_patch(cfg), \
                mock.patch.object(targets, "check_page", return_value=("not affordable yet", self.page, False)) as page:
            result = targets.tick(lambda: MINE, lambda *a: None, lambda s: None, lambda m: None, dict(cfg))
        return result, page.call_count


class FarmedCostCoveredTest(RecheckCase):
    def farm_manhattite(self):
        """A page visit 60 s ago chose Manhattite; no balance is known but the mine's."""
        targets._note_needs("burger", NEEDS)
        targets._last_page["burger"] = time.time()
        targets._pick = ("bar", "Manhattite")
        targets._last_check = time.time() - 60

    def test_a_covered_cost_moves_on_at_the_next_tick(self):
        self.farm_manhattite()
        self.live("manhattite", 954e12)
        result, pages = self.tick()
        self.assertIn("floor 91 for ['Dynamite']", result)
        self.assertEqual((pages, self.scans), (0, [["ores_w3"]]))        # from the data, page closed

    def test_a_short_cost_waits_for_the_interval(self):
        self.farm_manhattite()
        self.live("manhattite", 20e12)
        result, pages = self.tick()
        self.assertIn("floor 95 for ['Manhattite']", result)
        self.assertEqual((pages, self.scans), (0, []))

    def test_an_unknown_balance_or_amount_brings_nothing_forward(self):
        self.farm_manhattite()
        self.assertFalse(targets._farmed_enough(BURGER))                 # no balance
        self.live("manhattite", 954e12)
        targets._note_needs("burger", [None, None, None])
        self.assertFalse(targets._farmed_enough(BURGER))                 # no amount

    def test_once_per_amount(self):
        self.farm_manhattite()
        self.live("manhattite", 954e12)
        self.assertTrue(targets._farmed_enough(BURGER))
        self.assertFalse(targets._farmed_enough(BURGER))                 # a misread amount: no page every tick
        targets._note_needs("burger", [48e12, 43e12, 24e12])             # the next level
        self.assertTrue(targets._farmed_enough(BURGER))

    def test_short_again_counts_again(self):
        self.farm_manhattite()
        for value, due in ((954e12, True), (1e12, False), (40e12, True)):
            self.live("manhattite", value)
            self.assertEqual(targets._farmed_enough(BURGER), due, value)

    def test_farmed_veins(self):
        cfg = make_cfg(name="v", page="construct_research", costs=["Jungle veins", "Infernite"])
        targets._note_needs("v", [585e3, 8e9])
        targets._pick = ("veins", "Jungle", 66)
        self.assertEqual(targets._farmed_cost(cfg), ("Jungle veins", 585e3))


class MissingBalanceTest(RecheckCase):
    def test_a_page_visit_reads_the_balances_nobody_has(self):
        self.live("vaporium", 129e12)
        _result, pages = self.tick()                                     # after a restart: no amounts stored
        self.assertEqual((pages, self.scans), (1, [["ores_w3"]]))
        self.assertEqual(game_data.balance("Dynamite"), 20e12)

    def test_known_balances_are_not_read_again(self):
        state.currency_panel, state.currency_panel_tab_ts = self.panel, {"ores_w3": time.time()}
        _result, pages = self.tick()
        self.assertEqual((pages, self.scans), (1, []))


class ToastOverTheAmountsTest(RecheckCase):
    def check(self, reads, lit=False):
        img, waits = np.zeros((1600, 900, 3), np.uint8), []
        row = {**self.page, "lit": lit}
        with mock.patch.object(targets, "_open_page", return_value=img), \
                mock.patch.object(targets, "_list_view", return_value=(img, "")), \
                mock.patch.object(targets, "read_row", return_value=row), \
                mock.patch.object(targets, "read_needs", side_effect=reads), \
                mock.patch.object(targets, "_save_crop"), mock.patch.object(targets, "_close_page"):
            targets.check_page(lambda: img, lambda *a: None, waits.append, lambda m: None,
                               dict(BURGER, buy=not lit))
        return waits

    def test_covered_amounts_are_read_again(self):
        self.assertEqual(self.check([[None, 36.12e12, None], [48.12e12, 1.0, 24.12e12]]), [targets.TOAST_RETRY_S])
        self.assertEqual(targets.stored_needs("burger"), NEEDS)          # the first read wins where it has one

    def test_a_whole_read_and_a_lit_buy_do_not_wait(self):
        self.assertEqual(self.check([NEEDS]), [])
        self.assertEqual(self.check([[None, None, None]], lit=True), [])


class WorkshopLevelsFromTheExportTest(unittest.TestCase):
    def test_slots_checked_in_game(self):
        # 2027-01-01 16:50: Hamburger Bonus 2 (one bought by hand, one by the bot),
        # Turns Ores Gold 24 (its row showed +3.60% at 0.15% a level).
        array = [0.0] * 20 + [24.0, 31.0, 2.0, 0.0]
        with mock.patch.object(game_data, "export_value",
                               side_effect=lambda key, permanent=False: array[int(key[:-1].split("[")[1])]):
            self.assertEqual(targets._export_level("workshop_w3_hamburger_bonus"), 2)
            self.assertEqual(targets._export_level("workshop_w3_turns_ores_gold"), 24)
        # 2027-01-02 19:38: the rows read 19/37 and 35/37, the maxed ones were hidden.
        array[18:24] = [37.0, 35.0, 35.0, 32.0, 37.0, 19.0]
        with mock.patch.object(game_data, "export_value",
                               side_effect=lambda key, permanent=False: array[int(key[:-1].split("[")[1])]):
            for row, level in (("plenty_bomb_multi", 19), ("bomb_damage", 32), ("morph_chance", 37),
                               ("hamburger_bonus", 37), ("pickaxe_damage", 35)):
                self.assertEqual(targets._export_level("workshop_w3_" + row), level)
        slots = [u.export for u in catalog.ALL if u.export and u.export[0].startswith("workshop_array")]
        self.assertEqual(len(slots), len(set(slots)))


if __name__ == "__main__":
    unittest.main()
