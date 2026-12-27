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
       "transmute_hold": "off", "transmute_hold_force": "off", "transmute_hold_min_floor": 0,
       "exp_buff_autofire": True,
       "deepest_floor": 40, "star_exp_min_floor": 25, "veinmorph_min_floor": 0, "tiers": None,
       "deep_hold_floor": 0, "climb_floor": 0}
EXP_DEEP = ps.Exp(after_exp_gain=24, from_floor=44, excess_from_floor=38)


def deep():
    return ps.Strategy(activities=frozenset({"delve", "vein_spend"}),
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


def hand(b, record=None):
    """The background input the table adds beside the bomb it decides."""
    bomb, why = run(b, record)
    return bomb, autofire.hand(facts.build(b, record or deep(), now=NOW), bomb)


class RowTest(unittest.TestCase):
    def test_row_1_prestige_uses_the_forced_bomb(self):
        b = make(floor=30)
        self.assertEqual(run(b, prestige(), forced="mega")[0], "mega")
        self.assertIn("prestige in progress", run(b, prestige(), forced="mega")[1])

    def test_row_1_an_unknown_bomb_reads_as_off(self):
        """Review follow-up 1 (m5): row 1's inputs are workflow data; an
        unknown name would reach the actuation and raise there once per check."""
        b = make(floor=30)
        self.assertEqual(run(b, prestige(), forced="bogus")[0], "off")
        self.assertIn("unknown bomb", run(b, prestige(), forced="bogus")[1])
        record = ps.Strategy(prestige=ps.Prestige(rule="xp"),
                             bombs=ps.Bombs(order=strategies.PRESTIGE_BOMB_ORDER,
                                            park=strategies.PRESTIGE_BOMB_PARK, exp=EXP_DEEP),
                             buy=ps.Buy(before_prestige=("bogus", "mega")))
        row = autofire._prestige_row(facts.build(b, record, now=NOW))
        self.assertEqual(row[0], "mega")                  # the first name it can actuate
        record = ps.Strategy(prestige=ps.Prestige(rule="xp"),
                             bombs=ps.Bombs(order=strategies.PRESTIGE_BOMB_ORDER,
                                            park=strategies.PRESTIGE_BOMB_PARK, exp=EXP_DEEP),
                             buy=ps.Buy(before_prestige=("bogus",)))
        row = autofire._prestige_row(facts.build(b, record, now=NOW))
        self.assertEqual(row[0], "off")
        self.assertIn("cannot be actuated", row[1])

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

    def test_row_2_a_vein_farm_fires_from_the_buffer_outside_the_preference(self):
        """Owner 2026-12-07: a target that farms its veins fires the
        Veinmorpher from the standard buffer (BOMB_EXCESS_RANGE), on any floor
        and outside the star preference. Phase 3c found the farm row using the
        star-park eligibility, which lost this rule."""
        b = make(floor=24, plenty=1200, transmuter=1200, veinmorph=300)
        b["target_floor"] = belief(24)
        b["target_veins"] = belief("Virtual")
        self.assertEqual(run(b)[0], "veinmorph")
        b = make(floor=24, plenty=1200, transmuter=1200, veinmorph=99)
        b["target_floor"] = belief(24)
        b["target_veins"] = belief("Virtual")
        self.assertNotEqual(run(b)[0], "veinmorph")     # below the buffer
        b = make(floor=24, plenty=1200, transmuter=1200, veinmorph=None)
        b["target_floor"] = belief(24)
        b["target_veins"] = belief("Virtual")
        b["applied"] = belief("veinmorph")
        self.assertEqual(run(b)[0], "veinmorph")        # unknown count: keep what fires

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
        self.assertEqual(run(b, rainbow())[0], "transmuter")     # owner 2026-12-15: the fallback
        b = make(floor=20)
        self.assertEqual(run(b, rainbow())[0], "off")            # nothing has charges

    def test_a_yielded_but_armed_target_no_longer_banks_its_charges(self):
        # saturn-autoplay 878cf90: a target that yields its floor during the
        # star buff stays ARMED, so targets.saving() keeps reporting
        # "target ... armed"; the table keyed its banking guard on `saving`,
        # not on `target_floor` (which the yield clears).
        # Owner 2026-12-27: the banking itself is gone - the charges fire
        # (bomb_policy.target_banks_charges, tests/test_target_charge_saving.py).
        b = make(floor=46, applied="plenty", plenty=700, transmuter=2300)
        b["saving"] = belief("target Unlock Jungle Zone Veins armed")
        b["target_floor"] = belief(None)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(46)
        b["parked_final"] = belief(True)
        self.assertEqual(run(b)[0], "transmuter")     # spent, not banked
        # 2d21469: the yield is what lets the star buff fire (owner 2026-12-12).
        b["exp_buff"] = belief(True)
        b["bombs.exp"] = belief(500)
        self.assertEqual(run(b)[0], "exp")

    def test_row_5_contract_floor_takes_the_resource_bomb_in_excess(self):
        """Owner 2026-12-12, 3b group C1: during a contract hold the table
        switches to the most valuable resource bomb in excess (the deep order
        lists the Transmuter before Plenty), the legacy deep pick."""
        b = make(floor=29, plenty=1200, transmuter=1200)      # both in excess
        b["delve_live"] = belief(True)
        self.assertEqual(run(b)[0], "transmuter")
        b = make(floor=29, plenty=2789, transmuter=618)
        b["delve_live"] = belief(True)
        self.assertEqual(run(b)[0], "plenty")                 # only Plenty in excess
        # none in excess: the contract row keeps the available resource bomb,
        # here through the value rows (no excess stock -> no delve claim)
        b = make(floor=29, applied="plenty", plenty=300, transmuter=900)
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
        self.assertIn("fallback", run(b, prestige())[1])     # Exp from 44 only, else the fallback
        b = make(floor=20, exp=1000, plenty=300)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(20)
        self.assertEqual(run(b, prestige())[0], "plenty")     # a resource bomb before Exp
        b = make(floor=44, exp=1000)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(44)
        self.assertEqual(run(b, prestige())[0], "exp")
        b = make(floor=20, veinmorph=1200)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(20)
        self.assertEqual(run(b, prestige())[0], "veinmorph")

    def test_row_6_the_park_veinmorpher_fires_below_excess_outside_the_zone(self):
        """2026-12-15 live: pets parked on floor 27 (Space) with the
        Veinmorpher below its excess and the star preference on Cloud; the
        park order fell through to off. Live `star_park_bomb` fires the
        Veinmorpher on a park while it has charges."""
        b = make(floor=27, exp=4000, veinmorph=500, applied="off",
                 cfg={"star_prefer": (31, 36), "exp_min_floor": 30})
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(27)
        self.assertEqual(run(b, prestige())[0], "veinmorph")
        b["bombs.veinmorph"] = belief(0)
        self.assertEqual(run(b, prestige())[0], "off")      # no charges: off

    def test_the_veinmorpher_latch_fires_below_the_excess_count(self):
        # Review follow-up 1 (CR F5): the live latch is the authority; a count
        # already below BOMB_EXCESS (hysteresis) still fires the Veinmorpher.
        b = make(floor=30, applied="off", veinmorph=1000,
                 cfg={"vein_excess": True})
        self.assertEqual(run(b)[0], "veinmorph")
        b["cfg"] = belief({**CFG, "vein_excess": False})
        self.assertEqual(run(b)[0], "veinmorph")     # owner 2026-12-16: no charge saving
    def test_row_6_the_veinmorpher_below_excess_on_a_preferred_star_floor(self):
        """Owner 2026-12-06 / live f302dcb (STAR_PREFER_ZONE): inside the star
        preference the Veinmorpher fires with buffered charges, also below its
        excess, ahead of the value rows' available entries. The journal
        2026-12-12c has 149 checks where the legacy chain keeps it there; row
        6 exists so the cutover does not lose them."""
        run_ = lambda b: run(b, self.no_delve())            # no contract claim
        # 1867 charges, floor 46 inside the preference, nothing else in excess
        b = make(floor=46, applied="plenty", veinmorph=1867, plenty=600, transmuter=700,
                 cfg={"star_prefer": [[1, 8], [45, 50]], "excess": 2000, "excess_range": 100})
        self.assertEqual(run_(b)[0], "veinmorph")
        self.assertIn("Veinmorpher on auto-fire: floor 46, 1867 charges", run_(b)[1])
        # 1618 charges at the star cap (journal 09:30:20 had these counts)
        b = make(floor=60, applied="plenty", veinmorph=1618, plenty=600, transmuter=700,
                 cfg={"star_prefer": [[1, 8], [55, 60]], "star_max_floor": 60,
                      "excess": 2000, "excess_range": 100})
        self.assertEqual(run_(b)[0], "veinmorph")
        # outside the preference the row does not fire: the value order decides
        b = make(floor=57, applied="plenty", veinmorph=1867, plenty=600, transmuter=700,
                 cfg={"star_prefer": [[1, 8], [19, 24]], "excess": 2000, "excess_range": 100})
        self.assertNotEqual(run_(b)[0], "veinmorph")
        # above STAR_MAX_FLOOR and below VEINMORPH_MIN_FLOOR it does not fire
        b = make(floor=64, applied="plenty", veinmorph=1867, plenty=600,
                 cfg={"star_prefer": [[1, 8], [55, 70]], "star_max_floor": 60,
                      "excess": 2000, "excess_range": 100})
        self.assertNotEqual(run_(b)[0], "veinmorph")
        b = make(floor=5, applied="plenty", veinmorph=1867, plenty=600,
                 cfg={"star_prefer": [[1, 8]], "veinmorph_min_floor": 6,
                      "excess": 2000, "excess_range": 100})
        self.assertNotEqual(run_(b)[0], "veinmorph")

    def test_row_6_c2_a_resource_bomb_in_excess_wins(self):
        """3c-C2, owner 2026-12-12: with the Veinmorpher below its excess on a
        preferred star floor and a resource bomb in excess, the resource bomb
        wins (today's actuated behaviour, the pre-3c arbiter's pick). The
        journal 2026-12-12c: 24 floor-57 ticks are exactly this case."""
        b = make(floor=57, applied="transmuter", veinmorph=1944, plenty=2923, transmuter=2023,
                 cfg={"star_prefer": [[1, 8], [55, 60]], "excess": 2000, "excess_range": 100,
                      "star_max_floor": 60})
        self.assertEqual(run(b, self.no_delve())[0], "transmuter")
        # the same counts with the veins off (nothing in excess): row 6 wins
        b = make(floor=57, applied="transmuter", veinmorph=1944, plenty=600, transmuter=700,
                 cfg={"star_prefer": [[1, 8], [55, 60]], "excess": 2000, "excess_range": 100,
                      "star_max_floor": 60})
        self.assertEqual(run(b, self.no_delve())[0], "veinmorph")
        # once it fires, the vein stays "in excess" down to 1900 (the firing
        # hysteresis), so the value order's own first entry keeps it
        b = make(floor=57, applied="veinmorph", veinmorph=1944, plenty=2923, transmuter=2023,
                 cfg={"star_prefer": [[1, 8], [55, 60]], "excess": 2000, "excess_range": 100,
                      "star_max_floor": 60})
        self.assertEqual(run(b, self.no_delve())[0], "veinmorph")
        # below the hysteresis and with a resource bomb in excess, the default
        # switches away from the applied Veinmorpher (today's actuation)
        b = make(floor=57, applied="veinmorph", veinmorph=1200, plenty=2923, transmuter=2023,
                 cfg={"star_prefer": [[1, 8], [55, 60]], "excess": 2000, "excess_range": 100,
                      "star_max_floor": 60})
        self.assertEqual(run(b, self.no_delve())[0], "transmuter")

    @staticmethod
    def no_delve():
        """The deep order without the contract claim, so the value rows decide."""
        return ps.Strategy(bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, park=(), exp=EXP_DEEP))

    def test_row_6_an_empty_park_order_continues_with_the_value_rows(self):
        b = make(floor=26, veinmorph=1200)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(26)
        self.assertEqual(run(b)[0], "veinmorph")

    def test_value_rows_deep_order(self):
        b = make(floor=30, plenty=300, transmuter=400)
        self.assertEqual(run(b)[0], "transmuter")            # first available
        b = make(floor=30, exp=1200, plenty=1200, transmuter=1200)
        # both excess: Deep Delve claims, most valuable first (owner 2026-12-12)
        self.assertEqual(run(b)[0], "transmuter")
        b = make(floor=30, exp=1200, plenty=300)
        self.assertEqual(run(b)[0], "plenty")                # floor 30 < 38: not yet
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

    def test_value_rows_mine_holds_keep_the_resource_bomb_past_the_destruct_floor(self):
        """Design 7.1: past the destruct floor Plenty / Transmuter fire only
        with mine holds and enough stock (the rule the legacy `wanted` helper
        encoded as deep_resource)."""
        # Destruct counts unread (the panel was closed): the destruct row
        # yields and the resource row decides.
        b = make(floor=70, applied="plenty", plenty=600, mega=None, infinity=None,
                 cfg={"mine_holds": True})
        self.assertEqual(run(b)[0], "plenty")
        b = make(floor=70, applied="plenty", plenty=200, mega=None, infinity=None,
                 cfg={"mine_holds": True})
        self.assertNotEqual(run(b)[0], "plenty")      # below MINE_HOLDS_BOMB_MIN
        b = make(floor=70, applied="plenty", plenty=600, mega=None, infinity=None,
                 cfg={"mine_holds": False})
        self.assertNotEqual(run(b)[0], "plenty")      # no mine holds: gated

    def test_nothing_applies_off(self):
        self.assertEqual(run(make(floor=30, applied=None))[0], "off")


