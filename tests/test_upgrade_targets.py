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
from features import floors, ore_map, targets, upgrade_rows, workflows

ROOT = Path(__file__).resolve().parents[1]
METRICS = ROOT / "tests" / "data" / "metrics"
TARGETS_DATA = ROOT / "tests" / "data" / "targets"
ROWS = ROOT / "images" / "workflows" / "menu" / "this_prestige" / "upgrades" / "rows"
NAME = "Triple Contract Chance 17"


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


def _named(steps, name):
    return next(st for st in steps if st.get("name") == name)


class _Base(unittest.TestCase):
    STEP = {"type": "target_upgrade", "name": NAME, "page": "upgrades",
            "row": "w2_triple_contract", "level": 15, "costs": "Rafflenium",
            "arm_floor": 72, "min_charges": 1700, "check_every_s": 300}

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
        floors._max_floor = 72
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
        self.cfg = workflows._target_cfg(self.STEP)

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
        self.assertEqual(len(list((Path(self.tmp.name) / "crops").glob("*.png"))), 1)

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
        step = {"type": "target_upgrade", "name": NAME, "page": "upgrades",
                "row": upgrade_rows.PICKAXE_ROW, "costs": "Tricerastone"}
        self.assertEqual(targets.step_costs(step), ["Omeletite"])
        self.assertEqual(ore_map.best_floor(targets.step_costs(step)), 73)
        # another row keeps its configured bars
        self.assertEqual(targets.step_costs(dict(step, row="w2_triple_contract")), ["Tricerastone"])
        # a prestige makes the read stale
        from features import game_data
        with mock.patch.object(game_data, "prestiged_at", return_value=time.time() + 60):
            self.assertIsNone(targets.read_bar(NAME))
            self.assertEqual(targets.step_costs(step), ["Tricerastone"])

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
            [scan, scan] + moved, {id(scan): (13, 21)},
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
        scan, _top = self.frame_and_top()
        result, info, bought_now = self.check(
            [scan], {id(scan): (14, 15)}, {}, None,
            screen=_seq([scan, None]))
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
        scan, _top = self.frame_and_top()
        with mock.patch.object(upgrades_nav, "to_top",
                               return_value=(False, "top not confirmed")):
            result, info, bought_now = self.check([scan], {}, {}, None)
        self.assertEqual(result, targets.SCAN_INCOMPLETE)
        self.assertIsNone(info)
        self.assertFalse(bought_now)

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
        floors._max_floor = 71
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
        self.assertEqual(calls, [False, True])                # read-only check, then check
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

        with mock.patch.object(floors, "_read_max_floor"):
            self.cfg = workflows._target_cfg(dict(self.STEP, farm_floor=85))
            r = self.tick(check=check)
            self.assertIn("climbing", r)                      # default: holds while climbing
            self.assertTrue(targets._armed)
            targets.release()
            self.cfg = workflows._target_cfg(dict(self.STEP, farm_floor=85, skip_unreached=True))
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
            if not allow_buy:
                return "costs met", _info(13), False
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
        self.assertTrue(targets.step_done(self.STEP))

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
        self.assertFalse(targets.step_done(self.STEP))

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
        self.assertTrue(any("gold short 1.2e11/6.85e11" in m for m in self.logs))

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
            if len(calls) == 1:
                return "costs met", _info(13), False
            return "bought", _info(13, new_level=14, unmet=[]), True

        now = [1000.0]
        with mock.patch.object(targets.time, "time", side_effect=lambda: now[0]):
            r = self.tick(check=check)
        self.assertEqual(r, "floor 65 for ['Rafflenium'] requested")
        self.assertIn(f"[TARGET] {NAME}: 13/15, Rafflenium 9.9e9/2.39e9 ok, "
                      "gold 1.2e12/6.85e11 ok -> bought 14", self.logs)
        self.assertEqual(targets.level_read(NAME), 14)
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
        self.assertFalse(targets.step_done(self.STEP))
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
        with mock.patch.object(targets, "_step_active", return_value=True):
            self.assertTrue(targets.restore_after_restart())
        self.assertEqual(state.target_hold, NAME)
        self.assertEqual(state.target_floor, 65)
        self.assertEqual(targets.level_read(NAME), 13)
        floors.reset_after_prestige()
        floors._max_floor = 65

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

    def test_target_page_checks_all_loaded_workflows(self):
        from config import config_workflows as cfg_wf
        workflows = {
            "target_upgrade": {"steps": []},
            "user_targets": {"steps": [{"type": "target_upgrade", "name": "User Target",
                                        "page": "upgrades"}]},
        }
        with mock.patch.object(cfg_wf, "WORKFLOWS", workflows):
            self.assertEqual(targets.target_page("User Target"), "upgrades")
            state.target_hold = "User Target"
            self.assertTrue(targets.armed_pickaxe_only())
            targets._set_armed_saved("User Target")
        # restart without the user workflow loaded: the saved page follows
        # the armed identity
        with mock.patch.object(cfg_wf, "WORKFLOWS", {"target_upgrade": {"steps": []}}):
            self.assertEqual(targets.target_page("User Target"), "upgrades")
            state.target_hold = ""
            self.assertTrue(targets.armed_pickaxe_only())
        targets._set_armed_saved(None)
        self.assertNotIn("_armed_page", targets._load())

    def test_step_active_and_saved_page_follow_a_user_workflow_target(self):
        from config import config_workflows as cfg_wf
        step = {"type": "target_upgrade", "name": "User Target", "page": "upgrades"}
        workflows = {"user_targets": {"steps": [step]}}
        with mock.patch.object(cfg_wf, "WORKFLOWS", workflows):
            self.assertTrue(targets._step_active("User Target"))
            step["_disabled"] = True
            self.assertFalse(targets._step_active("User Target"))

    def test_a_renamed_armed_step_is_dropped_on_restart(self):
        # 2026-12-17: "Rainbow Vein Chance 15" was renamed "... 10" while armed;
        # the old saved name must not hold the floor after the restart.
        from config import config_workflows as cfg_wf
        step = dict(self.STEP, name="Renamed 10")
        workflows_ = {"target_upgrade": {"steps": [step]}}
        targets._set_armed_saved("Renamed 15", targets.UPGRADES_PAGE)
        targets._set_saved("_farm_floor", 70)
        state.target_hold = ""
        state.target_floor = None
        targets.clear_claim()
        with mock.patch.object(cfg_wf, "WORKFLOWS", workflows_):
            self.assertFalse(targets._step_active("Renamed 15"))
            self.assertTrue(targets.step_missing("Renamed 15"))
            self.assertFalse(targets.step_missing("Renamed 10"))
            self.assertTrue(targets.restore_after_restart())
        self.assertIsNone(state.target_floor)
        self.assertEqual(state.target_hold, "")
        self.assertIsNone(targets._armed_saved())

    def test_an_unnamed_step_is_found_by_its_row_template(self):
        # CodeRabbit, PR #115: a step without `name` is named like _target_cfg names it.
        from config import config_workflows as cfg_wf
        unnamed = {"type": "target_upgrade", "page": "workshop", "row_template": "tpl_x", "purchases": 1}
        bare = {"type": "target_upgrade", "page": "workshop", "purchases": 1}
        with mock.patch.object(cfg_wf, "WORKFLOWS", {"target_upgrade": {"steps": [unnamed, bare]}}):
            self.assertEqual(workflows._target_cfg(unnamed)["name"], "tpl_x")
            self.assertFalse(targets.step_missing("tpl_x"))
            self.assertTrue(targets._step_active("tpl_x"))
            self.assertFalse(targets.step_missing("target"))

    def test_a_failed_workflow_lookup_keeps_the_saved_arm(self):
        from config import config_workflows as cfg_wf

        class Broken:
            def get(self, *_a):
                raise RuntimeError("not loaded")

        with mock.patch.object(cfg_wf, "WORKFLOWS", Broken()):
            self.assertTrue(targets._step_active("Anything"))
            self.assertFalse(targets.step_missing("Anything"))

    def test_a_missing_armed_step_does_not_queue_the_others(self):
        from config import config_workflows as cfg_wf
        step = dict(self.STEP, name="Renamed 10")
        wf = {"steps": [step]}
        cfg = workflows._target_cfg(step)
        with mock.patch.object(cfg_wf, "WORKFLOWS", {"target_upgrade": wf}), \
                mock.patch.object(targets, "armed_name", return_value="Renamed 15"):
            self.assertEqual(workflows._target_skip(step, wf, cfg), "")
        other = dict(self.STEP, name="Other")
        with mock.patch.object(cfg_wf, "WORKFLOWS", {"target_upgrade": {"steps": [step, other]}}), \
                mock.patch.object(targets, "armed_name", return_value="Other"):
            self.assertIn("queued behind Other (armed)", workflows._target_skip(step, wf, cfg))

    def test_workflow_step_passes_its_cancellation_check(self):
        step = dict(self.STEP)
        wf = {"steps": [step]}
        fake_io = (lambda: None, lambda x, y: None, lambda sec: None)
        with mock.patch.object(workflows, "_game_io", return_value=fake_io), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch.object(targets, "tick", return_value="x") as tick:
            self.assertTrue(workflows._step_target_upgrade(step, wf))
        self.assertIs(tick.call_args.kwargs["cancelled"], workflows._cancelled)

    def test_fuel_save_step_follows_triple_contract(self):
        # owner 2026-12-16: "Add another target to reach level 20 of fuel save chance";
        # goal later 15, then 13 ("Switch fuel save chance goal to 13 (completed)")
        from config import config_workflows as cfg_wf
        from config.validation import validate_workflows
        steps = [st for st in cfg_wf.WORKFLOWS["target_upgrade"]["steps"] if st.get("type") == "target_upgrade"]
        names = [st["name"] for st in steps]
        # (owner 2026-12-19: Platinize Statue 9 moved to the end of the queue)
        # (owner 2026-12-20: the three World 3 pickaxe targets before Platinize 9)
        # (owner 2026-12-20: the Workshop World 3 batches of 5 before Platinize 9)
        i = names.index(NAME)
        self.assertEqual(names[i:i + 8], [NAME, "Fuel Save Chance 13", "Rainbow Vein Chance 10",
                                          "Rainbow Floor Multi 10", "Challenge: mine floor 61",
                                          "Upgrade Pickaxe 171", "W3 Pickaxe Damage 7",
                                          "Workshop W3 Bomb Damage 5"])
        self.assertEqual(names[-1], "Platinize Statue 9 (Valley)")
        step = [st for st in steps if st["name"] == "Fuel Save Chance 13"][0]
        self.assertFalse(step.get("_disabled"))
        self.assertEqual((step["page"], step["row"], step["level"], step["costs"], step["arm_floor"]),
                         ("upgrades", "w2_fuel_save_chance", 13, "Infernite", 72))
        self.assertTrue(validate_workflows({"wf": {"steps": [step]}}))
        self.assertIsNotNone(upgrade_rows.Library().get("w2_fuel_save_chance"))

    def test_rainbow_vein_chance_step_follows_fuel_save(self):
        # owner 2026-12-17: Rainbow Vein Chance to level 15, mine floor 70
        # (floor 71 has Pinnaclite's -25% game speed).
        from config import config_workflows as cfg_wf
        from config.validation import validate_workflows
        steps = [st for st in cfg_wf.WORKFLOWS["target_upgrade"]["steps"] if st.get("type") == "target_upgrade"]
        step = _named(steps, "Rainbow Vein Chance 10")
        self.assertFalse(step.get("_disabled"))
        self.assertEqual((step["page"], step["row"], step["level"], step["costs"],
                          step["farm_floor"], step["arm_floor"], step["min_charges"],
                          step["check_every_s"]),
                         ("upgrades", "w2_rainbow_vein_chance", 10, "Cyrogem", 70, 72, 1700, 300))
        self.assertTrue(validate_workflows({"wf": {"steps": [step]}}))
        self.assertIsNotNone(upgrade_rows.Library().get("w2_rainbow_vein_chance"))
        self.assertEqual(upgrade_rows.KNOWN_CAPS.get("w2_rainbow_vein_chance"), 30)

    def test_rainbow_floor_multi_step_is_last(self):
        # owner 2026-12-18: "Add a target for the final w2 upgrade, rainbow floor multi. Target L10."
        from config import config_workflows as cfg_wf
        from config.validation import validate_workflows
        steps = [st for st in cfg_wf.WORKFLOWS["target_upgrade"]["steps"] if st.get("type") == "target_upgrade"]
        step = _named(steps, "Rainbow Floor Multi 10")
        self.assertEqual((step["name"], step["page"], step["row"], step["level"], step["costs"],
                          step["arm_floor"]),
                         ("Rainbow Floor Multi 10", "upgrades", "w2_rainbow_floor_multi", 10, "Pinnaclite", 72))
        self.assertFalse(step.get("_disabled"))
        self.assertTrue(validate_workflows({"wf": {"steps": [step]}}))
        # crop from the 2026-12-18 21:28 live scan: only the Rainbow Floor Multi row (top 887) matches
        import cv2
        img = cv2.imread(str(Path(__file__).parent / "data" / "metrics" / "upgrades_w2_rainbow_floor_multi_4_40.png"))
        crop = upgrade_rows.Library().get("w2_rainbow_floor_multi")
        self.assertIsNotNone(crop)
        self.assertEqual(upgrade_rows.named_row_top(img, crop), 887)
        self.assertEqual(upgrade_rows.KNOWN_CAPS.get("w2_rainbow_floor_multi"), 40)

    def test_floor_61_challenge_step_is_last(self):
        # owner 2026-12-18: mine floor 61 until the current challenge completes
        from config import config_workflows as cfg_wf
        from config.validation import validate_workflows
        from features import ore_map
        steps = [st for st in cfg_wf.WORKFLOWS["target_upgrade"]["steps"] if st.get("type") == "target_upgrade"]
        step = _named(steps, "Challenge: mine floor 61")
        self.assertEqual((step["name"], step["page"], step["costs"]),
                         ("Challenge: mine floor 61", "challenge", "Macawrock"))
        self.assertEqual(ore_map.best_floor(["Macawrock"]), 61)
        self.assertFalse(step.get("_disabled"))
        self.assertTrue(validate_workflows({"wf": {"steps": [step]}}))

    def test_world3_pickaxe_steps(self):
        # owner 2026-12-20: the World 3 pickaxe targets, each to 10 (Upgrade
        # Pickaxe: ten more levels, 92 -> 102), before Platinize 9
        from config import config_workflows as cfg_wf
        from config.validation import validate_workflows
        from features import ore_map
        steps = [st for st in cfg_wf.WORKFLOWS["target_upgrade"]["steps"] if st.get("type") == "target_upgrade"]
        names = [st["name"] for st in steps]
        i = names.index("Upgrade Pickaxe 171")          # owner 2026-12-20: Upgrade Pickaxe first
        pick, w3 = steps[i:i + 2]
        shop = _named(steps, "Workshop W3 Pickaxe Damage 5")
        self.assertEqual((w3["name"], w3["page"], w3["row"], w3["level"], w3["costs"], w3["arm_floor"]),
                         ("W3 Pickaxe Damage 7", "upgrades", "w3_pickaxe_damage", 7, "Omeletite", 73))
        self.assertEqual((pick["name"], pick["page"], pick["row"], pick["level"], pick["costs"]),
                         ("Upgrade Pickaxe 171", "upgrades", upgrade_rows.PICKAXE_ROW, 171, "Tricerastone"))
        self.assertIs(pick["skip_unreached"], True)
        # Owner 2026-12-21: the row's resource rotates; the bar read off its cost
        # icon picks the floor (targets.step_costs), no fixed farm floor.
        self.assertNotIn("farm_floor", pick)
        self.assertEqual((shop["name"], shop["page"], shop["costs"], shop["purchases"]),
                         ("Workshop W3 Pickaxe Damage 5", "workshop", "Arcusite,Phalanxite,Guardium", 5))
        for step in (w3, pick, shop):
            self.assertFalse(step.get("_disabled"))
            self.assertTrue(validate_workflows({"wf": {"steps": [step]}}))
        tracked = upgrade_rows.Library()          # (_Base patches the targets' library)
        self.assertIsNotNone(tracked.get("w3_pickaxe_damage"))
        self.assertTrue(targets._row_known(tracked, upgrade_rows.PICKAXE_ROW))
        self.assertEqual(ore_map.best_floor(["Omeletite"]), 73)
        self.assertEqual(ore_map.best_floor(["Guardium"]), 84)
        # the green World 3 row on the 2026-12-20 frame: found, named, level 0, both costs
        import cv2
        data = Path(__file__).parent / "data"
        img = cv2.imread(str(data / "metrics" / "upgrades_w3_pickaxe_damage_0.png"))
        crop = upgrade_rows.Library().get("w3_pickaxe_damage")
        self.assertEqual(upgrade_rows.named_row_top(img, crop), 1107)
        self.assertEqual(upgrade_rows.level_cap_at(img, 1107)[0], 0)
        self.assertEqual(upgrade_rows.cost_at(img, 1107),
                         {"bar_have": 1.13e9, "bar_need": 8.07e9, "gold_need": 200e12})
        # the Workshop row: label found, three costs short, Buy at the layout offset
        shop_img = cv2.imread(str(data / "targets" / "workshop_w3_pickaxe_damage_0_33.png"))
        row = targets.read_row(shop_img, shop["row_template"] + ".png", "workshop")
        self.assertEqual((row["cy"], row["met"], row["buy"]), (989, [False, False, False], (770, 1031)))

    def test_workshop_world3_batches_of_five(self):
        # owner 2026-12-20: "Add all 3 of the workshop upgrades as targets. In batches
        # of 5" - at most 5 levels of each row, then the next 5 of each, up to the caps;
        # Platinize 9 stays last (owner)
        from config import config_workflows as cfg_wf
        from config.validation import validate_workflows
        steps = [st for st in cfg_wf.WORKFLOWS["target_upgrade"]["steps"] if st.get("type") == "target_upgrade"]
        shop = [st for st in steps if st["name"].startswith("Workshop W3 ")]
        names = [st["name"] for st in steps]
        first = names.index(shop[0]["name"])
        self.assertEqual(names[first:first + len(shop)], [st["name"] for st in shop])  # contiguous
        self.assertEqual(names[first + len(shop):], ["Platinize Statue 9 (Valley)"])
        self.assertEqual([st["name"] for st in shop[:4]],
                         ["Workshop W3 Bomb Damage 5", "Workshop W3 Morph Chance 5",
                          "Workshop W3 Pickaxe Damage 5", "Workshop W3 Bomb Damage 10"])
        caps = {"Bomb Damage": 28, "Morph Chance": 33, "Pickaxe Damage": 33}
        for label, cap in caps.items():
            rows = [st for st in shop if st["name"].startswith(f"Workshop W3 {label} ")]
            self.assertTrue(all(1 <= st["purchases"] <= 5 for st in rows))
            self.assertEqual(sum(st["purchases"] for st in rows), cap)
            self.assertEqual(rows[-1]["name"], f"Workshop W3 {label} {cap}")
        self.assertEqual(len(set(names)), len(names))
        for st in shop:
            self.assertEqual((st["page"], st["min_charges"]), ("workshop", 1700))
            self.assertFalse(st.get("_disabled"))
        self.assertTrue(validate_workflows({"wf": {"steps": shop}}))
        # each label template finds only its own row on the 2026-12-20 frame (all three short)
        import cv2
        img = cv2.imread(str(Path(__file__).parent / "data" / "targets" / "workshop_w3_pickaxe_damage_0_33.png"))
        seen = {}
        for label in caps:
            st = _named(steps, f"Workshop W3 {label} 5")
            row = targets.read_row(img, st["row_template"] + ".png", "workshop")
            seen[label] = (row["cy"], row["met"], row["buy"])
        self.assertEqual(seen, {"Bomb Damage": (606, [False, False, False], (770, 648)),
                                "Morph Chance": (798, [False, False, False], (770, 840)),
                                "Pickaxe Damage": (989, [False, False, False], (770, 1031))})

    def test_w3_rows_found_after_the_centred_titles_move(self):
        # 2026-12-22: Bomb Damage at 3/29 ("1.45x > 1.60x") moved its centred title
        # and the level-0 template scored 0.796 ("row not found"); the Workshop's
        # blurred fallback finds each row, and only its own.
        import cv2
        from config import config_workflows as cfg_wf
        from core import vision
        steps = cfg_wf._workshop_w3_batches()
        img = cv2.imread(str(Path(__file__).parent / "data" / "targets" / "workshop_w3_bomb_damage_3_29.png"))
        bomb = _named(steps, "Workshop W3 Bomb Damage 5")["row_template"] + ".png"
        self.assertFalse(vision.find_template(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), bomb,
                                              roi=targets.ROW_ROI, threshold=0.85)["found"])
        seen = {}
        for label in ("Bomb Damage", "Morph Chance", "Pickaxe Damage"):
            row = targets.read_row(img, _named(steps, f"Workshop W3 {label} 5")["row_template"] + ".png",
                                   "workshop")
            seen[label] = row["cy"] // 10
        self.assertEqual(seen, {"Bomb Damage": 46, "Morph Chance": 65, "Pickaxe Damage": 84})
        # a page without the flag keeps the strict match
        self.assertIsNone(targets.read_row(img, bomb, "construct_research"))

    def test_remaining_platinize_steps_are_buy_only_in_order(self):
        # owner 2026-12-18: the remaining platinizes (rows 8 and 9) built when resources permit
        from config import config_workflows as cfg_wf
        from config.validation import validate_workflows
        steps = [st for st in cfg_wf.WORKFLOWS["target_upgrade"]["steps"]
                 if str(st.get("name", "")).startswith("Platinize Statue")]
        self.assertEqual([st["name"] for st in steps][-2:],
                         ["Platinize Statue 8 (Beach)", "Platinize Statue 9 (Valley)"])
        self.assertIs(steps[-2]["farm"], False)
        # owner 2026-12-19: row 9 farms (Tin) while only the gems are short
        self.assertNotIn("farm", steps[-1])
        self.assertIs(steps[-1]["gems_short_ok"], True)
        for st in steps[-2:]:
            self.assertFalse(st.get("_disabled"))
            self.assertEqual(st["page"], "construct_platinize")
        self.assertTrue(validate_workflows({"wf": {"steps": steps[-2:]}}))

    def test_config_step_is_enabled_and_validates(self):
        # enabled 2026-12-16 after the live calibration (crop + Buy offset)
        from config import config_workflows as cfg_wf
        from config.validation import validate_workflows
        steps = [st for st in cfg_wf.WORKFLOWS["target_upgrade"]["steps"]
                 if st.get("name") == NAME]
        self.assertEqual(len(steps), 1)
        step = steps[0]
        self.assertFalse(step.get("_disabled"))
        self.assertEqual((step["page"], step["row"], step["level"], step["costs"],
                          step["arm_floor"], step["min_charges"], step["check_every_s"]),
                         ("upgrades", "w2_triple_contract", 17, "Rafflenium", 72, 1700, 300))
        self.assertTrue(validate_workflows({"wf": {"steps": [step]}}))
        bad = dict(step)
        bad.pop("row")
        with self.assertRaises(ValueError):
            validate_workflows({"wf": {"steps": [bad]}})
        bad = dict(step)
        bad.pop("level")
        with self.assertRaises(ValueError):
            validate_workflows({"wf": {"steps": [bad]}})
        bad = dict(step, level="")
        with self.assertRaises(ValueError):
            validate_workflows({"wf": {"steps": [bad]}})
        bad = dict(step, farm=False)
        with self.assertRaises(ValueError):
            validate_workflows({"wf": {"steps": [bad]}})
        self.assertTrue(validate_workflows({"wf": {"steps": [dict(step, level=1, _disabled=False)]}}))

    def test_target_cfg_and_skip_read_the_upgrades_fields(self):
        self.assertEqual((self.cfg["page"], self.cfg["row"], self.cfg["level"],
                          self.cfg["arm_floor"], self.cfg["costs"]),
                         ("upgrades", "w2_triple_contract", 15, 72, ["Rafflenium"]))
        self.assertIsNone(self.cfg["farm_floor"])
        self.assertEqual(workflows._target_cfg(dict(self.STEP, farm_floor=70))["farm_floor"], 70)
        self.assertEqual(targets.target_farm_floor({"farm_floor": 70}), 70)
        self.assertIsNone(targets.target_farm_floor({}))
        bad = dict(self.STEP)
        bad.pop("row")
        skip = workflows._target_skip(bad, {"steps": [bad]}, workflows._target_cfg(bad))
        self.assertIn("no row name", skip)

    def test_farm_floor_override_only_for_page_upgrades(self):
        from config.validation import validate_workflows
        worker = {"type": "target_upgrade", "name": "x", "page": "workshop",
                  "row_template": "x", "costs": "Tin", "purchases": 1, "farm_floor": 70}
        with self.assertRaises(ValueError):
            validate_workflows({"wf": {"steps": [worker]}})
        bad = dict(self.STEP, farm_floor=0)
        with self.assertRaises(ValueError):
            validate_workflows({"wf": {"steps": [bad]}})


class UpgradesBuyGuardTest(_Base):
    def test_armed_upgrades_target_is_pickaxe_only_on_every_floor(self):
        from types import SimpleNamespace
        from features.policy import buy
        state.target_hold = NAME
        self.assertIsNone(targets._armed_saved())
        self.assertTrue(targets.armed_pickaxe_only())
        self.assertEqual(workflows._eval_condition({"kind": "target_farming"}, {}, True, "false"),
                         (True, False))
        self.assertEqual(workflows._eval_condition({"kind": "target_farming_w2"}, {}, True, "false"),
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


if __name__ == "__main__":
    unittest.main()
