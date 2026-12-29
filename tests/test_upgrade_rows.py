"""features/upgrade_rows.py: World 2 upgrade levels read from the Upgrades
page (owner 2026-12-14, Dwarf quest data) and the read_upgrade_rows step."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

import cv2
import numpy as np

from features import upgrade_rows as ur
from core import digit_reader as dr

DATA = Path(__file__).resolve().parent / "data" / "metrics"
FRAME_A = DATA / "upgrades_w2_rows_gold_1.33e9.png"     # level 148: P.Dmg Per Statue 14/97
FRAME_B = DATA / "upgrades_w2_exp_gain_1_97.png"         # level 141: Experience Gain 1/97
FRAME_BOTTOM = DATA / "upgrades_bottom_world3_divider.png"   # list bottom: locked rows, World 3 heading
FRAME_LOCKED = DATA / "upgrades_w2_unlocked_above_locked.png"  # level 153: 4 unlocked rows over locked ones
FRAME_TOP = DATA / "upgrades_top_world2_heading.png"     # level 161: list top, World 1 maxed, World 2 heading
FRAME_MID = DATA / "upgrades_w2_rows_lootbug_statue2_caps.png"  # level 161: the rest of the unlocked rows
FRAME_DIMMED = DATA / "upgrades_early_world2_heading_dimmed.png"   # level 132: 3 rows, every bar line dimmed
FRAME_FUEL = DATA / "upgrades_w2_fuel_save_1_50.png"   # level 189: 10x Super Star 9/20, Fuel Save Chance 1/50
FRAME_TRIPLE = DATA / "upgrades_w2_triple_contract_2_20.png"   # level 177: Triple Contract Chance 2/20 over locked rows
FRAME_RAINBOW = DATA / "upgrades_w2_rainbow_vein_chance_4_30.png"   # level 196: Rainbow Vein Chance 4/30


class FrameTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = ur.Library(learned_dir=self.tmp.name)
        self.a, self.b = cv2.imread(str(FRAME_A)), cv2.imread(str(FRAME_B))

    def tearDown(self):
        self.tmp.cleanup()

    def test_level_box_with_an_eight_reads_as_eight(self):
        # 2026-12-15 .. 2026-12-28: the hud templates took the "8" of "48/50"
        # for a "0" (and the caps 18 for 10), so the cost font reads the box.
        img = cv2.imread(str(DATA / "upgrades_w3_fuel_save_48_50.png"))
        tops = ur.find_rows(img)
        self.assertEqual([ur.level_cap_at(img, top) for top in tops],
                         [(92, 100), (92, 100), (88, 100), (48, 50)])

    def test_rows_are_found_by_their_red_frame(self):
        # the clipped top row and the greyed locked row are skipped
        self.assertEqual(ur.find_rows(self.a), [318, 492, 665, 838, 1012, 1185])
        self.assertEqual(ur.find_rows(self.b), [252, 425, 598, 772, 945, 1118])

    def test_frame_a_names_and_levels(self):
        self.assertEqual([(n, lv) for n, lv, _ in ur.read_frame(self.a, self.lib)],
                         [("w2_pdmg_per_statue", 14), ("w2_exp_gain", 0), ("w2_pickaxe_ultra_crit", 0),
                          ("w2_bar_output", 0), ("w2_omega_crit", 0), ("w2_bomb_ultra_crit", 0)])

    def test_frame_b_names_and_levels(self):
        self.assertEqual([(n, lv) for n, lv, _ in ur.read_frame(self.b, self.lib)],
                         [("w2_golden_vein_chance", 0), ("w2_pdmg_per_statue", 0), ("w2_exp_gain", 1),
                          ("w2_pickaxe_ultra_crit", 0), ("w2_bar_output", 0), ("w2_omega_crit", 0)])

    def test_the_triple_contract_row_is_named_and_its_buy_button_is_at_the_offset(self):
        # 2026-12-16 calibration of the upgrades-page target (owner): the
        # tracked crop finds its own row only, and (760, top + 48) is the
        # row's Buy button (dark red fill), not the frame or the cost lines
        from features import targets
        img = cv2.imread(str(FRAME_TRIPLE))
        self.assertEqual([(n, lv) for n, lv, _ in ur.read_frame(img, self.lib)], [("w2_triple_contract", 2)])
        self.assertEqual(ur.level_cap_at(img, 252), (2, 20))
        crop = cv2.imread(str(ur.ICON_DIR / "w2_triple_contract.png"))
        self.assertEqual(ur.named_row_top(img, crop), 252)
        for other in (self.a, self.b, cv2.imread(str(FRAME_MID)), cv2.imread(str(FRAME_TOP))):
            self.assertIsNone(ur.named_row_top(other, crop))
        bx, bdy = targets.UPGRADES_BUY_OFFSET
        b, g, r = (int(v) for v in img[252 + bdy, bx])
        self.assertTrue(r > 60 and g < 40 and b < 40, (b, g, r))

    def test_the_fuel_save_row_is_named_with_its_cost(self):
        # owner 2026-12-16: Fuel Save Chance 20 target (Infernite + gold)
        img = cv2.imread(str(FRAME_FUEL))
        crop = cv2.imread(str(ur.ICON_DIR / "w2_fuel_save_chance.png"))
        self.assertEqual(ur.named_row_top(img, crop), 428)
        self.assertEqual(ur.level_cap_at(img, 428), (1, 50))
        cost = ur.cost_at(img, 428)
        self.assertEqual((cost["bar_have"], cost["bar_need"], cost["gold_need"]), (202e6, 291e6, 96e9))
        for other in (self.a, self.b, cv2.imread(str(FRAME_MID)), cv2.imread(str(FRAME_TOP)),
                      cv2.imread(str(FRAME_TRIPLE))):
            self.assertIsNone(ur.named_row_top(other, crop))

    def test_the_rainbow_vein_chance_row_is_named_with_its_cost(self):
        # owner 2026-12-17: Rainbow Vein Chance 15 target (Cyrogem + gold)
        img = cv2.imread(str(FRAME_RAINBOW))
        crop = cv2.imread(str(ur.ICON_DIR / "w2_rainbow_vein_chance.png"))
        self.assertEqual(ur.named_row_top(img, crop), 962)
        self.assertEqual(ur.level_cap_at(img, 962), (4, 30))
        cost = ur.cost_at(img, 962)
        self.assertEqual((cost["bar_have"], cost["bar_need"], cost["gold_need"]),
                         (495e6, 1.56e9, 620e9))
        for other in (self.a, self.b, cv2.imread(str(FRAME_MID)), cv2.imread(str(FRAME_TOP)),
                      cv2.imread(str(FRAME_TRIPLE)), cv2.imread(str(FRAME_FUEL))):
            self.assertIsNone(ur.named_row_top(other, crop))

    def test_an_unknown_icon_is_learned_once(self):
        lib = ur.Library(named_dir=self.tmp.name + "/none", learned_dir=self.tmp.name)
        names = [n for n, _, _ in ur.read_frame(self.a, lib)]
        self.assertEqual(names, [f"row_{i}" for i in range(1, 7)])
        self.assertEqual(len(list(Path(self.tmp.name).glob("row_*.png"))), 6)
        # the same frame again matches the learned crops; a fresh library loads them
        self.assertEqual([n for n, _, _ in ur.read_frame(self.a, lib)], names)
        again = ur.Library(named_dir=self.tmp.name + "/none", learned_dir=self.tmp.name)
        self.assertEqual([n for n, _, _ in ur.read_frame(self.a, again)], names)

    def test_a_box_that_does_not_read_is_unread_not_zero(self):
        img = self.a.copy()
        img[318 - 38:318 - 14, 700:805] = (200, 200, 200)   # box outline kept, digits gone
        self.assertIsNone(ur.level_at(img, 318))
        self.assertEqual(ur.level_at(self.a, 492), 0)        # no box at all

    def test_a_box_hidden_under_the_header_is_unread(self):
        # frame A's top row edge at 318 shows its box; one at 200 could not
        self.assertIsNone(ur.level_at(self.a, 200))

    def test_scan_frames_are_kept_and_not_learned_as_icons(self):
        ur.save_scan([self.a, self.b, self.a], self.tmp.name)
        ur.save_scan([self.b], self.tmp.name)
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).glob("scan_*.png")), ["scan_0.png"])
        kept = cv2.imread(str(Path(self.tmp.name) / "scan_0.png"))
        self.assertTrue((kept == self.b).all())    # the new frame, not the old scan's
        lib = ur.Library(named_dir=self.tmp.name + "/none", learned_dir=self.tmp.name)
        self.assertEqual(lib.learned, [])

    def test_a_failed_frame_write_keeps_the_previous_scan(self):
        self.assertTrue(ur.save_scan([self.a, self.b], self.tmp.name))
        before = (Path(self.tmp.name) / "scan_1.png").read_bytes()
        real = cv2.imwrite
        with mock.patch.object(ur.cv2, "imwrite", side_effect=lambda p, img: False if "scan_1" in p else real(p, img)):
            self.assertFalse(ur.save_scan([self.b, self.a], self.tmp.name))
        self.assertEqual((Path(self.tmp.name) / "scan_1.png").read_bytes(), before)
        self.assertEqual(list(Path(self.tmp.name).glob("*.tmp.png")), [])

    def test_gray_or_missing_frame_reads_nothing(self):
        self.assertEqual(ur.find_rows(None), [])
        self.assertEqual(ur.find_rows(cv2.cvtColor(self.a, cv2.COLOR_BGR2GRAY)), [])


class World3AndPickaxeRowTest(unittest.TestCase):
    """2026-12-20 frames (owner: World 3 pickaxe targets)."""

    def test_a_green_world3_row_is_a_row_and_a_locked_one_is_not(self):
        img = cv2.imread(str(DATA / "upgrades_w3_pickaxe_damage_0.png"))
        # five red World 2 rows, the green World 3 Pickaxe Damage row; the
        # locked "Unlock At Level 210" row below it is not a row
        self.assertEqual(ur.find_rows(img), [320, 493, 667, 840, 1107])
        self.assertEqual(ur.level_cap_at(img, 1107), (0, None))

    def test_a_world3_level_box_has_a_green_outline(self):
        # 2026-12-20 08:53 live: "6/50" read as level 0, so the buys looked unconfirmed
        img = cv2.imread(str(DATA / "upgrades_w3_pickaxe_damage_6_50.png"))
        self.assertEqual(ur.find_rows(img)[-1], 1217)
        self.assertEqual(ur.level_cap_at(img, 1217), (6, 50))
        self.assertEqual(ur.level_cap_at(img, 950), (12, 40))      # a World 2 box still reads

    def test_the_galactic_rainbow_row_is_named_and_its_costs_read_whole(self):
        # 2026-12-28: the coin hides the last digit of "7.382e12" (read as 73.8,
        # so the row looked affordable); "661.7e15" was cut at the box edge
        img = cv2.imread(str(DATA / "upgrades_w3_galactic_rainbow_19_50.png"))
        crop = ur.Library().get("w3_galactic_rainbow_chance")
        self.assertEqual(ur.named_row_top(img, crop), 823)
        self.assertEqual(ur.level_cap_at(img, 823), (19, 50))
        cost = ur.cost_at(img, 823)
        for key, value in {"bar_have": 4.722e12, "bar_need": 7.382e12, "gold_need": 661.7e15}.items():
            self.assertAlmostEqual(cost[key] / value, 1.0, places=9, msg=key)
        other = cv2.imread(str(DATA / "upgrades_w3_costs_under_coin.png"))
        self.assertIsNone(ur.named_row_top(other, crop))

    def test_a_moved_title_does_not_hide_the_row(self):
        # 2026-12-28 19:11: from +2.10% the title starts further right; the whole
        # crop scored 0.793 and the visible row was "not found"
        img = cv2.imread(str(DATA / "upgrades_w3_galactic_rainbow_21_50.png"))
        library = ur.Library(learned_dir=DATA / "none")
        crop = library.get("w3_galactic_rainbow_chance")
        self.assertEqual(ur.named_row_top(img, crop), 1207)
        self.assertEqual(library.name(ur.icon_crop(img, 1207), learn=False), "w3_galactic_rainbow_chance")

    def test_the_pick_and_bomb_damage_row_is_named_with_its_costs(self):
        img = cv2.imread(str(DATA / "upgrades_w3_pick_bomb_damage_19_50.png"))
        library = ur.Library(learned_dir=DATA / "none")
        self.assertEqual(ur.named_row_top(img, library.get("w3_pick_bomb_damage")), 457)
        self.assertEqual(ur.named_row_top(img, library.get("w3_galactic_rainbow_chance")), 283)
        self.assertEqual(ur.level_cap_at(img, 457), (19, 50))
        cost = ur.cost_at(img, 457)                    # the coin hides the bar need's last digit
        for key, value in {"bar_have": 9.057e12, "bar_need": 8.436e12, "gold_need": 82.71e15}.items():
            self.assertAlmostEqual(cost[key] / value, 1.0, places=9, msg=key)

    def test_every_library_icon_is_told_from_every_other_row(self):
        library = ur.Library(learned_dir=DATA / "none")
        for path in sorted(DATA.glob("upgrades_*.png")):
            img = cv2.imread(str(path))
            if img.shape[:2] != (1600, 900):
                continue
            for top in ur.find_rows(img):
                crop = ur.icon_crop(img, top)
                scores = sorted((ur.icon_score(icon, crop) for _name, icon in library.named), reverse=True)
                self.assertFalse(0.65 < scores[0] < 0.85, (path.name, top, scores[0]))
                self.assertLess(scores[1], 0.65, (path.name, top))

    def test_a_need_under_the_coin_follows_the_line_colour(self):
        img = cv2.imread(str(DATA / "upgrades_w3_costs_under_coin.png"))
        # Buy is lit on 973 and 1147 only
        want = {187: 127.5e12, 360: 107.8e12, 627: 39.31e12, 800: 19.45e12, 973: 24.08e12, 1147: 19.85e12}
        self.assertEqual(ur.find_rows(img), list(want))
        for top, need in want.items():
            cost = ur.cost_at(img, top)
            self.assertAlmostEqual(cost["bar_need"] / need, 1.0, places=9, msg=top)
            self.assertEqual(cost["bar_have"] >= cost["bar_need"], top in (973, 1147), top)

    def test_a_need_under_the_coin_that_fits_nothing_is_unread(self):
        white, grey = np.full((200, 900, 3), 255, np.uint8), np.full((200, 900, 3), 128, np.uint8)
        self.assertIsNone(ur._bar_need(white, 50, "4.722e9/7.382e1"))      # met, yet above the have
        self.assertAlmostEqual(ur._bar_need(grey, 50, "8.100e12/7.382e1") / 7.382e15, 1.0)
        self.assertAlmostEqual(ur._bar_need(grey, 50, "900.1e18/1.200e2") / 1.2e21, 1.0)
        self.assertEqual(ur._bar_need(grey, 50, "4.722e9/7.382e12"), 7.382e12)   # whole
        self.assertIsNone(ur._bar_need(grey, 50, None))

    def test_the_upgrade_pickaxe_row_under_the_all_worlds_heading(self):
        img = cv2.imread(str(DATA / "upgrades_all_pickaxe_92_171.png"))
        top = ur.pickaxe_row_top(img)
        self.assertEqual(top, 352)
        self.assertEqual(ur.level_cap_at(img, top), (92, 171))
        self.assertEqual(ur.pickaxe_cost_at(img, top),
                         {"bar_have": 1.13e9, "bar_need": 53.7e9, "gold_need": 0.0})
        self.assertNotIn(top, ur.find_rows(img))     # its grey frame is not a row frame
        self.assertIsNone(ur.pickaxe_row_top(cv2.imread(str(DATA / "upgrades_w3_pickaxe_damage_0.png"))))
        self.assertEqual(ur.KNOWN_CAPS[ur.PICKAXE_ROW], 171)


class PickaxeCostBarTest(unittest.TestCase):
    """Owner 2026-12-21: the Upgrade Pickaxe row's resource rotates; its cost
    icon is matched against the wiki bar sprites."""

    def test_the_omeletite_egg_at_92(self):
        img = cv2.imread(str(DATA / "upgrades_all_pickaxe_92_171.png"))
        self.assertEqual(ur.pickaxe_cost_bar(img, ur.pickaxe_row_top(img)), "Omeletite")

    def test_the_tricerastone_horn_at_98(self):
        # temp/targets crop of 2026-12-21 07:12 (UPGRADES_CROP: x 40, top - 60)
        crop = cv2.imread(str(DATA / "upgrades_all_pickaxe_98_crop.png"))
        frame = np.zeros((1600, 900, 3), np.uint8)
        frame[292:292 + crop.shape[0], 40:40 + crop.shape[1]] = crop
        self.assertEqual(ur.pickaxe_cost_bar(frame, 352), "Tricerastone")

    def test_no_clear_icon_is_none(self):
        self.assertIsNone(ur.pickaxe_cost_bar(np.zeros((1600, 900, 3), np.uint8), 352))
        self.assertIsNone(ur.pickaxe_cost_bar(None, 352))

    def test_every_ore_has_a_sprite(self):
        from features import ore_map
        names = {p.stem for p in ur.BAR_SPRITE_DIR.glob("*.png")}
        self.assertEqual(set(ore_map.ORES) - names, set())


class HeadingTest(unittest.TestCase):
    def test_the_world2_heading_is_found_only_where_it_is(self):
        self.assertEqual(ur.find_heading(cv2.imread(str(FRAME_TOP))), 632)
        for frame in (FRAME_BOTTOM, FRAME_A, FRAME_B, FRAME_LOCKED, FRAME_MID):   # World 3 heading 0.78
            self.assertIsNone(ur.find_heading(cv2.imread(str(frame))), frame.name)
        self.assertIsNone(ur.find_heading(None))

    def test_a_dimmed_world2_heading_counts_and_the_world1_heading_does_not(self):
        # 2026-12-14 21:29 (level 132): a floor banner dimmed the page, World 2
        # scored 0.879 < the old 0.9; the grey World 1 heading scores 0.851
        self.assertEqual(ur.find_heading(cv2.imread(str(DATA / "upgrades_early_world2_heading_dimmed.png"))), 710)
        self.assertIsNone(ur.find_heading(cv2.imread(str(DATA / "upgrades_early_world1_heading.png"))))

    def test_pink_across_the_hue_wrap_is_pink(self):
        # review P3: text pixels at hue 178 and 2 are both pink (a median would say 90)
        box = np.zeros((30, 250, 3), np.uint8)
        hsv = np.zeros_like(box)
        hsv[:, :, 2] = 40
        hsv[10:20, 0:125] = (178, 160, 255)
        hsv[10:20, 125:250] = (2, 160, 255)
        self.assertTrue(ur.heading_is_pink(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)))
        hsv[10:20, :, 0] = 60                                   # green text
        self.assertFalse(ur.heading_is_pink(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)))

    def test_the_list_top_reads_the_rows_below_the_heading(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = ur.Library(learned_dir=tmp)
            top = cv2.imread(str(FRAME_TOP))
            self.assertEqual([(n, lv) for n, lv, _ in ur.read_frame(top, lib, below=632)],
                             [("w2_bomb_damage", 30), ("w2_pdmg_per_statue", 33), ("w2_exp_gain", 39),
                              ("w2_bomb_ultra_crit", 0)])
            self.assertEqual([(n, lv) for n, lv, _ in ur.read_frame(cv2.imread(str(FRAME_MID)), lib)],
                             [("w2_exp_gain", 39), ("w2_bomb_ultra_crit", 0), ("w2_lootbug_loot_multi", 0),
                              ("w2_pdmg_per_statue_2", 0), ("w2_increase_upgrade_caps", 0)])
            self.assertEqual(list(Path(tmp).glob("row_*.png")), [])   # every row named

    def test_a_row_cut_by_the_header_is_skipped(self):
        # live 17:23 scan: a row's top edge right under the header (y 163) gave
        # a shifted crop and a hidden box. Here FRAME_MID is scrolled so its
        # Experience Gain row (top 282) sits there.
        mid = cv2.imread(str(FRAME_MID))
        img = np.vstack([mid[:150], mid[269:], np.zeros((119, mid.shape[1], 3), mid.dtype)])
        self.assertEqual(ur.find_rows(img), [336, 509, 683, 856])
        with tempfile.TemporaryDirectory() as tmp:
            lib = ur.Library(learned_dir=tmp)
            self.assertEqual([n for n, _lv, _ in ur.read_frame(img, lib)],
                             ["w2_bomb_ultra_crit", "w2_lootbug_loot_multi", "w2_pdmg_per_statue_2",
                              "w2_increase_upgrade_caps"])
            self.assertEqual(list(Path(tmp).glob("row_*.png")), [])

    def test_two_rows_with_one_icon_stay_apart(self):
        # both "P.Dmg Per Statue Owned": the bar icon (star / pink gem) tells them apart
        with tempfile.TemporaryDirectory() as tmp:
            lib = ur.Library(learned_dir=tmp)
            self.assertEqual(lib.name(ur.icon_crop(cv2.imread(str(FRAME_TOP)), 908), learn=False), "w2_pdmg_per_statue")
            self.assertEqual(lib.name(ur.icon_crop(cv2.imread(str(FRAME_MID)), 802), learn=False),
                             "w2_pdmg_per_statue_2")


class CostTest(unittest.TestCase):
    """The two cost lines under each row (owner 2026-12-15, Dwarf quest data:
    runs end with 0.6-5e12 gold unspent while rows sit far from their cap, so
    the cost lines say whether bars or gold stop the buying). The expected
    strings below were transcribed from the frames at 2x; core.digit_reader
    reads them with the cost font (its own templates, cut from these frames)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = ur.Library(learned_dir=self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def lines(path):
        """[(bar "have/need", gold "have/need")] per row, top to bottom."""
        img = cv2.imread(str(path))
        return [(dr.read_cost_text(img, ur.cost_roi("bar", top)),
                 dr.read_cost_text(img, ur.cost_roi("gold", top))) for top in ur.find_rows(img)]

    def assertCost(self, cost, want):
        self.assertEqual(sorted(cost), sorted(want))
        for key, value in want.items():
            if value is None:
                self.assertIsNone(cost[key], key)
            else:
                self.assertAlmostEqual(cost[key], float(value), delta=abs(float(value)) * 1e-12,
                                       msg=f"{key}: {cost[key]} != {value}")

    def test_the_cost_lines_of_the_1_33e9_frame(self):
        # row 0 is affordable (white bar line), the rest are not (bar line at
        # half brightness): both read
        self.assertEqual(self.lines(FRAME_A), [
            ("3.04e6/101e3", "1.33e9/350e6"), ("0/1615", "1.33e9/8.75e6"),
            ("0/6460", "1.33e9/47.2e6"), ("0/8075", "1.33e9/50.7e6"),
            ("0/9690", "1.33e9/54.2e6"), ("0/11305", "1.33e9/68.2e6")])

    def test_the_cost_lines_of_the_exp_gain_frame(self):
        self.assertEqual(self.lines(FRAME_B), [
            ("330e6/12113", "840e9/3.50e6"), ("98.2e6/1817", "840e9/6.30e6"),
            ("102e6/3230", "840e9/17.5e6"), ("27.2e6/6460", "840e9/47.2e6"),
            ("84.0e6/8075", "840e9/50.7e6"), ("1.26e6/9690", "840e9/54.2e6")])

    def test_the_cost_lines_of_the_locked_below_frame(self):
        # "11.8e12" is the line the hud font read as "11.0e12" (its 8 scored as 0)
        self.assertEqual(self.lines(FRAME_LOCKED), [
            ("13.7e6/8075", "11.8e12/50.7e6"), ("0/9690", "11.8e12/54.2e6"),
            ("0/11305", "11.8e12/68.2e6"), ("0/12920", "11.8e12/75.2e6")])

    def test_the_cost_lines_of_the_list_top_frame(self):
        self.assertEqual(self.lines(FRAME_TOP), [
            ("3.35e6/6.18e6", "11.2e12/13.4e9"), ("7.76e6/33.5e6", "11.2e12/116e9"),
            ("90.5e6/169e6", "11.2e12/916e9"), ("0/11305", "11.2e12/68.2e6")])

    def test_the_cost_lines_of_the_mid_frame(self):
        self.assertEqual(self.lines(FRAME_MID), [
            ("90.5e6/169e6", "11.2e12/916e9"), ("0/11305", "11.2e12/68.2e6"),
            ("0/12920", "11.2e12/75.2e6"), ("0/4038", "11.2e12/11.7e6"),
            ("0/4.03e6", "11.2e12/1.75e9")])

    def test_the_cost_lines_of_the_dimmed_frame(self):
        # level 132, every bar line dimmed by the unaffordable rows
        self.assertEqual(self.lines(FRAME_DIMMED), [
            ("0/850", "7.05e9/1.75e6"), ("0/4250", "7.05e9/2.45e6"),
            ("0/12750", "7.05e9/3.50e6")])

    def test_a_row_reads_its_costs_as_amounts(self):
        a = cv2.imread(str(FRAME_A))
        self.assertCost(ur.cost_at(a, 318), {"bar_have": "3.04e6", "bar_need": "101e3", "gold_need": "350e6"})
        self.assertCost(ur.cost_at(a, 492), {"bar_have": 0, "bar_need": 1615, "gold_need": "8.75e6"})
        top = cv2.imread(str(FRAME_TOP))
        self.assertCost(ur.cost_at(top, 735), {"bar_have": "3.35e6", "bar_need": "6.18e6",
                                               "gold_need": "13.4e9"})

    def test_read_frame_fills_costs_and_keeps_an_earlier_read(self):
        a = cv2.imread(str(FRAME_A))
        costs = {}
        ur.read_frame(a, self.lib, costs=costs)
        self.assertEqual(list(costs), ["w2_pdmg_per_statue", "w2_exp_gain", "w2_pickaxe_ultra_crit",
                                       "w2_bar_output", "w2_omega_crit", "w2_bomb_ultra_crit"])
        self.assertCost(costs["w2_bomb_ultra_crit"],
                        {"bar_have": 0, "bar_need": 11305, "gold_need": "68.2e6"})
        # a later frame whose bar line did not read keeps the earlier one
        gone = a.copy()
        top = ur.find_rows(a)[0]
        gone[top + ur.COST_Y[0]:top + ur.COST_Y[1], ur.COST_BAR_X[0]:ur.COST_BAR_X[1]] = 0
        ur.read_frame(gone, self.lib, costs=costs)
        self.assertCost(costs["w2_pdmg_per_statue"],
                        {"bar_have": "3.04e6", "bar_need": "101e3", "gold_need": "350e6"})

    def test_an_unreadable_cost_is_none_not_zero(self):
        a = cv2.imread(str(FRAME_A))
        top = 318
        y1, y2 = top + ur.COST_Y[0], top + ur.COST_Y[1]
        gone = a.copy()
        gone[y1:y2, ur.COST_BAR_X[0]:ur.COST_BAR_X[1]] = 0     # no text at all
        self.assertCost(ur.cost_at(gone, top), {"bar_have": None, "bar_need": None, "gold_need": "350e6"})
        garbled = a.copy()
        garbled[y1 + 8:y1 + 20, 300:306] = 255                 # a block among the digits
        self.assertCost(ur.cost_at(garbled, top), {"bar_have": None, "bar_need": None, "gold_need": "350e6"})
        self.assertIsNone(dr.read_cost_text(a, (0, 0, 5, 5)))

    def test_record_writes_the_costs_and_an_older_record_still_reads(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ur.s, "TEMP_DIR", tmp):
            costs = {"w2_a": {"bar_have": 0.0, "bar_need": 10.0, "gold_need": None}}
            rec = ur.record({"w2_a": 2}, "craft_and_buy", now=100.0, costs=costs)
            self.assertEqual(rec["costs"], costs)
            self.assertEqual(ur.record({"w2_a": 2}, "craft_and_buy", now=100.0)["costs"], {})
            path = Path(tmp) / ur.LOG_NAME
            old = {"ts": 50.0, "rows": {"w2_a": 1}, "caps": {}, "maxed": {}}   # before the costs
            path.write_text(json.dumps(old) + "\n" + json.dumps(rec) + "\n")
            self.assertEqual(ur.maxed_rows({}, {}, since=1.0, path=path), {"w2_a": 2})

    def test_shortfall_names_bars_gold_or_both(self):
        costs = {"w2_a": {"bar_have": 0.0, "bar_need": 10.0, "gold_need": 5.0},
                 "w2_b": {"bar_have": 20.0, "bar_need": 10.0, "gold_need": 500.0},
                 "w2_c": {"bar_have": None, "bar_need": None, "gold_need": 500.0},
                 "w2_d": {"bar_have": 20.0, "bar_need": 10.0, "gold_need": 5.0},
                 "w2_e": {"bar_have": 0.0, "bar_need": 10.0, "gold_need": 500.0}}
        self.assertEqual(ur.shortfall(costs, gold=100.0),
                         {"w2_a": "bars", "w2_b": "gold", "w2_c": "gold", "w2_e": "bars+gold"})
        self.assertEqual(ur.shortfall(costs, gold=None), {"w2_a": "bars", "w2_e": "bars"})   # gold unknown


class MergeRecordTest(unittest.TestCase):
    def test_the_caps_are_read_beside_the_levels(self):
        # owner 2026-12-14: a maxed row is hidden; its cap tells what it counts
        caps = {}
        with tempfile.TemporaryDirectory() as tmp:
            lib = ur.Library(learned_dir=Path(tmp))
            ur.read_frame(cv2.imread(str(FRAME_TOP)), lib, below=632, caps=caps)
        self.assertEqual(caps, {"w2_bomb_damage": 47, "w2_pdmg_per_statue": 97, "w2_exp_gain": 97})

    def test_a_row_gone_from_a_complete_scan_counts_at_its_cap(self):
        # 20:45 Pickaxe Ultra Crit 12, 20:47 gone (hidden at its cap)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ur.LOG_NAME
            lines = [{"ts": 50.0, "rows": {"w2_old_run": 9}},                       # an earlier run
                     {"ts": 100.0, "rows": {"w2_ultra": 10, "w2_exp": 20}, "caps": {"w2_ultra": 12}},
                     {"ts": 200.0, "rows": {"w2_ultra": 12, "w2_exp": 25, "w2_golden": 3}},
                     {"ts": 250.0, "rows": {"w2_exp": 26}, "maxed": {"w2_golden": 3}}]
            path.write_text("".join(json.dumps(r) + "\n" for r in lines))
            maxed = ur.maxed_rows({"w2_exp": 30}, {}, since=100.0, path=path)
            self.assertEqual(maxed, {"w2_ultra": 12, "w2_golden": 3})
            self.assertEqual(ur.world2_total({"w2_exp": 30}, maxed), 45)
            self.assertEqual(ur.maxed_rows({"w2_exp": 30}, {}, since=0.0, path=path), {})   # run start unknown
            # just after a prestige, before the run start moved: the old run's
            # records have a higher player level and do not count
            lines = [{"ts": 300.0, "level": 163, "rows": {"w2_ultra": 12}}, {"ts": 400.0, "level": 120, "rows": {}}]
            path.write_text("".join(json.dumps(r) + "\n" for r in lines))
            self.assertEqual(ur.maxed_rows({}, {}, since=100.0, path=path, player_level=120), {})
            self.assertEqual(ur.maxed_rows({}, {}, since=100.0, path=path, player_level=164), {"w2_ultra": 12})
            # review P2: every in-run record counts, not only the first
            lines = [{"ts": 300.0, "level": 100, "rows": {"w2_a": 5}}, {"ts": 400.0, "level": 100, "rows": {"w2_b": 7}}]
            path.write_text("".join(json.dumps(r) + "\n" for r in lines))
            self.assertEqual(ur.maxed_rows({}, {}, since=100.0, path=path, player_level=120), {"w2_a": 5, "w2_b": 7})


    def test_a_row_hidden_before_its_cap_was_read_counts_its_known_cap(self):
        # 2026-12-14 21:50 Pickaxe Super Crit 0, 21:52 hidden: bought 0 -> 18
        # in one Buy All pass, its level box never read; it counted 0
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ur.LOG_NAME
            lines = [{"ts": 100.0, "rows": {"w2_pickaxe_super_crit": 0, "w2_exp_gain": 0}},
                     {"ts": 200.0, "rows": {"w2_exp_gain": 30}}]
            path.write_text("".join(json.dumps(r) + "\n" for r in lines))
            self.assertEqual(ur.maxed_rows({"w2_bomb_damage": 3}, {}, since=100.0, path=path),
                             {"w2_pickaxe_super_crit": 18, "w2_exp_gain": 30})

    def test_maxed_level_rules(self):
        self.assertEqual(ur.maxed_level("w2_bomb_ultra_crit", 16, read_cap=10), 18)   # "18" read as "10"
        self.assertEqual(ur.maxed_level("w2_golden_vein_chance", 0), 13)
        self.assertEqual(ur.maxed_level("w2_golden_vein_chance", 5, read_cap=14), 14)  # a raised cap wins
        self.assertEqual(ur.maxed_level("w2_unknown", 7), 7)
        # 40 -> 97 in one cycle is a missed read, not a maxed row
        self.assertEqual(ur.maxed_level("w2_exp_gain", 40, read_cap=97), 40)
        self.assertEqual(ur.maxed_level("w2_exp_gain", 80), 97)

    def test_merge_prefers_a_read_level_and_the_higher_one(self):
        rows = ur.merge([[("w2_a", None, 300), ("w2_b", 3, 500)],
                         [("w2_a", 5, 600), ("w2_b", 4, 800), ("row_1", 0, 900)]])
        self.assertEqual(rows, {"w2_a": 5, "w2_b": 4, "row_1": 0})
        self.assertEqual(ur.merge([[("w2_a", 5, 1)], [("w2_a", None, 2)]]), {"w2_a": 5})

    def test_world2_total_counts_named_world2_rows_only(self):
        self.assertEqual(ur.world2_total({"w2_a": 5, "w2_b": None, "row_1": 9}), 5)

    def test_record_appends_one_json_line(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ur.s, "TEMP_DIR", tmp):
            rec = ur.record({"w2_a": 2, "row_1": 1}, "craft_and_buy", level=150, floor=51, deepest=52, now=0)
            lines = (Path(tmp) / ur.LOG_NAME).read_text().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0]), rec)
        self.assertEqual((rec["w2_total"], rec["level"], rec["floor"], rec["deepest"], rec["label"]),
                         (2, 150, 51, 52, "craft_and_buy"))


