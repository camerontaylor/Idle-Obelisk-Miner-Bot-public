"""core.poll: read-only waits on fresh frames. The predicate sees fresh
frames, a failed capture is skipped (never an older frame), a match returns
immediately, and a timeout costs the old fixed sleep (the poll count is capped
at timeout / step so a virtual clock ends on schedule)."""
import unittest
import math

from core.poll import poll_frames


class PollFramesTests(unittest.TestCase):
    def run_poll(self, frames, predicate=lambda f: f == "hit", timeout_s=1.0, step_s=0.25, now=None):
        frames = iter(frames)
        sleeps = []
        clock = {"t": 0.0}

        def screen():
            return next(frames)

        def sleep(seconds):
            sleeps.append(seconds)
            clock["t"] += seconds

        if now is None:
            def now():
                return clock["t"]
        frame, matched = poll_frames(screen, predicate, timeout_s, step_s=step_s,
                                     sleep=sleep, now=now)
        return frame, matched, sleeps

    def test_returns_at_the_first_matching_frame(self):
        frame, matched, sleeps = self.run_poll(["a", "hit", "never read"])
        self.assertEqual((frame, matched), ("hit", True))
        self.assertEqual(sleeps, [0.25, 0.25])

    def test_failed_captures_are_skipped_not_remembered(self):
        frame, matched, _sleeps = self.run_poll([None, None, "hit"])
        self.assertEqual((frame, matched), ("hit", True))
        frame, matched, _sleeps = self.run_poll([None] * 10)
        self.assertEqual((frame, matched), (None, False))   # never falls back to an older frame

    def test_timeout_sleeps_the_old_wait_at_most(self):
        frame, matched, sleeps = self.run_poll(["a"] * 20, timeout_s=1.0, step_s=0.25)
        self.assertEqual((frame, matched), ("a", False))
        self.assertEqual(len(sleeps), 4)                    # 4 x 0.25 lands on the deadline
        self.assertAlmostEqual(sum(sleeps), 1.0)

    def test_the_wait_is_never_shorter_than_the_old_sleep(self):
        """Review P3-a: a floored poll count slept 0.5 s where the old wait was
        0.6 s. Every timeout must be spent exactly, whatever the step."""
        for timeout_s, step_s in ((0.6, 0.1), (0.7, 0.1), (0.3, 0.1), (0.8, 0.15),
                                  (2.4, 0.15), (1.0, 0.3)):
            frame, matched, sleeps = self.run_poll(["a"] * 40, timeout_s=timeout_s, step_s=step_s)
            self.assertEqual((frame, matched), ("a", False), (timeout_s, step_s))
            self.assertAlmostEqual(sum(sleeps), timeout_s, places=9, msg=(timeout_s, step_s))
            self.assertTrue(all(s <= step_s + 1e-9 for s in sleeps), (timeout_s, step_s, sleeps))

    def test_a_slow_capture_ends_the_wait_on_the_wall_clock(self):
        # each capture costs 0.6 s: the 1.0 s wait must not sleep past the deadline,
        # and it must spend the whole 1.0 s (review P3-a), not stop one step short
        clock = {"t": 0.0}

        def now():
            return clock["t"]

        frames = iter(["a"] * 20)
        sleeps = []
        starts = []

        def sleep(seconds):
            sleeps.append(seconds)
            clock["t"] += seconds

        def screen():
            starts.append(clock["t"])
            clock["t"] += 0.6
            return next(frames)

        frame, matched = poll_frames(screen, lambda f: False, 1.0, step_s=0.25, sleep=sleep, now=now)
        self.assertEqual((frame, matched), ("a", False))
        self.assertEqual(len(sleeps), 2)                    # 0.25, then the 0.15 left
        self.assertAlmostEqual(starts[-1], 1.0)             # the last frame is read at the deadline
        self.assertLessEqual(clock["t"], 1.0 + 0.6)         # the old wait plus one capture

    def test_zero_timeout_checks_nothing(self):
        frame, matched, sleeps = self.run_poll(["hit"], timeout_s=0)
        self.assertEqual((frame, matched, sleeps), (None, False, []))

    def test_a_sleep_that_does_not_advance_the_clock_still_ends(self):
        """A mocked `sleep` advances no clock, so only the poll count can end
        the wait: it must be capped instead of spinning (tests/test_ui_nav.py
        and the floors tests mock sleep while the deadline is real)."""
        calls = []
        cap = math.ceil(0.8 / 0.15) + 1

        def screen():
            if len(calls) > cap:
                raise AssertionError("the poll kept going: a frozen clock needs the poll cap")
            return "a"

        frame, matched = poll_frames(screen, lambda f: False, 0.8, step_s=0.15,
                                     sleep=lambda s: calls.append(s), now=lambda: 0.0)
        self.assertEqual((frame, matched), ("a", False))
        self.assertEqual(len(calls), cap)                            # 7, then stop
        self.assertTrue(all(c == 0.15 for c in calls), calls)

    def test_a_tiny_step_is_clamped(self):
        frame, matched, sleeps = self.run_poll(["a"] * 5, timeout_s=0.02, step_s=0)
        self.assertEqual((frame, matched), ("a", False))
        self.assertEqual(sleeps, [0.01, 0.01])

    def test_cancelled_ends_the_wait_without_a_frame(self):
        """A caller with a cancel check (features/workflows.py floor_auto step)
        stops the wait at the next step instead of at the timeout (review)."""
        frames = iter(["a"] * 10)
        calls = []
        state = {"cancelled": False}
        clock = {"t": 0.0}

        def sleep(seconds):
            calls.append(seconds)
            clock["t"] += seconds
            if len(calls) == 2:
                state["cancelled"] = True       # cancelled during the second step

        frame, matched = poll_frames(lambda: next(frames), lambda f: False, 1.0, step_s=0.2,
                                     sleep=sleep, now=lambda: clock["t"],
                                     cancelled=lambda: state["cancelled"])
        self.assertEqual((frame, matched), ("a", False))
        self.assertEqual(len(calls), 2)              # not the 5 polls of the timeout

    def test_no_cancel_check_keeps_the_old_wait(self):
        frame, matched, sleeps = self.run_poll(["a"] * 10, timeout_s=0.5, step_s=0.25)
        self.assertEqual((frame, matched, sleeps), ("a", False, [0.25, 0.25]))


