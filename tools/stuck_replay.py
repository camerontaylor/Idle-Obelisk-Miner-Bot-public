"""Replay bot.log through the stuck guard detectors (core/stuck_guard.py).

    python tools/stuck_replay.py bot.log.3 bot.log.2 bot.log.1 bot.log [--hours 24]

Read-only: parses the log files (oldest first), feeds the logged taps,
workflow aborts and mine evidence to a Guard with the log's clock, and
prints what would have fired. Limits: bot.log has no frames, so the
same_target rule can only be listed as unverified candidates (the count
rule met, screen change unknown); taps that are not logged (floors buttons,
targets, ui_nav) are missing; no_progress uses log lines as a proxy for the
mine HUD (level scans, floor banners, star catches) and a running workflow
as "a feature works in a menu".
"""
import argparse
import collections
import datetime as dt
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import stuck_guard as sg  # noqa: E402

LINE = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] (.*)$")
WF_START = re.compile(r"^\[WF:([\w-]+)\] starting")
WF_END = re.compile(r"^\[WF:([\w-]+)\] (completed|cancelled)")
WF_ABORT = re.compile(r"^\[WF:([\w-]+)\] step (\d+) \((\w+)\) (?:reported failure -> abort|failed:)")
CLICK = re.compile(r"^\[WF\] click_(?:template|rotating) '([^']+)' hit.*?clicks=(\d+) interval=([\d.]+)s")
TAP_XY = re.compile(r"^\[WF\] tap_xy \((\d+),(\d+)\).*?(?:count=(\d+) interval=([\d.]+)s)?$")
TAP_ROI = re.compile(r"^\[WF\] tap_roi roi=\((\d+),(\d+),(\d+),(\d+)\)")
BUY_ROWS = re.compile(r"^\[WF\] buy_rows: '([^']+)'.* -> tap")
FEATURE = re.compile(r"^\[(LOOTBUG|FOUNDERS|FREEBIES|ITEMS|SMART_CRAFT|SKILL_TREE)\] tap (.+?) at \(")
FLOOR_AUTO = re.compile(r"^\[FLOOR_AUTO\] .*switching it (on|off) at")
STARS = re.compile(r"^\[CATCH\] stars: (\d+) tap")
GRAINBOW = re.compile(r"^\[GRAINBOW\] .*?(\d+) hold\(s\)")
EVENT = re.compile(r"^\[WF\] \[EVENT\] collected: (\d+) hold")
MINE = re.compile(r"^\[LEVEL\] Level scanned|^\[FLOOR\] floor \d+ \(banner|on the mine|^\[CATCH\] stars:")
PAUSED = re.compile(r"automation paused")


