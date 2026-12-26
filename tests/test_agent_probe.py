"""`probe`: read or check a capture already on disk, with no action lock.

The fixture frames are the ones from the first heavy agent-job use
(tests/data/agent_jobs/README.md). No device, no workflow engine, no bot.
"""
import base64
import contextlib
import io
import json
import os
import shutil
import struct
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from features import agent_jobs as aj  # noqa: E402
from features import agent_probe as ap  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
JOB = "1226-0715-pro"
TOOLTIP_TEXT = ("Standard Tier 2 Legendary Arch Card\nCard Bonus:\n"
                "-10% Health, +10% Exp/Loot\nGilded Bonus:\n-20% Health, +20% Exp/Loot")
UPGRADES_TEXT = ("Max Stamina +2,\nStamina Mod Chance +0.05%\n"
                 "+2/+0.05% > +4/+0.10%")
CARD_NAMES = ["dirt1", "dirt2", "dirt3", "com1", "com2", "com3", "rare1",
              "rare2", "rare3", "epic1", "epic2", "leg1", "leg2", "myth1", "myth2"]
ARCH_GRID = {"rect": [80, 798, 820, 1029], "cols": 9, "rows": 2,
             "cell": [73, 106], "count": 15}
ART_WINDOW = (10, 12, 64, 62)


@contextlib.contextmanager
def chdir(path):
    old = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


def decode_crop(encoded):
    raw = base64.b64decode(encoded)
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


def png_bytes(width, height, seed=0):
    rng = np.random.default_rng(seed)
    image = rng.integers(0, 256, (height, width), dtype=np.uint8)
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    return encoded.tobytes()


def png_template(name, raw=None, width=8, height=8, seed=0):
    raw = png_bytes(width, height, seed) if raw is None else raw
    return {"name": name, "png": base64.b64encode(raw).decode("ascii")}


def fake_png_header(width, height):
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
            + struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))


class DryGame:
    """The smallest fake game the agreement check needs: mine -> menu -> page."""

    def __init__(self, page_frame, page="cards"):
        self.page_frame = page_frame
        self.page = page
        self.place = "mine"
        self.taps, self.slept = [], 0.0

    def screen(self):
        if self.place == "mine":
            return cv2.imread(str(DATA / "currency_panel/mine_hud.png"))
        if self.place == "main_menu":
            return cv2.imread(str(DATA / "archaeology/main_menu.png"))
        return self.page_frame

    def tap(self, x, y):
        self.taps.append((int(x), int(y)))
        if self.place == "mine" and abs(x - 450) <= 45 and abs(y - 1508) <= 45:
            self.place = "main_menu"
        elif self.place == "main_menu":
            if self.page == "cards" and abs(x - 167) <= 60 and abs(y - 550) <= 60:
                self.place = "page"
            elif (self.page == "archaeology" and abs(x - 167) <= 60
                  and abs(y - 700) <= 60):
                self.place = "page"

    def sleep(self, seconds):
        self.slept += float(seconds)

    def io(self):
        return {"screen": self.screen, "tap": self.tap, "sleep": self.sleep,
                "call_workflow": lambda target: True,
                "cancelled": lambda: False}