def rainbow():
    return ps.Strategy(activities=frozenset({"rainbow"}),
                       bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, exp=EXP_DEEP))


class ExpFloorTest(unittest.TestCase):
    """Guard 7 (owner 2026-12-12, live `68ce27a`): "For now, disable exp bomb
    use below floor 60." No Exp Bomb below EXP_MIN_FLOOR, whatever row picks
    it; the next choice takes the slot."""

    def guard(self, bomb="exp", **kw):
        """guards.apply on these beliefs: the pick `bomb` through guards 1-7."""
        return guards.apply(facts.build(make(**kw), deep(), now=NOW), bomb, "test pick")

    def test_the_3x_buff_below_the_floor_is_not_exp(self):
        """Live skips the buff row below the limit (2026-12-12 23:36: the
        buff's blocked Exp fell back to "off" on star floor 46), so the pick
        before the buff stays instead of Exp or a substitute."""
        b = make(floor=37, applied="transmuter", transmuter=2000, exp=1200,
                 cfg={"exp_min_floor": 60})
        b["exp_buff"] = belief(True)
        bomb, why = run(b)
        self.assertEqual(bomb, "transmuter")
        self.assertNotIn("guard 7", why)
        self.assertNotIn("3x", why)
        b = make(floor=60, applied="transmuter", transmuter=2000, exp=1200,
                 cfg={"exp_min_floor": 60})
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b)[0], "exp")

    def test_the_next_choice_is_the_veinmorpher_then_early_then_off(self):
        self.assertEqual(self.guard(floor=37, exp=500, veinmorph=2000,
                                    cfg={"exp_min_floor": 60})[0], "veinmorph")
        self.assertEqual(self.guard(floor=37, exp=500, cfg={"exp_min_floor": 60})[0], "early")
        self.assertEqual(self.guard(floor=37, exp=500,
                                    cfg={"exp_min_floor": 60, "resource_bombs": False})[0], "off")

    def test_the_forced_prestige_bomb_is_exempt(self):
        b = make(floor=37, exp=500, cfg={"exp_min_floor": 60})
        self.assertEqual(run(b, prestige(), forced="exp"), ("exp", "prestige in progress: the workflow forces exp"))

    def test_at_the_floor_and_with_no_limit_exp_stays(self):
        self.assertEqual(self.guard(floor=60, exp=500, cfg={"exp_min_floor": 60})[0], "exp")
        self.assertEqual(self.guard(floor=59, exp=500, cfg={"exp_min_floor": 60})[0], "early")
        self.assertEqual(self.guard(floor=37, exp=500, cfg={"exp_min_floor": 0})[0], "exp")
        b = make(floor=37, exp=500)              # no exp_min_floor entry at all
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b)[0], "exp")

    def test_unread_resource_stocks_keep_the_slot(self):
        """Review follow-up 3: the substitute goes through guard 3's
        stock-known rule. With both resource stocks unread, "early" would name
        a pick the actuation cannot make (it keeps the slot), so the guard
        keeps the applied bomb and says why."""
        b = make(floor=37, exp=500, applied="exp", cfg={"exp_min_floor": 60})
        b.pop("bombs.plenty")
        b.pop("bombs.transmuter")
        f = facts.build(b, deep(), now=NOW)
        bomb, why = guards.apply(f, "exp", "a row wanted Exp")
        self.assertEqual(bomb, "exp")                 # kept, not "early"
        self.assertIn("guard 7 (Exp floor)", why)
        self.assertIn("resource stocks not read, kept exp", why)
        # one known resource stock is enough (the actuation can take it)
        b = make(floor=37, exp=500, applied="exp", cfg={"exp_min_floor": 60})
        b.pop("bombs.transmuter")
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(guards.apply(f, "exp", "a row wanted Exp")[0], "early")

    def test_a_guessed_floor_uses_the_guess(self):
        """Owner 2026-12-12: "A guessed floor uses the guess." Guard 7 runs
        after guard 1 and therefore wins over its "kept as is": the applied
        Exp is replaced, while an applied Exp on a guess at or above the floor
        stays (guard 1's own job)."""
        b = make(floor=30, exact=False, applied="exp", exp=500, cfg={"exp_min_floor": 60})
        b["floor_guess"] = belief(30)
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b)[0], "early")
        self.assertIn("guard 7 (Exp floor): no Exp Bomb below floor 60 (floor 30)", run(b)[1])
        b = make(floor=64, exact=False, applied="exp", exp=500, cfg={"exp_min_floor": 60})
        b["floor_guess"] = belief(64)
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b)[0], "exp")


