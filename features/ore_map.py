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
# Vein zones live in the Game tier (game/zones.py); this module keeps the ore
# table and re-exports the zone helpers for the existing callers. Stone 1-8
# and Magma 9-18 also match the 2026-12-03 zone-art sweep; Jungle and Volcano
# came with the Jungle unlock and the World 3 monument.
import re

from game.zones import VEIN_ZONES, zone_floors  # noqa: F401 (re-exported)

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
    # World 3 (wiki Ores oldid 36320 and Floors oldid 36502, read 2026-12-20
    # by a research agent; the 99-100 row of Floors was cut off, Ransomite
    # there is from the Ores page range 99-102). The game's Floor Select
    # shows Omeletite and Resinite icons on 73-74 (2026-12-20 frame).
    73: ("Omeletite", "Resinite"), 75: ("Resinite", "Impactium"), 77: ("Impactium", "Tricerastone"),
    79: ("Duelysium", "Arcusite"), 81: ("Arcusite", "Phalanxite"), 83: ("Phalanxite", "Guardium"),
    85: ("Cognite", "Telophite"), 87: ("Telophite", "Steamstone"), 89: ("Steamstone", "Equinine"),
    91: ("Dynamite", "Genevium"), 93: ("Genevium", "Manhattite"), 95: ("Manhattite", "Rationium"),
    97: ("Vaporium", "Palmite"), 99: ("Palmite", "Ransomite"), 101: ("Ransomite", "MVPD-1988"),
}
LAST_FLOOR = 102


def _key(name):
    return str(name).strip().lower().replace(" bar", "").replace(" ore", "")


# Ore -> (HP, XP per ore, modifier) from the wiki Ores page (MediaWiki API,
# read 2026-12-07 by a research agent; https://shminer.miraheze.org/wiki/Ores).
# XP is per ore destroyed and depends only on the ore. World 1 XP flattens at
# 450.09k from Beepboopium (37) to Lapis (44) while HP keeps growing ~x2.5 per
# floor pair; the wiki says floor and ore modifiers do not raise XP.
_K, _M, _B, _T, _Q, _QI = 1e3, 1e6, 1e9, 1e12, 1e15, 1e18
ORES = {
    "Tin": (10, 2, ""), "Copper": (25, 5, ""), "Mithril": (60, 12.17, ""), "Adamant": (150, 28.79, ""),
    "Runite": (375, 66.23, ""), "Citrine": (935, 147.91, ""), "Amethyst": (2335, 320.47, ""),
    "Topaz": (5835, 672.98, ""), "Obsidian": (14.59 * _K, 1.37 * _K, ""), "Demonite": (36.6 * _K, 2.69 * _K, ""),
    "VR-Tin": (91.15 * _K, 5.11 * _K, ""), "VR-Amethyst": (227.88 * _K, 9.37 * _K, ""),
    "VR-Demonite": (569.68 * _K, 16.56 * _K, ""), "VR-ERROR": (1.42 * _M, 28.15 * _K, ""),
    "Lunarium": (3.56 * _M, 45.98 * _K, ""), "Earth-C-137": (8.90 * _M, 72.04 * _K, ""),
    "Meteorite": (22.3 * _M, 108.06 * _K, ""), "Singularity": (55.63 * _M, 154.89 * _K, ""),
    "Halium": (139.08 * _M, 211.69 * _K, ""), "Blasphemite": (347.71 * _M, 275.19 * _K, ""),
    "Angelite": (869.27 * _M, 339.40 * _K, ""), "Elysium": (2.17 * _B, 395.97 * _K, ""),
    "Enemite": (5.43 * _B, 435.57 * _K, ""), "Beepboopium": (13.58 * _B, 450.09 * _K, ""),
    "Radion-73": (33.96 * _B, 450.09 * _K, ""), "Cranium": (84.89 * _B, 450.09 * _K, ""),
    "Lapis": (424.45 * _B, 450.09 * _K, "Super crit+ only"), "Quartz": (1.06 * _T, 540.10 * _K, "Damage -50%"),
    "Glacialite": (2.65 * _T, 648.12 * _K, "Bomb Damage -75%"),
    "Twinklestone": (19.90 * _T, 777.75 * _K, "Health +200%"),
    "Sandcasium": (16.58 * _T, 933.30 * _K, "Bomb Damage -75%"), "Clamite": (41.45 * _T, 1.12 * _M, "Super crit+ only"),
    "Thunderstone": (103.62 * _T, 1.34 * _M, "Damage -60%"), "Crabrock": (1.04 * _Q, 1.61 * _M, "Health +300%"),
    "Hailstone": (647.66 * _T, 1.94 * _M, "Ultra crit+ only"), "Frostbite": (1.62 * _Q, 2.32 * _M, "Ultra crit+ only"),
    "Icebloom": (16.19 * _Q, 2.79 * _M, "Health +300%"), "Pinguinus": (50.60 * _Q, 3.34 * _M, "Health +400%"),
    "Macawrock": (50.60 * _Q, 4.01 * _M, "Bomb Damage -85%"), "Cocore": (126.50 * _Q, 4.82 * _M, "Ultra crit+ only"),
    "Rafflenium": (1.90 * _QI, 5.78 * _M, "Health +500%"), "Carnivorian": (790.60 * _Q, 6.93 * _M, "Rainbow multi 0.50x"),
    "Infernite": (1.98 * _QI, 8.32 * _M, "Bomb recharge 0.40x"), "Blood-Onyx": (4.94 * _QI, 9.99 * _M, "Damage -70%"),
    "Cyrogem": (12.35 * _QI, 11.98 * _M, "Golden floor = 50%"), "Pinnaclite": (30.88 * _QI, 14.38 * _M, "Game speed -25%"),
    # World 3 (wiki Ores, read 2026-12-20; the whole world also has "Game
    # Speed is reduced by 30%", shown on the Floor Select World 3 tab).
    "Omeletite": (1.08e21, 17.26 * _M, "Health +600%"), "Resinite": (3.8603e20, 20.71 * _M, "Ultra crit+ only"),
    "Impactium": (9.6508e20, 34.85 * _M, "Golden floor = 50%"), "Tricerastone": (2.171e22, 29.82 * _M, "Health +800%"),
    "Duelysium": (6.03e21, 35.78 * _M, "Ultra crit+ only"), "Arcusite": (1.508e22, 42.94 * _M, "Bomb recharge 0.30x"),
    "Phalanxite": (3.77e22, 51.52 * _M, "Golden floor = 45%"), "Guardium": (9.425e22, 61.83 * _M, "Damage -85%"),
    "Cognite": (2.3562e23, 74.19 * _M, "Rainbow multi 0.50x"), "Telophite": (5.8904e23, 89.03 * _M, "Omega crit+ only"),
    "Steamstone": (1.47e24, 106.84 * _M, "Golden floor = 40%"), "Equinine": (3.68e24, 128.21 * _M, "Game speed -25%"),
    "Dynamite": (2.761e25, 153.85 * _M, "Game speed -25%"), "Genevium": (6.903e25, 184.62 * _M, "Golden floor = 45%"),
    "Manhattite": (1.7257e26, 221.54 * _M, "Omega crit+ only"), "Rationium": (3.88e27, 265.85 * _M, "Health +800%"),
    "Vaporium": (1.08e27, 319.02 * _M, "Game speed -25%"), "Palmite": (2.427e28, 382.83 * _M, "Health +800%"),
    "Ransomite": (6.74e27, 459.39 * _M, "Golden floor = 40%"), "MVPD-1988": (1.685e28, 551.27 * _M, "Rainbow multi 0.40x"),
}


