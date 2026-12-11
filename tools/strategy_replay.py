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
# The activity that claims the floor -> today's floor owner
# (features.arbiter.legacy_owner's names). A yield clears the floor claim but
# leaves the target's prestige hold alone (targets.yield_floor).
CLAIM_LEGACY_OWNER = {"prestige": "prestige", "rainbow": "grainbow",
                      "star_park": "star", "target_farm": "target",
                      "vein_spend": "star", "star_follow": "star",
                      "delve": "contract", "hold": "star", "climb": "floor_auto"}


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
    from features.policy import activities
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
    # Phase 4a: recompute the winning activity claim and compare it with the
    # recorded claim and with today's floor owner.
    try:
        params = activities.params_from(strategy, beliefs, now=now)
        found = activities.claims(beliefs, params)
        claim = found[0].to_json() if found else None
        recomputed = claim
    except Exception as exc:
        claim, recomputed = None, {"error": f"{type(exc).__name__}: {exc}"}
    recorded_claim = record.get("claim")
    legacy_owner = record.get("legacy_owner")
    if legacy_owner is None:
        blocked = (record.get("legacy") or {}).get("floor_guard")
        if blocked is not None:
            from features.arbiter import legacy_owner as owner_from_blocked
            legacy_owner = owner_from_blocked(blocked)
    paused = bool((beliefs.get("automation_paused") and beliefs["automation_paused"].value)
                  or (beliefs.get("smart_craft_trip") and beliefs["smart_craft_trip"].value))
    owner_agree = None
    if legacy_owner is not None and not paused:
        activity_name = (claim or {}).get("activity")
        owner_agree = CLAIM_LEGACY_OWNER.get(activity_name) == legacy_owner
    recompute_agree = (recomputed == recorded_claim) if recorded_claim is not None else None
    return {"table": table, "why": why, "actuated": actuated, "arbiter": arbiter,
            "agree_actuated": table == actuated, "agree_arbiter": table == arbiter,
            "claim": claim, "recorded_claim": recorded_claim,
            "claim_owner": CLAIM_LEGACY_OWNER.get((claim or {}).get("activity")),
            "legacy_owner": legacy_owner, "owner_agree": owner_agree,
            "recompute_agree": recompute_agree}


def replay(records, examples=5):
    out = {"records": 0, "replayed": 0, "skipped_trial": 0, "errors": 0,
           "skipped_no_strategy": 0, "groups": {},
           "agree_actuated": 0, "agree_arbiter": 0, "agree_both": 0,
           "disagreements": [],
           # Phase 4a activity claims
           "claim_compared": 0, "claim_owner_agree": 0,
           "claim_recorded": 0, "claim_recompute_agree": 0,
           "claim_groups": {}, "claim_disagreements": []}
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
        if result.get("owner_agree") is not None:
            out["claim_compared"] += 1
            out["claim_owner_agree"] += bool(result["owner_agree"])
            if not result["owner_agree"]:
                key = (f"claim {result.get('claim', {}).get('activity')} "
                       f"(floor {result.get('claim', {}).get('floor')}) "
                       f"!= legacy {result.get('legacy_owner')}")
                group = out["claim_groups"].setdefault(
                    key, {"count": 0, "first": record.get("time"),
                          "why": (result.get("claim") or {}).get("why", "")})
                group["count"] += 1
                if len(out["claim_disagreements"]) < examples:
                    out["claim_disagreements"].append(
                        {"time": record.get("time"), "claim": result.get("claim"),
                         "legacy_owner": result.get("legacy_owner")})
        if result.get("recompute_agree") is not None:
            out["claim_recorded"] += 1
            out["claim_recompute_agree"] += bool(result["recompute_agree"])
            if not result["recompute_agree"] and len(out["claim_disagreements"]) < examples:
                out["claim_disagreements"].append(
                    {"time": record.get("time"), "recorded_claim": result.get("recorded_claim"),
                     "recomputed": result.get("claim")})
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
    if out["claim_compared"] or out["claim_recorded"]:
        print(f"activity claims: compared with the legacy owner: {out['claim_compared']} "
              f"({out['claim_owner_agree']} agree); recorded == recomputed: "
              f"{out['claim_recompute_agree']}/{out['claim_recorded']}")
        for item in out["claim_disagreements"]:
            print(f"  {item.get('time')}: " + json.dumps(item, default=str))
        for key, group in sorted(out["claim_groups"].items(), key=lambda kv: -kv[1]["count"]):
            print(f"  {group['count']}x {key} (first {group['first']}): {group['why']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
