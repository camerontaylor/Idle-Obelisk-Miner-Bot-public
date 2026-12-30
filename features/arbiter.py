# features/arbiter.py - one decision for the contested game resources
"""One decision for the contested game resources.

The auto-fire bomb, the Transmuter pulse and the suits are the combo row's
answer (`features/policy/combos.py`, docs/COMBO_ROWS_PLAN.md); the Chain, the
drone pause mode and the right toggle are their tables' (`features/policy/`);
the floor is the activity claim's (`features/policy/activities.py`, applied by
`features/actuators/floor.py`). This module records them together so one
journal line describes a check.

    decide(beliefs, now) -> Decision

- beliefs: features/beliefs.snapshot() (typed, with source, age, exact flag)
- the activity claim: `activities.claims`, highest first, computed before
  anything else in `decide`; nothing here decides the floor
- the bomb, the hand and the suits: `combos.decide` on the row that claim
  selects. No rows, a row that does not validate or a table error leaves
  `bomb=None`: the caller keeps the applied bomb, no pulse goes out and the
  suits stay. There is no second rule set to fall back to (the old bomb table
  went with PR 5 of the plan)
- every branch appends a plain-language line to Decision.because

Owner rule (2026-12-04): decisions on a guess may only fall back to safer
actions. The rows see only an exact floor for a part that depends on the
floor, bomb counts older than beliefs.COUNT_STALE_S count as unknown, and
nothing is switched off on a guessed floor (owner 2026-12-12: "continuing
with whatever it was doing").

Journals: shadow_check() (after the exp_autofire step) and shadow_star()
(after the star_floor step) append every check to temp/decisions.jsonl
(rotated). In the first case the record is the decision manage_autofire
actuated ("mode": "cutover") with `differs` naming any place where the
observation trace disagrees; when the step did not decide the record is a
fresh decision ("mode": "shadow"). Neither path taps, and a changed set of
differences is logged once as "[ARBITER] decision differs: ...".
"""
import copy
import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field

from features.policy import activities as claims_policy
from features.policy import chain, combos, drones, facts, mine_holds


@dataclass
class Decision:
    bomb: object = None               # exp | plenty | transmuter | mega | infinity | veinmorph |
                                      # founders | None (change nothing)
    bomb_because: object = None       # the combo row's reason
    activity: object = None           # the winning claim's activity (prestige | target_farm | ...)
    hand: object = None               # the Transmuter pulse beside the slot:
                                      # {"bomb": "transmuter", "style": "hold"} or None
    chain: object = None              # running | paused | None (leave): the Chain table's answer
    chain_because: object = None      # the Chain row and guard that decided
    drone_mode: object = None         # off | None (leave): the drone table
    drone_because: object = None      # the pause-mode row that decided
    suit: object = None               # the row's suits, or None (no change)
    suit_urgent: bool = False         # always False since the golden clear went; journal field
    suit_because: object = None       # the combo row that decided
    toggles: dict = field(default_factory=dict)   # guard 5's fixed looks
    toggles_because: object = None
    right_toggle: object = None       # running | paused | None (leave): the right toggle row
    right_because: object = None      # the row that decided it
    mine_holds: object = None         # True / False (design 7.5)
    floor: object = None              # floor the policy used (None: unknown)
    floor_exact: bool = False
    because: list = field(default_factory=list)
    # Phase 4a/4b: the winning activity's claim for the same beliefs. The
    # floor actuator applies it; this module only journals it.
    claim: object = None              # {"activity", "floor", "expires", "why"}
    claims: tuple = field(default_factory=tuple)   # every claiming activity, highest first
    claim_error: object = None
    claim_memory: dict = field(default_factory=dict)   # the memory the claim used
    combo: object = None              # the combo answer plus `row_value` (section 11.4), or {"error": ...}

    def to_json(self):
        return asdict(self)


# ------------------------------------------------------------------ pure policy

