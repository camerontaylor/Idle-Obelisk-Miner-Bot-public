"""Policy facts and stock levels (phase 3a, docs/ARCHITECTURE_PROPOSAL.md 4/7).

Pure unit tests: no settings store, no ADB, no game.
"""
import unittest

from config import strategies
from features.beliefs import Belief
from features.policy import autofire, facts
from features.policy import strategy as ps

NOW = 1000.0
CFG = {"excess": 1050, "excess_range": 100, "destruct_floor": 60, "destruct_min": 50,
       "star_max_floor": 48, "star_prefer": None, "resource_bombs": True, "resource_min": None,
       "chain_floor": 60, "mine_holds": False, "mine_holds_bomb_min": 300,
       "transmute_hold": "off", "transmute_hold_force": "off", "exp_buff_autofire": True,
       "deepest_floor": 40, "star_exp_min_floor": 25, "veinmorph_min_floor": 0, "tiers": None}


def deep():
    return ps.Strategy(activities=frozenset({"delve", "vein_spend"}),
                       bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, park=(),
                                      exp=ps.Exp(after_exp_gain=24, from_floor=44,
                                                 excess_from_floor=38)))


def belief(value, exact=True):
    return Belief(value, "test", NOW, exact)


def make(floor=30, exact=True, applied="plenty", strategy=None, cfg=None, **kw):
    b = {
        "floor": belief(floor, exact), "floor_guess": belief(floor if exact else None),
        "applied": belief(applied), "automation_paused": belief(False),
        "star_floor_active": belief(False), "parked_floor": belief(None),
        "target_floor": belief(None), "target_veins": belief(""), "target_ore": belief(False),
        "saving": belief(""), "delve_live": belief(False),
        "floor_hold_until": belief(0.0),
        "exp_buff": belief(False), "world1_done": belief(True),
        "cfg": belief({**CFG, **(cfg or {})}),
        "strategy": belief(strategy.as_dict() if strategy is not None else None),
    }
    for name in facts.BOMBS:
        b[f"bombs.{name}"] = belief(kw.get(name, 0))
    return b


class PrestigeRuleTest(unittest.TestCase):
    """Audit B8: `Facts.prestige` and `build`'s `value_order` call tested the
    prestige rule two ways. They agree for every valid rule, but a new one
    would have split them."""

    def test_one_definition(self):
        self.assertFalse(facts.is_prestige("never"))
        self.assertFalse(facts.is_prestige(None))
        for rule in ("level", "xp"):
            self.assertTrue(facts.is_prestige(rule))
        self.assertEqual(set(facts.PRESTIGE_RULES) | {"never"},
                         set(strategies.PRESTIGE_RULES))

    def test_the_facts_and_the_order_agree(self):
        for rule in strategies.PRESTIGE_RULES:
            s = ps.Strategy(activities=frozenset({"delve"}),
                            prestige=ps.Prestige(rule=rule),
                            bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER))
            built = facts.build(make(floor=40), s, now=NOW)
            expected = facts.value_order(facts.bomb_entries(
                s.as_dict()["bombs"]["order"]), {**CFG, "deepest_floor": 40}, 40,
                prestige=facts.is_prestige(rule))
            self.assertEqual(built.prestige, rule in ("level", "xp"), rule)
            self.assertEqual(built.order, expected, rule)


