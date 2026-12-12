# features/policy/autofire.py - the auto-fire bomb table (design 7.1)
"""One table for the auto-fire slot: the situation rows first, then the
strategy's value rows, then the guards. Phase 3a runs it in shadow only:
`arbiter.decide` computes it and journals the answer as `table` next to the
`actuated` bomb; nothing actuates from it (the cutover is phase 3c).

The three questions design 7.1 separates:

1. Is the bomb worth firing here? `_exp_eligible`, `_vein_eligible`,
   `_resource_eligible` and `_destruct_pick` (Game, Account and Tuning facts).
2. How much is there? `features/policy/facts.py` stock levels.
3. Which first? One table, top row wins:

   1 prestige in progress - the prestige workflow's forced bomb (an input)
   2 target farming        - the Veinmorpher on veins, else the farm bomb
   3 Grainbow hunting      - the Veinmorpher, Exp in excess on a star floor,
                             the Transmuter in excess, else off
   4 3x Experience buff    - Exp, with owner decision g's exceptions
   5 contract floor        - the resource bomb (an applied destructive bomb
                             keeps the floor)
   6 star floor            - the strategy's `park` order; an entry that does
                             not apply continues with the value rows
   7+ value rows           - the strategy's `order`, first worth-firing entry
   last nothing applies    - off

The value rows are strategy data (`bombs.order` / `bombs.park`); the rows,
the facts and the guards are code. Owner decisions encoded here: a (a hold
floor is not a star park; the order fires there, Veinmorpher first), b (Exp
only from its start floor, star parks use `park`), c (the contract row; an
excess Veinmorpher pre-empts it through the `vein_spend` activity), g (the 3x
buff in a never-prestige strategy), h (a deep-run star floor uses the deep
order: excess first).

The adopted transmute hold (`TRANSMUTE_HOLD=long`, owner 2026-12-12) is an
input applied after the rows: wherever a resource bomb is the pick and both
Plenty and the Transmuter have charges, Plenty goes on auto-fire and the
Transmuter is held. The trial variants (`pulse`, `alternate`) and
`TRANSMUTE_HOLD_FORCE` are not modelled as owner rules; the replay skips
their records.
"""
from features import bomb_policy as bp
from features.policy import facts, guards

EARLY = facts.EARLY
OFF = "off"


def _describe(item):
    bomb, stock = facts.entry(item)
    return f"{bomb}{f' {stock}' if stock else ''}"


def _exp_floor(f):
    """The floor the Exp rule may use: the exact one, else the run's deepest
    floor where the strategy allows a guessed floor (Happy-Bot)."""
    if f.floor_exact:
        return f.floor
    if f.exp.get("floor_estimate_ok"):
        deepest = f.cfg.get("deepest_floor")
        try:
            return int(deepest) if deepest is not None else None
        except (TypeError, ValueError):
            return None
    return None


def _exp_gate(f):
    """The strategy's Exp Gain gate. `after_exp_gain` 0 means the strategy has
    no Exp Gain gate (Happy-Bot, whose floor tiers are the gate)."""
    after = facts._int(f.exp.get("after_exp_gain"), 0)
    if after <= 0:
        return True
    ready = f.cfg.get("exp_gain_ready")
    return True if ready is None else bool(ready)    # unknown: do not block


def _exp_start(f, count):
    from_floor = facts._int(f.exp.get("from_floor"), 0)
    excess_from = facts._int(f.exp.get("excess_from_floor"), 0)
    if from_floor > 0 and excess_from > 0:
        tiers = ((0, from_floor), (facts.EXCESS, excess_from))
    else:
        tiers = f.cfg.get("tiers") or bp.EXP_FLOOR_TIERS
    hyst = bp.EXP_TIER_HYST if f.applied == "exp" else 0
    return bp.exp_min_floor(count, tiers, hyst, f.stocks.excess, f.stocks.band)


def _exp_eligible(f, need):
    if f.level("exp") == facts.UNKNOWN:
        return f.applied == "exp"                  # guard 3: keep what fires
    if not facts.at_least(f.level("exp"), need or facts.AVAILABLE):
        return False
    floor = _exp_floor(f)
    if floor is None or not _exp_gate(f):
        return False
    count = f.count("exp")
    if count is None:
        return f.applied == "exp"
    return floor >= _exp_start(f, count)


