"""Owner 2026-12-13: "change the workflow engine to lock at first tap".

A scheduled workflow runs its checks without the action lock and takes it at
its first input (core.tapper's lock hook -> workflows._lock_at_input)."""
import threading
import unittest
from unittest.mock import Mock, patch

import test_workflow_safety as safety

HIT = {"found": True, "score": 1, "cx": 10, "cy": 20, "angle": 0, "rotations_tried": 1}
CLICK = {"type": "click_template", "template": "x"}


class LockAtInputTest(unittest.TestCase):
    def setUp(self):
        safety.WorkflowSafetyTests.setUp(self)
        self.lock = self.w.state.ingame_action_lock
        self.w.state.automation_paused = False
        self.w.find_template.return_value = HIT
        self.inputs = [0]
        patcher = patch.object(self.w, "_active_inputs", side_effect=lambda: self.inputs[0])
        patcher.start()
        self.addCleanup(patcher.stop)
        self.seen = []        # ("look" | "tap", lock held?)
        self.sent = []

        def screen(*_a, **_k):
            self.seen.append(("look", self.lock.locked()))
            return (object(), 900, 1600)

        def tap(*_a, **_k):
            self.w._lock_at_input()      # what core.tapper.tap() calls first
            self.seen.append(("tap", self.lock.locked()))
            self.sent.append(_a)
            return True

        self.w.get_screen.side_effect = screen
        self.w.tap.side_effect = tap

    def test_checks_run_without_the_lock_and_the_tap_holds_it(self):
        self.assertEqual(self.w._run_workflow("wf", {"steps": [CLICK, CLICK]}), "ok")
        self.assertEqual(self.seen, [("look", False), ("tap", True), ("look", True), ("tap", True)])
        self.assertFalse(self.lock.locked())

    def test_a_run_without_input_never_takes_the_lock(self):
        self.w.find_template.return_value = {"found": False, "score": 0}
        step = {**CLICK, "optional": True}
        self.assertEqual(self.w._run_workflow("wf", {"steps": [step]}), "ok")
        self.assertEqual(self.seen, [("look", False)])
        self.assertEqual(self.sent, [])
        self.assertFalse(self.lock.locked())

    def test_busy_at_the_first_input_postpones_without_tapping(self):
        other = threading.Event()
        release = threading.Event()

        def holder():
            with self.lock:
                other.set()
                release.wait(2)

        def screen(*_a, **_k):
            self.seen.append(("look", self.lock.locked()))
            threading.Thread(target=holder, daemon=True).start()
            other.wait(2)
            return (object(), 900, 1600)

        self.w.get_screen.side_effect = screen
        try:
            self.assertEqual(self.w._run_workflow("wf", {"steps": [CLICK]}), "busy")
        finally:
            release.set()
        self.assertEqual(self.sent, [])
        self.assertIsNone(self.w._lazy.run)
        self.assertIsNone(self.w.state.workflows_running)

    def test_another_input_during_the_checks_starts_the_run_over_under_the_lock(self):
        def screen(*_a, **_k):
            self.seen.append(("look", self.lock.locked()))
            self.inputs[0] += 1 if len(self.seen) == 1 else 0   # someone tapped meanwhile
            return (object(), 900, 1600)

        self.w.get_screen.side_effect = screen
        self.assertEqual(self.w._run_workflow("wf", {"steps": [CLICK]}), "ok")
        # first pass: look lock-free, stopped at the tap; second pass under the lock
        self.assertEqual(self.seen, [("look", False), ("look", True), ("tap", True)])
        self.assertEqual(len(self.sent), 1)
        self.assertFalse(self.lock.locked())

    def test_a_pause_before_the_first_input_stops_the_run(self):
        def screen(*_a, **_k):
            self.w.state.automation_paused = True
            return (object(), 900, 1600)

        self.w.get_screen.side_effect = screen
        self.assertEqual(self.w._run_workflow("wf", {"steps": [CLICK]}), "paused")
        self.assertEqual(self.sent, [])
        self.assertFalse(self.lock.locked())

    def test_a_lock_already_held_at_the_start_postpones_as_before(self):
        holding = threading.Event()
        done = threading.Event()

        def holder():
            with self.lock:
                holding.set()
                done.wait(2)

        threading.Thread(target=holder, daemon=True).start()
        holding.wait(2)
        try:
            self.assertEqual(self.w._run_workflow("wf", {"steps": [CLICK]}), "busy")
        finally:
            done.set()
        self.assertEqual(self.seen, [])

    def test_the_lock_holder_is_published_only_while_the_lock_is_held(self):
        holders = []

        def screen(*_a, **_k):
            holders.append(("look", getattr(self.w.state, "workflow_lock_holder", None)))
            return (object(), 900, 1600)

        tap = self.w.tap.side_effect

        def tap_and_note(*a, **k):
            ok = tap(*a, **k)
            holders.append(("tap", self.w.state.workflow_lock_holder))
            return ok

        self.w.get_screen.side_effect = screen
        self.w.tap.side_effect = tap_and_note
        self.assertEqual(self.w._run_workflow("floor_manager", {"steps": [CLICK]}), "ok")
        self.assertEqual(holders, [("look", None), ("tap", "floor_manager")])
        self.assertIsNone(self.w.state.workflow_lock_holder)

    def test_a_triggered_queue_run_is_lock_free_too(self):
        self.assertEqual(self.w._run_workflow("wf", {"steps": [CLICK]}, manual=True, triggered=True), "ok")
        self.assertEqual(self.seen, [("look", False), ("tap", True)])

    def test_a_manual_run_holds_the_lock_from_the_start(self):
        self.assertEqual(self.w._run_workflow("wf", {"steps": [CLICK]}, manual=True), "ok")
        self.assertEqual(self.seen, [("look", True), ("tap", True)])
        self.assertFalse(self.lock.locked())

    def test_the_hook_is_a_no_op_outside_a_lock_free_run(self):
        self.w._lazy.run = None
        self.w._lock_at_input()
        self.assertFalse(self.lock.locked())

    def test_a_nested_call_takes_the_lock_for_the_outer_run(self):
        self.w.cfg_wf.WORKFLOWS = {"inner": {"steps": [CLICK]}}
        outer = {"steps": [{"type": "call_workflow", "target": "inner"}]}
        self.assertEqual(self.w._run_workflow("outer", outer), "ok")
        self.assertEqual(self.seen, [("look", False), ("tap", True)])
        self.assertFalse(self.lock.locked())

    def test_the_lock_is_named_for_the_workflow(self):
        names = []

        class Acquiring:
            def __init__(self, slug):
                names.append(slug)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        self.w.state.acquiring_for = Acquiring
        self.assertEqual(self.w._run_workflow("floor_manager", {"steps": [CLICK]}), "ok")
        self.assertEqual(names, ["floor_manager", "floor_manager"])   # start check, then the tap


    def test_a_restart_forgets_the_abandoned_pass_numbers(self):
        """CodeRabbit (PR #39): a read_number value from the abandoned pass
        must not be the baseline of the second one."""
        cleared = []
        real = self.w._reset_defer

        def screen(*_a, **_k):
            self.seen.append(("look", self.lock.locked()))
            if len(self.seen) == 1:
                self.w._numbers["gold"] = 100
                self.inputs[0] += 1
            else:
                cleared.append(dict(self.w._numbers))
            return (object(), 900, 1600)

        self.w.get_screen.side_effect = screen
        with patch.object(self.w, "_reset_defer", side_effect=real):
            self.assertEqual(self.w._run_workflow("wf", {"steps": [CLICK]}), "ok")
        self.assertEqual(cleared, [{}])

    def test_prestige_running_needs_the_lock_and_counts_a_nested_prestige(self):
        from features import beliefs
        import config.app_state as app_state
        reader = beliefs._Reader(1000.0, remember=False)
        cases = (("prestige", None, False),            # lock-free checks
                 ("prestige", "prestige", True),
                 ("prestige", "auto_prestige", True),  # nested in auto_prestige
                 ("auto_prestige", "auto_prestige", False))
        for running, holder, expected in cases:
            with self.subTest(running=running, holder=holder), \
                    patch.object(app_state, "workflows_running", running, create=True), \
                    patch.object(app_state, "workflow_lock_holder", holder, create=True):
                self.assertIs(beliefs.flag_beliefs(reader)["prestige_running"].value, expected)


