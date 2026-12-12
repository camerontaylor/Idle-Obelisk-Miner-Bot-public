"""The auto-fire bomb table, one test per row and guard (phase 3a).

docs/ARCHITECTURE_PROPOSAL.md 7.1 (rows), 7.8 (guards) and section 10 (owner
decisions a, b, c, g, h). Pure: no store, no ADB, no game.
"""
import unittest

from config import strategies
from features import bomb_policy as bp
from features.beliefs import Belief
from features.policy import autofire, facts, guards
from features.policy import strategy as ps

NOW = 1000.0
CFG = {"excess": 1050, "excess_range": 100, "destruct_floor": 60, "destruct_min": 50,
       "star_max_floor": 48, "star_prefer": None, "resource_bombs": True, "resource_min": None,
       "grainbow_max_floor": 30, "chain_floor": 60, "mine_holds": False, "mine_holds_bomb_min": 300,
       "transmute_hold": "off", "transmute_hold_force": "off", "exp_buff_autofire": True,
       "deepest_floor": 40, "star_exp_min_floor": 25, "veinmorph_min_floor": 0, "tiers": None,
       "deep_hold_floor": 0, "climb_floor": 0}
EXP_DEEP = ps.Exp(after_exp_gain=24, from_floor=44, excess_from_floor=38)


def deep():
    return ps.Strategy(activities=frozenset({"delve"}),
                       bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, park=(), exp=EXP_DEEP))


def prestige():
    return ps.Strategy(prestige=ps.Prestige(rule="xp"),
                       bombs=ps.Bombs(order=strategies.PRESTIGE_BOMB_ORDER,
                                      park=strategies.PRESTIGE_BOMB_PARK, exp=EXP_DEEP),
                       buy=ps.Buy(before_prestige=("transmuter",)))


def happybot():
    return ps.Strategy(floor_mode="happybot",
                       bombs=ps.Bombs(order=strategies.PRESTIGE_BOMB_ORDER,
                                      park=strategies.PRESTIGE_BOMB_PARK,
                                      exp=ps.Exp(after_exp_gain=0, from_floor=30,
                                                 excess_from_floor=22)))


def delve_stars():
    """PR #3 follow-up: the new floor mode resolves to Contracts while Deep
    Delve is live and to Stars otherwise. The table must only follow the
    delve claim, never the mode name."""
    return ps.Strategy(floor_mode="delve_stars", activities=frozenset({"delve"}),
                       bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, park=(),
                                      exp=ps.Exp(after_exp_gain=24, from_floor=44,
                                                 excess_from_floor=38)))


def belief(value, exact=True):
    return Belief(value, "test", NOW, exact)


def make(floor=30, exact=True, applied="plenty", cfg=None, **kw):
    b = {
        "floor": belief(floor, exact), "floor_guess": belief(floor if exact else None),
        "applied": belief(applied), "automation_paused": belief(False),
        "star_floor_active": belief(False), "parked_floor": belief(None),
        "target_floor": belief(None), "target_veins": belief(""), "target_ore": belief(False),
        "saving": belief(""), "delve_live": belief(False),
        "grainbow_release_until": belief(0.0), "floor_hold_until": belief(0.0),
        "exp_buff": belief(False), "world1_done": belief(True),
        "cfg": belief({**CFG, **(cfg or {})}),
    }
    for name in facts.BOMBS:
        b[f"bombs.{name}"] = belief(kw.get(name, 0))
    if kw.get("no_exp_belief"):
        b.pop("bombs.exp")
    return b


def run(b, record=None, forced=None):
    return autofire.table(b, record or deep(), now=NOW, forced=forced)


