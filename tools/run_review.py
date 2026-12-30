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
# The prestige check names where its level came from: "(strategy pets)" since store
# version 9, "(PETS_PRESTIGE_LEVEL, floor mode pets)" in older logs. Group 2 is the name.
MODE = re.compile(r"prestige_check: \w+ .*?\((\w+_PRESTIGE_LEVEL, floor mode|strategy) (\w+)\)")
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
    # run_tracker's continuously maintained best_level for the run that just
    # ENDED, stamped at the new run's start -- i.e. at the ending run's t1.
    ("run_best", re.compile(r"previous run: best level (\d+) after")),
    # A bot restart inside the run window. The process stops playing entirely:
    # bombs, buying and star taps all halt, while the game keeps auto-climbing,
    # so depth looks normal and only the contract and gold figures collapse.
    ("restart", re.compile(r"\[STARTUP\] Idle Obelisk Miner Bot started")),
    # An automation pause stops the bot playing while the game keeps running,
    # so a paused run is longer and deeper than it earned. Both the owner's
    # dashboard button and the auto-resume log through these two lines.
    ("pause", re.compile(r"\[PAUSE\] automation paused")),
    ("unpause", re.compile(r"\[PAUSE\] automation resumed")),
)
LINE_TS = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] ")
# Lock time that is NOT the bot's own automatic play: an agent job, or any
# workflow someone ran by hand. Both hold `state.ingame_action_lock`, so the
# mine is idle for their duration and the run's contracts and gold are
# depressed. Measured 2026-12-27: disturbed runs averaged 12.83/min against
# 15.06 clean at prestige target 200, and 16.12 against 23.74 at target 185 --
# the same direction in two conditions, so this is a real cost and not noise.
# It was invisible here until then, which is why half of one night's samples
# were quietly contaminated.
WF_START = re.compile(r"\[WF:(\w+)\] starting \(\d+ step\(s\), (\w+)\)")
WF_DONE = re.compile(r"\[WF:(\w+)\] completed")
EXP_MAX_RISE = 1000.0
# The Exp stock rises only by accrual, so a rise bounds what is possible in a
# way a drop does not: firing removes many charges at once, but nothing adds
# them in a hurry. The bound is on the absolute rise, not on a rate, because
# the misread it catches is a fixed-size digit substitution (a 5 read as a 3
# in the thousands place is exactly 2000) whose size is set by the digit
# place and not by the elapsed time; dividing by the sample interval only
# adds noise, and a per-minute bound of 500 fired on two legitimate 7-15 s
# gaps. Measured over every consecutive pair on 2026-12-27: the legitimate
# rises top out at 305 and the artefacts are 1995, 1999 and 2000, with
# nothing in between, so 1000 sits in the middle of an empty interval at 3.3x
# the largest real rise and half the smallest bad one.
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
    """[(start_ts, name)]: the run starts and the strategy (in older logs: the
    floor mode) the prestige check named."""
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
            ts = _ts(m.group(1))
            w = WF_START.search(line)
            if w and (w.group(2) == "manual" or w.group(1) == "agent_jobs"):
                if ts >= since:
                    out.append((ts, "lock_start", w.group(1)))
                continue
            w = WF_DONE.search(line)
            if w and ts >= since:
                out.append((ts, "lock_done", w.group(1)))
                continue
            for kind, rx in EVENTS:
                e = rx.search(line)
                if e:
                    if ts >= since:
                        out.append((ts, kind, e.group(1) if e.groups() else None))
                    break
    return out


