# features/arbiter.py - one decision for the contested game resources (SHADOW mode)
"""Experiment (branch exp/arbiter, not deployed): the floor, the auto-fire
slot, the drone pause mode and the Chain toggle are decided today by
if-chains spread over features/floors.py (manage_autofire, manage_star_floor),
features/floor_auto.py (_blocked) and workflow conditions. This module ports
that policy into one pure function:

    decide(beliefs, intents, now) -> Decision

- beliefs: features/beliefs.snapshot() (typed, with source, age and exact flag)
- intents: time-boxed floor claims (owner, floor, expiry), from intents_from()
- explicit floor priorities: smart_craft trip (physically moving), then
  target farming > Grainbow hold > contract hold > star chase > floor Auto
- every branch appends a plain-language line to Decision.because

Owner rule (2026-12-04): decisions on a guessed floor may only fall back to
safer actions. By construction: the floor-dependent rules (Exp tiers,
destructive bombs, Grainbow hunting, Chain, drone pause) read only an exact
floor; and at the single exit point an auto-fire change on a guessed floor
is accepted only when it is "off" or keeps what is applied (target farming
excepted: the target's own floor move is the evidence).

SHADOW mode: shadow_check() runs after the legacy exp_autofire step, compares
the arbiter with what legacy decided (floors.last_trace, floor_auto._blocked),
appends every check to temp/decisions.jsonl (rotated) and logs
"[ARBITER] shadow differs: ..." only on a disagreement. It never taps.
"""
import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field

EARLY = ("plenty", "transmuter")
DESTRUCT = ("mega", "infinity")
EXCESS = "excess"
DEFAULT_TIERS = ((0, 38), (300, 19), (EXCESS, 1))   # features/floors.EXP_FLOOR_TIERS
EXP_START_MIN = 100
EXP_TIER_HYST = 200
DESTRUCT_RESUME = 3
LEASE_S = 180.0          # flag-derived intents: renewed by every snapshot, lapse when not
PRIORITY = ("target", "grainbow", "contract", "star")   # floor owners, highest first
GUARD_SUSPENDERS = ("smart_craft", "target", "contract", "star")


@dataclass(frozen=True)
class Intent:
    owner: str            # target | grainbow | contract | star
    floor: object         # floor it holds (None: wherever the miner is)
    expires: float        # unix time; an expired intent is ignored
    why: str = ""


@dataclass
class Decision:
    floor_owner: str = "floor_auto"
    desired_floor: object = None      # None: floor Auto descends freely
    floor_guard: str = "on"           # "on": the floor Auto guard may switch Auto back on
    autofire: object = None           # exp | plenty | transmuter | early | mega | infinity |
                                      # founders | off | pulse | None (change nothing)
    chain: object = None              # running | paused | None (leave)
    drone_mode: object = None         # off | grainbow | rainbow | None (leave)
    floor: object = None              # floor the policy used (None: unknown)
    floor_exact: bool = False
    because: list = field(default_factory=list)

    def to_json(self):
        return asdict(self)


# ------------------------------------------------------------------ pure policy

def _v(beliefs, key, default=None):
    b = beliefs.get(key)
    return default if b is None or b.value is None else b.value


def intents_from(beliefs, now):
    """Floor claims from today's flags. Flags without their own expiry get a
    LEASE_S lease from this snapshot (a flag nobody renews lapses)."""
    out = []
    lease = now + LEASE_S
    floor = _v(beliefs, "floor") if beliefs.get("floor") and beliefs["floor"].exact else None
    target_floor = _v(beliefs, "target_floor")
    if target_floor:
        out.append(Intent("target", int(target_floor), lease,
                          f"target {_v(beliefs, 'target_hold', '?')} farms floor {target_floor}"))
    mode = _v(beliefs, "drone_mode")
    if mode not in (None, "off") and (_v(beliefs, "rainbow_lasting_s", 0.0) or 0) > 0:
        out.append(Intent("grainbow", floor, lease,
                          f"drones paused ({mode}) on a rainbow floor for {_v(beliefs, 'rainbow_lasting_s')}s"))
    until = float(_v(beliefs, "floor_hold_until", 0.0) or 0.0)
    if until > now:
        out.append(Intent("contract", floor, until, f"contract floor hold, {until - now:.0f}s left"))
    if _v(beliefs, "star_floor_active", False):
        out.append(Intent("star", _v(beliefs, "parked_floor"), lease,
                          f"parked on star floor {_v(beliefs, 'parked_floor')}"))
    return out


