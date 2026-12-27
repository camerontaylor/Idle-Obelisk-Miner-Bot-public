"""PLENTY_FIRST (owner 2026-12-13: "Repriorioritise bop over veinmorpher.
Make simple way to switch."): on deep runs the Bomb of Plenty goes before the
Veinmorpher at each stock level, and the Veinmorpher's own rows (star floor
preference, vein spending) give way while Plenty can fire."""
import unittest

from config import registry, strategies
from features import bomb_policy as bp
from features.policy import strategy as ps
from tests.test_policy_autofire import make, run, prestige


def no_delve():
    return ps.Strategy(activities=frozenset({"vein_spend"}),
                       bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, park=(),
                                      exp=ps.Exp(after_exp_gain=24, from_floor=44, excess_from_floor=38)))


class OrderTest(unittest.TestCase):
    def test_plenty_moves_before_the_veinmorpher_at_each_level(self):
        order = bp.deep_order(strategies.DEEP_BOMB_ORDER, "plenty", exp=False, plenty_first=True)
        self.assertEqual(order, (("plenty", "excess"), ("veinmorph", "excess"), ("destruct", None),
                                 ("plenty", "available"), ("veinmorph", "available")))
        # off: unchanged (the Veinmorpher first)
        self.assertEqual(bp.deep_order(strategies.DEEP_BOMB_ORDER, "plenty", exp=False)[0],
                         ("veinmorph", "excess"))
        # with the Transmuter ranked first it keeps its place; only Plenty passes the Veinmorpher
        order = bp.deep_order(strategies.DEEP_BOMB_ORDER, "transmuter+plenty", exp=False,
                              plenty_first=True)
        self.assertEqual(order[:3], (("transmuter", "excess"), ("plenty", "excess"),
                                     ("veinmorph", "excess")))

    def test_an_order_without_plenty_is_unchanged(self):
        order = (("veinmorph", None), ("destruct", None))
        self.assertEqual(bp.plenty_before_vein(order), order)

    def test_the_setting_is_live_and_off_by_default(self):
        self.assertIn("PLENTY_FIRST", registry.LIVE_KEYS)
        setting = next(x for x in registry.SETTINGS if x.key == "PLENTY_FIRST")
        self.assertEqual((setting.default, setting.choices), ("off", ("off", "on")))
        self.assertIn("PLENTY_FIRST", registry.QUICK_KEYS)          # the dashboard Home card


class TableTest(unittest.TestCase):
    CFG = {"excess": 2000, "excess_range": 100, "deep_resource_bombs": "plenty"}

    def test_both_in_excess(self):
        b = make(floor=30, applied="veinmorph", veinmorph=2437, plenty=3602, transmuter=54, cfg=self.CFG)
        self.assertEqual(run(b, no_delve())[0], "veinmorph")
        b = make(floor=30, applied="veinmorph", veinmorph=2437, plenty=3602, transmuter=54,
                 cfg={**self.CFG, "plenty_first": True})
        self.assertEqual(run(b, no_delve())[0], "plenty")

    def test_the_star_vein_row_gives_way_to_available_plenty(self):
        cfg = {**self.CFG, "star_prefer": [[1, 8], [45, 50]]}
        b = make(floor=46, applied="plenty", veinmorph=1867, plenty=600, cfg=cfg)
        self.assertEqual(run(b, no_delve())[0], "veinmorph")
        b = make(floor=46, applied="plenty", veinmorph=1867, plenty=600, cfg={**cfg, "plenty_first": True})
        self.assertEqual(run(b, no_delve())[0], "plenty")
        # Plenty empty: the Veinmorpher's row still answers
        b = make(floor=46, applied="plenty", veinmorph=1867, plenty=0, cfg={**cfg, "plenty_first": True})
        self.assertEqual(run(b, no_delve())[0], "veinmorph")

    def test_an_excess_veinmorpher_still_beats_merely_available_plenty(self):
        b = make(floor=30, applied="veinmorph", veinmorph=2437, plenty=600,
                 cfg={**self.CFG, "plenty_first": True})
        self.assertEqual(run(b, no_delve())[0], "veinmorph")

    def test_presets_without_a_plenty_entry_keep_their_order(self):
        """Review P2s (PR #33): platinize (generic `resource` rows, no Plenty
        entry) is unchanged by the switch. The farm preset went (PR 1 of
        docs/COMBO_ROWS_PLAN.md)."""
        cfg = {**self.CFG, "star_prefer": [[1, 8], [45, 50]]}
        for name in ("platinize",):
            order = strategies.bomb_entries(strategies.preset(name)["bombs.order"])
            record = ps.Strategy(activities=frozenset({"vein_spend"}),
                                 bombs=ps.Bombs(order=order, park=(), exp=ps.Exp()))
            on = make(floor=46, applied="plenty", veinmorph=1867, plenty=600,
                      cfg={**cfg, "plenty_first": True})
            off = make(floor=46, applied="plenty", veinmorph=1867, plenty=600, cfg=cfg)
            self.assertEqual(run(on, record)[0], run(off, record)[0], name)

    def test_prestige_runs_are_unchanged(self):
        b = make(floor=30, applied="veinmorph", veinmorph=2437, plenty=3602,
                 cfg={**self.CFG, "plenty_first": True})
        b_off = make(floor=30, applied="veinmorph", veinmorph=2437, plenty=3602, cfg=self.CFG)
        self.assertEqual(run(b, prestige())[0], run(b_off, prestige())[0])


