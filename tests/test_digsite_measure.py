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

    def test_a_rise_is_never_counted_as_stamina_gained(self):
        """digsite_3red reads 265/930 and digsite_4red 435/730: whatever the
        rise is, it must not offset what was spent. 435 is well under 90% of
        730 and the stage did not go backwards, so it is booked as a mid-dig
        gain rather than a dig restarting - the distinction measured on
        2026-12-26, where 31 of 37 rises were gains of +6 or +7."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = recording(Path(tmp) / "r", [("digsite_3red", 0.0), ("digsite_4red", 1.0)])
            out = dm.summarise(dm.rows(folder))
        self.assertEqual(out["spent"], 0)
        self.assertEqual(out["gains"], 1)
        self.assertEqual(out["restarts"], 0)
        self.assertEqual(out["gained"], 170)

    def test_a_refill_to_full_is_a_restart_not_a_gain(self):
        spec = [(0.0, 100, set()), (1.0, 98, set()), (2.0, 900, set()), (3.0, 898, set())]
        out = dm.summarise(rows_from(spec))          # stamina_max is 900 here
        self.assertEqual(out["restarts"], 1)
        self.assertEqual(out["gains"], 0)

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


def rows_from(spec):
    """Hand-built rows (t, stamina, cells) in the shape dm.rows returns, so the
    arithmetic can be pinned without a frame that happens to read that way."""
    return [{"file": f"{i:04d}.png", "t": t, "wall": 1000.0 + t, "digsite": True,
             "cells": set(cells), "stage": 1, "stamina": stamina, "stamina_max": 900}
            for i, (t, stamina, cells) in enumerate(spec)]


class RateTests(unittest.TestCase):
    """The free-hit premise is what is under test, so it must not also be an
    assumption of the reading (automator, 2026-12-26)."""

    def test_an_equal_rate_reports_free_taps_and_no_tap_rate(self):
        # 1 stamina/s throughout; crosshairs vanish early, so t 0-10 counts as
        # tapping and t 20-30 as idle.
        spec = [(float(t), 100 - t, {0} if t % 2 else set()) for t in range(0, 11)]
        spec += [(float(t), 100 - t, {0}) for t in range(20, 31)]
        out = dm.summarise(rows_from(spec))
        self.assertEqual(out["while_tapping"]["per_second"],
                         out["while_idle"]["per_second"])
        self.assertTrue(out["taps_look_free"])
        self.assertEqual(out["extra_per_second_while_tapping"], 0.0)
        # The taps cost nothing, so stamina cannot show how fast they were.
        self.assertIsNone(out["tap_rate_from_stamina"])
        # The strict pass must agree: a window artefact cannot create a cost.
        self.assertEqual(out["strict"]["extra_per_second_while_tapping"], 0.0)

    def test_a_faster_rate_while_tapping_is_the_cost_of_the_taps(self):
        """3 stamina/s while crosshairs vanish against 1/s afterwards.

        The excess is asserted as a direction and an identity, not as exactly
        2.0: TAP_GAP_S keeps counting a few seconds as "tapping" after the last
        crosshair goes, which dilutes the measured excess. That smearing is the
        windowing's business (tested separately) and pinning a number here
        would pin the window's width into an unrelated test."""
        spec = [(float(t), 100 - 3 * t, {0} if t % 2 else set()) for t in range(0, 11)]
        spec += [(float(t), 70 - (t - 10), {0}) for t in range(11, 31)]
        out = dm.summarise(rows_from(spec))
        self.assertFalse(out["taps_look_free"])
        self.assertGreater(out["extra_per_second_while_tapping"], 0.5)
        # Non-zero, so the taps are paid for and their rate is the excess.
        self.assertEqual(out["tap_rate_from_stamina"],
                         out["extra_per_second_while_tapping"])

    def test_the_strict_pass_recovers_the_excess_the_window_dilutes(self):
        """The same 3/s-against-1/s data: TAP_GAP_S smears idle seconds into
        the tapping bucket and shrinks the excess, which biases towards "free".
        The strict pass counts only intervals a crosshair vanished in, so it
        reads the true 2/s. A disagreement between the two means the answer
        depends on the windowing."""
        spec = [(float(t), 100 - 3 * t, {0} if t % 2 else set()) for t in range(0, 11)]
        spec += [(float(t), 70 - (t - 10), {0}) for t in range(11, 31)]
        out = dm.summarise(rows_from(spec))
        self.assertEqual(out["strict"]["while_tapping"]["per_second"], 3.0)
        self.assertEqual(out["strict"]["while_idle"]["per_second"], 1.0)
        self.assertEqual(out["strict"]["extra_per_second_while_tapping"], 2.0)
        # The loose pass understates it, which is the bias worth knowing about.
        self.assertLess(out["extra_per_second_while_tapping"],
                        out["strict"]["extra_per_second_while_tapping"])
        self.assertGreater(out["strict"]["dropped"]["seconds"], 0)

    def test_an_interval_spanning_a_tap_window_is_dropped_not_called_idle(self):
        """A gap in readable frames (a tooltip, a frame off the Digsite) makes
        one long interval that starts inside a tap window and ends outside it.
        Judging it by its end alone put it in the strict idle baseline with
        tap-contaminated seconds in it, which shrinks the excess and so biases
        towards "free" (CodeRabbit, PR #201)."""
        # A crosshair goes at t=1, then nothing readable until t=5: the
        # interval 1 -> 5 overlaps the 3 s window but ends outside it.
        spec = [(0.0, 100, {0}), (1.0, 97, set()), (5.0, 85, set()),
                (6.0, 84, set()), (7.0, 83, set()), (8.0, 82, set())]
        out = dm.summarise(rows_from(spec))
        self.assertEqual(out["gone"], 1)
        self.assertEqual(out["strict"]["dropped"]["seconds"], 4.0)
        # The idle baseline keeps only the three clean seconds after t=5.
        self.assertEqual(out["strict"]["while_idle"]["seconds"], 3.0)
        self.assertEqual(out["strict"]["while_idle"]["per_second"], 1.0)