def paused_for(events, t0, t1):
    """["  PAUSED mid-run ..."] if automation was paused inside the window.

    A pause stops the bot playing while the game keeps running, so the run is
    longer and deeper than it earned and every per-minute figure is diluted by
    dead time. Measured 2026-12-27: the 07:30 run lasted 22.4 min with about 15
    min paused, and reported 4.74 level-ups/min and 7.10 contracts/min against
    roughly 10 and 10.5 on the runs either side. Those numbers describe the
    pause, not the settings.

    This is the loudest of the three provenance lines. A foreign lock costs
    seconds and a restart costs about 100 contracts; a pause costs however long
    the owner was away, and the owner's default auto-resume is 15 minutes.

    A pause open at t1 (the run ended while still paused) counts to t1, and one
    open at t0 counts from t0: the run only owns the part of the pause that
    overlaps it."""
    # Sort by (ts, position), never by `kind`: the log has one-second
    # resolution, and a resume immediately followed by a new pause in the same
    # second is the dashboard's own signature (a human pressing both). A plain
    # tuple sort breaks that tie alphabetically -- "pause" before "unpause" --
    # which processes the new pause first, where the loop ignores it because a
    # span is still open, and then closes that span on the resume. The second
    # pause is dropped and the line under-reports (CodeRabbit on PR #237).
    marks = sorted(((ts, i, kind) for i, (ts, kind, _) in enumerate(events)
                    if kind in ("pause", "unpause")),
                   key=lambda m: (m[0], m[1]))
    spans, open_at = [], None
    for ts, _i, kind in marks:
        if kind == "pause" and open_at is None:
            open_at = ts
        elif kind == "unpause" and open_at is not None:
            spans.append((open_at, ts))
            open_at = None
    if open_at is not None:
        spans.append((open_at, t1))
    # Clip to the run: a pause that started before t0 still cost this run the
    # part after t0.
    clipped = [(max(a, t0), min(b, t1)) for a, b in spans if b > t0 and a < t1]
    total = sum(b - a for a, b in clipped)
    if total <= 0:
        return []
    share = total / max(1e-9, t1 - t0)
    return [f"  PAUSED mid-run: {total / 60:.1f} min ({len(clipped)} x) = {share:.0%} of the run"
            f" -- NOT a clean sample; every per-minute figure below is diluted by dead time"]


def restarted(events, t0, t1):
    """["  RESTARTED mid-run ..."] if the bot was restarted inside the window.

    Measured 2026-12-27 on the live bot: three runs containing a restart gave
    852 contracts on average (792-891) against 954 for clean runs (908-1007),
    so a restart costs roughly 100 contracts, about 11% of a run's output. That
    is several times the cost of the agent-job locks foreign_lock already
    reports, and until now it was not reported at all -- a run disturbed by a
    restart AND a 17 s job named only the job, which is the disturbance that
    mattered less.

    It also removes the step where a reader decides by hand which runs were
    clean. Assembling that list by hand is what produced a spurious contracts-
    versus-length correlation of r = -0.690 on 2026-12-27, retracted the same
    morning at r = +0.113 once every run was paired from its own [RUN] line.
    Provenance belongs in the output, not in the reader's memory."""
    hits = [ts for ts, kind, _ in events if kind == "restart" and t0 < ts <= t1]
    if not hits:
        return []
    when = ", ".join(f"{(ts - t0) / 60:.1f} min in" for ts in hits)
    return [f"  RESTARTED mid-run: {len(hits)} x ({when}) -- NOT a clean sample;"
            f" expect ~100 fewer contracts per restart, depth unaffected"]


