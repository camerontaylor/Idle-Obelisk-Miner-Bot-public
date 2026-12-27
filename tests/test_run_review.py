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


class ExpRiseTest(unittest.TestCase):
    """The Exp stock only rises by accrual, so a big jump is a reader misread."""

    def _out(self, series):
        t0 = 1000.0
        data = {"bombs.exp": [(t0 + dt, str(v)) for dt, v in series]}
        return run_review.review(data, t0, t0 + 560, "pets", 25016)

    def test_the_real_misread_is_flagged_and_the_figures_disowned(self):
        # 2026-12-27 03:12: the panel read 25,0xx as 23,0xx (5 as 3 in the
        # thousands digit), which inflated fired to 2352 and gained to 3999
        out = self._out([(15, 23007), (25, 23007), (56, 25007), (67, 23013),
                         (98, 23013), (128, 25012), (166, 24993)])
        rose = [line for line in out if "Exp ROSE" in line]
        self.assertEqual(len(rose), 2, out)
        self.assertIn("ROSE 2000 in 31 s", rose[0])
        self.assertIn("NOT usable for this run", rose[0])
        self.assertIn("ROSE 1999 in 30 s", rose[1])

    def test_the_largest_legitimate_rise_of_the_night_stays_quiet(self):
        # 305 over one interval was the biggest real rise across every
        # consecutive pair on 2026-12-27; the artefacts began at 1995
        out = self._out([(15, 24596), (45, 24901), (75, 24780)])
        self.assertFalse([line for line in out if "Exp ROSE" in line], out)

    def test_a_short_interval_rise_is_not_judged_as_a_rate(self):
        # a 500/min bound flagged 187 charges over a 7 s gap (1603/min) and 126
        # over 15 s; both are ordinary, and the misread is a fixed-size digit
        # error, so the bound is on the absolute rise
        out = self._out([(15, 24593), (22, 24780), (37, 24906)])
        self.assertFalse([line for line in out if "Exp ROSE" in line], out)

    def test_a_fall_of_the_same_size_is_not_flagged(self):
        # firing really does remove charges in bulk, so only rises are bounded
        out = self._out([(15, 25007), (46, 23007)])
        self.assertFalse([line for line in out if "Exp ROSE" in line], out)


class CapVerdictTest(unittest.TestCase):
    """A misread only a capped (yellow) frame can produce proves the cap."""

    def test_a_misread_in_the_window_proves_the_cap(self):
        # the 2000-low misread comes from the yellow template set, which is
        # selected only for a capped count (frames captured 2026-12-27)
        out = run_review.cap_verdict([25001, 23040, 25040], 25040)
        self.assertIn("reached its cap", out)

    def test_a_plateau_still_reads_as_a_plausible_cap(self):
        out = run_review.cap_verdict([25040] * 4, 25040)
        self.assertIn("plateau", out)
        self.assertNotIn("reached its cap", out)

    def test_one_touch_without_a_misread_claims_nothing_beyond_the_window(self):
        # the old wording said "NOT evidence of a cap" full stop, which was
        # wrong: it rules out a cap at that value, not a cap as such
        out = run_review.cap_verdict([24900, 25029], 25029)
        self.assertIn("no cap evidence in THIS window", out)
        self.assertNotIn("reached its cap", out)


