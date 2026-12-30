"""The Game tier: facts about Idle Obelisk Miner that only change when the
game updates (docs/archive/ARCHITECTURE_PROPOSAL.md section 4).

Pure data and pure functions, no settings, no screenshots, no taps. Modules
outside this package import the facts from here instead of writing floors,
zones or bomb names as bare constants. The Account tier
(`config/registry.py` section ``account``) holds the one progress fact the
bot must be told (how deep the owner has unlocked veins); the Strategy and
Tuning tiers hold owner choices.
"""
from game.bombs import BOMB_NAMES, BOMBS
from game.contracts import CONTRACT_ROWS, CONTRACT_WORLD1_BAR_UNTIL
from game.crit import CRIT_FLOORS, crit_floor
from game.zones import (
    EXP_GAIN_FIRST_FLOOR,
    MIN_SIGN_FLOOR,
    ULTRA_CRIT_FIRST_FLOOR,
    VEIN_ZONES,
    WORLD1_LAST,
    WORLD2_FIRST,
    has_veins,
    world_of,
    zone_floors,
    zone_of,
)

__all__ = [
    "BOMB_NAMES", "BOMBS",
    "CONTRACT_ROWS", "CONTRACT_WORLD1_BAR_UNTIL",
    "CRIT_FLOORS", "crit_floor",
    "EXP_GAIN_FIRST_FLOOR", "MIN_SIGN_FLOOR", "ULTRA_CRIT_FIRST_FLOOR",
    "VEIN_ZONES", "WORLD1_LAST", "WORLD2_FIRST",
    "has_veins", "world_of", "zone_floors", "zone_of",
]
