"""STAR_SIGN: star chasing goes for one zodiac sign (owner 2026-12-13, Scorpio)."""
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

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


    def test_pisces_reads_and_differs_from_every_other_sign(self):
        # 2026-12-21 (owner: "hunting a star that is already maxed"): Pisces had no
        # template, so floor 55 read "?" and was never skipped at level 2/2.
        crop = frame("floors/sign_pisces_crop.png")
        name, score = zodiac.classify(crop)
        self.assertEqual(name, "pisces")
        probe = zodiac._norm(crop)
        for other, tpl in zodiac.templates().items():
            if other != "pisces":
                self.assertLess(float(cv2.matchTemplate(probe, tpl, cv2.TM_CCOEFF_NORMED)[0][0]),
                                zodiac.MATCH_MIN, other)
        self.assertEqual(set(zodiac.templates()), set(zodiac.SIGNS))   # every sign labelled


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


# The 2026-12-18 18:18 export: Sagittarius (index 8) at its cap 15.
EXPORT = {"stats": {"stars_star_level_array": [15, 15, 15, 11, 1, 16, 5, 21, 15, 13, 4] + [0] * 12}}


class MaxedSignTest(unittest.TestCase):
    """Owner 2026-12-18: a maxed star leaves the Stargazing menu but still
    shows on the floors; star chasing skips it."""

    def setUp(self):
        self._names = floors._sign_names
        floors._sign_names = {22: "aries", 40: "scorpio", 46: "sagittarius", 59: "leo"}
        self.levels = mock.patch.object(zodiac, "_read_levels",
                                        return_value=zodiac.levels_from_export(EXPORT))
        self.levels.start()

    def tearDown(self):
        self.levels.stop()
        floors._sign_names = self._names

    def test_export_order_is_the_sign_order(self):
        levels = zodiac.levels_from_export(EXPORT)
        self.assertEqual(levels["scorpio"], 21)
        self.assertEqual(levels["sagittarius"], 15)
        self.assertEqual(levels["pisces"], 0)
        self.assertEqual(zodiac.levels_from_export({}), {})
        self.assertEqual(zodiac.levels_from_export({"stats": {"stars_star_level_array": "x"}}), {})

    def test_only_signs_at_their_cap_are_maxed(self):
        with mock.patch.object(s, "STAR_SIGN", "any", create=True):
            self.assertEqual(zodiac.maxed_signs(), {"sagittarius"})
            self.assertEqual(zodiac.maxed_signs({"leo": 3, "virgo": 24}), {"leo"})

    def test_the_wanted_sign_is_never_maxed(self):
        with mock.patch.object(s, "STAR_SIGN", "sagittarius", create=True):
            self.assertEqual(zodiac.maxed_signs(), frozenset())
            self.assertEqual(floors.pick_sign([22, 46]), 46)

    def test_pick_sign_skips_maxed_floors(self):
        with mock.patch.object(s, "STAR_SIGN", "any", create=True):
            self.assertEqual(floors.pick_sign([22, 40, 46]), 40)
            self.assertEqual(floors.pick_sign([22, 46], prefer=(40, 48)), 22)
            self.assertIsNone(floors.pick_sign([46]))
            self.assertTrue(floors.sign_maxed(46))
            self.assertFalse(floors.sign_maxed(40))
            self.assertFalse(floors.sign_maxed(None))
            self.assertIn("46 sagittarius maxed", floors.sign_note())

    def test_unread_glyph_counts_as_maxed_when_every_unnamed_sign_is(self):
        # 2026-12-22 12:26: floors 5, 9 and 46 read "?"; the nine named signs
        # lacked exactly the maxed gemini, capricorn and sagittarius.
        # ophiuchus joined SIGNS on 2026-12-24, so it is one of the unnamed
        # signs here too and has to be maxed for the elimination to hold.
        levels = {"aries": 15, "taurus": 15, "gemini": 20, "cancer": 15, "leo": 3, "virgo": 22,
                  "libra": 5, "scorpio": 34, "sagittarius": 15, "capricorn": 20, "aquarius": 4,
                  "pisces": 2, "ophiuchus": 2}
        floors._sign_names = {3: "taurus", 5: None, 9: None, 12: "virgo", 17: "libra", 22: "aries",
                              26: "leo", 29: "aquarius", 36: "scorpio", 41: "cancer", 46: None,
                              55: "pisces"}
        with mock.patch.object(zodiac, "_read_levels", return_value=levels), \
                mock.patch.object(s, "STAR_SIGN", "any", create=True):
            self.assertEqual(floors.pick_sign([3, 5, 9, 41, 46, 55]), 41)
            self.assertTrue(floors.sign_maxed(46))
            # one unnamed sign below its cap: the "?" floor may be it, so it stays
            levels["capricorn"] = 19
            self.assertEqual(floors.pick_sign([3, 5, 9, 41, 46, 55]), 46)
            self.assertFalse(floors.sign_maxed(46))

    def test_unknown_crops_keep_the_newest_by_time(self):
        import tempfile, os as _os
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(zodiac, "UNKNOWN_DIR", Path(tmp)), \
                mock.patch.object(zodiac, "UNKNOWN_KEEP", 2), \
                mock.patch.dict(_os.environ, {"OBELISK_NO_DEVICE": ""}):
            for i, name in enumerate(["f060_a.png", "f060_b.png"]):
                (Path(tmp) / name).write_bytes(b"x")
                _os.utime(Path(tmp) / name, (1000 + i, 1000 + i))
            zodiac.save_unknown(np.zeros((8, 8, 3), np.uint8), 5)
            names = sorted(p.name for p in Path(tmp).glob("*.png"))
            self.assertEqual(len(names), 2)
            self.assertTrue(names[0].startswith("f005_"))
            self.assertEqual(names[1], "f060_b.png")

    def test_no_export_skips_nothing(self):
        with mock.patch.object(zodiac, "_read_levels", return_value={}), \
                mock.patch.object(s, "STAR_SIGN", "any", create=True):
            self.assertEqual(floors.pick_sign([22, 46]), 46)

    def test_a_bought_cap_level_un_maxes_every_star(self):
        # Owner 2026-12-24: "Stars also got an extra max level." The super
        # star upgrade "Star Level Caps" raises every cap, so a star sitting
        # on its base cap must be chased again, and only one at the raised
        # cap stays skipped.
        levels = {"aries": 20, "gemini": 21, "leo": 3, "pisces": 3, "ophiuchus": 2}
        with mock.patch.object(s, "STAR_SIGN", "any", create=True):
            self.assertEqual(zodiac.maxed_signs(levels, bonus=0),
                             {"aries", "gemini", "leo", "pisces", "ophiuchus"})
            # the live set on 2026-12-24: only the two at the raised cap stay skipped
            self.assertEqual(zodiac.maxed_signs(levels, bonus=1), {"gemini", "pisces"})
            self.assertEqual(zodiac.cap("aries", bonus=1), 21)
            self.assertEqual(zodiac.cap("ophiuchus", bonus=1), 3)
            self.assertIsNone(zodiac.cap("nosuchsign", bonus=1))

    def test_cap_bonus_comes_from_the_super_star_upgrades(self):
        export = {"stats": {"stars_super_star_upgrades_array": [5, 5, 5, 5, 6, 1, 0, 0]}}
        self.assertEqual(zodiac.cap_bonus_from_export(export), 1)
        # missing, short, unparsable or negative arrays mean "no bonus", so the
        # base caps are used rather than a wrong cap
        self.assertEqual(zodiac.cap_bonus_from_export({}), 0)
        self.assertEqual(zodiac.cap_bonus_from_export({"stats": {}}), 0)
        self.assertEqual(zodiac.cap_bonus_from_export(
            {"stats": {"stars_super_star_upgrades_array": [1, 2]}}), 0)
        self.assertEqual(zodiac.cap_bonus_from_export(
            {"stats": {"stars_super_star_upgrades_array": "x"}}), 0)
        self.assertEqual(zodiac.cap_bonus_from_export(
            {"stats": {"stars_super_star_upgrades_array": [0] * 5 + [-3]}}), 0)

    def test_a_non_finite_or_oddly_shaped_cap_reads_as_no_bonus(self):
        # int(float("nan")) raises ValueError but int(float("inf")) raises
        # OverflowError, so both have to be caught or maxed_signs() would raise
        # on a malformed export instead of falling back to the base caps.
        for value in ("Infinity", "-Infinity", "1e309", "nan"):
            with self.subTest(value=value):
                self.assertEqual(zodiac.cap_bonus_from_export(
                    {"stats": {"stars_super_star_upgrades_array": [0] * 5 + [value]}}), 0)
        # a dict under the key is long enough for the length check, but indexing
        # it by position raises rather than returning a level
        self.assertEqual(zodiac.cap_bonus_from_export(
            {"stats": {"stars_super_star_upgrades_array": {str(i): 1 for i in range(8)}}}), 0)

    def test_ophiuchus_is_the_thirteenth_star(self):
        # Discovered in game 2026-12-24 (Stargazing "Lvl 1/3", sighting floor
        # 52); it is index 12 of the export array and needs a base cap, or a
        # maxed Ophiuchus could never be skipped.
        self.assertEqual(zodiac.SIGNS[12], "ophiuchus")
        self.assertIn("ophiuchus", zodiac.BASE_CAPS)
        levels = zodiac.levels_from_export(
            {"stats": {"stars_star_level_array": [0] * 12 + [7] + [0] * 10}})
        self.assertEqual(levels["ophiuchus"], 7)
        self.assertIn("ophiuchus", zodiac.templates())

    def test_no_device_reads_no_export(self):
        self.levels.stop()
        try:
            with mock.patch.dict("os.environ", {"OBELISK_NO_DEVICE": "1"}):
                self.assertEqual(zodiac._read_levels(), {})
        finally:
            self.levels.start()


if __name__ == "__main__":
    unittest.main()