def foreign_lock(events, t0, t1):
    """["  lock held by others: ..."] for agent jobs and hand-run workflows.

    Pairs each `lock_start` with the next `completed` of the same slug. A run
    with any of these is not a sample at constant conditions: exclude it, or
    say so. Decide that from this line before reading the figures below it,
    not after one of them looks odd -- the exclusion criterion has to be fixed
    before the value is known, or it only ever removes inconvenient points."""
    open_, spans = {}, []
    for ts, kind, slug in events:
        if kind == "lock_start":
            open_[slug] = ts
        elif kind == "lock_done" and slug in open_:
            spans.append((slug, open_.pop(slug), ts))
    spans = [(s, a, b) for s, a, b in spans if t0 < a <= t1]
    if not spans:
        return []
    total = sum(b - a for _, a, b in spans)
    by = defaultdict(int)
    for s, _, _ in spans:
        by[s] += 1
    what = ", ".join(f"{n} x {s}" for s, n in sorted(by.items()))
    share = total / max(1e-9, t1 - t0)
    return [f"  lock held by others: {total:.0f} s ({what}) = {share:.1%} of the run"
            f" -- NOT a clean sample"]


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
    # An exact invariant, not a tuned threshold: `best` is the maximum of periodic
    # samples and `tracked` is maintained continuously, so the sample can only be
    # lower. A sample above it is a misread, and the HUD reader does not always
    # report one -- on 2026-12-27 02:32:32 it read 197 against a tracked 186 with
    # no [LEVEL] failure logged. That fed `best - 100`, turning 86 level-ups into
    # 97 and a below-average run into an above-average one. Say so rather than
    # swapping silently: the rejected value is what points at the cause, and that
    # misread sat behind a 2.7 min hole in a 1/min sample series.
    #
    # Which reader is wrong is NOT established, so do not say. Over ten runs on
    # 2026-12-27 the gap was +11 once (clearly a bad sample) and +1 once, where
    # the sample sat 41 s before the prestige rather than at the boundary, so it
    # is not the documented seam effect either; run_tracker missing a final level
    # is as consistent with it. The size is printed so the reader can tell an
    # off-by-one from a wild value.
    tracked = next((_num(v) for ts, k, v in events
                    if k == "run_best" and abs(ts - t1) <= 2 and _num(v) is not None), None)
    # Prefer `tracked` whenever it exists, in BOTH directions. Trusting it only
    # when it contradicts the sample downward would be incoherent -- either
    # run_tracker's continuous figure is authoritative or it is not -- and the
    # sample reads 1-2 levels low in the usual case, which understated the
    # level-up rate on every run (the 02:33 run on 2026-12-27: sampled 182
    # against a tracked 185, reported as 82 level-ups = 8.86/min instead of
    # 85 = 9.19/min). Only flag the direction that cannot happen honestly.
    rejected = None
    if best is not None and tracked is not None and best > tracked:
        rejected = best
    if tracked is not None:
        best = tracked
    if best is None:
        head = f"run {datetime.fromtimestamp(t0):%m-%d %H:%M}: no level readings"
    elif tracked is not None:
        head = (f"run {datetime.fromtimestamp(t0):%m-%d %H:%M} ({mode or '?'}): {minutes:.1f} min, "
                f"best level {best:.0f} (tracked)")
    else:
        head = (f"run {datetime.fromtimestamp(t0):%m-%d %H:%M} ({mode or '?'}): {minutes:.1f} min, "
                f"best sampled level {best:.0f} (a floor; no [RUN] line in range)")
    out = [head]
    if rejected is not None:
        out.append(f"  best sampled {rejected:.0f} EXCEEDS tracked {tracked:.0f} by"
                   f" {rejected - tracked:.0f} -- impossible, so one reader is wrong;"
                   f" figures below use the tracked peak")
    out += paused_for(events, t0, t1)     # the loudest of the three: minutes, not seconds
    out += restarted(events, t0, t1)      # louder than foreign_lock: ~100 contracts, not ~17 s
    out += foreign_lock(events, t0, t1)   # before the figures: provenance is read, not investigated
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
                   f"fired ~{drops:.0f}, gained ~{rises:.0f}; at the observed high {at_cap / 60:.1f} min")
        # A reader misread, not a game event: from 03:12 on 2026-12-27 the bomb
        # panel began reading 25,0xx as 23,0xx -- a confident 5-read-as-3 in the
        # thousands digit, with no failure logged, which first became possible
        # when the stock crossed 25,000 that same minute (five occurrences, each
        # within 2000 of a true neighbour). Both figures above are sums over
        # consecutive differences, so one spurious dip inflates `fired` AND
        # `gained` by its depth: run 03:12 read 2352 fired / 3999 gained against
        # ~390 / ~330 on every other run that night, and its `start` and `low`
        # were the bad sample itself.
        #
        # Flag it, do not repair it. Which sample is the bad one is not
        # established from the series alone, and dropping a reading because its
        # value looks wrong is exactly the exclusion-on-value this tool should
        # not do. No second source is tracked for this count, so unlike the
        # level there is nothing authoritative to substitute.
        for (a_ts, a), (b_ts, b) in zip(exp, exp[1:]):
            if b - a > EXP_MAX_RISE:
                out.append(f"  Exp ROSE {b - a:.0f} in {b_ts - a_ts:.0f} s at"
                           f" {datetime.fromtimestamp(b_ts):%H:%M:%S}, over the"
                           f" {EXP_MAX_RISE:.0f} accrual bound -- a reader misread,"
                           f" so fired/gained above are NOT usable for this run")
    first = next((ts for ts, v in fire if v == "exp"), None)
    if first:
        lv = next((v for ts, v in reversed(levels) if ts <= first), None)
        fl = next((v for ts, v in reversed(floors) if ts <= first), None)
        # Count the percentage over READ checks, not over all of them. "unknown"
        # is the reader's marker for having failed to identify the armed bomb,
        # not an observation that the bomb was something other than Exp, so
        # putting it in the denominator asserts a fact the data never carried.
        # This is exclusion on provenance, not the exclusion-on-value the Exp
        # comment above forbids: the sample is dropped because of how it was
        # produced, whatever it says.
        #
        # It mattered at this sample size. On 2026-12-27 three consecutive runs
        # read 75%, 67% and 75% against a prior ~86%, which looked like a
        # regression at the 03:58 restart and was investigated as one; the
        # 04:15 run was exp 6 / plenty 1 / unknown 1, so the headline moved 11
        # points on one failed read out of eight. Print the unknowns and the
        # denominator so a small n cannot masquerade as a trend again.
        read = [v for _, v in fire if v != "unknown"]
        unknown = len(fire) - len(read)
        on = sum(1 for v in read if v == "exp") / max(1, len(read))
        note = f" ({unknown} unread)" if unknown else ""
        out.append(f"  Exp Bomb first on auto-fire at {(first - t0) / 60:.0f} min (level {lv or '?'}, "
                   f"floor {fl or '?'}); on in {on:.0%} of {len(read)} read checks{note}")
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


