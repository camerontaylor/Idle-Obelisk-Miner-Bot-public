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
* `sync_policy_switches()` mirrors the six policy switches
  (`auto_prestige`, `contracts_delve`, `grainbow_fire`, `target_upgrade`,
  `contracts_buy`, `exp_gain_rush`) into `temp/workflow_auto.json` and the
  workflow runtime entries. The strategy decides them; the mirror exists so a
  rollback to the phase 1 code sees the same on/off state. Triggered runs
  keep today's behaviour in this phase (the two cases in plan section 5).

Prestige safety (plan section 2.2 item 4): a missing, unreadable or unknown
value means *never*. Only the migration (when `auto_prestige` was exactly
`true` in workflow_auto.json), a preset whose own rule prestiges, or the
owner's Auto-Prestige switch may set a rule other than never. The gate stays
fail-closed on any exception.

Every store change goes through `_commit()`: it holds one lock across
read-modify-write-mirror, compares the section's effective prestige rule
before and after, and refuses a change that would take it from never to
level/xp unless the request carries the owner's confirmation. The Auto-
Prestige switch is itself that confirmation. A non-never `prestige.rule` is
never accepted from the file: a hand-edited or scripted document can only
disarm (`"never"`), and the switch records arming with the internal
`prestige.armed_by_owner` marker (`config.strategies.ARMED_KEY`), which
`normalize_section` accepts. `prestige.level` with `at_level` 0 resolves to
the XP rule, so an armed preset never prestiges at level 0 (decision C).

