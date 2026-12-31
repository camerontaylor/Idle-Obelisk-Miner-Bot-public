"""The policy facts (features/policy/facts.py): what the combo rows, the Chain
table, the drone rows and the mine-hold field read from one check's beliefs.

Pure unit tests: no settings store, no ADB, no game.
"""
import dataclasses
import unittest
from unittest import mock

from config import strategies
from features.beliefs import Belief
from features.policy import combos, facts
from features.policy import strategy as ps

NOW = 1000.0
CFG = {"stocks_start": 100, "destruct_min": 50, "mine_holds": False,
       "mine_holds_min_floor": 90, "star_max_floor": 48, "veins_last_floor": 78}


def deep():
    return ps.Strategy(activities=frozenset({"delve"}))


def belief(value, exact=True):
    return Belief(value, "test", NOW, exact)


def make(floor=30, exact=True, guess=None, applied="plenty", strategy=None, cfg=None, **kw):
    b = {
        "floor": belief(floor, exact), "floor_guess": belief(floor if exact else guess),
        "applied": belief(applied), "automation_paused": belief(False),
        "target_veins": belief(""),
        "cfg": belief({**CFG, **(cfg or {})}),
        "strategy": belief(strategy.as_dict() if strategy is not None else None),
    }
    for name in facts.BOMBS:
        b[f"bombs.{name}"] = belief(kw.get(name, 0))
    return b


class PrestigeRuleTest(unittest.TestCase):
    """One definition of "this run prestiges", for every valid rule."""

    def test_one_definition(self):
        self.assertFalse(facts.is_prestige("never"))
        self.assertFalse(facts.is_prestige(None))
        self.assertFalse(facts.is_prestige(""))
        for rule in ("level", "xp"):
            self.assertTrue(facts.is_prestige(rule))
        self.assertEqual(set(facts.PRESTIGE_RULES) | {"never"},
                         set(strategies.PRESTIGE_RULES))


class FactsShapeTest(unittest.TestCase):
    def test_the_facts_are_exactly_these(self):
        """The tables condition on these and nothing else: the old bomb
        table's stock levels, order, claims and hold mode are not facts."""
        self.assertEqual([f.name for f in dataclasses.fields(facts.Facts)],
                         ["floor", "floor_exact", "applied", "applied_exact", "stocks",
                          "counts", "crit_floor", "cfg", "strategy", "paused",
                          "target_veins", "away", "hold_running", "auto_floor"])
        self.assertEqual([f.name for f in dataclasses.fields(facts.Stocks)], ["start"])
        self.assertEqual(facts.BOMBS, ("exp", "plenty", "transmuter", "mega", "infinity",
                                       "veinmorph"))


class StocksTest(unittest.TestCase):
    def test_the_pulse_start_comes_from_the_settings(self):
        self.assertEqual(facts.Stocks.from_cfg({"stocks_start": 250}).start, 250)
        self.assertEqual(facts.Stocks.from_cfg({}).start, 100)
        self.assertEqual(facts.Stocks.from_cfg({"stocks_start": -5}).start, 0)
        for bad in (None, "many", [1]):
            self.assertEqual(facts.Stocks.from_cfg({"stocks_start": bad}).start, 100, bad)

    def test_the_pulse_needs_the_start_stock_until_it_runs(self):
        """A pulse begins from `stocks.start` charges and, once it runs, is
        spent down to 0. An unread count is no stock."""
        for count, running, stocked in ((None, False, False), (None, True, False),
                                        (0, True, False), (99, False, False),
                                        (100, False, True), (1, True, True)):
            b = make(transmuter=count)
            b["bombs.transmuter"] = belief(count, exact=count is not None)
            b["hold_running"] = belief(running)
            f = facts.build(b, deep())
            self.assertEqual(combos.pulse_stocked(f), stocked, (count, running))


