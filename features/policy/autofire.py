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
                             the Transmuter in excess, else the fallback
                             without destructive bombs
   4 3x Experience buff    - Exp, with owner decision g's exceptions
   5 contract floor        - the most valuable resource bomb in excess, else
                             the available one (an applied destructive bomb
                             keeps the floor)
   5b Plenty until Exp Gain - owner 2026-12-15: a prestige run's World 2
                             floor while the strategy's Exp Gain gate is
                             closed fires Plenty (`_exp_gain_plenty_row`)
   6 the Veinmorpher       - its own answer first: in excess on any floor,
                             below excess inside the star tracking preference,
                             up to veins_unlocked_to and from VEINMORPH_MIN_FLOOR
                             (owner 2026-12-06, live f302dcb STAR_PREFER_ZONE);
                             the contract row above it keeps the floor, and a
                             prestige run whose Exp can fire keeps Exp
   7 star floor            - the strategy's `park` order; an entry that does
                             not apply continues with the value rows
   8+ value rows           - the strategy's `order`, first worth-firing entry
   last fallback           - owner 2026-12-15: never off while a bomb can
                             fire; the Veinmorpher, a resource bomb, Exp,
                             a destructive bomb with charges (`fallback_pick`);
                             off only when none has charges or may fire here

The value rows are strategy data (`bombs.order` / `bombs.park`); the rows,
the facts and the guards are code. A deep run's order is rewritten before the
rows see it (live `5bd9c50`): `DEEP_RESOURCE_BOMBS` sets the resource bombs
and their rank (`plenty` never fires the Transmuter), and below
EXP_MIN_FLOOR the Exp entries drop out so an Exp stock in excess cannot
outrank an available resource bomb (`facts.value_order`). A row that still
picks Exp below the limit (a prestige order keeps its Exp row, and the
preset's own minimum is higher than the setting) takes guard 7's substitute
(the Veinmorpher, else the resource bomb, else off) before the hold rows
(`_below_the_exp_floor`, audit B4, corrected by review follow-up N3), so the
hold and its hand reshape and follow the substitute. Owner decisions
encoded here: a (a hold floor is not a star park; the order fires there,
Veinmorpher first), b (Exp only from its start floor, star parks use `park`),
c (the contract row; an excess Veinmorpher pre-empts it through the
`vein_spend` activity), g (the 3x buff in a never-prestige strategy), h (a
deep-run star floor uses the deep order: excess first), i (owner 2026-12-12,
3b group C1: a contract floor switches to the most valuable resource bomb in
excess, the legacy deep pick), f302dcb (row 6: the Veinmorpher's own answer,
the live picker, ahead of the value rows).

The adopted transmute hold (`TRANSMUTE_HOLD=long`, owner 2026-12-12) is an
input applied after the rows: wherever a resource bomb is the pick and both
Plenty and the Transmuter have charges, Plenty goes on auto-fire and the
Transmuter is held. The trial variants (`pulse`, `alternate`) and
`TRANSMUTE_HOLD_FORCE` are not modelled as owner rules; the replay skips
their records. The floor picks the mode (TRANSMUTE_HOLD_BANDS,
features/policy/hold_bands.py); the `inverted` mode (docs/INVERTED_HOLD.md,
off by default) puts the Transmuter on auto-fire for those picks and names
the pressed hand bomb (Plenty, or the Veinmorpher per
TRANSMUTE_HOLD_HAND_BOMB, also for a Veinmorpher pick).
"""

from features import bomb_policy as bp
from features.policy import facts, guards, hold_bands
from game.zones import WORLD2_FIRST

EARLY = facts.EARLY
OFF = "off"
# every bomb the actuation knows (floors.AF_BOMBS) plus the two categories;
# anything else cannot be put on the slot and reads as off (row 1, m5)
VALID = ("early", "off") + facts.BOMBS + ("founders",)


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
    released = f.cfg.get("exp_gain_released")
    if released is None:   # no level beliefs: the buying gate's answer, as before
        ready = f.cfg.get("exp_gain_ready")
        return True if ready is None else bool(ready)    # unknown: do not block
    if released:
        return True
    # owner 2026-12-15: the strategy's own level, not EXP_GAIN_TARGET (which
    # gates buying only), so Buy All can run while the Exp Bomb waits
    level = f.cfg.get("exp_gain_level")
    return level is not None and int(level) >= after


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
    # it is on, including a count already below stocks.excess (hysteresis). The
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
    if min_floor and f.floor < min_floor and level != facts.EXCESS:
        return False     # below VEINMORPH_MIN_FLOOR only a real excess fires (owner 2026-12-09)
    return bool(bp.veinmorph(f.floor, f.count("veinmorph"), f.applied,
                             cap, f.cfg.get("star_prefer"),
                             f.stocks.excess, f.stocks.band,
                             min_floor=min_floor))


def _resource_eligible(f, name, need):
    if not f.resource_bombs:
        return False
    if bp.target_banks_charges(f.saving):
        return False          # never, since owner 2026-12-27: an armed target
                              # no longer banks the resource bombs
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
    vein = f.count("veinmorph")
    # A vein count that is unknown keeps the Veinmorpher when it fires
    # (bp.vein_farm answers None), as every other stock guard does.
    if f.target_veins and (bp.vein_farm(vein, f.applied, f.stocks.band)
                           or (vein is None and f.applied == "veinmorph")):
        # Owner 2026-12-07: a target that farms its veins fires the
        # Veinmorpher from the standard buffer whenever it has charges, on any
        # floor and outside the star preference (the target moved there for the
        # veins). The star-park eligibility would gate this on the preference.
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
    if f.parked and bp.star_exp(True, f.floor if f.floor_exact else None, f.count("exp"), f.applied,
                                f.star_exp_min_floor, f.stocks.excess, f.stocks.band):
        return "exp", (f"Grainbow hunting on a star floor {f.floor}: Exp in excess "
                       f"({f.count('exp')} charges, from floor {f.star_exp_min_floor})")
    early = {name: f.count(name) for name in EARLY}
    pick = bp.hunt_bomb(early, f.applied, f.stocks.excess, f.stocks.band)
    if pick == OFF:
        # Owner 2026-12-15: never off while a bomb can fire. The Grainbow run
        # forces the slot off itself before its own bombs (grainbow_fire);
        # destructive bombs stay out of the hunt.
        alt = fallback_pick(f, exclude=("destruct",))
        if alt:
            return alt, f"Grainbow hunting: no Transmuter in excess, fallback {alt} has charges"
    return pick, f"Grainbow hunting: {pick} (the Transmuter in excess, else the fallback)"


def _excess_resource_pick(f):
    """The most valuable resource bomb in excess, from the strategy's own
    order (owner 2026-12-12, 3b group C1: on a contract floor switch the slot
    to the excess stock whatever is firing; the deep order lists the
    Transmuter before Plenty). A preset that orders Plenty first keeps that."""
    for item in f.order:
        bomb, stock = facts.entry(item)
        if stock != facts.EXCESS:
            continue
        if bomb in EARLY and _resource_eligible(f, bomb, stock):
            return bomb
        if bomb == "resource":                       # the preset's generic row
            pick = _resource_pick(f, stock)
            if pick:
                return pick
    return None


def _contract_row(f):
    if f.floor_exact and f.floor is not None and f.floor >= f.destruct_floor \
            and f.applied in ("mega", "infinity", "founders"):
        return f.applied, f"contract floor: the applied destructive bomb {f.applied} keeps it"
    pick = _excess_resource_pick(f)
    if pick:
        return pick, (f"contract floor: the resource bomb in excess takes the floor "
                      f"({pick}, Plenty {f.count('plenty')}, Transmuter {f.count('transmuter')})")
    pick = _resource_pick(f, facts.AVAILABLE)
    if pick:
        return pick, (f"contract floor: the resource bomb keeps the floor "
                      f"({pick}, Plenty {f.count('plenty')}, Transmuter {f.count('transmuter')})")
    return None, None


def _excess_pick(f):
    """The value order's first entry that fires on an in-excess stock, i.e.
    what the order (and C1's contract pick) would take before row 6."""
    for item in f.order:
        bomb, stock = facts.entry(item)
        if stock != facts.EXCESS:
            continue
        pick = _entry_pick(f, item)
        if pick:
            return pick
    return None


def _plenty_first(f):
    """Owner 2026-12-13 (PLENTY_FIRST, deep runs): the Bomb of Plenty can
    fire and the value order ranks it, so the Veinmorpher's own rows give way
    to the value order (review P2, PR #33: a preset whose order has no Plenty
    entry keeps them, or neither bomb would fire). Target farming and
    Grainbow hunting keep their own picks."""
    return (bool(f.cfg.get("plenty_first")) and not f.prestige and facts.plenty_ranked(f.order)
            and "plenty" in (_entry_pick(f, ("plenty", facts.EXCESS)),
                             _entry_pick(f, ("plenty", facts.AVAILABLE))))   # excess fires on any floor


def _star_vein_row(f):
    """The Veinmorpher's own answer, before the value rows: owner 2026-12-06
    (`bp.veinmorph`) and `f302dcb` (STAR_PREFER_ZONE) - in excess on any floor,
    and below excess inside the star tracking preference, up to veins_unlocked_to
    and from VEINMORPH_MIN_FLOOR, with buffered charges. `_vein_eligible` is
    the live picker (`floors.vein_prefer` -> `bp.veinmorph`), so this row
    cannot drift from it. Without it a below-excess Veinmorpher lost to the
    value order's *available* resource entries on a preferred star floor
    (journal 2026-12-12c: 149 checks where the legacy chain kept the
    Veinmorpher below its excess). C2 (owner 2026-12-12, decided) keeps an
    in-excess resource bomb ahead of it, so the row answers only where the
    order has no excess entry. The contract row stays above it: an excess
    Veinmorpher pre-empting a contract hold is the phase 4a activity order."""
    if not _vein_eligible(f, None):
        return None, None
    if _plenty_first(f):
        return None, None
    if _excess_pick(f) is not None:
        # Owner 2026-12-12 (3c-C2, decided): a resource bomb in excess wins
        # over the below-excess Veinmorpher on a preferred star floor - today's
        # actuated behaviour. Exp below EXP_MIN_FLOOR is guard 7's business.
        return None, None
    if f.prestige and _exp_eligible(f, None):
        # Owner 2026-12-10: on a prestige run whose Exp is first, an Exp that
        # can fire takes the slot over the Veinmorpher (`bp.exp_over_vein`);
        # the same exception the vein-spend row carries.
        return None, None
    count = f.count("veinmorph")
    if f.level("veinmorph") == facts.EXCESS:
        return "veinmorph", (f"Veinmorpher on auto-fire: the stock is in excess "
                             f"({count} charges)")
    if not bp.in_prefer(f.cfg.get("star_prefer"), f.floor):
        return "veinmorph", (f"Veinmorpher on auto-fire: floor {f.floor}, {count} charges "
                             f"(no charge saving)")
    return "veinmorph", (f"Veinmorpher on auto-fire: floor {f.floor}, {count} charges "
                         f"(star preference {bp.prefer_text(f.cfg.get('star_prefer'))})")


def _park_vein_eligible(f, need):
    """The park order's Veinmorpher: on a star park it fires while it has
    charges, on any floor up to STAR_MAX_FLOOR (live `star_park_bomb`, owner
    2026-12-09 / 2026-12-11; the star itself is the reason to be there). The
    general `_vein_eligible` also wants excess or the star preference zone,
    which turned auto-fire off on every park outside that zone (2026-12-15:
    pets parks on floors 27-29, Veinmorpher 1725 < excess 2000, zone cloud
    31-36 -> "park order off -> off" while legacy fired the Veinmorpher).
    An entry with an explicit stock level keeps the general rule."""
    if need is not None:
        return _vein_eligible(f, need)
    level = f.level("veinmorph")
    if level == facts.UNKNOWN:
        return f.applied == "veinmorph"
    if level == facts.EMPTY:
        return False
    cap = f.cfg.get("star_max_floor")
    if f.floor_exact and f.floor is not None and cap is not None and f.floor > cap:
        return False
    return True


def _park_row(f):
    if f.activity not in ("star_park", "star_follow") or not f.park:
        return None, None
    for item in f.park:
        bomb, stock = facts.entry(item)
        if bomb == "veinmorph":
            pick = "veinmorph" if _park_vein_eligible(f, stock) else None
        else:
            pick = _entry_pick(f, item)
        if pick:
            return pick, f"star floor: park order {_describe(item)} -> {pick}"
    return None, None


def _value_rows(f):
    for item in f.order:
        pick = _entry_pick(f, item)
        if pick:
            return pick, f"value order: {_describe(item)} -> {pick}"
    pick = fallback_pick(f)
    if pick:
        return pick, f"fallback: nothing in the order applies, {pick} has charges"
    return OFF, "nothing applies and no bomb can fire here: off"


# The fallback's ranking (owner 2026-12-15: never off while a bomb has charges).
FALLBACK_ORDER = ("veinmorph", "resource", "exp", "destruct")


def fallback_pick(f, exclude=()):
    """Owner 2026-12-15: "there should be no situation where there is no bomb
    to choose"; bomb scarcity is solved, so the slot goes to the most valuable
    bomb that has charges. It runs only after every row and the strategy's
    order had their chance, so it has its own ranking (FALLBACK_ORDER):
    the Veinmorpher, the resource bombs, then Exp (whose start floor the
    order already passed over, owner decision b), then destructive bombs;
    the first that has charges and may fire on this floor. Value rules stay: Exp
    from EXP_MIN_FLOOR and behind the Exp Gain gate, the Veinmorpher up to
    STAR_MAX_FLOOR, destructive bombs from the destruct floor, resource bombs
    not while a target banks them or with resource bombs switched off. None
    when no bomb qualifies (all empty, or none may fire here)."""
    for bomb in FALLBACK_ORDER:
        if bomb in exclude:
            continue
        pick = _has_charges_pick(f, bomb)
        if pick:
            return pick
    return None


def _has_charges_pick(f, bomb):
    if bomb == "veinmorph":
        return "veinmorph" if _park_vein_eligible(f, None) else None
    if bomb == "exp":
        return "exp" if _exp_has_charges(f) else None
    if bomb == "resource":
        candidates = [name for name in _fallback_resources(f)
                      if _resource_eligible(f, name, facts.AVAILABLE)]
        if not candidates:
            return None
        if f.applied in candidates:
            return f.applied
        return max(candidates, key=lambda name: f.count(name) if f.count(name) is not None else -1)
    if bomb == "destruct":
        return _destruct_pick(f)
    return None


def _fallback_resources(f):
    """DEEP_RESOURCE_BOMBS `plenty` never fires the Transmuter in a run that
    does not prestige (live `5bd9c50`, `facts.value_order`)."""
    if not f.prestige and bp.resource_fallback(f.cfg.get("deep_resource_bombs")) == "plenty":
        return ("plenty",)
    return EARLY


def _exp_has_charges(f):
    """Exp with any charges where its value rules allow it: a known floor
    (or the strategy's allowed guess), the Exp Gain gate, and EXP_MIN_FLOOR /
    the preset minimum. The stock tiers (`from_floor`, `excess_from_floor`)
    are a scarcity rule and do not apply to the fallback."""
    level = f.level("exp")
    if level == facts.UNKNOWN:
        return f.applied == "exp"
    if level == facts.EMPTY:
        return False
    floor = _exp_floor(f)
    if floor is None or not _exp_gate(f):
        return False
    return floor >= guards.exp_floor_limit(f)


def _exp_gain_plenty_row(f):
    """Owner 2026-12-15: "Switch plenty back to being on for W2 until after
    the exp levels are purchased." On an exactly read World 2 floor of a run
    that prestiges, while the strategy's Exp Gain gate (`after_exp_gain`) is
    closed, Plenty goes on auto-fire ahead of the Veinmorpher and the star
    park order. World 2 buying is bar-limited, not gold-limited, and runs
    with Plenty minutes on World 2 bought 20-35 more World 2 levels from
    minute 16 on (docs/DEVELOPMENT_NOTES.md, 2026-12-15). The old
    `floors.econ_override` (2026-12-09) never fired it over the Veinmorpher,
    and the phase 3 table dropped it. Plenty must be eligible as an
    available resource bomb (resource bombs on, below the destruct floor; an
    armed target no longer banks the charges, owner 2026-12-27); a strategy
    without the gate (Happy-Bot) is unaffected,
    and the 3x Experience buff row still fires Exp after it."""
    after = facts._int(f.exp.get("after_exp_gain"), 0)
    if after <= 0 or not f.prestige or _exp_gate(f):
        return None, None
    if not f.floor_exact or f.floor is None or f.floor < WORLD2_FIRST:
        return None, None
    if not _resource_eligible(f, "plenty", facts.AVAILABLE):
        return None, None
    level = f.cfg.get("exp_gain_level")
    return "plenty", (f"Plenty until Exp Gain {after}: World 2 floor {f.floor}, Exp Gain "
                      f"{'unread' if level is None else level}/{after} ({f.count('plenty')} charges)")


def _lower_rows(f):
    if f.activity == "delve":                    # Deep Delve claims the floor
        pick, reason = _contract_row(f)
        if pick is not None:
            return pick, reason
    pick, reason = _exp_gain_plenty_row(f)
    if pick is not None:
        return pick, reason
    if f.activity == "vein_spend" and _vein_eligible(f, facts.EXCESS) \
            and not (f.prestige and _exp_eligible(f, None)) and not _plenty_first(f):
        # Owner c / 2026-12-09: an excess Veinmorpher pre-empts the contract
        # hold and the value order (also a prestige order whose Exp is first),
        # except after Exp Gain was reached (owner 2026-12-10: Exp replaces
        # the Veinmorpher once the gate is open and Exp has charges).
        return "veinmorph", (f"vein spend: the Veinmorpher is in excess "
                             f"({f.count('veinmorph')} charges)")
    pick, reason = _star_vein_row(f)
    if pick is not None:
        return pick, reason
    pick, reason = _park_row(f)
    if pick is not None:
        return pick, reason
    return _value_rows(f)


FORCE_BESIDE = ("delve",)   # claims that may coexist with the forced hold
HOLD_MODES = hold_bands.MODES[:3]   # long, pulse, alternate: Plenty in the slot, the Transmuter held
RESOURCE_PICKS = hold_bands.RESOURCE_PICKS


def _forced_hold(f):
    """The forced hold (TRANSMUTE_HOLD_FORCE hold_floor) applies: the miner is
    parked for good on a hold floor in a run that does not prestige, and
    nothing but the contract claim stands above it. The force is the FORCE
    trial's switch, so it only widens the pick on the hold floor; it neither
    enables the hold with the setting off nor suspends it elsewhere (legacy
    `_transmute_force_here` and `transmute_hold_pick(on=..., force=...)`, which
    excluded prestige runs). Requiring the top claim to be `hold` made the
    force inert as soon as a contract hold outranked it (design #7 above #8),
    which is the live configuration; see FORCE_BESIDE."""
    if str(f.cfg.get("transmute_hold_force", "off")).lower() != "hold_floor":
        return False
    if f.prestige:
        return False
    return "hold" in f.claims and set(f.claims) <= set(FORCE_BESIDE) | {"hold"}


def hold_mode(f):
    """The hold mode on this floor (features/policy/hold_bands.py, the one
    resolver the legacy chain, the drone and Chain rows and the worker share):
    off | long | pulse | alternate | inverted. TRANSMUTE_HOLD is the master
    switch; TRANSMUTE_HOLD_BANDS (or the legacy TRANSMUTE_HOLD_MIN_FLOOR)
    picks the mode per read floor."""
    return hold_bands.hold_mode_for(f.floor, f.floor_exact, f.cfg)


# Owner 2026-12-16: the Transmuter pulse (long / pulse / alternate) also runs
# while the Veinmorpher is the auto-fire bomb, not only Plenty. Owner
# 2026-12-20: it runs beside any bomb on auto-fire except the Transmuter itself.
HOLD_SLOTS = ("plenty", "veinmorph", "exp", "mega", "infinity", "founders")


def _hold_applies(f, mode=None, slot=None):
    """The hold's own conditions (owner 2026-12-12, TRANSMUTE_HOLD): the
    floor's band names a mode, the miner is not hunting, and on a guessed
    floor the slot already fires that mode's slot bomb (Plenty for long, the
    Transmuter for inverted). long / pulse / alternate also need Plenty and
    the Transmuter stocked; inverted checks its own pair (`_inverted_hand`).
    The pick conditions are the caller's; the force switch only widens them
    (`_forced_hold`).

    Owner 2026-12-12 (live da87107): the worker holds the Transmuter only
    from TRANSMUTE_HOLD_MIN_FLOOR (60), so the swap belongs to those floors
    only; below them, and on a guessed floor, the rule that picked keeps its
    bomb. The bands carry that minimum; "1:pulse" is the live value
    (owner 2026-12-26: pulse on every floor, the `long` mode retired)."""
    mode = hold_mode(f) if mode is None else mode
    if mode not in hold_bands.MODES:
        return False
    if f.hunting is not False:
        return False
    slot = hold_bands.SLOT_BOMB[mode] if slot is None else slot
    if mode != "inverted":
        start = f.stocks.start
        # A slot bomb whose count the facts do not track (Founders) is judged
        # by the worker's frame (that bomb on auto-fire), not by a stock.
        slot_ok = slot not in facts.BOMBS or hold_bands.stocked(f.count(slot), start, f.hold_running)
        if not (slot_ok and hold_bands.stocked(f.count("transmuter"), start, f.hold_running)):
            return False
    if not f.floor_exact and f.applied != slot:
        return False
    return True


def _inverted_hand(f, pick, force):
    """The hand bomb for this pick on an inverted floor, or None
    (hold_bands.inverted_hand with this check's counts)."""
    return hold_bands.inverted_hand(
        pick, choice=f.cfg.get("transmute_hold_hand_bomb", "plenty"), plenty=f.count("plenty"),
        transmuter=f.count("transmuter"), vein=f.count("veinmorph"), forced=force,
        start=f.stocks.start, running=f.hold_running)


def _pulsed_on_auto(f, pick, reason, force):
    """Owner 2026-12-13: on a transmute+pulse floor whose Transmuter is short
    (below stocks.start, or out while the hold ran), the bomb the hold pulses
    goes on auto-fire at once instead of waiting for another row to pick it.
    Unchanged when the Transmuter has its charges (the hold row decides) or
    the pulsed bomb is short too."""
    trans = f.count("transmuter")
    if trans is None or hold_bands.stocked(trans, f.stocks.start, f.hold_running):
        return pick, reason
    bomb = hold_bands.pulsed_bomb(
        pick, choice=f.cfg.get("transmute_hold_hand_bomb", "plenty"), plenty=f.count("plenty"),
        vein=f.count("veinmorph"), forced=force, start=f.stocks.start, running=f.hold_running)
    if bomb is None or bomb == pick:
        return pick, reason
    return bomb, (f"transmute+pulse: the Transmuter is short ({trans} charges), "
                  f"{bomb} on auto-fire (picked {pick})")


def _transmute_hold(f, pick, reason):
    """The hold rows, by the floor's band mode. long / pulse / alternate:
    wherever a resource bomb is the pick and both stocks have charges, Plenty
    goes on auto-fire and the Transmuter is held. inverted (docs/INVERTED_HOLD.md
    section 5): the Transmuter goes on auto-fire and the hand bomb is pressed;
    resource picks press Plenty (the Veinmorpher with HAND_BOMB veinmorph), a
    Veinmorpher pick presses the Veinmorpher with HAND_BOMB veinmorph or auto
    (owner 2026-12-12) and otherwise stays on auto-fire. The firing itself is
    features/transmute_hold.py's worker, not the table (`hand` names that
    input)."""
    mode = hold_mode(f)
    force = _forced_hold(f)
    if not _hold_applies(f, mode):
        return pick, reason
    if mode == "inverted":
        bomb = _inverted_hand(f, pick, force)
        if bomb is None:
            return _pulsed_on_auto(f, pick, reason, force)
        if pick == "transmuter":
            return pick, reason
        return "transmuter", (f"transmute+pulse: the Transmuter on auto-fire, "
                              f"{bomb} pressed (picked {pick}; {f.count('transmuter')} / "
                              f"{f.count(bomb)} charges)")
    if not force and pick not in RESOURCE_PICKS:
        return pick, reason
    if force and pick in (None, "pulse"):
        return pick, reason
    if pick == "plenty":
        return pick, reason
    return "plenty", (f"transmute hold: Plenty on auto-fire, the Transmuter held "
                      f"({f.count('plenty')} / {f.count('transmuter')} charges)")


def _pick_before_hold(f):
    """The rows' pick before the hold rows, with guard 7's substitute already
    applied, or None where the hold does not reshape the pick (prestige's
    forced bomb, Grainbow hunting). Pure; `hand` re-asks it so the hand follows
    the pick that the hold reshaped."""
    if f.activity == "prestige" or (f.activity == "rainbow" and f.hunting is True):
        return None
    if f.activity == "target_farm":
        pick = _farm_row(f)[0]
    else:
        pick = _lower_rows(f)[0]
    return _guard7_pick(f, pick)


def hand(f, bomb):
    """The background input the decision adds beside the auto-fire slot, or
    None: `{"bomb": name, "style": "hold" | "press"}`, journaled with the
    decision.

    long / pulse / alternate: Plenty in the slot and {"bomb": "transmuter",
    "style": "hold"}. inverted: the Transmuter in the slot and
    {"bomb": "plenty" | "veinmorph", "style": "press"}, the hand bomb the
    hold row chose for the rows' pick; none while the prestige's forced bomb
    decides (the Transmuter it forces is the prestige's, not the hold's).
    """
    mode = hold_mode(f)
    if mode not in hold_bands.MODES:
        return None
    slots = (hold_bands.SLOT_BOMB[mode],) if mode == "inverted" else HOLD_SLOTS
    if bomb not in slots or not _hold_applies(f, mode, bomb):
        return None
    if mode == "inverted":
        # `_pick_before_hold` already carries guard 7's substitute (audit N3),
        # so the hand follows the substitute the hold reshaped, also when the
        # caller hands in facts that still name Exp.
        pick = _pick_before_hold(f)
        if pick is None:
            return None
        hand_bomb = _inverted_hand(f, pick, _forced_hold(f))
        return {"bomb": hand_bomb, "style": "press"} if hand_bomb else None
    return {"bomb": "transmuter", "style": "hold"}


def _buff_row(f, pick, reason):
    """The 3x Experience buff (owner g/h), skipped below EXP_MIN_FLOOR: live
    leaves the choice alone there (`not exp_floor_blocked(exact or guess)`,
    the 2026-12-12 23:36 fix after the buff's blocked Exp fell back to "off"
    on star floor 46), so the row must not fire and let guard 7 substitute."""
    if not f.exp_buff or not bool(f.cfg.get("exp_buff_autofire", True)):
        return pick, reason
    limit = guards.exp_floor_limit(f)
    if limit and f.floor is not None and int(f.floor) < limit:
        return pick, reason
    bomb, why = bp.exp_buff_fire(pick if pick is not None else OFF, active=True,
                                 exp_count=f.count("exp"), applied=f.applied,
                                 ex=f.stocks.excess, ex_range=f.stocks.band,
                                 farming=(f.activity == "target_farm"), hunting=f.hunting,
                                 floor=f.floor if f.floor_exact else None,
                                 destruct_floor=f.destruct_floor, prestige=f.prestige,
                                 min_floor=int(f.exp.get("min_floor") or 0))
    return (bomb, why) if why else (pick, reason)


def _prestige_row(f):
    """Row 1. The forced bomb and the preset's `before_prestige` are workflow
    data, so both are validated here (review follow-up 1, m5): an unknown name
    would otherwise reach the actuation and raise there, one logged error per
    check. An unknown name reads as off, which keeps the slot."""
    if f.forced:
        if f.forced not in VALID:
            return OFF, f"prestige in progress: the workflow forces the unknown bomb {f.forced!r}"
        return f.forced, f"prestige in progress: the workflow forces {f.forced}"
    before = (f.strategy.get("buy") or {}).get("before_prestige") or []
    for bomb in before:
        if bomb in VALID:
            return bomb, f"prestige in progress: before_prestige {bomb}"
    if before:
        return OFF, f"prestige in progress: before_prestige {before[0]!r} cannot be actuated"
    return OFF, "prestige in progress: no before_prestige bomb"


def _guard7_pick(f, pick):
    """Guard 7's substitute for `pick`, or `pick` itself: the owner's rule
    (`guards.exp_floor_substitute`), applied *before* the transmute hold rows
    so the hold reshapes the substitute and `hand` follows it (audit B4,
    corrected by review follow-up N3). This is the same answer the post-hold
    guard produced on `fa1fe92`; only its position moved. Returns the pick
    only: the caller adds the reason."""
    if not guards.exp_floor_blocks(f, pick):
        return pick
    return guards.exp_floor_substitute(f, pick, "")[0]


def _below_the_exp_floor(f, bomb, reason):
    """Guard 7 before the hold rows (audit B4): an Exp pick below the limit
    becomes guard 7's own substitute (the Veinmorpher when its row qualifies,
    else the resource bomb, else off) *before* the transmute hold rows, so a
    resource substitute gets the hold's answer and hand (an inverted band
    keeps its press) instead of the post-hold substitute overriding the hold.
    The substitute rule is the owner's, unchanged (`guards.exp_floor_substitute`);
    it is not a re-pick from the order (review follow-up N3). Guard 7 in
    `guards` stays as the net for a caller that applies the guards directly."""
    if not guards.exp_floor_blocks(f, bomb):
        return bomb, reason
    return guards.exp_floor_substitute(f, bomb, f"{reason} (before the hold rows)")


def judge(beliefs, strategy=None, now=None, forced=None):
    """(bomb, reason, facts) from the auto-fire table, guards last.

    Phase 3c: this is the decision itself. `facts` is returned so the caller
    can log the activity without rebuilding it. Pure: reads only the beliefs
    and the strategy record. A malformed strategy raises here; the arbiter
    catches it and keeps the applied bomb (fail closed).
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
        real, f = f, abundant(f)
        bomb, reason = _lower_rows(f)
        bomb, reason = _below_the_exp_floor(f, bomb, reason)
        bomb, reason = _transmute_hold(f, bomb, reason)
        bomb, reason = _buff_row(real, bomb, reason)
    return guards.apply(f, bomb, reason), f


# Owner 2026-12-16: "remove the charge saving" (bomb scarcity is solved, the
# slot is about value). The value rows' view: a stock with any charges is
# available (no `stocks.start` threshold, no start buffer), and the rules
# keyed on a charge count see abundant stocks - the Veinmorpher fires
# outside the star preference below its excess, and Exp starts from the
# excess tier's floor (`excess_from_floor`; EXP_MIN_FLOOR and the Exp Gain
# gate stay). "In excess" keeps its real meaning (a stock that would be
# wasted): the order's excess entries and the overflow exceptions (past the
# destruct floor, below VEINMORPH_MIN_FLOOR) still need the real excess. The
# activity claims (floor moves, `vein_spend`) were built from the real
# stocks and are unchanged; target farming, Grainbow hunting (owner: leave
# as is) and the 3x Experience buff keep their own stock rules, which pick
# between bombs rather than save charges; so does the transmute hold's start.
ABUNDANT = facts.Stocks(start=1, excess=1, band=0)


def abundant(f):
    import dataclasses
    levels = {name: (facts.AVAILABLE if level == facts.EMPTY and (f.count(name) or 0) > 0 else level)
              for name, level in f.levels.items()}
    # resource_min: the step's charge threshold for the resource fallback
    # The transmute hold keeps the real `stocks.start` (owner 2026-12-13: a
    # hold needs that many charges on both stocks to begin; a firing
    # mechanic, not charge saving). Only the hold rows read `stocks.start`.
    stocks = dataclasses.replace(ABUNDANT, start=f.stocks.start)
    return dataclasses.replace(f, stocks=stocks, levels=levels, cfg={**f.cfg, "resource_min": None})


def table(beliefs, strategy=None, now=None, forced=None):
    """(bomb, reason) from the auto-fire table; `judge` when the caller also
    needs the facts."""
    (bomb, reason), _f = judge(beliefs, strategy, now=now, forced=forced)
    return bomb, reason
