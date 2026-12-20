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
                       early={"plenty": 0, "transmuter": 0}, resource_min=1050)
        self.assertEqual(legacy.decide(obs(**shallow, exp=None, exp_mem=1200))[0], "exp")
        self.assertEqual(legacy.decide(obs(**shallow, exp=None, exp_mem=None))[0], "off")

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
        """Owner 2026-12-12 (live `68ce27a`, fix `2988c5c`): the shadow carries
        the same `bp.exp_floor_block` call on `exact or guess` - the floor the
        table's guard 7 uses too, so a guessed floor counts on both sides. The
        fallback needs live's `exp_floor_early_ok` go-ahead (`0d58b78`,
        `dbcab11`): not a saving target, not below `resource_min`."""
        pick = dict(exp=1200, exp_mem=1200, applied="off", vein=0,
                    early={"plenty": 300, "transmuter": 0},
                    resource_min=None,            # the resource rule has no threshold
                    destruct_floor=100, exp_min_floor=60)
        bomb, reasons = legacy.decide(obs(**pick, floor=45, exact=45))
        self.assertEqual(bomb, "plenty")               # the deep order leaves Exp out below the floor
        # a prestige run keeps Exp in its order, so the block itself fires there
        bomb, reasons = legacy.decide(obs(**dict(pick, strategy=deep(rule="xp", exp_first=True)),
                                        floor=45, exact=45))
        self.assertEqual(bomb, "early")
        self.assertTrue(any("Exp Bomb held below floor 60" in r for r in reasons), reasons)
        # Exp has no excess rank (owner 2026-12-20): with Plenty empty it fires
        dry = dict(pick, early={"plenty": 0, "transmuter": 0})
        self.assertEqual(legacy.decide(obs(**dry, floor=60, exact=60))[0], "exp")
        self.assertEqual(legacy.decide(obs(**dict(dry, exp_min_floor=0), floor=45, exact=45))[0], "exp")
        # a guessed floor counts (live 2988c5c): below the floor the applied
        # Exp is replaced, at or above it the applied Exp stays
        self.assertEqual(legacy.decide(obs(**dict(pick, applied="exp"), floor=None,
                                         exact=None, guess=30))[0], "early")
        self.assertEqual(legacy.decide(obs(**dict(pick, applied="exp"), floor=None,
                                         exact=None, guess=64))[0], "exp")
        # live `exp_floor_early_ok`: the fallback only fires where the resource
        # rule would - a saving target, a stock below `resource_min` or the
        # resource bombs switched off turn the block off instead of naming a
        # bomb the rule would not fire (a prestige run keeps Exp in its order,
        # so the block itself answers here)
        prestige = dict(pick, strategy=deep(rule="xp", exp_first=True))
        self.assertEqual(legacy.decide(obs(**prestige, floor=45, exact=45))[0], "early")
        self.assertEqual(legacy.decide(obs(**dict(prestige, saving="target Stone"),
                                         floor=45, exact=45))[0], "off")
        self.assertEqual(legacy.decide(obs(**dict(prestige, resource_min=1050),
                                         floor=45, exact=45))[0], "off")
        self.assertEqual(legacy.decide(obs(**dict(prestige, resource_min=1050,
                                                  early={"plenty": 1200, "transmuter": 0}),
                                         floor=45, exact=45))[0], "early")
        self.assertEqual(legacy.decide(obs(**dict(prestige, resource_bombs=False),
                                         floor=45, exact=45))[0], "off")
        # the Veinmorpher when its row qualifies
        self.assertEqual(legacy.decide(obs(**dict(pick, vein=2000), floor=45, exact=45))[0], "veinmorph")
        # the shadow's own early_ok answer is live's `exp_floor_early_ok`
        self.assertTrue(legacy._exp_floor_early_ok(obs(**pick, floor=45, exact=45)))
        self.assertFalse(legacy._exp_floor_early_ok(obs(**dict(pick, saving="target Stone"),
                                                       floor=45, exact=45)))
        self.assertFalse(legacy._exp_floor_early_ok(obs(**dict(pick, resource_min=1050),
                                                       floor=45, exact=45)))
        self.assertFalse(legacy._exp_floor_early_ok(obs(**dict(pick, resource_bombs=False),
                                                       floor=45, exact=45)))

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


