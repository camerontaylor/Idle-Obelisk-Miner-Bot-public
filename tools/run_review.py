"""Review finished runs for Happy-Bot level-ups and Exp use (owner 2026-12-11), read-only.

Runs are split at the "[RUN] new run" lines in bot.log. For each run from
temp/metrics.csv: length (to the next run's start), best level, level-ups at
100+ per minute (prestige overhead included, as tools/happybot_model.py
counts it), minutes to levels 100/120/130/140, the deepest floor, the Exp
stock (start, end, low, minutes at the cap), the Exp charges fired (sum of the
count's drops) and gained (sum of its rises), the first time the Exp Bomb was
on auto-fire (minute, level, floor), the floor mode, and the gold of the
pre-prestige Buy All.

Usage:
    python tools/run_review.py [--base-dir PATH] [--last 3]
"""
import argparse
import csv
import os
import re
from collections import defaultdict
from datetime import datetime

NEW_RUN = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] \[RUN\] new run")
MODE = re.compile(r"prestige_check: \w+ .*?\((\w+_PRESTIGE_LEVEL), floor mode (\w+)\)")
KEYS = {"level", "floor", "bombs.exp", "autofire_bomb", "gold_spent_prestige_buy", "gold_spent_buy_all"}
EXP_CAP_SLACK = 5   # charges below the highest count seen that still count as "at the cap"


def _ts(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").timestamp()


def run_starts(log_path, tail_bytes=20_000_000):
    """[(start_ts, floor_mode)]: the run starts and the mode the prestige check named."""
    starts, mode = [], None
    with open(log_path, "rb") as f:
        f.seek(max(0, os.path.getsize(log_path) - tail_bytes))
        for raw in f:
            line = raw.decode("utf-8", "replace")
            m = MODE.search(line)
            if m:
                mode = m.group(2)
            m = NEW_RUN.match(line)
            if m:
                starts.append((_ts(m.group(1)), mode))
    return starts


def load(path, since):
    out = defaultdict(list)
    with open(path, newline="") as f:
        for row in csv.reader(f):
            if len(row) < 3 or row[1] not in KEYS:
                continue
            try:
                ts = _ts(row[0])
            except ValueError:
                continue
            if ts >= since:
                out[row[1]].append((ts, row[2]))
    return out


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def review(data, t0, t1, mode, cap):
    def within(key):
        return [(ts, v) for ts, v in data.get(key, []) if t0 <= ts < t1]
    levels = [(ts, _num(v)) for ts, v in within("level") if _num(v) is not None]
    floors = [(ts, _num(v)) for ts, v in within("floor") if _num(v) is not None]
    exp = [(ts, _num(v)) for ts, v in within("bombs.exp") if _num(v) is not None]
    fire = within("autofire_bomb")
    minutes = (t1 - t0) / 60
    best = max((v for _, v in levels), default=None)
    out = [f"run {datetime.fromtimestamp(t0):%m-%d %H:%M} ({mode or '?'}): {minutes:.1f} min, best level "
           f"{best:.0f}" if best else f"run {datetime.fromtimestamp(t0):%m-%d %H:%M}: no level readings"]
    if best and best > 100:
        out.append(f"  level-ups at 100+: {best - 100:.0f} = {(best - 100) / minutes:.2f}/min")
    marks = []
    for mark in (100, 120, 130, 140, 150, 160):
        hit = next((ts for ts, v in levels if v >= mark), None)
        if hit:
            marks.append(f"{mark}@{(hit - t0) / 60:.0f}")
    if marks:
        out.append("  minutes to level: " + " ".join(marks))
    if floors:
        out.append(f"  deepest floor {max(v for _, v in floors):.0f}")
    if exp:
        drops = sum(max(0.0, a - b) for (_, a), (_, b) in zip(exp, exp[1:]))
        rises = sum(max(0.0, b - a) for (_, a), (_, b) in zip(exp, exp[1:]))
        at_cap = sum(b_ts - a_ts for (a_ts, a), (b_ts, _) in zip(exp, exp[1:]) if cap and a >= cap - EXP_CAP_SLACK)
        out.append(f"  Exp: start {exp[0][1]:.0f}, end {exp[-1][1]:.0f}, low {min(v for _, v in exp):.0f}; "
                   f"fired ~{drops:.0f}, gained ~{rises:.0f}; at the cap {at_cap / 60:.1f} min")
    first = next((ts for ts, v in fire if v == "exp"), None)
    if first:
        lv = next((v for ts, v in reversed(levels) if ts <= first), None)
        fl = next((v for ts, v in reversed(floors) if ts <= first), None)
        on = sum(1 for _, v in fire if v == "exp") / max(1, len(fire))
        out.append(f"  Exp Bomb first on auto-fire at {(first - t0) / 60:.0f} min (level {lv or '?'}, "
                   f"floor {fl or '?'}); on in {on:.0%} of the checks")
    buys = [_num(v) for _, v in within("gold_spent_prestige_buy")] + [_num(v) for _, v in within("gold_spent_buy_all")]
    buys = [b for b in buys if b]
    if buys:
        out.append(f"  gold spent on Buy All: {sum(buys):.3g} ({len(buys)} buys)")
    return out


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-dir", default=root)
    ap.add_argument("--last", type=int, default=3)
    a = ap.parse_args()
    starts = []
    for name in ("bot.log.1", "bot.log"):   # the log rotates at 5 MB: the previous run may start in .1
        path = os.path.join(a.base_dir, name)
        if os.path.exists(path):
            starts += run_starts(path)
    starts = sorted(set(starts))
    if len(starts) < 2:
        print("fewer than two run starts in bot.log")
        return
    pairs = list(zip(starts, starts[1:]))[-a.last:]
    data = load(os.path.join(a.base_dir, "temp", "metrics.csv"), pairs[0][0][0])
    cap = max((_num(v) or 0 for _, v in data.get("bombs.exp", [])), default=0)
    for (t0, _), (t1, mode) in pairs:   # the mode named by the check that ended the run
        print("\n".join(review(data, t0, t1, mode, cap)))
    print(f"(Exp cap taken as the highest count seen: {cap:.0f})")


if __name__ == "__main__":
    main()
