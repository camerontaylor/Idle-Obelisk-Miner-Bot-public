# tools/strategy_replay.py - replay the arbiter journal through the bomb table
"""Replay the phase 3a bomb table on the arbiter's shadow journal.

Read-only. For every `exp_autofire` record in temp/decisions.jsonl (and the
rotated files passed with it), rebuild the beliefs from the record, run
features.policy.autofire.table on the record's strategy, and compare the
table's answer with:

  actuated  the bomb the slot was showing at the end of the check
            (the journal's top-level `actuated`)
  arbiter   the choice features.arbiter.decide() made (decision.autofire)

This is the shadow check for phase 3a: the table never actuates, so the only
question is whether its rows reproduce the intended answers. A record whose
table raises is counted as an error, never hidden; the record's own `table`
field is not trusted, the table is recomputed from the recorded beliefs.

Trial records are skipped, in a separate count:

  - written while TRANSMUTE_HOLD_FORCE was `hold_floor`, or
  - written while TRANSMUTE_HOLD was a trial variant (`pulse`, `alternate`,
    or any value that is neither `long` nor `off`).

`TRANSMUTE_HOLD=long` is the owner's adopted rule (2026-12-12, FORCE off): the
table models it as an input, so those records are replayed like any other.

    python tools/strategy_replay.py [journal ...] [--examples N] [--json]

Exit status 0 when a journal file could be opened (even when it is empty or
when the table disagrees); 2 when no input file could be opened.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    # The documented `python tools/strategy_replay.py` runs from the repo root
    # with tools/ as sys.path[0] (review follow-up 1, F5).
    sys.path.insert(0, str(ROOT))
DEFAULT = ROOT / "temp" / "decisions.jsonl"
ADOPTED = ("long", "off")


def read(paths, opened=None):
    """Records from every readable path; `opened` collects the paths opened."""
    for path in paths:
        try:
            fh = open(path, encoding="utf-8")
        except OSError:
            continue
        if opened is not None:
            opened.append(path)
        with fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def is_trial(record):
    """Whether the record was written during a TRANSMUTE_HOLD trial: FORCE on,
    or a mode that is not the adopted `long`/`off`."""
    settings = record.get("settings") or {}
    force = str(settings.get("TRANSMUTE_HOLD_FORCE")
                if "TRANSMUTE_HOLD_FORCE" in settings else "off").strip().lower()
    if force == "hold_floor":
        return True
    mode = settings.get("TRANSMUTE_HOLD")
    if mode is None:
        return False
    mode = str(mode).strip().lower()
    return mode not in ADOPTED


def beliefs_from(record):
    """Rebuild the belief dict from a journal record (the same keys and ages
    the shadow check saw)."""
    from features.beliefs import Belief
    now = float(record.get("ts") or 0.0)
    out = {}
    for key, item in (record.get("beliefs") or {}).items():
        if not isinstance(item, dict):
            continue
        age = item.get("age_s")
        ts = None if age is None else now - float(age)
        out[key] = Belief(item.get("value"), item.get("source") or "", ts,
                          bool(item.get("exact", True)))
    return out


def _strategy(record, beliefs):
    record_strategy = record.get("strategy")
    if isinstance(record_strategy, dict) and record_strategy:
        return record_strategy
    belief = beliefs.get("strategy")
    if belief is not None and isinstance(belief.value, dict):
        return belief.value
    return None


def replay_one(record):
    """One record's result dict, or None when it is not an exp_autofire check."""
    if record.get("stage") != "exp_autofire":
        return None
    if is_trial(record):
        return {"skipped": "trial"}
    from features.policy import autofire
    beliefs = beliefs_from(record)
    strategy = _strategy(record, beliefs)
    if strategy is None:
        return {"skipped": "no_strategy"}
    now = float(record.get("ts") or 0.0)
    forced = record.get("forced")
    try:
        table, why = autofire.table(beliefs, strategy, now=now, forced=forced)
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    decision = record.get("decision") or {}
    actuated = record.get("actuated")
    arbiter = decision.get("autofire")
    return {"table": table, "why": why, "actuated": actuated, "arbiter": arbiter,
            "agree_actuated": table == actuated, "agree_arbiter": table == arbiter}


def replay(records, examples=5):
    out = {"records": 0, "replayed": 0, "skipped_trial": 0, "errors": 0,
           "skipped_no_strategy": 0, "groups": {},
           "agree_actuated": 0, "agree_arbiter": 0, "agree_both": 0,
           "disagreements": []}
    for record in records:
        if record.get("stage") != "exp_autofire":
            continue
        out["records"] += 1
        result = replay_one(record)
        if result is None:
            continue
        if result.get("skipped"):
            if result["skipped"] == "trial":
                out["skipped_trial"] += 1
            else:
                out["skipped_no_strategy"] += 1
            continue
        if result.get("error"):
            out["errors"] += 1
            if len(out["disagreements"]) < examples:
                out["disagreements"].append({"time": record.get("time"), "error": result["error"]})
            continue
        out["replayed"] += 1
        out["agree_actuated"] += bool(result["agree_actuated"])
        out["agree_arbiter"] += bool(result["agree_arbiter"])
        out["agree_both"] += bool(result["agree_actuated"] and result["agree_arbiter"])
        if not result["agree_actuated"]:
            key = f"table {result['table']} != actuated {result['actuated']}"
            group = out["groups"].setdefault(key, {"count": 0, "first": record.get("time"),
                                                   "why": result["why"]})
            group["count"] += 1
        if (not result["agree_actuated"] or not result["agree_arbiter"]) \
                and len(out["disagreements"]) < examples:
            out["disagreements"].append({"time": record.get("time"), **result})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", default=[str(DEFAULT)])
    ap.add_argument("--examples", type=int, default=5)
    ap.add_argument("--json", action="store_true", help="print the result as one JSON object")
    args = ap.parse_args(argv)
    paths = args.paths or [str(DEFAULT)]
    opened = []
    out = replay(read(paths, opened), examples=args.examples)
    if not opened:
        print(f"no journal could be opened: {', '.join(paths)}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(out, indent=2, default=str))
        return 0
    print(f"exp_autofire records: {out['records']}")
    print(f"  replayed: {out['replayed']}  (trial records skipped: {out['skipped_trial']}; "
          f"no strategy: {out['skipped_no_strategy']})")
    print(f"  table errors: {out['errors']}")
    if out["replayed"]:
        print(f"  table == actuated: {out['agree_actuated']}/{out['replayed']}")
        print(f"  table == arbiter:  {out['agree_arbiter']}/{out['replayed']}")
        print(f"  table == both:     {out['agree_both']}/{out['replayed']}")
    for item in out["disagreements"]:
        print(f"  {item.get('time')}: " + json.dumps(item, default=str))
    for key, group in sorted(out["groups"].items(), key=lambda kv: -kv[1]["count"]):
        print(f"  {group['count']}x {key} (first {group['first']}): {group['why']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
