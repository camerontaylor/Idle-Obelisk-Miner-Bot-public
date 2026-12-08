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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MAX_GAP_S = 150          # pair two level readings only this close together
MAX_FLOOR_AGE_S = 6 * 3600  # "floor" rows are written on change only (detect_floor._publish)
RUN_DROP = 5             # a level drop of more than this starts a new run


def _ts(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").timestamp()


def load(path, since=None, until=None):
    """{key: [(ts, value), ...]} for the keys this tool uses."""
    keys = {"level", "xp", "xp_needed", "autofire_bomb", "floor", "xp_floor", "bombs.exp"}
    out = defaultdict(list)
    t0 = _ts(since) if since else None
    t1 = _ts(until) if until else None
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
            if t1 and ts > t1:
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


def threshold(level):
    """Cumulative XP to reach level + 1 (wiki Prestige page 250 * (1.2^L - 1)
    = the sum of 50 * 1.2^(l-1)). The HUD shows cumulative XP: "13.0e12 /
    14.6e12" at level 136 (2026-12-08 13:05), 2.06e10 at level 100. One level
    costs threshold(L) - threshold(L-1), about 1/6 of the HUD's second number."""
    return 250.0 * (1.2 ** level - 1)


def level_cost(level):
    """XP for the level `level` -> level + 1 (50 * 1.2^(L-1) * 1.2 ...)."""
    return threshold(level) - threshold(level - 1)


def gain(a, b):
    """XP earned between two samples (t, frac, xp, xp_needed, level, bomb):
    the HUD XP is cumulative within the run, so it is the plain difference
    (2026-12-08: adding whole level costs per level-up overstated XP/min ~15x
    across level-ups). None when unknown or negative."""
    if a[2] is None or b[2] is None or b[4] < a[4]:
        return None
    return b[2] - a[2] if b[2] >= a[2] else None


def samples(data):
    """[(ts, frac_level, xp, xp_needed, level, bomb)] at each level reading."""
    xp = {t: float(v) for t, v in data["xp"]}
    need = {t: float(v) for t, v in data["xp_needed"]}
    bomb = {t: v for t, v in data["autofire_bomb"]}
    out = []
    for t, lv in data["level"]:
        lv = int(float(lv))
        x, n = xp.get(t), need.get(t)
        lo = n / 1.2 if n else None          # cumulative XP at the start of this level
        frac = lv + ((x - lo) / (n - lo) if x is not None and n and lo <= x <= n else 0.0)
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
        g = gain(a, b)
        xpm = g / dt * 60 if g is not None else None
        out.append((a[4], fa, a[5] if a[5] == b[5] else "mixed", dl / dt * 60, xpm))
    return out


def table(rows, band=10, min_n=3):
    groups = defaultdict(list)
    for lv, fl, bomb, lpm, xpm in rows:
        groups[(lv // band * band, fl, bomb)].append((lpm, xpm))
    from features import ore_map
    lines = [f"{'levels':>9} {'floor':>5} {'bomb':>11} {'n':>4} {'lv/min':>7} {'XP/min':>9} "
             f"{'kills/min':>9}  modifiers"]
    for (lb, fl, bomb), vals in sorted(groups.items()):
        if len(vals) < min_n:
            continue
        lpm = statistics.median(v[0] for v in vals)
        xs = [v[1] for v in vals if v[1] is not None]
        xpm = statistics.median(xs) if xs else None
        per_ore = ore_map.floor_xp(fl)
        # kills/min: XP/min over the floor's XP per ore (wiki); the account's
        # XP multipliers (contracts, Exp marks) inflate it, so compare floors
        # within one run, not across runs. It drops where insta-clear stops.
        kpm = f"{xpm / per_ore:.3g}" if xpm and per_ore else "-"
        lines.append(f"{lb:>4}-{lb + band - 1:<4} {fl:>5} {bomb:>11} {len(vals):>4} {lpm:>7.3f} "
                     f"{(f'{xpm:.3g}' if xpm is not None else '-'):>9} {kpm:>9}  "
                     + ", ".join(ore_map.floor_mods(fl)))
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


def climb(data):
    """Per run: minutes from the run start to the first arrival on each floor
    (floor rows are written on change; star-floor moves back up are ignored)."""
    out = []
    for r in runs(data):
        first, best = {}, 0
        for t, v in data["floor"]:
            if not r["start"] <= t <= r["end"] + 60:
                continue
            f = int(float(v))
            if f > best:
                for g in range(best + 1, f + 1):
                    first.setdefault(g, (t - r["start"]) / 60)
                best = f
        out.append((r, first))
    return out


RECHARGE_PER_MIN = 17.5  # Exp recharge with no Exp firing: 267->588, 538->851, 760->1080 in 18 min (2026-12-08 runs)


def exp_spend(data):
    """Per run: Exp charges spent per floor, minutes per floor, and the Exp
    stock at the start and end. Spending between two bomb-panel reads is
    the drop plus the recharge over that time (RECHARGE_PER_MIN), credited
    to the floor at the first read; a rise counts as no spending."""
    floors = [(t, int(float(v))) for t, v in data["floor"]]
    exp = [(t, int(float(v))) for t, v in data["bombs.exp"]]
    out = []
    for r in runs(data):
        pts = [(t, c) for t, c in exp if r["start"] <= t <= r["end"] + 60]
        spent, mins = defaultdict(float), defaultdict(float)
        for (t0, c0), (t1, c1) in zip(pts, pts[1:]):
            dt = t1 - t0
            if dt <= 0 or dt > MAX_GAP_S:
                continue
            fl = _at(floors, t0, MAX_FLOOR_AGE_S)
            if fl is None:
                continue
            mins[fl] += dt / 60
            used = (c0 - c1) + RECHARGE_PER_MIN * dt / 60
            if c1 < c0 and used > 0:
                spent[fl] += used
        out.append((r, dict(spent), dict(mins), pts[0][1] if pts else None, pts[-1][1] if pts else None))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base-dir", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--since", default=None, help='"YYYY-MM-DD HH:MM[:SS]"')
    ap.add_argument("--until", default=None, help='"YYYY-MM-DD HH:MM[:SS]"')
    ap.add_argument("--band", type=int, default=10)
    ap.add_argument("--min-n", type=int, default=3)
    ap.add_argument("--runs", action="store_true")
    ap.add_argument("--floors", action="store_true", help="per run: minutes to first reach each floor")
    ap.add_argument("--exp", action="store_true", help="per run: Exp charges spent per floor, time on 48+")
    args = ap.parse_args(argv)
    since = args.since + (":00" if args.since and args.since.count(":") == 1 else "") if args.since else None
    until = args.until + (":00" if args.until and args.until.count(":") == 1 else "") if args.until else None
    data = load(os.path.join(args.base_dir, "temp", "metrics.csv"), since, until)
    if args.exp:
        for r, spent, mins, c0, c1 in exp_spend(data):
            s = datetime.fromtimestamp(r["start"]).strftime("%m-%d %H:%M")
            total, run_min = sum(spent.values()), (r["end"] - r["start"]) / 60
            deep = sum(v for f, v in spent.items() if f >= 48)
            on48 = sum(v for f, v in mins.items() if f >= 48)
            where = " ".join(f"{f}:{v:.0f}" for f, v in sorted(spent.items()) if v >= 5)
            print(f"{s} level {r['best']:>3} {run_min:5.1f} min, Exp {c0}->{c1}, spent {total:4.0f} "
                  f"({deep:.0f} on 48+), {on48:4.1f} min on 48+  | {where}")
        return 0
    if args.floors:
        for r, first in climb(data):
            s = datetime.fromtimestamp(r["start"]).strftime("%m-%d %H:%M")
            marks = " ".join(f"{f}@{m:.1f}" for f, m in sorted(first.items()) if f % 3 == 0 or f >= 36)
            print(f"{s} best level {r['best']:>3}: {marks}")
        return 0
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
