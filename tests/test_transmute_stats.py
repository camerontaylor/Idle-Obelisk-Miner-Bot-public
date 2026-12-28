"""features/transmute_stats.py: what became of each Transmuter tap, on drawn
frames with the real icon, and the resource panel of a live frame."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from features import resource_panel, transmute_marks, transmute_stats as ts

DATA = Path(__file__).parent / "data"
FRAME_S = 1 / 60
ROCKS = [(200 + 120 * c, 300 + 160 * r) for r in range(3) for c in range(4)]


def icon():
    """The Transmuter's icon, cut from a live frame."""
    field = cv2.imread(str(DATA / "mark_detector" / "arena_transmuter.png"))
    x, y = transmute_marks.icon_points(field)[0]
    return field[y - 16:y + 17, x - 16:x + 17]


ICON = icon()


def frame(alive=True, marked=False, fill=0.5, pressed=False, selected=True):
    img = np.full((1600, 900, 3), (86, 135, 180), np.uint8)
    for x, y in ROCKS:
        img[y:y + 80, x:x + 80] = (90, 90, 200) if alive else (20, 20, 20)
        if alive and marked:
            img[y - 33:y, x:x + 33] = ICON
    img[1040, 92:148] = img[1048, 92:148] = 255
    img[1042:1048, 92:148] = 0
    img[1042:1048, 92:92 + round(56 * fill)] = (60, 200, 60)
    x1, y1, x2, y2 = ts.FIRE_ROI
    img[y1:y2, x1:x2] = (37, 28, 115) if pressed else (55, 43, 157)
    if selected:
        x, y = ts.TRANSMUTER_SLOT
        cv2.rectangle(img, (x - 38, y - 38), (x + 38, y + 38), (75, 196, 236), 5)
    return img


def play(steps, tracker=None):
    """steps: (number of frames, frame keywords) at 60 a second."""
    tracker = tracker or ts.Tracker()
    out, n = [], 0
    for count, kw in steps:
        img = frame(**kw)
        for _ in range(count):
            out += tracker.feed(100 + n * FRAME_S, img)
            n += 1
    return out


def of(records, kind):
    return [r for r in records if r["kind"] == kind]


SET = [(5, dict(alive=False)), (3, dict())]        # a refill, so that the tracker knows the set
AGAIN = [(20, dict(alive=False, fill=0.4)), (3, dict(fill=0.9))]


class TapTest(unittest.TestCase):
    def taps(self, *steps):
        return [(t["result"], t.get("early_ms")) for t in of(play(SET + list(steps) + AGAIN), "tap")]

    def test_marked(self):
        self.assertEqual(self.taps((1, dict(pressed=True)), (6, dict(pressed=True, marked=True))),
                         [("marked", None)])

    def test_empty_field_tells_how_early_the_tap_was(self):
        self.assertEqual(self.taps((20, dict(alive=False)), (3, dict(alive=False, pressed=True)),
                                   (1, dict(pressed=True))), [("empty", 50)])

    def test_missed_on_a_live_set(self):
        self.assertEqual(self.taps((8, dict(pressed=True)), (5, dict())), [("missed", None)])

    def test_a_second_tap_on_a_marked_set_is_not_a_miss(self):
        self.assertEqual(self.taps((3, dict(pressed=True, marked=True)), (3, dict(marked=True)),
                                   (8, dict(pressed=True, marked=True))), [("marked", None), ("again", None)])

    def test_the_last_marked_rock_of_a_set_counts_as_marked_already(self):
        """Floor 96: one tough vein rock outlives its set for seconds."""
        with mock.patch.object(ts.transmute_marks, "count_icons", return_value=1):
            self.assertEqual(self.taps((8, dict(pressed=True))), [("again", None)])

    def test_one_press_is_one_tap(self):
        self.assertEqual(len(self.taps((9, dict(pressed=True, marked=True)), (3, dict(marked=True)))), 1)

    def test_fire_with_another_bomb_selected_is_not_a_transmuter_tap(self):
        self.assertEqual(self.taps((2, dict(selected=False)), (8, dict(selected=False, pressed=True))), [])

    def test_a_gap_in_the_frames_drops_what_was_pending(self):
        tracker = ts.Tracker()
        play(SET + [(5, dict(pressed=True))], tracker)
        self.assertEqual(tracker.feed(200, frame()), [])
        self.assertEqual(tracker.taps, [])


