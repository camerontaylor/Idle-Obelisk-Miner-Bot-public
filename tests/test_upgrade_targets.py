"""page `upgrades` targets (features/targets.py, docs/UPGRADE_TARGETS.md):
run upgrades read by level from the Upgrades page with numeric cost lines."""
import json
import shutil
import tempfile
import time
import unittest

import numpy as np
from pathlib import Path
from unittest import mock

import cv2

import config.app_state as state
from features import floors, ore_map, target_queue, targets, upgrade_rows, workflows
from tests.target_helpers import make_cfg, queue_patch

ROOT = Path(__file__).resolve().parents[1]
METRICS = ROOT / "tests" / "data" / "metrics"
TARGETS_DATA = ROOT / "tests" / "data" / "targets"
ROWS = ROOT / "images" / "workflows" / "menu" / "this_prestige" / "upgrades" / "rows"
NAME = "triple_contract_chance"


def _mine():
    return cv2.imread(str(TARGETS_DATA / "mine_bombs_1029.png"))


def _frame(name):
    return cv2.imread(str(METRICS / name))


def _info(level=13, bar_have=9.9e9, bar_need=2.39e9,
          gold_have=1.2e12, gold_need=6.85e11, new_level=None, unmet=None):
    bar_met = None if bar_have is None or bar_need is None else bar_have >= bar_need
    gold_met = None if gold_have is None or gold_need is None else gold_have >= gold_need
    if unmet is None:
        unmet = [] if bar_met is True else ["Rafflenium"]
    return {"top": 735, "level": level, "cap": 21, "bar": "Rafflenium",
            "bar_have": bar_have, "bar_need": bar_need,
            "gold_have": gold_have, "gold_need": gold_need,
            "bar_met": bar_met, "gold_met": gold_met, "unmet": unmet,
            "new_level": new_level}


def _seq(frames):
    it = iter(frames)
    return lambda: next(it, None)


def _seq_hold(frames):
    """The frames in order, then the last one again (a still screen)."""
    it = iter(frames)
    last = [None]

    def screen():
        last[0] = next(it, last[0])
        return last[0]
    return screen


class _Base(unittest.TestCase):
    CFG = make_cfg(name=NAME, page="upgrades", row="w2_triple_contract", level=15, costs=["Rafflenium"],
                   arm_floor=72, min_charges=1700)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.prog = mock.patch.object(targets, "_PROGRESS", tmp / "targets.json")
        self.crops = mock.patch.object(targets, "_CROPS", tmp / "crops")
        self.prog.start()
        self.crops.start()
        targets.release()
        targets._charges.clear()
        targets._blocked_until.clear()
        targets._missing_lib_until.clear()
        targets._levels.clear()
        targets._caps.clear()
        targets._on_done_retry.clear()
        floors.reset_after_prestige()
        floors.S._max_floor = 72
        # the status text names the miner's floor: not one left by another test
        floor = mock.patch("config.app_state.current_floor", None)
        floor.start()
        self.addCleanup(floor.stop)
        self.mine = _mine()
        self.taps, self.logs = [], []
        named = tmp / "rows"
        named.mkdir()
        # the fixture frame has the w2_bomb_damage row; its tracked crop stands
        # in for the w2_triple_contract crop (the tracked one matches only its own
        # row, which this fixture frame does not show)
        shutil.copy(ROWS / "w2_bomb_damage.png", named / "w2_triple_contract.png")
        learned = tmp / "learned"
        learned.mkdir()
        self.library = upgrade_rows.Library(named_dir=named, learned_dir=learned)
        self.lib_patch = mock.patch.object(targets, "_upgrades_library", return_value=self.library)
        self.lib_patch.start()
        self.cfg = dict(self.CFG, costs=list(self.CFG["costs"]))
        self.queue = queue_patch(self.cfg)
        self.queue.start()
        self.addCleanup(self.queue.stop)

    def tearDown(self):
        self.lib_patch.stop()
        targets.release()
        floors.reset_after_prestige()
        targets._charges.clear()
        targets._blocked_until.clear()
        targets._missing_lib_until.clear()
        targets._levels.clear()
        targets._caps.clear()
        self.crops.stop()
        self.prog.stop()
        self.tmp.cleanup()

    def arm(self):
        targets._armed = True
        targets._set_armed_saved(NAME)
        state.target_hold = NAME
        targets._last_check = 0.0
        targets._unmet = ["Rafflenium"]

    def tick(self, check=None, charges=(1029, 1029), screen=None, cancelled=None):
        targets._charges.update({"plenty": charges[0], "transmuter": charges[1]})
        screen = screen or (lambda: self.mine)
        def read(im):
            targets._charges.update({"plenty": charges[0], "transmuter": charges[1]})
        with mock.patch.object(targets, "_read_charges", side_effect=read):
            if check is None:
                return targets.tick(screen, lambda x, y: self.taps.append((x, y)),
                                    lambda sec: None, self.logs.append, self.cfg,
                                    cancelled=cancelled)
            with mock.patch.object(targets, "check_upgrades_page", side_effect=check):
                return targets.tick(screen, lambda x, y: self.taps.append((x, y)),
                                    lambda sec: None, self.logs.append, self.cfg,
                                    cancelled=cancelled)