class ProbeTestCase(unittest.TestCase):
    """A temporary job store with the Cards, tooltip and Upgrades fixtures."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.jobs = Path(self.tmp.name) / "jobs"
        self.jobs.mkdir()
        patches = [mock.patch.object(aj, "JOBS_DIR", self.jobs),
                   mock.patch.object(aj, "_jobs", {}),
                   mock.patch.object(aj, "_recovered", True)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.folder = self.jobs / JOB
        self.folder.mkdir()
        self.cards = self.copy("01_cards.png", "agent_jobs/cards_arch_section.png")
        self.tooltip = self.copy("02_tooltip.png", "agent_jobs/cards_tooltip_leg2_standard.png")
        self.upgrades = self.copy("03_upgrades.png", "archaeology/upgrades_open.png")
        self.set_captures([
            {"name": "cards", "path": str(self.cards)},
            {"name": "tooltip", "path": str(self.tooltip)},
            {"name": "upgrades", "path": str(self.upgrades)},
        ])

    def copy(self, name, relative):
        path = self.folder / name
        shutil.copy(DATA / relative, path)
        return path

    def set_captures(self, captures):
        (self.folder / "result.json").write_text(
            json.dumps({"id": JOB, "status": "done", "captures": captures}))

    def cut_templates(self, indices, folder=None):
        """Cut the art window of cards into folder through the real crop op."""
        folder = Path(self.tmp.name) / "templates" if folder is None else Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        cells = ap.unknown(f"{JOB}/cards", dict(ARCH_GRID), [])["cells"]
        for index in indices:
            x1, y1, _x2, _y2 = cells[index - 1]["rect"]
            rect = [x1 + ART_WINDOW[0], y1 + ART_WINDOW[1],
                    x1 + ART_WINDOW[2], y1 + ART_WINDOW[3]]
            result = ap.crop(f"{JOB}/cards", rect)
            (folder / f"{CARD_NAMES[index - 1]}.png").write_bytes(
                base64.b64decode(result["crop_png"]))
        return [png_template(path.stem, path.read_bytes())
                for path in sorted(folder.glob("*.png"))]


class Read(ProbeTestCase):
    def test_a_loose_tooltip_rect_reads_five_exact_lines_and_its_crop(self):
        result = ap.read(f"{JOB}/tooltip", [30, 170, 880, 410])
        self.assertEqual(result["op"], "read")
        self.assertEqual(result["capture"], "tooltip")
        self.assertEqual(result["file"], "02_tooltip.png")
        self.assertEqual(result["rect"], [30, 170, 880, 410])
        read = result["read"]
        self.assertEqual(read["text"], TOOLTIP_TEXT)
        self.assertEqual(len(read["lines"]), 5)
        self.assertTrue(read["snapped"])
        self.assertGreater(read["worst_score"], 0.8)
        for line in read["lines"]:
            for key in ("text", "font", "worst_score", "box", "glyphs"):
                self.assertIn(key, line)
        crop = decode_crop(result["crop_png"])
        self.assertEqual(crop.shape[:2], (410 - 170, 880 - 30))

    def test_a_second_input_class_reads_the_upgrades_panel(self):
        result = ap.read(f"{JOB}/upgrades", [184, 329, 636, 449])
        self.assertEqual(result["read"]["text"], UPGRADES_TEXT)
        self.assertEqual(len(result["read"]["lines"]), 3)
        self.assertTrue(result["read"]["snapped"])
        self.assertEqual(decode_crop(result["crop_png"]).shape[:2], (120, 452))


class Find(ProbeTestCase):
    def test_the_leg2_card_tile_reports_best_second_and_margin(self):
        result = ap.find(f"{JOB}/cards", [330, 923, 403, 1029])
        self.assertEqual(result["op"], "find")
        self.assertEqual(result["capture"], "cards")
        self.assertEqual(result["file"], "01_cards.png")
        self.assertEqual(result["rect"], [330, 923, 403, 1029])
        self.assertAlmostEqual(result["best"]["score"], 1.0, places=5)
        self.assertEqual((result["best"]["x"], result["best"]["y"]), (330, 923))
        self.assertAlmostEqual(result["second"]["score"], 0.9221, places=3)
        self.assertEqual((result["second"]["x"], result["second"]["y"]), (163, 923))
        self.assertAlmostEqual(result["margin"], 0.0779, places=3)
        self.assertEqual(result["unique_margin"], 0.05)
        self.assertEqual(decode_crop(result["crop_png"]).shape[:2], (106, 73))

    def test_a_neighbouring_tile_lands_within_the_unique_margin(self):
        result = ap.find(f"{JOB}/cards", [163, 923, 236, 1029])
        self.assertAlmostEqual(result["best"]["score"], 1.0, places=5)
        self.assertAlmostEqual(result["second"]["score"], 0.9592, places=3)
        self.assertLess(result["margin"], result["unique_margin"])
        self.assertEqual(result["unique_margin"], 0.05)

    def test_the_section_label_reports_a_clear_margin(self):
        result = ap.find(f"{JOB}/cards", [50, 700, 220, 745])
        self.assertEqual((result["best"]["x"], result["best"]["y"]), (50, 700))
        self.assertGreater(result["best"]["score"], 0.99)
        self.assertLess(result["second"]["score"], 0.5)
        self.assertGreater(result["margin"], 0.5)
        self.assertEqual(result["unique_margin"], 0.05)
        self.assertEqual(decode_crop(result["crop_png"]).shape[:2], (45, 170))

    def test_a_second_input_class_finds_a_clear_row_on_the_upgrades_frame(self):
        result = ap.find(f"{JOB}/upgrades", [340, 230, 585, 262])
        self.assertEqual((result["best"]["x"], result["best"]["y"]), (340, 230))
        self.assertAlmostEqual(result["best"]["score"], 1.0, places=5)
        self.assertAlmostEqual(result["second"]["score"], 0.5700, places=3)
        self.assertAlmostEqual(result["margin"], 0.4300, places=3)
        self.assertEqual(result["unique_margin"], 0.05)
        self.assertEqual(decode_crop(result["crop_png"]).shape[:2], (32, 245))


class Refs(ProbeTestCase):
    def test_the_capture_name_and_the_file_name_both_resolve(self):
        for name in ("tooltip", "02_tooltip.png"):
            path, img = ap.load(f"{JOB}/{name}")
            self.assertEqual(path, self.tooltip)
            self.assertEqual(img.shape[:2], (1600, 900))
        result = ap.read(f"{JOB}/02_tooltip.png", [30, 170, 880, 410])
        self.assertEqual(result["capture"], "tooltip")
        self.assertEqual(result["file"], "02_tooltip.png")

    def test_a_duplicate_capture_name_is_refused_with_both_file_names(self):
        second = self.copy("04_tooltip_again.png",
                           "agent_jobs/cards_tooltip_leg2_standard.png")
        self.set_captures([
            {"name": "cards", "path": str(self.cards)},
            {"name": "tooltip", "path": str(self.tooltip)},
            {"name": "tooltip", "path": str(second)},
        ])
        with self.assertRaises(ValueError) as ctx:
            ap.load(f"{JOB}/tooltip")
        message = str(ctx.exception)
        self.assertNotIsInstance(ctx.exception, ap.NotFound)
        self.assertIn("02_tooltip.png", message)
        self.assertIn("04_tooltip_again.png", message)
        path, _img = ap.load(f"{JOB}/04_tooltip_again.png")
        self.assertEqual(path, second)
        result = ap.read(f"{JOB}/04_tooltip_again.png", [30, 170, 880, 410])
        self.assertEqual(result["file"], "04_tooltip_again.png")
        self.assertEqual(result["capture"], "tooltip")

    def test_path_games_are_refused_and_unlisted_files_are_not_read(self):
        secret = self.copy("09_secret.png", "agent_jobs/cards_tooltip_leg2_standard.png")
        self.assertNotIn("09_secret.png", (self.folder / "result.json").read_text())
        for ref in ("../../etc/passwd", f"{JOB}/../job.json", f"{JOB}/../01_cards.png",
                    f"{JOB}/sub/01_cards.png", f"{JOB}/..", "/etc/passwd", JOB,
                    f"../{JOB}/cards", f"{JOB}/sub\\cards", f"{JOB}/cards/../01_cards.png"):
            with self.assertRaises(ValueError) as ctx:
                ap.load(ref)
            self.assertNotIsInstance(ctx.exception, ap.NotFound, ref)
        for ref in (f"{JOB}/09_secret.png", f"{JOB}/result.json", f"{JOB}/job.json",
                    f"{JOB}/nope", "1226-0000-xxx/cards"):
            with self.assertRaises(ap.NotFound, msg=ref):
                ap.load(ref)
        with self.assertRaises(ap.NotFound):
            ap.read(f"{JOB}/09_secret.png", [30, 170, 880, 410])
        self.assertTrue(secret.is_file())
        with self.assertRaises(ValueError):
            ap.read("../../etc/passwd", [10, 10, 50, 50])
        with self.assertRaises(ValueError):
            ap.find("../../etc/passwd", [50, 700, 220, 745])

    def test_a_result_entry_outside_the_job_folder_is_not_read(self):
        outside = Path(self.tmp.name) / "outside.png"
        shutil.copy(DATA / "agent_jobs/cards_tooltip_leg2_standard.png", outside)
        self.set_captures([
            {"name": "cards", "path": str(self.cards)},
            {"name": "secret", "path": str(outside)},
        ])
        for ref in (f"{JOB}/secret", f"{JOB}/outside.png"):
            with self.assertRaises(ap.NotFound, msg=ref):
                ap.load(ref)

    def test_a_listed_capture_file_that_is_missing_is_not_found(self):
        gone = self.folder / "06_gone.png"
        self.set_captures([
            {"name": "cards", "path": str(self.cards)},
            {"name": "gone", "path": str(gone)},
        ])
        with self.assertRaises(ap.NotFound):
            ap.load(f"{JOB}/gone")


class Validation(ProbeTestCase):
    def test_read_rect_limits_name_the_limit(self):
        cases = [
            ([0, 0, 901, 100], "900"),
            ([0, 0, 900, 400], "300000"),
            ([10, 10, 17, 20], "8x8"),
            ([850, 1500, 910, 1550], "900x1600"),
            ([-5, 10, 50, 50], "900x1600"),
            ([100, 100, 50, 50], "8x8"),
        ]
        for rect, needle in cases:
            with self.assertRaises(ValueError) as ctx:
                ap.read(f"{JOB}/tooltip", rect)
            self.assertIn(needle, str(ctx.exception), rect)
        for rect in ([10.5, 10, 50, 50], [True, 10, 50, 50], [10, 10, 50],
                     "10,10,50,50", [10, 10, 50, 50.0]):
            with self.assertRaisesRegex(ValueError, "whole numbers"):
                ap.read(f"{JOB}/tooltip", rect)

    def test_find_uses_the_tap_seen_rect_limits(self):
        with self.assertRaisesRegex(ValueError, "at most 460x460"):
            ap.find(f"{JOB}/cards", [10, 10, 500, 100])
        with self.assertRaisesRegex(ValueError, "at least 24x16"):
            ap.find(f"{JOB}/cards", [10, 10, 20, 20])
        with self.assertRaisesRegex(ValueError, "900x1600"):
            ap.find(f"{JOB}/cards", [880, 1550, 910, 1580])
        with self.assertRaisesRegex(ValueError, "whole numbers"):
            ap.find(f"{JOB}/cards", [10, 10, 50, 50.5])

    def test_an_unknown_font_is_refused(self):
        with self.assertRaisesRegex(ValueError, "font"):
            ap.read(f"{JOB}/tooltip", [30, 170, 880, 410], font="medium")

    def test_a_cropped_capture_can_be_read_but_not_used_for_find(self):
        img = cv2.imread(str(self.tooltip))
        crop_file = self.folder / "05_crop.png"
        cv2.imwrite(str(crop_file), img[150:450, 20:620])       # 600x300
        self.set_captures([
            {"name": "tooltip", "path": str(self.tooltip)},
            {"name": "crop", "path": str(crop_file)},
        ])
        result = ap.read(f"{JOB}/crop", [10, 10, 580, 280])
        self.assertEqual(result["file"], "05_crop.png")
        self.assertEqual(decode_crop(result["crop_png"]).shape[:2], (270, 570))
        with self.assertRaisesRegex(ValueError, "not 900x1600"):
            ap.find(f"{JOB}/crop", [10, 10, 100, 80])
        with self.assertRaisesRegex(ValueError, "outside capture '05_crop.png' \\(600x300\\)"):
            ap.read(f"{JOB}/crop", [10, 10, 700, 280])

    def test_crop_uses_the_read_rect_rules(self):
        with self.assertRaisesRegex(ValueError, "at least 8x8"):
            ap.crop(f"{JOB}/tooltip", [10, 10, 17, 20])
        with self.assertRaisesRegex(ValueError, "whole numbers"):
            ap.crop(f"{JOB}/tooltip", [10, 10, 50, 50.5])
        result = ap.crop(f"{JOB}/tooltip", [30, 170, 880, 410])
        self.assertEqual(result["op"], "crop")
        self.assertEqual(decode_crop(result["crop_png"]).shape[:2], (240, 850))

    def test_crop_says_when_the_rect_is_flat(self):
        img = np.full((1600, 900, 3), 90, np.uint8)
        img[100, 100] = 200
        path = self.cards.with_name("05_flat.png")
        self.assertTrue(cv2.imwrite(str(path), img))
        self.set_captures([{"name": "flat", "path": str(path)}])
        self.assertIs(ap.crop(f"{JOB}/flat", [200, 200, 260, 260])["flat"], True)
        self.assertIs(ap.crop(f"{JOB}/flat", [80, 80, 140, 140])["flat"], False)


class Unknown(ProbeTestCase):
    def test_an_empty_template_list_reports_null_best_and_spread_cells(self):
        result = ap.unknown(f"{JOB}/cards", dict(ARCH_GRID), [])
        self.assertEqual((result["op"], result["capture"], result["file"]),
                         ("unknown", "cards", "01_cards.png"))
        cells = result["cells"]
        self.assertEqual([c["index"] for c in cells], list(range(1, 16)))
        self.assertEqual(cells[0]["rect"], [80, 798, 153, 904])
        self.assertEqual((cells[0]["row"], cells[0]["col"]), (0, 0))
        self.assertEqual(cells[1]["rect"], [163, 798, 236, 904])
        self.assertEqual(cells[4]["rect"], [414, 798, 487, 904])
        self.assertEqual((cells[9]["row"], cells[9]["col"]), (1, 0))
        self.assertEqual(cells[9]["rect"], [80, 923, 153, 1029])
        for cell in cells:
            self.assertIsNone(cell["best"])
            self.assertIsNone(cell["second"])

    def test_twelve_cut_cards_report_three_unknown_and_fifteen_close_the_loop(self):
        folder = Path(self.tmp.name) / "card_templates"
        templates = self.cut_templates(range(1, 13), folder)
        self.assertEqual(len(templates), 12)
        result = ap.unknown(f"{JOB}/cards", dict(ARCH_GRID), templates)
        cells = result["cells"]
        unknown = [c for c in cells
                   if c["best"] is None or c["best"]["score"] < 0.95]
        self.assertEqual([c["index"] for c in unknown], [13, 14, 15])
        for index in range(1, 13):
            self.assertEqual(cells[index - 1]["best"]["name"], CARD_NAMES[index - 1])
            self.assertGreaterEqual(cells[index - 1]["best"]["score"], 0.95)
        for cell in unknown:
            self.assertIsNotNone(cell["best"])
            self.assertIn(cell["best"]["name"], CARD_NAMES)
            self.assertIsNotNone(cell["second"])
        templates = self.cut_templates([13, 14, 15], folder)
        self.assertEqual(len(templates), 15)
        result = ap.unknown(f"{JOB}/cards", dict(ARCH_GRID), templates)
        self.assertEqual(
            [c for c in result["cells"]
             if c["best"] is None or c["best"]["score"] < 0.95], [])
        for cell, name in zip(result["cells"], CARD_NAMES):
            self.assertEqual(cell["best"]["name"], name)
            self.assertGreaterEqual(cell["best"]["score"], 0.95)

    def test_the_same_fifteen_templates_find_all_cards_in_another_frame(self):
        templates = self.cut_templates(range(1, 16))
        result = ap.unknown(f"{JOB}/tooltip", dict(ARCH_GRID), templates)
        for cell, name in zip(result["cells"], CARD_NAMES):
            self.assertEqual(cell["best"]["name"], name)
            self.assertGreaterEqual(cell["best"]["score"], 0.95)

    def test_cards_on_a_gold_stray_frame_at_other_levels(self):
        gold = self.copy("04_gold.png", "archaeology/cards_gold_stray.png")
        self.set_captures([
            {"name": "cards", "path": str(self.cards)},
            {"name": "gold", "path": str(gold)},
        ])
        templates = self.cut_templates(range(1, 16))
        grid = {"rect": [80, 923, 403, 1029], "cols": 4, "rows": 1,
                "cell": [73, 106], "count": 4}
        cells = ap.unknown(f"{JOB}/gold", grid, templates)["cells"]
        self.assertEqual([c["best"]["name"] for c in cells],
                         ["dirt1", "com1", "rare1", "epic1"])
        self.assertLess(cells[1]["best"]["score"], 0.95)

    def test_a_whole_tile_template_scores_high_against_another_card(self):
        cell = ap.unknown(f"{JOB}/cards", dict(ARCH_GRID), [])["cells"][0]
        x1, y1, x2, y2 = cell["rect"]
        crop = ap.crop(f"{JOB}/cards", [x1, y1, x2, y2])
        template = {"name": "dirt1", "png": crop["crop_png"]}
        cells = ap.unknown(f"{JOB}/cards", dict(ARCH_GRID), [template])["cells"]
        epic1 = cells[9]
        self.assertEqual(epic1["best"]["name"], "dirt1")
        self.assertGreater(epic1["best"]["score"], 0.95)
        self.assertIsNone(epic1["second"])


class UnknownValidation(ProbeTestCase):
    def refused(self, grid, templates, needle):
        with self.assertRaises(ValueError) as ctx:
            ap.unknown(f"{JOB}/cards", grid, templates)
        message = str(ctx.exception)
        self.assertIn(needle, message)
        return message

    def test_grid_limits_and_whole_numbers_are_named(self):
        base = dict(ARCH_GRID)
        cases = [
            ({**base, "cols": 10, "rows": 7}, "60"),
            ({**base, "count": 61}, "60"),
            ({**base, "count": 19}, "18"),
            ({**base, "cell": [15, 16]}, "16x16"),
            ({**base, "cols": 9.5}, "whole number"),
            ({**base, "rows": True}, "whole number"),
            ({**base, "cell": [73.0, 106]}, "whole numbers"),
            ({**base, "rect": [80, 798, 820.5, 1029]}, "whole numbers"),
            ({**base, "rect": [80, 798, 820]}, "four whole numbers"),
            ({**base, "rect": [880, 1550, 910, 1580]}, "900x1600"),
            ({**base, "extra": 1}, "unknown field(s)"),
        ]
        for grid, needle in cases:
            self.refused(grid, [], needle)
        with self.assertRaisesRegex(ValueError, "expected an object"):
            ap.unknown(f"{JOB}/cards", [], [])

    def test_large_overlapping_cells_are_refused_before_matching(self):
        # inside every other limit: 12 cells, 10 templates, 460 px
        grid = {"rect": [0, 0, 900, 1600], "cols": 3, "rows": 4, "cell": [460, 460]}
        templates = [png_template(f"t{i}", fake_png_header(460, 460)) for i in range(10)]
        with mock.patch.object(ap.cv2, "matchTemplate", side_effect=AssertionError("matched")):
            message = self.refused(grid, templates, "search")
        self.assertIn("12 cells against 10 templates", message)

    def test_many_small_templates_are_refused_only_over_the_work_limit(self):
        # 15 cells of 79x112 px search area: 132,720 px per template, so 100 fit and a lower limit does not
        templates = [png_template(f"t{i}", seed=i) for i in range(100)]
        self.assertEqual(len(ap.unknown(f"{JOB}/cards", dict(ARCH_GRID), templates)["cells"]), 15)
        with mock.patch.object(ap, "MAX_SEARCH_PIXELS", 13_271_999):
            self.refused(dict(ARCH_GRID), templates, "13272000 px")

    def test_a_flat_template_is_refused_because_it_matches_everything(self):
        for value in (0, 90, 255):
            ok, raw = cv2.imencode(".png", np.full((30, 30, 3), value, np.uint8))
            self.assertTrue(ok)
            self.refused(dict(ARCH_GRID), [png_template("ok"), png_template("flat", raw.tobytes())],
                         "'flat': one flat colour")

    def test_a_template_with_one_odd_pixel_is_still_matched(self):
        img = np.full((30, 30, 3), 90, np.uint8)
        img[5, 5] = 200
        ok, raw = cv2.imencode(".png", img)
        self.assertTrue(ok)
        cells = ap.unknown(f"{JOB}/cards", dict(ARCH_GRID), [png_template("dot", raw.tobytes())])["cells"]
        self.assertLess(max(c["best"]["score"] for c in cells), 0.95)

    def test_every_template_limit_and_bad_png_is_named(self):
        too_many = [png_template(f"t{index}", seed=index) for index in range(101)]
        self.refused(dict(ARCH_GRID), too_many, "100")
        base = fake_png_header(8, 8)
        big = base + b"\0" * 1_100_000
        message = self.refused(dict(ARCH_GRID),
                               [png_template("a", big), png_template("b", big)], "2 MB")
        self.assertIn("decoded PNG bytes", message)
        self.refused(dict(ARCH_GRID), [{"name": "bad",
                                        "png": base64.b64encode(b"not a png").decode()}],
                     "not a PNG")
        huge = fake_png_header(50000, 50000)
        message = self.refused(dict(ARCH_GRID), [png_template("huge", huge)],
                               "50000x50000")
        self.assertIn("460x460", message)
        self.assertIn("'huge'", message)
        self.refused(dict(ARCH_GRID), [png_template("tiny", png_bytes(7, 7))],
                     "8x8 to 460x460")
        self.refused(dict(ARCH_GRID), [png_template("wide", fake_png_header(461, 461))],
                     "461x461")
        one_cell = {"rect": [80, 798, 96, 814], "cols": 1, "rows": 1,
                    "cell": [16, 16], "count": 1}
        message = self.refused(one_cell, [png_template("too_big", png_bytes(23, 23))],
                               "too_big")
        self.assertIn("22x22", message)


class SideEffects(ProbeTestCase):
    def test_probe_takes_no_lock_makes_no_device_call_and_writes_nothing(self):
        before = sorted(p.name for p in self.folder.iterdir())
        result_before = (self.folder / "result.json").read_bytes()
        patches = [
            mock.patch("features.workflows.take_lock",
                       side_effect=AssertionError("took the action lock")),
            mock.patch("features.workflows.queue_run",
                       side_effect=AssertionError("queued a run")),
            mock.patch("core.adb_helper.adb",
                       side_effect=AssertionError("called adb")),
            mock.patch("core.adb_helper.get_active_device",
                       side_effect=AssertionError("asked for the device")),
            mock.patch("core.screen_cache.adb",
                       side_effect=AssertionError("called adb")),
            mock.patch("core.screen_cache.get_active_device",
                       side_effect=AssertionError("asked for the device")),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        read = ap.read(f"{JOB}/tooltip", [30, 170, 880, 410])
        found = ap.find(f"{JOB}/cards", [50, 700, 220, 745])
        cut = ap.crop(f"{JOB}/tooltip", [30, 170, 880, 410])
        unmatched = ap.unknown(f"{JOB}/cards", dict(ARCH_GRID), [])
        self.assertEqual(read["read"]["text"], TOOLTIP_TEXT)
        self.assertGreater(found["margin"], 0.5)
        self.assertEqual(cut["op"], "crop")
        self.assertEqual(len(unmatched["cells"]), 15)
        self.assertTrue(all(cell["best"] is None for cell in unmatched["cells"]))
        self.assertEqual(before, sorted(p.name for p in self.folder.iterdir()))
        self.assertEqual(result_before, (self.folder / "result.json").read_bytes())


class Busy(ProbeTestCase):
    def test_a_held_lock_raises_busy_after_the_short_wait(self):
        ap._lock.acquire()
        try:
            with mock.patch.object(ap, "LOCK_WAIT_S", 0.01):
                with self.assertRaises(ap.Busy):
                    ap.read(f"{JOB}/tooltip", [30, 170, 880, 410])
                with self.assertRaises(ap.Busy):
                    ap.find(f"{JOB}/cards", [50, 700, 220, 745])
                with self.assertRaises(ap.Busy):
                    ap.crop(f"{JOB}/tooltip", [30, 170, 880, 410])
                with self.assertRaises(ap.Busy):
                    ap.unknown(f"{JOB}/cards", dict(ARCH_GRID), [])
                with self.assertRaises(ap.Busy):
                    ap.dry_run({"by": "test", "why": "busy",
                                "steps": [{"type": "goto", "page": "archaeology"}]})
                with self.assertRaises(ap.Busy):
                    ap.load(f"{JOB}/tooltip")
        finally:
            ap._lock.release()
        path, _img = ap.load(f"{JOB}/tooltip")
        self.assertEqual(path, self.tooltip)


class DryRun(ProbeTestCase):
    """`dry_run`: validate a job and check its image rules with no device."""

    SECTION = [50, 708, 218, 736]
    AMBIG = [80, 923, 153, 1029]
    FLAT = [400, 220, 480, 280]
    FLAT_AT = [450, 250]
    CELL = [116, 851]

    def setUp(self):
        super().setUp()
        self.refused_frame = self.copy("04_refused.png",
                                       "agent_jobs/cards_refused_ambiguous_rect.png")
        self.set_captures([
            {"name": "cards", "path": str(self.cards)},
            {"name": "tooltip", "path": str(self.tooltip)},
            {"name": "upgrades", "path": str(self.upgrades)},
            {"name": "refused", "path": str(self.refused_frame)},
        ])
        self.card_frame = cv2.imread(str(self.cards))
        self.upgrade_frame = cv2.imread(str(self.upgrades))
        self.cards_ref = f"{JOB}/cards"
        self.upgrades_ref = f"{JOB}/upgrades"
        self.refused_ref = f"{JOB}/refused"

    def job(self, steps, **fields):
        return {"by": "test", "why": "dry run", "steps": steps, **fields}

    @staticmethod
    def tap(**fields):
        step = {"type": "tap", "why": "a test tap"}
        step.update(fields)
        return step

    def captures(self):
        return json.loads((self.folder / "result.json").read_text())["captures"]

    def test_acceptance_ambiguous_card_tile_refuses_and_section_label_is_valid(self):
        for ref in (self.cards_ref, self.refused_ref):
            with self.subTest(ref=ref):
                result = ap.dry_run(self.job([
                    {"type": "goto", "page": "cards"},
                    self.tap(anchor={"capture": ref, "rect": self.AMBIG},
                             why="a card tile that matches its neighbours")]))
                self.assertFalse(result["valid"])
                self.assertEqual(len(result["problems"]), 1, result)
                problem = result["problems"][0]
                self.assertEqual(problem["step"], 2)
                for needle in ("covered or not unique", "1.00", "0.98", "margin 0.05"):
                    self.assertIn(needle, problem["text"])
                self.assertEqual(result["unchecked"], [])
                result = ap.dry_run(self.job([
                    {"type": "goto", "page": "cards"},
                    self.tap(anchor={"capture": ref, "rect": self.SECTION},
                             why="the section label")]))
                self.assertTrue(result["valid"], result["problems"])
                self.assertEqual(result["problems"], [])

    def test_second_page_upgrades_has_a_unique_and_a_non_unique_rect(self):
        unique = ap.dry_run(self.job([
            {"type": "goto", "page": "archaeology"},
            self.tap(anchor={"capture": self.upgrades_ref,
                             "rect": [130, 1415, 320, 1475]},
                     why="the tab strip")]))
        self.assertTrue(unique["valid"], unique["problems"])
        self.assertEqual(unique["problems"], [])
        non_unique = ap.dry_run(self.job([
            {"type": "goto", "page": "archaeology"},
            self.tap(anchor={"capture": self.upgrades_ref, "rect": [300, 400, 340, 430]},
                     at=[450, 150], why="a repeated row")]))
        self.assertFalse(non_unique["valid"])
        text = non_unique["problems"][0]["text"]
        self.assertIn("covered or not unique", text)
        self.assertIn("1.00", text)
        self.assertIn("margin 0.05", text)

    def test_flat_anchor_and_flat_default_verify_are_problems(self):
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": self.cards_ref, "rect": self.FLAT},
                     why="a flat panel")]))
        self.assertFalse(result["valid"])
        text = result["problems"][0]["text"]
        self.assertIn("anchor: the patch", text)
        self.assertIn("flat", text)
        self.assertIn("frame something with detail", text)
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(capture=self.cards_ref, at=self.FLAT_AT, why="default flat")]))
        self.assertFalse(result["valid"])
        text = result["problems"][0]["text"]
        self.assertIn("verify: the default patch", text)
        self.assertIn("flat", text)
        self.assertIn("give a `verify` rect that includes some detail", text)

    def test_missing_cropped_duplicate_and_same_job_sources(self):
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": f"{JOB}/nope", "rect": self.SECTION},
                     why="missing capture")]))
        self.assertFalse(result["valid"])
        self.assertEqual(result["problems"][0]["step"], 2)
        self.assertIn("no capture", result["problems"][0]["text"])

        crop = self.card_frame[170:410, 30:880]
        crop_path = self.folder / "05_crop.png"
        self.assertTrue(cv2.imwrite(str(crop_path), crop))
        captures = self.captures()
        captures.append({"name": "cropped", "path": str(crop_path),
                         "rect": [30, 170, 880, 410]})
        self.set_captures(captures)
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": f"{JOB}/cropped", "rect": self.SECTION},
                     why="cropped source")]))
        self.assertFalse(result["valid"])
        self.assertIn("only the part a read_text or capture step saved",
                      result["problems"][0]["text"])

        dup_a = self.copy("06_dup_a.png", "agent_jobs/cards_arch_section.png")
        dup_b = self.copy("07_dup_b.png", "agent_jobs/cards_arch_section.png")
        captures = self.captures()
        captures.extend([{"name": "dup", "path": str(dup_a)},
                         {"name": "dup", "path": str(dup_b)}])
        self.set_captures(captures)
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": f"{JOB}/dup", "rect": self.SECTION},
                     why="duplicate name")]))
        self.assertFalse(result["valid"])
        text = result["problems"][0]["text"]
        self.assertIn("matches more than one capture", text)
        self.assertIn("06_dup_a.png", text)
        self.assertIn("07_dup_b.png", text)
        # The advice works: the file name picks one of the two.
        for name, valid in (("07_dup_b.png", True), ("05_crop.png", False), ("09_gone.png", False)):
            with self.subTest(file=name):
                by_file = ap.dry_run(self.job([
                    {"type": "goto", "page": "cards"},
                    self.tap(anchor={"capture": f"{JOB}/{name}", "rect": self.SECTION},
                             why="by file name")]))
                self.assertEqual(by_file["valid"], valid, by_file["problems"])

        # A crop that shares the full capture's name is skipped by the run, so
        # it does not make the name ambiguous here either.
        captures = self.captures()
        captures.extend([{"name": "shared", "path": str(crop_path),
                          "rect": [30, 170, 880, 410]},
                         {"name": "shared", "path": str(dup_a)}])
        self.set_captures(captures)
        shared = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": f"{JOB}/shared", "rect": self.SECTION},
                     why="crop with the same name")]))
        self.assertTrue(shared["valid"], shared["problems"])

        later = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": "cards", "rect": self.SECTION}, why="too early"),
            {"type": "capture", "name": "cards"}]))
        self.assertFalse(later["valid"])
        self.assertEqual(later["problems"][0]["step"], 2)
        self.assertIn("no capture 'cards' to cut the rectangle from",
                      later["problems"][0]["text"])

        never = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": "never", "rect": self.SECTION},
                     why="never captured")]))
        self.assertFalse(never["valid"])
        self.assertIn("no capture 'never' to cut the rectangle from",
                      never["problems"][0]["text"])

        earlier = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            {"type": "capture", "name": "cards"},
            self.tap(anchor={"capture": "cards", "rect": self.SECTION},
                     why="made earlier")]))
        self.assertTrue(earlier["valid"], earlier["problems"])
        self.assertEqual(earlier["problems"], [])
        self.assertEqual(len(earlier["unchecked"]), 1)
        self.assertEqual(earlier["unchecked"][0]["step"], 3)
        self.assertIn("made by this job at step 2", earlier["unchecked"][0]["text"])

        cropped_earlier = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            {"type": "capture", "name": "small", "rect": [30, 170, 880, 410]},
            self.tap(anchor={"capture": "small", "rect": self.SECTION},
                     why="cropped earlier")]))
        self.assertFalse(cropped_earlier["valid"])
        self.assertIn("only the part a read_text or capture step saved",
                      cropped_earlier["problems"][0]["text"])

    def test_validation_errors_are_problems_with_the_right_step(self):
        result = ap.dry_run({"by": "test", "why": "bad step", "steps": [
            {"type": "goto", "page": "cards"},
            {"type": "capture", "rect": [1, 2, 3]}]})
        self.assertFalse(result["valid"])
        self.assertEqual(result["problems"][0]["step"], 2)
        self.assertIn("steps[1].rect", result["problems"][0]["text"])
        result = ap.dry_run({"why": "no by",
                             "steps": [{"type": "goto", "page": "cards"}]})
        self.assertFalse(result["valid"])
        self.assertIsNone(result["problems"][0]["step"])
        self.assertIn("by:", result["problems"][0]["text"])

    def test_each_warning_and_a_job_with_none(self):
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": self.cards_ref, "rect": self.SECTION},
                     why="no expect"),
            {"type": "capture", "name": "after"}]))
        self.assertTrue(result["valid"], result["problems"])
        warning = next(w for w in result["warnings"] if w["step"] == 2)
        self.assertIn("no expect", warning["text"])
        self.assertIn("capture at step 3", warning["text"])
        self.assertIn("dropped tap would go unnoticed", warning["text"])
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": self.cards_ref, "rect": self.SECTION},
                     why="expect set", expect={"changed": [420, 120, 480, 180]}),
            {"type": "capture", "name": "after"}]))
        self.assertFalse(any("no expect" in w["text"] for w in result["warnings"]))

        # The capture after the next goto shows another page, not this tap.
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": self.cards_ref, "rect": self.SECTION},
                     why="last tap here"),
            {"type": "goto", "page": "archaeology"},
            {"type": "capture", "name": "elsewhere"}]))
        self.assertTrue(result["valid"], result["problems"])
        self.assertFalse(any("no expect" in w["text"] for w in result["warnings"]))

        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(at=[450, 800], why="bare point")]))
        self.assertTrue(result["valid"], result["problems"])
        warning = next(w for w in result["warnings"] if w["step"] == 2)
        self.assertIn("bare `at`", warning["text"])
        self.assertIn("only the page marker is checked", warning["text"])

        result = ap.dry_run(self.job([
            {"type": "goto", "page": "archaeology"},
            {"type": "wait", "seconds": 1.5},
            {"type": "read_text", "rect": [184, 329, 636, 449], "name": "panel"},
            {"type": "capture", "name": "shot"}]))
        self.assertTrue(result["valid"], result["problems"])
        summary = next(w for w in result["warnings"] if w["step"] is None)
        for needle in ("1.5s", "0 taps", "1 reads", "1 captures",
                       f"max_s {aj.DEFAULT_MAX_S:.0f}s"):
            self.assertIn(needle, summary["text"])

        result = ap.dry_run(self.job([{"type": "goto", "page": "archaeology"}]))
        self.assertTrue(result["valid"], result["problems"])
        self.assertEqual(result["warnings"], [])

    def test_past_the_check_cap_references_are_checked_but_nothing_is_decoded(self):
        steps = [{"type": "goto", "page": "cards"},
                 self.tap(anchor={"capture": self.cards_ref, "rect": self.SECTION}),
                 self.tap(anchor={"capture": f"{JOB}/nope", "rect": self.SECTION})]
        with mock.patch.object(ap, "MAX_DRY_RUN_CHECKS", 0), \
                mock.patch("cv2.imread", side_effect=AssertionError("decoded a frame")):
            result = ap.dry_run(self.job(steps))
        self.assertIn(2, [u["step"] for u in result["unchecked"]])
        self.assertEqual([p["step"] for p in result["problems"]], [3])
        self.assertIn("no capture", result["problems"][0]["text"])

    def test_a_region_under_the_floor_banner_warns(self):
        def warned(step):
            result = ap.dry_run(self.job([{"type": "goto", "page": "cards"}, step]))
            self.assertTrue(result["valid"], result["problems"])
            return [w["text"] for w in result["warnings"] if "new-floor banner" in w["text"]]

        for rect, expected in (([40, 170, 870, 410], 1), ([40, 310, 870, 400], 0), ([340, 170, 870, 410], 0)):
            with self.subTest(rect=rect):
                texts = warned(self.tap(at=[450, 800], expect={"changed": rect}))
                self.assertEqual(len(texts), expected)
                self.assertTrue(all("dropped tap can pass" in t for t in texts))
                texts = warned({"type": "read_text", "rect": rect})
                self.assertEqual(len(texts), expected)
                self.assertTrue(all("reads as ?" in t for t in texts))

    def test_a_named_tap_without_a_marker_warns_before_a_read(self):
        read = {"type": "read_text", "rect": [184, 329, 636, 449]}
        shot = {"type": "capture", "name": "tab"}
        for name, after, warned in (("idols", [read], True),
                                    ("idols", [shot, read], False),
                                    ("idols", [{"type": "goto", "page": "cards"}, read], False),
                                    ("stats_popup", [read], False)):
            with self.subTest(name=name, after=[s["type"] for s in after]):
                result = ap.dry_run(self.job([{"type": "goto", "page": "archaeology"},
                                              {"type": "tap_named", "name": name}] + after))
                self.assertTrue(result["valid"], result["problems"])
                self.assertEqual([w["step"] for w in result["warnings"] if "no marker" in w["text"]],
                                 [2] if warned else [])

    def test_nothing_is_written_queued_or_run(self):
        before = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        before_jobs = dict(aj._jobs)
        patches = [
            mock.patch("features.workflows.take_lock",
                       side_effect=AssertionError("took the action lock")),
            mock.patch("features.workflows.queue_run",
                       side_effect=AssertionError("queued a run")),
            mock.patch("core.adb_helper.adb",
                       side_effect=AssertionError("called adb")),
            mock.patch("core.adb_helper.get_active_device",
                       side_effect=AssertionError("asked for the device")),
            mock.patch("core.screen_cache.adb",
                       side_effect=AssertionError("called adb")),
            mock.patch.object(aj, "run_one",
                              side_effect=AssertionError("ran a job")),
            mock.patch.object(aj, "_queue_run",
                              side_effect=AssertionError("queued a job")),
            mock.patch.object(aj, "submit",
                              side_effect=AssertionError("submitted a job")),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": self.cards_ref, "rect": self.SECTION},
                     why="the section label"),
            {"type": "capture", "name": "after"}]))
        self.assertTrue(result["valid"], result["problems"])
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.folder.iterdir()})
        self.assertEqual(aj._jobs, before_jobs)

    def test_the_check_cap_lists_the_rest_as_unchecked_and_loads_once(self):
        steps = [{"type": "goto", "page": "cards"}]
        for index in range(45):
            steps.append({"type": "tap_seen", "capture": self.cards_ref,
                          "rect": self.SECTION, "why": f"strip {index}"})
        with mock.patch("cv2.imread", wraps=cv2.imread) as imread:
            result = ap.dry_run(self.job(steps))
        self.assertTrue(result["valid"], result["problems"])
        self.assertEqual(result["problems"], [])
        self.assertEqual(len(result["unchecked"]), 5)
        self.assertEqual([u["step"] for u in result["unchecked"]],
                         list(range(42, 47)))
        self.assertTrue(all("40 checks" in u["text"] for u in result["unchecked"]))
        self.assertEqual(imread.call_count, 1)

    def run_against(self, job, page, frame, name):
        game = DryGame(frame, page=page)
        checked = aj.validate(job)
        record = aj._record(f"agree-{name}", checked, time.time())
        (self.jobs / record["id"]).mkdir(exist_ok=True)
        log = []
        try:
            aj._Run(record, game.io(), log.append).go()
            return "done", None, record, game
        except aj.JobStop as stop:
            return "failed", str(stop), record, game

    def test_the_dry_run_and_the_run_agree(self):
        cases = [
            ("unique-anchor-cards", "cards", self.card_frame,
             [{"type": "goto", "page": "cards"},
              self.tap(anchor={"capture": self.cards_ref, "rect": self.SECTION},
                       why="the section label")],
             (134, 722), None),
            ("ambiguous-anchor-cards", "cards", self.card_frame,
             [{"type": "goto", "page": "cards"},
              self.tap(anchor={"capture": self.cards_ref, "rect": self.AMBIG},
                       why="a card tile that matches its neighbours")],
             None, "covered or not unique"),
            ("flat-anchor-cards", "cards", self.card_frame,
             [{"type": "goto", "page": "cards"},
              self.tap(anchor={"capture": self.cards_ref, "rect": self.FLAT},
                       why="a flat panel")],
             None, "frame something with detail"),
            ("flat-default-verify", "cards", self.card_frame,
             [{"type": "goto", "page": "cards"},
              self.tap(capture=self.cards_ref, at=self.FLAT_AT, why="default flat")],
             None, "give a `verify` rect that includes some detail"),
            ("unique-tap-seen", "cards", self.card_frame,
             [{"type": "goto", "page": "cards"},
              {"type": "tap_seen", "capture": self.cards_ref, "rect": self.SECTION,
               "why": "the section label"}],
             (134, 722), None),
            ("ambiguous-tap-seen", "cards", self.card_frame,
             [{"type": "goto", "page": "cards"},
              {"type": "tap_seen", "capture": self.cards_ref, "rect": self.AMBIG,
               "why": "a card tile that matches its neighbours"}],
             None, "matches in two places"),
            ("unique-anchor-upgrades", "archaeology", self.upgrade_frame,
             [{"type": "goto", "page": "archaeology"},
              self.tap(anchor={"capture": self.upgrades_ref,
                               "rect": [130, 1415, 320, 1475]},
                       why="the tab strip")],
             (225, 1445), None),
            ("ambiguous-anchor-upgrades", "archaeology", self.upgrade_frame,
             [{"type": "goto", "page": "archaeology"},
              self.tap(anchor={"capture": self.upgrades_ref,
                               "rect": [300, 400, 340, 430]},
                       at=[450, 150], why="a repeated row")],
             None, "covered or not unique"),
            ("missing-source", "cards", self.card_frame,
             [{"type": "goto", "page": "cards"},
              self.tap(anchor={"capture": f"{JOB}/nope", "rect": self.SECTION},
                       why="missing capture")],
             None, "no capture"),
        ]
        for name, page, page_frame, steps, target, needle in cases:
            with self.subTest(case=name):
                job = self.job(steps)
                dry = ap.dry_run(job)
                status, error, _record, game = self.run_against(
                    job, page, page_frame, name)
                if needle is None:
                    self.assertTrue(dry["valid"], dry["problems"])
                    self.assertEqual(dry["problems"], [])
                    self.assertEqual(status, "done", error)
                    self.assertIn(target, game.taps)
                else:
                    self.assertFalse(dry["valid"])
                    self.assertEqual(len(dry["problems"]), 1, dry)
                    text = dry["problems"][0]["text"]
                    self.assertIn(needle, text)
                    self.assertEqual(status, "failed")
                    self.assertEqual(error, text)


class DryRunScrollUntil(ProbeTestCase):
    """`run --dry-run` checks scroll_until conditions (docs/AGENT_JOBS_V2.md 4.5)."""

    SECTION = [50, 708, 218, 736]
    AMBIG = [80, 923, 153, 1029]
    FLAT = [400, 220, 480, 280]
    ARCH_UNIQUE = [120, 216, 220, 266]
    ARCH_AMBIG = [300, 400, 340, 430]

    def setUp(self):
        super().setUp()
        self.card_frame = cv2.imread(str(self.cards))
        self.upgrade_frame = cv2.imread(str(self.upgrades))
        self.cards_ref = f"{JOB}/cards"
        self.upgrades_ref = f"{JOB}/upgrades"

    def job(self, steps):
        return {"by": "test", "why": "dry run", "steps": steps}

    def until(self, **fields):
        step = {"type": "scroll_until", "toward": "bottom",
                "why": "find the section", "name": "scan",
                "found": [{"capture": self.cards_ref, "rect": self.SECTION}]}
        step.update(fields)
        return step

    def test_valid_conditions_are_checked_and_scroll_until_counts_as_a_capture(self):
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"}, self.until()]))
        self.assertTrue(result["valid"], result["problems"])
        self.assertEqual(result["problems"], [])
        self.assertEqual(result["unchecked"], [])
        summary = next(w for w in result["warnings"] if w["step"] is None)
        self.assertIn("1 captures", summary["text"])
        warning = next(w for w in result["warnings"] if w["step"] == 2)
        self.assertIn("nothing proves it starts at the top", warning["text"])
        self.assertIn("without a scroll_top right before it", warning["text"])
        # A second input class: the Upgrades page's list area is its own.
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "archaeology"},
            self.until(found=[{"capture": self.upgrades_ref,
                               "rect": self.ARCH_UNIQUE}])]))
        self.assertTrue(result["valid"], result["problems"])
        self.assertEqual(result["problems"], [])

    def test_same_job_capture_and_later_tap_anchor_are_unchecked_not_missing(self):
        tap = {"type": "tap", "why": "tap it",
               "anchor": {"capture": "shot", "rect": self.SECTION}}
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            {"type": "capture", "name": "shot"}, tap]))
        self.assertTrue(result["valid"], result["problems"])
        unchecked = [u for u in result["unchecked"] if u["step"] == 3]
        self.assertEqual(len(unchecked), 1, result["unchecked"])
        self.assertIn("capture 'shot' is made by this job at step 2",
                      unchecked[0]["text"])
        # A capture made by an earlier capture step is unchecked the same way.
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            {"type": "capture", "name": "shot"},
            self.until(found=[{"capture": "shot", "rect": self.SECTION}])]))
        self.assertTrue(result["valid"], result["problems"])
        self.assertTrue(any(u["step"] == 3 and "made by this job at step 2" in u["text"]
                            for u in result["unchecked"]), result["unchecked"])

    def test_checks_count_towards_the_dry_run_cap(self):
        with mock.patch.object(ap, "MAX_DRY_RUN_CHECKS", 1):
            result = ap.dry_run(self.job([
                {"type": "goto", "page": "cards"}, self.until()]))
        self.assertTrue(result["valid"], result["problems"])
        self.assertTrue(any("found[0] uniqueness in the list area" in u["text"]
                            and "limited to 1 checks" in u["text"]
                            for u in result["unchecked"]), result["unchecked"])

    def twin(self):
        """The Cards capture with the AMBIG card also in another card's place."""
        two = self.card_frame.copy()
        x1, y1, x2, y2 = self.AMBIG
        two[798:904, x1:x2] = self.card_frame[y1:y2, x1:x2]
        return two

    def test_a_lookalike_in_other_colours_is_no_problem_here_either(self):
        # Grey alone gives 1.00 and 0.98 (the anchor rule still refuses it); the
        # run tells the two cards apart by their colours, so the dry run does too.
        for group in ("found", "absent"):
            with self.subTest(group=group):
                result = ap.dry_run(self.job([
                    {"type": "goto", "page": "cards"},
                    self.until(**{group: [{"capture": self.cards_ref, "rect": self.AMBIG}]})]))
                self.assertEqual((result["valid"], result["problems"]), (True, []))

    def test_ambiguous_or_flat_conditions_are_problems_named_by_entry(self):
        self.assertTrue(cv2.imwrite(str(self.cards), self.twin()))
        for group in ("found", "absent"):
            with self.subTest(group=group, kind="ambiguous"):
                result = ap.dry_run(self.job([
                    {"type": "goto", "page": "cards"},
                    self.until(**{group: [{"capture": self.cards_ref,
                                           "rect": self.AMBIG}]})]))
                self.assertFalse(result["valid"])
                problem = result["problems"][0]
                self.assertEqual(problem["step"], 2)
                for needle in (f"{group}[0]: anchor is covered or not unique",
                               "matches 1.00 and 1.00", "margin 0.05"):
                    self.assertIn(needle, problem["text"])
            with self.subTest(group=group, kind="flat"):
                result = ap.dry_run(self.job([
                    {"type": "goto", "page": "cards"},
                    self.until(**{group: [{"capture": self.cards_ref,
                                           "rect": self.FLAT}]})]))
                self.assertFalse(result["valid"])
                text = result["problems"][0]["text"]
                for needle in (f"{group}[0]: the patch {self.FLAT} is flat",
                               "grey std", "frame something with detail"):
                    self.assertIn(needle, text)
        # Second input class: an ambiguous condition on the Upgrades capture.
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "archaeology"},
            self.until(found=[{"capture": self.upgrades_ref,
                               "rect": self.ARCH_AMBIG}])]))
        self.assertFalse(result["valid"])
        self.assertIn("found[0]: anchor is covered or not unique",
                      result["problems"][0]["text"])

    def test_a_patch_framed_outside_the_list_area_is_unchecked_not_refused(self):
        # The same rectangle is inside the Upgrades list and above the Cards list.
        for page, unchecked in (("cards", 1), ("archaeology", 0)):
            for group in ("found", "absent"):
                with self.subTest(page=page, group=group):
                    cond = {"capture": self.upgrades_ref, "rect": self.ARCH_UNIQUE}
                    result = ap.dry_run(self.job([
                        {"type": "goto", "page": page},
                        self.until(**{"found": [cond], group: [cond]})]))
                    self.assertTrue(result["valid"], result["problems"])
                    texts = [u["text"] for u in result["unchecked"]
                             if u["text"].startswith(f"{group}[0]:")]
                    self.assertEqual(len(texts), unchecked, texts)
        # Below the list counts too: the tab strip of the Upgrades page.
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "archaeology"},
            self.until(found=[{"capture": self.upgrades_ref,
                               "rect": [130, 1415, 320, 1475]}])]))
        self.assertTrue(result["valid"], result["problems"])
        self.assertIn("outside the list area", result["unchecked"][0]["text"])

    def test_missing_cropped_and_duplicate_condition_sources(self):
        for group in ("found", "absent"):
            with self.subTest(group=group, kind="missing"):
                result = ap.dry_run(self.job([
                    {"type": "goto", "page": "cards"},
                    self.until(**{group: [{"capture": f"{JOB}/nope",
                                           "rect": self.SECTION}]})]))
                self.assertFalse(result["valid"])
                self.assertEqual(result["problems"][0]["step"], 2)
                self.assertIn("no capture", result["problems"][0]["text"])

        crop = self.card_frame[170:410, 30:880]
        crop_path = self.folder / "05_crop.png"
        self.assertTrue(cv2.imwrite(str(crop_path), crop))
        captures = json.loads((self.folder / "result.json").read_text())["captures"]
        captures.append({"name": "cropped", "path": str(crop_path),
                         "rect": [30, 170, 880, 410]})
        (self.folder / "result.json").write_text(json.dumps(
            {"id": JOB, "status": "done", "captures": captures}))
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.until(found=[{"capture": f"{JOB}/cropped", "rect": self.SECTION}])]))
        self.assertFalse(result["valid"])
        self.assertIn("only the part a read_text or capture step saved",
                      result["problems"][0]["text"])

        dup_a = self.copy("06_dup_a.png", "agent_jobs/cards_arch_section.png")
        dup_b = self.copy("07_dup_b.png", "agent_jobs/cards_arch_section.png")
        captures.append({"name": "dup", "path": str(dup_a)})
        captures.append({"name": "dup", "path": str(dup_b)})
        (self.folder / "result.json").write_text(json.dumps(
            {"id": JOB, "status": "done", "captures": captures}))
        result = ap.dry_run(self.job([
            {"type": "goto", "page": "cards"},
            self.until(found=[{"capture": f"{JOB}/dup", "rect": self.SECTION}])]))
        self.assertFalse(result["valid"])
        text = result["problems"][0]["text"]
        self.assertIn("matches more than one capture", text)
        self.assertIn("06_dup_a.png", text)
        self.assertIn("07_dup_b.png", text)

    def test_bottom_search_warns_without_a_scroll_top_since_the_last_goto_or_tap(self):
        tap = {"type": "tap", "why": "tap a tile",
               "anchor": {"capture": self.cards_ref, "rect": self.SECTION}}
        tap_named = {"type": "tap_named", "name": "digsite"}
        tap_seen = {"type": "tap_seen", "why": "tap the section",
                    "capture": self.cards_ref, "rect": self.SECTION}
        cases = [
            ("goto only", [{"type": "goto", "page": "cards"}, self.until()], 2),
            ("after scroll_top", [{"type": "goto", "page": "cards"},
                                   {"type": "scroll_top"}, self.until()], None),
            ("capture does not reset it", [{"type": "goto", "page": "cards"},
                                           {"type": "scroll_top"},
                                           {"type": "capture", "name": "shot"},
                                           self.until()], None),
            ("goto after scroll_top", [{"type": "goto", "page": "cards"},
                                       {"type": "scroll_top"},
                                       {"type": "goto", "page": "archaeology"},
                                       self.until()], 4),
            ("tap after scroll_top", [{"type": "goto", "page": "cards"},
                                      {"type": "scroll_top"}, tap, self.until()], 4),
            ("tap_named after scroll_top", [{"type": "goto", "page": "archaeology"},
                                            {"type": "scroll_top"}, tap_named,
                                            self.until()], 4),
            ("tap_seen after scroll_top", [{"type": "goto", "page": "cards"},
                                           {"type": "scroll_top"}, tap_seen,
                                           self.until()], 4),
            ("a scan after scroll_top", [{"type": "goto", "page": "cards"},
                                         {"type": "scroll_top"},
                                         {"type": "scroll_capture", "name": "list"},
                                         self.until()], 4),
            ("toward top alone", [{"type": "goto", "page": "cards"},
                                  self.until(toward="top")], 2),
            ("toward top after a scan", [{"type": "goto", "page": "cards"},
                                         {"type": "scroll_capture", "name": "list"},
                                         self.until(toward="top")], None),
        ]
        for label, steps, step_no in cases:
            with self.subTest(case=label):
                result = ap.dry_run(self.job(steps))
                self.assertTrue(result["valid"], result["problems"])
                warnings = [w for w in result["warnings"]
                            if "nothing proves it starts at" in w["text"]]
                if step_no is None:
                    self.assertEqual(warnings, [])
                else:
                    self.assertEqual([w["step"] for w in warnings], [step_no])
                    self.assertIn("so a miss is inconclusive",
                                  warnings[0]["text"])