class BuildTest(unittest.TestCase):
    def test_an_exact_floor_and_the_slot(self):
        f = facts.build(make(floor=30, applied="plenty", plenty=300, exp=7), deep())
        self.assertEqual((f.floor, f.floor_exact), (30, True))
        self.assertEqual((f.applied, f.applied_exact), ("plenty", True))
        self.assertEqual(f.count("plenty"), 300)
        self.assertEqual(f.count("exp"), 7)
        self.assertEqual(f.count("mega"), 0)           # read as empty, not unknown
        self.assertIsNone(f.count("founders"))         # never counted
        self.assertEqual(f.stocks.start, 100)
        self.assertFalse(f.paused)
        self.assertFalse(f.target_veins)
        self.assertFalse(f.hold_running)
        # Only the live floor check knows these two.
        self.assertFalse(f.away)
        self.assertFalse(f.auto_floor)

    def test_a_guessed_floor_keeps_its_number_and_is_not_exact(self):
        f = facts.build(make(floor=64, exact=False, guess=61), deep())
        self.assertEqual((f.floor, f.floor_exact), (61, False))
        f = facts.build(make(floor=None, exact=False), deep())
        self.assertEqual((f.floor, f.floor_exact), (None, False))
        # An exact belief without a value is not a floor.
        b = make()
        b["floor"], b["floor_guess"] = belief(None, True), belief(None)
        self.assertEqual(facts.build(b, deep()).floor_exact, False)

    def test_an_old_count_is_unknown_never_zero(self):
        b = make(plenty=300)
        b["bombs.plenty"] = belief(300, exact=False)       # read too long ago
        del b["bombs.mega"]
        f = facts.build(b, deep())
        self.assertIsNone(f.count("plenty"))
        self.assertIsNone(f.count("mega"))
        self.assertEqual(set(f.counts), set(facts.BOMBS))

    def test_the_slot_from_memory_is_not_exact(self):
        b = make()
        b["applied"] = belief("mega", exact=False)
        f = facts.build(b, deep())
        self.assertEqual((f.applied, f.applied_exact), ("mega", False))
        b["applied"] = belief(None)
        self.assertEqual(facts.build(b, deep()).applied_exact, False)
        del b["applied"]
        f = facts.build(b, deep())
        self.assertEqual((f.applied, f.applied_exact), (None, False))

    def test_the_crit_floor_is_the_game_fact(self):
        self.assertTrue(facts.build(make(floor=43), deep()).crit_floor)
        self.assertFalse(facts.build(make(floor=42), deep()).crit_floor)
        self.assertTrue(facts.build(make(floor=64, exact=False, guess=61), deep()).crit_floor)
        self.assertFalse(facts.build(make(floor=None, exact=False), deep()).crit_floor)
        self.assertTrue(facts.crit_floor(80))
        self.assertFalse(facts.crit_floor(None))

    def test_the_pause_the_vein_target_and_the_running_pulse(self):
        b = make()
        b["automation_paused"] = belief(True)
        b["target_veins"] = belief("Lapis veins")
        b["hold_running"] = belief(True)
        f = facts.build(b, deep())
        self.assertTrue(f.paused)
        self.assertTrue(f.target_veins)
        self.assertTrue(f.hold_running)

    def test_the_strategy_is_a_plain_dict_from_any_shape(self):
        record = deep()
        from_record = facts.build(make(), record)
        from_dict = facts.build(make(), record.as_dict())
        self.assertEqual(from_record.strategy, record.as_dict())
        self.assertEqual(from_dict, from_record)
        self.assertEqual(facts.build(make()).strategy, {})
        self.assertEqual(facts.build(make(), "deep").strategy, {})
        self.assertNotIn("bombs", from_record.strategy)

    def test_the_cfg_is_a_copy(self):
        b = make(cfg={"veins_last_floor": 60})
        f = facts.build(b, deep())
        self.assertEqual(f.cfg["veins_last_floor"], 60)
        f.cfg["veins_last_floor"] = 1
        self.assertEqual(b["cfg"].value["veins_last_floor"], 60)

    def test_build_takes_only_the_beliefs_and_the_strategy(self):
        with self.assertRaises(TypeError):
            facts.build(make(), deep(), now=NOW)
        with self.assertRaises(TypeError):
            facts.build(make(), deep(), forced="exp")


class RobustnessTest(unittest.TestCase):
    """Malformed inputs must not kill the table answers."""

    def test_missing_beliefs_read_as_unknown(self):
        f = facts.build({})
        self.assertEqual((f.floor, f.floor_exact, f.applied, f.applied_exact),
                         (None, False, None, False))
        self.assertEqual(f.counts, {name: None for name in facts.BOMBS})
        self.assertEqual((f.cfg, f.strategy, f.paused, f.target_veins), ({}, {}, False, False))
        self.assertEqual(f.stocks.start, 100)

    def test_an_empty_cfg_belief_reads_as_no_settings(self):
        b = make()
        b["cfg"] = belief(None)
        f = facts.build(b, deep())
        self.assertEqual(f.cfg, {})
        self.assertEqual(f.stocks.start, 100)


