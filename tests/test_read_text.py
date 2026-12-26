"""read_text (core/mono_text.py): snapping to the dark label boxes on the
Cards tooltips, plain reads on other screens, and the per-glyph margins."""
import importlib.util
import json
import os
import unittest
from pathlib import Path
from unittest import mock

import cv2

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from core import mono_text as mt  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
AGENT_DATA = DATA / "agent_jobs"
ARCH_DATA = DATA / "archaeology"

TOOLTIPS = {
    "cards_tooltip_leg2_standard.png": [
        "Standard Tier 2 Legendary Arch Card",
        "Card Bonus:",
        "-10% Health, +10% Exp/Loot",
        "Gilded Bonus:",
        "-20% Health, +20% Exp/Loot",
    ],
    "cards_tooltip_myth2_standard.png": [
        "Standard Tier 2 Mythic Arch Card",
        "Card Bonus:",
        "-10% Health, +10% Exp/Loot",
        "Gilded Bonus:",
        "-20% Health, +20% Exp/Loot",
    ],
    "cards_tooltip_leg1_polychrome.png": [
        "Polychrome Tier 1 Legendary Arch Card",
        "Gilded Bonus:",
        "-20% Health, +20% Exp/Loot",
        "Polychrome Bonus:",
        "-50% Health, +50% Exp/Loot",
    ],
}
LOOSE_RECTS = ((52, 190, 850, 390), (46, 184, 857, 396), (30, 170, 880, 410))
_frames = {}


def frame(path):
    if path not in _frames:
        img = cv2.imread(str(path))
        assert img is not None, path
        _frames[path] = img
    return _frames[path]