def _v(beliefs, key, default=None):
    b = beliefs.get(key)
    return default if b is None or b.value is None else b.value


def _combo_error(message):
    """One log line per distinct combo error, through beliefs' set."""
    try:
        from features import beliefs as bl
        bl._combo_error(message)
    except Exception:
        pass


def _row_uses_pulse(row):
    if not isinstance(row, dict):
        return False
    if row.get("pulse") == "transmuter":
        return True
    return any(isinstance(step, dict) and step.get("pulse") == "transmuter"
               for step in (row.get("steps") or ()))


def _switching_on(strategy):
    if isinstance(strategy, dict):
        drones = strategy.get("drones")
        if isinstance(drones, dict) and drones.get("switching") is False:
            return False
    return True


def _suit_reason_line(d):
    """The suit line in Decision.because, with the combo row's reason."""
    if d.suit:
        head = f"suit {'+'.join(d.suit)}"
    else:
        head = "suits left alone"
    return (f"{head}{' (urgent)' if d.suit_urgent else ''} ({d.suit_because}); "
            f"mine holds {'allowed' if d.mine_holds else 'blocked'}")


def _apply_combo_fields(d, answer, row, strategy, exact, forced, paused, applied,
                        table_facts):
    """Set the bomb, the hand and the suits from one combo answer (plan 11.4)."""
    label = combos.ROW_LABELS.get(answer.row, answer.row)
    auto = answer.auto
    d.bomb = auto if auto is not None else applied
    d.bomb_because = str(answer.why or "")
    if forced or paused:
        d.hand = None
    elif (_row_uses_pulse(row) and d.bomb not in (None, "transmuter")
          and combos.pulse_stocked(table_facts)):
        d.hand = {"bomb": "transmuter", "style": "hold"}
    else:
        d.hand = None
    if forced:
        d.suit, d.suit_because = None, "Prestige: forced bomb, suits left as is"
    elif paused:
        d.suit, d.suit_because = None, "Paused: suits left as is"
    elif not exact:
        d.suit, d.suit_because = None, "guessed floor: suits left as is"
    elif not _switching_on(strategy):
        d.suit, d.suit_because = None, "suit switching off: suits left as is"
    elif answer.drones is None:
        d.suit, d.suit_because = None, f"{label}: suits left alone"
    else:
        d.suit = tuple(answer.drones)
        d.suit_because = f"{label}: {'+'.join(d.suit)} (combo row)"
    if label:
        d.because.append(f"combo row {answer.row}: {answer.why}")
    elif answer.why:
        d.because.append(str(answer.why))


