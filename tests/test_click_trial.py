"""tools/click_trial.py: arm patching/restore, synthetic logs and report,
frame clear analysis (docs/PULSE_CLICKS.md)."""
import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tools import click_trial as ct
from tools import xp_rates
from features import ore_map

SECTION = "transmute_hold"
T0 = 1_700_000_000.0


def _csv_row(fh, ts, key, value):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
    fh.write(f"{stamp},{key},{value}\n")


class FrameMetricsTest(unittest.TestCase):
    def test_otsu_splits_two_dark_clusters(self):
        values = [0.02] * 50 + [0.14] * 50
        thr = ct.otsu_threshold(values)
        self.assertIsNotNone(thr)
        self.assertGreater(thr, 0.02)
        self.assertLessEqual(thr, 0.14)

    def test_otsu_one_cluster_is_none(self):
        self.assertIsNone(ct.otsu_threshold([0.02] * 20))

    def test_clear_counts_landings_marks_and_refill(self):
        frames = [
            {"t": 0.00, "fill": 0.9, "dark": 0.02, "labels": 5},
            {"t": 0.02, "fill": 0.0, "dark": 0.14, "labels": 0},
            {"t": 0.22, "fill": 0.2, "dark": 0.02, "labels": 0},
            {"t": 0.98, "fill": 0.9, "dark": 0.02, "labels": 0},
            {"t": 1.00, "fill": 0.0, "dark": 0.14, "labels": 0},
            {"t": 1.20, "fill": 0.2, "dark": 0.02, "labels": 5},
            {"t": 1.98, "fill": 0.9, "dark": 0.02, "labels": 5},
            {"t": 2.50, "fill": 0.5, "dark": 0.14, "labels": 0},
            {"t": 2.52, "fill": 0.6, "dark": 0.02, "labels": 0},
            {"t": 2.98, "fill": 0.9, "dark": 0.02, "labels": 0},
            {"t": 3.00, "fill": 0.0, "dark": 0.02, "labels": 0},
            {"t": 3.98, "fill": 0.9, "dark": 0.02, "labels": 5},
            {"t": 4.00, "fill": 0.0, "dark": 0.14, "labels": 0},
            {"t": 4.20, "fill": 0.2, "dark": 0.02, "labels": 0},
        ]
        fm = ct.frame_metrics(frames)
        self.assertEqual(fm["clears"], 4)
        self.assertAlmostEqual(fm["ticks_per_set"], 1.0)
        self.assertAlmostEqual(fm["pct_on_landing"], 75.0)
        self.assertAlmostEqual(fm["pct_marked"], 75.0)
        self.assertAlmostEqual(fm["refill_ms"], 200.0)
        self.assertAlmostEqual(fm["clears_per_min"], 4 / (4.20 / 60.0), places=2)

    def test_too_few_frames(self):
        fm = ct.frame_metrics([{"t": 0.0, "dark": 0.02, "fill": 1.0, "labels": 0}])
        self.assertIsNone(fm["clears_per_min"])


