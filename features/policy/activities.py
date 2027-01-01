# features/policy/activities.py - who owns the miner (design section 6)
"""The activities of docs/archive/ARCHITECTURE_PROPOSAL.md section 6, highest
priority first, each a pure function `(beliefs, params) -> Claim | None`.
Since phase 4b the winning claim actuates: `workflows._step_star_floor` hands
it to `features/actuators/floor.py`, and `arbiter.decide` journals it and
chooses the combo row from it.

The order of the main activities is the strategy's own (`activities.order`,
the owner drags the rows on the Run page; owner 2027-01-01). A strategy also
chooses which activities exist and their parameters. The default order:

    prestige      the prestige sequence runs              hold     always first
    star_park     a star buff the strategy goes for shows the star floor  } one row,
    star_follow   a star floor exists ("Always")          the star floor  } "Follow stars"
    target_farm   a target is armed and its floor is known the farm floor
    delve         resource bombs in excess                the contract floor
    hold          the climb / deep hold floor             that floor
    climb         always                                  free     always last

Owner decisions encoded here:

- `vein_spend` (2026-12-11: move to a vein floor while the Veinmorpher is in
  excess) is gone (PR 5 of docs/COMBO_ROWS_PLAN.md, section 7): excess is no
  longer a reason to pick a bomb, so it is none to move the miner either.
  With it went the rule that an excess Veinmorpher pre-empts a contract hold,
  so Deep Delve starts whenever it is switched on and its stocks are in
  excess. The floor modes `veinmorph` and `delve_stars`, which asked that
  excess whether to follow stars, simply follow stars.
- 2027-01-01 (owner: "Put star follow above target, because if both apply,
  star wins"): both star activities are one row in the order. Until then
  `star_follow` ranked below `target_farm`, so a target won between buffs.
- 2026-12-12 (owner, live 09:17): a star buff outranks target farming (by
  default; the order can say otherwise). The target yields its farm floor while
  an activity above it wants the miner (`floors.target_yield`, which asks
  `outranking` here) and re-arms afterwards. The target's prestige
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
  target or star claim that ranks above it waits, `delve` does not start the NEXT
  hold. `claims` promotes only the active hold (below `prestige`); the normal
  order returns when it expires.
- The hold floor (`activities.hold.floor`, the old DEEP_HOLD_FLOOR) is 0, off,
  by default (owner, 2026-12-12); `hold` claims the climb floor only in a
  prestiging run that climbs first. A nonzero hold floor claims in a
  never-prestige run (the plan's phase 4 note).

Pure: every function reads only the beliefs and `Params`. Nothing here reads
settings, taps, or writes a module global. The one mutable thing is the claim
memory (`app_state.policy_claims`), which `remember()` updates once per tick
after a claim was actually applied (the floor actuator is the only writer);
`claims` reads it through `Params.memory`, so it is a live input.
"""
from dataclasses import dataclass, field

import config.app_state as state
from config import strategies
from features.policy import facts

HOLD = "hold"          # Claim.floor: stay where the miner is
FREE = "free"          # Claim.floor: floor Auto descends
DEFAULT_DELVE_HOLD_S = 45.0   # the Deep Delve hold (claims_delve hold_floor_s) before phase 4b
# The claim memory's key in config.app_state. Since phase 4b it is live state:
# the floor actuator writes a claim it applied, and `claims` reads it through
# `Params.memory` (audit B3). It is a plain dict so a restart starts empty.
MEMORY_KEY = "policy_claims"
# The main activities, first = gets the miner first, when a strategy record
# names no order (config.strategies.MAIN_ACTIVITIES). "star_park" stands for
# both star activities.
DEFAULT_ORDER = tuple(activity for _key, activity in strategies.MAIN_ACTIVITIES)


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
    # note it as a buff park (features/floor_view.py). None keeps old journal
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
    order: tuple = DEFAULT_ORDER       # activities.order, as activity names
    star_buffs: frozenset = frozenset(strategies.STAR_BUFFS)   # the buffs star_park goes for
    # The strategy's star and hold parameters (store version 9; they replaced
    # the floor mode's branches, docs/SIMPLIFY_PLAN.md S3b).
    climb_first: bool = False          # activities.star_follow.after_climb
    park_follows: bool = False         # activities.star_park.follow
    prestige_rule: str = "never"
    prestige_running: bool = False
    now: float = 0.0
    climb_floor: int = 0
    hold_floor: int = 0                # activities.hold.floor (a run that never prestiges)
    star_max_floor: object = None      # int or None
    # floors.star_priority(): the tag list of the setting STAR_PRIORITY
    # (docs/STAR_PRIORITY.md); () is the deepest star floor.
    star_priority: tuple = ()
    star_floors: tuple = ()            # the last star floors read on the panel
    delve_live: bool = False
    delve_hold_s: float = DEFAULT_DELVE_HOLD_S
    star_chase_maxed: bool = False     # settings STAR_CHASE_MAXED
    memory: dict = field(default_factory=dict)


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


