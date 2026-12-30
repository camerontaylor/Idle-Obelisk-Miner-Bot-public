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


class DecisionVsLiveTest(unittest.TestCase):
    def trace(self, **over):
        return {"chain_table": "running", "chain": "running", "drone_table": "off",
                "toggles": {"cherry": "paused"}, "right": "running", **over}

    def decision(self, **over):
        d = run(make(floor=60, slot="plenty", plenty=500, wf={"auto_prestige": False}))
        for name, value in over.items():
            setattr(d, name, value)
        return d

    def test_agreement_is_silent(self):
        d = self.decision()
        self.assertEqual(floors.decision_vs_live(d, self.trace(), d.mine_holds), [])

    def test_each_control_that_differs_is_named(self):
        d = self.decision(chain="paused", right_toggle="paused", mine_holds=True)
        self.assertEqual(floors.decision_vs_live(d, self.trace(), False),
                         ["Chain live=running decision=paused",
                          "right toggle live=running decision=paused",
                          "mine holds live=False decision=True"])

    def test_nothing_is_compared_without_both_answers(self):
        d = self.decision(chain="paused")
        self.assertEqual(floors.decision_vs_live(None, self.trace(), False), [])
        self.assertEqual(floors.decision_vs_live(d, {"slot": "plenty"}, False), [])    # panel not read
        self.assertEqual(floors.decision_vs_live(d, self.trace(table_error="table error: x"), False), [])
        d.chain_because = "table error: KeyError: 'x'"
        self.assertEqual(floors.decision_vs_live(d, self.trace(), False), [])

    def test_the_journal_carries_the_differences(self):
        d = self.decision()
        diffs, _notes = arbiter.compare(d, {"decision_vs_live": ["Chain live=running decision=paused"]},
                                        "plenty", now=NOW)
        self.assertEqual(diffs, ["Chain live=running decision=paused"])
        self.assertEqual(arbiter.compare(d, {}, "plenty", now=NOW)[0], [])


class DecisionControlsTest(unittest.TestCase):
    """S5b: with FLOOR_CHECK_USES_DECISION the floor check actuates the
    Decision's controls; otherwise, and whenever the Decision cannot be
    trusted for them, its own table answers."""

    def _controls(self, setting=True, decision="default", published=True):
        import types
        import config.settings as s
        if decision == "default":
            decision = types.SimpleNamespace(chain="running", chain_because="strategy row", drone_mode="exp",
                                             drone_because="row 2", toggles={"cherry": "paused"},
                                             right_toggle="paused", mine_holds=True)
        last = None if decision is None else (decision, {})
        with mock.patch.object(s, "FLOOR_CHECK_USES_DECISION", setting, create=True), \
                mock.patch.object(floors.S, "last_decision", last), \
                mock.patch.object(floors.S, "_decision_check", 7), \
                mock.patch.object(floors.S, "_decision_published", 7 if published else 6):
            return floors._decision_controls()

    def test_off_by_default_and_in_the_registry_as_a_live_setting(self):
        from config import registry
        setting = next(x for x in registry.SETTINGS if x.key == "FLOOR_CHECK_USES_DECISION")
        self.assertIs(setting.default, False)
        self.assertIn("FLOOR_CHECK_USES_DECISION", registry.LIVE_KEYS)
        self.assertIsNone(self._controls(setting=False))

    def test_the_decisions_five_answers(self):
        self.assertEqual(self._controls(), ("running", "exp", "row 2", {"cherry": "paused"}, "paused"))

    def test_the_tables_answer_without_a_decision_of_this_check(self):
        self.assertIsNone(self._controls(decision=None))
        self.assertIsNone(self._controls(published=False))          # an earlier check's decision

    def test_a_decision_whose_tables_failed_is_not_used(self):
        import types
        failed = types.SimpleNamespace(chain="paused", chain_because="table error: KeyError: 'x'", drone_mode="off",
                                       drone_because="", toggles=None, right_toggle=None, mine_holds=None)
        self.assertIsNone(self._controls(decision=failed))

    def test_the_toggles_are_a_copy(self):
        import types
        toggles = {"cherry": "paused"}
        decision = types.SimpleNamespace(chain="running", chain_because="", drone_mode="off", drone_because="",
                                         toggles=toggles, right_toggle=None, mine_holds=False)
        got = self._controls(decision=decision)
        got[3]["cherry"] = None                                       # the pause guard edits its own dict
        self.assertEqual(toggles, {"cherry": "paused"})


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
