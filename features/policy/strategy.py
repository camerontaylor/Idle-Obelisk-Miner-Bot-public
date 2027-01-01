# features/policy/strategy.py - one record answers every "which mode?" question
"""The strategy record, phase 2 of the redesign
(docs/archive/ARCHITECTURE_PROPOSAL.md section 5,
docs/archive/ARCHITECTURE_IMPLEMENTATION_PLAN.md sections 4 and 5).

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

# The activity names of the design (section 5) that phase 2 derives.
ACTIVITY_TARGET_FARM = "target_farm"
ACTIVITY_DELVE = "delve"
# The floor activities phase 4a adds through `strategies.ACTIVITY_FIELDS`.
ACTIVITY_STAR_PARK = "star_park"
ACTIVITY_STAR_FOLLOW = "star_follow"
ACTIVITY_HOLD = "hold"
# The stored switch of each activity that has one of its own. The two star
# activities come from one switch and its three rules (`_star_activities`).
_ACTIVITY_NAMES = {"activities.target_farm": ACTIVITY_TARGET_FARM,
                   "activities.delve": ACTIVITY_DELVE,
                   "activities.hold": ACTIVITY_HOLD}


def _star_activities(flat):
    """(activities, buffs) for the switch "Follow stars" and its rules (owner
    2027-01-01: any rule is enough, and the switch has to be on):
    star_park while one of `buffs` runs, star_follow always."""
    buffs = frozenset(buff for key, buff in strategies.STAR_BUFF_FIELDS if flat.get(key) is True)
    found = set()
    if flat.get("activities.star_park") is True:
        if buffs:
            found.add(ACTIVITY_STAR_PARK)
        if flat.get("activities.star_follow") is True:
            found.add(ACTIVITY_STAR_FOLLOW)
    return found, buffs


def _order(keys):
    """`activities.order` (row keys) as activity names; the default order for
    anything that does not name every main activity once."""
    names = dict(strategies.MAIN_ACTIVITIES)
    try:
        return tuple(names[key] for key in strategies.check_field(strategies.ORDER_FIELD, keys))
    except ValueError:
        return tuple(names[key] for key in strategies.DEFAULT_ORDER)

# The five workflows whose Auto switch is a strategy control from phase 2.
# `grainbow_fire` (activities.rainbow) went with Grainbow (PR 1 of
# docs/COMBO_ROWS_PLAN.md).
POLICY_SWITCHES = ("auto_prestige", "contracts_delve",
                   "target_upgrade", "contracts_buy", "exp_gain_rush")
POLICY_FIELDS = {
    "contracts_delve": "activities.delve",
    "target_upgrade": "activities.target_farm",
    "contracts_buy": "buy.contracts_on",
}
# `exp_gain_rush` has no field (docs/SIMPLIFY_PLAN.md S3c): the setting
# EXP_GAIN_TARGET above 0 is its switch (`exp_gain_rush_on`).


def exp_gain_rush_on():
    """The Exp Gain rush runs while an Exp Gain target is set. Unreadable
    means off."""
    try:
        from features import econ
        return econ.target() > 0
    except Exception:
        return False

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
class Chain:
    """The Chain table's strategy rows (design 7.3)."""
    always_running: bool = False  # a strategy row; no longer the buying switch
    run_floor: int = 0            # run from this floor down; 0 = no floor row
    default: str = "running"      # otherwise: running unless the strategy sets paused


@dataclass(frozen=True)
class Drones:
    """The drone rows of the strategy (design 7.4). Which suits are worn is
    the combo row's `drones` (features/policy/combos.py); `switching` off
    stops every suit change."""
    switching: bool = True            # owner toggle 2026-12-13: off = no suit changes at all
    pause_below_floor: int = 0        # right toggle: all drones paused below (0: always running)


