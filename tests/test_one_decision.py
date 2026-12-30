"""One claim, one decision (docs/SIMPLIFY_PLAN.md S5, first PR).

- `arbiter.decide` settles the activity claim first and decides everything
  else for that claim.
- The decision's Chain, pause mode, toggles, right toggle and mine-hold field
  are the same answers the floor check gives itself (`facts.build` against
  `facts.live`), over a grid of floors, slots, strategies and switches. The
  floor check journals any difference; nothing actuates from the comparison.
- The star step journals the decision it acted on instead of deciding again.
- A decision that could not decide something is counted and shown.

No ADB, no store, no bot.
"""
import itertools
import unittest
from unittest import mock

import config.app_state as state
from features import arbiter, beliefs, floors
from features.beliefs import Belief
from features.policy import chain, drones, facts, mine_holds
from features.policy import strategy as ps
from tests.test_arbiter import NOW, make, run


def strategy(pause_below=0, run_floor=0, default="running", always=False):
    return ps.Strategy(prestige=ps.Prestige(rule="never"),
                       chain=ps.Chain(always_running=always, run_floor=run_floor, default=default),
                       drones=ps.Drones(pause_below_floor=pause_below)).as_dict()


def live_answers(f):
    return {"chain": chain.decide(f)[0], "drone_mode": drones.pause_mode(f)[0],
            "toggles": drones.fixed_toggles(f)[0], "right_toggle": drones.right_toggle(f)[0],
            "mine_holds": mine_holds.allowed(f)}


class ClaimFirstTest(unittest.TestCase):
    def test_the_activity_everywhere_is_the_claim(self):
        b = make(floor=30, exp=500, plenty=500, target_floor=29, target_hold="Triple Contract",
                 wf={"auto_prestige": False, "target_upgrade": True})
        d = run(b)
        self.assertEqual(d.claim["activity"], "target_farm")
        self.assertEqual(d.activity, "target_farm")
        self.assertEqual(d.claims[0], "target_farm")
        self.assertEqual(d.combo["row"], "target_ore")

    def test_the_tables_still_answer_when_the_claim_raises(self):
        b = make(floor=30, plenty=500, wf={"auto_prestige": False})
        with mock.patch.object(arbiter.claims_policy, "claims", side_effect=RuntimeError("boom")):
            d = run(b)
        self.assertEqual(d.claim_error, "RuntimeError: boom")
        self.assertIsNone(d.activity)
        self.assertEqual(d.chain, "running")
        self.assertEqual(d.drone_mode, "off")
        self.assertEqual(d.combo["row"], "other")      # no claim: everything else
        self.assertEqual(d.bomb, "plenty")

    def test_the_claim_is_computed_before_any_table(self):
        order = []
        real_claims, real_chain = arbiter.claims_policy.claims, arbiter.chain.decide
        with mock.patch.object(arbiter.claims_policy, "claims",
                               side_effect=lambda *a: order.append("claim") or real_claims(*a)), \
                mock.patch.object(arbiter.chain, "decide",
                                  side_effect=lambda f: order.append("chain") or real_chain(f)):
            run(make(floor=30, plenty=500, wf={"auto_prestige": False}))
        self.assertEqual(order, ["claim", "chain"])


class DecisionAgainstFloorCheckTest(unittest.TestCase):
    """What the decision answers for the controls is what the floor check
    answers itself from the values it observed."""

    def test_the_grid(self):
        floors_ = (None, 5, 50, 54, 55, 56, 62, 90, 95)
        slots = (None, "off", "plenty", "transmuter", "mega")
        strategies_ = (strategy(), strategy(pause_below=55), strategy(pause_below=62, run_floor=55,
                                                                      default="paused"),
                       strategy(always=True))
        cfgs = ({"mine_holds": False, "mine_holds_min_floor": 90},
                {"mine_holds": True, "mine_holds_min_floor": 90},
                {"mine_holds": True, "mine_holds_min_floor": 55})
        checked = 0
        for floor, exact, slot, record, cfg, paused, auto in itertools.product(
                floors_, (True, False), slots, strategies_, cfgs, (False, True), (False, True)):
            if floor is None and exact:
                continue
            b = make(floor=floor if exact else None, exact=exact, guess=None if exact else floor,
                     slot=slot, paused=paused, cfg=cfg)
            b["strategy"] = Belief(record, "test", None)
            b["auto_floor"] = Belief(auto, "test", None)
            d = run(b)
            # the floor check hands the tables an unknown floor on a guess
            live = facts.live(floor=floor if exact else None, exact=exact, applied=slot, strategy=record,
                              cfg=cfg, paused=paused, away=False, auto_floor=auto)
            got = {name: getattr(d, name) for name in ("chain", "drone_mode", "toggles", "right_toggle",
                                                       "mine_holds")}
            self.assertEqual(got, live_answers(live), (floor, exact, slot, record, cfg, paused, auto))
            checked += 1
        self.assertGreater(checked, 3000)

    def test_auto_floor_is_the_published_claim(self):
        saved = {name: getattr(state, name) for name in
                 ("floor_claim_published", "floor_claim_activity", "floor_claim", "floor_claim_hold")}
        self.addCleanup(lambda: [setattr(state, name, value) for name, value in saved.items()])
        cases = ((False, "climb", {"activity": "climb"}, False, False),     # nothing published yet
                 (True, "climb", {"activity": "climb"}, False, True),      # floor Auto on
                 (True, "delve", {"activity": "delve"}, True, True),       # delve holds, drones run
                 (True, "star_park", {"activity": "star_park"}, True, False),
                 (True, "", None, False, False))
        for published, activity, claim, hold, want in cases:
            state.floor_claim_published, state.floor_claim_activity = published, activity
            state.floor_claim, state.floor_claim_hold = claim, hold
            self.assertIs(beliefs.claim_auto_floor(), want, (published, activity, hold))
            self.assertIs(floors.claim_auto_floor(), want)


