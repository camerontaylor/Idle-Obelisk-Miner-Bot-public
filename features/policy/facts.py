# features/policy/facts.py - the named facts the decision tables read
"""The shared vocabulary of the decision tables (docs/ARCHITECTURE_PROPOSAL.md
sections 4 and 7): one place that turns the beliefs and the strategy record
into the facts every row conditions on, so a new condition is a new fact
rather than a new mode check.

The auto-fire table has actuated since phase 3c, and the Chain, drone, suit
and mine-hold tables since phase 4c. This module is pure: it reads only
`beliefs` (features/beliefs.py) and the strategy record (a dict as
`features/policy/strategy.Strategy.as_dict()` returns it, or the record
itself). It never reads settings, never taps and keeps no memory. The stock
level hysteresis is seeded from the bomb that is firing (`applied`), which the
screen confirmed in the last check (guard 4 in design 7.8).

The facts:

- `floor`, `floor_exact`: the miner's floor, exact only when detect_floor
  knew it (a guess may only keep or switch off, guard 1).
- `applied`, `applied_exact`: the bomb in the auto-fire slot; the screen is
  the truth when it was read.
- `stocks`, `levels`, `counts`: the four stock levels (design 4) per bomb,
  from `stocks.excess` and `stocks.band`. `unknown` is never `empty`.
- `exp_buff`: the Elixir 3x Experience buff shows.
- `hunting`: Grainbow hunting: True, False, or None when the floor is a guess.
- `plenty_firing`: the Bomb of Plenty is the auto-fire bomb, or the farm
  pulse fires it (owner decision j: Midas while Plenty is in use).
- `veinmorph_in_use`, `transmuter_in_use`: the Veinmorpher or the Transmuter
  is the auto-fire bomb (phase 4d protocol conditions; a vein target pulses
  the Veinmorpher, so its slot is the bomb in use).
- `golden_clear`: a golden rainbow floor is being cleared (the Grainbow run
  sets it; owner decision j row 1).
- `crit_floor`: the floor has a crit requirement (a Game fact, ore_map).
- `activity`, `claims`: which activity claims the miner, highest first, from
  today's flags. `features/policy/activities.py` derives the same order from the
  strategy (the two derivations coexist, audit A1). The
  Veinmorpher excess latch (`cfg["vein_excess"]` from
  `floors.vein_excess_peek()`) is preferred over the stock level so a latched
  excess below the count still pre-empts `delve` (owner 2026-12-12).
- `order`, `park`, `exp`: the strategy's bomb data. `order` is what the
  value rows read: for a run that does not prestige it is the strategy's
  order with the DEEP_RESOURCE_BOMBS rank and the Exp entries dropped below
  EXP_MIN_FLOOR (`value_order`, live `5bd9c50`).
- `forced`: the prestige workflow's forced bomb (row 1's input).
- `away`: a workflow is about to leave the mine screen (menus, shop, bag,
  contracts); the drone right-toggle row runs the drones then (owner
  2026-12-12). The leave hook (features/floors.resume_drones_for_leaving)
  supplies it; the floor check passes False.
- `hold_mode`: the transmute hold in force on the read floor ("off", or the
  configured kind such as "pulse"); the drone right toggle's inverted-hold row
  reads it. `features/floors.transmute_hold_mode(floor)` supplies it.

`activity` derives the design's nine activities from today's flags: the
prestige workflow's forced bomb, an armed target, Grainbow hunting, a star
park (buff) or star follow, a Veinmorpher in excess (the phase 4 `vein_spend`
placeholder, which also implements owner decision c: an excess Veinmorpher
pre-empts a contract hold), a contract floor hold with Deep Delve live, a
DEEP_HOLD_FLOOR / climb-floor hold, else the climb. The hold floors are not
star floors (owner decision a).
"""
from dataclasses import dataclass, field

from features import bomb_policy as bp