class AutofireUnknownTest(unittest.TestCase):
    """An unread auto-fire check is not a check that read "not Exp"."""

    def _fire(self, values):
        t0, t1 = 1000.0, 1000.0 + 10 * 60
        data = {"level": [(t0 + 60, "150")], "floor": [(t0 + 60, "26")],
                "autofire_bomb": [(t0 + 60 + i, v) for i, v in enumerate(values)]}
        out = run_review.review(data, t0, t1, "pets", 0)
        return next(line for line in out if "on auto-fire" in line)

    def test_an_unread_check_leaves_the_denominator(self):
        # the real 04:15 run on 2026-12-27: six exp, one plenty, one unknown.
        # Counting the unknown read 75%; over the checks that actually read it
        # is 6/7.
        line = self._fire(["exp"] * 6 + ["plenty", "unknown"])
        self.assertIn("on in 86% of 7 read checks (1 unread)", line)

    def test_no_unread_checks_adds_no_note(self):
        line = self._fire(["exp"] * 3 + ["plenty"])
        self.assertIn("on in 75% of 4 read checks", line)
        self.assertNotIn("unread", line)

    def test_mostly_unread_reports_the_small_denominator(self):
        # the block needs one "exp" to report at all, so an all-unknown run
        # prints no line and cannot divide by zero; what it can do is report a
        # confident percentage over a single read, which the count exposes
        line = self._fire(["exp", "unknown", "unknown"])
        self.assertIn("on in 100% of 1 read checks (2 unread)", line)


class RestartFlagTest(unittest.TestCase):
    """A bot restart inside the run window must be reported, and louder than a
    17 s agent job: it costs ~100 contracts against the job's near-nothing.

    Until 2026-12-27 it was not reported at all, so the 06:36 run -- disturbed
    by a restart AND a Cards job -- named only the job."""

    T0, T1 = 1000.0, 1000.0 + 10 * 60

    def _lines(self, events):
        return run_review.review({}, self.T0, self.T1, "pets", 0, events)

    def _restart_line(self, events):
        return next((l for l in self._lines(events) if "RESTARTED" in l), None)

    def test_a_restart_in_the_window_is_flagged_with_its_offset(self):
        line = self._restart_line([(self.T0 + 114, "restart", None)])
        self.assertIsNotNone(line)
        self.assertIn("1.9 min in", line)
        self.assertIn("NOT a clean sample", line)

    def test_an_undisturbed_run_stays_quiet(self):
        # A detector that cannot stay quiet reports nothing: verify silence,
        # not just firing.
        self.assertIsNone(self._restart_line([(self.T0 + 60, "taps", "3")]))

    def test_a_restart_outside_the_window_is_not_this_run_s(self):
        before = self._restart_line([(self.T0 - 5, "restart", None)])
        after = self._restart_line([(self.T1 + 5, "restart", None)])
        self.assertIsNone(before)
        self.assertIsNone(after)

    def test_a_restart_stamped_at_the_prestige_second_belongs_to_the_old_run(self):
        # t0 itself is the previous run's last second, matching `within()`.
        self.assertIsNone(self._restart_line([(self.T0, "restart", None)]))

    def test_two_restarts_are_both_named(self):
        line = self._restart_line([(self.T0 + 60, "restart", None),
                                   (self.T0 + 300, "restart", None)])
        self.assertIn("2 x", line)
        self.assertIn("1.0 min in", line)
        self.assertIn("5.0 min in", line)

    def test_the_restart_is_reported_before_the_foreign_lock(self):
        events = [(self.T0 + 60, "restart", None),
                  (self.T0 + 100, "lock_start", "agent_jobs"),
                  (self.T0 + 117, "lock_done", "agent_jobs")]
        lines = self._lines(events)
        idx = [i for i, l in enumerate(lines) if "RESTARTED" in l or "lock held" in l]
        self.assertEqual(len(idx), 2, lines)
        self.assertIn("RESTARTED", lines[idx[0]])


