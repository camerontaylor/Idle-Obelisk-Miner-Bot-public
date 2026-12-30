"""The same floor owner before and after `floor_mode` is dissolved
(docs/SIMPLIFY_PLAN.md S3b). See tests/floor_mode_parity.py for the grid."""
import json
import unittest

from tests import floor_mode_parity as grid


class FloorModeParityTest(unittest.TestCase):
    def test_every_cell_gives_the_golden_floor_owner_and_views(self):
        golden = grid.unpack(json.loads(grid.GOLDEN.read_text(encoding="utf-8")))
        found = grid.answers()
        self.assertEqual(set(found), set(golden))
        wrong = [key for key in sorted(golden)
                 if found[key]["claims"] != golden[key]["claims"]]
        self.assertEqual(wrong[:20], [], f"{len(wrong)} of {len(golden)} cells claim differently")
        views = [(key, golden[key]["views"], found[key]["views"]) for key in sorted(golden)
                 if found[key]["views"] != golden[key]["views"] and not grid.views_exempt(key)]
        self.assertEqual(views[:5], [], f"{len(views)} cells differ in a view")

    def test_the_exempt_cells_are_the_one_ambiguous_combination_and_differ_only_there(self):
        golden = grid.unpack(json.loads(grid.GOLDEN.read_text(encoding="utf-8")))
        found = grid.answers()
        exempt = [key for key in golden if grid.views_exempt(key)]
        self.assertTrue(exempt)
        self.assertLess(len(exempt), len(golden) // 20)
        for key in exempt:
            self.assertEqual(found[key]["claims"], golden[key]["claims"], key)   # the claim is exact
            old, new = golden[key]["views"], found[key]["views"]
            differing = {name for name in old if old[name] != new[name]}
            self.assertLessEqual(differing, {"park_floor_min_19", "following"}, key)

    def test_the_grid_is_wide_enough_to_tell_the_modes_apart(self):
        golden = json.loads(grid.GOLDEN.read_text(encoding="utf-8"))
        self.assertGreater(len(golden["cells"]), 3000)
        self.assertGreaterEqual(len({digest for digest, _view in golden["cells"].values()}), 40)
        self.assertGreaterEqual(len(golden["views"]), 10)


if __name__ == "__main__":
    unittest.main()
