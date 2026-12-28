# features/policy/combos_legacy.py - carry the old settings over into combo rows
"""Turn the old bomb, hold and suit controls into combo rows.

`docs/COMBO_ROWS_PLAN.md` section 4 has the mapping table and section 11.2
the contract. `rows_from_cfg(cfg, store, preset, settings=None)` builds from
an already-resolved legacy cfg (the `cfg` belief the old tables read);
`rows_from_legacy(settings, store, preset)` derives that cfg from a plain
settings dict and calls it. `settings` is a plain dict of setting name to
value (missing keys read the registry default) and `store` is the strategy
section. The rows are derived by asking the old auto-fire table, the hold
bands and the suit protocol what they answer on each floor, so a change at a
floor becomes a step. PR 5 can delete this module.

The probe uses a well-stocked bomb profile: Exp, Plenty, Mega and Infinity
are in excess; the Transmuter and Veinmorpher have charges above
`stocks.start` but below `stocks.excess` (so the deep order and star rows
keep their older choices). Old Mega/Infinity "whichever has more" becomes
`mega`, and the old Frogger-for-Veinseeeker depth rule is not carried over
(dropped on purpose by the plan).
"""
import dataclasses

from config import registry, strategies
from features.beliefs import Belief
from features.policy import autofire, hold_bands
from features.policy import facts as pf
from features.policy import strategy as ps
from features.policy import combos
from game import zones

NOW = 1000.0
LAST_FLOOR = zones.WORLD3_LAST
# The live export's 12 vein researches end at Jurassic, floor 78. The old
# table caps the Veinmorpher at the account's star floor; rows carry no
# account setting, so the default ladder climbs to the last vein zone and
# then the destruct floor (section 4's leveling defaults).
LAST_VEIN_FLOOR = 78

_BY_NAME = {}
for _setting in registry.SETTINGS:
    _BY_NAME[_setting.name] = _setting.default
    _BY_NAME[_setting.key] = _setting.default
    _BY_NAME[_setting.key.lower()] = _setting.default
    _BY_NAME[_setting.name.lower()] = _setting.default

# The settings `legacy_cfg` and `_clicks` read. `features.beliefs` builds the
# live settings dict from these and uses them as its cache key.
SETTING_NAMES = (
    "BOMB_DESTRUCT_FLOOR",
    "BOMB_DESTRUCT_MIN",
    "BOMB_DESTRUCT_ON",
    "BOMB_EXCESS",
    "BOMB_EXCESS_OVERRIDES",
    "BOMB_EXCESS_RANGE",
    "BOMB_EXCESS_START",
    "DEEP_HOLD_FLOOR",
    "DEEP_RESOURCE_BOMBS",
    "EXP_BUFF_AUTOFIRE",
    "EXP_MIN_FLOOR",
    "MINE_HOLDS",
    "MINE_HOLDS_BOMB_MIN",
    "MINE_HOLDS_MIN_FLOOR",
    "PLENTY_FIRST",
    "STAR_CHASE_FROM_FLOOR",
    "STAR_EXP_MIN_FLOOR",
    "STAR_MAX_FLOOR",
    "TRANSMUTE_HOLD",
    "TRANSMUTE_HOLD_BANDS",
    "TRANSMUTE_HOLD_CLICKS",
    "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR",
    "TRANSMUTE_HOLD_FORCE",
    "TRANSMUTE_HOLD_HAND_BOMB",
    "TRANSMUTE_HOLD_MIN_FLOOR",
    "VEINMORPH_MIN_FLOOR",
)


def _setting(settings, name):
    """The setting value, accepting the registry's JSON key too."""
    if isinstance(settings, dict):
        for key in (name, name.lower(), _registry_key(name)):
            if key in settings:
                return settings[key]
    return _BY_NAME.get(name, _BY_NAME.get(name.lower()))


def _registry_key(name):
    for setting in registry.SETTINGS:
        if setting.name == name:
            return setting.key
    return name.lower()


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _bool(value, default=False):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return default if value is None else bool(value)


