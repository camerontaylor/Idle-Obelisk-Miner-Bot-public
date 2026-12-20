"""Suits follow the pulsed bomb of transmute+pulse, and the stars_bars
protocol (owner 2026-12-13).

1. "Make the switch honour whatever is in the pulse slot of a
   transmute+pulse build": the bomb the running hold pulses by hand counts
   as in use for the suit rows, like the auto-fire bomb (`Facts.pulse_bomb`,
   from `floors.hold_pulse()`).
2. "stars_bars: chain bomber + Void when plenty is engaged in either auto or
   pulse. Elixir and star[burst] when no plenty."
"""
import types
import unittest
from unittest import mock

from config import strategies
from features import beliefs, floors
from features.policy import drones, facts

from tests.test_policy_autofire import belief, make
from tests.test_policy_chain_drones import live as _live, strategy

BARS = strategy(drones={"protocol": "stars_bars"})
GOLD = strategy(drones={"protocol": "stars_gold"})


def live(**kw):
    pulse = kw.pop("pulse_bomb", None)
    f = _live(**kw)
    return f.__class__(**{**f.__dict__, "pulse_bomb": pulse})


def suit(**kw):
    return drones.suit(live(**kw))[0]


class PulseSlotTest(unittest.TestCase):
    """stars_gold (the live protocol) honours the pulsed bomb. Owner
    2026-12-16: every slot that is not Plenty (main or pulsed) wears
    Elixir + Starburst; owner 2026-12-20: Starburst only on a star park, so
    off a park that is Elixir + Void."""

    def test_the_pulsed_veinmorpher_wears_elixir_and_void(self):
        self.assertEqual(suit(applied="transmuter", pulse_bomb="veinmorph", strategy=GOLD),
                         ("elixir", "void"))

    def test_the_pulsed_plenty_wears_its_pair(self):
        self.assertEqual(suit(applied="transmuter", pulse_bomb="plenty", strategy=GOLD),
                         ("chain", "midas"))

    def test_no_plenty_wears_elixir_and_void(self):
        for applied in ("transmuter", "veinmorph", "exp", "mega", "off"):
            self.assertEqual(suit(applied=applied, strategy=GOLD), ("elixir", "void"), applied)
        self.assertEqual(suit(applied="plenty", strategy=GOLD), ("chain", "midas"))
        self.assertIsNone(suit(applied=None, strategy=GOLD))     # an unsure slot may be Plenty

    def test_the_why_names_the_row(self):
        why = drones.suit(live(applied="transmuter", pulse_bomb="veinmorph", strategy=GOLD))[2]
        self.assertIn("always", why)


class StarsBarsTest(unittest.TestCase):
    def test_rows_validate(self):
        self.assertEqual(strategies.suit_rows("stars_bars"),
                         (("vein_farm", ("veinseeker", "void")),     # owner 2026-12-19: a target farming veins
                          ("plenty_in_use", ("chain", "void")),
                          ("star_parked", ("elixir", "starburst")),   # owner 2026-12-20
                          ("always", ("elixir", "void"))))
        self.assertIn("stars_bars", strategies.SUIT_PROTOCOL_CHOICES)

    def test_plenty_on_auto_or_pulsed(self):
        self.assertEqual(suit(applied="plenty", strategy=BARS), ("chain", "void"))
        self.assertEqual(suit(applied="transmuter", pulse_bomb="plenty", strategy=BARS), ("chain", "void"))

    def test_no_plenty(self):
        for applied, pulse in (("veinmorph", None), ("transmuter", "veinmorph"), ("transmuter", None),
                               ("exp", None), ("mega", None)):
            self.assertEqual(suit(applied=applied, pulse_bomb=pulse, strategy=BARS),
                             ("elixir", "void"), (applied, pulse))

    def test_an_unknown_slot_leaves_the_suits(self):
        """Review P2: an unsure slot icon may be Plenty firing."""
        self.assertIsNone(suit(applied=None, strategy=BARS))
        self.assertEqual(suit(applied=None, pulse_bomb="plenty", strategy=BARS), ("chain", "void"))
        self.assertEqual(suit(applied="off", strategy=BARS), ("elixir", "void"))

    def test_guards_still_apply(self):
        self.assertIsNone(suit(applied="plenty", paused=True, strategy=BARS))
        self.assertIsNone(suit(applied="plenty", exact=False, strategy=BARS))
        self.assertIsNone(suit(applied="plenty", strategy={"drones": {"protocol": "stars_bars",
                                                                      "switching": False}}))

    def test_a_golden_clear_wears_the_plenty_pair(self):
        want, urgent, _why = drones.suit(live(applied="exp", golden_clear=True, strategy=BARS))
        self.assertEqual((want, urgent), (("chain", "void"), True))


class FloorsPulseTest(unittest.TestCase):
    """floors.hold_pulse(): the press hand of the last published decision."""

    def setUp(self):
        saved = floors._hold_seen
        self.addCleanup(lambda: setattr(floors, "_hold_seen", saved))

    def test_press_hand_fresh(self):
        floors._hold_seen = ({"bomb": "veinmorph", "style": "press"}, 1000.0)
        self.assertEqual(floors.hold_pulse(1001.0), "veinmorph")
        self.assertEqual(beliefs.hold_pulse(1001.0), "veinmorph")
        self.assertIsNone(floors.hold_pulse(1001.0 + floors.HOLD_RUNNING_MAX_AGE_S))

    def test_a_held_transmuter_is_no_pulse(self):
        floors._hold_seen = ({"bomb": "transmuter", "style": "hold"}, 1000.0)
        self.assertTrue(floors.hold_running(1001.0))
        self.assertIsNone(floors.hold_pulse(1001.0))

    def test_no_hand(self):
        floors._hold_seen = (None, 1000.0)
        self.assertIsNone(floors.hold_pulse(1001.0))

    def test_the_table_facts_carry_the_belief(self):
        b = make(floor=5, applied="transmuter", transmuter=800, veinmorph=2000)
        b["hold_pulse"] = belief("veinmorph")
        f = facts.build(b, GOLD)
        self.assertEqual(f.pulse_bomb, "veinmorph")
        self.assertTrue(f.veinmorph_engaged)
        self.assertFalse(f.plenty_engaged)


if __name__ == "__main__":
    unittest.main()
