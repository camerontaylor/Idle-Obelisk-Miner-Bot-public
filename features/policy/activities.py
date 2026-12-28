# features/policy/activities.py - who owns the miner (design section 6)
"""The eight activities of docs/ARCHITECTURE_PROPOSAL.md section 6, highest
priority first, each a pure function `(beliefs, params) -> Claim | None`.
Since phase 4b the winning claim actuates: `workflows._step_star_floor` hands
it to `features/actuators/floor.py`, and `arbiter.decide` journals it.

The priority is fixed for every strategy (the owner accepted one order); a
strategy chooses which activities exist and their parameters, not their rank:

    1 prestige      the prestige sequence runs              hold
    2 star_park     a star buff shows                       deepest star floor
    3 target_farm   a target is armed and its floor is known the farm floor
    4 vein_spend    the Veinmorpher is in excess and this floor has no veins
                                                            a floor with veins
    5 star_follow   a star floor exists, no buff needed     deepest star floor
    6 delve         resource bombs in excess, Veinmorpher not
                                                            the contract floor
    7 hold          the climb / deep hold floor             that floor
    8 climb         always                                  free

Owner decisions encoded here:

- 2026-12-11 (design 6): `vein_spend` moves the miner only when the
  Veinmorpher cannot be spent where it already is (no detour), and an excess
  Veinmorpher pre-empts the next contract hold (c). In `delve_stars` a
  targeted upgrade yields its farm floor to the excess Veinmorpher
  (features/targets.py `target_yield`), so the target claim is absent and the
  spend claim fires.
- 2026-12-12 (owner): the pre-emption is not a `delve_stars` rule. Whenever
  the Veinmorpher is in excess (latched until below the hysteresis floor) and
  the preset has both activities, `vein_spend` comes before `delve`: no
  contract hold starts, in every floor mode. `delve` therefore refuses on
  `vein_excess` even when no spend floor is known. Live code differs in
  `contracts` mode (see the phase 4a shadow differences).
- 2026-12-12 (owner, live 09:17): in every floor mode a star buff outranks
  target farming. The target yields its farm floor while the buff runs
  (`floors.target_yield`) and re-arms afterwards; the claim table puts
  `star_park` above `target_farm` for that reason. The target's prestige
  hold is *not* the claim: it depends on "armed and unfinished" (recorded in
  the journal as `target_prestige_hold`), so a yielded target still blocks a
  prestige.
- 2026-12-12 (review #8): with no star floor in the last panel list but a
  remembered park, `star_park` holds on the exact park and returns to it
  otherwise; `star_follow` holds on the exact park and releases to Auto
  otherwise. A running buff is worth returning for, while a follower with no
  known target must not keep Auto off for a stale park.
- 2026-12-12 (owner, C1): contract holds are short (45 s), so an active
  `delve` hold runs out before a waiting higher claim; it is not cut. While a
  `target_farm`, `star_park` or `vein_spend` claim waits, `delve` does not
  start the NEXT hold. `claims` promotes only the active hold (below
  `prestige`); the normal order returns when it expires.
- 2026-12-12 (`delve_stars`, commits df09028 and 305fa2a): while the
  Veinmorpher is in excess the miner follows star floors; otherwise Deep
  Delve owns the floor while the resource bombs are in excess; otherwise
  star chasing. `star_follow` is quiet while `delve` is live, and
  `vein_spend` is quiet when the current or held floor already lets the
  Veinmorpher fire.
- DEEP_HOLD_FLOOR is 0 (off) again (owner, 2026-12-12); `hold` claims the
  climb floor only in a prestiging run. A nonzero deep hold floor claims in
  a never-prestige run (the plan's phase 4 note).

Pure: every function reads only the beliefs and `Params`. Nothing here reads
settings, taps, or writes a module global. The one mutable thing is the claim
memory (`app_state.policy_claims`), which `remember()` updates once per tick
after a claim was actually applied (the floor actuator is the only writer);
`claims` reads it through `Params.memory`, so it is a live input.
"""
from dataclasses import dataclass, field

import config.app_state as state
from features import bomb_policy as bp
from features.policy import facts