UNKNOWN = "unknown"
EMPTY = "empty"
AVAILABLE = "available"
EXCESS = "excess"
LEVEL_RANK = {UNKNOWN: 0, EMPTY: 1, AVAILABLE: 2, EXCESS: 3}
EARLY = ("plenty", "transmuter")
BOMBS = ("exp", "plenty", "transmuter", "mega", "infinity", "veinmorph")
DESTRUCT = ("mega", "infinity")
# Bombs the screen templates cannot count: only destructive picks, never a
# stock guard (review follow-up 1, F1).
UNTRACKED = ("founders",)
# The design's activity priority, highest first (section 6).
ACTIVITY_ORDER = ("prestige", "target_farm", "rainbow", "star_park", "vein_spend",
                  "star_follow", "delve", "hold", "climb")
# The rules that prestige (config/strategies.PRESTIGE_RULES without "never").
PRESTIGE_RULES = ("level", "xp")


def is_prestige(rule) -> bool:
    """One definition of "this run prestiges" (audit B8). `Facts.prestige`
    tested `rule in ("level", "xp")` while `build` passed `rule != "never"`
    to `value_order`; both agree for every valid rule, but a fourth rule would
    have split them."""
    return str(rule or "never") in PRESTIGE_RULES


def _v(beliefs, key, default=None):
    b = beliefs.get(key)
    return default if b is None or b.value is None else b.value


def _fresh(beliefs, key):
    """The value when the belief is exact, else None (an old read is unknown)."""
    b = beliefs.get(key)
    return b.value if b is not None and b.exact else None


def strategy_view(strategy):
    """The strategy as a plain dict, from a dict, a Strategy record or None."""
    if strategy is None:
        return {}
    if isinstance(strategy, dict):
        return strategy
    as_dict = getattr(strategy, "as_dict", None)
    return as_dict() if callable(as_dict) else {}


def _mapping(value):
    """A nested strategy value as a dict; malformed data reads as empty (F2)."""
    return value if isinstance(value, dict) else {}


def entry(entry):
    """One bomb entry as (bomb, stock). Accepts a tuple, a list or a dict."""
    if isinstance(entry, str):
        return entry, None
    if isinstance(entry, dict):
        return entry.get("bomb"), entry.get("stock")
    if isinstance(entry, (tuple, list)) and entry:
        return entry[0], (entry[1] if len(entry) > 1 else None)
    return None, None


@dataclass(frozen=True)
class Stocks:
    """The stock thresholds (design section 4). `stocks.excess` and
    `stocks.band` are the general counts; `stocks.start` is the available
    threshold; `overrides` optionally gives one bomb its own excess count."""
    start: int = 100
    excess: int = 1050
    band: int = 100
    overrides: dict = field(default_factory=dict)

    def excess_for(self, bomb):
        """The excess count for one bomb (the general count when it has no
        override)."""
        try:
            return int(self.overrides.get(bomb, self.excess))
        except (TypeError, ValueError):
            return self.excess

    @classmethod
    def from_cfg(cls, cfg):
        def number(key, default):
            try:
                return max(0, int(cfg.get(key, default)))
            except (TypeError, ValueError):
                return default
        excess = number("excess", 1050)
        band = number("excess_range", 100)
        start = number("stocks_start", band)
        overrides = {}
        raw = cfg.get("stocks_overrides") or {}
        if isinstance(raw, str):
            for part in raw.split(","):
                name, sep, value = part.partition("=")
                try:
                    overrides[name.strip().lower()] = max(0, int(value))
                except (TypeError, ValueError):
                    continue
        elif isinstance(raw, dict):
            for name, value in raw.items():
                try:
                    overrides[str(name).strip().lower()] = max(0, int(value))
                except (TypeError, ValueError):
                    continue
        return cls(start=start, excess=excess, band=band, overrides=overrides)


def stock_level(count, firing, stocks, bomb=None):
    """`unknown` (no fresh count), `excess` (from the bomb's excess count,
    kept down to `excess - band` once firing), `available` (from `start`, kept
    down to 0 once firing) or `empty`."""
    if count is None:
        return UNKNOWN
    excess = stocks.excess_for(bomb)
    if count >= (excess - stocks.band if firing else excess):
        return EXCESS
    if count > 0 and (firing or count >= stocks.start):
        return AVAILABLE
    return EMPTY


def at_least(level, need):
    """Whether `level` reaches `need` (None means no level is required)."""
    if not need:
        return level != UNKNOWN
    return LEVEL_RANK.get(level, 0) >= LEVEL_RANK.get(need, 0)


