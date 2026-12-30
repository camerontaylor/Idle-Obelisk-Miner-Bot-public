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

With `--combos`, each `exp_autofire` record replays the combo rows against
its journaled `actuated` bomb, hand pulse and suit table (or the old suit
table with switching on). Rows journaled in the record are used as is; a
record without them derives rows from its own cfg belief and strategy, cached
on those inputs and the click settings. `--settings` supplies only the click
fields a record does not hold, never its cfg or strategy. Differences are
grouped by kind with the count, floor range, first and last time and one
example; `--verbose` lists the individual unexpected records. Exit status is
1 when any difference is left unexplained, 0 when all are equal or expected.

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
# Owner 2026-12-26 retired the "long" hold and adopted "pulse" everywhere
# (features/policy/hold_bands.RETIRED maps a saved "long" to "pulse"), so
# "pulse" moved from the trial side to the adopted side here.
ADOPTED = ("pulse", "off")
# The activity that claims the floor -> the floor owner name the pre-4b
# reverse shadow used. A yield clears the floor claim but leaves the target's
# prestige hold alone (targets.yield_floor).
CLAIM_LEGACY_OWNER = {"prestige": None, "rainbow": "grainbow",
                      "star_park": "star", "target_farm": "target",
                      "vein_spend": "star", "star_follow": "star",
                      "delve": "contract", "hold": "floor_auto", "climb": "floor_auto"}


def _owner_from_guard(blocked):
    """A pre-4b `floor_auto._blocked()` text -> the legacy floor owner name.

    Only old journal records need this: from phase 4b on the guard names the
    activity claim itself, so the arbiter stopped writing a separate owner
    (audit 2026-12-13, D6, deleted `arbiter.legacy_owner`)."""
    blocked = str(blocked or "")
    if blocked.startswith("holding the floor for "):
        name = blocked[len("holding the floor for "):].strip()
        return CLAIM_LEGACY_OWNER.get(name, "floor_auto")
    for prefix, owner in (("floor trip", "smart_craft"), ("automation paused", "paused"),
                          ("staying on a star", "star"), ("holding the contract", "contract"),
                          ("farming floor", "target")):
        if blocked.startswith(prefix):
            return owner
    return "floor_auto"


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
    or a mode that is not the adopted `pulse`/`off`.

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
    if any(m in bands for m in ("alternate", "inverted")):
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


def _with_activities(strategy):
    """Pre-4a journals carry only the workflow activities (target_farm,
    rainbow, delve); the floor activities were not stored yet. Fill them from
    the recorded `floor_mode`, the way phase 4a derives them, so the claim is
    compared with the live floor owner instead of answering `climb` everywhere.
    An activity already present is kept."""
    from config import strategies
    if not isinstance(strategy, dict):
        return strategy
    acts = set(strategy.get("activities") or ())
    mapping = strategies.FLOOR_MODE_ACTIVITIES.get(strategy.get("floor_mode"), {})
    for activity in ("star_park", "star_follow", "vein_spend", "hold"):
        if mapping.get(activity):
            acts.add(activity)
    out = dict(strategy)
    out["activities"] = sorted(acts)
    return out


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
        # Review follow-up 1 (CR F4): fill only an absent key; a recorded
        # empty order/park is a real configuration, not missing data.
        if key not in bombs:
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
        # not record which mode, and the adopted mode is `pulse` (owner
        # 2026-12-26 retired `long`; a replayed older journal would otherwise
        # patch in a mode that no longer exists).
        patch["transmute_hold"] = "pulse"
    if not patch:
        return beliefs
    out = dict(beliefs)
    out["cfg"] = Belief({**cfg.value, **patch}, cfg.source, cfg.ts, cfg.exact)
    return out


def _strategy(record, beliefs):
    record_strategy = record.get("strategy")
    if isinstance(record_strategy, dict) and record_strategy:
        return _with_activities(_with_bomb_data(record_strategy))
    belief = beliefs.get("strategy")
    if belief is not None and isinstance(belief.value, dict):
        return _with_activities(_with_bomb_data(belief.value))
    return None


