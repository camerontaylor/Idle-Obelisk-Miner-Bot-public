"""features/buff_zone.py: the collapsed stats panel is found and reopened (owner 2026-12-14)."""
import unittest
from pathlib import Path

import cv2
import numpy as np

from features import buff_zone as bz
from tests.frame_helpers import make_frame

DATA = Path(__file__).resolve().parent / "data" / "stats_panel"


def frame(name):
    """A 900 x 1600 frame with the saved panel crop (x 0-160, y 380-800) in place."""
    img = np.zeros((1600, 900, 3), np.uint8)
    img[380:800, 0:160] = cv2.imread(str(DATA / name))
    return img


class StatsPanelTest(unittest.TestCase):
    def test_a_collapsed_panel_is_found_where_it_sits(self):
        for name, y in (("closed_y526.png", 526), ("closed_y573.png", 573)):
            score, at = bz.panel_closed_score(frame(name))
            self.assertGreaterEqual(score, bz.PANEL_THRESHOLD, name)
            self.assertEqual(at, (60, y), name)
            self.assertIn("stats panel collapsed",
                          bz.panel_closed_detect(make_frame(frame(name))))

    def test_an_open_panel_or_a_bad_frame_is_no_hit(self):
        self.assertLess(bz.panel_closed_score(frame("open.png"))[0], 0.7)
        self.assertIsNone(bz.panel_closed_detect(make_frame(frame("open.png"))))
        self.assertIsNone(bz.panel_closed_detect(make_frame(None)))
        self.assertIsNone(bz.panel_closed_detect(
            make_frame(np.zeros((100, 100, 3), np.uint8))))

    def test_only_the_act_mode_reacts(self):
        # CodeRabbit: BUFF_ZONE_MODE off / observe never queue the tap
        from unittest import mock
        for m, hit in (("act", True), ("observe", False), ("off", False)):
            with mock.patch.object(bz.s, "BUFF_ZONE_MODE", m, create=True):
                self.assertEqual(bz.panel_closed_detect(
                    make_frame(frame("closed_y526.png"))) is not None, hit, m)

    def test_the_watcher_triggers_a_one_tap_workflow(self):
        from config.config_workflows import WORKFLOWS as W
        from features import watch_list
        w = watch_list.get("stats_panel_closed")
        self.assertEqual((w.needs_mine, w.every_s), (True, 30.0))
        wf = W["stats_panel_open"]
        self.assertTrue(wf["enabled_default"])
        self.assertEqual(wf["triggers"], [{"watcher": "stats_panel_closed", "cooldown_s": 120.0}])
        (step,) = wf["steps"]
        self.assertEqual((step["type"], step["template"], step["clicks"], step["optional"]),
                         ("click_template", bz.PANEL_TEMPLATE, 1, True))
        self.assertEqual(tuple(step["roi"]), bz.PANEL_ROI)
        self.assertEqual(step["threshold"], bz.PANEL_THRESHOLD)


if __name__ == "__main__":
    unittest.main()
