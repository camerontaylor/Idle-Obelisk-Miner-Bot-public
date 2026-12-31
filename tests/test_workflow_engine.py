"""Workflow engine experiment: condition registry and all/any/not combinators,
nested if blocks, wait_stable, and the per-step max_times / on_error fields."""
from features import floor_view
import sys
import time
import types
import unittest
from unittest.mock import Mock, patch

import numpy as np

import config.app_state as app_state
import features
from config.validation import (CONDITION_COMBINATORS, CONDITION_LEAF_KINDS, MAX_CONDITION_DEPTH,
                               RETIRED_CONDITION_KINDS, validate_workflows)
import test_workflow_safety as safety

DELVE_AS_COMBINATOR = {"kind": "all", "conditions": [{"kind": "delve_active"}, {"kind": "last_step_ok"}]}
FLOOR_FREE_AS_COMBINATOR = {"kind": "not", "condition": {"kind": "any", "conditions": [
    {"kind": "pets_mode"}, {"kind": "target_farming"}]}}

# A kind only these tests register (`_Engine.setUp`): true whatever the state.
# It does not validate, so it is for runs that start at `_run_workflow`.
ALWAYS = {"kind": "always"}


def _if(condition, steps, else_steps=None, **extra):
    step = {"type": "if", "branches": [{"condition": condition, "steps": steps}], **extra}
    if else_steps is not None:
        step["else_steps"] = else_steps
    return step


def _nest(levels, inner, condition=ALWAYS):
    """`levels` if blocks inside each other (condition always true) around `inner`."""
    steps = inner
    for _ in range(levels):
        steps = [_if(condition, steps)]
    return steps


class _Engine(unittest.TestCase):
    def setUp(self):
        safety.WorkflowSafetyTests.setUp(self)
        always = patch.dict(self.w._CONDITIONS, {"always": lambda cond, kind, ctx: (True, False)})
        always.start()
        self.addCleanup(always.stop)
        self.w.state.floor_applied = None
        self.w.state.target_floor = None
        self.w.state.floor_claim_activity = ""
        self.w.state.floor_claim_hold = False
        self.w.state.floor_hold_until = 0.0

    def floors_stub(self, delve=True):
        stub = types.SimpleNamespace(delve_on=Mock(return_value=delve), floor_waiter=Mock(return_value=""))
        return stub, (patch.dict(sys.modules, {"features.floors": stub}),
                      patch.object(features, "floors", stub, create=True))

    def cond(self, condition, last_ok=True, on_missing="false"):
        return self.w._eval_condition(condition, {}, last_ok, on_missing)


class ConditionRegistryTests(_Engine):
    def test_registry_matches_validation_kinds(self):
        self.assertEqual(set(self.w._CONDITIONS) - {"always"},
                         set(CONDITION_LEAF_KINDS) | set(RETIRED_CONDITION_KINDS)
                         | set(CONDITION_COMBINATORS))
        self.assertFalse(set(CONDITION_LEAF_KINDS) & set(RETIRED_CONDITION_KINDS))
        self.assertEqual(self.w.MAX_CONDITION_DEPTH, MAX_CONDITION_DEPTH)
        with self.assertRaises(ValueError):
            self.w.condition("last_step_ok")(lambda c, k, x: (True, False))

    def test_delve_active_reads_the_floor_claim_and_its_hold(self):
        # Phase 4b: the condition waits for the delve claim and the contract
        # hold the actuator set, not the old star/target flags.
        import time
        self.w.state.floor_claim_activity = ""
        self.w.state.floor_hold_until = 0.0
        self.assertFalse(self.cond({"kind": "delve_active"})[0])
        self.w.state.floor_claim_activity = "delve"
        self.w.state.floor_hold_until = time.time() + 30
        self.assertFalse(self.cond({"kind": "delve_active"})[0])
        self.w.state.floor_hold_until = 0.0
        stub, patches = self.floors_stub(True)
        with patches[0], patches[1]:
            self.assertEqual(self.cond({"kind": "delve_active"}), (True, False))
        stub, patches = self.floors_stub(False)
        with patches[0], patches[1]:
            self.assertEqual(self.cond({"kind": "delve_active"}), (False, False))

    def test_a_removed_kind_still_validates_and_is_never_true(self):
        # docs/SIMPLIFY_PLAN.md S7: a saved workflow that names one keeps loading.
        for kind in RETIRED_CONDITION_KINDS:
            with self.subTest(kind=kind):
                validate_workflows({"wf": {"steps": [_if({"kind": kind}, [])]}})
                self.assertEqual(self.cond({"kind": kind}), (False, False))
                self.assertEqual(self.cond({"kind": "not", "condition": {"kind": kind}}), (True, False))

    def test_delve_workflow_runs_only_while_claimed(self):
        stub, patches = self.floors_stub(True)
        for claim in ("delve", "star_park"):
            self.w.state.floor_claim_activity = claim
            self.w.state.floor_hold_until = 0.0
            self.w.tap.reset_mock()
            with patches[0], patches[1]:
                self.assertEqual(self.w._run_workflow("wf", {"steps": [
                    _if({"kind": "delve_active"}, [{"type": "tap_xy", "x": 1, "y": 1}],
                        [{"type": "tap_xy", "x": 2, "y": 2}])]}), "ok")
            self.assertEqual([c.args[:3] for c in self.w.tap.call_args_list],
                             [(1, 1)] if claim == "delve" else [(2, 2)])

    def test_all_any_short_circuit_in_order(self):
        seen = []
        for name, value in (("current_level", 10), ("current_level_ts", time.time())):
            p = patch.object(app_state, name, value)
            p.start()
            self.addCleanup(p.stop)
        probe = {"kind": "level_gte", "value": 5}
        original = self.w._CONDITIONS["level_gte"]
        with patch.dict(self.w._CONDITIONS, {"level_gte": lambda c, k, x: seen.append(c) or original(c, k, x)}):
            self.assertEqual(self.cond({"kind": "all", "conditions": [{"kind": "last_step_failed"}, probe]}),
                             (False, False))
            self.assertEqual(seen, [])
            self.assertEqual(self.cond({"kind": "any", "conditions": [{"kind": "last_step_ok"}, probe]}),
                             (True, False))
            self.assertEqual(seen, [])
            self.assertEqual(self.cond({"kind": "all", "conditions": [{"kind": "last_step_ok"}, probe]}),
                             (True, False))
            self.assertEqual(seen, [probe])
        self.assertEqual(self.cond({"kind": "any", "conditions": [{"kind": "last_step_failed"},
                                                                  {"kind": "level_lte", "value": 3}]}), (False, False))
        self.assertEqual(self.cond({"kind": "not", "condition": {"kind": "last_step_ok"}}), (False, False))

    def test_fail_wf_abort_propagates_through_combinators(self):
        self.w.get_screen.return_value = (object(), 900, 1600)
        self.w.find_template.return_value = {"found": False, "score": 0}
        miss = {"kind": "template_visible", "template": "x"}
        for condition in ({"kind": "not", "condition": miss},
                          {"kind": "any", "conditions": [{"kind": "last_step_failed"}, miss]},
                          {"kind": "all", "conditions": [{"kind": "last_step_ok"}, {"kind": "not", "condition": miss}]}):
            with self.subTest(condition=condition):
                self.assertEqual(self.cond(condition, on_missing="fail_wf"), (False, True))
        self.assertEqual(self.cond({"kind": "not", "condition": miss}), (True, False))

    def test_runtime_depth_bound_and_unknown_kinds_are_false(self):
        deep = {"kind": "last_step_ok"}
        for _ in range(MAX_CONDITION_DEPTH - 1):
            deep = {"kind": "all", "conditions": [deep]}
        self.assertEqual(self.cond(deep), (True, False))
        self.assertEqual(self.cond({"kind": "all", "conditions": [deep]}), (False, False))
        self.assertEqual(self.cond({"kind": "typo"}), (False, False))
        self.assertEqual(self.cond({"kind": "all", "conditions": "bad"}), (False, False))
        self.assertEqual(self.cond({"kind": "not"}), (True, False))   # not(invalid) like not(False)

    def test_describe_combinators(self):
        self.assertEqual(self.w._describe_condition(DELVE_AS_COMBINATOR), "all[delve_active, last_step_ok]")
        self.assertEqual(self.w._describe_condition(FLOOR_FREE_AS_COMBINATOR),
                         "not(any[pets_mode, target_farming])")


