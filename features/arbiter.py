# features/arbiter.py - one decision for the contested game resources
"""One decision for the contested game resources.

Since phase 3c the auto-fire bomb is the table's answer and it is actuated
(`features/policy/autofire.judge`); since 4a/4b the floor owner is the
activity claim's (`features/policy/activities.py`, actuated by
`features/actuators/floor.py`). The drone pause mode and the Chain toggle are
still decided by the legacy if-chains, and this module records them next to the
bomb and the claim so one journal line describes a check.

    decide(beliefs, intents, now) -> Decision

- beliefs: features/beliefs.snapshot() (typed, with source, age, exact flag)
- intents: floor claims (owner, floor, expiry), from intents_from()
- the bomb: `autofire.judge`, guards last. A malformed strategy or a table
  error leaves `bomb=None` and the caller keeps the applied bomb
- the floor owner: the activity claim (`activities.claims`), actuated by
  `features/actuators/floor.py` from the star step; this module's own legacy
  owner (`legacy_owner`, `floor_owner`) is the reverse shadow only
- explicit floor priorities (the legacy reverse shadow, section 6 of the
  design): a Smart Craft trip, then target farming > Grainbow hold >
  contract hold > star chase > floor Auto
- every branch appends a plain-language line to Decision.because

Owner rule (2026-12-04): decisions on a guess may only fall back to safer
actions. By construction the table sees only an exact floor for the
floor-dependent rows, bomb counts older than beliefs.COUNT_STALE_S count as
unknown, and switching off on a guessed floor is refused (owner 2026-12-12:
"continuing with whatever it was doing").

Journals: shadow_check() (after the exp_autofire step) and shadow_star()
(after the star_floor step) append every check to temp/decisions.jsonl
(rotated). In the first case the record is the decision manage_autofire
actuated ("mode": "cutover") with `differs` naming any place where the
observation trace disagrees; when the step did not decide (the farm pulse or
a table error) the record is a fresh decision ("mode": "shadow"). Neither
path taps, and a changed set of differences is logged once as
"[ARBITER] decision differs: ...".
"""
import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field

from features import bomb_policy as bp
from features.policy import activities as claims_policy
from features.policy import autofire, chain, drones, facts, mine_holds

EARLY, DESTRUCT = bp.EARLY, bp.DESTRUCT
# Owner 2026-12-05: "contract chasing (when no star buff)": a star chase
# (the Auto-catch buff in contracts mode, or the star modes) may move the
# miner off a contract floor, as legacy does; the floor priority setting
# (FLOOR_PRIORITY) decides when the star step chases at all.
CONTRACT_HOLD_BEATS_STAR = False


def priority():
    """Floor owners, highest first (a Smart Craft trip comes before all)."""
    return ("target", "grainbow") + (("contract", "star") if CONTRACT_HOLD_BEATS_STAR else ("star", "contract"))


PRIORITY = priority()   # as shipped; decide() reads priority() so the constant alone flips it
# Every owner except floor Auto holds the floor, so the floor Auto guard must
# not switch Auto back on (it would descend away): a Grainbow-held rainbow
# floor too (2026-12-05 journal: owner grainbow with the guard on).
GUARD_SUSPENDERS = ("smart_craft", "target", "grainbow", "contract", "star")
STAR_BLOCKERS = ("smart_craft", "target", "grainbow", "contract")
GRAINBOW_HOLD_S = 120.0   # a paused rainbow floor holds the floor this long after the rainbow
                          # started (floors.GRAINBOW_MAX_S 60 s run plus the queue to start it)
FREE = "free"             # desired_floor: floor Auto descends
HOLD = "hold"             # desired_floor: stay where the miner is (floor not read)


@dataclass(frozen=True)
class Intent:
    owner: str            # target | grainbow | contract | star
    floor: object         # floor it holds (None: wherever the miner is)
    expires: object       # unix time, or None: until the owner releases its flag
    why: str = ""