def decide(beliefs, now, claim_memory=None):
    """The whole policy for one check. Pure: reads only its arguments."""
    d = Decision()
    why = d.because
    fb, gb = beliefs.get("floor"), beliefs.get("floor_guess")
    exact = bool(fb and fb.exact and fb.value is not None)
    floor = fb.value if exact else (gb.value if gb else None)
    paused = bool(_v(beliefs, "automation_paused", False))
    forced = _v(beliefs, "forced")
    d.floor, d.floor_exact = floor, exact
    if exact:
        why.append(f"floor {floor} read ({fb.source}, {fb.age(now) or 0:.0f}s old)")
    elif floor is not None:
        why.append(f"floor {floor} is a guess ({gb.source}): only safer actions")
    else:
        why.append("floor unknown: only safer actions")

    applied_b = beliefs.get("applied")
    applied = applied_b.value if applied_b else None
    memory = _v(beliefs, "applied_memory")
    if applied_b is not None and not applied_b.exact and applied is not None:
        why.append(f"applied bomb {applied} from memory ({applied_b.source}), slot not seen")
    elif applied_b is not None and applied_b.exact and applied != memory:
        # The slot tells what is firing: after a restart the memory is empty
        # (2026-12-05: Mega on the slot, a rule without memory switched to
        # Infinity for more charges).
        why.append(f"the slot shows {applied} (memory: {memory or 'empty'}"
                   + (", e.g. after a restart" if memory is None else "") + ")")
    old = [n for n in facts.BOMBS
           if beliefs.get(f"bombs.{n}") and beliefs[f"bombs.{n}"].value is not None
           and not beliefs[f"bombs.{n}"].exact]
    if old:
        why.append(f"bomb counts {', '.join(old)} too old: unknown")
    # First, who owns the miner: the activity claim. Everything below is
    # decided for that one claim, so the tables, the row and the journal can
    # never name different activities. An error is journaled, never raised.
    # `claim_memory` is the run state (contract hold).
    used_memory = dict(claim_memory or {})
    try:
        params = claims_policy.params_from(
            _v(beliefs, "strategy"), beliefs, now=now, memory=used_memory)
        found = claims_policy.claims(beliefs, params)
        d.claims = tuple(claim.activity for claim in found)
        d.claim = found[0].to_json() if found else None
        d.claim_memory = used_memory
    except Exception as exc:
        d.claims, d.claim = (), None
        d.claim_error = f"{type(exc).__name__}: {exc}"
    d.activity = (d.claim or {}).get("activity")
    # The Chain, the pause mode, the fixed toggles, the right toggle and the
    # mine-hold field, on the same beliefs. A malformed strategy or belief
    # must degrade to "no table answer", never raise.
    table_facts = None
    try:
        table_facts = facts.build(beliefs, _v(beliefs, "strategy"))
        d.chain, d.chain_because = chain.decide(table_facts)
        d.drone_mode, d.drone_because = drones.pause_mode(table_facts)
        d.toggles, d.toggles_because = drones.fixed_toggles(table_facts)
        d.right_toggle, d.right_because = drones.right_toggle(table_facts)
        d.mine_holds = mine_holds.allowed(table_facts)
    except Exception as exc:
        reason = f"table error: {type(exc).__name__}: {exc}"
        table_facts = None
        d.chain = d.drone_mode = d.toggles = None
        d.right_toggle = d.mine_holds = None
        d.chain_because = d.drone_because = reason
        d.toggles_because = d.right_because = reason
    why.append(f"Chain {d.chain or 'left as is'} ({d.chain_because})")
    why.append(f"drone pause mode {d.drone_mode or 'left as is'} ({d.drone_because})")
    why.append(f"right toggle {d.right_toggle or 'left as is'} ({d.right_because})")
    # The combo row for that claim decides the bomb, the hand and the suits
    # (docs/COMBO_ROWS_PLAN.md section 11.4). Without rows, with a row that
    # fails or after a table error nothing is decided: `bomb` stays None, so
    # the slot keeps what is firing, no pulse goes out and the suits stay.
    try:
        rows_belief = beliefs.get("combo_rows")
        rows = rows_belief.value if rows_belief is not None else None
        if table_facts is None:
            raise RuntimeError("table facts unavailable")
        if forced:
            # The prestige's forced bomb is an input, not a row's answer: it
            # must go on the slot even when the rows cannot be read.
            rows = rows if isinstance(rows, dict) else {}
        elif rows_belief is None:
            raise RuntimeError("no combo_rows belief for this check")
        elif not isinstance(rows, dict):
            raise ValueError("combo_rows belief is not an object")
        answer = combos.decide(table_facts, d.claim, rows, forced, paused)
        combo = asdict(answer)
        row = rows.get(answer.row) if answer.row is not None else None
        combo["row_value"] = copy.deepcopy(row) if row is not None else None
        _apply_combo_fields(d, answer, row, _v(beliefs, "strategy"), exact,
                            bool(forced), paused, applied, table_facts)
        d.combo = combo
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        _combo_error(f"[COMBO] decision unavailable: {message}")
        d.bomb, d.hand, d.suit = None, None, None
        d.bomb_because = d.suit_because = f"no combo row decision: {message}"
        d.combo = {"error": message}
        why.append(d.bomb_because)
    why.append(_suit_reason_line(d))
    return d