class DeepResourceBombsShadowTest(unittest.TestCase):
    """Live `5bd9c50` in the reverse shadow: DEEP_RESOURCE_BOMBS picks the
    deep order's resource bombs and their rank (`plenty` never fires the
    Transmuter), the deep order carries no Exp entry below EXP_MIN_FLOOR, and
    the Exp limit's substitute is Plenty under `plenty`."""

    def test_the_choice_sets_the_rank(self):
        full = dict(early={"plenty": 2900, "transmuter": 2900})   # both in excess
        self.assertEqual(legacy.decide(obs(deep_choice="transmuter+plenty", **full))[0],
                         "transmuter")
        self.assertEqual(legacy.decide(obs(deep_choice="plenty+transmuter", **full))[0], "plenty")
        self.assertEqual(legacy.decide(obs(deep_choice="plenty", **full))[0], "plenty")
        self.assertEqual(legacy.decide(obs(**full))[0], "transmuter")   # the default

    def test_plenty_never_picks_the_transmuter(self):
        only_trans = dict(early={"plenty": 300, "transmuter": 2900}, exp=0, exp_mem=0)
        self.assertEqual(legacy.decide(obs(deep_choice="plenty", **only_trans))[0], "plenty")
        self.assertEqual(legacy.decide(obs(deep_choice="transmuter+plenty",
                                          **only_trans))[0], "transmuter")

    def test_below_the_exp_min_floor_the_order_has_no_exp(self):
        # the live test's counts: Exp and the Transmuter in excess, Plenty available
        low = dict(early={"plenty": 800, "transmuter": 2900}, exp=2900, exp_mem=2900,
                   floor=59, exact=59, applied="off")
        self.assertEqual(legacy.decide(obs(deep_choice="plenty", exp_min_floor=60, **low))[0],
                         "plenty")
        self.assertEqual(legacy.decide(obs(deep_choice="plenty+transmuter", exp_min_floor=60,
                                          **low))[0], "transmuter")
        # with Exp in the order (no limit) the available Plenty still wins:
        # Exp has no excess rank (owner 2026-12-20)
        self.assertEqual(legacy.decide(obs(deep_choice="plenty", **low))[0], "plenty")

    def test_the_exp_limit_fallback_is_plenty_under_plenty(self):
        # the 3x buff override picks Exp whatever the order says; the limit's
        # substitute is live `bp.resource_fallback`
        blocked = dict(exp=2900, exp_mem=2900, applied="off", exp_buff=True, exp_min_floor=60,
                       floor=59, exact=59)
        bomb, reasons = legacy.decide(obs(deep_choice="plenty", **blocked))
        self.assertEqual(bomb, "plenty")
        self.assertTrue(any("Exp Bomb held below floor 60" in r for r in reasons), reasons)
        self.assertEqual(legacy.decide(obs(deep_choice="transmuter+plenty", **blocked))[0], "early")

    def test_an_excess_veinmorpher_wins_over_either_resource(self):
        vein = dict(vein=2100, early={"plenty": 2900, "transmuter": 2900})
        for choice in ("transmuter+plenty", "plenty+transmuter", "plenty"):
            self.assertEqual(legacy.decide(obs(deep_choice=choice, **vein))[0], "veinmorph")

    def test_the_star_park_order_follows_the_choice_and_the_parked_floor(self):
        """`floors.star_park_bomb` passed `deep_value(_parked_floor)`: the
        parked floor decides whether Exp is in the parked pick's order, and the
        choice decides the resource rank."""
        park = dict(parked=True, parked_floor=57, applied="exp", exp=2900, exp_mem=2900,
                    early={"plenty": 800, "transmuter": 2900})
        self.assertEqual(legacy.decide(obs(deep_choice="plenty+transmuter", **park))[0],
                         "transmuter")
        # Exp in the parked order is in excess here, but has no excess rank
        # (owner 2026-12-20): the available Plenty comes first
        self.assertEqual(legacy.decide(obs(deep_choice="plenty", **park))[0], "plenty")
        # below EXP_MIN_FLOOR on the parked floor, Exp is out of the order
        self.assertEqual(legacy.decide(obs(deep_choice="plenty", exp_min_floor=60,
                                          **park))[0], "plenty")
        # both resources in excess: the choice sets the rank
        both = dict(park, exp=0, exp_mem=0, early={"plenty": 2900, "transmuter": 2900})
        self.assertEqual(legacy.decide(obs(deep_choice="plenty+transmuter", **both))[0], "plenty")
        self.assertEqual(legacy.decide(obs(deep_choice="transmuter+plenty", **both))[0],
                         "transmuter")


if __name__ == "__main__":
    unittest.main()
