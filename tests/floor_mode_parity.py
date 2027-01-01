"""The floor-mode parity grid (docs/SIMPLIFY_PLAN.md S3b, old phase R6).

Every preset, every saved `floor_mode`, the prestige switch both ways, a set
of activity overrides and a belief grid, each asked "who owns the floor?".
The golden answers in tests/data/strategy/floor_mode_parity.json were written
by the mode-based code (commit 3231b838, where `record_for` read the mode; its
`sections()` there skipped the leveling cells named below, which were added
from the same commit with that skip removed) and are compared with what the
parameter-based code answers for the same store after its translation. `record_for` is the one function that differs between
the two; do not regenerate the golden from the code it checks.

Three rules changed on purpose on 2027-01-01 (owner): "Always" ranks with the
star buff above Build targets, a buff is enough on its own after the climb, and
Deep Delve does not wait for a buff when only an Always that cannot apply yet
is on. `decide_as_before` puts the old rules back around the same activities, so
the golden still checks everything else; tests/test_activity_order.py compares
the new answers with these.
"""
import functools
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

# One combination had two answers in the mode-based code: the `leveling` mode
# with Star park switched on by hand. Its claim followed the deepest star from
# floor 1 during a buff (`activities._buff_only` did not list leveling), while
# the floor code's own helpers treated the mode as a buff park (floor 19 or
# deeper, no panel read on a free floor). The parameters keep the claim, which
# is what moves the miner; the two helper views follow it. Those cells are
# compared on the claim and exempt on the views. No preset and no known store
# has the combination.
def views_exempt(key):
    preset, mode, _prestige, extra, _hold = key.split("|")
    leveling = mode == "leveling" or (mode == "None" and preset == "leveling")
    return leveling and "star_park=1" in extra.split(",")


def sections():
    """(key, section, deep_hold) for every cell of the store grid."""
    for preset, mode, prestige, extra, deep_hold in itertools.product(
            strategies.PRESET_NAMES, MODES, PRESTIGE, ACTIVITY_OVERRIDES, DEEP_HOLD):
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


def decide_as_before(beliefs, params):
    """The winning claim under the three rules in force until 2027-01-01."""
    def asked(activity):
        if activity is activities.star_park and params.prestige_rule == "never" \
                and params.climb_first and activities._climb_done(beliefs, params):
            return None                   # left the buff to star_follow, even with that switched off
        if activity is activities.delve and activities.STAR_ACTIVITIES & params.activities \
                and beliefs["star_buff"].value:
            return None                   # waited for the buff, whether or not a rule could apply
        return activity(beliefs, params)

    for activity in (activities.prestige, activities.star_park, activities.target_farm,
                     activities.star_follow, activities.delve, activities.hold, activities.climb):
        if activity is activities.target_farm and beliefs["star_buff"].value \
                and activities.star_follow(beliefs, params):
            continue                      # the target yielded to a buff only
        claim = asked(activity)
        if claim is not None:
            return claim
    return None


def claims_digest(record, cfg):
    """One line per belief cell: the winning claim's activity, floor and park flag."""
    lines = []
    for beliefs in belief_grid():
        beliefs = {**beliefs, "cfg": belief(cfg), "strategy": belief(record.as_dict())}
        params = activities.params_from(record.as_dict(), beliefs, now=NOW, memory={})
        claim = decide_as_before(beliefs, params)
        lines.append("none" if claim is None
                     else f"{claim.activity}:{claim.floor}:{claim.buff_park}:{claim.needs_buff}")
    return hashlib.sha1("\n".join(lines).encode()).hexdigest()[:16], lines


@functools.cache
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
    """(record, cfg, views) for a section stored by the mode-based code, as the
    parameter-based code reads it: translated on the read
    (strategies.normalize_section), with the old setting DEEP_HOLD_FLOOR
    seeded as every preset's hold floor (strategy._seed_hold_floor). `views`
    are the answers the floor code gives outside the claim table."""
    clean, _warnings = strategies.normalize_section({**section, "version": 8})
    overrides = {name: dict(fields) for name, fields in clean["overrides"].items()}
    ps._seed_hold_floor(overrides, {"mine_holds": {"DEEP_HOLD_FLOOR": deep_hold}})
    clean["overrides"] = {name: fields for name, fields in overrides.items() if fields}
    record = ps._record(clean)
    cfg = {"star_max_floor": 60, "star_priority": (), "climb_floor": CLIMB_FLOOR,
           "delve_hold_s": 45.0}
    views = {
        # floors.star_target: a buff park's floor minimum of 19
        "park_floor_min_19": not record.star_park_follow,
        # floors.manage_star_floor: the panel is read again while the run climbs
        "climbs_first": record.star_after_climb,
        # workflows._star_following_now: always / after the climb or on a buff / never
        "following": ("always" if record.star_park_follow
                      else "after_climb" if record.star_after_climb else "never"),
        # floors.star_prefer: the lowest Stone floor
        "lowest_stone": record.lowest_stone,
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
