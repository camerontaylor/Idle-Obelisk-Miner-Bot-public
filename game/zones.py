"""Floors, worlds and vein zones (Game tier).

Sources: wiki Floors page (read 2026-12-03, see features/ore_map.py for the
ore table) and the 2026-12-03 zone-art sweep; Stone and Magma added
2026-12-11 for Platinize; Jungle and Volcano for the Jungle unlock and the
World 3 monument.
"""

# World 1 is floors 1..42; World 2 starts at 43 (Deepsea). Worlds 2 and 3
# have 30 floors each (wiki Floors: 43-72, 73-102; the Floor Select World 3
# tab shows 73-74 in World 1's row layout, 2026-12-20 frame
# tests/data/floors/floor_panel_world3_73_74.png).
WORLD1_LAST = 42
WORLD2_FIRST = WORLD1_LAST + 1
WORLD2_LAST = 72
WORLD3_LAST = 102
WORLD_LAST = (WORLD1_LAST, WORLD2_LAST, WORLD3_LAST)


def world_offset(world):
    """Floors before `world`'s first floor: 0, 42, 72. A Floor Select tab
    numbers its buttons from 1, so floor = local + world_offset(world)."""
    w = max(1, int(world))
    return 0 if w == 1 else WORLD_LAST[min(w, len(WORLD_LAST)) - 2]

# A star floor is parked on during the climb only from here (Virtual, the
# first zone with veins); before that the star buff is not worth the walk.
MIN_SIGN_FLOOR = 19

# Experience Gain bars (Sandcasium) first drop here: floor 49 is the 80 %
# floor and 50 the 50 % floor.
EXP_GAIN_FIRST_FLOOR = 49

# Hailstone (floor 55) is the first "Ultra crit+ only" ore: a bomb no longer
# one-shots the ore, so drones interfere with the auto-fire from here down.
ULTRA_CRIT_FIRST_FLOOR = 55

# Vein zones -> (first floor, last floor). A zone's last floor is its last
# ore pair's first floor + 1 (the 50/50 floor).
VEIN_ZONES = {
    "stone": (1, 8), "magma": (9, 18),
    "virtual": (19, 24), "space": (25, 30), "cloud": (31, 36), "atomic": (37, 42),
    "deepsea": (43, 48), "beach": (49, 54), "valley": (55, 60),
    "jungle": (61, 66), "volcano": (67, 72),
    "jurassic": (73, 78),
}
ZONE_ORDER = ("stone", "magma", "virtual", "space", "cloud", "atomic",
              "deepsea", "beach", "valley", "jungle", "volcano", "jurassic")


# The zone vein researches are bought in floor order, so their count (the stats
# export's vein_researched_array: 7 = Deepsea, 10 = Jungle, 12 = Jurassic) gives
# the deepest floor with veins. World 3's zones after Jurassic are not in
# VEIN_ZONES; their last floors come from the ore chains (features/ore_map.PAIRS).
RESEARCHED_LAST_FLOORS = tuple(VEIN_ZONES[z][1] for z in ZONE_ORDER) + (84, 90, 96, 102)


def veins_last_floor(researched):
    """Last floor whose veins can be mined with `researched` zone researches
    bought; None when the count is unknown or 0."""
    try:
        count = int(researched)
    except (TypeError, ValueError):
        return None
    if count < 1:
        return None
    return RESEARCHED_LAST_FLOORS[min(count, len(RESEARCHED_LAST_FLOORS)) - 1]


def zone_floors(zone):
    """(first, last) floor of a vein zone, e.g. "Space" -> (25, 30); None if unknown."""
    return VEIN_ZONES.get(str(zone or "").strip().lower())


def zone_of(floor):
    """The vein zone a floor belongs to ("valley"), or None outside the table."""
    try:
        floor = int(floor)
    except (TypeError, ValueError):
        return None
    for zone, (first, last) in VEIN_ZONES.items():
        if first <= floor <= last:
            return zone
    return None


def world_of(floor):
    """1 for floors 1..42, 2 for 43..72, 3 from 73 on; None when the floor
    is unknown."""
    try:
        floor = int(floor)
    except (TypeError, ValueError):
        return None
    if floor < 1:
        return None
    for world, last in enumerate(WORLD_LAST, start=1):
        if floor <= last:
            return world
    return len(WORLD_LAST)


def has_veins(floor, unlocked_to=0):
    """True when the floor is in a vein zone the account has unlocked.

    `unlocked_to` is the Account tier's `veins_unlocked_to`: the last floor
    of the deepest unlocked zone (0 = no zone known, the old no-limit
    reading). A floor outside the vein table has no veins.
    """
    zone = zone_of(floor)
    if zone is None:
        return False
    if not unlocked_to:
        return True
    try:
        return int(floor) <= int(unlocked_to)
    except (TypeError, ValueError):
        return True
