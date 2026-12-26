"""metrics.summary marks a reading that predates the run (owner 2026-12-26).

The `at prestige:` block of the `[RUN]` line reported the last value ever
recorded, with no age bound, so a page not visited during a run contributed the
previous run's figure as though it had been read at prestige.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class MetricsSummaryStalenessTest(unittest.TestCase):
    def setUp(self):
        from features import metrics
        self.metrics = metrics
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self._orig_dir = metrics._dir
        metrics._dir = lambda: __import__("pathlib").Path(self._dir.name)
        self.addCleanup(lambda: setattr(metrics, "_dir", self._orig_dir))
        metrics.reset_for_tests()

    def test_a_reading_from_this_run_is_not_marked(self):
        self.metrics.record("gems", 652, ts=1000.0, log=False)
        out = self.metrics.summary(("gems",), since=900.0, now=1010.0)
        self.assertEqual(out, "gems=652")

    def test_a_reading_from_before_the_run_is_marked_with_its_age(self):
        self.metrics.record("gems", 2629, ts=600.0, log=False)
        out = self.metrics.summary(("gems",), since=900.0, now=2400.0)
        self.assertIn("gems=2629", out)
        self.assertIn("stale 30 min", out)

    def test_without_since_nothing_is_marked(self):
        self.metrics.record("gems", 2629, ts=600.0, log=False)
        self.assertEqual(self.metrics.summary(("gems",), now=2400.0), "gems=2629")

    def test_a_missing_key_is_still_skipped(self):
        self.metrics.record("gems", 1, ts=1000.0, log=False)
        out = self.metrics.summary(("gems", "contracts_completed"), since=900.0, now=1010.0)
        self.assertEqual(out, "gems=1")


if __name__ == "__main__":
    unittest.main()