# ------------------------------------------------------------------ shadow mode (I/O)

JOURNAL = "decisions.jsonl"
JOURNAL_MAX_BYTES = 5 * 1024 * 1024
JOURNAL_KEEP = 2
_latest = None
_last_claim_memory = None   # the memory last written in the journal (m2 review follow-up 1)
_last_combo_rows = None     # the rows last written in the journal
_journal_written = None     # (path, st_dev, st_ino) of the last successful write
_lock = threading.Lock()
_last_diffs = {}     # stage -> (differences, consecutive checks with exactly these)


DRONE_SETTLE_S = 5.0   # after a pause-mode switch the observed mode lags (stars watcher frames)


def compare(decision, trace, applied, observed_drone=None, now=None):
    """Effect differences between the decision and the observation trace.

    The trace is what the auto-fire step actuated and saw. `observed_drone`:
    the pause mode the game showed after the check; a mode both sides want
    but the game does not show is a difference too (the switch did not take),
    except within DRONE_SETTLE_S of the step's own switch (2026-12-05
    journal: "shows golden, both want rainbow" right after the switch, 3x).
    The second return value is kept empty for the journal's `notes` field;
    the legacy floor-owner comparison it used to carry is gone."""
    diffs = []
    switched = trace.get("drone_set_ts")
    settling = switched is not None and (time.time() if now is None else now) - switched < DRONE_SETTLE_S
    # `last_trace["autofire"]` is the slot the check ended with, so a switch
    # that did not take shows here.
    if "autofire" in trace and trace["autofire"] != decision.bomb:
        diffs.append(f"autofire actuated={trace['autofire']} decision={decision.bomb}")
    if trace.get("drone") is not None and trace.get("drone") == decision.drone_mode \
            and observed_drone is not None and observed_drone != decision.drone_mode and not settling:
        diffs.append(f"drone state shows {observed_drone}, both want {decision.drone_mode}")
    # The Chain, the pause mode, the toggles and the mine-hold field are still
    # decided by the floor check itself, before it asks for the decision. Where
    # the decision's own answers differ, the check says so here (shadow before
    # control, docs/SIMPLIFY_PLAN.md S5): nothing actuates from this.
    diffs.extend(trace.get("decision_vs_live") or ())
    return diffs, []


def _journal_path():
    import config.settings as s
    return os.path.join(str(s.TEMP_DIR), JOURNAL)


def _rotate(path):
    try:
        if os.path.getsize(path) < JOURNAL_MAX_BYTES:
            return
    except OSError:
        return
    for i in range(JOURNAL_KEEP - 1, 0, -1):
        src = f"{path}.{i}"
        if os.path.exists(src):
            os.replace(src, f"{path}.{i + 1}")
    os.replace(path, f"{path}.1")


def write_journal(record, path=None):
    path = path or _journal_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _rotate(path)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, default=str, separators=(",", ":")) + "\n")
        st = os.stat(path)
        global _journal_written
        _journal_written = (path, st.st_dev, st.st_ino)
        return True
    except OSError:
        return False


def _journal_is_new(path=None):
    """True when the next write goes to a fresh file (missing, rotated or full)."""
    path = path or _journal_path()
    try:
        st = os.stat(path)
    except OSError:
        return True
    if _journal_written != (path, st.st_dev, st.st_ino):
        return True
    try:
        return os.path.getsize(path) >= JOURNAL_MAX_BYTES
    except OSError:
        return False


def _kind(diff):
    """A difference without its counts, for the repeat check."""
    return diff.split(" (", 1)[0]


