"""Frame-timed input probe: does the game read touches per rendered frame?

Owner 2026-12-14: "make the stream based probe, experimenting with that ...
Leave notes on key findings so that future testing may consider the
mechanism. Make a note of performance load for future reference."

tools/input_timing_probe.py reads end states only. This tool watches every
frame the guest produces through the emulator's server-streaming
`streamScreenshot` (each Image carries `seq`, gap = dropped frames, and
`timestampUs`, the emulator's Unix-time estimate of when the guest produced
the frame; the emulator runs on this host, so it shares time.time()).

Phases (bomb panel open, a bomb selected, NOTHING else sending input):
  stream   read-only: frame rate, interval jitter, dropped seq, delivery
           latency, changed-content share, and CPU load of the emulator
           (qemu) and of this process, against a baseline without a stream.
  react    hold a slot H ms: does the selection appear before the UP
           (acts on DOWN) or only after it (acts on UP), and how many frames
           after the touch?
  phase    a short press (P ms) sent at a random offset from the predicted
           next frame: if the game samples touch state once per frame, success
           depends on the offset, not only on P.
  gap      two reliable presses G ms apart at random offsets: does the second
           drop depend on whether a frame boundary falls inside the gap?

Touches go straight over gRPC (identifier 0), never through core/tapper; the
panel gate, slot reader, settle and restore are input_timing_probe's.

Usage (saturn, the bot's venv; touch phases only in a hold window):
  python tools/frame_stream_probe.py --phases stream --seconds 10
  python tools/frame_stream_probe.py --phases react,phase,gap --out ~/scratch/obs/frame_probe.jsonl
"""
import argparse
import json
import math
import random
import statistics
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from features import bomb_select  # noqa: E402
import input_timing_probe as itp  # noqa: E402

W, H = 900, 1600
FRAME_MAX_AGE_S = 0.25     # an older stream frame (static screen, or a dead stream) is replaced by a fresh capture
GOLD_RGB = np.array(bomb_select.GOLD[::-1], np.int16)     # the stream is RGB888
X1, Y1, X2, Y2 = bomb_select.PANEL


# ---------------------------------------------------------------- the stream

def _varint(buf, pos):
    out = shift = 0
    while True:
        b = buf[pos]
        pos += 1
        out |= (b & 0x7F) << shift
        if b < 0x80:
            return out, pos
        shift += 7


def scan_image(buf):
    """Image -> (seq, timestamp_us, pixel offset, pixel size, width, height)
    without copying the pixels (field 4 stays a slice of `buf`)."""
    mv = memoryview(buf)
    pos, seq, ts, off, size, w, h = 0, 0, 0, 0, 0, 0, 0
    while pos < len(mv):
        key, pos = _varint(mv, pos)
        number, wire = key >> 3, key & 7
        if wire == 0:
            val, pos = _varint(mv, pos)
            if number == 5:
                seq = val
            elif number == 6:
                ts = val
        elif wire == 2:
            n, pos = _varint(mv, pos)
            if number == 4:
                off, size = pos, n
            elif number == 1:                              # ImageFormat: width 3, height 4
                fpos, fend = pos, pos + n
                while fpos < fend:
                    k, fpos = _varint(mv, fpos)
                    if k & 7 == 0:
                        v, fpos = _varint(mv, fpos)
                        if k >> 3 == 3:
                            w = v
                        elif k >> 3 == 4:
                            h = v
                    elif k & 7 == 2:
                        m, fpos = _varint(mv, fpos)
                        fpos += m
                    else:
                        raise ValueError("unexpected ImageFormat wire type")
            pos += n
        elif wire in (1, 5):
            pos += 8 if wire == 1 else 4
        else:
            raise ValueError(f"wire type {wire}")
    return seq, ts, off, size, w, h


def crop_slot(pixels, w, h, slots=itp.SLOTS):
    """The selected slot in an RGB888 frame (only the panel crop is read)."""
    if (w, h) != (W, H):
        return None
    arr = np.frombuffer(pixels, np.uint8).reshape(h, w, 3)
    crop = arr[Y1:Y2, X1:X2].astype(np.int16)
    mask = (np.abs(crop - GOLD_RGB).max(axis=2) <= bomb_select.TOL).astype(np.uint8)
    n, _l, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n <= 1:
        return None
    best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    if stats[best, cv2.CC_STAT_AREA] < bomb_select.MIN_AREA:
        return None
    return itp.slot_of((cents[best][0] + X1, cents[best][1] + Y1), slots)


