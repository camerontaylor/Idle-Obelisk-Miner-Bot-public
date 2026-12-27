"""Summarise the arbiter shadow journal (temp/decisions.jsonl, features/arbiter.py).

Read-only. Groups the disagreements by kind (the text before "legacy=" /
"shows" / "(", so the counts do not split them) and prints, per kind, the
number of checks, the first and last time and one example with the
decision's last reasons.

    python tools/arbiter_journal.py [temp/decisions.jsonl ...] [--examples N] [--stage exp_autofire]

Rotated files (decisions.jsonl.1, .2) can be passed too; they are read in
the order given.

    python tools/arbiter_journal.py --ready [journal ...] [--log bot.log ...]
        [--min-checks 300] [--max-unexplained 0.01]

prints the exit-criteria checklist for letting auto-fire follow the arbiter
(settings ARBITER_AUTOFIRE, cutover step 2): enough exp_autofire checks; a
prestige, a contract jump and target farming seen in the journal or in the bot
log inside the journal's time window (default: the bot.log* files of the
checkout holding the journal); and auto-fire differences without a known
explanation below the rate. Exit status 0 when every item is met, else 1.
"""
import argparse
import json
import re
import sys
from collections import OrderedDict
from pathlib import Path

DEFAULT = Path(__file__).resolve().parent.parent / "temp" / "decisions.jsonl"

# What the stage 3 replay reads from every record (design section 9, added in
# phase 0).
STAGE3_FIELDS = ("actuated", "forced", "exp_gain_level", "exp_gate_open", "world2",
                 "deepest_floor", "parked_floor", "parked_is_climb_floor", "settings")


def stage3_count(records):
    """Records carrying every stage-3 field (the replay's data coverage)."""
    return sum(1 for rec in records if all(k in rec for k in STAGE3_FIELDS))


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


# ------------------------------------------------------------------ --ready

MIN_CHECKS = 300            # "several hundred clean checks" (advisor's cutover plan)
MAX_UNEXPLAINED = 0.01      # unexplained auto-fire differences per exp_autofire check
EVENTS = ("prestige", "contract jump", "target farming")
# No Grainbow event: the hunt went with Grainbow hunting (PR 1 of
# docs/COMBO_ROWS_PLAN.md) and no run can happen again. Old records still read
# (`rainbow` shows in the owners; the `[GRAINBOW]` log lines are simply not
# counted).
# An auto-fire difference is explained when the decision's reasons name a
# known, intended difference (docs/DEVELOPMENT_NOTES.md, arbiter section).
EXPLANATIONS = (
    ("hysteresis seeded from the slot", "slot on screen seeds the choice (e.g. after a restart)"),
    ("too old: unknown", "bomb counts older than 10 min are unknown"),
    ("slot not seen", "applied bomb from memory, slot not seen"),
    ("owner rule:", "guessed floor: only keep or switch off"),
    ("deep run: ", "deep-run pick (excess first, holds, destructive order)"),
    ("3x Experience buff on:", "3x Experience buff auto-fires the Exp Bomb (owner decisions g/h)"),
    ("contract floor hold", "contract hold keeps the resource bomb (owner decision c)"),
)
# Fixed in legacy on fix/legacy-guess-slot (2026-12-05): manage_autofire reads
# the slot before deciding and keeps it on a guessed floor, so these classes
# only explain records of the older legacy (no "slot_first" in its trace).
PRE_SLOT_FIRST = {EXPLANATIONS[0][1], EXPLANATIONS[2][1], EXPLANATIONS[3][1]}
HOLD_TEXT = EXPLANATIONS[6][1]
# The expected contract-hold pair: the arbiter kept an early resource bomb
# while legacy picked something else (review follow-up 1, F6).
HOLD_PAIR = re.compile(r"^autofire legacy=\S+ arbiter=(plenty|transmuter)\b")
LOG_EVENTS = (
    ("prestige", re.compile(r"\[WF\] mark_prestige: new run|\[RUN\] new run")),
    ("contract jump", re.compile(r"\[WF\] floor Auto held off for|\[WF\] contract floor button: floor \d")),
    ("target farming", re.compile(r"\[WF\] target_upgrade: farming")),
)
_LOG_LINE = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] (.*)$")


def _belief(rec, key):
    return ((rec.get("beliefs") or {}).get(key) or {}).get("value")


def _owners(rec):
    """The names that claim the floor in a record: the claim activities the
    phase 4b journals record, plus the legacy `intents` owners of older
    records (the arbiter stopped computing them in the 2026-12-13 cleanup).
    `claims` holds activity names (`["delve"]`); a dict entry keeps its
    `activity`, so a hand-written record reads too."""
    out = set()
    for claim in rec.get("claims") or []:
        name = claim.get("activity") if isinstance(claim, dict) else claim
        if name:
            out.add(str(name))
    for intent in rec.get("intents") or []:
        if isinstance(intent, dict) and intent.get("owner"):
            out.add(str(intent["owner"]))
    return out


