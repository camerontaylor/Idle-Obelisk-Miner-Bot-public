"""tools/build_floor_profiles.py: learned sample crops join the sweep."""
from pathlib import Path
import tempfile
import unittest

import cv2
import numpy as np

from features import detect_floor as df
from tools import build_floor_profiles as bfp

DATA = Path(__file__).parent / "data"


class LoadCropsTests(unittest.TestCase):
    def test_learned_crops_are_added_by_floor(self):
        frame = cv2.imread(str(DATA / "floors" / "mine_floor27_space.png"))
        crop = df.crop(frame)
        with tempfile.TemporaryDirectory() as d:
            for name in ("f027_20261214_101500_panel.png", "f027_20261214_111500_move.png",
                         "f048_20261214_121500_contract.png"):
                cv2.imwrite(str(Path(d) / name), crop)
            cv2.imwrite(str(Path(d) / "f27_1.png"), frame)       # a sweep name: not a crop
            (Path(d) / "notes.txt").write_text("x")
            sigs, skipped = bfp.load_crops([d, d + "/."], {27: [np.zeros(240, np.float32)]})
        self.assertEqual(skipped, [])
        self.assertEqual(sorted((f, len(v)) for f, v in sigs.items()), [(27, 3), (48, 1)])
        self.assertAlmostEqual(df.distance(sigs[27][1], df.signature(crop)), 0.0, places=5)


if __name__ == "__main__":
    unittest.main()