class FrameStream:
    """A server stream of RGB888 frames on its own channel; a reader thread
    keeps (seq, ts, recv, slot, sig) per frame and the latest raw frame."""

    def __init__(self, client, keep=20000, fallback=None):
        self.client = client
        self.fallback = fallback            # fresh unary capture when the newest stream frame is stale
        self.frames = deque(maxlen=keep)    # (seq, ts_s, recv_s, slot, sig)
        self.latest = None                  # (ts_s, bytes, off, w, h, recv_s)
        self.error = None
        self.cpu_s = 0.0                    # reader thread time (thread_time)
        self._call = None
        self._thread = None
        self.cond = threading.Condition()

    def start(self):
        stub = self.client._channel.unary_stream(itp_service("streamScreenshot"))
        from core import emu_grpc
        self._call = stub(emu_grpc.encode_image_format_rgb888(), metadata=self.client._metadata)
        self._thread = threading.Thread(target=self._run, daemon=True, name="frame-stream")
        self._thread.start()

    def _run(self):
        t0 = time.thread_time()
        try:
            for msg in self._call:
                recv = time.time()
                seq, ts, off, size, w, h = scan_image(msg)
                if not w or size != w * h * 3:
                    continue                                   # an empty frame (display off)
                px = memoryview(msg)[off:off + size]
                slot = crop_slot(px, w, h)
                sig = bytes(px[::40009])                       # ~108 samples: changed content
                with self.cond:
                    self.frames.append((seq, ts / 1e6, recv, slot, sig))
                    self.latest = (ts / 1e6, msg, off, w, h, recv)
                    self.cond.notify_all()
                self.cpu_s = time.thread_time() - t0
        except Exception as e:                                 # cancelled on close, or a real error
            if self._call is not None and not getattr(self, "_closing", False):
                self.error = repr(e)
            with self.cond:
                self.cond.notify_all()

    def close(self):
        self._closing = True
        if self._call is not None:
            self._call.cancel()
        if self._thread:
            self._thread.join(2)

    def latest_bgr(self):
        """A fresh frame as a BGR array (for the panel gate, settle check and restore):
        the newest stream frame when it arrived within FRAME_MAX_AGE_S and the stream is
        alive, else a fresh capture from `fallback`; never a stale picture."""
        with self.cond:
            latest, error = self.latest, self.error
        if latest is None or error or time.time() - latest[5] > FRAME_MAX_AGE_S:
            if self.fallback is None:
                raise RuntimeError(f"no fresh stream frame (stream error: {error})")
            return self.fallback()
        _ts, msg, off, w, h, _recv = latest
        rgb = np.frombuffer(memoryview(msg)[off:off + w * h * 3], np.uint8).reshape(h, w, 3)
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    def frame_after(self, t, timeout=1.0):
        """The first frame produced at or after wall time t: (seq, ts, recv, slot, sig)."""
        end = time.time() + timeout
        with self.cond:
            while True:
                cand = [f for f in self.frames if f[1] >= t]
                if cand:
                    return cand[0]
                left = end - time.time()
                if left <= 0 or self.error:
                    return None
                self.cond.wait(left)

    def slot_at(self, t, timeout=1.0):
        """The selected slot on the newest frame produced >= t (waits for one)."""
        f = self.frame_after(t, timeout)
        if f is None:
            return None
        self.wait_until_ts(f[1] + 0.001, timeout)
        with self.cond:
            return self.frames[-1][3]

    def wait_until_ts(self, t, timeout=1.0):
        end = time.time() + timeout
        with self.cond:
            while not (self.frames and self.frames[-1][1] >= t):
                left = end - time.time()
                if left <= 0:
                    return False
                self.cond.wait(left)
        return True

    def grid(self, n=90):
        """(period, anchor): median frame interval of the last n frames and
        the newest frame time; None when there are too few."""
        with self.cond:
            ts = [f[1] for f in list(self.frames)[-n:]]
        d = [b - a for a, b in zip(ts, ts[1:]) if 0 < b - a < 0.05]
        if len(d) < 10:
            return None
        return statistics.median(d), ts[-1]


def itp_service(method):
    from core import emu_grpc
    return emu_grpc.SERVICE + method


def next_boundary(grid, after):
    period, anchor = grid
    k = math.ceil((after - anchor) / period)
    return anchor + k * period


# ---------------------------------------------------------------- load

def qemu_pid():
    out = subprocess.run(["pgrep", "-f", "qemu-system"], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


def proc_cpu_s(pid):
    """Cumulative CPU seconds of a process (ps TIME, [[dd-]hh:]mm:ss.cc)."""
    if pid is None:
        return None
    t = subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    if not t:
        return None
    days = 0
    if "-" in t:
        d, t = t.split("-", 1)
        days = int(d)
    parts = [float(p) for p in t.split(":")]
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return days * 86400 + secs


def self_cpu_s():
    return time.process_time()          # user + system CPU of this process (portable; no `resource` on Windows)


def pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q / 100.0 * len(xs)))]


