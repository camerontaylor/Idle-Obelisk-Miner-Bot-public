"""Suits follow the pulsed bomb of transmute+pulse, and the stars_bars
protocol (owner 2026-12-13).

1. "Make the switch honour whatever is in the pulse slot of a
   transmute+pulse build": the bomb the running hold pulses by hand counts
   as in use for the suit rows, like the auto-fire bomb (`Facts.pulse_bomb`,
   from `floors.hold_pulse()`).
2. "stars_bars: chain bomber + Void when plenty is engaged in either auto or
   pulse. Elixir and star[burst] when no plenty."
"""
import dataclasses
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
                         ("elixir", "void", "veinseeker"))

    def test_the_pulsed_plenty_wears_its_pair(self):
        self.assertEqual(suit(applied="transmuter", pulse_bomb="plenty", strategy=GOLD),
                         ("chain", "midas", "elixir"))

    def test_no_plenty_wears_elixir_and_void(self):
        for applied in ("transmuter", "veinmorph", "exp", "mega", "off"):
            self.assertEqual(suit(applied=applied, strategy=GOLD), ("elixir", "void", "veinseeker"), applied)
        self.assertEqual(suit(applied="plenty", strategy=GOLD), ("chain", "midas", "elixir"))
        self.assertIsNone(suit(applied=None, strategy=GOLD))     # an unsure slot may be Plenty

    def test_the_why_names_the_row(self):
        why = drones.suit(live(applied="transmuter", pulse_bomb="veinmorph", strategy=GOLD))[2]
        self.assertIn("always", why)


class StarsBarsTest(unittest.TestCase):
    def test_rows_validate(self):
        self.assertEqual(strategies.suit_rows("stars_bars"),
                         (("vein_farm", ("veinseeker", "void", "elixir")),     # owner 2026-12-19: a target farming veins
                          ("plenty_in_use", ("chain", "void", "elixir")),
                          ("star_parked", ("elixir", "starburst", "void")),   # owner 2026-12-20
                          ("always", ("elixir", "void", "veinseeker"))))
        self.assertIn("stars_bars", strategies.SUIT_PROTOCOL_CHOICES)

    def test_plenty_on_auto_or_pulsed(self):
        self.assertEqual(suit(applied="plenty", strategy=BARS), ("chain", "void", "elixir"))
        self.assertEqual(suit(applied="transmuter", pulse_bomb="plenty", strategy=BARS), ("chain", "void", "elixir"))

    def test_no_plenty(self):
        for applied, pulse in (("veinmorph", None), ("transmuter", "veinmorph"), ("transmuter", None),
                               ("exp", None), ("mega", None)):
            self.assertEqual(suit(applied=applied, pulse_bomb=pulse, strategy=BARS),
                             ("elixir", "void", "veinseeker"), (applied, pulse))

    def test_an_unknown_slot_leaves_the_suits(self):
        """Review P2: an unsure slot icon may be Plenty firing."""
        self.assertIsNone(suit(applied=None, strategy=BARS))
        self.assertEqual(suit(applied=None, pulse_bomb="plenty", strategy=BARS), ("chain", "void", "elixir"))
        self.assertEqual(suit(applied="off", strategy=BARS), ("elixir", "void", "veinseeker"))

    def test_guards_still_apply(self):
        self.assertIsNone(suit(applied="plenty", paused=True, strategy=BARS))
        self.assertIsNone(suit(applied="plenty", exact=False, strategy=BARS))
        self.assertIsNone(suit(applied="plenty", strategy={"drones": {"protocol": "stars_bars",
                                                                      "switching": False}}))

    def test_a_golden_clear_wears_the_plenty_pair(self):
        want, urgent, _why = drones.suit(live(applied="exp", golden_clear=True, strategy=BARS))
        self.assertEqual((want, urgent), (("chain", "void", "elixir"), True))


