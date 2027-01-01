"""Owner 2026-12-13: re-read the star signs right after a rotation, seen
passively on the parked floor's HUD sign box (features/floors.note_hud_sign)."""
from features import floor_view
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from features import floors
from core.frames import Frame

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
        floors.S._hud_sign.update(floor=None, ref=None, cand=None, misses=0, frame_ts=0.0, rotated=False)
        self.addCleanup(floors.S._hud_sign.update, floor=None, ref=None, cand=None, misses=0, frame_ts=0.0,
                        rotated=False)

    def ref(self, img, floor=12, ts=1.0):
        """Two agreeing frames set the reference."""
        floors.note_hud_sign(img, floor, ts)
        floors.note_hud_sign(img, floor, ts + 0.5)
        self.assertIsNotNone(floors.S._hud_sign["ref"])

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
        self.ref(img)
        self.assertFalse(floors.note_hud_sign(changed, 12, 2.0))      # one frame is not enough
        self.assertTrue(floors.note_hud_sign(changed, 12, 3.0))
        self.assertTrue(floors.sign_rotation_seen())
        self.assertTrue(floors.sign_rotation_seen())                  # only a panel read clears it

    def test_the_box_gone_marks_it_and_one_glitch_does_not(self):
        img, gone = frame(), no_box(frame())
        self.ref(img)
        floors.note_hud_sign(gone, 12, 2.0)
        floors.note_hud_sign(img, 12, 3.0)                            # back: the miss count resets
        self.assertFalse(floors.note_hud_sign(gone, 12, 4.0))
        self.assertTrue(floors.note_hud_sign(gone, 12, 5.0))

    def test_the_same_frame_twice_counts_once(self):
        img, changed = frame(), other_glyph(frame())
        self.ref(img)
        floors.note_hud_sign(changed, 12, 2.0)
        self.assertFalse(floors.note_hud_sign(changed, 12, 2.0))

    def test_one_overlaid_frame_cannot_become_the_reference(self):
        img, changed = frame(), other_glyph(frame())
        floors.note_hud_sign(changed, 12, 1.0)                        # an overlay on the first frame
        floors.note_hud_sign(img, 12, 2.0)
        self.assertIsNone(floors.S._hud_sign["ref"])
        floors.note_hud_sign(img, 12, 3.0)
        self.assertIsNotNone(floors.S._hud_sign["ref"])
        self.assertFalse(floors.note_hud_sign(img, 12, 4.0))

    def test_a_new_floor_starts_over(self):
        img, changed = frame(), other_glyph(frame())
        self.ref(img)
        floors.note_hud_sign(changed, 12, 2.0)
        self.assertFalse(floors.note_hud_sign(changed, 58, 3.0))     # new floor: new reference
        self.assertFalse(floors.note_hud_sign(img, 58, 4.0))


class StreamFeedTest(unittest.TestCase):
    """floors.sign_rotation_check returns one hit on a rotation (the watch
    list's sign_rotation watcher queues floor_manager); workflows makes the
    read due."""

    def setUp(self):
        from features import workflows, detect_floor
        import config.app_state as state
        floors.S._hud_sign.update(floor=None, ref=None, cand=None, misses=0, frame_ts=0.0, rotated=False)
        self.addCleanup(floors.S._hud_sign.update, floor=None, ref=None, cand=None, misses=0, frame_ts=0.0,
                        rotated=False)
        for target, name, value in ((state, "floor_star_floor", 12), (state, "floor_applied", floor_view.record("star_park"))):
            p = mock.patch.object(target, name, value, create=True)
            p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(detect_floor, "known_floor", return_value=12)
        p.start(); self.addCleanup(p.stop)
        self.workflows = workflows

    def test_one_queue_per_rotation_and_the_read_is_due(self):
        img, changed = frame(), other_glyph(frame())
        hits = []
        for i, f in enumerate((img, img, img, changed, changed, changed, changed)):
            ts = 1.0 + i
            hits.append(floors.sign_rotation_check(Frame(f, None, True, ts - 0.1, ts)))
        self.assertEqual([h for h in hits if h], ["sign rotation on floor 12"])
        self.assertTrue(self.workflows._sign_rotation_on_park(floors))

    def test_off_the_parked_floor_nothing_happens(self):
        from features import detect_floor
        img, changed = frame(), other_glyph(frame())
        with mock.patch.object(detect_floor, "known_floor", return_value=13):
            hits = []
            for i, f in enumerate((img, img, changed, changed, changed)):
                ts = 1.0 + i
                hits.append(floors.sign_rotation_check(Frame(f, None, True, ts - 0.1, ts)))
            self.assertEqual(hits, [None] * len(hits))
            self.assertFalse(self.workflows._sign_rotation_on_park(floors))