@dataclass(frozen=True)
class Buy:
    """What this run buys (design section 7.7).

    Two fields can both mean "no limit", and they are not the same switch:
    `buy_all_unlimited` is the stored switch `buy.every_pass` (the Pets and
    Happy-Bot presets run Buy All through every pass), while `buy_all_passes`
    is the stored limit the others use; there 0 means no limit as well
    (`econ.buy_all_spent`). Neither replaces the other.
    """
    upgrades: bool = True
    buy_all_unlimited: bool = False       # buy.every_pass: Buy All on every pass
    craft_buy_before_prestige: bool = False   # buy.every_pass: Craft + Buy before the prestige
    buy_all_passes: int = 0      # stored limit; 0 = no limit
    contracts: str = "off"       # the contract plan, "off" while contract buying is off
    sell_surplus: bool = False
    before_prestige: tuple = ()


@dataclass(frozen=True)
class Strategy:
    """The mode the bot is in: the active preset with its overrides.

    A `level` rule with `at_level` 0 resolves to `xp` (coordinator decision C):
    the bot never prestiges at level 0.
    """
    name: str = "deep"
    prestige: Prestige = Prestige()
    activities: frozenset = frozenset()
    # The main activities, first = gets the miner first (`activities.order`);
    # "star_park" stands for both star activities.
    order: tuple = tuple(activity for _key, activity in strategies.MAIN_ACTIVITIES)
    star_buffs: frozenset = frozenset(strategies.STAR_BUFFS)   # the buffs star_park goes for
    # The parameters the floor modes stood for (store version 9, docs/
    # SIMPLIFY_PLAN.md S3b). The defaults are the conservative ones.
    star_after_climb: bool = False    # stars and the climb-floor hold only after the climb
    star_park_follow: bool = False    # a buff follows the deepest star (else: a kept park, floor 19+)
    lowest_stone: bool = False        # the lowest star floor of the Stone zone
    hold_floor: int = 0               # the floor `hold` stays on in a run that never prestiges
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


def legacy_floor_mode(raw=None):
    """The old FLOOR_PRIORITY value of a configuration that has no strategy
    store yet. Only the first migration (`_build`) reads it."""
    return strategies.legacy_floor_mode(
        _legacy_value(raw, "FLOOR_PRIORITY", strategies.LEGACY_FLOOR_MODE_DEFAULT))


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
        source = "strategy happybot"
    elif mode == "pets":
        mode_level, bad_mode = _level_setting("PETS_PRESTIGE_LEVEL", raw)
        source = "strategy pets"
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
    # The one `bombs` key the old Chain rule read (`_old_destruct_floor`).
    bombs = raw.get("bombs")
    if isinstance(bombs, dict) and "BOMB_DESTRUCT_FLOOR" in bombs:
        out.setdefault("BOMB_DESTRUCT_FLOOR", bombs["BOMB_DESTRUCT_FLOOR"])
    return out


def _old_destruct_floor(floors):
    """BOMB_DESTRUCT_FLOOR as an old file saved it (its last default, 90, when
    it did not): the floor an old CHAIN_RUN_FLOOR of 0 stood for. The setting
    itself went with the old bomb rules; only this migration still reads a
    saved value (`_raw_floors` carries it over from the `bombs` section)."""
    from config.settings_migration import OLD_DESTRUCT_FLOOR_DEFAULT
    try:
        return max(0, int(floors.get("BOMB_DESTRUCT_FLOOR", OLD_DESTRUCT_FLOOR_DEFAULT)))
    except (TypeError, ValueError):
        return OLD_DESTRUCT_FLOOR_DEFAULT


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
                         run_floor=value or _old_destruct_floor(floors),
                         default="paused")
    return Chain(always_running=always, run_floor=0, default="running")


def _drones_fields(floors):
    """The old drone settings as the record's drone rows.
    GRAINBOW_CHAIN_SUIT "off" meant "no suit management": suit switching off.
    Any named suit meant the bot manages the suits; which ones is the combo
    rows' business now. DRONE_PAUSE_BELOW_FLOOR is the right toggle's row; an
    absent key adopts the preset default (55), an explicit 0 keeps the old
    always-running rule."""
    try:
        below = max(0, int(floors.get("DRONE_PAUSE_BELOW_FLOOR",
                                      strategies.DRONE_PAUSE_BELOW_DEFAULT) or 0))
    except (TypeError, ValueError):
        below = 0
    off = str(floors.get("GRAINBOW_CHAIN_SUIT", "")).strip().lower() == "off"
    return Drones(switching=not off, pause_below_floor=below)