class RowTest(unittest.TestCase):
    def test_row_1_prestige_uses_the_forced_bomb(self):
        b = make(floor=30)
        self.assertEqual(run(b, prestige(), forced="mega")[0], "mega")
        self.assertIn("prestige in progress", run(b, prestige(), forced="mega")[1])

    def test_row_1_without_a_forced_bomb_the_rows_continue(self):
        b = make(floor=30)
        self.assertEqual(run(b, prestige())[0], "off")

    def test_row_2_target_farming_fires_the_farm_bomb(self):
        b = make(floor=18, plenty=300, transmuter=400)
        b["target_floor"] = belief(18)
        self.assertEqual(run(b)[0], "transmuter")
        b = make(floor=18, plenty=1200, transmuter=400)
        b["target_floor"] = belief(18)
        self.assertEqual(run(b)[0], "plenty")

    def test_row_2_ore_challenge_prefers_plenty(self):
        b = make(floor=18, plenty=300, transmuter=400)
        b["target_floor"] = belief(18)
        b["target_ore"] = belief(True)
        self.assertEqual(run(b)[0], "plenty")

    def test_row_2_a_target_farming_its_veins_fires_the_veinmorpher(self):
        b = make(floor=18, plenty=1200, transmuter=400, veinmorph=1200)
        b["target_floor"] = belief(18)
        b["target_veins"] = belief("gold")
        self.assertEqual(run(b)[0], "veinmorph")

    def test_row_3_hunting_fires_the_veinmorpher_first(self):
        b = make(floor=20, transmuter=1200, veinmorph=1200)
        self.assertEqual(run(b, rainbow())[0], "veinmorph")

    def test_row_3_hunting_exp_in_excess_on_a_star_floor(self):
        b = make(floor=26, exp=1200)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(26)
        self.assertEqual(run(b, rainbow())[0], "exp")

    def test_row_3_hunting_otherwise_transmuter_in_excess_or_off(self):
        b = make(floor=20, transmuter=1200)
        self.assertEqual(run(b, rainbow())[0], "transmuter")
        b = make(floor=20, transmuter=300)
        self.assertEqual(run(b, rainbow())[0], "off")

    def test_a_yielded_but_armed_target_keeps_banking_its_charges(self):
        # saturn-autoplay 878cf90: a target that yields its floor during the
        # star buff stays ARMED, so targets.saving() keeps banking Plenty and
        # Transmuter; the table keys its banking guard on `saving`, not on
        # `target_floor` (which the yield clears).
        b = make(floor=46, applied="plenty", plenty=700, transmuter=2300)
        b["saving"] = belief("target Unlock Jungle Zone Veins armed")
        b["target_floor"] = belief(None)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(46)
        b["parked_final"] = belief(True)
        self.assertEqual(run(b)[0], "off")            # not spent while banked
        # 2d21469: the yield is what lets the star buff fire (owner 2026-12-12).
        b["exp_buff"] = belief(True)
        b["bombs.exp"] = belief(500)
        self.assertEqual(run(b)[0], "exp")

    def test_row_5_contract_floor_keeps_the_resource_bomb(self):
        b = make(floor=29, plenty=1200, transmuter=1200)
        b["delve_live"] = belief(True)
        self.assertEqual(run(b)[0], "plenty")
        b = make(floor=29, applied="off", plenty=300, transmuter=900)
        b["delve_live"] = belief(True)
        self.assertEqual(run(b)[0], "transmuter")

    def test_row_5_an_applied_destructive_bomb_keeps_the_contract_floor(self):
        b = make(floor=64, applied="infinity", mega=900, infinity=600)
        b["delve_live"] = belief(True)
        self.assertEqual(run(b)[0], "infinity")

    def test_row_6_star_park_uses_the_park_order(self):
        b = make(floor=20, exp=1000)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(20)
        self.assertEqual(run(b, prestige())[0], "off")       # Exp from 44 only
        b = make(floor=44, exp=1000)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(44)
        self.assertEqual(run(b, prestige())[0], "exp")
        b = make(floor=20, veinmorph=1200)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(20)
        self.assertEqual(run(b, prestige())[0], "veinmorph")

    def test_row_6_an_empty_park_order_continues_with_the_value_rows(self):
        b = make(floor=26, veinmorph=1200)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(26)
        self.assertEqual(run(b)[0], "veinmorph")

    def test_value_rows_deep_order(self):
        b = make(floor=30, plenty=300, transmuter=400)
        self.assertEqual(run(b)[0], "transmuter")            # first available
        b = make(floor=30, exp=1200, plenty=1200, transmuter=1200)
        self.assertEqual(run(b)[0], "plenty")                # both excess: Deep Delve claims
        b = make(floor=30, exp=1200)
        self.assertNotEqual(run(b)[0], "exp")                # floor 30 < 38: not yet
        b = make(floor=44, exp=1200)
        self.assertEqual(run(b)[0], "exp")

    def test_value_rows_order_without_a_delve_claim(self):
        record = ps.Strategy(bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, exp=EXP_DEEP))
        b = make(floor=30, applied="off", plenty=1200, transmuter=1200)
        self.assertEqual(run(b, record)[0], "transmuter")    # Transmuter before Plenty

    def test_value_rows_destructive_from_the_destruct_floor(self):
        b = make(floor=64, applied="off", mega=100, infinity=50)
        self.assertEqual(run(b)[0], "mega")
        b = make(floor=59, applied="off", mega=100, infinity=50)
        self.assertNotEqual(run(b)[0], "mega")

    def test_value_rows_excess_resource_bombs_fire_above_the_destruct_floor(self):
        # The deep order's "in excess" rows are not floor-bounded (owner h);
        # the 3b journal had the deep run firing Transmuter at floor 65.
        b = make(floor=65, applied="exp", exp=900, plenty=700, transmuter=2300)
        self.assertEqual(run(b)[0], "transmuter")
        b = make(floor=65, applied="exp", exp=900, plenty=700, transmuter=900)
        self.assertNotEqual(run(b)[0], "transmuter")        # available: still gated

    def test_nothing_applies_off(self):
        self.assertEqual(run(make(floor=30, applied=None))[0], "off")


