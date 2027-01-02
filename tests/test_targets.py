"""Targeted upgrades (features/targets.py) and the floor -> ore map."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import cv2
import numpy as np

import config.app_state as state
from features import floor_auto, floors, ore_map, target_queue, targets, workflows
from features import floor_panel
from tests.frame_helpers import isolate_temp
from tests.target_helpers import make_cfg, queue_patch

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

    def test_platinize_row(self):
        # 2026-12-11 19:45: veins 37698/100e3, Tin/Copper/Mithril/Adamant ~1e9 of 6-18e12, gems 893/2500
        tpl = "workflows/targets/statues_gem_icon_tpl.png"
        row = targets.read_row(_img("statues_platinize_1_unmet.png"), tpl, "construct_platinize")
        self.assertIsNotNone(row)
        self.assertEqual(len(row["met"]), 6)
        self.assertEqual(row["met"], [False] * 6)
        self.assertFalse(row["lit"])
        self.assertLess(abs(row["buy"][1] - 665), 6)

    def test_build_w3_statue_row(self):
        # 2026-12-28: Jurassic veins 1.838e6/5.500e6 (read as 5.500e8 from the
        # narrowest box), Infernite and Blood-Onyx met, Omeletite short, Resinite met
        tpl = "workflows/targets/statues_gem_icon_tpl.png"
        img = _img("statues_build_w3_unmet.png")
        row = targets.read_row(img, tpl, "construct_platinize")
        self.assertEqual((row["met"], row["buy"], bool(row["lit"])),
                         ([False, True, True, False, True, False], (708, 800), False))
        self.assertEqual([float(f"{v:.4g}") for v in targets.read_needs(img, row, "construct_platinize")],
                         [5.5e6, 95e12, 65e12, 25e12, 10e12, 4000.0])

    def test_statue_list_scrolls_from_the_top_to_the_build_panel(self):
        tpl = "workflows/targets/statues_gem_icon_tpl.png"
        panel = _img("statues_build_w3_unmet.png")
        blank, top = panel.copy(), panel.copy()
        blank[690:940, 60:840] = 0                 # scrolled, no panel in view
        top[690:940, 60:840] = 0
        top[104:1360, 886:900] = 0
        top[105:549, 886:900] = 90                 # the thumb at the top of the list
        for start, want in ((panel, []), (blank, ["down", "up", "up"])):
            frames, drags = [top, blank, panel], []
            with mock.patch.object(targets, "scroll", side_effect=lambda d, **k: drags.append(d)):
                img, missing = targets._list_view(lambda: frames.pop(0) if len(frames) > 1 else frames[0],
                                                  lambda s: None, start, tpl, "construct_platinize")
            self.assertEqual((missing, drags), ("", want))
            self.assertIs(img, panel)

    def test_restore_skips_a_disabled_step(self):
        # 2026-12-11: the Jungle step was switched off while armed; a restart must not
        # restore its floor hold (now with the Platinize step, which is buy-only and
        # never holds).
        data = {"_armed": "platinize_statues", "_farm_floor": 8}
        with mock.patch.object(targets, "_load", return_value=data), queue_patch(), \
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
                                   make_cfg(page="construct_statues", name="g", row_template="workflows/targets/statues_gem_icon_tpl.png"))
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
                                   make_cfg(page="construct_statues", name="g", row_template="workflows/targets/statues_gem_icon_tpl.png"))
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
                                       make_cfg(page="workshop", name="g", row_template=TPL))
            return r[0], bought.call_count

        # The row is back on the frame read after the poll: no purchase.
        self.assertEqual(check(itertools.chain(itertools.repeat(blank, 11), [lit])),
                         ("Buy tapped, no visible change", 0))
        # Still gone on that frame: the purchase counts, as before.
        self.assertEqual(check(itertools.repeat(blank, 14)), ("bought", 1))
        # No frame to confirm it with: not counted (never a purchase on a guess).
        self.assertEqual(check(itertools.chain(itertools.repeat(blank, 11), [None])),
                         ("Buy tapped, no frame to confirm the row is gone", 0))

    def test_a_lit_buy_counts_when_the_panel_asks_for_the_next_amounts(self):
        """CodeRabbit, PR #279: with resources for two statues Buy stays lit after
        a build; it went uncounted and the next check built again."""
        first, second = _img("statues_build_w3_unmet.png"), _img("statues_platinize_1_unmet.png")
        row = {"cy": 665, "lit": True, "buy": (708, 591)}

        def check(needs_after):
            bought = mock.Mock(return_value=1)
            reads = {id(first): [5.0, 7.0, None], id(second): needs_after}
            with mock.patch.object(targets, "read_row", return_value=row), \
                    mock.patch.object(targets, "read_needs", side_effect=lambda im, r, pg: reads[id(im)]), \
                    mock.patch.object(targets, "_open_page", return_value=first), \
                    mock.patch.object(targets, "_close_page"), mock.patch.object(targets, "_save_crop"), \
                    mock.patch.object(targets, "_note_needs"), \
                    mock.patch.object(targets, "buy_armed", return_value=False), \
                    mock.patch.object(targets, "_add_bought", bought):
                r = targets.check_page(lambda: second, lambda *a: None, lambda s: None, lambda m: None,
                                       make_cfg(page="construct_platinize", name="g", row_template=TPL))
            return r[0], bought.call_count

        self.assertEqual(check([5.0, 9.0, None]), ("bought", 1))             # the next statue's cost
        self.assertEqual(check([5.0, 7.0, 3.0]), ("Buy tapped, no visible change", 0))
        self.assertEqual(check([None, None, 3.0]), ("Buy tapped, no visible change", 0))   # nothing read twice

    def test_lit_buy(self):
        pickaxe = cv2.imread(str(DATA / "upgrades_pickaxe_free.png"))
        self.assertTrue(targets.buy_lit(pickaxe, 752, 400))
        self.assertFalse(targets.buy_lit(_img("workshop_page.png"), 770, 413))

    def test_construct_tile(self):
        gray = cv2.cvtColor(_img("main_menu.png"), cv2.COLOR_BGR2GRAY)
        self.assertTrue(floors._found(gray, targets.TILES["construct_research"], targets.TILE_ROI, 0.85)["found"])
        self.assertTrue(floors._found(gray, targets.TILES["workshop"], targets.TILE_ROI, 0.85)["found"])

    def test_panel_current_floor(self):
        self.assertEqual(floor_panel.panel_current_floor(_img("floor_panel_on_29.png")), 29)
        self.assertEqual(floor_panel.panel_current_floor(_img("floor_panel_on_9.png")), 9)

    def test_panel_world(self):
        self.assertEqual(floor_panel.panel_world(_img("floor_panel_on_29.png")), 1)
        self.assertEqual(floor_panel.panel_world(_floor_img("floor_panel_world2_current_44.png")), 2)
        self.assertEqual(floor_panel.panel_world(_floor_img("floor_panel_world2_locked.png")), 2)
        self.assertIsNone(floor_panel.panel_world(_img("main_menu.png")))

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
        self.assertIn(floor_panel.WORLD3_TAB, taps)
        self.assertIn(floor_panel.floor_button(1), taps)

    def test_world3_panel_reads(self):
        world3 = _floor_img("floor_panel_world3_73_74.png")
        world2 = _floor_img("floor_panel_world2_current_55_w3_open.png")
        self.assertEqual(floor_panel.panel_world(world3), 3)
        self.assertEqual(floor_panel.panel_max_floor(world3), 74)      # was 86 ("42 per world")
        self.assertIsNone(floor_panel.panel_current_floor(world3))     # the miner is on 55
        self.assertEqual((floor_panel.panel_world(world2), floor_panel.panel_current_floor(world2),
                          floor_panel.panel_max_floor(world2)), (2, 55, 72))
        self.assertEqual([floor_panel.tab_open(world2, w) for w in (1, 2, 3, 4)], [True, True, True, False])

    def test_the_deepest_floor_read_follows_a_full_tab_to_the_next_world(self):
        world2 = _floor_img("floor_panel_world2_current_55_w3_open.png")
        world3 = _floor_img("floor_panel_world3_73_74.png")
        mine = _floor_img("mine_deepest_floor.png")
        shots = iter([world3, world3, mine, mine, mine])
        taps = []
        old = floors.S._max_floor
        try:
            floors.S._max_floor = None
            with mock.patch.object(floors, "_open_panel", return_value=world2), \
                    mock.patch.object(floors, "_note_panel"), \
                    mock.patch.object(floors, "close_floor_select"):
                value = floors._read_max_floor(lambda: next(shots, None), lambda *xy: taps.append(xy),
                                               lambda _s: None)
            self.assertEqual(value, 74)
            self.assertEqual(floors.S._max_floor, 74)
            self.assertIn(floor_panel.WORLD3_TAB, taps)
        finally:
            floors.S._max_floor = old

    def test_the_sign_read_waits_for_its_own_tab(self):
        # owner 2026-12-20: "Star chasing might be confused with w3 tab": the
        # panel opens on World 3; a tab switch that does not show is no read
        world3 = _floor_img("floor_panel_world3_73_74.png")
        world2 = _floor_img("floor_panel_world2_current_55_w3_open.png")
        taps = []
        self.assertIsNone(floors._show_tab(lambda: world3, lambda *xy: taps.append(xy), lambda _s: None, 1))
        self.assertEqual(taps, [floor_panel.WORLD1_TAB, floor_panel.WORLD1_TAB])     # one more tap, then give up
        self.assertIs(floors._show_tab(lambda: world2, lambda *xy: None, lambda _s: None, 2), world2)
        old = (floors.S._sign_floors, floors.S._max_floor)
        try:
            floors.S._sign_floors, floors.S._max_floor = (47, 53), 75
            with mock.patch.object(floors, "_open_panel", return_value=world3), \
                    mock.patch.object(floors, "_note_panel"):
                out = floors._read_sign_panel(lambda: world3, lambda *xy: None, lambda _s: None)
            self.assertEqual(out, (None, 1))
            self.assertEqual(floors.S._sign_floors, (47, 53))      # the remembered list stays
        finally:
            floors.S._sign_floors, floors.S._max_floor = old

    def test_a_locked_target_world_keeps_the_old_wait(self):
        # A locked world draws no floor buttons: the poll runs to the old 0.8 s
        # and the move continues as before (read only, never fails).
        locked = _floor_img("floor_panel_world2_locked.png")
        mine = _floor_img("mine_deepest_floor.png")
        result, taps = self.run_move(50, [locked] * 3 + [mine] * 3)
        self.assertEqual(result, "moved to floor 50 (was None)")
        self.assertIn(floor_panel.floor_button(50 - floors.WORLD1_LAST), taps)


class PickaxeOnlyBuyingTest(unittest.TestCase):
    """CodeRabbit PR #122: in World 3 the Upgrade Pickaxe row costs the world's
    first bar (Omeletite), so pickaxe-only buying would spend an armed World 3
    target's bar; it stays for targets paying a World 1/2 bar."""

    def check(self, step):
        with mock.patch.object(targets, "armed_name", return_value=step["name"]), \
                queue_patch(step):
            return targets.armed_pickaxe_only()

    def test_world3_bar_targets_buy_no_pickaxe(self):
        self.assertFalse(self.check(make_cfg(name="W3", page="upgrades", costs=["Omeletite"])))
        self.assertTrue(self.check(make_cfg(name="W2", page="upgrades", costs=["Pinnaclite"])))
        self.assertFalse(self.check(make_cfg(name="Shop", costs=["Lapis", "Quartz", "Glacialite"])))


