"""Which workflow runs leave the mine (features/leave_stats.py), the shadow
for the `leaves_mine` pre-step of docs/SIMPLIFY_PLAN.md S6."""
import unittest
from unittest import mock

import config.app_state as state
from features import leave_stats as ls


class LeaveStatsTest(unittest.TestCase):
    def setUp(self):
        saved = getattr(state, "workflow_leaves", None)
        ls.reset()
        self.addCleanup(lambda: (ls.reset(), setattr(state, "workflow_leaves", saved or {})))

    def run_(self, slug, paused, leave_at=None, resumed=False, start=100.0):
        ls.begin(slug, now=start, paused=paused)
        if leave_at is not None:
            ls.note_leave(resumed, now=start + leave_at)
            ls.note_leave(False, now=start + leave_at + 5)       # a second leave tap is the same leave
        ls.end(now=start + 30, journal=self.journal.append)

    journal = []

    def test_the_four_kinds_of_run(self):
        self.journal = []
        self.run_("freebies", paused=False, leave_at=2.0)
        self.run_("freebies", paused=True, leave_at=4.0, resumed=True)
        self.run_("floor_manager", paused=True)                  # the pre-step's mistake
        self.run_("floor_manager", paused=False)
        self.assertEqual(state.workflow_leaves["freebies"],
                         {"runs": 2, "paused_at_start": 1, "left": 2, "left_paused": 1, "stayed_paused": 0,
                          "resumed_by_hook": 1, "leave_after_s": 6.0})
        self.assertEqual(state.workflow_leaves["floor_manager"],
                         {"runs": 2, "paused_at_start": 1, "left": 0, "left_paused": 0, "stayed_paused": 1,
                          "resumed_by_hook": 0, "leave_after_s": 0.0})

    def test_a_leave_outside_a_workflow_run_is_counted_apart(self):
        ls.note_leave(True, now=5.0)
        ls.end(now=6.0)                                           # no run: nothing to fold
        self.assertEqual(state.workflow_leaves, {ls.NO_WORKFLOW: {
            "runs": 0, "paused_at_start": 0, "left": 1, "left_paused": 0, "stayed_paused": 0,
            "resumed_by_hook": 1, "leave_after_s": 0.0}})

    def test_the_table_is_journaled_once_an_hour(self):
        self.journal = []
        self.run_("a", paused=False, start=100.0)
        self.run_("a", paused=False, start=100.0 + ls.JOURNAL_EVERY_S - 60)
        self.assertEqual(self.journal, [])
        self.run_("a", paused=True, start=100.0 + ls.JOURNAL_EVERY_S)
        self.assertEqual(len(self.journal), 1)
        entry = self.journal[0]
        self.assertEqual((entry["stage"], entry["workflows"]["a"]["runs"]), ("leave_stats", 3))
        self.run_("a", paused=True, start=200.0 + ls.JOURNAL_EVERY_S)
        self.assertEqual(len(self.journal), 1)

    def test_a_failing_journal_stays_inside(self):
        def boom(_entry):
            raise OSError("disk")
        ls.begin("a", now=0.0, paused=False)
        ls.end(now=1.0, journal=boom)
        ls.begin("a", now=ls.JOURNAL_EVERY_S + 2, paused=False)
        ls.end(now=ls.JOURNAL_EVERY_S + 3, journal=boom)
        self.assertEqual(state.workflow_leaves["a"]["runs"], 2)

    def test_the_paused_flag_comes_from_the_floor_module(self):
        from features import floors
        with mock.patch.object(floors.S, "_drones_paused", True):
            ls.begin("a", now=0.0)
        ls.end(now=1.0)
        self.assertEqual(state.workflow_leaves["a"]["paused_at_start"], 1)


class WiringTest(unittest.TestCase):
    def test_a_top_level_run_is_counted_and_a_nested_one_is_not(self):
        from features import workflows
        with mock.patch.object(workflows, "_run_workflow_body", return_value="ok") as body, \
                mock.patch.object(ls, "begin") as begin, mock.patch.object(ls, "end") as end:
            self.assertEqual(workflows._run_workflow("freebies", {"steps": []}, manual=True), "ok")
            body.assert_called_once_with("freebies", {"steps": []}, True, False, False, None)
            begin.assert_called_once_with("freebies")
            end.assert_called_once_with()
            with mock.patch.object(workflows, "_call_stack", ["outer"]):
                workflows._run_workflow("inner", {"steps": []})
            self.assertEqual((begin.call_count, end.call_count), (1, 1))

    def test_the_run_ends_also_when_the_body_raises_and_counting_never_breaks_a_run(self):
        from features import workflows
        with mock.patch.object(workflows, "_run_workflow_body", side_effect=RuntimeError("x")), \
                mock.patch.object(ls, "begin"), mock.patch.object(ls, "end") as end:
            with self.assertRaises(RuntimeError):
                workflows._run_workflow("a", {})
            end.assert_called_once_with()
        with mock.patch.object(workflows, "_run_workflow_body", return_value="ok"), \
                mock.patch.object(ls, "begin", side_effect=RuntimeError("b")), \
                mock.patch.object(ls, "end", side_effect=RuntimeError("e")):
            self.assertEqual(workflows._run_workflow("a", {}), "ok")

    def test_the_items_workflow_is_skipped_quietly_while_the_master_switch_is_off(self):
        import config.settings as s
        from features import workflows
        wf = {"name": "Items", "steps": [{"type": "items_cycle"}]}
        logs = []
        with mock.patch.object(workflows, "is_game_running", return_value=True), \
                mock.patch.object(workflows, "_log", side_effect=lambda m, *_a, **_k: logs.append(m)), \
                mock.patch.object(workflows, "_step_items_cycle") as step, \
                mock.patch.dict(workflows._idle_logged, {}, clear=True), \
                mock.patch.object(s, "ITEMS_ENABLED", False, create=True):
            for _ in range(3):
                self.assertEqual(workflows._run_workflow_body("items", wf), "ok")
            step.assert_not_called()
        self.assertEqual(logs, ["[WF:items] skipped without the action lock: nothing to do (ITEMS_ENABLED is off)"])

    def test_the_leave_hook_reports_whether_it_switched_the_drones_on(self):
        from features import floor_drones
        for resumed in (True, False):
            with mock.patch.object(floor_drones, "resume_drones_for_leaving", return_value=resumed), \
                    mock.patch.object(ls, "note_leave") as note:
                floor_drones._leave_mine_hook(10, 20)
            note.assert_called_once_with(resumed)


if __name__ == "__main__":
    unittest.main()
