# features/policy/legacy_autofire.py - the legacy auto-fire chain, in reverse shadow
"""The auto-fire decision the bot made before phase 3c, kept as a pure
reverse shadow.

Phase 3c lets the bomb table (features/policy/autofire.py) actuate. The
legacy chain that decided the slot until then is **not** deleted yet: it runs
next to the table on the same observations, `floors.manage_autofire` journals
its answer as `legacy_bomb` / `legacy_because` beside the actuated bomb, and
`tools/strategy_replay.py` and `tools/arbiter_journal.py` report the
differences from live journals. Deleting it waits for one prestige run's
journal (the plan's 3c exit criteria; no prestige is induced, owner decision
2026-12-12).

This module is restored from `865e445` (`features/floors.py`'s
`wanted_bomb`, `star_park_bomb`, `early_swap`, `econ_override`,
`transmute_force_here` and the overrides around them), with the same rules in
the same order. It is pure: every input arrives in `Obs`, read by the caller
that already has the frame and the module state. No taps, no logging, no
state mutation (the same peek discipline as the phase 3a shadow), and it
never raises for missing data: an unknown input gives the bomb the legacy
chain gave for an unknown input.

`decide(obs)` returns `(bomb, reasons)`. `bomb` is what the legacy chain
would have actuated (a bomb name, `"early"`, `"off"`, `"destruct"` or
`"pulse"`); `reasons` are the override lines it would have traced, in the
order it made them (the journal keeps them as `legacy_because`).
"""
from dataclasses import dataclass, field

from features import bomb_policy as bp

EARLY = ("plenty", "transmuter")


@dataclass(frozen=True)
class Obs:
    """Everything the legacy chain read, as plain values."""

    # the check
    floor: object = None           # the floor it decided on (None: guessed)
    exact: object = None           # the exact floor reading, or None
    exp: object = None             # Exp charges read this check
    exp_mem: object = None         # _last_exp_count: this check's read, else the last
    applied: object = None         # the bomb the slot showed
    early: dict = field(default_factory=dict)      # Plenty / Transmuter charges
    vein: object = None            # Veinmorpher charges
    destruct: dict = field(default_factory=dict)   # Mega / Infinity charges
    # the run
    parked: bool = False           # state.star_floor_active
    parked_floor: object = None
    parked_final: bool = False
    world1_done: bool = False
    world2: bool = False
    farming: object = None         # state.target_floor
    vein_farm: bool = False
    target_ore: bool = False
    hunting: object = None         # True / False / None (floor guessed)
    saving: str = ""
    held: bool = False             # a contract floor hold runs (state.floor_hold_until)
    delve: bool = False            # Deep Delve live (the latch, peeked)
    ex: int = 1050                 # BOMB_EXCESS
    ex_range: int = 100            # BOMB_EXCESS_RANGE
    stocks_start: int = 0          # BOMB_EXCESS_START (the transmute hold's start)
    hold_running: bool = False     # the previous decision carried a hold hand
    # the settings
    tiers: tuple = ()
    resource_bombs: bool = True
    resource_min: object = None
    gate: bool = True              # floors.exp_gate_open(floor, record)
    exp_buff: bool = False         # the 3x Experience buff is on and auto-fires
    star_cap: object = None        # STAR_MAX_FLOOR
    prefer: object = None          # the star tracking preference
    min_floor: int = 0             # VEINMORPH_MIN_FLOOR
    destruct_floor: int = 60
    destruct_min: int = 50
    hold_floor: object = None      # DEEP_HOLD_FLOOR
    climb_floor: int = 48          # STAR_CHASE_FROM_FLOOR
    star_exp_min_floor: int = 25
    mine_holds: bool = False
    mine_holds_min: int = 300
    hold_on: bool = False          # the hold's swap applies here (floors.transmute_hold_here)
    hold_mode: str = "pulse"       # the floor's band mode when hold_on (floors.transmute_hold_mode)
    hold_hand: str = "plenty"      # TRANSMUTE_HOLD_HAND_BOMB (inverted: auto | plenty | veinmorph)
    hold_force: bool = False       # TRANSMUTE_HOLD_FORCE == hold_floor
    exp_min_floor: int = 0         # EXP_MIN_FLOOR (owner 2026-12-12, live 68ce27a)
    deep_choice: str = "transmuter+plenty"   # DEEP_RESOURCE_BOMBS (live 5bd9c50)
    plenty_first: bool = False     # PLENTY_FIRST on and the strategy's order ranks Plenty (owner 2026-12-13)
    guess: object = None           # the guessed floor when `exact` is None (floors.current_floor)
    farm_pulse: bool = False       # BOMB_FARM_PULSE
    # the strategy this check ran on
    strategy: object = None