class VeinTargetTest(unittest.TestCase):
    """Owner 2027-01-02: a target farming veins on a star floor follows the stars."""

    def setUp(self):
        import config.app_state as state
        for patch in (mock.patch.object(state, "floor_applied", None, create=True),
                      mock.patch.object(state, "target_veins", "Virtual", create=True),
                      mock.patch.object(state, "target_floor", 21, create=True),
                      mock.patch.object(state, "floor_claim_activity", "target_farm", create=True),
                      mock.patch.object(floors.S, "_sign_floors", (21,)),
                      mock.patch.object(floors.S, "_sign_floors_ts", 1000.0),
                      mock.patch.object(floors.S, "_sign_looked", 1000.0)):
            patch.start()
            self.addCleanup(patch.stop)
        self.state = state

    def test_its_star_floor_is_watched(self):
        self.assertEqual(floors.watched_star_floor(), 21)
        with mock.patch.object(floors.S, "_sign_floors", ()):
            self.assertIsNone(floors.watched_star_floor())
        with mock.patch.object(self.state, "target_veins", ""):
            self.assertIsNone(floors.watched_star_floor())

    def test_the_signs_are_read_again_for_it(self):
        from features import workflows
        decision = mock.Mock(claim={"activity": "target_farm", "floor": 21})
        with mock.patch.object(floors, "signs_incomplete", return_value=True), \
                mock.patch.object(workflows, "_sign_rotation_on_park", return_value=False):
            self.assertFalse(workflows._star_signs_due(decision, 1000.0 + floors.SIGN_RECHECK_S - 1))
            self.assertTrue(workflows._star_signs_due(decision, 1000.0 + floors.SIGN_RECHECK_S))
            with mock.patch.object(self.state, "target_veins", ""), \
                    mock.patch.object(floors, "stars_wanted_now", return_value=False):
                self.assertFalse(workflows._star_signs_due(decision, 1000.0 + floors.SIGN_RECHECK_S))
            # A star buff that waits for a floor keeps the quick retry.
            with mock.patch.object(floors, "stars_wanted_now", return_value=True), \
                    mock.patch("features.policy.activities.above", return_value=("star_park",)):
                self.assertTrue(workflows._star_signs_due(decision, 1000.0 + floors.SIGN_RETRY_S))


class SignsDueTest(unittest.TestCase):
    def test_a_seen_rotation_makes_the_read_due_early(self):
        from features import workflows
        claim = {"activity": "star_follow", "floor": 12}
        decision = mock.Mock(claim=claim)
        with mock.patch.object(floors.S, "_sign_floors_ts", 1000.0), \
                mock.patch.object(floors.S, "_sign_looked", 1000.0), \
                mock.patch.object(workflows, "_sign_rotation_on_park", return_value=True):
            self.assertTrue(workflows._star_signs_due(decision, 1000.0 + workflows.SIGN_ROTATION_MIN_S + 1))
            self.assertFalse(workflows._star_signs_due(decision, 1000.0 + 5))   # not right after a look
        with mock.patch.object(floors.S, "_sign_floors_ts", 1000.0), \
                mock.patch.object(floors.S, "_sign_looked", 1000.0), \
                mock.patch.object(workflows, "_sign_rotation_on_park", return_value=False):
            self.assertFalse(workflows._star_signs_due(decision, 1100.0))


if __name__ == "__main__":
    unittest.main()