HOLD = "hold"          # Claim.floor: stay where the miner is
FREE = "free"          # Claim.floor: floor Auto descends
DEFAULT_DELVE_HOLD_S = 45.0   # the Deep Delve hold (claims_delve hold_floor_s) before phase 4b
# The claim memory's key in config.app_state. Since phase 4b it is live state:
# the floor actuator writes a claim it applied, and `claims` reads it through
# `Params.memory` (audit B3). It is a plain dict so a restart starts empty.
MEMORY_KEY = "policy_claims"


@dataclass(frozen=True)
class Claim:
    """What the winning activity wants the floor to be."""
    activity: str
    floor: object = FREE           # a floor number, HOLD or FREE
    expires: object = None         # unix time, or None: until the trigger ends
    why: str = ""
    # `star_park` is both the priority label for a star buff and the actual
    # buff park in modes that park. In `stars`/`platinize` it is only the
    # priority label (the step follows, buff or not), so the actuator must not
    # publish the legacy `_buff_parked` view for it. None keeps old journal
    # records (and hand-written test claims) reading as a park.
    buff_park: object = None
    # The hold length this claim asked for (Plan.delve_hold_s), so the actuator
    # holds for exactly the time the claim's expiry promised (audit B8). None on
    # old journal records and hand-written claims: the actuator's default.
    hold_s: object = None
    # The move is only worth making while the star buff runs (a maxed star that
    # `star_follow` takes for the buff); the actuator checks it before the tap,
    # as it does for every `star_park` (owner 2026-12-27, option 1).
    needs_buff: bool = False

    def to_json(self):
        return {"activity": self.activity, "floor": self.floor,
                "expires": self.expires, "why": self.why,
                "buff_park": self.buff_park, "hold_s": self.hold_s,
                "needs_buff": self.needs_buff}


@dataclass(frozen=True)
class Params:
    """The strategy and configuration an activity reads, built once per tick."""
    activities: frozenset = frozenset()
    floor_mode: str = "contracts"
    prestige_rule: str = "never"
    prestige_running: bool = False
    now: float = 0.0
    climb_floor: int = 0
    deep_hold_floor: int = 0
    star_max_floor: object = None      # int or None
    # floors.star_prefer(...)[0]: None, one floor range, or several (the live
    # STAR_PREFER_ZONE may name a zone, several ("valley+stone"), or deepest).
    star_zone: object = None
    # floors.vein_prefer(): where the Veinmorpher fires below its excess
    # (the star zone, or every floor in happybot mode).
    vein_prefer: object = None
    star_floors: tuple = ()            # the last star floors read on the panel
    veinmorph_min_floor: int = 0
    excess: int = 1050
    excess_range: int = 100
    vein_excess: object = None         # None: derive from the stock
    vein_yield: bool = False
    delve_live: bool = False
    delve_hold_s: float = DEFAULT_DELVE_HOLD_S
    star_chase_maxed: bool = False     # settings STAR_CHASE_MAXED
    memory: dict = field(default_factory=dict)
    plenty_ranked: bool = False        # the strategy's bomb order has a Plenty entry (PLENTY_FIRST)


def _v(beliefs, key, default=None):
    b = beliefs.get(key)
    return default if b is None or b.value is None else b.value


def _fresh(beliefs, key):
    b = beliefs.get(key)
    return b.value if b is not None and b.exact else None


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _exact_floor(beliefs):
    b = beliefs.get("floor")
    if b is None or not b.exact or b.value is None:
        return None
    return _int(b.value, 0) or None


def _parked_floor(beliefs):
    value = _v(beliefs, "parked_floor")
    return _int(value, 0) or None


def _star_active(beliefs):
    return bool(_v(beliefs, "star_floor_active", False))


def _park_maxed(beliefs):
    """The parked floor's last read sign is at its level cap (owner
    2026-12-18: maxed stars waste star time); never keep a park there."""
    try:
        from features import floors
        return floors.sign_maxed(_parked_floor(beliefs))
    except Exception:
        return False


def _on_park(beliefs):
    """The read (exact) floor still matches the remembered star floor.

    The old star step's `_off_park()` guard (saturn 01995ed): an external
    move can leave the miner elsewhere while the parked flag still names the
    star floor. A guessed or unknown floor cannot disprove the park."""
    parked = _parked_floor(beliefs)
    here = _exact_floor(beliefs)
    return not (parked is not None and here is not None and parked != here)