def replay(lines, since=None, settings=None):
    g = sg.Guard(settings)
    fired, candidates = [], []
    counts = collections.Counter()
    running = None
    last_wf = last_pause = last_start = None
    mine_seen = False
    next_check = None

    def tap(name, scope, now):
        before = g.stats["same_target_unverified"]
        out = g.note_tap(name, scope, running, 0, 0, now=now)
        counts["counted taps" if scope not in sg.EXCLUDED_SCOPES else f"excluded ({scope})"] += 1
        if g.stats["same_target_unverified"] > before:
            candidates.append((now, name))
        return out

    for raw in lines:
        m = LINE.match(raw.rstrip("\n"))
        if not m:
            continue
        now = dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp()
        msg = m.group(2)
        if since is not None and now < since:
            continue
        if msg.startswith("[SCREENSHOT]"):
            continue
        out = []
        # -- progress proxy, every CHECK_S of log time --
        if next_check is None:
            next_check = now
        while next_check <= now:
            active = (last_wf is not None and next_check - last_wf < 600
                      and (last_pause is None or next_check - last_pause > 60)
                      and (last_start is None or next_check - last_start > 120))
            page = "mine" if mine_seen else ("menu_page" if running else "unknown")
            out += g.check_progress(page, active, lock_held=bool(running), now=next_check)
            mine_seen = False
            next_check += sg.CHECK_S
        if MINE.search(msg):
            mine_seen = True
        if PAUSED.search(msg):
            last_pause = now
        if msg.startswith("[STARTUP]"):
            last_start = now
        if msg.startswith("[WF"):
            last_wf = now
        if (mm := WF_START.match(msg)):
            running = mm.group(1)
            out += g.note_step(f"{running}/start", now=now)
        elif (mm := WF_END.match(msg)):
            if mm.group(2) == "completed":
                g.workflow_done(mm.group(1))
            if mm.group(1) == running:
                running = None
        elif (mm := WF_ABORT.match(msg)):
            out += g.note_step_end(f"{mm.group(1)}/0.{mm.group(2)}:{mm.group(3)}", False, now=now)
            if mm.group(1) == running:
                running = None
        elif (mm := CLICK.match(msg)):
            n, gap = int(mm.group(2)), float(mm.group(3))
            for i in range(n):
                out += tap(mm.group(1), "click_template" if i == 0 else "step_repeat", now + i * gap)
        elif (mm := TAP_XY.match(msg)):
            n = int(mm.group(3) or 1)
            gap = float(mm.group(4) or 0.2)
            for i in range(n):
                out += tap(f"tap_xy({mm.group(1)},{mm.group(2)})", "tap_xy" if i == 0 else "step_repeat",
                           now + i * gap)
        elif (mm := TAP_ROI.match(msg)):
            out += tap("tap_roi({},{},{},{})".format(*mm.groups()), "tap_roi", now)
        elif (mm := BUY_ROWS.match(msg)):
            out += tap(f"buy_rows:{mm.group(1)}", "buy_rows", now)
        elif (mm := FEATURE.match(msg)):
            feature = mm.group(1).lower()
            out += tap(f"{feature}:{mm.group(2)}", f"{feature}-worker", now)
        elif (mm := FLOOR_AUTO.match(msg)):
            out += tap(f"floor_auto:{mm.group(1)}", "floor-auto-worker", now)
        elif (mm := STARS.match(msg)):
            for _ in range(int(mm.group(1))):
                out += tap("star", "star-catcher-worker", now)
        elif (mm := GRAINBOW.match(msg)):
            for _ in range(int(mm.group(1))):
                out += tap("grainbow:hold", "grainbow", now)
        elif (mm := EVENT.match(msg)):
            for _ in range(int(mm.group(1))):
                out += tap("event:hold", "event_collect", now)
        for reason, detail in out:
            fired.append((now, reason, detail))
    return {"fired": fired, "stats": g.stats, "counts": counts, "candidates": candidates}


def _fmt(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%m-%d %H:%M:%S")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("logs", nargs="+", help="log files, oldest first")
    ap.add_argument("--hours", type=float, default=24.0, help="only the last N hours of the newest line")
    args = ap.parse_args(argv)
    lines = []
    for path in args.logs:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines.extend(fh)
    last = None
    for raw in reversed(lines):
        m = LINE.match(raw)
        if m:
            last = dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp()
            break
    first = next((LINE.match(r) for r in lines if LINE.match(r)), None)
    since = last - args.hours * 3600 if last else None
    result = replay(lines, since=since)
    print(f"log span {first.group(1) if first else '?'} .. {_fmt(last) if last else '?'}")
    print("taps:", dict(result["counts"]))
    print("raw rule hits (before the 10 min rate limit):", dict(result["stats"]))
    by = collections.Counter(r.split(":", 1)[0] for _, r, _ in result["fired"])
    print("would have fired:", dict(by))
    for ts, reason, detail in result["fired"]:
        print(f"  {_fmt(ts)} {reason}: {detail}")
    cands = collections.Counter(name for _, name in result["candidates"])
    print("same_target candidates (count rule met; frames unknown in a log):", dict(cands.most_common(10)))
    for ts, name in result["candidates"][:10]:
        print(f"  {_fmt(ts)} {name}")


if __name__ == "__main__":
    main()
