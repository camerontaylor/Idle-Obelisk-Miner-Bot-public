"""Resource income from the collected-resources panel log.

Usage:
    python tools/resource_rates.py                         # temp/resource_panel.csv (+ rotated .1-.3)
    python tools/resource_rates.py --by strategy           # compare transmute-hold variants / plain auto-fire
    python tools/resource_rates.py --by floor --by autofire
    python tools/resource_rates.py --window 10             # one line per icon and 10-minute window
    python tools/resource_rates.py --since "2026-12-11 21:00" --kind bar
    python tools/resource_rates.py --ready bar_orange_flask=500e6   # when will the stock reach it?
    python tools/resource_rates.py --csv path/to/resource_panel.csv --json

The log is written by features/resource_panel.py (watcher on the star stream
frames, RESOURCE_PANEL_LOG on): one line per readable panel row and read,
columns ts, time, floor, row, kind, icon, gain, per_min, total, raw, strategy,
autofire.

Per resource (icon) and group the report gives:
  span      minutes covered (consecutive reads at most --gap seconds apart);
  rise/min  the sum of the stock's increases between consecutive reads per
            covered minute. Drops (Craft All using ores, selling, spending)
            are left out, so this is the collection speed; bars also rise
            from crafting, not only from Transmuter clears;
  net/min   the stock's change over the covered minutes, spending included;
  shown/min the mean of the panel's own "+X/m" readings. The game's rate is
            an average since the row appeared (it decays between pickups and
            jumps with a burst), so it lags; rise/min is the better number;
  bursts    rows that appeared with "+X" (no "/m"): count and the summed
            largest "+X" of each burst (Transmuter clears, vein and star
            pickups).
"""
import argparse
import csv
import json
import os
import sys
import time
from collections import OrderedDict, defaultdict
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV_PATH = os.path.join(ROOT, "temp", "resource_panel.csv")
GAP_S = 10.0          # reads further apart start a new segment (no rise is counted across)
BURST_GAP_S = 3.0     # a "+X" reading this long after the last one starts a new burst
GROUP_KEYS = ("strategy", "floor", "autofire", "kind", "row")


def load(paths, since=0.0, until=None):
    """Rows (dicts with typed ts/gain/total/per_min) from the CSV files, sorted by time."""
    rows = []
    for path in paths:
        if not os.path.exists(path):
            continue
        with open(path, newline="", encoding="utf-8") as fh:
            for rec in csv.DictReader(fh):
                try:
                    rec["ts"] = float(rec["ts"])
                    rec["gain"] = float(rec["gain"]) if str(rec.get("gain") or "").strip() else None
                    rec["total"] = float(rec["total"])
                    rec["per_min"] = str(rec.get("per_min", "0")).strip() in ("1", "True", "true")
                except (KeyError, TypeError, ValueError):
                    continue
                if rec["ts"] < since or (until is not None and rec["ts"] > until):
                    continue
                rows.append(rec)
    rows.sort(key=lambda r: (r["ts"], int(r.get("row") or 0)))
    return rows


def default_paths(path=CSV_PATH, keep=3):
    """The log and its rotated parts, oldest first."""
    return [f"{path}.{i}" for i in range(keep, 0, -1)] + [path]


def _group_key(rec, by):
    return tuple(str(rec.get(k, "")) or "-" for k in by)


def stats(rows, gap_s=GAP_S, burst_gap_s=BURST_GAP_S):
    """Income figures for the rows of ONE resource (one icon), in time order."""
    span_s = rise = net = 0.0
    last = None
    shown = []
    bursts = []                       # largest "+X" per burst
    prev = None
    burst_ts = None
    for r in rows:
        if prev is not None and r["ts"] - prev["ts"] <= gap_s:
            span_s += r["ts"] - prev["ts"]
            net += r["total"] - prev["total"]
            if r["total"] > prev["total"]:
                rise += r["total"] - prev["total"]
        last = r
        if r["gain"] is None:
            pass                  # total only (no "+X" shown): counts for rise/net
        elif r["per_min"]:
            shown.append(r["gain"])
        else:
            if burst_ts is None or r["ts"] - burst_ts > burst_gap_s or (bursts and r["gain"] < bursts[-1]):
                bursts.append(r["gain"])
            else:
                bursts[-1] = max(bursts[-1], r["gain"])
            burst_ts = r["ts"]
        prev = r
    minutes = span_s / 60.0
    return OrderedDict(
        reads=len(rows),
        span_min=round(minutes, 2),
        rise_per_min=(rise / minutes) if minutes > 0 else None,
        net_per_min=(net / minutes) if minutes > 0 else None,
        shown_per_min=(sum(shown) / len(shown)) if shown else None,
        bursts=len(bursts),
        burst_sum=sum(bursts),
        last_total=last["total"] if last else None,
        last_ts=last["ts"] if last else None,
    )


def summarize(rows, by=(), gap_s=GAP_S):
    """{(group..., icon): stats} for every group of `by` columns and icon."""
    parts = defaultdict(list)
    for r in rows:
        parts[_group_key(r, by) + (r.get("icon", "?"),)].append(r)
    return OrderedDict((key, stats(parts[key], gap_s)) for key in sorted(parts))


def windows(rows, window_s, by=(), gap_s=GAP_S):
    """{(window start, group..., icon): stats} in windows of window_s seconds."""
    parts = defaultdict(list)
    for r in rows:
        start = r["ts"] - r["ts"] % window_s
        parts[(start,) + _group_key(r, by) + (r.get("icon", "?"),)].append(r)
    return OrderedDict((key, stats(parts[key], gap_s)) for key in sorted(parts))


