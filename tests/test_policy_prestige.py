"""The prestige table (features/policy/prestige.py, phase 5) and the shadow
the `prestige_check` step keeps beside its own decision.

Cases: the never rule over every input (the safety suite holds the case
itself, `test_prestige_safety` case 18; the store-arming review took 13-16),
the level and XP rules against the live check on the same inputs, the target
and hold rows, and the prestige gate NOT delegating here (phase 5b stays
INCOMPLETE).
"""
import itertools
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import config.app_state as state
import config.settings as s
from config import strategies
from features import floors, prestige_gate, prestige_hold, run_tracker, workflows
from features.policy import prestige, strategy

# A literal tuple on purpose (like safety case 12): a new prestiging preset
# needs an explicit test change.
PRESTIGING = ("prestige", "pets", "happybot")
REAL_SHADOW = workflows._prestige_shadow
REAL_STEP_HOLD = workflows._prestige_hold
REAL_WOULD_HOLD = prestige_hold.would_hold
SHADOW_HEARTBEAT_S = workflows.SHADOW_HEARTBEAT_S

_TMP = tempfile.TemporaryDirectory(prefix="policy-prestige-")


def setUpModule():
    p = mock.patch.object(strategy, "BASE_DIR", _TMP.name)
    p.start()
    strategy._invalidate_store()
    mock.patch.object(strategy, "_fallback_section", None).start()


def tearDownModule():
    mock.patch.stopall()
    _TMP.cleanup()


def grid():
    """The level, run time, stall, Exp stock and target-hold grid of case 13."""
    for best, run, stall, exp, held in itertools.product(
            (0, 50, 159, 160, 185, 200),
            (None, 0.0, 599.0, 600.0, 7200.0),
            (None, 0.0, 119.0, 1799.0, 1800.0, 3600.0),
            (None, 0, 59, 60, 900),
            ("", "Jungle")):
        yield prestige.Beliefs(target_hold=held, best_level=best, run_s=run, stall_s=stall,
                               exp_stock=exp, now=1_000_000.0, min_run_s=600.0,
                               max_stall_s=1800.0)


class NeverRuleTest(unittest.TestCase):
    def test_the_never_rule_ignores_every_input(self):
        checked = 0
        for name in strategies.PRESET_NAMES:
            record = strategy._record({"active": name, "overrides": {}})
            if record.prestige.rule != "never":
                self.assertIn(name, PRESTIGING)
                continue
            for beliefs in grid():
                result, why = prestige.decide(beliefs, record)
                self.assertEqual(result, prestige.NEVER, (name, beliefs))
                self.assertIn("never", why)
                checked += 1
        self.assertGreater(checked, 0)

    def test_an_unknown_rule_is_never_too(self):
        record = strategy.Strategy(prestige=strategy.Prestige(rule="sometimes"))
        for beliefs in itertools.islice(grid(), 50):
            self.assertEqual(prestige.decide(beliefs, record)[0], prestige.NEVER)


