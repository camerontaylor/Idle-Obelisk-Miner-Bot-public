"""`probe`: read or check a capture already on disk, with no action lock.

The fixture frames are the ones from the first heavy agent-job use
(tests/data/agent_jobs/README.md). No device, no workflow engine, no bot.
"""
import base64
import json
import os
import shutil
import tempfile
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


def decode_crop(encoded):
    raw = base64.b64decode(encoded)
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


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
        self.assertEqual(read["read"]["text"], TOOLTIP_TEXT)
        self.assertGreater(found["margin"], 0.5)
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
                    ap.load(f"{JOB}/tooltip")
        finally:
            ap._lock.release()
        path, _img = ap.load(f"{JOB}/tooltip")
        self.assertEqual(path, self.tooltip)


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

    def test_bad_requests_are_400_and_unknown_captures_are_404(self):
        good = {"op": "read", "capture": f"{JOB}/tooltip", "rect": [30, 170, 880, 410]}
        bad = [
            [],
            {**good, "extra": 1},
            {"op": "what", "capture": f"{JOB}/tooltip", "rect": [30, 170, 880, 410]},
            {"capture": f"{JOB}/tooltip", "rect": [30, 170, 880, 410]},
            {"op": "read", "capture": f"{JOB}/tooltip", "rect": [0, 0, 900, 400]},
            {"op": "read", "capture": f"{JOB}/tooltip", "rect": [30, 170, 880, 410],
             "font": "medium"},
            {"op": "read", "capture": "../../etc/passwd", "rect": [30, 170, 880, 410]},
            {"op": "find", "capture": f"{JOB}/cards", "rect": [10, 10, 500, 100]},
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
                answer = self.post({"op": "read", "capture": f"{JOB}/tooltip",
                                    "rect": [30, 170, 880, 410]})
        finally:
            ap._lock.release()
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

    def probe_answer(self, op="read", crop=b"\x89PNG\r\n\x1a\ncrop", rect=None):
        rect = rect or [30, 170, 880, 410]
        body = {"ok": True, "op": op, "capture": "tooltip", "file": "02_tooltip.png",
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
        else:
            body["best"] = {"x": 50, "y": 700, "w": 170, "h": 45, "cx": 135, "cy": 722,
                            "score": 1.0}
            body["second"] = {"x": 589, "y": 110, "w": 170, "h": 45, "cx": 674,
                              "cy": 132, "score": 0.394}
            body["margin"] = 0.606
            body["unique_margin"] = 0.05
        return body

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


if __name__ == "__main__":
    unittest.main()
