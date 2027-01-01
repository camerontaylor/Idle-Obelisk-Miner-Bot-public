"""Trigger queue and trigger_workflow step (docs/WATCHERS_PROPOSAL.md, stage 1)."""
import json
from pathlib import Path
import tempfile
import threading
import time
import types
import unittest
import warnings
from unittest.mock import Mock
from unittest.mock import patch

import test_screenshot_consumers as consumers
from config.validation import validate_workflows

TAP = {"type": "tap_xy", "x": 1, "y": 2}


class TriggerQueueTests(unittest.TestCase):
    def setUp(self):
        consumers.WorkflowScreenshotTests.setUp(self)
        self.w = self.workflow
        self.w.state = types.SimpleNamespace(
            workflows_lock=threading.RLock(), workflows={}, workflows_running=None,
            ingame_action_lock=threading.Lock(),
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
            self.w.cfg_wf.WORKFLOWS[slug] = {"steps": [dict(TAP, x=len(slug))]}

    def make_ready(self, slug):
        self.w._triggers[slug]["retry_at"] = 0.0

    def assert_not_waiting(self, slug):
        self.assertNotIn(slug, self.w.state.workflows_waiting)
        self.assertNotIn(slug, self.w.state.workflows_waiting_since)
        self.assertNotIn(slug, self.w.state.workflows_waiting_urgent)

    def test_the_craft_timer_is_the_live_setting(self):
        from config import registry, workflow_timers
        self.assertIn("CRAFT_EVERY_MIN", registry.LIVE_KEYS)
        self.assertIn("CRAFT_EVERY_MIN", registry.QUICK_KEYS)
        wf = {"steps": [TAP], "triggers": [{"every_s": 300, "variance_pct": 0}]}
        self.w.cfg_wf.WORKFLOWS["craft_and_buy"] = wf
        minutes = types.SimpleNamespace(CRAFT_EVERY_MIN=60)
        with patch("config.settings", minutes, create=True), patch.object(self.w, "_wf_auto_enabled", return_value=True):
            self.assertEqual(workflow_timers.timer_s("lootbug", {"every_s": 30}), 30.0)
            self.w._scheduler_tick()
            rt = self.w.state.workflows["craft_and_buy"]
            self.assertAlmostEqual(rt["next_due_ts"] - time.time(), 3600, delta=5)
            minutes.CRAFT_EVERY_MIN = 2                    # lowered: does not wait the hour out
            self.w._scheduler_tick()
            self.assertAlmostEqual(rt["next_due_ts"] - time.time(), 120, delta=5)
            deferred = time.time() + 1800                  # a `defer` step is not an old interval
            rt["next_due_ts"] = rt["defer_ts"] = deferred
            self.w._scheduler_tick()
            self.assertEqual(rt["next_due_ts"], deferred)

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
        # 4) a coalesced duplicate leaves exactly one entry, removed with the run
        self.helper("urgent_one", "keep")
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
            "a": {"enabled_default": True, "triggers": [{"every_s": 300}], "order": 1,
                  "steps": [dict(TAP, x=10), {"type": "trigger_workflow", "target": "c"}]},
            "b": {"enabled_default": True, "triggers": [{"every_s": 300}], "order": 2, "steps": [dict(TAP, x=20)]},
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
        self.w.retry_waiting_now()                    # a long lock holder paused for it
        self.assertLessEqual(self.w._triggers["t"]["retry_at"], time.time())

    def test_trigger_step_fails_only_for_an_unknown_target(self):
        self.helper("t")
        self.assertFalse(self.w._step_trigger_workflow({"target": "nope"}, {}))
        self.assertTrue(self.w._step_trigger_workflow({"target": "t", "priority": "urgent"}, {}))
        self.assertEqual(self.w._triggers["t"]["priority"], "urgent")
        self.w._triggers.clear()
        self.assertTrue(self.w._step_trigger_workflow({"target": "t"}, {}))
        self.assertIn("t", self.w._triggers)


class YieldRetryQueueTests(unittest.TestCase):
    """A queued feature or manual run that gives way to an urgent workflow
    stays in the queue and runs again after it (limit 2), through the real
    scheduler and workflow engine."""
    setUp = TriggerQueueTests.setUp

    def add(self, slug, steps, **extra):
        wf = {"steps": steps, **extra}
        self.w.cfg_wf.WORKFLOWS[slug] = wf
        return wf

    def add_rotation_and_floor(self, floor_steps=None):
        self.add("bomb_basic_rotation_all", [
            {"type": "tap_xy", "x": 11, "y": 2, "note": "Fire All Battery"},
            {"type": "tap_xy", "x": 12, "y": 2, "note": "Fire All Gem"},
            {"type": "tap_xy", "x": 13, "y": 2, "note": "Fire All Cherry"},
        ], yield_urgent=True)
        self.add("floor_manager", floor_steps or [{"type": "tap_xy", "x": 99, "y": 2}])

    def fake_clock(self, start):
        clock = [float(start)]
        fake = types.SimpleNamespace(
            time=lambda: clock[0], monotonic=lambda: clock[0],
            strftime=time.strftime, localtime=time.localtime)
        return clock, patch.object(self.w, "time", fake)

    def test_founders_claim_and_floor_manager_run_then_the_rotation_completes(self):
        self.add("founders", [{"type": "claim_founders"}])
        self.add_rotation_and_floor()
        taps = []

        def tap(x, y, **kwargs):
            taps.append(x)
            return True

        def claim(cancelled=None, log=None):
            self.assertTrue(self.w.queue_run("bomb_basic_rotation_all", priority="urgent",
                                             source="founders"))
            self.assertTrue(self.w.queue_run("floor_manager", priority="urgent",
                                             source="watcher sign_rotation"))
            return 1

        self.w.tap.side_effect = tap
        with patch("features.founders.claim", side_effect=claim):
            self.assertTrue(self.w.manual_trigger("founders"))
            self.w._scheduler_tick()
        for _ in range(4):
            self.w._scheduler_tick()
        self.assertEqual(taps, [99, 11, 12, 13])
        rt = self.w.state.workflows["bomb_basic_rotation_all"]
        self.assertEqual((rt["last_status"], rt["run_count"]), ("ok", 1))
        self.assertEqual(rt["trigger_last_outcome"], "ran (ok)")
        self.assertEqual(self.w._triggers, {})
        self.assertTrue(any("yielded to ['floor_manager']" in m and "retry 1/2" in m
                            for m in self.logs), self.logs)

    def test_a_second_urgent_workflow_runs_before_the_rotation_retry(self):
        self.add_rotation_and_floor([
            {"type": "tap_xy", "x": 99, "y": 2},
            {"type": "tap_xy", "x": 88, "y": 2},
        ])
        taps = []

        def tap(x, y, **kwargs):
            taps.append(x)
            if x == 99:
                self.assertTrue(self.w.queue_run("second_urgent", priority="urgent",
                                                 source="a feature"))
            return True

        self.w.tap.side_effect = tap
        self.add("second_urgent", [{"type": "tap_xy", "x": 77, "y": 2}])
        self.assertTrue(self.w.queue_run("bomb_basic_rotation_all", priority="urgent",
                                         source="a feature"))
        self.assertTrue(self.w.queue_run("floor_manager", priority="urgent",
                                         source="watcher sign_rotation"))
        for _ in range(5):
            self.w._scheduler_tick()
        self.assertEqual(taps, [99, 88, 77, 11, 12, 13])
        self.assertEqual(self.w._triggers, {})

    def test_staggered_busy_arrival_waits_for_the_urgent_entry_backoff(self):
        self.add_rotation_and_floor()
        taps = []
        self.w.tap.side_effect = lambda x, y, **kw: taps.append(x) or True
        clock, clock_patch = self.fake_clock(1000.0)
        with clock_patch:
            self.assertTrue(self.w.queue_run("bomb_basic_rotation_all", priority="urgent",
                                             source="a feature"))
            with self.w.state.ingame_action_lock:
                self.w._scheduler_tick()              # busy: rotation next try t=1010
            self.assertEqual(self.w._triggers["bomb_basic_rotation_all"]["retry_at"], 1010.0)
            clock[0] += 3.0
            self.assertTrue(self.w.queue_run("floor_manager", priority="urgent",
                                             source="watcher sign_rotation"))
            with self.w.state.ingame_action_lock:
                self.w._scheduler_tick()              # busy: floor_manager next try t=1013
            self.assertEqual(self.w._triggers["floor_manager"]["retry_at"], 1013.0)
            clock[0] = 1010.0
            self.w._scheduler_tick()                  # rotation yields; waits for t=1013
            self.assertEqual(taps, [])
            entry = self.w._triggers["bomb_basic_rotation_all"]
            self.assertEqual((entry["yield_retries"], entry["retry_at"]), (1, 1013.0))
            for t in (1011.0, 1012.0):
                clock[0] = t
                self.w._scheduler_tick()
                self.assertEqual(taps, [])
            clock[0] = 1013.0
            self.w._scheduler_tick()
        self.assertEqual(taps, [99, 11, 12, 13])
        rt = self.w.state.workflows["bomb_basic_rotation_all"]
        self.assertEqual((rt["last_status"], rt["run_count"]), ("ok", 1))
        self.assertEqual(self.w._triggers, {})

    def test_staggered_no_game_delay_waits_for_the_urgent_entry_backoff(self):
        self.add_rotation_and_floor()
        taps = []
        self.w.tap.side_effect = lambda x, y, **kw: taps.append(x) or True
        clock, clock_patch = self.fake_clock(2000.0)
        with clock_patch:
            self.w.is_game_running.return_value = False
            self.assertTrue(self.w.queue_run("bomb_basic_rotation_all", priority="urgent",
                                             source="a feature"))
            self.w._scheduler_tick()                  # no game: rotation next try t=2030
            self.assertEqual(self.w._triggers["bomb_basic_rotation_all"]["retry_at"], 2030.0)
            clock[0] += 3.0
            self.assertTrue(self.w.queue_run("floor_manager", priority="urgent",
                                             source="watcher sign_rotation"))
            self.w._scheduler_tick()                  # no game: floor_manager next try t=2033
            self.assertEqual(self.w._triggers["floor_manager"]["retry_at"], 2033.0)
            self.w.is_game_running.return_value = True
            clock[0] = 2030.0
            self.w._scheduler_tick()                  # rotation yields; waits for t=2033
            self.assertEqual(taps, [])
            entry = self.w._triggers["bomb_basic_rotation_all"]
            self.assertEqual((entry["yield_retries"], entry["retry_at"]), (1, 2033.0))
            clock[0] = 2031.0
            self.w._scheduler_tick()
            self.assertEqual(taps, [])
            clock[0] = 2033.0
            self.w._scheduler_tick()
        self.assertEqual(taps, [99, 11, 12, 13])
        rt = self.w.state.workflows["bomb_basic_rotation_all"]
        self.assertEqual((rt["last_status"], rt["run_count"]), ("ok", 1))
        self.assertEqual(self.w._triggers, {})

    def test_a_cancelled_urgent_entry_no_longer_holds_the_retry_back(self):
        self.add_rotation_and_floor()
        taps = []
        self.w.tap.side_effect = lambda x, y, **kw: taps.append(x) or True
        clock, clock_patch = self.fake_clock(3000.0)
        with clock_patch:
            self.assertTrue(self.w.queue_run("bomb_basic_rotation_all", priority="urgent",
                                             source="a feature"))
            with self.w.state.ingame_action_lock:
                self.w._scheduler_tick()
            clock[0] += 3.0
            self.assertTrue(self.w.queue_run("floor_manager", priority="urgent",
                                             source="watcher sign_rotation"))
            with self.w.state.ingame_action_lock:
                self.w._scheduler_tick()
            clock[0] = 3010.0
            self.w._scheduler_tick()                  # rotation yields; waits for t=3013
            self.assertEqual(self.w._triggers["bomb_basic_rotation_all"]["retry_at"], 3013.0)
            self.w._drop_triggers("cancelled", keep={"bomb_basic_rotation_all"})
            clock[0] = 3011.0
            self.w._scheduler_tick()                  # urgent entry gone: rotation runs now
        self.assertEqual(taps, [11, 12, 13])
        rt = self.w.state.workflows["bomb_basic_rotation_all"]
        self.assertEqual((rt["last_status"], rt["run_count"]), ("ok", 1))
        self.assertEqual(self.w._triggers, {})

    def test_the_rotation_runs_at_most_twice_more_after_yielding(self):
        self.add("bomb_rotation", [
            {"type": "tap_xy", "x": 1, "y": 2},
            {"type": "tap_xy", "x": 2, "y": 2},
        ], yield_urgent=True)
        self.add("blocker", [{"type": "tap_xy", "x": 90, "y": 2}])
        taps = []

        def tap(x, y, **kwargs):
            taps.append(x)
            if x == 1:
                self.assertTrue(self.w.queue_run("blocker", priority="urgent", source="a feature"))
            return True

        self.w.tap.side_effect = tap
        self.assertTrue(self.w.queue_run("bomb_rotation", priority="urgent", source="a feature"))
        for _ in range(6):
            self.w._scheduler_tick()
        self.assertEqual(taps.count(1), 3)             # the first pass + 2 more
        self.assertNotIn(2, taps)                      # every pass yielded at step 2
        self.assertEqual(self.w._triggers, {})
        rt = self.w.state.workflows["bomb_rotation"]
        self.assertEqual((rt["last_status"], rt["run_count"]), ("ok", 1))
        self.assertEqual(rt["trigger_last_outcome"], "ran (ok)")
        self.assertTrue(any("retry 1/2" in m for m in self.logs), self.logs)
        self.assertTrue(any("retry 2/2" in m for m in self.logs), self.logs)

    def test_a_timer_run_still_reports_ok_and_its_next_run_does_the_rest(self):
        self.add("timer_wf", [
            {"type": "tap_xy", "x": 1, "y": 2},
            {"type": "tap_xy", "x": 2, "y": 2},
        ], enabled_default=True, triggers=[{"every_s": 600}], yield_urgent=True)
        self.add("urgent_wf", [{"type": "tap_xy", "x": 9, "y": 2}])
        self.w._ensure_runtime_entry("timer_wf", self.w.cfg_wf.WORKFLOWS["timer_wf"])
        rt = self.w.state.workflows["timer_wf"]
        rt["enabled"] = True
        rt["next_due_ts"] = time.time() - 1
        taps = []

        def tap(x, y, **kwargs):
            taps.append(x)
            if x == 1:
                self.assertTrue(self.w.queue_run("urgent_wf", priority="urgent", source="a feature"))
            return True

        self.w.tap.side_effect = tap
        self.w._scheduler_tick()
        self.assertEqual(taps, [1])                    # yielded before step 2
        self.assertEqual((rt["last_status"], rt["run_count"]), ("ok", 1))
        self.assertNotIn("timer_wf", self.w._triggers)  # not retried by the queue
        self.assertGreater(rt["next_due_ts"], time.time() + 500)
        self.assertIn("urgent_wf", self.w._triggers)
        self.w._scheduler_tick()
        self.assertEqual(taps, [1, 9])

    def test_retry_keeps_origin_priority_claim_and_records_hits_once(self):
        self.add("rotation", [
            {"type": "claim_founders"},
            {"type": "tap_xy", "x": 1, "y": 2},
            {"type": "tap_xy", "x": 2, "y": 2},
        ], yield_urgent=True)
        self.add("blocker", [{"type": "tap_xy", "x": 90, "y": 2}])
        queued = [False]
        taps = []

        def tap(x, y, **kwargs):
            taps.append(x)
            if x == 1 and not queued[0]:
                queued[0] = True
                self.assertTrue(self.w.queue_run("blocker", priority="urgent", source="a feature"))
            return True

        self.w.tap.side_effect = tap
        with patch("features.founders.claim", return_value=1):
            self.assertTrue(self.w.queue_run("rotation", priority="urgent", expires_s=300,
                                             source="a feature", claim_token="tok"))
            self.w._scheduler_tick()
            entry = self.w._triggers["rotation"]
            self.assertEqual((entry["state"], entry["origin"], entry["priority"], entry["claim_token"]),
                             ("queued", "feature", "urgent", "tok"))
            self.assertEqual((entry["yield_retries"], entry["attempts"]), (1, 1))
            rt = self.w.state.workflows["rotation"]
            self.assertEqual((rt["last_status"], rt["run_count"]), ("yielded", 0))
            self.assertEqual(rt.get("hits_today", 0), 0)
            self.assertIn("rotation", self.w.state.workflows_waiting)
            self.assertIn("rotation", self.w.state.workflows_waiting_since)
            self.assertIn("rotation", self.w.state.workflows_waiting_urgent)
            self.w._scheduler_tick()
        self.assertEqual(taps, [1, 90, 1, 2])
        self.assertEqual((rt["last_status"], rt["run_count"]), ("ok", 1))
        self.assertEqual((rt["hits_today"], rt["last_hit"]), (1, "claimed 1 Founders bundle(s)"))
        self.assertEqual(rt["trigger_last_outcome"], "ran (ok)")
        self.assertIsNone(self.w.state.delve_claim_token)
        self.assertEqual(self.w._triggers, {})
        for key in ("workflows_waiting", "workflows_waiting_since"):
            self.assertNotIn("rotation", getattr(self.w.state, key))
        self.assertNotIn("rotation", self.w.state.workflows_waiting_urgent)

    def test_pause_holds_the_retry_and_expiry_finishes_it_as_ok(self):
        self.add("rotation", [
            {"type": "tap_xy", "x": 1, "y": 2},
            {"type": "tap_xy", "x": 2, "y": 2},
        ], yield_urgent=True)
        self.add("blocker", [{"type": "tap_xy", "x": 90, "y": 2}])
        taps = []

        def tap(x, y, **kwargs):
            taps.append(x)
            if x == 1:
                self.assertTrue(self.w.queue_run("blocker", priority="urgent", source="a feature"))
            return True

        self.w.tap.side_effect = tap
        self.assertTrue(self.w.queue_run("rotation", priority="urgent", expires_s=300,
                                         source="a feature"))
        self.w._scheduler_tick()
        self.assertEqual(taps, [1])                    # yielded before step 2
        self.w.state.automation_paused = True
        self.w._scheduler_tick()
        self.assertEqual(taps, [1])                    # nothing runs while paused
        self.assertEqual(self.w._triggers["rotation"]["state"], "queued")
        self.assertIn("rotation", self.w.state.workflows_waiting)
        self.w.state.automation_paused = False
        self.w._triggers["rotation"]["since"] -= 301
        self.w._scheduler_tick()
        self.assertEqual(taps, [1, 90])                # rotation expired; blocker ran
        self.assertNotIn("rotation", self.w._triggers)
        rt = self.w.state.workflows["rotation"]
        self.assertEqual((rt["last_status"], rt["run_count"]), ("ok", 1))
        self.assertTrue(any("trigger 'rotation'" in m and "expired after" in m
                            and "finished as ok" in m for m in self.logs), self.logs)

    def test_a_busy_attempt_after_the_first_pass_does_not_hide_that_it_ran(self):
        self.add("rotation", [
            {"type": "tap_xy", "x": 1, "y": 2},
            {"type": "tap_xy", "x": 2, "y": 2},
        ], yield_urgent=True)
        self.add("blocker", [{"type": "tap_xy", "x": 90, "y": 2}])

        def tap(x, y, **kwargs):
            if x == 1:
                self.assertTrue(self.w.queue_run("blocker", priority="urgent", source="a feature"))
            return True

        self.w.tap.side_effect = tap
        self.assertTrue(self.w.queue_run("rotation", priority="urgent", expires_s=300,
                                         source="a feature"))
        self.w._scheduler_tick()                        # taps once, then gives way
        self.w._triggers["rotation"]["last"] = "busy"   # a later attempt found the lock taken
        self.w._triggers["rotation"]["since"] -= 301
        self.w._scheduler_tick()
        rt = self.w.state.workflows["rotation"]
        self.assertEqual((rt["last_status"], rt["run_count"]), ("ok", 1))

    def test_an_expired_retry_finishes_ok_once_and_keeps_the_newer_request(self):
        self.add("rotation", [
            {"type": "claim_founders"},
            {"type": "tap_xy", "x": 11, "y": 2},
            {"type": "tap_xy", "x": 12, "y": 2},
        ], yield_urgent=True)
        self.add("blocker", [{"type": "tap_xy", "x": 99, "y": 2}])
        taps = []
        claims = []
        self.w.tap.side_effect = lambda x, y, **kw: taps.append(x) or True
        clock, clock_patch = self.fake_clock(4000.0)

        def claim(cancelled=None, log=None):
            claims.append(1)
            if len(claims) == 1:                      # coalesce a newer request while running
                self.assertTrue(self.w.queue_run("blocker", priority="urgent", source="a feature"))
                self.assertTrue(self.w.queue_run("rotation", priority="urgent", expires_s=300,
                                                 source="a feature"))
            return 1

        with patch("features.founders.claim", side_effect=claim), clock_patch:
            self.assertTrue(self.w.queue_run("rotation", priority="urgent", expires_s=60,
                                             source="a feature"))
            self.w._scheduler_tick()
            entry = self.w._triggers["rotation"]
            self.assertEqual((entry["last"], entry["yield_retries"], entry["attempts"]),
                             ("yielded", 1, 1))
            self.assertIsNotNone(entry["again"])
            self.assertEqual(entry["yield_hits"], ["claimed 1 Founders bundle(s)"])
            rt = self.w.state.workflows["rotation"]
            self.assertEqual((rt["last_status"], rt["run_count"]), ("yielded", 0))

            clock[0] = 4061.0                        # retry expires while the blocker runs
            self.w._scheduler_tick()
            self.assertEqual(taps, [99])
            rt = self.w.state.workflows["rotation"]
            self.assertEqual((rt["last_status"], rt["run_count"], rt["hits_today"]), ("ok", 1, 1))
            self.assertEqual(rt["last_hit"], "claimed 1 Founders bundle(s)")
            self.assertTrue(any("trigger 'rotation'" in m and "expired after" in m
                                and "finished as ok; one more run queued" in m
                                for m in self.logs), self.logs)
            entry = self.w._triggers["rotation"]
            self.assertEqual((entry["state"], entry["yield_retries"], entry["attempts"]),
                             ("queued", 0, 0))

            self.w._scheduler_tick()                 # the coalesced request still runs
            self.assertEqual(taps, [99, 11, 12])
            rt = self.w.state.workflows["rotation"]
            self.assertEqual((rt["last_status"], rt["run_count"], rt["hits_today"]), ("ok", 2, 2))
            self.assertEqual(self.w._triggers, {})

    def test_auto_off_cancels_a_running_rotation_instead_of_retrying(self):
        self.add("rotation", [
            {"type": "tap_xy", "x": 1, "y": 2},
            {"type": "tap_xy", "x": 2, "y": 2},
        ], yield_urgent=True, enabled_default=True)
        taps = []

        def tap(x, y, **kwargs):
            taps.append(x)
            if x == 1:
                self.w.toggle_wf("rotation")
            return True

        self.w.tap.side_effect = tap
        with patch.object(self.w, "_save_auto"):
            self.assertTrue(self.w.queue_run("rotation", priority="urgent", source="a feature"))
            self.w._scheduler_tick()
        self.assertEqual(taps, [1])
        self.assertEqual(self.w._triggers, {})
        rt = self.w.state.workflows["rotation"]
        self.assertEqual((rt["last_status"], rt["run_count"]), ("cancelled", 0))
        self.assertEqual(rt["trigger_last_outcome"], "ran (cancelled)")

    def test_two_yielding_workflows_do_not_loop_on_each_other(self):
        for slug, x in (("first", 1), ("second", 2)):
            self.add(slug, [
                {"type": "tap_xy", "x": x, "y": 2},
                {"type": "tap_xy", "x": x + 10, "y": 2},
            ], yield_urgent=True)
        taps = []
        self.w.tap.side_effect = lambda x, y, **kwargs: taps.append(x) or True
        self.assertTrue(self.w.queue_run("first", priority="urgent", source="a feature"))
        self.assertTrue(self.w.queue_run("second", priority="urgent", source="a feature"))
        for _ in range(5):
            self.w._scheduler_tick()
        self.assertEqual(taps, [2, 12, 1, 11])
        self.assertEqual(self.w._triggers, {})
        for slug in ("first", "second"):
            rt = self.w.state.workflows[slug]
            self.assertEqual((rt["last_status"], rt["run_count"]), ("ok", 1), slug)


class ManualRunQueueTests(unittest.TestCase):
    """A dashboard Run click lives on the trigger queue: queued while another
    workflow runs or a feature holds the action lock, retried, coalesced,
    expiring after MANUAL_EXPIRES_S, and still manual (lock at start, Auto off
    does not matter)."""
    setUp = TriggerQueueTests.setUp

    def helper(self, *slugs):
        for slug in slugs:
            self.w.cfg_wf.WORKFLOWS[slug] = {"name": slug.title(),
                                             "steps": [dict(TAP, x=len(slug))]}

    def make_ready(self, slug):
        self.w._triggers[slug]["retry_at"] = 0.0

    def toasts(self):
        return [c.args[0] for c in self.w._push_toast.call_args_list]

    def test_a_click_while_another_workflow_runs_queues_and_runs_after_it(self):
        self.helper("first", "second")
        self.w.cfg_wf.WORKFLOWS["first"].update(enabled_default=True, triggers=[{"every_s": 60}])
        self.w._ensure_runtime_entry("first", self.w.cfg_wf.WORKFLOWS["first"])
        rt = self.w.state.workflows["first"]
        rt["enabled"] = True
        rt["next_due_ts"] = time.time() - 1
        taps = []

        def tap(x, y, **kwargs):
            taps.append(x)
            if x == len("first"):
                self.assertEqual(self.w.state.workflows_running, "first")
                self.assertTrue(self.w.manual_trigger("second"))
            return True

        self.w.tap.side_effect = tap
        self.w._scheduler_tick()
        self.assertEqual(taps, [5])                      # first ran; the click is queued
        self.assertIn("second", self.w._triggers)
        self.assertTrue(self.w._triggers["second"]["manual"])
        self.assertIn("second", self.w.state.workflows_waiting)
        self.assertNotIn("second", self.w.state.workflows_waiting_urgent)
        self.assertTrue(any("queued" in m and "waits for 'first'" in m for m in self.logs), self.logs)
        self.assertTrue(any("queued" in t for t in self.toasts()), self.toasts())
        self.assertFalse(any("try again" in t for t in self.toasts()))
        self.w._scheduler_tick()
        self.assertEqual(taps, [5, 6])
        self.assertNotIn("second", self.w._triggers)
        self.assertNotIn("second", self.w.state.workflows_waiting)
        self.assertEqual(self.w.state.workflows["second"]["run_count"], 1)
        self.assertTrue(any("manual 'second' ran after" in m for m in self.logs), self.logs)

    def test_the_start_log_names_a_manual_origin(self):
        self.helper("t")
        self.assertTrue(self.w.manual_trigger("t"))
        self.w._scheduler_tick()
        self.assertIn("[WF:t] starting (1 step(s), manual)", self.logs)

    def test_a_click_while_a_feature_holds_the_lock_is_retried_not_lost(self):
        self.helper("arch_read")
        self.assertTrue(self.w.manual_trigger("arch_read"))
        self.assertIn("arch_read", self.w.state.workflows_waiting)
        with self.w.state.ingame_action_lock:
            self.w._scheduler_tick()
            self.assertEqual(self.w.state.workflows["arch_read"]["last_status"], "busy")
            self.assertEqual(self.w._triggers["arch_read"]["last"], "busy")
            self.assertIn("arch_read", self.w._triggers)
            self.assertIn("arch_read", self.w.state.workflows_waiting)
            self.w.tap.assert_not_called()
        self.make_ready("arch_read")
        self.w._scheduler_tick()
        self.w.tap.assert_called_once()
        self.assertEqual(self.w.state.workflows["arch_read"]["last_status"], "ok")
        self.assertNotIn("arch_read", self.w._triggers)
        self.assertNotIn("arch_read", self.w.state.workflows_waiting)
        self.assertTrue(any("manual 'arch_read' ran after" in m and "attempt(s)" in m
                            for m in self.logs), self.logs)

    def test_a_second_click_while_queued_does_not_duplicate(self):
        self.helper("t")
        self.w.state.workflows_running = "other"
        self.assertTrue(self.w.manual_trigger("t"))
        before = self.w._triggers["t"]["since"]
        self.assertTrue(self.w.manual_trigger("t"))
        self.assertEqual(list(self.w._triggers), ["t"])
        self.assertEqual(self.w._triggers["t"]["since"], before)
        self.assertIsNone(self.w._triggers["t"]["again"])
        self.assertTrue(any("already queued" in m for m in self.logs), self.logs)
        self.assertTrue(any("already queued" in t for t in self.toasts()), self.toasts())
        self.w.state.workflows_running = None
        self.w._scheduler_tick()
        self.w.tap.assert_called_once()

    def test_a_click_on_a_queued_trigger_keeps_manual_semantics_and_lifetime(self):
        self.helper("t")
        self.assertTrue(self.w.queue_run("t", expires_s=30))
        entry = self.w._triggers["t"]
        entry["since"] -= 25                         # 25 s of its 30 s trigger lifetime used
        self.assertTrue(self.w.manual_trigger("t"))
        self.assertTrue(entry["manual"])
        self.assertEqual(entry["source"], "dashboard")
        self.assertEqual(entry["priority"], "normal")
        self.assertGreaterEqual(entry["expires_s"], self.w.MANUAL_EXPIRES_S)
        before = entry["since"]
        self.assertTrue(self.w.manual_trigger("t"))  # repeated click: no new clock
        self.assertEqual(entry["since"], before)
        seen = {}
        real = self.w._run_workflow

        def spy(slug, wf, manual=False, triggered=False, origin=None):
            seen.update(manual=manual, triggered=triggered)
            return real(slug, wf, manual=manual, triggered=triggered)

        self.w._run_workflow = spy
        self.w._scheduler_tick()
        self.assertEqual(seen, {"manual": True, "triggered": False})
        self.w.tap.assert_called_once()

    def test_a_manual_click_while_a_trigger_runs_keeps_its_own_lifetime_on_busy(self):
        self.helper("t")
        self.assertTrue(self.w.queue_run("t", priority="urgent", expires_s=30))
        entry = self.w._triggers["t"]
        entry["state"] = "running"
        entry["claim_token"] = "claim"
        entry["since"] -= 100                        # trigger clock past its 30 s limit
        self.w._queue_executing[0] = "t"
        self.assertTrue(self.w.manual_trigger("t"))
        self.assertTrue(entry["again"]["manual"])
        self.assertFalse(entry["manual"])
        self.w._trigger_result("t", "busy")
        self.assertTrue(entry["manual"])
        self.assertEqual(entry["priority"], "urgent")
        self.assertEqual(entry["claim_token"], "claim")
        self.assertGreaterEqual(entry["expires_s"], self.w.MANUAL_EXPIRES_S)
        self.assertLess(self.w._trigger_age(entry, time.time()), 5.0)
        self.assertEqual(entry["state"], "queued")

    def test_a_click_for_a_reserved_waiting_workflow_does_not_queue_an_extra_run(self):
        self.helper("aa", "bbb")
        taps = []

        def tap(x, y, **kwargs):
            taps.append(x)
            if x == len("aa"):
                self.assertEqual(self.w._triggers["bbb"]["state"], "running")  # reserved
                self.assertTrue(self.w.manual_trigger("bbb"))
            return True

        self.w.tap.side_effect = tap
        self.assertTrue(self.w.manual_trigger("aa"))
        self.assertTrue(self.w.manual_trigger("bbb"))
        self.w._scheduler_tick()
        self.assertEqual(taps, [2, 3])               # each ran once, no third run
        self.assertEqual(self.w._triggers, {})
        self.assertTrue(any("already queued" in m for m in self.logs), self.logs)

    def test_a_trigger_for_a_reserved_waiting_workflow_does_not_queue_an_extra_run(self):
        self.helper("aa", "bbb")
        taps = []

        def tap(x, y, **kwargs):
            taps.append(x)
            if x == len("aa"):
                self.assertTrue(self.w.queue_run("bbb"))
            return True

        self.w.tap.side_effect = tap
        self.assertTrue(self.w.queue_run("aa"))
        self.assertTrue(self.w.queue_run("bbb"))
        self.w._scheduler_tick()
        self.assertEqual(taps, [2, 3])               # each ran once, no third run
        self.assertEqual(self.w._triggers, {})

    def test_a_click_that_expires_while_an_earlier_run_holds_the_queue_does_not_start(self):
        self.helper("aa", "bbb")
        taps = []

        def tap(x, y, **kwargs):
            taps.append(x)
            if x == len("aa"):
                self.w._triggers["bbb"]["since"] -= self.w.MANUAL_EXPIRES_S + 1
            return True

        self.w.tap.side_effect = tap
        self.assertTrue(self.w.manual_trigger("aa"))
        self.assertTrue(self.w.manual_trigger("bbb"))
        self.w._scheduler_tick()
        self.assertEqual(taps, [2])                  # bbb expired before its turn
        self.assertEqual(self.w._triggers, {})
        self.assertTrue(any("manual 'bbb' expired after" in m for m in self.logs), self.logs)
        self.assertNotIn("bbb", self.w.state.workflows_waiting)

    def test_a_click_for_the_running_target_queues_one_more_run(self):
        self.helper("t")
        calls = []

        def tap_and_click(*args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                self.assertTrue(self.w.manual_trigger("t"))
                self.assertTrue(self.w.manual_trigger("t"))
            return True

        self.w.tap.side_effect = tap_and_click
        self.assertTrue(self.w.manual_trigger("t"))
        self.w._scheduler_tick()
        self.assertEqual(len(calls), 1)
        self.assertIn("t", self.w._triggers)
        self.assertTrue(self.w._triggers["t"]["manual"])
        self.assertIsNone(self.w._triggers["t"]["again"])
        self.w._scheduler_tick()
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.w._triggers, {})

    def test_a_queued_click_expires_after_its_limit_and_logs(self):
        self.helper("t")
        self.assertTrue(self.w.manual_trigger("t"))
        self.w._triggers["t"]["since"] -= self.w.MANUAL_EXPIRES_S + 1
        self.w._scheduler_tick()
        self.assertEqual(self.w._triggers, {})
        self.w.tap.assert_not_called()
        self.assertTrue(any("manual 't' expired after" in m and "-> dropped" in m
                            for m in self.logs), self.logs)
        self.assertNotIn("t", self.w.state.workflows_waiting)

    def test_a_manual_run_queues_even_with_auto_off(self):
        self.helper("t")
        self.w.cfg_wf.WORKFLOWS["t"].update(enabled_default=False, triggers=[{"every_s": 60}])
        self.w._ensure_runtime_entry("t", self.w.cfg_wf.WORKFLOWS["t"])
        self.assertFalse(self.w.state.workflows["t"]["enabled"])
        self.assertTrue(self.w.manual_trigger("t"))
        self.w._scheduler_tick()
        self.assertEqual(self.w.state.workflows["t"]["run_count"], 1)
        self.assertEqual(self.w._triggers, {})

    def test_pause_postpones_a_queued_click_and_stops_its_expiry_clock(self):
        self.helper("t")
        self.w.state.automation_paused = True
        self.assertTrue(self.w.manual_trigger("t"))
        entry = self.w._triggers["t"]
        self.w._scheduler_tick()
        self.w.tap.assert_not_called()
        self.assertEqual(entry["state"], "queued")
        self.assertIn("t", self.w.state.workflows_waiting)
        self.w._pause_clock["since"] -= 3600          # an hour paused
        entry["since"] -= 3600
        self.w._scheduler_tick()
        self.assertEqual(self.w._triggers["t"]["state"], "queued")
        self.w.state.automation_paused = False
        self.w._scheduler_tick()
        self.w.tap.assert_called_once()
        self.assertEqual(self.w._triggers, {})

    def test_pause_during_a_long_running_workflow_keeps_a_queued_click_from_expiring(self):
        self.helper("aa", "bbb")
        taps = []
        self.assertTrue(self.w.manual_trigger("aa"))
        self.assertTrue(self.w.manual_trigger("bbb"))
        entry = self.w._triggers["bbb"]

        def tap(x, y, **kwargs):
            taps.append(x)
            if x == len("aa"):
                # aa ran for 700 s: bbb would be past its 600 s limit, but the
                # pause command at t=10 and resume at t=650 (640 s paused,
                # recorded before any tick) leave it only 60 s unpaused.
                entry["since"] -= 700
                start = entry["since"]
                self.w.state.automation_paused = True
                self.w.note_pause_change(start + 10.0)
                self.w.state.automation_paused = False
                self.w.note_pause_change(start + 650.0)
                self.assertLess(self.w._trigger_age(entry, start + 650.0), 20.0)
            return True

        self.w.tap.side_effect = tap
        self.w._scheduler_tick()
        self.assertEqual(taps, [2, 3])
        self.assertEqual(self.w._triggers, {})

    def test_a_click_without_the_game_is_retried_not_lost(self):
        self.helper("t")
        self.w.is_game_running.return_value = False
        self.assertTrue(self.w.manual_trigger("t"))
        self.w._scheduler_tick()
        self.assertEqual(self.w._triggers["t"]["last"], "no_game")
        self.assertGreater(self.w._triggers["t"]["retry_at"], time.time() + 20)
        self.w.is_game_running.return_value = True
        self.make_ready("t")
        self.w._scheduler_tick()
        self.assertEqual(self.w.state.workflows["t"]["run_count"], 1)

    def test_a_manual_click_keeps_manual_semantics(self):
        self.w.cfg_wf.WORKFLOWS["manual_wf"] = {
            "name": "Manual", "triggers": [], "enabled_default": False,
            "steps": [dict(TAP, x=7)]}
        seen = {}
        real = self.w._run_workflow

        def spy(slug, wf, manual=False, triggered=False, origin=None):
            seen.update(slug=slug, manual=manual, triggered=triggered)
            return real(slug, wf, manual=manual, triggered=triggered)

        self.w._run_workflow = spy
        self.assertTrue(self.w.manual_trigger("manual_wf"))
        self.w._scheduler_tick()
        self.assertEqual(seen, {"slug": "manual_wf", "manual": True, "triggered": False})
        self.assertEqual(self.w.tap.call_args.args, (7, 2))
        self.assertEqual(self.w.state.workflows["manual_wf"]["run_count"], 1)

    def test_queue_order_is_urgent_then_manual_click_then_normal_trigger(self):
        self.helper("mt", "nt", "ut")
        self.w.state.workflows_running = "other"
        self.assertTrue(self.w.manual_trigger("mt"))
        self.assertTrue(self.w.queue_run("nt"))
        self.assertTrue(self.w.queue_run("ut", priority="urgent"))
        now = time.time()
        for entry in self.w._triggers.values():
            entry["since"] = now
        self.assertEqual(self.w._drain_manual_queue(), ["ut", "mt", "nt"])


class TriggerValidationTests(unittest.TestCase):
    @staticmethod
    def wf(*steps):
        return {"steps": list(steps)}

    @staticmethod
    def trig(target, **extra):
        return {"type": "trigger_workflow", "target": target, **extra}

    def test_fields_are_checked(self):
        ok = {"a": self.wf(self.trig("b", priority="urgent", expires_s=300)), "b": self.wf()}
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
            "pair": {"a": self.wf(self.trig("b")), "b": self.wf(self.trig("a"))},
            "behind if": {"a": self.wf({"type": "if", "branches": [
                {"condition": {"kind": "last_step_ok"}, "steps": [self.trig("b")]}]}),
                "b": self.wf(self.trig("a"))},
            "through call": {"a": self.wf({"type": "call_workflow", "target": "h"}),
                             "h": self.wf(self.trig("b")),
                             "b": self.wf(self.trig("a"))},
            "in else": {"a": self.wf({"type": "if", "branches": [], "else_steps": [self.trig("a")]})},
        }
        for name, data in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, "trigger cycle"):
                validate_workflows(data)

    def test_disabled_steps_and_acyclic_fan_out_are_accepted(self):
        validate_workflows({"a": self.wf(self.trig("b"), self.trig("c")),
                            "b": self.wf(self.trig("c"), dict(self.trig("a"), _disabled=True)),
                            "c": self.wf(TAP)})


