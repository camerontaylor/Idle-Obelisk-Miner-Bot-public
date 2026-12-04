"""Watcher host (features/watchers.py): due times, one on_mine check per tick,
observe_only, act, trigger with cooldown, error isolation and status."""
import sys
import types
import unittest
from unittest.mock import Mock, patch

from test_founders import load_module


class WatcherHostTests(unittest.TestCase):
    def setUp(self):
        self.state = types.SimpleNamespace()
        self.log = Mock()
        self.w = load_module("watchers_host_under_test", "features/watchers.py")
        self.w.state, self.w.bot_log = self.state, self.log

    def test_every_s_and_registration_order(self):
        seen = []
        self.w.register(self.w.Watcher("a", lambda f, g, n: seen.append("a"), needs_mine=False))
        self.w.register(self.w.Watcher("b", lambda f, g, n: seen.append("b"), every_s=10, needs_mine=False))
        self.w.tick(None, None, now=100.0)
        self.w.tick(None, None, now=105.0)
        self.w.tick(None, None, now=110.0)
        self.assertEqual(seen, ["a", "b", "a", "a", "b"])

    def test_on_mine_is_computed_once_and_only_when_needed(self):
        on_mine = Mock(return_value=False)
        mine_only = Mock(return_value="hit")
        anywhere = Mock(return_value=None)
        self.w.register(self.w.Watcher("m1", mine_only))
        self.w.register(self.w.Watcher("m2", mine_only))
        self.w.register(self.w.Watcher("any", anywhere, needs_mine=False))
        self.assertEqual(self.w.tick("f", "g", now=1.0, on_mine=on_mine), {})
        on_mine.assert_called_once_with()
        mine_only.assert_not_called()
        anywhere.assert_called_once_with("f", "g", 1.0)
        self.assertEqual(self.w.tick("f", "g", now=2.0, on_mine=True), {"m1": "hit", "m2": "hit"})

    def test_observe_only_logs_and_counts_without_acting(self):
        act = Mock()
        self.w.register(self.w.Watcher("new", lambda f, g, n: "seen it", needs_mine=False,
                                       act=act, trigger="x", observe_only=True))
        self.w.tick(None, None, now=1.0)
        act.assert_not_called()
        self.log.assert_called_once_with("[WATCH] new: hit (observe only): seen it", "TXT")
        st = self.state.watcher_status[0]
        self.assertEqual((st["hits"], st["fired"], st["last_hit"]), (1, 0, "seen it"))

    def test_trigger_queues_once_per_cooldown(self):
        workflows = types.SimpleNamespace(queue_run=Mock(return_value=True))
        self.w.register(self.w.Watcher("banner", lambda f, g, n: True, needs_mine=False, trigger="wf",
                                       priority="urgent", expires_s=60, cooldown_s=30))
        with patch.dict(sys.modules, {"features.workflows": workflows}), \
                patch("features.workflows", workflows, create=True):
            for _ in range(3):
                self.w.tick(None, None)
        workflows.queue_run.assert_called_once_with("wf", priority="urgent", expires_s=60, source="watcher banner")
        st = self.state.watcher_status[0]
        self.assertEqual((st["hits"], st["fired"], st["hits_per_hour"]), (3, 1, 3))

    def test_a_failing_detector_is_recorded_and_the_rest_still_run(self):
        after = Mock(return_value=None)
        self.w.register(self.w.Watcher("bad", Mock(side_effect=ValueError("x")), needs_mine=False,
                                       error_log="[OLD] text"))
        self.w.register(self.w.Watcher("good", after, needs_mine=False))
        self.w.tick(None, None, now=1.0)
        after.assert_called_once()
        self.log.assert_called_once_with("[OLD] text: ValueError: x", "FULL")
        self.assertEqual(self.state.watcher_status[0]["last_error"], "ValueError: x")

    def test_hits_and_errors_are_stamped_with_the_tick_time(self):
        self.w.register(self.w.Watcher("hit", lambda f, g, n: "x", needs_mine=False))
        self.w.register(self.w.Watcher("err", Mock(side_effect=ValueError("y")), needs_mine=False))
        self.w.tick(None, None, now=123.0)
        st = {s["name"]: s for s in self.state.watcher_status}
        self.assertEqual((st["hit"]["last_hit_ts"], st["err"]["last_error_ts"]), (123.0, 123.0))

    def test_hits_per_hour_forgets_old_hits(self):
        w = self.w.register(self.w.Watcher("h", lambda f, g, n: 1, needs_mine=False))
        w.hit_times.extend([0.0, 10.0, 4000.0])
        self.assertEqual(w.hits_per_hour(4005.0), 1)


if __name__ == "__main__":
    unittest.main()