class StepTest(unittest.TestCase):
    def test_step_scrolls_reads_and_records(self):
        from features import workflows, metrics, econ
        # a frame above the heading (no heading, no rows), the list top with
        # the heading, the rest of the unlocked rows, then the locked region
        frames = [cv2.imread(str(FRAME_LOCKED)), cv2.imread(str(FRAME_TOP)), cv2.imread(str(FRAME_MID)),
                  cv2.imread(str(FRAME_BOTTOM))]
        logs, recorded = [], []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ur.s, "TEMP_DIR", tmp), \
                mock.patch.object(workflows, "scroll") as scroll, \
                mock.patch.object(workflows, "_upgrades_to_top", return_value=True), \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", return_value=False), \
                mock.patch.object(workflows, "_fresh_gray", side_effect=[(f, None) for f in frames]), \
                mock.patch.object(workflows, "_log_step", side_effect=lambda m, w=None: logs.append(m)), \
                mock.patch.object(metrics, "latest", side_effect=lambda k, d=None, max_age_s=None:
                                  {"level": 148, "floor": 48}.get(k, d)), \
                mock.patch.object(metrics, "record", side_effect=lambda k, v, **kw: recorded.append((k, v))), \
                mock.patch.object(econ, "deepest_floor", return_value=49):
            self.assertTrue(workflows._step_read_upgrade_rows({"label": "after_buy_all"},
                                                              {"name": "t", "steps": []}))
            rec = json.loads((Path(tmp) / ur.LOG_NAME).read_text())
        # (the swipes to the top are tested below) a step down after each
        # frame until a frame past the heading shows no unlocked row; never a tap. The first
        # frame's rows (above the heading) are not read.
        self.assertEqual([c.args[0] for c in scroll.call_args_list], ["up"] * 3)
        self.assertEqual(rec["rows"], {"w2_bomb_damage": 30, "w2_pdmg_per_statue": 33, "w2_exp_gain": 39,
                                       "w2_bomb_ultra_crit": 0, "w2_lootbug_loot_multi": 0,
                                       "w2_pdmg_per_statue_2": 0, "w2_increase_upgrade_caps": 0})
        self.assertEqual((rec["level"], rec["floor"], rec["deepest"], rec["w2_total"]), (148, 48, 49, 102))
        self.assertTrue(rec["complete"])
        self.assertIn(("w2_upgrade_levels", 102), recorded)
        self.assertIn("World 2 levels 102 at level 148, floor 48", logs[-1])

    def run_upgrade_step(self, gold=None):
        """Run read_upgrade_rows over the list frames (an unheaded frame, the
        World 2 heading, the mid rows, the locked region); `gold` patches the
        HUD gold reader, by default the frames' own HUD gold is used."""
        from features import workflows, metrics, econ
        frames = [cv2.imread(str(FRAME_LOCKED)), cv2.imread(str(FRAME_TOP)), cv2.imread(str(FRAME_MID)),
                  cv2.imread(str(FRAME_BOTTOM))]
        logs = []
        hud_gold = mock.patch("core.digit_reader.read_gold", return_value=gold) if gold is not None \
            else mock.patch("core.digit_reader.read_gold", wraps=dr.read_gold)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ur.s, "TEMP_DIR", tmp), \
                mock.patch.object(workflows, "scroll"), \
                mock.patch.object(workflows, "_upgrades_to_top", return_value=True), \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", return_value=False), \
                mock.patch.object(workflows, "_fresh_gray", side_effect=[(f, None) for f in frames]), \
                mock.patch.object(workflows, "_log_step", side_effect=lambda m, w=None: logs.append(m)), \
                hud_gold, \
                mock.patch.object(metrics, "latest", side_effect=lambda k, d=None, max_age_s=None:
                                  {"level": 161, "floor": 48}.get(k, d)), \
                mock.patch.object(metrics, "record"), \
                mock.patch.object(econ, "deepest_floor", return_value=49):
            workflows._step_read_upgrade_rows({"label": "after_buy_all"}, {"name": "t", "steps": []})
            rec = json.loads((Path(tmp) / ur.LOG_NAME).read_text())
        return logs, rec

    def test_the_log_names_the_rows_short_of_bars_or_gold(self):
        # owner 2026-12-15 (Dwarf quest data): the record carries the costs and
        # the log line names, per row, whether the bars or the gold are short;
        # the gold is the scan frame's own HUD gold (review, CodeRabbit)
        logs, rec = self.run_upgrade_step()
        self.assertEqual(rec["gold"], 11.8e12)   # the last frame's HUD gold, not a metric
        self.assertEqual(rec["costs"]["w2_exp_gain"],
                         {"bar_have": 90500000.0, "bar_need": 169000000.0, "gold_need": 916000000000.0})
        self.assertAlmostEqual(rec["costs"]["w2_increase_upgrade_caps"]["bar_need"], 4.03e6, delta=1.0)
        self.assertEqual(list(rec["costs"])[:4], ["w2_bomb_damage", "w2_bomb_ultra_crit",
                                                   "w2_exp_gain", "w2_increase_upgrade_caps"])
        for part in ("next level short of w2_bomb_damage (bars)",
                     "w2_exp_gain (bars)",
                     "w2_increase_upgrade_caps (bars)"):
            self.assertIn(part, logs[-1])
        self.assertNotIn("(bars+gold)", logs[-1])     # 11.8e12 gold covers every need

    def test_a_short_hud_gold_marks_the_rows_short_of_both(self):
        logs, rec = self.run_upgrade_step(gold=1.0e9)
        self.assertEqual(rec["gold"], 1.0e9)
        for part in ("next level short of w2_bomb_damage (bars+gold)",
                     "w2_exp_gain (bars+gold)",
                     "w2_bomb_ultra_crit (bars)"):      # 68.2e6 gold is covered
            self.assertIn(part, logs[-1])
        self.assertNotIn("w2_bomb_ultra_crit (bars+gold)", logs[-1])

    def test_the_list_end_without_a_locked_row_completes_the_scan(self):
        # every World 2 row unlocked: the swipe stops moving the list
        from features import workflows, metrics, econ
        top, mid = cv2.imread(str(FRAME_TOP)), cv2.imread(str(FRAME_MID))
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ur.s, "TEMP_DIR", tmp), \
                mock.patch.object(workflows, "scroll"), \
                mock.patch.object(workflows, "_upgrades_to_top", return_value=True), \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", return_value=False), \
                mock.patch.object(workflows, "_fresh_gray",
                                  side_effect=[(top, None), (mid, None), (mid.copy(), None), (mid.copy(), None)]), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch.object(metrics, "latest", return_value=None), \
                mock.patch.object(metrics, "record"), \
                mock.patch.object(econ, "deepest_floor", return_value=None):
            workflows._step_read_upgrade_rows({}, {"name": "t", "steps": []})
            rec = json.loads((Path(tmp) / ur.LOG_NAME).read_text())
        self.assertTrue(rec["complete"])
        self.assertEqual(rec["w2_total"], 102)

    def test_a_dropped_swipe_is_retried_before_the_list_counts_as_ended(self):
        # the first step swipe was dropped (same view); the retry's frame shows
        # the remaining unlocked rows, which the scan must still read
        from features import workflows, metrics, econ
        top, mid, bottom = (cv2.imread(str(f)) for f in (FRAME_TOP, FRAME_MID, FRAME_BOTTOM))
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ur.s, "TEMP_DIR", tmp), \
                mock.patch.object(workflows, "scroll") as scroll, \
                mock.patch.object(workflows, "_upgrades_to_top", return_value=True), \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", return_value=False), \
                mock.patch.object(workflows, "_fresh_gray",
                                  side_effect=[(top, None), (top.copy(), None), (mid, None), (bottom, None)]), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch.object(metrics, "latest", return_value=None), \
                mock.patch.object(metrics, "record"), \
                mock.patch.object(econ, "deepest_floor", return_value=None):
            workflows._step_read_upgrade_rows({}, {"name": "t", "steps": []})
            rec = json.loads((Path(tmp) / ur.LOG_NAME).read_text())
        self.assertTrue(rec["complete"])
        self.assertIn("w2_lootbug_loot_multi", rec["rows"])        # read only from the retry's frame
        self.assertIn("w2_increase_upgrade_caps", rec["rows"])
        self.assertEqual([c.args[0] for c in scroll.call_args_list], ["up"] * 3)

    def run_list_end(self, scroll_result=True, cancel_at_retry=False):
        """Heading frame, then the same view twice (a still list)."""
        from features import workflows, metrics, econ
        top = cv2.imread(str(FRAME_TOP))
        state = {"retry": False}

        def scroll(direction, **kw):
            if direction == "up" and kw.get("distance") == 650 and state.get("step_done"):
                state["retry"] = True
            if direction == "up" and kw.get("distance") == 650:
                state["step_done"] = True
            return scroll_result if direction == "up" else True

        def cancelled():
            return cancel_at_retry and state["retry"]
        recorded = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ur.s, "TEMP_DIR", tmp), \
                mock.patch.object(workflows, "scroll", side_effect=scroll), \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", side_effect=cancelled), \
                mock.patch.object(workflows, "_fresh_gray", side_effect=lambda: (top.copy(), None)), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch.object(metrics, "latest", return_value=None), \
                mock.patch.object(metrics, "record", side_effect=lambda k, v, **kw: recorded.append(k)), \
                mock.patch.object(econ, "deepest_floor", return_value=None):
            workflows._step_read_upgrade_rows({}, {"name": "t", "steps": []})
            rec = json.loads((Path(tmp) / ur.LOG_NAME).read_text())
        return rec, recorded

    def test_a_still_list_after_submitted_swipes_is_the_end(self):
        rec, recorded = self.run_list_end()
        self.assertTrue(rec["complete"])
        self.assertIn("w2_upgrade_levels", recorded)

    def test_a_failed_swipe_is_no_list_end(self):
        rec, recorded = self.run_list_end(scroll_result=False)
        self.assertFalse(rec["complete"])
        self.assertNotIn("w2_upgrade_levels", recorded)

    def test_a_cancel_during_the_retry_is_no_list_end(self):
        rec, recorded = self.run_list_end(cancel_at_retry=True)
        self.assertFalse(rec["complete"])
        self.assertNotIn("w2_upgrade_levels", recorded)

    def run_cut_short(self, cancel_after, frame=FRAME_TOP):
        from features import workflows, metrics, econ
        calls, recorded = [0], []

        def cancelled():
            calls[0] += 1
            return calls[0] > cancel_after
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ur.s, "TEMP_DIR", tmp), \
                mock.patch.object(workflows, "scroll") as scroll, \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", side_effect=cancelled), \
                mock.patch.object(workflows, "_fresh_gray", side_effect=lambda: (cv2.imread(str(frame)), None)), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch.object(metrics, "latest", return_value=None), \
                mock.patch.object(metrics, "record", side_effect=lambda k, v, **kw: recorded.append(k)), \
                mock.patch.object(econ, "deepest_floor", return_value=None):
            workflows._step_read_upgrade_rows({"frames": 3}, {"name": "t", "steps": []})
            path = Path(tmp) / ur.LOG_NAME
            rec = json.loads(path.read_text()) if path.exists() else None
        return scroll, rec, recorded

    def test_a_partial_scan_counts_no_hidden_row(self):
        # review P3: a scan cut short never infers maxed rows
        with mock.patch.object(ur, "maxed_rows", return_value={"w2_hidden": 5}) as maxed:
            _scroll, rec, _recorded = self.run_cut_short(cancel_after=3)
        self.assertFalse(rec["complete"])
        maxed.assert_not_called()
        self.assertEqual(rec["maxed"], {})

    def test_without_the_heading_nothing_is_recorded(self):
        # early in a run the list may hold no World 2 heading in reach: no record
        _scroll, rec, recorded = self.run_cut_short(cancel_after=99, frame=FRAME_A)
        self.assertIsNone(rec)
        self.assertNotIn("w2_upgrade_levels", recorded)

    def test_a_cancel_during_the_swipes_sends_no_more_swipes(self):
        # no heading in view: the step's check and the first swipe's pass, the
        # second swipe's cancels
        scroll, rec, recorded = self.run_cut_short(cancel_after=2, frame=FRAME_A)
        self.assertEqual(scroll.call_count, 1)
        self.assertIsNone(rec)
        self.assertEqual(recorded, [])

    def test_a_scan_cut_short_is_marked_partial_and_not_counted(self):
        # the step's check, one swipe's to the top (the heading is in view) and
        # the first frame's pass; the 4th (before the next scroll) cancels
        scroll, rec, recorded = self.run_cut_short(cancel_after=3)
        self.assertFalse(rec["complete"])
        self.assertEqual(rec["rows"]["w2_exp_gain"], 39)
        self.assertNotIn("w2_upgrade_levels", recorded)

    def run_to_top(self, frames, cancel_after=99):
        from features import workflows
        calls = [0]

        def cancelled():
            calls[0] += 1
            return calls[0] > cancel_after
        with mock.patch.object(workflows, "scroll") as scroll, \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", side_effect=cancelled), \
                mock.patch.object(workflows, "_fresh_gray", side_effect=[(f, None) for f in frames]):
            done = workflows._upgrades_to_top()
        return done, [c.args[0] for c in scroll.call_args_list]

    def test_the_list_is_swiped_up_until_it_stops_moving(self):
        # no heading in view on the way (a list whose top shows none): more
        # than the four fixed swipes of before, then two still views
        moving = [cv2.imread(str(f)) for f in (FRAME_BOTTOM, FRAME_LOCKED, FRAME_MID, FRAME_A)]
        top = cv2.imread(str(FRAME_B))
        done, swipes = self.run_to_top(moving + [top, top.copy(), top.copy()])
        self.assertTrue(done)
        self.assertEqual(swipes, ["down"] * 7)

    def test_the_swipes_stop_once_the_world2_heading_is_in_view(self):
        # owner 2026-12-14: no need to reach the list top or see it still
        moving = [cv2.imread(str(f)) for f in (FRAME_BOTTOM, FRAME_LOCKED, FRAME_MID)]
        done, swipes = self.run_to_top(moving + [cv2.imread(str(FRAME_TOP))])
        self.assertTrue(done)
        self.assertEqual(swipes, ["down"] * 4)

    def test_a_heading_carried_off_screen_after_the_check_is_found_again(self):
        # review P3: the check frame shows the heading, the scan's first frame
        # (the fling went on) shows the rows above it; the scan finds it below
        from features import workflows, metrics, econ
        frames = [cv2.imread(str(f)) for f in (FRAME_TOP, FRAME_LOCKED, FRAME_TOP, FRAME_MID, FRAME_BOTTOM)]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ur.s, "TEMP_DIR", tmp), \
                mock.patch.object(workflows, "scroll") as scroll, \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", return_value=False), \
                mock.patch.object(workflows, "_fresh_gray", side_effect=[(f, None) for f in frames]), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch.object(metrics, "latest", return_value=None), \
                mock.patch.object(metrics, "record"), \
                mock.patch.object(econ, "deepest_floor", return_value=None):
            workflows._step_read_upgrade_rows({}, {"name": "t", "steps": []})
            rec = json.loads((Path(tmp) / ur.LOG_NAME).read_text())
        self.assertEqual([c.args[0] for c in scroll.call_args_list], ["down"] + ["up"] * 3)
        self.assertTrue(rec["complete"])
        self.assertEqual(rec["w2_total"], 102)

    def test_the_scan_feeds_the_exp_gain_level_to_the_exp_bomb_gate(self):
        # owner 2026-12-15: with Buy All every pass the exp_gain step does not
        # run, so the scan's Exp Gain reading opens the Exp Bomb's gate
        from features import workflows, metrics, econ
        frames = [cv2.imread(str(f)) for f in (FRAME_TOP, FRAME_LOCKED, FRAME_TOP, FRAME_MID, FRAME_BOTTOM)]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ur.s, "TEMP_DIR", tmp), \
                mock.patch.object(workflows, "scroll"), \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", return_value=False), \
                mock.patch.object(workflows, "_fresh_gray", side_effect=[(f, None) for f in frames]), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch.object(metrics, "latest", return_value=None), \
                mock.patch.object(metrics, "record"), \
                mock.patch.object(econ, "deepest_floor", return_value=None), \
                mock.patch.object(econ, "note_exp_gain") as note, \
                mock.patch.object(econ, "exp_gain_level", return_value=10), \
                mock.patch.object(econ, "exp_gain_at_least", return_value=False), \
                mock.patch("features.policy.strategy.current",
                           return_value=SimpleNamespace(bombs=SimpleNamespace(exp=SimpleNamespace(after_exp_gain=24)))):
            log = workflows._log_step
            workflows._step_read_upgrade_rows({}, {"name": "t", "steps": []})
            rec = json.loads((Path(tmp) / ur.LOG_NAME).read_text())
        note.assert_called_once_with(rec["rows"]["w2_exp_gain"])
        # review P3: the scan says why the Exp Bomb waits
        self.assertIn("[UPGRADES] Exp Bomb gate: Exp Gain 10/24 -> held",
                      [c.args[0] for c in log.call_args_list])

    def _miss(self, unreadable):
        # review P3 (PR #79): a complete scan that never names w2_exp_gain
        # counts toward releasing the Exp Bomb's gate
        from features import workflows, metrics, econ
        frames = [cv2.imread(str(f)) for f in (FRAME_TOP, FRAME_LOCKED, FRAME_TOP, FRAME_MID, FRAME_BOTTOM)]
        real_merge = ur.merge
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ur.s, "TEMP_DIR", tmp), \
                mock.patch.object(ur, "merge", side_effect=lambda seen: {k: (None if unreadable else v)
                                                                         for k, v in real_merge(seen).items()
                                                                         if unreadable or k != "w2_exp_gain"}), \
                mock.patch.object(workflows, "scroll"), \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", return_value=False), \
                mock.patch.object(workflows, "_fresh_gray", side_effect=[(f, None) for f in frames]), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch.object(metrics, "latest", return_value=None), \
                mock.patch.object(metrics, "record"), \
                mock.patch.object(econ, "deepest_floor", return_value=None), \
                mock.patch.object(econ, "note_exp_gain") as note:
            workflows._step_read_upgrade_rows({}, {"name": "t", "steps": []})
        note.assert_called_once_with(None)

    def test_a_whole_list_without_the_exp_gain_row_counts_as_a_miss(self):
        self._miss(False)

    def test_a_whole_list_with_an_unreadable_exp_gain_row_counts_as_a_miss(self):
        # CodeRabbit (PR #79): "w2_exp_gain": None is a present key, still a miss
        self._miss(True)

    def test_a_dropped_swipe_or_a_missing_frame_is_not_the_top(self):
        # CodeRabbit: below the heading, one still view (a dropped swipe) and a
        # failed capture must not end the swipes; two still views do
        a, b, top = (cv2.imread(str(f)) for f in (FRAME_A, FRAME_B, FRAME_LOCKED))
        frames = [(a, None), (a.copy(), None), (None, None), (b, None), (top, None),
                  (top.copy(), None), (top.copy(), None)]
        from features import workflows
        with mock.patch.object(workflows, "scroll") as scroll, \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", return_value=False), \
                mock.patch.object(workflows, "_fresh_gray", side_effect=frames):
            self.assertTrue(workflows._upgrades_to_top())
        self.assertEqual(scroll.call_count, 7)

    def test_a_list_that_never_stops_is_swiped_at_most_the_cap(self):
        from features import workflows
        a, b = cv2.imread(str(FRAME_A)), cv2.imread(str(FRAME_B))
        frames = [a if i % 2 else b for i in range(workflows._UPGRADES_TOP_SWIPES)]
        with mock.patch.object(workflows, "_log_step") as log:
            done, swipes = self.run_to_top(frames)
        self.assertTrue(done)
        self.assertEqual(len(swipes), workflows._UPGRADES_TOP_SWIPES)
        self.assertIn("not confirmed", log.call_args.args[0])

    def test_the_scrollbar_thumb_tells_the_list_position(self):
        self.assertLessEqual(ur.scroll_thumb(cv2.imread(str(FRAME_TOP)))[0], ur.THUMB_AT_TOP)
        top, bottom = ur.scroll_thumb(cv2.imread(str(FRAME_BOTTOM)))
        self.assertTrue(490 <= top <= 515 and 100 <= bottom - top <= 120)
        self.assertGreater(ur.scroll_thumb(cv2.imread(str(FRAME_A)))[0], ur.THUMB_AT_TOP)
        self.assertIsNone(ur.scroll_thumb(np.full((1600, 900, 3), 40, np.uint8)))

    @staticmethod
    def blank(thumb_y):
        # the blank space below the last rows (2026-12-14 21:41): the mine
        # behind an empty list, alike in every frame; only the thumb moves
        img = cv2.imread(str(FRAME_BOTTOM))
        img[ur.THUMB_TRACK[0]:ur.THUMB_TRACK[1], :] = 40
        img[thumb_y:thumb_y + 110, ur.THUMB_X[0]:ur.THUMB_X[1]] = 120
        return img

    def test_blank_frames_with_a_moving_thumb_are_not_the_top(self):
        # before: two alike blank frames ended the swipes far from the top
        ys = [1130, 1080, 1030, 980, 930, 168]
        done, swipes = self.run_to_top([self.blank(y) for y in ys])
        self.assertTrue(done)
        self.assertEqual(swipes, ["down"] * len(ys))

    def test_a_frame_without_a_thumb_keeps_the_last_thumb(self):
        # CodeRabbit: blank frames with the thumb at 1130, none seen, then
        # 1030 moved; the gap must not make the third frame the second still view
        nothumb = self.blank(1130)
        nothumb[ur.THUMB_TRACK[0]:ur.THUMB_TRACK[1], :] = 40
        frames = [self.blank(1130), nothumb, self.blank(1030), self.blank(930), self.blank(168)]
        done, swipes = self.run_to_top(frames)
        self.assertTrue(done)
        self.assertEqual(swipes, ["down"] * 5)

    def test_a_thumb_at_the_track_top_is_the_top(self):
        done, swipes = self.run_to_top([self.blank(170)])
        self.assertTrue(done)
        self.assertEqual(swipes, ["down"])

    def test_the_swipes_to_the_top_are_slow_drags(self):
        # a 300 ms fling moved the list ~300 px of 1000, a slow drag ~1:1 (2026-12-14 21:50)
        from features import workflows
        with mock.patch.object(workflows, "scroll") as scroll, \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", return_value=False), \
                mock.patch.object(workflows, "_fresh_gray", side_effect=[(self.blank(170), None)]):
            workflows._upgrades_to_top()
        self.assertGreaterEqual(scroll.call_args.kwargs["duration_ms"], 800)

    def test_a_cancel_on_the_way_up_stops_the_swipes(self):
        a, b = cv2.imread(str(FRAME_A)), cv2.imread(str(FRAME_B))
        done, swipes = self.run_to_top([a, b, a], cancel_after=2)
        self.assertFalse(done)
        self.assertEqual(swipes, ["down"] * 2)

    def test_a_tracked_name_wins_over_a_learned_one(self):
        with tempfile.TemporaryDirectory() as named, tempfile.TemporaryDirectory() as learned:
            a = cv2.imread(str(FRAME_A))
            crop = ur.icon_crop(a, 492)
            cv2.imwrite(f"{learned}/row_1.png", crop)          # learned first, then named
            cv2.imwrite(f"{named}/w2_exp_gain.png", crop)
            self.assertEqual(ur.Library(named_dir=named, learned_dir=learned).name(crop), "w2_exp_gain")

    def test_step_is_in_the_buy_cycle_and_the_prestige_pre_buy(self):
        from config import config_workflows as cw

        def walk(steps):
            for st in steps:
                yield st
                for br in st.get("branches", []) or []:
                    yield from walk(br.get("steps", []))
                yield from walk(st.get("else_steps", []) or [])
        for slug, labels in (("craft_and_buy", ["craft_and_buy"]), ("prestige", ["before_prestige"])):
            found = [st for st in walk(cw._DEFAULT_WORKFLOWS[slug]["steps"]) if st.get("type") == "read_upgrade_rows"]
            self.assertEqual([st.get("label") for st in found], labels, slug)
        # owner 2026-12-26: in the buy cycle while the Exp Bomb's gate is unmet,
        # and nothing else. The once-a-run data-collection route went the same
        # evening: "remove the scrolls from the buy entirely ... the upgrades are
        # in the stats export so data collection was supposed to be removed."
        gated = [br for st in walk(cw._DEFAULT_WORKFLOWS["craft_and_buy"]["steps"])
                 for br in st.get("branches", []) or []
                 if br["condition"] == {"kind": "exp_bomb_gate_unmet"}]
        self.assertEqual([[st["type"] for st in br["steps"]] for br in gated], [["read_upgrade_rows"]])

    def test_the_gate_is_the_only_route_and_a_zero_gate_needs_no_reading(self):
        """Owner 2026-12-26, later the same evening: "remove the scrolls from the
        buy entirely. When buy all is used they are redundant. And I think the
        upgrades are in the stats export so data collection was supposed to be
        removed." So `exp_bomb_gate_unmet` is deliberately the ONLY route again.

        That is safe, where the earlier gate-only arrangement was not, because
        `econ.exp_gain_at_least` returns True for a gate of 0 without needing a
        reading: with the live `after_exp_gain=0` nothing scans, and a non-zero
        gate brings the scan back by itself. The earlier regression was a gate
        that waited for a reading nobody took, which fails SHUT.

        The cost, accepted: without a mid-run scan the bot's own World 2 total
        undercounts rows the game hides at their cap (~106 levels on
        2026-12-26). `stats.regular_upgrades_array` in the stats export is the
        replacement source and needs no scrolling.
        """
        import config.config_workflows as cw
        from config import strategies

        def conditions(steps):
            for st in steps or []:
                for br in st.get("branches", []) or []:
                    yield br, st
                    yield from conditions(br.get("steps", []))
                yield from conditions(st.get("else_steps", []))

        routes = [br for br, _ in conditions(cw._DEFAULT_WORKFLOWS["craft_and_buy"]["steps"])
                  if any(st.get("type") == "read_upgrade_rows" for st in br.get("steps", []) or [])]
        self.assertTrue(routes, "no branch reaches read_upgrade_rows at all")
        leaves = {c["kind"] for br in routes
                  for c in (br["condition"].get("conditions") or [br["condition"]])}
        self.assertEqual(leaves, {"exp_bomb_gate_unmet"})
        # the live preset has the gate off, so no scan runs ...
        self.assertEqual(strategies.preset("pets")["bombs.exp"]["after_exp_gain"], 0)
        # ... and a zero gate is satisfied without any reading, so the route is
        # dormant rather than stuck shut.
        from features import econ
        self.assertTrue(econ.exp_gain_at_least(0))


if __name__ == "__main__":
    unittest.main()
