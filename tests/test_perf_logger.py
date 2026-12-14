import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import perf_logger as pl  # noqa: E402

LAYER = "SurfaceView[com.checkbox.minershminer/com.checkbox.minershminer.RunnerActivity](BLAST)#129"
LIST = "\n".join([
    "ActivityRecord{38ac9a4 u0 com.checkbox.minershminer/.RunnerActivity#115",
    "Background for SurfaceView[com.checkbox.minershminer/com.checkbox.minershminer.RunnerActivity]#130",
    "SurfaceView[com.checkbox.minershminer/com.checkbox.minershminer.RunnerActivity]#128",
    LAYER,
])


def latency(presents_ms):
    # desired present 5 ms before, frame ready 3 ms before the actual present
    rows = ["16666666"] + ["%d\t%d\t%d" % ((t - 5) * 1e6, t * 1e6, (t - 3) * 1e6) for t in presents_ms]
    rows += ["0\t0\t0", "0\t%d\t0" % pl.PENDING]
    return "\n".join(rows)


class Proc:
    def __init__(self, stdout, code=0):
        self.stdout, self.stderr, self.returncode = stdout, "", code


class FakeRun:
    def __init__(self):
        self.frames = [list(range(1000, 1170, 17))]       # one batch per shell call
        self.stat = [100, 0, 100, 800, 0]
        self.ps = "45733 377:04.55 2882560 /sdk/qemu-system-aarch64-headless -avd obelisk\n" \
                  "74902 0:59.26 361472 /repo/.venv/bin/python main.py 6001\n" \
                  "1 0:01.00 100 /sbin/launchd\n"
        self.calls = []
        self.uptime = "1.20"

    def __call__(self, args, **_kw):
        self.calls.append(args)
        if args[0] == "ps":
            return Proc(self.ps)
        if args[0] == "sysctl":
            return Proc("69\ntotal = 12288.00M  used = 10549.25M  free = 1738.75M  (encrypted)\n")
        script = args[-1]
        if script.endswith("--list"):
            return Proc(LIST)
        head = "3.43 2.92 2.60 2/2249 24705\ncpu  %s\n%s 4.0\n4\n@@\n" % (
            " ".join(map(str, self.stat)), self.uptime)
        self.stat = [v + d for v, d in zip(self.stat, (100, 0, 100, 200, 0))]
        frames = self.frames.pop(0) if self.frames else []
        return Proc(head + (latency(frames) if "--latency" in script else ""))


class ParsingTests(unittest.TestCase):
    def test_cputime_formats(self):
        self.assertAlmostEqual(pl.parse_cputime("377:04.55"), 377 * 60 + 4.55)
        self.assertEqual(pl.parse_cputime("1:02:03"), 3723)
        self.assertEqual(pl.parse_cputime("2-01:02:03"), 2 * 86400 + 3723)

    def test_ps_finds_qemu_and_the_bot_only(self):
        found = pl.parse_ps(FakeRun().ps)
        self.assertEqual(set(found), {"qemu", "bot"})
        self.assertEqual(found["bot"], {"74902": (59.26, 361472)})

    def test_cpu_deltas_pair_up_per_pid(self):
        run = FakeRun()
        run.ps = "1 0:10.00 1024 qemu-system-a\n2 0:50.00 1024 qemu-system-b\n"
        clock = iter([0.0, 10.0])
        sampler = pl.Sampler("adb", "s", "p", run=run, clock=lambda: next(clock))
        sampler.sample()
        run.ps = "1 0:15.00 2048 qemu-system-a\n3 0:01.00 1024 qemu-system-c\n"   # 2 exited, 3 new
        qemu = sampler.sample()["procs"]["qemu"]
        self.assertEqual(qemu, {"rss_mb": 3, "cpu_pct": 50.0})      # only pid 1: 5 s in 10 s

    def test_a_guest_counter_going_back_gives_no_cpu_figure(self):
        run = FakeRun()
        sampler = pl.Sampler("adb", "s", "com.checkbox.minershminer", run=run)
        sampler.sample()
        run.stat = [10, 0, 10, 2000, 0]                     # busy fell (guest reboot), total grew
        self.assertNotIn("cpu_pct", sampler.sample()["guest"])

    def test_report_reads_a_directory_with_glob_characters(self):
        with tempfile.TemporaryDirectory() as base:
            d = os.path.join(base, "logs[1]")
            os.makedirs(d)
            now = time.time()
            pl.append(pl.day_path(d, now), {"ts": now, "frames": {"fps": 57.5}})
            self.assertIn("57.5", pl.report(d, 1, 60, now=now + 1))
            pl.append(pl.day_path(d, now), {"ts": now, "frames": {"fps": 0.0}})
            row = pl.report(d, 1, 60, now=now + 1).splitlines()[1].split()
            self.assertEqual(row[3:5], ["0.0", "0.0"])   # median (lower middle) and min include 0.0; before: 57.5

    def test_non_finite_interval_is_rejected(self):
        with self.assertRaises(SystemExit):
            pl.main(["--interval", "nan", "--report"])

    def test_the_blast_surfaceview_layer_is_chosen(self):
        self.assertEqual(pl.find_layer(LIST, "com.checkbox.minershminer"), LAYER)
        self.assertIsNone(pl.find_layer("nothing here", "com.checkbox.minershminer"))

    def test_latency_drops_empty_and_pending_rows(self):
        refresh, presents = pl.parse_latency(latency([10, 27, 44]))
        self.assertEqual(refresh, 16666666)
        self.assertEqual(presents, [10e6, 27e6, 44e6])           # the actual-present column

    def test_proc_stat_ignores_the_guest_columns(self):
        self.assertEqual(pl.parse_proc_stat("cpu 100 0 100 800 0 0 0 0 50 10"), (200, 1000))

    def test_frame_stats_and_skip_of_counted_frames(self):
        presents = [int(t * 1e6) for t in (1, 18, 35, 52, 121, 138)]
        s = pl.frame_stats(presents)
        self.assertEqual((s["frames"], s["max_ms"], s["slow"], s["stall"]), (6, 69.0, 1, 1))
        later = pl.frame_stats(presents, after_ns=int(52e6))
        self.assertEqual(later["frames"], 2)                 # 121 and 138, measured from 52
        self.assertEqual(later["max_ms"], 69.0)
        self.assertEqual(pl.frame_stats(presents, after_ns=int(138e6)), {"frames": 0})


