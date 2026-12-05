"""Pin the star detector's score on the labelled sets in tests/data/stars
(tools/eval_catcher.py) and the guards of its two-frame edge entry."""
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


class StarDatasetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sets = eval_catcher.load()

    def test_dataset_shape(self):
        stars = sum(len(s["stars"]) for s in self.sets.values())
        negatives = sum(1 for s in self.sets.values() if not s["stars"])
        self.assertEqual((len(self.sets), stars, negatives), (65, 43, 25))

    def test_star_spec_finds_every_star_without_false_hits(self):
        r = eval_catcher.evaluate(self.sets, catcher.STAR)
        self.assertEqual(r["fps"], [], "false hits")
        self.assertEqual(r["misses"], [], "missed stars")

    def test_founders_crate_is_never_a_target(self):
        crates = [n for n, s in self.sets.items() if "Founders crate" in s["note"] and not s["stars"]]
        self.assertGreaterEqual(len(crates), 4)
        loose = dict(catcher.STAR, target_area=0, tol_rel=0.8, skip_crate=True)
        for n in crates:
            self.assertEqual(eval_catcher.detect(self.sets[n], loose), [], n)


def disc_frames(points, radii, colour=(30, 230, 250)):   # hue 27, like a star body
    """Three dark frames with a gold disc per frame (None: no disc)."""
    frames = []
    for p, r in zip(points, radii):
        img = np.full((1600, 900, 3), (40, 20, 10), np.uint8)
        if p is not None:
            cv2.circle(img, p, r, colour, -1)
        frames.append(img)
    return frames


class EdgePairTest(unittest.TestCase):
    T = [0.0, 0.45, 0.9]

    def targets(self, frames, **over):
        return catcher.moving_targets(frames, dict(catcher.STAR, **over), lead=0.0, times=self.T)

    def test_star_entering_from_the_bottom_is_targeted(self):
        # half a star at the field bottom (1060), then fully inside
        frames = disc_frames([None, (400, 1060), (400, 1020)], [0, 32, 32])
        self.assertEqual(self.targets(frames), [(400, 1020)])
        self.assertEqual(self.targets(frames, edge_pairs=False), [])

    def test_pair_in_the_middle_of_the_field_is_not_a_target(self):
        frames = disc_frames([None, (400, 600), (400, 560)], [0, 32, 32])
        self.assertEqual(self.targets(frames), [])

    def test_blob_leaving_toward_the_edge_is_not_a_target(self):
        frames = disc_frames([None, (400, 1020), (400, 1050)], [0, 32, 32])
        self.assertEqual(self.targets(frames), [])

    def test_shrinking_pair_is_not_an_entering_star(self):
        frames = disc_frames([None, (400, 1040), (400, 1000)], [0, 40, 30])
        self.assertEqual(self.targets(frames), [])

    def test_too_fast_pair_is_not_a_star(self):
        # 140 px per 0.45 s = 311 px/s: an ore lattice step, not a star
        frames = disc_frames([None, (400, 1060), (400, 920)], [0, 32, 32])
        self.assertEqual(self.targets(frames), [])


class CoreHueTest(unittest.TestCase):
    def test_orange_drift_without_gold_body_is_not_a_star(self):
        # Cloud floors: orange sand patches (hue 14-20) drift with the clouds
        sand = (30, 160, 250)    # hue about 18
        frames = [f for f in disc_frames([(400, 700), (400, 660), (400, 620)], [32] * 3, colour=sand)]
        times = [0.0, 0.45, 0.9]
        self.assertEqual(catcher.moving_targets(frames, catcher.STAR, lead=0.0, times=times), [])
        self.assertEqual(catcher.moving_targets(frames, dict(catcher.STAR, core_min=0), lead=0.0, times=times),
                         [(400, 620)])


class StaticDropTest(unittest.TestCase):
    def test_star_over_static_gold_is_found(self):
        frames = []
        # a gold star passing a still gold patch (lava glow, decor) within
        # the cluster radius: merged, the pair's centroid barely moves
        for y in (720, 680, 640):
            img = np.full((1600, 900, 3), (40, 20, 10), np.uint8)
            cv2.rectangle(img, (470, 560), (510, 680), (40, 200, 250), -1)
            cv2.circle(img, (430, y), 32, (30, 230, 250), -1)
            frames.append(img)
        found = catcher.moving_targets(frames, catcher.STAR, lead=0.0, times=[0.0, 0.45, 0.9])
        self.assertEqual(found, [(430, 640)])
        self.assertEqual(catcher.moving_targets(frames, dict(catcher.STAR, static_drop=False), lead=0.0,
                                                times=[0.0, 0.45, 0.9]), [])


if __name__ == "__main__":
    unittest.main()