def _journal_state(stage, legacy, snap):
    """The run inputs a replay needs (design section 9), read from the memory
    manage_autofire already keeps and from the settings. No screen reads;
    anything unreadable is None."""
    out = {"actuated": None, "forced": None, "exp_gain_level": None,
           "world2": None, "deepest_floor": None,
           "parked_floor": None, "parked_is_climb_floor": None,
           "settings": {"PRESTIGE_TRANSMUTER": None, "FLOOR_PRIORITY": None,
                        "STAR_CHASE_FROM_FLOOR": None}}
    try:
        from features import floors
        out["actuated"] = getattr(floors, "_applied", None)
        if stage == "exp_autofire":
            out["forced"] = (legacy or {}).get("forced")
        parked = _v(snap, "parked_floor")
        out["parked_floor"] = parked
        if parked is not None:
            out["parked_is_climb_floor"] = parked == floors.climb_floor()
    except Exception:
        pass
    try:
        from features import econ
        out["exp_gain_level"] = econ.exp_gain_level()
        deepest = econ.run_deepest()
        out["deepest_floor"] = deepest
        out["world2"] = deepest >= econ.WORLD2_FIRST_FLOOR
    except Exception:
        pass
    try:
        import config.settings as s
        from features.policy import strategy
        record = strategy.current()
        out["settings"] = {"PRESTIGE_TRANSMUTER": bool(record.buy.before_prestige),
                           "FLOOR_PRIORITY": record.floor_mode,
                           "STAR_CHASE_FROM_FLOOR": getattr(s, "STAR_CHASE_FROM_FLOOR", None)}
    except Exception:
        pass
    return out


ERROR_KINDS = ("tables", "claim", "rows")


def decision_errors(decision):
    """{kind: message} for what this decision could not decide: a table that
    raised ("tables"), the activity claim ("claim"), the combo rows ("rows").
    A forced or paused decision without a row is no error."""
    out = {}
    for name in ("chain_because", "drone_because", "toggles_because", "right_because"):
        text = str(getattr(decision, name, None) or "")
        if text.startswith("table error"):
            out["tables"] = text
            break
    if getattr(decision, "claim_error", None):
        out["claim"] = str(decision.claim_error)
    combo = getattr(decision, "combo", None)
    if isinstance(combo, dict) and combo.get("error"):
        out["rows"] = str(combo["error"])
    return out


def note_errors(decision, stage, now, log=None):
    """Count this decision's errors in `state.policy_errors` and log each new
    message once (it used to be visible only as a `because` line of one check).
    Returns the errors."""
    found = decision_errors(decision)
    if not found:
        return found
    try:
        import config.app_state as state
        seen = state.policy_errors if isinstance(getattr(state, "policy_errors", None), dict) else {}
        for kind, message in found.items():
            entry = seen.get(kind) or {"count": 0, "last": None, "ts": 0.0}
            new = entry["last"] != message
            seen[kind] = {"count": int(entry["count"]) + 1, "last": message, "ts": round(now, 1),
                          "stage": stage}
            if new and log:
                log(f"[ARBITER] decision error ({kind}, {stage}): {message}")
        state.policy_errors = seen
    except Exception:
        pass
    return found


def policy_errors():
    """A copy of the error counts for the dashboard."""
    try:
        import config.app_state as state
        seen = getattr(state, "policy_errors", None)
        return {kind: dict(entry) for kind, entry in seen.items()} if isinstance(seen, dict) else {}
    except Exception:
        return {}