class _CheckPatches(unittest.TestCase):
    """The live check with game I/O and the hold mocked, no shadow side effects."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="policy-prestige-check-"))
        self.addCleanup(__import__("shutil").rmtree, str(self.root), True)
        for p in (mock.patch.object(strategy, "BASE_DIR", self.root),
                  mock.patch.object(strategy, "_fallback_section", None),
                  mock.patch.object(state, "workflows", {"auto_prestige": {"enabled": True}}),
                  mock.patch.object(s, "PRESTIGE_TARGET_LEVEL", 160, create=True),
                  mock.patch.object(s, "PRESTIGE_MAX_LEVEL", 185, create=True),
                  mock.patch.object(workflows, "_log_step", lambda *a, **k: None),
                  mock.patch.object(workflows, "_note_hit", lambda *a, **k: None),
                  mock.patch.object(workflows, "_saved_target_enabled", lambda: ""),
                  mock.patch.object(workflows, "_prestige_shadow", lambda *a, **k: None),
                  mock.patch.object(workflows, "_prestige_hold",
                                    lambda due, why, wf, hard=False: (due, why)),
                  mock.patch.object(prestige_hold, "would_hold",
                                    lambda now, hard=False, **k: (False, ""))):
            p.start()
            self.addCleanup(p.stop)
        strategy._invalidate_store()
        self.addCleanup(strategy._invalidate_store)

    def live_and_table(self, step, snap, exp=None, predict=None, stall=None):
        """The live check's answer and the table's, on the same patches."""
        workflows._last_click_template_missed = False
        patches = [mock.patch.object(run_tracker, "snapshot", return_value=snap)]
        if exp is not None:
            patches.append(mock.patch.object(workflows, "_exp_stock", return_value=exp))
        if predict is not None:
            patches.append(mock.patch.object(run_tracker, "predict_due", return_value=predict))
        if stall is not None:
            patches.append(mock.patch.object(run_tracker, "prestige_due", return_value=stall))
        for p in patches:
            p.start()
        try:
            beliefs = prestige.gather(step, target_hold="", exp_stock_value=exp, now=1_000_000.0)
            workflows._step_prestige_check(step, {})
            got, why = prestige.decide(beliefs, strategy.current())
            want = not workflows._last_click_template_missed
        finally:
            for p in patches:
                p.stop()
        return want, got, why


class LevelRuleParityTest(_CheckPatches):
    def test_the_level_rule_agrees_with_the_live_check(self):
        step = {"type": "prestige_check", "rule": "xp", "min_run_s": 600, "max_stall_s": 1800}
        self.assertEqual(strategy.current().prestige.rule, "level")
        for best, run, stall, exp in itertools.product(
                (159, 160, 170, 185, 200), (500.0, 600.0), (100.0, 1800.0), (None, 10, 900)):
            snap = {"best_level": best, "run_s": run, "stall_s": stall}
            want, got, why = self.live_and_table(step, snap, exp=exp)
            self.assertEqual(got == prestige.DUE, want, (best, run, stall, exp, got, why))


class XpRuleParityTest(_CheckPatches):
    def test_the_xp_rule_agrees_with_the_live_check(self):
        with mock.patch.object(s, "PRESTIGE_TARGET_LEVEL", 0, create=True):
            self.assertEqual(strategy.current().prestige.rule, "xp")
            step = {"type": "prestige_check", "rule": "xp", "min_run_s": 600, "max_stall_s": 1800}
            for predict, stall, snap_stall in itertools.product(
                    ((False, "XP predictor: not due"), (None, "XP predictor: no rate"),
                     (True, "XP predictor: due")),
                    ((False, "stall: not due"), (True, "stall: due")),
                    (100.0, 1800.0)):
                snap = {"best_level": 150, "run_s": 4000.0, "stall_s": snap_stall}
                want, got, why = self.live_and_table(step, snap, predict=predict, stall=stall)
                self.assertEqual(got == prestige.DUE, want,
                                 (predict, stall, snap_stall, got, why))


class RowsTest(unittest.TestCase):
    def level_record(self):
        return strategy.Strategy(prestige=strategy.Prestige(
            rule="level", at_level=160, latest_level=185, source="test"))

    def test_a_target_holds_the_prestige(self):
        for rule in ("level", "xp"):
            record = strategy.Strategy(prestige=strategy.Prestige(rule=rule, at_level=160))
            result, why = prestige.decide(prestige.Beliefs(target_hold="Jungle"), record)
            self.assertEqual(result, prestige.WAIT)
            self.assertIn("Jungle", why)

    def test_the_holds_wait_and_the_max_level_wins(self):
        record = self.level_record()
        due = prestige.Beliefs(best_level=160, run_s=600.0, stall_s=10.0, exp_stock=10, now=1000.0)
        with mock.patch.object(prestige_hold, "would_hold", return_value=(True, "held: star buff")) as hold:
            result, why = prestige.decide(due, record)
        self.assertEqual(result, prestige.WAIT)
        self.assertIn("star buff", why)
        self.assertFalse(hold.call_args.kwargs.get("hard", False))
        with mock.patch.object(prestige_hold, "would_hold", return_value=(False, "")) as hold:
            result, _why = prestige.decide(prestige.Beliefs(best_level=185, run_s=600.0, stall_s=10.0,
                                                            exp_stock=900, now=1000.0), record)
        self.assertEqual(result, prestige.DUE)
        self.assertTrue(hold.call_args.kwargs.get("hard"))

    def test_the_exp_buffer_and_the_stall_safety_net(self):
        record = self.level_record()
        below = prestige.Beliefs(best_level=170, run_s=600.0, stall_s=10.0, exp_stock=900, now=1000.0)
        with mock.patch.object(prestige_hold, "would_hold", return_value=(False, "")):
            self.assertEqual(prestige.decide(below, record)[0], prestige.WAIT)
            self.assertEqual(prestige.decide(prestige.Beliefs(best_level=170, run_s=600.0, stall_s=10.0,
                                                              exp_stock=10, now=1000.0), record)[0],
                             prestige.DUE)
            stalled = prestige.Beliefs(best_level=100, run_s=600.0, stall_s=1800.0,
                                       exp_stock=900, now=1000.0)
            self.assertEqual(prestige.decide(stalled, record)[0], prestige.DUE)

    def test_an_untracked_run_never_prestiges_by_itself(self):
        record = strategy.Strategy(prestige=strategy.Prestige(rule="level", at_level=1))
        with mock.patch.object(prestige_hold, "would_hold", return_value=(False, "")):
            result, _why = prestige.decide(prestige.Beliefs(best_level=0, run_s=None, stall_s=None,
                                                            now=1000.0), record)
        self.assertEqual(result, prestige.WAIT)


class GateNotDelegatedTest(unittest.TestCase):
    """Phase 5 must not finish phase 5b: the gate still reads the strategy rule."""

    def test_the_gate_ignores_the_table(self):
        levelled = strategy.Strategy(prestige=strategy.Prestige(rule="level", at_level=160))
        with mock.patch.object(strategy, "current", return_value=levelled), \
                mock.patch.object(prestige, "decide", return_value=(prestige.NEVER, "table")):
            self.assertTrue(prestige_gate.prestige_allowed()[0])
        with mock.patch.object(strategy, "current", return_value=strategy.Strategy()), \
                mock.patch.object(prestige, "decide", return_value=(prestige.DUE, "table")):
            self.assertFalse(prestige_gate.prestige_allowed()[0])


class ShadowStepTest(_CheckPatches):
    def setUp(self):
        super().setUp()
        workflows.reset_prestige_shadow_for_tests()
        self.addCleanup(workflows.reset_prestige_shadow_for_tests)
        self.logs, self.records = [], []
        for p in (mock.patch.object(workflows, "_prestige_shadow", REAL_SHADOW),
                  mock.patch.object(workflows, "bot_log", lambda msg, *a, **k: self.logs.append(msg)),
                  mock.patch.object(workflows, "_log_step",
                                    lambda msg, wf=None: self.logs.append(msg)),
                  mock.patch.object(run_tracker, "predict_due",
                                    return_value=(False, "XP predictor: not due")),
                  mock.patch.object(run_tracker, "prestige_due", return_value=(False, "stall: not due"))):
            p.start()
            self.addCleanup(p.stop)

    def test_the_step_keeps_its_answer_and_the_shadow_logs_the_other(self):
        from features import arbiter
        with mock.patch.object(prestige, "decide", return_value=(prestige.DUE, "table says due")), \
                mock.patch.object(arbiter, "write_journal", lambda rec: self.records.append(rec)):
            workflows._last_click_template_missed = False
            self.assertTrue(workflows._step_prestige_check(
                {"type": "prestige_check", "rule": "xp"}, {}))
        self.assertTrue(workflows._last_click_template_missed)   # the check's answer
        self.assertTrue(any(m.startswith("[PRESTIGE] shadow: due (table says due); check: not due")
                            for m in self.logs), self.logs)
        self.assertEqual(len(self.records), 1)
        rec = self.records[0]
        self.assertEqual((rec["stage"], rec["mode"], rec["table"], rec["check"], rec["agrees"]),
                         ("prestige", "shadow", "due", "not due", False))

    def test_shadow_failure_never_changes_the_step(self):
        with mock.patch.object(prestige, "gather", side_effect=RuntimeError("boom")):
            workflows._last_click_template_missed = False
            self.assertTrue(workflows._step_prestige_check(
                {"type": "prestige_check", "rule": "xp"}, {}))
        self.assertTrue(workflows._last_click_template_missed)
        self.assertTrue(any("shadow) failed" in m for m in self.logs), self.logs)

    def test_the_shadow_never_captures_for_the_hold(self):
        """Review P3: no screen read from the shadow. Without a fresh star
        stream frame the hold answer is unknown, and the live default still
        captures (only the shadow passes capture=False)."""
        record = strategy.Strategy(prestige=strategy.Prestige(
            rule="level", at_level=160, latest_level=185, source="test"))
        beliefs = prestige.Beliefs(best_level=160, run_s=600.0, stall_s=10.0,
                                   exp_stock=10, now=1000.0)
        with mock.patch.object(floors, "buff_frame_fresh", return_value=False), \
                mock.patch.object(run_tracker, "latest_xp", return_value=None), \
                mock.patch.object(prestige_hold, "would_hold", REAL_WOULD_HOLD), \
                mock.patch("core.screen_cache.get_screen") as screen:
            result, why = prestige.decide(beliefs, record)
        screen.assert_not_called()
        self.assertEqual(result, prestige.DUE)
        self.assertIn(prestige_hold.NO_CAPTURE, why)
        with mock.patch.object(floors, "buff_frame_fresh", return_value=False), \
                mock.patch.object(run_tracker, "latest_xp", return_value=None), \
                mock.patch.object(prestige_hold, "would_hold", REAL_WOULD_HOLD), \
                mock.patch("core.screen_cache.get_screen",
                           return_value=(None, 0, 0)) as live_screen:
            hold, text = prestige_hold.would_hold(1000.0)
        live_screen.assert_called_once()
        self.assertFalse(hold)
        self.assertIn("capture failed", text)

    def test_the_shadow_reuses_the_live_xp_hold(self):
        """Review P3: with no fresh star stream frame the live check still
        knows the XP bar is past the hold fraction. The shadow must reach the
        same answer from the reasons the live check just used, so the 5b
        comparison records agreement rather than a false disagreement, and it
        still reads no screen of its own."""
        from features import arbiter
        record = strategy.Strategy(prestige=strategy.Prestige(
            rule="level", at_level=160, latest_level=185, source="test"))
        captures, records = [], []

        def capture(*_a, **_k):
            captures.append(1)
            return None, 0, 0              # a failed capture: buffs unknown

        with mock.patch.object(workflows, "_prestige_hold", REAL_STEP_HOLD), \
                mock.patch.object(prestige_hold, "would_hold", REAL_WOULD_HOLD), \
                mock.patch.object(prestige_hold, "xp_reason",
                                  return_value="XP bar 60% to level 161"), \
                mock.patch.object(floors, "buff_frame_fresh", return_value=False), \
                mock.patch.object(strategy, "current", return_value=record), \
                mock.patch.object(run_tracker, "snapshot",
                                  return_value={"best_level": 160, "run_s": 900.0, "stall_s": 10.0}), \
                mock.patch.object(run_tracker, "prestige_due", return_value=(True, "stall: due")), \
                mock.patch.object(workflows, "_exp_stock", return_value=10), \
                mock.patch.object(arbiter, "write_journal", lambda rec: records.append(rec)), \
                mock.patch("core.screen_cache.get_screen", side_effect=capture):
            prestige_hold.reset()
            self.addCleanup(prestige_hold.reset)
            workflows._last_click_template_missed = False
            self.assertTrue(workflows._step_prestige_check(
                {"type": "prestige_check", "rule": "level", "min_run_s": 600,
                 "max_stall_s": 1800}, {}))
        self.assertTrue(workflows._last_click_template_missed)   # the live check held
        self.assertEqual(len(captures), 1, captures)             # one read, the live check's
        self.assertTrue(any(m.startswith("[PRESTIGE] shadow: wait") and "held: XP bar 60% to level 161" in m
                            for m in self.logs), self.logs)
        self.assertFalse(any("shadow: due" in m for m in self.logs), self.logs)
        self.assertEqual(len(records), 1)
        self.assertEqual((records[0]["table"], records[0]["check"], records[0]["agrees"]),
                         ("wait", "not due", True))


class ShadowCadenceTest(_CheckPatches):
    """Review P3: one record when the answer changes, not one per 60 s check,
    plus a 30 min heartbeat; a disagreement is a change and logs at once."""

    def setUp(self):
        super().setUp()
        workflows.reset_prestige_shadow_for_tests()
        self.addCleanup(workflows.reset_prestige_shadow_for_tests)
        self.logs, self.records, self.now = [], [], 1000.0
        self.answer = (prestige.WAIT, "target level 160 (test): level 0")
        real_gather = prestige.gather
        for p in (mock.patch.object(workflows, "_prestige_shadow", REAL_SHADOW),
                  mock.patch.object(workflows, "bot_log", lambda msg, *a, **k: self.logs.append(msg)),
                  mock.patch.object(workflows, "_log_step",
                                    lambda msg, wf=None: self.logs.append(msg)),
                  mock.patch.object(run_tracker, "snapshot",
                                    return_value={"best_level": 0, "run_s": None, "stall_s": 0.0}),
                  mock.patch.object(run_tracker, "predict_due",
                                    return_value=(False, "XP predictor: not due")),
                  mock.patch.object(run_tracker, "prestige_due",
                                    return_value=(False, "stall: not due")),
                  mock.patch.object(prestige, "gather",
                                    lambda *a, **k: replace(real_gather(*a, **k), now=self.now)),
                  mock.patch.object(prestige, "decide", lambda *a, **k: self.answer),
                  mock.patch("features.arbiter.write_journal",
                             lambda rec: self.records.append(rec))):
            p.start()
            self.addCleanup(p.stop)

    def step(self):
        self.assertTrue(workflows._step_prestige_check(
            {"type": "prestige_check", "rule": "xp", "min_run_s": 600}, {}))

    def shadow_logs(self):
        return [m for m in self.logs if m.startswith("[PRESTIGE] shadow:")]

    def test_one_record_per_change_and_a_30_min_heartbeat(self):
        self.step()
        self.assertEqual((len(self.records), len(self.shadow_logs())), (1, 1))
        self.assertFalse(self.records[0]["heartbeat"])
        self.now += 1
        self.step()                                   # same answer: nothing
        self.assertEqual((len(self.records), len(self.shadow_logs())), (1, 1))
        self.answer = (prestige.WAIT, "target level 160 (test): level 1")
        self.step()                                   # changing numbers, same kind
        self.assertEqual((len(self.records), len(self.shadow_logs())), (1, 1))
        self.answer = (prestige.DUE, "target level 160 (test): level 0")
        self.step()                                   # a new disagreement: at once
        self.assertEqual((len(self.records), len(self.shadow_logs())), (2, 2))
        self.assertEqual(self.records[-1]["agrees"], False)
        self.now += 1
        self.step()                                   # still disagreeing: log, no record
        self.assertEqual((len(self.records), len(self.shadow_logs())), (2, 3))
        self.answer = (prestige.WAIT, "a target holds the prestige (Jungle)")
        self.step()                                   # a new reason kind
        self.assertEqual((len(self.records), len(self.shadow_logs())), (3, 4))
        self.assertEqual(self.records[-1]["why_kind"], "target")
        self.now += SHADOW_HEARTBEAT_S
        self.step()                                   # heartbeat, same answer
        self.assertEqual((len(self.records), len(self.shadow_logs())), (4, 5))
        self.assertTrue(self.records[-1]["heartbeat"])
        self.assertEqual(self.records[-1]["why_kind"], "target")


if __name__ == "__main__":
    unittest.main()
