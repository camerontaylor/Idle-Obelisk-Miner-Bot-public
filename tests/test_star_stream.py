"""Star stream (features/star_stream.py): the rolling three-frame check finds
exactly what the burst check finds on the labelled sets, tracks a star across
sets (one tap, a retap only after RETAP_S), never taps in shadow mode, and
the shadow journal compares (tools/shadow_compare.py)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

import eval_catcher  # noqa: E402
import shadow_compare  # noqa: E402
import config.settings as s  # noqa: E402
from config import registry, validation  # noqa: E402
from features import catcher, star_stream  # noqa: E402

DT = 0.43
GOLD = tuple(int(c) for c in cv2.cvtColor(np.uint8([[[28, 200, 240]]]), cv2.COLOR_HSV2BGR)[0, 0])


def frame(stars=(), static=()):
    """Dark 900x1600 frame with gold discs (radius 32, ~3200 px: star-sized)."""
    img = np.full((1600, 900, 3), 40, np.uint8)
    for x, y in list(stars) + list(static):
        cv2.circle(img, (int(x), int(y)), 32, GOLD, -1)
    return img


def moving(i, start=(300.0, 400.0), v=(100.0, 40.0)):
    return start[0] + v[0] * i * DT, start[1] + v[1] * i * DT


class DatasetTest(unittest.TestCase):
    """The stream must reproduce the burst detector set by set (same
    targets), so the labelled score (43/43, no false hit) carries over."""

    @classmethod
    def setUpClass(cls):
        cls.sets = eval_catcher.load()

    def test_stream_matches_the_burst_detector_on_every_labelled_set(self):
        for name, st in self.sets.items():
            stream = star_stream.Stream(check_mine=bool(st.get("guard")))
            for img, t in zip(st["frames"], st["times"]):
                r = stream.push(img, before=t - 0.17, ts=t, now=t, lead=0.0)
            got = [(t["x"], t["y"]) for t in r["targets"]] if r["on_mine"] else []
            self.assertEqual(got, eval_catcher.detect(st, catcher.STAR), name)

    def test_detail_keeps_the_plain_aim_points(self):
        st = next(st for st in self.sets.values() if st["stars"])
        kw = dict(lead=0.2, exclude=catcher.STAR_EXCLUDE, times=st["times"])
        plain = catcher.moving_targets(st["frames"], catcher.STAR, **kw)
        detail = catcher.moving_targets(st["frames"], catcher.STAR, detail=True, **kw)
        self.assertEqual(plain, [(d["x"], d["y"]) for d in detail])
        self.assertTrue(all({"vx", "vy", "px", "py", "area"} <= set(d) for d in detail))


class TrackingTest(unittest.TestCase):
    def push_all(self, stream, frames, tap=True):
        results = []
        for i, img in enumerate(frames):
            r = stream.push(img, before=i * DT - 0.17, ts=i * DT, now=i * DT)
            if tap:
                for track, _t, _k in r["taps"]:
                    stream.tapped(track, i * DT)
            results.append(r)
        return results

    def test_one_track_one_tap_then_a_retap_after_retap_s(self):
        stream = star_stream.Stream(check_mine=False)
        rs = self.push_all(stream, [frame([moving(i)]) for i in range(7)])
        kinds = [[k for _tr, _t, k in r["taps"]] for r in rs]
        self.assertEqual(kinds[:2], [[], []])          # filling the buffer
        self.assertEqual(kinds[2], ["first"])
        self.assertEqual(kinds[3:5], [[], []])        # 0.43 / 0.86 s after the tap
        self.assertEqual(kinds[5], ["retap"])         # 1.29 s >= RETAP_S
        self.assertEqual(stream.next_id, 2, "one star, one track")
        t = rs[2]["targets"][0]
        self.assertAlmostEqual(t["vx"], 100.0, delta=8)
        self.assertAlmostEqual(t["vy"], 40.0, delta=8)
        self.assertGreater(t["x"], t["px"])           # aimed ahead along the motion

    def test_retaps_stop_at_max_taps(self):
        stream = star_stream.Stream(check_mine=False)
        rs = self.push_all(stream, [frame([moving(i, start=(200.0, 300.0), v=(60.0, 30.0))]) for i in range(16)])
        taps = sum(len(r["taps"]) for r in rs)
        self.assertEqual(taps, star_stream.MAX_TAPS)

    def test_untapped_track_asks_again(self):
        """A skipped tap (other input) is not counted, so the next set asks again."""
        stream = star_stream.Stream(check_mine=False)
        rs = self.push_all(stream, [frame([moving(i)]) for i in range(5)], tap=False)
        self.assertEqual([[k for _tr, _t, k in r["taps"]] for r in rs[2:]], [["first"]] * 3)

    def test_static_gold_is_never_a_target_and_tracks_end(self):
        stream = star_stream.Stream(check_mine=False)
        frames = [frame([moving(i)], static=[(600, 800)]) for i in range(4)] + [frame(static=[(600, 800)])] * 5
        rs = self.push_all(stream, frames)
        for r in rs:
            for t in r["targets"]:
                self.assertGreater(abs(t["px"] - 600) + abs(t["py"] - 800), 100)
        ended = [tr for r in rs for tr in r["ended"]]
        self.assertEqual([tr.id for tr in ended], [1])
        self.assertEqual(ended[0].taps, 1)

    def test_leaving_the_mine_clears_the_buffer_and_ends_tracks(self):
        stream = star_stream.Stream(check_mine=True)
        with patch("features.floors.on_mine", return_value=True):
            self.push_all(stream, [frame([moving(i)]) for i in range(3)])
        self.assertEqual(len(stream.tracks), 1)
        with patch("features.floors.on_mine", return_value=False):
            r = stream.push(frame(), before=1.5, ts=1.6, now=1.6)
        self.assertFalse(r["on_mine"])
        self.assertEqual(len(r["ended"]), 1)
        self.assertEqual(len(stream.frames), 0)

    def test_rainbow_start_and_end_are_reported_once(self):
        stream = star_stream.Stream(check_mine=False)
        seq = [True, True, True, True, False]
        out = []
        with patch.object(catcher, "rainbow_burst", side_effect=lambda img: (seq.pop(0), 0, 0, 0)), \
                patch.object(catcher, "field_motion", return_value=12):
            for i in range(5):
                out.append(stream.push(frame(), before=i * DT, ts=i * DT, now=i * DT))
        self.assertEqual([r["rainbow"] for r in out], [None, None, "start", None, "end"])
        self.assertEqual(out[2]["motion"], 12)


class StepTest(unittest.TestCase):
    """The worker step: shadow never taps and journals with screenshots; on
    taps once per star with the oldest frame's capture time."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.object(s, "TEMP_DIR", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
        from features import star_catcher
        for name, value in (("_blocked", lambda: ""), ("register_watchers", lambda: None),
                            ("grainbow_check", lambda: False)):
            p = patch.object(star_catcher, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch("features.watchers.tick", return_value={})
        p.start()
        self.addCleanup(p.stop)
        p = patch("features.floors.on_mine", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def run_steps(self, host, n, tap):
        clock = iter(range(n))

        def screen():
            i = next(clock)
            return frame([moving(i)]), i * DT - 0.17, i * DT

        for _ in range(n):
            star_stream.step(host, screen=screen, tap=tap)

    def test_shadow_never_taps_and_journals_each_would_tap_with_a_screenshot(self):
        taps = []
        host = star_stream._Host(live=False)
        self.run_steps(host, 6, tap=lambda *a: taps.append(a) or "tapped")
        self.assertEqual(taps, [])
        journal = Path(self.tmp.name) / "shadow" / "stars.jsonl"
        events = [json.loads(line) for line in journal.read_text().splitlines()]
        tap_events = [e for e in events if e["kind"] == "tap"]
        self.assertEqual([e["tap"] for e in tap_events], ["first", "retap"])
        for e in tap_events:
            for suffix in ("_0.png", "_1.png", "_2.png", "_mark.jpg"):
                self.assertTrue((Path(self.tmp.name) / "shadow" / (e["shot"] + suffix)).exists(), e["shot"])

    def test_live_taps_once_with_the_oldest_frame_time(self):
        taps = []
        host = star_stream._Host(live=True)
        self.run_steps(host, 4, tap=lambda x, y, since: taps.append(since) or "tapped")
        self.assertEqual(len(taps), 1)
        self.assertAlmostEqual(taps[0], 0 * DT - 0.17)
        self.assertFalse((Path(self.tmp.name) / "shadow").exists(), "live mode writes no journal")

    def test_live_skipped_tap_is_tried_on_the_next_set(self):
        results = iter(["skipped", "tapped"])
        taps = []
        host = star_stream._Host(live=True)
        self.run_steps(host, 5, tap=lambda x, y, since: taps.append(since) or next(results, "tapped"))
        self.assertEqual(len(taps), 2)
        self.assertAlmostEqual(taps[1], 1 * DT - 0.17)


class SettingTest(unittest.TestCase):
    def test_mode_is_a_registry_choice_with_off_default(self):
        row = next(r for r in registry.SETTINGS if r.key == "STAR_STREAM_MODE")
        self.assertEqual((row.section, row.default, row.choices), ("star_stream", "off", ("off", "shadow", "on")))
        self.assertEqual(s.STAR_STREAM_MODE, "off")
        validation.validate_settings({"star_stream": {"STAR_STREAM_MODE": "shadow"}})
        with self.assertRaises(ValueError):
            validation.validate_settings({"star_stream": {"STAR_STREAM_MODE": "maybe"}})
        self.assertEqual(registry.schema()["star_stream"]["fields"][0]["choices"], ["off", "shadow", "on"])
        ns = {}
        registry.apply_overrides({"star_stream": {"STAR_STREAM_MODE": "on"}}, ns)
        self.assertEqual(ns, {"STAR_STREAM_MODE": "on"})


class CompareTest(unittest.TestCase):
    def test_matched_stream_only_burst_only_and_rainbow(self):
        t0 = 1_800_000_000.0
        ev = [
            # star A: stream first at t0, burst 1.1 s later 110 px further on
            {"src": "stream", "kind": "tap", "t": t0, "track": 1, "tap": "first",
             "x": 320, "y": 410, "px": 300, "py": 400, "vx": 100, "vy": 0, "shot": "a"},
            {"src": "burst", "kind": "detect", "t": t0 + 1.1, "status": "caught", "shot": "b",
             "targets": [{"x": 430, "y": 400, "px": 410, "py": 400, "vx": 100, "vy": 0}]},
            {"src": "stream", "kind": "track_end", "track": 1, "first_ts": t0, "last_ts": t0 + 0.86,
             "taps": 1, "points": [[t0, 300, 400], [t0 + 0.43, 343, 400], [t0 + 0.86, 386, 400]]},
            # star B: stream only
            {"src": "stream", "kind": "tap", "t": t0 + 20, "track": 2, "tap": "first",
             "x": 600, "y": 700, "px": 590, "py": 690, "vx": 50, "vy": 50, "shot": "c"},
            # burst only, far from any track
            {"src": "burst", "kind": "detect", "t": t0 + 40, "status": "caught", "shot": "d",
             "targets": [{"x": 200, "y": 900, "px": 200, "py": 880, "vx": 0, "vy": 80}]},
            # rainbow: stream period with one burst hit inside, one burst hit outside
            {"src": "stream", "kind": "rainbow_start", "t": t0 + 60, "motion": 40, "drone_mode": "grainbow", "shot": "r"},
            {"src": "burst", "kind": "grainbow", "t": t0 + 61.5, "reason": "x"},
            {"src": "stream", "kind": "rainbow_end", "t": t0 + 70},
            {"src": "burst", "kind": "grainbow", "t": t0 + 200, "reason": "y"},
        ]
        r = shadow_compare.compare(ev)
        self.assertEqual(len(r["matched"]), 1)
        self.assertEqual(r["matched"][0]["lead_s"], 1.1)
        self.assertEqual([x["track"] for x in r["stream_only"]], ["0:2"])
        self.assertEqual([x["pos"] for x in r["burst_only"]], [(200, 880)])
        p = r["rainbow"]["periods"][0]
        self.assertEqual((p["burst_hits"], p["first_burst_s"], p["length_s"]), (1, 1.5, 10.0))
        self.assertEqual(len(r["rainbow"]["burst_hits_outside"]), 1)

    def test_rainbow_period_without_end_closes_at_the_next_start(self):
        """A restart drops the rainbow_end; the open period must not swallow later hits."""
        t0 = 1_800_000_000.0
        ev = [{"src": "stream", "kind": "rainbow_start", "t": t0},
              {"src": "stream", "kind": "track_end", "t": t0 + 4, "track": 1, "points": []},
              {"src": "stream", "kind": "rainbow_start", "t": t0 + 30},
              {"src": "burst", "kind": "grainbow", "t": t0 + 31},
              {"src": "stream", "kind": "rainbow_end", "t": t0 + 35}]
        p1, p2 = shadow_compare.compare(ev)["rainbow"]["periods"]
        self.assertEqual((p1["length_s"], p1["burst_hits"], p1["end_guessed"]), (4.0, 0, True))
        self.assertEqual(p2["burst_hits"], 1)

    def test_track_ids_restart_with_the_bot(self):
        t0 = 1_800_000_000.0
        tap = {"src": "stream", "kind": "tap", "tap": "first", "track": 1, "x": 0, "y": 0, "px": 0, "py": 0}
        r = shadow_compare.compare([dict(tap, t=t0), dict(tap, t=t0 + 600)])
        self.assertEqual(sorted(x["track"] for x in r["stream_only"]), ["0:1", "1:1"])


if __name__ == "__main__":
    unittest.main()