def legacy_cfg(settings):
    """The beliefs `cfg` the old tables read, from the plain settings dict.

    Pure and deterministic: the keys are the ones `features.beliefs.
    config_belief` fills, without reading config.settings or the game.
    """
    from features.policy.activities import DEFAULT_DELVE_HOLD_S
    hold = str(_setting(settings, "TRANSMUTE_HOLD") or "off").strip().lower()
    bands = str(_setting(settings, "TRANSMUTE_HOLD_BANDS") or "")
    min_hold = _int(_setting(settings, "TRANSMUTE_HOLD_MIN_FLOOR"), 0)
    destruct_on = _bool(_setting(settings, "BOMB_DESTRUCT_ON"), True)
    deep_floor = _int(_setting(settings, "BOMB_DESTRUCT_FLOOR"), 90)
    cap = _int(_setting(settings, "STAR_MAX_FLOOR"), 0)
    cap = cap if cap > 0 else None
    return {
        "tiers": None,
        "resource_bombs": True,
        "resource_min": None,
        "excess": _int(_setting(settings, "BOMB_EXCESS"), 1050),
        "excess_range": _int(_setting(settings, "BOMB_EXCESS_RANGE"), 100),
        "stocks_start": _int(_setting(settings, "BOMB_EXCESS_START"), 100),
        "stocks_overrides": str(_setting(settings, "BOMB_EXCESS_OVERRIDES") or ""),
        "destruct_floor": deep_floor if destruct_on else 1_000_000,
        "deep_floor": deep_floor,
        "destruct_min": _int(_setting(settings, "BOMB_DESTRUCT_MIN"), 50),
        "mine_holds": str(_setting(settings, "MINE_HOLDS") or "off").strip().lower() == "on",
        "mine_holds_min_floor": _int(_setting(settings, "MINE_HOLDS_MIN_FLOOR"), 0),
        "mine_holds_bomb_min": _int(_setting(settings, "MINE_HOLDS_BOMB_MIN"), 300),
        "star_exp_min_floor": _int(_setting(settings, "STAR_EXP_MIN_FLOOR"), 25),
        "veinmorph_min_floor": _int(_setting(settings, "VEINMORPH_MIN_FLOOR"), 0),
        "exp_buff_autofire": _bool(_setting(settings, "EXP_BUFF_AUTOFIRE"), True),
        "transmute_hold": hold,
        "transmute_hold_force": str(_setting(settings, "TRANSMUTE_HOLD_FORCE") or "off").strip().lower(),
        "transmute_hold_min_floor": min_hold,
        "transmute_hold_bands": bands,
        "transmute_hold_hand_bomb": str(_setting(settings, "TRANSMUTE_HOLD_HAND_BOMB") or "plenty"),
        "deep_resource_bombs": str(_setting(settings, "DEEP_RESOURCE_BOMBS") or "transmuter+plenty"),
        "plenty_first": str(_setting(settings, "PLENTY_FIRST") or "off").strip().lower() == "on",
        "exp_min_floor": _int(_setting(settings, "EXP_MIN_FLOOR"), 0),
        "star_max_floor": cap,
        "star_chase_maxed": False,
        "star_prefer": None,
        "star_zone": "auto",
        "vein_excess": False,
        "veins_last_floor": cap,
        # The card's replacement for the Veinmorpher past the last vein floor
        # is a store value, not a setting: this pure builder uses the repo
        # default, so a replay of a store that changed it reads as the default.
        "vein_swap": strategies.COMBO_DEFAULTS["vein_swap"],
        "delve_hold_s": DEFAULT_DELVE_HOLD_S,
        "exp_gain_ready": True,
        "exp_gain_level": 999,
        "exp_gain_released": True,
        "deep_hold_floor": _int(_setting(settings, "DEEP_HOLD_FLOOR"), 0),
        "climb_floor": _int(_setting(settings, "STAR_CHASE_FROM_FLOOR"), 48),
        "vein_yield": False,
    }


def _probe_counts_for_cfg(cfg):
    start = max(1, _int(cfg.get("stocks_start"), 100))
    excess = max(1, _int(cfg.get("excess"), 1050))
    band = max(1, _int(cfg.get("excess_range"), 100))
    available = max(start, 1) * 3
    if available >= excess:
        available = max(1, excess - 1)
    return {
        "exp": excess + band,
        "plenty": excess + band,
        "transmuter": available,
        "veinmorph": available,
        "mega": excess + band,
        "infinity": excess + 2 * band,
    }


def probe_counts(settings):
    """Well-stocked charges for the probe: resource/Exp/destructive in excess,
    Transmuter and Veinmorpher above the available threshold."""
    return _probe_counts_for_cfg(legacy_cfg(settings))


