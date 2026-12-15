"""Stars over star-coloured sand (floor 36, Cloud zone; 2026-12-15): the
STAR_CORE pass in catcher.star_targets finds the stars that STAR alone loses
there, and the union keeps the labelled set in tests/data/stars clean."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

import eval_catcher  # noqa: E402
from features import catcher  # noqa: E402

SAND = os.path.join(ROOT, "tests", "data", "stars_sand")


def union_detect(s, _spec):
    return catcher.star_targets(s["frames"], lead=0.0, exclude=catcher.STAR_EXCLUDE, times=s["times"])


def evaluate_union(sets):
    orig = eval_catcher.detect
    eval_catcher.detect = union_detect
    try:
        return eval_catcher.evaluate(sets, catcher.STAR)
    finally:
        eval_catcher.detect = orig


class StarSandTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sand = eval_catcher.load(SAND)
        cls.labelled = eval_catcher.load()

    def test_sand_sets_shape(self):
        stars = sum(len(s["stars"]) for s in self.sand.values())
        self.assertEqual((len(self.sand), stars), (6, 6))

    def test_star_alone_loses_stars_on_sand(self):
        # documents why STAR_CORE exists; if STAR alone finds them all, it may go
        r = eval_catcher.evaluate(self.sand, catcher.STAR)
        self.assertGreaterEqual(r["fn"], 3, r["misses"])

    def test_union_finds_every_star_on_sand_without_false_hits(self):
        r = evaluate_union(self.sand)
        self.assertEqual(r["fps"], [], "false hits")
        self.assertEqual(r["misses"], [], "missed stars")

    def test_union_keeps_the_labelled_set_clean(self):
        r = evaluate_union(self.labelled)
        self.assertEqual(r["fps"], [], "false hits")
        self.assertEqual(r["misses"], [], "missed stars")

    def test_core_colour_matches_a_direct_mask(self):
        frame = self.sand["sand_026"]["frames"][2]
        derived = catcher.core_colour(catcher._colour_mask(frame, catcher.STAR))[0]
        direct = catcher._colour_mask(frame, catcher.STAR_CORE)[0]
        self.assertTrue((derived == direct).all())

    def test_one_target_per_star(self):
        s = self.sand["sand_323"]
        found = union_detect(s, None)
        self.assertEqual(len(found), 2, found)


if __name__ == "__main__":
    unittest.main()
