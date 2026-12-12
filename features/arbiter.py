# features/arbiter.py - one decision for the contested game resources (SHADOW mode)
"""Experiment (branch exp/arbiter, not deployed): the floor, the auto-fire
slot, the drone pause mode and the Chain toggle are decided today by
if-chains spread over features/floors.py (manage_autofire, manage_star_floor),
features/floor_auto.py (_blocked) and workflow conditions. This module puts
the decision in one pure function:

    decide(beliefs, intents, now) -> Decision

- beliefs: features/beliefs.snapshot() (typed, with source, age, exact flag)
- intents: floor claims (owner, floor, expiry), from intents_from()
- explicit floor priorities: a Smart Craft trip (physically moving), then
  target farming > Grainbow hold > contract hold > star chase > floor Auto
- the bomb rules are the shared pure functions in features/bomb_policy.py
  (the legacy code calls the same ones)
- every branch appends a plain-language line to Decision.because

Owner rule (2026-12-04): decisions on a guess may only fall back to safer
actions. By construction: the floor-dependent rules (Exp tiers, destructive
bombs, Grainbow hunting, Chain, drone pause) see only an exact floor, bomb
counts older than beliefs.COUNT_STALE_S count as unknown, and at the single
exit point an auto-fire change on a guessed floor is accepted only when it
keeps what is applied (target farming excepted: the target's own floor move is
the evidence; Grainbow hunting keeps its off). Owner 2026-12-12: switching off
is no longer accepted on a guess ("continuing with whatever it was doing").

SHADOW mode: shadow_check() (after the exp_autofire step) and shadow_star()
(after the star_floor step) compare the arbiter with what legacy did, append
every check to temp/decisions.jsonl (rotated) and log "[ARBITER] shadow
differs: ..." when the set of differences changes. They never tap.

CUTOVER step 2 (settings.ARBITER_AUTOFIRE "on", default "off"; experiment
branch exp/arbiter-cutover): floors.manage_autofire takes the auto-fire
bomb from decide() on the beliefs its own check observed (floors.
_arbiter_want) and actuates it; Chain, the drone pause mode and the floor
stay legacy. shadow_check then journals legacy's own choice against the
actuated decision (record "mode": "arbiter") and logs "[ARBITER] legacy
would differ: ..." on a changed set of differences. An arbiter error or no
choice falls back to legacy for that check. Rollback: the setting "off".
"""
import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field

