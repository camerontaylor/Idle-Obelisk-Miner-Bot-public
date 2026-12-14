"""core.poll: read-only waits on fresh frames. The predicate sees fresh
frames, a failed capture is skipped (never an older frame), a match returns
immediately, and a timeout costs the old fixed sleep (the poll count is capped
at timeout / step so a virtual clock ends on schedule)."""
import unittest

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
        self.assertEqual(len(sleeps), 4)                    # 1.0 / 0.25, floor
        self.assertAlmostEqual(sum(sleeps), 1.0)

    def test_a_slow_capture_ends_the_wait_on_the_wall_clock(self):
        # each capture costs 0.6 s: the 1.0 s wait must not sleep again after it
        clock = {"t": 0.0}

        def now():
            return clock["t"]

        frames = iter(["a"] * 20)
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            clock["t"] += seconds

        def screen():
            clock["t"] += 0.6
            return next(frames)

        frame, matched = poll_frames(screen, lambda f: False, 1.0, step_s=0.25, sleep=sleep, now=now)
        self.assertEqual((frame, matched), ("a", False))
        self.assertEqual(len(sleeps), 1)                    # 0.25 + 0.6 >= 1.0 - 0.25
        self.assertLessEqual(clock["t"], 1.0 + 0.6)         # the old wait plus one capture

    def test_zero_timeout_checks_nothing(self):
        frame, matched, sleeps = self.run_poll(["hit"], timeout_s=0)
        self.assertEqual((frame, matched, sleeps), (None, False, []))

    def test_a_tiny_step_is_clamped(self):
        frame, matched, sleeps = self.run_poll(["a"] * 5, timeout_s=0.02, step_s=0)
        self.assertEqual((frame, matched), ("a", False))
        self.assertEqual(sleeps, [0.01, 0.01])


if __name__ == "__main__":
    unittest.main()