class LiveTest(unittest.TestCase):
    """`live()` builds the same facts from what an actuator already observed."""

    def test_the_build_and_the_live_builder_agree(self):
        for floor, exact in ((43, True), (30, True), (61, False), (None, False)):
            b = make(floor=floor, exact=exact, guess=floor)
            b["automation_paused"] = belief(True)
            b["target_veins"] = belief("Lapis veins")
            built = facts.build(b, deep())
            live = facts.live(floor=floor, exact=exact, applied="plenty", strategy=deep(),
                              cfg=dict(CFG), paused=True, target_veins="Lapis veins")
            for name in ("floor", "floor_exact", "applied", "applied_exact", "stocks",
                         "cfg", "strategy", "paused", "target_veins", "away", "auto_floor"):
                self.assertEqual(getattr(live, name), getattr(built, name), (floor, exact, name))

    def test_a_guessed_floor_keeps_its_number(self):
        f = facts.live(floor=61, exact=False)
        self.assertEqual((f.floor, f.floor_exact), (61, False))
        f = facts.live(floor=None, exact=True)           # exact needs a floor
        self.assertEqual((f.floor, f.floor_exact), (None, False))

    def test_the_crit_floor_is_derived_only_from_an_exact_floor(self):
        self.assertTrue(facts.live(floor=43, exact=True).crit_floor)
        self.assertFalse(facts.live(floor=42, exact=True).crit_floor)
        self.assertFalse(facts.live(floor=43, exact=False).crit_floor)
        self.assertTrue(facts.live(floor=42, exact=True, crit=True).crit_floor)
        self.assertFalse(facts.live(floor=43, exact=True, crit=False).crit_floor)

    def test_the_slot_the_leave_and_the_auto_floor(self):
        f = facts.live(floor=30, exact=True, applied="mega", away=True, auto_floor=True)
        self.assertEqual((f.applied, f.applied_exact), ("mega", True))
        self.assertTrue(f.away)
        self.assertTrue(f.auto_floor)
        f = facts.live()
        self.assertEqual((f.applied, f.applied_exact, f.away, f.auto_floor),
                         (None, False, False, False))
        self.assertEqual(f.counts, {})          # the live tables read no counts
        self.assertFalse(f.hold_running)


class ConfigBeliefTest(unittest.TestCase):
    def cfg(self, **settings):
        from config import settings as s
        from features import beliefs as bs
        patches = [mock.patch.object(s, key, value, create=True)
                   for key, value in settings.items()]
        for p in patches:
            p.start()
        try:
            return bs.config_belief().value
        finally:
            for p in reversed(patches):
                p.stop()

    def test_config_belief_carries_exactly_the_policy_settings(self):
        cfg = self.cfg()
        self.assertEqual(set(cfg), {"stocks_start", "destruct_min", "mine_holds",
                                    "mine_holds_min_floor", "star_max_floor",
                                    "star_chase_maxed", "star_priority", "veins_last_floor",
                                    "vein_swap", "delve_hold_s", "climb_floor"})

    def test_config_belief_carries_the_climb_floor_and_the_strategy_the_hold_floor(self):
        """The climb floor comes from the settings. The hold floor of a run
        that never prestiges is the strategy's own field (activities.hold.floor,
        the old setting DEEP_HOLD_FLOOR): the claim reads it from the record,
        and a stale settings attribute decides nothing."""
        from features.policy import activities
        cfg = self.cfg(DEEP_HOLD_FLOOR=65, STAR_CHASE_FROM_FLOOR=48)
        self.assertEqual(cfg["climb_floor"], 48)
        self.assertNotIn("deep_hold_floor", cfg)
        beliefs = make(cfg=cfg)
        params = activities.params_from({"hold_floor": 65, "activities": ["hold"]}, beliefs)
        self.assertEqual((params.hold_floor, params.climb_floor), (65, 48))
        self.assertEqual(activities.params_from({"activities": ["hold"]}, beliefs).hold_floor, 0)

    def test_config_belief_carries_the_stock_and_mine_hold_settings(self):
        cfg = self.cfg(**{"stocks.start": 250}, BOMB_DESTRUCT_MIN=70, MINE_HOLDS="on",
                       MINE_HOLDS_MIN_FLOOR=95)
        self.assertEqual((cfg["stocks_start"], cfg["destruct_min"], cfg["mine_holds"],
                          cfg["mine_holds_min_floor"]), (250, 70, True, 95))
        f = facts.build(make(cfg=cfg), deep())
        self.assertEqual(f.stocks.start, 250)
        self.assertFalse(self.cfg(MINE_HOLDS="off")["mine_holds"])

    def test_config_belief_takes_the_vein_swap_from_the_card(self):
        with mock.patch.object(ps, "combo_defaults",
                               return_value={"clicks": 4, "clicks_from": 43,
                                             "vein_swap": "exp"}):
            self.assertEqual(self.cfg()["vein_swap"], "exp")
        with mock.patch.object(ps, "combo_defaults", side_effect=RuntimeError("no store")):
            self.assertEqual(self.cfg()["vein_swap"], strategies.COMBO_DEFAULTS["vein_swap"])


if __name__ == "__main__":
    unittest.main()
