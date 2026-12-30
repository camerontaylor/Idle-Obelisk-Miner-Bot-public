"""The build targets: config/build_targets.json, the ordered list of upgrades
the bot collects for and buys (docs/BUILD_TARGETS.md).

First in the list = first priority. The file may be edited by hand, by the
dashboard's Targets view or through /api/targets; it is read again whenever it
changes, no restart or reload needed. A file that does not validate is not
used: the last good list stays active and `error()` says what is wrong.

This module only knows the choices. What each upgrade costs and where it is
bought is game/upgrade_catalog.py; the work is features/target_queue.py and
features/targets.py.
"""
import copy
import json
import os
import threading
from pathlib import Path

from config.json_store import atomic_write_text, read_json
from config.validation import check_live_settings
from game import upgrade_catalog as catalog

BASE_DIR = Path(__file__).resolve().parent.parent
PATH = None                 # tests and the dashboard preview set a path

COLLECT_AND_BUY, COLLECT_ONLY, BUY_ONLY = "collect_and_buy", "collect_only", "buy_only"
MODES = (COLLECT_AND_BUY, COLLECT_ONLY, BUY_ONLY)

# Every field a target may have besides `upgrade`: (kind, lowest, highest).
# Which upgrades take it: "prestige" = only those lost on prestige.
FIELDS = {
    "enabled": ("bool", None, None),
    "level": ("int", 1, 1000),
    "mode": ("mode", None, None),
    "every_prestige": ("bool", None, None),
    "level_this_prestige": ("int", 1, 1000),
    "take_turns": ("int", 1, 1000),
    "bombs_to_start": ("int", 0, 100000),
    "start_at_floor": ("int", 1, 999),
    "farm_floor": ("int", 1, 999),
    "skip_if_floor_locked": ("bool", None, None),
    "when_done": ("settings", None, None),
    "ore": ("ore", None, None),
    "note": ("text", None, None),
}
PRESTIGE_ONLY = ("every_prestige", "level_this_prestige")
CHALLENGE_FIELDS = ("enabled", "ore", "bombs_to_start", "note")
BOMBS_TO_START = 1700            # owner 2026-12-03: a bank of about 1700 before farming bars
CHALLENGE_BOMBS_TO_START = 300   # Plenty only (owner 2026-12-09)

# The list used until config/build_targets.json exists (the owner's queue of 2026-12-23).
DEFAULT_TARGETS = [
    {"upgrade": "super_star_10x_chance", "level": 20},
    {"upgrade": "unlock_jurassic_veins"},
    {"upgrade": "transmuter_bomb_multi_10x"},
    {"upgrade": "gild_statues", "level": 9},
    {"upgrade": "unlock_deepsea_veins"},
    {"upgrade": "deepsea_vein_spawn_rate"},
    {"upgrade": "megabomb_damage_mark", "level": 7},
    {"upgrade": "workshop_w2_bomb_damage", "level": 24},
    {"upgrade": "transmuter_applies_plenty"},
    {"upgrade": "unlock_beach_veins"},
    {"upgrade": "unlock_jungle_veins"},
    {"upgrade": "unlock_volcano_veins"},
    {"upgrade": "volcano_vein_spawn_rate"},
    {"upgrade": "world_3_monument"},
    {"upgrade": "jurassic_vein_spawn_rate"},
    {"upgrade": "unlock_roman_veins"},
    {"upgrade": "roman_vein_spawn_rate"},
    {"upgrade": "unlock_industrial_veins"},
    # Their bars drop from floors 89, 91, 95, 97 and 101: skipped until those are open.
    {"upgrade": "industrial_vein_spawn_rate", "skip_if_floor_locked": True},
    {"upgrade": "unlock_warfront_veins", "skip_if_floor_locked": True},
    {"upgrade": "warfront_vein_spawn_rate", "skip_if_floor_locked": True},
    {"upgrade": "unlock_neon_veins", "skip_if_floor_locked": True},
    {"upgrade": "neon_vein_spawn_rate", "skip_if_floor_locked": True},
    {"upgrade": "triple_contract_chance", "level": 17},
    {"upgrade": "fuel_save_chance", "level": 13},
    {"upgrade": "rainbow_vein_chance", "level": 10},
    {"upgrade": "rainbow_floor_multi", "level": 10},
    {"upgrade": catalog.CHALLENGE, "ore": "Macawrock"},
    {"upgrade": "upgrade_pickaxe", "level": 171, "skip_if_floor_locked": True},
    {"upgrade": "pickaxe_damage_w3", "level": 7},
    {"upgrade": "workshop_w3_bomb_damage", "level": 30, "take_turns": 5},
    {"upgrade": "workshop_w3_morph_chance", "level": 35, "take_turns": 5},
    {"upgrade": "workshop_w3_pickaxe_damage", "level": 35, "take_turns": 5},
    # Their last bars drop from floors 89, 97 and 101: skipped until those are open.
    {"upgrade": "workshop_w3_turns_ores_gold", "level": 35, "take_turns": 5, "skip_if_floor_locked": True},
    {"upgrade": "workshop_w3_hamburger_bonus", "level": 35, "take_turns": 5, "skip_if_floor_locked": True},
    {"upgrade": "workshop_w3_plenty_bomb_multi", "level": 35, "take_turns": 5, "skip_if_floor_locked": True},
    {"upgrade": "platinize_statues", "level": 9},
]

