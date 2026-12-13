"""catcher._blob_list sums hue only over blob pixels with a sine/cosine table
(2026-12-13 speed-up). Pin it to the previous whole-field implementation,
result for result, on the labelled star sets and on synthetic frames."""
import os
import sys
import unittest

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

import eval_catcher  # noqa: E402
from features import catcher  # noqa: E402


def reference_blob_list(img, spec, colour=None):
    """catcher._blob_list as of 017049d (whole-field np.sin/np.cos)."""
    mask, h, ox, oy = colour if colour is not None else catcher._colour_mask(img, spec)
    if spec.get("core_hue"):
        lo, hi = spec["core_hue"]
        core_px = (mask & (h >= lo) & (h <= hi)).astype(np.float64)
    else:
        core_px = None
    mask = mask.astype(np.uint8)
    mask = cv2.dilate(mask, np.ones((5, 5), np.uint8))
    count, labels, stats, cents = cv2.connectedComponentsWithStats(mask, 8)
    a_lo, a_hi = spec["area"]
    ang = h.astype(np.float32) * (np.pi / 90.0)
    lab = labels.ravel()
    sin = np.bincount(lab, weights=(np.sin(ang) * mask).ravel(), minlength=count)
    cos = np.bincount(lab, weights=(np.cos(ang) * mask).ravel(), minlength=count)
    hues = (np.degrees(np.arctan2(sin, cos)) % 360.0) / 2.0
    cores = (np.bincount(lab, weights=core_px.ravel(), minlength=count) if core_px is not None
             else np.zeros(count))
    parts = [(float(cents[i][0]) + ox, float(cents[i][1]) + oy, int(stats[i][4]), float(hues[i]), int(cores[i]))
             for i in range(1, count)]
    if spec.get("cluster"):
        min_part = spec.get("cluster_min", catcher.CLUSTER_MIN_AREA)
        parts = catcher._cluster([p for p in parts if p[2] >= min_part], spec["cluster"])
    return [p for p in parts if a_lo <= p[2] <= a_hi]


SPECS = {"STAR": catcher.STAR, "SUPER": catcher.SUPER, "SUPER_STAR": catcher.SUPER_STAR}


class BlobListParityTest(unittest.TestCase):
    def assertSame(self, img, spec, colour=None, msg=None):
        self.assertEqual(catcher._blob_list(img, spec, colour=colour),
                         reference_blob_list(img, spec, colour=colour), msg)

    def test_labelled_star_sets(self):
        sets = eval_catcher.load()
        checked = 0
        for name, s in sets.items():
            for i, img in enumerate(s["frames"]):
                for spec_name, spec in SPECS.items():
                    self.assertSame(img, spec, msg=f"{name}_{i} {spec_name}")
                    checked += 1
        self.assertGreater(checked, 500)

    def test_static_drop_masks(self):
        # frame_blobs passes masks with the static pixels removed.
        s = next(iter(eval_catcher.load().values()))
        colours = [catcher._colour_mask(img, catcher.STAR) for img in s["frames"]]
        static = colours[0][0] & colours[1][0] & colours[2][0]
        for img, (m, h, ox, oy) in zip(s["frames"], colours):
            self.assertSame(img, catcher.STAR, colour=(m & ~static, h, ox, oy))

    def test_synthetic_frames_with_many_blobs(self):
        rng = np.random.default_rng(7)
        for trial in range(40):
            img = np.zeros((1600, 900, 3), np.uint8)
            for _ in range(int(rng.integers(0, 15))):
                centre = (int(rng.integers(150, 780)), int(rng.integers(150, 1060)))
                bgr = tuple(int(c) for c in rng.integers(0, 256, 3))
                cv2.circle(img, centre, int(rng.integers(5, 60)), bgr, -1)
            for spec_name, spec in SPECS.items():
                self.assertSame(img, spec, msg=f"trial {trial} {spec_name}")

    def test_empty_frame_and_float_hue_fallback(self):
        img = np.zeros((1600, 900, 3), np.uint8)
        self.assertEqual(catcher._blob_list(img, catcher.STAR), [])
        cv2.circle(img, (400, 500), 40, (0, 200, 255), -1)
        m, h, ox, oy = catcher._colour_mask(img, catcher.STAR)
        as_float = (m, h.astype(np.float32), ox, oy)
        self.assertEqual(catcher._blob_list(img, catcher.STAR, colour=as_float),
                         reference_blob_list(img, catcher.STAR, colour=as_float))


if __name__ == "__main__":
    unittest.main()