class VeinSpendTest(unittest.TestCase):
    def claim(self, plenty, plenty_first):
        from tests import test_policy_activities as tpa
        b = tpa.make(floor=62, star_floors=(55, 59), veinmorph=2600, plenty=plenty,
                     cfg={"vein_excess": True, "star_max_floor": 60, "plenty_first": plenty_first})
        return tpa.called("vein_spend", b)

    def test_an_order_without_plenty_keeps_the_move(self):
        from tests import test_policy_activities as tpa
        b = tpa.make(floor=62, star_floors=(55, 59), veinmorph=2600, plenty=600,
                     cfg={"vein_excess": True, "star_max_floor": 60, "plenty_first": True})
        record = ps.Strategy(activities=frozenset({"vein_spend"}),
                             bombs=ps.Bombs(order=(("veinmorph", None), ("resource", "excess"))))
        b["strategy"] = tpa.belief(record.as_dict())
        self.assertIsNotNone(tpa.called("vein_spend", b))

    def test_no_move_for_the_veins_while_plenty_can_fire(self):
        # floor 62 is past the destruct floor: only Plenty in excess fires there
        self.assertIsNotNone(self.claim(3000, False))
        self.assertIsNone(self.claim(3000, True))
        self.assertIsNotNone(self.claim(600, True))        # available only: cannot fire here (review P3)
        self.assertIsNotNone(self.claim(0, True))          # Plenty empty: the move stays