def replay_one(record, memory=None):
    """One record's result dict, or None when it is not an exp_autofire check.

    `memory` is the claim memory carried from the previous record when this
    record omits an unchanged one (review follow-up 1 m2)."""
    if record.get("stage") != "exp_autofire":
        return None
    if is_trial(record):
        return {"skipped": "trial"}
    from features.policy import autofire
    from features.policy import activities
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
    # Phase 4a: recompute the winning activity claim and compare it with the
    # recorded claim and with today's floor owner.
    try:
        used_memory = memory if memory is not None else record.get("claim_memory") or {}
        params = activities.params_from(strategy, beliefs, now=now,
                                        memory=used_memory)
        found = activities.claims(beliefs, params)
        claim = found[0].to_json() if found else None
        recomputed = claim
    except Exception as exc:
        claim, recomputed = None, {"error": f"{type(exc).__name__}: {exc}"}
        claim_error = f"{type(exc).__name__}: {exc}"
    recorded_claim = record.get("claim")
    legacy_owner = record.get("legacy_owner")
    if legacy_owner is None:
        blocked = (record.get("legacy") or {}).get("floor_guard")
        if blocked is not None:
            legacy_owner = _owner_from_guard(blocked)
    paused = bool((beliefs.get("automation_paused") and beliefs["automation_paused"].value)
                  or (beliefs.get("smart_craft_trip") and beliefs["smart_craft_trip"].value))
    owner_agree = None
    activity_name = (claim or {}).get("activity")
    mapped_owner = CLAIM_LEGACY_OWNER.get(activity_name)
    if legacy_owner is not None and not paused and mapped_owner is not None:
        # A prestige claim has no floor-manager owner (`None`): it is not
        # comparable, not a disagreement (review follow-up 1 M1).
        owner_agree = mapped_owner == legacy_owner
    # `buff_park` was added in the 4b parity fix; old journal records do not
    # have it, so compare it only when the recorded claim carries it.
    claim_keys = {"activity", "floor", "expires", "why"}
    if isinstance(recorded_claim, dict) and "buff_park" in recorded_claim:
        claim_keys.add("buff_park")
    recompute_agree = (all(recomputed.get(k) == recorded_claim.get(k) for k in claim_keys)
                       if recorded_claim is not None and isinstance(recomputed, dict)
                       else None)
    return {"table": table, "why": why, "actuated": actuated, "arbiter": arbiter,
            "legacy": legacy,
            "agree_actuated": table == actuated, "agree_arbiter": table == arbiter,
            "agree_legacy": None if legacy is None else table == legacy,
            "claim": claim, "claim_error": locals().get("claim_error"),
            "recorded_claim": recorded_claim,
            "claim_owner": mapped_owner,
            "legacy_owner": legacy_owner, "owner_agree": owner_agree,
            "recompute_agree": recompute_agree}


def _flatten_settings(raw):
    """A user_settings.json-shaped document as a plain setting dict.

    Sections are flattened and a registry key is also stored under its
    config.settings attribute name (for example `veins_unlocked_to` becomes
    also `STAR_MAX_FLOOR`), which is what `rows_from_legacy` reads."""
    from config import registry
    flat = {}
    if not isinstance(raw, dict):
        return flat

    def add(key, value, section=None):
        flat[key] = value
        setting = registry.by_key(key)
        if setting is None:
            matches = [item for item in registry.SETTINGS
                       if item.name == key or item.key == key]
            if len(matches) == 1:
                setting = matches[0]
        if setting is not None and (section is None or setting.section == section):
            flat[setting.name] = value

    for key, value in raw.items():
        if key == "strategy":
            continue
        if isinstance(value, dict):
            for subkey, item in value.items():
                add(subkey, item, key)
        else:
            add(key, value)
    return flat


def load_settings_file(path):
    """The plain setting dict from a user_settings.json-shaped file."""
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    return _flatten_settings(raw)


def _rows_from_record(record):
    rows = record.get("combo_rows")
    if isinstance(rows, dict):
        return rows
    item = (record.get("beliefs") or {}).get("combo_rows")
    if isinstance(item, dict) and isinstance(item.get("value"), dict):
        return item["value"]
    return None


