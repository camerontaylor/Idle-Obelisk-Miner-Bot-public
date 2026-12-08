"""Challenge-ready watcher and the challenge_claim workflow (owner 2026-12-09).

Frames in tests/data/challenges/ are live saturn frames of 2026-12-09 ~08:28:
the mine with the yellow dot on the menu button, the mine without it (07:14),
the main menu with the dot on the Challenges tile, and the Challenges page
with "Extreme Challenge 1" at 1/1 and the Complete Challenge button.
"""
import unittest
from pathlib import Path

import cv2

from config import config_workflows as cw
from features import challenges

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/data/challenges"
TPL = ROOT / "images/workflows"


def frame(name):
    img = cv2.imread(str(DATA / f"{name}.png"))
    assert img is not None, name
    return img


def best(img, tpl_rel, roi):
    tpl = cv2.imread(str(TPL / f"{tpl_rel}.png"), cv2.IMREAD_GRAYSCALE)
    x1, y1, x2, y2 = roi
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)[y1:y2, x1:x2]
    res = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    return score, (loc[0] + x1 + tpl.shape[1] // 2, loc[1] + y1 + tpl.shape[0] // 2)


class DotDetectorTest(unittest.TestCase):
    def test_dot_on_the_menu_button(self):
        self.assertGreaterEqual(challenges.dot_pixels(frame("main_menu_dot")), 300)
        self.assertIn("challenge ready", challenges.detect(frame("main_menu_dot")))

    def test_no_dot(self):
        self.assertEqual(challenges.dot_pixels(frame("main_no_dot")), 0)
        self.assertIsNone(challenges.detect(frame("main_no_dot")))

    def test_bad_frames(self):
        self.assertIsNone(challenges.detect(None))
        self.assertIsNone(challenges.detect(frame("main_menu_dot")[:800]))


class TemplateTest(unittest.TestCase):
    def test_challenges_label_with_and_without_the_dot(self):
        score, (x, y) = best(frame("menu_challenges_dot"), "menu/permanent/challenges_label_tpl", (10, 100, 890, 770))
        self.assertGreater(score, 0.95)
        self.assertEqual((abs(x - 667) <= 3, abs(y - 464) <= 3), (True, True))
        # the old tile template drops below 0.9 under the dot: why the label is used
        old, _ = best(frame("menu_challenges_dot"), "menu/permanent/challenges_tpl", (10, 100, 890, 770))
        self.assertLess(old, 0.9)

    def test_complete_button(self):
        score, (x, y) = best(frame("challenges_complete_ready"),
                             "menu/permanent/challenges/complete_challenge_tpl", (250, 480, 650, 720))
        self.assertGreater(score, 0.95)
        self.assertEqual((abs(x - 450) <= 3, abs(y - 606) <= 3), (True, True))
        none, _ = best(frame("main_no_dot"), "menu/permanent/challenges/complete_challenge_tpl", (250, 480, 650, 720))
        self.assertLess(none, 0.5)
        for st in cw._DEFAULT_WORKFLOWS[challenges.TRIGGER]["steps"]:
            if st.get("template", "").endswith("complete_challenge_tpl"):
                self.assertLessEqual(st["threshold"], 0.75)   # live 08:33 scored 0.855


class WorkflowTest(unittest.TestCase):
    def test_claim_workflow_shape(self):
        wf = cw._DEFAULT_WORKFLOWS[challenges.TRIGGER]
        self.assertTrue(wf["inactive"])
        steps = wf["steps"]
        menu, tile = steps[1], steps[2]
        self.assertEqual(menu["template"], "menu/main_menu_tpl")
        self.assertEqual(menu["expect"]["template"], tile["template"])
        self.assertEqual(tile["offset_y"], -64)     # label (667,464) -> icon (666,400)
        completes = [s for s in steps if s.get("template", "").endswith("complete_challenge_tpl")]
        self.assertEqual(len(completes), 2)
        self.assertTrue(all(s["optional"] for s in completes))   # nothing to collect: no tap, no failure
        self.assertEqual(steps[-1]["template"], "menu/close_menu_tpl")

    def test_watcher_triggers_the_workflow(self):
        from features import watchers
        challenges.register_watcher()
        w = watchers.get("challenge_ready")
        self.assertEqual(w.trigger, challenges.TRIGGER)
        self.assertTrue(w.needs_mine)
        self.assertGreaterEqual(w.cooldown_s, 300)


if __name__ == "__main__":
    unittest.main()
