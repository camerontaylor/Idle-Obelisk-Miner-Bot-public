"""Targeted upgrades (features/targets.py) and the floor -> ore map."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import cv2

import config.app_state as state
from features import floor_auto, floors, ore_map, targets, workflows
from tests.frame_helpers import isolate_temp

DATA = Path(__file__).resolve().parents[1] / "tests/data/targets"
TPL = "workflows/targets/workshop_transmuter_bomb_multi_tpl.png"


def _img(name):
    return cv2.imread(str(DATA / name))


def _floor_img(name):
    return cv2.imread(str(DATA.parent / "floors" / name))


class OreMapTest(unittest.TestCase):
    def test_split_rule(self):
        self.assertEqual(ore_map.floor_ores(7), {"Adamant": 0.8, "Runite": 0.2})   # seen in game
        self.assertEqual(ore_map.floor_ores(8), {"Adamant": 0.5, "Runite": 0.5})
        self.assertEqual(ore_map.floor_ores(9), {"Runite": 0.8, "Citrine": 0.2})
        self.assertEqual(ore_map.floor_ores(73), {"Omeletite": 0.8, "Resinite": 0.2})   # World 3 (2026-12-20)
        self.assertEqual(ore_map.floor_ores(84), {"Phalanxite": 0.5, "Guardium": 0.5})
        self.assertEqual(ore_map.floor_ores(103), {})
        self.assertEqual(ore_map.best_floor(["Guardium"]), 84)
        self.assertEqual(ore_map.best_floor(["Omeletite"]), 73)

    def test_zone_floors(self):
        self.assertEqual(ore_map.zone_floors("Space"), (25, 30))
        self.assertEqual(ore_map.zone_floors("virtual"), (19, 24))
        self.assertEqual(ore_map.zone_floors("Stone"), (1, 8))       # added 2026-12-11
        self.assertEqual(ore_map.zone_floors("jungle"), (61, 66))
        self.assertIsNone(ore_map.zone_floors("Moon"))
        # every zone range is three ore pairs that start at a zone boundary
        self.assertEqual(ore_map.floor_ores(25), {"Lunarium": 0.8, "Earth-C-137": 0.2})

    def test_best_floor(self):
        atomic = ["Beepboopium", "Radion-73", "Cranium"]
        self.assertEqual(ore_map.best_floor(atomic), 40)                   # 50/50 of the first two
        self.assertEqual(ore_map.best_floor(["Radion-73", "Cranium"]), 42)
        self.assertEqual(ore_map.best_floor(["Cranium bar"]), 42)          # only 41 (20%) and 42 (50%)
        self.assertEqual(ore_map.best_floor(["Radion-73"]), 41)            # the 80% floor
        self.assertEqual(ore_map.best_floor(["Lapis", "Quartz"]), 44)
        self.assertEqual(ore_map.best_floor(atomic, max_floor=39), 39)     # 40 not reached yet
        self.assertIsNone(ore_map.best_floor(["Unobtainium"]))


class TargetPageTest(unittest.TestCase):
    def setUp(self):
        isolate_temp(self, "targets-page-")

    def test_workshop_row(self):
        row = targets.read_row(_img("workshop_page.png"), TPL, "workshop")
        self.assertIsNotNone(row)
        self.assertEqual(row["met"], [False, False, False])     # 32733/4.96m, 0/3.86m, 0/2.75m
        self.assertFalse(row["lit"])
        self.assertLess(abs(row["buy"][1] - 413), 6)

    def test_research_row(self):
        row = targets.read_row(_img("construct_research.png"),
                               "workflows/targets/research_deepsea_veins_tpl.png", "construct_research")
        self.assertEqual(row["met"], [True, False, False])      # veins 8750/7550 white, bars grey
        self.assertFalse(row["lit"])

    def test_statues_row(self):
        tpl = "workflows/targets/statues_gem_icon_tpl.png"
        row = targets.read_row(_img("construct_statues.png"), tpl, "construct_statues")
        self.assertEqual(row["met"], [True, False, True])      # veins 12470/6892, Obsidian 403k/410m, gems 1338/1300
        self.assertFalse(row["lit"])
        self.assertLess(abs(row["buy"][1] - 1265), 6)
        row = targets.read_row(_img("construct_statues_gems_short.png"), tpl, "construct_statues")
        self.assertEqual(row["met"], [True, False, False])     # gems 1073/1300
        self.assertIsNone(targets.read_row(_img("construct_research.png"), tpl, "construct_statues"))

    def test_jungle_research_row(self):
        # 2026-12-11 19:45: Valley veins 79275/385e3, Macawrock 128e6/2.85e9, Cocore 48.7e6/2.85e9
        row = targets.read_row(_img("research_jungle_veins_unmet.png"),
                               "workflows/targets/research_jungle_veins_tpl.png", "construct_research")
        self.assertIsNotNone(row)
        self.assertEqual(row["met"], [False, False, False])
        self.assertFalse(row["lit"])
        self.assertLess(abs(row["buy"][1] - 550), 6)
        self.assertIsNone(targets.read_row(_img("construct_research.png"),
                                           "workflows/targets/research_jungle_veins_tpl.png", "construct_research"))

    def test_jungle_spawn_rate_row(self):
        # 2026-12-12 14:03 (row 2): gems 4496/800, Rafflenium 1.49e9/2.90e9, Carnivorian 15.3e6/2.90e9
        tpl = "workflows/targets/research_jungle_spawn_rate_tpl.png"
        row = targets.read_row(_img("research_jungle_spawn_rate_unmet.png"), tpl, "construct_research")
        self.assertIsNotNone(row)
        self.assertEqual(row["met"], [True, False, False])
        self.assertFalse(row["lit"])
        self.assertLess(abs(row["buy"][1] - 850), 6)
        for other in ("research_jungle_veins_unmet.png", "construct_research.png"):
            self.assertIsNone(targets.read_row(_img(other), tpl, "construct_research"), other)

    def test_volcano_research_row(self):
        # 2026-12-12 14:03 (row 1): Jungle veins 38/585e3, Infernite 234e6/8.55e9, Blood-Onyx 772e6/8.55e9
        tpl = "workflows/targets/research_volcano_veins_tpl.png"
        row = targets.read_row(_img("research_jungle_spawn_rate_unmet.png"), tpl, "construct_research")
        self.assertIsNotNone(row)
        self.assertEqual(row["met"], [False, False, False])
        self.assertFalse(row["lit"])
        self.assertLess(abs(row["buy"][1] - 550), 6)
        for other in ("research_jungle_veins_unmet.png", "construct_research.png", "research_after_deepsea.png"):
            self.assertIsNone(targets.read_row(_img(other), tpl, "construct_research"), other)

    def test_volcano_step_is_first_in_the_queue_and_farms_jungle_veins(self):
        # Owner 2026-12-19: at the front of the queue, its veins farmed on floor 66.
        from config import config_workflows as cw
        steps = cw._DEFAULT_WORKFLOWS["target_upgrade"]["steps"]
        names = [st["name"] for st in steps if st.get("type") == "target_upgrade"]
        step = next(st for st in steps if st.get("name") == "Unlock Volcano Zone Veins")
        self.assertLess(names.index(step["name"]), names.index("Platinize Statue 9 (Valley)"))
        self.assertEqual(targets.vein_farm_floor(step["veins"]), 66)
        self.assertEqual(targets.parse_costs(step["costs"]), [None, "Infernite", "Blood-Onyx"])

    def test_platinize_row(self):
        # 2026-12-11 19:45: veins 37698/100e3, Tin/Copper/Mithril/Adamant ~1e9 of 6-18e12, gems 893/2500
        tpl = "workflows/targets/statues_gem_icon_tpl.png"
        row = targets.read_row(_img("statues_platinize_1_unmet.png"), tpl, "construct_platinize")
        self.assertIsNotNone(row)
        self.assertEqual(len(row["met"]), 6)
        self.assertEqual(row["met"], [False] * 6)
        self.assertFalse(row["lit"])
        self.assertLess(abs(row["buy"][1] - 665), 6)

    def test_platinize_step_is_buy_only(self):
        from config import config_workflows as cfg_wf
        steps = {st.get("name"): st for st in cfg_wf.WORKFLOWS["target_upgrade"]["steps"]}
        # owner 2026-12-11 "Add it disabled"; 2026-12-13: on, buy only (the star preference farms)
        self.assertIs(steps["Platinize Statue 1 (Stone)"]["farm"], False)
        self.assertFalse(steps["Unlock Jungle Zone Veins"].get("_disabled"))     # owner 2026-12-12: floor 65 done
        self.assertEqual(targets.parse_costs(steps["Platinize Statue 1 (Stone)"]["costs"]),
                         [None, "Tin", "Copper", "Mithril", "Adamant", None])

    def test_restore_skips_a_disabled_step(self):
        # 2026-12-11: the Jungle step was switched off while armed; a restart must not
        # restore its floor hold (now with the Platinize step, which is buy-only and
        # never holds).
        data = {"_armed": "Platinize Statue 1 (Stone)", "_farm_floor": 8}
        with mock.patch.object(targets, "_load", return_value=data), \
                mock.patch.object(targets, "_set_armed_saved") as cleared:
            state.target_floor = None
            state.target_hold = ""
            targets.restore_after_restart()
            self.assertIsNone(state.target_floor)
            cleared.assert_called_once_with(None)

    def test_armed_buy_button(self):
        armed, lit = _img("construct_statues_armed.png"), _img("construct_statues_lit.png")
        self.assertTrue(targets.buy_armed(armed, 708, 1265))
        self.assertFalse(targets.buy_lit(armed, 708, 1265))       # orange is not "still lit"
        self.assertTrue(targets.buy_lit(lit, 708, 1265))
        self.assertFalse(targets.buy_armed(lit, 708, 1265))
        self.assertFalse(targets.buy_armed(_img("construct_statues.png"), 708, 1265))   # dark

    def test_two_tap_buy(self):
        lit, armed = _img("construct_statues_lit.png"), _img("construct_statues_armed.png")
        frames = iter([armed, _img("construct_statues.png")])   # after tap 1 (armed), after tap 2 (new costs, dark)
        taps = []
        with mock.patch.object(targets, "_open_page", return_value=lit), \
                mock.patch.object(targets, "_close_page"), mock.patch.object(targets, "_save_crop"), \
                mock.patch.object(targets, "_add_bought", return_value=1):
            r = targets.check_page(lambda: next(frames), lambda *a: taps.append(a), lambda s: None, lambda m: None,
                                   {"page": "construct_statues", "name": "g", "purchases": 1,
                                    "row_template": "workflows/targets/statues_gem_icon_tpl.png"})
        self.assertEqual(r[0], "bought")
        self.assertEqual(len(taps), 2)

    def test_unreadable_frame_does_not_end_the_purchase_poll(self):
        """Review P3-c on PR #72: the 1.0 s purchase poll may only end early on a
        positive read of the new state. A blank frame (a dialog, a transition)
        must keep it waiting, as the old fixed wait did, instead of counting the
        purchase from the next sample."""
        lit, dark = _img("construct_statues_lit.png"), _img("construct_statues.png")
        blank = _img("main_menu.png")                  # no statue row on it
        row = {"cy": 665, "lit": True, "buy": (708, 1265)}
        after_row = {"cy": 665, "lit": False, "buy": (708, 1265)}

        def _read(img, _tpl, _page, _dy=0):
            if img is lit:
                return row
            if img is dark:
                return after_row
            return None                                # the transient frame

        frames = iter([blank, dark, dark])
        captures = []

        def screen():
            f = next(frames)
            captures.append("blank" if f is blank else "dark")
            return f

        with mock.patch.object(targets, "read_row", side_effect=_read), \
                mock.patch.object(targets, "_open_page", return_value=lit), \
                mock.patch.object(targets, "_close_page"), mock.patch.object(targets, "_save_crop"), \
                mock.patch.object(targets, "buy_armed", return_value=False), \
                mock.patch.object(targets, "_add_bought", return_value=1):
            r = targets.check_page(screen, lambda *a: None, lambda s: None, lambda m: None,
                                   {"page": "construct_statues", "name": "g", "purchases": 1,
                                    "row_template": "workflows/targets/statues_gem_icon_tpl.png"})
        self.assertEqual(captures, ["blank", "dark"])     # the blank frame did not end the wait
        self.assertEqual(r[0], "bought")

    def test_a_gone_row_needs_a_later_frame_before_it_counts_as_bought(self):
        """Review 2026-12-14: a transient unreadable row (a dialog, a transition)
        was counted as a purchase. Only a row that a later fresh frame still
        cannot see counts."""
        import itertools
        lit, blank = _img("workshop_page.png"), _img("main_menu.png")
        row = {"cy": 665, "lit": True, "buy": (708, 1265)}

        def _read(img, _tpl, _page, _dy=0):
            return row if img is lit else None

        def check(frames):
            bought = mock.Mock(return_value=1)
            with mock.patch.object(targets, "read_row", side_effect=_read), \
                    mock.patch.object(targets, "_open_page", return_value=lit), \
                    mock.patch.object(targets, "_close_page"), mock.patch.object(targets, "_save_crop"), \
                    mock.patch.object(targets, "buy_armed", return_value=False), \
                    mock.patch.object(targets, "_add_bought", bought):
                r = targets.check_page(lambda: next(frames, None), lambda *a: None, lambda s: None,
                                       lambda m: None,
                                       {"page": "workshop", "name": "g", "purchases": 1,
                                        "row_template": TPL})
            return r[0], bought.call_count

        # The row is back on the frame read after the poll: no purchase.
        self.assertEqual(check(itertools.chain(itertools.repeat(blank, 11), [lit])),
                         ("Buy tapped, no visible change", 0))
        # Still gone on that frame: the purchase counts, as before.
        self.assertEqual(check(itertools.repeat(blank, 14)), ("bought", 1))
        # No frame to confirm it with: not counted (never a purchase on a guess).
        self.assertEqual(check(itertools.chain(itertools.repeat(blank, 11), [None])),
                         ("Buy tapped, no frame to confirm the row is gone", 0))

    def test_lit_buy(self):
        pickaxe = cv2.imread(str(DATA.parent / "smart_craft/upgrades_pickaxe_free.png"))
        self.assertTrue(targets.buy_lit(pickaxe, 752, 400))
        self.assertFalse(targets.buy_lit(_img("workshop_page.png"), 770, 413))

    def test_construct_tile(self):
        gray = cv2.cvtColor(_img("main_menu.png"), cv2.COLOR_BGR2GRAY)
        self.assertTrue(floors._found(gray, targets.TILES["construct_research"], targets.TILE_ROI, 0.85)["found"])
        self.assertTrue(floors._found(gray, targets.TILES["workshop"], targets.TILE_ROI, 0.85)["found"])

    def test_panel_current_floor(self):
        self.assertEqual(floors.panel_current_floor(_img("floor_panel_on_29.png")), 29)
        self.assertEqual(floors.panel_current_floor(_img("floor_panel_on_9.png")), 9)

    def test_panel_world(self):
        self.assertEqual(floors.panel_world(_img("floor_panel_on_29.png")), 1)
        self.assertEqual(floors.panel_world(_floor_img("floor_panel_world2_current_44.png")), 2)
        self.assertEqual(floors.panel_world(_floor_img("floor_panel_world2_locked.png")), 2)
        self.assertIsNone(floors.panel_world(_img("main_menu.png")))

    def test_parse_costs(self):
        self.assertEqual(targets.parse_costs("-, Lapis,Quartz"), [None, "Lapis", "Quartz"])


class MoveToWorldTests(unittest.TestCase):
    """move_to waits for the *requested* world tab (review 2026-12-14): on the
    switch the other world's floor buttons are still drawn, and reading them
    reported the wrong current floor."""

    def run_move(self, floor, frames):
        shots = iter(frames)
        taps = []
        with mock.patch.object(floors, "_open_panel", return_value=frames[0]), \
                mock.patch.object(floors, "_note_panel"), mock.patch.object(floors, "_note_move"):
            result = targets.move_to(lambda: next(shots, None), lambda *xy: taps.append(xy),
                                     lambda _s: None, floor)
        return result, taps

    def test_world2_move_ignores_the_world1_buttons_still_drawn(self):
        world1, world2 = _floor_img("floor_panel_world1_floors_1_17.png"), _floor_img("floor_panel_world2_current_44.png")
        mine = _floor_img("mine_deepest_floor.png")
        result, taps = self.run_move(44, [world1, world1, world2, mine, mine])
        self.assertEqual(result, "on floor 44")          # already there: no floor tap
        self.assertIn(floors.PANEL_CLOSE, taps)

    def test_world1_move_waits_for_its_own_tab(self):
        world2, world1 = _floor_img("floor_panel_world2_current_44.png"), _img("floor_panel_on_29.png")
        mine = _floor_img("mine_deepest_floor.png")
        result, taps = self.run_move(29, [world2, world2, world1, mine, mine])
        self.assertEqual(result, "on floor 29")
        self.assertIn(floors.PANEL_CLOSE, taps)

    def test_a_world3_move_taps_the_world3_tab_and_its_local_button(self):
        # 2026-12-20: World 3 is floors 73-102 on the third tab (button 1 = 73)
        world3 = _floor_img("floor_panel_world3_73_74.png")
        mine = _floor_img("mine_deepest_floor.png")
        result, taps = self.run_move(73, [world3] * 3 + [mine] * 3)
        self.assertEqual(result, "moved to floor 73 (was None)")
        self.assertIn(floors.WORLD3_TAB, taps)
        self.assertIn(floors.floor_button(1), taps)

    def test_world3_panel_reads(self):
        world3 = _floor_img("floor_panel_world3_73_74.png")
        world2 = _floor_img("floor_panel_world2_current_55_w3_open.png")
        self.assertEqual(floors.panel_world(world3), 3)
        self.assertEqual(floors.panel_max_floor(world3), 74)      # was 86 ("42 per world")
        self.assertIsNone(floors.panel_current_floor(world3))     # the miner is on 55
        self.assertEqual((floors.panel_world(world2), floors.panel_current_floor(world2),
                          floors.panel_max_floor(world2)), (2, 55, 72))
        self.assertEqual([floors.tab_open(world2, w) for w in (1, 2, 3, 4)], [True, True, True, False])

    def test_the_deepest_floor_read_follows_a_full_tab_to_the_next_world(self):
        world2 = _floor_img("floor_panel_world2_current_55_w3_open.png")
        world3 = _floor_img("floor_panel_world3_73_74.png")
        mine = _floor_img("mine_deepest_floor.png")
        shots = iter([world3, world3, mine, mine, mine])
        taps = []
        old = floors._max_floor
        try:
            floors._max_floor = None
            with mock.patch.object(floors, "_open_panel", return_value=world2), \
                    mock.patch.object(floors, "_note_panel"), \
                    mock.patch.object(floors, "close_floor_select"):
                value = floors._read_max_floor(lambda: next(shots, None), lambda *xy: taps.append(xy),
                                               lambda _s: None)
            self.assertEqual(value, 74)
            self.assertEqual(floors._max_floor, 74)
            self.assertIn(floors.WORLD3_TAB, taps)
        finally:
            floors._max_floor = old

    def test_the_sign_read_waits_for_its_own_tab(self):
        # owner 2026-12-20: "Star chasing might be confused with w3 tab": the
        # panel opens on World 3; a tab switch that does not show is no read
        world3 = _floor_img("floor_panel_world3_73_74.png")
        world2 = _floor_img("floor_panel_world2_current_55_w3_open.png")
        taps = []
        self.assertIsNone(floors._show_tab(lambda: world3, lambda *xy: taps.append(xy), lambda _s: None, 1))
        self.assertEqual(taps, [floors.WORLD1_TAB, floors.WORLD1_TAB])     # one more tap, then give up
        self.assertIs(floors._show_tab(lambda: world2, lambda *xy: None, lambda _s: None, 2), world2)
        old = (floors._sign_floors, floors._max_floor)
        try:
            floors._sign_floors, floors._max_floor = (47, 53), 75
            with mock.patch.object(floors, "_open_panel", return_value=world3), \
                    mock.patch.object(floors, "_note_panel"):
                out = floors._read_sign_panel(lambda: world3, lambda *xy: None, lambda _s: None)
            self.assertEqual(out, (None, 1))
            self.assertEqual(floors._sign_floors, (47, 53))      # the remembered list stays
        finally:
            floors._sign_floors, floors._max_floor = old

    def test_a_locked_target_world_keeps_the_old_wait(self):
        # A locked world draws no floor buttons: the poll runs to the old 0.8 s
        # and the move continues as before (read only, never fails).
        locked = _floor_img("floor_panel_world2_locked.png")
        mine = _floor_img("mine_deepest_floor.png")
        result, taps = self.run_move(50, [locked] * 3 + [mine] * 3)
        self.assertEqual(result, "moved to floor 50 (was None)")
        self.assertIn(floors.floor_button(50 - floors.WORLD1_LAST), taps)


class PickaxeOnlyBuyingTest(unittest.TestCase):
    """CodeRabbit PR #122: in World 3 the Upgrade Pickaxe row costs the world's
    first bar (Omeletite), so pickaxe-only buying would spend an armed World 3
    target's bar; it stays for targets paying a World 1/2 bar."""

    def check(self, step):
        with mock.patch.object(targets, "armed_name", return_value=step["name"]), \
                mock.patch.object(targets, "_target_step", return_value=step):
            return targets.armed_pickaxe_only()

    def test_world3_bar_targets_buy_no_pickaxe(self):
        self.assertFalse(self.check({"name": "W3", "page": "upgrades", "costs": "Omeletite"}))
        self.assertTrue(self.check({"name": "W2", "page": "upgrades", "costs": "Pinnaclite"}))
        self.assertFalse(self.check({"name": "Shop", "page": "workshop", "costs": "Lapis,Quartz,Glacialite"}))


