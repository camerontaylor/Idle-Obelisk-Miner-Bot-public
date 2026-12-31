"""STAR_PRIORITY: one ordered tag list picks the star floor
(docs/STAR_PRIORITY.md, owner 2026-12-30). The rule is pure
(features/star_priority.py); floors.pick_sign is covered in test_zodiac."""
import unittest
from pathlib import Path

from config import registry, settings_migration, validation
from features import star_priority as sp, zodiac
from game import star_costs, zones

SIGNS = {5: "aries", 22: "scorpio", 40: "cancer", 59: "orion", 66: "hercules", 83: "virgo", 95: None}
LEVELS = {"aries": 20, "scorpio": 40, "cancer": 3, "orion": 2, "hercules": 1, "virgo": 10}
CAPS = {name: base + 1 for name, base in zodiac.BASE_CAPS.items()}
ALL = sorted(SIGNS)


def choose(tags, floors=ALL, **kwargs):
    facts = {"signs": SIGNS, "levels": LEVELS, "caps": CAPS, **kwargs}
    return sp.choose(floors, tags, **facts)


class ChooseTest(unittest.TestCase):
    def test_deepest_is_the_implicit_last_entry(self):
        self.assertEqual(choose(()), 95)
        self.assertEqual(choose(("deepest",)), 95)
        self.assertEqual(choose(("shallowest",)), 5)
        # named early, deepest still runs last: the order after it decides
        self.assertEqual(choose(("deepest", "shallowest")), 5)
        self.assertEqual(choose(("deepest", "cheapest")), 40)
        self.assertIsNone(choose((), floors=[]))
        self.assertEqual(choose(("orion",), floors=[40]), 40)

    def test_a_filter_keeps_its_floors_or_is_skipped(self):
        self.assertEqual(choose(("stone",)), 5)
        self.assertEqual(choose(("w2",)), 66)             # 59 and 66: the deepest
        self.assertEqual(choose(("w3",)), 95)
        self.assertEqual(choose(("magma",)), 95)          # no star floor 9-18: skipped
        self.assertEqual(choose(("orion",)), 59)
        self.assertEqual(choose(("leo",)), 95)            # not on a floor: skipped

    def test_an_earlier_tag_decides_and_a_later_one_disambiguates(self):
        self.assertEqual(choose(("roman", "w2", "w1")), 83)
        self.assertEqual(choose(("roman", "w2", "w1"), floors=[5, 22, 40, 59, 66]), 66)
        self.assertEqual(choose(("roman", "w2", "w1"), floors=[5, 22, 40]), 40)
        self.assertEqual(choose(("w1", "scorpio")), 22)   # World 1 first, then the star inside it
        self.assertEqual(choose(("w1", "orion")), 40)     # orion is not in World 1: the deepest of it
        self.assertEqual(choose(("w2", "shallowest")), 59)
        self.assertEqual(choose(("orion", "hercules", "cheapest")), 59)
        self.assertEqual(choose(("orion", "hercules", "cheapest"), floors=[5, 22, 66]), 66)

    def test_a_named_draco_is_the_cheapest_star_of_2026_12_31(self):
        """The owner's list and the panel of 2026-12-31 08:30 (floor 68, Hercules,
        already dropped for its bomb penalty). Draco 3 costs 422500 and Orion 8
        666095, but the Draco glyph had no template, read "?" and was not
        ranked, so the bot parked on Orion's floor 65 and the tags behind
        `cheapest` never saw floor 86."""
        tags = ("cheapest", "roman", "industrial", "w1", "w2")
        levels = {"orion": 8, "hercules": 6, "draco": 3}
        unread = sp.choose([65, 86], tags, signs={65: "orion", 86: None}, levels=levels, caps=CAPS)
        named = sp.choose([65, 86], tags, signs={65: "orion", 86: "draco"}, levels=levels, caps=CAPS)
        self.assertEqual((unread, named), (65, 86))
        self.assertEqual(star_costs.cost("draco", 3), 422500)     # the Stars page, 2026-12-31

    def test_costs_above_the_calculated_cap_are_known(self):
        """The Stars page of 2026-12-31 (level -> cost of the next one)."""
        seen = {("aries", 24): 25411, ("gemini", 22): 16263, ("cancer", 23): 40658, ("capricorn", 22): 32526,
                ("aquarius", 12): 121487, ("ophiuchus", 4): 729000, ("orion", 8): 666095,
                ("hercules", 7): 806448, ("draco", 3): 422500}
        self.assertEqual({key: star_costs.cost(*key) for key in seen}, seen)
        # so the owner's list goes to Gemini's floor, not to Orion's
        signs = {9: "gemini", 22: "aries", 65: "orion", 86: "draco"}
        levels = {"gemini": 22, "aries": 24, "orion": 8, "draco": 3}
        self.assertEqual(sp.choose(sorted(signs), ("cheapest", "roman", "industrial", "w1", "w2"),
                                   signs=signs, levels=levels, caps=CAPS), 9)

    def test_cheapest_is_the_lowest_cost_of_the_next_level(self):
        costs = {SIGNS[f]: star_costs.cost(SIGNS[f], LEVELS[SIGNS[f]]) for f in ALL if SIGNS[f]}
        self.assertEqual(costs, {"aries": 10408, "scorpio": 34939, "cancer": 469, "orion": 158750,
                                 "hercules": 175000, "virgo": 2235})
        self.assertEqual(choose(("cheapest",)), 40)
        self.assertEqual(choose(("w2", "cheapest")), 59)
        self.assertEqual(choose(("cheapest",), floors=[59, 66, 95]), 59)      # 95 is unread: not ranked
        # equal costs tie, and the next tag (here the implicit deepest) decides
        twins = {5: "aries", 22: "taurus"}
        self.assertEqual(sp.choose([5, 22], ("cheapest",), signs=twins,
                                   levels={"aries": 4, "taurus": 4}, caps=CAPS), 22)
        self.assertEqual(sp.choose([5, 22], ("cheapest", "shallowest"), signs=twins,
                                   levels={"aries": 4, "taurus": 4}, caps=CAPS), 5)

    def test_the_level_orders(self):
        # levels left: aries 1, scorpio 11, cancer 18, orion 19, hercules 20, virgo 16
        self.assertEqual(choose(("most_left",)), 66)
        self.assertEqual(choose(("least_level",)), 66)
        self.assertEqual(choose(("w1", "most_left")), 40)
        self.assertEqual(choose(("w1", "least_level")), 40)

    def test_an_order_that_can_rank_nothing_is_skipped(self):
        for tag in ("cheapest", "most_left", "least_level"):
            with self.subTest(tag=tag):
                self.assertEqual(choose((tag,), levels={}), 95)
                self.assertEqual(choose((tag, "stone"), levels={}), 5)
        # a level past the cost table has no known cost
        self.assertIsNone(star_costs.cost("aries", 40))
        self.assertEqual(choose(("cheapest",), floors=[5, 22], levels={"aries": 40, "scorpio": 40}), 22)
        self.assertEqual(choose(("cheapest",), floors=[5, 22], levels={"aries": 40}), 22)

    def test_target_veins_is_the_zone_a_target_is_short_of(self):
        self.assertEqual(choose(("target_veins",)), 95)                       # none short
        self.assertEqual(choose(("target_veins",), target=(55, 60)), 59)
        self.assertEqual(choose(("target_veins", "w1"), target=(9, 18)), 40)   # no star floor there

    def test_clean_keeps_order_and_drops_repeats_and_junk(self):
        self.assertEqual(sp.clean(["W1", " cheapest ", "w1", 3, ""]), ("w1", "cheapest"))
        self.assertEqual(sp.clean("w1"), ())
        self.assertEqual(sp.clean(None), ())