class Api(ProbeTestCase):
    def setUp(self):
        super().setUp()
        from flask import Flask
        from web.agent_jobs_api import agent_jobs_bp
        app = Flask(__name__)
        app.register_blueprint(agent_jobs_bp)
        self.client = app.test_client()

    def post(self, payload):
        return self.client.post("/api/agent_jobs/probe", json=payload)

    def test_a_read_and_a_find_answer_with_ok(self):
        answer = self.post({"op": "read", "capture": f"{JOB}/tooltip",
                            "rect": [30, 170, 880, 410]})
        self.assertEqual(answer.status_code, 200)
        body = answer.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["op"], "read")
        self.assertEqual(body["read"]["text"], TOOLTIP_TEXT)
        self.assertEqual(decode_crop(body["crop_png"]).shape[:2], (240, 850))
        answer = self.post({"op": "find", "capture": f"{JOB}/cards",
                            "rect": [50, 700, 220, 745]})
        self.assertEqual(answer.status_code, 200)
        body = answer.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["op"], "find")
        self.assertGreater(body["margin"], 0.5)
        self.assertEqual(body["unique_margin"], 0.05)

    def test_unknown_and_crop_answer_with_ok_without_game_contact(self):
        patches = [
            mock.patch("features.workflows.take_lock",
                       side_effect=AssertionError("took the action lock")),
            mock.patch("features.workflows.queue_run",
                       side_effect=AssertionError("queued a run")),
            mock.patch("core.adb_helper.adb",
                       side_effect=AssertionError("called adb")),
            mock.patch("core.adb_helper.get_active_device",
                       side_effect=AssertionError("asked for the device")),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        answer = self.post({"op": "crop", "capture": f"{JOB}/cards",
                            "rect": [90, 810, 144, 860]})
        self.assertEqual(answer.status_code, 200)
        body = answer.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["op"], "crop")
        self.assertEqual(body["rect"], [90, 810, 144, 860])
        self.assertEqual(decode_crop(body["crop_png"]).shape[:2], (50, 54))
        answer = self.post({
            "op": "unknown", "capture": f"{JOB}/cards",
            "grid": {**ARCH_GRID, "count": 1},
            "templates": [{"name": "dirt1", "png": body["crop_png"]}],
        })
        self.assertEqual(answer.status_code, 200)
        body = answer.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["op"], "unknown")
        self.assertEqual(len(body["cells"]), 1)
        self.assertEqual(body["cells"][0]["best"]["name"], "dirt1")
        self.assertGreater(body["cells"][0]["best"]["score"], 0.95)

    def test_dry_run_answers_ok_for_valid_and_invalid_jobs(self):
        answer = self.post({"op": "dry_run", "job": {
            "by": "test", "why": "dry run", "steps": [
                {"type": "goto", "page": "cards"},
                {"type": "tap", "why": "a card tile",
                 "anchor": {"capture": f"{JOB}/cards", "rect": [80, 923, 153, 1029]}}]}})
        self.assertEqual(answer.status_code, 200)
        body = answer.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["op"], "dry_run")
        self.assertFalse(body["valid"])
        self.assertEqual(body["problems"][0]["step"], 2)
        self.assertIn("covered or not unique", body["problems"][0]["text"])
        answer = self.post({"op": "dry_run", "job": {
            "by": "test", "why": "dry run", "steps": [
                {"type": "goto", "page": "cards"},
                {"type": "tap", "why": "the section label",
                 "anchor": {"capture": f"{JOB}/cards", "rect": [50, 708, 218, 736]}}]}})
        self.assertEqual(answer.status_code, 200)
        body = answer.get_json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["valid"])
        self.assertEqual(body["problems"], [])

    def test_dry_run_validation_error_is_200_and_writes_nothing(self):
        before = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        before_jobs = dict(aj._jobs)
        with mock.patch("features.workflows.queue_run",
                        side_effect=AssertionError("queued a run")), \
                mock.patch("features.workflows.take_lock",
                           side_effect=AssertionError("took the action lock")):
            answer = self.post({"op": "dry_run", "job": {
                "by": "test", "why": "bad step", "steps": [
                    {"type": "goto", "page": "cards"},
                    {"type": "capture", "rect": [1, 2, 3]}]}})
        self.assertEqual(answer.status_code, 200)
        body = answer.get_json()
        self.assertTrue(body["ok"])
        self.assertFalse(body["valid"])
        self.assertEqual(body["problems"][0]["step"], 2)
        self.assertIn("steps[1].rect", body["problems"][0]["text"])
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.folder.iterdir()})
        self.assertEqual(aj._jobs, before_jobs)

    def test_bad_requests_are_400_and_unknown_captures_are_404(self):
        good = {"op": "read", "capture": f"{JOB}/tooltip", "rect": [30, 170, 880, 410]}
        bad = [
            [],
            {**good, "extra": 1},
            {"op": "what", "capture": f"{JOB}/tooltip", "rect": [30, 170, 880, 410]},
            {**good, "op": ["read"]},
            {**good, "op": {"read": 1}},
            {"capture": f"{JOB}/tooltip", "rect": [30, 170, 880, 410]},
            {"op": "read", "capture": f"{JOB}/tooltip", "rect": [0, 0, 900, 400]},
            {"op": "read", "capture": f"{JOB}/tooltip", "rect": [30, 170, 880, 410],
             "font": "medium"},
            {"op": "read", "capture": "../../etc/passwd", "rect": [30, 170, 880, 410]},
            {"op": "find", "capture": f"{JOB}/cards", "rect": [10, 10, 500, 100]},
            {"op": "find", "capture": f"{JOB}/cards", "rect": [50, 700, 220, 745],
             "font": "auto"},
            {"op": "read", "capture": f"{JOB}/tooltip", "rect": [30, 170, 880, 410],
             "grid": dict(ARCH_GRID)},
            {"op": "crop", "capture": f"{JOB}/tooltip", "rect": [30, 170, 880, 410],
             "font": "auto"},
            {"op": "unknown", "capture": f"{JOB}/cards", "rect": [80, 798, 153, 904],
             "grid": dict(ARCH_GRID), "templates": []},
            {"op": "unknown", "capture": f"{JOB}/cards", "grid": dict(ARCH_GRID),
             "templates": [], "out": "x"},
            {"op": "unknown", "capture": f"{JOB}/cards", "grid": dict(ARCH_GRID)},
            {"op": "dry_run"},
            {"op": "dry_run", "job": []},
            {"op": "dry_run", "job": {"by": "t", "why": "w",
                                      "steps": [{"type": "goto", "page": "cards"}]},
             "capture": f"{JOB}/cards"},
        ]
        for payload in bad:
            answer = self.post(payload)
            self.assertEqual(answer.status_code, 400, payload)
            body = answer.get_json()
            self.assertFalse(body["ok"])
            self.assertTrue(body["error"])
        for capture in (f"{JOB}/nope", "1226-0000-xxx/cards", f"{JOB}/result.json"):
            answer = self.post({"op": "read", "capture": capture,
                                "rect": [30, 170, 880, 410]})
            self.assertEqual(answer.status_code, 404, capture)
            self.assertFalse(answer.get_json()["ok"])

    def test_an_oversized_body_is_400_before_json_is_parsed(self):
        answer = self.client.post("/api/agent_jobs/probe",
                                  data=b"x" * (4 * 1024 * 1024 + 1),
                                  content_type="application/json")
        self.assertEqual(answer.status_code, 400)
        body = answer.get_json()
        self.assertFalse(body["ok"])
        self.assertIn("4 MB", body["error"])

    def stream(self, size, **environ):
        """POST valid JSON of `size` bytes as the server passes a chunked body on: it ends by itself."""
        head, tail = b'{"op": "nope", "x": "', b'"}'
        data = head + b"A" * (size - len(head) - len(tail)) + tail
        self.assertEqual(len(data), size)
        return self.client.open("/api/agent_jobs/probe", method="POST", input_stream=io.BytesIO(data),
                                content_type="application/json",
                                environ_overrides={"wsgi.input_terminated": True, **environ})

    def test_the_body_limit_counts_bytes_not_headers(self):
        limit = 4 * 1024 * 1024
        for headers in ({"HTTP_TRANSFER_ENCODING": "chunked"},                          # no length at all
                        {"HTTP_TRANSFER_ENCODING": "Chunked", "CONTENT_LENGTH": "10"}):  # a wrong one
            answer = self.stream(limit + 1, **headers)
            self.assertEqual(answer.status_code, 400, headers)
            self.assertIn("4 MB", answer.get_json()["error"], headers)

    def test_a_chunked_body_at_the_limit_is_read(self):
        answer = self.stream(4 * 1024 * 1024, HTTP_TRANSFER_ENCODING="chunked")
        self.assertIn("op: expected", answer.get_json()["error"])

    def test_a_body_that_is_not_declared_as_json_is_refused(self):
        answer = self.client.post("/api/agent_jobs/probe", data=b'{"op": "read"}', content_type="text/plain")
        self.assertEqual(answer.status_code, 400)
        self.assertIn("JSON object", answer.get_json()["error"])

    def test_a_failure_inside_probe_is_a_500_with_the_shape(self):
        with mock.patch.object(ap, "read", side_effect=RuntimeError("boom")):
            answer = self.post({"op": "read", "capture": f"{JOB}/tooltip",
                                "rect": [30, 170, 880, 410]})
        self.assertEqual(answer.status_code, 500)
        body = answer.get_json()
        self.assertFalse(body["ok"])
        self.assertIn("RuntimeError: boom", body["error"])

    def test_a_busy_probe_is_a_503(self):
        ap._lock.acquire()
        try:
            with mock.patch.object(ap, "LOCK_WAIT_S", 0.01):
                answers = [
                    self.post({"op": "read", "capture": f"{JOB}/tooltip",
                               "rect": [30, 170, 880, 410]}),
                    self.post({"op": "dry_run", "job": {
                        "by": "test", "why": "busy",
                        "steps": [{"type": "goto", "page": "archaeology"}]}}),
                ]
        finally:
            ap._lock.release()
        for answer in answers:
            self.assertEqual(answer.status_code, 503)
            body = answer.get_json()
            self.assertFalse(body["ok"])
            self.assertIn("probe", body["error"])


