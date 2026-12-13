"""PLENTY_FIRST (owner 2026-12-13: "Repriorioritise bop over veinmorpher.
Make simple way to switch."): on deep runs the Bomb of Plenty goes before the
Veinmorpher at each stock level, and the Veinmorpher's own rows (star floor
preference, vein spending) give way while Plenty can fire."""
import unittest

from config import registry, strategies
from features import bomb_policy as bp
from features.policy import strategy as ps
from tests.test_policy_autofire import make, run, prestige


def no_delve():
    return ps.Strategy(activities=frozenset({"vein_spend"}),
                       bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, park=(),
                                      exp=ps.Exp(after_exp_gain=24, from_floor=44, excess_from_floor=38)))


class OrderTest(unittest.TestCase):
    def test_plenty_moves_before_the_veinmorpher_at_each_level(self):
        order = bp.deep_order(strategies.DEEP_BOMB_ORDER, "plenty", exp=False, plenty_first=True)
        self.assertEqual(order, (("plenty", "excess"), ("veinmorph", "excess"), ("destruct", None),
                                 ("plenty", "available"), ("veinmorph", "available")))
        # off: unchanged (the Veinmorpher first)
        self.assertEqual(bp.deep_order(strategies.DEEP_BOMB_ORDER, "plenty", exp=False)[0],
                         ("veinmorph", "excess"))
        # with the Transmuter ranked first it keeps its place; only Plenty passes the Veinmorpher
        order = bp.deep_order(strategies.DEEP_BOMB_ORDER, "transmuter+plenty", exp=False,
                              plenty_first=True)
        self.assertEqual(order[:3], (("transmuter", "excess"), ("plenty", "excess"),
                                     ("veinmorph", "excess")))

    def test_an_order_without_plenty_is_unchanged(self):
        order = (("veinmorph", None), ("destruct", None))
        self.assertEqual(bp.plenty_before_vein(order), order)

    def test_the_setting_is_live_and_off_by_default(self):
        self.assertIn("PLENTY_FIRST", registry.LIVE_KEYS)
        setting = next(x for x in registry.SETTINGS if x.key == "PLENTY_FIRST")
        self.assertEqual((setting.default, setting.choices), ("off", ("off", "on")))
        self.assertIn("PLENTY_FIRST", registry.QUICK_KEYS)          # the dashboard Home card


class TableTest(unittest.TestCase):
    CFG = {"excess": 2000, "excess_range": 100, "deep_resource_bombs": "plenty"}

    def test_both_in_excess(self):
        b = make(floor=30, applied="veinmorph", veinmorph=2437, plenty=3602, transmuter=54, cfg=self.CFG)
        self.assertEqual(run(b, no_delve())[0], "veinmorph")
        b = make(floor=30, applied="veinmorph", veinmorph=2437, plenty=3602, transmuter=54,
                 cfg={**self.CFG, "plenty_first": True})
        self.assertEqual(run(b, no_delve())[0], "plenty")

    def test_the_star_vein_row_gives_way_to_available_plenty(self):
        cfg = {**self.CFG, "star_prefer": [[1, 8], [45, 50]]}
        b = make(floor=46, applied="plenty", veinmorph=1867, plenty=600, cfg=cfg)
        self.assertEqual(run(b, no_delve())[0], "veinmorph")
        b = make(floor=46, applied="plenty", veinmorph=1867, plenty=600, cfg={**cfg, "plenty_first": True})
        self.assertEqual(run(b, no_delve())[0], "plenty")
        # Plenty empty: the Veinmorpher's row still answers
        b = make(floor=46, applied="plenty", veinmorph=1867, plenty=0, cfg={**cfg, "plenty_first": True})
        self.assertEqual(run(b, no_delve())[0], "veinmorph")

    def test_an_excess_veinmorpher_still_beats_merely_available_plenty(self):
        b = make(floor=30, applied="veinmorph", veinmorph=2437, plenty=600,
                 cfg={**self.CFG, "plenty_first": True})
        self.assertEqual(run(b, no_delve())[0], "veinmorph")

    def test_prestige_runs_are_unchanged(self):
        b = make(floor=30, applied="veinmorph", veinmorph=2437, plenty=3602,
                 cfg={**self.CFG, "plenty_first": True})
        b_off = make(floor=30, applied="veinmorph", veinmorph=2437, plenty=3602, cfg=self.CFG)
        self.assertEqual(run(b, prestige())[0], run(b_off, prestige())[0])


class VeinSpendTest(unittest.TestCase):
    def claim(self, plenty, plenty_first):
        from tests import test_policy_activities as tpa
        b = tpa.make(floor=62, star_floors=(55, 59), veinmorph=2600, plenty=plenty,
                     cfg={"vein_excess": True, "star_max_floor": 60, "plenty_first": plenty_first})
        return tpa.called("vein_spend", b)

    def test_no_move_for_the_veins_while_plenty_can_fire(self):
        self.assertIsNotNone(self.claim(600, False))
        self.assertIsNone(self.claim(600, True))
        self.assertIsNotNone(self.claim(0, True))          # Plenty empty: the move stays


if __name__ == "__main__":
    unittest.main()
