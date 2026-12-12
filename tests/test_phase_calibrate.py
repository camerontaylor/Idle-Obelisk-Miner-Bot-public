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


class ScanMemoryTest(unittest.TestCase):
    """Sonnet review (PR #12): signatures are kept only inside the press
    windows, so their number does not grow with the clip length."""

    class FakeCapture:
        def __init__(self, n, fps=50.0):
            import numpy as np
            self.n, self.fps, self.i = n, fps, 0
            self.frame = np.zeros((1600, 900, 3), np.uint8)

        def read(self):
            if self.i >= self.n:
                return False, None
            self.i += 1
            return True, self.frame

        def get(self, _prop):
            return (self.i - 1) / self.fps * 1000.0

    def kept(self, n):
        from unittest import mock
        sigs = []
        with mock.patch.object(pc.cv2, "VideoCapture", lambda _p: self.FakeCapture(n)):
            rows = pc.scan("clip.mp4", sigs, keep=[(1.0, 2.0)])
        self.assertEqual(len(rows), n)
        self.assertEqual(len(sigs), n)
        return sum(1 for x in sigs if x is not None)

    def test_kept_signatures_do_not_grow_with_the_clip(self):
        self.assertEqual(self.kept(200), self.kept(1000))
        self.assertEqual(self.kept(200), 51)                # 1.0-2.0 s at 50 fps

    def test_press_windows(self):
        meta = {"host_before_record": 100.0, "presses": [{"frame_ts": 105.0}, {"frame_ts": 110.0}]}
        self.assertEqual(pc.press_windows(meta), [(5.0 - pc.MATCH_WINDOW_S, 5.0 + pc.MATCH_WINDOW_S),
                                                  (10.0 - pc.MATCH_WINDOW_S, 10.0 + pc.MATCH_WINDOW_S)])

    def test_matching_skips_frames_without_a_signature(self):
        import numpy as np
        img = np.zeros((1600, 900, 3), np.uint8)
        rows = [(1.0, None, 0.0, 0.0), (1.2, None, 0.0, 0.0)]
        t, _b = pc.match_capture(rows, [None, pc.signature(img)], img, guess=1.1)
        self.assertEqual(t, 1.2)


class ReportPressesTest(unittest.TestCase):
    def test_a_press_without_frame_ts_is_skipped(self):
        """Review PR #12: report_presses raised KeyError on such a press."""
        import contextlib
        import io
        import tempfile
        from pathlib import Path
        import cv2
        import numpy as np
        with tempfile.TemporaryDirectory() as tmp:
            cv2.imwrite(str(Path(tmp) / "press_000.png"), np.zeros((1600, 900, 3), np.uint8))
            meta = {"host_before_record": 0.0, "presses": [{"index": 0, "frame": "press_000.png"}]}
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                pc.report_presses([], [], meta, str(Path(tmp) / "clip.mp4"))
        self.assertIn("press 0: no frame_ts / tap_start", out.getvalue())


if __name__ == "__main__":
    unittest.main()