class TargetFlowTest(unittest.TestCase):
    CFG = {"name": "t", "page": "workshop", "row_template": TPL, "costs": ["Beepboopium", "Radion-73", "Cranium"],
           "purchases": 1, "min_charges": 1200, "check_every_s": 300}

    def setUp(self):
        isolate_temp(self, "targets-flow-")
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(targets, "_PROGRESS", Path(self.tmp.name) / "targets.json")
        self.patch.start()
        targets.release()
        targets._charges.clear()
        targets._blocked_until.clear()
        targets._vein_farm.clear()
        targets._gems_wait.clear()
        targets._buy_only_next.clear()
        floors.reset_after_prestige()
        # These flows arm names ("t", "gild") that no loaded workflow has; a
        # saved arm with no step counts as gone (2026-12-17), so give each
        # unknown name a stand-in step here.
        real_find = targets._find_target_step
        self.steps = mock.patch.object(
            targets, "_find_target_step",
            side_effect=lambda name: real_find(name) or {"type": "target_upgrade", "name": name,
                                                         "page": "workshop", "purchases": 1})
        self.steps.start()

    def tearDown(self):
        self.steps.stop()
        self.patch.stop()
        self.tmp.cleanup()
        targets.release()
        targets._charges.clear()
        floors.reset_after_prestige()

    def test_waits_for_charges(self):
        mine = _img("mine_bombs_1029.png")
        targets._charges.update({"plenty": 100, "transmuter": 200})
        def read(_im):
            targets._charges.update({"plenty": 100, "transmuter": 200})
        with mock.patch.object(targets, "_read_charges", side_effect=read):
            r = targets.tick(lambda: mine, lambda *a: None, lambda s: None, lambda m: None, self.CFG)
        self.assertIn("waiting for bomb charges (300/1200)", r)
        self.assertEqual(getattr(state, "target_hold", ""), "")

    def test_an_unread_count_is_not_zero(self):
        # 2026-12-04: Plenty's animated icon covered its first digit; the
        # gate counted only the Transmuter (984/1700 with 2225 in the bank).
        mine = _img("mine_bombs_1029.png")
        reads = []

        def read(_img):
            reads.append(1)
            if len(reads) >= 3:                      # readable on the third frame
                targets._charges.update({"plenty": 1029})
            targets._charges.setdefault("transmuter", 200)

        page = {"met": [False, False, False], "lit": False, "cy": 371, "buy": (770, 413)}
        with mock.patch.object(targets, "_read_charges", side_effect=read), \
                mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)):
            r = targets.tick(lambda: mine, lambda *a: None, lambda s: None, lambda m: None, self.CFG)
        self.assertEqual(len(reads), 3)
        self.assertTrue(targets._armed, r)            # 1229 >= 1200 once both are read: armed
        targets.release()
        targets._charges.clear()
        with mock.patch.object(targets, "_read_charges",
                               side_effect=lambda _i: targets._charges.setdefault("transmuter", 2000)):
            r = targets.tick(lambda: mine, lambda *a: None, lambda s: None, lambda m: None, self.CFG)
        self.assertIn("not read yet: plenty", r)
        self.assertEqual(getattr(state, "target_hold", ""), "")

    def test_reads_bank_from_bomb_panel(self):
        targets._read_charges(_img("mine_bombs_1029.png"))
        self.assertEqual(targets._charges, {"plenty": 1029, "transmuter": 1029})

    def test_armed_climbs_then_farms(self):
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        mine = _img("mine_bombs_1029.png")
        page = {"met": [False, False, False], "lit": False, "cy": 371, "buy": (770, 413)}
        logs, moves = [], []
        with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)), \
                mock.patch.object(targets, "move_to", side_effect=lambda s, t, sl, f: moves.append(f) or f"moved to floor {f}"):
            floors._max_floor = 31
            r = targets.tick(lambda: mine, lambda *a: None, lambda s: None, logs.append, self.CFG)
            self.assertIn("climbing", r)
            self.assertEqual(state.target_hold, "t")                 # prestige held already
            self.assertIsNone(state.target_floor)                    # floor Auto still climbs
            self.assertEqual(workflows._eval_condition({"kind": "target_farming"}, {}, True, "false"), (False, False))
            floors._max_floor = 42
            r = targets.tick(lambda: mine, lambda *a: None, lambda s: None, logs.append, self.CFG)
        # Owner 2026-12-19: the LAST missing cost (Cranium) is farmed, not the
        # floor with the most unmet bars (40).
        self.assertIn("floor 42 for ['Cranium']", r)
        self.assertEqual(moves, [])                              # the floor actuator moves
        self.assertEqual(state.target_floor, 42)
        self.assertEqual(floor_auto._blocked(), "holding the floor for target_farm")
        self.assertEqual(workflows._eval_condition({"kind": "floor_free"}, {}, True, "false"), (False, False))
        self.assertEqual(workflows._eval_condition({"kind": "target_active"}, {}, True, "false"), (True, False))
        self.assertEqual(workflows._eval_condition({"kind": "target_farming"}, {}, True, "false"), (True, False))
        self.assertEqual(workflows._eval_condition({"kind": "target_farming_w2"}, {}, True, "false"), (False, False))  # floor 42: Buy All
        self.assertEqual(workflows._eval_condition({"kind": "target_collecting"}, {}, True, "false"), (True, False))  # no buying

    def test_next_floor_when_a_cost_is_met(self):
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        mine = _img("mine_bombs_1029.png")
        floors._max_floor = 42
        page = {"met": [True, False, False], "lit": False, "cy": 371, "buy": (770, 413)}
        with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)), \
                mock.patch.object(targets, "move_to", return_value="moved to floor 42"):
            targets.tick(lambda: mine, lambda *a: None, lambda s: None, lambda m: None, self.CFG)
        self.assertEqual(state.target_floor, 42)

    def test_climbs_when_the_farm_floor_is_not_reached(self):
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        floors._max_floor = 40
        page = {"met": [True, False, False], "lit": False, "cy": 371, "buy": (770, 413)}
        with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)):
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None, lambda m: None, self.CFG)
        self.assertIn("climbing", r)
        self.assertIsNone(state.target_floor)

    def test_failed_page_check_releases(self):
        """21:48: a missed row kept the target armed; it farmed and held the floor."""
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        logs = []
        with mock.patch.object(targets, "check_page", return_value=("row not found on the page", None, False)):
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None, logs.append, self.CFG)
        self.assertEqual(r, "row not found on the page")
        self.assertFalse(targets.holding_prestige())
        self.assertEqual(getattr(state, "target_hold", ""), "")
        self.assertIsNone(state.target_floor)
        with mock.patch.object(targets, "check_page") as check:
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None, logs.append, self.CFG)
        check.assert_not_called()
        self.assertIn("next look in", r)
        # World 3 hides the World 2 gild row: back off 30 min, not check_every_s.
        left = targets._blocked_until[self.CFG["name"]] - __import__("time").time()
        self.assertGreater(left, targets.MISSING_ROW_BACKOFF_S - 5)

    def test_gems_short_ok_farms_the_bars_while_only_gems_are_short(self):
        """Owner 2026-12-19 (Platinize 9, Tin): `gems_short_ok` keeps farming the
        short bars while the gem box (the last cost) is short; a short vein box
        still waits."""
        cfg = dict(self.CFG, costs=[None, "Tin", "Frostbite", "Icebloom", "Pinguinus", None],
                   page="construct_platinize", gems_short_ok=True)
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        page = {"met": [True, False, True, True, False, False], "lit": False, "cy": 469, "buy": (708, 395)}
        with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)), \
                mock.patch.object(floors, "_max_floor", 72):
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None,
                             lambda m: None, cfg)
        self.assertNotIn("non-bar cost", r)
        self.assertTrue(targets.holding_prestige())
        # the last missing resource (owner 2026-12-19): Pinguinus before Tin
        self.assertEqual(state.target_floor, ore_map.best_floor(["Pinguinus"]))
        targets.release()
        page = dict(page, met=[False, False, True, True, False, False])     # veins short too
        with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)), \
                mock.patch.object(targets, "vein_farm_floor", return_value=None):
            targets._blocked_until.clear()
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None,
                             lambda m: None, cfg)
        self.assertIn("non-bar cost", r)
        targets._blocked_until.clear()

    def test_only_gems_short_releases_for_the_next_target(self):
        """Owner 2026-12-19: Volcano Vein Spawn Rate 2x had Cyrogem and
        Pinnaclite met (1.2e10/8.75e9) with gems short, and kept farming
        Pinnaclite on floor 72. Only gems short: the hold is freed, the step
        only looks to buy, and later steps are not queued behind it."""
        cfg = dict(self.CFG, name="spawn", costs=[None, "Cyrogem", "Pinnaclite"],
                   page="construct_research", gems_short_ok=True)
        targets._charges.update({"plenty": 7000, "transmuter": 7000})
        logs = []
        page = {"met": [None, True, True], "lit": False, "cy": 469, "buy": (770, 550)}   # gems unknown (data)
        with mock.patch.object(targets, "check_page", return_value=("short by the data", page, False)), \
                mock.patch.object(floors, "target_yield", return_value=""), \
                mock.patch.object(floors, "_max_floor", 72):
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None,
                             logs.append, cfg)
        self.assertIn("waiting for gems", r)
        self.assertFalse(targets.holding_prestige())
        self.assertIsNone(getattr(state, "target_floor", None))
        self.assertEqual(targets.armed_name(), "")
        self.assertTrue(targets.waiting_gems("spawn"))
        self.assertTrue(targets.waiting_nonbar("spawn"))      # later steps go ahead
        self.assertTrue(any("only gems short" in m for m in logs), logs)
        self.assertIn("buy only", targets.idle_reason(cfg))

        # The next look is buy-only: no arm, even with another target armed.
        targets._buy_only_next.clear()
        look = mock.Mock(return_value=("not affordable yet", dict(page, met=[False, True, True]), False))
        with mock.patch.object(targets, "check_page", look), \
                mock.patch.object(targets, "_data_check", return_value=None):
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None,
                             logs.append, cfg)
        self.assertIn("waiting for gems", r)
        look.assert_called_once()
        self.assertFalse(targets._armed)
        self.assertTrue(targets.waiting_gems("spawn"))

        # A bar spent meanwhile: the wait ends and the step arms as usual.
        targets._buy_only_next.clear()
        with mock.patch.object(targets, "check_page",
                               return_value=("not affordable yet", dict(page, met=[False, True, False]), False)), \
                mock.patch.object(targets, "_data_check", return_value=None):
            targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None,
                         logs.append, cfg)
        self.assertFalse(targets.waiting_gems("spawn"))
        self.assertFalse(targets._armed)

    def test_gems_wait_step_is_not_queued_behind_an_armed_target(self):
        from features import workflows
        spawn = {"type": "target_upgrade", "name": "spawn", "page": "construct_research",
                 "row_template": TPL, "costs": "-,Cyrogem,Pinnaclite", "gems_short_ok": True}
        mon = {"type": "target_upgrade", "name": "mon", "page": "construct_monuments",
               "row_template": TPL, "costs": "-,-,-,-", "veins": "Valley,Jungle,Volcano", "gems_short_ok": True}
        wf = {"steps": [spawn, mon]}
        with mock.patch.object(targets, "armed_name", return_value="mon"):
            self.assertIn("queued behind mon", workflows._target_skip(spawn, wf, workflows._target_cfg(spawn)))
            targets._gems_wait.add("spawn")
            self.assertEqual(workflows._target_skip(spawn, wf, workflows._target_cfg(spawn)), "")
        # and the next target is not queued behind the gem-waiting one
        self.assertEqual(workflows._target_skip(mon, wf, workflows._target_cfg(mon)), "")

    def test_non_bar_cost_short_releases(self):
        cfg = dict(self.CFG, costs=[None, "Lapis", "Quartz"], page="construct_research")
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        page = {"met": [False, False, False], "lit": False, "cy": 469, "buy": (770, 550)}
        with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)):
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None, lambda m: None, cfg)
        self.assertIn("non-bar cost", r)
        self.assertFalse(targets.holding_prestige())
        # 2026-12-04: no re-arm (and no Construct page) on the next tick
        logs = []
        with mock.patch.object(targets, "check_page") as check:
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None, logs.append, cfg)
        check.assert_not_called()
        self.assertIn("next look in", r)
        self.assertFalse([m for m in logs if "armed" in m])
        self.assertFalse(targets.holding_prestige())
        targets._blocked_until.clear()

    def test_short_veins_prefer_their_zone(self):
        # Owner 2026-12-04 23:10: a gild short of Space veins prefers the Space star floors.
        cfg = dict(self.CFG, costs=[None, "Meteorite", None], page="construct_statues", veins="Space")
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        tick = lambda met: targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None,
                                        lambda m: None, cfg)
        try:
            page = {"met": [False, False, True], "lit": False, "cy": 469, "buy": (708, 400)}
            with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)):
                tick(page)
            self.assertEqual(targets.vein_prefer(), (25, 30))
            self.assertEqual(targets.vein_short_zone(), "Space")
            # Veins met (gems short): no vein preference any more.
            targets._blocked_until.clear()
            targets._last_check = 0.0
            page = {"met": [True, False, False], "lit": False, "cy": 469, "buy": (708, 400)}
            with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)):
                tick(page)
            self.assertIsNone(targets.vein_prefer())
        finally:
            targets._vein_short.clear()
            targets._blocked_until.clear()

    def test_short_veins_are_farmed_on_the_zones_last_floor(self):
        # Owner 2026-12-07: Gild 8 short of Virtual veins (and gems), VR-Tin met:
        # hold prestige and farm the veins on floor 24 (Virtual 19-24).
        cfg = dict(self.CFG, name="g8", costs=[None, "VR-Tin", None], page="construct_statues", veins="Virtual")
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        page = {"met": [False, True, False], "lit": False, "cy": 469, "buy": (708, 400)}
        floors._max_floor = 72
        moves, logs = [], []
        try:
            with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)), \
                    mock.patch.object(targets, "move_to",
                                      side_effect=lambda s_, t, sl, f: moves.append(f) or f"moved to floor {f}"):
                targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s_: None, logs.append, cfg)
            self.assertEqual(moves, [])                          # the floor actuator moves
            self.assertEqual(state.target_floor, 24)
            self.assertEqual(state.target_veins, "Virtual")
            self.assertTrue(targets.holding_prestige())
            self.assertTrue(any("Virtual veins" in m for m in logs))
            # The Plenty/Transmuter bank does not gate a target farming its veins.
            targets.release()
            targets._armed = False
            targets._charges.update({"plenty": 10, "transmuter": 10})
            with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)), \
                    mock.patch.object(targets, "move_to", return_value="on floor 24"):
                r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s_: None, logs.append, cfg)
            self.assertNotIn("waiting for bomb charges", r)
            # Veins met, gems still short: released, prestige free.
            targets._last_check = 0.0
            page = {"met": [True, True, False], "lit": False, "cy": 469, "buy": (708, 400)}
            with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)):
                r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s_: None, logs.append, cfg)
            self.assertIn("non-bar cost", r)
            self.assertFalse(targets.holding_prestige())
            self.assertEqual(state.target_veins, "")
        finally:
            targets._vein_short.clear()
            targets._blocked_until.clear()

    def test_bars_are_farmed_before_the_veins(self):
        cfg = dict(self.CFG, name="g8", costs=[None, "VR-Tin", None], page="construct_statues", veins="Virtual")
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        page = {"met": [False, False, True], "lit": False, "cy": 469, "buy": (708, 400)}
        floors._max_floor = 72
        try:
            with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)), \
                    mock.patch.object(targets, "move_to", return_value="moved to floor 19"):
                targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s_: None, lambda m: None, cfg)
            self.assertEqual(state.target_floor, ore_map.best_floor(["VR-Tin"]))
            self.assertEqual(state.target_veins, "")
        finally:
            targets._vein_short.clear()

    def test_bought_releases_and_stays_done(self):
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        state.target_hold = "t"
        page = {"met": [True, True, True], "lit": True, "cy": 371, "buy": (770, 413)}

        def fake_check(*a):
            targets._add_bought("t")
            return "bought", page, True
        with mock.patch.object(targets, "check_page", side_effect=fake_check):
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None, lambda m: None, self.CFG)
        self.assertIn("done", r)
        self.assertFalse(targets.holding_prestige())
        r = targets.tick(None, None, None, lambda m: None, self.CFG)
        self.assertIn("done", r)

    def test_armed_survives_a_restart(self):
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        floors._max_floor = 30
        page = {"met": [False, False, False], "lit": False, "cy": 371, "buy": (770, 413)}
        with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)):
            targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None, lambda m: None, self.CFG)
            targets._armed = False            # a restart forgets the module state
            state.target_hold = ""
            targets._charges.clear()
            targets._charges.update({"plenty": 10, "transmuter": 10})   # bank spent
            with mock.patch.object(targets, "_read_charges"):
                r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None, lambda m: None, self.CFG)
        self.assertIn("climbing", r)
        self.assertTrue(targets.holding_prestige())

    def test_done_target_keeps_the_next_targets_hold(self):
        targets._add_bought("first")
        state.target_hold = "second"
        r = targets.tick(None, None, None, lambda m: None, dict(self.CFG, name="first"))
        self.assertIn("done", r)
        self.assertEqual(state.target_hold, "second")

    def test_steps_run_in_order(self):
        first = {"type": "target_upgrade", "name": "first", "page": "workshop", "row_template": "x", "purchases": 1}
        second = {"type": "target_upgrade", "name": "second", "page": "workshop", "row_template": "x", "purchases": 1}
        wf = {"steps": [first, second]}
        with mock.patch.object(targets, "tick", return_value="ticked") as tick:
            workflows._step_target_upgrade(second, wf)
            tick.assert_not_called()                          # queued behind "first"
            targets._add_bought("first")
            workflows._step_target_upgrade(second, wf)
            tick.assert_called_once()

    def test_step_passes_its_vein_zone(self):
        step = {"type": "target_upgrade", "name": "g8", "page": "construct_statues", "row_template": "x",
                "purchases": 1, "veins": "Virtual"}
        with mock.patch.object(targets, "tick", return_value="ticked") as tick, \
                mock.patch.object(workflows, "_game_io", return_value=(None, None, None)):
            workflows._step_target_upgrade(step, {"steps": [step]})
        self.assertEqual(tick.call_args[0][4]["veins"], "Virtual")

    def test_a_step_waiting_for_gems_does_not_block_the_next(self):
        # 2026-12-04: the Gild waited for gems/veins and stalled the queue.
        gild = {"type": "target_upgrade", "name": "gild", "page": "construct_statues", "row_template": "x", "purchases": 1}
        beach = {"type": "target_upgrade", "name": "beach", "page": "construct_research", "row_template": "x", "purchases": 1}
        wf = {"steps": [gild, beach]}
        targets._blocked_until["gild"] = __import__("time").time() + 300
        with mock.patch.object(targets, "tick", return_value="ticked") as tick:
            workflows._step_target_upgrade(beach, wf)
            tick.assert_called_once()                         # gild only waits for gems
            # beach armed: the gild's block runs out but it waits behind the armed target
            targets._blocked_until.clear()
            state.target_hold = "beach"
            tick.reset_mock()
            workflows._step_target_upgrade(gild, wf)
            tick.assert_not_called()
            workflows._step_target_upgrade(beach, wf)         # the armed one keeps ticking
            tick.assert_called_once()
        state.target_hold = ""

    def test_statue_steps_wait_in_order_even_for_veins(self):
        # The Statues page shows only the next gild: a later gild step must not
        # buy it under its own name while the earlier one waits for veins.
        g6 = {"type": "target_upgrade", "name": "g6", "page": "construct_statues", "row_template": "x", "purchases": 1}
        g7 = {"type": "target_upgrade", "name": "g7", "page": "construct_statues", "row_template": "x", "purchases": 1}
        wf = {"steps": [g6, g7]}
        targets._blocked_until["g6"] = __import__("time").time() + 300
        with mock.patch.object(targets, "tick", return_value="ticked") as tick:
            workflows._step_target_upgrade(g7, wf)
            tick.assert_not_called()
            targets._add_bought("g6")
            workflows._step_target_upgrade(g7, wf)
            tick.assert_called_once()
        targets._blocked_until.clear()

    def test_gild_queue_bars_have_farm_floors(self):
        from config import config_workflows as cfg_wf
        gilds = [s for s in cfg_wf.WORKFLOWS["target_upgrade"]["steps"] if s["name"].startswith("Gild Statue ")]
        self.assertGreaterEqual(len(gilds), 4)
        for st in gilds:
            bars = [c for c in targets.parse_costs(st["costs"]) if c]
            self.assertIsNotNone(ore_map.best_floor(bars), st["name"])

    def test_bomb_count_condition(self):
        mine = _img("mine_bombs_1029.png")                       # panel open: Basic 169, Chain 82
        with mock.patch.object(workflows, "get_screen", return_value=(mine, None, None)):
            ev = lambda c: workflows._eval_condition(c, {}, True, "false")[0]
            self.assertTrue(ev({"kind": "bomb_count_gt", "bomb": "basic", "value": 100}))
            self.assertFalse(ev({"kind": "bomb_count_gt", "bomb": "basic", "value": 700}))
            self.assertFalse(ev({"kind": "bomb_count_gt", "bomb": "chain", "value": 700}))
            self.assertFalse(ev({"kind": "bomb_count_gt", "bomb": "nope", "value": 1}))

    def test_prestige_held_right_after_a_restart(self):
        targets._set_armed_saved("gild")
        state.target_hold = ""                                   # target step has not run yet
        wfd = {"t": {"steps": [{"type": "target_upgrade", "name": "gild"}]}}
        with mock.patch.object(workflows.cfg_wf, "WORKFLOWS", wfd), \
                mock.patch.object(state, "workflows", {"t": {"enabled": True}}, create=True):
            workflows._last_click_template_missed = False
            workflows._step_prestige_check({}, {})
            self.assertTrue(workflows._last_click_template_missed)
        with mock.patch.object(workflows.cfg_wf, "WORKFLOWS", wfd), \
                mock.patch.object(state, "workflows", {"t": {"enabled": False}}, create=True):
            self.assertEqual(workflows._saved_target_enabled(), "")   # workflow off: prestige free

    def test_floor_hold_restored_after_a_restart(self):
        targets._set_armed_saved("t")
        targets._set_saved("_farm_floor", 17)
        state.target_hold, state.target_floor = "", None        # fresh process
        state.floor_claim_hold, state.floor_claim_activity = False, ""
        floor_auto._target_restored = False
        self.assertEqual(floor_auto._blocked(), "")             # a pure read (audit B7)
        floor_auto.restore_target_once()                         # the first floor tick
        self.assertEqual(floor_auto._blocked(), "holding the floor for target_farm")
        self.assertEqual(state.target_hold, "t")
        targets.reset_after_prestige()                           # a prestige: floors must be reached again
        state.target_floor = None
        self.assertEqual(floor_auto._blocked(), "")
        floor_auto._target_restored = False

    def _star_step(self, seen):
        """One `workflows._step_star_floor` pass: the game I/O and the arbiter
        journal are mocked, and the claim handed to the floor actuator is
        collected into `seen`."""
        from tests.test_policy_activities import make as make_beliefs
        with mock.patch("features.beliefs.snapshot",
                        side_effect=lambda *a, **k: make_beliefs(
                            floor=17, target_floor=getattr(state, "target_floor", None),
                            target_hold=getattr(state, "target_hold", ""))), \
                mock.patch.object(workflows, "_game_io", return_value=(None, None, None)), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch("features.arbiter.shadow_star"), \
                mock.patch("features.actuators.floor.reconcile",
                           side_effect=lambda claim, *a, **k: seen.append(claim) or "ok"):
            return workflows._step_star_floor({"type": "star_floor"}, {})

    def test_a_restore_blocked_by_another_claim_is_retried(self):
        """CodeRabbit review 2026-12-13: the one-time latch was taken before
        `targets.restore_after_restart()` ran, and that function publishes
        nothing while another activity's claim owns the floor, so a restart
        with a live star/delve claim lost the saved target hold until the
        target step's own tick (the floor guard saw no hold and could switch
        Auto on). A skipped restore now stays pending, and the next star step
        publishes the hold once the other claim has ended."""
        import time
        saved = (floor_auto._started_ts, floor_auto._target_restored,
                 getattr(state, "policy_claims", None),
                 getattr(state, "floor_claim_published", None))
        targets._set_armed_saved("t")
        targets._set_saved("_farm_floor", 17)
        state.target_hold, state.target_floor = "", None          # fresh process
        state.floor_claim = {"activity": "delve", "floor": 21,
                             "expires": None, "why": "test claim"}
        state.floor_claim_activity, state.floor_claim_hold = "delve", True
        state.floor_claim_published = False
        state.policy_claims = {}
        floor_auto._started_ts = time.time()
        floor_auto._target_restored = False
        seen = []
        try:
            # Boot: the delve claim owns the floor, so nothing is published and
            # the one-time restore must not be consumed.
            self.assertTrue(self._star_step(seen))
            self.assertFalse(floor_auto._target_restored)
            self.assertEqual(state.target_floor, None)
            self.assertEqual(state.target_hold, "")
            # The claim ends: the next star step publishes the saved hold.
            state.floor_claim, state.floor_claim_activity = None, ""
            state.floor_claim_hold = False
            seen.clear()
            self.assertTrue(self._star_step(seen))
            self.assertEqual(len(seen), 1, seen)
            self.assertEqual(seen[0]["activity"], "target_farm")
            self.assertEqual(seen[0]["floor"], 17)
            self.assertEqual(state.target_hold, "t")
            self.assertEqual(state.target_floor, 17)
            self.assertTrue(floor_auto._target_restored)
            self.assertEqual(floor_auto._blocked(), "holding the floor for target_farm")
        finally:
            (floor_auto._started_ts, floor_auto._target_restored,
             claims, published) = saved
            state.policy_claims = claims or {}
            if published is None:
                try:
                    del state.floor_claim_published
                except AttributeError:
                    pass
            else:
                state.floor_claim_published = published

    def test_a_fresh_start_holds_the_target_before_the_first_claim(self):
        """Review follow-up N2 (B7 regression): `_blocked()` is pure now, so on
        a fresh process `check_once` reads "waiting for the first floor claim"
        for the whole BOOT_CLAIM_WAIT_S and never reaches its restore. The star
        step is the first floor decision, so it restores the saved hold before
        computing the claim; otherwise the first claim after a restart is
        `climb`, which switches Auto on and climbs off the target floor (the
        2026-12-03 21:25 symptom). The start-up timer is started here, which
        the earlier harness never did."""
        import time
        saved = (floor_auto._started_ts, floor_auto._target_restored,
                 getattr(state, "policy_claims", None),
                 getattr(state, "floor_claim_published", None))
        targets._set_armed_saved("t")
        targets._set_saved("_farm_floor", 17)
        state.target_hold, state.target_floor = "", None          # fresh process
        state.floor_claim_hold, state.floor_claim_activity = False, ""
        state.floor_claim_published = False
        state.policy_claims = {}
        floor_auto._started_ts = time.time()                      # the worker started
        floor_auto._target_restored = False
        seen = []
        try:
            self.assertEqual(floor_auto._blocked(),
                             "waiting for the first floor claim after the start")
            self.assertEqual(state.target_floor, None)            # nothing restored yet
            self.assertTrue(self._star_step(seen))
            self.assertEqual(len(seen), 1, seen)
            self.assertEqual(seen[0]["activity"], "target_farm")
            self.assertEqual(seen[0]["floor"], 17)
            self.assertEqual(floor_auto._blocked(), "holding the floor for target_farm")
        finally:
            (floor_auto._started_ts, floor_auto._target_restored,
             claims, published) = saved
            state.policy_claims = claims or {}
            if published is None:
                try:
                    del state.floor_claim_published
                except AttributeError:
                    pass
            else:
                state.floor_claim_published = published

    def test_prestige_check_held(self):
        state.target_hold = "t"
        workflows._last_click_template_missed = False
        self.assertTrue(workflows._step_prestige_check({}, {}))
        self.assertTrue(workflows._last_click_template_missed)




    CHALLENGE = {"name": "Challenge: mine floor 61", "page": "challenge", "costs": ["Macawrock"],
                 "purchases": 1, "min_charges": 300, "check_every_s": 300}

    def test_a_restart_does_not_leave_the_challenge_climbing(self):
        """2026-12-18: after a restart floors._max_floor is None; the challenge
        takes the run's deepest floor from econ (floors.sync_max_floor) instead
        of waiting for a climb that star following never makes."""
        import numpy as np
        from features import challenges, econ
        img = np.zeros((1600, 900, 3), np.uint8)
        saved = getattr(state, "target_floor", None)
        self.addCleanup(lambda: setattr(state, "target_floor", saved))
        self.assertIsNone(floors._max_floor)
        with mock.patch.object(floors, "on_mine", return_value=True), \
                mock.patch.object(challenges, "dot_pixels", return_value=0), \
                mock.patch.object(targets, "_read_charges",
                                  side_effect=lambda _img: targets._charges.update(plenty=5000)), \
                mock.patch.object(econ, "deepest_floor", return_value=72), \
                mock.patch.object(targets, "publish_claim"):
            result = targets.challenge_tick(lambda: img, lambda *a: None, lambda _s: None,
                                            lambda _m: None, self.CHALLENGE)
        self.assertIn("floor 61", result)
        self.assertNotIn("climbing", result)
        self.assertEqual(state.target_floor, 61)


