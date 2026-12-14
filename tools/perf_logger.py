"""Light, always-on log of machine load and the game's frame rate.

Owner 2026-12-14: "Can we easily keep logs of the load on the machine and the
frame rate over time?" ... "Build and set that up to collect some timings
under activity." Touch reliability depends on the game's frame interval (it
reads touches once per frame; docs/DEVELOPMENT_NOTES.md "Touch timing is per
frame"), so press and gap settings are judged against this log.

Every --interval seconds (default 15) one JSON line goes to
<out-dir>/perf-YYYY-MM-DD.jsonl (local date; files older than --keep-days are
removed):

  host   load averages; on macOS also free memory % and swap used (sysctl)
  procs  CPU % (cputime delta / wall) and RSS of the emulator (qemu) and the
         bot (python main.py), from one `ps`
  guest  emulator load averages and CPU % of all cores (/proc/stat delta)
  frames the game's own frame timings from SurfaceFlinger (`dumpsys
         SurfaceFlinger --latency <layer>`, actual present time of the last
         ~128 frames, about 2 s at 58 fps; frames already counted are
         skipped): fps, interval p50/p95/max, frames slower than 33 and 50 ms
         and the age of the newest frame (a stalled or hidden game).

One `adb shell` call per sample (~40 ms, read-only: cat and dumpsys, no input,
no screen capture) plus `ps` and `sysctl`. No images move, so the cost does
not depend on the screen; streamScreenshot at full size cost ~25 % of a core.

Usage (saturn, any Python 3, no bot imports):
  python3 tools/perf_logger.py                          # log until stopped
  python3 tools/perf_logger.py --once                   # one sample to stdout
  python3 tools/perf_logger.py --report --hours 6 --bucket 30
"""
import argparse
import datetime as dt
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = os.path.join(ROOT, "logs", "perf")
DEFAULT_PACKAGE = "com.checkbox.minershminer"
DEFAULT_SERIAL = "127.0.0.1:5555"
PENDING = 9223372036854775807      # SurfaceFlinger: frame not presented yet
SLOW_MS, STALL_MS = 33.0, 50.0
ADB_TIMEOUT_S = 10.0
PROCS = {"qemu": re.compile(r"qemu-system"),
         "bot": re.compile(r"python[0-9.]*\s+(\S*/)?main\.py(\s|$)")}


# ------------------------------------------------------------------ parsing

def percentile(values, q):
    """Nearest-rank percentile of a non-empty list."""
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, math.ceil(q / 100.0 * len(ordered)) - 1))
    return ordered[k]


def parse_cputime(text):
    """ps cputime ("377:04.55", "1:02:03", "2-01:02:03") -> seconds."""
    days = 0
    if "-" in text:
        d, text = text.split("-", 1)
        days = int(d)
    secs = 0.0
    for part in text.split(":"):
        secs = secs * 60 + float(part)
    return days * 86400 + secs


def parse_ps(text):
    """`ps -axo pid=,time=,rss=,command=` -> {name: {pid: (cpu_s, rss_kb)}}
    for PROCS (the bot has one process, qemu one; several are kept apart so
    CPU deltas pair up per pid)."""
    found = {}
    for line in text.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        pid, cputime, rss, command = parts
        for name, pattern in PROCS.items():
            if pattern.search(command):
                try:
                    cpu, kb = parse_cputime(cputime), int(rss)
                except ValueError:
                    continue
                found.setdefault(name, {})[pid] = (cpu, kb)
    return found


def find_layer(list_text, package):
    """The game's buffer layer from `dumpsys SurfaceFlinger --list`: the
    SurfaceView (BLAST) layer of the package (only it has frame timings)."""
    best = None
    for line in list_text.splitlines():
        line = line.strip()
        if package not in line or line.startswith("Background for"):
            continue
        if line.startswith("SurfaceView[") and "(BLAST)" in line:
            return line
        if best is None and "(BLAST)" in line:
            best = line
    return best


