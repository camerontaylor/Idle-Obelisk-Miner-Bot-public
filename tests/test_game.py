"""The Game tier (game/): pure game facts, and no drift from ore_map."""
import unittest

import game
from features import ore_map
from game import zones
from game.bombs import BOMB_NAMES, BOMBS, STOCKED_BOMBS


class ZonesTest(unittest.TestCase):
    def test_worlds(self):
        self.assertEqual((zones.WORLD1_LAST, zones.WORLD2_FIRST), (42, 43))
        self.assertEqual(zones.world_of(1), 1)
        self.assertEqual(zones.world_of(42), 1)
        self.assertEqual(zones.world_of(43), 2)
        self.assertEqual(zones.world_of(72), 2)
        self.assertEqual(zones.world_of(73), 3)
        self.assertEqual(zones.world_of(102), 3)
        self.assertEqual(zones.world_offset(1), 0)
        self.assertEqual(zones.world_offset(2), 42)
        self.assertEqual(zones.world_offset(3), 72)
        self.assertEqual(zones.world_of(0), None)
        self.assertEqual(zones.world_of(None), None)
        self.assertEqual(zones.world_of("x"), None)

    def test_zone_of_matches_the_table_edges(self):
        self.assertEqual(zones.zone_of(1), "stone")
        self.assertEqual(zones.zone_of(8), "stone")
        self.assertEqual(zones.zone_of(9), "magma")
        self.assertEqual(zones.zone_of(42), "atomic")
        self.assertEqual(zones.zone_of(43), "deepsea")
        self.assertEqual(zones.zone_of(72), "volcano")
        self.assertEqual(zones.zone_of(73), "jurassic")
        self.assertEqual(zones.zone_of(78), "jurassic")
        self.assertEqual(zones.zone_of(79), "roman")
        self.assertEqual(zones.zone_of(102), "neon")
        self.assertIsNone(zones.zone_of(103))
        self.assertEqual(zones.zone_floors("Space"), (25, 30))
        self.assertEqual(zones.zone_floors(" Valley "), (55, 60))
        self.assertIsNone(zones.zone_floors("nowhere"))

    def test_every_floor_1_to_102_is_in_exactly_one_zone(self):
        seen = []
        for floor in range(1, 103):
            zone = zones.zone_of(floor)
            self.assertIsNotNone(zone, floor)
            self.assertEqual(zones.VEIN_ZONES[zone][0] <= floor <= zones.VEIN_ZONES[zone][1], True)
            seen.append(zone)
        self.assertEqual(set(seen), set(zones.ZONE_ORDER))

    def test_has_veins_uses_the_account_limit(self):
        self.assertTrue(zones.has_veins(60, 60))
        self.assertFalse(zones.has_veins(61, 60))
        self.assertTrue(zones.has_veins(61, 66))
        self.assertTrue(zones.has_veins(61, 0))      # 0 = no limit
        self.assertFalse(zones.has_veins(73, 66))    # Jurassic, not unlocked
        self.assertTrue(zones.has_veins(73, 78))
        self.assertFalse(zones.has_veins(85, 84))    # Industrial, not unlocked
        self.assertFalse(zones.has_veins(103, 0))    # outside the vein table


class BombsTest(unittest.TestCase):
    def test_names_cover_every_bomb(self):
        self.assertEqual(set(BOMB_NAMES), set(BOMBS))
        self.assertEqual(set(STOCKED_BOMBS), set(BOMBS) - {"founders"})
        self.assertEqual(BOMB_NAMES["veinmorph"], "Veinmorpher Bomb")


class CritFloorsTest(unittest.TestCase):
    def test_crit_floors_are_exactly_the_crit_or_only_ores(self):
        crit = {"Super crit+ only", "Ultra crit+ only"}
        expected = {floor for floor in range(1, ore_map.LAST_FLOOR + 1)
                    if crit & set(ore_map.floor_mods(floor))}
        self.assertEqual(set(game.CRIT_FLOORS), expected)
        for floor in (43, 44, 49, 50, 51, 52, 55, 56, 57, 58, 61, 62, 63, 64):
            self.assertTrue(game.crit_floor(floor), floor)
        for floor in (42, 45, 48, 53, 54, 59, 60, 65):
            self.assertFalse(game.crit_floor(floor), floor)
        self.assertFalse(game.crit_floor(None))
        self.assertFalse(game.crit_floor("x"))


class ReExportTest(unittest.TestCase):
    def test_ore_map_keeps_the_old_names(self):
        self.assertIs(ore_map.VEIN_ZONES, game.VEIN_ZONES)
        self.assertEqual(ore_map.zone_floors("cloud"), (31, 36))
        self.assertEqual(ore_map.zone_floors("cloud"), game.zone_floors("cloud"))


if __name__ == "__main__":
    unittest.main()