class UpgradesPageCheckTest(_Base):
    def check(self, frames, levels, costs, gold, screen=None, cancelled=None, **cfg_over):
        cfg = dict(self.cfg, **cfg_over)
        scan = frames[0] if frames else None
        def level_cap(img, top):
            return levels.get(id(img), (None, None))
        with mock.patch.object(targets, "_open_page", return_value=scan), \
                mock.patch.object(targets, "_close_page"), \
                mock.patch.object(targets, "scroll"), \
                mock.patch.object(targets, "read_gold", return_value=gold), \
                mock.patch.object(upgrade_rows, "level_cap_at", side_effect=level_cap), \
                mock.patch.object(upgrade_rows, "cost_at", return_value=costs):
            return targets.check_upgrades_page(screen or _seq(frames),
                                               lambda x, y: self.taps.append((x, y)),
                                               lambda sec: None, self.logs.append, cfg,
                                               cancelled=cancelled)

    def frame_and_top(self):
        scan = _frame("upgrades_top_world2_heading.png")
        top = upgrade_rows.named_row_top(scan, self.library.get("w2_triple_contract"), below=632)
        self.assertIsNotNone(top)
        return scan, top

    def test_both_met_taps_the_row_buy_once_and_confirms_the_level_rose(self):
        scan, top = self.frame_and_top()
        after = scan.copy()
        result, info, bought_now = self.check(
            [scan, scan, scan, after], {id(scan): (13, 21), id(after): (14, 21)},
            {"bar_have": 9.9e9, "bar_need": 2.39e9, "gold_need": 6.85e11}, 1.2e12)
        self.assertEqual(result, "bought")
        self.assertTrue(bought_now)
        self.assertEqual((info["level"], info["new_level"]), (13, 14))
        self.assertEqual(self.taps, [(targets.UPGRADES_BUY_OFFSET[0],
                                     top + targets.UPGRADES_BUY_OFFSET[1])])
        # before and after the buy; the names have whole seconds, so one or two files
        self.assertIn(len(list((Path(self.tmp.name) / "crops").glob("*.png"))), (1, 2))

    def test_the_upgrade_pickaxe_row_is_found_by_its_heading_and_has_no_gold_cost(self):
        # owner 2026-12-20: the All Worlds Upgrade Pickaxe row (grey frame, above
        # World 1, one Omeletite cost, no gold); no library icon is needed
        scan = _frame("upgrades_all_pickaxe_92_171.png")
        self.assertFalse(self.library.get(upgrade_rows.PICKAXE_ROW))
        after = scan.copy()
        met = {"bar_have": 60e9, "bar_need": 53.7e9, "gold_need": 0.0}
        # 2026-12-21: Unlock Jurassic Zone Veins (Omeletite) now leads the real
        # queue and would hold this buy; the queue is not what is tested here.
        with mock.patch.object(upgrade_rows, "pickaxe_cost_at", return_value=met), \
                mock.patch.object(targets, "purchase_held", return_value=""):
            result, info, bought_now = self.check(
                [scan, scan, scan, after], {id(scan): (92, 171), id(after): (93, 171)},
                {}, None, row=upgrade_rows.PICKAXE_ROW, level=102)
        self.assertEqual(result, "bought")
        self.assertTrue(bought_now)
        self.assertEqual((info["level"], info["new_level"], info["gold_met"]), (92, 93, True))
        self.assertEqual(self.taps, [(targets.UPGRADES_BUY_OFFSET[0], 352 + targets.UPGRADES_BUY_OFFSET[1])])
        # the real cost line on the frame: Omeletite short, nothing tapped
        self.taps.clear()
        result, info, bought_now = self.check(
            [scan, scan], {id(scan): (92, 171)}, {}, None,
            row=upgrade_rows.PICKAXE_ROW, level=102)
        self.assertEqual((result, info["bar_have"], info["bar_need"]), ("bar short", 1.13e9, 53.7e9))
        self.assertEqual(self.taps, [])

    def test_the_upgrade_pickaxe_farms_the_bar_its_cost_icon_shows(self):
        # owner 2026-12-21: the row's resource "always changes, through every
        # resource"; the configured bar only stands until the icon is read
        scan = _frame("upgrades_all_pickaxe_92_171.png")
        self.cfg["costs"] = ["Tricerastone"]
        result, info, _bought = self.check(
            [scan, scan], {id(scan): (92, 171)}, {}, None,
            row=upgrade_rows.PICKAXE_ROW, level=102)
        self.assertEqual((result, info["bar"], info["unmet"]), ("bar short", "Omeletite", ["Omeletite"]))
        self.assertTrue(any("costs Omeletite now (was Tricerastone)" in m for m in self.logs))
        self.assertEqual(targets.read_bar(NAME), "Omeletite")
        with mock.patch.object(targets, "read_bar", return_value="Omeletite"):
            self.assertEqual(target_queue.resolve({"upgrade": "upgrade_pickaxe"})["costs"], ["Omeletite"])
            # another row keeps the catalog's bar
            self.assertEqual(target_queue.resolve({"upgrade": "omega_crit"})["costs"], ["Crabrock"])
        self.assertEqual(ore_map.best_floor(["Omeletite"]), 73)
        # a prestige makes the read stale
        from features import game_data
        with mock.patch.object(game_data, "prestiged_at", return_value=time.time() + 60):
            self.assertIsNone(targets.read_bar(NAME))
            self.assertEqual(target_queue.resolve({"upgrade": "upgrade_pickaxe"})["costs"], ["Tricerastone"])

    def test_an_unread_pickaxe_icon_uses_only_a_read_at_the_same_level(self):
        # crq, PR #135: a failed icon read must not farm a bar the row no longer shows
        scan = _frame("upgrades_all_pickaxe_92_171.png")
        cost = {"bar_have": 1e9, "bar_need": 5e10, "gold_need": 0}
        targets._note_read_bar(NAME, "Omeletite", 92)
        with mock.patch.object(upgrade_rows, "pickaxe_cost_bar", return_value=None):
            result, info, _ = self.check([scan, scan], {id(scan): (92, 171)}, dict(cost), None,
                                         row=upgrade_rows.PICKAXE_ROW, level=102)
            self.assertEqual((result, info["bar"]), ("bar short", "Omeletite"))     # same level
            targets._note_read_bar(NAME, "Omeletite", 90)
            result, info, _ = self.check([scan, scan], {id(scan): (92, 171)}, dict(cost), None,
                                         row=upgrade_rows.PICKAXE_ROW, level=102)
        self.assertEqual((result, info["bar"], info["unmet"]), ("bar cost unread", "", []))

    def test_a_bar_read_at_another_level_opens_the_page(self):
        # 2027-01-01: after the buy to 124 the icon (Vaporium) was unread in the
        # flash; the new amount was paired with Rationium, read at 123, for 30 min
        from features import game_data
        cfg = make_cfg(name=NAME, page="upgrades", row=upgrade_rows.PICKAXE_ROW, level=171, costs=["Rationium"])
        targets._note_level(NAME, 124)
        targets._note_upgrade_needs(NAME, 124, 15.08e15, 0.0)
        targets._note_read_bar(NAME, "Rationium", 123)
        with mock.patch.object(game_data, "refresh"), mock.patch.object(game_data, "balance", return_value=11.5e15):
            check = lambda: targets._upgrades_data_check(None, None, None, self.logs.append, cfg)
            self.assertIsNone(check())
            targets._note_read_bar(NAME, "Vaporium", 124)
            self.assertEqual(check()[0], "bar short")

    def test_a_pinned_floor_without_the_bar_is_not_farmed(self):
        cfg = {"farm_floor": 96}
        self.assertEqual(targets._bar_floor(cfg, ["Rationium"]), 96)
        self.assertEqual(targets._bar_floor(cfg, ["Manhattite"]), 96)
        for bar, floor in (("Vaporium", 97), ("Palmite", 99), ("Ransomite", 101), ("MVPD-1988", 102)):
            self.assertEqual(targets._bar_floor(cfg, [bar]), floor)
        self.assertEqual(targets._bar_floor({"farm_floor": None}, ["Rationium"]), 96)

    def test_the_last_world_3_bars_are_told_apart(self):
        # the bars the Upgrade Pickaxe costs from level 124 on, drawn from their sprites
        import numpy as np
        for name, rgb, alpha in upgrade_rows._sprites():
            if name not in ("Vaporium", "Palmite", "Ransomite", "MVPD-1988"):
                continue
            band = np.full((400, 900, 3), (45, 39, 35), np.float32)
            band[141:195, 350:404] = rgb * alpha + band[141:195, 350:404] * (1 - alpha)
            self.assertEqual(upgrade_rows.pickaxe_cost_bar(band.astype(np.uint8), 100), name)

    def test_a_buy_forgets_the_spent_bar_tab_and_hud_gold(self):
        # CodeRabbit PR #122: no reader may share the pre-buy balances
        from features import game_data
        scan, _top = self.frame_and_top()
        after = scan.copy()
        with mock.patch.object(game_data, "invalidate") as inv, \
                mock.patch.object(game_data, "forget_hud") as forget:
            result, _info, _bought = self.check(
                [scan, scan, scan, after], {id(scan): (13, 21), id(after): (14, 21)},
                {"bar_have": 9.9e9, "bar_need": 2.39e9, "gold_need": 6.85e11}, 1.2e12)
        self.assertEqual(result, "bought")
        inv.assert_called_once_with(game_data.tabs_for(["Rafflenium"]))
        forget.assert_called_once_with("gold")

    def test_the_buy_counts_only_when_the_level_rises(self):
        scan, _top = self.frame_and_top()
        after = scan.copy()
        with mock.patch.object(targets, "UPGRADES_BUY_WAIT_S", 0.05):
            result, info, bought_now = self.check(
                [scan, scan, after, after], {id(scan): (13, 21), id(after): (13, 21)},
                {"bar_have": 9.9e9, "bar_need": 2.39e9, "gold_need": 6.85e11}, 1.2e12)
        self.assertEqual(result, "Buy tapped, no visible change")
        self.assertFalse(bought_now)
        self.assertIsNone(info["new_level"])
        self.assertEqual(len(self.taps), 1)

    def test_a_jump_of_more_than_one_level_is_a_misread(self):
        # 2026-12-29 12:48: "23/50" read as 29 in the flash after the buy
        scan, _top = self.frame_and_top()
        flash, after = scan.copy(), scan.copy()
        for last, level, bought in ((after, 14, True), (flash, None, False)):
            result, info, bought_now = self.check(
                [scan], {id(scan): (13, 21), id(flash): (19, 21), id(after): (14, 21)},
                {"bar_have": 9.9e9, "bar_need": 2.39e9, "gold_need": 6.85e11}, 1.2e12,
                screen=_seq_hold([scan, scan, scan, flash, last]))
            self.assertEqual((bought_now, info["new_level"]), (bought, level))

    def test_a_row_hidden_after_the_last_level_at_max_counts_as_bought(self):
        scan, _top = self.frame_and_top()
        gone = _frame("upgrades_w2_rows_lootbug_statue2_caps.png")
        gone2 = gone.copy()
        result, info, bought_now = self.check(
            [scan, scan, scan, gone, gone2], {id(scan): (19, 20)},
            {"bar_have": 9.9e9, "bar_need": 2.39e9, "gold_need": 2.4e13}, 3e13,
            screen=_seq_hold([scan, scan, scan, gone, gone2]), level=20)
        self.assertEqual(result, "bought")
        self.assertTrue(bought_now)
        self.assertEqual(info["new_level"], 20)

    def test_the_tap_is_logged_and_waits_for_a_still_row(self):
        scan, top = self.frame_and_top()
        after = scan.copy()
        result, info, bought_now = self.check(
            [scan, scan, scan, after], {id(scan): (13, 21), id(after): (14, 21)},
            {"bar_have": 9.9e9, "bar_need": 2.39e9, "gold_need": 6.85e11}, 1.2e12)
        self.assertEqual(result, "bought")
        x, y = targets.UPGRADES_BUY_OFFSET[0], top + targets.UPGRADES_BUY_OFFSET[1]
        self.assertIn(f"[TARGET] {NAME}: Buy tap at ({x},{y}) on level 13", self.logs)
        self.assertEqual(info["tap"], (x, y))

    def test_a_row_that_never_reads_still_gets_no_tap(self):
        scan, _top = self.frame_and_top()
        moved = [np.roll(scan, 40 * (i + 1), axis=0) for i in range(targets.UPGRADES_SETTLE_FRAMES)]
        result, info, bought_now = self.check(
            [scan] + moved, {id(scan): (13, 21)},
            {"bar_have": 9.9e9, "bar_need": 2.39e9, "gold_need": 6.85e11}, 1.2e12)
        self.assertEqual(result, "row not still before Buy (no tap)")
        self.assertFalse(bought_now)
        self.assertEqual(self.taps, [])

    def test_no_visible_change_saves_the_after_frame(self):
        scan, _top = self.frame_and_top()
        after = scan.copy()
        with mock.patch.object(targets, "UPGRADES_BUY_WAIT_S", 0.05):
            result, _info, _bought = self.check(
                [scan, scan, scan, after, after], {id(scan): (13, 21), id(after): (13, 21)},
                {"bar_have": 9.9e9, "bar_need": 2.39e9, "gold_need": 6.85e11}, 1.2e12)
        self.assertEqual(result, "Buy tapped, no visible change")
        self.assertTrue(list((Path(self.tmp.name) / "crops").glob("after_buy_*.png")))

    def test_a_row_briefly_missing_after_the_tap_still_confirms(self):
        # 2026-12-16 11:20:50 live: the row was not found ~1 s after the
        # buy, yet the level had risen; the wait covers the whole window.
        scan, _top = self.frame_and_top()
        gone = _frame("upgrades_w2_rows_lootbug_statue2_caps.png")
        after = scan.copy()
        result, info, bought_now = self.check(
            [scan], {id(scan): (15, 20), id(after): (16, 20)},
            {"bar_have": 7.36e9, "bar_need": 5.74e9, "gold_need": 1.85e12}, 3e13,
            screen=_seq_hold([scan, scan, scan, gone, gone, after]), level=17)
        self.assertEqual(result, "bought")
        self.assertTrue(bought_now)
        self.assertEqual(info["new_level"], 16)

    def test_row_gone_saves_the_after_frame(self):
        scan, _top = self.frame_and_top()
        gone = _frame("upgrades_w2_rows_lootbug_statue2_caps.png")
        with mock.patch.object(targets, "UPGRADES_BUY_WAIT_S", 0.05):
            result, _info, _bought = self.check(
                [scan], {id(scan): (15, 20)},
                {"bar_have": 7.36e9, "bar_need": 5.74e9, "gold_need": 1.85e12}, 3e13,
                screen=_seq_hold([scan, scan, scan, gone]), level=17)
        self.assertEqual(result, "Buy tapped, row gone (not confirmed)")
        self.assertTrue(list((Path(self.tmp.name) / "crops").glob("after_buy_*.png")))

    def test_gold_short_does_not_tap(self):
        scan, _top = self.frame_and_top()
        result, info, bought_now = self.check(
            [scan, scan], {id(scan): (13, 21)},
            {"bar_have": 9.9e9, "bar_need": 2.39e9, "gold_need": 6.85e11}, 1.2e11)
        self.assertEqual(result, "gold short")
        self.assertFalse(bought_now)
        self.assertTrue(info["bar_met"])
        self.assertFalse(info["gold_met"])
        self.assertEqual(info["unmet"], [])
        self.assertEqual(self.taps, [])

    def test_bar_short_does_not_tap_and_wants_the_bar(self):
        scan, _top = self.frame_and_top()
        result, info, bought_now = self.check(
            [scan, scan], {id(scan): (13, 21)},
            {"bar_have": 9.9e8, "bar_need": 2.39e9, "gold_need": 6.85e11}, 1.2e12)
        self.assertEqual(result, "bar short")
        self.assertFalse(bought_now)
        self.assertEqual(info["unmet"], ["Rafflenium"])
        self.assertEqual(self.taps, [])

    def test_level_reached_does_not_tap(self):
        scan, _top = self.frame_and_top()
        result, info, bought_now = self.check(
            [scan, scan], {id(scan): (20, 20)},
            {"bar_have": 9.9e9, "bar_need": 2.39e9, "gold_need": 6.85e11}, 1.2e12)
        self.assertEqual(result, "level reached")
        self.assertFalse(bought_now)
        self.assertEqual(self.taps, [])

    def test_incomplete_scan_without_a_frame_is_not_row_not_found(self):
        other = _frame("upgrades_w2_rows_lootbug_statue2_caps.png")     # the row is not in view
        result, info, bought_now = self.check(
            [other], {}, {}, None, screen=_seq([other, None]))
        self.assertEqual(result, targets.SCAN_INCOMPLETE)
        self.assertIsNone(info)
        self.assertFalse(bought_now)
        self.assertEqual(self.taps, [])

    def test_scan_without_a_heading_is_incomplete(self):
        menu = cv2.imread(str(TARGETS_DATA / "main_menu.png"))
        result, info, bought_now = self.check([menu], {}, {}, None, screen=lambda: menu)
        self.assertEqual(result, targets.SCAN_INCOMPLETE)
        self.assertIsNone(info)
        self.assertFalse(bought_now)

    def test_an_unconfirmed_list_top_is_incomplete(self):
        from features import upgrades_nav
        scan = _frame("upgrades_w2_rows_lootbug_statue2_caps.png")      # the row is not in view
        with mock.patch.object(upgrades_nav, "to_top",
                               return_value=(False, "top not confirmed")):
            result, info, bought_now = self.check([scan], {}, {}, None)
        self.assertEqual(result, targets.SCAN_INCOMPLETE)
        self.assertIsNone(info)
        self.assertFalse(bought_now)

    def test_the_visit_buys_every_covered_level_and_keeps_the_next_costs(self):
        # 2026-12-28 19:09-19:23: one level per visit, and a visit to read the next cost
        scan, _top = self.frame_and_top()
        shots = [scan.copy() for _ in range(5)]
        levels = {id(scan): (12, 21), **{id(f): (12, 21) for f in shots[:2]},
                  **{id(f): (13, 21) for f in shots[2:4]}, id(shots[4]): (14, 21)}
        costs = {12: 1e9, 13: 2e9, 14: 99e9}

        def cost(img, top):
            return {"bar_have": 9.9e9, "bar_need": costs[levels[id(img)][0]], "gold_need": 1e11}
        with mock.patch.object(upgrade_rows, "cost_at", side_effect=cost), \
                mock.patch.object(upgrade_rows, "level_cap_at", side_effect=lambda im, top: levels[id(im)]), \
                mock.patch.object(targets, "_scan_upgrades_row", return_value=(scan, _top, "found")), \
                mock.patch.object(targets, "_open_page", return_value=scan) as opened, \
                mock.patch.object(targets, "_close_page"), \
                mock.patch.object(targets, "purchase_held", return_value=""), \
                mock.patch.object(targets, "read_gold", return_value=1e12):
            # settle, level 13; settle, level 14
            result, info, bought = targets.check_upgrades_page(
                _seq_hold([shots[0], shots[2], shots[3], shots[4]]), lambda x, y: self.taps.append((x, y)),
                lambda sec: None, self.logs.append, dict(self.cfg, level=20))
        self.assertEqual((result, bought, info["level"], info["new_level"]), ("bought", True, 12, 14))
        self.assertEqual(len(self.taps), 2)
        self.assertEqual(opened.call_count, 1)
        self.assertEqual((info["unmet"], info["next_read"]), (["Rafflenium"], True))
        self.assertEqual(targets._load()["_needs"][NAME]["level"], 14)
        self.assertEqual(targets._load()["_needs"][NAME]["bar_need"], 99e9)

    def test_costs_read_before_the_last_buy_do_not_delay_the_recheck(self):
        # CodeRabbit, PR #273: the visit's limit, or a tap without a visible rise,
        # leaves the next level's costs unread
        scan, top = self.frame_and_top()
        met = {"level": 1, "bar": "Rafflenium", "unmet": [], "bar_met": True, "new_level": None}
        for buys, new_level in (([("bought", 2), ("bought", 3)], 3),
                                ([("bought", 2), ("Buy tapped, no visible change", None)], 2)):
            reads = [dict(met), dict(met, level=2)]
            with mock.patch.object(targets, "UPGRADES_BUYS_PER_VISIT", 2), \
                    mock.patch.object(targets, "_open_page", return_value=scan), \
                    mock.patch.object(targets, "_close_page"), \
                    mock.patch.object(targets, "_scan_upgrades_row", return_value=(scan, top, "found")), \
                    mock.patch.object(targets, "_read_upgrade", side_effect=reads), \
                    mock.patch.object(targets, "_no_buy", return_value=""), \
                    mock.patch.object(targets, "_buy_upgrade", side_effect=[(r, lv, scan, top) for r, lv in buys]):
                result, info, _bought = targets.check_upgrades_page(
                    lambda: scan, None, lambda sec: None, self.logs.append, dict(self.cfg, level=20))
            self.assertEqual((result, info["new_level"], info["next_read"]), ("bought", new_level, False))

    def test_a_row_in_view_needs_no_swipe(self):
        scan = _frame("upgrades_w3_galactic_rainbow_21_50.png")
        library = upgrade_rows.Library(learned_dir=self.tmp.name)
        with mock.patch.object(targets, "scroll") as swipe:
            _img, row, status = targets._scan_upgrades_row(
                lambda: scan, lambda sec: None, library, "w3_galactic_rainbow_chance")
        self.assertEqual((row, status), (1207, "found"))
        swipe.assert_not_called()

    def test_the_list_is_dragged_to_where_the_row_was(self):
        top, scan = _frame("upgrades_top_world2_heading.png"), _frame("upgrades_w3_galactic_rainbow_21_50.png")
        library = upgrade_rows.Library(learned_dir=self.tmp.name)
        thumb = upgrade_rows.scroll_thumb(scan)[0]
        with mock.patch.dict(targets._row_thumb, {"w3_galactic_rainbow_chance": thumb}), \
                mock.patch.object(targets, "scroll") as swipe:
            _img, row, status = targets._scan_upgrades_row(
                _seq_hold([top, scan]), lambda sec: None, library, "w3_galactic_rainbow_chance")
        self.assertEqual((row, status), (1207, "found"))
        self.assertEqual([c.args[0] for c in swipe.call_args_list], ["up"])

    def test_the_scan_ends_below_the_last_unlocked_row(self):
        # 2026-12-28 19:24 and 20:10: 11 swipes through the blank tail, "scan incomplete"
        top, end = _frame("upgrades_top_world2_heading.png"), _frame("upgrades_bottom_world3_divider.png")
        library = upgrade_rows.Library(learned_dir=self.tmp.name)       # the real row icons
        with mock.patch.object(targets, "scroll") as swipe:
            frame, row, status = targets._scan_upgrades_row(
                _seq_hold([end, top, top, end]), lambda sec: None, library, "w3_galactic_rainbow_chance")
        self.assertEqual(status, "row not found on the page")
        self.assertIsNone(frame)
        self.assertIsNone(row)
        self.assertEqual(swipe.call_count, 2)         # one to the top, one down

    def test_one_rowless_frame_is_not_the_end_of_the_list(self):
        top, end = _frame("upgrades_top_world2_heading.png"), _frame("upgrades_bottom_world3_divider.png")
        scan = _frame("upgrades_w3_galactic_rainbow_21_50.png")
        library = upgrade_rows.Library(learned_dir=self.tmp.name)
        with mock.patch.object(targets, "scroll") as swipe:
            _img, row, status = targets._scan_upgrades_row(
                _seq_hold([end, top, top, end, scan]), lambda sec: None, library, "w3_galactic_rainbow_chance")
        self.assertEqual((row, status), (1207, "found"))
        self.assertEqual(swipe.call_count, 3)

    def test_the_pickaxe_scan_goes_to_the_real_top(self):
        # its row is above the World 2 heading, where the scan for the others starts
        low = _frame("upgrades_early_world2_heading_dimmed.png")     # heading in view, thumb not at the top
        top = _frame("upgrades_all_pickaxe_92_171.png")
        with mock.patch.object(targets, "scroll") as swipe:
            _frame_, row, status = targets._scan_upgrades_row(
                _seq_hold([low, low, top]), lambda sec: None, self.library, upgrade_rows.PICKAXE_ROW)
        self.assertEqual((row, status), (352, "found"))
        self.assertEqual([c.args[0] for c in swipe.call_args_list], ["down", "down"])

    def test_a_complete_scan_with_the_row_absent_is_row_not_found(self):
        scan, _top = self.frame_and_top()
        with mock.patch.object(targets, "_upgrades_row_top", return_value=None):
            result, info, bought_now = self.check(
                [scan], {}, {}, None, screen=lambda: scan)
        self.assertEqual(result, "row not found on the page")
        self.assertIsNone(info)
        self.assertFalse(bought_now)

    def test_cancelled_scan_never_taps(self):
        scan, top = self.frame_and_top()
        calls = {"n": 0}

        def cancelled():
            calls["n"] += 1
            return calls["n"] > 2       # start, after open, then before the tap

        with mock.patch.object(targets, "_scan_upgrades_row",
                               return_value=(scan, top, "found")):
            result, info, bought_now = self.check(
                [scan], {id(scan): (14, 15)},
                {"bar_have": 9.9e9, "bar_need": 2.39e9, "gold_need": 6.85e11},
                1.2e12, cancelled=cancelled)
        self.assertEqual(result, "cancelled")
        self.assertIsNotNone(info)
        self.assertFalse(bought_now)
        self.assertEqual(self.taps, [])

    def test_post_tap_hidden_row_uses_the_highest_known_cap(self):
        scan, _top = self.frame_and_top()
        gone = _frame("upgrades_w2_rows_lootbug_statue2_caps.png")
        targets._note_cap(NAME, 20)
        result, info, bought_now = self.check(
            [scan, scan, scan, gone, gone], {id(scan): (17, 16)},
            {"bar_have": 9.9e9, "bar_need": 2.39e9, "gold_need": 2.4e13}, 3e13,
            screen=_seq_hold([scan, scan, scan, gone, gone]), level=18)
        self.assertEqual(result, "Buy tapped, row gone (not confirmed)")
        self.assertFalse(bought_now)
        self.assertIsNone(info["new_level"])