def _rows_settings_from_record(record, settings):
    """The settings for the click fields: --settings, then the record's own."""
    merged = dict(settings or {})
    top = record.get("settings")
    if isinstance(top, dict):
        for name in ("TRANSMUTE_HOLD_CLICKS", "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR"):
            if name in top:
                merged[name] = top[name]
    return merged


def _click_settings_for_record(record, settings):
    """Click settings from the record when journaled, else from --settings."""
    top = record.get("settings")
    if isinstance(top, dict) and (
            "TRANSMUTE_HOLD_CLICKS" in top
            or "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR" in top):
        return _rows_settings_from_record(record, settings)
    return settings


def _rows_cfg_from_record(record, settings):
    """The legacy cfg for one record: its own cfg belief, defaults for the
    keys the old belief did not carry, --settings only when it has no cfg."""
    from features.policy import combos_legacy
    belief = (record.get("beliefs") or {}).get("cfg")
    value = belief.get("value") if isinstance(belief, dict) else None
    if not isinstance(value, dict) or not value:
        return combos_legacy.legacy_cfg(settings)
    base = combos_legacy.legacy_cfg({})
    cfg = {**base, **value}
    if "deep_floor" not in value:
        # config_belief gained deep_floor after the first live journal; at
        # these records it was the destruct floor itself.
        cfg["deep_floor"] = value.get("destruct_floor", base.get("deep_floor"))
    return cfg


def _rows_cache_key(cfg, store, preset, settings):
    """A stable key for the inputs rows_from_cfg reads."""
    from features.policy import combos_legacy
    clicks = [combos_legacy._setting(settings, name)
              for name in ("TRANSMUTE_HOLD_CLICKS",
                           "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR")]
    return json.dumps([preset, cfg, store, clicks], sort_keys=True, default=str)


def _store_from_strategy(strategy):
    """(store section, preset) from a journaled strategy record."""
    from config import strategies
    if not isinstance(strategy, dict):
        return {"active": "deep", "overrides": {}}, "deep"
    preset = strategy.get("name")
    if preset not in strategies.PRESETS:
        preset = "deep"
    fields = {}
    activities = set(strategy.get("activities") or ())
    for key, activity in (("activities.target_farm", "target_farm"),
                          ("activities.delve", "delve"),
                          ("activities.star_park", "star_park"),
                          ("activities.star_follow", "star_follow"),
                          ("activities.vein_spend", "vein_spend"),
                          ("activities.hold", "hold")):
        fields[key] = activity in activities
    drones = strategy.get("drones")
    if isinstance(drones, dict):
        if drones.get("protocol") in strategies.SUIT_PROTOCOL_CHOICES:
            fields["drones.protocol"] = drones["protocol"]
        if "switching" in drones:
            fields["drones.switching"] = drones.get("switching") is not False
        if "pause_below_floor" in drones:
            fields["drones.pause_below_floor"] = drones.get("pause_below_floor")
    bombs = strategy.get("bombs")
    if isinstance(bombs, dict):
        for key in ("order", "park"):
            if key in bombs:
                fields[f"bombs.{key}"] = bombs[key]
        if isinstance(bombs.get("exp"), dict):
            fields["bombs.exp"] = bombs["exp"]
    prestige = strategy.get("prestige")
    if isinstance(prestige, dict):
        # `mode_level` in a record from before store version 7 is ignored: it
        # merged into `at_level` (docs/SIMPLIFY_PLAN.md S2).
        for key in ("rule", "at_level", "latest_level", "after_minutes", "at_floor"):
            if key in prestige:
                fields[f"prestige.{key}"] = prestige[key]
    floor_mode = strategy.get("floor_mode")
    if isinstance(floor_mode, str) and floor_mode:
        fields["floor_mode"] = floor_mode
    store = {"active": preset, "overrides": {preset: fields}}
    return store, preset


def _hand_pulse(hand):
    if isinstance(hand, dict):
        return hand.get("bomb") == "transmuter"
    if isinstance(hand, str):
        return hand == "transmuter"
    return False