def _vein_eligible(f, need):
    level = f.level("veinmorph")
    if level == facts.UNKNOWN:
        return f.applied == "veinmorph"
    # Review follow-up 1 (CR F5): the live excess latch is the authority while
    # it is on, including a count already below BOMB_EXCESS (hysteresis). The
    # activity claim (facts.vein_spend) and the bomb row must agree.
    latched = f.cfg.get("vein_excess") is True
    if latched:
        if level == facts.EMPTY:
            return False
    elif not facts.at_least(level, need or facts.AVAILABLE):
        return False
    if not f.floor_exact:
        return f.applied == "veinmorph"
    cap = f.cfg.get("star_max_floor")
    min_floor = facts._int(f.cfg.get("veinmorph_min_floor"), 0)
    if latched:
        if cap is not None and f.floor > cap:
            return False
        if min_floor and f.floor < min_floor:
            return False
        return True
    return bool(bp.veinmorph(f.floor, f.count("veinmorph"), f.applied,
                             cap, f.cfg.get("star_prefer"),
                             f.stocks.excess, f.stocks.band,
                             min_floor=min_floor))


def _resource_eligible(f, name, need):
    if not f.resource_bombs:
        return False
    if f.saving.startswith("target "):
        return False                                # an armed target owns the charges
    level = f.level(name)
    if level == facts.UNKNOWN:
        return f.applied == name
    if not facts.at_least(level, need or facts.AVAILABLE):
        return False
    if need == facts.EXCESS:
        # The deep order's "in excess" rows fire on any floor, including past
        # the destruct floor (owner h); the deep run's excess pick did so in
        # the 3b journal. Only the available rows stop at the destruct floor.
        return True
    if not f.floor_exact:
        return f.applied == name
    if f.floor is not None and f.floor >= f.destruct_floor:
        # Plenty / Transmuter are shallow-floor bombs; past the destruct floor
        # they fire only with mine holds and enough stock (design 7.1).
        if not f.mine_holds:
            return False
        count = f.count(name)
        return count is not None and count >= f.mine_holds_bomb_min
    return True


def _destruct_pick(f):
    """Mega / Infinity / Founders, exact destruct floor only."""
    if not f.floor_exact or f.floor is None or f.floor < f.destruct_floor:
        return None
    counts = {"mega": f.count("mega"), "infinity": f.count("infinity")}
    if all(value is None for value in counts.values()):
        return f.applied if f.applied in ("mega", "infinity", "founders") else None
    return bp.pick_destruct(f.applied, counts, facts._int(f.cfg.get("destruct_min"), 50))


def _resource_pick(f, need):
    candidates = [name for name in EARLY if _resource_eligible(f, name, need)]
    if not candidates:
        return None
    if f.applied in candidates:
        return f.applied                         # hysteresis: keep the firing bomb
    return max(candidates, key=lambda name: f.count(name) if f.count(name) is not None else -1)


def _entry_pick(f, item):
    bomb, stock = facts.entry(item)
    if bomb == "off":
        return OFF
    if bomb == "exp":
        return "exp" if _exp_eligible(f, stock) else None
    if bomb == "veinmorph":
        return "veinmorph" if _vein_eligible(f, stock) else None
    if bomb in EARLY:
        return bomb if _resource_eligible(f, bomb, stock) else None
    if bomb == "resource":
        return _resource_pick(f, stock)
    if bomb == "destruct":
        return _destruct_pick(f)
    return None


def _farm_row(f):
    if f.target_veins and _vein_eligible(f, None):
        return "veinmorph", (f"target farming: Veinmorpher on the veins "
                             f"({f.count('veinmorph')} charges)")
    early = {name: f.count(name) for name in EARLY}
    pick = bp.farm_bomb(early, f.applied, f.stocks.excess, f.stocks.band, ore=f.target_ore)
    return pick, (f"target farming: {pick} on auto-fire "
                  f"(Plenty {f.count('plenty')}, Transmuter {f.count('transmuter')})")


def _hunt_row(f):
    if _vein_eligible(f, None):
        return "veinmorph", (f"Grainbow hunting: Veinmorpher worth firing "
                             f"({f.count('veinmorph')} charges)")
    if f.parked and bp.star_exp(True, f.floor, f.count("exp"), f.applied, f.star_exp_min_floor,
                                f.stocks.excess, f.stocks.band):
        return "exp", (f"Grainbow hunting on a star floor {f.floor}: Exp in excess "
                       f"({f.count('exp')} charges, from floor {f.star_exp_min_floor})")
    early = {name: f.count(name) for name in EARLY}
    pick = bp.hunt_bomb(early, f.applied, f.stocks.excess, f.stocks.band)
    return pick, f"Grainbow hunting: {pick} (only the Transmuter, in excess, else off)"


def _contract_row(f):
    if f.floor_exact and f.floor is not None and f.floor >= f.destruct_floor \
            and f.applied in ("mega", "infinity", "founders"):
        return f.applied, f"contract floor: the applied destructive bomb {f.applied} keeps it"
    pick = _resource_pick(f, facts.AVAILABLE)
    if pick:
        return pick, (f"contract floor: the resource bomb keeps the floor "
                      f"({pick}, Plenty {f.count('plenty')}, Transmuter {f.count('transmuter')})")
    return None, None


