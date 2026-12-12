"""tools/mark_detector.py on live floor-2 frames (2026-12-12), rock field crops."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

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
    tool = load_tool()
    img = np.zeros((1600, 900, 3), np.uint8)
    x1, y1, x2, y2 = tool.ROI
    img[y1:y2, x1:x2] = crop(name)
    return img


class CountTest(unittest.TestCase):
    def test_classes_on_live_frames(self):
        tool = load_tool()
        cases = {"fresh_unmarked": "unmarked", "marked_once": "marked", "marked_twice": "twice"}
        for name, want in cases.items():
            n = tool.count_marks(crop(name), roi=None)
            self.assertEqual(tool.classify(n), want, (name, n))

    def test_full_frame_uses_the_roi(self):
        tool = load_tool()
        self.assertEqual(tool.count_marks(full_frame("marked_once")),
                         tool.count_marks(crop("marked_once"), roi=None))

    def test_nothing_in_an_empty_field(self):
        tool = load_tool()
        self.assertEqual(tool.count_marks(np.zeros((1600, 900, 3), np.uint8)), 0)
        self.assertEqual(tool.count_marks(None), 0)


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