class Cli(unittest.TestCase):
    """tools/agent_job.py probe against a fake bot: exit codes, crop, glyphs."""

    @classmethod
    def setUpClass(cls):
        import http.server
        import threading

        cls.answers = {}
        cls.seen = []
        cls.bodies = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def respond(self):
                cls.seen.append((self.command, self.path))
                length = int(self.headers.get("Content-Length") or 0)
                cls.bodies.append(self.rfile.read(length) if length else b"")
                for prefix, (status, body) in cls.answers.items():
                    if self.path.startswith(prefix):
                        break
                else:
                    status, body = 404, {"error": "not found"}
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = respond

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def serve(self, answers):
        type(self).answers = answers
        type(self).seen = []
        type(self).bodies = []

    def probe_answer(self, op="read", crop=b"\x89PNG\r\n\x1a\ncrop", rect=None,
                     cells=None, capture="tooltip", file="02_tooltip.png"):
        rect = rect or [30, 170, 880, 410]
        body = {"ok": True, "op": op, "capture": capture, "file": file,
                "rect": rect, "crop_png": base64.b64encode(crop).decode("ascii")}
        if op == "read":
            body["read"] = {
                "text": "A?B", "worst_score": 0.5, "unknown": 1, "snapped": True,
                "rect": rect, "lines": [{
                    "text": "A?B", "font": "large", "worst_score": 0.5,
                    "box": [1, 2, 3, 4], "glyphs": [
                        {"x": 1, "char": "A", "score": 0.9, "best": "A", "second": "B",
                         "second_score": 0.89, "margin": 0.01},
                        {"x": 2, "char": "?", "score": 0.5, "best": "A", "second": "B",
                         "second_score": 0.2, "margin": 0.3},
                        {"x": 3, "char": "B", "score": 0.9, "best": "B", "second": "8",
                         "second_score": 0.4, "margin": 0.5},
                    ]}]}
        elif op == "find":
            body["best"] = {"x": 50, "y": 700, "w": 170, "h": 45, "cx": 135, "cy": 722,
                            "score": 1.0}
            body["second"] = {"x": 589, "y": 110, "w": 170, "h": 45, "cx": 674,
                              "cy": 132, "score": 0.394}
            body["margin"] = 0.606
            body["unique_margin"] = 0.05
        elif op == "unknown":
            body["cells"] = cells or []
        return body

    def checkout(self, branch="feat/test", name="repo", git="dir"):
        root = Path(self.tmp.name) / name
        (root / "images").mkdir(parents=True)
        (root / "tools").mkdir()
        (root / "tools" / "agent_job.py").write_text("")
        if git == "dir":
            (root / ".git").mkdir()
            (root / ".git" / "HEAD").write_text(f"ref: refs/heads/{branch}\n")
        elif git == "file":
            gitdir = Path(self.tmp.name) / f"{name}-gitdir" / "worktrees" / "wt"
            gitdir.mkdir(parents=True)
            (gitdir / "HEAD").write_text(f"ref: refs/heads/{branch}\n")
            (root / ".git").write_text(f"gitdir: {gitdir}\n")
        return root

    def run_cli(self, *argv):
        import io as _io
        import importlib.util
        from contextlib import redirect_stdout, redirect_stderr
        spec = importlib.util.spec_from_file_location(
            "agent_job_cli", Path(__file__).resolve().parent.parent / "tools" / "agent_job.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        out, err = _io.StringIO(), _io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--url", self.url, "--timeout", "0", *argv])
        return code, out.getvalue(), err.getvalue()

    def test_read_exits_zero_writes_the_crop_and_filters_glyphs(self):
        crop = b"\x89PNG\r\n\x1a\nfake-crop"
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer("read", crop))})
        out = Path(self.tmp.name) / "out" / "crop.png"
        code, stdout, err = self.run_cli("probe", "1226-0715-pro/02_tooltip.png",
                                         "--read", "30,170,880,410", "--out", str(out))
        self.assertEqual(code, 0, err)
        self.assertEqual(out.read_bytes(), crop)
        got = json.loads(stdout)
        self.assertNotIn("crop_png", got)
        self.assertNotIn("ok", got)
        self.assertEqual(got["crop"], str(out))
        self.assertEqual(got["op"], "read")
        self.assertEqual(got["file"], "02_tooltip.png")
        line = got["read"]["lines"][0]
        for key in ("text", "font", "worst_score", "box", "glyphs"):
            self.assertIn(key, line)
        self.assertEqual([g["char"] for g in line["glyphs"]], ["A", "?"])
        sent = json.loads(type(self).bodies[-1].decode())
        self.assertEqual(sent, {"op": "read",
                                "capture": "1226-0715-pro/02_tooltip.png",
                                "rect": [30, 170, 880, 410], "font": "auto"})

    def test_glyphs_keeps_every_glyph_and_font_is_sent(self):
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer("read"))})
        out = Path(self.tmp.name) / "crop.png"
        code, stdout, err = self.run_cli("probe", "1226-0715-pro/tooltip",
                                         "--read", "30,170,880,410", "--font", "large",
                                         "--out", str(out), "--glyphs")
        self.assertEqual(code, 0, err)
        got = json.loads(stdout)
        self.assertEqual([g["char"] for g in got["read"]["lines"][0]["glyphs"]],
                         ["A", "?", "B"])
        sent = json.loads(type(self).bodies[-1].decode())
        self.assertEqual(sent["font"], "large")

    def test_find_prints_the_scores_and_never_sends_a_font(self):
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer(
            "find", rect=[50, 700, 220, 745]))})
        out = Path(self.tmp.name) / "find.png"
        code, stdout, err = self.run_cli("probe", "1226-0715-pro/01_cards.png",
                                         "--find", "50,700,220,745", "--out", str(out))
        self.assertEqual(code, 0, err)
        got = json.loads(stdout)
        self.assertEqual(got["op"], "find")
        self.assertEqual(got["best"]["score"], 1.0)
        self.assertEqual(got["margin"], 0.606)
        self.assertEqual(got["unique_margin"], 0.05)
        self.assertEqual(got["crop"], str(out))
        self.assertTrue(out.is_file())
        sent = json.loads(type(self).bodies[-1].decode())
        self.assertEqual(sent, {"op": "find",
                                "capture": "1226-0715-pro/01_cards.png",
                                "rect": [50, 700, 220, 745]})
        self.assertNotIn("font", sent)

    def test_the_default_crop_goes_to_a_new_private_folder(self):
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer("read"))})
        with mock.patch("tempfile.gettempdir", return_value=self.tmp.name):
            code, stdout, err = self.run_cli("probe", "1226-0715-pro/02_tooltip.png",
                                             "--read", "30,170,880,410")
        self.assertEqual(code, 0, err)
        got = json.loads(stdout)
        crop = Path(got["crop"])
        self.assertEqual(crop.name, "1226-0715-pro_02_tooltip_30-170-880-410.png")
        self.assertEqual(crop.parent.parent, Path(self.tmp.name))
        self.assertTrue(crop.is_file())
        if os.name == "posix":
            self.assertEqual(crop.parent.stat().st_mode & 0o077, 0)
        with mock.patch("tempfile.gettempdir", return_value=self.tmp.name):
            _code, stdout, _err = self.run_cli("probe", "1226-0715-pro/02_tooltip.png",
                                               "--read", "30,170,880,410")
        self.assertNotEqual(Path(json.loads(stdout)["crop"]).parent, crop.parent)

    def test_a_malformed_rect_in_the_answer_does_not_break_the_crop_name(self):
        for bad in ([1, 2], "x", [1.5, 2, 3, 4]):
            self.serve({"/api/agent_jobs/probe": (200, self.probe_answer("read", rect=bad))})
            with mock.patch("tempfile.gettempdir", return_value=self.tmp.name):
                code, stdout, err = self.run_cli("probe", "1226-0715-pro/02_tooltip.png",
                                                 "--read", "30,170,880,410")
            self.assertEqual(code, 0, err)
            self.assertTrue(json.loads(stdout)["crop"].endswith("_30-170-880-410.png"))

    def test_a_refused_probe_exits_two_and_writes_nothing(self):
        for status, body in (
                (400, {"ok": False, "error": "rect: at most 300000 px in area"}),
                (404, {"ok": False, "error": "job 'j' has no capture 'x'"})):
            self.serve({"/api/agent_jobs/probe": (status, body)})
            out = Path(self.tmp.name) / f"no-{status}.png"
            code, stdout, err = self.run_cli("probe", "j/x", "--read", "0,0,900,400",
                                             "--out", str(out))
            self.assertEqual(code, 2, body)
            self.assertEqual(stdout, "")
            self.assertIn(body["error"], err)
            self.assertFalse(out.exists())
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer())})
        out = Path(self.tmp.name) / "bad-rect.png"
        code, stdout, err = self.run_cli("probe", "j/x", "--read", "1,2,3",
                                         "--out", str(out))
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("expected X1,Y1,X2,Y2", err)
        self.assertEqual(type(self).bodies, [])
        self.assertFalse(out.exists())

    def test_an_old_bot_without_probe_exits_four_and_says_restart(self):
        for status in (404, 405):
            self.serve({"/api/agent_jobs/probe": (status, {"error": "not found"})})
            out = Path(self.tmp.name) / f"old-{status}.png"
            code, stdout, err = self.run_cli("probe", "j/x", "--read", "0,0,50,50",
                                             "--out", str(out))
            self.assertEqual(code, 4, status)
            self.assertEqual(stdout, "")
            self.assertIn("does not have `probe` yet", err)
            self.assertIn("restart", err)
            self.assertFalse(out.exists())

    def test_a_server_error_or_busy_exits_four(self):
        for status in (500, 503):
            self.serve({"/api/agent_jobs/probe": (status, {"ok": False,
                                                           "error": "boom or busy"})})
            out = Path(self.tmp.name) / f"err-{status}.png"
            code, stdout, err = self.run_cli("probe", "j/x", "--read", "0,0,50,50",
                                             "--out", str(out))
            self.assertEqual(code, 4, status)
            self.assertEqual(stdout, "")
            self.assertIn("answered with an error", err)
            self.assertIn("boom or busy", err)
            self.assertFalse(out.exists())

    def test_unknown_sends_the_png_folder_and_classifies_by_min_score(self):
        folder = Path(self.tmp.name) / "templates"
        folder.mkdir()
        raw_a = b"\x89PNG\r\n\x1a\nA"
        raw_b = b"\x89PNG\r\n\x1a\nB"
        (folder / "dirt1.png").write_bytes(raw_a)
        (folder / "epic1.png").write_bytes(raw_b)
        (folder / "notes.txt").write_text("not a template")
        cells = [
            {"index": 1, "row": 0, "col": 0, "rect": [80, 798, 153, 904],
             "best": {"name": "dirt1", "score": 0.98},
             "second": {"name": "epic1", "score": 0.8}},
            {"index": 2, "row": 0, "col": 1, "rect": [163, 798, 236, 904],
             "best": {"name": "epic1", "score": 0.94},
             "second": {"name": "dirt1", "score": 0.7}},
            {"index": 3, "row": 0, "col": 2, "rect": [247, 798, 320, 904],
             "best": None, "second": None},
        ]
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer(
            "unknown", cells=cells, capture="cards", file="01_cards.png"))})
        code, stdout, err = self.run_cli(
            "probe", "1226-0715-pro/01_cards.png",
            "--unknown", "80,798,820,1029:9x2", "--cell", "73x106",
            "--count", "15", "--against", str(folder))
        self.assertEqual(code, 0, err)
        got = json.loads(stdout)
        self.assertEqual(set(got), {"unknown", "known", "min_score"})
        self.assertEqual(got["min_score"], 0.95)
        self.assertEqual(got["known"],
                         [{"index": 1, "name": "dirt1", "score": 0.98}])
        self.assertEqual([cell["index"] for cell in got["unknown"]], [2, 3])
        self.assertEqual(got["unknown"][0]["rect"], [163, 798, 236, 904])
        self.assertEqual(got["unknown"][0]["second"]["name"], "dirt1")
        self.assertIsNone(got["unknown"][1]["best"])
        sent = json.loads(type(self).bodies[-1].decode())
        self.assertEqual(sent["op"], "unknown")
        self.assertEqual(sent["capture"], "1226-0715-pro/01_cards.png")
        self.assertEqual(sent["grid"], {"rect": [80, 798, 820, 1029], "cols": 9,
                                        "rows": 2, "cell": [73, 106], "count": 15})
        self.assertEqual([t["name"] for t in sent["templates"]], ["dirt1", "epic1"])
        for template, raw in zip(sent["templates"], (raw_a, raw_b)):
            self.assertEqual(base64.b64decode(template["png"]), raw)
        self.assertNotIn("font", sent)
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer(
            "unknown", cells=cells, capture="cards", file="01_cards.png"))})
        code, stdout, err = self.run_cli(
            "probe", "1226-0715-pro/01_cards.png",
            "--unknown", "80,798,820,1029:9x2", "--cell", "73x106",
            "--count", "15", "--against", str(folder), "--min-score", "0.9")
        self.assertEqual(code, 0, err)
        got = json.loads(stdout)
        self.assertEqual(got["min_score"], 0.9)
        self.assertEqual([cell["index"] for cell in got["known"]], [1, 2])
        self.assertEqual([cell["index"] for cell in got["unknown"]], [3])

    def test_unknown_refuses_a_missing_folder_and_accepts_an_empty_one(self):
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer("unknown"))})
        missing = Path(self.tmp.name) / "missing"
        code, stdout, err = self.run_cli(
            "probe", "j/cards", "--unknown", "80,798,820,1029:9x2",
            "--cell", "73x106", "--against", str(missing))
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("no folder", err)
        self.assertEqual(type(self).bodies, [])
        notdir = Path(self.tmp.name) / "notdir.png"
        notdir.write_bytes(b"\x89PNG\r\n\x1a\n")
        code, stdout, err = self.run_cli(
            "probe", "j/cards", "--unknown", "80,798,820,1029:9x2",
            "--cell", "73x106", "--against", str(notdir))
        self.assertEqual(code, 2)
        self.assertIn("no folder", err)
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        cells = [{"index": 1, "row": 0, "col": 0, "rect": [80, 798, 153, 904],
                  "best": None, "second": None}]
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer(
            "unknown", cells=cells, capture="cards", file="01_cards.png"))})
        code, stdout, err = self.run_cli(
            "probe", "j/cards", "--unknown", "80,798,820,1029:9x2",
            "--cell", "73x106", "--against", str(empty))
        self.assertEqual(code, 0, err)
        got = json.loads(stdout)
        self.assertEqual(got["known"], [])
        self.assertEqual(len(got["unknown"]), 1)
        sent = json.loads(type(self).bodies[-1].decode())
        self.assertEqual(sent["templates"], [])

    def test_probe_options_must_belong_to_the_chosen_mode(self):
        folder = Path(self.tmp.name) / "templates"
        folder.mkdir()
        cases = [
            (("probe", "j/x", "--unknown", "80,798,820,1029:9x2", "--cell", "73x106",
              "--against", str(folder), "--font", "auto"), "--font"),
            (("probe", "j/x", "--find", "50,700,220,745", "--font", "auto"), "--font"),
            (("probe", "j/x", "--find", "50,700,220,745", "--glyphs"), "--glyphs"),
            (("probe", "j/x", "--unknown", "80,798,820,1029:9x2", "--cell", "73x106",
              "--against", str(folder), "--as", "cards/leg2"), "--as"),
            (("probe", "j/x", "--unknown", "80,798,820,1029:9x2", "--cell", "73x106",
              "--against", str(folder), "--out", str(folder / "x.png")), "--out"),
            (("probe", "j/x", "--cut", "50,700,220,745", "--as", "cards/leg2",
              "--cell", "16x16"), "--cell"),
            (("probe", "j/x", "--cut", "50,700,220,745", "--as", "cards/leg2",
              "--glyphs"), "--glyphs"),
            (("probe", "j/x", "--read", "30,170,880,410", "--force"), "--force"),
            (("probe", "j/x", "--read", "30,170,880,410", "--against", str(folder)),
             "--against"),
            (("probe", "j/x", "--unknown", "80,798,820,1029:9x2",
              "--cell", "73x106"), "--against"),
            (("probe", "j/x", "--unknown", "80,798,820,1029:9x2",
              "--against", str(folder)), "--cell"),
            (("probe", "j/x", "--unknown", "80,798,820,1029:9x2.5",
              "--cell", "73x106", "--against", str(folder)),
             "expected X1,Y1,X2,Y2:COLSxROWS"),
            (("probe", "j/x", "--unknown", "80,798,820,1029:9x2",
              "--cell", "73", "--against", str(folder)), "expected WxH"),
            (("probe", "j/x", "--unknown", "80,798,820,1029:9x2",
              "--cell", "73x106", "--against", str(folder), "--min-score", "1.5"),
             "--min-score"),
            (("probe", "j/x", "--cut", "50,700,220,745", "--force"), "--as"),
        ]
        for argv, needle in cases:
            self.serve({"/api/agent_jobs/probe": (200, self.probe_answer())})
            code, stdout, err = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertEqual(stdout, "", argv)
            self.assertIn(needle, err, argv)
            self.assertEqual(type(self).bodies, [], argv)
        self.serve({})
        with self.assertRaises(SystemExit) as ctx:
            self.run_cli("probe", "j/x", "--read", "30,170,880,410",
                         "--cut", "50,700,220,745", "--as", "cards/leg2")
        self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(type(self).bodies, [])

    def test_cut_writes_the_png_then_its_provenance_line(self):
        root = self.checkout(name="repo-cut")
        crop = b"\x89PNG\r\n\x1a\ncut-one"
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer(
            "crop", crop, rect=[80, 798, 153, 904], capture="cards",
            file="01_cards.png"))})
        with chdir(root):
            code, stdout, err = self.run_cli(
                "probe", "1226-0715-pro/01_cards.png", "--cut", "80,798,153,904",
                "--as", "cards/leg2")
        self.assertEqual(code, 0, err)
        target = root / "images" / "cards" / "leg2.png"
        self.assertEqual(target.read_bytes(), crop)
        got = json.loads(stdout)
        self.assertEqual(got["op"], "crop")
        self.assertEqual(Path(got["written"]), target.resolve())
        self.assertEqual(Path(got["provenance"]), (root / "images" / "cards" / "provenance.tsv").resolve())
        lines = (target.parent / "provenance.tsv").read_text().splitlines()
        self.assertEqual(lines[0], "file\tjob\tcapture\trect\tcut_on")
        self.assertEqual(len(lines), 2)
        columns = lines[1].split("\t")
        self.assertEqual(columns, ["leg2.png", "1226-0715-pro", "01_cards.png",
                                   "80,798,153,904", time.strftime("%Y-%m-%d")])
        sent = json.loads(type(self).bodies[-1].decode())
        self.assertEqual(sent, {"op": "crop", "capture": "1226-0715-pro/01_cards.png",
                                "rect": [80, 798, 153, 904]})

    def test_cut_refuses_an_existing_file_and_force_replaces_its_line(self):
        root = self.checkout(name="repo-force")
        visible = root / "images" / "cards"
        visible.mkdir()
        (visible / "leg2.png").write_bytes(b"old")
        provenance = visible / "provenance.tsv"
        provenance.write_text(
            "file\tjob\tcapture\trect\tcut_on\n"
            "leg2.png\told1-0000-aaa\told\t1,2,3,4\t2026-01-01\n"
            "other.png\told1-0000-bbb\tother\t5,6,7,8\t2026-01-02\n")
        before = provenance.read_text()
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer(
            "crop", b"\x89PNG\r\n\x1a\nnew", rect=[90, 800, 100, 810],
            capture="cards", file="01_cards.png"))})
        with chdir(root):
            code, stdout, err = self.run_cli(
                "probe", "1226-0715-pro/01_cards.png", "--cut", "90,800,100,810",
                "--as", "cards/leg2")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("already exists", err)
        self.assertEqual(type(self).bodies, [])
        self.assertEqual((visible / "leg2.png").read_bytes(), b"old")
        self.assertEqual(provenance.read_text(), before)
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer(
            "crop", b"\x89PNG\r\n\x1a\nforced", rect=[90, 800, 100, 810],
            capture="cards", file="01_cards.png"))})
        with chdir(root):
            code, stdout, err = self.run_cli(
                "probe", "1226-0715-pro/01_cards.png", "--cut", "90,800,100,810",
                "--as", "cards/leg2", "--force")
        self.assertEqual(code, 0, err)
        self.assertEqual((visible / "leg2.png").read_bytes(),
                         b"\x89PNG\r\n\x1a\nforced")
        lines = provenance.read_text().splitlines()
        self.assertEqual(lines[0], "file\tjob\tcapture\trect\tcut_on")
        self.assertEqual(
            [line for line in lines if line.startswith("leg2.png\t")],
            [f"leg2.png\t1226-0715-pro\t01_cards.png\t90,800,100,810\t"
             f"{time.strftime('%Y-%m-%d')}"])
        self.assertIn("other.png\told1-0000-bbb\tother\t5,6,7,8\t2026-01-02",
                      lines)

    def test_cut_does_not_replace_a_file_created_after_the_check(self):
        root = self.checkout(name="repo-race")
        target = root / "images" / "cards" / "leg2.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"other agent")
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer("crop"))})
        real = Path.exists
        with chdir(root), mock.patch.object(          # the first check still sees no file
                Path, "exists", lambda path, **kw: path.name != "leg2.png" and real(path, **kw)):
            code, stdout, err = self.run_cli(
                "probe", "j/cards", "--cut", "80,798,153,904", "--as", "cards/leg2")
        self.assertEqual((code, stdout), (2, ""))
        self.assertIn("created meanwhile", err)
        self.assertEqual(target.read_bytes(), b"other agent")

    def test_cut_refuses_what_unknown_could_not_use(self):
        root = self.checkout(name="repo-unusable")
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer("crop"))})
        with chdir(root):
            for rect in ("30,170,880,410", "10,100,60,561"):        # too wide, one px too tall
                code, stdout, err = self.run_cli("probe", "j/cards", "--cut", rect, "--as", "cards/big")
                self.assertEqual((code, stdout), (2, ""), rect)
                self.assertIn("at most 460 px", err)
            self.assertEqual(type(self).bodies, [])
            code, _out, err = self.run_cli("probe", "j/cards", "--cut", "10,100,470,560", "--as", "cards/max")
            self.assertEqual(code, 0, err)
            self.serve({"/api/agent_jobs/probe": (200, {**self.probe_answer("crop"), "flat": True})})
            code, stdout, err = self.run_cli("probe", "j/cards", "--cut", "80,798,153,904", "--as", "cards/flat")
        self.assertEqual((code, stdout), (2, ""))
        self.assertIn("one flat colour", err)
        self.assertEqual([p.name for p in (root / "images").rglob("*.png")], ["max.png"])

    def test_cut_refuses_path_games_without_contacting_the_bot(self):
        root = self.checkout(name="repo-names")
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer("crop"))})
        names = ("../evil", "/abs", "cards//x", "cards/", "bad name",
                 "bad.name", "cards/../evil", "", "cards/com1", "NUL/leg2")
        for name in names:
            code, stdout, err = self.run_cli(
                "probe", "j/cards", "--cut", "80,798,153,904", "--as", name)
            self.assertEqual(code, 2, name)
            self.assertEqual(stdout, "", name)
            self.assertIn("--as", err, name)
            self.assertEqual(type(self).bodies, [], name)
        with chdir(root):
            for name in names:
                code, stdout, err = self.run_cli(
                    "probe", "j/cards", "--cut", "80,798,153,904", "--as", name)
                self.assertEqual(code, 2, name)
                self.assertEqual(type(self).bodies, [], name)
        self.assertEqual(list((root / "images").rglob("*.png")), [])
        self.assertEqual(list(root.rglob("provenance.tsv")), [])
        self.assertFalse((Path(self.tmp.name) / "evil.png").exists())

    def test_cut_outside_a_checkout_is_refused_without_writing(self):
        outside = Path(self.tmp.name) / "elsewhere"
        outside.mkdir()
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer("crop"))})
        with chdir(outside):
            code, stdout, err = self.run_cli(
                "probe", "j/cards", "--cut", "80,798,153,904", "--as", "cards/leg2")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("no checkout", err)
        self.assertEqual(type(self).bodies, [])
        self.assertEqual(list(outside.iterdir()), [])

    def test_cut_refuses_runtime_from_a_git_folder_and_a_worktree_file(self):
        for kind in ("dir", "file"):
            root = self.checkout(branch="runtime", name=f"repo-{kind}", git=kind)
            self.serve({"/api/agent_jobs/probe": (200, self.probe_answer("crop"))})
            with chdir(root):
                code, stdout, err = self.run_cli(
                    "probe", "j/cards", "--cut", "80,798,153,904", "--as", "cards/leg2")
            self.assertEqual(code, 2, kind)
            self.assertEqual(stdout, "", kind)
            self.assertIn("runtime", err, kind)
            self.assertIn("worktree", err, kind)
            self.assertEqual(type(self).bodies, [], kind)
            self.assertEqual(list((root / "images").iterdir()), [], kind)
            self.assertEqual(list(root.rglob("provenance.tsv")), [], kind)

    def test_a_worktree_git_file_on_a_feature_branch_is_allowed(self):
        root = self.checkout(branch="feat/test", name="repo-worktree", git="file")
        crop = b"\x89PNG\r\n\x1a\nworktree"
        self.serve({"/api/agent_jobs/probe": (200, self.probe_answer(
            "crop", crop, rect=[80, 798, 153, 904], capture="cards",
            file="01_cards.png"))})
        with chdir(root):
            code, stdout, err = self.run_cli(
                "probe", "1226-0715-pro/01_cards.png", "--cut", "80,798,153,904",
                "--as", "cards/leg2")
        self.assertEqual(code, 0, err)
        self.assertEqual((root / "images" / "cards" / "leg2.png").read_bytes(), crop)

    def test_cut_writes_nothing_when_the_bot_refuses_the_crop(self):
        root = self.checkout(name="repo-refused")
        self.serve({"/api/agent_jobs/probe": (400, {"ok": False,
                                                    "error": "rect: at least 8x8 px"})})
        with chdir(root):
            code, stdout, err = self.run_cli(
                "probe", "j/cards", "--cut", "80,798,153,904", "--as", "cards/leg2")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("at least 8x8", err)
        self.assertEqual(list((root / "images").iterdir()), [])
        self.assertEqual(list(root.rglob("provenance.tsv")), [])


if __name__ == "__main__":
    unittest.main()
