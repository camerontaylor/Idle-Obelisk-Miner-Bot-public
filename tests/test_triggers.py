"""Trigger queue and trigger_workflow step (docs/WATCHERS_PROPOSAL.md, stage 1)."""
import threading
import time
import types
import unittest
from unittest.mock import Mock

import test_screenshot_consumers as consumers
from config.validation import validate_workflows

TAP = {"type": "tap_xy", "x": 1, "y": 2}


class TriggerQueueTests(unittest.TestCase):
    def setUp(self):
        consumers.WorkflowScreenshotTests.setUp(self)
        self.w = self.workflow
        self.w.state = types.SimpleNamespace(
            workflows_lock=threading.RLock(), workflows={}, workflows_running=None,
            workflows_master_enabled=True, ingame_action_lock=threading.Lock(),
            workflows_reload_status="idle", workflows_reload_error="", workflows_waiting={},
            workflows_waiting_since={}, workflows_waiting_urgent=frozenset(), automation_paused=False)
        self.w.cfg_wf = types.SimpleNamespace(WORKFLOWS={}, load_workflow_definitions=Mock())
        self.w.is_game_running.return_value = True
        self.w.tap.return_value = True
        self.w._push_toast = Mock()
        self.logs = []
        self.w._log = lambda msg, wf=None: self.logs.append(msg)

    def helper(self, *slugs):
        for slug in slugs:
            self.w.cfg_wf.WORKFLOWS[slug] = {"inactive": True, "steps": [dict(TAP, x=len(slug))]}

    def make_ready(self, slug):
        self.w._triggers[slug]["retry_at"] = 0.0

    def assert_not_waiting(self, slug):
        self.assertNotIn(slug, self.w.state.workflows_waiting)
        self.assertNotIn(slug, self.w.state.workflows_waiting_since)
        self.assertNotIn(slug, self.w.state.workflows_waiting_urgent)

    # ---- "Done when" regression tests ----

    def test_a_triggered_run_queued_while_the_lock_is_held_runs_after_release(self):
        self.helper("bomb_spend_cherry")
        with self.w.state.ingame_action_lock:          # Founders still holds it while queueing
            self.assertTrue(self.w.queue_run("bomb_spend_cherry"))
            self.w._scheduler_tick()
            self.assertEqual(self.w.state.workflows["bomb_spend_cherry"]["last_status"], "busy")
            self.make_ready("bomb_spend_cherry")
            self.w._scheduler_tick()                   # still held: retried again, not dropped
        self.assertIn("bomb_spend_cherry", self.w._triggers)
        self.w.tap.assert_not_called()
        self.make_ready("bomb_spend_cherry")
        self.w._scheduler_tick()
        self.w.tap.assert_called_once()
        rt = self.w.state.workflows["bomb_spend_cherry"]
        self.assertEqual((rt["last_status"], rt["run_count"]), ("ok", 1))
        self.assertEqual(self.w._triggers, {})
        self.assertTrue(any("ran after" in m and "3 attempt(s)" in m for m in self.logs), self.logs)
        self.assertEqual(rt["trigger_last_outcome"], "ran (ok)")

    def test_an_urgent_trigger_leaves_no_entry_in_workflows_waiting_on_any_exit(self):
        self.helper("urgent_one", "keep")

        def queue_urgent():
            self.assertTrue(self.w.queue_run("urgent_one", priority="urgent"))
            self.assertIn("urgent_one", self.w.state.workflows_waiting)
            self.assertIn("urgent_one", self.w.state.workflows_waiting_since)
            self.assertIn("urgent_one", self.w.state.workflows_waiting_urgent)

        # 1) it runs
        queue_urgent()
        self.w._scheduler_tick()
        self.assertEqual(self.w.state.workflows["urgent_one"]["run_count"], 1)
        self.assert_not_waiting("urgent_one")
        # 2) it expires (lock busy the whole time)
        queue_urgent()
        with self.w.state.ingame_action_lock:
            self.w._scheduler_tick()
            self.assertIn("urgent_one", self.w.state.workflows_waiting)      # still waiting
            self.w._triggers["urgent_one"]["since"] -= self.w.TRIGGER_EXPIRES_S + 1
            self.w._scheduler_tick()
        self.assertNotIn("urgent_one", self.w._triggers)
        self.assert_not_waiting("urgent_one")
        self.assertTrue(any("expired" in m for m in self.logs))
        # 3) a reload removes its target
        queue_urgent()
        self.w.cfg_wf.load_workflow_definitions.return_value = {"keep": self.w.cfg_wf.WORKFLOWS["keep"]}
        self.w.reload_workflows()
        with self.w.state.ingame_action_lock:
            self.w._scheduler_tick()
        self.assertNotIn("urgent_one", self.w._triggers)
        self.assert_not_waiting("urgent_one")
        # 4) the master switch goes off
        self.helper("urgent_one")
        queue_urgent()
        self.w.toggle_master()
        self.assertEqual(self.w._triggers, {})
        self.assert_not_waiting("urgent_one")
        self.assertFalse(self.w.queue_run("urgent_one", priority="urgent"))  # refused while off
        self.assert_not_waiting("urgent_one")
        # 5) a coalesced duplicate leaves exactly one entry, removed with the run
        self.w.toggle_master()
        queue_urgent()
        self.assertTrue(self.w.queue_run("urgent_one", priority="urgent"))
        self.w._scheduler_tick()
        self.assert_not_waiting("urgent_one")

    # ---- the rest of stage 1 ----

    def test_no_game_is_retried_instead_of_dropped(self):
        self.helper("t")
        self.w.is_game_running.return_value = False      # emulator restart
        self.w.queue_run("t")
        self.w._scheduler_tick()
        self.assertEqual(self.w._triggers["t"]["last"], "no_game")
        self.assertGreater(self.w._triggers["t"]["retry_at"], time.time() + 20)
        self.w.is_game_running.return_value = True
        self.make_ready("t")
        self.w._scheduler_tick()
        self.assertEqual(self.w.state.workflows["t"]["run_count"], 1)

    def test_a_trigger_for_a_running_target_queues_one_further_run(self):
        self.helper("t")
        calls = []

        def tap_and_retrigger(*args, **kwargs):
            calls.append(args)
            if len(calls) == 1:                       # while t runs: two more triggers
                self.assertTrue(self.w.queue_run("t"))
                self.assertTrue(self.w.queue_run("t"))
            return True
        self.w.tap.side_effect = tap_and_retrigger
        self.w.queue_run("t")
        self.w._scheduler_tick()
        self.assertEqual(len(calls), 1)
        self.assertIn("t", self.w._triggers)          # exactly one further run pending
        self.assertIsNone(self.w._triggers["t"]["again"])
        self.w._scheduler_tick()
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.w._triggers, {})
        self.assertEqual(self.w.state.workflows["t"]["trigger_last_outcome"], "ran (ok)")

    def test_expiry_clock_stops_while_paused(self):
        self.helper("t")
        self.w.queue_run("t", expires_s=60)
        entry = self.w._triggers["t"]
        self.w.state.automation_paused = True
        self.w._scheduler_tick()                      # pause starts
        self.w._pause_clock["since"] -= 3600          # an hour paused
        entry["since"] -= 3600
        self.w._scheduler_tick()
        self.w.state.automation_paused = False
        self.w._scheduler_tick()                      # resumes and runs: not expired
        self.assertEqual(self.w.state.workflows["t"]["run_count"], 1)

    def test_queue_is_checked_between_due_workflows(self):
        self.helper("c")
        self.w.cfg_wf.WORKFLOWS.update({
            "a": {"enabled_default": True, "interval_s": 300, "order": 1,
                  "steps": [dict(TAP, x=10), {"type": "trigger_workflow", "target": "c"}]},
            "b": {"enabled_default": True, "interval_s": 300, "order": 2, "steps": [dict(TAP, x=20)]},
        })
        for slug, offset in (("a", 2), ("b", 1)):
            self.w._ensure_runtime_entry(slug, self.w.cfg_wf.WORKFLOWS[slug])
            self.w.state.workflows[slug]["next_due_ts"] = time.time() - offset
        self.w._scheduler_tick()
        self.assertEqual([c.args[0] for c in self.w.tap.call_args_list], [10, 1, 20])   # a, c, b
        self.assertTrue(any("queued by workflow 'a'" in m for m in self.logs), self.logs)

    def test_retry_waiting_now_wakes_a_busy_trigger(self):
        self.helper("t")
        self.w.queue_run("t", priority="urgent")
        with self.w.state.ingame_action_lock:
            self.w._scheduler_tick()
        self.assertGreater(self.w._triggers["t"]["retry_at"], time.time())
        self.w.retry_waiting_now()                    # Smart Craft paused for it
        self.assertLessEqual(self.w._triggers["t"]["retry_at"], time.time())

    def test_trigger_step_fails_only_for_an_unknown_target(self):
        self.helper("t")
        self.assertFalse(self.w._step_trigger_workflow({"target": "nope"}, {}))
        self.assertTrue(self.w._step_trigger_workflow({"target": "t", "priority": "urgent"}, {}))
        self.assertEqual(self.w._triggers["t"]["priority"], "urgent")
        self.w.state.workflows_master_enabled = False
        self.w._triggers.clear()
        self.assertTrue(self.w._step_trigger_workflow({"target": "t"}, {}))
        self.assertEqual(self.w._triggers, {})