@dataclass
class Decision:
    floor_owner: str = "floor_auto"
    desired_floor: object = FREE      # a floor number, HOLD or FREE
    floor_guard: str = "on"           # "on": the floor Auto guard may switch Auto back on
    star_move: str = "allowed"        # may the star_floor step move the miner? allowed | blocked
    bomb: object = None               # exp | plenty | transmuter | early | mega | infinity | veinmorph |
                                      # founders | off | pulse | None (change nothing)
    bomb_because: object = None       # the table row and guard that decided
    activity: object = None           # the activity facts.build picked (prestige | target_farm | ...)
    hand: object = None               # the background input beside the slot:
                                      # {"bomb": ..., "style": "hold"|"press"} or None
    chain: object = None              # running | paused | None (leave): the Chain table's answer
    chain_because: object = None      # the Chain row and guard that decided
    drone_mode: object = None         # off | grainbow | rainbow | None (leave): the drone table
    drone_because: object = None      # the pause-mode row that decided
    suit: object = None               # the wanted suit pair, or None (no change)
    suit_urgent: bool = False         # the golden-clear row: no hold
    suit_because: object = None       # the suit row that decided
    toggles: dict = field(default_factory=dict)   # guard 5's fixed looks
    toggles_because: object = None
    right_toggle: object = None       # running | paused | None (leave): the right toggle row
    right_because: object = None      # the row that decided it
    mine_holds: object = None         # True / False (design 7.5)
    # Reverse shadow, phase 4c: the legacy path's answers for the same check.
    legacy_chain: object = None
    legacy_drone: object = None
    legacy_suit: object = None
    floor: object = None              # floor the policy used (None: unknown)
    floor_exact: bool = False
    because: list = field(default_factory=list)
    # Phase 4a, shadow only: the winning activity's claim for the same
    # beliefs, journaled next to the arbiter's floor owner. Nothing actuates.
    claim: object = None              # {"activity", "floor", "expires", "why"}
    claims: tuple = field(default_factory=tuple)   # every claiming activity, highest first
    claim_error: object = None
    claim_memory: dict = field(default_factory=dict)   # the memory the claim used

    def to_json(self):
        return asdict(self)


# ------------------------------------------------------------------ pure policy

def _v(beliefs, key, default=None):
    b = beliefs.get(key)
    return default if b is None or b.value is None else b.value


def _fresh(beliefs, key):
    """The value when it is exact, else None (an old count is unknown)."""
    b = beliefs.get(key)
    return b.value if b is not None and b.exact else None


def intents_from(beliefs, now):
    """Floor claims from today's flags. A claim with a real deadline expires
    there (contract hold_floor_s, the Grainbow run); the target and star
    flags last until their owner clears them (targets.release, the star
    step's buff/telescope checks, a prestige), so they carry no expiry."""
    out = []
    floor = _v(beliefs, "floor") if beliefs.get("floor") and beliefs["floor"].exact else None
    target_floor = _v(beliefs, "target_floor")
    if target_floor:
        out.append(Intent("target", int(target_floor), None,
                          f"target {_v(beliefs, 'target_hold', '?')} farms floor {target_floor}"))
    mode = _v(beliefs, "drone_mode")
    lasting = _v(beliefs, "rainbow_lasting_s", 0.0) or 0.0
    if mode not in (None, "off") and lasting > 0:
        out.append(Intent("grainbow", floor, now - lasting + GRAINBOW_HOLD_S,
                          f"drones paused ({mode}) on a rainbow floor for {lasting:.0f}s"))
    until = float(_v(beliefs, "floor_hold_until", 0.0) or 0.0)
    if until > now:
        out.append(Intent("contract", floor, until, f"contract floor hold, {until - now:.0f}s left"))
    if _v(beliefs, "star_floor_active", False):
        out.append(Intent("star", _v(beliefs, "parked_floor"), None,
                          f"parked on star floor {_v(beliefs, 'parked_floor')}"))
    return out


def _same_slot(want, applied):
    return want == applied or (want == "early" and applied in EARLY)


def _strategy_modes(beliefs):
    """The mode fields decide() needs, from the `strategy` belief (phase 1).
    Beliefs built without it (older unit tests) fall back to the wf.* beliefs
    and the cfg chain flag, which is how the arbiter read them before."""
    record = _v(beliefs, "strategy")
    if isinstance(record, dict):
        prestige = record.get("prestige") or {}
        rule = prestige.get("rule") or "never"
        activities = set(record.get("activities") or [])
        exp = (record.get("bombs") or {}).get("exp") or {}
        chain = record.get("chain") or {}
        return {"prestige": rule, "prestige_on": rule in ("level", "xp"),
                "rainbow": "rainbow" in activities, "delve": "delve" in activities,
                "exp_first": bool(exp.get("first")), "exp_min_floor": int(exp.get("min_floor") or 0),
                "chain_always": bool(chain.get("always_running"))}
    auto = bool(_v(beliefs, "wf.auto_prestige", False))
    return {"prestige": "level" if auto else "never", "prestige_on": auto,
            "rainbow": bool(_v(beliefs, "wf.grainbow_fire", False)),
            "delve": bool(_v(beliefs, "wf.contracts_delve", False)),
            "exp_first": auto,
            "exp_min_floor": 0,
            "chain_always": bool((_v(beliefs, "cfg") or {}).get("chain_kept_running"))}