def actuated(obs, bomb):
    """The bomb the legacy actuation would have put in the slot for `bomb`.

    The chain answers categories where the live code read the frame:
    "early" (a resource bomb, the panel chose which), "destruct" (Mega or
    Infinity with more charges) and "pulse" (the farm pulse, not a slot bomb).
    The journal compares bombs, so `floors.legacy_bomb` records this answer:
    "early" becomes the resource stock the actuation would have kept (the
    applied one, else the larger), "destruct" is already resolved by
    `decide`, and anything else is itself."""
    if bomb != "early":
        return bomb
    # "early": the actuation read the panel and took the larger stock.
    return _larger_early(obs) or obs.applied


def _exp_floor_early_ok(obs):
    """live `floors.exp_floor_early_ok(None, ...)` (`0d58b78`, live `dbcab11`):
    the Exp floor block only falls back to a resource bomb where the resource
    rule itself would fire one - not while a target saves, not below the
    charge threshold (`resource_min`). Parking is deliberately not passed:
    live passes `parked=None`, because on a star floor the deep pick fires
    resource bombs."""
    if not obs.resource_bombs:
        return False
    return bp.resource_rest(None, True, obs.resource_min, obs.saving,
                            lambda: obs.delve, obs.early, obs.applied,
                            obs.ex, obs.ex_range) == "early"


def _larger_early(obs):
    known = {name: count for name, count in (obs.early or {}).items() if count is not None}
    if not known:
        return None
    return max(known, key=lambda name: known[name])


def _prestige(obs):
    """The strategy prestiges (prestige.rule is not never)."""
    rule = (getattr(getattr(obs.strategy, "prestige", None), "rule", "never") or "never")
    return rule != "never"


def _exp_first(obs):
    return bool(getattr(getattr(getattr(obs.strategy, "bombs", None), "exp", None), "first", False))


def _deep_run(obs):
    return bool(obs.world1_done) and not _prestige(obs)


def _hold_ready(obs):
    """The legacy `wanted_bomb`'s `prefer_resources`: a deep run or Deep Delve
    live."""
    return _deep_run(obs) or obs.delve


def _veinmorph_wanted(obs):
    """floors.veinmorph_wanted: the Veinmorpher qualifies on this floor."""
    return bp.veinmorph(obs.floor, obs.vein, obs.applied, obs.star_cap, obs.prefer,
                        obs.ex, obs.ex_range, min_floor=obs.min_floor)


def _wanted(obs):
    """floors.wanted_bomb: the first row, the Exp tiers and the resource rest."""
    return bp.wanted(obs.floor, obs.exp_mem, obs.applied, obs.early,
                     tiers=obs.tiers, resource_bombs=obs.resource_bombs,
                     resource_min=obs.resource_min, saving=obs.saving,
                     delve=lambda: obs.delve, prefer=_hold_ready(obs), parked=obs.parked,
                     ex=obs.ex, ex_range=obs.ex_range, destruct_floor=obs.destruct_floor,
                     contract=obs.held,
                     deep_resource=bp.deep_early(obs.mine_holds, obs.applied, obs.early,
                                                 obs.mine_holds_min),
                     exp_first=_exp_first(obs))


def _deep_value(obs, floor):
    """floors.deep_value(floor) as live `5bd9c50` has it: the deep order for
    the DEEP_RESOURCE_BOMBS choice, with no Exp Bomb in it below
    EXP_MIN_FLOOR (a floor None, i.e. unknown, keeps it)."""
    exp = floor is None or int(floor) >= int(obs.exp_min_floor or 0)
    return bp.deep_value(obs.deep_choice, exp=exp, plenty_first=_plenty_first_ok(obs))


def _plenty_first_ok(obs):
    """PLENTY_FIRST applies and Plenty is eligible at all (resource bombs on,
    and an armed target no longer banks the charges, as
    autofire._resource_eligible): `deep_pick` checks no resource eligibility,
    so the reorder alone would pick a Plenty the table rejects (CodeRabbit,
    PR #35)."""
    return (bool(obs.plenty_first) and not _prestige(obs) and obs.resource_bombs
            and not bp.target_banks_charges(str(obs.saving or "")))   # the table's _resource_eligible rule


def _plenty_wins(obs):
    """PLENTY_FIRST on a deep run: Plenty can fire, so the Veinmorpher's star
    preference gives way (the table's `autofire._plenty_first`)."""
    # the table's resource eligibility, as far as the shadow observes it
    # (review P3s, PR #35): resource bombs on and an exact floor (the target
    # reservation is gone, owner 2026-12-27)
    if not _plenty_first_ok(obs) or not obs.exact:
        return False
    plenty = obs.early.get("plenty")
    if plenty is None:
        return obs.applied == "plenty"       # an unread count keeps the applied bomb, like the table
    return bp.deep_category(plenty, obs.applied == "plenty", obs.ex, obs.ex_range) in ("excess", "available")