def cutter_labels():
    spec = importlib.util.spec_from_file_location(
        "cut_arch_glyphs", Path(__file__).resolve().parent.parent / "tools" / "cut_arch_glyphs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.LABELS


class Tooltips(unittest.TestCase):
    def test_every_tooltip_reads_exactly_from_each_loose_rect(self):
        for name, lines in TOOLTIPS.items():
            img = frame(AGENT_DATA / name)
            for roi in LOOSE_RECTS:
                with self.subTest(frame=name, roi=roi):
                    result = mt.read_text(img, roi)
                    self.assertTrue(result["snapped"])
                    self.assertEqual(result["rect"], list(roi))
                    self.assertEqual(result["text"], "\n".join(lines))
                    self.assertEqual([line["text"] for line in result["lines"]], lines)
                    self.assertEqual(result["unknown"], 0)
                    self.assertEqual([line["font"] for line in result["lines"]], ["large"] * 5)
                    self.assertGreaterEqual(result["worst_score"], mt.MIN_SCORE)

    def test_label_boxes_skip_the_thin_outer_frame(self):
        for name in TOOLTIPS:
            img = frame(AGENT_DATA / name)
            for roi in LOOSE_RECTS:
                boxes = mt.label_boxes(img, roi)
                self.assertEqual(len(boxes), 3, (name, roi))
                self.assertEqual(boxes, sorted(boxes, key=lambda b: (b[1], b[0])))
                # the outer frame sits at x 43-47; the name box starts at the label
                self.assertGreater(boxes[0][0], 47, (name, roi))

    def test_without_snapping_a_loose_rect_does_not_read_the_name(self):
        for name, lines in TOOLTIPS.items():
            img = frame(AGENT_DATA / name)
            result = mt.read_text(img, LOOSE_RECTS[0], snap=False)
            self.assertFalse(result["snapped"])
            self.assertNotEqual(result["lines"][0]["text"].strip(), lines[0])


class OtherScreens(unittest.TestCase):
    def test_archaeology_upgrade_rows_read_exactly(self):
        img = frame(ARCH_DATA / "upgrades_open.png")
        for roi, font, texts in cutter_labels()["upgrades_open"]:
            with self.subTest(roi=roi):
                result = mt.read_text(img, roi)       # auto
                self.assertEqual([line["text"] for line in result["lines"]], texts)
                self.assertEqual({line["font"] for line in result["lines"]}, {font})
                self.assertEqual(result["unknown"], 0)

    def test_the_small_popup_picks_small_under_auto(self):
        img = frame(ARCH_DATA / "popup.png")
        labels = cutter_labels()["popup"]
        self.assertTrue(all(font == "small" for _roi, font, _texts in labels))
        for roi, _font, texts in labels:
            result = mt.read_text(img, roi)
            self.assertFalse(result["snapped"])
            self.assertEqual([line["text"] for line in result["lines"]], texts)
            self.assertEqual({line["font"] for line in result["lines"]}, {"small"})
            self.assertEqual(result["unknown"], 0)

    def test_an_area_without_a_label_box_is_read_as_given(self):
        img = frame(ARCH_DATA / "upgrades_bottom.png")
        roi = (205, 752, 695, 850)
        self.assertEqual(mt.label_boxes(img, roi), [])
        result = mt.read_text(img, roi)
        self.assertFalse(result["snapped"])
        self.assertEqual(result["text"], "Highest Stage 17 To Unlock")
        self.assertEqual([line["text"] for line in result["lines"]], ["Highest Stage 17 To Unlock"])


class Margins(unittest.TestCase):
    def test_every_glyph_carries_best_second_and_margin(self):
        img = frame(AGENT_DATA / "cards_tooltip_leg2_standard.png")
        result = mt.read_text(img, LOOSE_RECTS[0])
        glyphs = [g for line in result["lines"] for g in line["glyphs"]]
        self.assertEqual(len(glyphs), sum(len(t.replace(" ", "")) for t in TOOLTIPS[
            "cards_tooltip_leg2_standard.png"]))
        for g in glyphs:
            self.assertEqual(set(g), {"x", "char", "score", "best", "second",
                                      "second_score", "margin"})
            self.assertIsInstance(g["x"], int)
            self.assertIsInstance(g["char"], str)
            self.assertIsInstance(g["best"], str)
            self.assertIsInstance(g["score"], float)
            self.assertIsInstance(g["second_score"], float)
            self.assertIsInstance(g["margin"], float)
            self.assertGreaterEqual(g["score"], g["second_score"])
            if g["second"] is None:
                self.assertEqual(g["second_score"], 0.0)
            else:
                self.assertIsInstance(g["second"], str)
                self.assertNotEqual(g["second"], g["best"])
            self.assertAlmostEqual(g["margin"], g["score"] - g["second_score"])
        self.assertAlmostEqual(result["worst_score"], min(g["score"] for g in glyphs))

    def test_a_missing_B_template_reads_as_8_without_a_question_mark(self):
        img = frame(AGENT_DATA / "cards_tooltip_leg2_standard.png")
        original = mt.templates

        def without_B(font):
            return [t for t in original(font) if t[0] != "B"]

        with mock.patch.object(mt, "templates", side_effect=without_B):
            result = mt.read_text(img, LOOSE_RECTS[0], font="large")
        self.assertEqual(result["unknown"], 0)
        self.assertIn("Card 8onus:", result["text"])
        self.assertNotIn("Card Bonus:", result["text"])
        line = next(line for line in result["lines"] if line["text"].startswith("Card "))
        self.assertEqual(line["text"], "Card 8onus:")
        b = line["glyphs"][4]                    # C a r d [B] o n u s :
        self.assertEqual((b["char"], b["best"]), ("8", "8"))
        self.assertGreaterEqual(b["score"], mt.MIN_SCORE)
        self.assertEqual(b["second"], "D")
        self.assertLess(b["margin"], 0.1)

    def test_inputs_that_cannot_be_read_return_an_empty_result(self):
        img = frame(AGENT_DATA / "cards_tooltip_leg2_standard.png")
        for img_arg, roi in ((None, LOOSE_RECTS[0]), (img, []), (img, (10, 10, 10, 10)),
                             (img, None), (img, (0, 0, float("inf"), 100)),
                             (img, (0, 0, float("nan"), 100))):
            result = mt.read_text(img_arg, roi)
            self.assertEqual(result["text"], "")
            self.assertEqual(result["lines"], [])
            self.assertEqual(result["unknown"], 0)
            self.assertFalse(result["snapped"])
            self.assertEqual(result["worst_score"], 0.0)
        with self.assertRaises(ValueError):
            mt.read_text(img, LOOSE_RECTS[0], font="medium")

    def test_the_result_is_plain_json(self):
        img = frame(AGENT_DATA / "cards_tooltip_leg2_standard.png")
        result = mt.read_text(img, LOOSE_RECTS[0])
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertIsInstance(result["rect"], list)
        for line in result["lines"]:
            self.assertIsInstance(line["box"], list)
            for g in line["glyphs"]:
                self.assertIsInstance(g["score"], float)
                self.assertIsInstance(g["margin"], float)


if __name__ == "__main__":
    unittest.main()