def _park_row(f):
    if f.activity not in ("star_park", "star_follow") or not f.park:
        return None, None
    for item in f.park:
        pick = _entry_pick(f, item)
        if pick:
            return pick, f"star floor: park order {_describe(item)} -> {pick}"
    return None, None


def _value_rows(f):
    for item in f.order:
        pick = _entry_pick(f, item)
        if pick:
            return pick, f"value order: {_describe(item)} -> {pick}"
    return OFF, "nothing applies: off"


def _lower_rows(f):
    if f.activity == "delve":                    # Deep Delve claims the floor
        pick, reason = _contract_row(f)
        if pick is not None:
            return pick, reason
    if f.activity == "vein_spend" and _vein_eligible(f, facts.EXCESS) \
            and not (f.prestige and _exp_eligible(f, None)):
        # Owner c / 2026-12-09: an excess Veinmorpher pre-empts the contract
        # hold and the value order (also a prestige order whose Exp is first),
        # except after Exp Gain was reached (owner 2026-12-10: Exp replaces
        # the Veinmorpher once the gate is open and Exp has charges).
        return "veinmorph", (f"vein spend: the Veinmorpher is in excess "
                             f"({f.count('veinmorph')} charges)")
    pick, reason = _park_row(f)
    if pick is not None:
        return pick, reason
    return _value_rows(f)


def _transmute_hold(f, pick, reason):
    """The adopted hold (owner 2026-12-12, TRANSMUTE_HOLD=long): wherever a
    resource bomb is the pick and both stocks have charges, Plenty goes on
    auto-fire and the Transmuter is held. The slow firing itself is
    features/transmute_hold.py's worker, not the table."""
    mode = str(f.cfg.get("transmute_hold", "off")).lower()
    force = str(f.cfg.get("transmute_hold_force", "off")).lower() == "hold_floor"
    if mode not in ("long", "pulse", "alternate") and not force:
        return pick, reason
    if f.hunting is not False:
        return pick, reason
    if force and f.activity != "hold":
        return pick, reason
    if not force and pick not in ("early", "plenty", "transmuter"):
        return pick, reason
    if force and pick in (None, "pulse"):
        return pick, reason
    plenty, transmuter = f.count("plenty"), f.count("transmuter")
    if not plenty or not transmuter:
        return pick, reason
    if not f.floor_exact and f.applied != "plenty":
        return pick, reason
    if pick == "plenty":
        return pick, reason
    return "plenty", (f"transmute hold: Plenty on auto-fire, the Transmuter held "
                      f"({plenty} / {transmuter} charges)")


def _buff_row(f, pick, reason):
    if not f.exp_buff or not bool(f.cfg.get("exp_buff_autofire", True)):
        return pick, reason
    bomb, why = bp.exp_buff_fire(pick if pick is not None else OFF, active=True,
                                 exp_count=f.count("exp"), applied=f.applied,
                                 ex=f.stocks.excess, ex_range=f.stocks.band,
                                 farming=(f.activity == "target_farm"), hunting=f.hunting,
                                 floor=f.floor if f.floor_exact else None,
                                 destruct_floor=f.destruct_floor, prestige=f.prestige,
                                 vein_count=f.count("veinmorph"),
                                 min_floor=int(f.exp.get("min_floor") or 0))
    return (bomb, why) if why else (pick, reason)


def _prestige_row(f):
    if f.forced:
        return f.forced, f"prestige in progress: the workflow forces {f.forced}"
    before = (f.strategy.get("buy") or {}).get("before_prestige") or []
    if before:
        return before[0], f"prestige in progress: before_prestige {before[0]}"
    return OFF, "prestige in progress: no before_prestige bomb"


def table(beliefs, strategy=None, now=None, forced=None):
    """(bomb, reason) from the auto-fire table, guards last.

    Pure: reads only the beliefs and the strategy record. Never raises for a
    malformed strategy; the caller (features/arbiter.py) treats an exception
    as no table answer.
    """
    f = facts.build(beliefs, strategy, now=0.0 if now is None else now, forced=forced)
    activity = f.activity
    if activity == "prestige":
        bomb, reason = _prestige_row(f)
    elif activity == "target_farm":
        bomb, reason = _farm_row(f)
        # The hold applies to the farm pick too (owner 2026-12-11: wherever the
        # policy picks a resource bomb; the 3b journal fired Plenty on a farm
        # target while the Transmuter was held).
        bomb, reason = _transmute_hold(f, bomb, reason)
    elif activity == "rainbow" and f.hunting is True:
        bomb, reason = _hunt_row(f)
    else:
        bomb, reason = _lower_rows(f)
        bomb, reason = _transmute_hold(f, bomb, reason)
        bomb, reason = _buff_row(f, bomb, reason)
    return guards.apply(f, bomb, reason)