def _old_clicks(settings, floor, pulse):
    """The old table's click count from --settings and the record's floor."""
    if not pulse or settings is None or not isinstance(floor, int):
        return 0
    from features.policy import combos_legacy
    clicks = combos_legacy._int(
        combos_legacy._setting(settings, "TRANSMUTE_HOLD_CLICKS"), 0)
    start = combos_legacy._int(
        combos_legacy._setting(settings, "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR"), 73)
    if clicks < 0 or clicks > 12:
        raise ValueError("TRANSMUTE_HOLD_CLICKS: expected 0 to 12")
    if clicks == 0 or floor < max(1, start):
        return 0
    return clicks


def _old_suits(beliefs, strategy, now, forced, applied):
    """(tuple or None, reason) for the old suit table on the decision bomb.

    The old rules are replayed with the decision bomb as the applied slot
    (not the observed slot, which may lag) and switching treated as on, as
    the grid test does."""
    from features.beliefs import Belief
    from features.policy import drones as drone_policy, facts
    decision_beliefs = dict(beliefs)
    decision_beliefs["applied"] = Belief(applied, "decision", now, True)
    if isinstance(strategy, dict):
        drones_cfg = strategy.get("drones") if isinstance(strategy.get("drones"), dict) else {}
        strategy = {**strategy, "drones": {**drones_cfg, "switching": True}}
    facts_now = facts.build(decision_beliefs, strategy, now=now, forced=forced)
    want, _urgent, why = drone_policy.suit(facts_now)
    return (tuple(want) if want else None), why


def replay_combo_one(record, *, rows, claim_memory, settings, rows_source):
    """One exp_autofire record's combo replay result, or None when not one."""
    from features.policy import activities, autofire, combo_diffs, combos
    beliefs = _record_facts(beliefs_from(record), record)
    strategy = _strategy(record, beliefs)
    if strategy is None:
        return {"skipped": "no_strategy", "rows_source": rows_source}
    now = float(record.get("ts") or 0.0)
    forced = record.get("forced")
    memory = claim_memory
    try:
        (old_auto, old_why), table_facts = autofire.judge(
            beliefs, strategy, now=now, forced=forced)
        old_hand = autofire.hand(table_facts, old_auto)
        old_pulse = _hand_pulse(old_hand)
        decision = record.get("decision") or {}
        recorded_bomb = (
            decision.get("bomb") if "bomb" in decision else decision.get("autofire"))
        if "hand" in decision:
            recorded_hand = decision.get("hand")
        else:
            recorded_hand = (record.get("legacy") or {}).get("hand")
        if recorded_bomb != old_auto or recorded_hand != old_hand:
            return {"older_build": {
                "old_bomb": recorded_bomb, "new_bomb": old_auto,
                "old_hand": recorded_hand, "new_hand": old_hand},
                "rows_source": rows_source}
        params = activities.params_from(strategy, beliefs, now=now, memory=memory)
        found = activities.claims(beliefs, params)
        recomputed_claim = found[0].to_json() if found else None
        # The claim the check actually used is journaled beside the old
        # decision; prefer it so replay is not moved by later claim code.
        recorded_claim = record.get("claim")
        claim = recorded_claim if isinstance(recorded_claim, dict) else recomputed_claim
        paused = bool((beliefs.get("automation_paused") and beliefs["automation_paused"].value))
        answer = combos.decide(table_facts, claim, rows, forced=forced, paused=paused)
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}", "rows_source": rows_source}

    old_drones, suit_why = _old_suits(
        beliefs, strategy, now, forced, old_auto)
    new_auto = answer.auto if answer.auto is not None else table_facts.applied
    new_pulse = bool(answer.pulse)
    new_drones = tuple(answer.drones) if answer.drones is not None else None
    new_clicks = int((answer.extra or {}).get("clicks") or 0)
    pairs = {"auto": (old_auto, new_auto), "pulse": (old_pulse, new_pulse),
             "drones": (old_drones, new_drones)}
    click_settings = _click_settings_for_record(record, settings)
    compare_clicks = click_settings is not None
    if compare_clicks:
        try:
            old_clicks = _old_clicks(click_settings, table_facts.floor, old_pulse)
        except Exception as exc:
            return {"error": f"{type(exc).__name__}: {exc}",
                    "rows_source": rows_source}
        pairs["clicks"] = (old_clicks, new_clicks)
    else:
        old_clicks = 0
    diffs = {key for key, (left, right) in pairs.items() if left != right}
    claim_activity = (claim or {}).get("activity") if isinstance(claim, dict) else None
    if not diffs:
        observed = record.get("actuated")
        if observed is not None and observed != old_auto:
            return {"slot_not_yet": True, "observed": observed,
                    "decision": old_auto, "row": answer.row, "claim": claim,
                    "rows_source": rows_source,
                    "clicks_compared": compare_clicks}
        return {"equal": True, "row": answer.row, "claim": claim,
                "rows_source": rows_source, "clicks_compared": compare_clicks}
    row_obj = rows.get(answer.row) if isinstance(rows, dict) and answer.row is not None else None
    old_activity = table_facts.activity
    old = {"auto": old_auto, "pulse": old_pulse, "clicks": old_clicks,
           "drones": old_drones, "activity": old_activity,
           "applied": table_facts.applied}
    new = {"auto": new_auto, "raw_auto": answer.auto, "pulse": new_pulse,
           "clicks": new_clicks, "drones": new_drones,
           "backup": bool(answer.backup)}
    ctx = {"preset": preset_from_strategy(strategy),
           "situation": claim_activity,
           "floor": table_facts.floor, "exact": table_facts.floor_exact,
           "claim_activity": claim_activity, "row": answer.row, "row_obj": row_obj,
           "applied": table_facts.applied,
           "applied_exact": table_facts.applied_exact,
           "counts": table_facts.counts, "cfg": table_facts.cfg,
           "backup": bool(answer.backup)}
    left, hits, covered = combo_diffs.classify(ctx, old, new, diffs)
    result = {
        "equal": False,
        "row": answer.row,
        "claim": claim,
        "floor": table_facts.floor,
        "exact": table_facts.floor_exact,
        "rows_source": rows_source,
        "clicks_compared": compare_clicks,
        "diffs": {key: {"rules": pairs[key][0], "rows": pairs[key][1]}
                  for key in sorted(diffs)},
        "left": sorted(left),
        "hits": hits,
        "covered": covered,
        "combo_why": answer.why,
        "rules_why": {
            "bomb": old_why,
            "hand": old_hand,
            "suits": suit_why,
            "activity": old_activity,
        },
    }
    return result


