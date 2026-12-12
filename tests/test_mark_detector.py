"""The Transmuter-mark detector (features/transmute_marks.py) and its CLI
(tools/mark_detector.py) on live floor-2 frames (2026-12-12), rock field
crops. Ported from feat/tick-recorder 55ca658."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from features import transmute_marks as tm

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/data/mark_detector"


def load_tool():
    spec = importlib.util.spec_from_file_location("mark_detector", ROOT / "tools/mark_detector.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def crop(name):
    img = cv2.imread(str(DATA / f"{name}.png"))
    assert img is not None, name
    return img


def full_frame(name):
    """The stored rock-field crop placed back into a 900x1600 frame."""
    img = np.zeros((1600, 900, 3), np.uint8)
    x1, y1, x2, y2 = tm.ROI
    img[y1:y2, x1:x2] = crop(name)
    return img


class CountTest(unittest.TestCase):
    def test_classes_on_live_frames(self):
        cases = {"fresh_unmarked": "unmarked", "marked_once": "marked", "marked_twice": "twice"}
        for name, want in cases.items():
            n = tm.count_marks(crop(name), roi=None)
            self.assertEqual(tm.classify(n), want, (name, n))
            self.assertEqual(tm.marked(n), want != "unmarked", (name, n))

    def test_calibration_margins(self):
        """MARKED_MIN sits between a fresh set (~1) and a set marked once (~20)."""
        self.assertEqual(tm.MARKED_MIN, 10)
        self.assertLess(tm.count_marks(crop("fresh_unmarked"), roi=None), tm.MARKED_MIN - 5)
        self.assertGreater(tm.count_marks(crop("marked_once"), roi=None), tm.MARKED_MIN + 5)

    def test_full_frame_uses_the_roi(self):
        self.assertEqual(tm.count_marks(full_frame("marked_once")),
                         tm.count_marks(crop("marked_once"), roi=None))

    def test_nothing_in_an_empty_field(self):
        self.assertEqual(tm.count_marks(np.zeros((1600, 900, 3), np.uint8)), 0)
        self.assertEqual(tm.count_marks(None), 0)

    def test_the_cli_is_the_feature_module(self):
        tool = load_tool()
        self.assertIs(tool.count_marks, tm.count_marks)
        self.assertEqual(tool.MARKED_MIN, tm.MARKED_MIN)


class ZoneTest(unittest.TestCase):
    """Calibrated for Stone (floors 1-8) only; elsewhere and on an unknown
    floor the answer is "unknown" (coordinator 2026-12-12: Jungle frames
    counted unmarked with marks visible)."""

    def test_zones(self):
        self.assertEqual(tm.CALIBRATED_ZONES, ("stone",))
        self.assertEqual(tm.zone_of(2), "stone")
        self.assertEqual(tm.zone_of(66), "jungle")
        self.assertIsNone(tm.zone_of(None))
        self.assertTrue(tm.calibrated(1) and tm.calibrated(8))
        self.assertFalse(tm.calibrated(9) or tm.calibrated(66) or tm.calibrated(None))

    def test_mark_state(self):
        self.assertEqual(tm.mark_state(full_frame("marked_once"), 2), "marked")
        self.assertEqual(tm.mark_state(full_frame("fresh_unmarked"), 2), "unmarked")
        self.assertEqual(tm.mark_state(full_frame("marked_once"), 66), "unknown")
        self.assertEqual(tm.mark_state(full_frame("fresh_unmarked"), 45), "unknown")
        self.assertEqual(tm.mark_state(full_frame("marked_once"), None), "unknown")


class PressesTest(unittest.TestCase):
    def test_each_press_scores_the_frame_before_it(self):
        tool = load_tool()
        with tempfile.TemporaryDirectory() as d:
            for ts, name in [(10.0, "marked_once"), (10.9, "fresh_unmarked"), (11.6, "fresh_unmarked")]:
                cv2.imwrite(str(Path(d) / f"{ts:.3f}.png"), full_frame(name))
            for ts in (10.1, 11.7):
                (Path(d) / f"{ts:.3f}.press").write_text("")
            res = tool.presses(d)
        self.assertEqual([r[3] for r in res], ["marked", "unmarked"])
        self.assertEqual([r[1] for r in res], [10.0, 11.6])


if __name__ == "__main__":
    unittest.main()
