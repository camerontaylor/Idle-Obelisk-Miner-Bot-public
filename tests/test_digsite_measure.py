"""tools/digsite_measure.py on a recording built from the saved Digsite frames."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

import cv2  # noqa: E402

from tools import digsite_measure as dm  # noqa: E402

DATA = Path(__file__).resolve().parent / "data" / "archaeology"


def recording(folder, frames):
    """frames: (source png, t, stamina override or None)."""
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "frames.jsonl", "w") as index:
        for i, (src, t) in enumerate(frames):
            name = f"{i:04d}.png"
            shutil.copy(DATA / f"{src}.png", folder / name)
            index.write(json.dumps({"file": name, "t": t, "wall": 1000.0 + t}) + "\n")
    return folder


class MeasureTests(unittest.TestCase):
    def test_it_reads_every_frame_and_reports_first_and_last(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = recording(Path(tmp) / "r", [("digsite_4red", 0.0), ("digsite_4red", 1.0)])
            out = dm.summarise(dm.rows(folder))
        self.assertEqual(out["frames_on_digsite"], 2)
        self.assertEqual(out["first"]["stamina"], 435)
        self.assertEqual(out["first"]["stamina_max"], 730)
        self.assertEqual(out["first"]["wall"], 1000.0)
        self.assertEqual(out["last"]["wall"], 1001.0)
        self.assertEqual(out["elapsed_s"], 1.0)

    def test_a_dig_restart_is_not_counted_as_stamina_gained(self):
        """digsite_3red reads 265/930 and digsite_4red 435/730: the rise is a
        restart, not a refund, and must not offset what was spent."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = recording(Path(tmp) / "r", [("digsite_3red", 0.0), ("digsite_4red", 1.0)])
            out = dm.summarise(dm.rows(folder))
        self.assertEqual(out["restarts"], 1)
        self.assertEqual(out["spent"], 0)

    def test_frames_off_the_digsite_are_not_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = recording(Path(tmp) / "r", [("upgrades_top", 0.0), ("digsite_4red", 1.0)])
            rows = dm.rows(folder)
        self.assertFalse(rows[0]["digsite"])
        self.assertIsNone(rows[0]["stamina"])
        self.assertTrue(rows[1]["digsite"])

    def test_a_vanished_crosshair_marks_the_tapping_stretch(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = recording(Path(tmp) / "r",
                               [("digsite_4red", 0.0), ("digsite_1red_tooltip", 1.0)])
            out = dm.summarise(dm.rows(folder))
        self.assertEqual(out["gone"], 1)          # 4 crosshairs down to 1

    def test_too_few_readable_frames_says_so_instead_of_guessing(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = recording(Path(tmp) / "r", [("upgrades_top", 0.0)])
            out = dm.summarise(dm.rows(folder))
        self.assertIn("note", out)
        self.assertIsNone(out["taps_look_free"])


if __name__ == "__main__":
    unittest.main()