class CheckFirstTests(unittest.TestCase):
    """`check_first` (2026-12-25): one frame judged before the first sleep.

    features/currency_panel._wait_frame was a second hand-rolled copy of this
    loop whose only real difference was answering from the very first frame.
    Collapsing the two onto the sleep-first default would have added a step_s
    to every tab and title wait, so the behaviour became a flag instead.
    """

    def _poll(self, frames, timeout_s=1.0, check_first=True):
        frames = iter(frames)
        sleeps = []
        clock = {"t": 0.0}

        def sleep(seconds):
            sleeps.append(seconds)
            clock["t"] += seconds

        frame, matched = poll_frames(lambda: next(frames, None), lambda f: f == "hit",
                                     timeout_s, step_s=0.25, sleep=sleep,
                                     now=lambda: clock["t"], check_first=check_first)
        return frame, matched, sleeps

    def test_an_already_true_screen_answers_without_sleeping(self):
        self.assertEqual(self._poll(["hit"]), ("hit", True, []))

    def test_the_default_still_sleeps_before_it_looks(self):
        # Unchanged for every existing caller: the first frame is not judged.
        self.assertEqual(self._poll(["hit", "hit"], check_first=False), ("hit", True, [0.25]))

    def test_a_zero_timeout_still_looks_once(self):
        # The regression this caught: poll_frames returned (None, False) on a
        # zero timeout without capturing, so a caller that pins its timeout to
        # 0 lost the frame it needed to say where it had ended.
        self.assertEqual(self._poll(["hit"], timeout_s=0.0), ("hit", True, []))

    def test_a_zero_timeout_returns_the_frame_it_looked_at_even_on_a_miss(self):
        self.assertEqual(self._poll(["other"], timeout_s=0.0), ("other", False, []))

    def test_a_first_frame_that_fails_to_capture_falls_through_to_the_poll(self):
        self.assertEqual(self._poll([None, "hit"]), ("hit", True, [0.25]))


if __name__ == "__main__":
    unittest.main()