class TapperLockHookTest(unittest.TestCase):
    def setUp(self):
        from core import tapper
        self.tapper = tapper
        self.order = []
        self.addCleanup(tapper.set_lock_hook, tapper._lock_hook)
        self.addCleanup(tapper.set_input_hook, tapper._input_hook)
        self.addCleanup(setattr, tapper, "_input_sink", tapper._input_sink)
        tapper._input_sink = lambda kind, args: self.order.append(kind)
        tapper.set_input_hook(lambda: self.order.append("input hook"))

    def test_the_lock_hook_runs_first_and_counts_inputs(self):
        self.tapper.set_lock_hook(lambda: self.order.append("lock hook"))
        before = self.tapper.active_inputs()
        with patch.object(self.tapper.stuck_guard, "note_tap", Mock()):
            self.assertTrue(self.tapper.tap(10, 20))
        self.assertEqual(self.order[:2], ["lock hook", "input hook"])
        self.assertEqual(self.order[-1], "input")
        self.assertEqual(self.tapper.active_inputs(), before + 1)
        self.tapper.path([(1, 2, 10), (3, 4, 10)])
        self.assertEqual(self.tapper.active_inputs(), before + 2)

    def test_its_stop_propagates_through_tap_and_nothing_goes_out(self):
        class Stop(BaseException):
            pass

        def hook():
            raise Stop()

        self.tapper.set_lock_hook(hook)
        before = self.tapper.active_inputs()
        with self.assertRaises(Stop):
            self.tapper.tap(10, 20)
        with self.assertRaises(Stop):
            self.tapper.send_input("keyevent", "4")
        with self.assertRaises(Stop):
            self.tapper.path([(1, 2, 10)])
        self.assertEqual(self.order, [])
        self.assertEqual(self.tapper.active_inputs(), before)


if __name__ == "__main__":
    unittest.main()