Field names follow the design where they exist. Fields added beyond its
sketch: `Prestige.source`, `Prestige.mode_level`, `Exp.rule`,
`Exp.floor_estimate_ok`, `Exp.first`, `Chain.always_running`,
`Buy.buy_all_unlimited`, `Buy.craft_buy_before_prestige` and the phase 2
`Buy.exp_gain_rush` (the workflow's switch). `Buy.contracts` stays `off` while
contract buying is off, as in phase 1; the store keeps the plan and its
on/off separately.
"""
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
import threading

import config.settings as s
from config import strategies
from config.user_overrides import load_strategy_section, save_strategy_section

# The real floor modes (features/floors.FLOOR_PRIORITY_MODES). Unknown values
# read as "contracts", like the old floors.floor_priority().
FLOOR_MODE_CHOICES = ("progression", "stars", "contracts", "leveling", "veinmorph", "pets", "happybot")
DEFAULT_FLOOR_MODE = "contracts"

# The activity names of the design (section 5) that phase 2 derives.
ACTIVITY_TARGET_FARM = "target_farm"
ACTIVITY_RAINBOW = "rainbow"
ACTIVITY_DELVE = "delve"

# The six workflows whose Auto switch is a strategy control from phase 2.
POLICY_SWITCHES = ("auto_prestige", "contracts_delve", "grainbow_fire",
                   "target_upgrade", "contracts_buy", "exp_gain_rush")
POLICY_FIELDS = {
    "contracts_delve": "activities.delve",
    "grainbow_fire": "activities.rainbow",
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
    mode_level: int = 0          # only the floor mode's own level (detect_level reads it)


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


def _level_setting(key):
    """(value, error) for a prestige level setting. A missing key or an
    empty value reads 0. A present value that does not parse gives (0, key);
    `_prestige_fields` then makes the rule never instead of prestiging by XP,
    while the rest of the record keeps today's values."""
    if not hasattr(s, key):
        return 0, None
    raw = getattr(s, key)
    if raw is None or raw == "":
        return 0, None
    try:
        return int(raw), None
    except (TypeError, ValueError):
        return 0, key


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


def floor_mode():
    """The old FLOOR_PRIORITY value (the `setting` sentinel resolves here)."""
    value = _str_setting("FLOOR_PRIORITY", DEFAULT_FLOOR_MODE)
    return value if value in FLOOR_MODE_CHOICES else DEFAULT_FLOOR_MODE


def _prestige_fields(workflows, mode):
    """(rule, at_level, latest_level, source, mode_level). The level fields
    follow the logic of workflows._prestige_check_xp and
    floors.mode_prestige_level and are independent of `rule`."""
    target, bad_target = _level_setting("PRESTIGE_TARGET_LEVEL")
    latest, bad_latest = _level_setting("PRESTIGE_MAX_LEVEL")
    mode_level, bad_mode = 0, None
    source = "PRESTIGE_TARGET_LEVEL"
    if mode == "happybot":
        mode_level, bad_mode = _level_setting("HAPPYBOT_PRESTIGE_LEVEL")
        source = "HAPPYBOT_PRESTIGE_LEVEL, floor mode happybot"
    elif mode == "pets":
        mode_level, bad_mode = _level_setting("PETS_PRESTIGE_LEVEL")
        source = "PETS_PRESTIGE_LEVEL, floor mode pets"
    if mode_level:
        at, latest = mode_level, 0
    else:
        at, source = target, "PRESTIGE_TARGET_LEVEL"
    bad = bad_target or bad_latest or bad_mode
    if bad:
        return "never", at, latest, f"invalid {bad}", mode_level
    if not _workflow_enabled(workflows, "auto_prestige"):
        return "never", at, latest, source, mode_level
    if at:
        return "level", at, latest, source, mode_level
    return "xp", 0, latest, source, mode_level


def _buy_fields(workflows, mode):
    pets = mode in ("pets", "happybot")
    # The old contract-plan condition compared str(CONTRACT_PLAN) as it is
    # (features/workflows.py, _cond_contract_plan): no strip or lowercase.
    try:
        contracts = str(getattr(s, "CONTRACT_PLAN", "prestige"))
    except Exception:
        contracts = "prestige"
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


def _build(workflows=None):
    """The phase 1 record from the old settings and the given workflow map
    (`state.workflows` when omitted)."""
    if workflows is None:
        import config.app_state as state
        workflows = getattr(state, "workflows", None) or {}
    mode = floor_mode()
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


def legacy_snapshot(workflows=None):
    """The phase 1 record (the migration reference; see `_build`)."""
    return _build(workflows)


# ============ the strategy store ============

_store = {"key": None, "section": None}
_fallback_section = None        # set by ensure_store when the file cannot be read
_warned = set()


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
    key = (str(path), stat.st_mtime_ns, stat.st_size)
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


def _store_section():
    """The section the dashboard shows: the saved one, else the in-memory
    fallback, else deep with prestige never."""
    try:
        section = _read_store()
    except Exception as exc:
        _warn(f"[STRATEGY] store unreadable: {type(exc).__name__}: {exc}; using prestige never")
        section = None
    if section is not None:
        return section
    return dict(_fallback_section or strategies.EMPTY_SECTION)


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
    if floor == "happybot" and at_level != 0:
        return "HAPPYBOT_PRESTIGE_LEVEL, floor mode happybot"
    if floor == "pets" and at_level != 0:
        return "PETS_PRESTIGE_LEVEL, floor mode pets"
    return "PRESTIGE_TARGET_LEVEL"


def _record(section):
    """Build the frozen record from a validated-ish section. Any unexpected
    value degrades to the safe choice instead of raising."""
    name = section.get("active") if isinstance(section, dict) else None
    if name not in strategies.PRESETS:
        name = "deep"
    overrides = (section.get("overrides") or {}).get(name) if isinstance(section, dict) else None
    flat = strategies.resolve(name, overrides if isinstance(overrides, dict) else {})
    floor = _floor_mode_from(flat.get("floor_mode"))
    rule = flat.get("prestige.rule")
    if rule not in strategies.PRESTIGE_RULES:
        rule = "never"
    at_level = _safe_int(flat.get("prestige.at_level"), 0)
    if rule == "level" and at_level <= 0:
        rule = "xp"      # the phase 1 adapter's answer for a 0 level; never a prestige at 0
    latest_level = _safe_int(flat.get("prestige.latest_level"), 0)
    activities = frozenset(
        activity for key, activity in (("activities.target_farm", ACTIVITY_TARGET_FARM),
                                       ("activities.rainbow", ACTIVITY_RAINBOW),
                                       ("activities.delve", ACTIVITY_DELVE)) if flat.get(key) is True)
    plan = flat.get("buy.contracts")
    if plan not in strategies.CONTRACT_PLANS:
        plan = "prestige"
    contracts_on = flat.get("buy.contracts_on") is True
    pets = floor in ("pets", "happybot")
    upgrades = flat.get("buy.upgrades") is True
    return Strategy(
        name=name,
        prestige=Prestige(rule=rule, at_level=at_level, latest_level=latest_level,
                          source=_prestige_source(floor, at_level),
                          mode_level=at_level if floor in ("pets", "happybot") else 0),
        floor_mode=floor,
        activities=activities,
        bombs=Bombs(exp=Exp(rule="tiers_happybot" if floor == "happybot" else "exp_gain_gate",
                            floor_estimate_ok=floor == "happybot",
                            first=rule != "never")),
        chain=Chain(always_running=not upgrades),
        buy=Buy(upgrades=upgrades,
                buy_all_unlimited=pets,
                craft_buy_before_prestige=pets,
                buy_all_passes=_safe_int(flat.get("buy.buy_all_passes"), 0),
                contracts=plan if contracts_on else "off",
                sell_surplus=flat.get("buy.sell_surplus") is True,
                before_prestige=("transmuter",) if flat.get("buy.prestige_transmuter") is True else (),
                exp_gain_rush=flat.get("buy.exp_gain_rush") is True),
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
    """The strategy record for this moment. Cheap; the parsed store is cached
    by the file's mtime and size, so dashboard changes apply at once. Fails
    closed: any error gives a never-prestige record instead of raising.

    Before the store exists (tests, tools that never called `ensure_store`)
    the phase 1 adapter answers, so a dev host and the pre-migration bot keep
    today's behaviour. Once `ensure_store` ran, a corrupt file yields the
    migration fallback (deep, prestige never), never the old toggles."""
    try:
        section = _read_store()
        if section is not None:
            record = _record(section)
        elif _fallback_section is not None:
            record = _record(_fallback_section)
        elif store_initialized():
            # ensure_store ran and the store is gone or unreadable: fail
            # closed to deep/never, never back to the legacy adapter.
            record = Strategy()
        else:
            record = _build()
    except Exception:
        record = Strategy()
    _log_change(record)
    return record


# ============ migration ============

def _contract_plan():
    """The saved CONTRACT_PLAN as a stored plan (unknown values behave like
    the prestige else branch, which is what the old condition did)."""
    raw = getattr(s, "CONTRACT_PLAN", "prestige")
    raw = raw if isinstance(raw, str) else str(raw)
    return raw if raw in strategies.CONTRACT_PLANS else "prestige"


def _switch_map(saved):
    """The six policy switches as the runtime would hold them: workflow_auto.json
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


def _level_field(key):
    """A level setting as a positive int, else 0 (unreadable reads 0, so a
    migration never seeds a broken prestige level)."""
    value, bad = _level_setting(key)
    return 0 if bad or value <= 0 else value


def _seeded_overrides():
    """The per-preset overrides the old shared keys imply, so switching to a
    preset after the migration behaves like today's mode did (plan section 5
    task 3: `PETS_PRESTIGE_LEVEL` 163 becomes an override on pets)."""
    target, top = _level_field("PRESTIGE_TARGET_LEVEL"), _level_setting("PRESTIGE_MAX_LEVEL")[0]
    pets, happybot = _level_field("PETS_PRESTIGE_LEVEL"), _level_field("HAPPYBOT_PRESTIGE_LEVEL")
    out = {}
    prestige_base = strategies.preset("prestige")
    fields = {}
    if target and target != prestige_base["prestige.at_level"]:
        fields["prestige.at_level"] = target
    if top != prestige_base["prestige.latest_level"]:
        fields["prestige.latest_level"] = top
    if fields:
        out["prestige"] = fields
    if pets:
        out["pets"] = {"prestige.at_level": pets, "prestige.latest_level": 0}
    if happybot:
        out["happybot"] = {"prestige.at_level": happybot}
    return out


def migration_section(workflows):
    """The store a phase 1 configuration migrates to: the phase 1 record's
    nearest preset, plus one override per field that differs from it, plus the
    other presets' old level keys (_seeded_overrides)."""
    legacy = _build(workflows)
    name = legacy.name if legacy.name in strategies.PRESETS else "deep"
    base = strategies.preset(name)
    derived = {
        "prestige.rule": legacy.prestige.rule,
        "prestige.at_level": legacy.prestige.at_level,
        "prestige.latest_level": legacy.prestige.latest_level,
        "floor_mode": legacy.floor_mode,
        "activities.target_farm": ACTIVITY_TARGET_FARM in legacy.activities,
        "activities.rainbow": ACTIVITY_RAINBOW in legacy.activities,
        "activities.delve": ACTIVITY_DELVE in legacy.activities,
        "buy.upgrades": legacy.buy.upgrades,
        "buy.buy_all_passes": legacy.buy.buy_all_passes,
        "buy.contracts": legacy.buy.contracts if legacy.buy.contracts in strategies.CONTRACT_PLANS
        else _contract_plan(),
        "buy.contracts_on": legacy.buy.contracts != "off",
        "buy.sell_surplus": legacy.buy.sell_surplus,
        "buy.prestige_transmuter": "transmuter" in legacy.buy.before_prestige,
        "buy.exp_gain_rush": _workflow_enabled(workflows, "exp_gain_rush"),
    }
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
    overrides = {preset_name: fields for preset_name, fields in overrides.items() if fields}
    return {"active": name, "overrides": overrides}


def _saved_auto_raw():
    from features import workflows
    return workflows.saved_auto_raw()


def ensure_store(base_dir=None):
    """Once at start: migrate the strategy store when its section is missing,
    then mirror the policy switches. Never raises; returns the section.

    A file that cannot be read is left untouched (a corrupt user_settings.json
    must not be replaced with only a strategy section); the in-memory fallback
    is deep with prestige never, so this start cannot prestige."""
    global BASE_DIR, _fallback_section, _initialized_dir
    if base_dir is not None:
        BASE_DIR = Path(base_dir)
    _invalidate_store()
    try:
        section = _read_store()
    except Exception as exc:
        _warn(f"[STRATEGY] migration: cannot read config/user_settings.json "
              f"({type(exc).__name__}: {exc}); using deep with prestige never")
        _fallback_section = dict(strategies.EMPTY_SECTION)
        section = None
    if section is None and _fallback_section is None:
        try:
            saved = _saved_auto_raw()
            if not isinstance(saved, dict):
                saved = {}
            candidate = migration_section(_switch_map(saved))
            # The migration carries over the owner's own configuration, so it
            # is not an owner action and needs no confirmation; it goes
            # through the same commit path for the lock and the mirror.
            section = _commit(lambda _current: dict(candidate), confirm=True)["section"]
            _fallback_section = None
            overrides = section["overrides"].get(section["active"], {})
            detail = ", ".join(f"{key}={value!r}" for key, value in sorted(overrides.items())) or "none"
            _warn(f"[STRATEGY] migration: active {section['active']} "
                  f"(prestige {_record(section).prestige.rule}), overrides: {detail} "
                  f"(from the old settings and temp/workflow_auto.json)")
        except Exception as exc:
            _warn(f"[STRATEGY] migration: {type(exc).__name__}: {exc}; "
                  f"using deep with prestige never")
            _fallback_section = dict(strategies.EMPTY_SECTION)
            section = None
    # From here on a missing store means deep with prestige never, not the
    # phase 1 adapter (review follow-up 2, CR F3).
    _initialized_dir = str(store_dir())
    if section is None:
        section = dict(_fallback_section or strategies.EMPTY_SECTION)
    try:
        sync_policy_switches(_record(section))
    except Exception as exc:
        _warn(f"[STRATEGY] could not mirror the policy switches: {type(exc).__name__}: {exc}")
    return section


# ============ policy switches as views ============

def policy_switch_state(record=None):
    """{slug: enabled} for the six switches the strategy owns."""
    record = record or current()
    return {
        "auto_prestige": record.prestige.rule in ("level", "xp"),
        "contracts_delve": ACTIVITY_DELVE in record.activities,
        "grainbow_fire": ACTIVITY_RAINBOW in record.activities,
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


def sync_policy_switches(record=None):
    """Mirror the six switches into temp/workflow_auto.json and the runtime
    entries (the strategy is the source; the mirror keeps a rollback honest)."""
    from features import workflows
    states = policy_switch_state(record)
    for slug in POLICY_SWITCHES:
        workflows.apply_policy_switch(slug, states[slug])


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
    return {"active": name, "overrides": overrides}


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


def _fresh_section():
    """The stored section read now, deep/never when the file or the section is
    missing. Raises when the file cannot be read: a mutation must not replace
    a file it cannot parse."""
    loaded = load_strategy_section(store_dir())
    if loaded is None:
        return dict(strategies.EMPTY_SECTION)
    return loaded[0]


def _copy_section(section):
    return {"active": section["active"],
            "overrides": {name: dict(fields)
                          for name, fields in (section.get("overrides") or {}).items()}}


def _commit(mutate, *, confirm=False, owner_action=None, preset=None):
    """The one place the strategy store changes.

    Under the store lock: read the section again, check the edit is made on
    the preset the card showed, apply `mutate` to a copy, compare the
    effective prestige rule before and after, and refuse an arming change
    (never before, level/xp after) unless `confirm is True`. Then validate,
    write atomically, invalidate the cache, mirror the policy switches and log
    the owner action, all before releasing the lock.

    Returns {"needs_confirm": True, "preset", "rule", "at_level"} when the
    change needs the owner's confirmation, else {"section", "payload"}.
    """
    with _LOCK:
        section = _fresh_section()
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
        if (before.prestige.rule == "never" and after.prestige.rule in ("level", "xp")
                and confirm is not True):
            return {"needs_confirm": True, "preset": section["active"],
                    "rule": after.prestige.rule, "at_level": after.prestige.at_level}
        saved = save_strategy_section(store_dir(), section)
        _invalidate_store()
        if owner_action:
            message = owner_action(saved) if callable(owner_action) else owner_action
            if message:
                _log_owner(saved, message)
        sync_policy_switches(_record(saved))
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
    confirm=True; every other switch cannot change the prestige rule."""
    if slug not in POLICY_SWITCHES:
        raise KeyError(slug)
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
        state["rule"] = _record({"active": name, "overrides": overrides}).prestige.rule
        return {"active": name, "overrides": overrides}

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
    preset's fields with their preset values."""
    section = section if section is not None else _store_section()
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
                     "latest_level": record.prestige.latest_level, "source": record.prestige.source},
        "floor_mode": record.floor_mode,
        # Derived from the floor mode; shown beside buy.buy_all_passes so the
        # stored limit and the pets/happybot "every pass" are not confused.
        "buy_all_unlimited": record.buy.buy_all_unlimited,
        "fields": fields_out,
        "changed": any(f["changed"] for f in fields_out),
    }