class ConditionValidationTests(unittest.TestCase):
    def check(self, condition, disabled=False):
        return validate_workflows({"wf": {"steps": [dict(_if(condition, []), _disabled=disabled)]}})

    def test_accepts_combinators_and_round_trips_them(self):
        nested = {"kind": "any", "conditions": [DELVE_AS_COMBINATOR, FLOOR_FREE_AS_COMBINATOR,
                                                {"kind": "floor_gte", "value": 30}]}
        out = self.check(nested)
        self.assertEqual(out["wf"]["steps"][0]["branches"][0]["condition"], nested)

    def test_rejects_malformed_combinators_with_clear_paths(self):
        cases = [
            ({"kind": "all", "conditions": []}, "conditions: 'all' needs a nonempty list"),
            ({"kind": "any"}, "conditions: 'any' needs a nonempty list"),
            ({"kind": "not", "condition": [{"kind": "last_step_ok"}]}, "condition: 'not' needs one condition object"),
            ({"kind": "all", "conditions": [{"kind": "typo"}]}, "conditions[0].kind: expected template_visible"),
            ({"kind": "all", "conditions": [{"kind": "level_eq", "value": None}]}, "conditions[0].value"),
            ({"kind": "not", "condition": {"kind": "last_step_ok"}, "value": 3}, "condition.value: unknown"),
            ({"kind": "all", "conditions": [{"kind": "last_step_ok"}], "template": "x"}, "template: unknown"),
            ({"kind": "not", "condition": {"kind": "template_visible", "template": "../x"}}, "condition.template"),
        ]
        for condition, message in cases:
            with self.subTest(condition=condition), self.assertRaises(ValueError) as caught:
                self.check(condition)
            self.assertIn(message, str(caught.exception))

    def test_condition_depth_limit(self):
        deep = {"kind": "last_step_ok"}
        for _ in range(MAX_CONDITION_DEPTH - 1):
            deep = {"kind": "not", "condition": deep}
        self.check(deep)
        with self.assertRaises(ValueError) as caught:
            self.check({"kind": "not", "condition": deep})
        self.assertIn(f"nested deeper than {MAX_CONDITION_DEPTH}", str(caught.exception))

    def test_disabled_branch_skips_content_checks_but_not_structure(self):
        self.check({"kind": "all", "conditions": [{"kind": "level_eq", "value": None}]}, disabled=True)
        with self.assertRaises(ValueError):
            self.check({"kind": "all", "conditions": []}, disabled=True)

    def test_nested_if_limit_is_configurable(self):
        tap = [{"type": "tap_xy", "x": 1, "y": 1}]
        validate_workflows({"wf": {"steps": _nest(3, tap, {"kind": "last_step_ok"})}})
        with self.assertRaises(ValueError) as caught:
            validate_workflows({"wf": {"steps": _nest(4, tap, {"kind": "last_step_ok"})}})
        self.assertIn("nested deeper than 3 levels", str(caught.exception))
        validate_workflows({"wf": {"steps": _nest(4, tap, {"kind": "last_step_ok"})}}, max_if_depth=4)
        with self.assertRaises(ValueError):
            validate_workflows({"wf": {"steps": _nest(2, tap, {"kind": "last_step_ok"})}}, max_if_depth=1)

    def test_step_attributes_and_wait_stable(self):
        validate_workflows({"wf": {"steps": [
            {"type": "tap_xy", "x": 1, "y": 1, "max_times": 2, "on_error": "continue"},
            dict(_if({"kind": "last_step_ok"}, []), on_error="abort", max_times=None),
            {"type": "wait_stable", "roi": [0, 0, 10, 10], "threshold": 1.5, "stable_s": 0.4,
             "timeout_s": 4, "interval_s": 0.2, "required": True, "on_error": ""},
            {"type": "wait_stable", "roi": []}]}})
        for step in ({"type": "tap_xy", "x": 1, "y": 1, "max_times": 0},
                     {"type": "tap_xy", "x": 1, "y": 1, "max_times": 1.5},
                     {"type": "tap_xy", "x": 1, "y": 1, "on_error": "ignore"},
                     {"type": "wait_stable", "interval_s": 0},
                     {"type": "wait_stable", "threshold": 300},
                     {"type": "wait_stable", "required": "yes"},
                     {"type": "wait_stable", "roi": [5, 5, 1, 1]}):
            with self.subTest(step=step), self.assertRaises(ValueError):
                validate_workflows({"wf": {"steps": [step]}})

    def test_settings_validation_accepts_the_if_depth(self):
        from config.validation import validate_settings
        validate_settings({"workflows": {"WORKFLOWS_MAX_IF_DEPTH": 4}})
        for bad in (0, 7, 2.5):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_settings({"workflows": {"WORKFLOWS_MAX_IF_DEPTH": bad}})


