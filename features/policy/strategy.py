# features/policy/strategy.py - one record answers every "which mode?" question
"""The strategy record, phase 2 of the redesign
(docs/ARCHITECTURE_PROPOSAL.md section 5,
docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md sections 4 and 5).

From phase 2 the strategy store is the source: the `strategy` section of
`config/user_settings.json` names the active preset and the overrides saved on
it (`config/strategies.py` holds the presets and the declared fields).
`current()` builds the frozen record from that store on every call, so a
dashboard change applies at once. Nothing is cached except the parsed store,
keyed by the file's mtime and size.

Two other entry points matter:

* `ensure_store()` runs once at start (web.app.run_server, before the bot
  thread). When the strategy section is missing it migrates the old settings
  and `temp/workflow_auto.json` into the nearest preset and writes the
  store. Anything unreadable gives `deep` with prestige never and a
  `[STRATEGY] migration: ...` warning; the old keys stay in the file.
* `sync_policy_switches()` mirrors the five policy switches
  (`auto_prestige`, `contracts_delve`, `target_upgrade`,
  `contracts_buy`, `exp_gain_rush`) into `temp/workflow_auto.json` and the
  workflow runtime entries. The strategy decides them; the mirror exists so a
  rollback to the phase 1 code sees the same on/off state. Triggered runs
  keep today's behaviour in this phase (the two cases in plan section 5).

Prestige safety (plan section 2.2 item 4): a missing, unreadable or unknown
value means *never*. Only the migration (when `auto_prestige` was exactly
`true` in workflow_auto.json), a preset whose own rule prestiges, the owner's
Auto-Prestige switch, or a hand-edited arming marker (the same field the
switch writes) may set a rule other than never. The gate stays fail-closed on
any exception.

Every store change goes through `_commit()`: it holds one lock across
read-modify-write-mirror, compares the section's effective prestige rule
before and after, and refuses a change that would take it from never to
level/xp unless the request carries the owner's confirmation bound to the
candidate it was shown (`expect`). The Auto-Prestige switch is itself that
confirmation. A non-never `prestige.rule` is never accepted from the file: the
switch records arming with the internal `prestige.armed_by_owner` marker
(`config.strategies.ARMED_KEY`), which `normalize_section` accepts. A hand-
edited or scripted document therefore *can* arm, through that marker or by
selecting a prestiging preset as `active`: the store is the owner's file and
the confirmation protects the dashboard path, as the docs state.
`prestige.rule: "level"` with `at_level` 0 resolves to the XP rule, so an
armed preset never prestiges at level 0 (decision C).

A section this module cannot trust fails closed: an unreadable file, a
non-object `overrides` map or an unknown `active` reads as deep with prestige
never (an unknown name drops deep's own marker), and the conservative
`Strategy()` record, not the deep preset's defaults, is what the bot and the
card run on until a store can be read (section 2.2 item 4).

Field names follow the design where they exist. Fields added beyond its
sketch: `Prestige.source`, `Prestige.after_minutes`, `Prestige.at_floor`
(simplification plan S2: the two limits `features/prestige_gate` reads; the
earlier `Prestige.mode_level` merged into `at_level`), `Exp.rule`,
`Exp.floor_estimate_ok`, `Exp.first`, `Chain.always_running`,
`Chain.run_floor`, `Chain.default`, the `Drones` rows (phase 4c),
`Buy.buy_all_unlimited`, `Buy.craft_buy_before_prestige` and the phase 2
`Buy.exp_gain_rush` (the workflow's switch). `Buy.contracts` stays `off` while
contract buying is off, as in phase 1; the store keeps the plan and its
on/off separately.
"""
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
import copy
import threading

import config.settings as s
from config import strategies
from config.user_overrides import load_strategy_section, save_strategy_section

# The real floor modes (features/floors.FLOOR_PRIORITY_MODES), derived from the
# stored field's list without the "setting" sentinel. Unknown values read as
# "contracts", like the old floors.floor_priority().
FLOOR_MODE_CHOICES = tuple(mode for mode in strategies.FLOOR_MODE_CHOICES if mode != "setting")
DEFAULT_FLOOR_MODE = "contracts"

# The activity names of the design (section 5) that phase 2 derives.
ACTIVITY_TARGET_FARM = "target_farm"
ACTIVITY_DELVE = "delve"
# The floor activities phase 4a adds through `strategies.ACTIVITY_FIELDS`.
ACTIVITY_STAR_PARK = "star_park"
ACTIVITY_STAR_FOLLOW = "star_follow"
ACTIVITY_VEIN_SPEND = "vein_spend"
ACTIVITY_HOLD = "hold"

# The five workflows whose Auto switch is a strategy control from phase 2.
# `grainbow_fire` (activities.rainbow) went with Grainbow (PR 1 of
# docs/COMBO_ROWS_PLAN.md).
POLICY_SWITCHES = ("auto_prestige", "contracts_delve",
                   "target_upgrade", "contracts_buy", "exp_gain_rush")
POLICY_FIELDS = {
    "contracts_delve": "activities.delve",
    "target_upgrade": "activities.target_farm",
    "contracts_buy": "buy.contracts_on",
    "exp_gain_rush": "buy.exp_gain_rush",
}

# Store root override (tests and tools/dashboard_preview.py); None reads settings.
BASE_DIR = None


@dataclass(frozen=True)
class Prestige:
    """When this run prestiges (design section 7.6; phase 2 derives it)."""
    rule: str = "never"          # never | level | xp
    at_level: int = 0            # the rule's target: the preset's level
    latest_level: int = 0        # the latest-level buffer (0: none)
    source: str = "never"        # where the level came from, for the log line
    after_minutes: int = 0       # limit: prestige once the run is this old (0: off)
    at_floor: int = 0            # limit: prestige once the deepest floor is this one (0: off)


@dataclass(frozen=True)
class Exp:
    """The Exp Bomb preference (design section 7.1)."""
    rule: str = "exp_gain_gate"  # exp_gain_gate | tiers_happybot
    floor_estimate_ok: bool = False   # a guessed floor may still fire it
    first: bool = False          # ahead of the destructive bombs (prestige runs)
    after_exp_gain: int = 0      # the Exp Gain gate (0: the floor tiers are the gate)
    from_floor: int = 0          # its start floor with ordinary charges
    excess_from_floor: int = 0   # its start floor while the stock is in excess
    min_floor: int = 0           # preset floor minimum (0: no additional limit)


@dataclass(frozen=True)
class Bombs:
    """The auto-fire bomb data (design 7.1). `order` and `park` are tuples of
    `(bomb, stock)` entries; `park` empty means a star floor uses `order`."""
    order: tuple = ()
    park: tuple = ()
    exp: Exp = Exp()


@dataclass(frozen=True)
class Chain:
    """The Chain table's strategy rows (design 7.3)."""
    always_running: bool = False  # a strategy row; no longer the buying switch
    run_floor: int = 0            # run from this floor down; 0 = no floor row
    default: str = "running"      # otherwise: running unless the strategy sets paused


@dataclass(frozen=True)
class Drones:
    """The drone table's strategy rows (design 7.4; phase 4d protocol).

    `protocol` names the suit pair rows in `config.strategies.SUIT_PROTOCOLS`
    ("off": no suit changes). A clear no longer puts a suit back (4d retired
    `chain_restore`) and the golden-clear row that ranked a clear urgent went
    with `chain_clear` (PR 1 of docs/COMBO_ROWS_PLAN.md): `plenty_in_use`
    applies while Plenty is the auto-fire bomb, so the Plenty pair is restored
    by the normal settle once the clear ends."""
    protocol: str = "stars_gold"      # stars_gold | off
    switching: bool = True            # owner toggle 2026-12-13: off = no suit changes at all
    pause_below_floor: int = 0        # right toggle: all drones paused below (0: always running)


@dataclass(frozen=True)
class Buy:
    """What this run buys (design section 7.7).

    Two fields can both mean "no limit", and they are not the same switch:
    `buy_all_unlimited` is derived from the floor mode (pets and Happy-Bot
    run Buy All through every pass), while `buy_all_passes` is the stored
    preset limit that the other modes use; there 0 means no limit as well
    (`econ.buy_all_spent`). Neither replaces the other.
    """
    upgrades: bool = True
    buy_all_unlimited: bool = False       # derived: pets/happybot buy every pass
    craft_buy_before_prestige: bool = False   # pets/happybot: Buy All before the prestige
    buy_all_passes: int = 0      # stored limit; 0 = no limit
    contracts: str = "off"       # the contract plan, "off" while contract buying is off
    sell_surplus: bool = False
    before_prestige: tuple = ()
    exp_gain_rush: bool = False  # run the Exp Gain rush workflow


@dataclass(frozen=True)
class Strategy:
    """The mode the bot is in: the active preset with its overrides.

    A `level` rule with `at_level` 0 resolves to `xp` (coordinator decision C):
    the bot never prestiges at level 0.
    """
    name: str = "deep"
    prestige: Prestige = Prestige()
    floor_mode: str = DEFAULT_FLOOR_MODE
    activities: frozenset = frozenset()
    bombs: Bombs = Bombs()
    chain: Chain = Chain()
    drones: Drones = Drones()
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


# ============ the phase 1 adapter, kept for the migration and its tests
# ============
# This is the phase 1 builder, unchanged in substance: it reads the old
# settings and the workflow toggles. Phase 2 uses it only once, to migrate a
# missing strategy store, and the parity grid uses it as the reference answer.

def _int_setting(key, default=0):
    try:
        return max(0, int(getattr(s, key, default) or 0))
    except (TypeError, ValueError):
        return default


def _legacy_value(raw, key, default=None):
    """A retired `floors` key from the saved document when it is still there,
    else the settings attribute (tests and the pre-migration runtime). Phase 6
    drops the old key from the settings module before the migration reads it,
    so the saved document is the only place the owner's value survives."""
    floors = (raw or {}).get("floors") if isinstance(raw, dict) else None
    if isinstance(floors, dict) and key in floors:
        return floors[key]
    return getattr(s, key, default)


def _level_setting(key, raw=None):
    """(value, error) for a prestige level setting. A missing key or an
    empty value reads 0. A present value that does not parse gives (0, key);
    `_prestige_fields` then makes the rule never instead of prestiging by XP,
    while the rest of the record keeps today's values."""
    floors = (raw or {}).get("floors") if isinstance(raw, dict) else None
    if not (isinstance(floors, dict) and key in floors) and not hasattr(s, key):
        return 0, None
    value = _legacy_value(raw, key)
    if value is None or value == "":
        return 0, None
    try:
        return int(value), None
    except (TypeError, ValueError):
        return 0, key


def _bool_setting(key, default=False):
    try:
        return bool(getattr(s, key, default))
    except Exception:
        return default


def _workflow_enabled(workflows, name):
    """A runtime entry counts as on only when its `enabled` is exactly True
    (missing means off; the same rule features/beliefs.py uses)."""
    entry = workflows.get(name) if hasattr(workflows, "get") else None
    if not isinstance(entry, dict):
        return False
    return entry.get("enabled") is True


def floor_mode(raw=None):
    """The old FLOOR_PRIORITY value (the `setting` sentinel resolves here)."""
    value = _legacy_value(raw, "FLOOR_PRIORITY", DEFAULT_FLOOR_MODE)
    value = str(value).strip().lower()
    return value if value in FLOOR_MODE_CHOICES else DEFAULT_FLOOR_MODE


