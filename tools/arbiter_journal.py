"""Summarise the arbiter shadow journal (temp/decisions.jsonl, features/arbiter.py).

Read-only. Groups the disagreements by kind (the text before "legacy=" /
"shows" / "(", so the counts do not split them) and prints, per kind, the
number of checks, the first and last time and one example with the
decision's last reasons.

    python tools/arbiter_journal.py [temp/decisions.jsonl ...] [--examples N] [--stage exp_autofire]

Rotated files (decisions.jsonl.1, .2) can be passed too; they are read in
the order given.
"""
import argparse
import json
import re
import sys
from collections import OrderedDict
from pathlib import Path

DEFAULT = Path(__file__).resolve().parent.parent / "temp" / "decisions.jsonl"


def kind_of(diff):
    """'autofire legacy=exp arbiter=mega' -> 'autofire'; 'drone state shows ...' -> 'drone state';
    "star move legacy='moved ...' ..." -> 'star move'."""
    m = re.match(r"(.+?)\s+(?:legacy[= ]|shows |\()", diff)
    return (m.group(1) if m else diff).strip()


def read(paths):
    for path in paths:
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        yield json.loads(line)
                    except ValueError:
                        continue
        except OSError as exc:
            print(f"cannot read {path}: {exc}", file=sys.stderr)


def summarise(records, stage=None, examples=1):
    """{kind: {"count", "first", "last", "examples": [(time, diff, because)]}}, plus totals."""
    kinds = OrderedDict()
    total = differing = 0
    for rec in records:
        if stage and rec.get("stage") != stage:
            continue
        total += 1
        diffs = rec.get("differs") or []
        if diffs:
            differing += 1
        for diff in diffs:
            k = kind_of(diff)
            entry = kinds.setdefault(k, {"count": 0, "first": rec.get("time"), "last": None, "examples": []})
            entry["count"] += 1
            entry["last"] = rec.get("time")
            if len(entry["examples"]) < examples:
                because = (rec.get("decision") or {}).get("because") or []
                entry["examples"].append((rec.get("time"), rec.get("stage"), diff, because[-4:]))
    return {"checks": total, "differing": differing, "kinds": kinds}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", default=[str(DEFAULT)])
    ap.add_argument("--examples", type=int, default=1)
    ap.add_argument("--stage", default=None, help="exp_autofire or star_floor")
    args = ap.parse_args(argv)
    out = summarise(read(args.paths), args.stage, args.examples)
    print(f"{out['checks']} checks, {out['differing']} with a difference")
    for kind, e in sorted(out["kinds"].items(), key=lambda kv: -kv[1]["count"]):
        print(f"\n{kind}: {e['count']}x  first {e['first']}  last {e['last']}")
        for when, stage, diff, because in e["examples"]:
            print(f"  e.g. {when} [{stage}] {diff}")
            for line in because:
                print(f"       - {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
