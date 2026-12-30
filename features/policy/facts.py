# features/policy/facts.py - the named facts the decision tables read
"""The shared vocabulary of the decision tables (docs/archive/ARCHITECTURE_PROPOSAL.md
sections 4 and 7): one place that turns the beliefs and the strategy record
into the facts every row conditions on, so a new condition is a new fact
rather than a new mode check.

The readers are the combo rows (`features/policy/combos.py`: the auto-fire
bomb, the Transmuter pulse and the suits), the Chain table, the drone toggle
rows and the mine-hold field. This module is pure: it reads only `beliefs`
(features/beliefs.py) and the strategy record (a dict as
`features/policy/strategy.Strategy.as_dict()` returns it, or the record
itself). It never reads settings, never taps and keeps no memory.

The facts:

- `floor`, `floor_exact`: the miner's floor, exact only when detect_floor
  knew it (a guess may only keep what is there).
- `applied`, `applied_exact`: the bomb in the auto-fire slot; the screen is
  the truth when it was read.
- `stocks`, `counts`: `stocks.start` (a bomb that is not firing is usable for
  a pulse from this many charges) and the last fresh count per bomb. An unread
  count is None, never 0.
- `crit_floor`: the floor has a crit requirement (a Game fact, game/crit.py).
- `paused`: "Pause after current" is set; nothing actuates.
- `target_veins`: an armed target farms its vein zone (the `target_veins`
  combo row instead of `target_ore`).
- `away`: a workflow is about to leave the mine screen (menus, shop, bag,
  contracts); the drone right-toggle row runs the drones then (owner
  2026-12-12). The leave hook (features/floor_drones.resume_drones_for_leaving)
  supplies it; the floor check passes False.
- `hold_running`: the previous decision carried the Transmuter pulse, so its
  stock is spent down to 0 instead of needing `stocks.start` again.
- `auto_floor`: the floor claim the actuator last published has floor Auto
  on (climbing) or delves, so the drones run (belief `auto_floor`).

Who claims the miner is not a fact here: `features/policy/activities.py`
decides it, and the combo rows are chosen from that claim. The old bomb
table's own claim list, its stock levels (excess, available) and its order
went with the old rules (PR 5 of docs/COMBO_ROWS_PLAN.md).
"""
from dataclasses import dataclass, field

BOMBS = ("exp", "plenty", "transmuter", "mega", "infinity", "veinmorph")
# The rules that prestige (config/strategies.PRESTIGE_RULES without "never").
PRESTIGE_RULES = ("level", "xp")


def is_prestige(rule) -> bool:
    """One definition of "this run prestiges" (audit B8)."""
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


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Stocks:
    """`start`: the charges a bomb needs before a pulse begins with it
    (setting stocks.start). A pulse that already runs spends its stock to 0."""
    start: int = 100

    @classmethod
    def from_cfg(cls, cfg):
        try:
            start = max(0, int(cfg.get("stocks_start", 100)))
        except (TypeError, ValueError):
            start = 100
        return cls(start=start)


@dataclass(frozen=True)
class Facts:
    floor: object = None
    floor_exact: bool = False
    applied: object = None
    applied_exact: bool = False
    stocks: Stocks = field(default_factory=Stocks)
    counts: dict = field(default_factory=dict)
    crit_floor: bool = False
    cfg: dict = field(default_factory=dict)
    strategy: dict = field(default_factory=dict)
    paused: bool = False
    target_veins: bool = False
    away: bool = False          # a workflow is about to leave the mine screen
    hold_running: bool = False  # the previous decision carried the Transmuter pulse
    # Owner 2026-12-20: the published floor claim has floor Auto on (climbing)
    # or delves: the drones run.
    auto_floor: bool = False

    def count(self, bomb):
        return self.counts.get(bomb)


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


def build(beliefs, strategy=None):
    """Every fact for these beliefs and strategy."""
    strategy = strategy_view(strategy)
    cfg = dict(_v(beliefs, "cfg", {}) or {})
    floor, exact = _floor(beliefs)
    applied, applied_exact = _applied(beliefs)
    return Facts(
        floor=floor, floor_exact=exact, applied=applied, applied_exact=applied_exact,
        stocks=Stocks.from_cfg(cfg),
        counts={name: _fresh(beliefs, f"bombs.{name}") for name in BOMBS},
        crit_floor=crit_floor(floor),
        cfg=cfg, strategy=strategy,
        paused=bool(_v(beliefs, "automation_paused", False)),
        target_veins=bool(_v(beliefs, "target_veins", "")),
        hold_running=bool(_v(beliefs, "hold_running", False)),
        auto_floor=bool(_v(beliefs, "auto_floor", False)))


def live(floor=None, exact=False, applied=None, strategy=None, cfg=None,
         paused=False, crit=None, target_veins=False, away=False, auto_floor=False):
    """The facts the Chain, drone and mine-hold tables need, from the values a
    caller already observed (features/actuators/floor.py, features/floors.py).
    The combo rows keep `build()`; this factory is for actuators that hold the
    screen themselves and must not read beliefs again."""
    view = strategy_view(strategy)
    cfg = dict(cfg or {})
    exact = bool(exact and floor is not None)
    return Facts(
        # A guessed floor keeps its number with floor_exact False (as build()
        # does). Every table checks floor_exact before using it.
        floor=int(floor) if floor is not None else None, floor_exact=exact,
        applied=applied, applied_exact=applied is not None,
        stocks=Stocks.from_cfg(cfg),
        crit_floor=crit_floor(floor) if exact and crit is None else bool(crit),
        cfg=cfg, strategy=view, paused=bool(paused),
        target_veins=bool(target_veins),
        away=bool(away), auto_floor=bool(auto_floor))
