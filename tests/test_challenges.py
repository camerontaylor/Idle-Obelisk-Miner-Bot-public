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
from tests.frame_helpers import make_frame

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
        self.assertIn("challenge ready",
                      challenges.detect(make_frame(frame("main_menu_dot"))))

    def test_no_dot(self):
        self.assertEqual(challenges.dot_pixels(frame("main_no_dot")), 0)
        self.assertIsNone(challenges.detect(make_frame(frame("main_no_dot"))))

    def test_bad_frames(self):
        self.assertIsNone(challenges.detect(make_frame(None)))
        self.assertIsNone(challenges.detect(make_frame(frame("main_menu_dot")[:800])))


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
        self.assertNotIn("inactive", wf)
        self.assertTrue(wf["enabled_default"])
        self.assertEqual(wf["triggers"], [{"watcher": "challenge_ready", "cooldown_s": 600.0}])
        steps = wf["steps"]
        menu, tile = steps[1], steps[2]
        self.assertEqual(menu["template"], "menu/main_menu_tpl")
        self.assertEqual(menu["expect"]["template"], tile["template"])
        self.assertEqual(tile["offset_y"], -64)     # label (667,464) -> icon (666,400)
        completes = [s for s in steps if s.get("template", "").endswith("complete_challenge_tpl")]
        self.assertEqual(len(completes), 2)
        self.assertTrue(all(s["optional"] for s in completes))   # nothing to collect: no tap, no failure
        closer = steps[-1]                     # _close_menu: menu X, else the HUD panels' X
        self.assertEqual(closer["type"], "if")
        self.assertEqual(closer["branches"][0]["steps"][0]["template"], "menu/close_menu_tpl")
        self.assertEqual(closer["else_steps"][0]["template"], "hud/panel_close_tpl")

    def test_watcher_triggers_the_workflow(self):
        from features import watch_list
        w = watch_list.get("challenge_ready")
        self.assertEqual((w.every_s, w.needs_mine), (30.0, True))
        wf = cw._DEFAULT_WORKFLOWS[challenges.TRIGGER]
        trigger = next(t for t in wf["triggers"] if t.get("watcher") == w.name)
        self.assertGreaterEqual(trigger["cooldown_s"], 300)


if __name__ == "__main__":
    unittest.main()