def rainbow():
    return ps.Strategy(activities=frozenset({"rainbow"}),
                       bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, exp=EXP_DEEP))


class TransmuteHoldTest(unittest.TestCase):
    """Owner 2026-12-12: TRANSMUTE_HOLD=long is the adopted rule the table
    models (Plenty auto-fires while the Transmuter is held)."""

    def test_plenty_takes_the_slot_when_both_have_charges(self):
        b = make(floor=30, plenty=300, transmuter=400, cfg={"transmute_hold": "long"})
        self.assertEqual(run(b)[0], "plenty")
        self.assertIn("transmute hold", run(b, None)[1])

    def test_no_hold_when_one_stock_is_empty(self):
        b = make(floor=30, applied="transmuter", plenty=0, transmuter=400,
                 cfg={"transmute_hold": "long"})
        self.assertEqual(run(b)[0], "transmuter")
        b = make(floor=30, applied="plenty", plenty=300, transmuter=0,
                 cfg={"transmute_hold": "long"})
        self.assertEqual(run(b)[0], "plenty")

    def test_no_hold_while_hunting(self):
        b = make(floor=20, plenty=300, transmuter=400, cfg={"transmute_hold": "long"})
        self.assertEqual(run(b, rainbow())[0], "off")

    def test_the_hold_applies_to_a_target_farm(self):
        # The live chain holds the Transmuter on a farm target too (3b journal,
        # 197 ticks: the table's farm row said Transmuter, the slot fired Plenty).
        b = make(floor=30, applied="plenty", plenty=400, transmuter=2600,
                 cfg={"transmute_hold": "long"})
        b["target_floor"] = belief(30)
        self.assertEqual(run(b)[0], "plenty")
        self.assertIn("transmute hold", run(b, None)[1])

    def test_force_hold_floor_only_in_a_hold(self):
        b = make(floor=30, plenty=300, transmuter=400,
                 cfg={"transmute_hold": "long", "transmute_hold_force": "hold_floor"})
        self.assertNotEqual(run(b)[0], "plenty")
        b = make(floor=75, plenty=300, transmuter=400,
                 cfg={"transmute_hold": "long", "transmute_hold_force": "hold_floor",
                      "deep_hold_floor": 75})
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(75)
        b["parked_final"] = belief(True)
        self.assertEqual(run(b)[0], "plenty")