def _delve_live(beliefs):
    return bool(_v(beliefs, "delve_live", False))


def _stock_excess(beliefs, cfg):
    count = _fresh(beliefs, "bombs.veinmorph")
    if count is None:
        return None
    stocks = facts.Stocks.from_cfg(cfg)
    return facts.stock_level(count, _v(beliefs, "applied") == "veinmorph", stocks,
                             "veinmorph") == facts.EXCESS


def params_from(strategy, beliefs, now=0.0, memory=None):
    """Build Params from the strategy record (dict or Strategy) and beliefs."""
    record = facts.strategy_view(strategy)
    cfg = dict(_v(beliefs, "cfg", {}) or {})
    prestige = record.get("prestige") or {}
    floor_mode = str(record.get("floor_mode") or "contracts")
    vein_excess = cfg.get("vein_excess")
    if vein_excess is None:
        vein_excess = _stock_excess(beliefs, cfg)
    if facts.combo_actuate_on(beliefs) and floor_mode in ("veinmorph", "delve_stars"):
        # PR 3 of docs/COMBO_ROWS_PLAN.md: with the switch on these two floor
        # modes follow stars regardless of the Veinmorpher's stock.
        vein_excess = True
    star_floors = _v(beliefs, "star_floors", ()) or cfg.get("star_floors") or ()
    try:
        star_floors = tuple(sorted({_int(f, 0) for f in star_floors if _int(f, 0) > 0}))
    except Exception:
        star_floors = ()
    try:
        delve_hold_s = float(cfg.get("delve_hold_s") or DEFAULT_DELVE_HOLD_S)
    except (TypeError, ValueError):
        delve_hold_s = DEFAULT_DELVE_HOLD_S
    return Params(
        activities=frozenset(record.get("activities") or ()),
        floor_mode=floor_mode,
        prestige_rule=str(prestige.get("rule") or "never"),
        prestige_running=bool(_v(beliefs, "prestige_running", False)),
        now=float(now or 0.0),
        climb_floor=_int(cfg.get("climb_floor"), 0),
        deep_hold_floor=_int(cfg.get("deep_hold_floor"), 0),
        star_max_floor=cfg.get("star_max_floor"),
        star_zone=cfg.get("star_zone"),
        star_chase_maxed=bool(cfg.get("star_chase_maxed", False)),
        vein_prefer=cfg.get("star_prefer"),
        star_floors=star_floors,
        veinmorph_min_floor=_int(cfg.get("veinmorph_min_floor"), 0),
        excess=_int(cfg.get("excess"), 1050),
        excess_range=_int(cfg.get("excess_range"), 100),
        vein_excess=vein_excess,
        vein_yield=bool(cfg.get("vein_yield", False)),
        delve_live=_delve_live(beliefs),
        delve_hold_s=delve_hold_s,
        memory=dict(memory or {}),
        plenty_ranked=facts.plenty_ranked((record.get("bombs") or {}).get("order")),
    )


MAXED_FOLLOW_FLOOR = 83   # Hercules' deepest floor (zodiac.SIGHTING_FLOORS), without a star_max_floor


def _maxed_follow(beliefs, p):
    """STAR_CHASE_MAXED without a buff: only once the run has reached the last
    star floor, or a park on a shallow maxed star would end the climb before a
    star with levels left can show (owner 2026-12-27: non maxed first)."""
    last = _int(p.star_max_floor, 0) or MAXED_FOLLOW_FLOOR
    return p.star_chase_maxed and _int(_v(beliefs, "max_floor"), 0) >= last


def _pick_star(p, min_floor, prefer=None, maxed_ok=False):
    """The floor the live code would pick: `floors.pick_sign` over the star
    floors recorded from the last panel look, bounded by veins_unlocked_to.
    `prefer` defaults to floors.star_prefer(...)[0] (the star zone); the
    Veinmorpher spend passes floors.vein_prefer() instead. None when no star
    floor is known. No zone parsing here."""
    usable = [f for f in p.star_floors
              if f >= max(1, _int(min_floor, 1))
              and (p.star_max_floor is None or f <= _int(p.star_max_floor, f))]
    if not usable:
        return None
    from features.floors import pick_sign   # the live chooser, pure
    return pick_sign(usable, p.star_zone if prefer is None else prefer, maxed_ok)


