"""Floors whose ore carries a crit requirement (Game tier).

The Chain bomb always runs on these floors (owner decision f,
features/policy/chain.py): a bomb's ordinary damage cannot clear the ore.
The table is the floors on which features/ore_map.py lists a "Super crit+"
or "Ultra crit+ only" modifier:

- Lapis (43-44) and Clamite (49-52): Super crit+ only.
- Hailstone/Frostbite (55-58) and Cocore (61-64): Ultra crit+ only.
- World 3 (wiki Ores, 2026-12-20): Resinite (73-76) and Duelysium (79-80):
  Ultra crit+ only. ("Omega crit+ only" ores, 85-88 and 93-96, are not in
  this set.)

A pair's 50/50 floor shares the crit ore, so every floor in these ranges
qualifies. tests/test_game.py checks this set against ore_map so a new ore
modifier cannot drift from it.
"""

CRIT_FLOORS = frozenset({
    43, 44,                 # Lapis (Super crit+ only)
    49, 50, 51, 52,         # Clamite (Super crit+ only)
    55, 56, 57, 58,         # Hailstone / Frostbite (Ultra crit+ only)
    61, 62, 63, 64,         # Cocore (Ultra crit+ only)
    73, 74, 75, 76,         # Resinite (Ultra crit+ only)
    79, 80,                 # Duelysium (Ultra crit+ only)
})


def crit_floor(floor):
    """True when the floor's ore needs a crit to clear (a Game fact)."""
    try:
        return int(floor) in CRIT_FLOORS
    except (TypeError, ValueError):
        return False