class WatcherTriggerTests(unittest.TestCase):
    setUp = TriggerQueueTests.setUp
    helper = TriggerQueueTests.helper
    make_ready = TriggerQueueTests.make_ready
    assert_not_waiting = TriggerQueueTests.assert_not_waiting

    def add(self, slug, triggers, enabled=True, **extra):
        wf = {"enabled_default": enabled, "triggers": triggers, "steps": [dict(TAP, x=3)], **extra}
        self.w.cfg_wf.WORKFLOWS[slug] = wf
        rt = self.w._new_runtime_entry(wf)
        self.w.state.workflows[slug] = rt
        return wf, rt

    def test_a_hit_queues_each_matching_workflow_with_its_trigger_fields(self):
        self.add("floor_manager", [{"every_s": 30},
                                   {"watcher": "star_buff_start", "priority": "urgent",
                                    "expires_s": 60.0, "cooldown_s": 30.0}])
        self.add("other", [{"watcher": "star_buff_start"}])
        self.add("unrelated", [{"watcher": "exp_buff"}])
        self.w.on_watcher_hit("star_buff_start", "started")
        self.assertEqual(set(self.w._triggers), {"floor_manager", "other"})
        entry = self.w._triggers["floor_manager"]
        self.assertEqual((entry["priority"], entry["expires_s"], entry["source"]),
                         ("urgent", 60.0, "watcher star_buff_start"))
        self.assertEqual((self.w._triggers["other"]["priority"],
                          self.w._triggers["other"]["expires_s"],
                          self.w._triggers["other"]["source"]),
                         ("normal", self.w.TRIGGER_EXPIRES_S, "watcher star_buff_start"))

    def test_the_start_log_names_a_watcher_origin_instead_of_manual(self):
        self.add("floor_manager", [{"watcher": "buff_bomb_recharge", "cooldown_s": 0.0}])
        self.w.on_watcher_hit("buff_bomb_recharge", "hit")
        self.w._scheduler_tick()
        self.assertIn("[WF:floor_manager] starting (1 step(s), watcher)", self.logs)
        self.assertFalse(any("starting (1 step(s), manual)" in m for m in self.logs), self.logs)

    def test_the_start_log_names_a_timer_origin(self):
        _, rt = self.add("timer_wf", [{"every_s": 60}])
        rt["next_due_ts"] = time.time() - 1
        self.w._scheduler_tick()
        self.assertIn("[WF:timer_wf] starting (1 step(s), timer)", self.logs)
        self.assertNotIn("[WF:timer_wf] starting (1 step(s), manual)", self.logs)

    def test_restored_worker_workflow_starts_on_its_watcher_hit(self):
        from config import config_workflows
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "config").mkdir()
            (root / "temp").mkdir()
            (root / "config" / "user_workflows.json").write_text(json.dumps({
                "keep": {"triggers": [], "steps": [dict(TAP)]}}))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                with patch.object(config_workflows, "BASE_DIR", root):
                    loaded = config_workflows.load_workflow_definitions()
            self.assertIn("lootbug", loaded)
            (root / "temp" / "workflow_auto.json").write_text(
                json.dumps({"lootbug": True}))
            self.w.cfg_wf = types.SimpleNamespace(
                WORKFLOWS=loaded, load_workflow_definitions=Mock(return_value=loaded))
            self.w.s.TEMP_DIR = root / "temp"
            with patch("features.lootbug.buy", return_value="no_lootbug") as buy:
                self.w.on_watcher_hit("lootbug_visible", "buy dialog")
                self.w._scheduler_tick()
            buy.assert_called_once()
            self.assertEqual(self.w.state.workflows["lootbug"]["run_count"], 1)
            self.assertEqual(self.w.state.workflows["lootbug"]["last_status"], "ok")

    def test_off_blocks_a_watcher_hit_but_a_direct_queue_still_runs(self):
        wf, rt = self.add("w", [{"watcher": "x", "cooldown_s": 30.0}], enabled=False)
        self.w.on_watcher_hit("x", "hit")
        self.assertEqual(self.w._triggers, {})
        self.assertNotIn("watcher_fired_ts", rt)
        self.assertTrue(self.w.queue_run("w", source="feature"))
        self.assertIn("w", self.w._triggers)

    def test_workflow_without_triggers_ignores_a_watcher_hit_but_still_runs_manually(self):
        wf, rt = self.add("on_demand", [])
        self.w.on_watcher_hit("x", "hit")
        self.assertEqual(self.w._triggers, {})
        self.assertNotIn("watcher_fired_ts", rt)
        self.w.tap.assert_not_called()
        self.assertTrue(self.w.manual_trigger("on_demand"))
        self.w._scheduler_tick()
        self.w.tap.assert_called_once()
        self.assertEqual((rt["run_count"], rt["last_status"]), (1, "ok"))

    def test_notices_more_continuation_keeps_watcher_origin_and_auto_off_stops_it(self):
        self.add("notices", [{"watcher": "notice_visible", "cooldown_s": 0.0}],
                 steps=[{"type": "dismiss_notices"}])
        with patch("features.notices.dismiss", return_value="more") as dismiss:
            self.w.on_watcher_hit("notice_visible", "notice")
            self.w._scheduler_tick()
            pending = self.w._triggers.get("notices")
            self.assertIsNotNone(pending)
            self.assertEqual((pending["origin"], pending["manual"]), ("watcher", False))
            with patch.object(self.w, "_save_auto"):
                self.w.toggle_wf("notices")
            self.w._scheduler_tick()
        dismiss.assert_called_once()

    def test_notices_more_continuation_stays_manual(self):
        self.add("notices", [{"watcher": "notice_visible", "cooldown_s": 0.0}],
                 enabled=False, steps=[{"type": "dismiss_notices"}])
        with patch("features.notices.dismiss", side_effect=["more", "dismissed"]) as dismiss:
            self.assertTrue(self.w.manual_trigger("notices"))
            self.w._scheduler_tick()
            pending = self.w._triggers.get("notices")
            self.assertIsNotNone(pending)
            self.assertEqual((pending["origin"], pending["manual"]), ("manual", True))
            self.assertEqual(pending["expires_s"], 60.0)
            self.w._scheduler_tick()
        self.assertEqual(dismiss.call_count, 2)

    def test_converted_workflows_tap_nothing_when_game_is_not_running(self):
        from config import config_workflows as cw
        from features import watch_list

        pairs = (("lootbug", "lootbug_visible"), ("founders", "founders_crate"),
                 ("freebies", "freebie_gauge"), ("notices", "notice_visible"))
        self.w.cfg_wf.WORKFLOWS = {slug: cw.WORKFLOWS[slug] for slug, _ in pairs}
        self.w.is_game_running.return_value = False
        for slug, watcher in pairs:
            with self.subTest(slug=slug):
                wf = cw.WORKFLOWS[slug]
                self.assertIn(watcher, watch_list.names())
                self.assertTrue(any(t.get("watcher") == watcher
                                    for t in wf.get("triggers") or []))
                self.assertEqual(self.w._run_workflow(slug, wf), "no_game")
        self.w.tap.assert_not_called()
        self.assertFalse(self.w.state.ingame_action_lock.locked())

    def test_converted_watcher_hits_while_paused_start_nothing(self):
        pairs = (("lootbug", "lootbug_visible"), ("founders", "founders_crate"),
                 ("freebies", "freebie_gauge"), ("notices", "notice_visible"))
        for slug, watcher in pairs:
            self.add(slug, [{"watcher": watcher, "cooldown_s": 30.0}])
        self.w.state.automation_paused = True
        for _slug, watcher in pairs:
            self.w.on_watcher_hit(watcher, "hit")
        self.assertEqual(self.w._triggers, {})
        self.w.tap.assert_not_called()

    def test_pause_blocks_a_hit_without_starting_its_cooldown(self):
        wf, rt = self.add("w", [{"watcher": "x", "cooldown_s": 30.0}])
        self.w.state.automation_paused = True
        self.w.on_watcher_hit("x", "hit")
        self.assertEqual(self.w._triggers, {})
        self.assertNotIn("watcher_fired_ts", rt)
        self.w.state.automation_paused = False
        self.w.on_watcher_hit("x", "hit")
        self.assertIn("w", self.w._triggers)
        self.assertIn("x", rt["watcher_fired_ts"])

    def test_cooldown_defaults_to_15_s_and_rearms_after_it(self):
        wf, rt = self.add("w", [{"watcher": "x"}])
        with patch.object(self.w, "queue_run", return_value=True) as queued:
            self.w.on_watcher_hit("x", "one")
            self.w.on_watcher_hit("x", "two")
            queued.assert_called_once_with("w", priority="normal", expires_s=None,
                                           source="watcher x", origin="watcher", watcher_hit="one")
            rt["watcher_fired_ts"]["x"] -= 16
            self.w.on_watcher_hit("x", "three")
            self.assertEqual(queued.call_count, 2)

    def test_refused_queue_does_not_start_the_cooldown(self):
        wf, rt = self.add("w", [{"watcher": "x", "cooldown_s": 30.0}])
        with patch.object(self.w, "queue_run", return_value=False):
            self.w.on_watcher_hit("x", "hit")
        self.assertNotIn("x", rt.get("watcher_fired_ts", {}))

    def test_a_normal_trigger_is_listed_as_waiting_only_after_a_busy_attempt(self):
        self.helper("t")
        self.w.queue_run("t")
        self.assert_not_waiting("t")
        with self.w.state.ingame_action_lock:
            self.w._scheduler_tick()
        self.assertEqual(self.w.state.workflows["t"]["last_status"], "busy")
        self.assertIn("t", self.w.state.workflows_waiting)
        self.assertIn("t", self.w.state.workflows_waiting_since)
        self.assertNotIn("t", self.w.state.workflows_waiting_urgent)
        self.make_ready("t")
        self.w._scheduler_tick()
        self.assert_not_waiting("t")
        self.assertEqual(self.w.state.workflows["t"]["run_count"], 1)

    def test_the_start_log_names_a_feature_origin_instead_of_manual(self):
        self.helper("t")
        self.assertTrue(self.w.queue_run("t", source="a feature"))
        self.w._scheduler_tick()
        self.assertIn("[WF:t] starting (1 step(s), feature)", self.logs)
        self.assertFalse(any("starting (1 step(s), manual)" in m for m in self.logs), self.logs)

    def test_switch_off_cancels_then_drops_a_watcher_triggered_run(self):
        self.add("floor_manager", [{"watcher": "x", "cooldown_s": 0.0}],
                 steps=[dict(TAP, x=3), dict(TAP, x=4)])
        rt = self.w.state.workflows["floor_manager"]
        switched = [False]

        def tap(*args, **kwargs):
            if not switched[0]:
                switched[0] = True
                self.w.on_watcher_hit("x", "second")
                self.assertIn("floor_manager", self.w._triggers)
                self.w.toggle_wf("floor_manager")
            return True

        self.w.tap.side_effect = tap
        with patch.object(self.w, "_save_auto"):
            self.w.on_watcher_hit("x", "first")
            self.w._scheduler_tick()
            self.assertEqual(self.w.tap.call_count, 1)
            self.assertEqual(rt["last_status"], "cancelled")
            self.assertFalse(rt["enabled"])
            self.assertIn("floor_manager", self.w._triggers)
            self.w._scheduler_tick()
        self.assertEqual(self.w.tap.call_count, 1)
        self.assertEqual(self.w._triggers, {})
        self.assertEqual(rt["last_status"], "off")
        self.assertTrue(any("Auto is off -> dropped" in m for m in self.logs), self.logs)

    def test_switch_off_cancels_then_drops_a_watcher_queued_during_a_timer_run(self):
        self.add("timer_wf", [{"every_s": 60}, {"watcher": "x", "cooldown_s": 0.0}],
                 steps=[dict(TAP, x=3), dict(TAP, x=4)])
        rt = self.w.state.workflows["timer_wf"]
        rt["next_due_ts"] = time.time() - 1
        switched = [False]

        def tap(*args, **kwargs):
            if not switched[0]:
                switched[0] = True
                self.w.on_watcher_hit("x", "hit")
                self.assertIn("timer_wf", self.w._triggers)
                self.w.toggle_wf("timer_wf")
            return True

        self.w.tap.side_effect = tap
        with patch.object(self.w, "_save_auto"):
            self.w._scheduler_tick()
            self.assertEqual(self.w.tap.call_count, 1)
            self.assertEqual(rt["last_status"], "cancelled")
            self.assertFalse(rt["enabled"])
            self.assertIn("timer_wf", self.w._triggers)
            self.w._scheduler_tick()
        self.assertEqual(self.w.tap.call_count, 1)
        self.assertEqual(self.w._triggers, {})
        self.assertEqual(rt["last_status"], "off")

    def test_switch_off_drops_a_busy_watcher_run_when_the_lock_frees(self):
        wf, rt = self.add("floor_manager", [{"watcher": "x", "priority": "urgent", "cooldown_s": 0.0}])
        with self.w.state.ingame_action_lock:
            self.w.on_watcher_hit("x", "hit")
            self.w._scheduler_tick()
            self.assertEqual(rt["last_status"], "busy")
            self.assertIn("floor_manager", self.w.state.workflows_waiting_urgent)
            with patch.object(self.w, "_save_auto"):
                self.w.toggle_wf("floor_manager")
            self.w._scheduler_tick()
            self.assertIn("floor_manager", self.w._triggers)
            self.assert_not_waiting("floor_manager")
        self.make_ready("floor_manager")
        self.w._scheduler_tick()
        self.w.tap.assert_not_called()
        self.assertEqual(self.w._triggers, {})
        self.assertEqual(rt["last_status"], "off")
        self.assert_not_waiting("floor_manager")

    def test_switch_off_while_paused_drops_the_watcher_run_after_resume(self):
        wf, rt = self.add("floor_manager", [{"watcher": "x", "cooldown_s": 0.0}])
        self.w.on_watcher_hit("x", "hit")
        self.w.state.automation_paused = True
        self.w._scheduler_tick()
        with patch.object(self.w, "_save_auto"):
            self.w.toggle_wf("floor_manager")
        self.w.state.automation_paused = False
        self.w._scheduler_tick()
        self.w.tap.assert_not_called()
        self.assertEqual(self.w._triggers, {})
        self.assertEqual(rt["last_status"], "off")

    def test_explicit_queue_run_merged_into_a_watcher_entry_still_runs_with_auto_off(self):
        wf, rt = self.add("floor_manager", [{"watcher": "x", "cooldown_s": 0.0}])
        with self.w.state.ingame_action_lock:
            self.w.on_watcher_hit("x", "hit")
            self.assertTrue(self.w.queue_run("floor_manager", source="a feature"))
            self.assertEqual(self.w._triggers["floor_manager"]["origin"], "feature")
            with patch.object(self.w, "_save_auto"):
                self.w.toggle_wf("floor_manager")
        self.w._scheduler_tick()
        self.assertEqual(self.w.tap.call_count, 1)
        self.assertEqual(rt["last_status"], "ok")

    def test_manual_click_merged_into_a_watcher_entry_still_runs_with_auto_off(self):
        wf, rt = self.add("floor_manager", [{"watcher": "x", "cooldown_s": 0.0}])
        self.w.on_watcher_hit("x", "hit")
        self.assertTrue(self.w.manual_trigger("floor_manager"))
        self.assertEqual(self.w._triggers["floor_manager"]["origin"], "manual")
        with patch.object(self.w, "_save_auto"):
            self.w.toggle_wf("floor_manager")
        self.w._scheduler_tick()
        self.assertEqual(self.w.tap.call_count, 1)
        self.assertEqual(rt["last_status"], "ok")

    def test_an_explicit_again_survives_an_off_result(self):
        self.helper("t")
        now = time.time()
        for origin, manual in (("feature", False), ("manual", True)):
            with self.subTest(origin=origin):
                entry = self.w._new_trigger("watcher x", "normal", 60, now, origin="watcher")
                entry["state"] = "running"
                entry["again"] = self.w._new_trigger(
                    "dashboard" if manual else "a feature", "normal", 60, now,
                    manual=manual, origin=origin)
                self.w._triggers["t"] = entry
                self.w._trigger_result("t", "off")
                self.assertIn("t", self.w._triggers)
                self.assertEqual(self.w._triggers["t"]["state"], "queued")
                self.assertEqual(self.w._triggers["t"]["origin"], origin)

    def test_auto_off_between_the_due_check_and_the_start_drops_the_timer_run(self):
        wf, rt = self.add("w", [{"every_s": 60}], enabled=True)
        rt["next_due_ts"] = time.time() - 1
        with patch.object(self.w, "_wf_auto_enabled", side_effect=[True, True, True, False]):
            self.w._scheduler_tick()
        self.w.tap.assert_not_called()
        self.assertEqual(rt["last_status"], "off")
        self.assertTrue(any("Auto is off -> dropped" in m for m in self.logs), self.logs)

    def test_a_triggered_run_restarts_the_timer_clock(self):
        wf, rt = self.add("mixed", [{"every_s": 60}, {"watcher": "x"}])
        rt["next_due_ts"] = time.time() + 1000
        self.w.on_watcher_hit("x", "hit")
        self.w._scheduler_tick()
        self.assertEqual(rt["run_count"], 1)
        self.assertLess(rt["next_due_ts"], time.time() + 70)
        self.assertGreater(rt["next_due_ts"], time.time() + 50)