def journal_events(records):
    """{event: count} seen in the journal records (in time order)."""
    seen = dict.fromkeys(EVENTS, 0)
    prev_max = prev_floor = None
    for rec in records:
        owners = _owners(rec)
        seen["contract jump"] += "contract" in owners or "delve" in owners
        seen["target farming"] += bool(_belief(rec, "target_floor")) \
            or "target" in owners or "target_farm" in owners
        # A prestige puts the miner back on floor 1: the deepest floor reached
        # drops to a few floors (a restart only empties it; a World 2 read can
        # lower it, 64 -> 42 on 2026-12-05), or the read floor falls to the top.
        mx, floor = _belief(rec, "max_floor"), _belief(rec, "floor")
        if (prev_max is not None and mx is not None and prev_max >= 10 and mx <= 5) \
                or (prev_floor is not None and floor is not None and prev_floor > 5 and floor <= 2):
            seen["prestige"] += 1
        prev_max = mx if mx is not None else prev_max
        prev_floor = floor if floor is not None else prev_floor
    return seen


def log_events(paths, first, last):
    """{event: count} in bot log lines stamped within [first, last] ("%Y-%m-%d %H:%M:%S")."""
    seen = dict.fromkeys(EVENTS, 0)
    for path in paths:
        try:
            fh = open(path, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                m = _LOG_LINE.match(line)
                if not m or not (first <= m.group(1) <= last):
                    continue
                for name, rx in LOG_EVENTS:
                    if rx.search(m.group(2)):
                        seen[name] += 1
    return seen


def default_logs(journal):
    """bot.log, bot.log.1, ... of the checkout holding temp/decisions.jsonl."""
    base = Path(journal).resolve().parent.parent
    return [str(p) for p in sorted(base.glob("bot.log*")) if re.fullmatch(r"bot\.log(\.\d+)?", p.name)]


def _contract_hold_pair(rec, diff):
    """F6: the contract-hold explanation needs the expected pair and the hold
    facts: an early resource bomb kept by the arbiter while a contract floor
    hold or Deep Delve was live. Any other mismatch stays unexplained."""
    if not HOLD_PAIR.match(diff):
        return False
    beliefs = rec.get("beliefs") or {}
    if (beliefs.get("delve_live") or {}).get("value"):
        return True
    until = (beliefs.get("floor_hold_until") or {}).get("value")
    try:
        return until is not None and float(until) > float(rec.get("ts") or 0.0)
    except (TypeError, ValueError):
        return False


def explain(rec, diff):
    """The known explanation of an auto-fire difference, or None. Slot vs
    memory and guessed-floor classes count only for the older legacy."""
    old_legacy = not (rec.get("legacy") or {}).get("slot_first")
    because = " | ".join((rec.get("decision") or {}).get("because") or [])
    for needle, text in EXPLANATIONS:
        if needle not in because:
            continue
        if text == HOLD_TEXT and not _contract_hold_pair(rec, diff):
            continue
        if old_legacy or text not in PRE_SLOT_FIRST:
            return text
    # Journals written before those reasons existed: the same facts from the beliefs.
    beliefs = rec.get("beliefs") or {}
    applied, memory = beliefs.get("applied") or {}, beliefs.get("applied_memory") or {}
    if old_legacy and applied.get("exact") and "screen" in str(applied.get("source")) \
            and memory.get("value") != applied.get("value"):
        return EXPLANATIONS[0][1]
    if any(k.startswith("bombs.") and b.get("value") is not None and not b.get("exact")
           for k, b in beliefs.items()):
        return EXPLANATIONS[1][1]
    return None


def readiness(records, logs=(), min_checks=MIN_CHECKS, max_unexplained=MAX_UNEXPLAINED):
    """The exit criteria as a dict: items [(ok, label, detail)], ready, and the counts behind them."""
    records = sorted(records, key=lambda r: r.get("ts") or 0)
    checks = [r for r in records if r.get("stage") == "exp_autofire"]
    explained, unexplained, other = {}, [], {}
    for rec in checks + [r for r in records if r.get("stage") != "exp_autofire"]:
        for diff in rec.get("differs") or []:
            kind = kind_of(diff)
            if kind != "autofire":
                other[kind] = other.get(kind, 0) + 1
            elif rec.get("stage") == "exp_autofire":
                why = explain(rec, diff)
                if why:
                    explained[why] = explained.get(why, 0) + 1
                else:
                    unexplained.append((rec.get("time"), diff))
    first = records[0].get("time") if records else None
    last = records[-1].get("time") if records else None
    in_journal = journal_events(records)
    in_log = log_events(logs, first, last) if records else dict.fromkeys(EVENTS, 0)
    shadowed = [r for r in checks if r.get("legacy_bomb") is not None]
    shadow_diff = sum(1 for r in shadowed
                      if (r.get("legacy_bomb") or None) != ((r.get("decision") or {}).get("bomb")))
    items = [(len(checks) >= min_checks, "checks",
              f"{len(checks)} exp_autofire checks (need >= {min_checks}); "
              f"{stage3_count(records)} carry the stage-3 fields"),
             (len(shadowed) >= min_checks, "reverse shadow",
              f"{len(shadowed)} checks carry legacy_bomb (need >= {min_checks}); "
              f"table differs from legacy in {shadow_diff}")]
    for name in EVENTS:
        items.append((in_journal[name] + in_log[name] > 0, name,
                      f"journal {in_journal[name]}, log {in_log[name]}"))
    rate = len(unexplained) / len(checks) if checks else 1.0
    items.append((bool(checks) and rate <= max_unexplained, "unexplained auto-fire differences",
                  f"{len(unexplained)}/{len(checks)} = {rate:.2%} (max {max_unexplained:.2%})"))
    modes = {}
    for rec in checks:
        modes[rec.get("mode", "shadow")] = modes.get(rec.get("mode", "shadow"), 0) + 1
    return {"items": items, "ready": all(ok for ok, _, _ in items), "first": first, "last": last,
            "reverse_shadow": {"checks": len(shadowed), "table_differs": shadow_diff},
            "records": len(records), "stage3": stage3_count(records),
            "explained": explained, "unexplained": unexplained, "other": other,
            "modes": modes, "logs": list(logs)}


def print_readiness(out):
    print(f"Arbiter auto-fire cutover readiness: {out['records']} journal records, "
          f"{out['first'] or '-'} .. {out['last'] or '-'}")
    if out["modes"]:
        print("  modes: " + ", ".join(f"{k} {v}" for k, v in sorted(out["modes"].items())))
    print(f"  log files: {len(out['logs'])}")
    print(f"  stage-3 fields: {out['stage3']}/{out['records']} records carry them")
    shadow = out.get("reverse_shadow") or {}
    print(f"  reverse shadow: {shadow.get('checks', 0)} checks journal a legacy_bomb, "
          f"{shadow.get('table_differs', 0)} where the table differed")
    for ok, label, detail in out["items"]:
        print(f"[{'x' if ok else ' '}] {label}: {detail}")
    for why, n in sorted(out["explained"].items(), key=lambda kv: -kv[1]):
        print(f"      explained: {why}: {n}")
    for when, diff in out["unexplained"][:5]:
        print(f"      unexplained: {when} {diff}")
    if out["other"]:
        print("    not gating (later cutover steps): "
              + ", ".join(f"{k} {v}" for k, v in sorted(out["other"].items(), key=lambda kv: -kv[1])))
    print("READY" if out["ready"] else "NOT READY")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", default=[str(DEFAULT)])
    ap.add_argument("--examples", type=int, default=1)
    ap.add_argument("--stage", default=None, help="exp_autofire or star_floor")
    ap.add_argument("--ready", action="store_true", help="print the cutover exit-criteria checklist")
    ap.add_argument("--log", action="append", default=None, help="bot log file(s) for --ready")
    ap.add_argument("--min-checks", type=int, default=MIN_CHECKS)
    ap.add_argument("--max-unexplained", type=float, default=MAX_UNEXPLAINED)
    args = ap.parse_args(argv)
    if args.ready:
        logs = args.log if args.log is not None else default_logs(args.paths[0])
        out = readiness(read(args.paths), logs, args.min_checks, args.max_unexplained)
        print_readiness(out)
        return 0 if out["ready"] else 1
    out = summarise(read(args.paths), args.stage, args.examples)
    print(f"{out['checks']} checks, {out['differing']} with a difference")
    for kind, e in sorted(out["kinds"].items(), key=lambda kv: -kv[1]["count"]):
        print(f"\n{kind}: {e['count']}x  first {e['first']}  last {e['last']}")
        for when, stage, diff, because in e["examples"]:
            print(f"  e.g. {when} [{stage}] {diff}")
            for line in because:
                print(f"       - {line}")
    recs = list(read(args.paths))
    print(f"\nstage-3 fields: {stage3_count(recs)}/{len(recs)} records carry them")
    if recs:
        last = recs[-1]
        print("  last record: " + ", ".join(f"{k}={last.get(k)!r}" for k in STAGE3_FIELDS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
