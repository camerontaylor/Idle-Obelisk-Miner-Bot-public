"""An armed build target no longer banks the Plenty / Transmuter charges.

Owner 2026-12-27, after BOMB_DESTRUCT_FLOOR went 60 -> 90: "Regarding the
changing of the megabomb. Replace those positions with plenty." Raising the
destruct floor took the destruct row out of reach on floors 60-89, and the
armed target reserved the resource bombs there, so with the Exp Gain gate
closed nothing was left: the live bot logged
`off (nothing applies and no bomb can fire here: off)` on floors 87-89 while
the shadow answered `plenty` (2026-12-27 12:02:19 to 12:10:29).

The reservation was a charge-preserving rule, the class the owner retired on
2026-12-26 ("Income now exceeds possible expenditure (at auto rates). For all
bombs."), and the stock half of it already went on 2026-12-16 ("remove the
charge saving").
"""
import unittest
from unittest import mock

from features import bomb_policy as bp
from features import targets
from features.policy import facts, guards, legacy_autofire

from test_policy_autofire import CFG, belief, deep, make, run

ARMED = "target workshop_w3_morph_chance armed"


def band(floor, saving, destruct_floor=90, **over):
    """The live 2026-12-27 shape: deep run, the destruct row out of reach
    below `destruct_floor`, both resource stocks available, a destruct bomb
    already applied (the slot the raise left behind)."""
    b = make(floor=floor, applied="infinity",
             cfg={**CFG, "destruct_floor": destruct_floor,
                  "deep_floor": destruct_floor, **over},
             plenty=500, transmuter=500, veinmorph=0,
             mega=800, infinity=800, exp=23967)
    b["saving"] = belief(saving)
    return b


class ThePredicate(unittest.TestCase):
    def test_no_saving_string_banks_charges_any_more(self):
        for saving in ("", ARMED, "target foo armed", "saving for Resinite",
                       "target_upgrade on"):
            with self.subTest(saving=saving):
                self.assertFalse(bp.target_banks_charges(saving))

    def test_the_reason_string_is_still_reported(self):
        """Only the rule went: the dashboard and the journal still say why the
        slot looks the way it does."""
        with mock.patch.object(targets, "armed_name", return_value="upgrade_pickaxe"):
            self.assertEqual(targets.saving(), "target upgrade_pickaxe armed")


class TheDeadBand(unittest.TestCase):
    """Floors 60-89 after the raise: a resource bomb, not nothing."""

    def test_an_armed_target_fires_a_resource_bomb_below_the_destruct_floor(self):
        for floor in (60, 77, 87, 89):
            with self.subTest(floor=floor):
                bomb, why = run(band(floor, ARMED), deep())
                self.assertIn(bomb, ("plenty", "transmuter"), why)

    def test_an_armed_target_changes_nothing_on_any_floor(self):
        """The invariant the reservation broke: the armed answer is the
        unarmed answer. Covers the band and both sides of it."""
        for floor in (30, 59, 60, 77, 87, 89, 90, 95, 120):
            with self.subTest(floor=floor):
                self.assertEqual(run(band(floor, ARMED), deep()),
                                 run(band(floor, ""), deep()))

    def test_the_raised_destruct_floor_still_owns_the_deep_floors(self):
        """The reservation is gone, the 60 -> 90 raise is not: from 90 the
        destruct row still wins with a target armed."""
        for floor in (90, 95, 120):
            with self.subTest(floor=floor):
                bomb, why = run(band(floor, ARMED), deep())
                self.assertIn(bomb, ("mega", "infinity"), why)

    def test_a_floor_in_the_band_fired_a_destruct_bomb_before_the_raise(self):
        """The owner's "those positions": with the old floor of 60 the band
        was Mega / Infinity, which is what Plenty now replaces."""
        bomb, why = run(band(87, ARMED, destruct_floor=60), deep())
        self.assertIn(bomb, ("mega", "infinity"), why)

    def test_resource_bombs_off_still_refuses(self):
        """The other refusal in the same branch must survive."""
        bomb, _why = run(band(87, ARMED, resource_bombs=False), deep())
        self.assertNotIn(bomb, ("plenty", "transmuter"))


class TheMirrors(unittest.TestCase):
    """The same rule lived in five places; all five follow the predicate."""

    def test_plenty_fires_here_ignores_an_armed_target(self):
        cfg = {**CFG, "destruct_floor": 90}
        self.assertTrue(facts.plenty_fires_here(facts.AVAILABLE, 87, cfg, 500, ARMED))
        self.assertTrue(facts.plenty_fires_here(facts.EXCESS, 87, cfg, 500, ARMED))
        # resource bombs off is still a refusal
        self.assertFalse(facts.plenty_fires_here(facts.AVAILABLE, 87,
                                                 {**cfg, "resource_bombs": False}, 500, ARMED))

    def test_resource_rest_no_longer_switches_off_for_an_armed_target(self):
        """The armed saving used to short-circuit to "off" whatever the stock
        was; now the charge threshold alone decides, as with no target."""
        def rest(count):
            return bp.resource_rest(None, True, "excess", ARMED, lambda: False,
                                    {"plenty": count, "transmuter": count},
                                    "plenty", 1050, 100)
        self.assertEqual(rest(1000), "early")      # at excess less the band
        self.assertEqual(rest(500), "off")         # the threshold still applies

    def test_the_exp_floor_fallback_is_allowed_while_a_target_is_armed(self):
        f = facts.build(band(87, ARMED, resource_min=1), deep(), now=1000.0)
        self.assertTrue(guards._fallback_ok(f))

    def test_the_legacy_shadow_tracks_the_table(self):
        obs = mock.Mock(plenty_first=True, resource_bombs=True, saving=ARMED,
                        prestige_rule="never", forced=None)
        with mock.patch.object(legacy_autofire, "_prestige", return_value=False):
            self.assertTrue(legacy_autofire._plenty_first_ok(obs))


if __name__ == "__main__":
    unittest.main()