def preset_from_strategy(strategy):
    from config import strategies
    if isinstance(strategy, dict) and strategy.get("name") in strategies.PRESETS:
        return strategy["name"]
    return "deep"


def replay_combos(records, settings=None, examples=5):
    """Replay the combo rows over exp_autofire records (PR 2).

    Rows journaled in a record are used as is and carried until the next
    journaled rows. Records with no journaled rows derive them from their own
    strategy and cfg belief (`rows_from_cfg`), cached on those inputs;
    --settings fills only the click fields the record does not hold.
    The old rules are recomputed on the record with autofire.judge/hand and
    the old suit table; a recorded decision that differs from today's rules
    is counted apart as an older build deciding otherwise. A decision that
    agrees with the rows while the observed slot lags is counted separately.
    """
    from features.policy import combos_legacy
    settings = settings if isinstance(settings, dict) else None
    out = {"records": 0, "compared": 0, "equal": 0, "differences": 0,
           "older_build_count": 0, "older_build": [],
           "slot_count": 0, "slot_not_yet": [],
           "clicks_compared": 0, "clicks_skipped": 0,
           "skipped_no_strategy": 0, "errors": 0,
           "expected": {}, "unexpected": [], "unexpected_count": 0,
           "rows_sources": {}, "examples": [], "groups": {}}
    journaled_rows = None
    rows_cache = {}
    claim_memory = {}
    for record in records:
        if "claim_memory" in record:
            claim_memory = dict(record.get("claim_memory") or {})
        record_rows = _rows_from_record(record)
        if record_rows is not None:
            journaled_rows = record_rows
        if record.get("stage") != "exp_autofire":
            continue
        out["records"] += 1
        if record_rows is not None:
            rows, source = record_rows, "recorded"
        elif journaled_rows is not None:
            rows, source = journaled_rows, "carried"
        else:
            source = "derived"
            try:
                beliefs = _record_facts(beliefs_from(record), record)
                strategy = _strategy(record, beliefs)
                if strategy is None:
                    out["skipped_no_strategy"] += 1
                    continue
                store, preset = _store_from_strategy(strategy)
                row_settings = _rows_settings_from_record(record, settings)
                cfg = _rows_cfg_from_record(record, row_settings)
                key = _rows_cache_key(cfg, store, preset, row_settings)
                rows = rows_cache.get(key)
                if rows is None:
                    rows = combos_legacy.rows_from_cfg(
                        cfg, store, preset, settings=row_settings)
                    rows_cache[key] = rows
            except Exception as exc:
                out["errors"] += 1
                out["unexpected_count"] += 1
                out["unexpected"].append({
                    "time": record.get("time"),
                    "error": f"rows: {type(exc).__name__}: {exc}"})
                continue
        result = replay_combo_one(record, rows=rows, claim_memory=claim_memory,
                                  settings=settings, rows_source=source)
        if result is None:
            continue
        out["rows_sources"][source] = out["rows_sources"].get(source, 0) + 1
        if result.get("skipped") == "no_strategy":
            out["skipped_no_strategy"] += 1
            continue
        if result.get("error"):
            out["errors"] += 1
            out["unexpected_count"] += 1
            out["unexpected"].append({"time": record.get("time"),
                                      "error": result["error"], **(
                                          {"combo_why": result.get("combo_why")}
                                          if result.get("combo_why") else {})})
            continue
        if result.get("older_build"):
            info = result["older_build"]
            out["older_build_count"] += 1
            key = (info.get("old_bomb"), info.get("new_bomb"),
                   info.get("old_hand") != info.get("new_hand"))
            group = next((item for item in out["older_build"]
                          if item.get("_key") == key), None)
            if group is None:
                group = {
                    "_key": key,
                    "old_bomb": info.get("old_bomb"),
                    "new_bomb": info.get("new_bomb"),
                    "hand_changed": info.get("old_hand") != info.get("new_hand"),
                    "count": 0,
                    "first": record.get("time"),
                    "last": record.get("time"),
                }
                out["older_build"].append(group)
            group["count"] += 1
            group["last"] = record.get("time")
            continue
        out["compared"] += 1
        if result.get("clicks_compared"):
            out["clicks_compared"] += 1
        else:
            out["clicks_skipped"] += 1
        if result.get("slot_not_yet"):
            out["slot_count"] += 1
            out["slot_not_yet"].append({
                "time": record.get("time"),
                "observed": result.get("observed"),
                "decision": result.get("decision"),
                "row": result.get("row"),
                "rows_source": result.get("rows_source"),
            })
            continue
        if result.get("equal"):
            out["equal"] += 1
            continue
        out["differences"] += 1
        if result.get("left"):
            out["unexpected_count"] += 1
            item = {"time": record.get("time"), "floor": result.get("floor"),
                    "exact": result.get("exact"),
                    "diffs": result["diffs"], "combo_why": result["combo_why"],
                    "rules_why": result["rules_why"],
                    "row": result.get("row"), "claim": result.get("claim"),
                    "rows_source": result.get("rows_source")}
            out["unexpected"].append(item)
        else:
            for name in result.get("hits") or ():
                group = out["expected"].setdefault(name, {"count": 0, "first": record.get("time")})
                group["count"] += 1
        _add_replay_group(out, record, result)
        if len(out["examples"]) < examples:
            out["examples"].append({"time": record.get("time"), **result})
    out["unexpected_count"] = len(out["unexpected"])
    for group in out["older_build"]:
        group.pop("_key", None)
    return out


