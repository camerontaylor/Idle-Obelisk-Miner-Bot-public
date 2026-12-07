"""Leveling speed per floor and auto-fire bomb, from temp/metrics.csv (read-only).

detect_level records level, xp, xp_needed and the applied auto-fire bomb about
once a minute; detect_floor records the floor. Progress is measured as
fractional levels (level + xp / xp_needed) because Prestige Points depend only
on the level reached (features/run_tracker.py), so levels/min is the rate that
prestige timing and floor choice should maximise.

Usage:
    python tools/xp_rates.py [--base-dir PATH] [--since "2026-12-07 20:45"]
                             [--band 10] [--runs] [--min-n 3]

Output: one row per (level band, floor, bomb) with the median levels/min, the
median XP/min and the sample count; --runs lists the runs (level drops) with
the time to each 10-level mark.
"""
import argparse
import bisect
import csv
import os
import statistics
import sys
from collections import defaultdict
from datetime import datetime

MAX_GAP_S = 150          # pair two level readings only this close together
MAX_FLOOR_AGE_S = 6 * 3600  # "floor" rows are written on change only (detect_floor._publish)
RUN_DROP = 5             # a level drop of more than this starts a new run


def _ts(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").timestamp()


def load(path, since=None):
    """{key: [(ts, value), ...]} for the keys this tool uses."""
    keys = {"level", "xp", "xp_needed", "autofire_bomb", "floor", "xp_floor", "bombs.exp"}
    out = defaultdict(list)
    t0 = _ts(since) if since else None
    with open(path, newline="") as f:
        for row in csv.reader(f):
            if len(row) < 3 or row[1] not in keys:
                continue
            try:
                ts = _ts(row[0])
            except ValueError:
                continue
            if t0 and ts < t0:
                continue
            out[row[1]].append((ts, row[2]))
    return out


def _at(series, ts, max_age):
    """Latest value of `series` at or before ts, if it is fresh enough."""
    times = [t for t, _v in series]
    i = bisect.bisect_right(times, ts) - 1
    if i < 0 or ts - series[i][0] > max_age:
        return None
    return series[i][1]


def samples(data):
    """[(ts, frac_level, xp, xp_needed, level, bomb)] at each level reading."""
    xp = {t: float(v) for t, v in data["xp"]}
    need = {t: float(v) for t, v in data["xp_needed"]}
    bomb = {t: v for t, v in data["autofire_bomb"]}
    out = []
    for t, lv in data["level"]:
        lv = int(float(lv))
        x, n = xp.get(t), need.get(t)
        frac = lv + (x / n if x is not None and n and 0 <= x <= n else 0.0)
        out.append((t, frac, x, n, lv, bomb.get(t, "?")))
    return out


def rates(data):
    """[(level_band_start, floor, bomb, levels_per_min, xp_per_min or None)]."""
    floors = [(t, int(float(v))) for t, v in data["floor"]]
    ftimes = [t for t, _v in floors]
    xp_floor = {t: (int(float(v)) if v not in ("", None) else "") for t, v in data["xp_floor"]}
    out = []
    pts = samples(data)
    for a, b in zip(pts, pts[1:]):
        dt = b[0] - a[0]
        if dt <= 0 or dt > MAX_GAP_S:
            continue
        dl = b[1] - a[1]
        if dl < 0 or dl > 5:           # prestige or misread
            continue
        # xp_floor (since 2026-12-07): the floor written with each level scan,
        # "" when unknown or stale; else the last floor change.
        fa, fb = xp_floor.get(a[0]), xp_floor.get(b[0])
        if fa is None or fb is None:
            fa = _at(floors, a[0], MAX_FLOOR_AGE_S)
            fb = _at(floors, b[0], MAX_FLOOR_AGE_S)
            i = bisect.bisect_right(ftimes, a[0])
            if i < len(ftimes) and ftimes[i] <= b[0]:
                continue                   # a floor change in between
        if fa in (None, "") or fa != fb:   # unknown, or moved floors in between
            continue
        xpm = None
        if a[4] == b[4] and a[2] is not None and b[2] is not None and b[2] >= a[2]:
            xpm = (b[2] - a[2]) / dt * 60
        out.append((a[4], fa, a[5] if a[5] == b[5] else "mixed", dl / dt * 60, xpm))
    return out


def table(rows, band=10, min_n=3):
    groups = defaultdict(list)
    for lv, fl, bomb, lpm, xpm in rows:
        groups[(lv // band * band, fl, bomb)].append((lpm, xpm))
    lines = [f"{'levels':>9} {'floor':>5} {'bomb':>11} {'n':>4} {'lv/min':>7} {'XP/min':>9}"]
    for (lb, fl, bomb), vals in sorted(groups.items()):
        if len(vals) < min_n:
            continue
        lpm = statistics.median(v[0] for v in vals)
        xs = [v[1] for v in vals if v[1] is not None]
        xpm = f"{statistics.median(xs):.3g}" if xs else "-"
        lines.append(f"{lb:>4}-{lb + band - 1:<4} {fl:>5} {bomb:>11} {len(vals):>4} {lpm:>7.3f} {xpm:>9}")
    return "\n".join(lines)


def runs(data):
    """[(start_ts, end_ts, best_level, {mark: minutes})] split at level drops."""
    out, cur = [], None
    for t, lv in ((t, int(float(v))) for t, v in data["level"]):
        if cur is None or lv < cur["best"] - RUN_DROP:
            if cur:
                out.append(cur)
            cur = {"start": t, "end": t, "best": lv, "marks": {}}
        cur["end"] = t
        if lv > cur["best"]:
            cur["best"] = lv
        mark = lv // 10 * 10
        cur["marks"].setdefault(mark, (t - cur["start"]) / 60)
    if cur:
        out.append(cur)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base-dir", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--since", default=None, help='"YYYY-MM-DD HH:MM[:SS]"')
    ap.add_argument("--band", type=int, default=10)
    ap.add_argument("--min-n", type=int, default=3)
    ap.add_argument("--runs", action="store_true")
    args = ap.parse_args(argv)
    since = args.since + (":00" if args.since and args.since.count(":") == 1 else "") if args.since else None
    data = load(os.path.join(args.base_dir, "temp", "metrics.csv"), since)
    if args.runs:
        for r in runs(data):
            s = datetime.fromtimestamp(r["start"]).strftime("%m-%d %H:%M")
            marks = " ".join(f"{m}@{v:.0f}" for m, v in sorted(r["marks"].items()) if m % 20 == 0)
            print(f"{s} {(r['end'] - r['start']) / 60:6.0f} min best {r['best']:>3}  {marks}")
        return 0
    print(table(rates(data), args.band, args.min_n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