@dataclass(frozen=True)
class Facts:
    floor: object = None
    floor_exact: bool = False
    applied: object = None
    applied_exact: bool = False
    stocks: Stocks = field(default_factory=Stocks)
    counts: dict = field(default_factory=dict)
    levels: dict = field(default_factory=dict)
    exp_buff: bool = False
    hunting: object = None
    plenty_firing: bool = False
    golden_clear: bool = False
    crit_floor: bool = False
    activity: str = "climb"
    claims: tuple = ()
    order: tuple = ()
    park: tuple = ()
    exp: dict = field(default_factory=dict)
    forced: object = None
    cfg: dict = field(default_factory=dict)
    strategy: dict = field(default_factory=dict)
    paused: bool = False
    saving: str = ""
    parked: bool = False
    delve_live: bool = False
    target_floor: object = None
    target_veins: bool = False
    target_ore: bool = False
    away: bool = False          # a workflow is about to leave the mine screen
    hold_mode: str = "off"      # the transmute hold in force on this floor
    hold_running: bool = False  # the previous decision carried a hold hand (stocks.start, owner 2026-12-13)
    pulse_bomb: object = None   # the bomb transmute+pulse pulses by hand while it runs (suits, owner 2026-12-13)
    # Owner 2026-12-20: the floor claim has floor Auto on (climbing) or delves:
    # the drones run. Set only by the live floor check (features/floors.py).
    auto_floor: bool = False

    @property
    def prestige(self):
        return is_prestige((self.strategy.get("prestige") or {}).get("rule", "never"))

    @property
    def rainbow(self):
        """Grainbow hunting is switched on (the strategy's rainbow activity)."""
        activities = self.strategy.get("activities")
        if isinstance(activities, dict):
            return activities.get("rainbow") is True
        return "rainbow" in (activities or ())

    @property
    def destruct_floor(self):
        """The floor from which Mega / Infinity replace the resource bombs.
        Already resolved against BOMB_DESTRUCT_ON by
        `features.floors.destruct_floor()`, so with the switch off this is
        floors.DESTRUCT_OFF and every comparison against it is False."""
        return _int(self.cfg.get("destruct_floor"), 90)

    @property
    def deep_floor(self):
        """Where the deep part of a run begins: BOMB_DESTRUCT_FLOOR itself,
        which BOMB_DESTRUCT_ON does not move. Falls back to `destruct_floor`
        so a cfg written before 2026-12-27 keeps its old meaning."""
        value = self.cfg.get("deep_floor")
        return self.destruct_floor if value is None else _int(value, 90)

    @property
    def resource_bombs(self):
        return self.cfg.get("resource_bombs", True) is not False

    @property
    def veinmorph_in_use(self):
        """The Veinmorpher is the auto-fire bomb (a vein target pulses it)."""
        return self.applied == "veinmorph"

    @property
    def plenty_engaged(self):
        """Plenty is in use for the suit rows (owner 2026-12-13): on auto-fire
        (or the farm pulse), or pulsed by hand by transmute+pulse."""
        return bool(self.plenty_firing) or self.pulse_bomb == "plenty"

    @property
    def veinmorph_engaged(self):
        """The Veinmorpher is in use for the suit rows: on auto-fire, or
        pulsed by hand by transmute+pulse (owner 2026-12-13)."""
        return self.veinmorph_in_use or self.pulse_bomb == "veinmorph"

    @property
    def transmuter_in_use(self):
        """The Transmuter is the auto-fire bomb."""
        return self.applied == "transmuter"

    @property
    def mining(self):
        """The value of `bombs.exp`'s floor_estimate_ok (happybot)."""
        return bool(self.exp.get("floor_estimate_ok"))

    def level(self, bomb):
        return self.levels.get(bomb, UNKNOWN)

    def count(self, bomb):
        return self.counts.get(bomb)

    @property
    def star_exp_min_floor(self):
        return _int(self.cfg.get("star_exp_min_floor"), 0)

    @property
    def mine_holds(self):
        return bool(self.cfg.get("mine_holds", False))

    @property
    def mine_holds_bomb_min(self):
        return _int(self.cfg.get("mine_holds_bomb_min"), 300)


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _deep_exp(cfg, floor):
    """Is the Exp Bomb in the deep order here (live `5bd9c50`)? Below
    EXP_MIN_FLOOR it is out, so an Exp stock in excess cannot outrank an
    available resource bomb there. An unknown floor or no limit keeps it, as
    live's `deep_value(floor)` does."""
    limit = _int(cfg.get("exp_min_floor"), 0)
    if not limit or floor is None:
        return True
    return int(floor) >= limit