def _prestige_fields(workflows, mode, raw=None):
    """(rule, at_level, latest_level, source). The level fields follow the
    logic of workflows._prestige_check_xp and are independent of `rule`: a
    floor mode's own level (pets, Happy-Bot) is the level when it is set, else
    the generic target."""
    target, bad_target = _level_setting("PRESTIGE_TARGET_LEVEL", raw)
    latest, bad_latest = _level_setting("PRESTIGE_MAX_LEVEL", raw)
    mode_level, bad_mode = 0, None
    source = "PRESTIGE_TARGET_LEVEL"
    if mode == "happybot":
        mode_level, bad_mode = _level_setting("HAPPYBOT_PRESTIGE_LEVEL", raw)
        source = "HAPPYBOT_PRESTIGE_LEVEL, floor mode happybot"
    elif mode == "pets":
        mode_level, bad_mode = _level_setting("PETS_PRESTIGE_LEVEL", raw)
        source = "PETS_PRESTIGE_LEVEL, floor mode pets"
    if mode_level:
        at, latest = mode_level, 0
    else:
        at, source = target, "PRESTIGE_TARGET_LEVEL"
    bad = bad_target or bad_latest or bad_mode
    if bad:
        return "never", at, latest, f"invalid {bad}"
    if not _workflow_enabled(workflows, "auto_prestige"):
        return "never", at, latest, source
    if at:
        return "level", at, latest, source
    return "xp", 0, latest, source


def _buy_fields(workflows, mode, raw=None):
    pets = mode in ("pets", "happybot")
    # The old contract-plan condition compared str(CONTRACT_PLAN) as it is
    # (features/workflows.py, _cond_contract_plan): no strip or lowercase.
    try:
        contracts = str(_legacy_value(raw, "CONTRACT_PLAN", "prestige"))
    except Exception:
        contracts = "prestige"
    if not _workflow_enabled(workflows, "contracts_buy"):
        contracts = "off"
    try:
        passes = max(0, int(_legacy_value(raw, "BUY_ALL_PASSES", 0) or 0))
    except (TypeError, ValueError):
        passes = 0
    return Buy(upgrades=bool(_legacy_value(raw, "CRAFT_BUY_UPGRADES", True)),
               buy_all_unlimited=pets,
               craft_buy_before_prestige=pets,
               buy_all_passes=passes,
               contracts=contracts,
               sell_surplus=bool(_legacy_value(raw, "SELL_SURPLUS", False)),
               before_prestige=("transmuter",)
               if bool(_legacy_value(raw, "PRESTIGE_TRANSMUTER", False)) else ())


def _name(mode, prestige_rule, workflows):
    if prestige_rule != "never":
        if mode == "happybot":
            return "happybot"
        if mode == "pets":
            return "pets"
        return "prestige"
    if mode == "leveling":
        return "leveling"
    return "deep"


def _raw_floors(raw):
    """The legacy `floors` view of a saved document, also when it is already
    in the phase 6 sections. `_build` and the 4c seeding kept reading the old
    key names; the migration moves the values, not their meaning."""
    if not isinstance(raw, dict):
        return {}
    floors = raw.get("floors") if isinstance(raw.get("floors"), dict) else {}
    out = dict(floors)
    from config.settings_migration import MOVED
    for (old_section, old_key), (new_section, new_key) in MOVED.items():
        values = raw.get(new_section)
        if old_section == "floors" and isinstance(values, dict) and new_key in values:
            out.setdefault(old_key, values[new_key])
    return out


def _chain_fields(floors):
    """The legacy Chain setup as rows. A saved CHAIN_RUN_FLOOR keeps the old
    answer (0 = from the destruct floor, paused above; owner decision f leaves
    the new running default for a configuration that never chose a floor)."""
    # The old challenge coupling: the settings module, as the parity grid
    # patches it (the saved key is the migration's own seed).
    always = not bool(floors.get("CRAFT_BUY_UPGRADES",
                                 _legacy_value(None, "CRAFT_BUY_UPGRADES", True)))
    if "CHAIN_RUN_FLOOR" in floors:
        try:
            value = int(floors["CHAIN_RUN_FLOOR"])
        except (TypeError, ValueError):
            value = None
        if value is not None and value >= 0:
            return Chain(always_running=always,
                         run_floor=value or _int_setting("BOMB_DESTRUCT_FLOOR", 60),
                         default="paused")
    return Chain(always_running=always, run_floor=0, default="running")


def _drones_fields(floors):
    """The legacy suit setup as the protocol row: GRAINBOW_CHAIN_SUIT named the
    suit the Chain Bomber replaced (off: no suit management), RESTORE put it
    back. Phase 4d replaces both with the pair protocol: `off` becomes protocol
    "off", any named suit becomes stars_gold (a configuration without the key
    gets the preset, stars_gold). DRONE_PAUSE_BELOW_FLOOR is the right toggle's
    row; an absent key adopts the preset default (55), an explicit 0 keeps the
    old always-running rule."""
    try:
        below = max(0, int(floors.get("DRONE_PAUSE_BELOW_FLOOR",
                                      strategies.DRONE_PAUSE_BELOW_DEFAULT) or 0))
    except (TypeError, ValueError):
        below = 0
    if "GRAINBOW_CHAIN_SUIT" in floors:
        value = str(floors["GRAINBOW_CHAIN_SUIT"]).strip().lower()
        if value == "off":
            return Drones(protocol="off", pause_below_floor=below)
        if value in strategies.SUITS:
            # The old single suit and the Plenty suit are superseded by the
            # protocol (owner 2026-12-12); a named suit still means "manage
            # the suits" with the protocol on.
            return Drones(protocol="stars_gold", pause_below_floor=below)
    return Drones(pause_below_floor=below)


def _build(workflows=None, raw=None):
    """The phase 1 record from the old settings and the given workflow map
    (`state.workflows` when omitted). `raw` is the saved settings file; only
    the 4c rows read it, to tell a saved old key from its registry default."""
    if workflows is None:
        import config.app_state as state
        workflows = getattr(state, "workflows", None) or {}
    floors = _raw_floors(_raw_settings() if raw is None else raw)
    mode = floor_mode(raw)
    rule, at_level, latest_level, source = _prestige_fields(workflows, mode, raw)
    activities = set()
    if _workflow_enabled(workflows, "target_upgrade"):
        activities.add(ACTIVITY_TARGET_FARM)
    if _workflow_enabled(workflows, "contracts_delve"):
        activities.add(ACTIVITY_DELVE)
    # Phase 4a: the transitional floor mode stands for its activities.
    for name, enabled in strategies.FLOOR_MODE_ACTIVITIES.get(mode, {}).items():
        if enabled:
            activities.add(name)
    name = _name(mode, rule, workflows)
    bombs = strategies.bomb_data(name)
    exp_flat = strategies.EXP_ORDER_HAPPYBOT if mode == "happybot" \
        else (bombs.get("bombs.exp") or {})
    return Strategy(
        name=name,
        prestige=Prestige(rule=rule, at_level=at_level, latest_level=latest_level, source=source),
        floor_mode=mode,
        activities=frozenset(activities),
        bombs=Bombs(order=strategies.bomb_entries(bombs.get("bombs.order")),
                    park=strategies.bomb_entries(bombs.get("bombs.park")),
                    exp=Exp(rule="tiers_happybot" if mode == "happybot" else "exp_gain_gate",
                            floor_estimate_ok=mode == "happybot",
                            first=rule != "never",
                            after_exp_gain=_safe_int(exp_flat.get("after_exp_gain"), 0),
                            from_floor=_safe_int(exp_flat.get("from_floor"), 0),
                            excess_from_floor=_safe_int(exp_flat.get("excess_from_floor"), 0),
                            min_floor=_safe_int(exp_flat.get("min_floor"), 0))),
        chain=_chain_fields(floors),
        drones=_drones_fields(floors),
        buy=_buy_fields(workflows, mode, raw),
    )


def legacy_snapshot(workflows=None, raw=None):
    """The phase 1 record (the migration reference; see `_build`)."""
    return _build(workflows, raw)


# ============ the strategy store ============

_store = {"key": None, "section": None}
_fallback_section = None        # set by ensure_store when the file cannot be read
_fallback_dir = None            # the root that fallback belongs to (CR F5)
_warned = set()


def _fallback_for_root():
    """The in-memory fallback, only while it belongs to the root in use: a
    start in another root must not inherit it (review follow-up 5, CR F5)."""
    return _fallback_section if _fallback_dir == str(store_dir()) else None


def _set_fallback(section=None):
    """Remember the conservative fallback for the root in use."""
    global _fallback_section, _fallback_dir
    if section is None:
        _fallback_section = _fallback_dir = None
        return
    _fallback_section = section
    _fallback_dir = str(store_dir())


def store_dir():
    """The root holding config/user_settings.json."""
    if BASE_DIR is not None:
        return Path(BASE_DIR)
    return Path(getattr(s, "BASE_DIR", Path(__file__).resolve().parents[2]))


def _warn(message):
    """`[STRATEGY] ...` to bot.log, once per distinct message; never raises."""
    if message in _warned:
        return
    _warned.add(message)
    try:
        from core.file_logger import bot_log
        bot_log(message, "TXT")
    except Exception:
        pass


def _invalidate_store():
    _store["key"] = None
    _store["section"] = None