class ResearchAfterDeepseaTest(unittest.TestCase):
    def test_rows_after_the_deepsea_unlock(self):
        # 2026-12-04 00:42: Deepsea bought; Beach veins (all short) and the
        # Deepsea spawn rate (gems met, two bars short) are shown.
        img = _img("research_after_deepsea.png")
        spawn = targets.read_row(img, "workflows/targets/research_deepsea_spawn_rate_tpl.png", "construct_research")
        self.assertEqual(spawn["met"], [True, False, False])
        self.assertFalse(spawn["lit"])
        beach = targets.read_row(img, "workflows/targets/research_beach_veins_tpl.png", "construct_research")
        self.assertEqual(beach["met"], [False, False, False])
        self.assertIsNone(targets.read_row(img, "workflows/targets/research_deepsea_veins_tpl.png", "construct_research"))
        self.assertEqual(ore_map.best_floor(["Glacialite", "Twinklestone"]), 48)


class FarmPulseTest(unittest.TestCase):
    """While farming, auto-fire is pulsed: one Transmuter and one Plenty per
    check instead of ~1.3 charges/s (owner: one per rock set applies)."""

    def setUp(self):
        isolate_temp(self, "targets-farm-")
        self.af_on = True
        self.taps = []
        self.slot = None
        self.counts = {"plenty": 1234, "transmuter": 600, "exp": 300}
        floors._last_pulse = 0.0
        floors._applied = None

    def _found(self, _gray, tpl, _roi, _thr):
        hit = {"found": True, "cx": 121, "cy": 1075, "score": 1.0}
        miss = {"found": False, "score": 0.1}
        if tpl == floors.AF_STOP:
            return hit if self.af_on else miss
        if tpl == floors.AF_AUTO:
            return miss if self.af_on else hit
        if tpl in (floors.EXP_BOMB, floors.HUD_UP):
            return {"found": True, "cx": 412, "cy": 1231, "score": 1.0}
        return miss            # bomb panel already open

    def _tap(self, x, y):
        self.taps.append((x, y))
        if (x, y) == (121, 1075):
            self.af_on = not self.af_on
            if self.af_on and self.slot:
                self.counts[self.slot] -= 1          # one charge per short pulse
        for name, xy in floors.AF_BOMBS.items():
            if (x, y) == xy and not self.af_on:
                self.slot = name

    def _run(self):
        frame = __import__("numpy").zeros((1600, 900, 3), "uint8")
        logs = []
        with mock.patch.object(floors, "_found", side_effect=self._found), \
                mock.patch.object(floors, "_bomb_count", side_effect=lambda _i, n: self.counts.get(n)):
            result = floors.farm_pulse(lambda: frame, self._tap, lambda _s: None, logs.append, 44)
        return result, logs

    def test_pulse_fires_one_of_each_and_leaves_auto_fire_off(self):
        result, logs = self._run()
        self.assertEqual(result, "farm pulse: transmuter, plenty")
        self.assertFalse(self.af_on)
        self.assertEqual((self.counts["transmuter"], self.counts["plenty"]), (599, 1233))
        self.assertIn("farm pulse: Transmuter Bomb + Bomb of Plenty fired once", logs[0])
        self.assertEqual(floors._applied, "pulse")

    def test_not_due_only_keeps_auto_fire_off(self):
        self._run()
        self.taps.clear()
        self.af_on = True                      # something switched it back on
        result, _logs = self._run()
        self.assertEqual(result, "auto-fire switched off (farm pulse mode)")
        self.assertFalse(self.af_on)
        self.assertEqual(self.taps, [(121, 1075)])
        self.af_on = False
        self.assertEqual(self._run()[0], "farm pulse not due")

    def test_empty_bomb_is_skipped(self):
        self.counts["transmuter"] = 0
        result, _logs = self._run()
        self.assertEqual(result, "farm pulse: plenty")
        self.assertEqual(self.counts["plenty"], 1233)

    def test_manage_autofire_hands_farming_to_the_pulse(self):
        state.target_floor = 44
        try:
            with mock.patch.object(floors, "farm_pulse", return_value="farm pulse: transmuter, plenty") as pulse, \
                    mock.patch.object(floors, "_found", side_effect=self._found), \
                    mock.patch.object(floors, "_bomb_count", side_effect=lambda _i, n: self.counts.get(n)), \
                    mock.patch.object(floors, "_world1_done", True), \
                    mock.patch.object(floors.s, "BOMB_FARM_PULSE", True, create=True):
                frame = __import__("numpy").zeros((1600, 900, 3), "uint8")
                out = floors.manage_autofire(lambda: frame, self._tap, lambda _s: None, lambda _m: None)
            self.assertEqual(out, "farm pulse: transmuter, plenty")
            pulse.assert_called_once()
        finally:
            state.target_floor = None

    def test_without_the_pulse_farming_puts_the_transmuter_on_auto_fire(self):
        """Owner 2026-12-04: farm pulse off; plain auto-fire of the Transmuter."""
        state.target_floor = 48
        floors._applied = None
        self.counts = {"plenty": 900, "transmuter": 600, "exp": 300}   # Plenty below the excess count
        try:
            with mock.patch.object(floors, "farm_pulse") as pulse, \
                    mock.patch.object(floors, "_found", side_effect=self._found), \
                    mock.patch.object(floors, "_bomb_count", side_effect=lambda _i, n: self.counts.get(n)), \
                    mock.patch.object(floors, "_world1_done", True), \
                    mock.patch.object(floors.s, "BOMB_FARM_PULSE", False, create=True):
                frame = __import__("numpy").zeros((1600, 900, 3), "uint8")
                floors.manage_autofire(lambda: frame, self._tap, lambda _s: None, lambda _m: None)
            pulse.assert_not_called()
            self.assertIn(floors.AF_BOMBS["transmuter"], self.taps)
        finally:
            state.target_floor = None
            floors._applied = None