def _order(value):
    """A record's order, or the default for one that does not name every main
    activity once: an activity without a rank would never get the miner."""
    order = tuple(value) if isinstance(value, (list, tuple)) else ()
    return order if sorted(order) == sorted(DEFAULT_ORDER) else DEFAULT_ORDER


def above(order, activity):
    """The main activities that rank above `activity`."""
    return order[:order.index(activity)]


def params_from(strategy, beliefs, now=0.0, memory=None):
    """Build Params from the strategy record (dict or Strategy) and beliefs."""
    record = facts.strategy_view(strategy)
    cfg = dict(_v(beliefs, "cfg", {}) or {})
    prestige = record.get("prestige") or {}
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
        order=_order(record.get("order")),
        star_buffs=frozenset(strategies.STAR_BUFFS if record.get("star_buffs") is None
                             else record["star_buffs"]),
        climb_first=record.get("star_after_climb") is True,
        park_follows=record.get("star_park_follow") is True,
        prestige_rule=str(prestige.get("rule") or "never"),
        prestige_running=bool(_v(beliefs, "prestige_running", False)),
        now=float(now or 0.0),
        climb_floor=_int(cfg.get("climb_floor"), 0),
        hold_floor=max(0, _int(record.get("hold_floor"), 0)),
        star_max_floor=cfg.get("star_max_floor"),
        star_priority=tuple(cfg.get("star_priority") or ()),
        star_chase_maxed=bool(cfg.get("star_chase_maxed", False)),
        star_floors=star_floors,
        delve_live=_delve_live(beliefs),
        delve_hold_s=delve_hold_s,
        memory=dict(memory or {}),
    )


MAXED_FOLLOW_FLOOR = 90   # Draco's deepest floor (zodiac.SIGHTING_FLOORS), without a star_max_floor


def _maxed_follow(beliefs, p):
    """STAR_CHASE_MAXED without a buff: only once the run has reached the last
    star floor, or a park on a shallow maxed star would end the climb before a
    star with levels left can show (owner 2026-12-27: non maxed first)."""
    last = _int(p.star_max_floor, 0) or MAXED_FOLLOW_FLOOR
    return p.star_chase_maxed and _int(_v(beliefs, "max_floor"), 0) >= last


def _pick_star(p, min_floor, maxed_ok=False):
    """The floor the live code would pick: `floors.pick_sign` over the star
    floors recorded from the last panel look, bounded by veins_unlocked_to,
    by the tag list of STAR_PRIORITY (floors.star_priority()). None when no
    star floor is known. No tag parsing here."""
    usable = [f for f in p.star_floors
              if f >= max(1, _int(min_floor, 1))
              and (p.star_max_floor is None or f <= _int(p.star_max_floor, f))]
    if not usable:
        return None
    from features.floors import pick_sign   # the live chooser, pure
    return pick_sign(usable, p.star_priority, maxed_ok)


def _buff_only(p):
    """A star buff is a park (floor 19 or deeper, kept while the buff runs),
    as opposed to following the deepest star floor from floor 1."""
    return not p.park_follows


def _climb_done(beliefs, p):
    if p.climb_floor <= 0:
        return False
    return _int(_v(beliefs, "max_floor"), 0) >= p.climb_floor


def _hold_floor(p):
    if p.prestige_rule != "never":
        return p.climb_floor if p.climb_floor > 0 else None
    return p.hold_floor if p.hold_floor > 0 else None


def _followed_buff(beliefs, p):
    """A star buff runs that the strategy goes to the star floors for."""
    if not _v(beliefs, "star_buff", False):
        return False
    running = _v(beliefs, "star_buffs")
    if running is None:      # a journal from before the buffs were told apart
        return bool(p.star_buffs)
    return bool(p.star_buffs & set(running))


def _always_applies(beliefs, p):
    """The rule "Always" can take the miner now. With "Climb first, then
    stars" only after the climb floor, and not in a run that prestiges: that
    one holds its climb floor instead."""
    return "star_follow" in p.activities and (
        not p.climb_first or (p.prestige_rule == "never" and _climb_done(beliefs, p)))


def _star_buff_wanted(beliefs, p):
    """A star buff runs that a star activity would use: one the strategy goes
    for, or while "Always" applies any of them (a maxed star is taken for the
    buff)."""
    return ("star_park" in p.activities and _followed_buff(beliefs, p)) \
        or (_always_applies(beliefs, p) and bool(_v(beliefs, "star_buff", False)))


# --------------------------------------------------------------- the activities

def prestige(beliefs, p):
    """The prestige sequence owns the miner (this phase never starts it)."""
    if not p.prestige_running:
        return None
    return Claim("prestige", HOLD, None, "the prestige workflow runs")


