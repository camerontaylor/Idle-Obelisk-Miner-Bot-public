"""tools/tick_recorder.py: per-tick classification of the resource panel
(inverted transmute hold tests, owner 2026-12-12)."""
import importlib.util
import json
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/data/tick_recorder"


def load_tool():
    spec = importlib.util.spec_from_file_location("tick_recorder", ROOT / "tools/tick_recorder.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fr(ts, ore=None, bar=None):
    rows = [{"i": i, "kind": "ore", "icon": k, "total": v} for i, (k, v) in enumerate((ore or {}).items())]
    rows += [{"i": 9 + i, "kind": "bar", "icon": k, "total": v} for i, (k, v) in enumerate((bar or {}).items())]
    return {"ts": ts, "rows": rows}


class SavedFramesTest(unittest.TestCase):
    """Live recording, floor 2, Veinmorpher on auto, 2026-12-12 14:02 (40 s)."""

    def test_floor2_ticks_follow_the_auto_period(self):
        tool = load_tool()
        frames = [json.loads(line) for line in open(DATA / "floor2_veinmorph_auto.jsonl")]
        tk = tool.ticks(frames)
        self.assertEqual(len(tk), 34)
        self.assertEqual(tk[0]["ref"], "ore_brown_rocks")       # the ore that updated most often
        gaps = [b["ts"] - a["ts"] for a, b in zip(tk[1:], tk[2:])]
        # two regimes, as recorded (cause not known yet): about one auto-fire
        # period (~1.16 s) for the first ten ticks, about half of it later
        early, late = sorted(gaps[:10]), sorted(gaps[10:])
        self.assertTrue(1.0 < early[len(early) // 2] < 1.3, early)
        self.assertTrue(0.5 < late[len(late) // 2] < 0.65, late)
        # no Transmuter on auto: no bar row at all, every tick is "transmuter missed"
        self.assertEqual({t["class"] for t in tk}, {"transmuter missed"})


class ClassifyTest(unittest.TestCase):
    def test_classes(self):
        tool = load_tool()
        frames = [fr(0.0, {"ore_a": 1000}, {"bar_a": 100}),
                  fr(1.2, {"ore_a": 2000}, {"bar_a": 150}),       # big ore + bars: both
                  fr(2.4, {"ore_a": 3000}, {"bar_a": 150}),       # big ore, no bars: transmuter missed
                  fr(3.6, {"ore_a": 3100}, {"bar_a": 200}),       # small ore + bars: plenty missed
                  fr(4.8, {"ore_a": 3150}, {"bar_a": 200}),       # small ore, no bars: both missed
                  fr(6.0, {"ore_a": 4150}, {"bar_a": 260})]       # both
        got = [t["class"] for t in tool.ticks(frames)]
        self.assertEqual(got, ["both", "transmuter missed", "plenty missed", "both missed", "both"])

    def test_two_ores_half_a_tick_apart_count_once(self):
        tool = load_tool()
        frames = [fr(0.0, {"a": 1000, "b": 1000}),
                  fr(0.6, {"a": 2000, "b": 1000}), fr(1.2, {"a": 2000, "b": 2000}),
                  fr(1.8, {"a": 3000, "b": 2000}), fr(2.4, {"a": 3000, "b": 3000})]
        tk = tool.ticks(frames)
        self.assertEqual(len(tk), 2)
        self.assertEqual({t["ref"] for t in tk}, {"a"})

    def test_bars_between_ticks_belong_to_the_next(self):
        tool = load_tool()
        frames = [fr(0.0, {"a": 1000}, {"x": 10}), fr(0.5, {"a": 1000}, {"x": 20}),
                  fr(1.2, {"a": 2000}, {"x": 20}), fr(2.4, {"a": 3000}, {"x": 20})]
        tk = tool.ticks(frames)
        self.assertEqual([t["bar_up"] for t in tk], [10, 0])

    def test_no_ore_no_ticks(self):
        self.assertEqual(load_tool().ticks([fr(0.0), fr(1.0)]), [])


class FrameRecordTest(unittest.TestCase):
    def test_reads_a_real_panel(self):
        tool = load_tool()
        band = cv2.imread(str(ROOT / "tests/data/resource_panel/flower_3rows.png"))
        img = np.zeros((1600, 900, 3), np.uint8)
        img[90:90 + band.shape[0], :band.shape[1]] = band
        rec = tool.frame_record(img, 123.0)
        self.assertEqual(rec["ts"], 123.0)
        self.assertEqual(len(rec["rows"]), 3)
        self.assertTrue(all(r["total"] for r in rec["rows"]))
        json.dumps(rec)                                          # one JSON line per frame

    def test_no_frame_no_rows(self):
        self.assertEqual(load_tool().frame_record(None, 1.0)["rows"], [])


if __name__ == "__main__":
    unittest.main()