def decide(beliefs, intents, now, claim_memory=None):
    """The whole policy for one check. Pure: reads only its arguments."""
    d = Decision()
    why = d.because
    st = _strategy_modes(beliefs)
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
        d.floor_owner, d.desired_floor = "smart_craft", HOLD
        why.append("Smart Craft floor trip moves the miner")
    else:
        for owner in priority():
            claim = next((i for i in live if i.owner == owner), None)
            if claim:
                d.floor_owner = owner
                d.desired_floor = claim.floor if claim.floor is not None else HOLD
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
    if d.floor_owner == "contract" and any(i.owner == "star" for i in live):
        why.append("contract hold outranks the star chase (CONTRACT_HOLD_BEATS_STAR)")
    blockers = STAR_BLOCKERS if CONTRACT_HOLD_BEATS_STAR else tuple(o for o in STAR_BLOCKERS if o != "contract")
    if d.floor_owner in blockers or armed:
        d.star_move = "blocked"
        why.append(f"star chase may not move the miner ({'target armed' if armed else d.floor_owner})")

    # ---- auto-fire, Chain, drone pause
    applied_b = beliefs.get("applied")
    applied = applied_b.value if applied_b else None
    memory = _v(beliefs, "applied_memory")
    if applied_b is not None and not applied_b.exact and applied is not None:
        why.append(f"applied bomb {applied} from memory ({applied_b.source}), slot not seen")
    elif applied_b is not None and applied_b.exact and applied != memory:
        # Hysteresis is seeded from the screen: after a restart the memory is
        # empty and the slot tells what is firing (2026-12-05: Mega on the
        # slot, legacy without memory switched to Infinity for more charges).
        why.append(f"hysteresis seeded from the slot: {applied} is firing (memory: {memory or 'empty'}"
                   + (", e.g. after a restart" if memory is None else "") + ")")
    early = {n: _fresh(beliefs, f"bombs.{n}") for n in EARLY}
    destruct = {n: _fresh(beliefs, f"bombs.{n}") for n in DESTRUCT}
    exp_count = _fresh(beliefs, "bombs.exp")
    vein_count = _fresh(beliefs, "bombs.veinmorph")
    old = [n for n in ("exp",) + EARLY + DESTRUCT + ("veinmorph",)
           if beliefs.get(f"bombs.{n}") and beliefs[f"bombs.{n}"].value is not None
           and not beliefs[f"bombs.{n}"].exact]
    if old:
        why.append(f"bomb counts {', '.join(old)} too old: unknown")
    ex, ex_range, df = cfg["excess"], cfg["excess_range"], cfg["destruct_floor"]
    f = floor if exact else None
    if not exact and floor is not None:
        why.append(f"guessed floor {floor} treated as unknown: no Exp tier, destructive or Chain change")
    deep = (f >= df) if f is not None else None
    grainbow_on = st["rainbow"]
    released = now < float(_v(beliefs, "grainbow_release_until", 0.0) or 0.0)
    hunt = bp.hunting(grainbow_on, released, f, cfg["grainbow_max_floor"])
    if grainbow_on:
        why.append("Grainbow hunting: " + {True: f"yes (floor <= {cfg['grainbow_max_floor']})",
                                            False: "no (deeper floor or released)",
                                            None: "unknown (floor guessed): keep"}[hunt])
    chain_deep = (f >= cfg.get("chain_floor", df)) if f is not None else None   # CHAIN_RUN_FLOOR
    legacy_chain = "running" if chain_deep or hunt else (
        "paused" if hunt is False and chain_deep is False else None)
    kept = st["chain_always"]   # owner 2026-12-09: no-upgrades challenge
    if kept:
        legacy_chain = "running"
    d.legacy_chain = legacy_chain
    legacy_drone = None if hunt is None else (cfg["grainbow_pause_mode"] if hunt else "off")
    if legacy_drone == "off" and any(i.owner == "grainbow" for i in live):
        legacy_drone = None
    d.legacy_drone = legacy_drone
    # Phase 4c tables: Chain, the pause mode, the suits and the mine-hold
    # field, on the same beliefs. The legacy answers above stay for the
    # reverse shadow.
    # A malformed strategy or belief must degrade to "no table answer", never
    # break the legacy decision the bot still actuates on.
    try:
        table_facts = facts.build(beliefs, _v(beliefs, "strategy"), now=now, forced=_v(beliefs, "forced"))
        d.chain, d.chain_because = chain.decide(table_facts)
        d.drone_mode, d.drone_because = drones.pause_mode(table_facts)
        if d.drone_mode == "off" and any(i.owner == "grainbow" for i in live):
            d.drone_mode = None
            d.drone_because = "a paused rainbow floor is being handled: pause mode kept"
        d.suit, d.suit_urgent, d.suit_because = drones.suit(table_facts)
        d.toggles, d.toggles_because = drones.fixed_toggles(table_facts)
        d.right_toggle, d.right_because = drones.right_toggle(table_facts)
        d.mine_holds = mine_holds.allowed(table_facts)
    except Exception as exc:
        reason = f"table error: {type(exc).__name__}: {exc}"
        d.chain = d.drone_mode = d.suit = d.toggles = None
        d.right_toggle = d.mine_holds = None
        d.chain_because = d.drone_because = reason
        d.suit_because = d.toggles_because = d.right_because = reason
    why.append(f"Chain {d.chain or 'left as is'} ({d.chain_because})"
               + (f"; legacy would say {legacy_chain}" if legacy_chain != d.chain else ""))
    why.append(f"drone pause mode {d.drone_mode or 'left as is'} ({d.drone_because})"
               + (f"; legacy {legacy_drone}" if legacy_drone != d.drone_mode else ""))
    why.append(f"suit {'+'.join(d.suit) if d.suit else 'unchanged'}"
               f"{' (urgent)' if d.suit_urgent else ''} ({d.suit_because}); mine holds "
               f"{'allowed' if d.mine_holds else 'blocked'}")
    why.append(f"right toggle {d.right_toggle or 'left as is'} ({d.right_because})")

    # Phase 3c: the bomb table is the decision. The floor owner, Chain and
    # drone mode above stay here; the table reads the same beliefs. A table
    # error is journaled and leaves the bomb undecided (the slot keeps what
    # is firing), never raised.
    try:
        # `table_facts`, not `f`: `f` above is the read floor (None on a
        # guess), and rebinding it here read as a floor that is really a
        # `Facts` record (review nit under B8).
        (bomb, why_bomb), table_facts = autofire.judge(
            beliefs, _v(beliefs, "strategy"), now=now, forced=_v(beliefs, "forced"))
        d.bomb, d.bomb_because, d.activity = bomb, why_bomb, table_facts.activity
        d.hand = autofire.hand(table_facts, bomb)
        why.append(f"bomb table: {why_bomb}")
        if d.hand:
            why.append(f"hand: {d.hand['style']} {d.hand['bomb']}")
        if d.hand and d.hand.get("style") == "press" and hunt is False and d.chain != "paused":
            # docs/INVERTED_HOLD.md 6: on an inverted-hold floor the pressed
            # bomb is the only clear; the Chain bomb would clear on its own.
            # Grainbow hunting wins (no hand while hunting); this beats the
            # deferred no-upgrades challenge (coordinator 2026-12-12); the
            # prestige's forced bomb names no hand, so the normal rule stays.
            d.chain = "paused"
            why.append("Chain paused (inverted transmute hold: the hand bomb clears)")
    except Exception as exc:
        d.bomb, d.bomb_because, d.hand = None, f"table error: {type(exc).__name__}: {exc}", None
        why.append(d.bomb_because)
    # Phase 4a: the activity claim runs in shadow on the same beliefs. An
    # error is journaled, never raised, and never changes the arbiter's own
    # decision. `claim_memory` is the shadow run state (contract hold).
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
    return d