def _format_diff_value(value):
    if isinstance(value, (list, tuple)):
        return "(" + ", ".join(str(item) for item in value) + ")" if value else "()"
    return json.dumps(value, default=str)


def _add_replay_group(out, record, result):
    """Add one differing record to the by-kind summary with one example."""
    diffs = result.get("diffs") or {}
    kind = "; ".join(
        f"{name}: {_format_diff_value(pair['rules'])} -> "
        f"{_format_diff_value(pair['rows'])}"
        for name, pair in sorted(diffs.items()))
    hits = list(result.get("hits") or ())
    expected = not result.get("left")
    if hits:
        kind += " [" + ", ".join(hits) + "]"
    group = out["groups"].get(kind)
    floor = result.get("floor")
    if group is None:
        group = {
            "kind": kind,
            "expected": expected,
            "predicates": hits,
            "count": 0,
            "first": record.get("time"),
            "last": record.get("time"),
            "floor_min": floor,
            "floor_max": floor,
            "example": {
                "time": record.get("time"),
                "floor": floor,
                "exact": result.get("exact"),
                "row": result.get("row"),
                "claim": ((result.get("claim") or {}).get("activity")
                          if isinstance(result.get("claim"), dict) else None),
                "rows_source": result.get("rows_source"),
                "diffs": diffs,
                "combo_why": result.get("combo_why"),
                "rules_why": result.get("rules_why"),
            },
        }
        out["groups"][kind] = group
    group["count"] += 1
    group["last"] = record.get("time")
    if isinstance(floor, int):
        if not isinstance(group["floor_min"], int) or floor < group["floor_min"]:
            group["floor_min"] = floor
        if not isinstance(group["floor_max"], int) or floor > group["floor_max"]:
            group["floor_max"] = floor



