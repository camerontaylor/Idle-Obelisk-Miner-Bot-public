# tools/strategy_replay.py - replay the arbiter journal through the bomb table
"""Replay the phase 3a bomb table on the arbiter's shadow journal.

Read-only. For every `exp_autofire` record in temp/decisions.jsonl (and the
rotated files passed with it), rebuild the beliefs from the record, run
features.policy.autofire.table on the record's strategy, and compare the
table's answer with:

  actuated  the bomb the slot was showing at the end of the check
            (the journal's top-level `actuated`)
  arbiter   the choice features.arbiter.decide() made (decision.bomb since
            phase 3c, decision.autofire before)
  legacy    the legacy chain's answer, journaled next to it as `legacy_bomb`
            (phase 3c: the legacy decision runs as a reverse shadow until the
            owner signs off, see docs/ARCH_PHASE3B_DIFFERENCES.md)

The tool reads any record of the phase 3a-3c journal shape: while a phase ran
in shadow the table never actuated, so the only question was whether its rows
reproduced the intended answers; since 3c the table actuates and the legacy
chain is the side journaled for comparison. A record whose
table raises is counted as an error, never hidden; the record's own `table`
field is not trusted, the table is recomputed from the recorded beliefs.

Trial records are skipped, in a separate count:

  - written while TRANSMUTE_HOLD_FORCE was `hold_floor`, or
  - written while TRANSMUTE_HOLD was a trial variant (`pulse`, `alternate`,
    `inverted`, or any value that is neither `long` nor `off`), or while
    TRANSMUTE_HOLD_BANDS named such a mode.

`TRANSMUTE_HOLD=long` is the owner's adopted rule (2026-12-12, FORCE off): the
table models it as an input, so those records are replayed like any other.

Records written before the phase 3a deploy store the phase 1/2 strategy shape
(no bomb order, park order or Exp floors) and a config belief without the run
facts the table reads. The replay fills them the way the live build had them,
without inventing data:

  - bomb order, park order and Exp floors come from the active preset
    (`config.strategies.bomb_data(name)`);
  - the journaled `exp_gate_open` becomes the Exp gate answer and
    `STAR_CHASE_FROM_FLOOR` the climb floor;
  - a `legacy.transmute_hold` trace line means the hold was on; the adopted
    mode is assumed (the journal does not record the mode before phase 3a),
    and a "forced on the hold floor" line marks the FORCE trial, skipped like
    the other trials.

With ARBITER_AUTOFIRE on (the journal's `mode: "arbiter"`), `actuated` is the
arbiter's own choice plus the actuation steps, the transmute hold among them;
the comparison is then two implementations of the same decision, not an
independent one. The table includes the hold, `decision.autofire` does not, so
a hold difference is not a table disagreement with the actuated bomb.

Deployments changed the live bot during the journal; the 3b review names the
windows (docs/ARCH_PHASE3B_DIFFERENCES.md).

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


def _hold_trace(record):
    """The live manage_autofire trace's transmute-hold line, if any."""
    trace = record.get("legacy")
    line = trace.get("transmute_hold") if isinstance(trace, dict) else None
    return line if isinstance(line, str) else ""


def is_trial(record):
    """Whether the record was written during a TRANSMUTE_HOLD trial: FORCE on,
    or a mode that is not the adopted `long`/`off`.

    Journals written before the phase 3a deploy do not record TRANSMUTE_HOLD
    or TRANSMUTE_HOLD_FORCE, so the live trace's "forced on the hold floor"
    line marks the FORCE trial instead."""
    if _hold_trace(record).startswith("transmute hold forced"):
        return True
    settings = record.get("settings") or {}
    force = str(settings.get("TRANSMUTE_HOLD_FORCE")
                if "TRANSMUTE_HOLD_FORCE" in settings else "off").strip().lower()
    if force == "hold_floor":
        return True
    bands = str(settings.get("TRANSMUTE_HOLD_BANDS") or "").lower()
    if any(m in bands for m in ("pulse", "alternate", "inverted")):
        return True                 # a band with a trial mode (docs/INVERTED_HOLD.md)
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


def _preset_bombs(name):
    """The active preset's phase 3a bomb data, or None."""
    from config import strategies
    try:
        data = strategies.bomb_data(name)
    except Exception:
        return None
    return {"order": data.get("bombs.order") or (),
            "park": data.get("bombs.park") or (),
            "exp": dict(data.get("bombs.exp") or {})}