def _build(workflows=None, raw=None):
    """The phase 1 record from the old settings and the given workflow map
    (`state.workflows` when omitted). `raw` is the saved settings file; only
    the 4c rows read it, to tell a saved old key from its registry default."""
    if workflows is None:
        import config.app_state as state
        workflows = getattr(state, "workflows", None) or {}
    floors = _raw_floors(_raw_settings() if raw is None else raw)
    mode = legacy_floor_mode(raw)
    rule, at_level, latest_level, source = _prestige_fields(workflows, mode, raw)
    name = _name(mode, rule, workflows)
    # The old floor mode as the parameters it stood for, on the preset this
    # configuration migrates to (config.strategies.dissolve_floor_mode).
    flags = {**strategies.preset(name), **strategies.stars_one_switch(strategies.dissolve_floor_mode(
        {"floor_mode": mode,
         "activities.delve": _workflow_enabled(workflows, "contracts_delve")}, name), name)}
    activities, star_buffs = _star_activities(flags)
    activities |= {activity for key, activity in _ACTIVITY_NAMES.items()
                   if key != "activities.target_farm" and flags[key] is True}
    if _workflow_enabled(workflows, "target_upgrade"):
        activities.add(ACTIVITY_TARGET_FARM)
    return Strategy(
        name=name,
        prestige=Prestige(rule=rule, at_level=at_level, latest_level=latest_level, source=source),
        activities=frozenset(activities),
        star_buffs=star_buffs,
        star_after_climb=flags["activities.star_follow.after_climb"],
        star_park_follow=flags["activities.star_park.follow"],
        lowest_stone=flags["stars.lowest_stone"],
        hold_floor=_legacy_hold_floor(raw),
        chain=_chain_fields(floors),
        drones=_drones_fields(floors),
        buy=_buy_fields(workflows, mode, raw),
    )