def _target_vein_counts(cfg, counts):
    """The probe counts for the target_veins row: its Veinmorpher must have
    at least the band the old table really uses."""
    stocks = pf.Stocks.from_cfg(cfg)
    band = max(1, int(stocks.band or 0))
    excess = max(1, int(stocks.excess_for("veinmorph") or 0))
    current = counts.get("veinmorph") or 0
    out = dict(counts)
    # Below its excess, but never below the band: with the excess at or under
    # the band the old table still fires it from the band on.
    out["veinmorph"] = max(band, min(int(current), max(1, excess - 1)))
    return out


def _belief(value, exact=True):
    return Belief(value, "legacy probe", NOW, exact)


def _beliefs(floor, cfg, counts, *, applied="plenty", exact=True,
             star=False, target_veins=False, target_ore=False):
    out = {
        "floor": _belief(floor, exact),
        "floor_guess": _belief(floor if exact else None),
        "applied": _belief(applied),
        "automation_paused": _belief(False),
        "star_floor_active": _belief(star),
        "parked_floor": _belief(floor if star else None),
        "parked_final": _belief(False),
        "target_floor": _belief(floor if (target_veins or target_ore) else None),
        "target_veins": _belief("legacy veins" if target_veins else ""),
        "target_ore": _belief(target_ore),
        "saving": _belief(""),
        "delve_live": _belief(False),
        "floor_hold_until": _belief(0.0),
        "exp_buff": _belief(False),
        "world1_done": _belief(True),
        "cfg": _belief(cfg),
    }
    for name in ("exp", "plenty", "transmuter", "mega", "infinity", "veinmorph"):
        out[f"bombs.{name}"] = _belief(counts.get(name))
    return out


def _record(store, preset):
    """The old strategy record for this preset and its stored overrides."""
    section = store if isinstance(store, dict) else {}
    overrides = section.get("overrides")
    overrides = overrides if isinstance(overrides, dict) else {}
    return ps._record({"active": preset, "overrides": overrides})


def _probe_record(record):
    """Strip the claims and star-park order: rows carry the bomb values and
    the situation chooses the row."""
    bombs = dataclasses.replace(record.bombs, park=())
    return dataclasses.replace(record, activities=frozenset(), bombs=bombs)


def _bomb_row(record, cfg, counts, situation):
    """The old table's answer on each floor for one situation."""
    probe_record = _probe_record(record)
    out = {}
    for floor in range(1, LAST_FLOOR + 1):
        kwargs = {}
        use_record = probe_record
        if situation == "star":
            kwargs = {"star": True}
        elif situation == "target_veins":
            kwargs = {"target_veins": True}
            use_record = record
        elif situation == "target_ore":
            kwargs = {"target_ore": True}
            use_record = record
        beliefs = _beliefs(floor, cfg, counts, **kwargs)
        bomb, _why = autofire.table(beliefs, use_record, now=NOW)
        if bomb == "infinity":
            bomb = "mega"
        if bomb not in combos.AUTO_CHOICES:
            if bomb == "founders":
                bomb = "mega"
            else:
                raise ValueError(f"legacy table gave {bomb!r} on floor {floor}")
        out[floor] = bomb
    return out


def _hold_pulse(cfg):
    """`pulse` per floor from the old hold bands (any hold mode is pulse)."""
    bands = hold_bands.effective(cfg)
    out = {}
    for floor in range(1, LAST_FLOOR + 1):
        mode = hold_bands.mode_at(floor, bands)
        out[floor] = "transmuter" if mode in hold_bands.MODES else "off"
    return out


def _clicks(settings):
    """`extra` per floor from TRANSMUTE_HOLD_CLICKS and its minimum floor."""
    clicks = _int(_setting(settings, "TRANSMUTE_HOLD_CLICKS"), 0)
    if clicks < 0 or clicks > combos.CLICKS_MAX:
        raise ValueError(f"TRANSMUTE_HOLD_CLICKS: expected 0 to {combos.CLICKS_MAX}")
    start = _int(_setting(settings, "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR"), 73)
    if start <= 1:
        start = 1
    return {floor: {"clicks": clicks if floor >= start else 0}
            for floor in range(1, LAST_FLOOR + 1)}


def _protocol_for(record):
    """The drones protocol in force for this preset."""
    drones = record.drones if record is not None else None
    protocol = getattr(drones, "protocol", None) or "stars_gold"
    return str(protocol).strip().lower()