def _buff_only(p):
    """The floor mode parks on a star floor only while the buff runs (min sign
    floor 19), as opposed to following star floors from floor 1."""
    if p.floor_mode in ("progression", "pets", "happybot", "contracts"):
        return True
    if p.floor_mode == "veinmorph":
        return not p.vein_excess
    if p.floor_mode == "delve_stars":
        return not p.vein_excess and p.delve_live
    return False


def _climb_done(beliefs, p):
    if p.climb_floor <= 0:
        return False
    return _int(_v(beliefs, "max_floor"), 0) >= p.climb_floor


def _hold_floor(p):
    if p.prestige_rule != "never":
        return p.climb_floor if p.climb_floor > 0 else None
    return p.deep_hold_floor if p.deep_hold_floor > 0 else None


# --------------------------------------------------------------- the activities

def prestige(beliefs, p):
    """The prestige sequence owns the miner (this phase never starts it)."""
    if not p.prestige_running:
        return None
    return Claim("prestige", HOLD, None, "the prestige workflow runs")


def star_park(beliefs, p):
    """A star buff outranks target farming in every mode (owner 2026-12-12).

    The name is the priority label. Modes that park on the buff
    (`activities._buff_only`: progression/pets/happybot/contracts and the
    no-excess Veinmorpher modes) keep an existing park, even when a deeper
    floor is known; `stars`/`platinize` follow the deepest usable floor on
    each re-check, buff or not. `Claim.buff_park` tells the actuator which
    legacy view to publish.
    """
    if "star_park" not in p.activities:
        return None
    if not _v(beliefs, "star_buff", False):
        return None
    # A never-prestige progression run follows the star floors once the climb
    # floor is reached; the live step then uses star following, not buff park.
    if p.prestige_rule == "never" and p.floor_mode in ("progression", "pets", "happybot") \
            and _climb_done(beliefs, p):
        return None
    buff_park = _buff_only(p)
    parked = _parked_floor(beliefs)
    # Owner 2026-12-20 ("floor not star"): the park is kept only while its
    # floor still has a sign in the last panel read; after a sign rotation
    # moved the star away, the park follows the deepest star floor again.
    sign_kept = not p.star_floors or _int(parked, 0) in p.star_floors
    if buff_park and _star_active(beliefs) and parked and _on_park(beliefs) \
            and not _park_maxed(beliefs) and sign_kept:
        # The old buff park's rule: a buff park stays put; a deeper sign does
        # not move it. The park is released when the buff ends.
        return Claim("star_park", HOLD, None,
                     f"star buff: keeping the park on floor {parked}", buff_park=True)
    min_floor = 19 if buff_park else 1
    if min_floor == 19 and _int(_v(beliefs, "max_floor"), 0) < min_floor:
        return None
    target = _pick_star(p, min_floor, maxed_ok=p.star_chase_maxed)
    label = "keeping the park" if buff_park else "following"
    if target is None:
        if _park_maxed(beliefs) or not sign_kept:
            return None
        if _star_active(beliefs) and parked:
            if _on_park(beliefs):
                return Claim("star_park", HOLD, None,
                             f"star buff: {label} on the star floor {parked}",
                             buff_park=buff_park)
            # Review follow-up 1 (Muse B3): a HOLD here kept floor Auto off on
            # whatever floor the miner happened to be on, with no target to
            # reach and no stale-flag release left. Move to the remembered
            # park instead; `move_to` reports "on floor" when already there.
            return Claim("star_park", parked, None,
                         f"star buff: no star floor known, returning to the parked floor {parked}",
                         buff_park=buff_park)
        return None
    if _star_active(beliefs) and parked == target and _on_park(beliefs):
        return Claim("star_park", HOLD, None,
                     f"star buff: {label} on star floor {target}", buff_park=buff_park)
    return Claim("star_park", target, None,
                 f"star buff: {label} the deepest star floor in the zone is {target}",
                 buff_park=buff_park)


