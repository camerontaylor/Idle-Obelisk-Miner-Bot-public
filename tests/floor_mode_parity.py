"""The floor-mode parity grid (docs/SIMPLIFY_PLAN.md S3b, old phase R6).

Every preset, every saved `floor_mode`, the prestige switch both ways, a set
of activity overrides and a belief grid, each asked "who owns the floor?".
The golden answers in tests/data/strategy/floor_mode_parity.json were written
by the mode-based code (the commit that added this file) and are compared
with what the parameter-based code answers for the same store after its
migration. `record_for` is the one function that differs between the two.
"""
import hashlib
import itertools
import json
from pathlib import Path

from config import strategies
from features.beliefs import Belief
from features.policy import activities
from features.policy import strategy as ps

GOLDEN = Path(__file__).resolve().parent / "data" / "strategy" / "floor_mode_parity.json"
NOW = 1000.0
CLIMB_FLOOR = 48
MODES = (None, "setting", "progression", "stars", "contracts", "leveling", "veinmorph",
         "pets", "happybot", "delve_stars", "platinize")
PRESTIGE = ("preset", "off", "on")          # the preset's own rule, switched off, switched on
ACTIVITY_OVERRIDES = (
    {}, {"activities.hold": True}, {"activities.hold": False},
    {"activities.star_follow": True}, {"activities.star_follow": False},
    {"activities.star_park": True}, {"activities.star_park": False},
    {"activities.delve": True}, {"activities.delve": False},
    {"activities.target_farm": True}, {"activities.target_farm": False},
    {"activities.star_park": False, "activities.star_follow": False},
    {"activities.star_park": True, "activities.star_follow": True, "activities.hold": True},
)
DEEP_HOLD = (0, 30)

# The one combination the parameters cannot express, and why it is left out:
# the `leveling` mode with Star park switched on by hand. The mode followed the
# deepest star floor from floor 1 during a buff while it vetoed star following
# without one; "park on buffs, do not follow" is a buff park (floor 19 or
# deeper, the park kept) under the parameters. No preset and no known store
# has it.
def excluded(mode, overrides):
    return mode == "leveling" and overrides.get("activities.star_park") is True


def sections():
    """(key, section, deep_hold) for every cell of the store grid."""
    for preset, mode, prestige, extra, deep_hold in itertools.product(
            strategies.PRESET_NAMES, MODES, PRESTIGE, ACTIVITY_OVERRIDES, DEEP_HOLD):
        if excluded(mode, extra):
            continue
        fields = dict(extra)
        if mode is not None:
            fields["floor_mode"] = mode
        base_rule = strategies.preset(preset)["prestige.rule"]
        if prestige == "off" and base_rule != "never":
            fields["prestige.rule"] = "never"
        elif prestige == "on" and base_rule == "never":
            fields[strategies.ARMED_KEY] = True
        elif prestige != "preset":
            continue                      # the switch already stands that way
        key = "|".join((preset, str(mode), prestige,
                        ",".join(f"{k.split('.', 1)[1]}={int(v)}" for k, v in sorted(extra.items())),
                        str(deep_hold)))
        section = {"active": preset, "overrides": {preset: fields} if fields else {}}
        yield key, section, deep_hold


def belief(value, exact=True):
    return Belief(value, "test", NOW, exact)


def belief_grid():
    """Every belief cell: star buff, star floors read, deepest floor against the
    climb floor, Deep Delve live, an armed target, a remembered park."""
    for star_buff, star_floors, max_floor, delve_live, target, parked in itertools.product(
            (False, True), ((), (12,), (30, 58)), (10, 60), (False, True), (False, True),
            (None, 30)):
        yield {
            "floor": belief(30), "floor_guess": belief(30),
            "applied": belief("plenty"), "automation_paused": belief(False),
            "star_floor_active": belief(parked is not None),
            "parked_floor": belief(parked), "parked_final": belief(False),
            "target_hold": belief("Quartz" if target else ""),
            "target_floor": belief(44 if target else None),
            "target_veins": belief(""), "target_ore": belief(False),
            "target_armed": belief("Quartz" if target else ""),
            "delve_live": belief(delve_live),
            "floor_hold_until": belief(0.0), "exp_buff": belief(False),
            "star_buff": belief(star_buff), "prestige_running": belief(False),
            "max_floor": belief(max_floor), "world1_done": belief(True),
            "drone_mode": belief(None),
            "star_floors": belief(tuple(star_floors)),
        }