def exp_min_floor(count, tiers, hyst, ex, ex_range):
    floor = 10 ** 6
    for c, f in tiers:
        need = ex - (ex_range if hyst else 0) if c == EXCESS else c - hyst
        if count >= need:
            floor = min(floor, f)
    return floor


def early_count(applied, early):
    if applied in EARLY and early.get(applied) is not None:
        return early[applied]
    known = [v for v in early.values() if v is not None]
    return max(known) if known else None


def delve_next(enabled, live, early, ex, ex_range):
    """floors.delve_on(): Deep Delve on and the larger resource stock at the
    excess count (down to excess - range once live)."""
    if not enabled:
        return False
    known = [v for v in early.values() if v is not None]
    if known:
        return max(known) >= (ex - ex_range if live else ex)
    return live


def resource_rest(parked, resource_bombs, resource_min, saving, delve, early, applied, ex, ex_range):
    if parked or not resource_bombs:
        return "off"
    if delve and not saving.startswith("target "):
        known = [v for v in early.values() if v is not None]
        return "off" if known and max(known) == 0 else "early"
    if saving and (resource_min is None or saving.startswith("target ")):
        return "off"
    if resource_min is None:
        return "early"
    count = early_count(applied, early)
    if count is None:
        return "early" if applied in EARLY else "off"
    start = ex if resource_min == EXCESS else int(resource_min)
    return "early" if count >= start - (ex_range if applied in EARLY else 0) else "off"


def wanted(floor, exp_count, applied, early, cfg, parked=False, saving="", delve=False, prefer=False):
    """floors.wanted_bomb()."""
    ex, ex_range = cfg["excess"], cfg["excess_range"]
    tiers = cfg.get("tiers") or DEFAULT_TIERS
    if not parked and floor is not None and floor >= cfg["destruct_floor"]:
        return "destruct"
    rest = resource_rest(parked, cfg.get("resource_bombs", True), cfg.get("resource_min"), saving, delve,
                         early, applied, ex, ex_range)
    if prefer and rest == "early":
        return "early"
    if floor is None or exp_count is None:
        if applied is not None:
            if applied in DESTRUCT + ("founders",):
                return "destruct"
            return applied if applied in ("exp", "off") else rest
        return None
    hyst = EXP_TIER_HYST if applied == "exp" else 0
    enough = exp_count > 0 if applied == "exp" else exp_count >= EXP_START_MIN
    return "exp" if enough and floor >= exp_min_floor(exp_count, tiers, hyst, ex, ex_range) else rest


def farm_bomb(early, applied, ex, ex_range):
    plenty, trans = early.get("plenty"), early.get("transmuter")
    if trans == 0:
        return "plenty"
    if plenty is None:
        return "plenty" if applied == "plenty" else "transmuter"
    return "plenty" if plenty >= ex - (ex_range if applied == "plenty" else 0) else "transmuter"


def hunt_bomb(early, applied, ex, ex_range):
    count = early.get("transmuter")
    if count is None:
        return "transmuter" if applied == "transmuter" else "off"
    return "transmuter" if count >= (ex - ex_range if applied == "transmuter" else ex) else "off"


def pick_destruct(applied, destruct, mn):
    cur = destruct.get(applied)
    if applied in DESTRUCT and (cur is None or cur >= mn):
        return applied
    counts = {n: destruct.get(n) for n in DESTRUCT}
    if all(v is None for v in counts.values()):
        return applied if applied == "founders" else "mega"
    best = max(DESTRUCT, key=lambda n: counts[n] if counts[n] is not None else -1)
    need = mn * DESTRUCT_RESUME if applied == "founders" else mn
    return best if counts[best] >= need else "founders"


def hunting(enabled, release_until, exact_floor, max_floor, now):
    """floors.grainbow_hunting(): None when the floor is a guess."""
    if not enabled:
        return False
    if now < release_until:
        return False
    if exact_floor is None:
        return None
    return exact_floor <= max_floor


def _same_slot(want, applied):
    return want == applied or (want == "early" and applied in EARLY)


