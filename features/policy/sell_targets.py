# features/policy/sell_targets.py - bar targets for the Craft + Buy sale (owner 2026-12-18)
"""Bar targets for settings SELL_MODE "targets".

Pure: no settings import, no state, no I/O (config/validation.py checks
SELL_BAR_TARGETS with `parse`).

SELL_BAR_TARGETS is "ore=bars,..." over World 2 ores only, e.g.
"lapis=3.6e12, quartz=3.19e12". Names are the ore names in any case, with
"-" or "_" (Blood-Onyx = blood_onyx); amounts are plain numbers (scientific
notation welcome). World 1 ores are rejected: the sale never touches them.

`decide` filters the ores the sale would sell anyway (econ.surplus_for_pass):
an ore with no target is sold, an ore whose bars reached its target is sold,
an ore whose bars are below the target or unknown is kept (missing means
never: an unread bar count must not sell the ore a target still needs).
"""
from features import ore_map
from game.zones import WORLD2_FIRST

def slug(name):
    """Ore name -> the Currencies panel slug ("Blood-Onyx" -> "blood_onyx")."""
    return str(name).strip().lower().replace("-", "_").replace(" ", "_")


def world2_slugs():
    """Slug -> display name of every World 2 ore (features/ore_map.PAIRS)."""
    out = {}
    for first, pair in sorted(ore_map.PAIRS.items()):
        if first >= WORLD2_FIRST:
            for ore in pair:
                out.setdefault(slug(ore), ore)
    return out


def parse(text):
    """"ore=bars,..." -> {slug: bars}. Empty -> {}. Raises ValueError for a
    part without "=", an ore that is not a World 2 ore, a repeated ore or an
    amount that is not a number >= 0."""
    known = world2_slugs()
    out = {}
    for part in str(text or "").split(","):
        part = part.strip()
        if not part:
            continue
        name, sep, amount = part.partition("=")
        key = slug(name)
        if not sep or not key:
            raise ValueError(f"{part!r}: expected ore=bars")
        if key not in known:
            raise ValueError(f"{part!r}: {name.strip()!r} is not a World 2 ore "
                             f"(one of {', '.join(known)})")
        if key in out:
            raise ValueError(f"{part!r}: {name.strip()} is listed twice")
        try:
            value = float(amount.strip())
        except ValueError:
            raise ValueError(f"{part!r}: the bar count must be a number (e.g. 3.6e12)") from None
        if not value >= 0 or value == float("inf"):
            raise ValueError(f"{part!r}: the bar count must be 0 or more")
        out[key] = value
    return out


def decide(ores, targets, bars_of):
    """Split the sale's candidate ores (display names) by the bar targets.

    `targets` is parse()'s dict, `bars_of(slug)` the bar count or None.
    Returns (sell, kept): `sell` keeps the order of `ores`; `kept` lists
    (ore, reason) for each ore held back."""
    sell, kept = [], []
    for ore in ores:
        key = slug(ore)
        target = targets.get(key)
        if target is None:
            sell.append(ore)
            continue
        bars = bars_of(key)
        if bars is None:
            kept.append((ore, f"bars unknown, target {target:.3g}"))
        elif bars >= target:
            sell.append(ore)
        else:
            kept.append((ore, f"bars {bars:.3g} < target {target:.3g}"))
    return sell, kept