class FarmBombTest(unittest.TestCase):
    def test_capped_plenty_takes_over_until_excess_minus_range(self):
        floors._last_early.clear()
        floors._applied = None
        try:
            with mock.patch.object(floors.s, "BOMB_EXCESS", 1050, create=True), \
                    mock.patch.object(floors.s, "BOMB_EXCESS_RANGE", 100, create=True):
                floors._last_early.update(plenty=900, transmuter=800)
                self.assertEqual(floors.farm_bomb(), "transmuter")
                floors._last_early["plenty"] = 1340                     # capped
                self.assertEqual(floors.farm_bomb(), "plenty")
                floors._applied = "plenty"
                floors._last_early["plenty"] = 960
                self.assertEqual(floors.farm_bomb(), "plenty")          # down to 950
                floors._last_early["plenty"] = 940
                self.assertEqual(floors.farm_bomb(), "transmuter")
                floors._applied = "transmuter"
                floors._last_early.update(plenty=500, transmuter=0)
                self.assertEqual(floors.farm_bomb(), "plenty")          # Transmuter empty
        finally:
            floors._last_early.clear()
            floors._applied = None


class CropPruneTest(unittest.TestCase):
    def test_oldest_crops_go_first_whatever_their_name(self):
        import os
        import numpy as np
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(targets, "_CROPS", Path(tmp)), \
                mock.patch.object(targets, "_CROPS_KEEP", 2):
            old = Path(tmp, "Unlock_old.png")
            cv2.imwrite(str(old), np.zeros((4, 4, 3), np.uint8))
            os.utime(old, (1, 1))
            img = np.zeros((1600, 900, 3), np.uint8)
            targets._save_crop("Gild Statue", img, 1339, "construct_statues")
            targets._save_crop("Zeta", img, 500, "workshop")
            names = sorted(p.name.split("_")[0] for p in Path(tmp).glob("*.png"))
            self.assertEqual(names, ["Gild", "Zeta"])          # the old Unlock crop went