class ChallengeTargetTest(unittest.TestCase):
    """Owner 2026-12-09: "Stay mining demonite until the challenge completes"."""

    def setUp(self):
        import tempfile
        from unittest import mock
        from features import floors, targets
        self.targets, self.floors = targets, floors
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(targets, "_progress_path",
                                          return_value=Path(self.tmp.name) / "targets.json"),
                        mock.patch.object(floors, "_max_floor", 54),
                        mock.patch.object(targets, "move_to", side_effect=self.move),
                        mock.patch.object(targets, "_read_charges", side_effect=self.read)]
        for p in self.patches:
            p.start()
        targets.release()
        targets._last_check = 0.0
        self.moves, self.logs = [], []
        self.plenty = 500
        self.cfg = {"name": "Challenge: Demonite", "page": "challenge", "costs": ["Demonite"],
                    "purchases": 1, "min_charges": 300, "check_every_s": 300.0}

    def tearDown(self):
        self.targets.release()
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def read(self, _img):
        if self.plenty is not None:
            self.targets._charges["plenty"] = self.plenty

    def move(self, _screen, _tap, _sleep, floor):
        self.moves.append(floor)
        return f"moved to floor {floor} (was 41)"

    def tick(self, img):
        return self.targets.tick(lambda: img, lambda x, y: None, lambda s: None, self.logs.append, self.cfg)

    def test_arms_holds_and_farms_floor_18_with_plenty(self):
        import config.app_state as state
        from features import bomb_policy as bp
        r = self.tick(frame("main_no_dot"))
        self.assertIn("floor 18 for", r)          # requested; the floor actuator moves
        self.targets.note_farmed(18)              # what the actuator does after the move
        self.assertEqual(self.moves, [])
        self.assertEqual(state.target_hold, "Challenge: Demonite")
        self.assertEqual(state.target_floor, 18)
        self.assertTrue(state.target_ore)
        self.assertTrue(self.targets.holding_prestige())
        # second tick within check_every_s: no new move request
        self.assertIn("farming floor 18", self.tick(frame("main_no_dot")))
        self.assertEqual(self.moves, [])
        # ore challenge: Plenty even with the Transmuter stocked (bars do not count)
        self.assertEqual(bp.farm_bomb({"plenty": 500, "transmuter": 900}, None, 1050, 100, ore=True), "plenty")
        self.assertEqual(bp.farm_bomb({"plenty": 0, "transmuter": 900}, "plenty", 1050, 100, ore=True), "transmuter")
        self.assertEqual(bp.farm_bomb({"plenty": 500, "transmuter": 900}, None, 1050, 100), "transmuter")

    def test_yellow_dot_completes_and_releases(self):
        import config.app_state as state
        self.tick(frame("main_no_dot"))
        self.targets.note_farmed(18)              # the actuator reached the floor
        self.assertEqual(self.tick(frame("main_menu_dot")), "challenge complete")
        self.assertEqual(self.targets.bought("Challenge: Demonite"), 1)
        self.assertEqual(state.target_hold, "")
        self.assertIsNone(state.target_floor)
        self.assertFalse(state.target_ore)
        self.assertEqual(self.tick(frame("main_menu_dot")), "done (Challenge: Demonite)")

    def test_a_dot_before_arming_does_not_complete(self):
        """An uncollected earlier challenge must not finish a target that never farmed."""
        r = self.tick(frame("main_menu_dot"))
        self.assertNotEqual(r, "challenge complete")
        self.assertEqual(self.targets.bought("Challenge: Demonite"), 0)

    def test_farms_only_while_plenty_has_charges(self):
        """Owner 09:40: stay on the floor only while there are Plenty charges."""
        import config.app_state as state
        self.plenty = 120
        self.assertEqual(self.tick(frame("main_no_dot")), "waiting for Plenty (120/300)")
        self.assertEqual((self.moves, state.target_hold), ([], ""))
        self.assertFalse(self.targets.holding_prestige())
        self.plenty = 300
        self.assertIn("floor 18 for", self.tick(frame("main_no_dot")))
        self.targets.note_farmed(18)              # the actuator reached the floor
        self.assertTrue(self.targets.holding_prestige())
        self.plenty = 40                       # still farming between start and 0
        self.assertIn("farming floor 18", self.tick(frame("main_no_dot")))
        self.plenty = None                     # unread: keep farming
        self.assertIn("farming floor 18", self.tick(frame("main_no_dot")))
        self.plenty = 0
        self.assertIn("Plenty empty", self.tick(frame("main_no_dot")))
        self.assertEqual((state.target_hold, state.target_floor, state.target_ore), ("", None, False))
        self.assertFalse(self.targets.holding_prestige())
        self.assertEqual(self.targets._armed_saved(), None)
        self.plenty = 150
        self.assertEqual(self.tick(frame("main_no_dot")), "waiting for Plenty (150/300)")
        # the dot still completes after a pause: it farmed before
        self.assertEqual(self.tick(frame("main_menu_dot")), "challenge complete")
        self.plenty = 900
        self.assertEqual(self.tick(frame("main_menu_dot")), "done (Challenge: Demonite)")
        self.assertEqual(self.moves, [])

    def test_star_buff_yield_keeps_an_active_challenge(self):
        """CodeRabbit F9/F10 (2026-12-12): a yielded challenge stays active
        below min_charges, does not take the floor back during the buff, and
        still ends on Plenty 0 or the yellow dot."""
        from unittest import mock
        import config.app_state as state
        name = "Challenge: Demonite"
        self.assertIn("floor 18 for", self.tick(frame("main_no_dot")))
        self.targets.note_farmed(18)              # the actuator reached the floor
        with mock.patch.object(self.floors, "target_yield", return_value="the star buff is on"):
            self.plenty = 100                                    # below min_charges, still active
            r = self.tick(frame("main_no_dot"))
            self.assertIn("yielding the floor", r)
            self.assertEqual((state.target_hold, state.target_floor), ("", None))
            self.assertEqual(self.targets._armed_saved(), name)
            self.assertTrue(self.targets.holding_prestige())
            self.assertIn("yielding the floor", self.tick(frame("main_no_dot")))   # no reinstated hold
            self.assertEqual((state.target_hold, self.moves), ("", []))
            self.plenty = 0
            self.assertIn("Plenty empty", self.tick(frame("main_no_dot")))
            self.assertIsNone(self.targets._armed_saved())
            self.plenty = 500                                    # inactive: no start during the buff
            self.assertEqual(self.tick(frame("main_no_dot")), "not starting (the star buff is on)")
            self.assertIsNone(self.targets._armed_saved())
            self.assertEqual(self.tick(frame("main_menu_dot")), "challenge complete")   # it farmed before
        self.assertEqual(self.moves, [])

    def test_yield_then_complete_while_active(self):
        from unittest import mock
        self.tick(frame("main_no_dot"))
        self.targets.note_farmed(18)              # the actuator reached the floor
        with mock.patch.object(self.floors, "target_yield", return_value="the star buff is on"):
            self.assertIn("yielding the floor", self.tick(frame("main_no_dot")))
            self.assertEqual(self.tick(frame("main_menu_dot")), "challenge complete")
        self.assertIsNone(self.targets._armed_saved())

    def test_armed_before_a_restart_frees_prestige_while_waiting(self):
        self.targets._set_armed_saved("Challenge: Demonite")   # saved by the first version
        self.plenty = 50
        self.assertEqual(self.tick(frame("main_no_dot")), "waiting for Plenty (50/300)")
        self.assertIsNone(self.targets._armed_saved())
        self.assertEqual(self.tick(frame("main_menu_dot")), "challenge complete")

    def test_workflow_step_is_first_and_valid(self):
        # Owner 2026-12-21: Super Star 10x Chance, then Unlock Jurassic Zone Veins,
        # go before every other target; the Demonite challenge comes next.
        steps = cw._DEFAULT_WORKFLOWS["target_upgrade"]["steps"]
        self.assertEqual([st["name"] for st in steps[:2]],
                         ["Super Star 10x Chance 20", "Unlock Jurassic Zone Veins"])
        third = steps[2]
        self.assertEqual((third["page"], third["costs"], third["min_charges"]), ("challenge", "Demonite", 300))

    def test_arbiter_mirrors_plenty_for_an_ore_target(self):
        import test_arbiter as ta
        from features import arbiter
        from features.beliefs import Belief
        b = ta.make(floor=18, target_floor=18, target_hold="Challenge: Demonite", plenty=600, transmuter=900)
        b["target_ore"] = Belief(True, "state", ta.NOW)
        self.assertEqual(ta.run(b).bomb, "plenty")