class BuffTest(unittest.TestCase):
    """Owner decisions g and h: the 3x Experience buff auto-fires Exp."""

    def test_the_buff_fires_exp_with_charges(self):
        b = make(floor=30, exp=500)
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b)[0], "exp")

    def test_the_buff_keeps_a_farming_target(self):
        b = make(floor=18, exp=500, plenty=1200)
        b["exp_buff"] = belief(True)
        b["target_floor"] = belief(18)
        self.assertEqual(run(b)[0], "plenty")

    def test_the_buff_keeps_grainbow_hunting(self):
        b = make(floor=20, exp=500, transmuter=1200)
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b, rainbow())[0], "transmuter")

    def test_the_buff_does_not_override_a_destructive_floor_outside_prestige(self):
        b = make(floor=64, exp=500, mega=100)
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b)[0], "mega")

    def test_the_buff_overrides_the_destructive_floor_in_a_prestige_run(self):
        b = make(floor=64, exp=500)
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b, prestige())[0], "exp")

    def test_the_buff_in_a_never_prestige_strategy_uses_its_exp_rule(self):
        b = make(floor=30, exp=500)
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b, happybot())[0], "exp")

    def test_the_buff_setting_off_keeps_the_rows(self):
        b = make(floor=30, exp=500, cfg={"exp_buff_autofire": False})
        b["exp_buff"] = belief(True)
        self.assertNotEqual(run(b)[0], "exp")

    def test_the_buff_fires_on_a_guessed_floor(self):
        # The buff row does not read the floor; the live buff rule fired on a
        # guessed floor (3b journal, 2026-12-12 00:01).
        b = make(floor=65, exact=False, applied="plenty", exp=1200)
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b)[0], "exp")


class OwnerDecisionTest(unittest.TestCase):
    def test_c_an_excess_veinmorpher_preempts_a_contract_hold(self):
        b = make(floor=29, applied="off", plenty=1200, transmuter=1200, veinmorph=1200)
        b["delve_live"] = belief(True)
        self.assertEqual(run(b)[0], "veinmorph")
        # Also ahead of a prestige order whose Exp is first (owner 2026-12-09).
        b = make(floor=30, applied="off", exp=1200, veinmorph=1200)
        self.assertEqual(run(b, prestige())[0], "veinmorph")

    def test_exp_gain_reached_takes_the_slot_over_the_excess_veinmorpher(self):
        b = make(floor=44, applied="off", exp=1200, veinmorph=1200)
        self.assertEqual(run(b, prestige())[0], "exp")
        # A never-prestige run keeps the excess Veinmorpher first (decision h).
        b = make(floor=44, applied="off", exp=1200, veinmorph=1200)
        self.assertEqual(run(b)[0], "veinmorph")

    def test_a_a_hold_floor_is_not_a_star_park(self):
        b = make(floor=75, applied="off", exp=1200,
                 cfg={"deep_hold_floor": 75})
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(75)
        b["parked_final"] = belief(True)
        # Happy-Bot's park would be off at floor 75; the hold fires the order.
        self.assertEqual(run(b, happybot())[0], "exp")

    def test_b_exp_starts_at_its_own_floor(self):
        self.assertNotEqual(run(make(floor=43, exp=100))[0], "exp")
        self.assertEqual(run(make(floor=44, exp=100))[0], "exp")
        # In excess it starts at the lower tier.
        self.assertNotEqual(run(make(floor=37, exp=1200))[0], "exp")
        self.assertEqual(run(make(floor=38, exp=1200))[0], "exp")

    def test_b_happybot_tiers(self):
        self.assertNotEqual(run(make(floor=29, exp=500), happybot())[0], "exp")
        self.assertEqual(run(make(floor=30, exp=500), happybot())[0], "exp")

    def test_h_a_deep_star_floor_uses_the_deep_order(self):
        b = make(floor=26, veinmorph=1200)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(26)
        self.assertEqual(run(b)[0], "veinmorph")