class DeepResourceBombsTest(unittest.TestCase):
    """Live `5bd9c50` mirrored in the table: `DEEP_RESOURCE_BOMBS` ranks the
    deep order's resource bombs (and `plenty` never fires the Transmuter), the
    deep order carries no Exp entry below EXP_MIN_FLOOR, the Exp limit's
    fallback is Plenty under `plenty`, and an excess Veinmorpher keeps its
    place ahead of either."""

    @staticmethod
    def no_delve():
        """The deep order without the contract claim, so the value rows decide
        (the contract row would keep its resource bomb on every floor)."""
        return ps.Strategy(bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, park=(), exp=EXP_DEEP))

    def test_the_choice_sets_the_resource_rank(self):
        counts = dict(plenty=2900, transmuter=2900, veinmorph=0, exp=0)
        for choice, want in (("transmuter+plenty", "transmuter"),
                             ("plenty+transmuter", "plenty"),
                             ("plenty", "plenty")):
            bomb, why = run(make(floor=40, cfg={"deep_resource_bombs": choice}, **counts),
                           self.no_delve())
            self.assertEqual(bomb, want, (choice, why))
        # the setting absent (or unknown) keeps the default rank
        self.assertEqual(run(make(floor=40, cfg={"deep_resource_bombs": "nonsense"},
                                  **counts), self.no_delve())[0], "transmuter")

    def test_plenty_never_picks_the_transmuter(self):
        counts = dict(plenty=300, transmuter=2900, veinmorph=0, exp=0)
        bomb, why = run(make(floor=40, cfg={"deep_resource_bombs": "plenty"}, **counts),
                        self.no_delve())
        self.assertEqual(bomb, "plenty", why)
        self.assertEqual(run(make(floor=40, cfg={"deep_resource_bombs": "transmuter+plenty"},
                                  **counts), self.no_delve())[0], "transmuter")

    def test_below_the_exp_min_floor_the_deep_order_has_no_exp(self):
        counts = dict(exp=2900, plenty=800, transmuter=2900, veinmorph=0)
        below = {"deep_resource_bombs": "plenty", "exp_min_floor": 60}
        bomb, why = run(make(floor=59, cfg=below, **counts), self.no_delve())
        self.assertEqual(bomb, "plenty", why)       # not the Exp stock in excess
        # the rank still applies to the resources that remain
        self.assertEqual(run(make(floor=59, cfg={"deep_resource_bombs": "plenty+transmuter",
                                                 "exp_min_floor": 60}, **counts),
                             self.no_delve())[0], "transmuter")
        # owner 2026-12-20: no "Exp in excess" entry, so with Exp in the
        # order the available Plenty still comes first, and at the floor too
        self.assertEqual(run(make(floor=59, cfg={"deep_resource_bombs": "plenty"}, **counts),
                             self.no_delve())[0], "plenty")
        # at the destruct floor a destructive bomb comes before the available Exp
        self.assertNotEqual(run(make(floor=60, cfg=below, **counts), self.no_delve())[0], "exp")

    def test_the_exp_limit_fallback_is_plenty_under_plenty(self):
        """Guard 7's substitute for an Exp pick that did not come from the
        order (here the 3x buff row): live `5bd9c50`'s `bp.resource_fallback`."""
        for choice, want in (("plenty", "plenty"), ("transmuter+plenty", "early"),
                             ("plenty+transmuter", "early"), (None, "early")):
            cfg = {"exp_min_floor": 60}
            if choice:
                cfg["deep_resource_bombs"] = choice
            b = make(floor=59, cfg=cfg, exp=2900, plenty=800, transmuter=2900, veinmorph=0,
                     applied="off")
            f = facts.build(b, self.no_delve(), now=NOW)
            bomb, why = guards.apply(f, "exp", "a row wanted Exp")
            self.assertEqual(bomb, want, (choice, why))
            self.assertIn("guard 7", why)

    def test_an_excess_veinmorpher_keeps_its_place_ahead_of_either_resource(self):
        counts = dict(veinmorph=2100, plenty=2900, transmuter=2900, exp=0)
        for choice in ("transmuter+plenty", "plenty+transmuter", "plenty"):
            bomb, why = run(make(floor=40, cfg={"deep_resource_bombs": choice}, **counts),
                           self.no_delve())
            self.assertEqual(bomb, "veinmorph", (choice, why))

    def test_a_prestige_order_is_not_rewritten(self):
        """Live's deep pick stops at a prestige run (`star_park_bomb`,
        `manage_autofire`), so the prestige order keeps Exp first (owner
        decision b) whatever the setting says."""
        counts = dict(exp=2900, plenty=2900, transmuter=2900, veinmorph=2100)
        bomb, why = run(make(floor=45, cfg={"deep_resource_bombs": "plenty"}, **counts),
                        prestige())
        self.assertEqual(bomb, "exp", why)

    def test_a_plenty_fallback_with_an_unread_plenty_stock_keeps_the_slot(self):
        """Guard 3's rule reaches the concrete substitute too (review
        follow-up 3): naming Plenty with its stock unread would make the
        journal disagree with the actuation."""
        b = make(floor=59, cfg={"deep_resource_bombs": "plenty", "exp_min_floor": 60},
                 exp=2900, veinmorph=0, applied="exp")
        b.pop("bombs.plenty")
        f = facts.build(b, self.no_delve(), now=NOW)
        bomb, why = guards.apply(f, "exp", "a row wanted Exp")
        self.assertEqual(bomb, "exp")
        self.assertIn("plenty stock not read", why)