# ------------------------------------------------------------------ shadow mode (I/O)

JOURNAL = "decisions.jsonl"
JOURNAL_MAX_BYTES = 5 * 1024 * 1024
JOURNAL_KEEP = 2
_latest = None
_last_claim_memory = None   # the memory last written in the journal (m2 review follow-up 1)
_lock = threading.Lock()
_last_diffs = {}     # stage -> (differences, consecutive checks with exactly these)


_CLAIM_OWNER = {
    "star_park": "star", "star_follow": "star", "hold": "floor_auto",
    "vein_spend": "star", "target_farm": "target", "delve": "contract",
    "rainbow": "grainbow",
}


def legacy_owner(blocked):
    """floor_auto._blocked() text -> owner name.

    Review follow-up 1 (Muse B2): phase 4b's guard names the activity
    (`holding the floor for <activity>`); without this mapping every held tick
    read `floor_auto` and the reverse shadow was blind to the claim."""
    blocked = str(blocked or "")
    if blocked.startswith("holding the floor for "):
        return _CLAIM_OWNER.get(blocked[len("holding the floor for "):].strip(), "floor_auto")
    for prefix, owner in (("floor trip", "smart_craft"), ("automation paused", "paused"),
                          ("staying on a star", "star"), ("holding the contract", "contract"),
                          ("farming floor", "target")):
        if blocked.startswith(prefix):
            return owner
    return "floor_auto"