class SamplerTests(unittest.TestCase):
    def test_two_samples_give_deltas_and_only_new_frames(self):
        run = FakeRun()
        run.frames = [list(range(1000, 1170, 17)), list(range(1153, 1300, 17))]
        clock = iter([100.0, 115.0])
        sampler = pl.Sampler("adb", "127.0.0.1:5555", "com.checkbox.minershminer",
                             run=run, clock=lambda: next(clock))
        run.uptime = "1.20"                                  # newest present 1.153 s
        first = sampler.sample()
        self.assertEqual(first["frames"]["frames"], 10)
        self.assertEqual(first["frames"]["newest_age_ms"], 47)   # actual-present column
        self.assertNotIn("cpu_pct", first["guest"])
        second = sampler.sample()
        self.assertEqual(second["frames"]["frames"], 8)      # 1153 was counted already
        self.assertEqual(second["guest"]["cpu_pct"], 200.0)  # 200 busy of 400 jiffies, 4 cores
        self.assertEqual(second["procs"]["qemu"]["cpu_pct"], 0.0)
        if hasattr(os, "getloadavg"):
            self.assertEqual(len(second["host"]["load"]), 3)
        self.assertTrue(all(c[:3] == ["adb", "-s", "127.0.0.1:5555"] for c in run.calls
                            if c[0] == "adb"))

    def test_lost_layer_is_resolved_again(self):
        run = FakeRun()
        run.frames = [[], list(range(1000, 1100, 17))]
        sampler = pl.Sampler("adb", "s", "com.checkbox.minershminer", run=run)
        self.assertEqual(sampler.sample()["frames"]["frames"], 0)
        self.assertIsNone(sampler.layer)
        self.assertEqual(sampler.sample()["frames"]["frames"], 6)
        self.assertEqual(sum(1 for c in run.calls if c[-1].endswith("--list")), 2)

    def test_an_adb_error_does_not_recount_frames_of_the_same_layer(self):
        # Review (crq #60): the layer is looked up again after an error; the
        # same layer keeps its watermark, so overlapping windows count once.
        run = FakeRun()
        run.frames = [list(range(1000, 1170, 17)), list(range(1000, 1300, 17))]
        sampler = pl.Sampler("adb", "s", "com.checkbox.minershminer", run=run)
        self.assertEqual(sampler.sample()["frames"]["frames"], 10)
        sampler.layer = None                                 # as after an adb error
        self.assertEqual(sampler.sample()["frames"]["frames"], 8)
        run.frames = [list(range(10, 100, 17))]              # clock went back: count all
        self.assertEqual(sampler.sample()["frames"]["frames"], 6)

    def test_adb_failure_is_logged_not_raised(self):
        def run(args, **_kw):
            if args[0] == "adb":
                raise subprocess.TimeoutExpired(args, 10)
            return FakeRun()(args)
        rec = pl.Sampler("adb", "s", "p", run=run).sample()
        self.assertIn("error", rec["guest"])
        self.assertNotIn("frames", rec)


class FileTests(unittest.TestCase):
    def test_append_prune_and_report(self):
        with tempfile.TemporaryDirectory() as d:
            now = time.time()
            old = os.path.join(d, "perf-2000-01-01.jsonl")
            open(old, "w").close()
            for i in range(4):
                pl.append(pl.day_path(d, now), {
                    "ts": now - 60 * i, "host": {"load": [3.0, 3, 3]},
                    "procs": {"qemu": {"cpu_pct": 120.0}}, "guest": {"cpu_pct": 110.0},
                    "frames": {"fps": 58.0 - i, "p95_ms": 20.0, "max_ms": 36.0 + i, "stall": i}})
            pl.prune(d, 14, now)
            self.assertFalse(os.path.exists(old))
            text = pl.report(d, 1, 60, now=now + 1)
            self.assertIn("55.0", text)                      # min fps
            self.assertIn("39", text)                        # max interval
            lines = open(pl.day_path(d, now)).read().splitlines()
            self.assertEqual(len(lines), 4)
            json.loads(lines[0])


if __name__ == "__main__":
    unittest.main()