def protocol(tap_rate, idle_rate, blocks=3, block_s=30, start=900):
    """The owner's protocol: `block_s` tapping, `block_s` idle, `blocks` times,
    one frame a second. A crosshair vanishes every other second while tapping."""
    spec, stamina, t = [], start, 0
    for _ in range(blocks):
        for _ in range(block_s):
            spec.append((float(t), stamina, {0} if t % 2 else set()))
            stamina -= tap_rate
            t += 1
        for _ in range(block_s):
            spec.append((float(t), stamina, {0}))
            stamina -= idle_rate
            t += 1
    return spec


class StretchTests(unittest.TestCase):
    """Per-stretch readings, built before the recording because they cannot be
    reconstructed from a pooled total afterwards (stakeholder, 2026-12-26)."""

    def test_the_six_stretches_are_reported_with_their_own_stamina_readings(self):
        out = dm.summarise(rows_from(protocol(tap_rate=3, idle_rate=1)))
        kinds = [r["kind"] for r in out["stretches"]]
        self.assertEqual(kinds.count("while_tapping"), 3)
        self.assertEqual(kinds.count("while_idle"), 3)
        first = [r for r in out["stretches"] if r["kind"] == "while_tapping"][0]
        # The reading the automator asked for: stamina at each end, both clocks.
        self.assertEqual(first["stamina_start"], 900)
        self.assertIsNotNone(first["wall_start"])
        self.assertIsNotNone(first["wall_end"])
        self.assertEqual(first["stamina_start"] - first["stamina_end"],
                         first["stamina_spent"])

    def test_every_adjacent_pair_is_compared_not_one_per_block(self):
        """Six alternating stretches give five adjacent pairs. Pairing by
        index gave three and, on an irregular recording, compared stretches a
        minute apart (owner recording, 2026-12-26)."""
        out = dm.summarise(rows_from(protocol(tap_rate=3, idle_rate=1)))
        self.assertEqual(out["paired"]["count"], 5)
        for pair in out["paired"]["pairs"]:
            self.assertLess(pair["apart_s"], 60)
        self.assertTrue(out["paired"]["all_agree_on_sign"])
        self.assertGreater(out["paired"]["median_extra_per_second"], 0)

    def test_an_excluded_stretch_is_a_barrier_and_not_a_gap_to_close_over(self):
        """[tap, idle, gain, tap, idle] must give TWO pairs, not three.

        Filtering the gain out and then pairing neighbours in what is left
        manufactures an idle/tap comparison spanning the very interval that
        was excluded - the non-neighbour pairing bug in a new disguise
        (CodeRabbit, PR #213). The index-based pairing this replaced never
        invented a new pair, so closing over the gap would be a regression.
        """
        spec, stamina, t = [], 500, 0
        for block, rate in ((0, 3), (1, 1), (2, 3), (3, 1)):
            if block == 2:                       # a Flurry gain between them
                spec.append((float(t), stamina + 6, {0}))
                stamina += 6
                t += 1
            for _ in range(12):
                # A crosshair goes every other second while tapping, never
                # while idle, which is what marks the stretches.
                spec.append((float(t), stamina, {0} if (rate == 3 and t % 2) else set() if rate == 3 else {0}))
                stamina -= rate
                t += 1
        out = dm.summarise(rows_from(spec))
        self.assertEqual(out["gains"], 1)
        self.assertIn("gain", [r["kind"] for r in out["stretches"]])
        self.assertEqual(out["paired"]["count"], 2, out["paired"]["pairs"])
        for pair in out["paired"]["pairs"]:
            self.assertEqual(pair["extra_per_second"], 2.0)

    def test_free_taps_leave_every_pair_at_zero(self):
        out = dm.summarise(rows_from(protocol(tap_rate=1, idle_rate=1)))
        self.assertEqual(out["paired"]["count"], 5)
        for pair in out["paired"]["pairs"]:
            self.assertEqual(pair["extra_per_second"], 0.0)
        self.assertTrue(out["taps_look_free"])

    def test_a_restart_inside_the_recording_becomes_its_own_stretch(self):
        """It must not be folded into a tapping or idle stretch, where it would
        make that stretch's stamina_end exceed its stamina_start silently."""
        spec = [(0.0, 100, {0}), (1.0, 97, set()), (2.0, 900, set()),
                (3.0, 899, set()), (4.0, 898, set()), (5.0, 897, set())]
        out = dm.summarise(rows_from(spec))
        self.assertEqual(out["restarts"], 1)
        self.assertIn("restart", [r["kind"] for r in out["stretches"]])
        for row in out["stretches"]:
            if row["kind"] in ("while_tapping", "while_idle"):
                self.assertGreaterEqual(row["stamina_start"], row["stamina_end"])


if __name__ == "__main__":
    unittest.main()