class RunTrialTest(unittest.TestCase):
    SAVED = {
        "TRANSMUTE_HOLD_CLICKS": 3,
        "TRANSMUTE_HOLD_CLICKS_DELAY_MS": 55,
        "TRANSMUTE_HOLD_CLICKS_WINDOW_MS": 410,
        "TRANSMUTE_HOLD_CLICKS_GATE": "marks",
        "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR": 70,
        "TRANSMUTE_HOLD_CLICKS_PRESS_MS": 0,
        "TRANSMUTE_HOLD_CLICKS_GAP_MS": 0,
        "TRANSMUTE_HOLD_CLICKS_RESERVE_MS": 0,
        "TRANSMUTE_HOLD_CLICKS_STYLE": "taps",
    }

    def _settings(self):
        sec = dict(self.SAVED)
        sec.update({"TRANSMUTE_HOLD": "pulse", "OTHER": 1})
        return {SECTION: sec, "web": {}}

    def _fake(self, calls, fail_restore=False, settings=None, fail_on=None, interrupt_on=None,
              combos=None, combos_error=None):
        def fake(base, path, payload=None, timeout=10.0, method=None):
            calls.append((base, path, payload))
            if path == "/api/config/settings":
                return settings if settings is not None else self._settings()
            if path == "/api/combos":
                if combos_error is not None:
                    raise combos_error
                if combos is not None:
                    return combos
                # the old bot has no /api/combos endpoint
                raise ct.HttpError(f"GET {base}{path}: HTTP 404 Not Found", 404)
            if path == "/api/state":
                return {"detect_floor": {"current": 76}}
            if path == "/api/arbiter":
                return {"decision": {"bomb": "plenty"}}
            if path == "/api/config/settings/patch":
                vals = (payload or {}).get(SECTION, {})
                if fail_on is not None and vals.get("TRANSMUTE_HOLD_CLICKS") == fail_on:
                    raise RuntimeError("patch failed")
                if fail_restore and vals == self.SAVED:
                    raise RuntimeError("patch failed")
                if interrupt_on is not None and vals.get("TRANSMUTE_HOLD_CLICKS") == interrupt_on:
                    raise KeyboardInterrupt
                return {"ok": True, "apply": "live"}
            raise AssertionError(path)
        return fake

    def test_combos_404_uses_the_settings_path(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(ct, "http_json", side_effect=self._fake(calls)):
                with contextlib.redirect_stdout(io.StringIO()):
                    code = ct.main(["run", "--arms", "S1", "--minutes", "0", "--out", d,
                                    "--base-url", "http://test"])
        self.assertEqual(code, 0)
        self.assertIn("/api/combos", [path for _b, path, _p in calls])

    def test_a_combo_endpoint_failure_stops_before_changing_anything(self):
        cases = [
            ("500", ct.HttpError("GET http://test/api/combos: HTTP 500 boom", 500), "HTTP 500"),
            ("timeout", TimeoutError("timed out"), "timed out"),
            ("malformed object", {"not": "the card"}, "malformed answer"),
            ("malformed list", ["row"], "malformed answer"),
            ("refused", {"ok": False, "error": "card unavailable"}, "card unavailable"),
        ]
        for label, failure, expected in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as d:
                calls = []
                err = io.StringIO()
                if isinstance(failure, Exception):
                    fake = self._fake(calls, combos_error=failure)
                else:
                    fake = self._fake(calls, combos=failure)
                with mock.patch.object(ct, "http_json", side_effect=fake):
                    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                        code = ct.main(["run", "--arms", "S1", "--minutes", "0", "--out", d,
                                        "--base-url", "http://test"])
                self.assertEqual(code, 1, label)
                self.assertIn("/api/combos", err.getvalue(), label)
                self.assertIn(expected, err.getvalue(), label)
                self.assertEqual([p for _b, path, p in calls if path == "/api/config/settings/patch"], [], label)
                self.assertFalse((Path(d) / "restore.json").exists(), label)
                self.assertFalse((Path(d) / "arms.jsonl").exists(), label)

    def test_fetch_combos_only_treats_http_404_as_an_old_bot(self):
        with mock.patch.object(ct, "http_json",
                               side_effect=ct.HttpError("GET /api/combos: HTTP 404 Not Found", 404)):
            self.assertIsNone(ct.fetch_combos("http://test"))
        with mock.patch.object(ct, "http_json",
                               side_effect=RuntimeError("GET http://test/api/combos: HTTP 404 Not Found")):
            self.assertIsNone(ct.fetch_combos("http://test"))
        with mock.patch.object(ct, "http_json",
                               side_effect=RuntimeError("GET http://test/api/combos: HTTP 500 boom")):
            with self.assertRaisesRegex(RuntimeError, r"GET /api/combos failed: .*HTTP 500"):
                ct.fetch_combos("http://test")
        with mock.patch.object(ct, "http_json", return_value={"rows": []}):
            with self.assertRaisesRegex(RuntimeError, "malformed answer"):
                ct.fetch_combos("http://test")
        with mock.patch.object(ct, "http_json", return_value={"actuate": True, "now": {}}):
            self.assertEqual(ct.fetch_combos("http://test")["actuate"], True)

    def test_patches_arms_and_restores_saved_values(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(ct, "http_json", side_effect=self._fake(calls)):
                with contextlib.redirect_stdout(io.StringIO()):
                    code = ct.main(["run", "--arms", "S1", "--minutes", "0", "--out", d,
                                    "--base-url", "http://test"])
            self.assertEqual(code, 0)
            patches = [p[SECTION] for _b, path, p in calls if path == "/api/config/settings/patch"]
            self.assertEqual(len(patches), 4)
            self.assertEqual([p["TRANSMUTE_HOLD_CLICKS"] for p in patches[:3]], [0, 2, 5])
            self.assertEqual(patches[-1], self.SAVED)
            for p in patches:
                self.assertEqual(set(p), set(ct.ARM_KEYS))
            self.assertFalse((Path(d) / "restore.json").exists())     # restored: renamed
            saved = json.loads((Path(d) / "restored.json").read_text())
            self.assertEqual(saved, {SECTION: self.SAVED})
            lines = [json.loads(x) for x in (Path(d) / "arms.jsonl").read_text().splitlines()]
            self.assertEqual([x["arm"] for x in lines], ["B0", "C2", "C5"])
            for rec in lines:
                self.assertEqual(rec["floor_start"], 76)
                self.assertEqual(rec["floor_end"], 76)
                self.assertEqual(rec["autofire_start"], "plenty")
                self.assertEqual(rec["autofire_end"], "plenty")
                self.assertEqual(set(rec["keys"]), set(ct.ARM_KEYS))
                self.assertAlmostEqual(rec["wall_end"], rec["wall_start"], delta=0.5)
                self.assertAlmostEqual(rec["mono_end"], rec["mono_start"], delta=0.5)

    def test_refuses_when_arm_keys_are_missing(self):
        calls = []
        bad = {SECTION: {"TRANSMUTE_HOLD": "pulse"}}
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(ct, "http_json", side_effect=self._fake(calls, settings=bad)):
                with contextlib.redirect_stderr(io.StringIO()):
                    code = ct.main(["run", "--arms", "S1", "--minutes", "0", "--out", d])
            self.assertEqual(code, 1)
            self.assertEqual([p for _b, path, p in calls if path == "/api/config/settings/patch"], [])
            self.assertFalse((Path(d) / "restore.json").exists())

    def test_restores_on_exception(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(ct, "http_json", side_effect=self._fake(calls, fail_on=2)):
                with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                    code = ct.main(["run", "--arms", "S1", "--minutes", "0", "--out", d])
            self.assertEqual(code, 1)
            patches = [p[SECTION] for _b, path, p in calls if path == "/api/config/settings/patch"]
            self.assertEqual(patches[-1], self.SAVED)
            self.assertEqual(patches[-2]["TRANSMUTE_HOLD_CLICKS"], 2)
            lines = [json.loads(x) for x in (Path(d) / "arms.jsonl").read_text().splitlines()]
            self.assertEqual([x["arm"] for x in lines], ["B0"])

    def test_restores_on_interrupt(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(ct, "http_json", side_effect=self._fake(calls, interrupt_on=5)):
                with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                    code = ct.main(["run", "--arms", "S1", "--minutes", "0", "--out", d])
            self.assertEqual(code, 130)
            patches = [p[SECTION] for _b, path, p in calls if path == "/api/config/settings/patch"]
            self.assertEqual(patches[-1], self.SAVED)

    def test_a_failed_restore_fails_the_run_and_keeps_restore_json(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            err = io.StringIO()
            with mock.patch.object(ct, "http_json", side_effect=self._fake(calls, fail_restore=True)):
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                    code = ct.main(["run", "--arms", "S1", "--minutes", "0", "--out", d])
            self.assertEqual(code, 1)
            self.assertTrue((Path(d) / "restore.json").exists())
            self.assertIn("RESTORE FAILED", err.getvalue())
            self.assertNotIn("settings restored", err.getvalue())
            # the directory is refused until restored by hand
            with mock.patch.object(ct, "http_json", side_effect=self._fake([])):
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(ct.main(["run", "--arms", "S1", "--minutes", "0", "--out", d]), 1)

    def test_control_arms_lower_the_click_minimum(self):
        arms = ct.load_arms("CONTROL")
        self.assertEqual([n for n, _k in arms], ["B0lo", "C2lo", "C5lo"])
        self.assertTrue(all(k["TRANSMUTE_HOLD_CLICKS_MIN_FLOOR"] == 0 for _n, k in arms))
        self.assertTrue(all(k["TRANSMUTE_HOLD_CLICKS_MIN_FLOOR"] == 73 for _n, k in ct.load_arms("S1")))

    def test_arms_file_list_and_objects(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "arms.json"
            p.write_text(json.dumps(["B0", {"name": "X", "keys": {"TRANSMUTE_HOLD_CLICKS": 3}}]))
            arms = ct.load_arms(arms_file=str(p))
            self.assertEqual([a for a, _k in arms], ["B0", "X"])
            self.assertEqual(arms[1][1]["TRANSMUTE_HOLD_CLICKS"], 3)
            self.assertEqual(arms[1][1]["TRANSMUTE_HOLD_CLICKS_DELAY_MS"], 40)
            self.assertEqual(arms[1][1]["TRANSMUTE_HOLD_CLICKS_GATE"], "off")


class AnalyzeTest(unittest.TestCase):
    def test_report_cuts_arms_and_writes_grid(self):
        import cv2
        import numpy as np
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            arms = [
                {"arm": "C5", "keys": ct.ARMS["C5"],
                 "wall_start": T0, "wall_end": T0 + 240,
                 "mono_start": 5000.0, "mono_end": 5240.0,
                 "floor_start": 76, "floor_end": 76,
                 "autofire_start": "plenty", "autofire_end": "plenty"},
                {"arm": "B0", "keys": ct.ARMS["B0"],
                 "wall_start": T0 + 240, "wall_end": T0 + 480,
                 "mono_start": 5240.0, "mono_end": 5480.0,
                 "floor_start": 76, "floor_end": 76,
                 "autofire_start": "plenty", "autofire_end": "plenty"},
            ]
            (out / "arms.jsonl").write_text("\n".join(json.dumps(a) for a in arms) + "\n")

            # resource panel: arm1 rises 1200 bars/min and 600 ore/min
            cols = "ts,time,floor,row,kind,icon,gain,per_min,total,raw,strategy,autofire\n"
            panel = out / "panel.csv"
            with open(panel, "w") as fh:
                fh.write(cols)
                for i in range(33):
                    ts = T0 + 30 + i * 5
                    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
                    fh.write(f"{ts},{stamp},76,0,bar,bar_orange_flask,,,{1000 + 100 * i},,hold,plenty\n")
                    fh.write(f"{ts},{stamp},76,1,ore,ore_pink,,,{500 + 50 * i},,hold,plenty\n")
                # pre-settle reading, wrong floor and wrong auto-fire row: all cut
                stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(T0 + 10))
                fh.write(f"{T0 + 10},{stamp},76,0,bar,bar_orange_flask,,,1e9,,hold,plenty\n")
                stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(T0 + 80))
                fh.write(f"{T0 + 80},{stamp},55,0,bar,bar_orange_flask,,,1e9,,hold,plenty\n")
                fh.write(f"{T0 + 80},{stamp},55,9,bar,bar_orange_flask,,,1e9,,hold,plenty\n")
                stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(T0 + 85))
                fh.write(f"{T0 + 85},{stamp},76,9,bar,bar_orange_flask,,,1e9,,hold,fire\n")
                # arm2 rows with a different rate (300/min)
                for i in range(21):
                    ts = T0 + 270 + i * 5
                    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
                    fh.write(f"{ts},{stamp},76,0,bar,bar_orange_flask,,,{2000 + 25 * i},,hold,plenty\n")

            # metrics: one good pair in arm1, plus wrong floor/bomb readings that must be cut
            need = xp_rates.threshold(131)
            lo = need / 1.2
            x1 = lo + 0.1 * (need - lo)
            x2 = lo + 0.7 * (need - lo)
            gain = x2 - x1
            metrics = out / "metrics.csv"
            with open(metrics, "w") as fh:
                _csv_row(fh, T0 + 35, "floor", 76)
                for ts, xp, xpf, bomb, lv in [
                    (T0 + 40, x1, 76, "plenty", 130),
                    (T0 + 70, x1 + 5e9, 55, "plenty", 130),
                    (T0 + 100, x2, 76, "plenty", 130),
                    (T0 + 130, x2 + 7e9, 76, "fire", 130),
                ]:
                    _csv_row(fh, ts, "xp_floor", xpf)
                    _csv_row(fh, ts, "level", lv)
                    _csv_row(fh, ts, "xp", f"{xp:.0f}")
                    _csv_row(fh, ts, "xp_needed", f"{need:.0f}")
                    _csv_row(fh, ts, "autofire_bomb", bomb)

            # trace: 3 pulses and 7 sent presses in arm1
            trace = out / "trace.jsonl"
            events = [
                {"t": T0 + 10, "event": "pulse"},
                {"t": T0 + 10, "event": "clicks", "reason": "unmarked", "presses": [[T0 + 10.05, "tapped"]]},
                {"t": T0 + 40, "event": "pulse"},
                {"t": T0 + 100, "event": "pulse"},
                {"t": T0 + 160, "event": "pulse"},
                {"t": T0 + 40.05, "event": "clicks", "reason": "count",
                 "presses": [[T0 + 40.05 + i * 0.05, "tapped"] for i in range(5)]},
                {"t": T0 + 100.05, "event": "clicks", "reason": "skipped",
                 "presses": [[T0 + 100.05, "tapped"], [T0 + 100.10, "tapped"], [T0 + 100.15, "skipped"]]},
            ]
            trace.write_text("\n".join(json.dumps(e) for e in events) + "\n")

            # frames and one crop
            crop = np.zeros((30, 40, 3), dtype=np.uint8)
            crop[:, :] = (40, 80, 120)
            cv2.imwrite(str(out / "crop1.png"), crop)
            frames = [
                {"t": 5035.00, "fill": 0.9, "dark": 0.02, "labels": 5, "crop": "crop1.png"},
                {"t": 5035.02, "fill": 0.0, "dark": 0.14, "labels": 0, "crop": "crop1.png"},
                {"t": 5035.22, "fill": 0.2, "dark": 0.02, "labels": 0, "crop": None},
                {"t": 5036.98, "fill": 0.9, "dark": 0.02, "labels": 5, "crop": "crop1.png"},
                {"t": 5037.00, "fill": 0.0, "dark": 0.14, "labels": 0, "crop": "crop1.png"},
            ]
            (out / "frames.jsonl").write_text("\n".join(json.dumps(f) for f in frames) + "\n")

            args = ct.parser().parse_args([
                "analyze", d, "--panel", str(panel), "--metrics", str(metrics), "--trace", str(trace)])
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                code = ct.analyze(args)
            self.assertEqual(code, 0)
            report = (out / "report.md").read_text()
            self.assertEqual(report, buf.getvalue())
            self.assertEqual(report.count("| metric | value |"), 2)
            self.assertIn("## C5 (floor 76, auto plenty, 3.5 min)", report)
            self.assertIn("## B0 (floor 76, auto plenty, 3.5 min)", report)
            self.assertIn("| bars/min bar_orange_flask | 1200.00 |", report)
            self.assertIn("| ore/min ore_pink | 600.00 |", report)
            self.assertIn("| bars/ore | 2.00 |", report)
            self.assertEqual(report.count("| bars/min bar_orange_flask | 300.00 |"), 1)
            expected_kills = f"{gain / ore_map.floor_xp(76):.2f}"
            self.assertEqual(report.count(f"| kills/min | {expected_kills} |"), 1)
            self.assertIn("| clears/min (dark share; Stone-calibrated) | 60.00 |", report)
            self.assertIn("| presses/tick sent | 2.33 |", report)
            self.assertIn("| skips by reason | skipped=1 |", report)
            self.assertTrue((out / "grid_1_C5.png").exists())
            self.assertFalse((out / "grid_2_B0.png").exists())


if __name__ == "__main__":
    unittest.main()


class RefillMetricsTest(unittest.TestCase):
    """Synthetic frames at 50 fps: the grid level changes at each refill and
    single-frame click flicker (one frame +40 gray) must not count."""

    def _frames(self, refill_at, seconds=30.0, flicker_every=0.25):
        frames = []
        level = 100.0
        n = int(seconds * 50)
        flick = int(flicker_every * 50)
        refills = list(refill_at)
        for i in range(n):
            t = i / 50.0
            while refills and t >= refills[0]:
                refills.pop(0)
                level = 160.0 if level == 100.0 else 100.0
            v = level + (40.0 if flick and i % flick == 0 else 0.0)
            # bar fill: a reset every 0.5 s (landings at 0.5 k)
            fill = (t % 0.5) / 0.5
            frames.append({"t": 1000.0 + t, "fill": fill, "grid": [v] * 8})
        return frames

    def test_counts_refills_not_flicker(self):
        at = [3.0, 7.0, 11.0, 15.0, 19.0, 23.0, 27.0]
        m = ct.refill_metrics(self._frames(at))
        self.assertEqual(m["refills"], len(at))
        self.assertAlmostEqual(m["set_s"], 4.0, delta=0.2)
        self.assertAlmostEqual(m["sets_per_min"], len(at) / (29.98 / 60.0), delta=0.5)

    def test_flicker_only_is_no_refill(self):
        m = ct.refill_metrics(self._frames([]))
        self.assertEqual(m["refills"], 0)

    def test_refill_phase_after_the_landing(self):
        at = [3.3, 7.3, 11.3, 15.3, 19.3]          # 300 ms after a landing (0.5 s grid)
        m = ct.refill_metrics(self._frames(at, flicker_every=0))
        self.assertAlmostEqual(m["phase_ms"], 300, delta=110)

    def test_sparse_single_frame_flicker_is_no_refill(self):
        # CodeRabbit PR #128: 10 fps, one frame per bin, a lone +40 click frame
        frames = [{"t": 1000.0 + i * 0.1, "fill": 0.1, "grid": [100.0 + (40.0 if i % 7 == 0 else 0.0)] * 8}
                  for i in range(300)]
        self.assertEqual(ct.refill_metrics(frames)["refills"], 0)

    def test_refill_time_is_the_change_not_the_plateau_start(self):
        # CodeRabbit PR #128: a change 30 ms after the landing at 1003.00
        frames = []
        for i in range(1500):
            tt = 1000.01 + i * 0.02
            v = 160.0 if tt >= 1003.03 else 100.0
            frames.append({"t": tt, "fill": ((tt - 1000.0) % 0.5) / 0.5, "grid": [v] * 8})
        m = ct.refill_metrics(frames)
        self.assertEqual(m["refills"], 1)
        self.assertAlmostEqual(m["phase_ms"], 30, delta=25)

    def test_no_grid_gives_nothing(self):
        m = ct.refill_metrics([{"t": 1.0 + i, "fill": 0.1} for i in range(50)])
        self.assertEqual(m["refills"], 0)
        self.assertIsNone(m["sets_per_min"])


class GrabPreflightTest(unittest.TestCase):
    def test_a_failed_grab_refuses_before_any_patch(self):
        calls = []
        settings = {SECTION: dict(RunTrialTest.SAVED)}

        def fake(base, path, payload=None, timeout=10.0):
            calls.append(path)
            if path == "/api/combos":
                raise ct.HttpError(f"GET {base}{path}: HTTP 404 Not Found", 404)
            return settings

        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(ct, "http_json", side_effect=fake), \
                    mock.patch("core.emu_grpc.get_client", side_effect=RuntimeError("not an emulator serial")):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    code = ct.main(["run", "--arms", "S1", "--minutes", "0", "--out", d, "--grab",
                                    "--device", "127.0.0.1:16384"])
            self.assertEqual(code, 1)
            self.assertIn("--device", err.getvalue())
            self.assertNotIn("/api/config/settings/patch", calls)
            self.assertFalse((Path(d) / "restore.json").exists())
