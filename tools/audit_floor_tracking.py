"""How well floor tracking (features/detect_floor.py) matched Floor Select.

Every Floor Select read is an exact, independent check of the tracked floor.
detect_floor records each one in temp/metrics.csv as
    timestamp, floor_check, "outcome|tracked|panel|tracked_source|age_s"
with outcome agree / wrong (the tracked floor was exact), behind (exact but
a few seconds old while floor Auto descended about a floor a second; the
open panel hides the banners), approx-agree / approx-wrong (it was already
marked stale or approximate) or unknown. age_s is missing in the first rows.
Wrong exact values also left the last mine frame in temp/floor_audit/.

Usage:
    python tools/audit_floor_tracking.py [--since "2026-12-05 00:00"] [--csv temp/metrics.csv]
"""
import argparse
import collections
import csv
import os


def load(path, since=""):
    rows = []
    with open(path, newline="", encoding="utf-8", errors="replace") as fh:
        for row in csv.reader(fh):
            if len(row) == 3 and row[1] == "floor_check" and row[0] >= since:
                parts = row[2].split("|")
                if len(parts) == 4:
                    parts.append("")
                if len(parts) == 5:
                    rows.append((row[0],) + tuple(parts))
    return rows


def report(rows):
    if not rows:
        return "no floor_check rows (floor tracking audit starts with the deploy of this tool)"
    out = [f"{len(rows)} panel checks, {rows[0][0]} .. {rows[-1][0]}"]
    outcomes = collections.Counter(r[1] for r in rows)
    exact = outcomes["agree"] + outcomes["wrong"] + outcomes["behind"]
    if exact:
        out.append(f"exact tracked floor right: {outcomes['agree']}/{exact} ({100.0 * outcomes['agree'] / exact:.1f}%)"
                   f"; behind a fast descent: {outcomes['behind']}; wrong: {outcomes['wrong']}")
    approx = outcomes["approx-agree"] + outcomes["approx-wrong"]
    if approx:
        out.append(f"approximate/stale floor right anyway: {outcomes['approx-agree']}/{approx}")
    if outcomes["unknown"]:
        out.append(f"no floor known yet (after a restart): {outcomes['unknown']}")
    by_source = collections.defaultdict(collections.Counter)
    for _ts, outcome, _t, _p, source, _age in rows:
        if outcome in ("agree", "wrong", "behind"):
            by_source[source or "-"][outcome] += 1
    for source, c in sorted(by_source.items()):
        out.append(f"  tracked from {source}: {c['agree']}/{sum(c.values())} right")
    wrong = [r for r in rows if r[1] == "wrong"]
    if wrong:
        out.append("wrong exact floors (frames in temp/floor_audit/):")
        for ts, _o, tracked, panel, source, age in wrong:
            off = int(panel) - int(tracked) if tracked.isdigit() and panel.isdigit() else "?"
            age_note = f", {age}s old" if age else ""
            out.append(f"  {ts}  tracked {tracked} ({source}{age_note}), panel {panel}, off by {off}")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--csv", default=os.path.join("temp", "metrics.csv"))
    ap.add_argument("--since", default="")
    args = ap.parse_args()
    print(report(load(args.csv, args.since)))


if __name__ == "__main__":
    main()