class TransmuteHoldTest(unittest.TestCase):
    """Owner 2026-12-12: TRANSMUTE_HOLD=long is the adopted rule the table
    models (Plenty auto-fires while the Transmuter is held)."""

    def test_plenty_takes_the_slot_when_both_have_charges(self):
        b = make(floor=30, plenty=300, transmuter=400, cfg={"transmute_hold": "pulse"})
        self.assertEqual(run(b)[0], "plenty")
        self.assertIn("transmute hold", run(b, None)[1])

    def test_no_hold_when_one_stock_is_empty(self):
        b = make(floor=30, applied="transmuter", plenty=0, transmuter=400,
                 cfg={"transmute_hold": "pulse"})
        self.assertEqual(run(b)[0], "transmuter")
        b = make(floor=30, applied="plenty", plenty=300, transmuter=0,
                 cfg={"transmute_hold": "pulse"})
        self.assertEqual(run(b)[0], "plenty")

    def test_no_hold_while_hunting(self):
        b = make(floor=20, plenty=300, transmuter=400, cfg={"transmute_hold": "pulse"})
        bomb, why = run(b, rainbow())
        self.assertEqual(bomb, "plenty")                     # the hunt's fallback keeps the applied bomb, not held
        self.assertNotIn("transmute hold", why)

    def test_the_hold_applies_to_a_target_farm(self):
        # The live chain holds the Transmuter on a farm target too (3b journal,
        # 197 ticks: the table's farm row said Transmuter, the slot fired Plenty).
        b = make(floor=30, applied="plenty", plenty=400, transmuter=2600,
                 cfg={"transmute_hold": "pulse"})
        b["target_floor"] = belief(30)
        self.assertEqual(run(b)[0], "plenty")
        self.assertIn("transmute hold", run(b, None)[1])

    def test_the_hand_is_the_held_transmuter_exactly_where_plenty_takes_the_slot(self):
        # Owner 2026-12-12: the decision says which background input the
        # worker must send. Today: Plenty in the slot, {"transmuter", "hold"}.
        b = make(floor=30, plenty=300, transmuter=400, cfg={"transmute_hold": "pulse"})
        self.assertEqual(hand(b), ("plenty", {"bomb": "transmuter", "style": "hold"}))

    def test_no_hand_wherever_plenty_has_no_hold(self):
        off = make(floor=30, plenty=300, transmuter=400)          # hold off
        self.assertEqual(hand(off), ("transmuter", None))
        empty = make(floor=30, plenty=0, transmuter=400,
                     cfg={"transmute_hold": "pulse"})             # no Plenty charges
        self.assertEqual(hand(empty), ("transmuter", None))
        hunting = make(floor=20, plenty=300, transmuter=400,
                       cfg={"transmute_hold": "pulse"})
        self.assertEqual(hand(hunting, rainbow()), ("plenty", None))

    def test_the_swap_only_where_the_hold_worker_holds(self):
        """Owner 2026-12-12 (live saturn da87107): the worker holds the
        Transmuter only from TRANSMUTE_HOLD_MIN_FLOOR (60 since this morning).
        The swap ran on every floor, so below the minimum Plenty went on auto
        and the Transmuter was never fired. Mirror floors.transmute_hold_here:
        from the floor the hold's swap applies; below it, and on a guessed
        floor, the pick stays what the rule chose - the Transmuter included -
        and the decision carries no hand."""
        cfg = {"transmute_hold": "pulse", "transmute_hold_min_floor": 60}
        # the same counts on both floors: the minimum decides (the Transmuter
        # in excess is the value rows' pick on either)
        b = make(floor=60, plenty=300, transmuter=1200, cfg=cfg)
        self.assertEqual(hand(b), ("plenty", {"bomb": "transmuter", "style": "hold"}))
        b = make(floor=59, plenty=300, transmuter=1200, cfg=cfg)
        self.assertEqual(hand(b), ("transmuter", None))
        b = make(floor=59, exact=False, applied="transmuter", plenty=300, transmuter=1200, cfg=cfg)
        self.assertEqual(hand(b), ("transmuter", None))
        # the minimum 0 means "no minimum" (floors.transmute_hold_here)
        b = make(floor=20, plenty=300, transmuter=400,
                 cfg={"transmute_hold": "pulse", "transmute_hold_min_floor": 0})
        self.assertEqual(hand(b), ("plenty", {"bomb": "transmuter", "style": "hold"}))

    def test_the_forced_hold_survives_a_contract_claim(self):
        """The live configuration: with contracts_delve on, `delve` (#7)
        outranks `hold` (#8), so the top activity is not `hold`. Legacy
        transmute_force_here forced on the hold floor regardless; requiring
        the top claim made the force inert (found 2026-12-12)."""
        b = make(floor=75, plenty=2700, transmuter=2700,      # both in excess: a contract claims
                 cfg={"transmute_hold": "pulse", "transmute_hold_force": "hold_floor",
                      "deep_hold_floor": 75})
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(75)
        b["parked_final"] = belief(True)
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(f.activity, "delve")                 # #7 above #8, claims has both
        self.assertIn("hold", f.claims)
        bomb, why = run(b)
        self.assertEqual(bomb, "plenty")
        self.assertIn("transmute hold", why)
        self.assertEqual(autofire.hand(f, bomb), {"bomb": "transmuter", "style": "hold"})

    def test_the_transmuter_pulse_runs_beside_a_veinmorpher_auto_fire(self):
        """Owner 2026-12-16: the Transmuter pulse also runs while the
        Veinmorpher is the auto-fire bomb, not only Plenty; it needs the
        Veinmorpher and the Transmuter stocked, not Plenty."""
        b = make(floor=30, plenty=0, transmuter=400, veinmorph=300,
                 cfg={"transmute_hold": "pulse", "transmute_hold_min_floor": 0})
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(autofire.hand(f, "veinmorph"), {"bomb": "transmuter", "style": "hold"})
        empty = make(floor=30, plenty=300, transmuter=0, veinmorph=300,
                     cfg={"transmute_hold": "pulse", "transmute_hold_min_floor": 0})
        self.assertIsNone(autofire.hand(facts.build(empty, deep(), now=NOW), "veinmorph"))
        # Owner 2026-12-20: any auto-fire bomb but the Transmuter itself
        for slot in ("exp", "mega", "infinity", "founders"):
            b = make(floor=30, plenty=0, transmuter=400, veinmorph=0, **{slot: 300},
                     cfg={"transmute_hold": "pulse", "transmute_hold_min_floor": 0})
            self.assertEqual(autofire.hand(facts.build(b, deep(), now=NOW), slot),
                             {"bomb": "transmuter", "style": "hold"}, slot)
        self.assertIsNone(autofire.hand(f, "transmuter"))
        self.assertIsNone(autofire.hand(f, "off"))

    def test_the_deep_order_has_no_exp_in_excess_entry(self):
        """Owner 2026-12-20: remove the "Exp in excess" rule from the deep order."""
        self.assertNotIn(("exp", "excess"), strategies.DEEP_BOMB_ORDER)
        self.assertIn(("exp", "available"), strategies.DEEP_BOMB_ORDER)

    def test_the_force_switch_changes_nothing_off_the_hold_floor(self):
        """Review follow-up 2 (F6): the force is a pick override on the hold
        floor. Off it the hold keeps its own conditions (legacy `on` never
        looked at the force), so a resource pick still becomes Plenty."""
        b = make(floor=30, plenty=300, transmuter=400,
                 cfg={"transmute_hold": "pulse", "transmute_hold_force": "hold_floor"})
        self.assertEqual(hand(b), ("plenty", {"bomb": "transmuter", "style": "hold"}))
        # on the hold floor, forced: any pick that is not a resource bomb
        # becomes Plenty too
        b = make(floor=75, plenty=300, transmuter=400,
                 cfg={"transmute_hold": "pulse", "transmute_hold_force": "hold_floor",
                      "deep_hold_floor": 75})
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(75)
        b["parked_final"] = belief(True)
        self.assertEqual(run(b)[0], "plenty")

    def test_the_force_switch_does_not_enable_the_hold(self):
        """Review follow-up 2 (F5): TRANSMUTE_HOLD off means no hold, force or
        not (legacy `on=transmute_hold_here(...)` gated every hold path)."""
        b = make(floor=75, plenty=300, transmuter=400,
                 cfg={"transmute_hold": "off", "transmute_hold_force": "hold_floor",
                      "deep_hold_floor": 75})
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(75)
        b["parked_final"] = belief(True)
        bomb, why = run(b)
        self.assertNotIn("transmute hold", why)
        self.assertIsNone(autofire.hand(facts.build(b, deep(), now=NOW), bomb))

    def test_the_forced_hold_never_on_a_prestige_run(self):
        """Review follow-up 2 (F4): legacy `_transmute_force_here` excluded
        prestige runs, and a run that prestiges is not parked for good."""
        b = make(floor=75, plenty=2700, transmuter=2700,
                 cfg={"transmute_hold": "pulse", "transmute_hold_force": "hold_floor",
                      "deep_hold_floor": 75})
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(75)
        b["parked_final"] = belief(True)
        f_deep = facts.build(b, deep(), now=NOW)
        f_pres = facts.build(b, prestige(), now=NOW)
        self.assertTrue(autofire._forced_hold(f_deep))
        self.assertFalse(autofire._forced_hold(f_pres))
        self.assertNotIn("transmute hold", run(b, prestige())[1])
        # the normal hold keeps its own conditions there: the force was the
        # only prestige-excluded part
        self.assertEqual(autofire._hold_applies(f_pres), autofire._hold_applies(f_deep))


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
        self.assertNotIn("3x Experience", run(b)[1])
        # with a resource bomb to fire, the rows pick it, not the buffed Exp
        b = make(floor=30, exp=500, plenty=300, cfg={"exp_buff_autofire": False})
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b)[0], "plenty")

    def test_the_buff_fires_on_a_guessed_floor(self):
        # The buff row does not read the floor; the live buff rule fired on a
        # guessed floor (3b journal, 2026-12-12 00:01).
        b = make(floor=65, exact=False, applied="plenty", exp=1200)
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b)[0], "exp")