class ElBearPlusTest(unittest.TestCase):
    """Owner 2026-12-23: Elixir + Bomb Bear always; Starburst on a star,
    Veinseeker on a vein target, Frogger otherwise, whatever bomb is in use."""

    ROWS = strategy(drones={"protocol": "el_bear_plus"})
    STAR = ("elixir", "bombbear", "starburst")
    VEIN = ("elixir", "bombbear", "veinseeker")
    ELSE = ("elixir", "bombbear", "frogger")

    def facts(self, **over):
        base = {k: over.pop(k) for k in ("activity", "parked", "target_veins") if k in over}
        return dataclasses.replace(live(strategy=self.ROWS, **over), **base)

    def test_rows(self):
        self.assertIn("el_bear_plus", strategies.SUIT_PROTOCOL_CHOICES)
        for bomb in ("plenty", "veinmorph", "transmuter", "exp", "off"):
            for activity in ("star_park", "star_follow"):
                star = dict(applied=bomb, activity=activity, parked=True)
                self.assertEqual(drones.suit(self.facts(**star))[0], self.STAR, bomb)
                # the star wins over a vein target
                self.assertEqual(drones.suit(self.facts(target_veins=True, **star))[0], self.STAR, bomb)
            self.assertEqual(drones.suit(self.facts(applied=bomb, target_veins=True))[0], self.VEIN, bomb)
            self.assertEqual(drones.suit(self.facts(applied=bomb))[0], self.ELSE, bomb)

    def test_golden_clear_wears_no_plenty_pair(self):
        want, urgent, _why = drones.suit(self.facts(applied="exp", golden_clear=True))
        self.assertEqual((want, urgent), (self.ELSE, False))

    def test_guards_still_apply(self):
        self.assertIsNone(drones.suit(self.facts(applied="exp", paused=True))[0])
        self.assertIsNone(drones.suit(self.facts(applied="exp", exact=False))[0])


class ElBearVoidTest(ElBearPlusTest):
    """Owner 2026-12-27: el_bear_plus with Void in Frogger's place."""

    ROWS = strategy(drones={"protocol": "el_bear_void"})
    ELSE = ("elixir", "bombbear", "void")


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


class StarParkedLivePathTest(unittest.TestCase):
    """Owner 2026-12-20: Starburst only star parked. The live suit call
    (`floors._settle_suits`) must hand the decision's activity and the parked
    view to the facts; deploy 173ff3e did not, so a star park kept Elixir +
    Void."""

    def settle(self, activity, parked, floor=55, cfg=None):
        p = {"floor": floor, "exact": True, "hunting": False, "cfg": cfg or {}, "hold_mode": "off",
             "decided": False, "applied": "exp", "force": False}
        decision = types.SimpleNamespace(activity=activity)
        with mock.patch.object(floors, "last_decision", (decision, {})), \
                mock.patch.object(floors.state, "star_floor_active", parked, create=True), \
                mock.patch.object(floors.state, "automation_paused", False, create=True), \
                mock.patch.object(floors.policy, "current", return_value=BARS), \
                mock.patch.object(floors, "hold_pulse", return_value=None), \
                mock.patch.object(floors, "prestige_runs", return_value=False), \
                mock.patch("features.drone_suits.settle", return_value={"status": "shadow"}) as settle:
            floors._settle_suits(None, None, None, lambda m: None, p)
        return floors.last_trace["suit_table"], settle

    def test_a_star_park_wears_starburst(self):
        want, settle = self.settle("star_park", True)
        self.assertEqual(want, ("elixir", "starburst", "void"))
        self.assertEqual(settle.call_args.args[4], ("elixir", "starburst", "void"))

    def test_frogger_below_the_minable_veins(self):
        """Owner 2026-12-22, through the live cfg (`floors._table_cfg`)."""
        with mock.patch("features.game_data.export_value", return_value=12.0):
            cfg = floors._table_cfg()
        for floor, third in ((78, "veinseeker"), (79, "frogger")):
            want, settle = self.settle("climb", False, floor=floor, cfg=cfg)
            self.assertEqual(want, ("elixir", "void", third))
            self.assertEqual(settle.call_args.args[4], want)

    def test_off_a_park_no_starburst(self):
        self.assertEqual(self.settle("climb", False)[0], ("elixir", "void", "veinseeker"))
        self.assertEqual(self.settle("star_park", False)[0], ("elixir", "void", "veinseeker"))