def _star_park_bomb(obs, want):
    """floors.star_park_bomb (owner 2026-12-09, 2026-12-11)."""
    if not obs.parked or obs.farming or obs.parked_floor is None or obs.parked_floor == obs.climb_floor:
        return want
    if obs.parked_final and obs.parked_floor == obs.hold_floor and not _prestige(obs):
        return want     # the deep hold floor is not a star floor
    if not _prestige(obs):
        pick, reason = bp.deep_pick(want,
                                    counts={"exp": obs.exp_mem, "veinmorph": obs.vein, **obs.early},
                                    applied=obs.applied, vein_ok=True, vein_avail_ok=True, deep=False,
                                    ex=obs.ex, ex_range=obs.ex_range,
                                    order=_deep_value(obs, obs.parked_floor))
        if reason:
            return pick
    if obs.vein is None or obs.vein > 0:
        return "veinmorph"
    return "off" if want == "exp" else want


def _early_swap(obs, want):
    """floors.early_swap (owner 2026-12-09 20:15)."""
    if want not in ("off", "early") or obs.applied not in EARLY or obs.parked or obs.saving \
            or obs.farming or not obs.resource_bombs or obs.resource_min is None:
        return want
    start = obs.ex if obs.resource_min == bp.EXCESS else int(obs.resource_min)
    mine = obs.early.get(obs.applied)
    other = next(b for b in EARLY if b != obs.applied)
    theirs = obs.early.get(other)
    if mine is not None and mine < start - obs.ex_range and theirs is not None and theirs >= start:
        return other
    return want


def _econ_override(obs, want, vein):
    """floors.econ_override (owner 2026-12-09): the Exp Gain hold and the
    prestige Transmuter. The legacy build logged the hold every ten minutes;
    here the line is a reason, the caller decides what to log."""
    if obs.farming:
        return want, None
    reason = None
    if want == "exp" and not obs.gate:
        want = "veinmorph" if vein else ("early" if obs.resource_bombs else "off")
        reason = f"Exp Bomb held until Exp Gain (gate closed) -> {want}"
    transmuter_early = (obs.strategy is not None
                        and "transmuter" in getattr(getattr(obs.strategy, "buy", None),
                                                    "before_prestige", ())
                        and obs.early.get("transmuter") != 0)
    if transmuter_early and not obs.world2 and want in ("early", "off"):
        want = "transmuter"
    if obs.resource_bombs and obs.world2 and not obs.gate \
            and want in ("early", "off", "transmuter") and (obs.early.get("plenty") or 0) >= 300:
        # PLENTY_HELD_MIN, owner 2026-12-09 20:35
        want = "plenty"
    return want, reason


def _star_exp(obs, applied):
    """floors.star_exp as the live code has it: `bomb_policy.star_exp` plus the
    owner's EXP_MIN_FLOOR gate (2026-12-12, live `68ce27a`), which the live
    wrapper applies on the exact floor it knows."""
    if obs.exp_min_floor and obs.exact is not None and int(obs.exact) < int(obs.exp_min_floor):
        return False
    return bp.star_exp(obs.parked, obs.floor, obs.exp, applied, obs.star_exp_min_floor,
                       obs.ex, obs.ex_range)


def _transmute_force_here(obs):
    """floors.transmute_force_here: the FORCE trial's hold on the hold floor."""
    if not obs.hold_force or obs.hold_floor is None or obs.exact is None or obs.farming \
            or _prestige(obs):
        return False
    if int(obs.exact) != obs.hold_floor:
        return False
    holding = obs.parked_final and obs.parked_floor == obs.hold_floor
    return not (obs.parked and not holding)


