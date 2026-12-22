"""Watcher host (features/watchers.py): list order, due times, Frame checks,
needs_mine, hits to workflows, error isolation, slow log and status."""
import sys
import types
import unittest
from unittest.mock import Mock, patch

from test_founders import load_module
from tests.frame_helpers import make_frame


class WatcherHostTests(unittest.TestCase):
    def setUp(self):
        self.state = types.SimpleNamespace(game_running=True)
        self.log = Mock()
        self.w = load_module("watchers_host_under_test", "features/watchers.py")
        self.w.state, self.w.bot_log = self.state, self.log
        self.w.time = types.SimpleNamespace(time=lambda: 100.0, perf_counter=lambda: 0.0)

    def test_list_order_and_every_s_due_times(self):
        seen = []
        W = self.w.Watcher
        ws = [W("a", lambda f: seen.append("a"), needs_mine=False),
              W("b", lambda f: seen.append("b"), every_s=10, needs_mine=False)]
        self.w.run(ws, make_frame(object()), now=100.0)
        self.w.run(ws, make_frame(object(), ts=105.0), now=105.0)
        self.w.run(ws, make_frame(object(), ts=110.0), now=110.0)
        self.assertEqual(seen, ["a", "b", "a", "a", "b"])

    def test_every_s_zero_runs_each_pass_and_skips_mine_only_off_the_mine(self):
        mine_only = Mock(return_value=None)
        anywhere = Mock(return_value=None)
        W = self.w.Watcher
        ws = [W("mine", mine_only), W("any", anywhere, needs_mine=False)]
        self.w.run(ws, make_frame(object(), on_mine=False), now=1.0)
        mine_only.assert_not_called()
        anywhere.assert_called_once()
        self.w.run(ws, make_frame(object(), on_mine=True), now=2.0)
        mine_only.assert_called_once()
        self.assertEqual(anywhere.call_count, 2)

    def test_a_hit_reaches_the_workflow_trigger_host_and_counts(self):
        on_hit = Mock()
        w = self.w.Watcher("banner", lambda f: True, needs_mine=False)
        with patch("features.workflows.on_watcher_hit", on_hit):
            for now in (1.0, 2.0, 3.0):
                self.w.run([w], make_frame(object()), now=now)
        self.assertEqual([c.args for c in on_hit.call_args_list],
                         [("banner", True)] * 3)
        st = self.state.watcher_status[0]
        self.assertEqual((st["hits"], st["hits_per_hour"], st["last_hit"]), (3, 3, "True"))

    def test_a_failing_check_is_logged_counted_and_the_rest_still_run(self):
        after = Mock(return_value=None)
        W = self.w.Watcher
        ws = [W("bad", Mock(side_effect=ValueError("x")), needs_mine=False),
              W("good", after, needs_mine=False)]
        self.w.run(ws, make_frame(object()), now=1.0)
        after.assert_called_once()
        self.log.assert_called_once_with(
            "[WATCH] bad error: ValueError: x (0 not logged since last line)", "FULL")
        st = {s["name"]: s for s in self.state.watcher_status}
        self.assertEqual(st["bad"]["last_error"], "ValueError: x")
        self.assertEqual(st["bad"]["errors"], 1)
        self.assertEqual(st["good"]["runs"], 1)

    def test_slow_check_is_logged_with_the_name_at_most_once_a_minute(self):
        slow = Mock(return_value=None)
        w = self.w.Watcher("lagger", slow, needs_mine=False)
        for now, pair in ((1.0, (0.0, 0.2)), (11.0, (10.0, 10.2)),
                          (21.0, (20.0, 20.2)), (70.0, (70.0, 70.2))):
            with patch.object(self.w.time, "perf_counter", side_effect=[pair[0], pair[1]]):
                self.w.run([w], make_frame(object()), now=now)
        logs = [c.args[0] for c in self.log.call_args_list if "slow check" in c.args[0]]
        self.assertEqual(len(logs), 2)
        self.assertIn("lagger", logs[0])
        self.assertIn("200", logs[0])
        self.assertEqual(w.slow_count, 4)
        st = self.state.watcher_status[0]
        self.assertAlmostEqual(st["last_cost_ms"], 200.0, places=6)
        self.assertAlmostEqual(st["max_cost_ms"], 200.0, places=6)

    def test_errors_log_once_a_minute_whatever_the_text_and_count_skipped(self):
        check = Mock(side_effect=[
            ValueError("same"), ValueError("changed"), ValueError("number 1"),
            ValueError("number 2"), ValueError("same"), ValueError("latest"),
        ])
        w = self.w.Watcher("flaky", check, needs_mine=False)
        for now in (1.0, 2.0, 30.0, 61.0, 70.0, 125.0):
            self.w.run([w], make_frame(object()), now=now)
        logs = [c.args[0] for c in self.log.call_args_list if "error:" in c.args[0]]
        self.assertEqual(len(logs), 3)             # at 1 s, 61 s and 125 s
        self.assertIn("ValueError: same (0 not logged", logs[0])
        self.assertIn("ValueError: number 2 (2 not logged", logs[1])
        self.assertIn("ValueError: latest (1 not logged", logs[2])
        self.assertEqual(w.errors, 6)

    def test_alternating_errors_do_not_add_lines_within_the_minute(self):
        check = Mock(side_effect=[ValueError(f"err {i}") for i in range(40)])
        w = self.w.Watcher("flaky", check, needs_mine=False)
        for i in range(40):
            self.w.run([w], make_frame(object()), now=1.0 + i)
        logs = [c.args[0] for c in self.log.call_args_list if "error:" in c.args[0]]
        self.assertEqual(len(logs), 1)
        self.assertIn("ValueError: err 0 (0 not logged", logs[0])
        self.assertEqual(w.errors, 40)
        self.assertEqual(w.last_error, "ValueError: err 39")

    def test_no_frame_or_game_not_running_calls_on_gap_only(self):
        gap = Mock()
        check = Mock(return_value="hit")
        W = self.w.Watcher
        ws = [W("x", check, needs_mine=False, on_gap=gap)]
        self.assertEqual(self.w.run(ws, None, now=1.0), {})
        gap.assert_called_once()
        check.assert_not_called()
        self.state.game_running = False
        self.assertEqual(self.w.run(ws, make_frame(object()), now=2.0), {})
        self.assertEqual(gap.call_count, 2)
        check.assert_not_called()

    def test_hits_and_errors_are_stamped_with_the_run_time(self):
        W = self.w.Watcher
        ws = [W("hit", lambda f: "x", needs_mine=False),
              W("err", Mock(side_effect=ValueError("y")), needs_mine=False)]
        self.w.run(ws, make_frame(object()), now=123.0)
        st = {s["name"]: s for s in self.state.watcher_status}
        self.assertEqual((st["hit"]["last_hit_ts"], st["err"]["last_error_ts"]), (123.0, 123.0))

    def test_hits_per_hour_forgets_old_hits(self):
        w = self.w.Watcher("h", lambda f: 1, needs_mine=False)
        w.hit_times.extend([0.0, 10.0, 4000.0])
        self.assertEqual(w.hits_per_hour(4005.0), 1)

    def test_status_has_the_new_fields_and_no_removed_ones(self):
        self.w.run([self.w.Watcher("s", lambda f: None, says="seen it")],
                   make_frame(object()), now=1.0)
        st = self.state.watcher_status[0]
        self.assertEqual(st["says"], "seen it")
        self.assertIn("last_cost_ms", st)
        self.assertIn("max_cost_ms", st)
        for gone in ("observe_only", "fired"):
            self.assertNotIn(gone, st)


if __name__ == "__main__":
    unittest.main()
