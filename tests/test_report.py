"""Morning report (features/report.py, tools/report.py): small fixture
excerpts of the real bot.log and metrics.csv plus synthetic JSON files (git
ignores *.json fixtures, so those are written in setUp)."""
import contextlib
import importlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime

from features import report

DATA = os.path.join(os.path.dirname(__file__), "data", "report")


def ts(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").timestamp()


NOW = ts("2026-12-05 00:00:00")


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.temp = os.path.join(self.base, "temp")
        os.makedirs(self.temp)
        shutil.copy(os.path.join(DATA, "bot_excerpt.txt"), os.path.join(self.base, "bot.log"))
        # a rotated log entirely before the window is skipped
        old = os.path.join(self.base, "bot.log.1")
        with open(old, "w") as fh:
            fh.write("[2026-12-01 00:00:00] [GRAINBOW] floor 1: cleared by Plenty in 1.0s\n")
        os.utime(old, (ts("2026-12-01 00:01:00"),) * 2)
        with open(os.path.join(DATA, "metrics_excerpt.csv")) as fh:
            rows = fh.read()
        # a prestige: level drops from 165 to 3 at 23:55, then climbs
        rows += ("2026-12-04 23:55:00,level,3\n2026-12-04 23:55:00,floor,5\n"
                 "2026-12-04 23:56:00,level,9\nnot,a,valid,row\n2026-12-04 23:57:00,floor,x\n")
        with open(os.path.join(self.temp, "metrics.csv"), "w") as fh:
            fh.write(rows)
        self.write("run_tracker.json", {"run_start_ts": ts("2026-12-04 23:55:00"), "best_level": 9,
                                        "levelups": [[1, 2], [3, 4]]})
        self.write("targets.json", {"Workshop Bomb Damage": 15, "_armed": "Gild Statue 4"})
        self.write("metrics_latest.json", {"bombs.exp": {"ts": 1, "value": 1407}, "gems": {"value": 3}})
        lines = [
            {"ts": ts("2026-12-04 23:50:00"), "stage": "star_floor",
             "differs": ["star move legacy='x' arbiter=blocked"], "notes": []},
            {"ts": ts("2026-12-04 23:51:00"), "stage": "exp_autofire", "differs": [],
             "notes": ["owner legacy=a arbiter=b"]},
            {"ts": ts("2026-12-03 01:00:00"), "stage": "old", "differs": ["autofire legacy=a arbiter=b"]},
        ]
        with open(os.path.join(self.temp, "decisions.jsonl"), "w") as fh:
            fh.write("\n".join(json.dumps(x) for x in lines) + "\n{broken\n")
        os.makedirs(os.path.join(self.temp, "incidents", "20261204_235000123_manual"))
        os.makedirs(os.path.join(self.temp, "incidents", "20261201_000000000_old"))
    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def write(self, name, data):
        with open(os.path.join(self.temp, name), "w") as fh:
            json.dump(data, fh)

    def build(self, hours=12):
        return report.build_report(hours, base_dir=self.base, now=NOW)

    def test_sections_from_fixtures(self):
        r = self.build()
        self.assertEqual(r["window"]["log_files"], ["bot.log"])
        self.assertEqual(r["restarts"]["count"], 2)
        # The Grainbow section went with Grainbow (docs/COMBO_ROWS_PLAN.md
        # PR 1); the old [GRAINBOW] lines in the excerpt are simply not read.
        self.assertNotIn("grainbow", r)
        self.assertEqual(r["stars"]["taps"], 2)
        self.assertEqual(r["targets"]["armed"], "Gild Statue 4")
        self.assertEqual(r["targets"]["bought_total"], {"Workshop Bomb Damage": 15})
        self.assertEqual(r["bombs"]["stock_now"], {"exp": 1407})

    def test_targets_carry_the_name_in_the_game(self):
        names = report.target_names(["exp_gain", "mine_ore_challenge_dark_matter", "Gild Statue 4", None])
        self.assertEqual(names, {"exp_gain": "Exp Gain",
                                 "mine_ore_challenge_dark_matter": "Challenge: mine an ore (Dark Matter)"})

    def test_auto_fire_keeps_a_bomb_name_of_several_words(self):
        for line, bomb in (("[FLOORS] auto-fire: Bomb of Plenty (star floor)", "Bomb of Plenty"),
                           ("[FLOORS] auto-fire: Veinmorpher (everything else)", "Veinmorpher")):
            self.assertEqual(report._FIRE.match(line).group(1), bomb)

    def test_runs_and_floors(self):
        r = self.build()
        self.assertEqual(r["runs"]["prestiges"], 1)
        self.assertEqual(r["runs"]["runs_seen"], 2)
        self.assertEqual(r["runs"]["best_level"], 165)
        self.assertEqual(r["runs"]["runs"][1]["first_level"], 3)
        self.assertEqual(r["runs"]["runs"][1]["deepest_floor"], 5)
        self.assertEqual(r["runs"]["current_run"]["levelups"], 2)
        self.assertEqual(r["floors"]["min"], 3)
        self.assertGreater(r["floors"]["star_floor_observed_min"], 0)

    def test_arbiter_incidents_errors(self):
        r = self.build()
        self.assertEqual(r["arbiter"]["checks"], 2)           # the old entry and the broken line drop out
        self.assertEqual(r["arbiter"]["with_differences"], 1)
        self.assertEqual(r["arbiter"]["by_kind"], [["star move", 1]])
        self.assertEqual(r["arbiter"]["owner_notes"], 1)
        self.assertEqual([i["reason"] for i in r["workflows"]["incident_bundles"]], ["manual"])
        self.assertEqual(r["errors"]["tracebacks"], 1)
        self.assertEqual(r["errors"]["exceptions"][0][0], "ValueError: bad thing N")
        self.assertEqual(r["errors"]["error_lines"][0][1], 1)

    def test_window_filters_lines(self):
        r = report.build_report(0.05, base_dir=self.base, now=ts("2026-12-04 23:45:00"))
        self.assertLess(r["window"]["log_lines"], self.build()["window"]["log_lines"])
        self.assertEqual(r["restarts"]["count"], 1)

    def test_missing_files_and_bad_input(self):
        empty = tempfile.mkdtemp()
        try:
            r = report.build_report("nope", base_dir=empty, now=NOW)
            self.assertEqual(r["window"]["hours"], report.DEFAULT_HOURS)
            self.assertEqual(r["runs"]["runs_seen"], 0)
            self.assertEqual(r["floors"], {"samples": 0})
            self.assertIn("Morning report", report.render_markdown(r))
        finally:
            shutil.rmtree(empty, ignore_errors=True)

    def test_markdown_and_json(self):
        r = self.build()
        md = report.render_markdown(r)
        for head in ("## Runs and prestiges", "## Arbiter (shadow)", "## Errors and restarts"):
            self.assertIn(head, md)
        json.dumps(r)

    def test_cached_report_ttl_and_concurrency(self):
        import threading
        from unittest import mock
        report._cache.clear()
        calls = []

        def fake(hours, **kw):
            calls.append(hours)
            import time as _t
            _t.sleep(0.05)
            return {"hours": hours}

        with mock.patch.object(report, "build_report", fake):
            out = []
            threads = [threading.Thread(target=lambda: out.append(report.cached_report(6))) for _ in range(5)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(len(calls), 1)               # one build shared by all requests
            self.assertEqual(len(out), 5)
            report.cached_report(8)                        # another hours value builds separately
            self.assertEqual(len(calls), 2)
            report.cached_report(6, ttl=0)                 # expired entry rebuilds
            self.assertEqual(len(calls), 3)
        report._cache.clear()

    def test_cli_reads_base_dir(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
        try:
            cli = importlib.import_module("report")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(cli.main(["--hours", "1", "--base-dir", self.base, "--json"]), 0)
        finally:
            sys.path.pop(0)
        self.assertEqual(json.loads(buf.getvalue())["window"]["hours"], 1.0)


if __name__ == "__main__":
    unittest.main()