from features import bomb_policy as bp
from features.policy import autofire
from features.policy import activities as claims_policy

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
    autofire: object = None           # exp | plenty | transmuter | early | mega | infinity | veinmorph |
                                      # founders | off | pulse | None (change nothing)
    chain: object = None              # running | paused | None (leave)
    drone_mode: object = None         # off | grainbow | rainbow | None (leave)
    floor: object = None              # floor the policy used (None: unknown)
    floor_exact: bool = False
    because: list = field(default_factory=list)
    # Phase 3a, shadow only: the auto-fire table's answer for the same
    # beliefs, journaled next to `actuated`; nothing actuates from it.
    table: object = None              # exp | plenty | ... | off | None
    table_because: object = None      # the table row and guard that decided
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
    d.chain = "running" if chain_deep or hunt else ("paused" if hunt is False and chain_deep is False else None)
    kept = st["chain_always"]   # owner 2026-12-09: no-upgrades challenge
    if kept:
        d.chain = "running"
    why.append(f"Chain {d.chain or 'left as is'}" + (" (upgrade buying off: kept running)" if kept else
                                                      " (deep floor)" if chain_deep else " (hunting)" if hunt else ""))
    d.drone_mode = None if hunt is None else (cfg["grainbow_pause_mode"] if hunt else "off")
    if d.drone_mode == "off" and any(i.owner == "grainbow" for i in live):
        d.drone_mode = None
        why.append("drone pause left on: a paused rainbow floor is being handled")

    saving = (_v(beliefs, "saving", "") or "") if cfg.get("resource_min") is not None else ""
    parked = bool(_v(beliefs, "star_floor_active", False))
    farming = _v(beliefs, "target_floor")
    vein_farm = bool(farming and _v(beliefs, "target_veins", ""))
    delve = bp.delve_next(st["delve"], bool(_v(beliefs, "delve_live", False)),
                          early, ex, ex_range)
    deep_run = bool(_v(beliefs, "world1_done", False)) and not st["prestige_on"]
    want = bp.wanted(f, exp_count, applied, early, tiers=cfg.get("tiers") or bp.EXP_FLOOR_TIERS,
                     resource_bombs=cfg.get("resource_bombs", True), resource_min=cfg.get("resource_min"),
                     saving=saving, delve=lambda: delve, prefer=deep_run or delve, parked=parked,
                     ex=ex, ex_range=ex_range, destruct_floor=df,
                     contract=now < float(_v(beliefs, "floor_hold_until", 0.0) or 0.0),
                     deep_resource=bp.deep_early(cfg.get("mine_holds", False), applied, early,
                                                 cfg.get("mine_holds_bomb_min", 300)),
                     exp_first=st["exp_first"])
    why.append(f"bomb policy: {want} (Exp {exp_count}, early {early}, applied {applied}"
               + (", parked" if parked else "") + (f", {saving}" if saving else "")
               + (", delve" if delve else "") + (", deep run" if deep_run else "") + ")")
    if farming and cfg.get("farm_pulse") and not vein_farm:
        want = "pulse"
        why.append(f"target farms floor {farming}: farm pulse")
    else:
        if farming:
            want = bp.farm_bomb(early, applied, ex, ex_range, ore=bool(_v(beliefs, "target_ore", False)))
            why.append(f"target farms floor {farming}: {want} on auto-fire")
        if hunt and not farming and bp.star_exp(parked, f, exp_count, applied, cfg.get("star_exp_min_floor", 0),
                                                ex, ex_range):
            want = "exp"
            why.append(f"hunting on star floor {f}: Exp in excess on auto-fire "
                       f"(from floor {cfg.get('star_exp_min_floor')}, {exp_count} charges)")
        elif hunt and not farming:
            want = bp.hunt_bomb(early, applied, ex, ex_range)
            why.append(f"hunting: auto-fire {want} (only the Transmuter, in excess)")
        elif hunt is None and not farming and applied in ("off", "transmuter") and grainbow_on:
            want = applied
            why.append(f"hunting unknown: keep {applied}")
    # Owner 2026-12-06: the Veinmorpher on auto-fire while it qualifies (floors
    # with veins up to STAR_MAX_FLOOR; in excess, or inside the star preference),
    # ahead of the other bombs and Grainbow hunting (accepted: it interferes a
    # little); target farming keeps its bomb.
    vein = bp.veinmorph(f, vein_count, applied, cfg.get("star_max_floor"), cfg.get("star_prefer"), ex, ex_range,
                        min_floor=cfg.get("veinmorph_min_floor", 0)) \
        if not farming else False
    # Owner 2026-12-11: Exp ahead of the Veinmorpher only in prestige runs (auto_prestige on);
    # otherwise the Veinmorpher has priority ("never wasted").
    if vein and st["prestige_on"] \
            and bp.exp_over_vein(exp_count, vein_count, applied, ex, ex_range):
        want = "exp"
        why.append(f"Exp Bomb ahead of the Veinmorpher: Exp {exp_count} in excess, Veinmorpher {vein_count}")
    elif vein:
        want = "veinmorph"
        pref = cfg.get("star_prefer")
        why.append(f"Veinmorpher on auto-fire: floor {f}, {vein_count} charges "
                   + (f"(excess {ex})" if vein_count is not None and vein_count >= ex - ex_range
                      and (applied == "veinmorph" or vein_count >= ex)
                      else f"(star preference {bp.prefer_text(pref)})" if pref else ""))
    elif vein is None and applied == "veinmorph":
        want = applied
        why.append("Veinmorpher kept: floor not read")
    if vein_farm:
        # Owner 2026-12-07: a target farming its veins fires the Veinmorpher
        # whenever it has the standard buffer.
        vf = bp.vein_farm(vein_count, applied, ex_range)
        if vf or (vf is None and applied == "veinmorph"):
            want = "veinmorph"
            why.append(f"target farms {_v(beliefs, 'target_veins')} veins on floor {farming}: Veinmorpher "
                       + (f"({vein_count} charges)" if vf else "kept (count not read)"))
    want, held = bp.contract_hold(want, hold=now < float(_v(beliefs, "floor_hold_until", 0.0) or 0.0),
                                  delve=delve, farming=farming, parked=parked)
    if held:
        why.append(f"contract floor hold with Deep Delve: the resource bomb keeps the slot "
                   f"(early {early})")
    if exact and not farming and not hunt and not st["prestige_on"]:
        cap = cfg.get("star_max_floor")
        vein_ok = cap is None or f <= cap
        # In a contract hold only the resource bombs compete (owner 2026-12-11, review c).
        pick, reason = bp.deep_pick(want, counts=dict(early) if held else
                                    {"exp": exp_count, "veinmorph": vein_count, **early},
                                    applied=applied, vein_ok=vein_ok,
                                    vein_avail_ok=vein_ok and f >= cfg.get("veinmorph_min_floor", 0),
                                    deep=f >= df, ex=ex, ex_range=ex_range,
                                    order=bp.deep_value(cfg.get("deep_resource_bombs"),
                                                        exp=f >= cfg.get("exp_min_floor", 0)))
        if reason:
            want = pick
            why.append(f"deep run: {reason}")
    if want == "destruct":
        want = bp.pick_destruct(applied, destruct, cfg["destruct_min"])
        if want == applied and applied in DESTRUCT:
            best = max(DESTRUCT, key=lambda n: destruct[n] if destruct[n] is not None else -1)
            why.append(f"destructive bomb: keep {want} while >= {cfg['destruct_min']} charges"
                       + (f", no needless switch to {best}" if best != want and destruct[best] is not None else "")
                       + f" (charges {destruct})")
        else:
            why.append(f"destructive bomb: {want} (charges {destruct})")
    # Owner 2026-12-12: "when uncertain ... continuing with whatever it was doing":
    # "off" is refused on a guessed floor too (was let through as the safer action).
    disabled = want == "off" and applied in EARLY and not cfg.get("resource_bombs", True)   # a setting, not a guess
    if not exact and not farming and hunt is not True and not disabled and want is not None \
            and not _same_slot(want, applied):
        keep = applied if applied not in (None, "pulse") else None
        why.append(f"owner rule: {want} on a guessed floor refused, keep {keep or 'as is'}")
        want = keep
    # Owner 2026-12-11: the 3x Experience buff puts the Exp Bomb on auto-fire over
    # every other choice (not a farming target, Grainbow hunting, or a destructive
    # floor outside prestige runs unless Exp is in excess). After the guessed-floor
    # rule: the Exp Bomb is not destructive and the buff needs no floor tier.
    if _v(beliefs, "exp_buff", False) and cfg.get("exp_buff_autofire", True):
        pick, reason = bp.exp_buff_fire(want, active=True, exp_count=exp_count, applied=applied, ex=ex,
                                        ex_range=ex_range, farming=farming, hunting=hunt, floor=f,
                                        destruct_floor=df, prestige=st["prestige_on"],
                                        vein_count=vein_count, min_floor=st.get("exp_min_floor", 0))
        if reason:
            want = pick
            why.append(reason)
        else:
            why.append(f"3x Experience buff on: auto-fire {want} kept"
                       + (" (target farms its floor)" if farming else " (Grainbow hunting)" if hunt is not False
                          else " (Exp Bomb already)" if want == "exp"
                          else " (Veinmorpher in excess)" if want == "veinmorph" else ""))
    # A preset floor minimum (platinize) is the owner's rule, not the user's
    # EXP_MIN_FLOOR: it replaces an Exp pick below the floor, and on an unknown
    # floor too (the preset never wants Exp there).
    preset_min = max(int(st.get("exp_min_floor", 0) or 0), int(cfg.get("exp_min_floor", 0) or 0))
    if preset_min:
        want, reason = bp.exp_floor_block(want, floor, preset_min, vein=bool(vein),
                                          early_ok=bool(cfg.get("resource_bombs", True)),
                                          unknown_blocks=True,
                                          resource=bp.resource_fallback(
                                              cfg.get("deep_resource_bombs", "")))
        if reason:
            why.append(reason)
    d.autofire = want
    # Phase 3a: the bomb table runs in shadow on the same beliefs. An error
    # is journaled, never raised, and never changes `autofire`.
    try:
        d.table, d.table_because = autofire.table(
            beliefs, _v(beliefs, "strategy"), now=now, forced=_v(beliefs, "forced"))
    except Exception as exc:
        d.table, d.table_because = None, f"table error: {type(exc).__name__}: {exc}"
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
    if "autofire" in trace and _norm(trace["autofire"], applied) != _norm(decision.autofire, applied):
        diffs.append(f"autofire legacy={trace['autofire']} arbiter={decision.autofire}")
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


