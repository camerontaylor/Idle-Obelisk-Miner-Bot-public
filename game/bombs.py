"""The game's bombs (Game tier).

The names are the game's (the panel's display names) and the ids are the
bot's lower-case vocabulary. Templates, tap positions and ROIs stay in
features/floors.py: those are screen facts, not game facts.
"""

BOMBS = ("exp", "plenty", "transmuter", "mega", "infinity", "founders", "veinmorph")

# Bombs whose charge count the panel shows and the bot reads. Founders has a
# count too (only the bomb rotation reads it), but rules never stock-guard it.
STOCKED_BOMBS = ("exp", "plenty", "transmuter", "mega", "infinity", "veinmorph")

BOMB_NAMES = {
    "exp": "Exp Bomb",
    "plenty": "Bomb of Plenty",
    "transmuter": "Transmuter Bomb",
    "mega": "Megabomb",
    "infinity": "Infinity Bomb",
    "founders": "Founders Bomb",
    "veinmorph": "Veinmorpher Bomb",
}

# The dashboard's icon files in web/static/images/game/ (one per bomb).
BOMB_ICONS = {bomb: f"bomb_{bomb}" for bomb in BOMBS}