# ---------------------------------------------------------------- phases

class Experiment:
    def __init__(self, client, stream, log=print, out=None):
        self.client, self.stream, self.log, self.out = client, stream, log, out
        self.probe = itp.Probe(client, stream.latest_bgr, log=log, out=None,
                               clock=time.time, sleep=time.sleep)

    def check_stream(self):
        """A dead stream must stop the run, not turn every trial into 'unreadable'."""
        if self.stream.error:
            raise RuntimeError(f"frame stream failed: {self.stream.error}")

    def record(self, row):
        if self.out is not None:
            self.out.write(json.dumps(row) + "\n")
            self.out.flush()

    def load(self, seconds, pid):
        """Baseline (no stream) and streaming CPU over `seconds` each."""
        def window(active):
            q0, s0, w0 = proc_cpu_s(pid), self_cpu_s(), time.time()
            n0 = len(self.stream.frames) if active else 0
            time.sleep(seconds)
            q1, s1, w1 = proc_cpu_s(pid), self_cpu_s(), time.time()
            wall = w1 - w0
            return {"qemu_pct": None if q0 is None else round(100 * (q1 - q0) / wall, 1),
                    "self_pct": round(100 * (s1 - s0) / wall, 1),
                    "frames": (len(self.stream.frames) - n0) if active else 0, "wall_s": round(wall, 2)}
        return window

    def stream_stats(self, since):
        with self.stream.cond:              # the reader thread appends concurrently: copy under its lock
            snapshot = list(self.stream.frames)
        fr = [f for f in snapshot if f[2] >= since]
        if len(fr) < 3:
            return {"frames": len(fr), "error": self.stream.error}
        # (the error is also reported below for longer runs)
        ts = [f[1] for f in fr]
        iv = [(b - a) * 1000 for a, b in zip(ts, ts[1:])]
        lat = [(f[2] - f[1]) * 1000 for f in fr]
        seqs = [f[0] for f in fr]
        dropped = sum(max(0, b - a - 1) for a, b in zip(seqs, seqs[1:]))
        changed = sum(1 for a, b in zip(fr, fr[1:]) if a[4] != b[4])
        span = ts[-1] - ts[0]
        period = statistics.median(iv)
        resid = [((t - ts[0]) / (period / 1000) % 1.0) for t in ts]
        return {"frames": len(fr), "fps": round((len(fr) - 1) / span, 1) if span > 0 else None,
                "interval_ms_p5_50_95": [round(pct(iv, q), 2) for q in (5, 50, 95)],
                "interval_ms_max": round(max(iv), 1), "seq_dropped": dropped,
                "latency_ms_p50_95": [round(pct(lat, q), 1) for q in (50, 95)],
                "changed_share": round(changed / (len(fr) - 1), 3),
                "phase_spread": round(statistics.pstdev([min(r, 1 - r) for r in resid]), 3),
                "seq_span": seqs[-1] - seqs[0], "error": self.stream.error}

    def react(self, reps, hold_ms):
        """Hold a slot: when does the selection appear relative to DOWN and UP?"""
        rows = []
        for r in range(reps):
            self.check_stream()
            start = self.probe.selected() or self.probe.names[0]
            self.probe.ensure(start)
            target = self.probe.others(start, 1)[0]
            self.probe.settled_on(start)
            x, y = itp.SLOTS[target]
            t_down = time.time()
            try:
                self.client.touch(x, y, True)
                itp.wait_until(t_down + hold_ms / 1000.0, time.time, time.sleep)
            finally:
                t_up0 = time.time()
                itp.lift(self.client, x, y, time.sleep)
                t_up = time.time()
            self.probe.last_lift = t_up
            self.stream.wait_until_ts(t_up + 0.4, 1.5)
            self.check_stream()
            with self.stream.cond:
                fr = [f for f in self.stream.frames if f[1] >= t_down - 0.05]
            first = next((f for f in fr if f[1] >= t_down and f[3] == target), None)
            # frame-steps: distinct-content frames between the DOWN and the first selected frame
            steps = None
            if first is not None:
                mid = [f for f in fr if t_down <= f[1] <= first[1]]
                steps = sum(1 for a, b in zip(mid, mid[1:]) if a[4] != b[4])
            row = {"phase": "react", "rep": r, "hold_ms": hold_ms, "target": target,
                   "down": t_down, "up": t_up0, "first_sel_ts": first[1] if first else None,
                   "after_down_ms": round((first[1] - t_down) * 1000, 1) if first else None,
                   "after_up_ms": round((first[1] - t_up0) * 1000, 1) if first else None,
                   "changed_frames_to_sel": steps}
            rows.append(row)
            self.record(row)
        got = [r for r in rows if r["first_sel_ts"] is not None]
        before_up = sum(1 for r in got if r["after_up_ms"] < 0)
        self.log(f"react hold {hold_ms} ms: selection seen {len(got)}/{reps}; before the UP {before_up}"
                 f"; after DOWN p50 {pct([r['after_down_ms'] for r in got], 50)} ms"
                 f", after UP p50 {pct([r['after_up_ms'] for r in got], 50)} ms")
        return rows

    def timed_trials(self, kind, reps, press_ms, gap_ms, bins):
        """`phase`: one press of press_ms whose DOWN is at a random offset from
        the predicted next frame. `gap`: two presses (the second after gap_ms)
        whose second DOWN is at a random offset. Success comes from the stream
        0.35 s later."""
        rows = []
        for r in range(reps):
            self.check_stream()
            start = self.probe.selected() or self.probe.names[0]
            self.probe.ensure(start)
            a, b = self.probe.others(start, 2)
            self.probe.settled_on(start)
            g = self.stream.grid()
            if g is None:
                raise RuntimeError(f"no frame grid (stream {self.stream.error})")
            period = g[0]
            off = random.random() * period
            # the touch that is timed: the only DOWN (phase) or the second DOWN (gap)
            lead = 0.0 if kind == "phase" else (press_ms + gap_ms) / 1000.0
            t_key = next_boundary(g, time.time() + lead + 0.03) + off
            t_first = t_key - lead
            itp.wait_until(t_first, time.time, time.sleep)
            d1 = time.time()
            u1 = itp.press(self.client, itp.SLOTS[a], press_ms, time.time, time.sleep)
            d2 = u2 = None
            if kind == "gap":
                itp.wait_until(u1 + gap_ms / 1000.0, time.time, time.sleep)
                d2 = time.time()
                u2 = itp.press(self.client, itp.SLOTS[b], press_ms, time.time, time.sleep)
            self.probe.last_lift = u2 or u1
            end = self.stream.slot_at((u2 or u1) + 0.35, 1.5)
            self.check_stream()                 # a stream that died during the wait stops the run
            if kind == "phase":
                outcome = "ok" if end == a else "unreadable" if end is None else "missed" if end == start else "other"
                key_down, key_up = d1, u1
            else:
                outcome = ("second_ok" if end == b else "second_dropped" if end == a
                           else "neither" if end == start else "unreadable" if end is None else "other")
                key_down, key_up = d2, u2
            # where the timed touch fell against the frame grid the stream actually showed
            g2 = self.stream.grid()
            ph_down = ((key_down - g2[1]) / g2[0]) % 1.0 if g2 else None
            spans = None
            if g2:
                # frame boundaries inside [key_down, key_up] (press) or [u1, d2] (gap)
                lo, hi = (key_down, key_up) if kind == "phase" else (u1, d2)
                spans = math.floor((hi - g2[1]) / g2[0]) - math.floor((lo - g2[1]) / g2[0])
            row = {"phase": kind, "rep": r, "press_ms": press_ms, "gap_ms": gap_ms if kind == "gap" else None,
                   "planned_offset_ms": round(off * 1000, 2), "period_ms": round(period * 1000, 3),
                   "down_phase": None if ph_down is None else round(ph_down, 3),
                   "boundaries_inside": spans, "from": start, "end": end, "outcome": outcome,
                   "late_ms": round((key_down - t_key) * 1000, 2),
                   "held_ms": round((key_up - key_down) * 1000, 2),
                   "gap_real_ms": round((d2 - u1) * 1000, 2) if d2 else None}
            rows.append(row)
            self.record(row)
        ok_key = "ok" if kind == "phase" else "second_ok"
        by_bin = {}
        for row in rows:
            if row["down_phase"] is None:
                continue
            k = min(bins - 1, int(row["down_phase"] * bins))
            n, s = by_bin.get(k, (0, 0))
            by_bin[k] = (n + 1, s + (row["outcome"] == ok_key))
        by_span = {}
        for row in rows:
            n, s = by_span.get(row["boundaries_inside"], (0, 0))
            by_span[row["boundaries_inside"]] = (n + 1, s + (row["outcome"] == ok_key))
        ok = sum(r["outcome"] == ok_key for r in rows)
        what = f"press {press_ms} ms" + (f", gap {gap_ms} ms" if kind == "gap" else "")
        self.log(f"{kind} ({what}): {ok}/{len(rows)} {ok_key}; by DOWN phase bin "
                 + " ".join(f"{k}:{s}/{n}" for k, (n, s) in sorted(by_bin.items()))
                 + "; by frame boundaries inside "
                 + " ".join(f"{k}:{s}/{n}" for k, (n, s) in sorted(by_span.items(), key=lambda kv: (kv[0] is None, kv[0]))))
        return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--device", default="emulator-5554")
    ap.add_argument("--phases", default="stream")
    ap.add_argument("--seconds", type=float, default=10.0, help="stream phase: each load window")
    ap.add_argument("--reps", type=int, default=60)
    ap.add_argument("--hold-ms", type=int, default=300)
    ap.add_argument("--press-ms", type=int, default=8, help="phase: the short press")
    ap.add_argument("--gap-press-ms", type=int, default=33, help="gap: each press (reliable)")
    ap.add_argument("--gap-ms", type=int, default=4)
    ap.add_argument("--bins", type=int, default=4)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    sys.setswitchinterval(0.0002)        # the spinning toucher must get the GIL back from the reader fast
    phases = [p.strip() for p in args.phases.split(",") if p.strip()]
    if not phases or any(p not in ("stream", "react", "phase", "gap") for p in phases):
        ap.error(f"--phases must list stream, react, phase and/or gap, got {args.phases!r}")
    if args.reps < 1 or min(args.hold_ms, args.press_ms, args.gap_press_ms, args.gap_ms) < 0:
        ap.error("--reps must be >= 1 and the durations >= 0")
    if args.seconds <= 0 or args.bins < 1:
        ap.error("--seconds must be > 0 and --bins >= 1")

    from core import emu_grpc
    client = emu_grpc.get_client(args.device)
    stream_client = emu_grpc.Client(client.endpoint, emu_grpc._import_grpc())
    out = open(Path(args.out).expanduser(), "a") if args.out else None
    stream = FrameStream(stream_client, fallback=client.screenshot)
    exp = Experiment(client, stream, log=lambda m: print(m), out=out)
    pid = qemu_pid()
    touching = any(p != "stream" for p in phases)
    original = None
    try:
        if "stream" in phases:
            window = exp.load(args.seconds, pid)
            base = window(False)
            print(f"baseline (no stream, {base['wall_s']} s): qemu {base['qemu_pct']}% self {base['self_pct']}%")
        t_on = time.time()
        stream.start()
        if not stream.wait_until_ts(t_on - 10, 3.0):
            print(f"ABORT: no frame from streamScreenshot ({stream.error})")
            return 2
        if "stream" in phases:
            on = window(True)
            st = exp.stream_stats(t_on + 0.5)
            row = {"phase": "stream", "baseline": base, "streaming": on, "stats": st,
                   "reader_cpu_s": round(stream.cpu_s, 2)}
            exp.record(row)
            print(f"streaming ({on['wall_s']} s): qemu {on['qemu_pct']}% self {on['self_pct']}%"
                  f" (reader thread {stream.cpu_s:.1f} s CPU in total); {json.dumps(st)}")
        if touching:
            first = stream.latest_bgr()
            centre = itp.frame_centre(first)
            if not itp.panel_open(first) or centre is None:
                print("ABORT: the bomb panel is not open with a selection")
                return 2
            original = (round(centre[0]), round(centre[1]))
            print(f"bomb panel open; selection at {original} ({itp.slot_of(centre) or 'unlisted'})")
            if "react" in phases:
                exp.react(min(args.reps, 20), args.hold_ms)
            if "phase" in phases:
                exp.timed_trials("phase", args.reps, args.press_ms, 0, args.bins)
            if "gap" in phases:
                exp.timed_trials("gap", args.reps, args.gap_press_ms, args.gap_ms, args.bins)
            st = exp.stream_stats(t_on + 0.5)
            print(f"stream during the run: {json.dumps(st)}")
    except itp.PanelGone as e:
        print(f"STOPPED: {e}; no further touches")
        return 3
    except RuntimeError as e:            # a changed selection, a retried lift, a dead stream
        print(f"STOPPED: {e}; no further trial touches")
        return 5
    finally:
        restored = True
        try:
            itp.recover_pending_lift(lambda m: print(m))
            if original is not None:
                restored = itp.restore(exp.probe, original, log=lambda m: print(m))
        finally:
            itp.recover_pending_lift(lambda m: print(m))
            stream.close()
            stream_client.close()
            if out:
                out.close()
    return 0 if restored else 4


if __name__ == "__main__":
    sys.exit(main())