class PlentyInUseTest(unittest.TestCase):
    """Plan 11.2 / audit B5: Plenty in use is the slot read. The farm pulse
    that also fired it went with Grainbow (PR 1 of docs/COMBO_ROWS_PLAN.md).
    `build` and `live` share one definition, so the shadow and the actuated
    suit facts cannot drift."""

    def test_the_build_and_the_live_builder_agree(self):
        b = make(floor=40, applied="plenty")
        self.assertTrue(facts.build(b, deep(), now=NOW).plenty_firing)
        self.assertTrue(facts.live(floor=40, exact=True, applied="plenty",
                                   cfg=CFG, target_floor=40).plenty_firing)
        b = make(floor=40, applied="transmuter")
        self.assertFalse(facts.build(b, deep(), now=NOW).plenty_firing)
        self.assertFalse(facts.live(floor=40, exact=True, applied="transmuter",
                                    cfg=CFG, target_floor=40).plenty_firing)

    def test_a_vein_target_pulses_the_veinmorpher(self):
        live = facts.live(floor=40, exact=True, applied="veinmorph",
                          cfg=CFG, target_floor=40, target_veins=True)
        self.assertFalse(live.plenty_firing)

    def test_the_slot_read_is_the_only_source(self):
        self.assertTrue(facts.live(floor=40, exact=True, applied="plenty",
                                   cfg=CFG).plenty_firing)
        self.assertFalse(facts.live(floor=40, exact=True, applied="exp",
                                    cfg=CFG, target_floor=40).plenty_firing)
        # The farm pulse no longer counts as Plenty in use.
        self.assertFalse(facts.live(floor=40, exact=True, applied="pulse",
                                    cfg=CFG, target_floor=40).plenty_firing)


class StockLevelTest(unittest.TestCase):
    def setUp(self):
        self.stocks = facts.Stocks.from_cfg(CFG)

    def test_thresholds_come_from_the_settings(self):
        self.assertEqual((self.stocks.start, self.stocks.excess, self.stocks.band), (100, 1050, 100))
        self.assertEqual(facts.Stocks.from_cfg({"excess": 500, "excess_range": 50}),
                         facts.Stocks(start=50, excess=500, band=50))

    def test_unknown_is_never_empty(self):
        self.assertEqual(facts.stock_level(None, False, self.stocks), facts.UNKNOWN)
        self.assertNotEqual(facts.stock_level(None, True, self.stocks), facts.EMPTY)

    def test_excess_starts_at_the_setting_and_keeps_once_firing(self):
        self.assertEqual(facts.stock_level(1050, False, self.stocks), facts.EXCESS)
        self.assertEqual(facts.stock_level(1049, False, self.stocks), facts.AVAILABLE)
        self.assertEqual(facts.stock_level(950, True, self.stocks), facts.EXCESS)
        self.assertEqual(facts.stock_level(949, True, self.stocks), facts.AVAILABLE)

    def test_available_starts_at_the_band_and_keeps_once_firing(self):
        self.assertEqual(facts.stock_level(100, False, self.stocks), facts.AVAILABLE)
        self.assertEqual(facts.stock_level(99, False, self.stocks), facts.EMPTY)
        self.assertEqual(facts.stock_level(1, True, self.stocks), facts.AVAILABLE)
        self.assertEqual(facts.stock_level(0, True, self.stocks), facts.EMPTY)

    def test_at_least_respects_the_rank(self):
        self.assertTrue(facts.at_least(facts.EXCESS, facts.AVAILABLE))
        self.assertFalse(facts.at_least(facts.AVAILABLE, facts.EXCESS))
        self.assertTrue(facts.at_least(facts.EMPTY, None))
        self.assertFalse(facts.at_least(facts.UNKNOWN, None))


class EntryTest(unittest.TestCase):
    def test_entries_normalize_from_every_shape(self):
        self.assertEqual(facts.entry(("exp", "excess")), ("exp", "excess"))
        self.assertEqual(facts.entry(["exp", "excess"]), ("exp", "excess"))
        self.assertEqual(facts.entry({"bomb": "exp", "stock": "excess"}), ("exp", "excess"))
        self.assertEqual(facts.entry("exp"), ("exp", None))
        self.assertEqual(facts.entry(None), (None, None))

    def test_preset_orders_round_trip_through_json_shapes(self):
        entries = strategies.bomb_entries([["exp", "excess"], {"bomb": "destruct"}])
        self.assertEqual(entries, (("exp", "excess"), ("destruct", None)))
        self.assertEqual(strategies.bomb_entries(["nope", "", None]), ())
        # An unknown stock level degrades to the bomb's own eligibility.
        self.assertEqual(strategies.bomb_entries([["exp", "endless"]]), (("exp", None),))