class NestedIfTests(_Engine):
    def test_three_levels_run_by_default_and_a_fourth_is_skipped(self):
        tap = [{"type": "tap_xy", "x": 7, "y": 8}]
        self.assertEqual(self.w._run_workflow("wf", {"steps": _nest(3, tap)}), "ok")
        self.w.tap.assert_called_once()
        self.w.tap.reset_mock()
        self.assertEqual(self.w._run_workflow("wf", {"steps": _nest(4, tap)}), "ok")
        self.w.tap.assert_not_called()
        self.w.s.WORKFLOWS_MAX_IF_DEPTH = 4
        self.assertEqual(self.w._run_workflow("wf", {"steps": _nest(4, tap)}), "ok")
        self.w.tap.assert_called_once()

    def test_nested_branch_selection_else_and_last_step_ok(self):
        for name, value in (("current_level", 20), ("current_level_ts", time.time())):
            p = patch.object(app_state, name, value)
            p.start()
            self.addCleanup(p.stop)
        steps = [{"type": "tap_xy", "x": 1, "y": 1},
                 _if({"kind": "level_gte", "value": 10}, [
                     _if({"kind": "level_gte", "value": 50}, [{"type": "tap_xy", "x": 2, "y": 2}],
                         [_if({"kind": "last_step_ok"}, [{"type": "tap_xy", "x": 3, "y": 3}])])])]
        self.assertEqual(self.w._run_workflow("wf", {"steps": steps}), "ok")
        self.assertEqual([c.args[:2] for c in self.w.tap.call_args_list], [(1, 1), (3, 3)])

    def test_cancel_inside_nested_branch_stops_and_releases_the_lock(self):
        def tap(*args, **kwargs):
            self.w._cancel_evt.set()
            return True
        self.w.tap.side_effect = tap
        steps = _nest(3, [{"type": "tap_xy", "x": 1, "y": 1}, {"type": "tap_xy", "x": 2, "y": 2}])
        steps.append({"type": "tap_xy", "x": 3, "y": 3})
        try:
            self.assertEqual(self.w._run_workflow("wf", {"steps": steps}), "cancelled")
        finally:
            self.w._cancel_evt.clear()
        self.w.tap.assert_called_once()
        self.assertFalse(self.w.state.ingame_action_lock.locked())
        self.assertIsNone(self.w.state.workflows_running)

    def test_failure_deep_inside_aborts_the_whole_run(self):
        self.w.tap.return_value = False
        steps = _nest(3, [{"type": "tap_xy", "x": 1, "y": 1}]) + [{"type": "wait", "seconds": 0}]
        with patch.object(self.w, "_step_wait", return_value=True) as wait:
            self.w._STEP_EXECUTORS["wait"] = wait
            self.assertEqual(self.w._run_workflow("wf", {"steps": steps}), "error")
        wait.assert_not_called()
        self.assertFalse(self.w.state.ingame_action_lock.locked())