class SavingTest(unittest.TestCase):
    """targets.saving(): Plenty/Transmuter banked while a target needs them."""

    def test_saving_follows_the_workflow_switch_and_progress(self):
        from features import targets
        import config.app_state as st
        old = getattr(st, "workflows", None)
        try:
            with mock.patch.object(targets, "armed_name", return_value=""), \
                    mock.patch.object(targets, "_load", return_value={}):
                st.workflows = {"target_upgrade": {"enabled": False}}
                self.assertEqual(targets.saving(), "")
                st.workflows = {"target_upgrade": {"enabled": True}}
                self.assertIn("saving for", targets.saving())
            names = {s_["name"]: 99 for s_ in targets_steps()}
            # page `upgrades` steps are done by their read level, not a count
            with mock.patch.object(targets, "armed_name", return_value=""), \
                    mock.patch.object(targets, "_load", return_value=names), \
                    mock.patch.object(targets, "level_read", return_value=999):
                self.assertEqual(targets.saving(), "")                      # everything bought
            with mock.patch.object(targets, "armed_name", return_value="Gild"):
                self.assertIn("armed", targets.saving())
        finally:
            st.workflows = old


def targets_steps():
    from config import config_workflows
    return [s_ for s_ in config_workflows.WORKFLOWS["target_upgrade"]["steps"] if s_.get("type") == "target_upgrade"]


class WorkflowAutoPersistTest(unittest.TestCase):
    """Dashboard Auto toggles survive a restart (2026-12-04 deep-run loss)."""

    def test_toggle_is_saved_and_beats_the_default(self):
        import tempfile
        from pathlib import Path
        from features import workflows
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(workflows.s, "TEMP_DIR", Path(tmp)):
            wf = {"enabled_default": True}
            self.assertTrue(workflows._new_runtime_entry(wf, "auto_prestige")["enabled"])
            workflows._save_auto("auto_prestige", False)
            self.assertFalse(workflows._new_runtime_entry(wf, "auto_prestige")["enabled"])
            self.assertTrue(workflows._new_runtime_entry(wf, "other")["enabled"])     # untouched default
            self.assertTrue(workflows._new_runtime_entry(wf)["enabled"])


