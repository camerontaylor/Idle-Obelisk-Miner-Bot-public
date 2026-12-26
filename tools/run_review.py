"""Review finished runs for Happy-Bot level-ups and Exp use (owner 2026-12-11), read-only.

Runs are split at the "[RUN] new run" lines in bot.log. For each run from
temp/metrics.csv: length (to the next run's start), best level, level-ups at
100+ per minute (prestige overhead included, as tools/happybot_model.py
counts it), minutes to levels 100/120/130/140, the deepest floor, the Exp
stock (start, end, low, minutes at the cap), the Exp charges fired (sum of the
count's drops) and gained (sum of its rises), the first time the Exp Bomb was
on auto-fire (minute, level, floor), the floor mode, and the gold of the
pre-prestige Buy All. Star chasing (owner 2026-12-11: stars and super stars
buy the star upgrades with pickaxe damage; park time is an accepted cost):
star buffs, time parked on star floors, the delay from the buff's end to
floor Auto back on, star taps (all and while parked), super-star candidates,
and the bombs on auto-fire while parked.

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
KEYS = {"level", "floor", "bombs.exp", "autofire_bomb", "gold_spent_prestige_buy",
        "gold_spent_buy_all", "contracts_completed"}
EVENTS = (
    ("buff_on", re.compile(r"\[BUFFZONE\] star buff started")),
    ("buff_off", re.compile(r"\[BUFFZONE\] star buff ended")),
    ("park", re.compile(r"\[FLOORS\] .*-> moved to star floor (\d+)")),
    ("leave", re.compile(r"\[FLOORS\] .*(?:leaving the star floor|star buff ended -> back)")),
    ("auto_on", re.compile(r"\[FLOOR_AUTO\] floor Auto is on again")),
    ("taps", re.compile(r"\[CATCH\] stars: (\d+) tap")),
    ("super", re.compile(r"\[CATCH\] super-star candidate")),
)
LINE_TS = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] ")
EXP_CAP_SLACK = 5   # charges below the highest count seen that still count as "at the cap"
# Owner 2026-12-26: "the contracts XP is (contract count - 750), so anything
# beyond that can get a 'per minute' as a target". The first 750 completions
# of a run buy the pet levels and yield no XP, so the surplus above 750 is the
# run's actual contract yield and the per-minute surplus is the figure to
# compare policies on. Subtracting a fixed 750 amplifies differences: a 10%
# fall in the raw count is roughly a 35% fall in the surplus.
CONTRACT_XP_FLOOR = 750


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


def log_events(log_path, since, tail_bytes=20_000_000):
    """[(ts, kind, value)] of the star-chasing lines (EVENTS) from `since`."""
    out = []
    with open(log_path, "rb") as f:
        f.seek(max(0, os.path.getsize(log_path) - tail_bytes))
        for raw in f:
            line = raw.decode("utf-8", "replace")
            m = LINE_TS.match(line)
            if not m:
                continue
            for kind, rx in EVENTS:
                e = rx.search(line)
                if e:
                    ts = _ts(m.group(1))
                    if ts >= since:
                        out.append((ts, kind, e.group(1) if e.groups() else None))
                    break
    return out


def star_summary(events, fire, t0, t1):
    """Lines about star chasing in [t0, t1)."""
    ev = [e for e in events if t0 <= e[0] < t1]
    buffs = sum(1 for _, k, _ in ev if k == "buff_on")
    parks, start, floor = [], None, None
    for ts, k, v in ev:
        if k == "park" and start is None:
            start, floor = ts, v
        elif k == "leave" and start is not None:
            parks.append((start, ts, floor))
            start = None
    if start is not None:
        parks.append((start, t1, floor))
    delays = []
    for ts, k, _ in ev:
        if k == "leave":
            nxt = next((t for t, kk, _ in ev if kk == "auto_on" and t >= ts), None)
            if nxt is not None and nxt - ts < 300:
                delays.append(nxt - ts)
    taps = sum(int(v) for _, k, v in ev if k == "taps")
    park_taps = sum(int(v) for ts, k, v in ev if k == "taps" and any(a <= ts < b for a, b, _ in parks))
    supers = sum(1 for _, k, _ in ev if k == "super")
    if not (buffs or parks or taps or supers):
        return ["  stars: no buff, no park, no taps"]
    parked = sum(b - a for a, b, _ in parks)
    out = [f"  stars: {buffs} buff(s); parked {parked / 60:.1f} min on "
           f"{', '.join(str(f) for _, _, f in parks) or '-'}; taps {taps} ({park_taps} parked); "
           f"super-star candidates {supers}"]
    if delays:
        out.append(f"  buff end -> floor Auto on: {', '.join(f'{d:.0f}s' for d in delays)}")
    during = defaultdict(int)
    for ts, v in fire:
        if any(a <= ts < b for a, b, _ in parks):
            during[v] += 1
    if during:
        out.append("  auto-fire while parked: " + ", ".join(f"{k} {n}" for k, n in sorted(during.items(), key=lambda x: -x[1])))
    return out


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


def review(data, t0, t1, mode, cap, events=()):
    def within(key):
        return [(ts, v) for ts, v in data.get(key, []) if t0 < ts <= t1]   # a sample stamped at the prestige second is the old run's
    levels = [(ts, _num(v)) for ts, v in within("level") if _num(v) is not None]
    floors = [(ts, _num(v)) for ts, v in within("floor") if _num(v) is not None]
    exp = [(ts, _num(v)) for ts, v in within("bombs.exp") if _num(v) is not None]
    fire = within("autofire_bomb")
    minutes = (t1 - t0) / 60
    # A floor, not the peak: `levels` are periodic metrics samples, and the
    # highest level of a run is reached in the seconds before prestige, so the
    # true peak usually falls after the last sample. Measured 2026-12-26 over
    # three runs, this read 1-2 levels low every time against run_tracker's
    # continuously maintained `best_level` (the "[RUN] previous run: best
    # level N" log line), which is the figure to quote.
    best = max((v for _, v in levels), default=None)
    out = [f"run {datetime.fromtimestamp(t0):%m-%d %H:%M} ({mode or '?'}): {minutes:.1f} min, "
           f"best sampled level {best:.0f} (a floor; see [RUN] for the peak)"
           if best else f"run {datetime.fromtimestamp(t0):%m-%d %H:%M}: no level readings"]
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
    contracts = [_num(v) for _, v in within("contracts_completed")]
    contracts = [c for c in contracts if c is not None]
    if contracts:
        done = max(contracts)
        surplus = done - CONTRACT_XP_FLOOR
        out.append(f"  contracts {done:.0f}; XP surplus over {CONTRACT_XP_FLOOR} "
                   f"{surplus:+.0f} = {surplus / minutes:.2f}/min")
    buys = [_num(v) for _, v in within("gold_spent_prestige_buy")] + [_num(v) for _, v in within("gold_spent_buy_all")]
    buys = [b for b in buys if b]
    if buys:
        out.append(f"  gold spent on Buy All: {sum(buys):.3g} ({len(buys)} buys)")
    out += star_summary(events, fire, t0, t1)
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
    events = []
    for name in ("bot.log.1", "bot.log"):
        path = os.path.join(a.base_dir, name)
        if os.path.exists(path):
            events += log_events(path, pairs[0][0][0])
    events.sort()
    for (t0, _), (t1, mode) in pairs:   # the mode named by the check that ended the run
        print("\n".join(review(data, t0, t1, mode, cap, events)))
    print(f"(Exp cap taken as the highest count seen: {cap:.0f})")


if __name__ == "__main__":
    main()