def star_park(beliefs, p):
    """Go to a star floor while a star buff runs that the strategy goes for
    (`Params.star_buffs`: super star, spawn rate or both).

    The name is the priority label. A strategy that parks on the buff
    (`_buff_only`: "Keep moving during a buff" off) keeps an existing park,
    even when a deeper floor is known; with it on, the deepest usable floor is
    followed on each re-check, buff or not. `Claim.buff_park` tells the
    actuator which legacy view to publish.
    """
    if "star_park" not in p.activities:
        return None
    if not _followed_buff(beliefs, p):
        return None
    # With "Always", a never-prestige run that climbs first follows the star
    # floors once the climb floor is reached: star_follow then has the buff too.
    if p.climb_first and _always_applies(beliefs, p):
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
    """An armed target farms its floor. An activity that ranks above it and
    claims the miner makes it yield first (features/floors.target_yield)."""
    if "target_farm" not in p.activities:
        return None
    if not _v(beliefs, "target_hold", ""):
        return None
    floor = _int(_v(beliefs, "target_floor"), 0)
    if floor <= 0:
        return None
    return Claim("target_farm", floor, None,
                 f"target {_v(beliefs, 'target_hold')} farms floor {floor}")


def star_follow(beliefs, p):
    """Follow the best star floor, buff or not (the rule "Always")."""
    if not _always_applies(beliefs, p):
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


STAR_ACTIVITIES = frozenset({"star_park", "star_follow"})   # the two behind "Follow stars"


def _higher_claim_waiting(beliefs, p):
    """The live `floors.floor_waiter()` waiters, in the same order: an armed
    target (also while it climbs) and the star buff, each only while it ranks
    above Deep Delve.
    This is deliberately not "a claim exists": the live gate blocks the next
    jump before the waiting activity can claim a floor. But an activity that
    is switched off never claims one, so nothing waits for it (2026-12-28: a
    target left armed and a star buff blocked Deep Delve with target farming
    and both star activities off)."""
    higher = above(p.order, "delve")
    if "target_farm" in higher and "target_farm" in p.activities \
            and (_v(beliefs, "target_hold", "") or _v(beliefs, "target_armed", "")):
        return True
    return "star_park" in higher and _star_buff_wanted(beliefs, p)


def delve(beliefs, p):
    """Deep Delve owns the floor while the resource bombs overflow.

    Owner 2026-12-12 (C1): a contract hold runs out before a waiting higher
    claim takes the floor, but it does not start a new hold while one waits."""
    if "delve" not in p.activities:
        return None
    expiry, floor, remembered = _active_contract_hold(beliefs, p)
    if expiry > p.now:
        if remembered:
            return Claim("delve", floor, expiry,
                         f"contract hold remembered, {expiry - p.now:.0f}s left")
        return Claim("delve", floor, expiry,
                     f"contract floor hold, {expiry - p.now:.0f}s left")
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
    """Hold the climb floor (a run that prestiges and climbs first) or the
    strategy's hold floor (a run that never prestiges)."""
    if "hold" not in p.activities:
        return None
    floor = _hold_floor(p)
    if not floor:
        return None
    if p.prestige_rule != "never":
        if not p.climb_first:
            return None
        if not _climb_done(beliefs, p):
            return None
    # Never runs: the `activities.hold` switch decides, whatever else the
    # strategy does (2026-12-13 08:49: a veto here made hold on + a hold floor
    # of 2 still climb).
    here = _exact_floor(beliefs)
    if here == floor:
        return Claim("hold", HOLD, None, f"holding floor {floor}")
    return Claim("hold", floor, None,
                 f"holding floor {floor} "
                 + ("until the prestige" if p.prestige_rule != "never" else "(the hold floor)"))


def climb(beliefs, p):
    """No activity claims the miner: floor Auto descends."""
    return Claim("climb", FREE, None, "no activity claims the floor")


MAIN = {"star_park": (star_park, star_follow), "target_farm": (target_farm,),
        "delve": (delve,), "hold": (hold,)}


def ranked(order=DEFAULT_ORDER):
    """Every activity, highest priority first: the prestige sequence, the main
    activities in the strategy's order, then the climb."""
    return (prestige, *(activity for name in order for activity in MAIN[name]), climb)


def claims(beliefs, params):
    """Every activity that claims the miner, highest priority first.

    An active contract hold is temporarily promoted above every claim except
    the prestige sequence (owner 2026-12-12, C1): the short 45 s hold runs out
    rather than being cut, and the waiting higher claim starts on the next
    tick. Once it expires the normal order returns, so `delve` cannot start a
    new hold while that claim waits."""
    out = []
    for activity in ranked(params.order):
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


def outranking(name, beliefs, params):
    """The claim of the first main activity ranked above `name` that wants the
    miner now, or None. The prestige sequence is not asked: nothing else runs
    while it does."""
    for other in above(params.order, name):
        for activity in MAIN[other]:
            claim = activity(beliefs, params)
            if claim is not None:
                return claim
    return None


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
