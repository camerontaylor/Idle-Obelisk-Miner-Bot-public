"""Template matching accepts a colour (BGR) frame as well as a gray one."""
import unittest

import cv2
import numpy as np

from core import rotation_cache, vision


class ColorInputTest(unittest.TestCase):
    def _images(self):
        tpl = cv2.imread(f"{vision.IMG_DIR}/game_running.png", cv2.IMREAD_GRAYSCALE)
        self.assertIsNotNone(tpl)
        h, w = tpl.shape[:2]
        img = np.zeros((80, 80, 3), dtype=np.uint8)
        x, y = 8, 3
        img[y:y + h, x:x + w] = cv2.cvtColor(tpl, cv2.COLOR_GRAY2BGR)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        self.assertTrue(np.array_equal(gray[y:y + h, x:x + w], tpl))
        return img, gray

    def test_find_template_same_score_for_bgr_and_gray(self):
        bgr, gray = self._images()
        bgr_match = vision.find_template(bgr, "game_running.png", roi=(0, 0, 80, 80), threshold=0.8)
        gray_match = vision.find_template(gray, "game_running.png", roi=(0, 0, 80, 80), threshold=0.8)
        self.assertTrue(bgr_match["found"], bgr_match)
        self.assertEqual(bgr_match, gray_match)

    def test_find_template_rotating_same_score_for_bgr_and_gray(self):
        bgr, gray = self._images()
        kwargs = dict(roi=(0, 0, 80, 80), threshold=0.8, rotations=4, early_exit=False,
                      mask_mode="none", downscale=1)
        bgr_match = rotation_cache.find_template_rotating(bgr, "game_running.png", **kwargs)
        gray_match = rotation_cache.find_template_rotating(gray, "game_running.png", **kwargs)
        self.assertTrue(bgr_match["found"], bgr_match)
        self.assertEqual(bgr_match["score"], gray_match["score"])
        self.assertEqual((bgr_match["x"], bgr_match["y"]), (8, 3))


if __name__ == "__main__":
    unittest.main()
