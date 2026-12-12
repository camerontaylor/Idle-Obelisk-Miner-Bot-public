"""The legacy auto-fire chain as the phase 3c reverse shadow
(features/policy/legacy_autofire.py).

It is restored from `865e445` and must keep deciding exactly as the live chain
did: the journal compares it with the actuated bomb, so a rule that changed in
the restoration is a false difference. These tests pin one owner rule each on
hand-built observations (no screen, no settings, no module state).
"""
import unittest
from dataclasses import replace

from config import strategies
from features.policy import legacy_autofire as legacy
from features.policy import strategy as ps

DEEP_ORDER = strategies.DEEP_BOMB_ORDER


def deep(activities=("delve",), rule="never", exp_first=False):
    return ps.Strategy(
        floor_mode="delve_stars", activities=frozenset(activities),
        prestige=ps.Prestige(rule=rule),
        bombs=ps.Bombs(order=DEEP_ORDER, exp=ps.Exp(rule="exp_gain_gate", first=exp_first)))


def obs(**kw):
    """The deep-run observations the journal recorded (docs/ARCH_PHASE3B_DIFFERENCES.md):
    floor 59, Plenty applied and available, the Transmuter in excess."""
    base = dict(floor=59, exact=59, exp=600, applied="plenty",
                early={"plenty": 618, "transmuter": 2789}, vein=0, destruct={},
                world1_done=True, hunting=False,      # the Grainbow workflow is off
                tiers=((0, 38), (300, 19), (900, 0)),
                resource_min=1050, ex=1050, ex_range=100, strategy=deep())
    base.update(kw)
    base.setdefault("exp_mem", base["exp"])     # _last_exp_count: this check's read
    return legacy.Obs(**base)