def replay(records, examples=5):
    out = {"records": 0, "replayed": 0, "skipped_trial": 0, "errors": 0,
           "skipped_no_strategy": 0, "groups": {},
           "agree_actuated": 0, "agree_arbiter": 0, "agree_both": 0,
           "agree_legacy": 0, "legacy_records": 0,
           "disagreements": [],
           # Phase 4a activity claims
           "claim_compared": 0, "claim_owner_agree": 0,
           "claim_recorded": 0, "claim_recompute_agree": 0, "claim_errors": 0,
           "claim_groups": {}, "claim_disagreements": [],
           "claim_activities": {}}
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
        activity = (result.get("claim") or {}).get("activity") or "(none)"
        out["claim_activities"][activity] = out["claim_activities"].get(activity, 0) + 1
        out["agree_actuated"] += bool(result["agree_actuated"])
        out["agree_arbiter"] += bool(result["agree_arbiter"])
        out["agree_both"] += bool(result["agree_actuated"] and result["agree_arbiter"])
        if result["agree_legacy"] is not None:
            out["legacy_records"] += 1
            out["agree_legacy"] += bool(result["agree_legacy"])
        if result.get("owner_agree") is not None:
            out["claim_compared"] += 1
            out["claim_owner_agree"] += bool(result["owner_agree"])
            if not result["owner_agree"]:
                claim = result.get("claim") or {}
                key = (f"claim {claim.get('activity')} "
                       f"(floor {claim.get('floor')}) "
                       f"!= legacy {result.get('legacy_owner')}")
                group = out["claim_groups"].setdefault(
                    key, {"count": 0, "first": record.get("time"),
                          "why": (result.get("claim") or {}).get("why", "")})
                group["count"] += 1
                if len(out["claim_disagreements"]) < examples:
                    out["claim_disagreements"].append(
                        {"time": record.get("time"), "claim": result.get("claim"),
                         "legacy_owner": result.get("legacy_owner")})
        if result.get("claim_error"):
            out["claim_errors"] += 1
            if len(out["claim_disagreements"]) < examples:
                out["claim_disagreements"].append(
                    {"time": record.get("time"), "claim_error": result["claim_error"]})
        if result.get("recompute_agree") is not None:
            out["claim_recorded"] += 1
            out["claim_recompute_agree"] += bool(result["recompute_agree"])
            if not result["recompute_agree"] and len(out["claim_disagreements"]) < examples:
                out["claim_disagreements"].append(
                    {"time": record.get("time"), "recorded_claim": result.get("recorded_claim"),
                     "recomputed": result.get("claim")})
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