class TagCatalogueTest(unittest.TestCase):
    def test_the_registry_groups_are_the_game_tables(self):
        groups = dict(registry.STAR_TAG_GROUPS)
        self.assertEqual(groups["Vein zones"], zones.ZONE_ORDER)
        self.assertEqual(set(groups["Vein zones"]), set(zones.VEIN_ZONES))
        self.assertEqual(groups["Stars"], zodiac.SIGNS)
        self.assertEqual(groups["Worlds"], tuple(sp.WORLDS))
        self.assertEqual(set(groups["By rule"]), set(sp.ORDERS) | {sp.TARGET_VEINS})
        self.assertEqual(sp.WORLDS, {"w1": (1, 42), "w2": (43, 72), "w3": (73, 102)})
        for gone in ("stone_lowest", "stone_2_7", "virtual+cloud", "valley+stone", "roman_or_w2w1", "auto"):
            self.assertNotIn(gone, registry.by_key("STAR_PRIORITY").tags)

    def test_the_dashboard_gets_a_name_for_every_tag_and_an_icon_where_there_is_one(self):
        field = registry.field(registry.by_key("STAR_PRIORITY"))
        tags = registry.by_key("STAR_PRIORITY").tags
        self.assertEqual(set(field["tag_names"]), set(tags))
        self.assertEqual((field["tag_names"]["target_veins"], field["tag_names"]["jungle"]),
                         ("Zone a target needs", "Jungle"))
        icons = Path(__file__).resolve().parents[1] / "web/static/images/game"
        for tag in (*zones.ZONE_ORDER, *zodiac.SIGNS):
            name = f"{tag}_veins" if tag in zones.ZONE_ORDER else tag
            self.assertEqual(field["tag_icons"].get(tag), name if (icons / f"{name}.png").exists() else None, tag)
        self.assertEqual((set(field["orders"]), field["tail"]), (set(sp.ORDERS), "deepest"))

    def test_a_tags_setting_validates_a_list_of_distinct_known_tags(self):
        rule = validation.rule_for(registry.by_key("STAR_PRIORITY"))
        for good in ([], ["cheapest"], ["roman", "w2", "w1"], ["orion", "hercules", "cheapest"]):
            rule(good, "p")
        for bad in ("cheapest", ["nope"], ["w1", "w1"], [1], None, ("w1",), ["stone_lowest"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                rule(bad, "p")

    def test_a_tags_setting_needs_groups_and_a_tuple_default(self):
        ok = registry.Setting("X", "stars", ("a",), "tags", groups=(("G", ("a", "b")),))
        self.assertEqual(ok.tags, ("a", "b"))
        self.assertEqual(registry.field(ok)["groups"], [{"label": "G", "tags": ["a", "b"]}])
        self.assertEqual(registry.field(ok)["default"], ["a"])
        for default, groups in ((["a"], (("G", ("a",)),)), (("c",), (("G", ("a",)),)), ((), ()),
                                (("a", "a"), (("G", ("a",)),)), ((), (("G", ("a", "a")),))):
            with self.subTest(default=default, groups=groups), self.assertRaises(ValueError):
                registry.Setting("X", "stars", default, "tags", groups=groups)

    def test_the_module_default_is_a_list_of_its_own(self):
        namespace = {}
        registry.install_defaults(namespace, "stars")
        self.assertEqual(namespace["STAR_PRIORITY"], ["target_veins"])
        namespace["STAR_PRIORITY"].append("x")
        self.assertEqual(registry.by_key("STAR_PRIORITY").default, ("target_veins",))


class LegacyTest(unittest.TestCase):
    def test_every_old_choice_has_its_tags(self):
        cases = {("auto", "any"): ["target_veins"], ("deepest", "any"): ["deepest"],
                 ("most_left", "any"): ["most_left"], ("least_level", "any"): ["least_level"],
                 ("volcano", "any"): ["volcano"], ("virtual+cloud", "any"): ["cloud", "virtual"],
                 ("valley+stone", "any"): ["valley", "stone"], ("stone_lowest", "any"): ["stone", "shallowest"],
                 ("stone_2_7", "any"): ["stone"], ("stone_2_6", "any"): ["stone"],
                 ("deepest", "scorpio"): ["scorpio", "deepest"], (None, "leo"): ["leo", "target_veins"],
                 ("deepest", None): ["deepest"], ("nope", "nope"): [], (7, 7): ["target_veins"]}
        for (zone, sign), tags in cases.items():
            with self.subTest(zone=zone, sign=sign):
                self.assertEqual(settings_migration.star_priority_from_legacy(zone, sign), tags)
        rule = validation.rule_for(registry.by_key("STAR_PRIORITY"))
        for tags in settings_migration.LEGACY_STAR_ZONES.values():
            rule(list(tags), "p")

    def test_a_saved_file_is_carried_once_and_a_saved_list_wins(self):
        migrate = settings_migration.migrate_sections
        saved = {"stars": {"STAR_PREFER_ZONE": "roman_or_w2w1", "STAR_SIGN": "any", "STAR_CHASE_MAXED": True}}
        clean, changed = migrate(saved)
        self.assertTrue(changed)
        self.assertEqual(clean, {"stars": {"STAR_CHASE_MAXED": True, "STAR_PRIORITY": [
            "neon", "warfront", "industrial", "roman", "jungle", "valley", "beach", "deepsea", "w1"]}})
        self.assertEqual(migrate(clean), (clean, False))
        both = {"stars": {"STAR_PREFER_ZONE": "deepest", "STAR_PRIORITY": ["cheapest"]}}
        self.assertEqual(migrate(both)[0], {"stars": {"STAR_PRIORITY": ["cheapest"]}})
        old = {"floors": {"STAR_PREFER_ZONE": "valley", "STAR_SIGN": "scorpio"}}
        self.assertEqual(migrate(old)[0], {"stars": {"STAR_PRIORITY": ["scorpio", "valley"]}})
        self.assertEqual(migrate({"stars": {"STAR_CHASE_MAXED": True}}),
                         ({"stars": {"STAR_CHASE_MAXED": True}}, False))


if __name__ == "__main__":
    unittest.main()