class PlatinizeExpTest(unittest.TestCase):
    """CodeRabbit F1 (PR #10): the platinize preset's own floor minimum
    blocks the 3x-buff Exp row without relying on the user's EXP_MIN_FLOOR."""

    def strategy(self):
        return ps.Strategy(
            floor_mode="platinize",
            activities=frozenset({"target_farm", "star_park", "star_follow", "vein_spend"}),
            bombs=ps.Bombs(order=strategies.bomb_entries(strategies.preset("platinize")["bombs.order"]),
                           exp=ps.Exp(min_floor=60)))

    def test_the_buff_does_not_pick_exp_below_the_preset_floor(self):
        b = make(floor=2, exp=500, veinmorph=2000)
        b["exp_buff"] = belief(True)
        self.assertNotEqual(run(b, self.strategy())[0], "exp")

    def test_an_unknown_floor_does_not_pick_exp(self):
        b = make(floor=2, exact=False, exp=500, veinmorph=2000)
        b["exp_buff"] = belief(True)
        self.assertNotEqual(run(b, self.strategy())[0], "exp")

    def test_other_strategies_keep_the_buff_exp(self):
        b = make(floor=30, exp=500)
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b, deep())[0], "exp")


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
        # owner 2026-12-16 (no charge saving): the excess tier's floor (38)
        # whatever the count; the 44 tier for small stocks is gone
        self.assertNotEqual(run(make(floor=37, exp=100, plenty=300))[0], "exp")
        self.assertEqual(run(make(floor=38, exp=100))[0], "exp")
        self.assertNotEqual(run(make(floor=37, exp=1200, plenty=300))[0], "exp")
        self.assertEqual(run(make(floor=38, exp=1200))[0], "exp")
        # with nothing else to fire, Exp is the fallback below its floor
        self.assertEqual(run(make(floor=37, exp=100))[0], "exp")
        self.assertIn("fallback", run(make(floor=37, exp=100))[1])

    def test_b_happybot_tiers(self):
        # owner 2026-12-16 (no charge saving): Happy-Bot's excess floor (22)
        self.assertNotEqual(run(make(floor=21, exp=500, plenty=300), happybot())[0], "exp")
        self.assertEqual(run(make(floor=22, exp=500, plenty=300), happybot())[0], "exp")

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