class StepAttributeTests(_Engine):
    def test_on_error_continue_keeps_running_and_sets_last_step_failed(self):
        self.w.tap.side_effect = [False, True]
        steps = [{"type": "tap_xy", "x": 1, "y": 1, "on_error": "continue"},
                 _if({"kind": "last_step_failed"}, [{"type": "tap_xy", "x": 2, "y": 2}])]
        self.assertEqual(self.w._run_workflow("wf", {"steps": steps}), "ok")
        self.assertEqual(self.w.tap.call_count, 2)

    def test_on_error_continue_covers_exceptions_and_if_blocks_but_not_cancel(self):
        self.w.tap.side_effect = [RuntimeError("adb"), False, True]
        steps = [{"type": "tap_xy", "x": 1, "y": 1, "on_error": "continue"},
                 _if({"kind": "last_step_failed"}, [{"type": "tap_xy", "x": 2, "y": 2}], on_error="continue"),
                 {"type": "tap_xy", "x": 3, "y": 3}]
        self.assertEqual(self.w._run_workflow("wf", {"steps": steps}), "ok")
        self.assertEqual(self.w.tap.call_count, 3)
        for on_error in (None, "abort"):
            self.w.tap.reset_mock()
            self.w.tap.side_effect = [False, True]
            step = {"type": "tap_xy", "x": 1, "y": 1}
            if on_error:
                step["on_error"] = on_error
            self.assertEqual(self.w._run_workflow("wf", {"steps": [step, {"type": "tap_xy", "x": 2, "y": 2}]}),
                             "error")
            self.w.tap.assert_called_once()

        def cancel(*args, **kwargs):
            self.w._cancel_evt.set()
            return False
        self.w.tap.reset_mock()
        self.w.tap.side_effect = cancel
        try:
            self.assertEqual(self.w._run_workflow("wf", {"steps": [
                {"type": "tap_xy", "x": 1, "y": 1, "on_error": "continue"},
                {"type": "tap_xy", "x": 2, "y": 2}]}), "cancelled")
        finally:
            self.w._cancel_evt.clear()
        self.w.tap.assert_called_once()

    def test_fail_wf_and_stuck_guard_still_end_the_run_through_on_error_continue(self):
        self.w.get_screen.return_value = (object(), 900, 1600)
        self.w.find_template.return_value = {"found": False, "score": 0}
        inner = dict(_if({"kind": "template_visible", "template": "x"}, []), on_missing_template="fail_wf")
        steps = [_if(ALWAYS, [inner], on_error="continue"), {"type": "tap_xy", "x": 1, "y": 1}]
        self.assertEqual(self.w._run_workflow("wf", {"steps": steps}), "error")
        self.w.tap.assert_not_called()

        self.w.cfg_wf.WORKFLOWS = {"helper": {"steps": [{"type": "tap_xy", "x": 1, "y": 1}]}}
        parent = {"steps": [{"type": "call_workflow", "target": "helper", "on_error": "continue"},
                            {"type": "tap_xy", "x": 2, "y": 2}]}
        with patch.object(self.w.stuck_guard, "take_abort", side_effect=[None, "stuck test", None, None]), \
                patch.object(self.w.stuck_guard, "recover"):
            self.assertEqual(self.w._run_workflow("parent", parent), "error")
        self.w.tap.assert_not_called()
        # the flag is per top-level run: the next run continues after failures again
        self.w.tap.side_effect = [False, True]
        self.assertEqual(self.w._run_workflow("wf", {"steps": [
            {"type": "tap_xy", "x": 1, "y": 1, "on_error": "continue"}, {"type": "tap_xy", "x": 2, "y": 2}]}), "ok")

    def test_max_times_caps_a_helper_called_repeatedly_per_run(self):
        helper = {"steps": [{"type": "tap_xy", "x": 5, "y": 5, "max_times": 2}]}
        self.w.cfg_wf.WORKFLOWS = {"helper": helper}
        parent = {"steps": [{"type": "call_workflow", "target": "helper"}] * 3}
        self.assertEqual(self.w._run_workflow("parent", parent), "ok")
        self.assertEqual(self.w.tap.call_count, 2)
        self.w.tap.reset_mock()
        self.assertEqual(self.w._run_workflow("parent", parent), "ok")   # a new run starts counting again
        self.assertEqual(self.w.tap.call_count, 2)

    def test_max_times_on_an_if_block(self):
        helper = {"steps": [_if(ALWAYS, [{"type": "tap_xy", "x": 5, "y": 5}], max_times=1)]}
        self.w.cfg_wf.WORKFLOWS = {"helper": helper}
        parent = {"steps": [{"type": "call_workflow", "target": "helper"}] * 2}
        self.assertEqual(self.w._run_workflow("parent", parent), "ok")
        self.w.tap.assert_called_once()