class GuardTest(unittest.TestCase):
    def test_guard_6_paused_keeps_the_applied_bomb(self):
        b = make(floor=30, applied="transmuter", plenty=1200)
        b["automation_paused"] = belief(True)
        bomb, why = run(b)
        self.assertEqual(bomb, "transmuter")
        self.assertIn("guard 6", why)

    def test_guard_1_a_guessed_floor_keeps_the_applied_bomb(self):
        b = make(floor=30, exact=False, applied="plenty", plenty=300, transmuter=400)
        bomb, why = run(b)
        self.assertEqual(bomb, "plenty")
        self.assertIn("guard 1", why)

    def test_guard_1_target_farming_is_its_own_evidence(self):
        b = make(floor=18, exact=False, applied="plenty", plenty=300, transmuter=400)
        b["target_floor"] = belief(18)
        self.assertEqual(run(b)[0], "transmuter")

    def test_guard_1_switching_off_for_the_setting_is_not_a_guess(self):
        b = make(floor=30, exact=False, applied="plenty", cfg={"resource_bombs": False})
        self.assertEqual(run(b)[0], "off")

    def test_guard_1_the_buff_row_is_floor_independent(self):
        b = make(floor=30, exact=False, applied="plenty", exp=500)
        b["exp_buff"] = belief(True)
        f = facts.build(b, deep(), now=NOW)
        bomb, why = guards.apply(f, "exp", "3x Experience buff: Exp Bomb")
        self.assertEqual(bomb, "exp")
        self.assertNotIn("guard 1", why)

    def test_guard_2_destructive_bombs_need_an_exact_floor(self):
        b = make(floor=64, exact=False, applied="infinity", mega=900, infinity=600)
        f = facts.build(b, deep(), now=NOW)
        bomb, why = guards.apply(f, "mega", "a row wanted Mega")
        self.assertEqual(bomb, "infinity")
        self.assertIn("guard 2", why)

    def test_guard_3_an_unknown_stock_is_never_started(self):
        b = make(floor=44, applied="off", no_exp_belief=True)
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(f.level("exp"), facts.UNKNOWN)
        bomb, why = guards.apply(f, "exp", "a row wanted Exp")
        self.assertNotEqual(bomb, "exp")
        self.assertIn("guard 3", why)

    def test_guard_3_keeps_an_unknown_stock_that_is_firing(self):
        b = make(floor=44, applied="exp", no_exp_belief=True)
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(guards.apply(f, "exp", "a row wanted Exp")[0], "exp")

    def test_guard_3_never_rejects_founders_which_has_no_count(self):
        """F1: Founders has no tracked stock, so guard 3 must not turn it off."""
        b = make(floor=64, applied="mega", mega=900, infinity=600)
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(f.level("founders"), facts.UNKNOWN)
        self.assertIn("founders", facts.UNTRACKED)
        self.assertEqual(guards.apply(f, "founders", "the destruction row wanted Founders"),
                         ("founders", "the destruction row wanted Founders"))


