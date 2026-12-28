"""How many Transmuter pulses mark the rocks? (docs/TRANSMUTE_STATS.md)

  python tools/transmute_stats.py run 120
      watch the emulator for 120 s and print the result. Read only: it
      subscribes to the emulator's frames and sends no input. The bot does not
      need TRANSMUTE_STATS for this.
  python tools/transmute_stats.py report [--since "2026-12-28 18:00"] [--by floor|tag|hour]
      what the bot collected in temp/transmute_stats.jsonl (TRANSMUTE_STATS on).

`--file` names another log for either; `run` writes one only when it is given.
"""
import argparse
import json
import os
import sys
import time
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from features import transmute_stats as ts  # noqa: E402  (after the path fix)


def load(target, since=0.0):
    records = []
    for name in (target + ".1", target):
        if os.path.exists(name):
            with open(name, encoding="utf-8") as fh:
                records += [json.loads(line) for line in fh if line.strip()]
    return [r for r in records if r["ts"] >= since]


def show(rec, title, out=print):
    out(f"{title}  ({rec['seconds'] / 60:.1f} min, {rec.get('frames', 0)} frames, {rec.get('skipped', 0)} skipped)")
    out("  " + ts.describe(rec))
    out(f"  refill: {rec['refill_after_death_ms']} ms after the last rock died, "
        f"{rec['refill_after_landing_ms']} ms after the auto landing; {rec.get('landings', 0)} landings")
    if rec["early_ms"]:
        early = sorted((int(k), n) for k, n in rec["early_ms"].items())
        out("  taps before the refill, by ms: " + ", ".join(f"{ms}-{ms + ts.EARLY_STEP_MS}: {n}" for ms, n in early))
    minutes = rec["seconds"] / 60 or 1
    if rec["rise"]:
        out("  collected per min: " + ", ".join(f"{k} {v / minutes:.3g}" for k, v in sorted(rec["rise"].items())))


def run(args):
    from core import emu_grpc
    records = []
    end = time.monotonic() + args.seconds

    def write(rec):
        records.append(rec)
        if args.file:
            ts.append(rec, args.file)
    began, cpu = time.monotonic(), time.process_time()
    with emu_grpc.get_client(args.device).screenshot_stream() as stream:
        why = ts.collect(stream, write, lambda: time.monotonic() < end)
    if why != "stopped":
        print(f"ended early: {why}")
    if not records:
        sys.exit("nothing measured")
    show(ts.merge(records), f"run on {args.device}")
    print(f"  cost: {100 * (time.process_time() - cpu) / (time.monotonic() - began):.0f}% of one core")


def report(args):
    since = time.mktime(time.strptime(args.since, "%Y-%m-%d %H:%M")) if args.since else 0.0
    groups = OrderedDict()
    for rec in load(args.file or ts.path(), since):
        key = time.strftime("%m-%d %H:00", time.localtime(rec["ts"])) if args.by == "hour" else rec[args.by]
        groups.setdefault(key, []).append(rec)
    if not groups:
        sys.exit("no records (is TRANSMUTE_STATS on?)")
    for key, records in groups.items():
        show(ts.merge(records), f"{args.by} {key}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("seconds", type=float)
    r.add_argument("--device", default="emulator-5554")
    r.add_argument("--file")
    r.set_defaults(func=run)
    p = sub.add_parser("report")
    p.add_argument("--since")
    p.add_argument("--by", choices=("floor", "tag", "hour"), default="tag")
    p.add_argument("--file")
    p.set_defaults(func=report)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