class LegacyParityTest(unittest.TestCase):
    """Coordinator 2026-12-13: the legacy reverse shadow must know the switch,
    or every deep tick where Plenty wins is a false "differs" in the journal
    (`tools/arbiter_journal.py --ready`). Same situations through the table
    and the legacy chain, switch on and off."""

    CASES = (
        # name, floor, prefer, plenty, vein
        ("both in excess", 41, None, 3600, 2400),
        ("plenty available, vein below excess in the star preference", 46, [[1, 8], [45, 50]], 600, 1867),
        ("plenty available, vein in excess", 41, None, 600, 2400),
        ("plenty empty, vein in the star preference", 46, [[1, 8], [45, 50]], 0, 1867),
        # live 2026-12-13 20:59: the destruct floor, both in excess; the table's
        # vein-spend claim still fired before the fix
        ("destruct floor, both in excess", 60, None, 3629, 3532),
    )

    def legacy(self, floor, prefer, plenty, vein, on):
        from features.policy import legacy_autofire as legacy
        from tests.test_legacy_autofire import deep as legacy_deep
        o = legacy.Obs(floor=floor, exact=floor, exp=0, exp_mem=0, applied="plenty",
                       early={"plenty": plenty, "transmuter": 0}, vein=vein, destruct={},
                       world1_done=True, hunting=False, tiers=None, resource_min=None,
                       ex=2000, ex_range=100, strategy=legacy_deep(), deep_choice="plenty",
                       prefer=prefer, star_cap=60, plenty_first=on)
        return legacy.decide(o)[0]

    def table(self, floor, prefer, plenty, vein, on):
        cfg = {"excess": 2000, "excess_range": 100, "start": 100, "deep_resource_bombs": "plenty",
               "star_prefer": prefer, "star_max_floor": 60, "plenty_first": on}
        b = make(floor=floor, applied="plenty", veinmorph=vein, plenty=plenty, cfg=cfg)
        return run(b, no_delve())[0]

    def test_same_pick_on_both_sides(self):
        for name, floor, prefer, plenty, vein in self.CASES:
            for on in (False, True):
                with self.subTest(name, on=on):
                    self.assertEqual(self.legacy(floor, prefer, plenty, vein, on),
                                     self.table(floor, prefer, plenty, vein, on))

    def test_eligibility_and_unread_counts(self):
        """Review P3s (PR #35): the shadow's step-aside follows the table's
        resource eligibility and keeps an applied Plenty whose count is unread."""
        from features.policy import legacy_autofire as legacy
        from tests.test_legacy_autofire import deep as legacy_deep
        base = dict(floor=46, exact=46, exp=0, exp_mem=0, applied="plenty",
                    early={"plenty": 600, "transmuter": 0}, vein=1867, destruct={},
                    world1_done=True, hunting=False, tiers=None, resource_min=None,
                    ex=2000, ex_range=100, strategy=legacy_deep(), deep_choice="plenty",
                    prefer=[[1, 8], [45, 50]], star_cap=60, plenty_first=True)
        self.assertTrue(legacy._plenty_wins(legacy.Obs(**base)))
        self.assertFalse(legacy._plenty_wins(legacy.Obs(**{**base, "resource_bombs": False})))
        self.assertFalse(legacy._plenty_wins(legacy.Obs(**{**base, "exact": None})))
        # owner 2026-12-27: no saving blocks any more (bomb_policy.target_banks_charges),
        # so the armed case answers exactly as the unarmed one does
        self.assertTrue(legacy._plenty_wins(legacy.Obs(**{**base, "saving": "target Y armed"})))
        self.assertTrue(legacy._plenty_wins(legacy.Obs(**{**base, "saving": "saving for Gild"})))
        unread = {**base, "early": {"plenty": None, "transmuter": 0}}
        self.assertTrue(legacy._plenty_wins(legacy.Obs(**unread)))
        self.assertFalse(legacy._plenty_wins(legacy.Obs(**{**unread, "applied": "veinmorph"})))

    def test_resource_bombs_off_keeps_the_old_order(self):
        """CodeRabbit (PR #35): with resource bombs off the table rejects
        Plenty, so the shadow's deep order must not put it first."""
        from features.policy import legacy_autofire as legacy
        from tests.test_legacy_autofire import deep as legacy_deep
        o = legacy.Obs(floor=41, exact=41, exp=0, exp_mem=0, applied="veinmorph",
                       early={"plenty": 3600, "transmuter": 0}, vein=2400, destruct={},
                       world1_done=True, hunting=False, tiers=None, resource_min=None,
                       ex=2000, ex_range=100, strategy=legacy_deep(), deep_choice="plenty",
                       star_cap=60, plenty_first=True, resource_bombs=False)
        self.assertEqual(legacy.decide(o)[0], "veinmorph")
        self.assertEqual(legacy._deep_value(o, 41)[0], "veinmorph")

    def test_no_vein_spend_claim_while_plenty_can_fire(self):
        """The table's own claim (facts._claims), not only the activity: a
        vein-spend claim also moves the miner to a vein floor."""
        from features.policy import facts
        from tests.test_policy_autofire import NOW
        cfg = {"excess": 2000, "excess_range": 100, "deep_resource_bombs": "plenty",
               "star_max_floor": 60}
        for on, want in ((False, "vein_spend"), (True, None)):
            b = make(floor=60, applied="veinmorph", veinmorph=3532, plenty=3629,
                     cfg={**cfg, "plenty_first": on})
            claims = facts.build(b, no_delve(), now=NOW).claims
            self.assertEqual("vein_spend" in claims, want is not None, on)

    def test_plenty_in_excess_counts_past_the_destruct_floor(self):
        """Excess rows fire on any floor; only the available rows stop at the
        destruct floor, so `_plenty_first` asks both."""
        from features.policy import autofire, facts
        from tests.test_policy_autofire import NOW
        b = make(floor=60, applied="veinmorph", veinmorph=3532, plenty=3629,
                 cfg={"excess": 2000, "excess_range": 100, "deep_resource_bombs": "plenty",
                      "plenty_first": True})
        self.assertTrue(autofire._plenty_first(facts.build(b, no_delve(), now=NOW)))

    def test_available_plenty_past_the_destruct_floor_keeps_the_claim(self):
        """Review P3 (PR #36): Plenty merely available cannot fire at or past
        the destruct floor, so the excess Veinmorpher still claims its move."""
        from features.policy import facts
        from tests.test_policy_autofire import NOW
        cfg = {"excess": 2000, "excess_range": 100, "deep_resource_bombs": "plenty",
               "star_max_floor": 60, "plenty_first": True, "destruct_floor": 60}
        b = make(floor=60, applied="veinmorph", veinmorph=3532, plenty=600, cfg=cfg)
        self.assertIn("vein_spend", facts.build(b, no_delve(), now=NOW).claims)
        b = make(floor=41, applied="veinmorph", veinmorph=3532, plenty=600, cfg=cfg)
        self.assertNotIn("vein_spend", facts.build(b, no_delve(), now=NOW).claims)

    def test_the_claim_follows_the_tables_resource_eligibility(self):
        """CodeRabbit (PR #36): resource bombs off keeps the claim; past the
        destruct floor, mine holds let available Plenty fire.

        Owner 2026-12-27: an armed target no longer keeps the claim. It used to
        make Plenty ineligible, which re-enabled the Veinmorpher's detour; now
        the armed case steps aside exactly as the unarmed one does, so while a
        target is armed and Plenty can fire the miner no longer moves to vein
        floors (the documented PLENTY_FIRST step-aside, owner 2026-12-13,
        reaching the armed case too)."""
        from features.policy import facts
        from tests.test_policy_autofire import NOW
        cfg = {"excess": 2000, "excess_range": 100, "deep_resource_bombs": "plenty",
               "star_max_floor": 60, "plenty_first": True, "destruct_floor": 60}

        def claims(floor, plenty, **extra):
            b = make(floor=floor, applied="veinmorph", veinmorph=3532, plenty=plenty,
                     cfg={**cfg, **extra.pop("cfg", {})})
            for k, v in extra.items():
                b[k] = b["floor"].__class__(v, "test", NOW, True)
            return facts.build(b, no_delve(), now=NOW).claims
        self.assertNotIn("vein_spend", claims(41, 3629))
        self.assertIn("vein_spend", claims(41, 3629, cfg={"resource_bombs": False}))
        self.assertEqual(claims(41, 3629, saving="target Gild armed"),
                         claims(41, 3629))          # armed == unarmed since 2026-12-27
        self.assertNotIn("vein_spend", claims(41, 3629, saving="target Gild armed"))
        self.assertIn("vein_spend", claims(62, 600))
        self.assertNotIn("vein_spend", claims(62, 600, cfg={"mine_holds": True, "mine_holds_bomb_min": 300}))
        self.assertIn("vein_spend", claims(62, 200, cfg={"mine_holds": True, "mine_holds_bomb_min": 300}))

    def test_the_live_floor_60_case_picks_plenty(self):
        self.assertEqual(self.table(60, None, 3629, 3532, True), "plenty")
        self.assertEqual(self.legacy(60, None, 3629, 3532, True), "plenty")

    def test_the_switch_changes_the_live_case_on_both_sides(self):
        self.assertEqual(self.legacy(41, None, 3600, 2400, False), "veinmorph")
        self.assertEqual(self.legacy(41, None, 3600, 2400, True), "plenty")

    def test_deep_value_moves_the_veinmorpher_after_plenty(self):
        self.assertEqual(bp.deep_value("plenty", exp=False, plenty_first=True), ("plenty", "veinmorph"))
        self.assertEqual(bp.deep_value("transmuter+plenty", plenty_first=True),
                         ("transmuter", "plenty", "veinmorph", "exp"))
        self.assertEqual(bp.deep_value("plenty+transmuter", exp=False, plenty_first=True),
                         ("plenty", "veinmorph", "transmuter"))
        self.assertEqual(bp.deep_value("plenty"), ("veinmorph", "plenty", "exp"))


class LegacyObsTest(unittest.TestCase):
    def test_ranks_plenty_follows_the_strategy_order(self):
        from features import floors
        self.assertTrue(floors._ranks_plenty(no_delve()))
        deep = ps.Strategy(bombs=ps.Bombs(order=strategies.bomb_entries(
            strategies.preset("deep")["bombs.order"])))
        self.assertTrue(floors._ranks_plenty(deep))
        platinize = ps.Strategy(bombs=ps.Bombs(order=strategies.bomb_entries(
            strategies.preset("platinize")["bombs.order"])))
        self.assertFalse(floors._ranks_plenty(platinize))
        self.assertFalse(floors._ranks_plenty(None))


if __name__ == "__main__":
    unittest.main()