class WaitStableTests(_Engine):
    def run_frames(self, frames, **step):
        clock = {"t": 0.0}
        frames = iter(frames)
        fake_time = types.SimpleNamespace(monotonic=lambda: clock["t"])

        def sleep(seconds):
            clock["t"] += seconds
        screen = Mock(side_effect=lambda force=False: next(frames))
        with patch.object(self.w, "time", fake_time), patch.object(self.w, "_interruptible_sleep", sleep), \
                patch.object(self.w, "_wf_screen", screen):
            result = self.w._step_wait_stable({"stable_s": 0.5, "interval_s": 0.25, "timeout_s": 2.0, **step}, {})
        self.assertTrue(all(c.kwargs.get("force") for c in screen.call_args_list))   # fresh frames only
        return result, screen.call_count, clock["t"]

    @staticmethod
    def frame(value, spot=None):
        img = np.full((20, 20), value, dtype=np.uint8)
        if spot is not None:
            img[:, 0:4] = spot             # a 4 px wide strip on the left
        return img

    def test_returns_once_unchanged_for_stable_s(self):
        a, b = self.frame(0), self.frame(100)
        result, frames, elapsed = self.run_frames([a, b, b, b, b, b])
        self.assertTrue(result)
        self.assertEqual(frames, 4)        # b unchanged from 0.25 s to 0.75 s
        self.assertEqual(elapsed, 0.75)

    def test_failed_capture_restarts_the_window(self):
        a = self.frame(10)
        result, frames, _ = self.run_frames([a, a, None, a, a, a, a])
        self.assertTrue(result)
        self.assertEqual(frames, 6)

    def test_timeout_continues_unless_required(self):
        changing = [self.frame(v % 200) for v in range(0, 4000, 20)]
        result, frames, elapsed = self.run_frames(changing)
        self.assertTrue(result)
        self.assertEqual(elapsed, 2.0)
        self.assertEqual(frames, 9)
        self.assertFalse(self.run_frames(changing, required=True)[0])

    def test_roi_ignores_changes_outside_and_threshold_tolerates_noise(self):
        moving = [self.frame(50, spot=(i * 25) % 250) for i in range(30)]
        self.assertEqual(self.run_frames(moving, roi=[5, 0, 20, 20])[1], 3)
        self.assertFalse(self.run_frames(moving, required=True)[0])
        noisy = [self.frame(50 + (i % 2)) for i in range(20)]
        self.assertEqual(self.run_frames(noisy, threshold=2.0)[1], 3)

    def test_required_timeout_fails_the_workflow_unless_on_error_continue(self):
        changing = iter([self.frame(v % 200) for v in range(0, 20000, 20)])
        self.w._wf_screen = Mock(side_effect=lambda force=False: next(changing))
        step = {"type": "wait_stable", "required": True, "timeout_s": 0.05, "interval_s": 0.02, "stable_s": 0.5}
        self.assertEqual(self.w._run_workflow("wf", {"steps": [step]}), "error")
        self.assertEqual(self.w._run_workflow("wf", {"steps": [dict(step, on_error="continue")]}), "ok")
        self.assertEqual(self.w._run_workflow("wf", {"steps": [dict(step, required=False)]}), "ok")


class SettleTests(_Engine):
    """`settle` (2026-12-14): a post-step wait that polls fresh frames until a
    condition holds. Read only: it never taps again and never fails the step;
    `settle_timeout_s` replaces the old fixed sleep, so the worst case is the
    old wait and the usual case is one or two frames."""

    def run_tap(self, step, results, frame="frame"):
        clock = {"t": 0.0}
        conds = iter(results)
        evals = []
        captures = []
        fake_time = types.SimpleNamespace(monotonic=lambda: clock["t"])

        def sleep(seconds):
            clock["t"] += seconds

        def evaluate(condition, wf, last_ok, on_missing):
            evals.append(condition)
            return next(conds), False

        def wf_screen(force=False, color=False):
            captures.append(force)
            return frame

        with patch.object(self.w, "time", fake_time), patch.object(self.w, "_interruptible_sleep", sleep), \
                patch.object(self.w, "_eval_condition", evaluate), \
                patch.object(self.w, "_wf_screen", wf_screen):
            ok = self.w._step_tap_xy(step, {})
        self.captures = captures
        return ok, evals, clock["t"], self.w.tap.call_count

    def test_settle_polls_until_the_condition_holds(self):
        ok, evals, elapsed, taps = self.run_tap(
            {"type": "tap_xy", "x": 1, "y": 1, "settle": {"kind": "last_step_ok"}},
            [False, False, True])
        self.assertTrue(ok)
        self.assertEqual(taps, 1)                     # never tapped again
        self.assertEqual(len(evals), 3)               # polls at 0.1 s
        self.assertAlmostEqual(elapsed, 0.3)
        self.assertEqual(evals[0], {"kind": "last_step_ok"})

    def test_settle_timeout_continues_and_never_fails(self):
        ok, evals, elapsed, taps = self.run_tap(
            {"type": "tap_xy", "x": 1, "y": 1, "settle": {"kind": "last_step_ok"},
             "settle_timeout_s": 0.5},
            [False] * 20)
        self.assertTrue(ok)
        self.assertEqual(taps, 1)
        self.assertEqual(len(evals), 5)               # the timeout is the old sleep
        self.assertAlmostEqual(elapsed, 0.5)

    def test_no_settle_keeps_the_old_behaviour(self):
        ok, evals, elapsed, taps = self.run_tap({"type": "tap_xy", "x": 1, "y": 1}, [])
        self.assertTrue(ok)
        self.assertEqual((taps, evals, elapsed), (1, [], 0.0))

    def test_a_slow_poll_ends_on_the_deadline(self):
        # A capture that takes longer than the poll step must not stretch the
        # wait: the deadline ends it (review). Without it this ran max_polls.
        clock = {"t": 0.0}
        evals = []

        def slow_sleep(_seconds):
            clock["t"] += 0.4                      # a capture in between costs 0.4 s

        def evaluate(condition, wf, last_ok, on_missing):
            evals.append(condition)
            return False, False

        with patch.object(self.w, "time", types.SimpleNamespace(monotonic=lambda: clock["t"])), \
                patch.object(self.w, "_interruptible_sleep", slow_sleep), \
                patch.object(self.w, "_eval_condition", evaluate):
            ok = self.w._step_tap_xy({"type": "tap_xy", "x": 1, "y": 1,
                                      "settle": {"kind": "last_step_ok"}}, {})
        self.assertTrue(ok)                        # never fails the step
        self.assertLessEqual(len(evals), 3)        # 1.0 s / 0.4 s, not 10 polls
        self.assertLessEqual(clock["t"], 1.0 + 0.4)

    def test_a_zero_settle_timeout_never_waits(self):
        ok, evals, elapsed, taps = self.run_tap({"type": "tap_xy", "x": 1, "y": 1,
                                                 "settle": {"kind": "last_step_ok"},
                                                 "settle_timeout_s": 0}, [])
        self.assertTrue(ok)
        self.assertEqual((evals, elapsed, taps), ([], 0.0, 1))

    def test_a_failed_capture_is_never_met(self):
        # A template settle on missing frames: `not(...)` used to turn a failed
        # capture into a pass (review). It now keeps waiting and continues.
        ok, evals, elapsed, taps = self.run_tap(
            {"type": "tap_xy", "x": 1, "y": 1, "settle_timeout_s": 0.3,
             "settle": {"kind": "not", "condition": {"kind": "template_visible",
                                                       "template": "menu/close_menu_tpl"}}},
            [True] * 10, frame=None)
        self.assertTrue(ok)
        self.assertEqual(evals, [])                # the condition was never judged
        self.assertAlmostEqual(elapsed, 0.3)       # the old wait still spent
        self.assertEqual(taps, 1)

    def test_a_template_settle_captures_a_fresh_frame(self):
        ok, evals, _elapsed, _taps = self.run_tap(
            {"type": "tap_xy", "x": 1, "y": 1,
             "settle": {"kind": "template_visible", "template": "menu/close_menu_tpl"}},
            [True])
        self.assertTrue(ok)
        self.assertEqual(self.captures, [True])    # forced, not the reused frame

    def test_conditions_that_read_a_template_are_recognised(self):
        templ = {"kind": "template_visible", "template": "menu/close_menu_tpl"}
        self.assertTrue(self.w._cond_uses_template(templ))
        self.assertTrue(self.w._cond_uses_template({"kind": "not", "condition": templ}))
        self.assertTrue(self.w._cond_uses_template({"kind": "all", "conditions": [
            {"kind": "last_step_ok"}, templ]}))
        self.assertFalse(self.w._cond_uses_template({"kind": "last_step_ok"}))
        self.assertFalse(self.w._cond_uses_template({"kind": "all", "conditions": [
            {"kind": "last_step_ok"}, {"kind": "floor_gte", "value": 3}]}))
        self.assertFalse(self.w._cond_uses_template(None))

    def test_settle_spec_accepts_only_conditions(self):
        self.assertIsNone(self.w._settle_spec({"settle": None}))
        self.assertIsNone(self.w._settle_spec({"settle": ""}))
        self.assertIsNone(self.w._settle_spec({"settle": {}}))
        spec = self.w._settle_spec({"settle": {"kind": "last_step_ok"}, "settle_timeout_s": ""})
        self.assertEqual(spec["timeout"], self.w.SETTLE_TIMEOUT_S)
        self.assertEqual(self.w._settle_spec({"settle": {"kind": "last_step_ok"},
                                             "settle_timeout_s": "2.5"})["timeout"], 2.5)
        self.assertEqual(self.w._settle_spec({"settle": {"kind": "last_step_ok"},
                                             "settle_timeout_s": "bad"})["timeout"],
                         self.w.SETTLE_TIMEOUT_S)