class SetTest(unittest.TestCase):
    def test_times_and_the_auto_bomb(self):
        got = of(play(SET + [(3, dict(fill=1.0, marked=True)), (4, dict(fill=0.0, marked=True))] + AGAIN), "set")
        self.assertEqual(len(got), 1)               # AGAIN's refill closes SET; nothing is known of the one before
        self.assertTrue(got[-1]["bombed"])
        self.assertEqual(got[-1]["transmuter"], len(ROCKS))
        self.assertAlmostEqual(got[-1]["life"], 10 * FRAME_S, places=3)

    def test_a_set_back_on_the_landing_frame_was_not_hit(self):
        steps = [(5, dict(alive=False, fill=1.0)), (6, dict(fill=0.0))] + AGAIN
        self.assertFalse(of(play(steps), "set")[-1]["bombed"])

    def test_killed_by_the_landing_frame_counts_as_hit(self):
        steps = SET + [(3, dict(fill=1.0))] + [(20, dict(alive=False, fill=0.0)), (2, dict(fill=0.5))]
        self.assertTrue(of(play(steps), "set")[-1]["bombed"])


class BucketTest(unittest.TestCase):
    def test_panel_rows_of_a_live_frame(self):
        """The bare four-digit totals of 2026-12-28, with the Roman icons."""
        rows = resource_panel.read_panel(cv2.imread(str(DATA / "transmute_stats_panel.png")))
        self.assertEqual([(r.icon, r.total) for r in rows],
                         [("ore_roman_helmet", 49.21e9), ("ore_roman_shield", 41.41e9),
                          ("bar_roman_helmet", 112.8e12), ("bar_roman_shield", 99.84e12), ("vein_roman", 635663)])
        bucket = ts.Bucket()
        bucket.panel(rows)
        rows[2].total += 1e12
        rows[0].total -= 1e9          # sold: not a gain
        bucket.panel(rows)
        bucket.panel(rows[:2])
        rec = bucket.record()
        self.assertEqual((rec["panel_reads"], rec["panel_with_bars"], rec["bar_pickups"]), (3, 2, 1))
        self.assertEqual(rec["rise"], {"bar_roman_helmet": 1e12})

    def test_unlabelled_icons_are_not_read_as_no_bars(self):
        row = resource_panel.Row(0, 113, 700, None, False, 5.0, "? 5", "u32206", "unknown")
        bucket = ts.Bucket()
        bucket.panel([row])
        self.assertIn("bar rows unknown", ts.describe(ts.merge([bucket.record()])))

    def test_merge_adds_counts_and_weighs_medians(self):
        a = {"ts": 1, "floor": 84, "tag": "x", "seconds": 60, "sets": 1, "taps": 2, "marked": 1,
             "early_ms": {"30": 1}, "rise": {"bar": 1.0}, "refill_after_death_ms": 400, "refill_after_landing_ms": None}
        b = dict(a, sets=3, early_ms={"30": 2, "40": 1}, refill_after_death_ms=440)
        got = ts.merge([a, b])
        self.assertEqual((got["seconds"], got["taps"], got["marked"], got["refill_after_death_ms"]), (120, 4, 2, 430))
        self.assertEqual(dict(got["early_ms"]), {"30": 3, "40": 1})
        self.assertIsNone(got["refill_after_landing_ms"])
        self.assertIn("2 of 4 Transmuter taps marked rocks (50%)", ts.describe(got))


class FakeStream:
    error = None

    def __init__(self, frames):
        self.frames = list(frames)

    def next(self, after=0, timeout=0):
        if after < len(self.frames):
            return (after + 1, *self.frames[after])
        self.error = "the emulator ended the stream"
        return None


class CollectTest(unittest.TestCase):
    def frames(self, n, start=100.0):
        img = frame()
        return [(img, start + i * 0.1) for i in range(n)]

    def test_one_record_per_floor(self):
        seen, floor = [], iter([84] * 5 + [90] * 50)
        why = ts.collect(FakeStream(self.frames(60)), seen.append, lambda: True, lambda: (next(floor), "pulse"))
        self.assertEqual(why, "the emulator ended the stream")
        self.assertEqual([r["floor"] for r in seen], [84, 90])
        self.assertEqual(sum(r["frames"] for r in seen), 60)

    def test_frames_off_the_mine_do_not_count(self):
        seen = []
        ts.collect(FakeStream(self.frames(60)), seen.append, lambda: True, on_mine=lambda: False)
        self.assertEqual(seen, [])

    def test_append_and_rotate(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ts, "MAX_BYTES", 10):
            target = str(Path(tmp) / ts.FILE)
            ts.append({"ts": 1}, target)
            ts.append({"ts": 2}, target)
            ts.append({"ts": 3}, target)
            self.assertEqual(json.loads(Path(target).read_text().splitlines()[-1])["ts"], 3)
            self.assertTrue(Path(target + ".1").exists())


class SettingTest(unittest.TestCase):
    def test_off_by_default_and_live(self):
        from config import registry, settings
        self.assertEqual(registry.by_key("TRANSMUTE_STATS").default, "off")
        self.assertIn("TRANSMUTE_STATS", registry.LIVE_KEYS)
        with mock.patch.object(settings, "TRANSMUTE_STATS", "on", create=True):
            self.assertTrue(ts.enabled())
        with mock.patch.object(settings, "TRANSMUTE_STATS", "off", create=True):
            self.assertFalse(ts.enabled())


if __name__ == "__main__":
    unittest.main()
