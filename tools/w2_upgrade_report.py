"""World 2 upgrade levels per prestige run time, from temp/upgrade_rows.jsonl
and temp/metrics.csv (read-only; owner 2026-12-15, Dwarf quest data).

read_upgrade_rows records the World 2 row levels after every Craft + Buy
cycle and before a prestige. This tool splits the records into runs at the
level drops in metrics.csv (tools/xp_rates.runs) and rebuilds each run's
World 2 total from the rows themselves, not from the stored w2_total:

- a row keeps its highest read level in the run (an unread or skipped row in
  one scan does not drop it to 0);
- a row seen earlier in the run that a complete scan no longer shows is
  hidden by the game at its cap and counts `upgrade_rows.maxed_level`
  (records before 2026-12-14 21:52 have no "maxed" key, and later ones
  counted a row bought from 0 to its cap in one pass as 0); a row that shows
  again later was not maxed;
- names not in the icon library (`row_<n>`) are not counted; their summed
  level is listed apart ("unnamed").

The last run is in progress when its last level reading is under
`--live-gap` minutes old; it is marked "*" and counts at the marks it has
reached ("partial up to that time").

Usage:
    python tools/w2_upgrade_report.py [--base-dir PATH] [--since "2026-12-14 15:00"]
                                      [--marks 5,10,15,20,25,30] [--rows]
"""
import argparse
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from features.upgrade_rows import LOG_NAME, maxed_level  # noqa: E402
from tools import xp_rates  # noqa: E402

DEFAULT_MARKS = (5, 10, 15, 20, 25, 30, 40, 50, 60)


def load_records(path):
    out = []
    with open(path) as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("ts"):
                out.append(rec)
    out.sort(key=lambda r: r["ts"])
    return out


def rebuild(records):
    """[(ts, w2_total, unnamed_total, {name: level})] for one run's records,
    hidden maxed rows counted at `maxed_level`."""
    best, caps, maxed, out = {}, {}, set(), []
    for rec in records:
        rows = rec.get("rows") or {}
        for name, level in rows.items():
            maxed.discard(name)   # shown again: it was not maxed
            if level is not None:
                best[name] = max(level, best.get(name, 0))
            else:
                best.setdefault(name, 0)
        for name, cap in (rec.get("caps") or {}).items():
            caps[name] = max(cap, caps.get(name, 0))
        for name, level in (rec.get("maxed") or {}).items():
            if name not in rows:
                best[name] = max(level or 0, best.get(name, 0))
                maxed.add(name)
        if rec.get("complete", True):
            maxed.update(n for n in best if n.startswith("w2_") and n not in rows)
        levels = {n: (maxed_level(n, lv, caps.get(n)) if n in maxed else lv)
                  for n, lv in best.items()}
        w2 = sum(lv for n, lv in levels.items() if n.startswith("w2_"))
        unnamed = sum(lv for n, lv in levels.items() if not n.startswith("w2_"))
        out.append((rec["ts"], w2, unnamed, levels))
    return out


def split_runs(records, level_runs, now, live_gap_s):
    """One dict per run that has upgrade records."""
    out = []
    for i, run in enumerate(level_runs):
        start = run["start"]
        stop = level_runs[i + 1]["start"] if i + 1 < len(level_runs) else float("inf")
        recs = [r for r in records if start <= r["ts"] < stop]
        if not recs:
            continue
        live = stop == float("inf") and now - run["end"] < live_gap_s
        end = now if live else max(run["end"], recs[-1]["ts"])
        out.append({"start": start, "end": end, "best": run["best"], "live": live,
                    "prestiged": any(r.get("label") == "before_prestige" for r in recs),
                    "timeline": rebuild(recs)})
    return out


def at_mark(run, minutes):
    """W2 total of the last reading at or before `minutes` into the run; None
    when the run did not last that long."""
    if (run["end"] - run["start"]) / 60 < minutes:
        return None
    total = 0
    for ts, w2, _u, _l in run["timeline"]:
        if (ts - run["start"]) / 60 > minutes:
            break
        total = w2
    return total