_lock = threading.RLock()        # read-modify-write of the file, and the cache
_cache = {"stamp": None, "targets": None, "error": ""}


# --- validation ---------------------------------------------------------------

def _when_done_legacy(value):
    """A `when_done` that names the retired STAR_PREFER_ZONE or STAR_SIGN
    becomes stars.STAR_PRIORITY, the mapping the settings file uses
    (config.settings_migration.star_priority_from_legacy), so an old target
    keeps loading; anything else is returned as written."""
    if not isinstance(value, dict):
        return value
    out = {section: dict(vals) if isinstance(vals, dict) else vals
           for section, vals in value.items()}
    old = {}
    for section in ("stars", "floors"):       # floors: their home before phase 6
        vals = out.get(section)
        if isinstance(vals, dict):
            for key in ("STAR_PREFER_ZONE", "STAR_SIGN"):
                if key in vals:
                    old.setdefault(key, vals.pop(key))
    if not old:
        return value
    stars = out.get("stars")
    if stars is None:
        stars = out["stars"] = {}
    if isinstance(stars, dict) and "STAR_PRIORITY" not in stars:
        from config.settings_migration import star_priority_from_legacy
        stars["STAR_PRIORITY"] = star_priority_from_legacy(old.get("STAR_PREFER_ZONE"),
                                                           old.get("STAR_SIGN"))
    # An emptied section would fail the check ("expected {key: value}").
    for section in ("stars", "floors"):
        if isinstance(out.get(section), dict) and not out[section]:
            out.pop(section)
    return out


def _check_field(key, value, upgrade, where):
    kind, low, high = FIELDS[key]
    if upgrade.id == catalog.CHALLENGE and key not in CHALLENGE_FIELDS:
        raise ValueError(f"{where}: a challenge has no `{key}`")
    if key == "ore" and upgrade.id != catalog.CHALLENGE:
        raise ValueError(f"{where}: only {catalog.CHALLENGE} has an `ore`")
    if key in PRESTIGE_ONLY and not upgrade.resets:
        raise ValueError(f"{where}: {upgrade.id} is permanent, so it has no `{key}`")
    if kind == "bool" and not isinstance(value, bool):
        raise ValueError(f"{where}: expected true or false")
    if kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{where}: expected a whole number")
        if key == "level" and (upgrade.cap == 1 or isinstance(upgrade.costs, dict)):
            high = upgrade.cap       # any other cap can be raised in game (statues, Increase Upgrade Caps)
        if not low <= value <= high:
            raise ValueError(f"{where}: expected {low} to {high}")
    if kind == "mode" and value not in MODES:
        raise ValueError(f"{where}: expected one of {', '.join(MODES)}")
    if kind == "settings":
        check_live_settings(value, where)
    if kind == "ore":
        from features import ore_map
        if not isinstance(value, str) or not ore_map.known(value):
            raise ValueError(f"{where}: unknown ore {value!r}")
    if kind == "text" and not isinstance(value, str):
        raise ValueError(f"{where}: expected text")