class DecisionControlsTest(unittest.TestCase):
    """S5b: the floor check switches the Chain, the toggles and the pause mode
    from the one Decision it makes. Its own table call, the trial setting
    FLOOR_CHECK_USES_DECISION and the comparison between the two are gone."""

    @staticmethod
    def decision(**over):
        import types
        fields = dict(chain="running", chain_because="strategy row", drone_mode="exp", drone_because="row 2",
                      toggles={"cherry": "paused"}, toggles_because="guard 5", right_toggle="paused",
                      right_because="floor 20 below 62", mine_holds=True)
        fields.update(over)
        return types.SimpleNamespace(**fields)

    def test_the_decisions_five_answers(self):
        self.assertEqual(floors._decision_controls(self.decision()),
                         ("running", "exp", "row 2", {"cherry": "paused"}, "paused"))

    def test_no_decision_and_a_decision_whose_tables_failed_give_none(self):
        self.assertIsNone(floors._decision_controls(None))
        failed = self.decision(chain_because="table error: KeyError: 'x'", toggles=None)
        self.assertIsNone(floors._decision_controls(failed))

    def test_the_toggles_are_a_copy(self):
        toggles = {"cherry": "paused"}
        got = floors._decision_controls(self.decision(toggles=toggles))
        got[3]["cherry"] = None                                       # the pause guard edits its own dict
        self.assertEqual(toggles, {"cherry": "paused"})

    def test_the_trial_setting_and_the_comparison_are_gone(self):
        from config import registry, settings_migration
        self.assertFalse(any(x.key == "FLOOR_CHECK_USES_DECISION" for x in registry.SETTINGS))
        self.assertNotIn("FLOOR_CHECK_USES_DECISION", registry.LIVE_KEYS)
        self.assertIn(("operation", "FLOOR_CHECK_USES_DECISION"), settings_migration.RETIRED)
        for gone in ("decision_vs_live", "CONTROLS", "_table_cfg"):
            self.assertFalse(hasattr(floors, gone), gone)


class StarStepJournalTest(unittest.TestCase):
    def test_the_given_decision_is_journaled_without_deciding_again(self):
        b = make(floor=30, plenty=500, wf={"auto_prestige": False})
        d = run(b)
        with mock.patch.object(arbiter, "decide", side_effect=AssertionError("decided again")), \
                mock.patch.object(arbiter, "write_journal", return_value=True) as write:
            record = arbiter.shadow_star(b, "claimed", now=NOW, decision=d)
        self.assertEqual(record["stage"], "star_floor")
        self.assertEqual(record["decision"]["claim"], d.claim)
        write.assert_called_once()

    def test_a_step_without_a_decision_still_journals_one(self):
        b = make(floor=30, plenty=500, wf={"auto_prestige": False})
        with mock.patch.object(arbiter, "write_journal", return_value=True):
            record = arbiter.shadow_star(b, "error: RuntimeError", now=NOW)
        self.assertEqual(record["decision"]["activity"], "climb")


class ErrorsCountedTest(unittest.TestCase):
    def setUp(self):
        saved = state.policy_errors
        state.policy_errors = {}
        self.addCleanup(setattr, state, "policy_errors", saved)

    def test_a_clean_decision_counts_nothing(self):
        d = run(make(floor=30, plenty=500, wf={"auto_prestige": False}))
        self.assertEqual(arbiter.note_errors(d, "exp_autofire", NOW), {})
        self.assertEqual(state.policy_errors, {})
        # a forced bomb has no row and that is no error
        b = make(floor=30, plenty=500, rows=None, wf={"auto_prestige": False})
        b["forced"] = Belief("transmuter", "test", NOW, True)
        self.assertEqual(arbiter.decision_errors(run(b)), {})

    def test_each_kind_is_counted_and_a_new_message_is_logged_once(self):
        lines = []
        no_rows = run(make(floor=30, plenty=500, rows=None, wf={"auto_prestige": False}))
        for _ in range(3):
            arbiter.note_errors(no_rows, "exp_autofire", NOW, lines.append)
        self.assertEqual(state.policy_errors["rows"]["count"], 3)
        self.assertEqual(len(lines), 1)
        self.assertIn("decision error (rows, exp_autofire)", lines[0])
        with mock.patch.object(arbiter.chain, "decide", side_effect=KeyError("x")):
            broken = run(make(floor=30, plenty=500, wf={"auto_prestige": False}))
        found = arbiter.note_errors(broken, "star_floor", NOW + 1, lines.append)
        self.assertEqual(set(found), {"tables", "rows"})      # no table facts, so no row either
        self.assertEqual(state.policy_errors["tables"]["count"], 1)
        self.assertEqual(state.policy_errors["rows"]["count"], 4)
        self.assertEqual(len(lines), 3)                       # the tables, and the rows' new message

    def test_the_why_card_gets_the_counts(self):
        arbiter.note_errors(run(make(floor=30, rows=None, wf={"auto_prestige": False})), "exp_autofire", NOW)
        with mock.patch.object(arbiter, "_latest", None), \
                mock.patch.object(beliefs, "snapshot", return_value=make(floor=30, plenty=500)):
            out = arbiter.latest(NOW)
        self.assertEqual(out["policy_errors"]["rows"]["count"], 1)
        out["policy_errors"]["rows"]["count"] = 99            # a copy
        self.assertEqual(state.policy_errors["rows"]["count"], 1)


if __name__ == "__main__":
    unittest.main()