def _norm(want, applied):
    return applied if want == "early" and applied in EARLY else want


def _agrees(actuated, want, applied):
    """The slot the check ended with against the decision (review follow-up 2,
    F1: `last_trace["autofire"]` is the actuated slot, so this comparison can
    finally fail). "early" stands for the larger resource stock, so any
    resource bomb agrees with it; everything else is compared literally, with
    "early" resolved against the slot the check started from."""
    if want == "early":
        return actuated in EARLY or actuated == _norm("early", applied)
    return _norm(actuated, applied) == _norm(want, applied)


DRONE_SETTLE_S = 5.0   # after a pause-mode switch the observed mode lags (star worker frames)


def compare(decision, trace, blocked, applied, observed_drone=None, now=None):
    """(effect differences, owner-only differences) between the arbiter and
    legacy. Only the fields legacy evaluated in this check are compared.
    `observed_drone`: the pause mode the game showed after the legacy check;
    a mode both sides want but the game does not show is a difference too
    (the switch did not take), except within DRONE_SETTLE_S of a switch
    legacy made (2026-12-05 journal: "shows golden, both want rainbow" right
    after the switch, 3x)."""
    diffs = []
    switched = trace.get("drone_set_ts")
    settling = switched is not None and (time.time() if now is None else now) - switched < DRONE_SETTLE_S
    if "autofire" in trace and not _agrees(trace["autofire"], decision.bomb, applied):
        diffs.append(f"autofire actuated={trace['autofire']} decision={decision.bomb}")
    for key, mine in (("chain", decision.chain), ("drone", decision.drone_mode)):
        if key in trace and trace[key] != mine:
            diffs.append(f"{key} legacy={trace[key]} arbiter={mine}")
    if trace.get("drone") is not None and trace.get("drone") == decision.drone_mode \
            and observed_drone is not None and observed_drone != decision.drone_mode and not settling:
        diffs.append(f"drone state shows {observed_drone}, both want {decision.drone_mode}")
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


STAR_HELD = ("floor Auto off", "contract floor hold", "Deep Delve jump requested",
             "paused after current",
             # The follower's two parked shortcuts (floors._off_park guards
             # them now): the reverse shadow must see a hold, not silence.
             "following star floors", "still the deepest star floor")
STAR_AUTO = ("floor Auto on",)


def compare_star(decision, result):
    """The star_floor step's result against Decision.star_move."""
    result = str(result)
    if result.startswith("moved to floor") and decision.star_move == "blocked":
        return [f"star move legacy='{result}' arbiter=blocked ({decision.floor_owner} owns the floor)"]
    if decision.star_move == "allowed" and result.startswith(STAR_HELD):
        return [f"star move legacy held ('{result}') arbiter=allowed"]
    if decision.star_move == "blocked" and result.startswith(STAR_AUTO):
        return [f"star move legacy='{result}' arbiter=blocked ({decision.floor_owner} owns the floor)"]
    return []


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


def _kind(diff):
    """A difference without its counts, for the repeat check."""
    return diff.split(" (", 1)[0]