# Review follow-up 1 (Muse M3): the actuator's vocabulary after 86e7e14.
# `floor Auto off` is a hold, `floor Auto on` hands the floor to Auto, the
# contract strings are the delve claim's hold/jump, and paused is a pause.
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
                        "TRANSMUTE_HOLD_FORCE": None}}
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
                           "TRANSMUTE_HOLD_FORCE": getattr(s, "TRANSMUTE_HOLD_FORCE", None)}
    except Exception:
        pass
    return out


def _finish(stage, now, result, legacy, decision, diffs, notes, intents, snap, evaluated, log, mode="shadow"):
    """Journal the check, remember it for the dashboard, log a changed set of
    differences (repeats are counted in the journal, not logged). `mode`
    "arbiter": the arbiter's auto-fire choice was actuated (settings
    ARBITER_AUTOFIRE on) and legacy is the reverse shadow."""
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
    record.update(_journal_state(stage, legacy, snap))
    # Phase 3a: the table's shadow answer next to the actuated bomb.
    record["table"] = getattr(decision, "table", None)
    record["table_because"] = getattr(decision, "table_because", None)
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
    with _lock:
        _latest = (record, snap)
    if log and key != prev:
        who = "legacy would differ" if mode == "arbiter" else "shadow differs"
        if diffs:
            log(f"[ARBITER] {who} ({stage}): " + "; ".join(diffs)
                + " | " + " / ".join(decision.because[-3:]))
        else:
            log(f"[ARBITER] {'legacy agrees' if mode == 'arbiter' else 'shadow agrees'} again ({stage}) "
                f"after {_last_diffs_prev_note(prev)}")
    return record


