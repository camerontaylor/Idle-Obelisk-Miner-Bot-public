"""Screen readers: the pixel-font number reader and the floor Auto toggle.

No ADB calls, bot startup or real game actions: the module only reads frames.
Run: tools/run_tests.sh tests.test_screen_readers
"""
from pathlib import Path
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/data/screen_readers"

GLYPH_GAP = 5


def render(text, height=40):
    """Compose a grayscale text line from the shipped glyph variants."""
    import cv2
    glyphs = {}
    for path in sorted((ROOT / "images/screen_readers/digits").glob("*.png")):
        char = path.stem.split("_")[0]
        glyphs.setdefault("/" if char == "slash" else char, cv2.imread(str(path), 0))
    width = sum(glyphs[c].shape[1] + GLYPH_GAP for c in text) + 20
    img = np.full((height, width), 16, np.uint8)
    x = 10
    for char in text:
        g = glyphs[char]
        y = (height - g.shape[0]) // 2
        img[y:y + g.shape[0], x:x + g.shape[1]][g > 0] = 230
        x += g.shape[1] + GLYPH_GAP
    return img


class ReaderBase(unittest.TestCase):
    def setUp(self):
        from features import screen_readers
        self.readers = screen_readers
        self.assertEqual(self.readers.load_templates(), 11)


class NumberReadingTests(ReaderBase):
    def test_reads_every_digit_and_cost_text(self):
        for text in ("0123456789", "10341", "0/35", "1049/8", "7"):
            with self.subTest(text=text):
                img = render(text)
                self.assertEqual(self.readers.read_text(img, (0, 0, img.shape[1], img.shape[0])), text)

    def test_stray_blob_or_empty_roi_is_unreadable(self):
        img = render("12")
        img[24:28, img.shape[1] - 8:img.shape[1] - 4] = 230   # '.'-sized blob
        self.assertIsNone(self.readers.read_text(img, (0, 0, img.shape[1], img.shape[0])))
        blank = np.full((40, 80), 16, np.uint8)
        self.assertIsNone(self.readers.read_text(blank, (0, 0, 80, 40)))

    def test_parsing(self):
        self.assertEqual(self.readers.parse_int("0"), 0)
        self.assertEqual(self.readers.parse_int("263"), 263)
        self.assertIsNone(self.readers.parse_int("1/2"))
        self.assertIsNone(self.readers.parse_int(None))

    def test_live_workshop_crops_are_read(self):
        """Crops from a live Workshop frame (2026-11-24) that were unreadable
        before the third '4' and '3' variants: the third cost column renders
        one sub-pixel shifted."""
        import cv2
        for name, expected in (("workshop_have_14", 14), ("workshop_have_74", 74),
                               ("workshop_have_263", 263), ("workshop_have_39", 39)):
            with self.subTest(name=name):
                crop = cv2.imread(str(DATA / f"{name}.png"), cv2.IMREAD_GRAYSCALE)
                self.assertIsNotNone(crop, name)
                h, w = crop.shape
                text = self.readers.read_text(crop, (0, 0, w, h))
                # As in the reader that cut the crop: the '/' may touch the
                # crop edge and be dropped.
                self.assertEqual(self.readers.parse_int((text or "").rstrip("/")), expected,
                                 (name, text))


class FloorAutoToggleTests(ReaderBase):
    def test_toggle_colours(self):
        img = np.full((100, 100, 3), 60, np.uint8)
        img[:50] = (66, 178, 16)       # on: green (BGR)
        img[50:] = (8, 4, 41)          # off: dark maroon, seen in game 2026-11-24
        self.assertIs(self.readers.auto_kind(img, 50, 20), True)
        self.assertIs(self.readers.auto_kind(img, 50, 80), False)
        img[50:] = (40, 40, 170)       # brighter red counts as off too
        self.assertIs(self.readers.auto_kind(img, 50, 80), False)
        img[50:] = (8, 8, 8)           # menu overlay / black: unknown
        self.assertIsNone(self.readers.auto_kind(img, 50, 80))

    def test_no_panel_button_means_no_toggle(self):
        img = np.full((1600, 900, 3), 60, np.uint8)
        self.assertEqual(self.readers.floor_auto_state(img, img[:, :, 0]), (None, None))

    def test_toggle_sits_below_the_floor_select_button(self):
        import cv2
        tpl = cv2.imread(str(ROOT / "images/screen_readers/floors/floor_button.png"))
        self.assertIsNotNone(tpl)
        th, tw = tpl.shape[:2]
        x, y = 790, 620
        cx, cy = x + tw // 2, y + th // 2
        toggle_y = cy + self.readers.AUTO_OFFSET_Y
        for colour, expected in (((66, 178, 16), True), ((8, 4, 41), False),
                                 ((8, 8, 8), None)):
            with self.subTest(colour=colour):
                img = np.full((1600, 900, 3), 60, np.uint8)
                img[y:y + th, x:x + tw] = tpl
                img[toggle_y - 15:toggle_y + 15, cx - 26:cx + 26] = colour
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                self.assertEqual(self.readers.floor_auto_state(img, gray), (expected, (cx, toggle_y)))


if __name__ == "__main__":
    unittest.main()