def _protocol_suits(protocol, row_name, auto):
    """The old suit table's worn suits for this row's bomb."""
    rows = strategies.suit_rows(protocol)
    if not rows:
        return combos.LEAVE
    flags = {
        "vein_farm": row_name == "target_veins",
        "plenty_in_use": auto == "plenty",
        "veinmorph_in_use": auto == "veinmorph",
        "transmuter_in_use": auto == "transmuter",
        "star_parked": row_name == "star",
        "always": True,
    }
    for condition, suits in rows:
        if flags.get(condition, False):
            return list(suits)
    return combos.LEAVE


def _row_from_arrays(auto, pulse, extra, drones):
    """Compress per-floor arrays into a validated row."""
    base = {
        "auto": auto[1],
        "pulse": pulse[1],
        "extra": dict(extra[1]),
        "drones": list(drones[1]) if isinstance(drones[1], list) else drones[1],
        "steps": [],
    }
    previous = {part: base[part] for part in combos.PARTS}
    for floor in range(2, LAST_FLOOR + 1):
        values = {
            "auto": auto[floor],
            "pulse": pulse[floor],
            "extra": dict(extra[floor]),
            "drones": list(drones[floor]) if isinstance(drones[floor], list) else drones[floor],
        }
        changed = {}
        for part in combos.PARTS:
            current = values[part]
            if current != previous[part]:
                changed[part] = current
        if changed:
            step = {"from": floor}
            step.update(changed)
            base["steps"].append(step)
            previous = values
    if len(base["steps"]) > combos.MAX_STEPS:
        raise ValueError(f"legacy rows need {len(base['steps'])} steps, "
                         f"more than {combos.MAX_STEPS}")
    return combos.validate_row(base)


def rows_from_cfg(cfg, store, preset, settings=None):
    """`{row: value}` for `preset` from a resolved legacy cfg belief.

    `cfg` is a complete legacy cfg (see `legacy_cfg`; the journal's `cfg`
    belief holds it). `store` is the strategy section with its overrides.
    `settings` supplies only the click settings, which the cfg does not hold
    (missing keys read registry defaults).
    """
    if preset not in strategies.PRESETS:
        raise ValueError(f"unknown preset {preset!r}")
    if not isinstance(cfg, dict):
        cfg = {}
    else:
        cfg = dict(cfg)
    if not isinstance(settings, dict):
        settings = {}
    record = _record(store, preset)
    counts = _probe_counts_for_cfg(cfg)
    # The old account cap is carried by the setting, not by the rows; the
    # leveling preset's defaults stop at the last vein zone.
    if preset == "leveling" and cfg.get("star_max_floor") is None:
        cfg = {**cfg, "star_max_floor": LAST_VEIN_FLOOR}
    pulse = _hold_pulse(cfg)
    extra = _clicks(settings)
    autos = {}
    target_counts = _target_vein_counts(cfg, counts)
    for row_name, situation in (("star", "star"), ("target_veins", "target_veins"),
                                ("target_ore", "target_ore"), ("other", "other")):
        use_counts = target_counts if situation == "target_veins" else counts
        autos[row_name] = _bomb_row(record, cfg, use_counts, situation)
    if not ({"star_park", "star_follow"} & set(record.activities)):
        # A preset that never parks on a star cannot reach this row: its
        # value is the ore row (section 4's leveling defaults).
        autos["star"] = dict(autos["target_ore"])
    protocol = _protocol_for(record)
    rows = {}
    for row_name in combos.ROWS:
        auto = autos[row_name]
        drones = {floor: _protocol_suits(protocol, row_name, auto[floor])
                  for floor in range(1, LAST_FLOOR + 1)}
        rows[row_name] = _row_from_arrays(auto, pulse, extra, drones)
    return rows


def rows_from_legacy(settings, store, preset):
    """`{row: value}` for `preset` from the old settings and strategy store.

    Section 4's mapping table: the old auto-fire table supplies `auto`, the
    hold bands `pulse`, the click settings `extra`, and the drone protocol
    `drones`. `settings` is a plain dict (missing keys read registry defaults);
    `store` is the strategy section with its overrides.
    """
    if not isinstance(settings, dict):
        settings = {}
    return rows_from_cfg(legacy_cfg(settings), store, preset, settings=settings)