class SettleValidationTests(unittest.TestCase):
    def test_settle_is_allowed_on_the_action_steps(self):
        for step in ({"type": "tap_roi", "roi": [0, 0, 10, 10]},
                     {"type": "tap_xy", "x": 1, "y": 1},
                     {"type": "swipe"},
                     {"type": "click_template", "template": "menu/close_menu_tpl"}):
            with self.subTest(kind=step["type"]):
                validate_workflows({"wf": {"steps": [dict(
                    step, settle={"kind": "last_step_ok"}, settle_timeout_s=1.5)]}})

    def test_settle_rejects_bad_values(self):
        good = {"type": "tap_xy", "x": 1, "y": 1}
        for settle in ("changed", "x", 5, [], {"kind": "last_step_ok", "settle_timeout_s": 2},
                       {"kind": "template_visible", "template": "menu/close_menu_tpl",
                        "use_prev_screenshot": True}):
            with self.subTest(settle=settle), self.assertRaises(ValueError):
                validate_workflows({"wf": {"steps": [dict(good, settle=settle)]}})
        for step in (dict(good, settle_timeout_s=-1), dict(good, settle_timeout_s="x"),
                     {"type": "wait", "seconds": 1, "settle": {"kind": "last_step_ok"}}):
            with self.subTest(step=step), self.assertRaises(ValueError):
                validate_workflows({"wf": {"steps": [step]}})