class MegabombRowTest(unittest.TestCase):
    def test_megabomb_row_reads_its_costs(self):
        import cv2
        from pathlib import Path
        from features import targets
        img = cv2.imread(str(Path(__file__).parent / "data/targets/workshop_world2_megabomb_1_7.png"))
        row = targets.read_row(img, "workflows/targets/workshop_megabomb_damage_mark_tpl.png", "workshop")
        self.assertEqual(row["cy"], 680)
        self.assertEqual(row["met"], [False, True, True])      # Twinklestone short, Sandcasium + Clamite met
        self.assertFalse(row["lit"])

    def test_other_world2_workshop_rows(self):
        import cv2
        from pathlib import Path
        from features import targets
        img = cv2.imread(str(Path(__file__).parent / "data/targets/workshop_world2_megabomb_1_7.png"))
        row = targets.read_row(img, "workflows/targets/workshop_bomb_damage_tpl.png", "workshop")
        self.assertEqual((row["cy"], row["met"], row["buy"]), (488, [False, True, True], (770, 530)))
        row = targets.read_row(img, "workflows/targets/workshop_transmuter_plenty_chance_tpl.png", "workshop", 20)
        self.assertEqual((row["met"], row["buy"]), ([False, False, False], (770, 914)))   # two-line label


class TargetCollectingTest(unittest.TestCase):
    """Owner 2026-12-12: no upgrade buying while a target collects (armed,
    also yielded), but buying while it only waits for gems/veins."""

    def ev(self):
        from features import workflows
        return workflows._eval_condition({"kind": "target_collecting"}, {}, True, "false")[0]

    def test_states(self):
        import time as _t
        with mock.patch.object(targets, "armed_name", return_value=""):
            self.assertFalse(self.ev())
        with mock.patch.object(targets, "armed_name", return_value="T"):
            self.assertTrue(self.ev())                   # farming or yielded: still armed
            with mock.patch.dict(targets._blocked_until, {"T": _t.time() + 60}):
                self.assertFalse(self.ev())              # waiting for gems/veins: buying allowed

    def test_craft_and_buy_skips_the_buy_part(self):
        from config import config_workflows as cfg_wf
        text = repr(cfg_wf.WORKFLOWS["craft_and_buy"])
        # phase 5: the buy table's `none` row covers a collecting target
        # (features/policy/buy.py; the same rule as `target_collecting`)
        self.assertIn("'kind': 'not', 'condition': {'kind': 'buy_action_none'}", text)
        self.assertIn("'kind': 'buy_action_pickaxe'", text)


class PublishClaimGuardTest(unittest.TestCase):
    def setUp(self):
        self._saved = {k: getattr(state, k, None) for k in
                       ("floor_claim", "floor_claim_activity", "floor_claim_hold", "target_hold")}
        state.floor_claim = None
        state.floor_claim_activity = ""
        state.floor_claim_hold = False
        state.target_hold = "Jungle"

    def tearDown(self):
        for k, v in self._saved.items():
            setattr(state, k, v)

    def test_a_higher_claim_is_not_overwritten(self):
        # Review follow-up 1 (Muse M2): a star park (or delve/rainbow) keeps
        # the floor until the floor manager's next run.
        state.floor_claim_activity = "star_park"
        state.floor_claim_hold = True
        state.floor_claim = {"activity": "star_park", "floor": 30}
        targets.publish_claim(40, "Jungle")
        self.assertEqual(state.floor_claim_activity, "star_park")
        self.assertEqual(state.floor_claim["floor"], 30)

    def test_the_target_updates_its_own_claim(self):
        state.floor_claim_activity = "target_farm"
        state.floor_claim_hold = True
        targets.publish_claim(40, "Jungle")
        self.assertEqual(state.floor_claim["floor"], 40)


class IdleSkipTest(unittest.TestCase):
    """Owner 2026-12-13: a target_upgrade workflow whose every step would do
    nothing in game is skipped before it takes the action lock (it ran about
    once a minute and broke the transmute+pulse presses each time)."""

    STEP = {"type": "target_upgrade", "name": "t", "page": "workshop",
            "row_template": TPL, "purchases": 1}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(targets, "_PROGRESS", Path(self.tmp.name) / "targets.json")
        self.patch.start()
        targets.release()
        targets._blocked_until.clear()
        targets._vein_farm.clear()
        targets._vein_short.clear()
        self.yield_ = mock.patch.object(floors, "target_yield", return_value="")
        self.yield_.start()

    def tearDown(self):
        self.yield_.stop()
        self.patch.stop()
        self.tmp.cleanup()
        targets.release()
        targets._blocked_until.clear()

    def run_wf(self, steps):
        """(the run's result, whether it took the lock)."""
        lock = mock.MagicMock()
        lock.acquire.return_value = False      # a taken lock would mean "busy"
        with mock.patch.object(state, "ingame_action_lock", lock), \
                mock.patch.object(workflows, "is_game_running", return_value=True), \
                mock.patch.object(workflows, "_log"), mock.patch.object(workflows, "_log_busy"):
            workflows._idle_logged.clear()
            result = workflows._run_workflow("target_upgrade", {"steps": steps})
        return result, lock.acquire.called

    def test_all_done_skips_without_the_lock(self):
        targets._add_bought("t")
        self.assertEqual(workflows._targets_idle([self.STEP]), "1 done")
        self.assertEqual(self.run_wf([self.STEP]), ("ok", False))

    def test_a_target_that_may_act_takes_the_lock(self):
        self.assertEqual(workflows._targets_idle([self.STEP]), "")
        self.assertEqual(self.run_wf([self.STEP]), ("busy", True))

    def test_done_but_still_holding_runs(self):
        """The done path releases the hold; that run must still happen."""
        targets._add_bought("t")
        with mock.patch.object(state, "target_hold", "t", create=True):
            self.assertEqual(targets.idle_reason(workflows._target_cfg(self.STEP)), "")

    def test_yielding_and_waiting(self):
        cfg = workflows._target_cfg(self.STEP)
        with mock.patch.object(floors, "target_yield", return_value="the star buff is on"):
            self.assertTrue(targets.idle_reason(cfg).startswith("yielding the floor"))
            with mock.patch.object(state, "target_hold", "t", create=True):
                self.assertEqual(targets.idle_reason(cfg), "")       # it gives the floor back: runs
        targets._blocked_until["t"] = __import__("time").time() + 100
        self.assertEqual(targets.idle_reason(cfg), "waiting for a non-bar cost (veins/gems)")
        targets._blocked_until["t"] = 0
        self.assertEqual(targets.idle_reason(cfg), "")

    def test_queued_behind_an_earlier_target(self):
        first = dict(self.STEP, name="first")
        second = dict(self.STEP, name="second")
        targets._add_bought("first")
        targets._add_bought("second")
        self.assertEqual(workflows._targets_idle([first, second]), "2 done")
        # first unfinished and may act: the run goes ahead
        self.assertEqual(workflows._targets_idle([dict(first, purchases=2), second]), "")

    def test_other_step_types_and_challenges_run(self):
        targets._add_bought("t")
        self.assertEqual(workflows._targets_idle([self.STEP, {"type": "wait", "seconds": 1}]), "")
        challenge = dict(self.STEP, page="challenge", purchases=2)
        self.assertEqual(workflows._targets_idle([challenge]), "")


