"""The transmute hold respects stocks.start (owner 2026-12-13).

Live 16:25: the inverted hold re-armed with 11-30 Transmuter charges right
after "stopped: Transmuter empty", although stocks.start was 300. A hold bomb
now needs `stocks.start` charges to begin, and any charge once the hold runs
(the previous decision carried its hand: the `hold_running` belief), like
every other firing bomb. Review P3 (PR #27): the slot bomb alone is no proof,
Plenty in the slot is also the ordinary resource bomb.
"""
import unittest

from features import bomb_policy as bp
from features.policy import hold_bands

from tests.test_policy_autofire import belief, make, run, hand


def running(b):
    b["hold_running"] = belief(True)
    return b

INV = {"transmute_hold": "long", "transmute_hold_bands": "60:long,1:inverted",
       "transmute_hold_hand_bomb": "auto", "stocks_start": 300, "excess_range": 300,
       "excess": 2000}
LONG = {"transmute_hold": "long", "transmute_hold_bands": "1:long",
        "stocks_start": 300, "excess_range": 300, "excess": 2000}


class StockedTest(unittest.TestCase):
    def test_start_to_begin_any_while_running(self):
        self.assertFalse(hold_bands.stocked(30, 300, running=False))
        self.assertTrue(hold_bands.stocked(300, 300, running=False))
        self.assertTrue(hold_bands.stocked(30, 300, running=True))
        self.assertFalse(hold_bands.stocked(0, 300, running=True))
        self.assertFalse(hold_bands.stocked(None, 300, running=True))

    def test_inverted_hand_defaults_keep_the_old_any_charge_rule(self):
        self.assertEqual(hold_bands.inverted_hand("plenty", choice="plenty", plenty=5,
                                                  transmuter=5, vein=0), "plenty")


class TableTest(unittest.TestCase):
    """features/policy/autofire.py, the live table."""

    def test_inverted_does_not_begin_on_a_short_transmuter(self):
        # the live case: Veinmorpher in the slot, 30 Transmuter charges
        b = make(floor=5, applied="veinmorph", transmuter=30, veinmorph=2300, plenty=0, cfg=INV)
        bomb, why = run(b)
        self.assertNotIn("transmute hold inverted", why)
        self.assertNotEqual(bomb, "transmuter")

    def test_inverted_begins_from_start(self):
        b = make(floor=5, applied="veinmorph", transmuter=300, veinmorph=2300, plenty=0, cfg=INV)
        bomb, why = run(b)
        self.assertEqual(bomb, "transmuter")
        self.assertIn("transmute hold inverted", why)

    def test_inverted_keeps_running_below_start(self):
        b = running(make(floor=5, applied="transmuter", transmuter=30, veinmorph=2300, plenty=0, cfg=INV))
        self.assertEqual(hand(b), ("transmuter", {"bomb": "veinmorph", "style": "press"}))

    def test_inverted_hand_bomb_needs_start_too(self):
        b = make(floor=5, applied="plenty", transmuter=1200, veinmorph=0, plenty=40,
                 cfg={**INV, "transmute_hold_hand_bomb": "plenty"})
        self.assertNotIn("transmute hold inverted", run(b)[1])

    def test_long_needs_start_on_both_stocks(self):
        short = make(floor=40, applied="transmuter", plenty=1200, transmuter=40, cfg=LONG)
        self.assertNotIn("transmute hold:", run(short)[1])
        ok = make(floor=40, applied="transmuter", plenty=1200, transmuter=400, cfg=LONG)
        self.assertEqual(run(ok)[0], "plenty")
        on = running(make(floor=40, applied="plenty", plenty=1200, transmuter=40, cfg=LONG))
        self.assertEqual(run(on)[0], "plenty")
        self.assertEqual(hand(on), ("plenty", {"bomb": "transmuter", "style": "hold"}))

    def test_plenty_in_the_slot_alone_does_not_count_as_running(self):
        """Review P3: Plenty applied by the ordinary rule, 40 Transmuter
        charges, no hold last check: the hold does not begin."""
        b = make(floor=40, applied="plenty", plenty=1200, transmuter=40, cfg=LONG)
        self.assertEqual(hand(b), ("plenty", None))
        inv = make(floor=5, applied="transmuter", transmuter=30, veinmorph=2300, plenty=0, cfg=INV)
        self.assertNotIn("transmute hold inverted", run(inv)[1])


class LegacyTest(unittest.TestCase):
    """features/bomb_policy.py, the legacy chain's row (reverse shadow)."""

    def pick(self, want, applied, trans, other, mode="inverted", start=300, running=None):
        if running is None:
            running = applied == ("transmuter" if mode == "inverted" else "plenty")
        return bp.transmute_hold_pick(
            want, {"plenty": other, "transmuter": trans}, on=True, hunting=False, exact=True,
            applied=applied, mode=mode, vein=other, hand_bomb="auto", start=start, running=running)

    def test_inverted(self):
        self.assertEqual(self.pick("veinmorph", "veinmorph", 30, 2300), ("veinmorph", ""))
        self.assertEqual(self.pick("veinmorph", "veinmorph", 300, 2300)[0], "transmuter")
        self.assertEqual(self.pick("veinmorph", "transmuter", 30, 2300)[0], "transmuter")

    def test_long(self):
        self.assertEqual(self.pick("plenty", "transmuter", 40, 1200, mode="long"), ("plenty", ""))
        self.assertEqual(self.pick("transmuter", "transmuter", 40, 1200, mode="long"),
                         ("transmuter", ""))
        self.assertEqual(self.pick("transmuter", "plenty", 40, 1200, mode="long")[0], "plenty")
        self.assertEqual(self.pick("plenty", "plenty", 40, 1200, mode="long", running=False),
                         ("plenty", ""))


if __name__ == "__main__":
    unittest.main()