def _journal_state(stage, legacy, snap):
    """The run inputs the stage 3 replay needs (design section 9), read from
    the memory manage_autofire already keeps and from the settings. No screen
    reads; anything unreadable is None."""
    out = {"actuated": None, "forced": None, "exp_gain_level": None,
           "exp_gate_open": None, "world2": None, "deepest_floor": None,
           "parked_floor": None, "parked_is_climb_floor": None,
           "settings": {"PRESTIGE_TRANSMUTER": None, "FLOOR_PRIORITY": None,
                        "STAR_CHASE_FROM_FLOOR": None, "TRANSMUTE_HOLD": None,
                        "TRANSMUTE_HOLD_FORCE": None, "TRANSMUTE_HOLD_BANDS": None}}
    try:
        from features import floors
        out["actuated"] = getattr(floors, "_applied", None)
        if stage == "exp_autofire":
            out["forced"] = (legacy or {}).get("forced")
        parked = _v(snap, "parked_floor")
        out["parked_floor"] = parked
        if parked is not None:
            out["parked_is_climb_floor"] = parked == floors.climb_floor()
        floor = (legacy or {}).get("floor") if stage == "exp_autofire" else _v(snap, "floor")
        out["exp_gate_open"] = bool(floors.exp_gate_open(floor))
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
        out["settings"] = {"PRESTIGE_TRANSMUTER": "transmuter" in record.buy.before_prestige,
                           "FLOOR_PRIORITY": record.floor_mode,
                           "STAR_CHASE_FROM_FLOOR": getattr(s, "STAR_CHASE_FROM_FLOOR", None),
                           "TRANSMUTE_HOLD": getattr(s, "TRANSMUTE_HOLD", None),
                           "TRANSMUTE_HOLD_FORCE": getattr(s, "TRANSMUTE_HOLD_FORCE", None),
                           "TRANSMUTE_HOLD_BANDS": getattr(s, "TRANSMUTE_HOLD_BANDS", None)}
    except Exception:
        pass
    return out


def _finish(stage, now, result, legacy, decision, diffs, notes, intents, snap, evaluated, log, mode="shadow"):
    """Journal the check, remember it for the dashboard, log a changed set of
    differences (repeats are counted in the journal, not logged). `mode`
    "cutover": the table's bomb decision was actuated and `legacy` is the
    observation trace of that check (phase 3c); "shadow" is the star stage
    (which also journals the phase 4a activity claim)."""
    global _latest, _last_claim_memory
    from features import beliefs as bl
    key = tuple(_kind(x) for x in diffs)
    prev, count = _last_diffs.get(stage, ((), 0))
    count = count + 1 if key == prev else 1
    _last_diffs[stage] = (key, count)
    record = {"ts": round(now, 1), "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
              "stage": stage, "mode": mode, "legacy_result": str(result), "evaluated": evaluated, "legacy": legacy,
              "decision": decision.to_json(), "differs": diffs, "repeat": count, "notes": notes,
              "intents": [asdict(i) for i in intents], "beliefs": bl.to_json(snap, now),
              "strategy": (snap.get("strategy").value if snap.get("strategy") is not None else None)}
    if isinstance(legacy, dict) and "legacy_bomb" in legacy:
        # Phase 3c: the legacy chain's reverse-shadow answer beside the
        # actuated bomb (tools/strategy_replay.py, tools/arbiter_journal.py).
        record["legacy_bomb"] = legacy["legacy_bomb"]
        record["legacy_because"] = legacy.get("legacy_because") or ""
    record.update(_journal_state(stage, legacy, snap))
    # Phase 4c: the Chain, drone, suit and mine-hold answers, next to the
    # legacy path's (reverse shadow after the cutover).
    record["chain_table"] = getattr(decision, "chain", None)
    record["chain_because"] = getattr(decision, "chain_because", None)
    record["drone_table"] = getattr(decision, "drone_mode", None)
    record["drone_because"] = getattr(decision, "drone_because", None)
    record["suit_table"] = getattr(decision, "suit", None)
    record["suit_urgent"] = getattr(decision, "suit_urgent", None)
    record["suit_because"] = getattr(decision, "suit_because", None)
    # Phase 4d shadow: who was allowed to act and what the shadowed protocol
    # decided, next to the live interim's pair for the bomb in the slot.
    record["suit_actuate"] = (legacy or {}).get("suit_actuate")
    record["suit_status"] = (legacy or {}).get("suit_status")
    record["suit_switch"] = (legacy or {}).get("suit_switch")
    record["suit_interim"] = (legacy or {}).get("suit_interim")
    record["toggles"] = getattr(decision, "toggles", None)
    record["right_table"] = getattr(decision, "right_toggle", None)
    record["right_because"] = getattr(decision, "right_because", None)
    record["mine_holds"] = getattr(decision, "mine_holds", None)
    record["legacy_chain"] = (legacy or {}).get("legacy_chain", (legacy or {}).get("chain"))
    record["legacy_drone"] = (legacy or {}).get("legacy_drone", (legacy or {}).get("drone"))
    record["legacy_suit"] = (legacy or {}).get("legacy_suit")
    # Phase 4a: the winning activity claim next to today's floor owner.
    record["claim"] = getattr(decision, "claim", None)
    record["claims"] = list(getattr(decision, "claims", ()) or ())
    record["claim_error"] = getattr(decision, "claim_error", None)
    # The claim memory the decision was made with (before this tick's
    # remember): the replay needs it to recompute a remembered contract hold.
    # Review follow-up 1 (m2): write it only when it changes; the replay
    # carries the last one forward.
    memory = dict(getattr(decision, "claim_memory", claims_policy.memory()) or {})
    if _last_claim_memory is None or memory != _last_claim_memory:
        record["claim_memory"] = memory
    _last_claim_memory = memory
    blocked = legacy.get("floor_guard") if isinstance(legacy, dict) else None
    record["legacy_owner"] = legacy_owner(blocked) if blocked is not None else None
    record["target_prestige_hold"] = bool(_v(snap, "target_armed"))
    write_journal(record)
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