def parse_latency(text):
    """`dumpsys SurfaceFlinger --latency` -> (refresh_ns, [actual present ns])."""
    lines = text.strip().splitlines()
    if not lines:
        return None, []
    try:
        refresh = int(lines[0].strip())
    except ValueError:
        return None, []
    presents = []
    for line in lines[1:]:
        cols = line.split()
        if len(cols) != 3:
            continue
        try:
            t = int(cols[1])
        except ValueError:
            continue
        if 0 < t < PENDING:
            presents.append(t)
    return refresh, sorted(set(presents))


def frame_stats(presents, after_ns=0):
    """Stats of the frames presented after after_ns (frames already counted
    by the previous sample are skipped; the first new frame's interval is
    measured from the frame before it)."""
    fresh = [i for i, t in enumerate(presents) if t > after_ns]
    if not fresh:
        return {"frames": 0}
    start = max(0, fresh[0] - 1)
    window = presents[start:]
    gaps = [(b - a) / 1e6 for a, b in zip(window, window[1:])]
    out = {"frames": len(fresh)}
    if gaps:
        span_s = (window[-1] - window[0]) / 1e9
        out.update({
            "span_s": round(span_s, 3),
            "fps": round(len(gaps) / span_s, 1) if span_s > 0 else None,
            "p50_ms": round(percentile(gaps, 50), 1),
            "p95_ms": round(percentile(gaps, 95), 1),
            "max_ms": round(max(gaps), 1),
            "slow": sum(g > SLOW_MS for g in gaps),
            "stall": sum(g > STALL_MS for g in gaps),
        })
    return out


def parse_proc_stat(line):
    """First /proc/stat line -> (busy, total) jiffies. Only the first eight
    columns: guest and guest_nice are already inside user and nice."""
    vals = [int(v) for v in line.split()[1:9]]
    idle = vals[3] + (vals[4] if len(vals) > 4 else 0)      # idle + iowait
    return sum(vals) - idle, sum(vals)


# ------------------------------------------------------------------ sampling