def set_active(name, *, confirm=False):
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

    result = _commit(mutate, confirm=confirm, owner_action=action)
    return result if result.get("needs_confirm") else result["payload"]


def set_field(key, value, *, preset=None, confirm=False):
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

    result = _commit(mutate, confirm=confirm, preset=preset,
                     owner_action=f"{key} {value!r}")
    return result if result.get("needs_confirm") else result["payload"]


def reset_field(key, *, preset=None, confirm=False):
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
        return {"active": name, "overrides": overrides}

    def action(saved):
        return f"{key} reset" if state.get("changed") else None

    result = _commit(mutate, confirm=confirm, preset=preset, owner_action=action)
    return result if result.get("needs_confirm") else result["payload"]


def reset_all(*, preset=None, confirm=False):
    """Drop every override of the active preset. On a preset whose own rule
    prestiges, this can arm prestige, so it takes the same confirmation."""
    state = {}

    def mutate(section):
        name = section["active"]
        overrides = {p: dict(f) for p, f in (section.get("overrides") or {}).items()}
        state["changed"] = bool(overrides.pop(name, None))
        if not state["changed"]:
            return None
        return {"active": name, "overrides": overrides}

    def action(saved):
        return "all changes reset" if state.get("changed") else None

    result = _commit(mutate, confirm=confirm, preset=preset, owner_action=action)
    return result if result.get("needs_confirm") else result["payload"]
