"""Galactic Rainbow floor detector (features/catcher.py galactic_*)."""
import collections
from pathlib import Path
import unittest
from unittest import mock

import cv2
import numpy as np

from features import catcher
from tests.frame_helpers import make_frame

DATA = Path(__file__).parent / "data"


def _mine(name):
    """A full frame with the saved BURST_ROI crop in place."""
    img = np.zeros((1600, 900, 3), np.uint8)
    x1, y1, x2, y2 = catcher.BURST_ROI
    img[y1:y2, x1:x2] = cv2.imread(str(DATA / "galactic" / f"{name}.png"))
    return img


class GalacticBurstTest(unittest.TestCase):
    def test_galactic_floors_in_three_biomes_and_both_pulse_phases(self):
        for name in ("floor113_dim", "floor113_bright", "jungle", "jungle_fading", "temple"):
            with self.subTest(name):
                self.assertTrue(catcher.galactic_burst(_mine(name))[0])
                self.assertTrue(catcher.rainbow_burst(_mine(name))[0])   # a rainbow floor too

    def test_violet_rings_and_the_nearest_saved_frame_are_not_galactic(self):
        for name in ("not_rings_only", "not_nearest"):
            with self.subTest(name):
                self.assertFalse(catcher.galactic_burst(_mine(name))[0])

    def test_rings_without_a_rainbow_are_not_rainbow(self):
        self.assertFalse(catcher.rainbow_burst(_mine("not_rings_only"))[0])

    def test_a_galactic_floor_keeps_the_rainbow_time(self):
        """Both pulse phases in one set: the old rule saw only the bright one."""
        from core import frames as frame_store
        dim, bright = _mine("floor113_dim"), _mine("floor113_bright")
        with mock.patch.object(frame_store, "_recent", collections.deque(maxlen=3)), \
                mock.patch.object(catcher, "_rainbow_since", None), \
                mock.patch.object(catcher, "_rainbow_reported", False), \
                mock.patch.object(catcher, "_save_set", return_value=""), \
                mock.patch.object(catcher, "bot_log"), \
                mock.patch.object(catcher.time, "time", return_value=101.0):
            for i, img in enumerate((dim, bright, dim)):
                frame_store.publish(make_frame(img, ts=100.0 + 0.4 * i))
            self.assertEqual(catcher.rainbow_detect(make_frame(dim, ts=100.8)), "rainbow start")
            self.assertEqual(catcher.rainbow_lasting(), 1.0)

    def test_plain_rainbow_and_other_floors_are_not_galactic(self):
        files = sorted((DATA / "grainbow").glob("*.png")) + [
            DATA / "catcher/rainbow_burst.png", DATA / "catcher/magma_floor_16.png"]
        self.assertGreater(len(files), 10)
        for path in files:
            with self.subTest(path.name):
                self.assertFalse(catcher.galactic_burst(cv2.imread(str(path)))[0])


class GalacticDetectTest(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(catcher, "_galactic_since", None),
                  mock.patch.object(catcher, "_galactic_seen", 0.0),
                  mock.patch.object(catcher, "bot_log"),
                  mock.patch.object(catcher, "galactic_burst",
                                    side_effect=lambda img: (img == "galactic", 0, 0))):
            p.start()
            self.addCleanup(p.stop)
        saver = mock.patch.object(catcher, "_save_set", return_value="saved")
        self.save = saver.start()
        self.addCleanup(saver.stop)

    def see(self, img, ts):
        return catcher.galactic_detect(make_frame(img, ts=ts))

    def test_one_hit_and_one_saved_frame_per_floor(self):
        self.assertIsNone(self.see("plain", 99.0))
        self.assertEqual(catcher.galactic_lasting(), 0.0)
        self.assertEqual(self.see("galactic", 100.0), "galactic rainbow floor")
        self.assertGreater(catcher.galactic_lasting(), 0.0)
        for ts in (101.0, 102.0, 103.0):
            self.assertIsNone(self.see("galactic", ts))
        self.assertEqual(catcher.galactic_lasting(), 3.0)
        self.save.assert_called_once()

    def test_a_short_miss_keeps_the_floor_and_a_long_one_ends_it(self):
        self.see("galactic", 100.0)
        self.assertIsNone(self.see("plain", 101.0))
        self.assertIsNone(self.see("galactic", 101.4))
        self.assertAlmostEqual(catcher.galactic_lasting(), 1.4)
        self.assertIsNone(self.see("plain", 103.0))
        self.assertEqual(catcher.galactic_lasting(), 0.0)
        self.assertEqual(self.see("galactic", 104.0), "galactic rainbow floor")

    def test_a_galactic_floor_after_a_gap_without_mine_frames_is_a_new_one(self):
        self.see("galactic", 100.0)
        self.see("galactic", 101.0)
        self.assertEqual(self.see("galactic", 130.0), "galactic rainbow floor")
        self.assertLess(catcher.galactic_lasting(), 1.0)
        self.assertEqual(self.save.call_count, 2)


if __name__ == "__main__":
    unittest.main()