class FloorModeTest(unittest.TestCase):
    def test_delve_stars_follows_the_delve_claim_not_the_mode_name(self):
        """The table reads the activities, so both resolutions work:
        Deep Delve live -> the contract row; otherwise -> the value rows."""
        self.assertEqual(delve_stars().as_dict()["floor_mode"], "delve_stars")
        b = make(floor=30, applied="off", plenty=1000, transmuter=1000)
        b["delve_live"] = belief(True)
        self.assertEqual(run(b, delve_stars())[0], "plenty")     # the contract row
        b = make(floor=30, applied="off", plenty=1000, transmuter=1000)
        self.assertEqual(run(b, delve_stars())[0], "transmuter")  # the value rows

    def test_delve_stars_a_target_yields_the_floor_to_an_excess_veinmorpher(self):
        """floors.vein_yield (saturn 305fa2a): the target releases its farm
        floor, so target farming no longer claims it and the vein spend fires."""
        b = make(floor=18, applied="off", plenty=300, transmuter=400, veinmorph=1200)
        b["target_floor"] = belief(18)
        self.assertEqual(run(b, delve_stars())[0], "transmuter")   # target farming
        b["cfg"] = belief({**CFG, "vein_yield": True})
        self.assertEqual(run(b, delve_stars())[0], "veinmorph")    # the vein spend


if __name__ == "__main__":
    unittest.main()

class DeepResourceOrderTest(unittest.TestCase):
    """The merged live settings: DEEP_RESOURCE_BOMBS (`5bd9c50`) ranks the
    deep order's resource bombs, EXP_MIN_FLOOR (`0d58b78`) drops the Exp Bomb
    from it below the limit. The shadow table reads the same rank from the
    phase-2 strategy record, so `value_order` must agree with live's
    `bp.deep_value` on the deep preset."""

    def order(self, floor=30, cfg=None):
        return facts.value_order(strategies.DEEP_BOMB_ORDER, {**CFG, **(cfg or {})}, floor)

    def excess(self, order):
        return [name for name, stock in order if stock == "excess"]

    def test_the_default_choice_is_lives_deep_order(self):
        for floor in (30, 70):
            self.assertEqual(self.excess(self.order(floor)), list(bp.deep_value(None)))
            self.assertEqual(self.excess(self.order(floor)),
                             ["veinmorph", "transmuter", "plenty", "exp"])

    def test_the_choice_reranks_the_resource_bombs(self):
        self.assertEqual(self.excess(self.order(cfg={"deep_resource_bombs": "plenty+transmuter"})),
                         list(bp.deep_value("plenty+transmuter")))
        self.assertEqual(self.excess(self.order(cfg={"deep_resource_bombs": "plenty"})),
                         list(bp.deep_value("plenty")))
        self.assertNotIn("transmuter", [name for name, _ in self.order(cfg={"deep_resource_bombs": "plenty"})])

    def test_an_unknown_choice_falls_back_to_the_live_default(self):
        self.assertEqual(self.order(cfg={"deep_resource_bombs": "bogus"}),
                         self.order(cfg={"deep_resource_bombs": "transmuter+plenty"}))

    def test_below_the_exp_limit_the_exp_bomb_leaves_the_deep_order(self):
        cfg = {"exp_min_floor": 30}
        below = self.order(floor=20, cfg=cfg)
        self.assertNotIn("exp", [name for name, _ in below])
        self.assertEqual(self.excess(below), list(bp.deep_value(None, exp=False)))
        self.assertIn("exp", [name for name, _ in self.order(floor=30, cfg=cfg)])
        self.assertIn("exp", [name for name, _ in self.order(floor=None, cfg=cfg)])

    def test_the_limit_without_a_value_keeps_the_exp_bomb(self):
        self.assertEqual(self.order(floor=20), self.order(floor=70))

    def test_a_prestige_order_keeps_the_exp_row_first(self):
        """Owner decision b: a prestige run keeps its own order, so the deep
        rank and the Exp limit do not touch it."""
        order = facts.value_order(strategies.PRESTIGE_BOMB_ORDER,
                                  {**CFG, "deep_resource_bombs": "plenty", "exp_min_floor": 30}, 10,
                                  prestige=True)
        self.assertEqual(order, strategies.PRESTIGE_BOMB_ORDER)

    def test_the_built_table_carries_the_reranked_order(self):
        f = facts.build(make(floor=20, cfg={"exp_min_floor": 30, "deep_resource_bombs": "plenty"}),
                        deep(), now=NOW)
        names = [name for name, _ in f.order]
        self.assertNotIn("exp", names)
        self.assertNotIn("transmuter", names)
        self.assertEqual([n for n, s in f.order if s == "excess"], ["veinmorph", "plenty"])

    def test_a_below_limit_deep_run_does_not_pick_the_exp_stock_in_excess(self):
        """The point of the limit: an Exp stock in excess must not outrank an
        available resource bomb below it (live `deep_value(floor)`)."""
        b = make(floor=20, applied="transmuter", exp=4000, transmuter=300,
                 cfg={"exp_min_floor": 30, "deep_resource_bombs": "transmuter+plenty"})
        self.assertEqual(run(b)[0], "transmuter")