def target_farm(beliefs, p):
    """An armed target farms its floor; a star buff makes it yield first
    (features/floors.target_yield). Owner 2026-12-16: an excess Veinmorpher
    no longer does (`vein_yield` is always False now). Owner 2026-12-27: the
    buff counts only while a star activity can use it."""
    if "target_farm" not in p.activities:
        return None
    if not _v(beliefs, "target_hold", ""):
        return None
    floor = _int(_v(beliefs, "target_floor"), 0)
    if floor <= 0:
        return None
    if p.vein_yield:
        return None
    if _v(beliefs, "star_buff", False) and (star_park(beliefs, p) or star_follow(beliefs, p)):
        return None
    return Claim("target_farm", floor, None,
                 f"target {_v(beliefs, 'target_hold')} farms floor {floor}")


def _plenty_first(beliefs, p):
    """Owner 2026-12-13 (PLENTY_FIRST, deep runs): the Bomb of Plenty is at
    least available and the strategy's order ranks it, so it goes before the
    Veinmorpher and the excess Veinmorpher has no reason to move the miner."""
    cfg = dict(_v(beliefs, "cfg", {}) or {})
    if not cfg.get("plenty_first") or facts.is_prestige(p.prestige_rule) or not p.plenty_ranked:
        return False
    # the stock level and the floor the miner is on (excess fires anywhere,
    # available only below the destruct floor); autofire._plenty_first
    # checks the full pick
    level = facts.stock_level(_fresh(beliefs, "bombs.plenty"), _v(beliefs, "applied") == "plenty",
                              facts.Stocks.from_cfg(cfg), "plenty")
    return facts.plenty_fires_here(level, _exact_floor(beliefs), cfg, _fresh(beliefs, "bombs.plenty"),
                                   str(_v(beliefs, "saving", "") or ""))


def vein_spend(beliefs, p):
    """The excess Veinmorpher moves only where it cannot already be spent
    (owner 2026-12-11, decision i)."""
    if "vein_spend" not in p.activities or p.vein_excess is not True:
        return None
    if facts.combo_actuate_on(beliefs):
        return None
    if _plenty_first(beliefs, p):
        return None                       # Plenty fires first: no move for the veins
    count = _fresh(beliefs, "bombs.veinmorph")
    applied = _v(beliefs, "applied")
    anchor = _exact_floor(beliefs)
    if anchor is None and _star_active(beliefs):
        anchor = _parked_floor(beliefs)
    anchors = [f for f in (anchor, _hold_floor(p)) if isinstance(f, int) and f > 0]
    for floor in anchors:
        if bp.veinmorph(floor, count, applied, p.star_max_floor, p.vein_prefer,
                        p.excess, p.excess_range, p.veinmorph_min_floor):
            return None
    target = _pick_star(p, max(1, p.veinmorph_min_floor), prefer=p.vein_prefer)
    if target is None:
        return None
    if anchor == target and _star_active(beliefs):
        return Claim("vein_spend", HOLD, None,
                     f"Veinmorpher in excess: already on star floor {target}")
    return Claim("vein_spend", target, None,
                 f"Veinmorpher in excess ({count} charges) and no veins where the miner is held: "
                 f"star floor {target}")