class BuyOnlyTest(unittest.TestCase):
    """Owner 2026-12-13: a buy-only target (farm: false, the platinized
    statues) only opens its row and buys it; something else gathers the
    costs. It holds nothing, waits behind nothing but its own page, and
    applies its on_done settings once bought."""

    STEP = {"type": "target_upgrade", "name": "Plat 1", "page": "construct_platinize",
            "row_template": TPL, "costs": "-,Tin,Copper,Mithril,Adamant,-", "purchases": 1,
            "check_every_s": 900, "farm": False,
            "on_done": {"stars": {"STAR_PREFER_ZONE": "deepest"}, "bombs": {"PLENTY_FIRST": "off"}}}
    ROW = {"met": [True, False, True, True, True, False], "lit": False, "cy": 739, "buy": (708, 665)}

    def setUp(self):
        isolate_temp(self, "targets-buy-only-")
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(targets, "_PROGRESS", Path(self.tmp.name) / "targets.json")
        self.patch.start()
        targets.release()
        targets._buy_only_next.clear()
        targets._on_done_retry.clear()
        targets._blocked_until.clear()
        self.cfg = workflows._target_cfg(self.STEP)
        self.mine = _img("mine_bombs_1029.png")
        self.logs = []
        self.patched = []

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()
        targets.release()
        targets._buy_only_next.clear()

    def tick(self, result=("not affordable yet", None, False), patches=None):
        row = result[1] if result[1] is not None or result[0] != "not affordable yet" else self.ROW
        page = mock.Mock(return_value=(result[0], row, result[2]))
        with mock.patch.object(targets, "check_page", page), \
                mock.patch.object(targets, "_read_charges") as charges, \
                mock.patch.object(floors, "target_yield", return_value="the star buff is on"):
            r = targets.tick(lambda: self.mine, lambda *a: None, lambda s: None, self.logs.append, self.cfg)
        charges.assert_not_called()                       # no bomb bank needed
        return r, page.call_count

    def test_cfg_reads_farm_and_on_done(self):
        self.assertFalse(self.cfg["farm"])
        self.assertEqual(self.cfg["on_done"], self.STEP["on_done"])
        plain = workflows._target_cfg({"type": "target_upgrade", "name": "x", "row_template": TPL})
        self.assertTrue(plain["farm"])
        self.assertEqual(plain["on_done"], {})

    def test_looks_every_check_without_holds_or_floors(self):
        r, looks = self.tick()
        self.assertEqual((r, looks), ("buy only: not affordable yet", 1))   # even with the star buff on
        self.assertEqual(getattr(state, "target_hold", ""), "")
        self.assertFalse(targets._armed)
        self.assertEqual(targets._armed_saved(), None or targets._armed_saved())
        self.assertNotEqual(targets._armed_saved(), "Plat 1")
        self.assertIn("Tin=short", self.logs[-1])
        r, looks = self.tick()
        self.assertEqual(looks, 0)                                      # next look after check_every_s
        self.assertTrue(r.startswith("buy only (next look in"))
        self.assertTrue(targets.idle_reason(self.cfg).startswith("buy only (next look in"))
        targets._buy_only_next["Plat 1"] = 0
        self.assertEqual(targets.idle_reason(self.cfg), "")

    def test_off_the_mine_it_does_not_look(self):
        with mock.patch.object(floors, "on_mine", return_value=False):
            r, looks = self.tick()
        self.assertEqual((r, looks), ("skip (mine HUD not visible)", 0))
        left = targets._buy_only_next["Plat 1"] - __import__("time").time()
        self.assertTrue(0 < left <= targets.OFF_MINE_RETRY_S, left)     # in a minute, not check_every_s
        self.assertTrue(targets.idle_reason(self.cfg).startswith("buy only (next look in"))
        targets._buy_only_next["Plat 1"] = 0
        self.assertEqual(targets.idle_reason(self.cfg), "")

    def test_a_missing_row_backs_off(self):
        r, _ = self.tick(("row not found on the page", None, False))
        left = targets._buy_only_next["Plat 1"] - __import__("time").time()
        self.assertGreater(left, targets.MISSING_ROW_BACKOFF_S - 5)

    def test_bought_applies_on_done_once(self):
        calls = []

        def patch_settings(p):
            calls.append(p)
            return {"live": [{"key": "STAR_PREFER_ZONE", "old": "stone_2_7", "new": "deepest"}], "restart": []}

        with mock.patch("web.config_api.patch_settings", side_effect=patch_settings):
            def buy(*a):
                targets._add_bought("Plat 1")
                return "bought", self.ROW, True
            with mock.patch.object(targets, "check_page", side_effect=buy), \
                    mock.patch.object(floors, "target_yield", return_value=""):
                r = targets.tick(lambda: self.mine, lambda *a: None, lambda s: None, self.logs.append, self.cfg)
            self.assertEqual(r, "done (Plat 1)")
            self.assertEqual(calls, [self.STEP["on_done"]])
            self.assertIn("on_done applied (STAR_PREFER_ZONE stone_2_7 -> deepest)", self.logs[-1])
            self.assertFalse(targets.on_done_pending(self.cfg))
            self.assertEqual(targets.idle_reason(self.cfg), "done (Plat 1)")
            self.assertEqual(targets.tick(lambda: self.mine, None, None, self.logs.append, self.cfg), "done (Plat 1)")
            self.assertEqual(len(calls), 1)

    def test_on_done_after_a_restart_and_after_a_failure(self):
        targets._add_bought("Plat 1")                  # bought, the bot restarted before on_done
        self.assertTrue(targets.on_done_pending(self.cfg))
        self.assertEqual(targets.idle_reason(self.cfg), "")              # the run must happen
        with mock.patch("web.config_api.patch_settings", side_effect=ValueError("bad")):
            targets.tick(lambda: self.mine, None, None, self.logs.append, self.cfg)
        self.assertIn("on_done settings failed", self.logs[-1])
        self.assertTrue(targets.on_done_pending(self.cfg))
        # backed off: the workflow stays idle (no lock) and a run does not retry
        self.assertTrue(targets.idle_reason(self.cfg).startswith("done (Plat 1; on_done retry in"))
        self.assertEqual(workflows._targets_idle([self.STEP]), "1 done")
        with mock.patch("web.config_api.patch_settings") as again:
            targets.tick(lambda: self.mine, None, None, self.logs.append, self.cfg)
        again.assert_not_called()
        targets._on_done_retry["Plat 1"] = 0                           # the back-off ran out
        self.assertEqual(targets.idle_reason(self.cfg), "")
        with mock.patch("web.config_api.patch_settings", return_value={"live": [], "restart": []}):
            targets.tick(lambda: self.mine, None, None, self.logs.append, self.cfg)
        self.assertFalse(targets.on_done_pending(self.cfg))

    def test_queueing(self):
        farm = {"type": "target_upgrade", "name": "Farm", "page": "workshop", "row_template": TPL,
                "purchases": 1}
        plat2 = dict(self.STEP, name="Plat 2", on_done={})
        wf = {"steps": [farm, self.STEP, plat2]}
        cfg2 = workflows._target_cfg(plat2)
        with mock.patch.object(targets, "armed_name", return_value="Farm"):
            self.assertEqual(workflows._target_skip(self.STEP, wf, self.cfg), "")     # not behind the armed one
        self.assertEqual(workflows._target_skip(self.STEP, wf, self.cfg), "")         # nor an earlier step
        self.assertEqual(workflows._target_skip(plat2, wf, cfg2), "Plat 2 queued behind Plat 1")  # own page
        later = {"type": "target_upgrade", "name": "Later", "page": "workshop", "row_template": TPL,
                 "purchases": 1}
        targets._add_bought("Farm")
        wf2 = {"steps": [farm, self.STEP, later]}
        self.assertEqual(workflows._target_skip(later, wf2, workflows._target_cfg(later)), "")  # not behind buy-only

    def test_a_buy_only_target_banks_no_charges(self):
        import config.app_state as st
        old = getattr(st, "workflows", None)
        try:
            st.workflows = {"target_upgrade": {"enabled": True}}
            names = {s_["name"]: 99 for s_ in targets_steps() if s_.get("farm", True)}
            with mock.patch.object(targets, "armed_name", return_value=""), \
                    mock.patch.object(targets, "_load", return_value=names), \
                    mock.patch.object(targets, "level_read", return_value=999):
                self.assertEqual(targets.saving(), "")
        finally:
            st.workflows = old

    def test_on_done_validation(self):
        from config.validation import _on_done
        _on_done(self.STEP["on_done"], "p")
        for bad in ([], {"stars": {"STAR_PREFER_ZONE": "nope"}}, {"bombs": {"STAR_PREFER_ZONE": "deepest"}},
                    {"tapping": {"TAP_HOLD_MS": 5}}, {"stars": {}}, {"stars": {"NOPE": 1}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                _on_done(bad, "p")

    def test_on_done_numbers_keep_the_registry_bounds(self):
        from config import registry
        from config.validation import _on_done
        num = next(s_ for s_ in registry.SETTINGS if s_.key in registry.LIVE_KEYS and s_.kind == "int"
                   and s_.min is not None)
        _on_done({num.section: {num.key: num.min}}, "p")
        for bad in (num.min - 1, float("nan"), float("inf"), float("-inf"), True, "1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                _on_done({num.section: {num.key: bad}}, "p")
        flt = next((s_ for s_ in registry.SETTINGS if s_.key in registry.LIVE_KEYS and s_.kind == "float"), None)
        if flt is not None:                 # NaN passes every bound comparison: isfinite must catch it
            for bad in (float("nan"), float("inf")):
                with self.subTest(key=flt.key, bad=bad), self.assertRaises(ValueError):
                    _on_done({flt.section: {flt.key: bad}}, "p")

    def test_a_buy_only_challenge_is_rejected(self):
        import copy
        from config.config_workflows import WORKFLOWS
        from config.validation import validate_workflows
        data = copy.deepcopy(WORKFLOWS)
        data["target_upgrade"]["steps"].append({"type": "target_upgrade", "name": "c", "page": "challenge",
                                                "costs": "-", "farm": False})
        with self.assertRaisesRegex(ValueError, "cannot be buy-only"):
            validate_workflows(data)

    def test_platinize_waits_behind_an_unfinished_gild(self):
        gild = {"type": "target_upgrade", "name": "Gild 9", "page": "construct_statues", "row_template": TPL,
                "purchases": 1}
        wf = {"steps": [gild, self.STEP]}
        self.assertEqual(workflows._target_skip(self.STEP, wf, self.cfg), "Plat 1 queued behind Gild 9")
        targets._add_bought("Gild 9")
        self.assertEqual(workflows._target_skip(self.STEP, wf, self.cfg), "")

    def test_the_live_platinize_step_is_buy_only(self):
        step = next(s_ for s_ in targets_steps() if s_["name"] == "Platinize Statue 1 (Stone)")
        self.assertFalse(step.get("_disabled", False))
        self.assertIs(step["farm"], False)
        self.assertEqual(step["on_done"], {"stars": {"STAR_PREFER_ZONE": "deepest"},
                                           "bombs": {"PLENTY_FIRST": "off"}})


class LastMissingResourceTest(unittest.TestCase):
    """Owner 2026-12-19: a target farms the LAST missing resource in its cost
    list (bars and veins alike), because of how the Void drone works; and the
    next two targets, Volcano Vein Spawn Rate 2x and the World 3 Monument."""

    PLAT9 = {"costs": [None, "Tin", "Frostbite", "Icebloom", "Pinguinus", None], "veins": "Valley"}
    VOLCANO = {"costs": [None, "Infernite", "Blood-Onyx"], "veins": "Jungle"}
    MONUMENT = {"costs": [None, None, None, None], "veins": "Valley,Jungle,Volcano"}
    SPAWN = {"costs": [None, "Cyrogem", "Pinnaclite"], "gems_short_ok": True}

    def test_the_last_missing_cost_is_picked(self):
        pick = targets.pick_resource
        self.assertEqual(pick(self.PLAT9, [True, False, True, True, False, False]), ("bar", "Pinguinus"))
        self.assertEqual(pick(self.PLAT9, [True, False, True, True, True, False]), ("bar", "Tin"))
        self.assertEqual(pick(self.VOLCANO, [False, False, True]), ("bar", "Infernite"))   # bars before veins
        self.assertEqual(pick(self.VOLCANO, [False, True, True]), ("veins", "Jungle", 66))
        self.assertEqual(pick(self.MONUMENT, [True, False, False, False]), ("veins", "Volcano", 70))  # owner: floor 70
        self.assertEqual(pick(self.MONUMENT, [True, False, True, False]), ("veins", "Jungle", 66))
        self.assertIsNone(pick(self.MONUMENT, [True, True, True, False]))                 # gems only
        self.assertEqual(pick(self.SPAWN, [False, None, True]), ("bar", "Cyrogem"))        # unread = missing

    def test_vein_zones_and_gem_boxes(self):
        self.assertEqual(targets.vein_zones(self.MONUMENT), {0: "Valley", 1: "Jungle", 2: "Volcano"})
        self.assertEqual(targets.gem_boxes(self.MONUMENT), [3])
        self.assertEqual(targets.gem_boxes(self.SPAWN), [0])
        self.assertEqual(targets.gem_boxes(self.PLAT9), [5])
        self.assertEqual(targets.cost_resources(self.MONUMENT),
                         ["Valley veins", "Jungle veins", "Volcano veins", "gems"])

    def test_new_rows_read_on_their_frames(self):
        img = _img("research_volcano_spawn_rate_unmet.png")
        tpl = "workflows/targets/research_volcano_spawn_rate_tpl.png"
        row = targets.read_row(img, tpl, "construct_research")
        self.assertEqual((row["met"], bool(row["lit"])), ([False, False, False], False))
        self.assertEqual([round(v) for v in targets.read_needs(img, row, "construct_research")],
                         [900, 8750000000, 8750000000])
        for other in ("research_jungle_spawn_rate_unmet.png", "research_after_deepsea.png",
                      "construct_research.png", "research_jungle_veins_unmet.png"):
            self.assertIsNone(targets.read_row(_img(other), tpl, "construct_research"), other)
        img = _img("monuments_world3_unmet.png")
        tpl = "workflows/targets/monuments_build_cost_tpl.png"
        row = targets.read_row(img, tpl, "construct_monuments")
        self.assertEqual((row["met"], row["buy"], bool(row["lit"])), ([True, False, False, False], (650, 1081), False))
        self.assertEqual([round(v) for v in targets.read_needs(img, row, "construct_monuments")],
                         [750000, 750000, 750000, 7500])

    def test_monument_page_scrolls_the_build_button_into_view(self):
        tpl = "workflows/targets/monuments_build_cost_tpl.png"
        low, ok = _img("monuments_world3_scrolled_up.png"), _img("monuments_world3_unmet.png")
        scrolls = []
        with mock.patch.object(targets, "scroll", side_effect=lambda d, **k: scrolls.append((d, k["distance"]))):
            img = targets._monument_view(lambda: ok, lambda s: None, low, tpl)
        self.assertIs(img, ok)
        self.assertEqual(scrolls, [("up", 443)])          # Build at 1443 -> about 1000
        with mock.patch.object(targets, "scroll") as sc:
            self.assertIs(targets._monument_view(lambda: ok, lambda s: None, ok, tpl), ok)
        sc.assert_not_called()

    def test_step_order_and_validation(self):
        from config import config_workflows as cw
        from config.validation import validate_workflows
        steps = cw._DEFAULT_WORKFLOWS["target_upgrade"]["steps"]
        names = [st["name"] for st in steps if st.get("type") == "target_upgrade"]
        i = names.index("Volcano Vein Spawn Rate 2x")
        self.assertEqual(names[i + 1], "World 3 Monument")
        self.assertEqual(names[-1], "Platinize Statue 9 (Valley)")      # owner 2026-12-19: moved to the end
        step = next(st for st in steps if st.get("name") == "World 3 Monument")
        validate_workflows({"wf": {"steps": [step]}})
        with self.assertRaises(ValueError):
            validate_workflows({"wf": {"steps": [dict(step, veins="Valley,Lava")]}})

    def test_monument_tick_farms_volcano_veins_first(self):
        cfg = {"name": "m", "page": "construct_monuments", "row_template": "x.png", "purchases": 1,
               "min_charges": 0, "check_every_s": 300, "gems_short_ok": True, **self.MONUMENT}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        page = {"met": [True, False, False, False], "lit": False, "cy": 807, "buy": (650, 1081)}
        with mock.patch.object(targets, "_PROGRESS", Path(tmp.name) / "t.json"), \
                mock.patch.object(targets, "_find_target_step", return_value=dict(cfg)), \
                mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)), \
                mock.patch.object(targets, "_read_charges",
                                  side_effect=lambda _i: targets._charges.update(plenty=0, transmuter=0)), \
                mock.patch.object(floors, "target_yield", return_value=""), \
                mock.patch.object(floors, "_max_floor", 72):
            self.assertEqual(targets.vein_farm_floor("Volcano"), 70)
            self.assertEqual(targets.vein_farm_floor("Jungle"), 66)
            try:
                r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None,
                                 lambda m: None, cfg)
                self.assertIn("floor 70 for ['Volcano veins']", r)
                self.assertEqual(state.target_veins, "Volcano")
            finally:
                targets.release()
                targets._vein_farm.clear()
                targets._vein_short.clear()
                targets._charges.clear()