def plenty_ranked(order):
    """The order has a Bomb of Plenty entry (PLENTY_FIRST applies only then:
    owner 2026-12-13; a preset without one, e.g. farm or platinize with its
    generic `resource` rows, keeps its own order)."""
    return any(entry(item)[0] == "plenty" for item in bomb_entries(order or ()))


def value_order(order, cfg, floor, prestige=False):
    """The value rows' order: the strategy's `bombs.order` with the
    DEEP_RESOURCE_BOMBS choice applied to a run that does not prestige (live
    `5bd9c50`'s deep pick; a prestige order keeps Exp first, owner decision
    b). Below EXP_MIN_FLOOR the Exp entries drop out of the deep order."""
    if prestige:
        return tuple(order)
    return bp.deep_order(order, cfg.get("deep_resource_bombs"),
                         exp=_deep_exp(cfg, floor), plenty_first=bool(cfg.get("plenty_first")))


def _early_counts(beliefs):
    return {name: _fresh(beliefs, f"bombs.{name}") for name in EARLY}


def _counts(beliefs):
    out = {name: _fresh(beliefs, f"bombs.{name}") for name in BOMBS}
    return out


def exp_buff_active(beliefs):
    return bool(_v(beliefs, "exp_buff", False))


def plenty_in_use(cfg, applied, target_floor=None, target_veins=False):
    """The Bomb of Plenty is in use: it is the auto-fire bomb, or the farm
    pulse fires it (owner decision j / plan 11.2). A vein target pulses the
    Veinmorpher, not Plenty (review follow-up 1, F3), so it does not count.
    The one definition `build` and `live` share, so the actuated suit facts
    and the shadow cannot drift (audit B5)."""
    if applied == "plenty":
        return True
    return bool((cfg or {}).get("farm_pulse")) and bool(target_floor) \
        and not bool(target_veins)


def hunting(beliefs, strategy, cfg, now):
    """bp.hunting() against the strategy's `rainbow` activity and the exact
    floor; None while the floor is a guess."""
    activities = set(strategy.get("activities") or [])
    released = now < float(_v(beliefs, "grainbow_release_until", 0.0) or 0.0)
    floor, exact = _floor(beliefs)
    return bp.hunting("rainbow" in activities, released, floor if exact else None,
                      _int(cfg.get("grainbow_max_floor"), 30))


def crit_floor(floor):
    """A floor with a crit requirement (Game fact, game/crit.py)."""
    from game.crit import crit_floor as fact
    return fact(floor)


def _floor(beliefs):
    b = beliefs.get("floor")
    if b is not None and b.exact and b.value is not None:
        return int(b.value), True
    g = beliefs.get("floor_guess")
    return (int(g.value) if g is not None and g.value is not None else None), False


def _applied(beliefs):
    b = beliefs.get("applied")
    if b is None:
        return None, False
    return b.value, bool(b.exact and b.value is not None)


def _delve(beliefs, strategy, cfg, early, stocks):
    activities = set(strategy.get("activities") or [])
    live = bool(_v(beliefs, "delve_live", False))
    return bp.delve_next("delve" in activities, live, early, stocks.excess, stocks.band)


def _hold_floor(cfg):
    """The two hold floors this phase knows: DEEP_HOLD_FLOOR and the climb
    floor (prestige runs). A hold there is not a star floor (decision a)."""
    return tuple(f for f in (_int(cfg.get("deep_hold_floor"), 0),
                             _int(cfg.get("climb_floor"), 0)) if f > 0)


def _switch_on(strategy, name):
    """The strategy's activity switch; a view without activities (the legacy
    adapter, tests) keeps the old flag-derived claim. 2026-12-13 08:52: with
    `activities.vein_spend` off the bomb table still named "vein spend"."""
    activities = (strategy or {}).get("activities")
    if activities is None:
        return True
    if isinstance(activities, dict):
        return activities.get(name) is True
    return name in activities