def no_exp(order):
    """bp.deep_value without Exp: no excess level for it (owner 2026-12-20)."""
    return [name for name in order if name != "exp"]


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
            self.assertEqual(self.excess(self.order(floor)), no_exp(bp.deep_value(None)))
            self.assertEqual(self.excess(self.order(floor)),
                             ["veinmorph", "transmuter", "plenty"])

    def test_the_choice_reranks_the_resource_bombs(self):
        self.assertEqual(self.excess(self.order(cfg={"deep_resource_bombs": "plenty+transmuter"})),
                         no_exp(bp.deep_value("plenty+transmuter")))
        self.assertEqual(self.excess(self.order(cfg={"deep_resource_bombs": "plenty"})),
                         no_exp(bp.deep_value("plenty")))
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

    def test_a_target_saving_run_still_falls_back(self):
        # owner 2026-12-27: an armed target no longer banks the resource bombs,
        # so the Exp floor block falls back to one (it used to answer "off")
        def blocked(saving, **cfg):
            b = make(floor=20, applied="exp", exp=4000, transmuter=2000,
                     cfg={"exp_min_floor": 30, **cfg})
            b["saving"] = belief(saving)
            f = facts.build(b, deep(), now=NOW)
            return guards.apply(f, "exp", "a row wanted it")[0]
        self.assertNotEqual(blocked("target Stone"), "off")
        # the live shape (exp_autofire resource_min "excess"): the armed target
        # is no longer visible in the answer at all
        self.assertEqual(blocked("target Stone", resource_min="excess"),
                         blocked("", resource_min="excess"))

    def test_the_charge_threshold_gates_the_fallback(self):
        # owner 2026-12-15: below the threshold the fallback still fires the
        # bomb with charges (the threshold was a scarcity rule)
        bomb, _ = self.guard(cfg={"exp_min_floor": 30, "resource_min": 500}, transmuter=200, plenty=100)
        self.assertEqual(bomb, "transmuter")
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
        ]
        # Not live's answer since 2026-12-15 (owner: never off while a bomb
        # has charges): below `resource_min` live switched off.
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


