# features/policy/strategy.py - one record answers every "which mode?" question
"""Strategy adapter, phase 1 of the redesign (docs/ARCHITECTURE_PROPOSAL.md
section 5, docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md section 4).

`current()` builds a frozen record from today's settings and workflow
toggles on every call, so the live keys keep working and a settings change
needs no restart. Nothing is cached. The record gives exactly the answers the
old helpers gave; the parity grid in `tests/test_strategy_adapter.py` pins
that.

Prestige safety (plan section 2.2 item 4): a missing, unreadable or unknown
value means *never*. `auto_prestige` counts as on only when its runtime
entry has `enabled is True`; a missing entry, a missing key or any exception
while building the record reads as a never-prestige strategy.

Field names follow the design where they exist. Fields added beyond its
sketch because a phase 1 call site needs them: `Prestige.source`,
`Exp.rule`, `Exp.floor_estimate_ok`, `Exp.first`, `Chain.always_running`,
`Buy.buy_all_unlimited` and `Buy.craft_buy_before_prestige`.
"""
from dataclasses import dataclass, fields, is_dataclass

import config.settings as s

# The settings.FLOOR_PRIORITY choices (features/floors.FLOOR_PRIORITY_MODES).
# Unknown values read as "contracts", like the old floors.floor_priority().
FLOOR_MODE_CHOICES = ("progression", "stars", "contracts", "leveling", "veinmorph", "pets", "happybot")
DEFAULT_FLOOR_MODE = "contracts"

# The activity names of the design (section 5) that phase 1 can derive.
ACTIVITY_TARGET_FARM = "target_farm"
ACTIVITY_RAINBOW = "rainbow"
ACTIVITY_DELVE = "delve"


@dataclass(frozen=True)
class Prestige:
    """When this run prestiges (design section 7.6; phase 1 reads it only)."""
    rule: str = "never"          # never | level | xp
    at_level: int = 0            # the rule's target: the floor mode's level or PRESTIGE_TARGET_LEVEL
    latest_level: int = 0        # PRESTIGE_MAX_LEVEL buffer (0: none)
    source: str = "never"        # where the level came from, for the log line
    mode_level: int = 0          # only the floor mode's own level (0: the XP rules decide); detect_level reads it


@dataclass(frozen=True)
class Exp:
    """The Exp Bomb preference (design section 7.1)."""
    rule: str = "exp_gain_gate"  # exp_gain_gate | tiers_happybot
    floor_estimate_ok: bool = False   # a guessed floor may still fire it
    first: bool = False          # ahead of the destructive bombs (prestige runs)


@dataclass(frozen=True)
class Bombs:
    exp: Exp = Exp()


@dataclass(frozen=True)
class Chain:
    always_running: bool = False  # upgrade buying off: never pause Chain


@dataclass(frozen=True)
class Buy:
    """What this run buys (design section 7.7; phase 1 only exposes it)."""
    upgrades: bool = True
    buy_all_unlimited: bool = False       # pets mode: no BUY_ALL_PASSES limit
    craft_buy_before_prestige: bool = False   # pets mode: Buy All before the prestige
    buy_all_passes: int = 0
    contracts: str = "off"       # CONTRACT_PLAN, "off" while contracts_buy is off
    sell_surplus: bool = False
    before_prestige: tuple = ()


@dataclass(frozen=True)
class Strategy:
    """The mode the bot is in, built from today's settings and toggles."""
    name: str = "deep"
    prestige: Prestige = Prestige()
    floor_mode: str = DEFAULT_FLOOR_MODE
    activities: frozenset = frozenset()
    bombs: Bombs = Bombs()
    chain: Chain = Chain()
    buy: Buy = Buy()

    def as_dict(self):
        """Plain JSON-safe data (frozensets as sorted lists)."""
        return _plain(self)


def _plain(value):
    if is_dataclass(value):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, (frozenset, set)):
        return [_plain(v) for v in sorted(value, key=str)]
    if isinstance(value, (tuple, list)):
        return [_plain(v) for v in value]
    return value


def _int_setting(key, default=0):
    try:
        return max(0, int(getattr(s, key, default) or 0))
    except (TypeError, ValueError):
        return default


def _bool_setting(key, default=False):
    try:
        return bool(getattr(s, key, default))
    except Exception:
        return default


def _str_setting(key, default=""):
    try:
        return str(getattr(s, key, default)).strip().lower()
    except Exception:
        return default


def _workflow_enabled(workflows, name):
    """A runtime entry counts as on only when its `enabled` is exactly True
    (missing means off; the same rule features/beliefs.py uses)."""
    entry = workflows.get(name) if hasattr(workflows, "get") else None
    if not isinstance(entry, dict):
        return False
    return entry.get("enabled") is True