class UpgradesTickTest(_Base):
    def test_missing_library_icon_logs_once_and_never_arms(self):
        empty = Path(self.tmp.name) / "no_rows"
        empty.mkdir()
        missing = upgrade_rows.Library(named_dir=empty, learned_dir=empty)
        with mock.patch.object(targets, "_upgrades_library", return_value=missing):
            first = self.tick()
            second = self.tick()
        self.assertIn("waiting for the row icon w2_triple_contract", first)
        self.assertIn("waiting for the row icon w2_triple_contract", second)
        lines = [m for m in self.logs if "not in the upgrade row library" in m]
        self.assertEqual(len(lines), 1)
        self.assertFalse(targets._armed)
        self.assertEqual(getattr(state, "target_hold", ""), "")
        self.assertIsNone(targets._armed_saved())

    def test_arm_floor_gates_arming(self):
        floors.S._max_floor = 71
        with mock.patch.object(targets, "check_upgrades_page") as check:
            r = self.tick()
        self.assertEqual(r, "waiting for deepest floor 72 (deepest 71)")
        check.assert_not_called()
        self.assertFalse(targets._armed)
        self.assertEqual(getattr(state, "target_hold", ""), "")

    def test_charges_gate_arming(self):
        with mock.patch.object(targets, "check_upgrades_page") as check:
            r = self.tick(charges=(500, 500))
        self.assertIn("waiting for bomb charges (1000/1700)", r)
        check.assert_not_called()
        self.assertFalse(targets._armed)

    def test_arms_reads_the_page_and_farms_the_bar_floor(self):
        calls = []

        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            calls.append(allow_buy)
            return "bar short", _info(13, bar_have=1e9), False

        r = self.tick(check=check)
        self.assertEqual(calls, [True])                       # one visit arms, and buys what is covered
        self.assertEqual(r, "floor 65 for ['Rafflenium'] requested")
        self.assertTrue(targets._armed)
        self.assertEqual(state.target_hold, NAME)
        self.assertEqual(state.target_floor, 65)
        self.assertEqual(targets.level_read(NAME), 13)
        self.assertIn(f"[TARGET] {NAME}: armed (Plenty+Transmuter 2058); prestige held", self.logs)

    def test_skip_unreached_frees_the_queue_while_the_farm_floor_is_not_open(self):
        # Owner 2026-12-22 (Upgrade Pickaxe "for any open floor", choice "Both")
        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "bar short", _info(13, bar_have=1e9), False

        with mock.patch.object(floors, "_read_max_floor"), \
                mock.patch.object(ore_map, "best_floor", return_value=85):
            self.cfg = dict(self.CFG)
            r = self.tick(check=check)
            self.assertIn("climbing", r)                      # default: holds while climbing
            self.assertTrue(targets._armed)
            targets.release()
            self.cfg = dict(self.CFG, skip_unreached=True)
            r = self.tick(check=check)
        self.assertTrue(r.startswith("skipped: farm floor"), r)
        self.assertFalse(targets._armed)
        self.assertEqual(state.target_hold, "")
        self.assertTrue(targets.waiting_nonbar(NAME))         # the next target is not queued behind it

    def test_a_page_that_did_not_open_keeps_the_target_armed(self):
        # 2026-12-20 09:28 / 09:45: both World 3 targets were released for it
        self.arm()
        targets._open_fails.clear()
        with mock.patch.object(targets, "_upgrades_data_check", return_value=None):
            for i in range(targets.PAGE_OPEN_TRIES - 1):
                targets._last_check = 0.0
                r = self.tick(check=lambda *a, **k: ("page did not open", None, False))
                self.assertEqual(r, "page did not open")
                self.assertTrue(targets._armed)
                self.assertEqual(state.target_hold, NAME)
            targets._last_check = 0.0
            self.tick(check=lambda *a, **k: ("page did not open", None, False))
        self.assertFalse(targets._armed)                     # the 5th in a row releases
        self.assertTrue(any("still armed, again in" in m for m in self.logs))
        targets._open_fails.clear()
        # an incomplete scan says nothing about the row either (10:23 live)
        self.arm()
        with mock.patch.object(targets, "_upgrades_data_check", return_value=None):
            targets._last_check = 0.0
            r = self.tick(check=lambda *a, **k: (targets.SCAN_INCOMPLETE, None, False))
        self.assertEqual(r, targets.SCAN_INCOMPLETE)
        self.assertTrue(targets._armed)
        targets._open_fails.clear()

    def test_a_failed_buy_is_logged_and_rechecked_soon(self):
        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "Buy tapped, no visible change", _info(13), False

        self.tick(check=check)
        self.assertTrue(any(m.endswith("-> Buy tapped, no visible change") for m in self.logs), self.logs)
        due_in = targets._last_check + self.cfg["check_every_s"] - time.time()
        self.assertLessEqual(due_in, targets.RECHECK_AFTER_BUY_S + 1)

    def test_done_when_the_page_reads_the_wanted_level(self):
        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "level reached", _info(15, unmet=[]), False

        r = self.tick(check=check)
        self.assertEqual(r, f"done ({NAME})")
        self.assertFalse(targets._armed)
        self.assertEqual(getattr(state, "target_hold", ""), "")
        self.assertEqual(targets.level_read(NAME), 15)
        self.assertTrue(targets.target_done(self.cfg))

    def test_hidden_row_below_the_cap_is_not_done(self):
        # Owner target 15 of a 20-cap row: the game hides only maxed rows,
        # so a missing row at 14 is a missed scan, never "done".
        targets._note_level(NAME, 14)
        targets._note_cap(NAME, 20)

        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "row not found on the page", None, False

        r = self.tick(check=check)
        self.assertNotEqual(r, f"done ({NAME})")
        self.assertEqual(targets.level_read(NAME), 14)
        self.assertFalse(targets.target_done(self.cfg))

    def test_hidden_row_with_unknown_cap_is_not_done(self):
        targets._note_level(NAME, 14)

        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "row not found on the page", None, False

        r = self.tick(check=check)
        self.assertNotEqual(r, f"done ({NAME})")
        self.assertEqual(targets.level_read(NAME), 14)

    def test_hidden_row_after_level_minus_one_is_done(self):
        targets._note_level(NAME, 14)
        targets._note_cap(NAME, 15)

        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "row not found on the page", None, False

        # a row whose cap is 15 (the real Triple Contract cap 20 is in KNOWN_CAPS)
        with mock.patch.dict(upgrade_rows.KNOWN_CAPS, {"w2_triple_contract": 15}):
            r = self.tick(check=check)
        self.assertEqual(r, f"done ({NAME})")
        self.assertFalse(targets._armed)
        self.assertEqual(targets.level_read(NAME), 15)
        self.assertTrue(any("row hidden after level 14" in m for m in self.logs))

    def test_a_missing_row_read_earlier_is_not_done(self):
        targets._note_level(NAME, 13)

        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "row not found on the page", None, False

        r = self.tick(check=check)
        self.assertEqual(r, "row not found on the page")
        self.assertFalse(targets._armed)
        self.assertEqual(targets.level_read(NAME), 13)
        self.assertGreaterEqual(targets._blocked_until.get(NAME, 0.0),
                                time.time() + targets.MISSING_ROW_BACKOFF_S - 5)

    def test_gold_short_stays_on_the_farm_floor_and_logs_have_need(self):
        self.arm()
        state.target_floor = 65

        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "gold short", _info(13, gold_have=1.2e11), False

        r = self.tick(check=check)
        self.assertIn("farming floor 65", r)
        self.assertEqual(state.target_floor, 65)
        self.assertEqual(self.taps, [])
        self.assertTrue(any("gold short 120e9/685e9" in m for m in self.logs))

    def test_farm_floor_override_beats_the_best_ore_floor(self):
        from features import ore_map
        self.assertEqual(ore_map.best_floor(["Cyrogem"]), 71)
        self.cfg["costs"], self.cfg["farm_floor"] = ["Cyrogem"], 70
        self.arm()
        info = _info(4, bar_have=495e6, bar_need=1.56e9, unmet=["Cyrogem"])
        info["bar"] = "Cyrogem"

        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "bar short", info, False

        r = self.tick(check=check)
        self.assertEqual(r, "floor 70 for ['Cyrogem'] requested")
        self.assertEqual(state.target_floor, 70)
        self.assertEqual(state.floor_claim["floor"], 70)

    def test_bought_log_line_and_recheck_after_buy(self):
        calls = []

        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            calls.append(allow_buy)
            return "bought", _info(13, new_level=14, unmet=[]), True

        now = [1000.0]
        with mock.patch.object(targets.time, "time", side_effect=lambda: now[0]):
            r = self.tick(check=check)
        self.assertEqual(r, "floor 65 for ['Rafflenium'] requested")
        self.assertIn(f"[TARGET] {NAME}: 13/15, Rafflenium 9.90e9/2.39e9 ok, "
                      "gold 1.20e12/685e9 ok -> bought 14", self.logs)
        self.assertEqual(targets.level_read(NAME), 14)
        self.assertEqual(calls, [True])                      # the visit that arms also buys
        self.assertEqual(targets._last_check, 730.0)         # 1000 - 300 + 30
        late = mock.Mock(return_value=("gold short", _info(13, gold_have=1.2e11), False))
        with mock.patch.object(targets.time, "time", side_effect=lambda: now[0]), \
                mock.patch.object(targets, "check_upgrades_page", late):
            now[0] = 1029.0
            self.tick()
            self.assertEqual(late.call_count, 0)             # 29 s: not due
            now[0] = 1030.0
            self.tick()
            self.assertEqual(late.call_count, 1)             # 30 s: due

    def test_stale_plenty_is_not_summed_before_arming(self):
        targets._charges.update({"plenty": 1000, "transmuter": 0})

        def read(im):
            targets._charges["transmuter"] = 800

        with mock.patch.object(targets, "_read_charges", side_effect=read), \
                mock.patch.object(targets, "check_upgrades_page") as check:
            r = targets.tick(lambda: self.mine, lambda x, y: None,
                             lambda sec: None, self.logs.append, self.cfg)
        self.assertIn("not read yet: plenty", r)
        check.assert_not_called()
        self.assertFalse(targets._armed)
        self.assertNotIn("plenty", targets._charges)
        self.assertEqual(targets._charges["transmuter"], 800)

    def test_level_unread_does_not_arm_and_backs_off(self):
        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "level unread", _info(level=None), False

        r = self.tick(check=check)
        self.assertEqual(r, "level unread")
        self.assertFalse(targets._armed)
        self.assertEqual(getattr(state, "target_hold", ""), "")
        self.assertGreaterEqual(targets._blocked_until.get(NAME, 0.0),
                                time.time() + 300 - 5)

    def test_bar_cost_unread_does_not_arm(self):
        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "bar cost unread", _info(13, bar_have=None), False

        r = self.tick(check=check)
        self.assertEqual(r, "bar cost unread")
        self.assertFalse(targets._armed)
        self.assertEqual(getattr(state, "target_hold", ""), "")

    def test_unread_due_check_releases_the_hold(self):
        self.arm()
        state.target_floor = 65

        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "level unread", _info(level=None), False

        r = self.tick(check=check)
        self.assertEqual(r, "level unread")
        self.assertFalse(targets._armed)
        self.assertEqual(getattr(state, "target_hold", ""), "")
        self.assertTrue(any("page check failed (level unread)" in m for m in self.logs))

    def test_incomplete_scan_never_finishes_a_cap_target(self):
        targets._note_level(NAME, 14)
        targets._note_cap(NAME, 15)

        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return targets.SCAN_INCOMPLETE, None, False

        r = self.tick(check=check)
        self.assertEqual(r, targets.SCAN_INCOMPLETE)
        self.assertEqual(targets.level_read(NAME), 14)
        self.assertFalse(targets.target_done(self.cfg))
        self.assertGreaterEqual(targets._blocked_until.get(NAME, 0.0),
                                time.time() + 300 - 5)

    def test_cancelled_tick_returns_without_taps(self):
        r = self.tick(cancelled=lambda: True)
        self.assertEqual(r, "cancelled")
        self.assertEqual(self.taps, [])
        self.assertFalse(targets._armed)

    def test_bought_reaches_level_releases_and_applies_on_done(self):
        self.arm()
        state.target_floor = 65
        self.cfg["on_done"] = {"bombs": {"PLENTY_FIRST": "off"}}

        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "bought", _info(14, new_level=15, unmet=[]), True

        with mock.patch("web.config_api.patch_settings",
                        return_value={"live": [{"key": "PLENTY_FIRST", "old": True, "new": False}],
                                      "restart": []}) as patch:
            r = self.tick(check=check)
        self.assertEqual(r, f"done ({NAME})")
        self.assertFalse(targets._armed)
        self.assertEqual(getattr(state, "target_hold", ""), "")
        self.assertIsNone(state.target_floor)
        self.assertEqual(targets.level_read(NAME), 15)
        patch.assert_called_once_with({"bombs": {"PLENTY_FIRST": "off"}})
        self.assertTrue(any("on_done applied" in m for m in self.logs))

    def test_prestige_clears_the_read_level_and_starts_the_target_again(self):
        targets._note_level(NAME, 15)
        self.assertTrue(targets.target_done(self.cfg))
        saved = json.loads(targets._progress_path().read_text())
        self.assertEqual(saved.get(targets.UPGRADE_LEVELS_KEY)[NAME], 15)
        targets.reset_after_prestige()
        self.assertIsNone(targets.level_read(NAME))
        self.assertFalse(targets.target_done(self.cfg))
        saved = json.loads(targets._progress_path().read_text())
        self.assertNotIn(targets.UPGRADE_LEVELS_KEY, saved)

    def test_upgrade_levels_do_not_touch_legacy_purchase_keys(self):
        data = targets._load()
        data["_level:sample"] = 7
        data[targets.UPGRADE_LEVELS_KEY] = {"sample": 3}
        targets._save(data)
        targets._levels.clear()
        self.assertEqual(targets.level_read("sample"), 3)
        targets.reset_after_prestige()
        saved = json.loads(targets._progress_path().read_text())
        self.assertEqual(saved["_level:sample"], 7)
        self.assertNotIn(targets.UPGRADE_LEVELS_KEY, saved)

    def test_restart_restores_the_armed_hold_and_last_read_level(self):
        targets._note_level(NAME, 13)
        targets._set_armed_saved(NAME)
        targets._set_saved("_farm_floor", 65)
        # simulate a fresh process: memory gone, temp/targets.json kept
        targets._levels.clear()
        targets._caps.clear()
        targets._armed = False
        targets._farm_floor = None
        targets._last_check = 0.0
        targets._unmet = None
        state.target_hold = ""
        state.target_floor = None
        targets.clear_claim()
        with mock.patch.object(targets, "_still_wanted", return_value=True):
            self.assertTrue(targets.restore_after_restart())
        self.assertEqual(state.target_hold, NAME)
        self.assertEqual(state.target_floor, 65)
        self.assertEqual(targets.level_read(NAME), 13)
        floors.reset_after_prestige()
        floors.S._max_floor = 65

        def check(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
            return "bar short", _info(13, bar_have=1e9), False

        r = self.tick(check=check, screen=lambda: self.mine)
        self.assertTrue(targets._armed)
        self.assertTrue(any("still armed from before the restart" in m for m in self.logs))
        self.assertIn("farming floor 65", r)


class UpgradesNavigationTest(_Base):
    def test_open_page_uses_the_upgrades_tile_roi_and_buy_all_ready_check(self):
        menu = cv2.imread(str(TARGETS_DATA / "main_menu.png"))
        upg = _frame("upgrades_top_world2_heading.png")
        with mock.patch.object(targets, "_close_page"):
            img = targets._open_page(_seq([menu, menu, upg]),
                                     lambda x, y: self.taps.append((x, y)),
                                     lambda sec: None, "upgrades")
        self.assertIs(img, upg)
        self.assertEqual(self.taps[1], (335, 932))           # Upgrades menu tile

    def test_open_page_closes_when_the_ready_check_fails(self):
        menu = cv2.imread(str(TARGETS_DATA / "main_menu.png"))

        def wait(screen, sleep, tpl, roi, timeout_s, **kwargs):
            return menu, tpl == targets.TILES["upgrades"]

        with mock.patch.object(targets, "_close_page") as close, \
                mock.patch.object(targets.floors, "_wait_template", side_effect=wait):
            img = targets._open_page(_seq([menu]), lambda x, y: self.taps.append((x, y)),
                                     lambda sec: None, "upgrades")
        self.assertIsNone(img)
        self.assertEqual(close.call_count, 2)                # initial close + failed open
        self.assertEqual(self.taps[1], (335, 932))

    def test_w3_rows_found_after_the_centred_titles_move(self):
        # 2026-12-22: Bomb Damage at 3/29 ("1.45x > 1.60x") moved its centred title
        # and the level-0 template scored 0.796 ("row not found"); the Workshop's
        # blurred fallback finds each row, and only its own.
        import cv2
        from core import vision
        from game.upgrade_catalog import BY_ID
        img = cv2.imread(str(Path(__file__).parent / "data" / "targets" / "workshop_w3_bomb_damage_3_29.png"))
        bomb = BY_ID["workshop_w3_bomb_damage"].template
        self.assertFalse(vision.find_template(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), bomb,
                                              roi=targets.ROW_ROI, threshold=0.85)["found"])
        seen = {}
        for label in ("Bomb Damage", "Morph Chance", "Pickaxe Damage"):
            row = targets.read_row(img, BY_ID["workshop_w3_" + label.lower().replace(" ", "_")].template, "workshop")
            seen[label] = row["cy"] // 10
        self.assertEqual(seen, {"Bomb Damage": 46, "Morph Chance": 65, "Pickaxe Damage": 84})
        # a page without the flag keeps the strict match
        self.assertIsNone(targets.read_row(img, bomb, "construct_research"))

