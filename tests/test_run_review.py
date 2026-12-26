"""tools/run_review.py: which metric samples belong to a run."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("run_review", ROOT / "tools" / "run_review.py")
run_review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_review)


class BoundaryTest(unittest.TestCase):
    def test_a_sample_at_the_prestige_second_is_the_old_runs(self):
        # 2026-12-14 17:53:04: the metrics line stamped with the run start still
        # read the old run's level 171 (the new run's best was 163)
        t0, t1 = 1000.0, 1000.0 + 19 * 60
        data = {"level": [(t0, "171"), (t0 + 60, "90"), (t0 + 600, "140"), (t1 - 60, "163"), (t1, "163")],
                "floor": [(t0, "1"), (t0 + 600, "45"), (t1, "51")],
                "autofire_bomb": [(t0, "exp"), (t0 + 1000, "exp")]}
        out = run_review.review(data, t0, t1, "pets", 3933)
        # 2026-12-26: labelled "best sampled level", because max() over periodic
        # samples is a floor -- the run's peak is reached in the seconds before
        # prestige, usually after the last sample, so this read 1-2 levels low
        # against run_tracker's continuous best_level on all three runs measured.
        self.assertIn("best sampled level 163", out[0])
        # no events passed, so there is no tracked figure to prefer and the
        # sampled value stands, labelled as the floor it is
        self.assertIn("a floor; no [RUN] line in range", out[0])
        self.assertIn("  minutes to level: 100@10 120@10 130@10 140@10 150@18 160@18", out)
        self.assertTrue(any("first on auto-fire at 17 min (level 140.0, floor 45.0)" in line for line in out), out)


class ForeignLockTest(unittest.TestCase):
    """The provenance line: a run an agent disturbed is not a clean sample."""

    def test_a_job_inside_the_run_is_reported_with_its_share(self):
        # 2026-12-27 01:09: two agent_jobs spans totalling 39 s in an 8.8 min run
        t0, t1 = 1000.0, 1000.0 + 528
        ev = [(t0 + 111, "lock_start", "agent_jobs"), (t0 + 142, "lock_done", "agent_jobs"),
              (t0 + 144, "lock_start", "agent_jobs"), (t0 + 152, "lock_done", "agent_jobs")]
        out = run_review.foreign_lock(ev, t0, t1)
        self.assertEqual(len(out), 1)
        self.assertIn("lock held by others: 39 s (2 x agent_jobs) = 7.4% of the run", out[0])
        self.assertIn("NOT a clean sample", out[0])

    def test_an_undisturbed_run_says_nothing(self):
        # A detector that cannot stay quiet is not evidence: 00:53, 01:01 and
        # 01:18 were clean and the line must be absent, not zero-valued.
        t0, t1 = 1000.0, 1000.0 + 528
        self.assertEqual(run_review.foreign_lock([], t0, t1), [])
        ev = [(t0 + 60, "buff_on", ""), (t0 + 90, "fire", "exp")]
        self.assertEqual(run_review.foreign_lock(ev, t0, t1), [])

    def test_a_job_from_the_previous_run_is_not_charged_to_this_one(self):
        # The span must start inside (t0, t1]; one that began before the
        # prestige belongs to the run that was interrupted, not to this run.
        t0, t1 = 1000.0, 1000.0 + 528
        ev = [(t0 - 30, "lock_start", "arch_read"), (t0 + 10, "lock_done", "arch_read")]
        self.assertEqual(run_review.foreign_lock(ev, t0, t1), [])

    def test_two_different_slugs_are_counted_separately(self):
        t0, t1 = 1000.0, 1000.0 + 1000
        ev = [(t0 + 10, "lock_start", "arch_read"), (t0 + 25, "lock_done", "arch_read"),
              (t0 + 40, "lock_start", "agent_jobs"), (t0 + 45, "lock_done", "agent_jobs")]
        out = run_review.foreign_lock(ev, t0, t1)
        self.assertIn("20 s (1 x agent_jobs, 1 x arch_read) = 2.0% of the run", out[0])


class SampledVersusTrackedTest(unittest.TestCase):
    """An exact invariant: a periodic maximum cannot exceed a continuous one."""

    def _data(self, levels, t0, t1):
        return {"level": [(ts, str(v)) for ts, v in levels],
                "floor": [(t0, "1"), (t1, "40")]}

    def test_a_sample_above_the_tracked_peak_is_rejected(self):
        # 2026-12-27 02:32:32 read 197 against a tracked 186 with no [LEVEL]
        # failure logged; `best - 100` turned 86 level-ups into 97.
        t0, t1 = 1000.0, 1000.0 + 654
        data = self._data([(t0 + 60, 98), (t0 + 480, 182), (t0 + 610, 197)], t0, t1)
        ev = [(t1, "run_best", "186")]
        out = run_review.review(data, t0, t1, "pets", 0, ev)
        self.assertIn("best level 186 (tracked)", out[0])
        self.assertTrue(any("best sampled 197 EXCEEDS tracked 186 by 11" in l for l in out))
        # the cause is not established, so the line must not name one
        self.assertFalse(any("misread" in l for l in out))
        # the derived figures must use the tracked peak, not the misread
        self.assertTrue(any("level-ups at 100+: 86" in l for l in out))
        self.assertFalse(any("level-ups at 100+: 97" in l for l in out))

    def test_the_usual_case_is_silent_but_still_uses_the_tracked_peak(self):
        # The sample normally reads 1-2 levels low, which is expected and not a
        # fault -- but it is still the worse figure, so the tracked peak is used
        # in that direction too. Trusting `tracked` only when it contradicts the
        # sample downward would be incoherent.
        t0, t1 = 1000.0, 1000.0 + 600
        data = self._data([(t0 + 60, 100), (t0 + 500, 186)], t0, t1)
        ev = [(t1, "run_best", "187")]
        out = run_review.review(data, t0, t1, "pets", 0, ev)
        self.assertIn("best level 187 (tracked)", out[0])
        self.assertFalse(any("EXCEEDS" in l for l in out))
        self.assertTrue(any("level-ups at 100+: 87" in l for l in out))
        self.assertFalse(any("level-ups at 100+: 86" in l for l in out))

    def test_equal_values_are_not_a_rejection(self):
        t0, t1 = 1000.0, 1000.0 + 600
        data = self._data([(t0 + 60, 100), (t0 + 500, 186)], t0, t1)
        out = run_review.review(data, t0, t1, "pets", 0, [(t1, "run_best", "186")])
        self.assertFalse(any("EXCEEDS" in l for l in out))

    def test_without_a_tracked_value_the_sample_is_still_reported(self):
        # bot.log rotated away, or the [RUN] line absent: degrade, do not crash
        # and do not silently drop the run's only level figure.
        t0, t1 = 1000.0, 1000.0 + 600
        data = self._data([(t0 + 60, 100), (t0 + 500, 197)], t0, t1)
        out = run_review.review(data, t0, t1, "pets", 0, [])
        self.assertIn("best sampled level 197 (a floor; no [RUN] line in range)", out[0])
        self.assertFalse(any("EXCEEDS" in l for l in out))

    def test_a_tracked_value_from_a_different_run_is_not_used(self):
        # The [RUN] line is stamped at the ending run's t1; one two minutes away
        # belongs to another run and must not gate this one.
        t0, t1 = 1000.0, 1000.0 + 600
        data = self._data([(t0 + 60, 100), (t0 + 500, 197)], t0, t1)
        out = run_review.review(data, t0, t1, "pets", 0, [(t1 + 120, "run_best", "186")])
        self.assertIn("best sampled level 197 (a floor; no [RUN] line in range)", out[0])
        self.assertFalse(any("EXCEEDS" in l for l in out))


if __name__ == "__main__":
    unittest.main()