def shadow_check(pre, step=None, result="", log=None, now=None):
    """After the exp_autofire step: journal the decision manage_autofire
    actuated (mode "cutover"); when the step did not decide (the farm pulse or
    a table error), decide on the beliefs that step saw and journal that
    (mode "shadow"). Never raises, never taps."""
    try:
        from features import beliefs as bl, floor_auto, floors
        now = time.time() if now is None else now
        trace = dict(floors.last_trace)
        actuated = floors.last_decision
        if actuated is not None:
            # Phase 3c: the decision manage_autofire actuated, on the beliefs
            # it used. The trace says what was actuated.
            decision, snap = actuated
            intents = intents_from(snap, now)
            mode = "cutover"
        else:
            snap = bl.snapshot(now, step, memory_from=pre, slot_from_screen=True)
            if "slot" not in trace and pre and "applied" in pre:
                snap["applied"] = pre["applied"]     # no slot read this check: what the check started from
                if "applied_memory" in pre:
                    snap["applied_memory"] = pre["applied_memory"]
            intents = intents_from(snap, now)
            decision = decide(snap, intents, now, claim_memory=claims_policy.memory())
            mode = "shadow"
        try:
            blocked = floor_auto._blocked()
        except Exception:
            blocked = None
        applied = _v(snap, "applied")
        diffs, notes = compare(decision, trace, blocked, applied, _v(snap, "drone_mode"), now=now)
        if mode == "cutover" and trace.get("legacy_bomb") is not None:
            # Phase 3c reverse shadow: the table actuated, the legacy chain
            # answered next to it on the same observations.
            if _norm(trace["legacy_bomb"], applied) != _norm(decision.bomb, applied):
                diffs.append(f"autofire table={decision.bomb} legacy={trace['legacy_bomb']}")
        evaluated = [k for k in ("autofire", "chain", "drone") if k in trace] \
            + (["floor_guard"] if blocked is not None else [])
        legacy = {**trace, "floor_guard": blocked}
        record = _finish("exp_autofire", now, result, legacy, decision, diffs, notes, intents, snap, evaluated, log,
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


def shadow_star(pre, result="", log=None, now=None):
    """After the legacy star_floor step: judge its move on the beliefs the
    step started from (`pre`), journal. Never raises, never taps."""
    try:
        now = time.time() if now is None else now
        intents = intents_from(pre, now)
        decision = decide(pre, intents, now, claim_memory=claims_policy.memory())
        diffs = compare_star(decision, result)
        record = _finish("star_floor", now, result, {"star_result": str(result)}, decision, diffs, [], intents,
                         pre, ["star_move"], log)
        # No `claims_policy.remember` here: the claim memory is the floor
        # actuator's (audit B3). A journal pass remembers nothing, so it can
        # neither store an unapplied claim nor extend one.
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