def decide(beliefs, intents, now):
    """The whole policy for one check. Pure: reads only its arguments."""
    d = Decision()
    why = d.because
    cfg = beliefs["cfg"].value
    fb, gb = beliefs.get("floor"), beliefs.get("floor_guess")
    exact = bool(fb and fb.exact and fb.value is not None)
    floor = fb.value if exact else (gb.value if gb else None)
    d.floor, d.floor_exact = floor, exact
    if exact:
        why.append(f"floor {floor} read ({fb.source}, {fb.age(now) or 0:.0f}s old)")
    elif floor is not None:
        why.append(f"floor {floor} is a guess ({gb.source}): only safer actions")
    else:
        why.append("floor unknown: only safer actions")

    # ---- floor owner
    armed = _v(beliefs, "target_hold", "")
    live = [i for i in intents if i.expires is None or i.expires > now]
    for i in intents:
        if i not in live:
            why.append(f"intent {i.owner} expired ({i.why})")
    if armed and any(i.owner == "star" for i in live):
        live = [i for i in live if i.owner != "star"]
        why.append(f"target {armed} armed: star chase paused")
    if _v(beliefs, "smart_craft_trip", False):
        d.floor_owner = "smart_craft"
        why.append("Smart Craft floor trip moves the miner")
    else:
        for owner in PRIORITY:
            claim = next((i for i in live if i.owner == owner), None)
            if claim:
                d.floor_owner, d.desired_floor = owner, claim.floor
                why.append(f"floor owner {owner}: {claim.why}")
                others = [i.owner for i in live if i.owner != owner]
                if others:
                    why.append(f"  outranks {', '.join(others)}")
                break
        else:
            why.append("floor owner floor_auto: no claim, Auto descends")
    suspended = d.floor_owner in GUARD_SUSPENDERS
    if _v(beliefs, "automation_paused", False):
        suspended = True
        why.append("Pause after current: floor guard idle")
    d.floor_guard = "suspended" if suspended else "on"

    # ---- auto-fire, Chain, drone pause
    applied = _v(beliefs, "applied")
    early = {n: _v(beliefs, f"bombs.{n}") for n in EARLY}
    destruct = {n: _v(beliefs, f"bombs.{n}") for n in DESTRUCT}
    exp_count = _v(beliefs, "bombs.exp")
    ex, ex_range, df = cfg["excess"], cfg["excess_range"], cfg["destruct_floor"]
    f = floor
    if not exact and f is not None and f >= df:
        why.append(f"guessed floor {f} >= {df}: treated as unknown (no destructive switch, no Chain)")
        f = None
    deep = (f >= df) if exact and f is not None else None
    grainbow_on = bool(_v(beliefs, "wf.grainbow_fire", False))
    hunt = hunting(grainbow_on, float(_v(beliefs, "grainbow_release_until", 0.0) or 0.0),
                   floor if exact else None, cfg["grainbow_max_floor"], now)
    if grainbow_on:
        why.append("Grainbow hunting: " + {True: f"yes (floor <= {cfg['grainbow_max_floor']})",
                                            False: "no (deeper floor or released)",
                                            None: "unknown (floor guessed): keep"}[hunt])
    d.chain = "running" if deep or hunt else ("paused" if hunt is False and deep is False else None)
    why.append(f"Chain {d.chain or 'left as is'}" + (" (deep floor)" if deep else " (hunting)" if hunt else ""))
    d.drone_mode = None if hunt is None else (cfg["grainbow_pause_mode"] if hunt else "off")
    if d.drone_mode == "off" and any(i.owner == "grainbow" for i in live):
        d.drone_mode = None
        why.append("drone pause left on: a paused rainbow floor is being handled")

    saving = (_v(beliefs, "saving", "") or "") if cfg.get("resource_min") is not None else ""
    parked = bool(_v(beliefs, "star_floor_active", False))
    farming = _v(beliefs, "target_floor")
    delve = delve_next(bool(_v(beliefs, "wf.contracts_delve", False)), bool(_v(beliefs, "delve_live", False)),
                       early, ex, ex_range)
    deep_run = bool(_v(beliefs, "world1_done", False)) and not _v(beliefs, "wf.auto_prestige", True)
    want = wanted(f, exp_count, applied, early, cfg, parked=parked, saving=saving, delve=delve,
                  prefer=deep_run or delve)
    why.append(f"bomb policy: {want} (Exp {exp_count}, early {early}, applied {applied}"
               + (", parked" if parked else "") + (f", {saving}" if saving else "")
               + (", delve" if delve else "") + (", deep run" if deep_run else "") + ")")
    if farming and cfg.get("farm_pulse"):
        want = "pulse"
        why.append(f"target farms floor {farming}: farm pulse")
    else:
        if farming:
            want = farm_bomb(early, applied, ex, ex_range)
            why.append(f"target farms floor {farming}: {want} on auto-fire")
        if hunt and not farming:
            want = hunt_bomb(early, applied, ex, ex_range)
            why.append(f"hunting: auto-fire {want} (only the Transmuter, in excess)")
        elif hunt is None and not farming and applied in ("off", "transmuter") and grainbow_on:
            want = applied
            why.append(f"hunting unknown: keep {applied}")
    if want == "destruct":
        want = pick_destruct(applied, destruct, cfg["destruct_min"])
        why.append(f"destructive bomb: {want} (charges {destruct})")
    if not exact and not farming and want is not None and want != "off" and not _same_slot(want, applied):
        keep = applied if applied not in (None, "pulse") else None
        why.append(f"owner rule: {want} on a guessed floor refused, keep {keep or 'as is'}")
        want = keep
    d.autofire = want
    return d