def _legacy_hold_floor(raw):
    """The retired setting DEEP_HOLD_FLOOR of a saved document (its `mine_holds`
    section, or `floors` before phase 6), 0 when absent or unreadable.
    `activities.hold.floor` took it over in store version 9."""
    document = raw if isinstance(raw, dict) else {}
    for section in ("mine_holds", "floors"):
        values = document.get(section)
        if isinstance(values, dict) and "DEEP_HOLD_FLOOR" in values:
            value = values["DEEP_HOLD_FLOOR"]
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 1000:
                return 0
            return value
    return 0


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
    row = {activity: key for key, activity in strategies.MAIN_ACTIVITIES}
    return {
        "prestige.rule": record.prestige.rule,
        "prestige.at_level": record.prestige.at_level,
        "prestige.latest_level": record.prestige.latest_level,
        "prestige.after_minutes": record.prestige.after_minutes,
        "prestige.at_floor": record.prestige.at_floor,
        strategies.ORDER_FIELD: [row[activity] for activity in record.order],
        "activities.target_farm": ACTIVITY_TARGET_FARM in record.activities,
        "activities.delve": ACTIVITY_DELVE in record.activities,
        "activities.star_park": bool({ACTIVITY_STAR_PARK, ACTIVITY_STAR_FOLLOW} & record.activities),
        **{key: buff in record.star_buffs for key, buff in strategies.STAR_BUFF_FIELDS},
        "activities.star_park.follow": record.star_park_follow,
        "activities.star_follow": ACTIVITY_STAR_FOLLOW in record.activities,
        "activities.star_follow.after_climb": record.star_after_climb,
        "stars.lowest_stone": record.lowest_stone,
        "activities.hold": ACTIVITY_HOLD in record.activities,
        "activities.hold.floor": record.hold_floor,
        "buy.upgrades": record.buy.upgrades,
        "buy.buy_all_passes": record.buy.buy_all_passes,
        "buy.every_pass": record.buy.buy_all_unlimited,
        "buy.contracts": contracts if contracts in strategies.CONTRACT_PLANS else "prestige",
        "buy.contracts_on": contracts != "off",
        "buy.sell_surplus": record.buy.sell_surplus,
        "buy.prestige_transmuter": bool(record.buy.before_prestige),
        "buy.prestige_bomb": _prestige_bomb(record.buy.before_prestige),
        "chain.run_floor": record.chain.run_floor,
        "chain.default": record.chain.default,
        "chain.always_running": record.chain.always_running,
        "drones.switching": record.drones.switching,
        "drones.pause_below_floor": record.drones.pause_below_floor,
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


def _prestige_source(name):
    """Where the effective level came from, for the prestige check's log line
    (tools/run_review.py reads the strategy's name from it)."""
    return f"strategy {name}"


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
    # Until store version 9 a floor mode supplied and vetoed some activities,
    # until version 10 the two star activities had a switch each; a section read
    # at an older version arrives here translated (strategies.normalize_section).
    activities, star_buffs = _star_activities(flat)
    activities |= {activity for key, activity in _ACTIVITY_NAMES.items() if flat.get(key) is True}
    plan = flat.get("buy.contracts")
    if plan not in strategies.CONTRACT_PLANS:
        plan = "prestige"
    contracts_on = flat.get("buy.contracts_on") is True
    every_pass = flat.get("buy.every_pass") is True
    upgrades = flat.get("buy.upgrades") is True
    return Strategy(
        name=name,
        prestige=Prestige(rule=rule, at_level=at_level, latest_level=latest_level,
                          source=_prestige_source(name),
                          after_minutes=after_minutes, at_floor=at_floor),
        activities=frozenset(activities),
        order=_order(flat.get(strategies.ORDER_FIELD)),
        star_buffs=star_buffs,
        star_after_climb=flat.get("activities.star_follow.after_climb") is True,
        star_park_follow=flat.get("activities.star_park.follow") is True,
        lowest_stone=flat.get("stars.lowest_stone") is True,
        hold_floor=max(0, _safe_int(flat.get("activities.hold.floor"), 0)),
        chain=Chain(
            always_running=flat.get("chain.always_running") is True,
            run_floor=max(0, _safe_int(flat.get("chain.run_floor"), 0)),
            default=(flat.get("chain.default") if flat.get("chain.default") in strategies.CHAIN_STATES
                     else "running")),
        drones=Drones(
            switching=flat.get("drones.switching") is not False,
            pause_below_floor=max(0, _safe_int(flat.get("drones.pause_below_floor"), 0))),
        buy=Buy(upgrades=upgrades,
                buy_all_unlimited=every_pass,
                craft_buy_before_prestige=every_pass,
                buy_all_passes=_safe_int(flat.get("buy.buy_all_passes"), 0),
                contracts=plan if contracts_on else "off",
                sell_surplus=flat.get("buy.sell_surplus") is True,
                before_prestige=((flat.get("buy.prestige_bomb")
                                  if flat.get("buy.prestige_bomb") in strategies.PRESTIGE_BOMBS
                                  else "transmuter",)
                                 if flat.get("buy.prestige_transmuter") is True else ())),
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
    `PRESTIGE_TARGET_LEVEL` 160 gives at_level 160. (Until store version 8 the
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
            run_floor = value or _old_destruct_floor(floors)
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
            # "No suit management": suit switching off. A named suit only
            # said the bot manages the suits; the combo rows say which.
            seeds["drones.switching"] = False
        elif value in strategies.SUITS:
            notes.append(f"GRAINBOW_CHAIN_SUIT {value!r}: the single suit is superseded by "
                         f"the Bombs & drones rows")
        else:
            notes.append(f"GRAINBOW_CHAIN_SUIT {floors['GRAINBOW_CHAIN_SUIT']!r} ignored (unknown suit)")
    if "GRAINBOW_CHAIN_SUIT_RESTORE" in floors:
        value = str(floors["GRAINBOW_CHAIN_SUIT_RESTORE"]).strip().lower()
        notes.append(f"GRAINBOW_CHAIN_SUIT_RESTORE {value!r} retired (the Bombs & drones rows "
                     f"name the suits)")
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

    legacy_flat = _flat_for(legacy)
    derived = {
        "prestige.rule": legacy.prestige.rule,
        "prestige.at_level": level("prestige.at_level", legacy.prestige.at_level),
        "prestige.latest_level": level("prestige.latest_level", legacy.prestige.latest_level),
        # The old floor mode, already as the parameters it stood for (`_build`).
        **{key: legacy_flat[key] for key in (
            "activities.target_farm", "activities.delve", "activities.star_park",
            *(key for key, _buff in strategies.STAR_BUFF_FIELDS),
            "activities.star_park.follow", "activities.star_follow",
            "activities.star_follow.after_climb", "stars.lowest_stone",
            "activities.hold", "buy.every_pass")},
        "buy.upgrades": legacy.buy.upgrades,
        "buy.buy_all_passes": legacy.buy.buy_all_passes,
        "buy.contracts": legacy.buy.contracts if legacy.buy.contracts in strategies.CONTRACT_PLANS
        else _contract_plan(raw),
        "buy.contracts_on": legacy.buy.contracts != "off",
        "buy.sell_surplus": legacy.buy.sell_surplus,
        "buy.prestige_transmuter": bool(legacy.buy.before_prestige),
        "buy.prestige_bomb": _prestige_bomb(legacy.buy.before_prestige),
    }
    flat = _flat_for(legacy)
    for key in ("chain.run_floor", "chain.default", "chain.always_running",
                "drones.switching"):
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
        if value != base_value:
            active[key] = value
    overrides = {preset_name: dict(fields) for preset_name, fields in _seeded_overrides().items()}
    # The active preset's derived fields win over a seeded value with the same key.
    overrides.setdefault(name, {}).update(active)
    # The Chain and drone rows carry only explicit old settings (phase 4c).
    for key, value in _migration_seeds(raw, base).items():
        overrides.setdefault(name, {})[key] = value
    _seed_hold_floor(overrides, raw)
    overrides = {preset_name: fields for preset_name, fields in overrides.items() if fields}
    return {"active": name, "overrides": overrides, "version": strategies.STORE_VERSION}


def _seed_hold_floor(overrides, raw):
    """Carry the retired setting DEEP_HOLD_FLOOR into `activities.hold.floor`
    of every preset (it was one number for all of them). A value a preset
    already stores wins. Returns the floor seeded, 0 for none."""
    floor = _legacy_hold_floor(raw)
    if floor <= 0:
        return 0
    for preset_name in strategies.PRESET_NAMES:
        fields = overrides.setdefault(preset_name, {})
        if "activities.hold.floor" not in fields \
                and floor != strategies.preset(preset_name)["activities.hold.floor"]:
            fields["activities.hold.floor"] = floor
    return floor


def _saved_auto_raw():
    from features import workflows
    return workflows.saved_auto_raw()


def _upgrade_store(raw):
    """The phase 4c seed on a store that already exists: one commit adds the
    Chain and drone rows the old settings imply and rewrites the store at
    STORE_VERSION. The retired suit protocol and `activities.vein_spend`
    overrides are already gone from the section this reads
    (config.strategies.drop_retired_fields, on the read), so the rewrite
    drops them from the file (version 7). Idempotent: a store at that
    version is left alone. Never raises; returns the section read back (or None
    on failure)."""
    state = {"seeded": [], "clicks_rows": 0, "hold_floor": 0, "floor_modes": False}

    def mutate(section):
        version = _safe_int(section.get("version"), 1)
        if version >= strategies.STORE_VERSION:
            return None
        # Version 9: the section read here already has its floor modes written
        # out as parameters (strategies.normalize_section); this write makes
        # that the stored form.
        state["floor_modes"] = version < strategies.FLOOR_MODE_DISSOLVED_VERSION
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
        if state["floor_modes"]:
            state["hold_floor"] = _seed_hold_floor(overrides, raw)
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
    if state["floor_modes"] and "section" in result:
        _warn("[STRATEGY] migration: floor modes written out as switches (store version "
              f"{strategies.STORE_VERSION})"
              + (f"; hold floor {state['hold_floor']} from DEEP_HOLD_FLOOR"
                 if state["hold_floor"] else ""))
    return result["section"] if "section" in result else None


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
        "exp_gain_rush": exp_gain_rush_on(),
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


def _prestige_switched(section, on):
    """`section` with the active preset's prestige switched on or off.

    On: drop a stored "never" and, on a preset that never prestiges, record
    the owner's intent with the marker (a file cannot carry a rule). Off: a
    stored "never" on a prestiging preset, nothing on a never preset."""
    name = section["active"]
    overrides = {p: dict(f) for p, f in (section.get("overrides") or {}).items()}
    fields = overrides.setdefault(name, {})
    if on:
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
    return _section(name, overrides, section)


def _override(section, key, value, base):
    """Return a section with `key` overridden on the active preset; an override
    equal to the preset's own value is removed, and empty maps are dropped."""
    name = section["active"]
    overrides = {preset: dict(fields) for preset, fields in (section.get("overrides") or {}).items()}
    fields = overrides.setdefault(name, {})
    if value == base:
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
        # The section was read with its floor modes and its two star switches
        # already translated. Saved at its old version it would be translated a
        # second time on the next read, so the write carries the version that
        # says the translation is done. Stores older than 6 still have other
        # upgrades to come and keep their version for `_upgrade_store`.
        if 6 <= _safe_int(section.get("version"), 1) < strategies.STARS_ONE_SWITCH_VERSION:
            section["version"] = strategies.STARS_ONE_SWITCH_VERSION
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
    if slug not in POLICY_FIELDS and slug != "auto_prestige":
        raise RuntimeError(
            f"{slug} has no switch: it runs while the Exp Gain target (Home, Buying) is above 0")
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
        changed = _prestige_switched(section, new)
        state["rule"] = _record(changed).prestige.rule
        return changed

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
    for field in strategies.FIELDS:
        if not field.editable:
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
        "fields": fields_out,
        "controls": _controls(record, flat, base),
        "layout": _layout(flat),
        "choice_names": strategies.CHOICE_NAMES,
        "changed": any(f["changed"] for f in fields_out),
        "store_unavailable": unavailable,
    }


def _layout(flat):
    """The rows of the Run page with their group; the activities in the order
    the strategy ranks them."""
    groups = {group: dict(strategies.LAYOUT[group]) for group in strategies.LAYOUT_GROUPS}
    groups["activities"] = {key: groups["activities"][key] for key in flat[strategies.ORDER_FIELD]}
    return [{"key": key, "group": group, "settings": list(settings),
             "place": strategies.LAYOUT_PLACES.get(key)}
            for group, rows in groups.items() for key, settings in rows.items()]


def sell_mode_setting():
    """The setting SELL_MODE as the dashboard names it: surplus (stored as
    `pass`) or targets."""
    try:
        from config import registry, settings as s
        return "targets" if str(registry.read(s, "SELL_MODE")).strip().lower() == "targets" \
            else "surplus"
    except Exception:
        return "surplus"


def _controls(record, flat, base):
    """The three rows that are controls over stored fields (strategies.
    CONTROL_KEYS), each shaped like a field: value, preset value, changed."""
    def control(key, kind, value, preset_value, **extra):
        label, hint = strategies.CONTROL_TEXT[key]
        return {"key": key, "label": label, "hint": hint, "kind": kind, "control": True,
                "value": value, "preset_value": preset_value,
                "changed": value != preset_value, **extra}

    prestige_on = record.prestige.rule != "never"
    sells = bool(flat["buy.sell_surplus"])
    chain = strategies.chain_mode(flat["chain.default"], flat["chain.run_floor"],
                                  flat["chain.always_running"])
    chain_base = strategies.chain_mode(base["chain.default"], base["chain.run_floor"],
                                       base["chain.always_running"])
    run_floor = strategies.FIELD_BY_KEY["chain.run_floor"]
    return {
        strategies.CONTROL_PRESTIGE: control(
            strategies.CONTROL_PRESTIGE, "bool", prestige_on,
            base["prestige.rule"] != "never"),
        strategies.CONTROL_SELL: control(
            strategies.CONTROL_SELL, "choice", sell_mode_setting() if sells else "off",
            "surplus" if base["buy.sell_surplus"] else "off",
            choices=list(strategies.SELL_MODES)),
        strategies.CONTROL_CHAIN: control(
            strategies.CONTROL_CHAIN, "chain", chain, chain_base,
            choices=list(strategies.CHAIN_MODES), floor=int(flat["chain.run_floor"] or 0),
            min=1, max=run_floor.max),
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


def set_prestige(on, *, preset=None, confirm=False, expect=None):
    """The Prestige switch (strategies.CONTROL_PRESTIGE), with an explicit
    value so a repeated request cannot undo itself. Switching it on arms
    prestige, which `_commit` refuses until the owner confirmed the candidate
    it was shown (the 409 of the strategy routes); switching it off never
    needs a confirmation."""
    if not isinstance(on, bool):
        raise ValueError("prestige.on: expected true or false")
    if store_unavailable():
        raise ValueError(
            "the strategy store is unavailable (config/user_settings.json cannot be read); "
            "fix the file and restart before switching prestige")
    state = {}

    def mutate(section):
        if (_record(section).prestige.rule != "never") == on:
            return None
        changed = _prestige_switched(section, on)
        state["rule"] = _record(changed).prestige.rule
        return changed

    def action(saved):
        return f"prestige {state['rule']}" if "rule" in state else None

    result = _commit(mutate, confirm=confirm, preset=preset, expect=expect,
                     owner_action=action)
    return result if result.get("needs_confirm") else result["payload"]


def set_chain(mode, floor=0, *, preset=None, confirm=False, expect=None):
    """The Chain control (strategies.CONTROL_CHAIN): the three stored chain
    fields in one commit."""
    wanted = strategies.chain_fields(mode, floor)

    def mutate(section):
        base = strategies.preset(section["active"])
        for key, value in wanted.items():
            section = _override(section, key, value, base[key])
        return section

    result = _commit(mutate, confirm=confirm, preset=preset, expect=expect,
                     owner_action=f"chain {mode}" + (f" {wanted['chain.run_floor']}"
                                                     if mode == "from_floor" else ""))
    return result if result.get("needs_confirm") else result["payload"]


def set_sell(on, *, preset=None, confirm=False, expect=None):
    """The strategy half of the Sell control: `buy.sell_surplus`. The other
    half is the setting SELL_MODE, which the route saves."""
    return set_field("buy.sell_surplus", bool(on), preset=preset, confirm=confirm, expect=expect)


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
    stored = ((section.get("rows") or {}).get(preset) or {}).get(row)
    if stored is not None:
        return combos.validate_row(stored)
    return _default_combo_row(preset, row)


def effective_rows(preset=None, section=None):
    """{row: value} for one preset: the stored row where one exists, else the
    preset's default from config.strategies.COMBO_ROWS (also for a store that
    never had a `rows` key)."""
    from features.policy import combos
    section = _combo_section(section)
    name = section["active"] if preset is None else preset
    if name not in strategies.COMBO_ROWS:
        raise ValueError(f"preset: unknown combo row preset {name!r}")
    stored = (section.get("rows") or {}).get(name) or {}
    if not isinstance(stored, dict):
        stored = {}
    return {row_id: combos.validate_row(stored[row_id] if row_id in stored
                                       else strategies.COMBO_ROWS[name][row_id])
            for row_id in combos.ROWS}


def payload_rows(preset=None, section=None):
    """The API's rows list: value, preset value, changed and the previous
    value of each of the four rows."""
    from features.policy import combos
    section = _combo_section(section)
    name = section["active"] if preset is None else preset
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
            "changed": value != preset_value,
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
        name = section["active"]
        rows, previous = _combo_maps(section)
        preset_rows = rows.setdefault(name, {})
        before = _combo_value(section, name, row)
        base = _default_combo_row(name, row)
        state["changed"] = before != clean
        if not state["changed"]:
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
        name = section["active"]
        rows, previous = _combo_maps(section)
        preset_rows = rows.get(name) or {}
        if row not in preset_rows:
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
        name = section["active"]
        rows, previous = _combo_maps(section)
        preset_rows = rows.get(name)
        if not preset_rows:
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