def star_follow(beliefs, p):
    """Follow the deepest star floor when no buff needs parking and no
    contract floor owns the miner."""
    if "star_follow" not in p.activities:
        return None
    if p.floor_mode in ("contracts", "leveling"):
        return None
    # Progression modes follow only after the climb floor (live
    # `following = mode == "after_world1" and climb_done()`).
    if p.floor_mode in ("progression", "pets", "happybot") and not _climb_done(beliefs, p):
        return None
    # Live `active_priority`: an excess Veinmorpher is star tracking even
    # while Deep Delve is otherwise live (owner 2026-12-12, 305fa2a).
    if p.floor_mode == "delve_stars" and _v(beliefs, "delve_live", False) \
            and p.vein_excess is not True:
        return None
    if p.floor_mode == "veinmorph" and p.vein_excess is not True:
        return None
    if p.floor_mode in ("progression", "pets", "happybot"):
        if p.prestige_rule != "never":
            return None        # a prestiging run holds its climb floor
        if not _climb_done(beliefs, p):
            return None
    target = _pick_star(p, 1, maxed_ok=_maxed_follow(beliefs, p))
    needs_buff = False
    if target is None and p.star_chase_maxed and _v(beliefs, "star_buff", False):
        # After the climb `star_park` leaves a progression run's buff to this
        # activity: a maxed star at any depth, as long as the buff runs.
        target = _pick_star(p, 1, maxed_ok=True)
        needs_buff = target is not None
    if target is None:
        # Not on a floor the last read shows without a sign (2026-12-27: the
        # one star with levels left rotated away, only maxed signs remain).
        if _star_active(beliefs) and _parked_floor(beliefs) and _on_park(beliefs) \
                and not _park_maxed(beliefs) and not p.star_floors:
            return Claim("star_follow", HOLD, None,
                         f"following stars: parked on floor {_parked_floor(beliefs)}")
        return None
    if _star_active(beliefs) and _parked_floor(beliefs) == target and _on_park(beliefs):
        return Claim("star_follow", HOLD, None, f"following stars: on star floor {target}")
    return Claim("star_follow", target, None,
                 f"following the deepest star floor {target}", needs_buff=needs_buff)


def _active_contract_hold(beliefs, p):
    """(expiry, floor, remembered) for a contract hold still running."""
    live = _v(beliefs, "floor_hold_until", 0.0)
    try:
        live = float(live or 0.0)
    except (TypeError, ValueError):
        live = 0.0
    if live > p.now:
        floor = _exact_floor(beliefs)
        return live, floor if floor is not None else HOLD, False
    memory = (p.memory or {}).get("delve") or {}
    try:
        remembered = float(memory.get("expires") or 0.0)
    except (TypeError, ValueError):
        remembered = 0.0
    if remembered > p.now:
        return remembered, memory.get("floor", HOLD), True
    return 0.0, None, False


STAR_ACTIVITIES = frozenset({"star_park", "star_follow"})   # those that use a star buff


def _higher_claim_waiting(beliefs, p):
    """The live `floors.floor_waiter()` waiters, in the same order: an armed
    target (also while it climbs), the star buff, the Veinmorpher in excess.
    This is deliberately not "a claim exists": the live gate blocks the next
    jump before the waiting activity can claim a floor. But an activity that
    is switched off never claims one, so nothing waits for it (2026-12-28: a
    target left armed and a star buff blocked Deep Delve with target farming
    and both star activities off)."""
    if "target_farm" in p.activities \
            and (_v(beliefs, "target_hold", "") or _v(beliefs, "target_armed", "")):
        return True
    if STAR_ACTIVITIES & p.activities and _v(beliefs, "star_buff", False):
        return True
    return p.vein_excess is True and not facts.combo_actuate_on(beliefs)


def delve(beliefs, p):
    """Deep Delve owns the floor while the resource bombs overflow (and an
    excess Veinmorpher does not).

    Owner 2026-12-12 (C1): a contract hold runs out before a waiting higher
    claim takes the floor, but it does not start a new hold while one waits."""
    if "delve" not in p.activities:
        return None
    if p.floor_mode not in ("contracts", "delve_stars", "veinmorph"):
        return None
    expiry, floor, remembered = _active_contract_hold(beliefs, p)
    if expiry > p.now:
        if remembered:
            return Claim("delve", floor, expiry,
                         f"contract hold remembered, {expiry - p.now:.0f}s left")
        return Claim("delve", floor, expiry,
                     f"contract floor hold, {expiry - p.now:.0f}s left")
    if p.vein_excess is True and not facts.combo_actuate_on(beliefs):
        # Owner 2026-12-12: the pre-emption is in every preset with both
        # activities, latched, not a delve_stars rule. Even with no known
        # spend floor, the next contract hold must not start.
        return None                          # vein_spend pre-empts it (owner c)
    if _higher_claim_waiting(beliefs, p):
        # Owner 2026-12-12 (C1): a 45 s hold is not worth cutting; the waiting
        # claim gets the NEXT hold instead. The current one already ran out.
        return None
    if not _v(beliefs, "delve_live", False):
        return None
    floor = _exact_floor(beliefs)
    return Claim("delve", floor if floor is not None else HOLD, p.now + p.delve_hold_s,
                 "Deep Delve: the resource bombs are in excess, a contract floor is offered",
                 hold_s=p.delve_hold_s)


