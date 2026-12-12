"""Per-tick resource recorder for the inverted transmute hold tests (read only).

Owner 2026-12-12 (via the coordinator): on low floors the collected-resources
panel updates exactly once per tick, so each tick shows whether the
Transmuter (bars) and Bomb of Plenty (a big ore jump) applied:

  ore up, bars up      both applied
  ore up, bars not     the Transmuter missed that rock set
  bars gone for a few s the Transmuter missed for several ticks
  small ore jump       Plenty missed (only the base yield)

Usage:
  python tools/tick_recorder.py record OUT.jsonl [--seconds 120] [--serial emulator-5554]
  python tools/tick_recorder.py analyze OUT.jsonl [--marks MARKS.jsonl] [--plenty-ratio 5]

record grabs its own screenshots with `adb -s SERIAL exec-out screencap -p`
(about 4-5 per second) and appends one JSON line per frame: ts and the panel
rows (features.resource_panel.read_panel). It never sends input.

analyze turns the frames into ticks on one reference ore (each ore row has
its own tick; two ores update half a tick apart). For each tick it reports
the reference ore's rise, the bar rise since the previous tick and the
class above.
`--marks` adds the press times written by a test driver (JSON lines with
"ts" and "event"), so presses and ticks line up in one table.

Do the tests after Craft All: a large ore stockpile hides the per-tick rise
behind the 3 significant digits of the totals.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _adb():
    import shutil
    path = shutil.which("adb")
    if path:
        return path
    fallback = Path.home() / "Library/Android/sdk/platform-tools/adb"
    return str(fallback)


def capture(serial):
    import cv2
    import numpy as np
    out = subprocess.run([_adb(), "-s", serial, "exec-out", "screencap", "-p"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10).stdout
    if not out:
        return None
    return cv2.imdecode(np.frombuffer(out, np.uint8), cv2.IMREAD_COLOR)


def frame_record(img, ts):
    from features import resource_panel as rp
    rows = rp.read_panel(img) if img is not None else []
    return {"ts": round(ts, 3),
            "rows": [{"i": r.index, "kind": r.kind, "icon": r.icon, "total": r.total,
                      "gain": r.gain, "per_min": r.per_min} for r in rows]}


def record(out, seconds, serial):
    end = time.time() + seconds
    n = 0
    with open(out, "a") as f:
        while time.time() < end:
            t0 = time.time()
            img = capture(serial)
            f.write(json.dumps(frame_record(img, t0)) + "\n")
            f.flush()
            n += 1
    print(f"{n} frames in {seconds:.0f} s -> {out}")


def _totals(frame, kind):
    """icon -> total for rows of this kind (ore / bar; a '?' guess counts)."""
    return {r["icon"]: r["total"] for r in frame["rows"]
            if r.get("total") is not None and str(r.get("kind", "")).rstrip("?") == kind}


def _rises(frames, kind):
    """icon -> [(ts, rise)] for every frame where that icon's total rose."""
    last, out = {}, {}
    for fr in frames:
        for icon, total in _totals(fr, kind).items():
            if icon in last and total > last[icon]:
                out.setdefault(icon, []).append((fr["ts"], total - last[icon]))
            last[icon] = total
    return out


def ticks(frames, plenty_ratio=5.0, ref=None):
    """One dict per tick. Each ore row updates on its own tick, and two ores
    update half a tick apart (2026-12-12 calibration), so ticks are counted on
    one reference ore: `ref`, else the ore icon that rose most often. A tick's
    bar rise is the sum of bar rises since the previous tick."""
    ore = _rises(frames, "ore")
    if not ore:
        return []
    ref = ref or max(ore, key=lambda k: len(ore[k]))
    bars = sorted((ts, up) for rows in _rises(frames, "bar").values() for ts, up in rows)
    out, prev = [], None
    for ts, up in ore[ref]:
        lo = prev if prev is not None else ts - 1.5
        bar_up = sum(b for bt, b in bars if lo < bt <= ts)
        out.append({"ts": ts, "ref": ref, "ore_up": up, "bar_up": bar_up})
        prev = ts
    ups = sorted(t["ore_up"] for t in out)
    median = ups[len(ups) // 2]
    for t in out:
        t["plenty"] = t["ore_up"] >= median * 2 / plenty_ratio
        t["transmuter"] = t["bar_up"] > 0
        t["class"] = ("both" if t["plenty"] and t["transmuter"] else
                      "transmuter missed" if t["plenty"] else
                      "plenty missed" if t["transmuter"] else "both missed")
    return out


def analyze(path, marks=None, plenty_ratio=5.0):
    frames = [json.loads(line) for line in open(path) if line.strip()]
    tk = ticks(frames, plenty_ratio)
    events = []
    if marks:
        events = [json.loads(line) for line in open(marks) if line.strip()]
    rows = [(t["ts"], "tick", t) for t in tk] + [(e["ts"], "mark", e) for e in events]
    rows.sort(key=lambda r: r[0])
    t0 = rows[0][0] if rows else 0.0
    print(f"{'t':>7}  {'what':<6} {'ore up':>10} {'bar up':>10}  class / event")
    last_tick = None
    for ts, what, d in rows:
        if what == "tick":
            gap = "" if last_tick is None else f"  (+{ts - last_tick:.2f}s)"
            last_tick = ts
            print(f"{ts - t0:7.2f}  tick   {d['ore_up']:10.4g} {d['bar_up']:10.4g}  {d['class']}{gap}")
        else:
            print(f"{ts - t0:7.2f}  mark   {'':>10} {'':>10}  {d.get('event')}")
    if tk:
        n = len(tk)
        counts = {}
        for t in tk:
            counts[t["class"]] = counts.get(t["class"], 0) + 1
        gaps = [b["ts"] - a["ts"] for a, b in zip(tk, tk[1:])]
        span = tk[-1]["ts"] - tk[0]["ts"]
        print(f"\n{n} ticks in {span:.1f} s (mean gap {span / max(1, n - 1):.2f} s, "
              f"min {min(gaps) if gaps else 0:.2f}, max {max(gaps) if gaps else 0:.2f}); "
              + ", ".join(f"{k} {v} ({v / n:.0%})" for k, v in sorted(counts.items())))
    return tk


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record")
    r.add_argument("out")
    r.add_argument("--seconds", type=float, default=120.0)
    r.add_argument("--serial", default="emulator-5554")
    a = sub.add_parser("analyze")
    a.add_argument("path")
    a.add_argument("--marks")
    a.add_argument("--plenty-ratio", type=float, default=5.0)
    args = ap.parse_args(argv)
    if args.cmd == "record":
        record(args.out, args.seconds, args.serial)
    else:
        analyze(args.path, args.marks, args.plenty_ratio)


if __name__ == "__main__":
    main()