class PauseFlagTest(unittest.TestCase):
    """An automation pause inside the run must be reported, and louder than a
    restart: a restart costs ~100 contracts, a pause costs however long the
    owner was away (default auto-resume 15 min).

    Live 2026-12-27: the 07:30 run ran 22.4 min with 15 min paused and reported
    4.74 level-ups/min against ~10 on the runs either side."""

    T0, T1 = 1000.0, 1000.0 + 10 * 60

    def _lines(self, events):
        return run_review.review({}, self.T0, self.T1, "pets", 0, events)

    def _pause_line(self, events):
        return next((l for l in self._lines(events) if "PAUSED" in l), None)

    def test_a_pause_inside_the_run_is_reported_with_its_share(self):
        line = self._pause_line([(self.T0 + 60, "pause", None),
                                 (self.T0 + 360, "unpause", None)])
        self.assertIn("PAUSED mid-run: 5.0 min", line)
        self.assertIn("50% of the run", line)

    def test_a_resume_and_a_new_pause_in_the_same_second_keep_both_spans(self):
        # The log has one-second resolution and a resume immediately followed
        # by a new pause in the same second is the dashboard's own signature
        # (a human pressing both). Sorting (ts, kind) puts "pause" before
        # "unpause" on the tie, so the new pause was processed while a span was
        # still open, ignored, and then lost: the line reported 2.0 min instead
        # of 7.0 (CodeRabbit on PR #237).
        same = self.T0 + 180
        line = self._pause_line([(self.T0 + 60, "pause", None),
                                 (same, "unpause", None),
                                 (same, "pause", None),
                                 (self.T0 + 480, "unpause", None)])
        self.assertIn("PAUSED mid-run: 7.0 min", line)
        self.assertIn("(2 x)", line)
        self.assertNotIn("2.0 min", line)

    def test_an_unpaused_run_stays_quiet(self):
        self.assertIsNone(self._pause_line([(self.T0 + 60, "taps", "3")]))

    def test_a_pause_still_open_at_the_end_counts_to_the_run_end(self):
        # The run ended while paused: it owns the rest of the window.
        line = self._pause_line([(self.T0 + 300, "pause", None)])
        self.assertIn("PAUSED mid-run: 5.0 min", line)

    def test_a_pause_that_began_before_the_run_counts_only_its_overlap(self):
        # Clipped at t0: the previous run owns the earlier part.
        line = self._pause_line([(self.T0 - 600, "pause", None),
                                 (self.T0 + 120, "unpause", None)])
        # Anchored: "2.0 min" is a substring of "12.0 min", which is exactly
        # what dropping the clip at t0 produces. An unanchored assertIn here
        # let that mutation survive.
        self.assertIn("PAUSED mid-run: 2.0 min", line)

    def test_a_pause_resumed_after_the_run_ended_counts_only_to_the_run_end(self):
        # Distinct from the still-open case: here there IS a resume, but it
        # lands after t1. Without the clip at t1 the next run's dead time would
        # be charged to this one. The open-pause test cannot catch that,
        # because it already terminates the span at t1.
        line = self._pause_line([(self.T0 + 300, "pause", None),
                                 (self.T1 + 600, "unpause", None)])
        self.assertIn("PAUSED mid-run: 5.0 min", line)

    def test_a_pause_entirely_before_the_run_is_not_reported(self):
        self.assertIsNone(self._pause_line([(self.T0 - 600, "pause", None),
                                            (self.T0 - 300, "unpause", None)]))

    def test_two_pauses_are_summed_and_counted(self):
        line = self._pause_line([(self.T0 + 60, "pause", None),
                                 (self.T0 + 120, "unpause", None),
                                 (self.T0 + 300, "pause", None),
                                 (self.T0 + 420, "unpause", None)])
        self.assertIn("PAUSED mid-run: 3.0 min", line)
        self.assertIn("(2 x)", line)

    def test_a_stray_resume_without_a_pause_reports_nothing(self):
        # Happens when the run began after the pause and before the resume is
        # not in the window; it must not be read as a pause from t0.
        self.assertIsNone(self._pause_line([(self.T0 + 60, "unpause", None)]))

    def test_the_pause_is_reported_above_the_restart(self):
        lines = self._lines([(self.T0 + 60, "pause", None),
                             (self.T0 + 120, "unpause", None),
                             (self.T0 + 200, "restart", None)])
        idx = [i for i, l in enumerate(lines) if "PAUSED" in l or "RESTARTED" in l]
        self.assertEqual(len(idx), 2, lines)
        self.assertIn("PAUSED", lines[idx[0]])
