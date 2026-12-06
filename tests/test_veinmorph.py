"""Veinmorpher Bomb: one charge on vein floors (features/veinmorph.py, owner 2026-12-06)."""
import os
import unittest
from unittest import mock

import cv2

import config.settings as s
from features import detect_floor, floors, veinmorph

DATA = os.path.join(os.path.dirname(__file__), "data", "bombs")
PANEL = os.path.join(DATA, "panel_veinmorpher_1740.png")   # live 2026-12-06, auto-fire off, Infinity selected


class DecideTest(unittest.TestCase):
    def test_excess_fires_on_any_vein_floor(self):
        self.assertTrue(veinmorph.decide(30, 1740, 48, (43, 48), 1050)[0])
        self.assertTrue(veinmorph.decide(5, 1051, 48, (43, 48), 1050)[0])

    def test_below_excess_only_inside_the_preference(self):
        self.assertTrue(veinmorph.decide(45, 300, 48, (43, 48), 1050)[0])
        go, why = veinmorph.decide(30, 1050, 48, (43, 48), 1050)
        self.assertFalse(go)
        self.assertIn("outside the star preference", why)
        self.assertFalse(veinmorph.decide(30, 300, 48, None, 1050)[0])

    def test_never_past_star_max_floor(self):
        go, why = veinmorph.decide(50, 1740, 48, (49, 54), 1050)
        self.assertFalse(go)
        self.assertIn("STAR_MAX_FLOOR", why)
        self.assertTrue(veinmorph.decide(70, 1740, None, None, 1050)[0])   # 0 = no limit

    def test_unknown_floor_unread_or_empty_stock(self):
        self.assertFalse(veinmorph.decide(None, 1740, 48, None, 1050)[0])
        self.assertFalse(veinmorph.decide(45, None, 48, (43, 48), 1050)[0])
        self.assertEqual(veinmorph.decide(45, 0, 48, (43, 48), 1050), (False, "no charges"))


class StarPreferTest(unittest.TestCase):
    def test_zone_setting_wins_then_default(self):
        with mock.patch.object(s, "STAR_PREFER_ZONE", "deepsea", create=True):
            self.assertEqual(floors.star_prefer("19-24")[0], (43, 48))
        from features import targets
        with mock.patch.object(s, "STAR_PREFER_ZONE", "auto", create=True), \
                mock.patch.object(targets, "vein_prefer", return_value=None):
            self.assertEqual(floors.star_prefer("19-24"), ((19, 24), ""))


class PanelFrameTest(unittest.TestCase):
    def setUp(self):
        self.img = cv2.imread(PANEL)
        self.assertIsNotNone(self.img)
        veinmorph._last_count = None
        veinmorph._count_ts = 0.0

    def test_slot_icon_and_count(self):
        self.assertTrue(veinmorph.slot_ok(cv2.cvtColor(self.img, cv2.COLOR_BGR2GRAY)))
        self.assertEqual(veinmorph.read_count(self.img), 1740)

    def run_fire(self, floor, excess=1050, paused=False):
        taps, logs = [], []
        from features import metrics
        with mock.patch.object(metrics, "record"), mock.patch.object(detect_floor, "known_floor", return_value=floor), \
                mock.patch.object(veinmorph, "_paused_rainbow", return_value=paused), \
                mock.patch.object(s, "STAR_MAX_FLOOR", 48, create=True), \
                mock.patch.object(s, "STAR_PREFER_ZONE", "deepsea", create=True), \
                mock.patch.object(s, "BOMB_EXCESS", excess, create=True):
            result = veinmorph.fire(lambda: self.img, lambda x, y: taps.append((x, y)),
                                    lambda t: None, logs.append)
        return result, taps, logs

    def test_fires_one_charge_through_auto_fire(self):
        result, taps, logs = self.run_fire(45)
        self.assertTrue(result.startswith("fired on floor 45"), result)
        self.assertEqual(taps[0], veinmorph.SLOT)        # select, then Auto (auto-fire was off: nothing restored)
        self.assertEqual(len(taps), 2)
        self.assertLess(abs(taps[1][0] - floors.AF_BUTTON[0]), 40)
        self.assertTrue(any("[VEINMORPH] fired one on floor 45" in m for m in logs), logs)

    def test_excess_fires_outside_the_preference(self):
        self.assertTrue(self.run_fire(30)[0].startswith("fired"))

    def test_below_excess_outside_the_preference_skips(self):
        result, taps, _ = self.run_fire(30, excess=5000)
        self.assertIn("outside the star preference", result)
        self.assertEqual(taps, [])
        # the count is known now: the next skip needs no panel read
        result, taps, _ = self.run_fire(30, excess=5000)
        self.assertTrue(result.startswith("skip"), result)
        self.assertEqual(taps, [])

    def test_past_star_max_floor_and_paused_rainbow_skip(self):
        self.assertIn("STAR_MAX_FLOOR", self.run_fire(50)[0])
        result, taps, _ = self.run_fire(45, paused=True)
        self.assertIn("rainbow", result)
        self.assertEqual(taps, [])


if __name__ == "__main__":
    unittest.main()