def first_buy(run):
    for ts, w2, _u, _l in run["timeline"]:
        if w2 > 0:
            return (ts - run["start"]) / 60
    return None


def _fmt(v, width=5, digits=0):
    return " " * (width - 1) + "-" if v is None else f"{v:{width}.{digits}f}"


def report(runs, marks, rows=False):
    lines = []
    head = "run start         min  best  1st W2  final  W2/h  unnamed |" + "".join(f"{m:>5}" for m in marks)
    lines += ["Per run (W2 levels bought by each run-time mark in minutes; * = in progress):", head]
    for r in runs:
        dur = (r["end"] - r["start"]) / 60
        _ts, final, unnamed, _l = r["timeline"][-1]
        rate = final / dur * 60 if dur > 0 else None
        tag = "*" if r["live"] else ("p" if r["prestiged"] else " ")
        lines.append(f"{time.strftime('%m-%d %H:%M', time.localtime(r['start']))}{tag}  "
                     f"{dur:5.1f} {r['best']:5d}  {_fmt(first_buy(r), 6, 1)}  {final:5d} {_fmt(rate, 5)}  {unnamed:7d} |"
                     + "".join(_fmt(at_mark(r, m)) for m in marks))
    lines += ["", "Across runs, at each run-time mark (runs that reached it, the live run included):",
              "  min   runs  median   mean   min   max   median W2/h"]
    for m in marks:
        vals = [v for v in (at_mark(r, m) for r in runs) if v is not None]
        if not vals:
            continue
        lines.append(f"{m:5d}  {len(vals):5d}  {statistics.median(vals):6.1f} {statistics.mean(vals):6.1f} "
                     f"{min(vals):5d} {max(vals):5d}   {statistics.median(vals) / m * 60:8.1f}")
    done = [r for r in runs if not r["live"]]
    if done:
        finals = [r["timeline"][-1][1] for r in done]
        durs = [(r["end"] - r["start"]) / 60 for r in done]
        lines.append(f"\nFinished runs: {len(done)}, median length {statistics.median(durs):.1f} min, "
                     f"median final {statistics.median(finals):.0f} levels, "
                     f"{sum(finals) / sum(durs) * 60:.1f} W2 levels per hour of run time overall")
    if rows:
        names = sorted({n for r in done for n in r["timeline"][-1][3] if n.startswith("w2_")})
        lines += ["", "Median final level per row (finished runs; rows absent from a run count 0):"]
        for n in names:
            vals = [r["timeline"][-1][3].get(n, 0) for r in done]
            lines.append(f"  {n:28s} {statistics.median(vals):5.1f}  (max {max(vals)})")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-dir", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "temp"))
    ap.add_argument("--since", help='"YYYY-MM-DD HH:MM[:SS]"')
    ap.add_argument("--marks", default=",".join(str(m) for m in DEFAULT_MARKS))
    ap.add_argument("--live-gap", type=float, default=10.0, help="minutes; the last run is live if read this recently")
    ap.add_argument("--rows", action="store_true", help="median final level per row")
    args = ap.parse_args(argv)
    since = None
    if args.since:
        since = args.since if args.since.count(":") == 2 else args.since + ":00"
    records = load_records(os.path.join(args.base_dir, LOG_NAME))
    if since:
        records = [r for r in records if r["ts"] >= xp_rates._ts(since)]
    data = xp_rates.load(os.path.join(args.base_dir, "metrics.csv"), since=since)
    now = max([time.time()] if not records else [records[-1]["ts"], data["level"][-1][0] if data["level"] else 0])
    runs = split_runs(records, xp_rates.runs(data), now, args.live_gap * 60)
    marks = [int(m) for m in args.marks.split(",") if m.strip()]
    print(report(runs, marks, rows=args.rows))


if __name__ == "__main__":
    main()