def _finish(stage, now, result, legacy, decision, diffs, notes, snap, evaluated, log, mode="shadow"):
    """Journal the check, remember it for the dashboard, log a changed set of
    differences (repeats are counted in the journal, not logged). `mode`
    "cutover": the decision was actuated and `legacy` is the observation trace
    of that check; "shadow" is the star stage (which journals the activity
    claim) or a check that made no decision of its own."""
    global _latest, _last_claim_memory, _last_combo_rows
    from features import beliefs as bl
    key = tuple(_kind(x) for x in diffs)
    prev, count = _last_diffs.get(stage, ((), 0))
    count = count + 1 if key == prev else 1
    _last_diffs[stage] = (key, count)
    beliefs_json = bl.to_json(snap, now)
    # The combo rows are the same every check until a setting, preset or row
    # changes: write them on change only, like the claim memory below.
    beliefs_json.pop("combo_rows", None)
    # `decision.combo` carries the whole row for the pulse worker; the journal
    # has the rows already (`combo_rows`).
    decision_json = decision.to_json()
    if isinstance(decision_json.get("combo"), dict):
        decision_json["combo"].pop("row_value", None)
    record = {"ts": round(now, 1), "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
              "stage": stage, "mode": mode, "legacy_result": str(result), "evaluated": evaluated, "legacy": legacy,
              "decision": decision_json, "differs": diffs, "repeat": count, "notes": notes,
              "beliefs": beliefs_json,
              "strategy": (snap.get("strategy").value if snap.get("strategy") is not None else None)}
    record.update(_journal_state(stage, legacy, snap))
    errors = note_errors(decision, stage, now, log)
    if errors:
        record["errors"] = errors
    # Phase 4c: the Chain, drone, suit, toggle and mine-hold answers.
    record["chain_table"] = getattr(decision, "chain", None)
    record["chain_because"] = getattr(decision, "chain_because", None)
    record["drone_table"] = getattr(decision, "drone_mode", None)
    record["drone_because"] = getattr(decision, "drone_because", None)
    record["suit_table"] = getattr(decision, "suit", None)
    record["suit_urgent"] = getattr(decision, "suit_urgent", None)
    record["suit_because"] = getattr(decision, "suit_because", None)
    record["suit_status"] = (legacy or {}).get("suit_status")
    record["toggles"] = getattr(decision, "toggles", None)
    record["right_table"] = getattr(decision, "right_toggle", None)
    record["right_because"] = getattr(decision, "right_because", None)
    record["mine_holds"] = getattr(decision, "mine_holds", None)
    # Phase 4a/4b: the winning activity claim (the floor record).
    record["claim"] = getattr(decision, "claim", None)
    record["claims"] = list(getattr(decision, "claims", ()) or ())
    record["claim_error"] = getattr(decision, "claim_error", None)
    # The claim memory the decision was made with (before this tick's
    # remember): the replay needs it to recompute a remembered contract hold.
    # Review follow-up 1 (m2): write it only when it changes; the replay
    # carries the last one forward.
    memory = dict(getattr(decision, "claim_memory", claims_policy.memory()) or {})
    journal_new = _journal_is_new()
    if journal_new or _last_claim_memory is None or memory != _last_claim_memory:
        record["claim_memory"] = memory
    # PR 2 of docs/COMBO_ROWS_PLAN.md: the rows behind `decision.combo`, only
    # when they change.
    rows_belief = snap.get("combo_rows")
    combo_rows = rows_belief.value if rows_belief is not None else None
    if combo_rows is not None and (journal_new or combo_rows != _last_combo_rows):
        record["combo_rows"] = combo_rows
    record["target_prestige_hold"] = bool(_v(snap, "target_armed"))
    written = write_journal(record)
    if written:
        _last_claim_memory = memory
        _last_combo_rows = combo_rows
    # `state.mine_holds_allowed` is published by the floor check only: a shadow
    # or pre-step decision must never grant permission from stale beliefs
    # (review follow-up 1, F4/F5).
    with _lock:
        _latest = (record, snap)
    if log and key != prev:
        who = "decision differs" if mode == "cutover" else "shadow differs"
        if diffs:
            log(f"[ARBITER] {who} ({stage}): " + "; ".join(diffs)
                + " | " + " / ".join(decision.because[-3:]))
        else:
            log(f"[ARBITER] {'decision agrees' if mode == 'cutover' else 'shadow agrees'} again ({stage}) "
                f"after {_last_diffs_prev_note(prev)}")
    return record