class UpgradesBuyGuardTest(_Base):
    def test_armed_upgrades_target_is_pickaxe_only_on_every_floor(self):
        from types import SimpleNamespace
        from features.policy import buy
        state.target_hold = NAME
        self.assertIsNone(targets._armed_saved())
        self.assertTrue(targets.armed_pickaxe_only())
        self.assertEqual(workflows._eval_condition({"kind": "target_farming"}, {}, True, "false"),
                         (True, False))
        record = SimpleNamespace(buy=SimpleNamespace(upgrades=True, buy_all_passes=0,
                                                     buy_all_unlimited=False, before_prestige=None))
        beliefs = buy.Beliefs(target_armed=NAME, target_pickaxe_only=True, target_floor=0)
        self.assertEqual(buy.upgrades_action(beliefs, record).action, buy.PICKAXE)
        self.assertEqual(buy.legacy_upgrades_action(record).action, buy.PICKAXE)

    def test_workshop_targets_keep_their_behaviour(self):
        state.target_hold = "Megabomb Damage Mark"
        self.assertFalse(targets.armed_pickaxe_only())
        self.assertEqual(workflows._eval_condition({"kind": "target_farming"}, {}, True, "false"),
                         (False, False))
        self.assertEqual(workflows._eval_condition({"kind": "target_farming_w2"}, {}, True, "false"),
                         (False, False))


class AmountFormatTest(unittest.TestCase):
    def test_amounts_use_the_games_engineering_notation(self):
        # the same cases as fmtGame in tests/test_dashboard_resources.cjs
        for value, text in [(0, "0"), (7113, "7113"), (15366, "15366"), (137000, "137e3"), (8.11e6, "8.11e6"),
                            (96.6e6, "96.6e6"), (1090000000000.0001, "1.09e12"), (999999, "1.00e6"),
                            (9.996e9, "10.0e9"), (1.125e6, "1.13e6"), (112.5e9, "113e9"),
                            (1e13, "10.0e12"), (5.07e15, "5.07e15"), (1.36e20, "136e18"),
                            (None, "?"), ("x", "?"), (float("inf"), "?")]:
            self.assertEqual(targets._fmt_amount(value), text)


if __name__ == "__main__":
    unittest.main()