def ready_eta(rows, icon, target, recent_s=1800.0, gap_s=GAP_S, now=None):
    """When the stock of `icon` reaches `target` at the rise rate of the last
    recent_s seconds: {icon, total, target, rate_per_min, minutes, at} or None
    when the icon was never read. minutes is 0 when the stock is there,
    None without a positive rate."""
    mine = [r for r in rows if r.get("icon") == icon]
    if not mine:
        return None
    end = mine[-1]["ts"]
    st = stats([r for r in mine if r["ts"] >= end - recent_s], gap_s)
    total = st["last_total"]
    rate = st["rise_per_min"]
    if total >= target:
        minutes = 0.0
    elif rate and rate > 0:
        minutes = (target - total) / rate
    else:
        minutes = None
    now = end if now is None else now
    return OrderedDict(icon=icon, total=total, target=target, rate_per_min=rate,
                       minutes=None if minutes is None else round(minutes, 1),
                       at=None if minutes is None else now + minutes * 60.0)


def fmt(value):
    if value is None:
        return "-"
    value = float(value)
    if abs(value) >= 1e5:
        return f"{value:.3g}".replace("e+0", "e").replace("e+", "e")
    if abs(value) >= 100:
        return f"{value:.0f}"
    return f"{value:.2f}"


def _parse_since(text):
    if not text:
        return 0.0
    for pattern in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, pattern).timestamp()
        except ValueError:
            pass
    raise SystemExit(f"--since: use 'YYYY-MM-DD HH:MM', got {text!r}")


def _amount(text):
    from_suffix = {"k": 1e3, "m": 1e6, "b": 1e9, "t": 1e12}
    text = text.strip().lower()
    if text and text[-1] in from_suffix:
        return float(text[:-1]) * from_suffix[text[-1]]
    return float(text)


def print_table(result, by, window=False):
    head = (["window"] if window else []) + list(by) + ["icon", "reads", "span_min", "rise/min", "net/min",
                                                         "shown/min", "bursts", "burst_sum", "last_total"]
    lines = [head]
    for key, st in result.items():
        lead = list(key)
        if window:
            lead[0] = time.strftime("%m-%d %H:%M", time.localtime(lead[0]))
        lines.append([str(v) for v in lead] + [str(st["reads"]), f"{st['span_min']:.1f}", fmt(st["rise_per_min"]),
                                               fmt(st["net_per_min"]), fmt(st["shown_per_min"]), str(st["bursts"]),
                                               fmt(st["burst_sum"]), fmt(st["last_total"])])
    widths = [max(len(line[i]) for line in lines) for i in range(len(head))]
    for line in lines:
        print("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(line)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", action="append", help="log file(s); default temp/resource_panel.csv and its rotations")
    ap.add_argument("--since", help="'YYYY-MM-DD HH:MM'")
    ap.add_argument("--until", help="'YYYY-MM-DD HH:MM'")
    ap.add_argument("--by", action="append", choices=GROUP_KEYS, default=[],
                    help="group by this column (repeatable); default: icon only")
    ap.add_argument("--window", type=float, help="minutes per window (one line per window and icon)")
    ap.add_argument("--kind", help="only this kind (ore, bar, vein, star; 'ore?' rows count as ore)")
    ap.add_argument("--icon", action="append", help="only this icon (repeatable)")
    ap.add_argument("--gap", type=float, default=GAP_S, help="seconds between reads that still count as covered")
    ap.add_argument("--ready", action="append", metavar="ICON=AMOUNT",
                    help="minutes until the stock of ICON reaches AMOUNT (e.g. bar_pink=4e9) at the recent rise rate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    paths = args.csv or default_paths()
    rows = load(paths, _parse_since(args.since), _parse_since(args.until) if args.until else None)
    if args.kind:
        rows = [r for r in rows if r.get("kind", "").rstrip("?") == args.kind]
    if args.icon:
        rows = [r for r in rows if r.get("icon") in set(args.icon)]
    if not rows:
        print("no rows (is RESOURCE_PANEL_LOG on? log: " + ", ".join(paths) + ")")
        return 1
    if args.ready:
        out = []
        for spec in args.ready:
            icon, _, amount = spec.partition("=")
            eta = ready_eta(rows, icon, _amount(amount), gap_s=args.gap)
            out.append(eta or {"icon": icon, "error": "never read"})
        if args.json:
            print(json.dumps(out, indent=1))
        else:
            for eta in out:
                if "error" in eta:
                    print(f"{eta['icon']}: never read")
                elif eta["minutes"] is None:
                    print(f"{eta['icon']}: {fmt(eta['total'])} of {fmt(eta['target'])}, no recent rise")
                else:
                    at = time.strftime("%H:%M", time.localtime(eta["at"]))
                    print(f"{eta['icon']}: {fmt(eta['total'])} of {fmt(eta['target'])}, "
                          f"{fmt(eta['rate_per_min'])}/min -> {eta['minutes']:.1f} min (about {at})")
        return 0
    by = tuple(args.by)
    if args.window:
        result = windows(rows, args.window * 60.0, by, args.gap)
    else:
        result = summarize(rows, by, args.gap)
    if args.json:
        print(json.dumps([dict(key=list(k), **v) for k, v in result.items()], indent=1))
    else:
        print_table(result, by, window=bool(args.window))
    return 0


if __name__ == "__main__":
    sys.exit(main())