def _plenty_first_claims(strategy, cfg, levels, floor=None, count=None, saving=""):
    """PLENTY_FIRST (owner 2026-12-13): Plenty is at least available on a deep
    run whose order ranks it, so an excess Veinmorpher claims nothing (the
    table's twin of `activities._plenty_first`; live 2026-12-13 20:59 floor 60
    still claimed vein spend with Plenty 3629 in excess)."""
    if not cfg.get("plenty_first"):
        return False
    view = strategy or {}
    if is_prestige((view.get("prestige") or {}).get("rule", "never")):
        return False
    if not plenty_ranked((view.get("bombs") or {}).get("order")):
        return False
    return plenty_fires_here(levels.get("plenty"), floor, cfg, count, saving)


def _exact_claim_floor(beliefs):
    b = beliefs.get("floor")
    if b is None or not getattr(b, "exact", False) or b.value is None:
        return None
    return _int(b.value, 0) or None


def plenty_fires_here(level, floor, cfg, count=None, saving=""):
    """Plenty at this stock level can fire on `floor` (exact or None), as the
    table's `autofire._resource_eligible` decides (review P3 and CodeRabbit,
    PR #36): never with resource bombs off; in excess on any floor; merely
    available below the destruct floor, or past it with mine holds on and at
    least MINE_HOLDS_BOMB_MIN charges. An armed target no longer banks the
    charges (owner 2026-12-27, `bp.target_banks_charges`)."""
    if cfg.get("resource_bombs", True) is False or bp.target_banks_charges(str(saving or "")):
        return False
    if level == EXCESS:
        return True
    if level != AVAILABLE or floor is None:
        return False
    if int(floor) < _int(cfg.get("destruct_floor"), 90):
        return True
    return (bool(cfg.get("mine_holds", False)) and count is not None
            and count >= _int(cfg.get("mine_holds_bomb_min"), 300))


def _claims(beliefs, strategy, cfg, now, forced, levels, hunted):
    """The activities that claim the miner, highest priority first (design 6)."""
    out = []
    if forced:
        out.append("prestige")
    if _v(beliefs, "target_floor") and not cfg.get("vein_yield"):
        # delve_stars + Veinmorpher in excess: a target yields its floor
        # (owner 2026-12-12, features/floors.vein_yield), so the vein spend
        # claim below fires on that tick.
        out.append("target_farm")
    if hunted is True:
        out.append("rainbow")
    star = bool(_v(beliefs, "star_floor_active", False))
    parked = _v(beliefs, "parked_floor")
    final = bool(_v(beliefs, "parked_final", False))
    # A non-numeric parked floor skips only this claim (review follow-up 1,
    # Muse minor): the rest of the table still answers.
    hold = parked if final and _int(parked, 0) in _hold_floor(cfg) else None
    if star and hold is None:
        out.append("star_follow" if final else "star_park")
    vein_excess = cfg.get("vein_excess")
    if vein_excess is None:
        vein_excess = levels.get("veinmorph") == EXCESS
    if vein_excess and _switch_on(strategy, "vein_spend") and "target_farm" not in out \
            and "rainbow" not in out and "star_park" not in out and "star_follow" not in out \
            and not _plenty_first_claims(strategy, cfg, levels, _exact_claim_floor(beliefs),
                                         _fresh(beliefs, "bombs.plenty"),
                                         str(_v(beliefs, "saving", "") or "")):
        # The phase 4 `vein_spend` placeholder. An excess Veinmorpher
        # pre-empts the next contract hold and does not fire inside one
        # (owner c), so `delve` below is skipped while it is in excess.
        out.append("vein_spend")
    early = _early_counts(beliefs)
    if "vein_spend" not in out and _delve(beliefs, strategy, cfg, early, Stocks.from_cfg(cfg)):
        out.append("delve")
    if star and hold is not None:
        out.append("hold")
    if not out:
        out.append("climb")
    return tuple(sorted(out, key=lambda name: ACTIVITY_ORDER.index(name)
                        if name in ACTIVITY_ORDER else len(ACTIVITY_ORDER)))