class BuildTest(unittest.TestCase):
    def test_the_climb_has_no_claim(self):
        f = facts.build(make(), deep(), now=NOW)
        self.assertEqual(f.activity, "climb")
        self.assertEqual((f.floor, f.floor_exact), (30, True))
        self.assertEqual(f.order, strategies.DEEP_BOMB_ORDER)

    def test_a_forced_bomb_is_the_prestige_row(self):
        f = facts.build(make(), deep(), now=NOW, forced="transmuter")
        self.assertEqual(f.activity, "prestige")

    def test_target_farming_claims_the_floor(self):
        b = make()
        b["target_floor"] = belief(18)
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(f.activity, "target_farm")
        self.assertTrue(f.target_floor == 18)

    def test_a_vein_target_pulses_the_veinmorpher_not_plenty(self):
        """Review follow-up 1, F2: a vein target pulses the Veinmorpher, so
        it must not claim Plenty is firing (the Midas suit row reads this
        field)."""
        b = make(applied="veinmorph")
        b["target_floor"] = belief(18)
        b["target_veins"] = belief("iron")
        self.assertFalse(facts.build(b, deep(), now=NOW).plenty_firing)
        b["applied"] = belief("plenty")
        self.assertTrue(facts.build(b, deep(), now=NOW).plenty_firing)

    def test_no_activity_claims_the_floor_for_grainbow(self):
        # The `rainbow` activity is gone (PR 1 of docs/COMBO_ROWS_PLAN.md):
        # its name in a stored activity set claims nothing.
        strategy = ps.Strategy(activities=frozenset({"rainbow"}),
                               bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER))
        f = facts.build(make(floor=20), strategy, now=NOW)
        self.assertEqual(f.activity, "climb")
        self.assertNotIn("rainbow", facts.ACTIVITY_ORDER)

    def test_a_star_park_and_a_star_follow(self):
        b = make(floor=18, applied="off")
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(18)
        b["parked_final"] = belief(False)
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(f.activity, "star_park")
        self.assertTrue(f.parked)
        b["parked_final"] = belief(True)
        self.assertEqual(facts.build(b, deep(), now=NOW).activity, "star_follow")

    def test_a_hold_floor_is_not_a_star_park(self):
        """Owner decision a: DEEP_HOLD_FLOOR and the climb floor are holds."""
        b = make(floor=75, applied="off", cfg={"deep_hold_floor": 75})
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(75)
        b["parked_final"] = belief(True)
        self.assertEqual(facts.build(b, deep(), now=NOW).activity, "hold")
        # A star floor that is not a hold floor is still a star park.
        b["parked_floor"] = belief(74)
        self.assertEqual(facts.build(b, deep(), now=NOW).activity, "star_follow")

    def test_an_excess_veinmorpher_preempts_the_contract_hold(self):
        """Owner decision c, the phase 4 `vein_spend` placeholder."""
        b = make(floor=29, applied="off", plenty=1200, transmuter=1200, veinmorph=1200)
        b["delve_live"] = belief(True)
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(f.levels["veinmorph"], facts.EXCESS)
        self.assertEqual(f.activity, "vein_spend")
        self.assertNotIn("delve", f.claims)

    def test_the_vein_spend_switch_off_drops_the_claim(self):
        """2026-12-13 08:52 (trial on floor 2): activities.vein_spend off, yet
        the decision named "vein spend"; the switch now decides."""
        off = ps.Strategy(activities=frozenset({"delve"}),
                          bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, park=()))
        b = make(floor=2, applied="off", plenty=1200, transmuter=1200, veinmorph=1200)
        f = facts.build(b, off, now=NOW)
        self.assertNotIn("vein_spend", f.claims)
        self.assertEqual(facts.build(b, deep(), now=NOW).activity, "vein_spend")

    def test_the_veinmorpher_latch_preempts_delve_below_the_excess_count(self):
        """Owner 2026-12-12: latched until below the hysteresis floor."""
        b = make(floor=29, applied="off", plenty=1200, transmuter=1200, veinmorph=1000,
                 cfg={"vein_excess": True})
        b["delve_live"] = belief(True)
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(f.levels["veinmorph"], facts.AVAILABLE)   # count alone
        self.assertEqual(f.activity, "vein_spend")                  # latch decides
        self.assertNotIn("delve", f.claims)

    def test_deep_delve_claims_the_floor_without_an_excess_veinmorpher(self):
        b = make(floor=29, applied="off", plenty=1200, transmuter=1200)
        b["delve_live"] = belief(True)
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(f.activity, "delve")
        self.assertIn("delve", f.claims)

    def test_a_target_yields_the_floor_to_an_excess_veinmorpher(self):
        """Owner 2026-12-12 (delve_stars): floors.vein_yield releases the farm
        floor, so the target no longer claims it and the vein spend fires."""
        b = make(floor=18, applied="off", veinmorph=1200, plenty=300, transmuter=400)
        b["target_floor"] = belief(18)
        self.assertEqual(facts.build(b, deep(), now=NOW).activity, "target_farm")
        b["cfg"] = belief({**CFG, "vein_yield": True})
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(f.activity, "vein_spend")
        self.assertNotIn("target_farm", f.claims)

    def test_stock_levels_are_seeded_from_the_firing_bomb(self):
        f = facts.build(make(plenty=960, applied="plenty"), deep(), now=NOW)
        self.assertEqual(f.level("plenty"), facts.EXCESS)     # hysteresis
        f = facts.build(make(plenty=960, applied="exp"), deep(), now=NOW)
        self.assertEqual(f.level("plenty"), facts.AVAILABLE)  # 960 < 1050