class PurchasePriorityTest(unittest.TestCase):
    """Owner 2026-12-19: "Ensure that lower priority purchases with overlapping
    requirements are not purchased before earlier ones. Ie. Don't spend the
    gems on plat 9 before world 3." """

    MON = {"type": "target_upgrade", "name": "World 3 Monument", "page": "construct_monuments",
           "veins": "Valley,Jungle,Volcano", "costs": "-,-,-,-", "purchases": 1, "gems_short_ok": True}
    UPG = {"type": "target_upgrade", "name": "Fuel", "page": "upgrades", "row": "w2_fuel_save_chance",
           "level": 13, "costs": "Infernite", "purchases": 1}
    PLAT = {"type": "target_upgrade", "name": "Platinize Statue 9 (Valley)", "page": "construct_platinize",
            "veins": "Valley", "costs": "-,Tin,Frostbite,Icebloom,Pinguinus,-", "purchases": 1,
            "gems_short_ok": True, "check_every_s": 300}

    def setUp(self):
        from config import config_workflows as cw
        from features import game_data
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.balances = {}
        for p in (mock.patch.object(targets, "_PROGRESS", Path(self.tmp.name) / "t.json"),
                  mock.patch.object(cw, "WORKFLOWS", {"target_upgrade": {"steps": [self.MON, self.UPG, self.PLAT]}}),
                  mock.patch.object(game_data, "prestiged_at", return_value=0.0),
                  mock.patch.object(game_data, "balance",
                                    side_effect=lambda res, max_age_s=None, now=None: self.balances.get(res))):
            p.start()
            self.addCleanup(p.stop)
        targets._note_needs("World 3 Monument", [750e3, 750e3, 750e3, 7500.0])
        targets._note_needs("Platinize Statue 9 (Valley)", [850e3, 1e16, 3.47e12, 3.33e12, 3.08e12, 4500.0])
        self.cfg = dict(self.PLAT, costs=targets.parse_costs(self.PLAT["costs"]))
        self.balances.update({"Valley veins": 7e6, "Tin": 1.1e16, "Frostbite": 4e12, "Icebloom": 4e12,
                              "Pinguinus": 4e12})

    def test_the_no_gold_pickaxe_row_claims_no_gold(self):
        # CodeRabbit PR #122: its zero gold need is kept as 0, never "unknown",
        # and the row claims no gold even before its costs were read
        from features import upgrade_rows
        step = {"type": "target_upgrade", "name": "Upgrade Pickaxe 102", "page": "upgrades",
                "row": upgrade_rows.PICKAXE_ROW, "level": 102, "costs": "Omeletite"}
        self.assertEqual(targets._claims(step), {"Omeletite": None})
        targets._note_upgrade_needs("Upgrade Pickaxe 102", 92, 53.7e9, 0.0)
        self.assertEqual(targets._load()[targets.NEEDS_KEY]["Upgrade Pickaxe 102"]["gold_need"], 0.0)
        with mock.patch.object(targets, "level_read", return_value=92):
            self.assertEqual(targets._claims(step), {"Omeletite": 53.7e9})
        self.assertIn("gold", targets._claims(self.UPG))    # a gold-costing row still claims gold

    def test_gems_stay_with_the_earlier_monument(self):
        self.balances["gems"] = 5000.0                    # Platinize 9 affordable, the monument not
        held = targets.purchase_held(self.cfg)
        self.assertIn("held for World 3 Monument (gems", held)
        self.balances["gems"] = 12000.0                   # enough for both
        self.assertEqual(targets.purchase_held(self.cfg), "")
        self.balances["Valley veins"] = 1.2e6             # Valley veins shared too: 1.2e6 - 850e3 < 750e3
        self.assertIn("Valley veins", targets.purchase_held(self.cfg))

    def test_unknown_amounts_hold_and_done_targets_do_not(self):
        self.balances["gems"] = None
        self.assertIn("not known", targets.purchase_held(self.cfg))
        self.balances["gems"] = 5000.0
        targets._add_bought("World 3 Monument")           # done: it no longer claims anything
        self.assertEqual(targets.purchase_held(self.cfg), "")

    def test_the_first_target_is_never_held(self):
        cfg = dict(self.MON, costs=targets.parse_costs(self.MON["costs"]))
        self.balances["gems"] = 7600.0
        self.assertEqual(targets.purchase_held(cfg), "")

    def test_check_page_does_not_tap_a_held_buy(self):
        row = {"cy": 685, "met": [True] * 6, "lit": True, "buy": (708, 611)}
        taps = []
        cfg = dict(self.cfg, row_template="x.png")
        self.balances["gems"] = 5000.0
        with mock.patch.object(targets, "_open_page", return_value=_img("construct_statues_lit.png")), \
                mock.patch.object(targets, "read_row", return_value=row), \
                mock.patch.object(targets, "read_needs", return_value=[850e3, 1e16, 3.47e12, 3.33e12, 3.08e12, 4500.0]), \
                mock.patch.object(targets, "_save_crop"), mock.patch.object(targets, "_close_page"):
            result, out, bought = targets.check_page(None, lambda *a: taps.append(a), lambda s: None,
                                                     lambda m: None, cfg)
        self.assertIn("held for World 3 Monument", result)
        self.assertFalse(bought)
        self.assertEqual(taps, [])


class TargetQuietLogTest(unittest.TestCase):
    """2026-12-21: a step's queued/done line is logged only when it changes."""

    def test_repeats_are_quiet(self):
        from features import workflows
        workflows._target_quiet_last.clear()
        self.assertFalse(workflows._target_quiet("A", "A queued behind B (armed)"))
        self.assertTrue(workflows._target_quiet("A", "A queued behind B (armed)"))
        self.assertFalse(workflows._target_quiet("A", "A queued behind C"))
        self.assertFalse(workflows._target_quiet("D", "done (D)"))
        self.assertTrue(workflows._target_quiet("D", "done (D)"))
        workflows._target_quiet_last.clear()


class StargazingAndJurassicTargetsTest(unittest.TestCase):
    """Owner 2026-12-21: "Add this star [Super Star 10x Chance] as target. Front of
    queue. Then the jurassic zone unlock." Frames captured 12:17 on saturn."""
    STAR_TPL = "workflows/targets/stars_super_star_10x_tpl.png"
    JUR_TPL = "workflows/targets/research_jurassic_veins_tpl.png"

    def test_super_star_row_on_the_stargazing_upgrades_tab(self):
        img = _img("stargazing_upgrades_super_star_10x_unmet.png")
        row = targets.read_row(img, self.STAR_TPL, "stargazing_upgrades")
        self.assertIsNotNone(row)
        self.assertLess(abs(row["cy"] - 736), 4)
        self.assertEqual(row["met"], [False])        # 740e3/1.00e6 Volcano veins
        self.assertFalse(row["lit"])                 # the dark red cost box is the button
        self.assertLess(abs(row["buy"][1] - 864), 6)
        x1, y1, x2, y2 = targets.LAYOUTS["stargazing_upgrades"]["level"]
        level = img[row["cy"] + y1:row["cy"] + y2, x1:x2]
        self.assertGreater(float(level.mean()), 30)  # the "Lvl 9/20" box, not the background
        for other in ("research_jurassic_veins_unmet.png", "main_menu_stargazing.png", "mine_w3_floor.png"):
            self.assertIsNone(targets.read_row(_img(other), self.STAR_TPL, "stargazing_upgrades"), other)

    def test_jurassic_research_row(self):
        img = _img("research_jurassic_veins_unmet.png")
        row = targets.read_row(img, self.JUR_TPL, "construct_research")
        self.assertIsNotNone(row)
        self.assertEqual(row["met"], [False, False, False])
        self.assertFalse(row["lit"])
        self.assertLess(abs(row["buy"][1] - 550), 6)
        self.assertEqual(targets.read_needs(img, row, "construct_research"), [5.5e6, 750e9, 750e9])
        for other in ("research_jungle_spawn_rate_unmet.png", "research_volcano_spawn_rate_unmet.png",
                      "stargazing_upgrades_super_star_10x_unmet.png"):
            self.assertIsNone(targets.read_row(_img(other), self.JUR_TPL, "construct_research"), other)

    def test_both_steps_lead_the_queue_and_farm_volcano_veins(self):
        from config import config_workflows as cw
        steps = [st for st in cw._DEFAULT_WORKFLOWS["target_upgrade"]["steps"]
                 if st.get("type") == "target_upgrade"]
        self.assertEqual([st["name"] for st in steps[:2]],
                         ["Super Star 10x Chance 20", "Unlock Jurassic Zone Veins"])
        star, jur = steps[0], steps[1]
        self.assertEqual(targets.vein_farm_floor(star["veins"]), 70)
        self.assertEqual(targets.parse_costs(star["costs"]), [None])
        self.assertEqual(targets.parse_costs(jur["costs"]), [None, "Omeletite", "Resinite"])
        self.assertEqual((star["export_key"], star["export_done_at"]), ("stars_regular_upgrades_array[6]", 20))
        self.assertEqual(star["purchases"], 10)
        self.assertEqual((jur["export_key"], jur["export_done_at"]), ("vein_researched_array", 12))

    def test_check_page_opens_stargazing_reads_the_row_and_closes(self):
        frames = {k: _img(f) for k, f in (("mine", "mine_w3_floor.png"), ("menu", "main_menu_stargazing.png"),
                                          ("stars", "stargazing_upgrades_super_star_10x_unmet.png"))}
        from features import ui_nav
        self.assertEqual(ui_nav.where(frames["stars"]), "menu_page")
        cur, taps = ["mine"], []

        def tap(x, y, *a, **k):
            taps.append((int(x), int(y)))
            if cur[0] == "mine" and 350 <= x <= 550 and y >= 1470:
                cur[0] = "menu"
            elif cur[0] == "menu" and abs(x - 666) < 40 and abs(y - 547) < 40:
                cur[0] = "stars"
            elif cur[0] in ("menu", "stars") and abs(x - 550) < 40 and abs(y - 1512) < 40:
                cur[0] = "mine"

        cfg = {"name": "Super Star 10x Chance 10", "page": "stargazing_upgrades",
               "row_template": self.STAR_TPL, "purchases": 1, "costs": [None]}
        with mock.patch.object(targets, "_save_crop"), mock.patch.object(targets, "_note_needs"):
            result, row, bought = targets.check_page(lambda: frames[cur[0]].copy(), tap, lambda s: None,
                                                     lambda m: None, cfg)
        self.assertEqual(result, "not affordable yet")
        self.assertFalse(bought)
        self.assertIn(targets.TABS["stargazing_upgrades"], taps)
        self.assertEqual(cur[0], "mine")             # closed with the shared X

    def test_super_star_vein_zone_follows_the_next_level(self):
        # Owner 2026-12-22: Lvl 12/20 costs Jungle veins (wiki: odd levels Jungle)
        from config import config_workflows as cw
        from config.validation import validate_workflows
        from features import game_data
        step = [st for st in cw._DEFAULT_WORKFLOWS["target_upgrade"]["steps"]
                if st.get("name") == "Super Star 10x Chance 20"][0]
        self.assertTrue(validate_workflows({"wf": {"steps": [step]}}))
        with self.assertRaises(ValueError):
            validate_workflows({"wf": {"steps": [dict(step, veins_by_level="13:Mars")]}})
        cfg = workflows._target_cfg(step)
        targets._level_seen.pop(cfg["name"], None)
        stats = lambda lvl: {"stars_regular_upgrades_array": [13.0, 15.0, 20.0, 20.0, 20.0, 20.0, lvl, 0.0]}
        try:
            with mock.patch.object(game_data, "export", return_value={"stats": stats(12.0)}):
                self.assertEqual(targets.level_veins(cfg), "Jungle")
                self.assertEqual(targets.vein_farm_floor(targets.level_veins(cfg)), 66)
                targets._level_seen[cfg["name"]] = 13          # bought by the bot since the export
                self.assertEqual(targets.level_veins(cfg), "Volcano")
            with mock.patch.object(game_data, "export", return_value={"stats": stats(15.0)}):
                self.assertEqual(targets.level_veins(cfg), "Volcano")   # the export moved past it
            with mock.patch.object(game_data, "export", return_value=None):
                targets._level_seen.pop(cfg["name"], None)
                self.assertEqual(targets.level_veins(cfg), "Volcano")   # unknown: the step's veins
        finally:
            targets._level_seen.pop(cfg["name"], None)

    def test_export_index_marks_the_star_step_done(self):
        from features import game_data
        cfg = {"name": "Super Star 10x Chance 10", "export_key": "stars_regular_upgrades_array[6]",
               "export_done_at": 10}
        for level, done in ((9.0, False), (10.0, True)):
            stats = {"stars_regular_upgrades_array": [13.0, 15.0, 20.0, 20.0, 20.0, 20.0, level, 0.0]}
            with mock.patch.object(game_data, "export", return_value={"stats": stats}):
                self.assertIs(targets.export_done(cfg), done, level)


if __name__ == "__main__":
    unittest.main()
