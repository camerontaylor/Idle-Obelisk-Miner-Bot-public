"""Morning report: what the bot did in the last N hours (read-only).

Reads bot.log (+ rotations) and temp/ (metrics, run tracker, targets, arbiter
journal, incidents, Grainbow captures); see features/report.py.

Usage:
    python tools/report.py [--hours 12] [--json] [--base-dir PATH]

--base-dir points at a checkout (default: this one) whose bot.log and temp/
are read, e.g. the live ~/repos/Idle-Obelisk-Miner-Bot.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from features import report  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--hours", type=float, default=report.DEFAULT_HOURS)
    ap.add_argument("--json", action="store_true", help="print the JSON the dashboard card uses")
    ap.add_argument("--base-dir", default=None, help="checkout holding bot.log and temp/")
    args = ap.parse_args(argv)
    rep = report.build_report(args.hours, base_dir=args.base_dir)
    if args.json:
        print(json.dumps(rep, indent=1))
    else:
        sys.stdout.write(report.render_markdown(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
