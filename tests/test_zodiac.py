"""Zodiac signs on the star floors and floors.pick_sign (the sign tags of
STAR_PRIORITY; first built as STAR_SIGN, owner 2026-12-13, Scorpio)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.settings as s
from config import registry
from features import floors, game_data, zodiac
from features import floor_panel

DATA = Path(__file__).parent / "data"


def frame(name):
    img = cv2.imread(str(DATA / name))
    assert img is not None, name
    return img



def _mid_animation(img):
    """`img` with two cells replaced by crops the live bot saved while the tab
    was still being drawn (tests/data/floors/sign_*.png): floor 51's aquarius
    box clipped to a sliver, floor 58's leo box overlapped by another element.
    """
    out = img.copy()
    for floor, name in ((51, "sign_clipped_aquarius.png"), (58, "sign_overlaid_leo.png")):
        row, col = (floor - 43) // 2, (floor - 43) % 2
        y = int(round(floor_panel.FLOOR_ROW0_Y + row * floor_panel.FLOOR_PITCH))
        x1, x2 = floor_panel.SIGN_X[col]
        cell = np.s_[y - 25:y + 25, x1:x2]
        ys, xs = np.nonzero(zodiac.teal_mask(out[cell]))
        top, left = y - 25 + ys.min(), x1 + xs.min()
        out[cell] = out[y - 25, x1]                      # the panel behind the box
        crop = frame("floors/" + name)
        out[top:top + crop.shape[0], left:left + crop.shape[1]] = crop
    return out

class SignReadTest(unittest.TestCase):
    def test_world1_signs(self):
        img = frame("floors/floor_panel_world1_signs_3_9_22.png")
        self.assertEqual(floor_panel.sign_map(img), {3: "taurus", 9: "gemini", 22: "aries"})

    def test_world2_signs_with_offset(self):
        img = frame("floors/floor_panel_world2_signs_47_54_60.png")
        self.assertEqual(floor_panel.sign_map(img, floors.WORLD1_LAST),
                         {47: "cancer", 54: "capricorn", 60: "gemini"})
        img = frame("floors/floor_panel_world2_sagittarius_59.png")
        self.assertEqual(floor_panel.sign_map(img, floors.WORLD1_LAST), {59: "sagittarius"})

    def test_other_panels_read_the_same_glyphs(self):
        """Signs move between runs; the same glyph reads the same on other frames."""
        self.assertEqual(floor_panel.sign_map(frame("targets/floor_panel_on_29.png")),
                         {2: "capricorn", 9: "taurus", 19: "aries", 29: "gemini"})
        self.assertEqual(floor_panel.sign_map(frame("targets/floor_panel_on_9.png")),
                         {6: "taurus", 8: "aries"})

    def test_an_unlabelled_glyph_reads_none_and_is_reported(self):
        img = frame("floors/floor_panel_world1_signs_3_9_22.png")
        only = {"aries": zodiac.templates()["aries"]}
        unknown = []
        with mock.patch.object(zodiac, "templates", return_value=only):
            names = floor_panel.sign_map(img, unknown=unknown)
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
    """floors.pick_sign with a STAR_PRIORITY tag list (docs/STAR_PRIORITY.md);
    the rule itself is covered in tests/test_star_priority.py."""

    LEVELS = {"aries": 20, "scorpio": 40, "sagittarius": 15}

    def setUp(self):
        self._names = floors.S._sign_names
        floors.S._sign_names = {22: "aries", 40: "scorpio", 59: "sagittarius"}
        patches = [mock.patch.object(zodiac, "levels", lambda: dict(self.LEVELS)),
                   mock.patch.object(zodiac, "cap_bonus", lambda: 1),
                   mock.patch.object(zodiac, "maxed_signs", lambda *a, **k: frozenset())]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        floors.S._sign_names = self._names

    def test_a_named_sign_wins_over_deeper_and_zone(self):
        self.assertEqual(floors.pick_sign([22, 40, 59], ("scorpio",)), 40)
        self.assertEqual(floors.pick_sign([22, 40, 59], ("scorpio", "virtual")), 40)

    def test_an_absent_sign_is_skipped(self):
        self.assertEqual(floors.pick_sign([22, 59], ("scorpio",)), 59)
        self.assertEqual(floors.pick_sign([22, 59], ("scorpio", "virtual")), 22)

    def test_an_empty_list_is_the_deepest(self):
        self.assertEqual(floors.pick_sign([22, 40, 59], ()), 59)

    def test_the_live_setting_is_read_when_no_list_is_given(self):
        with mock.patch.object(s, "STAR_PRIORITY", ["virtual"], create=True):
            self.assertEqual(floors.star_priority(), ("virtual",))
            self.assertEqual(floors.pick_sign([22, 40, 59]), 22)
        with mock.patch.object(s, "STAR_PRIORITY", "virtual", create=True):   # not a list: deepest
            self.assertEqual(floors.star_priority(), ())
            self.assertEqual(floors.pick_sign([22, 40, 59]), 59)

    def test_most_left_picks_the_sign_furthest_from_its_cap(self):
        # aries 20/21 (1 left), scorpio 40/51 (11 left), sagittarius 15/16 (1)
        self.assertEqual(floors.pick_sign([22, 40, 59], ("most_left",)), 40)
        # without scorpio the two 1-left signs tie, so the deepest wins
        self.assertEqual(floors.pick_sign([22, 59], ("most_left",)), 59)

    def test_least_level_picks_the_lowest_level_sign(self):
        # sagittarius is the lowest level, although scorpio has more to gain
        self.assertEqual(floors.pick_sign([22, 40, 59], ("least_level",)), 59)
        self.assertEqual(floors.pick_sign([22, 40], ("least_level",)), 22)

    def test_cheapest_picks_the_lowest_next_level_cost(self):
        # next level: aries 20 -> 10408, scorpio 40 -> 34939, sagittarius 15 -> 11369
        self.assertEqual(floors.pick_sign([22, 40, 59], ("cheapest",)), 22)
        self.assertEqual(floors.pick_sign([40, 59], ("cheapest",)), 59)

    def test_a_sign_before_an_order_wins(self):
        self.assertEqual(floors.pick_sign([22, 40, 59], ("aries", "most_left")), 22)

    def test_an_order_skips_what_it_cannot_rank(self):
        # no export at all: the order is skipped and the deepest wins
        with mock.patch.object(zodiac, "levels", lambda: {}):
            self.assertEqual(floors.pick_sign([22, 40, 59], ("most_left",)), 59)
        # only floor 22 can be ranked, so it wins over the deeper two
        with mock.patch.object(zodiac, "levels", lambda: {"aries": 20}):
            self.assertEqual(floors.pick_sign([22, 40, 59], ("most_left",)), 22)

    def test_platinize_overrides_the_setting_with_the_lowest_stone_floor(self):
        from features.policy import strategy as policy
        floors.S._sign_names = {2: "aries", 4: "aries", 40: "scorpio", 59: "sagittarius"}
        with mock.patch.object(s, "STAR_PRIORITY", ["most_left"], create=True):
            self.assertEqual(floors.pick_sign([2, 4, 40, 59]), 40)
            with mock.patch.object(policy, "current",
                                   return_value=mock.Mock(floor_mode="platinize")):
                self.assertEqual(floors.star_priority(), ("stone", "shallowest"))
                self.assertEqual(floors.pick_sign([2, 4, 40, 59]), 2)

    def test_roman_then_the_worlds(self):
        """Owner 2026-12-30: roman, w2, w1 replaces the band table of
        roman_or_w2w1."""
        tags = ("roman", "w2", "w1")
        with mock.patch.object(s, "STAR_AVOID_BOMB_PENALTY", False, create=True):
            self.assertEqual(floors.pick_sign([22, 59, 75, 79, 83], tags), 83)
            self.assertEqual(floors.pick_sign([22, 66, 75], tags), 66)
            self.assertEqual(floors.pick_sign([22, 75], tags), 22)
            self.assertEqual(floors.pick_sign([73, 75], tags), 75)

    def test_the_migrated_roman_or_w2w1_keeps_its_floor_order(self):
        from config import settings_migration
        tags = settings_migration.star_priority_from_legacy("roman_or_w2w1", "any")
        with mock.patch.object(s, "STAR_AVOID_BOMB_PENALTY", False, create=True):
            self.assertEqual(floors.pick_sign([22, 59, 75, 79, 83, 95], tags), 95)
            self.assertEqual(floors.pick_sign([22, 66, 67, 72, 78], tags), 66)
            self.assertEqual(floors.pick_sign([22, 59, 75], tags), 59)
            self.assertEqual(floors.pick_sign([22, 75], tags), 22)
            self.assertEqual(floors.pick_sign([73, 75], tags), 75)

    def test_setting_is_live_quick_and_offers_every_sign_and_zone(self):
        from game import zones
        setting = registry.by_key("STAR_PRIORITY")
        groups = dict(setting.groups)
        self.assertEqual(setting.kind, "tags")
        self.assertEqual(setting.default, ("target_veins",))
        self.assertEqual(groups["Stars"], zodiac.SIGNS)
        self.assertEqual(groups["Vein zones"], zones.ZONE_ORDER)
        self.assertEqual(groups["Worlds"], ("w1", "w2", "w3"))
        self.assertEqual(groups["By rule"],
                         ("target_veins", "cheapest", "most_left", "least_level", "deepest", "shallowest"))
        self.assertIn("STAR_PRIORITY", registry.LIVE_KEYS)
        self.assertIn("STAR_PRIORITY", registry.QUICK_KEYS)
        for gone in ("STAR_PREFER_ZONE", "STAR_SIGN"):
            self.assertIsNone(registry.by_key(gone))

    def test_sign_note(self):
        self.assertEqual(floors.sign_note(), " (22 aries, 40 scorpio, 59 sagittarius)")


# The 2026-12-18 18:18 export: Sagittarius (index 8) at its cap 15.
EXPORT = {"stats": {"stars_star_level_array": [15, 15, 15, 11, 1, 16, 5, 21, 15, 13, 4] + [0] * 12}}


class MaxedSignTest(unittest.TestCase):
    """Owner 2026-12-18: a maxed star leaves the Stargazing menu but still
    shows on the floors; star chasing skips it."""

    def setUp(self):
        self._names = floors.S._sign_names
        floors.S._sign_names = {22: "aries", 40: "scorpio", 46: "sagittarius", 59: "leo"}
        self.levels = mock.patch.object(zodiac, "_read_levels",
                                        return_value=zodiac.levels_from_export(EXPORT))
        self.levels.start()

    def tearDown(self):
        self.levels.stop()
        floors.S._sign_names = self._names

    def test_export_order_is_the_sign_order(self):
        levels = zodiac.levels_from_export(EXPORT)
        self.assertEqual(levels["scorpio"], 21)
        self.assertEqual(levels["sagittarius"], 15)
        self.assertEqual(levels["pisces"], 0)
        self.assertEqual(zodiac.levels_from_export({}), {})
        self.assertEqual(zodiac.levels_from_export({"stats": {"stars_star_level_array": "x"}}), {})

    def test_only_signs_at_their_cap_are_maxed(self):
        self.assertEqual(zodiac.maxed_signs(), {"sagittarius"})
        self.assertEqual(zodiac.maxed_signs({"leo": 3, "virgo": 24}), {"leo"})

    def test_a_named_sign_at_its_cap_is_skipped_too(self):
        """Owner 2026-12-30: naming a star must not chase it past its cap
        (STAR_SIGN did)."""
        self.assertEqual(floors.pick_sign([22, 46], ("sagittarius",)), 22)
        self.assertIsNone(floors.pick_sign([46], ("sagittarius",)))
        self.assertEqual(floors.pick_sign([46], ("sagittarius",), maxed_ok=True), 46)

    def test_pick_sign_skips_maxed_floors(self):
        self.assertEqual(floors.pick_sign([22, 40, 46], ()), 40)
        self.assertEqual(floors.pick_sign([22, 46], ("deepsea",)), 22)
        self.assertIsNone(floors.pick_sign([46], ()))
        self.assertTrue(floors.sign_maxed(46))
        self.assertFalse(floors.sign_maxed(40))
        self.assertFalse(floors.sign_maxed(None))
        self.assertIn("46 sagittarius maxed", floors.sign_note())

    def test_maxed_ok_takes_the_best_maxed_floor_only_without_another(self):
        with mock.patch.object(zodiac, "maxed_signs", return_value=frozenset({"sagittarius", "leo"})):
            self.assertIsNone(floors.pick_sign([46, 59], ()))
            self.assertEqual(floors.pick_sign([46, 59], (), maxed_ok=True), 59)
            self.assertEqual(floors.pick_sign([46, 59], ("deepsea",), maxed_ok=True), 46)
            self.assertEqual(floors.pick_sign([22, 46, 59], (), maxed_ok=True), 22)     # levels left: first

    def test_stars_on_bomb_recharge_penalty_floors_are_ignored(self):
        """Owner 2026-12-30: "avoid bomb penalty when star chasing, default on"."""
        from features import ore_map
        slow = [f for f in range(1, 103) if ore_map.bomb_recharge_factor(f) < 1]
        self.assertEqual(slow, [67, 68, 79, 80, 81, 82])      # Infernite, Arcusite
        self.assertEqual(ore_map.bomb_recharge_factor(68), 0.40)
        self.assertEqual(ore_map.bomb_recharge_factor(80), 0.30)
        self.assertEqual(ore_map.bomb_recharge_factor(66), 1.0)
        self.assertIsNone(ore_map.bomb_recharge_factor(None))
        self.assertIsNone(ore_map.bomb_recharge_factor(400))
        self.assertIs(registry.by_key("STAR_AVOID_BOMB_PENALTY").default, True)
        self.assertIn("STAR_AVOID_BOMB_PENALTY", registry.LIVE_KEYS)
        self.assertIn("STAR_AVOID_BOMB_PENALTY", registry.QUICK_KEYS)
        with mock.patch.object(s, "STAR_PRIORITY", ["deepest"], create=True), \
             mock.patch.object(zodiac, "maxed_signs", lambda *a, **k: frozenset()):
            self.assertEqual(floors.pick_sign([22, 66, 81]), 66)
            self.assertEqual(floors.pick_sign([22, 67, 68]), 22)
            self.assertIsNone(floors.pick_sign([67, 80]))
            self.assertIsNone(floors.pick_sign([67, 80], maxed_ok=True))
            self.assertEqual(floors.pick_sign([22, 81], ("roman",)), 22)
            self.assertEqual(floors.pick_sign([22, 59, 80], ("roman", "w2", "w1")), 59)
            self.assertEqual(floors.pick_sign([22, 59, 80, 83], ("roman", "w2", "w1")), 83)
            with mock.patch.object(s, "STAR_AVOID_BOMB_PENALTY", False, create=True):
                self.assertEqual(floors.pick_sign([22, 66, 81]), 81)
                self.assertEqual(floors.pick_sign([67, 80]), 80)
        with mock.patch.object(zodiac, "maxed_signs", lambda *a, **k: frozenset()), \
             mock.patch.object(floors.S, "_sign_names", {22: "aries", 81: "scorpio"}):
            self.assertEqual(floors.pick_sign([22, 81], ("scorpio",)), 22)      # also a named sign

    def test_chase_maxed_is_a_live_setting_off_by_default(self):
        self.assertIs(registry.by_key("STAR_CHASE_MAXED").default, False)
        self.assertIn("STAR_CHASE_MAXED", registry.LIVE_KEYS)

    def test_unread_glyph_counts_as_maxed_when_every_unnamed_sign_is(self):
        # 2026-12-22 12:26: floors 5, 9 and 46 read "?"; the nine named signs
        # lacked exactly the maxed gemini, capricorn and sagittarius.
        # ophiuchus joined SIGNS on 2026-12-24, so it is one of the unnamed
        # signs here too and has to be maxed for the elimination to hold.
        levels = {"aries": 15, "taurus": 15, "gemini": 20, "cancer": 15, "leo": 3, "virgo": 22,
                  "libra": 5, "scorpio": 34, "sagittarius": 15, "capricorn": 20, "aquarius": 4,
                  "pisces": 2, "ophiuchus": 2}
        floors.S._sign_names = {3: "taurus", 5: None, 9: None, 12: "virgo", 17: "libra", 22: "aries",
                              26: "leo", 29: "aquarius", 36: "scorpio", 41: "cancer", 46: None,
                              55: "pisces"}
        with mock.patch.object(zodiac, "_read_levels", return_value=levels), \
                mock.patch.object(s, "STAR_PRIORITY", [], create=True):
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
                mock.patch.object(s, "STAR_PRIORITY", [], create=True):
            self.assertEqual(floors.pick_sign([22, 46]), 46)

    def test_a_bought_cap_level_un_maxes_every_star(self):
        # Owner 2026-12-24: "Stars also got an extra max level." The super
        # star upgrade "Star Level Caps" raises every cap, so a star sitting
        # on its base cap must be chased again, and only one at the raised
        # cap stays skipped.
        levels = {"aries": 20, "gemini": 21, "leo": 3, "pisces": 3, "ophiuchus": 2}
        with mock.patch.object(s, "STAR_PRIORITY", [], create=True):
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

    def test_every_sign_is_labelled_priced_capped_and_selectable(self):
        """What a newly discovered star needs (last: Draco, 2026-12-31)."""
        from config import registry
        from features import currency_panel
        from game import star_costs
        self.assertEqual(dict(registry.by_key("STAR_PRIORITY").groups)["Stars"], zodiac.SIGNS)
        self.assertEqual([slug for slug, _name in currency_panel.TAB_ROWS["stars"][1:]], list(zodiac.SIGNS))
        for known in (zodiac.BASE_CAPS, zodiac.templates(), star_costs.COSTS):
            self.assertEqual(set(known), set(zodiac.SIGNS))

    def test_orion_on_the_floor_panel(self):
        named = floor_panel.sign_map(frame("floors/floor_panel_world2_orion_67.png"), 42)
        self.assertEqual(named, {45: "ophiuchus", 50: "pisces", 51: "aquarius", 58: "leo", 59: "scorpio",
                                 67: "orion"})
        self.assertEqual(zodiac.SIGNS[13], "orion")

    def test_an_unread_glyph_may_be_orion_only_on_its_own_floors(self):
        floors.S._sign_names = {46: None, 69: None}
        self.addCleanup(setattr, floors.S, "_sign_names", {})
        maxed = set(zodiac.SIGNS) - {"orion"}
        self.assertTrue(floors._floor_maxed(46, maxed))
        self.assertFalse(floors._floor_maxed(69, maxed))

    def test_hercules_on_the_world3_floor_panel(self):
        panel = frame("floors/floor_panel_world3_hercules_73.png")
        self.assertEqual(floor_panel.sign_map(panel, 72), {73: "hercules"})

    def test_hercules_differs_from_every_other_sign(self):
        crop = zodiac.templates()["hercules"]
        for name, tpl in zodiac.templates().items():
            if name != "hercules":
                self.assertLess(float(cv2.matchTemplate(crop, tpl, cv2.TM_CCOEFF_NORMED)[0][0]), 0.6, name)

    def test_an_unread_glyph_may_be_hercules_only_on_its_own_floors(self):
        floors.S._sign_names = {46: None, 73: None, 83: None}
        self.addCleanup(setattr, floors.S, "_sign_names", {})
        maxed = set(zodiac.SIGNS) - {"hercules"}
        self.assertEqual(zodiac.SIGNS[14], "hercules")
        self.assertTrue(floors._floor_maxed(46, maxed))
        self.assertFalse(floors._floor_maxed(73, maxed))
        self.assertFalse(floors._floor_maxed(83, maxed))

    def test_draco_glyph_of_another_floor_is_read(self):
        """The template is the crop the bot saved on floor 86; this is the one
        it saved on floor 82 (both 2026-12-31, read as "?" until then)."""
        name, score = zodiac.classify(frame("floors/sign_draco_floor_82.png"))
        self.assertEqual(name, "draco")
        self.assertGreater(score, 0.95)
        self.assertEqual(zodiac.SIGNS[15], "draco")      # its index in stars_star_level_array

    def test_draco_differs_from_every_other_sign(self):
        crop = zodiac.templates()["draco"]
        for name, tpl in zodiac.templates().items():
            if name != "draco":
                self.assertLess(float(cv2.matchTemplate(crop, tpl, cv2.TM_CCOEFF_NORMED)[0][0]), 0.6, name)

    def test_an_unread_glyph_may_be_draco_only_on_its_own_floors(self):
        floors.S._sign_names = {46: None, 86: None, 90: None}
        self.addCleanup(setattr, floors.S, "_sign_names", {})
        maxed = set(zodiac.SIGNS) - {"draco"}
        self.assertTrue(floors._floor_maxed(46, maxed))
        self.assertFalse(floors._floor_maxed(86, maxed))
        self.assertFalse(floors._floor_maxed(90, maxed))

    def test_a_frame_caught_while_the_tab_draws_loses_signs(self):
        """The defect, from two crops the live bot saved on 2026-12-25: an
        element overlapping the box (leo, scored 0.73) and a box clipped to a
        9 px sliver (aquarius). Both read as "?"."""
        good = frame("floors/floor_panel_world2_orion_67.png")
        mid = _mid_animation(good)
        self.assertEqual(floor_panel.sign_map(good, 42)[51], "aquarius")
        self.assertEqual(floor_panel.sign_map(good, 42)[58], "leo")
        drawing = floor_panel.sign_map(mid, 42)
        self.assertIsNone(drawing[51])
        self.assertIsNone(drawing.get(58))
        self.assertFalse(floor_panel.sign_columns_same(good, mid))
        self.assertTrue(floor_panel.sign_columns_same(good, good.copy()))

    def test_the_sign_read_waits_for_the_tab_to_finish_drawing(self):
        good = frame("floors/floor_panel_world2_orion_67.png")
        frames = iter([good, good.copy()])
        names = {}
        with mock.patch.object(floors, "_show_tab", return_value=_mid_animation(good)), \
                mock.patch.object(floors.cv2, "imwrite"):
            out = floors._world_signs(lambda: next(frames), None, lambda _s: None, 2, names)
        self.assertEqual(names, {45: "ophiuchus", 50: "pisces", 51: "aquarius", 58: "leo",
                                 59: "scorpio", 67: "orion"})
        self.assertIn(67, out)

    def test_a_panel_that_never_stands_still_is_still_read(self):
        """The wait must never cost a read: it falls back to the last frame,
        which is what the reader used before the wait existed."""
        good = frame("floors/floor_panel_world2_orion_67.png")
        mid = _mid_animation(good)
        frames = iter([mid, good] * 12)
        names, logged = {}, []
        with mock.patch.object(floors, "_show_tab", return_value=good), \
                mock.patch.object(floors, "bot_log", lambda m, *a: logged.append(m)), \
                mock.patch.object(floors.cv2, "imwrite"):
            out = floors._world_signs(lambda: next(frames), None, lambda _s: None, 2, names)
        self.assertTrue(out)
        self.assertEqual(names[67], "orion")
        self.assertTrue(any("still being drawn" in m for m in logged), logged)

    def test_world3_signs_are_read_with_their_floor_numbers(self):
        """Orion also shows on 73 and 75. No frame with it there yet: its icon
        is pasted beside floor 73 of a real World 3 tab."""
        panel = frame("floors/floor_panel_world3_73_91.png")
        self.assertEqual(floor_panel.sign_map(panel, 72), {})
        x1, x2 = floor_panel.SIGN_X[0]
        y = int(round(floor_panel.FLOOR_ROW0_Y + 12 * floor_panel.FLOOR_PITCH))
        top = int(round(floor_panel.FLOOR_ROW0_Y))
        panel[top - 25:top + 25, x1:x2] = frame("floors/floor_panel_world2_orion_67.png")[y - 25:y + 25, x1:x2]
        names = {}
        with mock.patch.object(floors, "_show_tab", return_value=panel), \
                mock.patch.object(floors.cv2, "imwrite"):
            self.assertEqual(floors._world_signs(lambda: panel, None, lambda _s: None, 3, names), [73])
        self.assertEqual(names, {73: "orion"})

    def test_world3_is_read_only_when_reached_and_allowed(self):
        for deepest, cap, want in ((None, 78, False), (72, 78, False), (91, 78, True), (91, 60, False), (91, 0, True)):
            with mock.patch.object(floors.S, "_max_floor", deepest), \
                    mock.patch.object(floors.s, "veins_unlocked_to", cap, create=True):
                self.assertEqual(floors._world3_signs_wanted(), want, (deepest, cap))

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



class PreviousRunsExportTest(unittest.TestCase):
    """A star's level survives a prestige, so an export taken before the last
    one still says which signs are maxed.

    Live defect 2026-12-26: these were read through the run-scoped export(),
    which withholds a pre-prestige export. The export is hourly and the pets
    runs to level 180 prestige every ~15 minutes, so maxed_signs() was empty
    for most of every run; with nothing to skip, star chasing parked on floor
    41 (Cancer 21/21) at 02:31 while only Orion still had levels to gain."""

    # The 2026-12-26 00:50 export: everything at its cap but Orion, with the
    # "Star Level Caps +1" upgrade bought (index 5 of the super star array).
    STATS = {"stars_star_level_array": [21, 21, 21, 21, 4, 26, 21, 51, 16, 21, 11, 3, 3, 2] + [0] * 9,
             "stars_super_star_upgrades_array": [10, 7, 6, 5, 10, 1] + [0] * 16}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "latest.json"
        path.write_text(json.dumps({"stats": self.STATS, "time": 46010.4}))
        for patcher in (mock.patch.object(game_data, "_EXPORT_PATH", path),
                        mock.patch.object(s, "STAR_PRIORITY", [], create=True),
                        # taken before the last prestige, like every export the
                        # live bot holds for most of a run
                        mock.patch.object(game_data, "after_prestige", return_value=False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        game_data.reset_export_cache()
        zodiac._levels_cache.update(mtime=None, levels={})
        self.addCleanup(game_data.reset_export_cache)
        self.addCleanup(zodiac._levels_cache.update, mtime=None, levels={})
        self._names = floors.S._sign_names
        self.addCleanup(setattr, floors.S, "_sign_names", self._names)

    def test_the_levels_and_the_cap_bonus_are_still_read(self):
        self.assertEqual(zodiac.levels()["orion"], 2)
        self.assertEqual(zodiac.cap_bonus(), 1)
        self.assertEqual(zodiac.permanent_levels(), zodiac.levels())
        self.assertEqual(zodiac.permanent_cap_bonus(), zodiac.cap_bonus())

    def test_every_sign_but_the_new_ones_is_maxed(self):
        # Hercules and Draco were not discovered yet in this export (level 0)
        self.assertEqual(set(zodiac.SIGNS) - set(zodiac.maxed_signs()), {"orion", "hercules", "draco"})

    def test_star_chasing_skips_the_maxed_floors_and_takes_orions(self):
        # floor 69, not 67: STAR_AVOID_BOMB_PENALTY drops a star on 67-68
        floors.S._sign_names = {8: "aries", 28: "cancer", 41: "cancer", 69: "orion"}
        self.assertEqual(floors.pick_sign([8, 28, 41, 69]), 69)
        self.assertTrue(floors.sign_maxed(41))
        self.assertFalse(floors.sign_maxed(69))
        # with no Orion floor in reach there is no star floor worth parking on
        self.assertIsNone(floors.pick_sign([8, 28, 41]))

    def test_a_cap_seen_on_the_stars_page_beats_the_calculated_one(self):
        """Owner 2026-12-31: Aries 24/28 and Gemini 22/28 were not chosen. The
        calculated cap (base + bought cap levels) made them maxed; other
        sources raise single stars and only the page shows the real cap."""
        self.addCleanup(zodiac.forget_noted)
        floors.S._sign_names = {8: "aries", 28: "cancer", 69: "orion"}
        calculated = zodiac.cap("aries")
        self.assertIn("aries", zodiac.maxed_signs())
        self.assertIsNone(floors.pick_sign([8, 28]))
        zodiac.note_cap("aries", calculated + 6)
        self.assertEqual(zodiac.cap("aries"), calculated + 6)
        self.assertEqual(zodiac.caps()["aries"], calculated + 6)
        self.assertNotIn("aries", zodiac.maxed_signs())
        self.assertIn("cancer", zodiac.maxed_signs())
        self.assertEqual(floors.pick_sign([8, 28]), 8)
        # caps only rise, and a level at the seen cap is maxed again
        zodiac.note_cap("aries", calculated)
        self.assertEqual(zodiac.cap("aries"), calculated + 6)
        self.assertIn("aries", zodiac.maxed_signs({"aries": calculated + 6}))
        for bad in (("aries", None), ("aries", 0), ("aries", True), ("aries", "30"), ("nosign", 30)):
            zodiac.note_cap(*bad)
        self.assertEqual(zodiac._noted_caps, {"aries": calculated + 6})

    def test_seen_caps_survive_a_restart(self):
        import tempfile
        from pathlib import Path
        self.addCleanup(zodiac.forget_noted)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "star_caps.json"
            with mock.patch.object(zodiac, "_CAPS_PATH", path):
                zodiac.forget_noted()
                zodiac.note_cap("gemini", 28)
                zodiac.forget_noted()                   # the restart
                self.assertEqual(zodiac.cap("gemini", 2), 28)
                path.write_text("not json", encoding="utf-8")
                zodiac.forget_noted()
                self.assertEqual(zodiac.cap("gemini", 2), 22)      # unreadable: calculated
        zodiac.forget_noted()
        self.assertIsNone(zodiac._caps_file())          # tests never touch the live file


if __name__ == "__main__":
    unittest.main()