def validate(targets):
    """The checked list, or ValueError naming the target and field."""
    if not isinstance(targets, list):
        raise ValueError("targets: expected a list")
    out, seen = [], set()
    for i, target in enumerate(targets):
        if not isinstance(target, dict):
            raise ValueError(f"targets[{i}]: expected an object")
        upgrade = catalog.BY_ID.get(target.get("upgrade")) if isinstance(target.get("upgrade"), str) else None
        if upgrade is None:
            raise ValueError(f"targets[{i}].upgrade: unknown upgrade {target.get('upgrade')!r}")
        if upgrade.id in seen:
            raise ValueError(f"targets[{i}]: {upgrade.id} is listed twice; change its level instead")
        seen.add(upgrade.id)
        if "when_done" in target:
            target = {**target, "when_done": _when_done_legacy(target["when_done"])}
        for key, value in target.items():
            if key == "upgrade":
                continue
            if key not in FIELDS:
                raise ValueError(f"{upgrade.id}.{key}: unknown field (known: {', '.join(FIELDS)})")
            _check_field(key, value, upgrade, f"{upgrade.id}.{key}")
        if upgrade.id == catalog.CHALLENGE and not target.get("ore"):
            raise ValueError(f"{upgrade.id}.ore: required (the ore the challenge counts)")
        out.append(copy.deepcopy(target))
    return out


def with_defaults(target):
    """Every field of a target filled in."""
    upgrade = catalog.BY_ID[target["upgrade"]]
    bars = any(catalog.is_bar(c) for lv in range(1, upgrade.cap + 1) for c in upgrade.costs_at(lv))
    out = {
        "enabled": True, "level": upgrade.cap, "mode": COLLECT_AND_BUY,
        "every_prestige": True, "level_this_prestige": None, "take_turns": None,
        # Plenty and Transmuter only multiply bars: veins need no bank.
        "bombs_to_start": (CHALLENGE_BOMBS_TO_START if upgrade.id == catalog.CHALLENGE
                           else BOMBS_TO_START if bars else 0),
        "start_at_floor": upgrade.start_at_floor or None, "farm_floor": upgrade.farm_floor or None,
        "skip_if_floor_locked": False, "when_done": {}, "ore": None, "note": "",
    }
    out.update(target)
    return out


# --- file -----------------------------------------------------------------------

def path():
    """The file, or None in a test process that set no PATH (tests must neither
    read nor write the live list)."""
    if PATH is not None:
        return Path(PATH)
    return None if os.environ.get("OBELISK_NO_DEVICE") else BASE_DIR / "config" / "build_targets.json"