class Sampler:
    def __init__(self, adb, serial, package, run=subprocess.run, clock=time.time):
        self.adb, self.serial, self.package = adb, serial, package
        self.run, self.clock = run, clock
        self.layer = None
        self.counted_layer = None       # layer whose frames last_present refers to
        self.last_present = 0
        self.last_stat = None
        self.last_ps = None             # (wall, {name: {pid: (cpu_s, rss_kb)}})
        self.cores = None

    def _cmd(self, args, timeout=ADB_TIMEOUT_S):
        res = self.run(args, capture_output=True, text=True, timeout=timeout)
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout or "").strip()[:200] or f"exit {res.returncode}")
        return res.stdout

    def _shell(self, script):
        return self._cmd([self.adb, "-s", self.serial, "shell", script])

    def host(self):
        out = {}
        try:
            out["load"] = [round(v, 2) for v in os.getloadavg()]
        except (OSError, AttributeError):                 # no getloadavg on Windows
            pass
        if sys.platform == "darwin":
            try:
                text = self._cmd(["sysctl", "-n", "kern.memorystatus_level", "vm.swapusage"], 5)
                lines = text.strip().splitlines()
                out["mem_free_pct"] = int(lines[0])
                m = re.search(r"used = ([0-9.]+)M", lines[1]) if len(lines) > 1 else None
                if m:
                    out["swap_used_mb"] = round(float(m.group(1)))
            except (RuntimeError, OSError, ValueError, IndexError, subprocess.SubprocessError):
                pass
        return out

    def procs(self, now):
        found = parse_ps(self._cmd(["ps", "-axo", "pid=,time=,rss=,command="], 5))
        out = {}
        then, old = self.last_ps if self.last_ps else (None, {})
        for name, pids in found.items():
            entry = {"rss_mb": round(sum(kb for _c, kb in pids.values()) / 1024)}
            prev = old.get(name, {})
            # CPU only over pids seen in both samples (a new or exited pid has no delta)
            deltas = [cpu - prev[pid][0] for pid, (cpu, _kb) in pids.items()
                      if pid in prev and cpu >= prev[pid][0]]
            if deltas and then is not None and now > then:
                entry["cpu_pct"] = round(100.0 * sum(deltas) / (now - then), 1)
            out[name] = entry
        self.last_ps = (now, found)
        return out

    def _resolve_layer(self):
        """Find the game's layer. The count watermark survives when the same
        layer comes back (after an adb error); a new layer starts afresh."""
        self.layer = find_layer(self._shell("dumpsys SurfaceFlinger --list"), self.package)
        if self.layer is not None and self.layer != self.counted_layer:
            self.counted_layer = self.layer
            self.last_present = 0
        return self.layer

    def guest_and_frames(self):
        if self.layer is None and self._resolve_layer() is None:
            frames_cmd = "true"
        else:
            frames_cmd = "dumpsys SurfaceFlinger --latency '%s'" % self.layer.replace("'", "")
        script = ("cat /proc/loadavg; head -1 /proc/stat; cat /proc/uptime; "
                  "grep -c ^processor /proc/cpuinfo; echo @@; " + frames_cmd)
        head, _, latency = self._shell(script).partition("@@")
        lines = head.strip().splitlines()
        guest = {"load": [float(v) for v in lines[0].split()[:3]]}
        stat = parse_proc_stat(lines[1])
        uptime_ns = int(float(lines[2].split()[0]) * 1e9)
        self.cores = int(lines[3])
        if self.last_stat and stat[1] > self.last_stat[1] and stat[0] >= self.last_stat[0]:
            busy = stat[0] - self.last_stat[0]
            guest["cpu_pct"] = round(100.0 * self.cores * busy / (stat[1] - self.last_stat[1]), 1)
        guest["cores"] = self.cores
        self.last_stat = stat
        if self.layer is None:
            return guest, {"error": "game layer not found"}
        _refresh, presents = parse_latency(latency)
        if not presents:                        # layer gone (activity restarted) or idle
            self.layer = None
            return guest, {"frames": 0, "note": "no frame timings; layer re-resolved next sample"}
        if presents[-1] < self.last_present:   # guest clock restarted (emulator reboot)
            self.last_present = 0
        frames = frame_stats(presents, self.last_present)
        frames["newest_age_ms"] = round(max(0, uptime_ns - presents[-1]) / 1e6)
        self.last_present = presents[-1]
        return guest, frames

    def sample(self):
        now = self.clock()
        rec = {"ts": round(now, 3), "time": dt.datetime.fromtimestamp(now).isoformat(timespec="seconds")}
        rec["host"] = self.host()
        try:
            rec["procs"] = self.procs(now)
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
            rec["procs"] = {"error": str(exc)[:200]}
        try:
            rec["guest"], rec["frames"] = self.guest_and_frames()
        except (RuntimeError, OSError, ValueError, IndexError, subprocess.SubprocessError) as exc:
            rec["guest"] = {"error": str(exc)[:200]}
            self.layer = None
        return rec


# ------------------------------------------------------------------ files

def day_path(out_dir, when):
    return os.path.join(out_dir, "perf-%s.jsonl" % dt.datetime.fromtimestamp(when).strftime("%Y-%m-%d"))


def prune(out_dir, keep_days, now):
    cutoff = dt.date.fromtimestamp(now) - dt.timedelta(days=keep_days)
    for path in glob.glob(os.path.join(glob.escape(out_dir), "perf-*.jsonl")):
        m = re.search(r"perf-(\d{4}-\d{2}-\d{2})\.jsonl$", path)
        if m and dt.date.fromisoformat(m.group(1)) < cutoff:
            os.remove(path)


def append(path, rec):
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, separators=(",", ":")) + "\n")