class BuiltInSettleTests(unittest.TestCase):
    """The built-in definitions use `settle` only with an explicit timeout: the
    timeout is the fixed sleep it replaced, so no step can get slower."""

    def walk(self, steps):
        for step in steps or ():
            if not isinstance(step, dict):
                continue
            yield step
            for branch in step.get("branches") or ():
                yield from self.walk(branch.get("steps"))
            yield from self.walk(step.get("else_steps"))

    def test_every_built_in_settle_pins_its_timeout(self):
        from config.config_workflows import WORKFLOWS
        settles = [s for wf in WORKFLOWS.values() for s in self.walk(wf.get("steps")) if "settle" in s]
        self.assertTrue(settles, "the close/page-open steps use settle")
        for step in settles:
            self.assertIn("settle_timeout_s", step, step.get("note"))
            self.assertNotIn("sleep_after", step, step.get("note"))

    def test_the_close_helper_expects_its_condition_rather_than_settling_for_it(self):
        """2026-12-25: the close used `settle`, which polls and then continues
        whatever it saw, so a close known to have failed was tapped past. It
        now uses `expect`, which taps again on a fresh frame and then fails the
        step, so the condition must be an expectation and not a settle."""
        from config import config_workflows as cw
        step = cw._close_menu("x")
        self.assertEqual(step["branches"][0]["condition"]["template"], "menu/close_menu_tpl")
        for click in (step["branches"][0]["steps"][0], step["else_steps"][0]):
            self.assertNotIn("settle", click)           # read-only waiting is the bug
            self.assertEqual(click["expect"]["kind"], "not")
            self.assertEqual([c["template"] for c in click["expect"]["condition"]["conditions"]],
                             ["menu/close_menu_tpl", "hud/panel_close_tpl"])
            self.assertEqual(click["expect_timeout_s"], 0.8)
            self.assertGreaterEqual(click["expect_retries"], 1)
        self.assertEqual(cw._menu_page_open()["template"], "menu/close_menu_tpl")
        self.assertEqual(cw._panel_open()["template"], "hud/panel_close_tpl")

    def test_a_page_open_settles_on_the_destination_not_the_shared_x(self):
        """Review 2026-12-14: the shared X is on the page the pin/tile is tapped
        from, so it did not prove the tap was taken. Each branch waits for the
        destination page's own marker, and the old 1.0 s stays the timeout."""
        from config import config_workflows as cw
        step = cw._open_page('craft', 'menu', 'menu/this_prestige/craft_tpl', [10, 769, 890, 1400], 'Craft tile')
        pin_step = step['branches'][0]['steps'][0]
        tile_step = step['else_steps'][1]
        for s in (pin_step, tile_step):
            self.assertEqual(s['settle']['template'], cw.PAGE_MARKERS['craft'][0])
            self.assertEqual(s['settle']['roi'], cw.PAGE_MARKERS['craft'][1])
            self.assertEqual(s['settle_timeout_s'], 1.0)
            self.assertNotEqual(s['settle']['template'], 'menu/close_menu_tpl')
        self.assertEqual(step['branches'][0]['steps'][0]['note'], 'craft pin')
        self.assertEqual(tile_step['note'], 'Craft tile')

    def settle_templates(self, cond):
        if not isinstance(cond, dict):
            return []
        out = [cond["template"]] if cond.get("template") else []
        out += self.settle_templates(cond.get("condition"))
        for sub in cond.get("conditions") or ():
            out += self.settle_templates(sub)
        return out

    def test_no_built_in_page_open_settles_on_the_shared_x(self):
        from config.config_workflows import WORKFLOWS
        for wf in WORKFLOWS.values():
            for step in self.walk(wf.get('steps')):
                settle = step.get('settle') or {}
                if not isinstance(settle, dict):
                    continue
                if 'menu/close_menu_tpl' in self.settle_templates(settle):
                    # only the close step may use it, and only negated (either X)
                    self.assertEqual(settle.get('kind'), 'not', step.get('note'))
                    self.assertIn(step.get('template'),
                                  ('menu/close_menu_tpl', 'hud/panel_close_tpl'), step.get('note'))

    def test_every_page_marker_template_exists(self):
        from pathlib import Path
        from config import config_workflows as cw
        images = Path(cw.__file__).resolve().parents[1] / 'images' / 'workflows'
        for page, (tpl, roi, thr) in cw.PAGE_MARKERS.items():
            with self.subTest(page=page):
                self.assertTrue((images / f'{tpl}.png').is_file(), tpl)
                self.assertEqual(len(roi), 4)
                self.assertTrue(0.5 <= thr <= 0.95)

    # Frames of the page, one per state we ever captured: the marker has to be
    # drawn in every one of them. The Craft page has no fixture, so its marker
    # is only checked by existence above.
    PAGE_FIXTURES = {
        'contracts': (
            'contracts/contracts_after_prestige_locked.png',
            'contracts/contracts_exp_gain_maxed.png',
            'contracts/contracts_first_row_bought.png',
            'contracts/contracts_game_speed_unaffordable.png',
            'contracts/contracts_ore_sell_price_5_12.png',
            'contracts/contracts_super_star_gate.png',
            'contracts/contracts_w2_lit.png',
            'metrics/contracts_exp_gain_6_6.png',
            'pins/contracts_page_pins_craft_upgrades_drones.png',
        ),
        'sell': (
            'prestige_prep/sell_page.png',
            'prestige_prep/sell_page_armed.png',
            'sell/after_quick_jump_w2.png',
            'sell/w2_rows_all_locked.png',
            'sell/w2_rows_all_unlocked.png',
            'sell/w2_rows_sandcasium_locked.png',
        ),
        'upgrades': (
            'lootbug/bank_counter_on_upgrades_page.png',
            'metrics/upgrades_bottom_world3_divider.png',
            'metrics/upgrades_early_world1_heading.png',
            'metrics/upgrades_early_world2_heading_dimmed.png',
            'metrics/upgrades_pickaxe_55_171_gems_309.png',
            'metrics/upgrades_top_world2_heading.png',
            'metrics/upgrades_w2_exp_gain_1_97.png',
            'metrics/upgrades_w2_rows_gold_1.33e9.png',
            'metrics/upgrades_w2_rows_lootbug_statue2_caps.png',
            'metrics/upgrades_w2_unlocked_above_locked.png',
        ),
    }

    def test_page_marker_matches_every_frame_of_its_page(self):
        """Live 2026-12-14 23:51 and 00:02: the Contracts settle never matched:
        its marker was the optional Complete button, which is drawn only while a
        contract is ready to complete. A marker must be drawn in every captured
        state of its page (this test fails for complete_tpl)."""
        import cv2
        from pathlib import Path
        from config import config_workflows as cw
        from core.vision import find_template
        data = Path(__file__).resolve().parent / 'data'
        for page, names in self.PAGE_FIXTURES.items():
            tpl, roi, thr = cw.PAGE_MARKERS[page]
            for name in names:
                with self.subTest(page=page, name=name):
                    img = cv2.imread(str(data / name))
                    self.assertIsNotNone(img, name)
                    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                    m = find_template(gray, f'workflows/{tpl}.png', roi=tuple(roi), threshold=thr)
                    self.assertTrue(m['found'], f"{page} marker {tpl} not on {name} "
                                                f"(score {m.get('score')})")

    def test_page_markers_do_not_match_other_pages(self):
        """The other half: a marker must not fire on a page it does not belong to."""
        import cv2
        from pathlib import Path
        from config import config_workflows as cw
        from core.vision import find_template
        data = Path(__file__).resolve().parent / 'data'
        others = [n for page, names in self.PAGE_FIXTURES.items() for n in names
                  if page != 'contracts'] + ['targets/workshop_page.png', 'targets/main_menu.png',
                                             'floors/mine_deepest_floor.png']
        tpl, roi, thr = cw.PAGE_MARKERS['contracts']
        for name in others:
            with self.subTest(name=name):
                img = cv2.imread(str(data / name))
                self.assertIsNotNone(img, name)
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                self.assertFalse(find_template(gray, f'workflows/{tpl}.png', roi=tuple(roi),
                                               threshold=thr)['found'], name)


