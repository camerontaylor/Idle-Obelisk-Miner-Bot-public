"""Owner 2026-12-13: re-read the star signs right after a rotation, seen
passively on the parked floor's HUD sign box (features/floors.note_hud_sign)."""
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from features import floors

DATA = Path(__file__).parent / "data"


def frame():
    img = cv2.imread(str(DATA / "targets/mine_hud_virgo_floor12.png"))
    assert img is not None
    return img


def other_glyph(img):
    """The same frame with the glyph box repainted (another sign)."""
    out = img.copy()
    crop = floors.hud_sign_crop(out)
    assert crop is not None
    h, w = crop.shape[:2]
    rng = np.random.default_rng(1)
    crop[:] = rng.integers(0, 255, (h, w, 3), dtype=np.uint8)
    return out


def no_box(img):
    out = img.copy()
    x1, y1, x2, y2 = floors.TELESCOPE_ROI
    out[y1:y2, x1:x2] = (40, 30, 30)
    return out


class HudSignTest(unittest.TestCase):
    def setUp(self):
        floors._hud_sign.update(floor=None, ref=None, misses=0, frame_ts=0.0, rotated=False)
        self.addCleanup(floors._hud_sign.update, floor=None, ref=None, misses=0, frame_ts=0.0, rotated=False)

    def test_the_glyph_is_found_beside_the_telescope(self):
        crop = floors.hud_sign_crop(frame())
        self.assertIsNotNone(crop)
        self.assertEqual(crop.shape[:2], (26, 34))

    def test_same_sign_never_marks_a_rotation(self):
        img = frame()
        for ts in range(1, 6):
            self.assertFalse(floors.note_hud_sign(img, 12, float(ts)))
        self.assertFalse(floors.sign_rotation_seen())

    def test_a_changed_glyph_on_two_frames_marks_it(self):
        img, changed = frame(), other_glyph(frame())
        floors.note_hud_sign(img, 12, 1.0)
        self.assertFalse(floors.note_hud_sign(changed, 12, 2.0))      # one frame is not enough
        self.assertTrue(floors.note_hud_sign(changed, 12, 3.0))
        self.assertTrue(floors.sign_rotation_seen())
        self.assertFalse(floors.sign_rotation_seen())                 # read clears it

    def test_the_box_gone_marks_it_and_one_glitch_does_not(self):
        img, gone = frame(), no_box(frame())
        floors.note_hud_sign(img, 12, 1.0)
        floors.note_hud_sign(gone, 12, 2.0)
        floors.note_hud_sign(img, 12, 3.0)                            # back: the miss count resets
        self.assertFalse(floors.note_hud_sign(gone, 12, 4.0))
        self.assertTrue(floors.note_hud_sign(gone, 12, 5.0))

    def test_the_same_frame_twice_counts_once(self):
        img, changed = frame(), other_glyph(frame())
        floors.note_hud_sign(img, 12, 1.0)
        floors.note_hud_sign(changed, 12, 2.0)
        self.assertFalse(floors.note_hud_sign(changed, 12, 2.0))

    def test_a_new_floor_starts_over(self):
        img, changed = frame(), other_glyph(frame())
        floors.note_hud_sign(img, 12, 1.0)
        floors.note_hud_sign(changed, 12, 2.0)
        self.assertFalse(floors.note_hud_sign(changed, 58, 3.0))     # new floor: new reference
        self.assertFalse(floors.note_hud_sign(img, 58, 4.0))


class SignsDueTest(unittest.TestCase):
    def test_a_seen_rotation_makes_the_read_due_early(self):
        from features import workflows
        claim = {"activity": "star_follow", "floor": 12}
        decision = mock.Mock(claim=claim)
        with mock.patch.object(floors, "_sign_floors_ts", 1000.0), \
                mock.patch.object(floors, "_sign_looked", 1000.0), \
                mock.patch.object(workflows, "_sign_rotation_on_park", return_value=True):
            self.assertTrue(workflows._star_signs_due(decision, 1000.0 + workflows.SIGN_ROTATION_MIN_S + 1))
            self.assertFalse(workflows._star_signs_due(decision, 1000.0 + 5))   # not right after a look
        with mock.patch.object(floors, "_sign_floors_ts", 1000.0), \
                mock.patch.object(floors, "_sign_looked", 1000.0), \
                mock.patch.object(workflows, "_sign_rotation_on_park", return_value=False):
            self.assertFalse(workflows._star_signs_due(decision, 1100.0))


if __name__ == "__main__":
    unittest.main()