def preset_record(name):
    """The nested strategy record of one preset, from its own fields (the
    parity test's input; the store's builder is not part of the policy)."""
    fields = strategies.preset(name)
    return {
        "prestige": {"rule": fields["prestige.rule"]},
        "floor_mode": "contracts",
        "activities": ["target_farm", "star_park", "star_follow", "delve", "vein_spend"],
        "bombs": {"order": [list(e) for e in fields.get("bombs.order") or ()],
                  "park": [list(e) for e in fields.get("bombs.park") or ()],
                  "exp": {"after_exp_gain": 24, "from_floor": 44,
                          "excess_from_floor": 38, "min_floor": 0}},
        "buy": {"before_prestige": []},
    }


class PresetGuard7ParityTest(unittest.TestCase):
    """Review follow-up N3: B4 moved guard 7's substitute *before* the hold
    rows, it did not change the substitute. With the hold off (no band) every
    preset must give exactly the base answer on floors below and above
    EXP_MIN_FLOOR; the base order is rows, hold, buff row, then the guards.

    The cases are the audit's three (value order with the resources available,
    Plenty in excess, the star park) plus the Veinmorpher row, over every
    preset that has an Exp entry in its order."""

    MIN_FLOOR = 60

    @staticmethod
    def _base(f):
        """The base ordering (`fa1fe92`): guard 7 last."""
        pick, why = autofire._lower_rows(f)
        pick, why = autofire._transmute_hold(f, pick, why)
        pick, why = autofire._buff_row(f, pick, why)
        return guards.apply(f, pick, why)

    def _cases(self):
        """(label, kwargs for `make`, beliefs to set afterwards). `make()`
        always starts with the star beliefs off, so the star park is set on
        the built beliefs (CodeRabbit review 2026-12-13)."""
        stocks = dict(exp=2900, plenty=700, transmuter=700)
        return [
            ("value order, resources available, below the limit",
             dict(floor=40, applied="exp", **stocks), {}),
            ("value order, resources available, above the limit",
             dict(floor=70, applied="exp", **stocks), {}),
            ("value order, Plenty in excess",
             dict(floor=40, applied="exp", exp=2900, plenty=1500, transmuter=700), {}),
            ("the Veinmorpher row qualifies",
             dict(floor=40, applied="exp", exp=2900, veinmorph=1200), {}),
            ("the star park",
             dict(floor=40, applied="exp", **stocks),
             {"star_floor_active": True, "parked_floor": 40}),
        ]

    def test_every_preset_gives_the_base_answer(self):
        for name in strategies.PRESET_NAMES:
            record = preset_record(name)
            for label, kw, parked in self._cases():
                cfg = {"exp_min_floor": self.MIN_FLOOR}
                b = make(cfg=cfg, **kw)
                for key, value in parked.items():
                    b[key] = belief(value)
                f = facts.build(b, record, now=NOW)
                if parked:
                    # The park really reached the facts: without this the case
                    # silently repeated a value-order comparison.
                    self.assertEqual(f.activity, "star_park", f"{name}: {label}")
                base, base_why = self._base(f)
                head, head_why = autofire.table(b, record, now=NOW)
                self.assertEqual(head, base, f"{name}: {label}: base {base} ({base_why}) "
                                             f"!= head {head} ({head_why})")

    def test_the_blocked_pick_is_guard_7_and_still_names_it(self):
        # A below-limit Exp pick really is guard 7's case here (the parity
        # above is only meaningful if it fires): the substitute is the owner's
        # resource bomb, not a re-pick from the order.
        record = preset_record("prestige")
        b = make(floor=40, applied="exp", exp=2900, plenty=700, transmuter=700,
                 cfg={"exp_min_floor": self.MIN_FLOOR})
        f = facts.build(b, record, now=NOW)
        self.assertEqual(autofire._lower_rows(f)[0], "exp")
        self.assertEqual(autofire._below_the_exp_floor(f, "exp", "rows")[0],
                         guards.exp_floor_substitute(f, "exp", "")[0])
        bomb, why = autofire.table(b, record, now=NOW)
        self.assertEqual(bomb, "early")
        self.assertIn("guard 7 (Exp floor)", why)