def _last_diffs_prev_note(prev):
    return "; ".join(prev) if prev else "nothing"


def shadow_check(pre, result="", log=None, now=None):
    """After the exp_autofire step: journal the decision manage_autofire
    actuated (mode "cutover"); when the step did not decide (no rows, a row
    error), decide on the beliefs that step saw and journal that
    (mode "shadow"). Never raises, never taps."""
    try:
        from features import beliefs as bl, floors
        now = time.time() if now is None else now
        trace = dict(floors.last_trace)
        actuated = floors.check_decision()     # never one kept from an earlier check
        if actuated is not None:
            # The decision manage_autofire actuated, on the beliefs it used.
            # The trace says what the slot ended with.
            decision, snap = actuated
            mode = "cutover"
        else:
            snap = bl.snapshot(now, memory_from=pre, slot_from_screen=True)
            if "slot" not in trace and pre and "applied" in pre:
                snap["applied"] = pre["applied"]     # no slot read this check: what the check started from
                if "applied_memory" in pre:
                    snap["applied_memory"] = pre["applied_memory"]
            decision = decide(snap, now, claim_memory=claims_policy.memory())
            mode = "shadow"
        applied = _v(snap, "applied")
        diffs, notes = compare(decision, trace, applied, _v(snap, "drone_mode"), now=now)
        evaluated = [k for k in ("autofire", "chain", "drone") if k in trace]
        record = _finish("exp_autofire", now, result, trace, decision, diffs, notes, snap, evaluated, log,
                         mode)
        # No `claims_policy.remember` here (audit B3, review follow-up N1):
        # this journal pass runs after the star step in `floor_manager` and
        # inside `contracts_delve`/`prestige`, and its decision is recomputed
        # without the memory, so remembering here stored a delve claim the
        # floor actuator never applied (a paused tick or a resume before the
        # floor read) and kept the phantom hold above the star and target
        # claims for up to 45 s. The floor actuator owns the claim memory.
        return record
    except Exception as exc:
        if log:
            log(f"[ARBITER] shadow check failed: {type(exc).__name__}: {exc}")
        return None


def shadow_star(pre, result="", log=None, now=None, decision=None):
    """After the star_floor step: journal the decision the step acted on
    (`decision`, made on the beliefs `pre`). A step that failed before it
    decided passes none, and the journal gets a decision on those beliefs.
    Never raises, never taps."""
    try:
        now = time.time() if now is None else now
        if decision is None:
            decision = decide(pre, now, claim_memory=claims_policy.memory())
        record = _finish("star_floor", now, result, {"star_result": str(result)}, decision, [], [],
                         pre, ["claim"], log)
        # No `claims_policy.remember` here: the claim memory is the floor
        # actuator's (audit B3, review follow-up N1). A journal pass remembers
        # nothing, so it can neither store an unapplied claim nor extend one.
        return record
    except Exception as exc:
        if log:
            log(f"[ARBITER] shadow star check failed: {type(exc).__name__}: {exc}")
        return None


def latest(now=None):
    """The last shadow record with belief ages as of now; without one a
    fresh decision (no legacy comparison). Read-only: changes no memory."""
    from features import beliefs as bl
    now = time.time() if now is None else now
    with _lock:
        held = _latest
    if held is None:
        snap = bl.snapshot(now, remember=False)
        return {"ts": round(now, 1), "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
                "stage": "live (no shadow check yet)", "legacy": {}, "differs": [], "notes": [],
                "decision": decide(snap, now).to_json(), "beliefs": bl.to_json(snap, now),
                "policy_errors": policy_errors()}
    record, snap = held
    out = dict(record)
    out["beliefs"] = bl.to_json(snap, now)
    out["age_s"] = round(now - record["ts"], 1)
    out["policy_errors"] = policy_errors()
    return out