def hold(beliefs, p):
    """Hold the climb floor (prestige run) or DEEP_HOLD_FLOOR (never run)."""
    if "hold" not in p.activities:
        return None
    floor = _hold_floor(p)
    if not floor:
        return None
    if p.prestige_rule != "never":
        if p.floor_mode not in ("progression", "pets", "happybot"):
            return None
        if not _climb_done(beliefs, p):
            return None
    # Never runs: the `activities.hold` switch decides (off by default in the
    # stars and leveling modes, FLOOR_MODE_ACTIVITIES). A floor-mode veto here
    # overrode an explicit switch (2026-12-13 08:49: hold on + DEEP_HOLD_FLOOR 2
    # in stars mode still climbed), the defect #14 fixed for star_follow.
    here = _exact_floor(beliefs)
    if here == floor:
        return Claim("hold", HOLD, None, f"holding floor {floor}")
    return Claim("hold", floor, None,
                 f"holding floor {floor} "
                 + ("until the prestige" if p.prestige_rule != "never" else "(DEEP_HOLD_FLOOR)"))


def climb(beliefs, p):
    """No activity claims the miner: floor Auto descends."""
    return Claim("climb", FREE, None, "no activity claims the floor")


# The proposal's order (section 6) with the owner's 2026-12-12 star-buff
# change: star_park moved above target_farm. The rainbow activity (Grainbow
# hunting) is gone (PR 1 of docs/COMBO_ROWS_PLAN.md).
ACTIVITIES = (prestige, star_park, target_farm, vein_spend,
              star_follow, delve, hold, climb)
ACTIVITY_ORDER = tuple(activity.__name__ for activity in ACTIVITIES)


def claims(beliefs, params):
    """Every activity that claims the miner, highest priority first.

    An active contract hold is temporarily promoted above every claim except
    the prestige sequence (owner 2026-12-12, C1): the short 45 s hold runs out
    rather than being cut, and the waiting higher claim starts on the next
    tick. Once it expires the normal order returns, so `delve` cannot start a
    new hold while that claim waits."""
    out = []
    for activity in ACTIVITIES:
        claim = activity(beliefs, params)
        if claim is not None:
            out.append(claim)
    expiry, _floor, _remembered = _active_contract_hold(beliefs, params)
    if expiry > params.now:
        prestige_claims = [c for c in out if c.activity == "prestige"]
        delve_claims = [c for c in out if c.activity == "delve"]
        if delve_claims:
            rest = [c for c in out if c.activity not in ("prestige", "delve")]
            return tuple(prestige_claims + delve_claims + rest)
    return tuple(out)


def decide(beliefs, params):
    """The winning claim (the first one), or None when even climb is skipped."""
    found = claims(beliefs, params)
    return found[0] if found else None


# ------------------------------------------------------------- claim memory

def memory():
    """The run state's claim memory (a plain dict in config.app_state). Only
    arbiter.decide reads it; the actuator reads the claim it returns."""
    held = getattr(state, MEMORY_KEY, None)
    if not isinstance(held, dict):
        held = {}
        setattr(state, MEMORY_KEY, held)
    return held


def remember(claim, now):
    """Update the claim memory once per tick: keep a claim that must outlive
    its trigger (the contract hold) until its expiry, prune the expired.
    Accepts a Claim or the dict `Claim.to_json()` returns."""
    held = memory()
    for name in list(held):
        entry = held.get(name) or {}
        try:
            if float(entry.get("expires") or 0.0) <= float(now):
                held.pop(name, None)
        except (TypeError, ValueError):
            held.pop(name, None)
    if claim is None:
        return
    if isinstance(claim, dict):
        activity = claim.get("activity")
        floor = claim.get("floor")
        expires = claim.get("expires")
        why = claim.get("why", "")
    else:
        activity = claim.activity
        floor = claim.floor
        expires = claim.expires
        why = claim.why
    if expires is None or not activity:
        return
    try:
        expires = float(expires)
    except (TypeError, ValueError):
        return
    if expires <= float(now):
        return
    held[activity] = {"floor": floor, "expires": expires, "why": why}