class TriggerValidationTests(unittest.TestCase):
    @staticmethod
    def wf(*steps, inactive=False):
        return {"inactive": inactive, "steps": list(steps)}

    @staticmethod
    def trig(target, **extra):
        return {"type": "trigger_workflow", "target": target, **extra}

    def test_fields_are_checked(self):
        ok = {"a": self.wf(self.trig("b", priority="urgent", expires_s=300)), "b": self.wf(inactive=True)}
        validate_workflows(ok)
        for bad in ({"a": self.wf(self.trig("missing"))},
                    {"a": self.wf(self.trig("")), "b": self.wf()},
                    {"a": self.wf(self.trig("b", priority="now")), "b": self.wf()},
                    {"a": self.wf(self.trig("b", expires_s=0)), "b": self.wf()}):
            with self.assertRaises(ValueError):
                validate_workflows(bad)

    def test_every_trigger_cycle_is_rejected(self):
        cases = {
            "self": {"a": self.wf(self.trig("a"))},
            "pair": {"a": self.wf(self.trig("b")), "b": self.wf(self.trig("a"), inactive=True)},
            "behind if": {"a": self.wf({"type": "if", "branches": [
                {"condition": {"kind": "last_step_ok"}, "steps": [self.trig("b")]}]}),
                "b": self.wf(self.trig("a"))},
            "through call": {"a": self.wf({"type": "call_workflow", "target": "h"}),
                             "h": self.wf(self.trig("b"), inactive=True),
                             "b": self.wf(self.trig("a"), inactive=True)},
            "in else": {"a": self.wf({"type": "if", "branches": [], "else_steps": [self.trig("a")]})},
        }
        for name, data in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, "trigger cycle"):
                validate_workflows(data)

    def test_disabled_steps_and_acyclic_fan_out_are_accepted(self):
        validate_workflows({"a": self.wf(self.trig("b"), self.trig("c")),
                            "b": self.wf(self.trig("c"), dict(self.trig("a"), _disabled=True)),
                            "c": self.wf(TAP)})


if __name__ == "__main__":
    unittest.main()