class TargetFlowTest(unittest.TestCase):
    CFG = make_cfg()

    def setUp(self):
        isolate_temp(self, "targets-flow-")
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(targets, "_PROGRESS", Path(self.tmp.name) / "targets.json")
        self.patch.start()
        targets.release()
        targets._charges.clear()
        targets._blocked_until.clear()
        targets._vein_farm.clear()
        targets._collected.clear()
        targets._buy_only_next.clear()
        floors.reset_after_prestige()
        self.queue = queue_patch(self.CFG)
        self.queue.start()

    def tearDown(self):
        self.queue.stop()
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
            floors.S._max_floor = 31
            r = targets.tick(lambda: mine, lambda *a: None, lambda s: None, logs.append, self.CFG)
            self.assertIn("climbing", r)
            self.assertEqual(state.target_hold, "t")                 # prestige held already
            self.assertIsNone(state.target_floor)                    # floor Auto still climbs
            self.assertEqual(workflows._eval_condition({"kind": "target_farming"}, {}, True, "false"), (False, False))
            floors.S._max_floor = 42
            r = targets.tick(lambda: mine, lambda *a: None, lambda s: None, logs.append, self.CFG)
        # Owner 2026-12-19: the LAST missing cost (Cranium) is farmed, not the
        # floor with the most unmet bars (40).
        self.assertIn("floor 42 for ['Cranium']", r)
        self.assertEqual(moves, [])                              # the floor actuator moves
        self.assertEqual(state.target_floor, 42)
        self.assertEqual(floor_auto._blocked(), "holding the floor for target_farm")
        self.assertEqual(workflows._eval_condition({"kind": "target_farming"}, {}, True, "false"), (True, False))

    def test_next_floor_when_a_cost_is_met(self):
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        mine = _img("mine_bombs_1029.png")
        floors.S._max_floor = 42
        page = {"met": [True, False, False], "lit": False, "cy": 371, "buy": (770, 413)}
        with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)), \
                mock.patch.object(targets, "move_to", return_value="moved to floor 42"):
            targets.tick(lambda: mine, lambda *a: None, lambda s: None, lambda m: None, self.CFG)
        self.assertEqual(state.target_floor, 42)

    def test_climbs_when_the_farm_floor_is_not_reached(self):
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        floors.S._max_floor = 40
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

    def test_bars_are_farmed_while_gems_are_short(self):
        """Owner 2026-12-19 (Platinize 9, Tin): the short bars are farmed while the
        gems are short; a short vein box of a zone without a farm floor waits."""
        cfg = dict(self.CFG, costs=["Valley veins", "Tin", "Frostbite", "Icebloom", "Pinguinus", "gems"],
                   page="construct_platinize")
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        page = {"met": [True, False, True, True, False, False], "lit": False, "cy": 469, "buy": (708, 395)}
        with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)), \
                mock.patch.object(floors.S, "_max_floor", 72):
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None,
                             lambda m: None, cfg)
        self.assertNotIn("waiting", r)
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
        self.assertEqual(r, "waiting for veins")
        targets._blocked_until.clear()

    def test_only_gems_short_releases_for_the_next_target(self):
        """Owner 2026-12-19: Volcano Vein Spawn Rate 2x had Cyrogem and
        Pinnaclite met (1.2e10/8.75e9) with gems short, and kept farming
        Pinnaclite on floor 72. Only gems short: the hold is freed, the step
        only looks to buy, and later steps are not queued behind it."""
        cfg = dict(self.CFG, name="spawn", costs=["gems", "Cyrogem", "Pinnaclite"],
                   page="construct_research")
        targets._charges.update({"plenty": 7000, "transmuter": 7000})
        logs = []
        page = {"met": [None, True, True], "lit": False, "cy": 469, "buy": (770, 550)}   # gems unknown (data)
        with mock.patch.object(targets, "check_page", return_value=("short by the data", page, False)), \
                mock.patch.object(floors, "target_yield", return_value=""), \
                mock.patch.object(floors.S, "_max_floor", 72):
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None,
                             logs.append, cfg)
        self.assertIn("collected (", r)
        self.assertFalse(targets.holding_prestige())
        self.assertIsNone(getattr(state, "target_floor", None))
        self.assertEqual(targets.armed_name(), "")
        self.assertTrue(targets.is_collected("spawn"))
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
        self.assertIn("collected (", r)
        look.assert_called_once()
        self.assertFalse(targets._armed)
        self.assertTrue(targets.is_collected("spawn"))

        # A bar spent meanwhile: the wait ends and the step arms as usual.
        targets._buy_only_next.clear()
        with mock.patch.object(targets, "check_page",
                               return_value=("not affordable yet", dict(page, met=[False, True, False]), False)), \
                mock.patch.object(targets, "_data_check", return_value=None):
            targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None,
                         logs.append, cfg)
        self.assertFalse(targets.is_collected("spawn"))
        self.assertFalse(targets._armed)

    def test_short_veins_without_a_farm_floor_release(self):
        cfg = dict(self.CFG, costs=["Mars veins", "Lapis", "Quartz"], page="construct_research")   # no farm floor
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        page = {"met": [False, False, False], "lit": False, "cy": 469, "buy": (770, 550)}
        with mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)):
            r = targets.tick(lambda: _img("mine_bombs_1029.png"), lambda *a: None, lambda s: None, lambda m: None, cfg)
        self.assertEqual(r, "waiting for veins")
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
        cfg = dict(self.CFG, costs=["Space veins", "Meteorite", "gems"], page="construct_statues")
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
        cfg = dict(self.CFG, name="g8", costs=["Virtual veins", "VR-Tin", "gems"], page="construct_statues")
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        page = {"met": [False, True, False], "lit": False, "cy": 469, "buy": (708, 400)}
        floors.S._max_floor = 72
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
            self.assertIn("only gems short", r)
            self.assertFalse(targets.holding_prestige())
            self.assertEqual(state.target_veins, "")
        finally:
            targets._vein_short.clear()
            targets._blocked_until.clear()

    def test_short_veins_go_to_the_star_floor_of_the_zone(self):
        # Owner 2027-01-02: a floor of the vein zone with a star now goes before
        # the zone's farm floor; stars outside the zone or not reached do not.
        cases = [((21,), 72, 21), ((20, 22), 72, 22), ((12, 30), 72, 24), ((), 72, 24),
                 ((21,), 23, None)]             # farm floor 24 not reached: keep climbing
        for signs, deepest, want in cases:
            with self.subTest(signs=signs, deepest=deepest), \
                    mock.patch.object(targets.floors.S, "_sign_floors", signs), \
                    mock.patch.object(targets.floors.S, "_sign_names", {}), \
                    mock.patch.object(targets.floors, "star_priority", return_value=()), \
                    mock.patch.object(targets.floors.S, "_max_floor", deepest):
                try:
                    targets._go_farm(None, None, None, lambda m: None, self.CFG, 24, ["Virtual veins"], veins="Virtual")
                    self.assertEqual(state.target_floor, want)
                finally:
                    targets.release()

    def test_a_maxed_star_still_counts_for_the_veins(self):
        from features import zodiac
        with mock.patch.object(floors.S, "_sign_floors", (20, 22)), \
                mock.patch.object(floors.S, "_sign_names", {20: "aries", 22: "leo"}), \
                mock.patch.object(floors, "star_priority", return_value=()):
            with mock.patch.object(zodiac, "maxed_signs", return_value=frozenset({"leo"})):
                self.assertEqual(targets.vein_star_floor("Virtual", 72), 20)
            with mock.patch.object(zodiac, "maxed_signs", return_value=frozenset({"leo", "aries"})):
                self.assertEqual(targets.vein_star_floor("Virtual", 72), 22)

    def test_a_bar_farm_ignores_the_stars(self):
        with mock.patch.object(floors.S, "_sign_floors", (21,)), mock.patch.object(floors.S, "_max_floor", 72):
            targets._go_farm(None, None, None, lambda m: None, self.CFG, 24, ["VR-Tin"])
            self.assertEqual(state.target_floor, 24)

    def test_after_a_restart_on_a_star_floor_the_farm_floor_counts_as_reached(self):
        def sync(_log=None):
            floors.S._max_floor = 72
        targets._set_saved("_farm_floor", 21)
        with mock.patch.object(floors.S, "_max_floor", None), \
                mock.patch.object(floors, "sync_max_floor", side_effect=sync):
            targets._go_farm(None, None, None, lambda m: None, self.CFG, 24, ["Virtual veins"], veins="Virtual")
            self.assertEqual(state.target_floor, 24)

    def test_bars_are_farmed_before_the_veins(self):
        cfg = dict(self.CFG, name="g8", costs=["Virtual veins", "VR-Tin", "gems"], page="construct_statues")
        targets._charges.update({"plenty": 1029, "transmuter": 1029})
        page = {"met": [False, False, True], "lit": False, "cy": 469, "buy": (708, 400)}
        floors.S._max_floor = 72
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
        floors.S._max_floor = 30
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

    def test_bomb_count_condition(self):
        mine = _img("mine_bombs_1029.png")                       # panel open: Basic 169, Chain 82
        with mock.patch.object(workflows, "get_screen", return_value=(mine, None, None)):
            ev = lambda c: workflows._eval_condition(c, {}, True, "false")[0]
            self.assertTrue(ev({"kind": "bomb_count_gt", "bomb": "basic", "value": 100}))
            self.assertFalse(ev({"kind": "bomb_count_gt", "bomb": "basic", "value": 700}))
            self.assertFalse(ev({"kind": "bomb_count_gt", "bomb": "chain", "value": 700}))
            self.assertFalse(ev({"kind": "bomb_count_gt", "bomb": "nope", "value": 1}))

    def test_prestige_held_right_after_a_restart(self):
        targets._set_armed_saved("t")
        state.target_hold = ""                                   # the targets have not run yet
        with mock.patch.object(state, "workflows", {"target_upgrade": {"enabled": True}}, create=True):
            workflows._last_click_template_missed = False
            workflows._step_prestige_check({}, {})
            self.assertTrue(workflows._last_click_template_missed)
            with queue_patch():                                   # switched off in the list: prestige free
                self.assertEqual(workflows._saved_target_enabled(), "")
        with mock.patch.object(state, "workflows", {"target_upgrade": {"enabled": False}}, create=True):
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




    CHALLENGE = make_cfg(name="Challenge: mine floor 61", page="challenge", costs=["Macawrock"], min_charges=300)

    def test_a_restart_does_not_leave_the_challenge_climbing(self):
        """2026-12-18: after a restart floors.S._max_floor is None; the challenge
        takes the run's deepest floor from econ (floors.sync_max_floor) instead
        of waiting for a climb that star following never makes."""
        import numpy as np
        from features import challenges, econ
        img = np.zeros((1600, 900, 3), np.uint8)
        saved = getattr(state, "target_floor", None)
        self.addCleanup(lambda: setattr(state, "target_floor", saved))
        self.assertIsNone(floors.S._max_floor)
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
    def test_workshop_costs_on_two_lines_are_read(self):
        # 2026-12-28: "11.96e12/" over "31.31e12" since the game shows four digits
        x1, y1, x2, y2 = targets.LAYOUTS["workshop"]["crop"]
        for name, met, needs in (("bomb_damage", [False, False, True], [31.31e12] * 3),
                                 ("hamburger", [False, False, False], [40.10e12, 30.10e12, 20.10e12]),
                                 ("morph_chance", [False, True, False], [22.46e12, 33.16e12, 43.86e12])):
            img = np.zeros((1600, 900, 3), np.uint8)
            img[800 + y1:800 + y2, x1:x2] = cv2.imread(str(DATA / f"workshop_w3_two_line_{name}.png"))
            read = targets.read_needs(img, {"cy": 800, "met": met}, "workshop")
            self.assertEqual([round(v / 1e10) for v in read], [round(v / 1e10) for v in needs], name)
            # an amount that disagrees with the box colour is not kept
            self.assertIsNone(targets.read_needs(img, {"cy": 800, "met": [not met[0]] + met[1:]}, "workshop")[0])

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
        # The buy table's `none` row is this rule since the condition kind went (S7).
        name = targets.armed_name()
        return bool(name) and not targets.waiting_nonbar(name)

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

    CFG = make_cfg()
    STEP = {"type": "build_targets"}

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
        self.queue = queue_patch(self.CFG)
        self.queue.start()
        self.addCleanup(self.queue.stop)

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
        self.assertEqual(target_queue.idle(), "1 done")
        self.assertEqual(self.run_wf([self.STEP]), ("ok", False))

    def test_a_target_that_may_act_takes_the_lock(self):
        self.assertEqual(target_queue.idle(), "")
        self.assertEqual(self.run_wf([self.STEP]), ("busy", True))

    def test_done_but_still_holding_runs(self):
        """The done path releases the hold; that run must still happen."""
        targets._add_bought("t")
        with mock.patch.object(state, "target_hold", "t", create=True):
            self.assertEqual(targets.idle_reason(self.CFG), "")

    def test_yielding_and_waiting(self):
        cfg = self.CFG
        with mock.patch.object(floors, "target_yield", return_value="the star buff is on"):
            self.assertTrue(targets.idle_reason(cfg).startswith("yielding the floor"))
            with mock.patch.object(state, "target_hold", "t", create=True):
                self.assertEqual(targets.idle_reason(cfg), "")       # it gives the floor back: runs
        targets._blocked_until["t"] = __import__("time").time() + 100
        self.assertEqual(targets.idle_reason(cfg), "waiting for its next look")
        targets._blocked_until["t"] = 0
        self.assertEqual(targets.idle_reason(cfg), "")

    def test_other_step_types_and_challenges_run(self):
        targets._add_bought("t")
        self.assertEqual(self.run_wf([self.STEP, {"type": "wait", "seconds": 1}]), ("busy", True))
        with queue_patch(make_cfg(page="challenge", level=2)):
            self.assertEqual(target_queue.idle(), "")


