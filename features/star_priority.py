"""Which star floor to go to: one ordered list of tags (docs/STAR_PRIORITY.md).

Owner 2026-12-30: the setting STAR_PRIORITY replaces STAR_PREFER_ZONE and
STAR_SIGN. A tag is a filter (a vein zone, a world, a zodiac sign, the zone a
waiting target is short of) or an order (cheapest, most_left, least_level,
deepest, shallowest). The tags are applied left to right and each one narrows
the floors still in, so an earlier tag decides and a later one only chooses
among what it left; "deepest" is always the last entry.

Pure: `choose` gets the floors and every fact it needs as arguments. The live
inputs, the bomb penalty filter and the level cap filter are in
features/floors.py `pick_sign`.
"""
from game import star_costs
from game.zones import VEIN_ZONES, WORLD1_LAST, WORLD2_LAST, WORLD3_LAST

WORLDS = {"w1": (1, WORLD1_LAST), "w2": (WORLD1_LAST + 1, WORLD2_LAST),
          "w3": (WORLD2_LAST + 1, WORLD3_LAST)}
TARGET_VEINS = "target_veins"
ORDERS = ("cheapest", "most_left", "least_level", "deepest", "shallowest")


def _order_key(tag, floor, signs, levels, caps):
    """The rank of `floor` for an order tag (larger is better), or None when
    the floor cannot be ranked: unread glyph, no level, no cap, no cost."""
    if tag == "deepest":
        return floor
    if tag == "shallowest":
        return -floor
    sign = signs.get(floor)
    level = levels.get(sign) if sign else None
    if level is None:
        return None
    if tag == "least_level":
        return -level
    if tag == "most_left":
        cap = caps.get(sign)
        return None if cap is None else cap - level
    cost = star_costs.cost(sign, level)         # cheapest
    return None if cost is None else -cost


def _range_of(tag, target):
    """The floor range a filter tag stands for, or None (a sign, or
    target_veins while no target is short of veins)."""
    if tag == TARGET_VEINS:
        return tuple(target) if target else None
    return VEIN_ZONES.get(tag) or WORLDS.get(tag)


def narrow(floors, tag, signs, levels, caps, target=None):
    """The floors of `floors` that `tag` keeps; `floors` itself when the tag
    matches or ranks none of them (the tag is skipped)."""
    if tag in ORDERS:
        keys = {f: _order_key(tag, f, signs, levels, caps) for f in floors}
        ranked = {f: k for f, k in keys.items() if k is not None}
        if not ranked:
            return floors
        best = max(ranked.values())
        return [f for f in floors if ranked.get(f) == best]
    rng = _range_of(tag, target)
    if rng:
        kept = [f for f in floors if rng[0] <= f <= rng[1]]
    elif tag in VEIN_ZONES or tag in WORLDS or tag == TARGET_VEINS:
        kept = []
    else:
        kept = [f for f in floors if signs.get(f) == tag]
    return kept or floors


def choose(floors, tags, signs=None, levels=None, caps=None, target=None):
    """The star floor of `floors` the tag list picks, or None without floors.

    signs: {floor: zodiac sign or None} of the last panel read.
    levels: {sign: level} from the stats export ({} without one).
    caps: {sign: effective level cap}.
    target: (first, last) floors of the vein zone a waiting target is short
    of, or None.
    """
    left = sorted({int(f) for f in floors})
    signs, levels, caps = signs or {}, levels or {}, caps or {}
    # "deepest" is the last entry written or not (docs/STAR_PRIORITY.md): a
    # list that names it early still ends on it, so an order after it decides.
    for tag in tuple(t for t in (tags or ()) if t != "deepest") + ("deepest",):
        if len(left) < 2:
            break
        left = narrow(left, tag, signs, levels, caps, target)
    return left[-1] if left else None


def clean(value):
    """A saved or posted tag list as a tuple of lower-case strings, each once
    and in order. Anything that is not a list of strings gives ()."""
    if not isinstance(value, (list, tuple)):
        return ()
    out = []
    for tag in value:
        tag = tag.strip().lower() if isinstance(tag, str) else ""
        if tag and tag not in out:
            out.append(tag)
    return tuple(out)