def _read_store():
    """The clean strategy section, or None when the file or the section is
    missing. Raises OSError/ValueError when the file cannot be read; callers
    treat that as prestige never."""
    base = store_dir()
    path = base / "config" / "user_settings.json"
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (str(path), stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
    if _store["key"] == key:
        return _store["section"]
    loaded = load_strategy_section(base)
    if loaded is None:
        section, problems = None, []
    else:
        section, problems = loaded
    _store["key"], _store["section"] = key, section
    for problem in problems:
        _warn(f"[STRATEGY] store: {problem}")
    return section


def _flat_for(record):
    """One record's values keyed like the store fields."""
    contracts = record.buy.contracts
    return {
        "prestige.rule": record.prestige.rule,
        "prestige.at_level": record.prestige.at_level,
        "prestige.latest_level": record.prestige.latest_level,
        "prestige.after_minutes": record.prestige.after_minutes,
        "prestige.at_floor": record.prestige.at_floor,
        "floor_mode": record.floor_mode,
        "activities.target_farm": ACTIVITY_TARGET_FARM in record.activities,
        "activities.delve": ACTIVITY_DELVE in record.activities,
        "activities.star_park": ACTIVITY_STAR_PARK in record.activities,
        "activities.star_follow": ACTIVITY_STAR_FOLLOW in record.activities,
        "activities.vein_spend": ACTIVITY_VEIN_SPEND in record.activities,
        "activities.hold": ACTIVITY_HOLD in record.activities,
        "buy.upgrades": record.buy.upgrades,
        "buy.buy_all_passes": record.buy.buy_all_passes,
        "buy.contracts": contracts if contracts in strategies.CONTRACT_PLANS else "prestige",
        "buy.contracts_on": contracts != "off",
        "buy.sell_surplus": record.buy.sell_surplus,
        "buy.prestige_transmuter": bool(record.buy.before_prestige),
        "buy.prestige_bomb": _prestige_bomb(record.buy.before_prestige),
        "buy.exp_gain_rush": record.buy.exp_gain_rush,
        "chain.run_floor": record.chain.run_floor,
        "chain.default": record.chain.default,
        "chain.always_running": record.chain.always_running,
        "drones.protocol": record.drones.protocol,
        "drones.switching": record.drones.switching,
        "drones.pause_below_floor": record.drones.pause_below_floor,
        # Internal preset data, not stored fields (phase 3a): included so the
        # conservative no-store fallback can override it back to empty.
        "bombs.order": tuple(record.bombs.order),
        "bombs.park": tuple(record.bombs.park),
        "bombs.exp": {"after_exp_gain": record.bombs.exp.after_exp_gain,
                      "from_floor": record.bombs.exp.from_floor,
                      "excess_from_floor": record.bombs.exp.excess_from_floor,
                      "floor_estimate_ok": record.bombs.exp.floor_estimate_ok},
    }


def _fallback_store_section():
    """The section whose record is the conservative no-store fallback the
    scheduler runs on: `Strategy()` with every field that differs from the
    deep preset written as an override. The card shows this same record
    instead of the deep preset's defaults, which would turn Deep Delve on
    (review follow-up 4, CR F8). `_record()` of this section equals
    `Strategy()` except for the informational prestige source, which `_record`
    derives and the store does not hold; a test asserts the rest."""
    flat = _flat_for(Strategy())
    base = strategies.preset("deep")
    overrides = {key: value for key, value in flat.items()
                 if key != "prestige.rule" and value != base[key]}
    return {"active": "deep", "overrides": {"deep": overrides} if overrides else {}}


def _store_section():
    """The section the dashboard shows: the saved one, else the in-memory
    fallback (the same record the bot runs on), else the conservative deep."""
    try:
        section = _read_store()
    except Exception as exc:
        _warn(f"[STRATEGY] store unreadable: {type(exc).__name__}: {exc}; using prestige never")
        section = None
    if section is not None:
        return section
    if store_initialized():
        # The bot runs on this record; the card shows it too.
        return dict(_fallback_for_root() or _fallback_store_section())
    return dict(strategies.EMPTY_SECTION)


def store_available():
    """Whether a real store section can be read right now."""
    try:
        return _read_store() is not None
    except Exception:
        return False


def store_unavailable():
    """True while the bot runs on the conservative no-store fallback: the card
    then shows that same record with a note (review follow-up 4, CR F8)."""
    return store_initialized() and not store_available()


def _safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _floor_mode_from(value):
    """Resolve the `setting` sentinel and unknown values."""
    if value == "setting":
        return floor_mode()
    return value if value in FLOOR_MODE_CHOICES else DEFAULT_FLOOR_MODE


def _prestige_source(floor, at_level):
    """Where the effective level came from, for the log line: the floor
    mode's level in pets and Happy-Bot (the names are the old settings keys,
    which tools/run_review.py still reads from the log), else the generic
    prestige level."""
    if floor == "happybot" and at_level > 0:
        return "HAPPYBOT_PRESTIGE_LEVEL, floor mode happybot"
    if floor == "pets" and at_level > 0:
        return "PETS_PRESTIGE_LEVEL, floor mode pets"
    return "PRESTIGE_TARGET_LEVEL"


def _record(section):
    """Build the frozen record from a validated-ish section. Any unexpected
    value degrades to the safe choice instead of raising.

    Fail closed on a malformed structure (review follow-up 4, CR F6): a
    top-level `overrides` or an active-preset map that is not an object gives
    rule never, never the preset's own default rule. A section whose `active`
    is not a known preset falls back to deep *unarmed* (CR F7): deep's own
    overrides stay (they still describe the mode), but the marker and the rule
    do not carry over from an unknown intent."""
    raw = section if isinstance(section, dict) else {}
    malformed = not isinstance(section, dict)
    name = raw.get("active")
    fallback = name not in strategies.PRESETS
    if fallback:
        name = "deep"
    overrides = raw.get("overrides")
    if overrides is None:
        overrides = {}
    elif not isinstance(overrides, dict):
        malformed = True
        overrides = {}
    fields = overrides.get(name)
    if fields is None:
        fields = {}
    elif not isinstance(fields, dict):
        malformed = True
        fields = {}
    fields = dict(fields)
    if fallback:
        fields.pop(strategies.ARMED_KEY, None)
        fields["prestige.rule"] = "never"
    flat = strategies.resolve(name, fields)
    floor = _floor_mode_from(flat.get("floor_mode"))
    rule = flat.get("prestige.rule")
    if rule not in strategies.PRESTIGE_RULES or malformed:
        rule = "never"
    at_level = _safe_int(flat.get("prestige.at_level"), 0)
    if rule == "level" and at_level <= 0:
        rule = "xp"      # the phase 1 adapter's answer for a 0 level; never a prestige at 0
    latest_level = _safe_int(flat.get("prestige.latest_level"), 0)
    # The two limits (plan S2). Anything that is not a positive whole number
    # reads as 0, off: an unreadable limit never prestiges.
    after_minutes = max(0, _safe_int(flat.get("prestige.after_minutes"), 0))
    at_floor = max(0, _safe_int(flat.get("prestige.at_floor"), 0))
    activities = {
        activity for key, activity in (("activities.target_farm", ACTIVITY_TARGET_FARM),
                                       ("activities.delve", ACTIVITY_DELVE))
        if flat.get(key) is True}
    # Phase 4a: the four floor activities. The preset's own values are the
    # strategy's intent; a saved `floor_mode` override (the transitional
    # input) supplies them instead, and an explicit activity override wins.
    # The migration (or the store upgrade below) writes a saved mode as the
    # matching activity overrides, so phase 4b can drop the mode without
    # losing an owner's choice (plan section 7).
    mode_activities = strategies.FLOOR_MODE_ACTIVITIES.get(floor, {})
    mode_overridden = "floor_mode" in fields
    for key, activity in strategies.ACTIVITY_FIELDS:
        if key in fields:
            enabled = flat.get(key) is True
        elif mode_overridden:
            enabled = mode_activities.get(activity, False)
        else:
            enabled = flat.get(key) is True
        if enabled:
            activities.add(activity)
    activities = frozenset(activities)
    plan = flat.get("buy.contracts")
    if plan not in strategies.CONTRACT_PLANS:
        plan = "prestige"
    contracts_on = flat.get("buy.contracts_on") is True
    pets = floor in ("pets", "happybot")
    upgrades = flat.get("buy.upgrades") is True
    # The Exp start floors follow the effective floor mode: a migrated
    # Happy-Bot configuration is active `deep` with `floor_mode` happybot
    # (auto_prestige off), and must still use the Happy-Bot floors.
    bombs = strategies.bomb_data(name, fields)
    exp_flat = strategies.EXP_ORDER_HAPPYBOT if floor == "happybot" \
        else (bombs.get("bombs.exp") or {})
    return Strategy(
        name=name,
        prestige=Prestige(rule=rule, at_level=at_level, latest_level=latest_level,
                          source=_prestige_source(floor, at_level),
                          after_minutes=after_minutes, at_floor=at_floor),
        floor_mode=floor,
        activities=activities,
        bombs=Bombs(order=strategies.bomb_entries(bombs.get("bombs.order")),
                    park=strategies.bomb_entries(bombs.get("bombs.park")),
                    exp=Exp(rule="tiers_happybot" if floor == "happybot" else "exp_gain_gate",
                            floor_estimate_ok=floor == "happybot",
                            first=rule != "never",
                            after_exp_gain=_safe_int(exp_flat.get("after_exp_gain"), 0),
                            from_floor=_safe_int(exp_flat.get("from_floor"), 0),
                            excess_from_floor=_safe_int(exp_flat.get("excess_from_floor"), 0),
                            min_floor=_safe_int(exp_flat.get("min_floor"), 0))),
        chain=Chain(
            always_running=flat.get("chain.always_running") is True,
            run_floor=max(0, _safe_int(flat.get("chain.run_floor"), 0)),
            default=(flat.get("chain.default") if flat.get("chain.default") in strategies.CHAIN_STATES
                     else "running")),
        drones=Drones(
            protocol=(flat.get("drones.protocol")
                      if flat.get("drones.protocol") in strategies.SUIT_PROTOCOL_CHOICES
                      else "stars_gold"),
            switching=flat.get("drones.switching") is not False,
            pause_below_floor=max(0, _safe_int(flat.get("drones.pause_below_floor"), 0))),
        buy=Buy(upgrades=upgrades,
                buy_all_unlimited=pets,
                craft_buy_before_prestige=pets,
                buy_all_passes=_safe_int(flat.get("buy.buy_all_passes"), 0),
                contracts=plan if contracts_on else "off",
                sell_surplus=flat.get("buy.sell_surplus") is True,
                before_prestige=((flat.get("buy.prestige_bomb")
                                  if flat.get("buy.prestige_bomb") in strategies.PRESTIGE_BOMBS
                                  else "transmuter",)
                                 if flat.get("buy.prestige_transmuter") is True else ()),
                exp_gain_rush=flat.get("buy.exp_gain_rush") is True),
    )


def _prestige_bomb(before):
    """The `buy.prestige_bomb` row for a record's `before_prestige`: its first
    bomb, the Transmuter when it names none (the row keeps a value while the
    `buy.prestige_transmuter` switch is off)."""
    return before[0] if before and before[0] in strategies.PRESTIGE_BOMBS else "transmuter"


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


def current_snapshot_context():
    """`(record, section, genuine)` for one check, from one store read.

    `genuine` is True only when `_read_store()` returned a saved section (not
    the conservative fallback and not the pre-store legacy adapter). Combo
    row carry-over may write only from a genuine section."""
    try:
        section = _read_store()
        if section is not None:
            return _record(section), section, True
        fallback = _fallback_for_root()
        if fallback is not None:
            return _record(fallback), fallback, False
        if store_initialized():
            section = dict(_fallback_store_section())
            return Strategy(), section, False
        return _build(), None, False
    except Exception:
        return Strategy(), None, False


def current_snapshot():
    """`(record, section)` for one check, from one store read.

    `section` is the strategy section matching the record (the saved section,
    the conservative fallback while the store is unavailable, or None before
    the store exists). The combo rows read their preset and `rows` key from
    this same snapshot, never from a second read."""
    record, section, _genuine = current_snapshot_context()
    return record, section


def current():
    """The strategy record for this moment. Cheap; the parsed store is cached
    by the file's identity, inode change time, mtime and size, so dashboard
    changes and an in-place or replacing edit apply at once. Fails
    closed: any error gives a never-prestige record instead of raising.

    Before the store exists (tests, tools that never called `ensure_store`)
    the phase 1 adapter answers, so a dev host and the pre-migration bot keep
    today's behaviour. Once `ensure_store` ran, a corrupt file yields the
    migration fallback (deep, prestige never), never the old toggles."""
    record, _section = current_snapshot()
    _log_change(record)
    return record


# ============ migration ============

def _contract_plan(raw=None):
    """The saved CONTRACT_PLAN as a stored plan (unknown values behave like
    the prestige else branch, which is what the old condition did)."""
    raw = _legacy_value(raw, "CONTRACT_PLAN", "prestige")
    raw = raw if isinstance(raw, str) else str(raw)
    return raw if raw in strategies.CONTRACT_PLANS else "prestige"


def _switch_map(saved):
    """The five policy switches as the runtime would hold them: workflow_auto.json
    with each workflow's enabled_default for a missing entry. `auto_prestige`
    counts as on only when the file says exactly `true` (plan section 2.2)."""
    from config import config_workflows as cfg
    out = {}
    for slug in POLICY_SWITCHES:
        wf = cfg.WORKFLOWS.get(slug) or {}
        if slug == "auto_prestige":
            out[slug] = {"enabled": saved.get(slug) is True}
        else:
            out[slug] = {"enabled": bool(saved.get(slug, wf.get("enabled_default", False)))}
    return out


def _legacy_level(key):
    """(value, ok) for a legacy prestige level in the migration. Unreadable,
    and negative values too, read as unknown: the candidate must pass
    validate_section(), so one bad old key cannot block the whole migration
    (review follow-up 5, CR F13). A negative value is dropped with a migration
    warning, never clamped to a level nobody configured."""
    value, bad = _level_setting(key)
    if not bad and value < 0:
        _warn(f"[STRATEGY] migration: {key} {value} ignored "
              f"(a prestige level cannot be negative)")
        return 0, key
    return value, bad


def _seeded_overrides():
    """The per-preset overrides the old shared keys imply, so switching to a
    preset after the migration behaves like today's mode did (plan section 5
    task 3: `PETS_PRESTIGE_LEVEL` 163 becomes an override on pets).

    A legacy level of 0 is a real value when it differs from the preset
    (review follow-up 4, CR F15): it becomes an explicit override instead of
    reading as absent. An unreadable value seeds nothing.

    A floor mode's `prestige.at_level` is its own level when that is positive,
    else the generic target: `PETS_PRESTIGE_LEVEL` 0 with
    `PRESTIGE_TARGET_LEVEL` 160 gives at_level 160. (Until store version 7 the
    mode's own level was also kept apart as `prestige.mode_level`.)"""
    target, bad_target = _legacy_level("PRESTIGE_TARGET_LEVEL")
    top, bad_top = _legacy_level("PRESTIGE_MAX_LEVEL")
    out = {}
    prestige_base = strategies.preset("prestige")
    fields = {}
    if not bad_target and target != prestige_base["prestige.at_level"]:
        fields["prestige.at_level"] = target
    if not bad_top and top != prestige_base["prestige.latest_level"]:
        fields["prestige.latest_level"] = top
    if fields:
        out["prestige"] = fields
    for name, key in (("pets", "PETS_PRESTIGE_LEVEL"), ("happybot", "HAPPYBOT_PRESTIGE_LEVEL")):
        level, bad = _legacy_level(key)
        if bad:
            continue
        at_level = level if level else (0 if bad_target else target)
        latest = 0 if level else (0 if bad_top else top)
        base = strategies.preset(name)
        entry = {}
        if at_level != base["prestige.at_level"]:
            entry["prestige.at_level"] = at_level
        if latest != base["prestige.latest_level"]:
            entry["prestige.latest_level"] = latest
        if entry:
            out[name] = entry
    return out


def _raw_settings():
    """The saved user_settings.json as written, for the provenance the
    settings module loses (a default and an explicit value look the same).
    {} when the file is missing; a valid document of another type is returned
    as parsed so callers can treat it as unreadable or wrong-type."""
    path = store_dir() / "config" / "user_settings.json"
    if not path.exists():
        return {}
    from config.json_store import read_json
    return read_json(path)


def _seed_chain_drones(raw):
    """The 4c strategy rows an explicit old setting implies (owner decision
    f and j, design 7.3/7.4). Only keys the owner actually saved are read:
    a settings default is not an intent. Returns (seeds, notes); old keys stay
    in the file until phase 6."""
    floors = _raw_floors(raw)
    seeds, notes = {}, []
    if "CHAIN_RUN_FLOOR" in floors:
        value = floors["CHAIN_RUN_FLOOR"]
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = None
        if value is None or value < 0:
            notes.append(f"CHAIN_RUN_FLOOR {floors['CHAIN_RUN_FLOOR']!r} ignored (not a floor)")
        else:
            # The old 0 meant "from the destruct floor"; the old pause above
            # the floor is kept by the paused default, so the row stays
            # meaningful with Chain running by default elsewhere (owner f).
            run_floor = value or max(0, int(getattr(s, "BOMB_DESTRUCT_FLOOR", 60)))
            if not _field_in_bounds("chain.run_floor", run_floor):
                notes.append(f"CHAIN_RUN_FLOOR {floors['CHAIN_RUN_FLOOR']!r} ignored "
                             f"(outside the row's range)")
            else:
                seeds["chain.run_floor"] = run_floor
                seeds["chain.default"] = "paused"
    if floors.get("CRAFT_BUY_UPGRADES") is False:
        # The old challenge coupling; the buying switch no longer drives Chain.
        seeds["chain.always_running"] = True
    if "GRAINBOW_CHAIN_SUIT" in floors:
        value = str(floors["GRAINBOW_CHAIN_SUIT"]).strip().lower()
        if value == "off":
            seeds["drones.protocol"] = "off"
        elif value in strategies.SUITS:
            # The named suit is superseded by the pair protocol (4d): the old
            # setting only tells us the owner wanted suit management on.
            seeds["drones.protocol"] = "stars_gold"
            notes.append(f"GRAINBOW_CHAIN_SUIT {value!r}: the single suit is superseded by "
                         f"the suit protocol (stars_gold)")
        else:
            notes.append(f"GRAINBOW_CHAIN_SUIT {floors['GRAINBOW_CHAIN_SUIT']!r} ignored (unknown suit)")
    if "GRAINBOW_CHAIN_SUIT_RESTORE" in floors:
        value = str(floors["GRAINBOW_CHAIN_SUIT_RESTORE"]).strip().lower()
        # Retired by 4d: the pair is restored by the protocol row, not by a
        # put-back after the clear.
        notes.append(f"GRAINBOW_CHAIN_SUIT_RESTORE {value!r} retired (the suit protocol "
                     f"restores the Plenty pair itself)")
    if "DRONE_PAUSE_BELOW_FLOOR" in floors:
        value = floors["DRONE_PAUSE_BELOW_FLOOR"]
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = None
        if value is None or value < 0:
            notes.append(f"DRONE_PAUSE_BELOW_FLOOR {floors['DRONE_PAUSE_BELOW_FLOOR']!r} ignored "
                         f"(not a floor)")
        elif not _field_in_bounds("drones.pause_below_floor", value):
            notes.append(f"DRONE_PAUSE_BELOW_FLOOR {floors['DRONE_PAUSE_BELOW_FLOOR']!r} ignored "
                         f"(outside the row's range)")
        else:
            seeds["drones.pause_below_floor"] = value
    return seeds, notes


def _field_in_bounds(key, value):
    """True when `value` passes the strategy field's own min/max. A migration
    seed outside the range would make _commit reject the whole section."""
    field = strategies.FIELD_BY_KEY.get(key)
    if field is None:
        return True
    if field.min is not None and value < field.min:
        return False
    if field.max is not None and value > field.max:
        return False
    return True


def _migration_seeds(raw, base):
    """The 4c seeds that differ from the preset's own values."""
    seeds, notes = _seed_chain_drones(raw or {})
    for note in notes:
        _warn(f"[STRATEGY] migration: {note}")
    return {key: value for key, value in seeds.items() if base.get(key) != value}


def migration_section(workflows, raw=None):
    """The store a phase 1 configuration migrates to: the phase 1 record's
    nearest preset, plus one override per field that differs from it, plus the
    other presets' old level keys (_seeded_overrides)."""
    raw = _raw_settings() if raw is None else raw
    legacy = _build(workflows, raw)
    name = legacy.name if legacy.name in strategies.PRESETS else "deep"
    base = strategies.preset(name)

    def level(field, value):
        """The derived level, or the preset's own when the legacy one is
        negative: the candidate must validate, and one bad old key must not
        block the rest of the migration (review follow-up 5, CR F13)."""
        if value < 0:
            _warn(f"[STRATEGY] migration: {field} {value} ignored "
                  f"(a prestige level cannot be negative)")
            return base[field]
        return value

    mode_activities = strategies.FLOOR_MODE_ACTIVITIES.get(legacy.floor_mode, {})
    derived = {
        "prestige.rule": legacy.prestige.rule,
        "prestige.at_level": level("prestige.at_level", legacy.prestige.at_level),
        "prestige.latest_level": level("prestige.latest_level", legacy.prestige.latest_level),
        "floor_mode": legacy.floor_mode,
        "activities.target_farm": ACTIVITY_TARGET_FARM in legacy.activities,
        "activities.delve": ACTIVITY_DELVE in legacy.activities,
        "activities.star_park": bool(mode_activities.get(ACTIVITY_STAR_PARK, False)),
        "activities.star_follow": bool(mode_activities.get(ACTIVITY_STAR_FOLLOW, False)),
        "activities.vein_spend": bool(mode_activities.get(ACTIVITY_VEIN_SPEND, False)),
        "activities.hold": bool(mode_activities.get(ACTIVITY_HOLD, False)),
        "buy.upgrades": legacy.buy.upgrades,
        "buy.buy_all_passes": legacy.buy.buy_all_passes,
        "buy.contracts": legacy.buy.contracts if legacy.buy.contracts in strategies.CONTRACT_PLANS
        else _contract_plan(raw),
        "buy.contracts_on": legacy.buy.contracts != "off",
        "buy.sell_surplus": legacy.buy.sell_surplus,
        "buy.prestige_transmuter": bool(legacy.buy.before_prestige),
        "buy.prestige_bomb": _prestige_bomb(legacy.buy.before_prestige),
        "buy.exp_gain_rush": _workflow_enabled(workflows, "exp_gain_rush"),
    }
    flat = _flat_for(legacy)
    for key in ("chain.run_floor", "chain.default", "chain.always_running",
                "drones.protocol"):
        value = flat[key]
        if not _field_in_bounds(key, value):
            # A hand-edited old setting outside the row's range must not make
            # the first migration fail closed: the preset value wins.
            value = base[key]
        derived[key] = value
    active = {}
    for key, value in derived.items():
        base_value = base[key]
        if key == "prestige.rule":
            # A file cannot hold a non-never rule (only the owner's switch can
            # arm it), so carry the derived arming as the marker instead.
            if value == base_value:
                pass
            elif value == "never":
                active[key] = "never"
            else:
                active[strategies.ARMED_KEY] = True
            continue
        if key == "floor_mode" and base_value == "setting":
            base_value = _floor_mode_from("setting")
        if value != base_value:
            active[key] = value
    overrides = {preset_name: dict(fields) for preset_name, fields in _seeded_overrides().items()}
    # The active preset's derived fields win over a seeded value with the same key.
    overrides.setdefault(name, {}).update(active)
    # The Chain and drone rows carry only explicit old settings (phase 4c).
    for key, value in _migration_seeds(raw, base).items():
        overrides.setdefault(name, {})[key] = value
    overrides = {preset_name: fields for preset_name, fields in overrides.items() if fields}
    return {"active": name, "overrides": overrides, "version": strategies.STORE_VERSION}


def _saved_auto_raw():
    from features import workflows
    return workflows.saved_auto_raw()


def _upgrade_store(raw):
    """The phase 4c/4d seed on a store that already exists: one commit adds the
    Chain and drone rows the old settings imply, maps every preset's 4c suit
    rows to `drones.protocol` (config.strategies.map_retired_suit_rows, on the
    read) and rewrites the store at STORE_VERSION. Idempotent: a store at that
    version is left alone. Never raises; returns the section read back (or None
    on failure)."""
    state = {"seeded": [], "clicks_rows": 0}

    def mutate(section):
        version = _safe_int(section.get("version"), 1)
        if version >= strategies.STORE_VERSION:
            return None
        name = section["active"]
        base = strategies.preset(name)
        seeds = _migration_seeds(raw, base)
        if version >= 3:
            # A version-3 store already has every 4c row, `drones.pause_below_floor`
            # included: seeding it again would replace the preset's default with the
            # old setting's value for an owner who removed the override on purpose.
            seeds = {}
        elif version >= 2:
            # A version-2 store already has the Chain and suit rows: only the
            # row added by version 3 may be seeded. (Version 4 converts the
            # stored suit rows below; it seeds nothing more.)
            seeds = {key: value for key, value in seeds.items()
                     if key == "drones.pause_below_floor"}
        overrides = {preset: dict(fields) for preset, fields in (section.get("overrides") or {}).items()}
        fields = overrides.setdefault(name, {})
        for key, value in seeds.items():
            # An explicit store value wins over the old settings (a later
            # migration must not undo an owner edit on the card).
            if key not in fields:
                fields[key] = value
                state["seeded"].append(f"{key}={value!r}")
        overrides = {preset: fields for preset, fields in overrides.items() if fields}
        old = {**section, "version": strategies.STORE_VERSION}
        if version < 6 and isinstance(section.get("rows"), dict):
            # Version 6 moved the clicks to the card: a row that only repeated
            # the old per-row default stops overriding it (owner 2026-12-28).
            stripped = {}
            for preset_name, row_map in section["rows"].items():
                if not isinstance(row_map, dict):
                    stripped[preset_name] = row_map
                    continue
                clean_rows = {row_id: strip_default_clicks(value)
                              for row_id, value in row_map.items()}
                # A row that is now the preset's own default stops being stored.
                for row_id in list(clean_rows):
                    try:
                        if clean_rows[row_id] == _default_combo_row(preset_name, row_id):
                            clean_rows.pop(row_id)
                    except ValueError:
                        pass
                if clean_rows:
                    stripped[preset_name] = clean_rows
                state["clicks_rows"] += sum(
                    1 for row_id, value in row_map.items()
                    if clean_rows.get(row_id, None) != value)
            old["rows"] = stripped
        return _section(name, overrides, old)
    
    result = _commit(mutate, confirm=True)
    if state["seeded"]:
        _warn("[STRATEGY] migration: 4c rows seeded on the active preset: "
              + ", ".join(state["seeded"]))
    if state["clicks_rows"]:
        _warn(f"[STRATEGY] migration: {state['clicks_rows']} stored row(s) now "
              "take the card's clicks default")
    return result["section"] if "section" in result else None


def _floor_mode_activity_upgrade(section):
    """A store from phase 2 or 3 may carry a `floor_mode` override and no
    activity overrides. Phase 4a reads the effective mode as those activities
    already; this writes the matching overrides once, so phase 4b can stop
    reading the mode without losing the owner's choice (plan section 7)."""
    overrides = section.get("overrides") or {}
    changed = False
    for preset_name, preset_fields in overrides.items():
        if preset_name not in strategies.PRESETS or not isinstance(preset_fields, dict):
            continue
        if "floor_mode" not in preset_fields:
            continue
        if any(key in preset_fields for key, _activity in strategies.ACTIVITY_FIELDS):
            continue
        floor = _floor_mode_from(preset_fields["floor_mode"])
        mapping = strategies.FLOOR_MODE_ACTIVITIES.get(floor, {})
        base = strategies.preset(preset_name)
        for key, activity in strategies.ACTIVITY_FIELDS:
            value = bool(mapping.get(activity, False))
            if value != base[key]:
                preset_fields[key] = value
                changed = True
    return _copy_section(section) if changed else None


def ensure_store(base_dir=None):
    """Once at start: migrate the strategy store when its section is missing,
    then mirror the policy switches. Never raises; returns the section.

    A file that cannot be read is left untouched (a corrupt user_settings.json
    must not be replaced with only a strategy section); the in-memory fallback
    is deep with prestige never, so this start cannot prestige."""
    global BASE_DIR, _initialized_dir
    if base_dir is not None:
        BASE_DIR = Path(base_dir)
    if _fallback_dir is not None and _fallback_dir != str(store_dir()):
        # Another root's fallback is not this root's answer (CR F5).
        _set_fallback(None)
    _invalidate_store()
    raw_readable = True
    try:
        raw = _raw_settings()
    except Exception as exc:
        _warn(f"[STRATEGY] migration: raw settings unreadable ({type(exc).__name__}: {exc}); "
              f"the old Chain / suit keys seed nothing")
        raw_readable = False
        raw = {}
    try:
        section = _read_store()
    except Exception as exc:
        _warn(f"[STRATEGY] migration: cannot read config/user_settings.json "
              f"({type(exc).__name__}: {exc}); using deep with prestige never")
        _set_fallback(_fallback_store_section())
        section = None
    if section is None and _fallback_for_root() is None:
        try:
            saved = _saved_auto_raw()
            if not isinstance(saved, dict):
                saved = {}
            candidate = migration_section(_switch_map(saved), raw)
            wrote = {}

            def migrate(_fresh):
                # Another writer may have created the section between the read
                # above and this commit; only a store that is still absent is
                # migrated, and a section that appeared is kept (review
                # follow-up 5, CR F16). `_commit` holds the lock and reads the
                # store again, so this second read sees the same state.
                if load_strategy_section(store_dir()) is not None:
                    wrote["kept"] = True
                    return None
                wrote["migrated"] = True
                return dict(candidate)

            # The migration carries over the owner's own configuration, so it
            # is not an owner action and needs no confirmation; it goes
            # through the same commit path for the lock and the mirror.
            section = _commit(migrate, confirm=True)["section"]
            _set_fallback(None)
            if wrote.get("kept"):
                _warn("[STRATEGY] migration: a strategy section appeared during "
                      "start; kept it")
            else:
                overrides = section["overrides"].get(section["active"], {})
                detail = ", ".join(f"{key}={value!r}"
                                   for key, value in sorted(overrides.items())) or "none"
                _warn(f"[STRATEGY] migration: active {section['active']} "
                      f"(prestige {_record(section).prestige.rule}), overrides: {detail} "
                      f"(from the old settings and temp/workflow_auto.json)")
        except Exception as exc:
            _warn(f"[STRATEGY] migration: {type(exc).__name__}: {exc}; "
                  f"using deep with prestige never")
            _set_fallback(_fallback_store_section())
            section = None
    elif section is not None:
        # Phase 4a (live): turn a saved floor-mode override into the matching
        # activity overrides. The record already derives them from the mode;
        # this keeps the store explicit for phase 4b's cutover. No migration
        # warning: an existing store stays an existing store.
        try:
            # Review follow-up 1 (CR F1): check a copy, then apply the upgrade
            # to the fresh section inside _commit, so a concurrent change to
            # the store is not overwritten by the stale section.
            if _floor_mode_activity_upgrade(_copy_section(section)) is not None:
                committed = _commit(_floor_mode_activity_upgrade, confirm=True)
                if committed.get("section") is not None:
                    section = committed["section"]
                    _warn("[STRATEGY] activities: floor-mode overrides saved as activity overrides")
        except Exception as exc:
            _warn(f"[STRATEGY] activities: could not persist the floor-mode activities "
                  f"({type(exc).__name__}: {exc}); the record still derives them")
        # Phase 4c: seed the Chain, drone and suit rows the old settings imply
        # on a store that already exists, then write STORE_VERSION.
        try:
            if _safe_int(section.get("version"), 1) < strategies.STORE_VERSION:
                upgraded = _upgrade_store(raw)
                if upgraded is not None:
                    section = upgraded
        except Exception as exc:
            _warn(f"[STRATEGY] migration: 4c store upgrade failed "
                  f"({type(exc).__name__}: {exc}); the old Chain / suit settings stay unread")
        # Phase 4a: turn a saved floor-mode override into the matching
        # activity overrides. The record already derives them from the mode;
        # this keeps the store explicit for phase 4b's cutover. No migration
        # warning: an existing store stays an existing store.
        try:
            # Review follow-up 1 (CR F1): check a copy, then apply the upgrade
            # to the fresh section inside _commit, so a concurrent change to
            # the store is not overwritten by the stale section.
            if _floor_mode_activity_upgrade(_copy_section(section)) is not None:
                committed = _commit(_floor_mode_activity_upgrade, confirm=True)
                if committed.get("section") is not None:
                    section = committed["section"]
                    _warn("[STRATEGY] activities: floor-mode overrides saved as activity overrides")
        except Exception as exc:
            _warn(f"[STRATEGY] activities: could not persist the floor-mode activities "
                  f"({type(exc).__name__}: {exc}); the record still derives them")
    # From here on a missing store means deep with prestige never, not the
    # phase 1 adapter (review follow-up 2, CR F3).
    _initialized_dir = str(store_dir())
    in_fallback = section is None
    if section is None:
        section = dict(_fallback_for_root() or _fallback_store_section())
    try:
        # In the fallback the runtime entries follow the conservative record in
        # memory, but the saved switches are left alone (CR F9): a failed start
        # must not rewrite temp/workflow_auto.json.
        sync_policy_switches(_record(section), persist=not in_fallback)
    except Exception as exc:
        _warn(f"[STRATEGY] could not mirror the policy switches: {type(exc).__name__}: {exc}")
    # PR 5: seed missing converted-worker Auto choices from the startup
    # settings before the settings migration hides their old names. A failed
    # seed keeps the legacy settings for the next start (a failed start must
    # not lose a saved worker choice).
    seeded = False
    try:
        from features import workflows
        if raw_readable:
            seeded = workflows.seed_saved_auto(raw).persisted
    except Exception as exc:
        _warn(f"[STRATEGY] worker Auto seed failed: {type(exc).__name__}: {exc}")
    # Phase 6: the strategy store above has now read every old Chain / suit /
    # floor-priority key, so the settings file can lose them, but only after
    # the worker Auto choices are safely persisted. One backup, one rewrite; a
    # document without old keys is left untouched (idempotent).
    if not seeded:
        _warn("[STRATEGY] settings migration postponed until the worker Auto "
              "choices are saved")
    else:
        try:
            from config import settings_migration
            # The old keys leave the file only once the store that was seeded
            # from them is saved at the current version (S4, old R12). A
            # fallback store or a failed store upgrade keeps them for the
            # next start.
            store_saved = (not in_fallback and _safe_int(section.get("version"), 1)
                           >= strategies.STORE_VERSION)
            backup = settings_migration.migrate_file(store_dir(), drop=store_saved)
            if backup is not None and store_saved:
                _warn(f"[STRATEGY] settings migration: moved and retired keys removed from "
                      f"config/user_settings.json (backup: config/{backup.name}; an older "
                      f"build needs that backup)")
            elif backup is not None:
                _warn(f"[STRATEGY] settings migration: new names added, old keys kept until "
                      f"the strategy store is saved (backup: config/{backup.name})")
        except Exception as exc:
            _warn(f"[STRATEGY] settings migration failed ({type(exc).__name__}: {exc}); "
                  f"the old keys stay in config/user_settings.json")
    return section


# ============ policy switches as views ============

def policy_switch_state(record=None):
    """{slug: enabled} for the five switches the strategy owns."""
    record = record or current()
    return {
        "auto_prestige": record.prestige.rule in ("level", "xp"),
        "contracts_delve": ACTIVITY_DELVE in record.activities,
        "target_upgrade": ACTIVITY_TARGET_FARM in record.activities,
        "contracts_buy": record.buy.contracts != "off",
        "exp_gain_rush": record.buy.exp_gain_rush,
    }


def policy_switch_enabled(slug):
    """Scheduling answer for one policy workflow. Fail closed: an unknown slug
    or an unreadable strategy means off."""
    if slug not in POLICY_SWITCHES:
        return False
    return bool(policy_switch_state().get(slug))


def sync_policy_switches(record=None, persist=True):
    """Mirror the five switches into temp/workflow_auto.json and the runtime
    entries (the strategy is the source; the mirror keeps a rollback honest).

    `persist=False` updates only the in-memory runtime entries: the no-store
    fallback must not rewrite the saved switches (review follow-up 4, CR F9)."""
    from features import workflows
    states = policy_switch_state(record)
    for slug in POLICY_SWITCHES:
        workflows.apply_policy_switch(slug, states[slug], persist=persist)


_ACTIVITY_KEYS = {key: activity for key, activity in strategies.ACTIVITY_FIELDS}


def _activity_differs_from_mode(fields, key, value):
    """An activity override that matches the preset but not the saved
    `floor_mode` must stay explicit (review follow-up 1, CR F8): the mode is
    the fallback for a missing activity field, so dropping the override would
    silently change the owner's choice."""
    if key not in _ACTIVITY_KEYS or "floor_mode" not in fields:
        return False
    floor = _floor_mode_from(fields["floor_mode"])
    mapping = strategies.FLOOR_MODE_ACTIVITIES.get(floor, {})
    return bool(value) != bool(mapping.get(_ACTIVITY_KEYS[key], False))


def _override(section, key, value, base):
    """Return a section with `key` overridden on the active preset; an override
    equal to the preset's own value is removed, and empty maps are dropped,
    except an activity that differs from the saved floor mode's fallback."""
    name = section["active"]
    overrides = {preset: dict(fields) for preset, fields in (section.get("overrides") or {}).items()}
    fields = overrides.setdefault(name, {})
    if value == base and not _activity_differs_from_mode(fields, key, value):
        fields.pop(key, None)
    else:
        fields[key] = value
    if not fields:
        overrides.pop(name, None)
    return _section(name, overrides, section)


def _section(name, overrides, old=None):
    """A section dict, keeping the store version and the combo keys of `old`
    when it has them (the combo rows are not overrides of a preset and every
    ordinary save must carry them along)."""
    out = {"active": name, "overrides": overrides}
    if isinstance(old, dict):
        if "version" in old:
            out["version"] = old["version"]
        # `rows` present, even as {}, means the rows were set up; absent
        # means they never were (docs/COMBO_ROWS_PLAN.md section 11.2). An
        # ordinary field save must not add the key to a store without it.
        if "rows" in old:
            out["rows"] = copy.deepcopy(old["rows"])
        if old.get("rows_previous"):
            out["rows_previous"] = copy.deepcopy(old["rows_previous"])
        if old.get("saved_combos"):
            out["saved_combos"] = copy.deepcopy(old["saved_combos"])
        if old.get("combo_defaults"):
            out["combo_defaults"] = copy.deepcopy(old["combo_defaults"])
    return out


def _save(section):
    saved = save_strategy_section(store_dir(), section)
    _invalidate_store()
    return saved


def _log_owner(section, message):
    try:
        from core.file_logger import bot_log
        bot_log(f"[STRATEGY] owner: {section['active']} {message} (dashboard)")
    except Exception:
        pass


# ============ the one commit path ============

class StoreReadError(ValueError):
    """The saved strategy file could not be read; no change was made.

    Subclasses ValueError for existing callers. The message keeps the parser
    or I/O detail; HTTP routes show a plain-English line and log this detail.
    """


class StalePreset(ValueError):
    """The card showed a different preset than the one now active: the edit is
    refused rather than landing on another preset (the dashboard reloads)."""

# Every store mutation (preset switch, field save, reset, the Auto-Prestige
# toggle and the migration) goes through _commit. It holds this lock across
# read-modify-write-mirror, so two dashboard tabs cannot lose each other's
# change, and it is the one place that decides whether a change would arm
# prestige (review follow-up 2, Muse B1/B2, CR F2/F6/F7).
_LOCK = threading.RLock()
_initialized_dir = None


def store_initialized():
    """True once ensure_store ran for the directory in use (the bot process).
    A missing store then means deep with prestige never, never the legacy
    adapter; before that (tests, tools) the adapter still answers."""
    return _initialized_dir is not None and _initialized_dir == str(store_dir())


def _fresh_section_read():
    """`(section, genuine)` read now. `genuine` is False when the file or the
    section is missing; raises StoreReadError when the file cannot be read, so
    a mutation never replaces a file it cannot parse."""
    try:
        loaded = load_strategy_section(store_dir())
    except (OSError, ValueError) as exc:
        raise StoreReadError(f"{type(exc).__name__}: {exc}") from exc
    if loaded is None:
        return dict(strategies.EMPTY_SECTION), False
    return loaded[0], True


def _copy_section(section):
    return _section(section["active"],
                    {name: dict(fields)
                     for name, fields in (section.get("overrides") or {}).items()},
                    section)


def _arming_candidate(section):
    """What a confirmed change would arm: the preset, its effective rule and
    the level the owner was shown."""
    record = _record(section)
    return {"preset": section["active"], "rule": record.prestige.rule,
            "at_level": record.prestige.at_level}


def _expect_mismatch(expect, candidate):
    """True when the confirmation does not name the candidate it was shown."""
    if not isinstance(expect, dict):
        return False
    return any(expect.get(key) != value for key, value in candidate.items())


def _commit(mutate, *, confirm=False, owner_action=None, preset=None, expect=None,
            require_store=False):
    """The one place the strategy store changes.

    Under the store lock: read the section again, check the edit is made on
    the preset the card showed, apply `mutate` to a copy, compare the
    effective prestige rule before and after, and refuse an arming change
    (never before, level/xp after) unless `confirm is True`. A confirmation is
    bound to what the owner was shown: `expect` is the candidate from the 409,
    and when the recomputed candidate differs the call asks again instead of
    writing (review follow-up 4, CR F4). Then validate, write atomically,
    invalidate the cache, mirror the policy switches (a mirror failure is
    logged, the write stands) and log the owner action, all before releasing
    the lock.

    Returns {"needs_confirm": True, "preset", "rule", "at_level"} when the
    change needs the owner's confirmation, else {"section", "payload"}.
    """
    with _LOCK:
        section, genuine = _fresh_section_read()
        if require_store and not genuine:
            raise ValueError("the strategy store is unavailable: no saved section to update")
        if preset is not None and section.get("active") != preset:
            raise StalePreset(
                f"strategy: the active preset is {section['active']!r}, not {preset!r}; "
                f"reload the card and repeat the change")
        before = _record(section)
        changed = mutate(_copy_section(section))
        if changed is not None:
            section = changed
        section = strategies.validate_section(section)
        after = _record(section)
        candidate = _arming_candidate(section)
        arming = before.prestige.rule == "never" and after.prestige.rule in ("level", "xp")
        stale = isinstance(expect, dict) and _expect_mismatch(expect, candidate)
        # The confirmation is checked on its own, not only for an arming
        # change: an armed-to-armed edit must still match what the owner saw
        # (review follow-up 5, CR F8). No `expect` means an unbound call (the
        # Auto-Prestige switch, scripts), which is unchanged.
        if (arming and confirm is not True) or stale:
            if stale:
                _warn("[STRATEGY] the store changed since the owner was shown "
                      f"{candidate['preset']} {candidate['rule']} at "
                      f"{candidate['at_level']}; asking again")
            return {"needs_confirm": True, **candidate}
        saved = save_strategy_section(store_dir(), section)
        _invalidate_store()
        if owner_action:
            message = owner_action(saved) if callable(owner_action) else owner_action
            if message:
                _log_owner(saved, message)
        try:
            sync_policy_switches(_record(saved))
        except Exception as exc:
            # The store is committed; a mirror problem must not report the
            # switch as failed (review follow-up 4, CR F10).
            _warn(f"[STRATEGY] could not mirror the policy switches: "
                  f"{type(exc).__name__}: {exc}")
        return {"section": saved, "payload": payload(saved)}


def _effective(name, overrides):
    """One preset's effective rule and level, with its own overrides and the
    armed marker applied; the card confirms a switch with these, not the
    preset's base values."""
    try:
        flat = strategies.resolve(name, overrides)
        rule = flat.get("prestige.rule")
        rule = rule if rule in strategies.PRESTIGE_RULES else "never"
        at_level = _safe_int(flat.get("prestige.at_level"), 0)
        if rule == "level" and at_level <= 0:
            rule = "xp"
        return rule, at_level
    except Exception:
        return "never", 0


# ============ policy switches as views ============

def toggle_policy_switch(slug):
    """The dashboard's Auto switch for a policy workflow: write the strategy
    field, then mirror it. The Auto-Prestige switch follows coordinator
    decision C and is itself the owner's explicit arming, so it commits with
    confirm=True; every other switch cannot change the prestige rule.

    While the store is unavailable the bot runs on the fallback record, which
    is not what a save would start from: toggling would write the deep preset's
    defaults and change the other five switches, so the switch is refused
    instead (review follow-up 5, CR F12). `toggle_wf` logs the refusal and
    reports the state that is still shown."""
    if slug not in POLICY_SWITCHES:
        raise KeyError(slug)
    if store_unavailable():
        raise RuntimeError(
            "the strategy store is unavailable (config/user_settings.json cannot be read); "
            f"fix the file and restart before using the Auto switches ({slug} unchanged)")
    state = {}

    def mutate(section):
        name = section["active"]
        new = not policy_switch_state(_record(section))[slug]
        state["new"] = new
        if slug != "auto_prestige":
            key = POLICY_FIELDS[slug]
            state["rule"] = None
            return _override(section, key, new, strategies.preset(name)[key])
        overrides = {p: dict(f) for p, f in (section.get("overrides") or {}).items()}
        fields = overrides.setdefault(name, {})
        if new:
            # Arming: drop a stored "never" and, on a never preset, record the
            # owner's intent with the marker (a file cannot carry a rule).
            fields.pop("prestige.rule", None)
            if strategies.preset(name)["prestige.rule"] == "never":
                fields[strategies.ARMED_KEY] = True
        else:
            fields.pop(strategies.ARMED_KEY, None)
            if strategies.preset(name)["prestige.rule"] != "never":
                fields["prestige.rule"] = "never"
            else:
                fields.pop("prestige.rule", None)
        if fields:
            overrides[name] = fields
        else:
            overrides.pop(name, None)
        state["rule"] = _record(_section(name, overrides, section)).prestige.rule
        return _section(name, overrides, section)

    def action(saved):
        if slug == "auto_prestige":
            return f"prestige {state.get('rule')}"
        key = POLICY_FIELDS[slug]
        return f"{key} {'on' if state.get('new') else 'off'}"

    result = _commit(mutate, confirm=(slug == "auto_prestige"), owner_action=action)
    if result.get("needs_confirm"):
        raise RuntimeError("the Auto-Prestige switch must confirm its own arming")
    return bool(state.get("new"))


# ============ dashboard store actions ============

def payload(section=None):
    """Everything the Strategy card renders: presets (with their effective
    rule, overrides included), active, effective prestige, and the active
    preset's fields with their preset values.

    When the bot runs on the conservative no-store fallback the card shows
    that same record and `store_unavailable: true` (review follow-up 4,
    CR F8), so the two never disagree."""
    unavailable = False
    if section is None:
        unavailable = store_unavailable()
        section = _fallback_store_section() if unavailable else _store_section()
    name = section["active"]
    overrides = (section.get("overrides") or {}).get(name, {})
    base = strategies.preset(name)
    flat = strategies.resolve(name, overrides)
    record = _record(section)
    fields_out = []
    combo_actuate = combo_rows_actuate()
    for field in strategies.FIELDS:
        if not field.editable:
            continue
        if combo_actuate and field.key == "drones.protocol":
            # Replaced by the combo rows' drones while the switch is on; the
            # store and the API still accept it when it is shown again.
            continue
        value = flat[field.key]
        fields_out.append({**field.field_dict(), "value": value, "preset_value": base[field.key],
                           "changed": value != base[field.key]})
    presets = []
    for preset_name in strategies.PRESET_NAMES:
        rule, at_level = _effective(preset_name,
                                    (section.get("overrides") or {}).get(preset_name, {}))
        presets.append({**strategies.preset_meta(preset_name),
                        "rule": rule, "at_level": at_level, "prestiges": rule != "never"})
    return {
        "active": name,
        "presets": presets,
        "prestige": {"rule": record.prestige.rule, "at_level": record.prestige.at_level,
                     "latest_level": record.prestige.latest_level, "source": record.prestige.source,
                     "after_minutes": record.prestige.after_minutes,
                     "at_floor": record.prestige.at_floor},
        "floor_mode": record.floor_mode,
        # Derived from the floor mode; shown beside buy.buy_all_passes so the
        # stored limit and the pets/happybot "every pass" are not confused.
        "buy_all_unlimited": record.buy.buy_all_unlimited,
        "combo_actuate": combo_actuate,
        "fields": fields_out,
        "changed": any(f["changed"] for f in fields_out),
        "store_unavailable": unavailable,
    }


def set_active(name, *, confirm=False, expect=None):
    """Switch the active preset. The card asks first when the switch would
    arm prestige (the API answers 409 needs_confirm); the effective rule of
    the target, overrides included, is what counts."""
    if name not in strategies.PRESETS:
        raise ValueError(f"strategy.active: expected one of {', '.join(strategies.PRESET_NAMES)}")
    state = {}

    def mutate(section):
        state["changed"] = section["active"] != name
        if not state["changed"]:
            return None
        section["active"] = name
        return section

    def action(saved):
        return (f"active {name} (prestige {_record(saved).prestige.rule})"
                if state.get("changed") else None)

    result = _commit(mutate, confirm=confirm, owner_action=action, expect=expect)
    return result if result.get("needs_confirm") else result["payload"]


def set_field(key, value, *, preset=None, confirm=False, expect=None):
    """Save one override on the active preset and mirror the switches. The
    prestige rule is not accepted here (the Auto-Prestige switch owns it), and
    `preset` is the one the card was showing: an edit on a preset that is no
    longer active is rejected inside the lock."""
    field = strategies.FIELD_BY_KEY.get(key)
    if field is None:
        raise ValueError(f"{key}: unknown strategy field")
    if not field.editable:
        raise ValueError(f"{key}: set it with the Auto-Prestige switch")
    value = strategies.check_field(key, value)

    def mutate(section):
        name = section["active"]
        return _override(section, key, value, strategies.preset(name)[key])

    result = _commit(mutate, confirm=confirm, preset=preset, expect=expect,
                     owner_action=f"{key} {value!r}")
    return result if result.get("needs_confirm") else result["payload"]


def reset_field(key, *, preset=None, confirm=False, expect=None):
    """Drop one override, revealing the preset's own value. The prestige rule
    is refused: only the Auto-Prestige switch may arm or disarm it."""
    if key == "prestige.rule":
        raise ValueError("prestige.rule: reset it with the Auto-Prestige switch")
    if key not in strategies.FIELD_BY_KEY or key == strategies.ARMED_KEY:
        raise ValueError(f"{key}: unknown strategy field")
    state = {}

    def mutate(section):
        name = section["active"]
        overrides = {p: dict(f) for p, f in (section.get("overrides") or {}).items()}
        fields = overrides.get(name, {})
        state["changed"] = key in fields
        if not state["changed"]:
            return None
        fields.pop(key)
        if fields:
            overrides[name] = fields
        else:
            overrides.pop(name, None)
        return _section(name, overrides, section)

    def action(saved):
        return f"{key} reset" if state.get("changed") else None

    result = _commit(mutate, confirm=confirm, preset=preset, expect=expect,
                     owner_action=action)
    return result if result.get("needs_confirm") else result["payload"]


def reset_all(*, preset=None, confirm=False, expect=None):
    """Drop every override of the active preset. On a preset whose own rule
    prestiges, this can arm prestige, so it takes the same confirmation."""
    state = {}

    def mutate(section):
        name = section["active"]
        overrides = {p: dict(f) for p, f in (section.get("overrides") or {}).items()}
        state["changed"] = bool(overrides.pop(name, None))
        if not state["changed"]:
            return None
        return _section(name, overrides, section)

    def action(saved):
        return "all changes reset" if state.get("changed") else None

    result = _commit(mutate, confirm=confirm, preset=preset, expect=expect,
                     owner_action=action)
    return result if result.get("needs_confirm") else result["payload"]


# ============ combo rows and saved combos ============
# docs/COMBO_ROWS_PLAN.md section 11.2. The rows sit beside `overrides`, never
# inside it, so no prestige field or level is ever touched by a row change.
# Every write goes through `_commit` like the other store actions; the row
# defaults live in config.strategies.COMBO_ROWS.

class ComboNotFound(KeyError):
    """No saved combo has this name (the API answers 404)."""


def combo_rows_actuate():
    """COMBO_ROWS_ACTUATE (Tuning, live, default off): the combo rows decide
    bombs, pulse and suits and the old rules are the reverse shadow
    (docs/COMBO_ROWS_PLAN.md PR 3). Read at call time, never at import."""
    return bool(getattr(s, "COMBO_ROWS_ACTUATE", False))


def _combo_section(section=None):
    if section is not None:
        return section
    if store_unavailable():
        return _fallback_store_section()
    return _store_section()


def strip_default_clicks(row):
    """A copy of `row` without its clicks when they are exactly what the card's
    clicks default now provides, otherwise `row` unchanged (store version 6).

    Strip, fill the default back in, and compare: only a row whose clicks are
    the default loses them, so a real override is never touched."""
    from features.policy import combos
    if not isinstance(row, dict) or not combos.names_extra(row):
        return row
    bare = {key: value for key, value in row.items() if key != "extra"}
    steps = []
    for step in row.get("steps") or ():
        if not isinstance(step, dict):
            return row
        rest = {key: value for key, value in step.items() if key != "extra"}
        if set(rest) - {"from"}:
            steps.append(rest)
    bare["steps"] = steps
    try:
        if combos.validate_row(combos.with_defaults(bare)) == combos.validate_row(row):
            return bare
    except ValueError:
        return row
    return row


def _default_combo_row(preset, row):
    from features.policy import combos
    if preset not in strategies.COMBO_ROWS:
        raise ValueError(f"preset: unknown combo row preset {preset!r}")
    try:
        base = strategies.COMBO_ROWS[preset][row]
    except KeyError:
        raise ValueError(f"{row}: no default row for preset {preset!r}") from None
    return combos.validate_row(base)


def _combo_value(section, preset, row):
    from features.policy import combos
    if not rows_stored(section):
        return combo_rows_from_legacy(section, preset)[row]
    stored = ((section.get("rows") or {}).get(preset) or {}).get(row)
    if stored is not None:
        return combos.validate_row(stored)
    return _default_combo_row(preset, row)


def combo_rows_from_legacy(section=None, preset=None):
    """The rows carried over from the live old settings for one preset
    (docs/COMBO_ROWS_PLAN.md section 4). Used while `rows` is absent so the
    read-only card and effective_rows show what the bot would do.

    The derivation goes through beliefs' cache so the API, the card and the
    check share one cached answer for the same settings and preset."""
    from features import beliefs
    section = _combo_section(section)
    name = section["active"] if preset is None else preset
    return beliefs.legacy_rows_cached(section, name)


def effective_rows(preset=None, section=None):
    """{row: value} for one preset: the stored row where one exists, else the
    preset's default from config.strategies.COMBO_ROWS. While `rows` itself
    is absent the old settings are carried over (section 11.2)."""
    from features.policy import combos
    section = _combo_section(section)
    name = section["active"] if preset is None else preset
    if name not in strategies.COMBO_ROWS:
        raise ValueError(f"preset: unknown combo row preset {name!r}")
    if not rows_stored(section):
        return combo_rows_from_legacy(section, name)
    stored = ((section.get("rows") or {}).get(name) or {})
    return {row_id: combos.validate_row(stored[row_id] if row_id in stored
                                       else strategies.COMBO_ROWS[name][row_id])
            for row_id in combos.ROWS}


def payload_rows(preset=None, section=None):
    """The API's rows list: value, preset value, changed and the previous
    value of each of the four rows."""
    from features.policy import combos
    section = _combo_section(section)
    name = section["active"] if preset is None else preset
    stored_rows = rows_stored(section)
    effective = effective_rows(name, section)
    previous = ((section.get("rows_previous") or {}).get(name) or {})
    out = []
    for row_id in combos.ROWS:
        preset_value = combos.validate_row(strategies.COMBO_ROWS[name][row_id])
        value = effective[row_id]
        prev = previous.get(row_id)
        out.append({
            "id": row_id,
            "label": combos.ROW_LABELS[row_id],
            "value": value,
            "preset_value": preset_value,
            "changed": bool(stored_rows and value != preset_value),
            "previous": combos.validate_row(prev) if prev is not None else None,
        })
    return out


def combo_defaults(section=None):
    """The card's own settings: clicks, clicks_from and vein_swap
    (docs/COMBO_ROWS_PLAN.md section 4). Absent or invalid reads as the repo
    defaults, so the card is never left without clicks."""
    from features.policy import combos
    section = _combo_section(section)
    try:
        return combos.validate_defaults(section.get("combo_defaults"))
    except ValueError as exc:
        _warn(f"[STRATEGY] combo defaults unusable ({exc}); the defaults apply")
        return combos.repo_defaults()


def set_combo_defaults(value, *, preset):
    """Save the card's own settings, whole. A value equal to the repo defaults
    removes the stored key. Not per preset: one value for the whole card
    (owner 2026-12-28)."""
    from features.policy import combos
    clean = combos.validate_defaults(value)
    state = {"before": None}

    def mutate(section):
        before = combo_defaults(section)
        state["before"] = before
        if before == clean:
            return None
        out = dict(section)
        if clean == combos.repo_defaults():
            out.pop("combo_defaults", None)
        else:
            out["combo_defaults"] = dict(clean)
        out["version"] = strategies.STORE_VERSION
        return out

    def action(saved):
        if state["before"] == clean:
            return None
        return ("card defaults: "
                f"{clean['clicks']} clicks from floor {clean['clicks_from']}, "
                f"past the last vein floor {clean['vein_swap']}")

    result = _commit(mutate, confirm=False, preset=preset, owner_action=action)
    return result if result.get("needs_confirm") else result["payload"]


def reset_combo_defaults(*, preset):
    """Drop the card's own settings, restoring the repo defaults."""
    from features.policy import combos
    return set_combo_defaults(combos.repo_defaults(), preset=preset)


def saved_combos(section=None):
    """The saved combos, newest last, as stored."""
    from features.policy import combos
    section = _combo_section(section)
    return [{"name": item["name"], "value": combos.validate_row(item["value"])}
            for item in (section.get("saved_combos") or [])]


def _combo_maps(section):
    """Private deep copies of the stored rows and previous rows."""
    rows = {preset: {row: copy.deepcopy(value) for row, value in (row_map or {}).items()}
            for preset, row_map in (section.get("rows") or {}).items()}
    previous = {preset: {row: copy.deepcopy(value) for row, value in (row_map or {}).items()}
                for preset, row_map in (section.get("rows_previous") or {}).items()}
    return rows, previous


def _clean_combo_maps(section, rows, previous):
    rows = {preset: row_map for preset, row_map in rows.items() if row_map}
    previous = {preset: row_map for preset, row_map in previous.items() if row_map}
    # Even empty, the key stays: `{}` means all rows are at their defaults
    # and the old settings must not be carried over again.
    section["rows"] = rows
    if previous:
        section["rows_previous"] = previous
    else:
        section.pop("rows_previous", None)
    # The store now carries the combo keys: it is a current-version store.
    section["version"] = strategies.STORE_VERSION
    return section


def _combo_row_brief(value):
    drones = value["drones"]
    drones_text = drones if isinstance(drones, str) else "+".join(drones)
    extra = value.get("extra")
    clicks = extra["clicks"] if isinstance(extra, dict) else "default"
    return (f"bomb {value['auto']}, pulse {value['pulse']}, "
            f"clicks {clicks}, drones {drones_text}, "
            f"steps {len(value.get('steps') or ())}")


def rows_stored(section=None):
    """True when the store's `rows` key is present as an object, even empty:
    the rows were set up. An absent key, or one that is not an object, means
    they were never written (docs/COMBO_ROWS_PLAN.md section 11.2)."""
    section = _combo_section(section)
    return isinstance(section.get("rows"), dict)


def store_rows(rows_by_preset):
    """The first write of the combo rows (the old-settings carry-over calls
    this): {preset: {row: value}}. It writes only while `rows` is still
    absent, checked inside the commit, and leaves out every row equal to its
    preset default. No `rows_previous` entry is written. One owner log line."""
    from features.policy import combos
    if not isinstance(rows_by_preset, dict):
        raise ValueError("rows: expected an object of preset row maps")
    clean_rows = {}
    for preset_name, row_map in rows_by_preset.items():
        if preset_name not in strategies.COMBO_ROWS:
            raise ValueError(f"preset: unknown combo row preset {preset_name!r}")
        if not isinstance(row_map, dict):
            raise ValueError(f"rows.{preset_name}: expected an object")
        kept = {}
        for row_id, value in row_map.items():
            if row_id not in combos.ROWS:
                raise ValueError(f"{row_id}: unknown combo row")
            # Clicks that are the card's default stop being a row override
            # (store version 6), so a carry-over of the live settings leaves
            # the rows at their preset defaults.
            clean = combos.validate_row(strip_default_clicks(
                combos.validate_row(value)))
            if clean != _default_combo_row(preset_name, row_id):
                kept[row_id] = clean
        if kept:
            clean_rows[preset_name] = kept
    state = {"wrote": False}

    def mutate(section):
        if isinstance(section.get("rows"), dict):
            return None
        state["wrote"] = True
        section["rows"] = copy.deepcopy(clean_rows)
        section["version"] = strategies.STORE_VERSION
        return section

    def action(saved):
        return "rows: stored from the old settings" if state["wrote"] else None

    result = _commit(mutate, confirm=False, owner_action=action, require_store=True)
    return result if result.get("needs_confirm") else result["payload"]


def _carry_combo_rows_into(section):
    """Carry every preset's rows over on a first row edit while the switch is
    on and `rows` is absent. All presets are derived and put in this same
    section (one commit); a derivation failure refuses the edit."""
    from features.policy import combos
    if isinstance(section.get("rows"), dict) or not combo_rows_actuate():
        return False
    if not store_available():
        raise ValueError("combo rows: cannot carry over the old settings without a saved strategy store")
    try:
        carried = {}
        for preset_name in strategies.PRESET_NAMES:
            rows = combo_rows_from_legacy(section, preset_name)
            kept = {}
            for row_id, value in rows.items():
                clean = combos.validate_row(strip_default_clicks(
                    combos.validate_row(value)))
                if clean != _default_combo_row(preset_name, row_id):
                    kept[row_id] = clean
            if kept:
                carried[preset_name] = kept
    except Exception as exc:
        raise ValueError(f"combo rows: cannot carry over the old settings: "
                         f"{type(exc).__name__}: {exc}") from None
    section["rows"] = carried
    section["version"] = strategies.STORE_VERSION
    return True


def set_row(row, value, *, preset):
    """Save one whole combo row on the active preset. Saving a row equal to
    the preset's own default removes the stored row. `rows_previous` records
    the value the row had before this change; an unchanged row writes no
    previous value."""
    from features.policy import combos
    if row not in combos.ROWS:
        raise ValueError(f"{row}: unknown combo row")
    clean = combos.validate_row(value)
    state = {"changed": False}

    def mutate(section):
        carried = _carry_combo_rows_into(section)
        name = section["active"]
        rows, previous = _combo_maps(section)
        preset_rows = rows.setdefault(name, {})
        before = _combo_value(section, name, row)
        base = _default_combo_row(name, row)
        state["changed"] = before != clean
        if not state["changed"]:
            if carried or "rows" not in section:
                return _clean_combo_maps(section, rows, previous)
            if clean == base and row in preset_rows:
                preset_rows.pop(row, None)
                return _clean_combo_maps(section, rows, previous)
            return None
        if clean == base:
            preset_rows.pop(row, None)
        else:
            preset_rows[row] = copy.deepcopy(clean)
        if not preset_rows:
            rows.pop(name, None)
        previous.setdefault(name, {})[row] = copy.deepcopy(before)
        return _clean_combo_maps(section, rows, previous)

    def action(saved):
        return f"row {row}: {_combo_row_brief(clean)}" if state["changed"] else None

    result = _commit(mutate, confirm=False, preset=preset, owner_action=action)
    return result if result.get("needs_confirm") else result["payload"]


def reset_row(row, *, preset):
    """Drop one stored row, restoring the preset's default; the value before
    the reset goes to `rows_previous`."""
    from features.policy import combos
    if row not in combos.ROWS:
        raise ValueError(f"{row}: unknown combo row")
    state = {"changed": False}

    def mutate(section):
        carried = _carry_combo_rows_into(section)
        name = section["active"]
        rows, previous = _combo_maps(section)
        preset_rows = rows.get(name) or {}
        if row not in preset_rows:
            if carried or "rows" not in section:
                return _clean_combo_maps(section, rows, previous)
            return None
        before = _combo_value(section, name, row)
        base = _default_combo_row(name, row)
        preset_rows.pop(row, None)
        if preset_rows:
            rows[name] = preset_rows
        else:
            rows.pop(name, None)
        state["changed"] = before != base
        if state["changed"]:
            previous.setdefault(name, {})[row] = copy.deepcopy(before)
        return _clean_combo_maps(section, rows, previous)

    def action(saved):
        return f"row {row}: reset" if state["changed"] else None

    result = _commit(mutate, confirm=False, preset=preset, owner_action=action)
    return result if result.get("needs_confirm") else result["payload"]


def reset_rows(*, preset):
    """Drop all four stored rows of the active preset; each row whose value
    actually changes records its old value in `rows_previous`. This is the
    Bombs & drones card's "Reset all": the Strategy card's reset_all leaves
    the rows alone."""
    state = {"changed": False}

    def mutate(section):
        carried = _carry_combo_rows_into(section)
        name = section["active"]
        rows, previous = _combo_maps(section)
        preset_rows = rows.get(name)
        if not preset_rows:
            if carried or "rows" not in section:
                return _clean_combo_maps(section, rows, previous)
            return None
        changed_rows = []
        for row in list(preset_rows):
            before = _combo_value(section, name, row)
            base = _default_combo_row(name, row)
            if before != base:
                previous.setdefault(name, {})[row] = copy.deepcopy(before)
                changed_rows.append(row)
        rows.pop(name, None)
        state["changed"] = bool(changed_rows)
        return _clean_combo_maps(section, rows, previous)

    def action(saved):
        return "rows: all reset" if state["changed"] else None

    result = _commit(mutate, confirm=False, preset=preset, owner_action=action)
    return result if result.get("needs_confirm") else result["payload"]


def save_combo(name, value):
    """Save a named combo (at most 20; a repeated name replaces its value)."""
    from features.policy import combos
    try:
        name = combos.clean_name(name)
    except ValueError as exc:
        raise ValueError(f"combo name: {exc}") from None
    clean = combos.validate_row(value)
    state = {"changed": False}

    def mutate(section):
        saved = [{"name": item["name"], "value": copy.deepcopy(item["value"])}
                 for item in (section.get("saved_combos") or [])]
        for index, item in enumerate(saved):
            if item["name"] == name:
                if item["value"] == clean:
                    state["changed"] = False
                    return None
                saved[index] = {"name": name, "value": copy.deepcopy(clean)}
                state["changed"] = True
                break
        else:
            if len(saved) >= combos.MAX_SAVED:
                raise ValueError(f"saved combos: at most {combos.MAX_SAVED}")
            saved.append({"name": name, "value": copy.deepcopy(clean)})
            state["changed"] = True
        section["saved_combos"] = saved
        section["version"] = strategies.STORE_VERSION
        return section

    def action(saved):
        return f"combo {name!r} saved" if state["changed"] else None

    result = _commit(mutate, confirm=False, owner_action=action, require_store=True)
    return result if result.get("needs_confirm") else result["payload"]


def delete_combo(name):
    """Delete one saved combo; ComboNotFound when the name is not stored."""
    from features.policy import combos
    try:
        name = combos.clean_name(name)
    except ValueError as exc:
        raise ValueError(f"combo name: {exc}") from None

    def mutate(section):
        saved = [{"name": item["name"], "value": copy.deepcopy(item["value"])}
                 for item in (section.get("saved_combos") or [])]
        remaining = [item for item in saved if item["name"] != name]
        if len(remaining) == len(saved):
            raise ComboNotFound(f"combo {name!r}: not found")
        if remaining:
            section["saved_combos"] = remaining
        else:
            section.pop("saved_combos", None)
        section["version"] = strategies.STORE_VERSION
        return section

    result = _commit(mutate, confirm=False, owner_action=f"combo {name!r} deleted",
                     require_store=True)
    return result if result.get("needs_confirm") else result["payload"]
