"""tools/phase_calibrate.py frame_age (CodeRabbit F1, PR #12): the
screenshot's capture is matched only to video frames before its arrival,
within an age bound; two passes of the bar are ambiguous; never negative."""
import unittest

from tools import phase_calibrate as pc


def rows(*pairs):
    return [(t, f, 0.0, 0.0) for t, f in pairs]


class FrameAgeTest(unittest.TestCase):
    def test_matches_the_frame_before_arrival(self):
        r = rows((9.80, 0.30), (9.82, 0.34), (9.84, 0.38), (10.00, 0.70))
        self.assertAlmostEqual(pc.frame_age(r, 10.0, 0.34), 0.18, places=6)

    def test_a_later_frame_never_matches(self):
        r = rows((10.05, 0.34), (10.10, 0.40))
        self.assertIsNone(pc.frame_age(r, 10.0, 0.34))

    def test_too_old_is_not_matched(self):
        r = rows((9.40, 0.34), (10.0, 0.9))
        self.assertIsNone(pc.frame_age(r, 10.0, 0.34))

    def test_two_passes_of_the_bar_are_ambiguous(self):
        pc_max, pc.AGE_MAX_S = pc.AGE_MAX_S, 1.0
        try:
            r = rows((9.10, 0.34), (9.68, 0.34), (10.0, 0.9))
            self.assertIsNone(pc.frame_age(r, 10.0, 0.34))
        finally:
            pc.AGE_MAX_S = pc_max

    def test_never_negative(self):
        r = rows((10.0, 0.34))
        self.assertEqual(pc.frame_age(r, 10.0, 0.34), 0.0)


class MatchCaptureTest(unittest.TestCase):
    """The press frame is matched into the video on its field signature and
    bar fill; a second, distinct equal match is refused."""

    def frame(self, seed):
        import numpy as np
        rng = np.random.default_rng(seed)
        return rng.integers(0, 255, (1600, 900, 3), dtype=np.uint8)

    def test_the_matching_frame_wins(self):
        frames = [self.frame(k) for k in range(5)]
        rows = [(1.0 + 0.2 * k, None, 0.0, 0.0) for k in range(5)]
        sigs = [pc.signature(f) for f in frames]
        t, best = pc.match_capture(rows, sigs, frames[3], guess=1.5)
        self.assertAlmostEqual(t, 1.6, places=6)
        self.assertEqual(best[0], 0.0)

    def test_an_equal_match_elsewhere_is_ambiguous(self):
        frames = [self.frame(k) for k in range(5)]
        frames[0] = frames[3]
        rows = [(1.0 + 0.2 * k, None, 0.0, 0.0) for k in range(5)]
        sigs = [pc.signature(f) for f in frames]
        t, _best = pc.match_capture(rows, sigs, frames[3], guess=1.5)
        self.assertIsNone(t)


if __name__ == "__main__":
    unittest.main()