def report(out_dir, hours, bucket_min, now=None):
    """Per-bucket summary of the last `hours` of samples."""
    now = now or time.time()
    start = now - hours * 3600
    rows = []
    for path in sorted(glob.glob(os.path.join(glob.escape(out_dir), "perf-*.jsonl"))):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("ts", 0) >= start:
                    rows.append(rec)
    buckets = {}
    for rec in rows:
        key = int(rec["ts"] // (bucket_min * 60))
        buckets.setdefault(key, []).append(rec)
    lines = ["%-16s %4s %6s %6s %6s %6s %5s %6s %6s %6s" % (
        "from", "n", "fps", "minfps", "p95ms", "maxms", "stall", "load1", "qemu%", "guest%")]
    for key in sorted(buckets):
        recs = buckets[key]
        fr = [r.get("frames", {}) for r in recs]
        fps = [f["fps"] for f in fr if f.get("fps") is not None]
        p95 = [f["p95_ms"] for f in fr if "p95_ms" in f]
        mx = [f["max_ms"] for f in fr if "max_ms" in f]
        load = [r["host"]["load"][0] for r in recs if r.get("host", {}).get("load")]
        qemu = [r["procs"]["qemu"]["cpu_pct"] for r in recs
                if "cpu_pct" in r.get("procs", {}).get("qemu", {})]
        guest = [r["guest"]["cpu_pct"] for r in recs if "cpu_pct" in r.get("guest", {})]

        def med(v):
            return "%.1f" % percentile(v, 50) if v else "-"
        lines.append("%-16s %4d %6s %6s %6s %6s %5d %6s %6s %6s" % (
            dt.datetime.fromtimestamp(key * bucket_min * 60).strftime("%m-%d %H:%M"), len(recs),
            med(fps), "%.1f" % min(fps) if fps else "-", med(p95), "%.0f" % max(mx) if mx else "-",
            sum(f.get("stall", 0) for f in fr), med(load), med(qemu), med(guest)))
    return "\n".join(lines)


def find_adb(explicit):
    if explicit:
        return explicit
    sdk = os.path.expanduser("~/Library/Android/sdk/platform-tools/adb")
    return shutil.which("adb") or (sdk if os.path.exists(sdk) else "adb")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--interval", type=float, default=15.0, help="seconds between samples (default 15)")
    ap.add_argument("--out-dir", default=DEFAULT_OUT)
    ap.add_argument("--keep-days", type=int, default=14)
    ap.add_argument("--serial", default=os.environ.get("OBELISK_PERF_SERIAL", DEFAULT_SERIAL))
    ap.add_argument("--package", default=DEFAULT_PACKAGE)
    ap.add_argument("--adb", default=None)
    ap.add_argument("--once", action="store_true", help="take two samples 2 s apart (CPU %% needs a delta), print the second, exit")
    ap.add_argument("--report", action="store_true", help="summarise the log instead of sampling")
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--bucket", type=int, default=60, help="report bucket in minutes")
    args = ap.parse_args(argv)
    if not math.isfinite(args.interval) or not math.isfinite(args.hours) \
            or args.interval < 1 or args.keep_days < 1 or args.bucket < 1 or args.hours <= 0:
        ap.error("--interval >= 1, --keep-days >= 1, --bucket >= 1, --hours > 0")
    if args.report:
        print(report(args.out_dir, args.hours, args.bucket))
        return 0
    sampler = Sampler(find_adb(args.adb), args.serial, args.package)
    if args.once:
        sampler.sample()
        time.sleep(2.0)
        print(json.dumps(sampler.sample(), indent=1))
        return 0
    try:
        os.nice(10)
    except (OSError, AttributeError):
        pass
    os.makedirs(args.out_dir, exist_ok=True)
    sampler.sample()                                    # primes the CPU deltas
    next_at = time.monotonic() + args.interval
    last_prune = 0.0
    while True:
        time.sleep(max(0.0, next_at - time.monotonic()))
        next_at += args.interval
        if next_at < time.monotonic():                  # slept through (machine asleep): no burst
            next_at = time.monotonic() + args.interval
        try:
            rec = sampler.sample()
            append(day_path(args.out_dir, rec["ts"]), rec)
            if rec["ts"] - last_prune > 3600:
                prune(args.out_dir, args.keep_days, rec["ts"])
                last_prune = rec["ts"]
        except Exception as exc:                        # one bad sample never ends the log
            print("%s sample failed: %s: %s" % (time.strftime("%Y-%m-%d %H:%M:%S"),
                                                 type(exc).__name__, exc), file=sys.stderr, flush=True)


if __name__ == "__main__":
    sys.exit(main())
