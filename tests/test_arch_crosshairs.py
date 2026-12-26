"""Digsite crosshair detector (features/arch_crosshairs.py) on recorded frames
(tests/data/archaeology/digsite_*.png, agent-job captures of 2026-12-25/26)."""
import os
import unittest
from pathlib import Path

import cv2
import numpy as np

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from features import arch_crosshairs as ch  # noqa: E402

TESTS = Path(__file__).resolve().parent / "data"
DATA = TESTS / "archaeology"
RED_BGR = (59, 44, 226)        # close to a crosshair's own colour, HSV (178, 205, 226)


def frame(path):
    img = cv2.imread(str(path))
    assert img is not None, path
    return img


def cells(img):
    return [(c.col, c.row) for c in ch.find(img)]


class CrosshairTests(unittest.TestCase):
    def test_every_crosshair_and_nothing_else(self):
        for name, expected in (("digsite_4red", [(0, 1), (4, 2), (5, 2), (3, 3)]),
                               ("digsite_3red", [(5, 0), (5, 1), (3, 2)]),
                               ("digsite_1red_tooltip", [(4, 2)])):
            with self.subTest(name):
                self.assertEqual(cells(frame(DATA / f"{name}.png")), expected)

    def test_counts_stay_well_clear_of_the_limit(self):
        for name in ("digsite_4red", "digsite_3red", "digsite_1red_tooltip"):
            for hit in ch.find(frame(DATA / f"{name}.png")):
                self.assertGreater(hit.px, 1.5 * ch.MIN_PX)

    def test_target_is_the_centre_of_the_cell(self):
        hit = ch.find(frame(DATA / "digsite_1red_tooltip.png"))[0]
        self.assertEqual((hit.x, hit.y), (610, 924))

    def test_other_screens_are_not_the_digsite(self):
        others = [p for p in sorted(DATA.glob("*.png")) if not p.name.startswith("digsite_")]
        others.append(TESTS / "stats_export" / "mine.png")
        self.assertGreater(len(others), 15)
        for path in others:
            with self.subTest(path.name):
                self.assertFalse(ch.on_digsite(frame(path)))
                self.assertEqual(ch.find(frame(path)), [])

    def test_crosshairs_without_the_digsite_marker_give_no_target(self):
        """The same coordinates are the stat and cost buttons on Upgrades."""
        img = frame(DATA / "digsite_4red.png")
        x1, y1, x2, y2 = ch.DIGSITE_ROI
        img[y1:y2, x1:x2] = 0
        self.assertEqual(ch.find(img), [])

    def test_crosshairs_pasted_on_the_upgrades_tab_give_no_target(self):
        img = frame(DATA / "upgrades_top.png")
        img[630:1120, 90:810] = frame(DATA / "digsite_4red.png")[630:1120, 90:810]
        self.assertEqual(ch.find(img), [])

    def test_a_page_dimmed_behind_a_popup_gives_no_target(self):
        """The marker match ignores brightness; the colour test does not."""
        img = (frame(DATA / "digsite_4red.png") * 0.5).astype(np.uint8)
        self.assertTrue(ch.on_digsite(img))
        self.assertEqual(ch.find(img), [])

    def test_a_red_bar_is_not_a_crosshair(self):
        img = frame(DATA / "digsite_3red.png")
        before = cells(img)
        cv2.rectangle(img, (150, 1040), (215, 1056), RED_BGR, -1)     # > MIN_PX, 17 px high
        self.assertGreater(int(ch._red(img[1031 - 45:1031 + 45, 183 - 45:183 + 45]).sum()), ch.MIN_PX)
        self.assertEqual(cells(img), before)

    def test_no_or_grey_frame(self):
        self.assertEqual(ch.find(None), [])
        self.assertEqual(ch.find(cv2.cvtColor(frame(DATA / "digsite_4red.png"), cv2.COLOR_BGR2GRAY)), [])


if __name__ == "__main__":
    unittest.main()