class BombVerifyTests(_Engine):
    """_verify_bomb_selected is bounded by a deadline as well as by its poll
    count (review 2026-12-14): a slow capture must not stretch the 0.4 s wait
    that replaced the four fixed 0.1 s polls."""

    def run_verify(self, verdict, capture_cost=0.0):
        clock = {"t": 0.0}
        shots, sleeps = [], []

        def screen(*_a, **_kw):
            shots.append(1)
            clock["t"] += capture_cost
            return "frame", 900, 1600

        def sleep(seconds):
            sleeps.append(seconds)
            clock["t"] += seconds

        def selected_at(_img, _x, _y):
            ok, detail = verdict(len(shots))
            return ok, detail

        with patch.object(self.w, "time", types.SimpleNamespace(monotonic=lambda: clock["t"])), \
                patch.object(self.w, "_interruptible_sleep", sleep), \
                patch.object(self.w, "get_screen", screen), \
                patch.object(self.w, "tap", return_value=True), \
                patch("features.bomb_select.selected_at", side_effect=selected_at):
            ok = self.w._verify_bomb_selected("bomb", 10, 20, 3, {})
        return ok, len(shots), sleeps

    def test_the_normal_path_polls_until_the_gold_frame(self):
        ok, shots, sleeps = self.run_verify(lambda n: (n >= 3, "gold" if n >= 3 else "dark"))
        self.assertTrue(ok)
        self.assertEqual((shots, sleeps), (3, [0.1, 0.1, 0.1]))

    def test_a_slow_capture_ends_on_the_deadline(self):
        ok, shots, sleeps = self.run_verify(lambda n: (False, "dark"), capture_cost=0.3)
        self.assertFalse(ok)
        self.assertEqual(shots, 2)                 # one poll per attempt, not four
        self.assertEqual(sleeps, [0.1, 0.1])


class YieldUrgentTests(_Engine):
    """Owner 2026-12-05: the bomb rotation gives way to a queued Grainbow."""

    def tearDown(self):
        self.w.state.workflows_waiting_urgent = frozenset()

    def _queue_after(self, n):
        calls = []

        def tap(*args, **kwargs):
            calls.append(args)
            if len(calls) == n:
                self.w.state.workflows_waiting_urgent = frozenset({"grainbow_fire"})
            return True
        self.w.tap.side_effect = tap
        return calls

    def test_flagged_run_ends_before_its_next_step_even_from_a_helper(self):
        self.w.state.workflows_waiting_urgent = frozenset()
        calls = self._queue_after(2)
        helper = {"yield_urgent": True, "steps": [{"type": "tap_xy", "x": i, "y": i} for i in (2, 3, 4)]}
        parent = {"yield_urgent": True, "steps": [{"type": "tap_xy", "x": 1, "y": 1},
                                                  {"type": "call_workflow", "target": "helper"},
                                                  {"type": "tap_xy", "x": 9, "y": 9}]}
        with patch.dict(self.w.cfg_wf.WORKFLOWS, {"helper": helper}):
            self.assertEqual(self.w._run_workflow("parent", parent), "yielded")
        self.assertEqual([c[0] for c in calls], [1, 2])
        self.assertFalse(self.w.state.ingame_action_lock.locked())
        # The next run starts fresh (and runs to the end once nothing waits).
        self.w.state.workflows_waiting_urgent = frozenset()
        self.w.tap.side_effect = None
        self.w.tap.reset_mock()
        with patch.dict(self.w.cfg_wf.WORKFLOWS, {"helper": helper}):
            self.assertEqual(self.w._run_workflow("parent", parent), "ok")
        self.assertEqual(self.w.tap.call_count, 5)

    def test_unflagged_run_ignores_urgent_triggers(self):
        self.w.state.workflows_waiting_urgent = frozenset()
        calls = self._queue_after(1)
        steps = [{"type": "tap_xy", "x": i, "y": i} for i in (1, 2, 3)]
        self.assertEqual(self.w._run_workflow("wf", {"steps": steps}), "ok")
        self.assertEqual(len(calls), 3)

    def test_bomb_rotation_workflows_yield(self):
        from config import config_workflows as cw
        for slug in ("bomb_basic_rotation_all", "bomb_rotation_fire", "bomb_gem_chain", "bomb_spend_cherry"):
            self.assertTrue(cw.WORKFLOWS[slug].get("yield_urgent"), slug)
        self.assertFalse(cw.WORKFLOWS["event_collect"].get("yield_urgent"))   # must close its page


if __name__ == "__main__":
    unittest.main()
