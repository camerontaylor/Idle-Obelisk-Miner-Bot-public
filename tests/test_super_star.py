"""Super stars (owner 2026-12-06): tapped by the star stream when their
violet rim shows (features/catcher.super_targets)."""
import os
import unittest

import cv2
import numpy as np

from features import catcher

DATA = os.path.join(os.path.dirname(__file__), "data")


def _field_set(name):
    """Frames stored as the 730x1010 field crop at (100, 100) of a 900x1600 frame."""
    frames = []
    for i in range(3):
        full = np.zeros((1600, 900, 3), np.uint8)
        full[100:1110, 100:830] = cv2.imread(os.path.join(DATA, "catcher", f"{name}_{i}.png"))
        frames.append(full)
    return frames


def _stars_set(name):
    """A tests/data/stars crop set (origin 140, 140; dark pixels blacked)."""
    frames = []
    for i in range(3):
        full = np.zeros((1600, 900, 3), np.uint8)
        crop = cv2.imread(os.path.join(DATA, "stars", f"{name}_{i}.png"))
        full[140:140 + crop.shape[0], 140:140 + crop.shape[1]] = crop
        frames.append(full)
    return frames


def _near(hits, x, y, r=60):
    return any((hx - x) ** 2 + (hy - y) ** 2 <= r * r for hx, hy in hits)


class SuperStarTest(unittest.TestCase):
    TIMES = [0.0, 0.43, 0.86]

    def test_finds_the_saved_super_stars(self):
        hits = catcher.super_targets(_field_set("superstar_field"), lead=0.0, times=self.TIMES)
        self.assertTrue(_near(hits, 650, 660), hits)
        hits = catcher.super_targets(_stars_set("super_120411"), lead=0.0, times=self.TIMES)
        self.assertTrue(_near(hits, 270, 320, r=70), hits)

    def test_ice_floor_rock_swap_is_not_a_super_star(self):
        """Pale blue ice rocks and a swapped-in flower move like the body; no rim."""
        frames = _field_set("ice_rockswap_field")
        self.assertTrue(catcher.moving_targets(frames, catcher.SUPER_STAR, lead=0.0, times=self.TIMES))
        self.assertEqual(catcher.super_targets(frames, lead=0.0, times=self.TIMES), [])

    def test_static_violet_flower_after_a_rock_swap_is_not_a_super_star(self):
        """2026-12-06 06:20 live false hit: ice rock -> violet-rimmed flower, then still."""
        self.assertEqual(catcher.super_targets(_field_set("ice_flower_field"), lead=0.0, times=self.TIMES), [])

    def test_gold_star_sets_have_no_super_star(self):
        for name in ("203807", "224143", "234955", "super_064513"):
            self.assertEqual(catcher.super_targets(_stars_set(name), lead=0.0, times=self.TIMES), [], name)

    def test_detail_marks_the_kind(self):
        hits = catcher.super_targets(_field_set("superstar_field"), lead=0.0, times=self.TIMES, detail=True)
        self.assertTrue(hits and all(t["kind"] == "super" for t in hits))


if __name__ == "__main__":
    unittest.main()