class BuyOnlyTest(unittest.TestCase):
    """Owner 2026-12-13: a buy-only target (farm: false, the platinized
    statues) only opens its row and buys it; something else gathers the
    costs. It holds nothing, waits behind nothing but its own page, and
    applies its on_done settings once bought."""

    CFG = make_cfg(name="Plat 1", page="construct_platinize", farm=False, check_every_s=900,
                   costs=["Stone veins", "Tin", "Copper", "Mithril", "Adamant", "gems"],
                   on_done={"stars": {"STAR_PRIORITY": ["deepest"]}, "bombs": {"BOMB_EXCESS_CLEAR": True}})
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
        self.cfg = self.CFG
        self.queue = queue_patch(self.CFG)
        self.queue.start()
        self.addCleanup(self.queue.stop)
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

    def test_run_now_ends_the_back_off(self):
        soon = __import__("time").time() + 1800
        for origin, waiting in (("timer", True), ("manual", False)):
            targets._blocked_until["Plat 1"] = targets._buy_only_next["Plat 1"] = soon
            with mock.patch.object(workflows, "_current_run_origin", return_value=origin), \
                    mock.patch.object(workflows, "_game_io", return_value=(None, None, None)), \
                    mock.patch.object(target_queue, "run"):
                workflows._step_build_targets({}, {})
            self.assertEqual("Plat 1" in targets._blocked_until, waiting, origin)
            self.assertEqual("Plat 1" in targets._buy_only_next, waiting, origin)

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
            return {"live": [{"key": "STAR_PRIORITY", "old": ["stone"], "new": ["deepest"]}], "restart": []}

        with mock.patch("web.config_api.patch_settings", side_effect=patch_settings):
            def buy(*a):
                targets._add_bought("Plat 1")
                return "bought", self.ROW, True
            with mock.patch.object(targets, "check_page", side_effect=buy), \
                    mock.patch.object(floors, "target_yield", return_value=""):
                r = targets.tick(lambda: self.mine, lambda *a: None, lambda s: None, self.logs.append, self.cfg)
            self.assertEqual(r, "done (Plat 1)")
            self.assertEqual(calls, [self.CFG["on_done"]])
            self.assertIn("on_done applied (STAR_PRIORITY ['stone'] -> ['deepest'])", self.logs[-1])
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
        self.assertEqual(target_queue.idle(), "1 done")
        with mock.patch("web.config_api.patch_settings") as again:
            targets.tick(lambda: self.mine, None, None, self.logs.append, self.cfg)
        again.assert_not_called()
        targets._on_done_retry["Plat 1"] = 0                           # the back-off ran out
        self.assertEqual(targets.idle_reason(self.cfg), "")
        with mock.patch("web.config_api.patch_settings", return_value={"live": [], "restart": []}):
            targets.tick(lambda: self.mine, None, None, self.logs.append, self.cfg)
        self.assertFalse(targets.on_done_pending(self.cfg))

    def test_on_done_validation(self):
        from config.validation import check_live_settings
        check_live_settings(self.CFG["on_done"], "p")
        for bad in ([], {"stars": {"STAR_PRIORITY": ["nope"]}}, {"bombs": {"STAR_PRIORITY": ["deepest"]}},
                    {"stars": {"STAR_PRIORITY": "deepest"}}, {"stars": {"STAR_PRIORITY": ["w1", "w1"]}},
                    {"tapping": {"TAP_HOLD_MS": 5}}, {"stars": {}}, {"stars": {"NOPE": 1}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_live_settings(bad, "p")

    def test_on_done_numbers_keep_the_registry_bounds(self):
        from config import registry
        from config.validation import check_live_settings
        num = next(s_ for s_ in registry.SETTINGS if s_.key in registry.LIVE_KEYS and s_.kind == "int"
                   and s_.min is not None)
        check_live_settings({num.section: {num.key: num.min}}, "p")
        for bad in (num.min - 1, float("nan"), float("inf"), float("-inf"), True, "1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_live_settings({num.section: {num.key: bad}}, "p")
        flt = next((s_ for s_ in registry.SETTINGS if s_.key in registry.LIVE_KEYS and s_.kind == "float"), None)
        if flt is not None:                 # NaN passes every bound comparison: isfinite must catch it
            for bad in (float("nan"), float("inf")):
                with self.subTest(key=flt.key, bad=bad), self.assertRaises(ValueError):
                    check_live_settings({flt.section: {flt.key: bad}}, "p")

class LastMissingResourceTest(unittest.TestCase):
    """Owner 2026-12-19: a target farms the LAST missing resource in its cost
    list (bars and veins alike), because of how the Void drone works; and the
    next two targets, Volcano Vein Spawn Rate 2x and the World 3 Monument."""

    PLAT9 = {"costs": ["Valley veins", "Tin", "Frostbite", "Icebloom", "Pinguinus", "gems"]}
    VOLCANO = {"costs": ["Jungle veins", "Infernite", "Blood-Onyx"]}
    MONUMENT = {"costs": ["Valley veins", "Jungle veins", "Volcano veins", "gems"]}
    SPAWN = {"costs": ["gems", "Cyrogem", "Pinnaclite"]}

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

    def workshop_check(self, frames, row="workshop_w3_morph_chance"):
        """check_page on a Workshop list showing `frames` in turn (the last one stays)."""
        frames, drags, taps = [_img(f) for f in frames], [], []
        cfg = make_cfg(name="w3", page="workshop", row_template=f"workflows/targets/{row}_tpl.png")
        with mock.patch.object(targets, "scroll", side_effect=lambda d, **k: drags.append(d)), \
                mock.patch.object(targets, "_open_page", return_value=frames.pop(0)), \
                mock.patch.object(targets, "_close_page"), mock.patch.object(targets, "_save_missing"):
            result = targets.check_page(lambda: frames.pop(0) if len(frames) > 1 else frames[0],
                                        lambda *a: taps.append(a), lambda s: None, lambda m: None, cfg)
        self.assertEqual(taps, [])
        return result, drags

    def test_workshop_left_scrolled_into_its_blank_tail(self):
        # 2026-12-27: an agent job left the list there; every W3 row read as missing.
        blank, top = "workshop_scrolled_blank.png", "workshop_w3_pickaxe_damage_0_33.png"
        for row in ("workshop_w3_morph_chance", "workshop_w3_bomb_damage", "workshop_w3_pickaxe_damage"):
            (result, found, _), drags = self.workshop_check([blank, blank, top, top], row)
            self.assertEqual((result, found["met"]), ("not affordable yet", [False] * 3), row)
            self.assertEqual(drags, ["down", "down"], row)

    def test_workshop_row_in_view_does_not_scroll(self):
        (result, _, _), drags = self.workshop_check(["workshop_w3_pickaxe_damage_0_33.png"] * 2)
        self.assertEqual((result, drags), ("not affordable yet", []))

    def test_workshop_top_never_reached_is_no_missing_row(self):
        (result, row, _), drags = self.workshop_check(["workshop_scrolled_blank.png"] * 2)
        self.assertEqual((result, row), (targets.SCAN_INCOMPLETE, None))
        self.assertEqual(drags, ["down"] * targets.WORKSHOP_TOP_DRAGS)

    def test_workshop_row_missing_after_a_search_from_the_top(self):
        (result, row, _), drags = self.workshop_check(["workshop_page.png"] * 2)      # World 1/2 rows only
        self.assertEqual((result, row), ("row not found on the page", None))
        self.assertEqual(drags, ["up"] * targets.WORKSHOP_SCAN_DRAGS)

    def test_workshop_covered_list_is_not_dragged(self):
        (result, _, _), drags = self.workshop_check(["mine_bombs_1029.png"] * 2)
        self.assertEqual((result, drags), (targets.SCAN_INCOMPLETE, []))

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

    def test_monument_tick_farms_volcano_veins_first(self):
        cfg = make_cfg(name="m", page="construct_monuments", min_charges=0, **self.MONUMENT)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        page = {"met": [True, False, False, False], "lit": False, "cy": 807, "buy": (650, 1081)}
        with mock.patch.object(targets, "_PROGRESS", Path(tmp.name) / "t.json"), \
                queue_patch(cfg), \
                mock.patch.object(targets, "check_page", return_value=("not affordable yet", page, False)), \
                mock.patch.object(targets, "_read_charges",
                                  side_effect=lambda _i: targets._charges.update(plenty=0, transmuter=0)), \
                mock.patch.object(floors, "target_yield", return_value=""), \
                mock.patch.object(floors.S, "_max_floor", 72):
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

    MON = make_cfg(name="monument", label="World 3 Monument", page="construct_monuments",
                   costs=["Valley veins", "Jungle veins", "Volcano veins", "gems"])
    UPG = make_cfg(name="Fuel", page="upgrades", row="w2_fuel_save_chance", level=13, costs=["Infernite"])
    PLAT = make_cfg(name="plat 9", page="construct_platinize",
                    costs=["Valley veins", "Tin", "Frostbite", "Icebloom", "Pinguinus", "gems"])

    def setUp(self):
        from features import game_data
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.balances = {}
        for p in (mock.patch.object(targets, "_PROGRESS", Path(self.tmp.name) / "t.json"),
                  queue_patch(self.MON, self.UPG, self.PLAT),
                  mock.patch.object(game_data, "prestiged_at", return_value=0.0),
                  mock.patch.object(game_data, "balance",
                                    side_effect=lambda res, max_age_s=None, now=None: self.balances.get(res))):
            p.start()
            self.addCleanup(p.stop)
        targets._note_needs("monument", [750e3, 750e3, 750e3, 7500.0])
        targets._note_needs("plat 9", [850e3, 1e16, 3.47e12, 3.33e12, 3.08e12, 4500.0])
        self.cfg = self.PLAT
        self.balances.update({"Valley veins": 7e6, "Tin": 1.1e16, "Frostbite": 4e12, "Icebloom": 4e12,
                              "Pinguinus": 4e12})

    def test_the_no_gold_pickaxe_row_claims_no_gold(self):
        # CodeRabbit PR #122: its zero gold need is kept as 0, never "unknown",
        # and the row claims no gold even before its costs were read
        from features import upgrade_rows
        step = make_cfg(name="Upgrade Pickaxe 102", page="upgrades", row=upgrade_rows.PICKAXE_ROW,
                        level=102, costs=["Omeletite"])
        self.assertEqual(targets._claims(step), {"Omeletite": None})
        targets._note_upgrade_needs("Upgrade Pickaxe 102", 92, 53.7e9, 0.0)
        self.assertEqual(targets._load()[targets.NEEDS_KEY]["Upgrade Pickaxe 102"]["gold_need"], 0.0)
        with mock.patch.object(targets, "level_read", return_value=92):
            self.assertEqual(targets._claims(step), {"Omeletite": None})    # the icon was not read at 92
            targets._note_read_bar("Upgrade Pickaxe 102", "Omeletite", 92)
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
        targets._add_bought("monument")           # done: it no longer claims anything
        self.assertEqual(targets.purchase_held(self.cfg), "")

    def test_the_first_target_is_never_held(self):
        cfg = self.MON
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

    def test_telescope_row_and_the_two_line_amount(self):
        img, page = _img("stargazing_upgrades_super_star_10x_unmet.png"), "stargazing_upgrades"
        row = targets.read_row(img, targets.catalog.BY_ID["upgrade_telescope"].template, page)
        self.assertLess(abs(row["cy"] - 418), 4)
        self.assertEqual((row["met"], bool(row["lit"])), ([False], False))
        self.assertLess(abs(row["buy"][1] - 546), 6)
        star = targets.read_row(img, self.STAR_TPL, page)
        self.assertEqual(targets.read_needs(img, star, page), [1.00e6])

    def test_capper_upper_row(self):
        img, page = _img("stargazing_upgrades_capper_upper_unmet.png"), "stargazing_upgrades"
        tpl = targets.catalog.BY_ID["capper_upper"].template
        row = targets.read_row(img, tpl, page)             # 65.34e6/500.0e6 Jurassic veins
        self.assertLess(abs(row["cy"] - 736), 4)
        self.assertEqual((row["met"], bool(row["lit"])), ([False], False))
        self.assertLess(abs(row["buy"][1] - 864), 6)
        # the dimmed "3" of 65.34e6 scores 0.84 (0.85 is needed): no amount, never a wrong one
        self.assertIn(targets.read_needs(img, row, page), ([None], [500.0e6]))
        telescope = targets.read_row(img, targets.catalog.BY_ID["upgrade_telescope"].template, page)
        self.assertLess(abs(telescope["cy"] - 418), 4)     # the two rows do not match each other
        other = _img("stargazing_upgrades_super_star_10x_unmet.png")
        self.assertIsNone(targets.read_row(other, tpl, page))

    def test_research_costs_with_four_digits(self):
        img = _img("research_industrial_veins_four_digits.png")
        row = {"cy": 469, "met": [False] * 3}
        want = [92.5e6, 52.5e12, 52.5e12]
        self.assertEqual(targets.read_needs(img, row, "construct_research"), want)
        # with the colour unknown a clipped "52" or "52.50" must not pass for the need
        row["met"] = [None] * 3
        self.assertEqual(targets.read_needs(img, row, "construct_research"), want)
        with mock.patch.object(targets, "COST_WIDEN_PX", 60):
            self.assertEqual(targets.read_needs(img, row, "construct_research"), [None] * 3)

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

        cfg = make_cfg(name="star", page="stargazing_upgrades", row_template=self.STAR_TPL, costs=["Jungle veins"])
        with mock.patch.object(targets, "_save_crop"), mock.patch.object(targets, "_note_needs"):
            result, row, bought = targets.check_page(lambda: frames[cur[0]].copy(), tap, lambda s: None,
                                                     lambda m: None, cfg)
        self.assertEqual(result, "not affordable yet")
        self.assertFalse(bought)
        self.assertIn(targets.TABS["stargazing_upgrades"], taps)
        self.assertEqual(cur[0], "mine")             # closed with the shared X

class RomanJurassicAndWorkshopW3TargetsTest(unittest.TestCase):
    """Owner 2026-12-27: Hamburger Bonus, Plenty Bomb Multi, Jurassic Vein Spawn
    Rate and Unlock Roman Zone Veins. Frames captured 17:31 on saturn."""
    SHOP = "workshop_w3_hamburger_plenty_0_35.png"
    RESEARCH = "research_roman_veins_jurassic_spawn_unmet.png"
    ROWS = {"workshop_w3_turns_ores_gold": (SHOP, 706), "workshop_w3_hamburger_bonus": (SHOP, 898), "workshop_w3_plenty_bomb_multi": (SHOP, 1090),
            "unlock_roman_veins": (RESEARCH, 550), "jurassic_vein_spawn_rate": (RESEARCH, 850)}
    NEEDS = {"unlock_roman_veins": [20.5e6, 7.5e12, 7.5e12],
             "jurassic_vein_spawn_rate": [1500.0, 25.5e12, 25.5e12]}

    def test_each_row_reads_with_its_own_buy_button(self):
        for upgrade_id, (frame, buy_y) in self.ROWS.items():
            with self.subTest(upgrade_id):
                up, img = targets.catalog.BY_ID[upgrade_id], _img(frame)
                row = targets.read_row(img, up.template, up.page, up.label_dy)
                self.assertIsNotNone(row)
                self.assertLess(abs(row["buy"][1] - buy_y), 6)
                self.assertEqual(row["met"], [False] * 3)
                self.assertFalse(row["lit"])
                if upgrade_id in self.NEEDS:
                    self.assertEqual(targets.read_needs(img, row, up.page), self.NEEDS[upgrade_id])

    def test_a_label_is_not_found_on_the_other_pages(self):
        for upgrade_id, (frame, _y) in self.ROWS.items():
            up = targets.catalog.BY_ID[upgrade_id]
            for other in ("workshop_page.png", "workshop_w3_bomb_damage_3_29.png", "workshop_w3_pickaxe_damage_0_33.png",
                          "research_jurassic_veins_unmet.png", "research_volcano_spawn_rate_unmet.png",
                          "research_jungle_spawn_rate_unmet.png", self.SHOP, self.RESEARCH):
                if (upgrade_id, other) == ("workshop_w3_turns_ores_gold", "workshop_w3_bomb_damage_3_29.png"):
                    row = targets.read_row(_img(other), up.template, up.page)     # that frame shows the row too
                    self.assertLess(abs(row["buy"][1] - 1080), 6)
                elif other != frame:
                    with self.subTest(upgrade_id, other=other):
                        self.assertIsNone(targets.read_row(_img(other), up.template, up.page))

    def test_sushi_fishing_ticks_row(self):
        """Seen 2027-01-02 at Obelisk 58, 0/32, below three other World 3 rows."""
        img, page = _img("workshop_w3_sushi_0_32.png"), "workshop"
        sushi = targets.catalog.BY_ID["workshop_w3_sushi_fishing_ticks"]
        row = targets.read_row(img, sushi.template, page)
        self.assertEqual((row["met"], bool(row["lit"])), ([True, True, False], False))
        ys = [row["buy"][1]]
        for upgrade_id in ("workshop_w3_plenty_bomb_multi", "workshop_w3_turns_ores_gold", "workshop_w3_pickaxe_damage"):
            ys.append(targets.read_row(img, targets.catalog.BY_ID[upgrade_id].template, page)["buy"][1])
        for below, above in zip(ys, ys[1:]):
            self.assertLess(abs(below - above - 192), 6)           # one row apart: no label matches another's row
        for other in (self.SHOP, "workshop_page.png", "workshop_w3_bomb_damage_3_29.png"):
            self.assertIsNone(targets.read_row(_img(other), sushi.template, page))
        self.assertEqual(targets.pick_resource({"costs": list(sushi.costs)}, row["met"]), ("bar", "MVPD-1988"))

    def test_the_label_names_the_zone(self):
        """The whole title "Unlock Roman Zone Veins" scored 0.92 on "Unlock Beach
        Zone Veins" (same length), so the crop is the zone's name only."""
        img = _img("research_after_deepsea.png")
        for upgrade_id in ("unlock_roman_veins", "jurassic_vein_spawn_rate"):
            up = targets.catalog.BY_ID[upgrade_id]
            self.assertIsNone(targets.read_row(img, up.template, up.page), upgrade_id)
        jurassic = targets.catalog.BY_ID["unlock_jurassic_veins"]
        self.assertIsNone(targets.read_row(_img(self.RESEARCH), jurassic.template, jurassic.page))

    def test_short_jurassic_veins_are_farmed_on_floor_78(self):
        cfg = {"costs": list(targets.catalog.BY_ID["unlock_roman_veins"].costs)}
        self.assertEqual(targets.pick_resource(cfg, [False, True, True]), ("veins", "Jurassic", 78))
        self.assertEqual(targets.pick_resource(cfg, [False, False, False]), ("bar", "Arcusite"))


class VeinResearchTargetsTest(unittest.TestCase):
    """Owner 2026-12-28: Roman Vein Spawn Rate, Unlock Industrial Zone Veins and
    every later row of these two chains."""
    LABELS = ("roman_vein_spawn_rate", "unlock_industrial_veins", "industrial_vein_spawn_rate",
              "unlock_warfront_veins", "warfront_vein_spawn_rate", "unlock_neon_veins", "neon_vein_spawn_rate")
    FRAMES = ("construct_research.png", "research_after_deepsea.png", "research_jungle_veins_unmet.png",
              "research_jungle_spawn_rate_unmet.png", "research_volcano_spawn_rate_unmet.png",
              "research_jurassic_veins_unmet.png", "research_roman_veins_jurassic_spawn_unmet.png")
    # "eon Vein S" (no "N" is on disk) scores 0.854 on the Volcano rate. That row is
    # never on the page then: `needs` asks for every earlier rate first.
    NEVER_TOGETHER = {("neon_vein_spawn_rate", "research_volcano_spawn_rate_unmet.png")}

    def test_no_label_is_found_on_another_row(self):
        """Also not on "Requires Jurassic Vein To Unlock" (the Jurassic unlock frame)."""
        for upgrade_id in self.LABELS:
            up = targets.catalog.BY_ID[upgrade_id]
            for frame in self.FRAMES:
                if (upgrade_id, frame) in self.NEVER_TOGETHER:
                    continue
                with self.subTest(upgrade_id, frame=frame):
                    self.assertIsNone(targets.read_row(_img(frame), up.template, up.page))

    def test_a_composed_label_finds_a_row_it_was_not_cut_from(self):
        """The labels of the unseen rows are put together from letters; the same
        method finds known rows without a letter from their own frame."""
        from tools import compose_research_labels as labels
        for label, title, frame, buy_y in (
                ("Jurassic Zone", "Unlock Jurassic Zone Veins", "research_jurassic_veins_unmet.png", 550),
                ("Volcano Zone", "Unlock Volcano Zone Veins", "research_jungle_spawn_rate_unmet.png", 550),
                ("Volcano Vein S", "Volcano Vein Spawn Rate 2x", "research_volcano_spawn_rate_unmet.png", 850),
                ("Jurassic Vein S", "Jurassic Vein Spawn Rate 2x",
                 "research_roman_veins_jurassic_spawn_unmet.png", 850)):
            with self.subTest(label):
                tpl = labels.compose(label, title, skip=(frame,))
                gray = targets._gray(_img(frame))
                found = targets.floors._found(gray, tpl, targets.ROW_ROI, 0.92)
                self.assertTrue(found["found"], found)
                self.assertLess(abs(found["cy"] + 81 - buy_y), 6)

    def test_the_saved_labels_are_the_composed_ones(self):
        from tools import compose_research_labels as labels
        for name, (label, title) in labels.LABELS.items():
            saved = cv2.imread(str(labels.OUT / name), cv2.IMREAD_GRAYSCALE)
            self.assertTrue(np.array_equal(saved, labels.compose(label, title)), name)

    def test_each_zone_farms_its_veins_on_its_last_floor(self):
        for upgrade_id, farm in (("unlock_industrial_veins", ("Roman", 84)), ("unlock_warfront_veins", ("Industrial", 90)),
                                 ("unlock_neon_veins", ("Warfront", 96))):
            cfg = {"costs": list(targets.catalog.BY_ID[upgrade_id].costs)}
            self.assertEqual(targets.pick_resource(cfg, [False, True, True]), ("veins", *farm))


if __name__ == "__main__":
    unittest.main()