def floor_xp(floor):
    """Mean XP per ore destroyed on a floor (the 80/20 or 50/50 mix), None if unknown."""
    mix = floor_ores(floor)
    if not mix or any(_key(o) not in {_key(k) for k in ORES} for o in mix):
        return None
    by = {_key(k): v for k, v in ORES.items()}
    return sum(share * by[_key(o)][1] for o, share in mix.items())


def floor_hp(floor):
    """Mean ore HP on a floor (wiki base HP, before health modifiers), None if unknown."""
    mix = floor_ores(floor)
    by = {_key(k): v for k, v in ORES.items()}
    if not mix or any(_key(o) not in by for o in mix):
        return None
    return sum(share * by[_key(o)][0] for o, share in mix.items())


def floor_mods(floor):
    """The modifiers of a floor's ores, e.g. ["Super crit+ only", "Damage -50%"]."""
    by = {_key(k): v for k, v in ORES.items()}
    return [by[_key(o)][2] for o in floor_ores(floor) if _key(o) in by and by[_key(o)][2]]


WORLD_SPEED = {3: 0.70}           # wiki Floors (oldid 36838, read 2026-12-28): "Game Speed is reduced by 30%"
_SPEED_MOD = re.compile(r"game speed -(\d+)%", re.I)


def speed_factor(floor):
    """What the floor makes of the overall game speed: the world's trait times
    its ores' "Game speed -25%". Owner 2026-12-28 reads 3.30x in World 1 and 2,
    2.31x in World 3 and 1.73x on floor 92: they multiply. None: unknown floor."""
    if floor is None or not floor_ores(floor):
        return None
    from game.zones import world_of
    factor = WORLD_SPEED.get(world_of(floor), 1.0)
    for mod in floor_mods(floor):
        m = _SPEED_MOD.search(mod)
        if m:
            factor *= 1 - int(m.group(1)) / 100
    return round(factor, 4)


# Every factor a floor of the table can have.
SPEED_FACTORS = (1.0, 0.75, 0.70, 0.525)


_RECHARGE_MOD = re.compile(r"bomb recharge (\d*\.?\d+)x", re.I)


def bomb_recharge_factor(floor):
    """What the floor makes of the bomb recharge rate: the lowest "Bomb
    recharge 0.40x" among its ores (Infernite on 67-68, Arcusite on 79-82),
    1.0 without one. Like speed_factor, an ore counts on every floor it is
    on, whatever its share. None: unknown floor."""
    if floor is None or not floor_ores(floor):
        return None
    found = [float(m.group(1)) for m in map(_RECHARGE_MOD.search, floor_mods(floor)) if m]
    return min(found, default=1.0)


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
