"""core.list_motion: list displacement from frames (docs/AGENT_JOBS_V2.md 4.5).

Real list-area crops come from the 2026-12-27 live scans:
- Cards 1227-0111-cb7: frames 06 -> 07 overlap by 75 px; 02 -> 03 do not.
- Cards 1227-0554-h9d: the drag moved 502 px, but the frames also support
  -400 px; the thumb went 540 -> 617 (77 px, 6.5 px of list each), which
  settles it.
- Contracts 1227-0112-6t5: repeated rows allow several shifts, so the
  distance is unknown.
"""
import os
import unittest
from pathlib import Path

import cv2
import numpy as np

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from core.list_motion import list_motion  # noqa: E402
from features import agent_jobs as aj  # noqa: E402

HERE = Path(__file__).resolve().parent
DATA = HERE / "data" / "agent_jobs" / "list_motion"
CARDS_AREA = [0, 0, 888, 866]
CONTRACTS_AREA = [0, 0, 888, 933]


def crop(name):
    img = cv2.imread(str(DATA / name))
    assert img is not None, name
    return img


class ListMotion(unittest.TestCase):
    def test_real_cards_overlap_is_75_px_and_non_overlap_is_none(self):
        six, seven = crop("cards_06.png"), crop("cards_07.png")
        self.assertEqual(list_motion(six, seven, CARDS_AREA, "bottom"), 75)
        self.assertIsNone(list_motion(six, seven, CARDS_AREA, "top"))
        self.assertEqual(list_motion(six, six, CARDS_AREA, "bottom"), 0)
        self.assertIsNone(list_motion(crop("cards_02.png"), crop("cards_03.png"),
                                      CARDS_AREA, "bottom"))

    def test_the_list_drag_stays_in_what_can_be_measured(self):
        # Job 1227-0452-ah2, a real pair 618 px apart: two bands of the old view
        # are left, one too few, so a good scan read as incomplete.
        five, six = crop("cards_scan_05.png"), crop("cards_scan_06.png")
        self.assertIsNone(list_motion(five, six, CARDS_AREA, "bottom"))
        # Moves of that job varied by up to 8.5% around the rule's 570 px.
        expected = 0.0039 * aj.LIST_DRAG_PX * aj.LIST_DRAG_MS / 2
        self.assertLess(expected * 1.085, 600 - 40)
        # 600 px is the limit downward (upward the bands lie better: about 626).
        cards = crop("cards_02.png")
        for shift, known in ((600, 600), (601, None)):
            moved = np.zeros_like(cards)
            moved[:866 - shift] = cards[shift:866]
            self.assertEqual(list_motion(cards, moved, CARDS_AREA, "bottom"), known)
        self.assertGreater(expected, 400)      # and it still gets through a list

    def test_repeated_rows_are_unknown_not_a_guess(self):
        # The "Unlock World 4" rows match at every multiple of 150 px. The real
        # drag between these two went farther than can be measured, so every
        # shift found is wrong, the largest too.
        six, seven = crop("contracts_06.png"), crop("contracts_07.png")
        self.assertIsNone(list_motion(six, seven, CONTRACTS_AREA, "bottom"))
        self.assertIsNone(list_motion(seven, six, CONTRACTS_AREA, "top"))
        self.assertIsNone(list_motion(seven, seven, CONTRACTS_AREA, "bottom"))
        # Second input class: a made-up list of one repeated row.
        row = np.random.default_rng(6).integers(0, 256, (150, 888, 3), dtype=np.uint8)
        tiled = np.vstack([row] * 8)
        self.assertIsNone(list_motion(tiled[:866], tiled[100:966], CARDS_AREA, "bottom"))

    def test_the_scrollbar_settles_an_ambiguous_cards_move(self):
        before, after = crop("cards_gap_before.png"), crop("cards_gap_after.png")
        self.assertIsNone(list_motion(before, after, CARDS_AREA, "bottom"))
        self.assertEqual(list_motion(before, after, CARDS_AREA, "bottom",
                                     expected=77 * 6.5), 502)
        self.assertEqual(list_motion(after, before, CARDS_AREA, "top",
                                     expected=77 * 6.5), 502)
        for hint, answer in ((464, 502), (540, 502), (460, None), (544, None)):     # 40 px of room
            with self.subTest(hint=hint):
                self.assertEqual(list_motion(before, after, CARDS_AREA, "bottom",
                                             expected=hint), answer)
        # The hint never supplies a distance: far from every supported shift
        # it leaves none.
        self.assertIsNone(list_motion(before, after, CARDS_AREA, "bottom",
                                      expected=350))

    def test_the_scrollbar_hint_only_picks_between_supported_shifts(self):
        # Second input class: one 50 px tile repeated every 50 px, so every
        # multiple of 50 plus 20 px is supported. A hint 25 px from two of them
        # leaves both, so the distance is still unknown.
        tile = np.random.default_rng(21).integers(0, 256, (50, 888, 3), dtype=np.uint8)
        tiled = np.vstack([tile] * 24)
        before, after = tiled[:866], tiled[220:1086]
        for toward, one, other in (("bottom", before, after),
                                   ("top", after, before)):
            with self.subTest(toward=toward):
                self.assertIsNone(list_motion(one, other, CARDS_AREA, toward))
                self.assertEqual(list_motion(one, other, CARDS_AREA, toward,
                                             expected=120), 120)
                self.assertEqual(list_motion(one, other, CARDS_AREA, toward,
                                             expected=122), 120)
                self.assertIsNone(list_motion(one, other, CARDS_AREA, toward,
                                              expected=145))   # 25 from 120, 170
                self.assertIsNone(list_motion(one, other, CARDS_AREA, toward,
                                              expected=900))

    def test_a_hint_against_one_supported_shift_changes_nothing(self):
        six, seven = crop("cards_06.png"), crop("cards_07.png")
        for one, other, toward, expected in (
                (six, seven, "bottom", 500), (six, seven, "bottom", -75),
                (seven, six, "top", 600)):
            with self.subTest(toward=toward, expected=expected):
                self.assertEqual(list_motion(one, other, CARDS_AREA, toward,
                                             expected=expected), 75)
        arch = cv2.imread(str(HERE / "data" / "archaeology" / "upgrades_open.png"))
        area = aj._list_area("archaeology")
        x1, y1, x2, y2 = area
        moved = arch.copy()
        moved[y1:y2] = 0
        moved[y1:y2 - 350] = arch[y1 + 350:y2]
        self.assertEqual(list_motion(arch, moved, area, "bottom", expected=700), 350)

    def test_a_shift_the_other_way_makes_the_distance_doubtful(self):
        # Rows repeating every `pitch` px, dragged too far to measure: the frames
        # also fit a shorter drag and one the other way.
        for seed, pitch, drag in ((7, 600, 940), (8, 540, 900)):
            tile = np.random.default_rng(seed).integers(0, 256, (pitch, 888, 3), dtype=np.uint8)
            tiled = np.vstack([tile] * 4)
            with self.subTest(pitch=pitch):
                self.assertIsNone(list_motion(tiled[:866], tiled[drag:drag + 866],
                                              CARDS_AREA, "bottom"))
                self.assertIsNone(list_motion(tiled[drag:drag + 866], tiled[:866],
                                              CARDS_AREA, "top"))
                # The thumb knows the real distance, so it picks neither of them.
                for off in (-8, 0, 8):
                    self.assertIsNone(list_motion(tiled[:866], tiled[drag:drag + 866],
                                                  CARDS_AREA, "bottom", expected=drag + off))

    def test_a_shifted_composite_of_350_px_on_archaeology_is_measured(self):
        arch = cv2.imread(str(HERE / "data" / "archaeology" / "upgrades_open.png"))
        self.assertIsNotNone(arch)
        area = aj._list_area("archaeology")
        x1, y1, x2, y2 = area
        region = arch[y1:y2].copy()
        moved = arch.copy()
        moved[y1:y2] = 0
        moved[y1:y2 - 350] = region[350:]
        self.assertEqual(list_motion(arch, moved, area, "bottom"), 350)
        self.assertEqual(list_motion(moved, arch, area, "top"), 350)

    def test_a_shift_that_leaves_too_few_bands_in_view_is_unknown(self):
        # 600 px leaves enough of the 1144 px Upgrades list, 950 px does not.
        arch = cv2.imread(str(HERE / "data" / "archaeology" / "upgrades_open.png"))
        area = aj._list_area("archaeology")
        cards = crop("cards_02.png")
        for img, (x1, y1, x2, y2), shift, expected in (
                (arch, area, 600, 600), (arch, area, 950, None),
                (cards, CARDS_AREA, 600, 600), (cards, CARDS_AREA, 700, None)):
            with self.subTest(size=img.shape, shift=shift):
                moved = img.copy()
                moved[y1:y2] = 0
                moved[y1:y2 - shift] = img[y1 + shift:y2]
                self.assertEqual(list_motion(img, moved, (x1, y1, x2, y2), "bottom"), expected)
                self.assertEqual(list_motion(moved, img, (x1, y1, x2, y2), "top"), expected)

    def test_a_shift_that_does_not_explain_the_rest_of_the_frame_is_unknown(self):
        # A few bands look alike, the others that should be in view are gone.
        rng = np.random.default_rng(5)
        noise = rng.integers(0, 256, (866, 888, 3), dtype=np.uint8)
        for prev in (crop("cards_06.png"), noise):
            new = np.full_like(prev, 40)
            new[200:440, 60:600] = prev[300:540, 60:600]      # three bands, 100 px
            self.assertIsNone(list_motion(prev, new, CARDS_AREA, "bottom"))
            self.assertIsNone(list_motion(new, prev, CARDS_AREA, "bottom"))

    @staticmethod
    def blocks(rng_seed=2):
        """A dark list with three blocks of noise."""
        rng = np.random.default_rng(rng_seed)
        prev = np.full((866, 888, 3), 40, np.uint8)
        for y0 in (180, 420, 660):
            prev[y0:y0 + 120, 60:600] = rng.integers(0, 256, (120, 540, 3), dtype=np.uint8)
        return prev

    def test_bands_within_2_px_agree_and_three_apart_do_not(self):
        prev = self.blocks()

        def moved(shifts):
            out = np.full_like(prev, 40)
            for y0, distance in zip((180, 420, 660), shifts):
                out[y0 - distance:y0 - distance + 120, 60:600] = \
                    prev[y0:y0 + 120, 60:600]
            return out

        self.assertEqual(list_motion(prev, moved((100, 101, 102)), CARDS_AREA, "bottom"),
                         102)
        self.assertIsNone(list_motion(prev, moved((100, 101, 103)), CARDS_AREA, "bottom"))

    def test_scores_below_0_9_are_not_believed_but_scores_above_are(self):
        prev = self.blocks()
        for alpha, expected in ((0.25, 100), (0.40, None)):
            with self.subTest(alpha=alpha):
                noise_rng = np.random.default_rng(4)
                out = np.full_like(prev, 40)
                for y0 in (180, 420, 660):
                    patch = prev[y0:y0 + 120, 60:600].astype(np.float32)
                    noise = noise_rng.integers(0, 256, patch.shape, dtype=np.uint8)
                    out[y0 - 100:y0 + 20, 60:600] = np.clip(
                        patch * (1 - alpha) + noise.astype(np.float32) * alpha,
                        0, 255).astype(np.uint8)
                self.assertEqual(list_motion(prev, out, CARDS_AREA, "bottom"), expected)

    def test_flat_bands_are_skipped(self):
        rng = np.random.default_rng(3)
        prev = np.full((866, 888, 3), 40, np.uint8)
        for y0 in (180, 420, 660):
            prev[y0:y0 + 120, 60:600] = rng.integers(
                32, 49, size=(120, 540, 3), dtype=np.uint8)
        new = np.full_like(prev, 40)
        for y0 in (180, 420, 660):
            new[y0 - 100:y0 - 100 + 120, 60:600] = prev[y0:y0 + 120, 60:600]
        self.assertIsNone(list_motion(prev, new, CARDS_AREA, "bottom"))
        flat = np.full((866, 888, 3), 40, np.uint8)
        self.assertIsNone(list_motion(flat, flat, CARDS_AREA, "bottom"))

    def test_bad_inputs_and_direction(self):
        six = crop("cards_06.png")
        with self.assertRaisesRegex(ValueError, "toward"):
            list_motion(six, six, CARDS_AREA, "left")
        self.assertIsNone(list_motion(None, six, CARDS_AREA, "bottom"))
        self.assertIsNone(list_motion(six, six[:800], CARDS_AREA, "bottom"))
        self.assertIsNone(list_motion(six, six, (0, 0, 888), "bottom"))
        self.assertIsNone(list_motion(six, six, (0, 0, 888, 100), "bottom"))
        self.assertIsNone(list_motion(six.astype(np.float32), six.astype(np.float32),
                                      CARDS_AREA, "bottom"))
        gray_six = cv2.cvtColor(six, cv2.COLOR_BGR2GRAY)
        gray_seven = cv2.cvtColor(crop("cards_07.png"), cv2.COLOR_BGR2GRAY)
        self.assertEqual(list_motion(gray_six, gray_seven, CARDS_AREA, "bottom"), 75)
        self.assertIsNone(list_motion(six, gray_six, CARDS_AREA, "bottom"))
        self.assertIsNone(list_motion(gray_six, six, CARDS_AREA, "bottom"))


if __name__ == "__main__":
    unittest.main()