def floor_mode(workflows=None):
    value = _str_setting("FLOOR_PRIORITY", DEFAULT_FLOOR_MODE)
    return value if value in FLOOR_MODE_CHOICES else DEFAULT_FLOOR_MODE


def _prestige_fields(workflows, mode):
    """(rule, at_level, latest_level, source, mode_level). The level fields
    follow the logic of workflows._prestige_check_xp and
    floors.mode_prestige_level and are independent of `rule`, so the check
    can read its own levels even while the rule is never. `mode_level` is only
    the floor mode's level (floors.mode_prestige_level)."""
    mode_level = 0
    source = "PRESTIGE_TARGET_LEVEL"
    if mode == "happybot":
        mode_level, source = _int_setting("HAPPYBOT_PRESTIGE_LEVEL", 0), \
            "HAPPYBOT_PRESTIGE_LEVEL, floor mode happybot"
    elif mode == "pets":
        mode_level, source = _int_setting("PETS_PRESTIGE_LEVEL", 0), \
            "PETS_PRESTIGE_LEVEL, floor mode pets"
    if mode_level:
        at, latest = mode_level, 0
    else:
        at = _int_setting("PRESTIGE_TARGET_LEVEL", 0)
        latest = _int_setting("PRESTIGE_MAX_LEVEL", 0)
        source = "PRESTIGE_TARGET_LEVEL"
    if not _workflow_enabled(workflows, "auto_prestige"):
        return "never", at, latest, source, mode_level
    if at:
        return "level", at, latest, source, mode_level
    return "xp", 0, latest, source, mode_level


def _buy_fields(workflows, mode):
    pets = mode in ("pets", "happybot")
    contracts = _str_setting("CONTRACT_PLAN", "prestige") or "prestige"
    if not _workflow_enabled(workflows, "contracts_buy"):
        contracts = "off"
    return Buy(upgrades=_bool_setting("CRAFT_BUY_UPGRADES", True),
               buy_all_unlimited=pets,
               craft_buy_before_prestige=pets,
               buy_all_passes=_int_setting("BUY_ALL_PASSES", 0),
               contracts=contracts,
               sell_surplus=_bool_setting("SELL_SURPLUS", False),
               before_prestige=("transmuter",) if _bool_setting("PRESTIGE_TRANSMUTER", False) else ())


def _name(mode, prestige_rule, workflows):
    if prestige_rule != "never":
        if mode == "happybot":
            return "happybot"
        if mode == "pets":
            return "pets"
        return "prestige"
    if mode == "leveling":
        return "leveling"
    if _workflow_enabled(workflows, "grainbow_fire"):
        return "farm"
    return "deep"


def _build():
    import config.app_state as state
    workflows = getattr(state, "workflows", None) or {}
    mode = floor_mode(workflows)
    rule, at_level, latest_level, source, mode_level = _prestige_fields(workflows, mode)
    activities = set()
    if _workflow_enabled(workflows, "target_upgrade"):
        activities.add(ACTIVITY_TARGET_FARM)
    if _workflow_enabled(workflows, "grainbow_fire"):
        activities.add(ACTIVITY_RAINBOW)
    if _workflow_enabled(workflows, "contracts_delve"):
        activities.add(ACTIVITY_DELVE)
    return Strategy(
        name=_name(mode, rule, workflows),
        prestige=Prestige(rule=rule, at_level=at_level, latest_level=latest_level, source=source,
                          mode_level=mode_level),
        floor_mode=mode,
        activities=frozenset(activities),
        bombs=Bombs(exp=Exp(rule="tiers_happybot" if mode == "happybot" else "exp_gain_gate",
                            floor_estimate_ok=mode == "happybot",
                            first=rule != "never")),
        chain=Chain(always_running=not _bool_setting("CRAFT_BUY_UPGRADES", True)),
        buy=_buy_fields(workflows, mode),
    )


_last_record = None


def _log_change(record):
    """`[STRATEGY] <name>: prestige <rule> (<source>)` at start and whenever
    the derived record changes. Never raises."""
    global _last_record
    if record == _last_record:
        return
    _last_record = record
    try:
        from core.file_logger import bot_log
        bot_log(f"[STRATEGY] {record.name}: prestige {record.prestige.rule} ({record.prestige.source})")
    except Exception:
        pass


def current():
    """The strategy record for this moment. Cheap; built on every call so
    LIVE_KEYS and dashboard toggles apply at once. Fails closed: any error
    while reading the settings or the runtime state gives a never-prestige
    record instead of raising."""
    try:
        record = _build()
    except Exception:
        record = Strategy()
    _log_change(record)
    return record