# ------------------------------------------------------------------ shadow mode (I/O)

JOURNAL = "decisions.jsonl"
JOURNAL_MAX_BYTES = 5 * 1024 * 1024
JOURNAL_KEEP = 2
_latest = None
_lock = threading.Lock()


def legacy_owner(blocked):
    """floor_auto._blocked() text -> owner name."""
    for prefix, owner in (("floor trip", "smart_craft"), ("automation paused", "paused"),
                          ("staying on a star", "star"), ("holding the contract", "contract"),
                          ("farming floor", "target")):
        if blocked.startswith(prefix):
            return owner
    return "floor_auto"


def _norm(want, applied):
    return applied if want == "early" and applied in EARLY else want


def compare(decision, trace, blocked, applied):
    """(effect differences, owner-only differences) between the arbiter and
    legacy. Only the fields legacy evaluated in this check are compared."""
    diffs = []
    if "autofire" in trace and _norm(trace["autofire"], applied) != _norm(decision.autofire, applied):
        diffs.append(f"autofire legacy={trace['autofire']} arbiter={decision.autofire}")
    for key, mine in (("chain", decision.chain), ("drone", decision.drone_mode)):
        if key in trace and trace[key] != mine:
            diffs.append(f"{key} legacy={trace[key]} arbiter={mine}")
    if blocked is not None:
        legacy_guard = "suspended" if blocked else "on"
        if legacy_guard != decision.floor_guard:
            diffs.append(f"floor guard legacy={legacy_guard} ({blocked or 'free'}) arbiter={decision.floor_guard}")
    notes = []
    if blocked is not None:
        owner = legacy_owner(blocked)
        if owner not in (decision.floor_owner, "paused"):
            notes.append(f"owner legacy={owner} arbiter={decision.floor_owner}")
    return diffs, notes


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
    except OSError:
        pass


def shadow_check(pre, step=None, result="", log=None, now=None):
    """After the legacy exp_autofire step: decide on the beliefs that step saw
    (bomb counts after its panel read, hysteresis memory from `pre`, the
    snapshot taken before it), compare, journal. Never raises, never taps."""
    global _latest
    try:
        from features import beliefs as bl, floor_auto, floors
        now = time.time() if now is None else now
        snap = bl.snapshot(now, step, memory_from=pre)
        intents = intents_from(snap, now)
        decision = decide(snap, intents, now)
        trace = dict(floors.last_trace)
        try:
            blocked = floor_auto._blocked()
        except Exception:
            blocked = None
        applied = _v(snap, "applied")
        diffs, notes = compare(decision, trace, blocked, applied)
        record = {"ts": round(now, 1), "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
                  "stage": "exp_autofire", "legacy_result": str(result),
                  "legacy": {**{k: v for k, v in trace.items()}, "floor_guard": blocked},
                  "decision": decision.to_json(), "differs": diffs, "notes": notes,
                  "intents": [asdict(i) for i in intents], "beliefs": bl.to_json(snap, now)}
        write_journal(record)
        with _lock:
            _latest = (record, snap)
        if diffs and log:
            log("[ARBITER] shadow differs: " + "; ".join(diffs) + " | " + " / ".join(decision.because[-3:]))
        return record
    except Exception as exc:
        if log:
            log(f"[ARBITER] shadow check failed: {type(exc).__name__}: {exc}")
        return None


def latest(now=None):
    """The last shadow record with belief ages as of now; without one a
    fresh read-only decision (no legacy comparison)."""
    from features import beliefs as bl
    now = time.time() if now is None else now
    with _lock:
        held = _latest
    if held is None:
        snap = bl.snapshot(now)
        intents = intents_from(snap, now)
        return {"ts": round(now, 1), "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
                "stage": "live (no shadow check yet)", "legacy": {}, "differs": [], "notes": [],
                "decision": decide(snap, intents, now).to_json(),
                "intents": [asdict(i) for i in intents], "beliefs": bl.to_json(snap, now)}
    record, snap = held
    out = dict(record)
    out["beliefs"] = bl.to_json(snap, now)
    out["age_s"] = round(now - record["ts"], 1)
    return out
