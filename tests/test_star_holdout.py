"""Frozen star-detector holdout (tests/data/stars_holdout, never tune on it).

The goal is precision 1.0 (no false taps). The current spec does not reach
it: two false hits are known and pinned here so a change that adds a third,
or fixes one, shows up. Recall is pinned at a floor just under the measured
18/23.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

import eval_catcher  # noqa: E402
from features import catcher  # noqa: E402

HOLDOUT = os.path.join(ROOT, "tests", "data", "stars_holdout")

# set -> why the current spec fires wrongly there
KNOWN_FALSE_HITS = {
    "inc_20261205_000032_0038": "hit lands on the sparkle trail, ~76 px from the star body",
}
# fixed by catcher.burst_on_mine (a burst must show the mine HUD in every frame)
SCREEN_CHANGE_SETS = ("inc_20261205_005113_0077", "inc_20261205_003458_0036", "inc_20261205_003458_0103")
RECALL_FLOOR = 0.75   # measured 18/23 = 0.78


class StarHoldoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sets = eval_catcher.load(HOLDOUT)
        cls.result = eval_catcher.evaluate(cls.sets, catcher.STAR)

    def test_holdout_shape(self):
        stars = sum(len(s["stars"]) for s in self.sets.values())
        negatives = sum(1 for s in self.sets.values() if not s["stars"])
        self.assertEqual((len(self.sets), stars, negatives), (77, 23, 55))

    def test_no_false_hits_beyond_the_known_two(self):
        fp_sets = {name for name, _ in self.result["fps"]}
        self.assertEqual(fp_sets, set(KNOWN_FALSE_HITS), "false hits changed")

    def test_screen_change_negatives_have_no_false_hit(self):
        fp_sets = {name for name, _ in self.result["fps"]}
        for n in SCREEN_CHANGE_SETS:
            self.assertIn(n, self.sets)
            self.assertNotIn(n, fp_sets, n)
            self.assertFalse(catcher.burst_on_mine(self.sets[n]["frames"]), n)

    def test_observe_discards_a_burst_that_leaves_the_mine(self):
        n = SCREEN_CHANGE_SETS[0]
        it = iter(self.sets[n]["frames"])
        targets, since = catcher.observe(lambda: next(it), lambda _s: None, catcher.STAR)
        self.assertEqual(targets, [])
        self.assertIsNotNone(since)

    def test_recall_floor(self):
        self.assertGreaterEqual(self.result["recall"], RECALL_FLOOR)


if __name__ == "__main__":
    unittest.main()