def _last_diffs_prev_note(prev):
    return "; ".join(prev) if prev else "nothing"


def shadow_check(pre, step=None, result="", log=None, now=None):
    """After the legacy exp_autofire step: decide on the beliefs that step saw
    (bomb counts and the auto-fire slot it read before acting, hysteresis
    memory from `pre`, the snapshot taken before it), compare, journal.
    Never raises, never taps."""
    try:
        from features import beliefs as bl, floor_auto, floors
        now = time.time() if now is None else now
        trace = dict(floors.last_trace)
        actuated = floors.last_decision if "legacy_autofire" in trace else None
        if actuated is not None:
            # ARBITER_AUTOFIRE on: the decision manage_autofire actuated, on the
            # beliefs it used; legacy's own choice is the reverse shadow.
            decision, snap = actuated
            intents = intents_from(snap, now)
            trace["autofire"] = trace["legacy_autofire"]
            mode = "arbiter"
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
        evaluated = [k for k in ("autofire", "chain", "drone") if k in trace] \
            + (["floor_guard"] if blocked is not None else [])
        legacy = {**trace, "floor_guard": blocked}
        record = _finish("exp_autofire", now, result, legacy, decision, diffs, notes, intents, snap, evaluated, log,
                         mode)
        claims_policy.remember(decision.claim, now)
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
        claims_policy.remember(decision.claim, now)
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