def claims_digest(record, cfg):
    """One line per belief cell: the winning claim's activity, floor and park flag."""
    lines = []
    for beliefs in belief_grid():
        beliefs = {**beliefs, "cfg": belief(cfg), "strategy": belief(record.as_dict())}
        params = activities.params_from(record.as_dict(), beliefs, now=NOW, memory={})
        claim = activities.decide(beliefs, params)
        lines.append("none" if claim is None
                     else f"{claim.activity}:{claim.floor}:{claim.buff_park}:{claim.needs_buff}")
    return hashlib.sha1("\n".join(lines).encode()).hexdigest()[:16], lines


def answers(write_lines=False):
    """{key: {"claims": digest, "views": {...}}} for the whole grid."""
    out = {}
    for key, section, deep_hold in sections():
        record, cfg, views = record_for(section, deep_hold)
        digest, lines = claims_digest(record, cfg)
        out[key] = {"claims": digest, "views": views}
        if write_lines:
            out[key]["lines"] = lines
    return out


# ---------------------------------------------------------------------------
# The one part that knows which code is under test.

def record_for(section, deep_hold):
    """(record, cfg, views) for a stored section, as the mode-based code reads
    it. `views` are the mode's answers outside the claim table."""
    record = ps._record(strategies.validate_section(section))
    cfg = {"star_max_floor": 60, "star_zone": None, "climb_floor": CLIMB_FLOOR,
           "deep_hold_floor": deep_hold, "delve_hold_s": 45.0}
    mode = record.floor_mode
    folded = ("progression" if mode in ("pets", "happybot")
              else "stars" if mode in ("veinmorph", "delve_stars") else mode)   # floors.active_priority
    views = {
        # floors.star_target: a buff park's floor minimum of 19
        "park_floor_min_19": folded not in ("stars", "platinize"),
        # floors.manage_star_floor: the panel is read again while the run climbs
        "climbs_first": folded == "progression",
        # workflows._star_following_now: always / after the climb or on a buff / never
        "following": ("always" if folded in ("stars", "platinize")
                      else "after_climb" if folded == "progression" else "never"),
        # floors.star_prefer: the lowest Stone floor
        "lowest_stone": mode == "platinize",
        "buy_all_every_pass": record.buy.buy_all_unlimited,
        "craft_buy_before_prestige": record.buy.craft_buy_before_prestige,
        "prestige": [record.prestige.rule, record.prestige.at_level],
        "target_farm": "target_farm" in record.activities,
        "contracts": record.buy.contracts,
    }
    return record, cfg, views


def pack(found):
    """The golden's shape: each distinct `views` once, a cell as [digest, index]."""
    views, cells = [], {}
    for key, cell in sorted(found.items()):
        if cell["views"] not in views:
            views.append(cell["views"])
        cells[key] = [cell["claims"], views.index(cell["views"])]
    return {"views": views, "cells": cells}


def unpack(golden):
    return {key: {"claims": digest, "views": golden["views"][index]}
            for key, (digest, index) in golden["cells"].items()}


def write_golden():
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(json.dumps(pack(answers()), separators=(",", ":"), sort_keys=True) + "\n",
                      encoding="utf-8")
    return GOLDEN


if __name__ == "__main__":
    print(write_golden(), len(json.loads(GOLDEN.read_text())["cells"]))
