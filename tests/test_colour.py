"""core.colour: the worst-block colour difference at a grey template match."""
import os
import unittest

import cv2
import numpy as np

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from core.colour import colour_diff  # noqa: E402


class ColourDiff(unittest.TestCase):
    def setUp(self):
        self.frame = np.random.default_rng(11).integers(
            0, 256, (120, 160, 3), dtype=np.uint8)

    def test_a_place_at_the_frames_edge_is_computable(self):
        for x, y, w, h in ((0, 0, 24, 16), (160 - 24, 120 - 16, 24, 16),
                           (136, 0, 24, 16), (0, 104, 24, 16)):
            with self.subTest(place=(x, y)):
                patch = self.frame[y:y + h, x:x + w]
                self.assertEqual(colour_diff(patch, self.frame, x, y), 0.0)

    def test_the_smallest_patch_a_condition_may_have(self):
        # SEEN_MIN is 24 x 16; one block is 8 px, the interior must remain.
        patch = self.frame[40:56, 40:64]
        value = colour_diff(patch, self.frame, 40, 40)
        self.assertIsInstance(value, float)
        self.assertEqual(value, 0.0)

    def test_wrong_input_is_none(self):
        patch = self.frame[40:56, 40:64]
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        for label, args in (
                ("no patch", (None, self.frame, 40, 40)),
                ("no frame", (patch, None, 40, 40)),
                ("grey patch", (gray, self.frame, 40, 40)),
                ("grey frame", (patch, gray, 40, 40)),
                ("one block", (self.frame[40:48, 40:48], self.frame, 40, 40)),
                ("left of frame", (patch, self.frame, -1, 40)),
                ("past right", (patch, self.frame, 160 - 23, 40)),
                ("past bottom", (patch, self.frame, 40, 120 - 15)),
                ("four channels", (np.zeros((16, 24, 4), np.uint8),
                                   self.frame, 40, 40))):
            with self.subTest(case=label):
                self.assertIsNone(colour_diff(*args))

    def test_same_luminance_and_another_hue_is_a_large_difference(self):
        gray = np.random.default_rng(3).integers(100, 151, (28, 40)).astype(np.int16)
        true = np.clip(np.stack([gray + 80, gray, gray - 30], axis=2),
                       0, 255).astype(np.uint8)
        look = np.clip(np.stack([gray, gray + 50, gray - 98], axis=2),
                       0, 255).astype(np.uint8)
        self.assertTrue(np.array_equal(cv2.cvtColor(true, cv2.COLOR_BGR2GRAY),
                                       cv2.cvtColor(look, cv2.COLOR_BGR2GRAY)))
        self.assertEqual(colour_diff(true, true, 0, 0), 0.0)
        frame = np.zeros((100, 100, 3), np.uint8)
        frame[30:58, 30:70] = look
        self.assertGreater(colour_diff(true, frame, 30, 30), 45)
