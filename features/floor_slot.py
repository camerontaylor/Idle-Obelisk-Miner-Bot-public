# features/floor_slot.py - what the bomb panel shows: the auto-fire slot and the charge counts
"""Moved out of features/floors.py as they were (docs/SIMPLIFY_PLAN.md S7): the
pure readers of the bomb panel. `slot_bomb` names the bomb on auto-fire,
`slot_hidden` says a game message covers the slot, `_bomb_count` reads one
bomb's charges; the Cherry and Veinmorpher reads sit beside them. Switching
the slot is still `floors._manage_autofire`.
"""
import cv2
import numpy as np
from features.floor_base import _found


AF_SLOT = {name: f"workflows/bomb_interface/autofire_slot_{name}_tpl.png"
           for name in ("exp", "plenty", "transmuter", "mega", "infinity", "founders", "veinmorph")}
# 2026-12-11: the Exp template's left edge holds the background it was cut on;
# on a yellow floor it scored 0.68 (switches "not confirmed" for minutes). The
# icon interior (live frame temp/autofire_unconfirmed_exp.png, 1.00; <= 0.65 on
# the other slot templates, Megabomb highest) is a second variant.
AF_SLOT_VARIANTS = {"exp": ("workflows/bomb_interface/autofire_slot_exp_icon_tpl.png",)}
AF_BOMBS = {"exp": (412, 1231), "plenty": (320, 1231), "transmuter": (681, 1231),
            "mega": (501, 1231), "infinity": (591, 1231), "founders": (501, 1131),
            "veinmorph": (591, 1131)}                     # unlocked 2026-12-06: row 1, right of Founders
# The Veinmorpher's panel icon (1.00 on its slot, <= 0.40 on the others): its
# count is read only when the icon is there.
VEIN_ICON = "workflows/bomb_interface/veinmorph_bomb_tpl.png"
VEIN_ICON_ROI = (541, 1081, 641, 1171)
VEIN_ICON_THR = 0.7       # a recharge timer may cover part of the icon
AF_SLOT_ROI = (60, 970, 160, 1050)
AF_SLOT_THR = 0.7   # the slot's spark animates: the Exp slot scored 0.799 (2026-12-04), others <= 0.52


def slot_bomb(gray):
    """The bomb shown in the auto-fire slot: the best-scoring slot template
    at AF_SLOT_THR or above, else None (the Exp template also scores 0.78 on
    the Megabomb, so a single template above the threshold is not proof)."""
    best, score = None, AF_SLOT_THR
    for name, tpl in AF_SLOT.items():
        sc = max(_found(gray, v, AF_SLOT_ROI, 0.0)["score"] for v in (tpl,) + AF_SLOT_VARIANTS.get(name, ()))
        if sc >= score:
            best, score = name, sc
    return best


# A game message ("Dino Level 10! Rolled on: ...", top left, a few seconds)
# covers the slot icon; the Stop button below it stays visible. Its box is
# the game's dark text-box fill. Live 2026-12-31 04:52 and 07:05: the fill
# covered 83 % of AF_SLOT_ROI; the mine and the menus reach 23 % at most.
SLOT_HIDDEN_FILL = (25, 20, 15)          # BGR
SLOT_HIDDEN_MIN = 0.6


def slot_hidden(img):
    """The auto-fire slot icon is covered by a game message box."""
    if img is None or getattr(img, "ndim", 0) != 3:
        return False
    x1, y1, x2, y2 = AF_SLOT_ROI
    roi = img[y1:y2, x1:x2].astype(np.int16)
    if roi.size == 0:
        return False
    near = np.abs(roi - np.array(SLOT_HIDDEN_FILL, np.int16)).max(axis=2) <= 10
    return float(near.mean()) >= SLOT_HIDDEN_MIN


def _bomb_count(img, name):
    from core.digit_reader import read_int
    cx, cy = AF_BOMBS[name]
    return read_int(img, (cx - 38, cy + 22, cx + 42, cy + 46), "cnt")


# Bomb counts that turn green while free Cherry stacks are pending (owner
# 2026-12-19; CHANGELOG 96c4efd "they turn counts green"). Not the Cherry's own
# count (it stays white; its stack count shows green above the icon), and not
# the slot the bomb rotation may leave empty.
CHERRY_TELL_SLOTS = {"gem": (139, 1131), "d20": (411, 1131), "basic": (140, 1231),
                     "chain": (232, 1231), "exp": (412, 1231), "infinity": (591, 1231),
                     "transmuter": (681, 1231)}
CHERRY_TELL_MIN = 3


def cherry_pending(img):
    """On an open bomb panel: True when free Cherry stacks are pending (at
    least CHERRY_TELL_MIN counts green and none white or yellow beyond them),
    False when as many are white or yellow, None when the frame cannot tell
    (panel closed, counts covered)."""
    from core.digit_reader import count_colour
    colours = [count_colour(img, (cx - 38, cy + 22, cx + 42, cy + 46))
               for cx, cy in CHERRY_TELL_SLOTS.values()]
    green = colours.count("green")
    plain = colours.count("white") + colours.count("yellow")
    if green >= CHERRY_TELL_MIN and green > plain:
        return True
    if plain >= CHERRY_TELL_MIN and plain > green:
        return False
    return None


CHERRY_STACK_ROI = (170, 1104, 268, 1132)      # over the Cherry's icon, right-aligned


def cherry_stack(img):
    """How many free charges are pending: the green number over the Cherry's
    icon, None when there is none or it is unreadable. Only its green pixels
    are read; the icon's sparks behind it are white and yellow."""
    from core.digit_reader import read_text
    x1, y1, x2, y2 = CHERRY_STACK_ROI
    area = img[y1:y2, x1:x2].copy()
    b, g, r = (area[..., i].astype(int) for i in range(3))
    area[~((g >= 110) & (g > r + 60) & (g > b + 60))] = 0
    # drawn a little thinner than the counts: a "4" scores 0.79
    text = read_text(area, (0, 0, x2 - x1, y2 - y1), "cnt", min_score=0.75)
    return int(text) if text and text.isdigit() else None


def vein_count(img, gray=None):
    """Veinmorpher charges on an open bomb panel, None when its icon is not
    at its slot or the count is unreadable."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if gray is None else gray
    if not _found(gray, VEIN_ICON, VEIN_ICON_ROI, VEIN_ICON_THR)["found"]:
        return None
    return _bomb_count(img, "veinmorph")