class ReverseShadowTest(unittest.TestCase):
    def test_the_contract_hold_deep_pick_takes_the_most_valuable_excess_bomb(self):
        """3b group C1: during a contract hold the legacy deep pick switched to
        the most valuable excess resource bomb (the C1 question)."""
        bomb, reasons = legacy.decide(obs(held=True, delve=True))
        self.assertEqual(bomb, "transmuter")
        self.assertTrue(any("excess" in r for r in reasons), reasons)

    def test_the_remembered_exp_count_decides_when_the_panel_was_not_read(self):
        """The chain used `_last_exp_count` (the panel read, kept while a
        check cannot read it) for `wanted_bomb`, the deep picks and the Exp
        buff, and the count read this check only for star hunting. Both
        inputs are in `Obs`: `exp` (this check) and `exp_mem`."""
        shallow = dict(floor=20, exact=20, applied="plenty",
                       early={"plenty": 200, "transmuter": 0}, resource_min=1050)
        self.assertEqual(legacy.decide(obs(**shallow, exp=None, exp_mem=1200))[0], "exp")
        self.assertEqual(legacy.decide(obs(**shallow, exp=None, exp_mem=None))[0], "plenty")

    def test_a_guessed_floor_keeps_what_is_applied(self):
        # Owner 2026-12-12: "when uncertain ... continuing with whatever it was doing".
        o = obs(floor=None, exact=None, exp=1200, applied="off")
        self.assertEqual(legacy.decide(o)[0], "off")
        self.assertEqual(legacy.actuated(o, "off"), "off")
        # the chain stays on the resource category; the actuation keeps the
        # stock the slot had (the panel chooser would have taken the larger)
        o = obs(floor=None, exact=None, exp=1200, applied="plenty",
                early={"plenty": 1200, "transmuter": 300})
        self.assertEqual(legacy.decide(o)[0], "early")
        self.assertEqual(legacy.actuated(o, "early"), "plenty")

    def test_the_exp_floor_blocks_exp_below_it_like_the_live_chain(self):
        """Owner 2026-12-12 (live `68ce27a`): the shadow carries the same
        `bp.exp_floor_block` call, on the floor the live call sees - the exact
        floor only, because live passes `exact or floor` with `floor` already
        None off an exact floor. The table itself uses the guess; the two
        disagree on a guessed floor, which the journal will show until base
        code is fixed."""
        pick = dict(exp=1200, exp_mem=1200, applied="off", vein=0,
                    early={"plenty": 0, "transmuter": 0},   # the value order takes Exp
                    destruct_floor=100, exp_min_floor=60)
        bomb, reasons = legacy.decide(obs(**pick, floor=45, exact=45))
        self.assertEqual(bomb, "early")                    # blocked below the floor
        self.assertTrue(any("Exp Bomb held below floor 60" in r for r in reasons), reasons)
        self.assertEqual(legacy.decide(obs(**pick, floor=60, exact=60))[0], "exp")
        self.assertEqual(legacy.decide(obs(**dict(pick, exp_min_floor=0), floor=45, exact=45))[0], "exp")
        # live passes `exact or floor` with `floor` already None off an exact
        # floor, so a guessed floor never blocks (the table does: see the test
        # in test_policy_autofire.py)
        self.assertEqual(legacy.decide(obs(**dict(pick, applied="exp"), floor=None,
                                         exact=None))[0], "exp")
        # the Veinmorpher when its row qualifies
        self.assertEqual(legacy.decide(obs(**dict(pick, vein=2000), floor=45, exact=45))[0], "veinmorph")

    def test_the_star_floor_exp_keeps_the_live_exp_min_floor_gate(self):
        """`floors.star_exp` (the live wrapper) returns False below
        EXP_MIN_FLOOR, so a Grainbow run puts its own bomb back instead of
        Exp; the shadow mirrors that."""
        star = dict(floor=27, exact=27, exp=5000, exp_mem=5000, applied="off",
                    parked=True, hunting=True, exp_min_floor=60, star_exp_min_floor=1,
                    early={"plenty": 0, "transmuter": 2500})
        self.assertEqual(legacy.decide(obs(**star))[0], "transmuter")
        self.assertEqual(legacy.decide(obs(**dict(star, exp_min_floor=0)))[0], "exp")

    def test_the_transmute_hold_puts_plenty_on_auto_fire(self):
        bomb, reasons = legacy.decide(obs(floor=30, exact=30, hold_on=True,
                                          early={"plenty": 300, "transmuter": 400}))
        self.assertEqual(bomb, "plenty")
        self.assertTrue(any("transmute hold" in r for r in reasons), reasons)

    def test_the_forced_hold_on_the_hold_floor_puts_plenty_over_any_pick(self):
        # TRANSMUTE_HOLD_FORCE=hold_floor (the owner's 2026-12-11/12 trial).
        bomb, reasons = legacy.decide(obs(floor=65, exact=65, hold_on=True, hold_force=True,
                                          hold_floor=65, parked=True, parked_final=True,
                                          parked_floor=65, vein=2600))
        self.assertEqual(bomb, "plenty")
        self.assertTrue(any("forced on the hold floor" in r for r in reasons), reasons)

    def test_the_exp_gain_hold_falls_back_to_a_resource_bomb(self):
        bomb, reasons = legacy.decide(obs(floor=40, exact=40, exp=1200, gate=False))
        self.assertNotEqual(bomb, "exp")
        self.assertTrue(any("Exp Gain" in r for r in reasons), reasons)

    def test_a_farm_target_fires_its_own_bomb_and_pulses(self):
        bomb, _reasons = legacy.decide(obs(farming=62, target_ore=True,
                                           early={"plenty": 1200, "transmuter": 400}))
        self.assertEqual(bomb, "plenty")
        self.assertEqual(legacy.decide(obs(farming=62, farm_pulse=True))[0], "pulse")
        # a vein farm is not a pulse: the Veinmorpher fires on auto-fire
        self.assertEqual(legacy.decide(obs(farming=62, vein_farm=True, vein=1600,
                                           farm_pulse=True))[0], "veinmorph")

    def test_hunting_turns_auto_fire_off_or_keeps_the_transmuter_in_excess(self):
        self.assertEqual(legacy.decide(obs(floor=20, exact=20, hunting=True,
                                           early={"plenty": 300, "transmuter": 1200}))[0],
                         "transmuter")
        self.assertEqual(legacy.decide(obs(floor=20, exact=20, hunting=True,
                                           early={"plenty": 300, "transmuter": 100}))[0], "off")

    def test_a_prestige_run_keeps_the_exp_bomb_first(self):
        # prestige.bombs.exp.first: the destruct floor does not apply to Exp.
        bomb, _reasons = legacy.decide(obs(floor=65, exact=65, exp=1200,
                                           strategy=deep(rule="level", exp_first=True)))
        self.assertEqual(bomb, "exp")

    def test_decide_is_pure(self):
        o = obs(held=True, delve=True)
        first = legacy.decide(o)
        self.assertEqual(legacy.decide(o), first)
        with self.assertRaises(Exception):
            o.floor = 30          # frozen: the caller cannot race the shadow
        self.assertEqual(legacy.decide(replace(o, held=False))[0], "transmuter")
        guessed = replace(o, floor=None, exact=None)
        self.assertEqual(legacy.decide(guessed)[0], "transmuter")   # early_swap: the wider stock
        self.assertEqual(legacy.actuated(guessed, "transmuter"), "transmuter")

    def test_no_strategy_record_gives_no_answer(self):
        self.assertEqual(legacy.decide(obs(strategy=None)), (None, ["no strategy record"]))


if __name__ == "__main__":
    unittest.main()