def decide(obs):
    """(bomb, reasons) of the legacy chain for these observations."""
    if obs.strategy is None:
        return None, ["no strategy record"]
    reasons = []
    want = _wanted(obs)
    if obs.farming and obs.farm_pulse and not obs.vein_farm:
        return "pulse", reasons
    applied = None if (obs.farming and obs.applied == "pulse") else obs.applied
    if obs.farming:
        want = bp.farm_bomb(obs.early, applied, obs.ex, obs.ex_range, ore=obs.target_ore)
    hunting = obs.hunting
    if hunting and not obs.farming and obs.exact and _star_exp(obs, applied):
        want = "exp"
    elif hunting and not obs.farming:
        want = bp.hunt_bomb(obs.early, applied, obs.ex, obs.ex_range)
    elif hunting is None and not obs.farming and applied in ("off", "transmuter") \
            and "rainbow" in getattr(obs.strategy, "activities", ()):
        want = applied
    vein = _veinmorph_wanted(obs) if not obs.farming else False
    if vein and _exp_first(obs) and bp.exp_over_vein(obs.exp, obs.vein, applied, obs.ex, obs.ex_range):
        want = "exp"
    elif vein and not _plenty_wins(obs):
        want = "veinmorph"
    elif vein is None and applied == "veinmorph" and not obs.farming:
        want = applied
    if obs.vein_farm:
        vf = bp.vein_farm(obs.vein, applied, obs.ex_range)
        if vf or (vf is None and applied == "veinmorph"):
            want = "veinmorph"
    if want == "destruct":
        want = bp.pick_destruct(applied, obs.destruct, obs.destruct_min)
    disabled = want == "off" and applied in EARLY and not obs.resource_bombs
    if not obs.exact and not obs.farming and hunting is not True and not disabled \
            and want is not None and want != applied \
            and not (want == "early" and applied in EARLY):
        # Owner 2026-12-12: on a guessed floor continue what the slot does.
        want = applied if applied not in (None, "pulse") else None
    want = _early_swap(obs, want)
    want, reason = _econ_override(obs, want, vein)
    if reason:
        reasons.append(reason)
    want, exp_rules = bp.exp_after_gain(want, parked=obs.parked, farming=obs.farming,
                                        gain_ready=_exp_first(obs) and obs.gate,
                                        exp_count=obs.exp_mem, applied=applied,
                                        ex_range=obs.ex_range)
    if not exp_rules:
        want = _star_park_bomb(obs, want)
    elif getattr(getattr(getattr(obs.strategy, "bombs", None), "exp", None), "rule", "") == "tiers_happybot" \
            and not hunting and want in (None, "off", "early", "plenty", "transmuter", "veinmorph"):
        want = "exp"
    want, held = bp.contract_hold(want, hold=obs.held, delve=obs.delve, farming=obs.farming,
                                  parked=obs.parked)
    if obs.exact and not obs.farming and not hunting and not _prestige(obs):
        cap = obs.star_cap
        vein_ok = cap is None or int(obs.exact) <= cap
        pick, why = bp.deep_pick(want,
                                 counts=dict(obs.early) if held else
                                 {"exp": obs.exp_mem, "veinmorph": obs.vein, **obs.early},
                                 applied=applied, vein_ok=vein_ok,
                                 vein_avail_ok=vein_ok and int(obs.exact) >= int(obs.min_floor or 0),
                                 deep=int(obs.exact) >= obs.destruct_floor,
                                 ex=obs.ex, ex_range=obs.ex_range,
                                 order=_deep_value(obs, obs.exact))
        if why:
            want = pick
            reasons.append(why)
    hold_force = _transmute_force_here(obs)
    want, why = bp.transmute_hold_pick(want, obs.early, on=obs.hold_on, hunting=hunting is not False,
                                       exact=bool(obs.exact), applied=applied, force=hold_force,
                                       mode=obs.hold_mode, vein=obs.vein, hand_bomb=obs.hold_hand,
                                       start=obs.stocks_start, running=obs.hold_running)
    if why:
        reasons.append(why)
    if obs.exp_buff:
        pick, why = bp.exp_buff_fire(want, active=True, exp_count=obs.exp_mem, applied=applied,
                                     ex=obs.ex, ex_range=obs.ex_range, farming=obs.farming,
                                     hunting=hunting, floor=int(obs.exact) if obs.exact else None,
                                     destruct_floor=obs.destruct_floor, prestige=_exp_first(obs))
        if why:
            reasons.append(why)
            want = pick
    # Owner 2026-12-12 (live 68ce27a, fix 2988c5c): no Exp Bomb below
    # EXP_MIN_FLOOR, after every rule that can pick it and before the caller's
    # forced bomb. Live passes `exact or guess`, the same floor the table's
    # guard 7 uses (`facts.floor`), so a guessed floor counts on both sides;
    # the substitute is Plenty alone under DEEP_RESOURCE_BOMBS `plenty`
    # (live `5bd9c50`).
    want, why = bp.exp_floor_block(want, obs.exact or obs.guess, obs.exp_min_floor,
                                   vein=bool(vein) and not _plenty_wins(obs),
                                   early_ok=_exp_floor_early_ok(obs),
                                   resource=bp.resource_fallback(obs.deep_choice))
    if why:
        reasons.append(why)
    return want, reasons