def cap_verdict(vals, cap):
    touch = sum(1 for v in vals if cap and v >= cap - EXP_CAP_SLACK)
    # The cap is PROVEN once a misread appears, and that outranks the sample
    # count above. Established 2026-12-27 from captured frames: a count at its
    # cap renders yellow, `_mostly_yellow` then selects digit_reader's yellow
    # template set, and in that set `3_yellow.png` matches a rendered 5 at
    # exactly the score the 5 template gets (0.8828125 both ways). `_classify`
    # keeps `if score > best`, so the tie falls to whichever class was inserted
    # first -- 0..9, so 3 takes it. The misread therefore occurs if and only if
    # the count was capped on that frame, which makes it a cap detector. The
    # true value is about 2000 above the misread, so the cap is at least the
    # observed high; the uncapped control frame read 25001 and the capped ones
    # 25040, so do not quote the high as the cap itself.
    misread = any(b - a > EXP_MAX_RISE for a, b in zip(vals, vals[1:]))
    if misread:
        verdict = ("a misread is present, which only a CAPPED (yellow) frame"
                   " produces -- the count reached its cap, and the cap is at"
                   " or just above this high")
    elif touch > 2:
        verdict = "a plateau, so a real cap is plausible"
    else:
        verdict = "one touch of a running maximum, no cap evidence in THIS window"
    return (f"(Exp observed high {cap:.0f}, reached by {touch} of {len(vals)} samples"
          f" -- {verdict})")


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
    # Not a known cap: `cap` is a running maximum over the window, so a run that
    # SETS the maximum reports time "at" it by construction. A real cap shows as a
    # plateau -- several samples resting on the same value while income continues.
    # One touch is the top of an oscillation. Measured 2026-12-27: the figure rose
    # 24916 -> 24931 between two reviews 10 min apart. That ruled out a cap AT
    # 24916, not a cap as such -- the stock was still climbing towards one, and
    # the misread branch below later proved the cap exists just above 25001.
    # Dedupe by timestamp: the metrics writer emits the same reading twice at the
    # same second often enough to matter here (2026-12-27 03:01:04 logged 24983
    # twice, and 02:55:59 logged 24731 twice). Counting a duplicate as a second
    # independent touch biases this straight towards declaring a plateau, which
    # is the verdict that would reopen "fire more because income is wasted".
    seen, vals = set(), []
    for ts, v in data.get("bombs.exp", []):
        if ts in seen:
            continue
        seen.add(ts)
        vals.append(_num(v) or 0)
    print(cap_verdict(vals, cap))


if __name__ == "__main__":
    main()