class ExpFloorGuardTest(unittest.TestCase):
    """Guard 7 (owner 2026-12-12): no Exp Bomb below EXP_MIN_FLOOR, with live's
    substitute chain (`bomb_policy.exp_floor_block` and `floors.exp_floor_early_ok`)."""

    def facts(self, floor=20, applied="exp", cfg=None, **kw):
        b = make(floor=floor, applied=applied, exp=4000, **kw)
        if cfg:
            b["cfg"] = belief({**CFG, **cfg})
        return facts.build(b, deep(), now=NOW)

    def guard(self, floor=20, applied="exp", cfg=None, bomb="exp", **kw):
        return guards.apply(self.facts(floor=floor, applied=applied, cfg=cfg, **kw), bomb, "a row wanted it")

    def test_an_exp_pick_below_the_limit_becomes_the_resource_bomb(self):
        bomb, why = self.guard(cfg={"exp_min_floor": 30}, transmuter=2000)
        self.assertEqual(bomb, "early")
        self.assertIn("guard 7", why)

    def test_the_veinmorpher_row_wins_over_the_resource_fallback(self):
        bomb, why = self.guard(cfg={"exp_min_floor": 30}, transmuter=2000, veinmorph=3000)
        self.assertEqual(bomb, "veinmorph")
        self.assertIn("guard 7", why)

    def test_the_plenty_only_choice_substitutes_plenty(self):
        bomb, _ = self.guard(cfg={"exp_min_floor": 30, "deep_resource_bombs": "plenty"}, plenty=2000)
        self.assertEqual(bomb, "plenty")

    def test_no_resource_bombs_switches_off(self):
        bomb, _ = self.guard(cfg={"exp_min_floor": 30, "resource_bombs": False}, transmuter=2000)
        self.assertEqual(bomb, "off")

    def test_a_target_saving_run_does_not_fall_back(self):
        bomb, _ = self.guard(cfg={"exp_min_floor": 30}, transmuter=2000)
        b = make(floor=20, applied="exp", exp=4000, transmuter=2000,
                 cfg={"exp_min_floor": 30})
        b["saving"] = belief("target Stone")
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(guards.apply(f, "exp", "a row wanted it")[0], "off")

    def test_the_charge_threshold_gates_the_fallback(self):
        bomb, _ = self.guard(cfg={"exp_min_floor": 30, "resource_min": 500}, transmuter=200, plenty=200)
        self.assertEqual(bomb, "off")
        bomb, _ = self.guard(cfg={"exp_min_floor": 30, "resource_min": 500}, transmuter=900)
        self.assertEqual(bomb, "early")

    def test_the_prestiges_forced_bomb_is_exempt(self):
        b = make(floor=20, applied="exp", exp=4000, transmuter=2000, cfg={"exp_min_floor": 30})
        self.assertEqual(run(b, forced="exp")[0], "exp")

    def test_a_paused_bot_keeps_the_exp_bomb(self):
        b = make(floor=20, applied="exp", exp=4000, transmuter=2000, cfg={"exp_min_floor": 30})
        b["automation_paused"] = belief(True)
        self.assertEqual(run(b)[0], "exp")

    def test_at_the_limit_and_above_it_the_exp_bomb_stays(self):
        for floor in (30, 70):
            self.assertEqual(self.guard(floor=floor, cfg={"exp_min_floor": 30}, transmuter=2000)[0], "exp")

    def test_an_unknown_floor_blocks_nothing(self):
        b = make(floor=20, exact=False, applied="exp", exp=4000, transmuter=2000,
                 cfg={"exp_min_floor": 30})
        self.assertEqual(run(b)[0], "exp")

    def test_an_unread_fallback_keeps_the_applied_bomb(self):
        b = make(floor=20, applied="transmuter", exp=4000, cfg={"exp_min_floor": 30})
        b.pop("bombs.transmuter")
        b.pop("bombs.plenty")
        f = facts.build(b, deep(), now=NOW)
        bomb, why = guards.apply(f, "exp", "a row wanted it")
        self.assertEqual(bomb, "transmuter")
        self.assertIn("not read", why)

    def test_the_buff_row_is_skipped_below_the_limit(self):
        """Live leaves the choice alone below EXP_MIN_FLOOR (the buff row does
        not fire, so nothing falls back through guard 7): 2026-12-12 23:36."""
        b = make(floor=20, applied="transmuter", transmuter=2000, exp=500,
                 cfg={"exp_min_floor": 30})
        b["exp_buff"] = belief(True)
        bomb, why = run(b)
        self.assertEqual(bomb, "transmuter")
        self.assertNotIn("guard 7", why)
        b = make(floor=30, applied="transmuter", transmuter=2000, exp=500,
                 cfg={"exp_min_floor": 30})
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b)[0], "exp")

    def test_the_guard_agrees_with_the_live_block(self):
        """Parity: the same inputs through live's `bp.exp_floor_block` (with
        live's `early_ok` answer) must give the same bomb."""
        cases = [
            ({"exp_min_floor": 30}, dict(transmuter=2000)),
            ({"exp_min_floor": 30}, dict(transmuter=2000, veinmorph=3000)),
            ({"exp_min_floor": 30, "deep_resource_bombs": "plenty"}, dict(plenty=2000)),
            ({"exp_min_floor": 30, "resource_bombs": False}, dict(transmuter=2000)),
            ({"exp_min_floor": 30, "resource_min": 500}, dict(transmuter=200)),
        ]
        for cfg, stocks in cases:
            f = self.facts(cfg=cfg, **stocks)
            mine = guards.apply(f, "exp", "a row wanted it")[0]
            live, _ = bp.exp_floor_block("exp", f.floor, 30, vein=bool(stocks.get("veinmorph")),
                                         early_ok=f.resource_bombs and not (cfg.get("resource_min")
                                                                            and max(stocks.values()) < 500),
                                         resource=bp.resource_fallback(cfg.get("deep_resource_bombs")))
            self.assertEqual(mine, live, (cfg, stocks))


class ExpFloorFallbackTest(unittest.TestCase):
    """`floors.exp_floor_early_ok`: the block only falls back where the resource
    rule itself would fire one (not while saving, not below the threshold)."""

    def test_the_delve_claim_fires_resource_bombs(self):
        f = facts.build(make(floor=20, applied="exp", exp=4000, transmuter=900), deep(), now=NOW)
        f = f.__class__(**{**f.__dict__, "delve_live": True})
        self.assertTrue(guards._fallback_ok(f))

    def test_saving_and_the_threshold_turn_it_off(self):
        b = make(floor=20, applied="exp", exp=4000, transmute_hold="off")
        b["saving"] = belief("resource")
        self.assertFalse(guards._fallback_ok(facts.build(b, deep(), now=NOW)))
        b = make(floor=20, applied="exp", exp=4000, transmuter=100,
                 cfg={"resource_min": 500})
        self.assertFalse(guards._fallback_ok(facts.build(b, deep(), now=NOW)))