class RobustnessTest(unittest.TestCase):
    """Review follow-up 1: malformed inputs must not kill the table answer."""

    def test_non_mapping_bombs_and_exp_read_as_empty(self):
        for strategy in ({"bombs": "nope"}, {"bombs": {"exp": "nope"}},
                         {"bombs": None}, {"bombs": ["exp"]}):
            with self.subTest(strategy=strategy):
                f = facts.build(make(), strategy, now=NOW)
                self.assertEqual((f.order, f.park, f.exp), ((), (), {}))

    def test_a_non_numeric_parked_floor_skips_only_that_claim(self):
        b = make(floor=65, cfg={"deep_hold_floor": 65})
        b["star_floor_active"] = belief(True)
        b["parked_final"] = belief(True)
        b["parked_floor"] = belief("floor 65")     # a bad read, not a floor
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(f.activity, "star_follow")
        b["parked_floor"] = belief(65)
        self.assertEqual(facts.build(b, deep(), now=NOW).activity, "hold")

    def test_config_belief_carries_the_hold_floors(self):
        """F3: the live beliefs must supply both hold floors, so a final park
        on DEEP_HOLD_FLOOR claims hold (owner turned the floor 65 hold off at
        05:00, df09028: 0 means no hold floor)."""
        from unittest import mock
        from config import settings as s
        from features import beliefs as bs
        from features import econ
        with mock.patch.object(s, "DEEP_HOLD_FLOOR", 65), \
                mock.patch.object(s, "STAR_CHASE_FROM_FLOOR", 48), \
                mock.patch.object(ps, "current", return_value=deep()), \
                mock.patch.object(econ, "exp_gain_ready", return_value=True):
            cfg = bs.config_belief().value
        self.assertEqual((cfg["deep_hold_floor"], cfg["climb_floor"]), (65, 48))
        b = make(floor=65, applied="off", cfg=cfg)
        b["star_floor_active"] = belief(True)
        b["parked_final"] = belief(True)
        b["parked_floor"] = belief(65)
        self.assertEqual(facts.build(b, deep(), now=NOW).activity, "hold")
        with mock.patch.object(s, "DEEP_HOLD_FLOOR", 0), \
                mock.patch.object(ps, "current", return_value=deep()), \
                mock.patch.object(econ, "exp_gain_ready", return_value=True), \
                mock.patch("features.floors.vein_yield", return_value=True):
            cfg = bs.config_belief().value
        self.assertEqual(cfg["deep_hold_floor"], 0)
        self.assertTrue(cfg["vein_yield"])
        b = make(floor=65, applied="off", cfg=cfg)
        b["star_floor_active"] = belief(True)
        b["parked_final"] = belief(True)
        b["parked_floor"] = belief(65)
        self.assertEqual(facts.build(b, deep(), now=NOW).activity, "star_follow")

    def test_config_belief_carries_the_transmute_hold(self):
        """The adopted hold (TRANSMUTE_HOLD=long, owner 2026-12-12): the table
        picks Plenty only if the live beliefs carry the setting. Without it the
        cutover silently dropped the hold (phase 3c)."""
        from unittest import mock
        from config import settings as s
        from features import beliefs as bs, econ
        with mock.patch.object(s, "TRANSMUTE_HOLD", "pulse"), \
                mock.patch.object(s, "TRANSMUTE_HOLD_FORCE", "hold_floor"), \
                mock.patch.object(s, "DEEP_HOLD_FLOOR", 65), \
                mock.patch.object(ps, "current", return_value=deep()), \
                mock.patch.object(econ, "exp_gain_ready", return_value=True):
            cfg = bs.config_belief().value
        self.assertEqual((cfg["transmute_hold"], cfg["transmute_hold_force"]), ("pulse", "hold_floor"))
        b = make(floor=65, applied="exp", cfg=cfg, plenty=900, transmuter=800)
        b["star_floor_active"] = belief(True)
        b["parked_final"] = belief(True)
        b["parked_floor"] = belief(65)
        f = facts.build(b, deep(), now=NOW)
        self.assertEqual(f.activity, "hold")
        self.assertEqual(autofire.table(b, deep(), now=NOW)[0], "plenty")
        with mock.patch.object(s, "TRANSMUTE_HOLD", "off"), \
                mock.patch.object(s, "DEEP_HOLD_FLOOR", 65), \
                mock.patch.object(ps, "current", return_value=deep()), \
                mock.patch.object(econ, "exp_gain_ready", return_value=True):
            cfg = bs.config_belief().value
        b = make(floor=65, applied="exp", cfg=cfg, plenty=900, transmuter=800)
        b["star_floor_active"] = belief(True)
        b["parked_final"] = belief(True)
        b["parked_floor"] = belief(65)
        # Hold off: the value rows answer (destruct floor: founders, no counts).
        # The point is only that no Plenty is forced.
        self.assertNotEqual(autofire.table(b, deep(), now=NOW)[0], "plenty")

    def test_config_belief_peeks_the_vein_latch_without_moving_it(self):
        """Review follow-up 2: the shadow read must not move the live
        `floors._vein_stars` latch or write the [FLOORS] transition log."""
        from unittest import mock
        from config import settings as s
        from features import beliefs as bs, econ, floors

        mode = ps.Strategy(floor_mode="delve_stars")
        logs = []
        for count, latch, expected in ((1200, False, False), (940, True, False)):  # retired 2026-12-16
            with self.subTest(count=count, latch=latch), \
                    mock.patch.object(floors, "_last_vein", count), \
                    mock.patch.object(floors, "_vein_stars", latch), \
                    mock.patch.object(s, "BOMB_EXCESS", 1050), \
                    mock.patch.object(s, "BOMB_EXCESS_RANGE", 100), \
                    mock.patch.object(ps, "current", return_value=mode), \
                    mock.patch.object(econ, "exp_gain_ready", return_value=True), \
                    mock.patch.object(floors, "bot_log", lambda m: logs.append(m), create=True):
                cfg = bs.config_belief().value
                self.assertIs(cfg["vein_yield"], expected)
                self.assertIs(floors._vein_stars, latch)
        self.assertEqual(logs, [])
        # The live path still latches and logs.
        with mock.patch.object(floors, "_last_vein", 1200), \
                mock.patch.object(floors, "_vein_stars", False), \
                mock.patch.object(s, "BOMB_EXCESS", 1050), \
                mock.patch.object(s, "BOMB_EXCESS_RANGE", 100), \
                mock.patch.object(ps, "current", return_value=mode), \
                mock.patch.object(floors, "bot_log", lambda m: logs.append(m), create=True):
            # owner 2026-12-16: vein_yield is retired (always False) and moves no latch
            self.assertFalse(floors.vein_yield())
            self.assertFalse(floors._vein_stars)
        self.assertEqual(logs, [])


if __name__ == "__main__":
    unittest.main()
