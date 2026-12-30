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
                 if found[key]["views"] != golden[key]["views"]]
        self.assertEqual(views[:5], [], f"{len(views)} cells differ in a view")

    def test_the_grid_is_wide_enough_to_tell_the_modes_apart(self):
        golden = json.loads(grid.GOLDEN.read_text(encoding="utf-8"))
        self.assertGreater(len(golden["cells"]), 3000)
        self.assertGreaterEqual(len({digest for digest, _view in golden["cells"].values()}), 40)
        self.assertGreaterEqual(len(golden["views"]), 10)


if __name__ == "__main__":
    unittest.main()
