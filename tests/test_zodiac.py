"""STAR_SIGN: star chasing goes for one zodiac sign (owner 2026-12-13, Scorpio)."""
import unittest
from pathlib import Path
from unittest import mock

import cv2

import config.settings as s
from config import registry
from features import floors, zodiac

DATA = Path(__file__).parent / "data"


def frame(name):
    img = cv2.imread(str(DATA / name))
    assert img is not None, name
    return img


class SignReadTest(unittest.TestCase):
    def test_world1_signs(self):
        img = frame("floors/floor_panel_world1_signs_3_9_22.png")
        self.assertEqual(floors.sign_map(img), {3: "taurus", 9: "gemini", 22: "aries"})

    def test_world2_signs_with_offset(self):
        img = frame("floors/floor_panel_world2_signs_47_54_60.png")
        self.assertEqual(floors.sign_map(img, floors.WORLD1_LAST),
                         {47: "cancer", 54: "capricorn", 60: "gemini"})
        img = frame("floors/floor_panel_world2_sagittarius_59.png")
        self.assertEqual(floors.sign_map(img, floors.WORLD1_LAST), {59: "sagittarius"})

    def test_other_panels_read_the_same_glyphs(self):
        """Signs move between runs; the same glyph reads the same on other frames."""
        self.assertEqual(floors.sign_map(frame("targets/floor_panel_on_29.png")),
                         {2: "capricorn", 9: "taurus", 19: "aries", 29: "gemini"})
        self.assertEqual(floors.sign_map(frame("targets/floor_panel_on_9.png")),
                         {6: "taurus", 8: "aries"})

    def test_an_unlabelled_glyph_reads_none_and_is_reported(self):
        img = frame("floors/floor_panel_world1_signs_3_9_22.png")
        only = {"aries": zodiac.templates()["aries"]}
        unknown = []
        with mock.patch.object(zodiac, "templates", return_value=only):
            names = floors.sign_map(img, unknown=unknown)
        self.assertEqual(names, {3: None, 9: None, 22: "aries"})
        self.assertEqual(unknown, [3, 9])


class PickSignTest(unittest.TestCase):
    def setUp(self):
        self._names = floors._sign_names
        floors._sign_names = {22: "aries", 40: "scorpio", 59: "sagittarius"}

    def tearDown(self):
        floors._sign_names = self._names

    def test_the_wanted_sign_wins_over_deeper_and_zone(self):
        with mock.patch.object(s, "STAR_SIGN", "scorpio", create=True):
            self.assertEqual(floors.pick_sign([22, 40, 59]), 40)
            self.assertEqual(floors.pick_sign([22, 40, 59], prefer=(19, 24)), 40)

    def test_absent_sign_falls_back_to_the_old_rules(self):
        with mock.patch.object(s, "STAR_SIGN", "scorpio", create=True):
            self.assertEqual(floors.pick_sign([22, 59]), 59)
            self.assertEqual(floors.pick_sign([22, 59], prefer=(19, 24)), 22)

    def test_any_keeps_the_old_rules(self):
        with mock.patch.object(s, "STAR_SIGN", "any", create=True):
            self.assertEqual(floors.pick_sign([22, 40, 59]), 59)
        self.assertIsNone(zodiac.wanted() if getattr(s, "STAR_SIGN", "any") == "any" else None)

    def test_setting_is_live_and_lists_every_sign(self):
        setting = registry.by_key("STAR_SIGN")
        self.assertEqual(setting.default, "any")
        self.assertEqual(set(setting.choices) - {"any"}, set(zodiac.SIGNS))
        self.assertIn("STAR_SIGN", registry.LIVE_KEYS)

    def test_sign_note(self):
        self.assertEqual(floors.sign_note(), " (22 aries, 40 scorpio, 59 sagittarius)")


if __name__ == "__main__":
    unittest.main()
