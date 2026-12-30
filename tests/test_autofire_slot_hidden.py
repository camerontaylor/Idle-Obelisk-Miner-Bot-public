"""A game message over the auto-fire slot icon (live 2026-12-31 04:52 and
07:05, "Dino Level 10! Rolled on: ..."): the switch was made and Stop shows,
only the icon cannot be read. The check takes it as switched instead of
switching auto-fire off and on again at every check while the message is up."""
import contextlib
import glob
import unittest
from unittest import mock

import cv2
import numpy as np

from features import floors
from features import floor_slot
from tests.test_autoplay import DATA, FLOOR_STEP_ROW, combo_rows

TOAST = cv2.imread(str(DATA / "floors/autofire_slot_under_toast_crop_0_930.png"))


def under_toast():
    """A real bomb-panel frame with the live top-left corner (message box over
    the slot, Stop button below it) pasted in."""
    img = cv2.imread(str(DATA / "floors/autofire_on_founders.png")).copy()
    img[930:930 + TOAST.shape[0], 0:TOAST.shape[1]] = TOAST
    return img


def unreadable():
    """The slot icon replaced by something that is no message box."""
    img = cv2.imread(str(DATA / "floors/autofire_on_founders.png")).copy()
    x1, y1, x2, y2 = floor_slot.AF_SLOT_ROI
    img[y1:y2, x1:x2] = np.random.default_rng(7).integers(60, 200, (y2 - y1, x2 - x1, 3), dtype=np.uint8)
    return img


class SlotHiddenTest(unittest.TestCase):
    def test_the_live_message_box_hides_the_slot_and_stop_stays_visible(self):
        img = under_toast()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        self.assertTrue(floor_slot.slot_hidden(img))
        self.assertIsNone(floor_slot.slot_bomb(gray))
        self.assertTrue(floors._found(gray, floors.AF_STOP, floors.AF_ROI, 0.85)["found"])

    def test_no_other_frame_reads_as_hidden(self):
        frames = sorted(glob.glob(str(DATA / "floors/*.png")))
        self.assertGreater(len(frames), 20)
        for path in frames:
            img = cv2.imread(path)
            if img is None or img.shape[:2] != (1600, 900):
                continue
            self.assertFalse(floor_slot.slot_hidden(img), path)
        self.assertFalse(floor_slot.slot_hidden(unreadable()))
        self.assertFalse(floor_slot.slot_hidden(None))
        self.assertFalse(floor_slot.slot_hidden(np.zeros((1600, 900), np.uint8)))      # a gray frame


class SwitchUnderAMessageTest(unittest.TestCase):
    def _check(self, img):
        """One floor check on floor 64, where the row fires Mega, with `img` on screen throughout."""
        real = floors._found

        def found(gray, tpl, roi, thr):
            if tpl == floors.AF_AUTO:                    # the Auto button after Stop was tapped
                return {"found": True, "cx": 130, "cy": 1075, "score": 1.0}
            return real(gray, tpl, roi, thr)
        taps, logs = [], []
        with combo_rows(**FLOOR_STEP_ROW), contextlib.ExitStack() as stack:
            for p in (mock.patch.object(floors, "_found", side_effect=found),
                      mock.patch.object(floors, "_wait_template", side_effect=lambda *a, **k: (img, True)),
                      mock.patch.object(floors, "current_floor", return_value=64),
                      mock.patch("features.detect_floor.known_floor", return_value=64),
                      mock.patch("features.drone_pause.fix_toggles"),
                      mock.patch("features.drone_pause.set_mode"),
                      mock.patch("features.drone_suits.settle",
                                 return_value={"status": "switched", "want": None, "hold_s": 0.0, "fails": 0, "why": ""}),
                      mock.patch.object(floor_slot, "_bomb_count",
                                        side_effect=lambda _img, name: {"mega": 1000, "infinity": 100}.get(name)),
                      mock.patch.object(floors.state, "floor_applied", None, create=True),
                      mock.patch.object(floors.state, "target_floor", None, create=True)):
                stack.enter_context(p)
            result = floors.manage_autofire(lambda: img, lambda x, y: taps.append((x, y)), lambda s: None, logs.append)
        return result, taps, logs

    def setUp(self):
        floors.reset_after_prestige()
        floors.S._world1_done = True
        self.addCleanup(floors.reset_after_prestige)

    def test_a_hidden_icon_is_taken_as_switched_and_not_switched_again(self):
        floors.S._applied = "exp"
        img = under_toast()
        result, taps, logs = self._check(img)
        self.assertEqual(result, "switched to mega (slot hidden)")
        self.assertEqual(floors.S._applied, "mega")
        self.assertIn(floor_slot.AF_BOMBS["mega"], taps)
        self.assertTrue(any("hidden by a game message" in m for m in logs))
        result, taps, _logs = self._check(img)                # the message is still up
        self.assertEqual(result, "unchanged")
        self.assertEqual(taps, [])

    def test_the_next_readable_frame_decides(self):
        floors.S._applied = "exp"
        self._check(under_toast())
        self.assertEqual(floors.S._applied, "mega")
        # the message is gone and the slot shows Founders after all: the screen wins
        result, taps, _logs = self._check(cv2.imread(str(DATA / "floors/autofire_on_founders.png")))
        self.assertIn(floor_slot.AF_BOMBS["mega"], taps)          # switched again, from what is really there
        self.assertNotEqual(result, "unchanged")

    def test_an_unreadable_icon_without_a_message_stays_unconfirmed(self):
        floors.S._applied = "exp"
        result, taps, logs = self._check(unreadable())
        self.assertEqual(result, "switch not confirmed")
        self.assertEqual(floors.S._applied, "exp")
        self.assertTrue(any("not confirmed" in m for m in logs))


if __name__ == "__main__":
    unittest.main()