def _print_combo_groups(out, verbose=False):
    groups = sorted(out.get("groups", {}).items(),
                    key=lambda kv: (-kv[1]["count"], kv[0]))
    older = sorted(out.get("older_build", []),
                   key=lambda g: (-g["count"], g.get("old_bomb") or "",
                                  g.get("new_bomb") or ""))
    if older:
        print("  older build decided otherwise:")
        for group in older:
            extra = " + hand" if group.get("hand_changed") else ""
            print(f"    {group['count']}x {group['old_bomb']} -> "
                  f"{group['new_bomb']}{extra} "
                  f"(first {group['first']}; last {group['last']})")
    if out.get("slot_not_yet"):
        parts = {}
        for item in out["slot_not_yet"]:
            key = f"{item.get('observed')} -> {item.get('decision')}"
            parts.setdefault(key, []).append(item.get("time"))
        detail = "; ".join(
            f"{key} x{len(times)}: {', '.join(str(t) for t in times)}"
            for key, times in sorted(parts.items()))
        print(f"  slot not yet there: {out['slot_count']} records ({detail})")
    if groups:
        print("  differences by kind:")
    for kind, group in groups:
        floor_min, floor_max = group.get("floor_min"), group.get("floor_max")
        if isinstance(floor_min, int) and isinstance(floor_max, int):
            floors = str(floor_min) if floor_min == floor_max else f"{floor_min}-{floor_max}"
        else:
            floors = "?"
        label = "expected" if group.get("expected") else "UNEXPECTED"
        print(f"    {group['count']}x [{label}] {kind} "
              f"(floors {floors}; first {group['first']}; last {group['last']})")
        ex = group.get("example") or {}
        print(f"      example {ex.get('time')} floor {ex.get('floor')} "
              f"exact={ex.get('exact')} row={ex.get('row')} "
              f"claim={ex.get('claim')} source={ex.get('rows_source')}")
        print(f"        rows: {ex.get('combo_why')}")
        why = ex.get("rules_why") or {}
        print("        rules: "
              f"bomb={why.get('bomb')}; "
              f"hand={json.dumps(why.get('hand'), default=str)}; "
              f"suits={why.get('suits')}; "
              f"activity={why.get('activity')}")
    if verbose:
        for item in out.get("unexpected") or ():
            print("  unexpected " + json.dumps(item, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", default=[str(DEFAULT)])
    ap.add_argument("--examples", type=int, default=5)
    ap.add_argument("--verbose", action="store_true",
                    help="with --combos, list every unexpected record")
    ap.add_argument("--json", action="store_true", help="print the result as one JSON object")
    ap.add_argument("--combos", action="store_true",
                    help="replay the combo rows against the actuated bomb, pulse and suits")
    ap.add_argument("--settings", metavar="FILE",
                    help="user_settings.json-shaped file for the combo click fields")
    args = ap.parse_args(argv)
    paths = args.paths or [str(DEFAULT)]
    opened = []
    records = sorted(read(paths, opened), key=lambda r: r.get("ts") or 0)
    if not opened:
        print(f"no journal could be opened: {', '.join(paths)}", file=sys.stderr)
        return 2
    if args.combos:
        settings = None
        if args.settings:
            try:
                settings = load_settings_file(args.settings)
            except (OSError, ValueError) as exc:
                print(f"cannot read settings {args.settings}: {exc}", file=sys.stderr)
                return 2
        out = replay_combos(records, settings=settings, examples=args.examples)
        if args.json:
            print(json.dumps(out, indent=2, default=str))
        else:
            print(f"combo records: {out['records']} "
                  f"(compared: {out['compared']}; equal: {out['equal']}; "
                  f"differences: {out['differences']}; "
                  f"older build decided otherwise: {out['older_build_count']}; "
                  f"slot not yet there: {out['slot_count']}; "
                  f"no strategy: {out['skipped_no_strategy']}; errors: {out['errors']})")
            print("  rows sources: " + ", ".join(
                f"{key}={value}" for key, value in sorted(out["rows_sources"].items())))
            if out.get("clicks_skipped"):
                print(f"  clicks: not compared for {out['clicks_skipped']} "
                      "records (no --settings or record click settings)")
            if out.get("clicks_compared"):
                print(f"  clicks compared: {out.get('clicks_compared', 0)}")
            _print_combo_groups(out, verbose=args.verbose)
        return 1 if out["unexpected"] else 0
    out = replay(records, examples=args.examples)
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