class WatcherHitFallbackTests(unittest.TestCase):
    """A watcher-started run that only sent inputs, or only noted the
    close-menu if, records the watcher's own hit text."""
    setUp = TriggerQueueTests.setUp

    def run_hit(self, slug, watcher, hit, steps=None, expect_hit=True, expect_last=None):
        from config import config_workflows as cw
        wf = dict(cw.WORKFLOWS[slug])
        if steps is not None:
            wf["steps"] = wf["steps"][:steps]
        self.w.cfg_wf.WORKFLOWS = {slug: wf}
        self.w.state.workflows[slug] = self.w._new_runtime_entry(wf, slug)
        self.w.state.workflows[slug]["enabled"] = True
        self.w.get_screen.return_value = (object(), 900, 1600)
        self.w.find_template.return_value = {"found": True, "score": 1.0, "cx": 10, "cy": 20}

        def fake_tap(*_args, **_kwargs):
            self.w._lock_at_input()
            return True

        def fake_click(_step, _wf):
            return self.w.tap(1, 2)

        self.w.tap.side_effect = fake_tap
        with patch.dict(self.w._STEP_EXECUTORS, {"click_template": fake_click}):
            self.w.on_watcher_hit(watcher, hit)
            self.w._scheduler_tick()
        rt = self.w.state.workflows[slug]
        self.assertEqual(rt["last_status"], "ok")
        self.assertEqual(rt["run_count"], 1)
        if expect_hit:
            self.assertEqual(rt["hits_today"], 1)
            self.assertEqual(rt["last_hit"], expect_last or hit)
        else:
            self.assertEqual(rt.get("hits_today", 0), 0)
            self.assertFalse(rt.get("last_hit"))
        self.w.tap.assert_called()

    def test_stats_panel_open_records_the_watcher_hit(self):
        self.run_hit("stats_panel_open", "stats_panel_closed", "stats panel collapsed")

    def test_challenge_claim_close_menu_only_records_the_watcher_hit(self):
        self.run_hit("challenge_claim", "challenge_ready", "challenge ready", steps=1)

    def test_buff_totem_close_menu_only_records_the_watcher_hit(self):
        self.run_hit("buff_totem", "buff_bomb_recharge", "bomb recharge buff", steps=1)

    def test_freebies_visit_records_no_hit_and_a_claim_records_its_own(self):
        for outcome, expected in (
            ("visited", False), ("full_not_claimed", False), ("claimed", True),
        ):
            with self.subTest(outcome=outcome):
                self.w._triggers.clear()
                def claim(cancelled=None, log=None, outcome=outcome):
                    self.w.tap(1, 2)       # the visit sends input
                    return outcome
                with patch("features.freebies.claim", side_effect=claim):
                    self.run_hit("freebies", "freebie_gauge", "freebie gauge ready",
                                 expect_hit=expected,
                                 expect_last="freebies claimed" if expected else None)

    def test_rerun_without_a_later_tap_records_no_hit(self):
        from config import config_workflows as cw
        wf = dict(cw.WORKFLOWS["stats_panel_open"])
        self.w.cfg_wf.WORKFLOWS = {"stats_panel_open": wf}
        self.w.get_screen.return_value = (object(), 900, 1600)

        def fake_tap(*_args, **_kwargs):
            self.w._lock_at_input()     # another input won: this pass reruns
            return True

        passes = []

        def fake_click(_step, _wf):
            passes.append(1)
            return self.w.tap(1, 2) if len(passes) == 1 else True

        self.w.tap.side_effect = fake_tap
        with patch.object(self.w, "_active_inputs", side_effect=[0, 1]), \
                patch.dict(self.w._STEP_EXECUTORS, {"click_template": fake_click}):
            self.w.on_watcher_hit("stats_panel_closed", "stats panel collapsed")
            self.w._scheduler_tick()
        rt = self.w.state.workflows["stats_panel_open"]
        self.assertEqual(len(passes), 2)
        self.assertEqual((rt["last_status"], rt["run_count"]), ("ok", 1))
        self.assertEqual(rt.get("hits_today", 0), 0)
        self.assertFalse(rt.get("last_hit"))


if __name__ == "__main__":
    unittest.main()