def _with_bomb_data(strategy):
    """Live journals written before the phase 3a deploy carry only the phase
    1/2 bomb shape (no order, park or Exp floors). Fill the missing fields
    from the active preset: they were not stored, so the preset's data is
    what the live store would have used."""
    preset = _preset_bombs(strategy.get("name")) if isinstance(strategy, dict) else None
    if preset is None:
        return strategy
    bombs = strategy.get("bombs")
    bombs = dict(bombs) if isinstance(bombs, dict) else {}
    for key in ("order", "park"):
        if not bombs.get(key):
            bombs[key] = preset[key]
    exp = bombs.get("exp")
    exp = dict(exp) if isinstance(exp, dict) else {}
    for key, value in preset["exp"].items():
        exp.setdefault(key, value)
    bombs["exp"] = exp
    out = dict(strategy)
    out["bombs"] = bombs
    return out


def _record_facts(beliefs, record):
    """The run facts the journal records at the top level but the live
    `config_belief` did not carry before phase 3a: the Exp Gain gate answer
    (`exp_gate_open`) and the climb floor (`STAR_CHASE_FROM_FLOOR`)."""
    from features.beliefs import Belief
    cfg = beliefs.get("cfg")
    if cfg is None or not isinstance(cfg.value, dict):
        return beliefs
    patch = {}
    if record.get("exp_gate_open") is not None:
        patch["exp_gain_ready"] = bool(record["exp_gate_open"])
    try:
        climb = int((record.get("settings") or {}).get("STAR_CHASE_FROM_FLOOR"))
    except (TypeError, ValueError):
        climb = None
    if climb:
        patch["climb_floor"] = climb
    if _hold_trace(record).startswith("transmute hold"):
        # The live build applied the hold (TRANSMUTE_HOLD); the journal does
        # not record which mode, and the adopted mode is `long`.
        patch["transmute_hold"] = "long"
    if not patch:
        return beliefs
    out = dict(beliefs)
    out["cfg"] = Belief({**cfg.value, **patch}, cfg.source, cfg.ts, cfg.exact)
    return out


def _strategy(record, beliefs):
    record_strategy = record.get("strategy")
    if isinstance(record_strategy, dict) and record_strategy:
        return _with_bomb_data(record_strategy)
    belief = beliefs.get("strategy")
    if belief is not None and isinstance(belief.value, dict):
        return _with_bomb_data(belief.value)
    return None


def replay_one(record):
    """One record's result dict, or None when it is not an exp_autofire check."""
    if record.get("stage") != "exp_autofire":
        return None
    if is_trial(record):
        return {"skipped": "trial"}
    from features.policy import autofire
    beliefs = _record_facts(beliefs_from(record), record)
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
    # Phase 3a/3b journals: decision.autofire; phase 3c: decision.bomb.
    arbiter = decision.get("bomb") if "bomb" in decision else decision.get("autofire")
    legacy = record.get("legacy_bomb")
    return {"table": table, "why": why, "actuated": actuated, "arbiter": arbiter,
            "legacy": legacy,
            "agree_actuated": table == actuated, "agree_arbiter": table == arbiter,
            "agree_legacy": None if legacy is None else table == legacy}


def replay(records, examples=5):
    out = {"records": 0, "replayed": 0, "skipped_trial": 0, "errors": 0,
           "skipped_no_strategy": 0, "groups": {},
           "agree_actuated": 0, "agree_arbiter": 0, "agree_both": 0,
           "agree_legacy": 0, "legacy_records": 0, "disagreements": []}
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
        if result["agree_legacy"] is not None:
            out["legacy_records"] += 1
            out["agree_legacy"] += bool(result["agree_legacy"])
        if not result["agree_actuated"] or not result["agree_arbiter"] \
                or result["agree_legacy"] is False:
            key = (f"table {result['table']} != actuated {result['actuated']}"
                   f" / arbiter {result['arbiter']} / legacy {result['legacy']}")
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
    out = replay(sorted(read(paths, opened), key=lambda r: r.get("ts") or 0),
                 examples=args.examples)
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
        if out["legacy_records"]:
            # Phase 3c reverse shadow: the legacy chain's journaled answer.
            print(f"  table == legacy:   {out['agree_legacy']}/{out['legacy_records']}")
    for item in out["disagreements"]:
        print(f"  {item.get('time')}: " + json.dumps(item, default=str))
    for key, group in sorted(out["groups"].items(), key=lambda kv: -kv[1]["count"]):
        print(f"  {group['count']}x {key} (first {group['first']}): {group['why']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