def build(beliefs, strategy=None, now=0.0, forced=None):
    """Every fact of the auto-fire table for these beliefs and strategy."""
    strategy = strategy_view(strategy)
    cfg = dict(_v(beliefs, "cfg", {}) or {})
    floor, exact = _floor(beliefs)
    applied, applied_exact = _applied(beliefs)
    stocks = Stocks.from_cfg(cfg)
    counts = _counts(beliefs)
    levels = {name: stock_level(counts.get(name), applied == name, stocks, name) for name in BOMBS}
    hunted = hunting(beliefs, strategy, cfg, now)
    claims = _claims(beliefs, strategy, cfg, now, forced, levels, hunted)
    bombs = _mapping(strategy.get("bombs"))
    exp = _mapping(bombs.get("exp"))
    target_floor = _v(beliefs, "target_floor")
    order = value_order(bomb_entries(bombs.get("order")), cfg, floor,
                        prestige=is_prestige((strategy.get("prestige") or {})
                                             .get("rule", "never")))
    return Facts(
        floor=floor, floor_exact=exact, applied=applied, applied_exact=applied_exact,
        stocks=stocks, counts=counts, levels=levels,
        exp_buff=exp_buff_active(beliefs), hunting=hunted,
        # A vein target pulses the Veinmorpher, not Plenty
        # (review follow-up 1, F3).
        plenty_firing=plenty_in_use(cfg, applied, target_floor,
                                    _v(beliefs, "target_veins", "")),
        crit_floor=crit_floor(floor),
        activity=claims[0], claims=claims,
        order=order,
        park=tuple(bomb_entries(bombs.get("park"))),
        exp=dict(exp), forced=forced, cfg=cfg, strategy=strategy,
        paused=bool(_v(beliefs, "automation_paused", False)),
        saving=str(_v(beliefs, "saving", "") or ""),
        parked=bool(_v(beliefs, "star_floor_active", False)),
        delve_live=bool(_v(beliefs, "delve_live", False)),
        target_floor=target_floor,
        target_veins=bool(_v(beliefs, "target_veins", "")),
        target_ore=bool(_v(beliefs, "target_ore", False)),
        hold_running=bool(_v(beliefs, "hold_running", False)),
        pulse_bomb=_v(beliefs, "hold_pulse"))


def live(floor=None, exact=False, applied=None, hunting=None, strategy=None, cfg=None,
         paused=False, crit=None, target_floor=None, target_veins=False, target_ore=False,
         golden_clear=False, plenty_firing=None, activity="climb", away=False, hold_mode="off",
         pulse_bomb=None, parked=False, auto_floor=False):
    """The facts the Chain, drone and mine-hold tables need, from the values a
    caller already observed (features/floors.py and the Grainbow run). The
    auto-fire table keeps `build()`; this factory is for actuators that hold
    the screen themselves and must not read beliefs again."""
    view = strategy_view(strategy)
    cfg = dict(cfg or {})
    exact = bool(exact and floor is not None)
    return Facts(
        # A guessed floor keeps its number with floor_exact False (as build()
        # does): the suit protocol's guard 1 needs to tell a guess from an
        # unknown floor. Every table checks floor_exact before using it.
        floor=int(floor) if floor is not None else None, floor_exact=exact,
        applied=applied, applied_exact=applied is not None,
        stocks=Stocks.from_cfg(cfg),
        hunting=hunting,
        plenty_firing=(plenty_in_use(cfg, applied, target_floor, target_veins)
                       if plenty_firing is None else bool(plenty_firing)),
        golden_clear=bool(golden_clear),
        crit_floor=crit_floor(floor) if exact and crit is None else bool(crit),
        activity=activity, cfg=cfg, strategy=view, paused=bool(paused),
        target_floor=target_floor, target_veins=bool(target_veins), target_ore=bool(target_ore),
        away=bool(away), hold_mode=str(hold_mode or "off"), pulse_bomb=pulse_bomb,
        parked=bool(parked), auto_floor=bool(auto_floor))


def bomb_entries(value):
    """Normalize a strategy's bomb order: tuples, lists or dicts -> (bomb, stock)."""
    out = []
    for item in value or ():
        bomb, stock = entry(item)
        if bomb:
            out.append((bomb, stock or None))
    return out
