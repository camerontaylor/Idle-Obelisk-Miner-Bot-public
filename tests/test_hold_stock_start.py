"""The transmute hold respects stocks.start (owner 2026-12-13).

Live 16:25: the inverted hold re-armed with 11-30 Transmuter charges right
after "stopped: Transmuter empty", although stocks.start was 300. A hold bomb
now needs `stocks.start` charges to begin, and any charge once the hold runs
(the previous decision carried its hand: the `hold_running` belief), like
every other firing bomb. Review P3 (PR #27): the slot bomb alone is no proof,
Plenty in the slot is also the ordinary resource bomb.
"""
import types
import unittest
from unittest import mock

from features import beliefs, bomb_policy as bp, floors
from features.policy import hold_bands

from tests.test_policy_autofire import belief, make, run, hand


def running(b):
    b["hold_running"] = belief(True)
    return b

INV = {"transmute_hold": "pulse", "transmute_hold_bands": "60:pulse,1:inverted",
       "transmute_hold_hand_bomb": "auto", "stocks_start": 300, "excess_range": 300,
       "excess": 2000}
LONG = {"transmute_hold": "pulse", "transmute_hold_bands": "1:pulse",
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
        self.assertNotIn("transmute+pulse", why)
        self.assertNotEqual(bomb, "transmuter")

    def test_inverted_begins_from_start(self):
        b = make(floor=5, applied="veinmorph", transmuter=300, veinmorph=2300, plenty=0, cfg=INV)
        bomb, why = run(b)
        self.assertEqual(bomb, "transmuter")
        self.assertIn("transmute+pulse", why)

    def test_inverted_keeps_running_below_start(self):
        b = running(make(floor=5, applied="transmuter", transmuter=30, veinmorph=2300, plenty=0, cfg=INV))
        self.assertEqual(hand(b), ("transmuter", {"bomb": "veinmorph", "style": "press"}))

    def test_inverted_hand_bomb_needs_start_too(self):
        b = make(floor=5, applied="plenty", transmuter=1200, veinmorph=0, plenty=40,
                 cfg={**INV, "transmute_hold_hand_bomb": "plenty"})
        self.assertNotIn("transmute+pulse", run(b)[1])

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
        # owner 2026-12-16 (no charge saving): 40 Transmuter charges are
        # available and the order ranks it first; still no hold hand
        self.assertEqual(hand(b), ("transmuter", None))
        inv = make(floor=5, applied="transmuter", transmuter=30, veinmorph=2300, plenty=0, cfg=INV)
        self.assertNotIn("transmute+pulse", run(inv)[1])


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

    def test_pulse(self):
        self.assertEqual(self.pick("plenty", "transmuter", 40, 1200, mode="pulse"), ("plenty", ""))
        self.assertEqual(self.pick("transmuter", "transmuter", 40, 1200, mode="pulse"),
                         ("transmuter", ""))
        self.assertEqual(self.pick("transmuter", "plenty", 40, 1200, mode="pulse")[0], "plenty")
        self.assertEqual(self.pick("plenty", "plenty", 40, 1200, mode="pulse", running=False),
                         ("plenty", ""))


class FloorsRecordTest(unittest.TestCase):
    """features/floors.py's record of the hold, the source of the
    `hold_running` belief and the legacy Obs (review P3s, PR #27)."""

    def setUp(self):
        saved = (floors._hold_seen, floors.last_decision, floors.last_decision_ts)
        self.addCleanup(lambda: setattr(floors, "_hold_seen", saved[0]))
        self.addCleanup(lambda: setattr(floors, "last_decision", saved[1]))
        self.addCleanup(lambda: setattr(floors, "last_decision_ts", saved[2]))

    def publish(self, hand, now):
        from features import arbiter
        decision = types.SimpleNamespace(bomb="transmuter", hand=hand, bomb_because="")
        with mock.patch.object(beliefs, "snapshot", return_value={}), \
                mock.patch.object(arbiter, "decide", return_value=decision):
            return floors._decide_bomb(5, None, None, "", (), True, None, None, lambda *_: None, now=now)

    def test_a_published_hold_hand_counts_as_running(self):
        self.assertEqual(self.publish({"bomb": "veinmorph", "style": "press"}, 1000.0), "transmuter")
        self.assertTrue(floors.hold_running(1001.0))
        self.assertTrue(beliefs.hold_running(1001.0))

    def test_a_skipped_check_keeps_it_until_the_age_limit(self):
        self.publish({"bomb": "veinmorph", "style": "press"}, 1000.0)
        floors.last_decision, floors.last_decision_ts = None, 0.0   # a check with no decision
        self.assertTrue(floors.hold_running(1000.0 + floors.HOLD_RUNNING_MAX_AGE_S))
        self.assertFalse(floors.hold_running(1001.0 + floors.HOLD_RUNNING_MAX_AGE_S))

    def test_a_decision_without_a_hand_ends_it(self):
        self.publish({"bomb": "veinmorph", "style": "press"}, 1000.0)
        self.publish(None, 1010.0)
        self.assertFalse(floors.hold_running(1011.0))

    def test_prestige_reset_clears_it(self):
        self.publish({"bomb": "veinmorph", "style": "press"}, 1000.0)
        with mock.patch.object(floors, "state"):
            floors.reset_after_prestige()
        self.assertFalse(floors.hold_running(1001.0))


if __name__ == "__main__":
    unittest.main()