def _stamp(file):
    try:
        st = file.stat()
        return (str(file), st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        return (str(file), None, None)


def load():
    """The list as written (sparse: defaults left out). Raises ValueError only
    when no list was ever read; see error()."""
    file = path()
    if file is None:
        return copy.deepcopy(DEFAULT_TARGETS)
    with _lock:
        stamp = _stamp(file)
        if stamp != _cache["stamp"]:
            try:
                if stamp[1] is None:
                    targets = validate(DEFAULT_TARGETS)
                else:
                    data = read_json(file)
                    if not isinstance(data, dict) or "targets" not in data:
                        raise ValueError('expected {"targets": [...]}')
                    targets = validate(data["targets"])
                _cache.update(targets=targets, error="")
            except (OSError, ValueError) as exc:
                if _cache["stamp"] is not None and _cache["stamp"][0] != stamp[0]:
                    _cache["targets"] = None       # another file: nothing good to keep
                _cache["error"] = f"build_targets.json is not used: {exc}"
            _cache["stamp"] = stamp
        if _cache["targets"] is None:
            raise ValueError(_cache["error"])
        return copy.deepcopy(_cache["targets"])


def error():
    """Why the file on disk is not in use, or ""."""
    try:
        load()
    except ValueError:
        pass
    return _cache["error"] if path() is not None else ""


def _text(targets):
    """The file: one target per line, so an edit or a move is one line."""
    lines = ",\n".join("    " + json.dumps(t, ensure_ascii=False, allow_nan=False) for t in targets)
    return '{\n  "help": "docs/BUILD_TARGETS.md",\n  "targets": [\n' + lines + "\n  ]\n}\n"


def ensure_file():
    """Write the default list when there is no file yet, so there is one to edit."""
    file = path()
    with _lock:          # the dashboard may be writing its first change
        if file is not None and not file.exists():
            save(DEFAULT_TARGETS)


def save(targets):
    """Validate and write the whole list."""
    file = path()
    if file is None:
        raise RuntimeError("no build_targets.json in a test process (set build_targets.PATH)")
    targets = validate(targets)
    with _lock:
        atomic_write_text(file, _text(targets))
        _cache["stamp"] = None
    return targets


def _editable():
    """The list to change. Refused while the file on disk is broken: saving
    would replace the hand edit with the older list."""
    targets = load()
    if _cache["error"] and path() is not None:
        raise ValueError(_cache["error"])
    return targets


def _index(targets, upgrade):
    for i, target in enumerate(targets):
        if target["upgrade"] == upgrade:
            return i
    raise KeyError(upgrade)


# --- changes (the dashboard and /api/targets) --------------------------------------

def update(upgrade, changes):
    """Set fields of one target; None puts a field back to its default."""
    if not isinstance(changes, dict) or "upgrade" in changes:
        raise ValueError("expected {field: value} without `upgrade`")
    with _lock:
        targets = _editable()
        target = targets[_index(targets, upgrade)]
        for key, value in changes.items():
            if key not in FIELDS:
                raise ValueError(f"{upgrade}.{key}: unknown field (known: {', '.join(FIELDS)})")
            if value is None:
                target.pop(key, None)
            else:
                target[key] = value
        return save(targets)


def add(target, position=None):
    """Append a target, or insert it at `position` (0 = first)."""
    with _lock:
        targets = _editable()
        targets.insert(len(targets) if position is None else max(0, int(position)), target)
        return save(targets)


def remove(upgrade):
    with _lock:
        targets = _editable()
        targets.pop(_index(targets, upgrade))
        return save(targets)


def reorder(order):
    """Put the targets in the order of these upgrade ids; all of them, once."""
    with _lock:
        targets = _editable()
        if not isinstance(order, list) or sorted(map(str, order)) != sorted(t["upgrade"] for t in targets):
            raise ValueError("order: expected every upgrade in the list exactly once")
        return save(sorted(targets, key=lambda t: order.index(t["upgrade"])))


def after_prestige():
    """A new run: `level_this_prestige` ends, and a target that is not wanted
    every prestige switches off (it stays in the list, ready to be switched on
    again). Returns the changed upgrade ids. Raises ValueError while the file
    is broken; the last good list in use is changed all the same."""
    with _lock:
        if path() is None:
            return []
        targets, changed = load(), []
        for target in targets:
            upgrade = catalog.BY_ID[target["upgrade"]]
            if not upgrade.resets:
                continue
            before = dict(target)
            target.pop("level_this_prestige", None)
            if target.get("every_prestige") is False:
                target["enabled"] = False
            if target != before:
                changed.append(upgrade.id)
        if _cache["error"]:
            _cache["targets"] = targets
            raise ValueError(_cache["error"])
        if changed:
            save(targets)
        return changed