class ExpGateLevelTests(unittest.TestCase):
    """Owner 2026-12-15: the Exp Bomb waits for the strategy's Exp Gain level
    (after_exp_gain), not for the buying target EXP_GAIN_TARGET."""

    @staticmethod
    def f(**cfg):
        from types import SimpleNamespace
        return SimpleNamespace(exp={"after_exp_gain": 24}, cfg=cfg)

    def test_the_level_decides_while_buying_is_ungated(self):
        # EXP_GAIN_TARGET 0: the buying gate is open, the bomb's is not
        self.assertFalse(autofire._exp_gate(self.f(exp_gain_ready=True, exp_gain_level=10,
                                                   exp_gain_released=False)))
        self.assertFalse(autofire._exp_gate(self.f(exp_gain_ready=True, exp_gain_level=None,
                                                   exp_gain_released=False)))
        self.assertTrue(autofire._exp_gate(self.f(exp_gain_ready=True, exp_gain_level=24,
                                                  exp_gain_released=False)))

    def test_a_released_gate_is_open(self):
        self.assertTrue(autofire._exp_gate(self.f(exp_gain_ready=False, exp_gain_level=None,
                                                  exp_gain_released=True)))

    def test_without_level_beliefs_the_old_answer_stands(self):
        self.assertFalse(autofire._exp_gate(self.f(exp_gain_ready=False)))
        self.assertTrue(autofire._exp_gate(self.f(exp_gain_ready=None)))   # unknown: do not block


class ExpGainPlentyRowTest(unittest.TestCase):
    """Owner 2026-12-15: Plenty on auto-fire on World 2 until the Exp Gain
    levels are bought (the strategy's after_exp_gain), ahead of the
    Veinmorpher."""

    GATE_CLOSED = {"exp_gain_released": False, "exp_gain_level": 10, "star_max_floor": 66}

    def b(self, floor=45, cfg=None, **kw):
        stocks = {"plenty": 1200, "veinmorph": 1200, "exp": 2000, "transmuter": 0}
        stocks.update(kw)
        return make(floor=floor, applied="veinmorph", cfg={**self.GATE_CLOSED, **(cfg or {})}, **stocks)

    def test_world2_with_the_gate_closed_fires_plenty_over_the_veinmorpher(self):
        bomb, why = run(self.b(), prestige())
        self.assertEqual(bomb, "plenty")
        self.assertIn("Plenty until Exp Gain 24", why)
        self.assertIn("10/24", why)
        bomb, why = run(self.b(cfg={"exp_gain_level": None}), prestige())   # row not read yet
        self.assertEqual(bomb, "plenty")
        self.assertIn("unread/24", why)

    def test_the_open_gate_returns_to_the_order(self):
        for cfg in ({"exp_gain_level": 24}, {"exp_gain_released": True}):
            self.assertNotEqual(run(self.b(cfg=cfg), prestige())[0], "plenty", cfg)

    def test_world1_floors_keep_the_veinmorpher(self):
        self.assertEqual(run(self.b(floor=30), prestige())[0], "veinmorph")
        self.assertEqual(run(self.b(floor=42), prestige())[0], "veinmorph")

    def test_only_a_prestige_run_with_the_gate(self):
        self.assertNotEqual(run(self.b(), happybot())[0], "plenty")      # no gate (after_exp_gain 0)
        self.assertNotEqual(run(self.b(), deep())[0], "plenty")          # never prestiges

    def test_plenty_must_be_eligible(self):
        self.assertNotEqual(run(self.b(plenty=0), prestige())[0], "plenty")
        self.assertNotEqual(run(self.b(cfg={"resource_bombs": False}), prestige())[0], "plenty")
        self.assertNotEqual(run(self.b(floor=60), prestige())[0], "plenty")   # destruct floor
        # owner 2026-12-27: an armed target is no longer a reason to refuse it
        b = self.b()
        b["saving"] = belief("target gold")
        self.assertEqual(run(b, prestige())[0], run(self.b(), prestige())[0])

    def test_a_guessed_floor_keeps_what_fires(self):
        b = make(floor=45, exact=False, applied="veinmorph",
                 cfg=self.GATE_CLOSED, plenty=1200, veinmorph=1200, exp=2000)
        self.assertEqual(run(b, prestige())[0], "veinmorph")

    def test_the_3x_buff_still_fires_exp(self):
        b = self.b()
        b["exp_buff"] = belief(True)
        self.assertEqual(run(b, prestige())[0], "exp")

    def test_the_live_pulse_hold_keeps_plenty_in_the_slot(self):
        # live 2026-12-15: TRANSMUTE_HOLD pulse, bands 60:pulse,1:pulse
        cfg = {"transmute_hold": "pulse", "transmute_hold_bands": "60:pulse,1:pulse"}
        b = self.b(cfg=cfg, transmuter=800)
        self.assertEqual(run(b, prestige())[0], "plenty")
        self.assertEqual(hand(b, prestige())[1]["bomb"], "transmuter")

    def test_the_pets_preset_record(self):
        rec = preset_record("pets")
        rec["prestige"]["rule"] = "level"
        self.assertEqual(run(self.b(), rec)[0], "plenty")
