# features/ore_map.py - which floor drops which ore, and how much of it
"""Floor -> ore shares for World 1 and 2 (floors 1-72).

Source: wiki Floors page (https://shminer.miraheze.org/wiki/Floors, oldid
33246, "up to date (v2.2.61)", read 2026-12-03): every floor pair lists two
ores, and "Ores located on floors are always split by 80%/20% on initially
occuring floor and 50%/50% on following floor". Checked in game 2026-12-03
from the floor-change banner: floor 7 Adamant 80% / Runite 20%, floor 8
50% / 50%, floor 9 Runite 80% / Citrine 20%. Each ore's bar has the ore's
name ("Beepboopium Bar").

So an ore can appear on up to four floors (20%, 50%, 80%, 50%); at a zone
start (Virtual 19, Space 25, Cloud 31, Atomic 37, Deepsea 43, ...) the chain
breaks, so a zone's last ore exists only on its last two floors (20%, 50%).
Owner (2026-12-03): prefer the 80% floor; when two needed ores share a
floor, its 50/50 split is better.
"""

# First floor of each pair -> (first ore, second ore)
PAIRS = {
    1: ("Tin", "Copper"), 3: ("Copper", "Mithril"), 5: ("Mithril", "Adamant"),
    7: ("Adamant", "Runite"), 9: ("Runite", "Citrine"), 11: ("Citrine", "Amethyst"),
    13: ("Amethyst", "Topaz"), 15: ("Topaz", "Obsidian"), 17: ("Obsidian", "Demonite"),
    19: ("VR-Tin", "VR-Amethyst"), 21: ("VR-Amethyst", "VR-Demonite"), 23: ("VR-Demonite", "VR-ERROR"),
    25: ("Lunarium", "Earth-C-137"), 27: ("Earth-C-137", "Meteorite"), 29: ("Meteorite", "Singularity"),
    31: ("Halium", "Blasphemite"), 33: ("Blasphemite", "Angelite"), 35: ("Angelite", "Elysium"),
    37: ("Enemite", "Beepboopium"), 39: ("Beepboopium", "Radion-73"), 41: ("Radion-73", "Cranium"),
    43: ("Lapis", "Quartz"), 45: ("Quartz", "Glacialite"), 47: ("Glacialite", "Twinklestone"),
    49: ("Sandcasium", "Clamite"), 51: ("Clamite", "Thunderstone"), 53: ("Thunderstone", "Crabrock"),
    55: ("Hailstone", "Frostbite"), 57: ("Frostbite", "Icebloom"), 59: ("Icebloom", "Pinguinus"),
    61: ("Macawrock", "Cocore"), 63: ("Cocore", "Rafflenium"), 65: ("Rafflenium", "Carnivorian"),
    67: ("Infernite", "Blood-Onyx"), 69: ("Blood-Onyx", "Cyrogem"), 71: ("Cyrogem", "Pinnaclite"),
}
LAST_FLOOR = 72

# Vein zones -> floors (zone starts in the docstring; each zone is 3 pairs).
# Stone and Magma (floors 1-18) are left out: their boundaries are not
# verified and their floors have no zodiac signs worth parking on (>= 19).
VEIN_ZONES = {
    "virtual": (19, 24), "space": (25, 30), "cloud": (31, 36), "atomic": (37, 42),
    "deepsea": (43, 48), "beach": (49, 54), "valley": (55, 60),
}


def zone_floors(zone):
    """(first, last) floor of a vein zone, e.g. "Space" -> (25, 30); None if unknown."""
    return VEIN_ZONES.get(str(zone or "").strip().lower())


def _key(name):
    return str(name).strip().lower().replace(" bar", "").replace(" ore", "")


def floor_ores(floor):
    """{ore: share} for one floor, e.g. floor_ores(7) -> {"Adamant": 0.8,
    "Runite": 0.2}; {} for floors outside the table."""
    first = floor if floor % 2 else floor - 1
    pair = PAIRS.get(first)
    if not pair:
        return {}
    a, b = pair
    return {a: 0.8, b: 0.2} if floor % 2 else {a: 0.5, b: 0.5}


def floors_for(ore):
    """[(floor, share)] for one ore, best share first."""
    want = _key(ore)
    found = [(f, s) for f in range(1, LAST_FLOOR + 1)
             for o, s in floor_ores(f).items() if _key(o) == want]
    return sorted(found, key=lambda fs: (-fs[1], fs[0]))


def known(ore):
    return bool(floors_for(ore))


def best_floor(ores, max_floor=None):
    """The floor to farm for a set of needed ores: most of them on one
    floor first, then the best share of the scarcest one (so a shared 50/50
    floor beats an 80% floor for one ore), then the earliest-listed ore's
    share, then the lower floor. Floors deeper than max_floor (not reached
    yet) are skipped. None when no needed ore is reachable."""
    keys = [_key(o) for o in ores if known(o)]
    best, best_score = None, None
    for f in range(1, (max_floor or LAST_FLOOR) + 1):
        shares = {_key(o): s for o, s in floor_ores(f).items()}
        hits = [shares[k] for k in keys if k in shares]
        if not hits:
            continue
        first = next((shares[k] for k in keys if k in shares), 0.0)
        first_rank = -next(i for i, k in enumerate(keys) if k in shares)
        score = (len(hits), min(hits), first_rank, first, -f)
        if best_score is None or score > best_score:
            best, best_score = f, score
    return best
