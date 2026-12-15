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
    python tools/w2_upgrade_report.py [--base-dir PATH] [--since "2026-12-14 20:21"]
                                      [--until "2026-12-15 04:28"] [--marks 5,10,15,20,25,30]
                                      [--rows] [--floors]
"""
import argparse
import collections
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from features.upgrade_rows import KNOWN_CAPS, LOG_NAME, maxed_level  # noqa: E402
from tools import xp_rates  # noqa: E402

DEFAULT_MARKS = (5, 10, 15, 20, 25, 30, 40, 50, 60)
PRESTIGE = "before_prestige"   # the pets prestige's own Buy All (after its Sell All)

# One reading of a run: hidden maxed rows already counted at their cap.
Point = collections.namedtuple("Point", "ts w2 unnamed levels floor label")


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
    """[Point] for one run's records, hidden maxed rows counted at
    `maxed_level`."""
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
        out.append(Point(rec["ts"], w2, unnamed, levels, rec.get("floor"), rec.get("label")))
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
    for p in run["timeline"]:
        if (p.ts - run["start"]) / 60 > minutes:
            break
        total = p.w2
    return total


def first_buy(run):
    for p in run["timeline"]:
        if p.w2 > 0:
            return (p.ts - run["start"]) / 60
    return None


def _median(vals, digits=1):
    return f"{statistics.median(vals):.{digits}f}" if vals else "-"


def by_floor(runs):
    """{floor: {"bought": [per-run levels bought on it], "first_total": [...],
    "first_min": [...]}} plus the prestige Buy All under the key PRESTIGE.
    The rise between two readings goes to the later reading's floor: the
    Craft + Buy whose scan it is bought on that floor."""
    out = collections.defaultdict(lambda: {"bought": [], "first_total": [], "first_min": []})
    for r in runs:
        bought, seen, prev = collections.Counter(), set(), 0
        for p in r["timeline"]:
            key = PRESTIGE if p.label == PRESTIGE else p.floor
            if key is None:
                continue
            bought[key] += max(0, p.w2 - prev)
            prev = max(prev, p.w2)
            if key != PRESTIGE and key not in seen:
                seen.add(key)
                out[key]["first_total"].append(p.w2)
                out[key]["first_min"].append((p.ts - r["start"]) / 60)
        for key in set(bought) | seen:
            out[key]["bought"].append(bought[key])
    return out


def floor_report(runs):
    stats = by_floor(runs)
    lines = ["W2 levels by floor (rise between readings credited to the later reading's floor;",
             "first reading = the first Craft + Buy scan on that floor):",
             "floor  runs  bought total  median/run  mean/run  | at first reading: median W2  median min"]
    floors = sorted(k for k in stats if k != PRESTIGE)
    for key in floors + ([PRESTIGE] if PRESTIGE in stats else []):
        st = stats[key]
        name = "prest" if key == PRESTIGE else f"{key:5d}"
        lines.append(f"{name}  {len(st['bought']):4d}  {sum(st['bought']):12d}  {_median(st['bought']):>10}  "
                     f"{statistics.mean(st['bought']):8.1f}  | {_median(st['first_total']):>15}  {_median(st['first_min']):>10}")
    return "\n".join(lines)


def row_timing(runs):
    """{name: {"first": [(min, floor)], "capped": [(min, floor)], "final": [level]}}
    over finished runs: when each row got its first level and reached its
    known cap."""
    out = collections.defaultdict(lambda: {"first": [], "capped": [], "final": []})
    for r in runs:
        if r["live"]:
            continue
        names = {n for p in r["timeline"] for n in p.levels if n.startswith("w2_")}
        for n in names:
            first = capped = None
            for p in r["timeline"]:
                lv = p.levels.get(n, 0)
                at = ((p.ts - r["start"]) / 60, p.floor)
                if first is None and lv > 0:
                    first = at
                if capped is None and n in KNOWN_CAPS and lv >= KNOWN_CAPS[n]:
                    capped = at
            out[n]["final"].append(r["timeline"][-1].levels.get(n, 0))
            if first:
                out[n]["first"].append(first)
            if capped:
                out[n]["capped"].append(capped)
    return out


def _fmt(v, width=5, digits=0):
    return " " * (width - 1) + "-" if v is None else f"{v:{width}.{digits}f}"


def report(runs, marks, rows=False):
    lines = []
    head = "run start         min  best  1st W2  final  W2/h  unnamed |" + "".join(f"{m:>5}" for m in marks)
    lines += ["Per run (W2 levels bought by each run-time mark in minutes; * = in progress):", head]
    for r in runs:
        dur = (r["end"] - r["start"]) / 60
        final, unnamed = r["timeline"][-1].w2, r["timeline"][-1].unnamed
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
        finals = [r["timeline"][-1].w2 for r in done]
        durs = [(r["end"] - r["start"]) / 60 for r in done]
        lines.append(f"\nFinished runs: {len(done)}, median length {statistics.median(durs):.1f} min, "
                     f"median final {statistics.median(finals):.0f} levels, "
                     f"{sum(finals) / sum(durs) * 60:.1f} W2 levels per hour of run time overall")
    if rows:
        timing = row_timing(runs)
        lines += ["", f"Per row over {len(done)} finished runs (final: rows absent from a run count 0; "
                      "first / capped: runs, median run minute and floor):",
                  "  row                          cap  final  max | first lvl: runs   min  floor | capped: runs   min  floor"]
        for n in sorted(timing):
            st = timing[n]
            finals = st["final"] + [0] * (len(done) - len(st["final"]))
            first, capped = st["first"], st["capped"]
            lines.append(f"  {n:28s} {KNOWN_CAPS.get(n, '?'):>3}  {statistics.median(finals):5.1f}  {max(finals):3d} |"
                         f"            {len(first):4d} {_median([m for m, _f in first]):>5} {_median([f for _m, f in first if f], 0):>6} |"
                         f"         {len(capped):4d} {_median([m for m, _f in capped]):>5} {_median([f for _m, f in capped if f], 0):>6}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-dir", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "temp"))
    ap.add_argument("--since", help='"YYYY-MM-DD HH:MM[:SS]": only runs that started then or later')
    ap.add_argument("--until", help='"YYYY-MM-DD HH:MM[:SS]": only runs that ended by then (a setting change)')
    ap.add_argument("--marks", default=",".join(str(m) for m in DEFAULT_MARKS))
    ap.add_argument("--live-gap", type=float, default=10.0, help="minutes; the last run is live if read this recently")
    ap.add_argument("--rows", action="store_true", help="per row: final level, first level and cap reached (minute, floor)")
    ap.add_argument("--floors", action="store_true", help="W2 levels bought per floor")
    args = ap.parse_args(argv)
    def stamp(text):
        return xp_rates._ts(text if text.count(":") == 2 else text + ":00") if text else None

    since, until = stamp(args.since), stamp(args.until)
    records = load_records(os.path.join(args.base_dir, LOG_NAME))
    data = xp_rates.load(os.path.join(args.base_dir, "metrics.csv"))
    now = max([time.time()] if not records else [records[-1]["ts"], data["level"][-1][0] if data["level"] else 0])
    runs = select(split_runs(records, xp_rates.runs(data), now, args.live_gap * 60), since, until)
    marks = [int(m) for m in args.marks.split(",") if m.strip()]
    print(report(runs, marks, rows=args.rows))
    if args.floors:
        print()
        print(floor_report(runs))


def select(runs, since=None, until=None):
    """Whole runs only: started at or after `since`, ended by `until` (a run
    that straddles a setting change belongs to neither side)."""
    return [r for r in runs if (since is None or r["start"] >= since)
            and (until is None or (not r["live"] and r["end"] <= until))]


if __name__ == "__main__":
    main()
