# features/archaeology.py - read the Archaeology screens (on demand)
"""Owner 2026-12-20: "Add the automation in game ... Don't have it scheduled.
Have it run on demand." The in-game Stats export has no Archaeology data, so
this reads the screens and saves what tools/arch_optimizer.py needs
(--from-game) to temp/archaeology/latest.json plus a timestamped copy.

The way (frames in tests/data/archaeology/, recorded 2026-12-20, v2.2.64):
  mine -> main menu (450,1508) -> "Archaeology" tile (167,700) -> the
  Archaeology page, which opens on its Upgrades tab (bottom tabs Digsite /
  Upgrades / Idols / ?????, y ~1395-1445);
  stats popup: the coloured-blocks icon at (147,155) left of the fragment
  balances opens it (owner 2026-12-20); a second tap on the same icon closes
  it (assumed: the recorded frames show it open, then closed, without the tap);
  the Upgrades list: scrolled to the top it starts with "Stat Points: N" and
  the five stat panels (Strength .. Luck); then the gem rows (blue cards), the
  fragment rows (brown cards) and "Highest Stage N To Unlock" rows (locked).
  Maxed rows are hidden (row 9 Flat Damage +1 at 25/25 since 2026-12-13);
  -> main menu -> "Cards" tile (167,550) -> the Archaeology card section of
  the Cards page: 15 cards in uneven groups (Dirt, Common and Rare have
  three tiers, Epic, Legendary and Mythic two), named by their art
  (read_cards) and read by the card frame (silver 1, gold 2, rainbow 3).

What it never touches: the stat "-"/"+" buttons, any cost/buy button, the
Digsite, Idols and locked tabs, Card Odds, Combine and the cards themselves.
Every tap follows a template check of the current frame; an unexpected screen
ends the read and features/ui_nav.back_to_mine closes what is open. Scrolls
are drags at x 860, right of the cards and rows (x 80-820), where a drag that
degraded into a tap would hit nothing.

Text: core/mono_text.py (the game's monospaced pixel font; glyphs cut by
tools/cut_arch_glyphs.py). A value that does not read is recorded as failed,
never as zero. Callers hold the action lock (this navigates).
"""
import json
import re
import shutil
import time
from pathlib import Path

import cv2
import numpy as np

from config.json_store import atomic_write_json
from core import mono_text
from core.image_io import read_image
from core.poll import poll_frames
from features import floors, ui_nav

TPL = "workflows/archaeology/"
MAIN_MENU_TPL = "workflows/menu/main_menu_tpl.png"
MAIN_MENU_ROI = (375, 1451, 528, 1574)
ARCH_TILE_TPL = TPL + "arch_tile_tpl.png"
CARDS_TILE_TPL = TPL + "cards_tile_tpl.png"
TILE_ROI = (60, 450, 300, 800)
DIGSITE_TAB_TPL = TPL + "digsite_tab_tpl.png"         # identifies the Archaeology page
DIGSITE_TAB_ROI = (130, 1415, 320, 1475)
UPGRADES_TAB_TPL = TPL + "upgrades_tab_tpl.png"
UPGRADES_TAB_ROI = (280, 1415, 470, 1475)
STATS_BUTTON_TPL = TPL + "stats_button_tpl.png"       # the coloured-blocks icon (closed state)
STATS_BUTTON_ROI = (95, 110, 200, 205)
STATS_BUTTON_XY = (147, 157)            # the same icon while the popup is open: it is drawn
                                        # differently then (template 0.51), so it is tapped by position
POPUP_TPL = TPL + "popup_tpl.png"                     # "Archaeology Level" (first popup row)
POPUP_ROI = (80, 212, 330, 262)
CARD_ODDS_TPL = TPL + "card_odds_tpl.png"             # identifies the Cards page (never tapped)
CARD_ODDS_ROI = (600, 100, 800, 165)
CARDS_LABEL_TPL = TPL + "cards_arch_label_tpl.png"    # the "Archaeology" section title
CARDS_LABEL_ROI = (30, 480, 300, 1365)
THRESHOLD = 0.85
CARDS_LABEL_THRESHOLD = 0.8                           # 0.87-1.00 on the Cards page (read only there)

# Drags (finger direction as core/scroll.py: "up" shows what is below).
LIST_SCROLL_AREA = (845, 260, 875, 1340)
CARDS_SCROLL_AREA = (845, 520, 875, 1340)
SCROLL_DISTANCE, SCROLL_MS = 650, 450   # overlap of ~500 px: every row (190 px) is whole in some frame
TOP_DISTANCE = 1000
MAX_TOP_SCROLLS = 6
MAX_LIST_SCROLLS = 10
MAX_CARD_SCROLLS = 8
SETTLE_S = 0.7                          # the list coasts briefly after the release

# Geometry (900 x 1600).
VIEW_TOP, VIEW_BOTTOM = 214, 1360       # the scrolling list between header and tabs
PANEL_BG = (25, 20, 15)                 # description panel (BGR), x 178-640
LOCKED_BG = (13, 10, 8)                 # "Highest Stage N To Unlock" panel, x 198-702
PANEL_H = (120, 135)                    # 127 px measured
PANEL_DY = 190                          # next panel below the previous one
PANEL_GAP = 24                          # text may break the colour strips for this many lines
                                        # (longest measured 18, on row 39; a true inter-panel
                                        # gap is 55-70, so this cannot merge two panels)
LOCKED_H = (100, 114)                   # 107 px measured
CARD_KIND_X = 170                       # card body left of the panel: blue = gem, brown = fragment
STAT_POINTS_ROI = (340, 225, 585, 265)  # "Stat Points: N" when scrolled to the top
STAT_POINTS_TOP = (226, 246)            # glyph top of that line at the top position
STAT_PITCH = 200                        # stat panels 200 px apart
STAT_NAME_DY, STAT_VALUE_DY = 67, 147   # name band / value box below the Stat Points line top
STATS = ("Strength", "Agility", "Perception", "Intellect", "Luck")
STAT_KEYS = ("Str", "Agi", "Per", "Int", "Luck")
POPUP_COLUMNS = ((98, 220, 447, 745), (484, 220, 845, 745))
HEADER_X = (247, 394, 541, 689)
HEADER_ROWS = ((115, 150), (165, 200))
HEADER_NAMES = (("common", "rare", "epic", "legendary"), ("slot5", "slot6", "slot7", "slot8"))
CARD_W, CARD_H = 73, 106
CARD_DY = 90                            # card top below the section title's top
CARD_ROW_DY = 125                       # next card row below the previous one
CARD_X0, CARD_DX_NUM, CARD_DX_DEN = 80, 667, 8   # x = 80 + round(col * 667 / 8)
CARD_COLS = 9
CARD_WINDOW = (8, 10, 66, 64)           # sprite window inside a tile (includes the tier numeral)
CARD_TPL_DIR = TPL + "cards/"            # card_<name>.png, cut by tools/cut_arch_cards.py
CARD_TPL_PREFIX = "card_"                # Windows reserves com1..com9: git cannot check out com1.png there
CARD_MASK_DIFF = 24                      # sprite mask: difference from the level's median background
CARD_PIXEL_TOL = 20                      # a template pixel matches within this channel difference
CARD_MIN_SCORE = 0.79                    # held out: right min 0.827, wrong max 0.758 (read_cards)
CARD_MIN_LEAD = 0.10                     # held out: smallest right-over-second margin 0.119
CARD_FRAME_VAL = 120                     # tile test: left frame strip mean V (real 153.8-232.3, empty 4.5-85.8)
CARD_ROW_CUT_OFF = "cards: Archaeology row cut off"
SECTION_BAR_X = (228, 258)               # right end of a section title bar, past the longest title
SECTION_BAR_BGR = (81, 80, 105)          # its fill ("Archaeology" and "Fish", 2026-12-30)
SECTION_BAR_TOL = 12
SECTION_BAR_MIN_H = 20                   # the fill is 35 rows high
CARD_END_UNSEEN = "cards: end of the Archaeology section not seen"
CARD_END_STILL_DRAGS = 2                 # drags in a row that move nothing: the list end, not one dropped drag

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = BASE_DIR / "temp" / "archaeology"

# Upgrade rows, engine numbering (IoM-Arch-Optimizer-Web core/player.py
# UPGRADE_DEF / INTERNAL_UPGRADE_CAPS). `text`: the description with spaces
# removed as read on 2026-12-20 (exact); `pattern`: a looser match for rows
# not seen on screen yet (hidden or never recorded), marked tentative.
# `hidden_max`: the row is hidden once maxed, so a row not seen while the
# account's highest stage has unlocked it counts as `cap` (owner 2026-12-20
# brief: row 9 hides at 25; the others are assumed to behave the same).
ROWS = (
    # The gem rows hide once maxed too (2026-12-30: row 3 left the list after
    # 47/50 and row 5 after 15/25, and the stats popup moved by exactly the
    # missing levels: Loot Mod Chance 12.50% -> 13%). `gem_cap` is the engine's
    # INTERNAL_UPGRADE_CAPS, and not `cap`, because the level box of a gem row
    # shows the smaller of that and Archaeology level + 4 (1/48 at level 44):
    # see _cap. Row 4 has not been seen to hide yet.
    {"row": 3, "kind": "gem", "text": "MaxStamina+2,StaminaModChance+0.05%", "gem_cap": 50, "hidden_max": True},
    {"row": 4, "kind": "gem", "text": "ArchaeologyExpGain+5%,ExpModChance+0.05%", "gem_cap": 25,
     "hidden_max": True},
    {"row": 5, "kind": "gem", "text": "FragmentGain+2%,LootModChance+0.05%", "gem_cap": 25, "hidden_max": True},
    {"row": 20, "kind": "fragment", "text": "FlatDamage+2,SuperCritChance+0.35%", "cap": 25,
     "hidden_max": True, "stage": 9},
    # Rows 21-23 hide once maxed, like the older ones (row 23 maxed and gone
    # from the list on 2026-12-23, with Max Stamina 321 / Stamina Mod Gain +8
    # in the stats popup confirming 5/5). Row 20 hides the same way: it was the
    # last row the reader reported as "not read" on an otherwise clean read
    # (2026-12-26). Its stage 9 is the wiki's Ascension 0 table (oldid 35056),
    # recorded in docs/ARCHAEOLOGY.md; the level is confirmed independently by
    # the stats popup, where super crit chance 12.60% is 0.35% x (25 + 11) with
    # row 37 read as 11/20.
    {"row": 21, "kind": "fragment", "text": "ArchaeologyExpGain+3%,FragmentGain+2%", "cap": 20,
     "hidden_max": True, "stage": 10},
    {"row": 22, "kind": "fragment", "text": "FlurryStaminaGain+1,FlurryCooldown-1s", "cap": 10,
     "hidden_max": True, "stage": 11},
    {"row": 23, "kind": "fragment", "text": "MaxStamina+4,StaminaModGain+1", "cap": 5,
     "hidden_max": True, "stage": 12},
    {"row": 8, "kind": "fragment", "pattern": r"unlock.*abilit", "cap": 3, "hidden_max": True},
    {"row": 9, "kind": "fragment", "pattern": r"^flatdamage\+1,?$", "cap": 25, "hidden_max": True},
    {"row": 10, "kind": "fragment", "pattern": r"^armorpenetration\+1", "cap": 25, "hidden_max": True},
    {"row": 11, "kind": "fragment", "pattern": r"^archaeologyexpgain\+2%", "cap": 25, "hidden_max": True},
    {"row": 13, "kind": "fragment", "pattern": r"critchance.*critdamage", "cap": 25, "hidden_max": True},
    {"row": 14, "kind": "fragment", "pattern": r"^maxstamina\+2,staminamodchance", "cap": 20, "hidden_max": True},
    {"row": 15, "kind": "fragment", "pattern": r"^flatdamage\+2,?$", "cap": 20, "hidden_max": True},
    {"row": 16, "kind": "fragment", "pattern": r"lootmodgain", "cap": 10, "hidden_max": True},
    {"row": 18, "kind": "fragment", "pattern": r"enrage", "cap": 15, "hidden_max": True},
    {"row": 25, "kind": "fragment", "pattern": r"strength", "cap": 5, "hidden_max": True, "stage": 13},
    {"row": 26, "kind": "fragment", "pattern": r"agility", "cap": 5, "hidden_max": True, "stage": 15},
    # Stage 17-20 rows, exact as read in game after stage 20 (2026-12-20). Their
    # card is read as a fragment card.
    {"row": 28, "kind": "fragment", "text": "ArchaeologyExpGain+5%,MaximumStamina+1%", "cap": 15,
     "hidden_max": True, "stage": 17},
    {"row": 29, "kind": "fragment", "text": "ArmorPenetration+2%,AbilityCooldowns-1s", "cap": 10,
     "hidden_max": True, "stage": 18},
    {"row": 30, "kind": "fragment", "text": "CritDamage+2%,SuperCritDamage+2%", "cap": 20, "hidden_max": True,
     "stage": 20},
    {"row": 31, "kind": "fragment", "text": "QuakeAttacks+1,QuakeCooldown-2s", "cap": 10, "hidden_max": True,
     "stage": 20},
    # Stage 22-26 rows (wiki Archaeology, Ascension 0 upgrade table, oldid
    # 35056). Rows 33 and 35 have never been seen in game and their in-game
    # wording is unknown, so they match by `keys`: lower-case fragments of the description (spaces
    # removed) that must all appear in order, where an unknown glyph ("?")
    # stands for any one character. Their card colour (rare, mythic
    # fragments) is unknown too, so `kind` is not checked. Ambiguous
    # matches are narrowed by the level box's max (= `cap`), else left
    # unidentified.
    {"row": 33, "kind": "fragment", "keys": ("perception",), "cap": 5, "hidden_max": True, "stage": 22},
    {"row": 35, "kind": "fragment", "keys": ("intellect",), "cap": 5, "hidden_max": True, "stage": 24},
    # Row 36's wording was read in game 2026-12-26 ("Damage +2%, Armor
    # Penetration +3", level 18/20), so it now matches exactly and is no longer
    # reported as tentative on every read. `keys` stays as the fallback for a
    # frame with a misread glyph, which still matches loosely and tentatively.
    {"row": 36, "kind": "fragment", "text": "Damage+2%,ArmorPenetration+3",
     "keys": ("damage", "armorpen"), "cap": 20, "hidden_max": True, "stage": 26},
    # Rows 37-45, exact as read in game 2026-12-26 at highest stage 47, with
    # the engine numbering confirmed one-to-one against the optimizer's
    # UPGRADE_DEF (37 "Super Crit/Ultra Crit Chance", 39 "Ability Insta
    # Chance/Max Sta", 42 "Frag Gain Mult", 43 "Sta Mod Gain", 44 "All Mod
    # Chances", 45 "Exp Gain/All Stat Cap Inc."). Before this, five rows on
    # every screen were unidentified, and that single fact made the whole
    # read incomplete: `engine_upgrades` refuses to assume any hidden row is
    # maxed while an unidentified row is on screen, because the unseen row
    # could be that one. So naming these five also restored about twenty
    # others.
    #
    # `stage` is still the unverified "every second stage" guess that
    # tools/arch_optimizer.py LATE_ROWS already carries, and a test pins the
    # two tables to each other. It is only used to decide "below this stage
    # the row cannot exist, so it is 0"; the account is at 47, above all of
    # them (49 since 2026-12-26 20:08), so a wrong guess cannot affect a read
    # today. The one real datum
    # is that all four cap-1 rows were already on screen at stage 44.
    {"row": 37, "kind": "fragment", "text": "SuperCritChance+0.35%,UltraCritChance+1%", "cap": 20,
     "hidden_max": True, "stage": 28},
    {"row": 38, "kind": "fragment", "text": "ExpModGain+0.10x,ExpModChance+0.10%", "cap": 20,
     "hidden_max": True, "stage": 30},
    {"row": 39, "kind": "fragment", "text": "AbilityInstachargeCh.+0.30%,MaximumStamina+4", "cap": 20,
     "hidden_max": True, "stage": 32},
    # Rows 42-45 are the four cap-1 "mega" upgrades, one per fragment tier:
    # 42 costs 9,000 rare, 43 8,000 epic, 44 7,000 legendary, 45 5,000
    # mythic. Row 41 (Polychrome Card Bonus, 10,000 common) is the fifth and
    # the owner has bought it; it vanished from the list afterwards, which is
    # the evidence that a maxed cap-1 row hides like the others.
    #
    # Row 45 raises EVERY stat point cap by 5. Buying it invalidates any
    # stat split calculated against the old caps (Luck 25 -> 30), so re-run
    # tools/arch_optimizer.py before writing a plan after that purchase.
    {"row": 42, "kind": "fragment", "text": "FragmentGain1.25x", "cap": 1,
     "hidden_max": True, "stage": 38},
    {"row": 43, "kind": "fragment", "text": "StaminaModGain+2", "cap": 1,
     "hidden_max": True, "stage": 40},
    {"row": 44, "kind": "fragment", "text": "AllModChances+1.50%", "cap": 1,
     "hidden_max": True, "stage": 42},
    {"row": 45, "kind": "fragment", "text": "ExpGain2.00x,AllStatPointCaps+5", "cap": 1,
     "hidden_max": True, "stage": 44},
)
KEY_MIN_KNOWN = 0.6          # a key matches only when >= 60% of its characters read (not "?")
TEXT_MAX_UNKNOWN = 0.3       # a description with more unknown glyphs than this is not matched by keys
FRAMES_KEEP = 3              # diagnostic frame sets kept under temp/archaeology/frames/

# Stats popup labels -> keys of the saved "popup" values.
POPUP_KEYS = {
    "Archaeology Level": "arch_level", "Highest Stage": "highest_stage", "Max Stamina": "max_stamina",
    "Current Stamina": "current_stamina", "Damage": "damage", "Armor Penetration": "armor_pen",
    "Atk Speed": "atk_speed", "Crit Chance": "crit_chance", "Crit Damage": "crit_damage",
    "Super Crit Chance": "super_crit_chance", "Super Crit Damage": "super_crit_damage",
    "Ultra Crit Chance": "ultra_crit_chance", "Ultra Crit Damage": "ultra_crit_damage",
    "Ability Instacharge": "ability_instacharge", "Gold Crosshair Chance": "gold_crosshair_chance",
    "Gold Crosshair Multi": "gold_crosshair_multi", "Exp Gain": "exp_gain", "Fragment Gain": "fragment_gain",
    "Exp Mod Chance": "exp_mod_chance", "Exp Mod Gain": "exp_mod_gain", "Loot Mod Chance": "loot_mod_chance",
    "Loot Mod Gain": "loot_mod_gain", "Speed Mod Chance": "speed_mod_chance", "Speed Mod Gain": "speed_mod_gain",
    "Speed Mod Atk Rate": "speed_mod_atk_rate", "Stamina Mod Chance": "stamina_mod_chance",
    "Stamina Mod Gain": "stamina_mod_gain",
}
# Lines the popup only draws once the account has the upgrade behind them: the
# two Ultra Crit lines appeared between the stage-15 and stage-49 popups. They
# are read when present and never reported missing, so a popup without them
# still reads clean (the stage-15 fixture has neither).
POPUP_OPTIONAL = ("ultra_crit_chance", "ultra_crit_damage")


class ReadError(RuntimeError):
    pass


# ---------------------------------------------------------------- readers

def _gray(img):
    return floors._gray(img) if img is not None and img.ndim == 3 else img


def _find(img, tpl, roi, thr=THRESHOLD):
    if img is None:
        return {"found": False, "score": 0.0}
    return floors._found(_gray(img), tpl, roi, thr)


def parse_value(text):
    """"44" -> 44.0, "50.25%" -> 50.25, "2.01x" -> 2.01, "+10" -> 10.0,
    "1/sec" -> 1.0; None when the text is not one number."""
    m = re.fullmatch(r"\+?(\d+(?:\.\d+)?)(?:%|x|/sec)?", (text or "").replace(" ", ""))
    return float(m.group(1)) if m else None


def parse_number(text):
    """A plain number such as "89.90" or "0", else None."""
    m = re.fullmatch(r"\d+(?:\.\d+)?", (text or "").replace(" ", ""))
    return float(m.group(0)) if m else None


def popup_open(img) -> bool:
    return bool(_find(img, POPUP_TPL, POPUP_ROI)["found"])


def read_popup(img):
    """({key: value}, {label: text}, [failed labels]) from the stats popup."""
    values, texts, failed = {}, {}, []
    for roi in POPUP_COLUMNS:
        for text, _score, _band in mono_text.read_block(img, roi, "small"):
            label, sep, value = text.partition(":")
            label = label.strip()
            texts[label or text] = value.strip() if sep else text
            key = POPUP_KEYS.get(label)
            number = parse_value(value) if sep and "?" not in value else None
            if key is None or number is None:
                failed.append(f"popup line {text!r}")
                continue
            values[key] = number
    for label, key in POPUP_KEYS.items():
        if key in POPUP_OPTIONAL:
            continue
        if key not in values and not any(label in f for f in failed):
            failed.append(f"popup {label!r} not found")
    return values, texts, failed


def read_header(img):
    """({name: balance or None}, [failed names]) of the eight fragment boxes."""
    out, failed = {}, []
    for (y1, y2), names in zip(HEADER_ROWS, HEADER_NAMES):
        for x, name in zip(HEADER_X, names):
            text, _ = mono_text.read_line(img, (x, y1, x + 86, y2), "small")
            out[name] = parse_number(text)
            if out[name] is None:
                failed.append(f"fragment {name} {text!r}")
    return out, failed


def _runs(mask, lo, hi):
    out, y, n = [], 0, len(mask)
    while y < n:
        if mask[y]:
            start = y
            while y < n and mask[y]:
                y += 1
            if lo <= y - start <= hi:
                out.append((start, y))
        y += 1
    return out


def _colour_rows(img, x1, x2, colour, tol=6):
    strip = img[:, x1:x2].astype(int)
    return (np.abs(strip - np.array(colour)).max(axis=2) <= tol).all(axis=1)


def _close(mask, gap):
    """`mask` with runs of up to `gap` False lines between two True runs
    filled in. The panel strips are pure panel colour except where a long
    description's text reaches into them, and that breaks the run of lines
    so the panel measures short and is dropped (rows 38 and 39 on
    2026-12-26: every read missed them in silence). Closing the break
    restores the panel; `_runs` still enforces PANEL_H, so two real panels
    cannot be merged - they sit PANEL_DY apart, which leaves a true gap of
    55-70 lines, far above PANEL_GAP."""
    out = mask.copy()
    n, y = len(out), 0
    while y < n:
        if not out[y]:
            y += 1
            continue
        end = y + 1
        while end < n and out[end]:
            end += 1
        nxt = end
        while nxt < n and not out[nxt]:
            nxt += 1
        if nxt < n and nxt - end <= gap:
            out[end:nxt] = True
            y = end
        else:
            y = nxt
    return out


def _merge_header(vals, failed, header):
    """Keep every fragment balance that has read, from any frame of the walk.

    The header ticks while the list is scrolled, so a frame caught mid-redraw
    reads one box as "?" while every other frame reads it correctly. The walk
    used to keep only the last frame's header, so a transient in the final
    frame made the whole read incomplete: on 2026-12-26 22:02 `common` and
    `slot5` failed in list_03 and list_07 and read 215 and 29.50 in the other
    nine frames, which was the only thing left between the reader and a
    complete read. A balance is reported as failed only when no frame read it.
    """
    new_vals, new_failed = header
    for name, value in new_vals.items():
        if value is not None:
            vals[name] = value
            failed.pop(name, None)
        elif name not in vals:
            failed[name] = next((f for f in new_failed if f.startswith(f"fragment {name} ")),
                                f"fragment {name} not read")


def find_panels(img):
    """[(top, bottom, locked)] of the description panels wholly inside the
    list view, top to bottom."""
    if img is None or img.ndim != 3:
        return []
    unlocked = _close(_colour_rows(img, 178, 192, PANEL_BG)
                      & _colour_rows(img, 626, 636, PANEL_BG), PANEL_GAP)
    locked = _close(_colour_rows(img, 200, 212, LOCKED_BG)
                    & _colour_rows(img, 688, 700, LOCKED_BG), PANEL_GAP)
    out = [(a, b, False) for a, b in _runs(unlocked, *PANEL_H)]
    out += [(a, b, True) for a, b in _runs(locked, *LOCKED_H)]
    # the level box sits 9 px above an unlocked panel; it must be on screen too
    out = [p for p in out if p[0] - (0 if p[2] else 12) > VIEW_TOP and p[1] < VIEW_BOTTOM]
    return sorted(out)


def _card_kind(img, top):
    b, _g, r = (int(v) for v in img[top + 60, CARD_KIND_X])
    return "gem" if b > r + 40 else "fragment"


def _find_key(text, key, start=0):
    """End index of the first match of `key` in `text` at or after `start`,
    where "?" in text matches any character; None when absent or when fewer
    than KEY_MIN_KNOWN of the key's characters were actually read."""
    n = len(key)
    for i in range(start, len(text) - n + 1):
        window = text[i:i + n]
        if all(c == k or c == "?" for c, k in zip(window, key)):
            if sum(c != "?" for c in window) >= KEY_MIN_KNOWN * n:
                return i + n
    return None


def _keys_match(text, keys):
    if text.count("?") > TEXT_MAX_UNKNOWN * len(text):
        return False
    pos = 0
    for key in keys:
        pos = _find_key(text, key, pos)
        if pos is None:
            return False
    return True


def identify(kind, text, box_max=None):
    """(engine row or None, tentative) for a row's description text.
    Exact texts first (by card kind; a level box max other than the row's
    cap leaves it unidentified); then the loose `pattern`s (by kind; a
    text with an unknown glyph never matches those) and the `keys` (any
    kind, unknown glyphs as wildcards). Several loose matches are narrowed to
    the one whose cap equals the level box's max; still several, or none:
    None (the row is reported as unidentified, never guessed)."""
    key = (text or "").replace(" ", "")
    if not key:
        return None, False
    if "?" not in key:
        for spec in ROWS:
            if spec["kind"] == kind and spec.get("text") == key:
                if box_max is not None and spec.get("cap") is not None and spec["cap"] != box_max:
                    return None, False      # the level box contradicts the text
                return spec["row"], False
    low = key.lower()
    found = []
    for spec in ROWS:
        if spec.get("pattern") and "?" not in low and spec["kind"] == kind and re.search(spec["pattern"], low):
            found.append(spec)
        elif spec.get("keys") and _keys_match(low, spec["keys"]):
            found.append(spec)
    if len(found) > 1 and box_max is not None:
        found = [spec for spec in found if spec.get("cap") == box_max]
    if len(found) != 1:
        return None, False
    spec = found[0]
    if box_max is not None and spec.get("cap") is not None and spec["cap"] != box_max:
        return None, False          # the level box contradicts the match
    return spec["row"], True


def read_rows(img):
    """The upgrade rows wholly visible in a frame: dicts with top, kind,
    text, effect, level, max, row, tentative; locked rows as {"top",
    "locked_stage"}."""
    out = []
    panels = find_panels(img)
    # A panel the strips lose is otherwise silent, and `engine_upgrades` then
    # assumes the missing row is maxed. Rows sit PANEL_DY apart, so a larger
    # step between two found panels means rows in between were missed: report
    # each as an unidentified row, which is exactly what it is, so that
    # nothing is inferred from absence while one is outstanding.
    for (top, _b, _l), (nxt, _b2, _l2) in zip(panels, panels[1:]):
        for n in range(1, round((nxt - top) / PANEL_DY)):
            out.append({"top": top + n * PANEL_DY, "row": None, "level": None, "max": None,
                        "text": "", "missed": True,
                        "failed": f"upgrade panel at {top + n * PANEL_DY} not read "
                                  "(a gap in the list, not an empty slot)"})
    for top, bottom, locked in panels:
        if locked:
            text, _ = mono_text.read_line(img, (205, top + 4, 695, bottom - 4), "large")
            m = re.fullmatch(r"HighestStage(\d+)ToUnlock", text.replace(" ", ""))
            out.append({"top": top, "locked_stage": int(m.group(1)) if m else None, "text": text})
            continue
        lines = [t for t, _s, _b in mono_text.read_block(img, (184, top + 4, 636, bottom - 3), "large")]
        desc = lines[:-1] if len(lines) >= 2 else lines
        kind = _card_kind(img, top)
        text = " ".join(desc)
        box, _ = mono_text.read_line(img, (668, top - 8, 794, top + 31), "large")
        m = re.fullmatch(r"(\d+)/(\d+)", box.replace(" ", ""))
        row, tentative = identify(kind, text, int(m.group(2)) if m else None)
        out.append({"top": top, "kind": kind, "text": text, "effect": lines[-1] if len(lines) >= 2 else "",
                    "level": int(m.group(1)) if m else None, "max": int(m.group(2)) if m else None,
                    "box": box, "row": row, "tentative": tentative})
    return out


def _stat_points_line(img):
    """(text, glyph top) of the "Stat Points: N" line, or (None, None)."""
    if img is None:
        return None, None
    for text, _s, (y1, _y2) in mono_text.read_block(img, STAT_POINTS_ROI, "large"):
        if text.replace(" ", "").startswith("StatPoints:"):
            return text, y1
    return None, None


def stat_points_top(img):
    """Glyph top (screen y) of the "Stat Points: N" line, or None."""
    return _stat_points_line(img)[1]


def read_split(img):
    """({"Str": n, ...} or None, unspent points or None, [failed]) from a
    frame scrolled to the top of the Upgrades list."""
    text, top = _stat_points_line(img)
    if top is None:
        return None, None, ["stat split: 'Stat Points' line not visible"]
    failed = []
    unspent = parse_number(text.replace(" ", "").partition(":")[2])
    if unspent is None:
        failed.append(f"stat points {text!r}")
    split = {}
    for i, (name, key) in enumerate(zip(STATS, STAT_KEYS)):
        y = top + i * STAT_PITCH
        label, _ = mono_text.read_line(img, (170, y + STAT_NAME_DY, 330, y + STAT_NAME_DY + 29), "large")
        value, _ = mono_text.read_line(img, (232, y + STAT_VALUE_DY, 269, y + STAT_VALUE_DY + 29), "large")
        number = parse_number(value)
        if label.replace(" ", "") != name or number is None:
            failed.append(f"stat {name}: {label!r} {value!r}")
            continue
        split[key] = int(number)
    return (split if len(split) == len(STATS) else None), (int(unspent) if unspent is not None else None), failed


def _card_region(img, x, top):
    """The template window plus a 1 px margin for the +/-1 px shift search."""
    x1, y1, x2, y2 = CARD_WINDOW
    return img[top + y1 - 1:top + y2 + 1, x + x1 - 1:x + x2 + 1]


def _card_score(rgb, mask, region):
    """Share of reference-sprite pixels whose largest channel difference is
    at most CARD_PIXEL_TOL, best over shifts of -1..1 px in both axes."""
    h, w = mask.shape
    if region.shape[:2] != (h + 2, w + 2):
        return 0.0
    ys, xs = np.where(mask)
    if not len(ys):
        return 0.0
    ref = rgb[ys, xs].astype(np.int16)
    best = 0.0
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            cand = region[1 + dy:1 + dy + h, 1 + dx:1 + dx + w][ys, xs].astype(np.int16)
            score = float((np.abs(ref - cand).max(axis=1) <= CARD_PIXEL_TOL).mean())
            if score > best:
                best = score
    return best


def _card_present(img, x, top):
    """A real card tile has a bright left frame strip; empty cells are dark.
    Measured over all labelled fixtures: real strip mean V 153.8-232.3,
    empty 4.5-85.8, so CARD_FRAME_VAL 120 sits in the gap."""
    strip = img[top + 15:top + 90, x + 1:x + 5]
    if strip.size == 0:
        return False
    return float(strip.max(axis=2).mean()) >= CARD_FRAME_VAL


def card_level(img, x, top):
    """1 (silver), 2 (gold), 3 (rainbow) or None from a card's left frame;
    None when no tile is present (empty cells used to answer 3 on dark art)."""
    strip = img[top + 15:top + 90, x + 1:x + 5]
    if strip.size == 0:
        return None
    hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(float)
    hue_std, sat, val = float(hsv[:, 0].std()), float(hsv[:, 1].mean()), float(hsv[:, 2].mean())
    if val < CARD_FRAME_VAL:
        return None
    if sat < 60 and val > 170:
        return 1
    # Gold: nearly every saturated pixel in the gold hue band. A share, not
    # the hue spread: a few stray pixels (hue ~109 on 2026-12-21) pushed a
    # gold card's spread to 12.9; the share stays >= 0.98 (rainbow ~0.1).
    vivid = hsv[hsv[:, 1] > 60]
    gold_share = float(((vivid[:, 0] >= 5) & (vivid[:, 0] <= 30)).mean()) if len(vivid) else 0.0
    if gold_share >= 0.9 and sat > 90:
        return 2
    if hue_std > 30 and sat > 80:
        return 3
    return None


# Card templates are cached on first use: a new file in
# images/workflows/archaeology/cards/ needs a bot restart.
_CARD_TEMPLATES = None


def _card_templates():
    """{name: (BGR rgb, bool mask)} loaded from CARD_TPL_DIR, cached."""
    global _CARD_TEMPLATES
    if _CARD_TEMPLATES is None:
        folder = Path(BASE_DIR) / "images" / CARD_TPL_DIR
        out = {}
        for path in sorted(folder.glob(f"{CARD_TPL_PREFIX}*.png")):
            img = read_image(str(path), cv2.IMREAD_UNCHANGED)
            if img is None or img.ndim != 3 or img.shape[2] != 4:
                continue
            mask = img[:, :, 3] > 0
            if mask.any():
                out[path.stem[len(CARD_TPL_PREFIX):]] = (img[:, :, :3].copy(), mask)
        _CARD_TEMPLATES = out
    return _CARD_TEMPLATES


def _cards_present(img, y, first_col=0):
    """How many cells of the card row at y hold a card, from first_col on."""
    return sum(1 for c in range(first_col, CARD_COLS)
               if _card_present(img, CARD_X0 + round(c * CARD_DX_NUM / CARD_DX_DEN), y))


def next_section_top(img, below):
    """Top of the first section title bar under row `below`, or None.

    The Cards page lists its sections one under the other, and "Fish" comes
    after Archaeology. Cards are found by their frame alone, so once the 18th
    card had filled the second row (2026-12-29 17:28) the Fish cards were
    taken for a third Archaeology row behind an empty cell and every read
    failed with "card 19: looks empty, but 2 card(s) follow it". A title
    bar is a block of one flat colour from the left edge; its right end,
    beyond the title text, is all fill."""
    x1, x2 = SECTION_BAR_X
    strip = img[max(0, below):VIEW_BOTTOM, x1:x2].astype(int)
    if strip.size == 0:
        return None
    flat = (abs(strip - SECTION_BAR_BGR).max(axis=2) <= SECTION_BAR_TOL).all(axis=1)
    run = 0
    for i, hit in enumerate(flat):
        run = run + 1 if hit else 0
        if run >= SECTION_BAR_MIN_H:
            return max(0, below) + i - run + 1
    return None


def read_cards(img, need_end=False):
    """({card: level}, [failed]) from a Cards page frame showing the whole
    Archaeology section, or (None, [reason]).

    Cards are identified by their art, not by position. Templates are cached
    on first use, so a new template file needs a bot restart. Templates are one PNG
    per card under images/workflows/archaeology/cards/, cut by
    tools/cut_arch_cards.py: the 58 x 54 window (tile x 8-66, y 10-64, the
    tier numeral included) with alpha marking the sprite's own pixels. A tile
    scores as the share of the template's sprite pixels whose largest channel
    difference from the tile is at most 20, best over shifts of -1..1 px in
    both axes. The templates leave out what gilding changes: the shading behind
    the sprite and every pixel seen in two colours. Before that (2026-12-26)
    Epic II, known only in silver, scored 0.690 the day it was gilded; cut from
    silver alone it now scores 1.000 in gold. On the labelled 4-, 13- and
    15-card rows the right card scores 1.000, any wrong card at most 0.826, and
    the smallest lead is 0.174. The limits come from harder tests: templates cut
    without one kind of row, or from a card's lowest level only, then tried on
    the rest. There the right card scored at least 0.827, a wrong one at most
    0.758, with a lead of at least 0.119; CARD_MIN_SCORE 0.79 and CARD_MIN_LEAD
    0.10 sit in those gaps. The cutting rule was chosen on the same frames.
    The guard against naming by position is the test on
    cards_arch_13_cards.png: rare3 was inserted into the middle of that row
    later. A tile without a template, below the score or too
    close to another card is reported in failed, never in the dict.

    Two tiles with the same name are both reported and neither kept. This is
    not tidiness, do not remove it: it is the last guard against a card the
    game adds later, which has no template. With any one of the 15 templates left
    out no card got a wrong name, but Leg II then scores 0.826 as Leg I, and only
    this rule stops it. The same goes for a new card that resembles an old one
    closely enough to pass the limits: only the old card's own tile, scoring as
    the same name, gives it away. That needs the old card on screen: while it is not owned,
    such a new card gets a wrong name without a failure. More tiles than
    templates needs no check of its own: they cannot all have different
    names, so at least one is already reported.

    Geometry (900 x 1600): tiles 73 x 106, nine per row,
    x = 80 + round(col * 667 / 8), rows 125 px apart, the first row 90 px
    below the matched section label's top. An empty cell is not a card: the
    left frame strip's mean V is 153.8-232.3 on real tiles and 4.5-85.8 on
    empty cells across the fixtures, so CARD_FRAME_VAL 120 separates them.
    The first non-card cell ends the section; a card after it in the same row,
    or in the next row while that is in view, is reported, so a tile that looks
    empty does not hide the rest without a failure. A first row that is cut
    off returns (None, ["cards: Archaeology row cut off"]). With need_end, a
    section whose next row is not in view, whether its last row is full or
    not, returns (None, [CARD_END_UNSEEN]) instead of an answer that could be
    short, so the caller scrolls on. Without it that answer is given: only for
    a frame known to show the end of the list, or a labelled one. The title of
    the next section (next_section_top) ends the section as well: rows at or
    under it belong to that section, and with it in view the end is seen.

    The sprite is drawn the same at every level, checked on com1, epic1, dirt3
    and leg1 (gold and rainbow) and epic2 (silver and gold). Not seen: one card
    in silver and in rainbow.
    """
    m = _find(img, CARDS_LABEL_TPL, CARDS_LABEL_ROI, CARDS_LABEL_THRESHOLD)
    if not m["found"]:
        return None, ["cards: Archaeology row not visible"]
    top = m["y"] + CARD_DY
    if top + CARD_H > VIEW_BOTTOM:
        return None, [CARD_ROW_CUT_OFF]
    # the next section's title, when in view: no Archaeology row reaches it,
    # and seeing it is seeing the end of the section
    end = next_section_top(img, top)

    def in_section(row_y):
        return end is None or row_y + CARD_H <= end
    templates = _card_templates()
    ordered = sorted(templates.items())
    cells = []
    row = 0
    while True:
        y = top + row * CARD_ROW_DY
        full = True
        for col in range(CARD_COLS):
            x = CARD_X0 + round(col * CARD_DX_NUM / CARD_DX_DEN)
            if not _card_present(img, x, y):
                full = False
                later = _cards_present(img, y, col + 1)
                if not in_section(y + CARD_ROW_DY):
                    pass
                elif y + CARD_ROW_DY + CARD_H <= VIEW_BOTTOM:
                    later += _cards_present(img, y + CARD_ROW_DY)
                elif need_end:
                    return None, [CARD_END_UNSEEN]
                if later:
                    n = row * CARD_COLS + col + 1
                    cells.append({"n": n, "name": None, "level": None,
                                  "failed": f"card {n}: looks empty, but {later} card(s) "
                                            "follow it in this row or the next and were not read"})
                break
            n = row * CARD_COLS + col + 1
            region = _card_region(img, x, y)
            scores = [(name, _card_score(rgb, mask, region)) for name, (rgb, mask) in ordered]
            scores.sort(key=lambda kv: (-kv[1], kv[0]))
            if not scores:
                cells.append({"n": n, "name": None, "level": None,
                              "failed": f"card {n}: not identified (no card templates)"})
                continue
            name, score = scores[0]
            second = scores[1][1] if len(scores) > 1 else 0.0
            if score < CARD_MIN_SCORE or score - second < CARD_MIN_LEAD:
                msg = f"card {n}: not identified (nearest {name} {score:.2f}"
                if len(scores) > 1:
                    msg += f", then {scores[1][0]} {second:.2f}"
                cells.append({"n": n, "name": None, "level": None, "failed": msg + ")"})
                continue
            level = card_level(img, x, y)
            if level is None:
                cells.append({"n": n, "name": None, "level": None,
                              "failed": f"card {n}: {name} frame colour not recognised"})
                continue
            cells.append({"n": n, "name": name, "level": level, "failed": None})
        if not full:
            break
        next_y = y + CARD_ROW_DY
        if not in_section(next_y):
            break
        if next_y + CARD_H > VIEW_BOTTOM:
            if need_end:
                return None, [CARD_END_UNSEEN]
            break
        row += 1
    counts = {}
    for c in cells:
        if c["name"]:
            counts[c["name"]] = counts.get(c["name"], 0) + 1
    out, failed = {}, []
    for c in cells:
        if c["failed"]:
            failed.append(c["failed"])
        elif counts[c["name"]] > 1:
            others = [str(o["n"]) for o in cells if o["name"] == c["name"] and o is not c]
            failed.append(f"card {c['n']}: duplicate {c['name']} (also card {', '.join(others)})")
        else:
            out[c["name"]] = c["level"]
    return out, failed


def _cap(spec, arch_level):
    """The level at which a row is maxed and hidden, None when not known."""
    if "gem_cap" in spec:
        return None if arch_level is None else min(spec["gem_cap"], int(arch_level) + 4)
    return spec.get("cap")


def engine_upgrades(rows, highest_stage, arch_level=None):
    """({engine row: level}, [rows assumed maxed], [failed]) from the merged
    row readings. A hidden_max row that was not seen counts as its cap once
    the highest stage has unlocked it; other rows not seen are failures. A gem
    row's cap depends on the Archaeology level (_cap), so without the level
    from the stats popup an unseen gem row stays a failure.
    While a row on screen was not identified (its text did not match), any
    unseen row could be that one, so nothing is inferred from absence: the
    unseen hidden_max rows are failures too (review, PR #123)."""
    seen = {r["row"]: r for r in rows if r.get("row") is not None}
    unknown = sum(1 for r in rows if r.get("row") is None)
    out, assumed, failed = {}, [], []
    for spec in ROWS:
        row = spec["row"]
        hidden = spec.get("hidden_max") and _cap(spec, arch_level) is not None
        if row in seen and seen[row].get("level") is not None:
            out[row] = seen[row]["level"]
        elif not hidden:
            failed.append(f"upgrade row {row} not read")
        elif spec.get("hidden_max") and row not in seen and highest_stage is not None \
                and highest_stage >= spec.get("stage", 0) and unknown:
            failed.append(f"upgrade row {row} not seen; not assumed maxed while {unknown} row(s) on "
                          "screen are unidentified")
        elif spec.get("hidden_max") and row not in seen and highest_stage is not None \
                and highest_stage >= spec.get("stage", 0):
            out[row] = _cap(spec, arch_level)
            assumed.append(row)
        elif spec.get("hidden_max") and highest_stage is not None and highest_stage < spec.get("stage", 0):
            out[row] = 0
        else:
            failed.append(f"upgrade row {row} not read")
    return out, assumed, failed


# ---------------------------------------------------------------- the run

def _poll(screen, sleep, pred, timeout_s, step_s=0.2, cancelled=None):
    return poll_frames(screen, pred, timeout_s, step_s=step_s, sleep=sleep,
                       cancelled=cancelled, check_first=True)


def _on_arch(img):
    return bool(_find(img, DIGSITE_TAB_TPL, DIGSITE_TAB_ROI)["found"])


def _signature(img):
    return tuple(p[0] for p in find_panels(img)), stat_points_top(img)


def _settled(screen, sleep, cancelled=None):
    """A frame after the list stopped moving: two frames 0.2 s apart with the
    same panel positions (at most ~2 s)."""
    sleep(SETTLE_S)
    img = screen()
    for _ in range(8):
        sleep(0.2)
        nxt = screen()
        if img is not None and nxt is not None and _signature(img) == _signature(nxt):
            return nxt
        img = nxt
        if cancelled and cancelled():
            break
    return img


def _open_from_menu(screen, tap, sleep, tile_tpl, page_pred, what, cancelled):
    """Main menu button -> tile -> wait for the page. Returns the page frame."""
    img = screen()
    m = _find(img, MAIN_MENU_TPL, MAIN_MENU_ROI)
    if not m["found"]:
        raise ReadError(f"main menu button not found before {what} (score={m['score']:.3f})")
    tap(m["cx"], m["cy"])
    img, ok = _poll(screen, sleep, lambda i: _find(i, tile_tpl, TILE_ROI)["found"], 2.5, cancelled=cancelled)
    if not ok:
        raise ReadError(f"{what} tile not found on the main menu")
    m = _find(img, tile_tpl, TILE_ROI)
    tap(m["cx"], m["cy"])
    img, ok = _poll(screen, sleep, page_pred, 3.0, cancelled=cancelled)
    if not ok:
        raise ReadError(f"{what} page did not open")
    return img


def _upgrades_visible(img):
    return bool(find_panels(img)) or stat_points_top(img) is not None


def _read_popup(screen, tap, sleep, data, log, cancelled):
    if data.get("popup"):
        return                                  # found open on arrival and read then
    img = screen()
    if not _on_arch(img) or popup_open(img):
        raise ReadError("not on the Archaeology page before the stats popup")
    button = _find(img, STATS_BUTTON_TPL, STATS_BUTTON_ROI)
    if not button["found"]:
        data["failed"].append(f"stats popup: button not found (score={button['score']:.3f})")
        return
    bx, by = button["cx"], button["cy"]
    tap(bx, by)
    img, ok = _poll(screen, sleep, popup_open, 2.0, cancelled=cancelled)
    if not ok:
        data["failed"].append("stats popup did not open")
        if not _on_arch(img) or popup_open(img):
            raise ReadError("unexpected screen after the stats popup button")
        return
    _take_popup(screen, tap, sleep, data, log, cancelled, (bx, by))


def close_popup(screen, tap, sleep, log, cancelled=None):
    """Close a stats popup that was open on arrival (arch_apply: the stat
    panels and the buy boxes are not to be trusted under it)."""
    log("[ARCH] the stats popup was already open: closed")
    tap(*STATS_BUTTON_XY)
    _img, ok = _poll(screen, sleep, lambda i: _on_arch(i) and not popup_open(i), 2.0, cancelled=cancelled)
    if not ok:
        raise ReadError("the stats popup was open and did not close with a tap on its button")


def _take_popup(screen, tap, sleep, data, log, cancelled, button):
    """Read the open stats popup and close it with its own icon at `button`."""
    bx, by = button
    sleep(0.3)                                  # let the popup finish drawing
    img = screen()
    if not popup_open(img):
        raise ReadError("stats popup vanished before it was read")
    _keep(data, "popup", img)
    values, texts, failed = read_popup(img)
    data["popup"], data["popup_text"] = values, texts
    data["failed"] += failed
    log(f"[ARCH] stats popup: {len(values)} of {len(POPUP_KEYS)} values read")
    tap(bx, by)                                 # the same icon closes it (assumed; checked below)
    img, ok = _poll(screen, sleep, lambda i: _on_arch(i) and not popup_open(i), 2.0, cancelled=cancelled)
    if not ok:
        raise ReadError("stats popup did not close with a second tap on its button")


def _scroll_to_top(screen, swipe, sleep, cancelled):
    img = screen()
    for attempt in range(MAX_TOP_SCROLLS + 1):
        if not _on_arch(img) or popup_open(img):
            raise ReadError("left the Archaeology Upgrades list while scrolling up")
        top = stat_points_top(img)
        if top is not None and STAT_POINTS_TOP[0] <= top <= STAT_POINTS_TOP[1]:
            return img
        if attempt == MAX_TOP_SCROLLS:
            break
        if cancelled and cancelled():
            raise ReadError("cancelled")
        swipe("down", LIST_SCROLL_AREA, TOP_DISTANCE, SCROLL_MS)
        img = _settled(screen, sleep, cancelled)
    raise ReadError(f"top of the Upgrades list not reached after {MAX_TOP_SCROLLS} scrolls")


def _merge(rows, found, data):
    for r in found:
        if any("?" in (r.get(k) or "") for k in ("text", "effect", "box")):
            data["_unknown_glyph"] = True   # before the filtering below (review, PR #124)
        if "locked_stage" in r:
            if r.get("locked_stage") is not None and r["locked_stage"] not in data["locked_stages"]:
                data["locked_stages"].append(r["locked_stage"])
            continue
        if r.get("missed"):
            # a gap placeholder has no kind, text or box: key it by position so
            # two missed panels are both kept, and so this cannot KeyError the
            # whole read (it did, live, at 2026-12-26 23:41:03)
            rows[("missed", r["top"])] = r
            continue
        key = (r["kind"], r["text"].replace(" ", ""))
        if key in rows:
            old = rows[key]
            if (old["level"], old["max"]) != (r["level"], r["max"]):
                data["failed"].append(f"row {r['text']!r} read {old['box']!r} and {r['box']!r}")
            continue
        rows[key] = r


def _read_list(screen, swipe, sleep, data, log, cancelled):
    img = _scroll_to_top(screen, swipe, sleep, cancelled)
    _keep(data, "list_top", img)
    split, unspent, failed = read_split(img)
    data["split"], data["stat_points_unspent"] = split, unspent
    data["failed"] += failed
    rows = {}
    _merge(rows, read_rows(img), data)
    balances, bfailed = {}, {}
    _merge_header(balances, bfailed, read_header(img))
    sig = _signature(img)
    scrolls = 0
    while True:
        if data["locked_stages"]:
            break                       # rows unlock in list order: nothing unlocked below a locked row
        if scrolls >= MAX_LIST_SCROLLS:
            data["failed"].append(f"upgrade list: end not reached after {scrolls} scrolls")
            break
        if cancelled and cancelled():
            raise ReadError("cancelled")
        swipe("up", LIST_SCROLL_AREA, SCROLL_DISTANCE, SCROLL_MS)
        scrolls += 1
        img = _settled(screen, sleep, cancelled)
        _keep(data, f"list_{scrolls:02d}", img)
        if not _on_arch(img) or popup_open(img):
            raise ReadError("left the Archaeology Upgrades list while scrolling down")
        _merge(rows, read_rows(img), data)
        _merge_header(balances, bfailed, read_header(img))
        new = _signature(img)
        if new == sig:
            if scrolls == 1:            # the top is never the end: the drag did not scroll
                data["failed"].append("upgrade list did not scroll")
            break                       # the list did not move: the end
        sig = new
    data["fragments"] = balances
    data["failed"] += [bfailed[name] for row in HEADER_NAMES for name in row if name in bfailed]
    data["rows"] = [{k: v for k, v in r.items() if k != "top"} for r in rows.values()]
    log(f"[ARCH] upgrade list: {len(rows)} row(s) read in {scrolls} scroll(s), locked stages {data['locked_stages']}")
    _rewind_list(screen, swipe, sleep, data, log, cancelled)


def _rewind_list(screen, swipe, sleep, data, log, cancelled):
    """Leave the Upgrades list at the top (owner 2026-12-27: "it always ends
    up too low").

    The row scan stops where the list stops moving, which is the bottom, and
    **the list keeps its scroll position between visits**. So whoever opens
    the tab next finds it parked there: `arch_apply` looking for a row to
    buy, an agent job, or the owner. `_open_upgrades` already has to cope
    with the worst version of this - an over-scrolled list shows no rows at
    all, the tab drawn and empty - by scrolling to the top and looking again.
    Rewinding here prevents that one visit earlier, at the cost of the swipes
    this read was going to spend anyway on its own next run.

    Never fatal. The read is complete by the time this runs, so a rewind that
    does not get there is recorded in `failed` and not raised: parking the
    list badly must not throw away a good read of every row.
    """
    if cancelled and cancelled():
        return                          # torn down anyway; do not swipe on the way out
    try:
        _scroll_to_top(screen, swipe, sleep, cancelled)
    except ReadError as exc:
        data["failed"].append(f"upgrade list not left at the top: {exc}")
        log(f"[ARCH] upgrade list: could not rewind to the top ({exc})")


def _read_cards(screen, tap, swipe, sleep, data, log, cancelled):
    img = _open_from_menu(screen, tap, sleep, CARDS_TILE_TPL,
                          lambda i: _find(i, CARD_ODDS_TPL, CARD_ODDS_ROI)["found"], "Cards", cancelled)
    img = _settled(screen, sleep, cancelled) if img is None else img
    _keep(data, "cards_00", img)
    # Scroll until the row after the last card is in view. Archaeology is the
    # last section, so the list can end before that: then drags move nothing.
    cards, failed = read_cards(img, need_end=True)
    scrolls = still = 0
    short = None                         # the last frame with a section whose end was not in view
    while True:
        if failed == [CARD_END_UNSEEN]:
            # read_cards gives this answer only after it found the label in this
            # image, so y is a real position here, never the 0 of "not found".
            y = _find(img, CARDS_LABEL_TPL, CARDS_LABEL_ROI, CARDS_LABEL_THRESHOLD)["y"]
            still = still + 1 if short is not None and abs(y - short[1]) <= 2 else 0
            short = (img, y)
            if still >= CARD_END_STILL_DRAGS:
                break
        if cards is not None or scrolls >= MAX_CARD_SCROLLS:
            break
        if cancelled and cancelled():
            raise ReadError("cancelled")
        swipe("up", CARDS_SCROLL_AREA, SCROLL_DISTANCE, SCROLL_MS)
        scrolls += 1
        sleep(SETTLE_S)
        img = screen()
        _keep(data, f"cards_{scrolls:02d}", img)
        if not _find(img, CARD_ODDS_TPL, CARD_ODDS_ROI)["found"]:
            raise ReadError("left the Cards page while scrolling")
        cards, failed = read_cards(img, need_end=True)
    if cards is None and short is not None:
        cards, failed = read_cards(short[0])
        if still < CARD_END_STILL_DRAGS:
            failed = failed + [CARD_END_UNSEEN]
    data["cards"] = cards
    data["card_failed"] += failed
    log(f"[ARCH] cards: {cards} after {scrolls} scroll(s)")


def read_all(screen, tap, swipe, sleep, log, cancelled=None, now=None, out_dir=None, cards=True):
    """Read the Archaeology screens and the Archaeology cards and save them.
    `swipe(direction, area, distance, duration_ms)` drags as core/scroll.
    Returns {"ok", "path", "data", "error", "ended_on"}: "ok" when the file
    was saved (data["complete"] tells whether every part read). Starts and
    ends on the mine; never taps on a screen it does not know. When anything
    failed or a glyph read as "?", the frames that were read are saved too
    (data["frames_dir"], see save_frames)."""
    when = now if now is not None else time.time()
    data = {"version": 1, "read_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(when)), "ts": when,
            "cards_named_by_art": True, "complete": False, "failed": [], "popup": {}, "popup_text": {}, "split": None,
            "stat_points_unspent": None, "rows": [], "locked_stages": [], "fragments": {}, "cards": None,
            "card_failed": [], "cards_read_at": None,
            "frames_dir": None, "_frames": [], "_unknown_glyph": False}
    result = {"ok": False, "path": None, "data": data, "error": None, "ended_on": None}
    page = ui_nav.where(screen())
    if page != "mine":
        page = ui_nav.back_to_mine(screen, tap, sleep, log)
        if page != "mine":
            result["error"] = f"not on the mine ({page})"
            return result
    try:
        img = _open_from_menu(screen, tap, sleep, ARCH_TILE_TPL, _on_arch, "Archaeology", cancelled)
        if popup_open(img):
            # The game keeps the stats popup open between visits, and while it
            # is open the page shows no tab body and the Upgrades tab does not
            # answer. Found so on 2026-12-30 14:58 (opened by hand, presumably):
            # every read from then on ended with "left the Archaeology Upgrades
            # list while scrolling up" before it had read anything. The popup
            # is what the read came for, so take it now and close it.
            log("[ARCH] the stats popup was already open: read first, then closed")
            _take_popup(screen, tap, sleep, data, log, cancelled, STATS_BUTTON_XY)
        img, ok = _poll(screen, sleep, lambda i: _on_arch(i) and _upgrades_visible(i), 1.5, cancelled=cancelled)
        if not ok:
            tab = _find(img, UPGRADES_TAB_TPL, UPGRADES_TAB_ROI)
            if not (_on_arch(img) and tab["found"]):
                raise ReadError("Archaeology Upgrades tab not found")
            tap(tab["cx"], tab["cy"])
            img, ok = _poll(screen, sleep, lambda i: _on_arch(i) and _upgrades_visible(i), 2.0, cancelled=cancelled)
        if not ok:
            # The list keeps its scroll position between visits, and an
            # over-scrolled list shows no rows at all - the tab is drawn, the
            # body is empty, and `_upgrades_visible` is correctly false. The
            # page is then perfectly healthy and the only thing wrong is
            # where it is parked, so scroll to the top and look again before
            # giving up. Until this, `_scroll_to_top` ran only AFTER the
            # check, so the one state the bot could not recover from was the
            # one it had caused itself: a `scroll_capture` agent job ends at
            # the bottom of the list, and five consecutive arch_apply runs failed
            # on 2026-12-26 from 18:47 with "Upgrades list did not show"
            # while a capture of the same screen showed the page open and
            # fine. Scrolling is cheap and idempotent; the failure it
            # replaces cost 40 minutes earlier the same day.
            _scroll_to_top(screen, swipe, sleep, cancelled)
            img, ok = _poll(screen, sleep, lambda i: _on_arch(i) and _upgrades_visible(i),
                            2.0, cancelled=cancelled)
            if not ok:
                raise ReadError("Archaeology Upgrades list did not show, even at the top")
        _read_popup(screen, tap, sleep, data, log, cancelled)
        _read_list(screen, swipe, sleep, data, log, cancelled)
    except Exception as exc:
        result["error"] = str(exc) if isinstance(exc, ReadError) else f"{type(exc).__name__}: {exc}"
        data["failed"].append(f"aborted: {result['error']}")
    try:
        # The cards are a second page reached from the mine, so they are read
        # whatever became of the stats, and a card that does not read never
        # costs the stats (owner 2026-12-30): see _settle_cards.
        if cards:
            if cancelled and cancelled():
                raise ReadError("cancelled")    # recorded: cards not read are never "freshly read"
            if result["error"] and ui_nav.back_to_mine(screen, tap, sleep, log) != "mine":
                raise ReadError("not back on the mine before the Cards page")
            _read_cards(screen, tap, swipe, sleep, data, log, cancelled)
    except Exception as exc:
        data["card_failed"].append("aborted: " + (str(exc) if isinstance(exc, ReadError)
                                                  else f"{type(exc).__name__}: {exc}"))
    finally:
        try:
            page = ui_nav.where(screen())
            if page != "mine":
                page = ui_nav.back_to_mine(screen, tap, sleep, log)
        except Exception as exc:
            page = f"unknown ({type(exc).__name__}: {exc})"
        result["ended_on"] = page
        if page != "mine":
            log(f"[ARCH] did not get back to the mine (ended on {page})")
    # Stats first: earlier cards stand in only for a read that has stats. A
    # read with none is not worth keeping for its cards (review, PR #294: with
    # both pages failed, carried-over cards made an empty read look usable and
    # it replaced a good latest.json).
    has_stats = bool(data["popup"] or data["rows"] or data["split"])
    if cards and has_stats:
        _settle_cards(data, _last_read(out_dir), log)
    else:
        data["failed"] += data["card_failed"]
        data["card_failed"] = []
    finish(data)
    frames, dropped_unknown = data.pop("_frames", []), data.pop("_unknown_glyph", False)
    if dropped_unknown or needs_frames(data):
        try:
            data["frames_dir"] = str(save_frames(frames, data, now=when, out_dir=out_dir))
            log(f"[ARCH] frames of this read saved for the glyph set: {data['frames_dir']}")
        except Exception as exc:        # a diagnostic must never cost the read
            log(f"[ARCH] could not save the frames: {type(exc).__name__}: {exc}")
    if has_stats or data["cards"]:
        result["path"] = str(save(data, now=when, out_dir=out_dir))
    # ok means the stats were read. Cards alone are kept in their timestamped
    # file, but the read failed and latest.json stays (see _usable).
    result["ok"] = has_stats
    if not has_stats and result["error"] is None:
        result["error"] = "nothing read"
    return result


def _last_read(out_dir=None):
    path = (Path(out_dir) if out_dir else OUT_DIR) / "latest.json"
    try:
        with open(path) as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _cards_are_whole(read) -> bool:
    """May this earlier read's cards stand in for a missed one? Only a clean
    card read, or one completed from a clean one, has `cards_read_at`. Reads
    from before that key (2026-12-30) say it in `failed`."""
    if not read or not read.get("cards") or not read.get("cards_named_by_art"):
        return False
    if "cards_read_at" in read:
        return bool(read["cards_read_at"])
    return not any(str(f).startswith(("card ", "cards:", "aborted")) for f in read.get("failed") or [])


def _settle_cards(data, previous, log=lambda m: None):
    """Decide which card levels this read stands on (owner 2026-12-30: "the
    read of basic stats should still update even when reading cards errors.
    Use last good for cards").

    A clean card read stands as it is and stamps `cards_read_at`. Otherwise
    the cards of the last read are kept, each replaced by this read's level
    where this read named the card - a name is only given with a clear lead
    and never twice, so those are safe - and `cards_read_at` stays at the time
    of the read the rest came from. What did not read is listed in
    `card_failed`, which the dashboard shows, and no longer in `failed`: the
    stats are complete without it and the optimizer runs on them.

    What this costs: a card the game adds is in no earlier read, so it is left
    out until its template is cut, and a search in that time understates the
    build (the 16th card halved the depth tail on 2026-12-28). `card_failed`
    is the only sign of that. With no earlier cards at all the failures go to
    `failed` as before: there is nothing to stand on. An earlier read whose
    own cards were incomplete counts as none."""
    failed = data.get("card_failed") or []
    if not failed:
        data["cards_read_at"] = data.get("read_at")
        return
    if not _cards_are_whole(previous):
        data["failed"] += failed
        data["card_failed"] = []
        return
    kept = dict(previous["cards"])
    kept.update(data.get("cards") or {})
    data["cards"] = kept
    data["cards_read_at"] = previous.get("cards_read_at") or previous.get("read_at")
    log(f"[ARCH] cards: {len(failed)} thing(s) not read, levels of {data['cards_read_at']} kept for the rest")


def finish(data):
    """Derived fields: arch_level, highest_stage, engine_upgrades, complete."""
    popup = data.get("popup") or {}
    level, stage = popup.get("arch_level"), popup.get("highest_stage")
    data["arch_level"] = int(level) if level is not None else None
    data["highest_stage"] = int(stage) if stage is not None else None
    unidentified = [r for r in data.get("rows", []) if r.get("row") is None]
    for r in unidentified:
        # a missed panel carries its own message and has no kind or box
        data["failed"].append(r.get("failed")
                              or f"unidentified row {r['kind']} {r['text']!r} {r['box']!r}")
    if data.get("rows"):
        engine, assumed, failed = engine_upgrades(data["rows"], data["highest_stage"], data["arch_level"])
        data["engine_upgrades"] = {str(k): v for k, v in sorted(engine.items())}
        data["assumed_max"] = assumed
        data["failed"] += failed
    else:
        data["engine_upgrades"], data["assumed_max"] = {}, []
    data["tentative_rows"] = sorted(r["row"] for r in data.get("rows", []) if r.get("tentative"))
    data["complete"] = not data["failed"]
    return data


def _keep(data, name, img):
    """Remember a frame that was read, for save_frames (only the frames read,
    not every poll: a run keeps about ten)."""
    if img is not None and "_frames" in data:
        data["_frames"].append((name, img.copy()))


def needs_frames(data):
    """True when something did not read: a failure, or an unknown glyph ("?")
    in any text kept, even in a row that was still identified (read_all also
    counts texts _merge dropped: unreadable locked rows, repeated rows)."""
    if data.get("failed") or data.get("card_failed"):
        return True
    texts = list((data.get("popup_text") or {}).values())
    for r in data.get("rows") or []:
        texts += [r.get("text") or "", r.get("effect") or "", r.get("box") or ""]
    return any("?" in t for t in texts)


def save_frames(frames, data, now=None, out_dir=None) -> Path:
    """Save the frames of a read that did not read cleanly to
    <out>/frames/<time>/ (PNG, named by step, plus read.json with what was
    read and what failed), and keep only the newest FRAMES_KEEP sets. Cut new
    glyphs from them with tools/cut_arch_glyphs.py --frame (docs/ARCHAEOLOGY.md)."""
    root = (Path(out_dir) if out_dir else OUT_DIR) / "frames"
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now if now is not None else time.time()))
    folder = root / stamp
    folder.mkdir(parents=True, exist_ok=True)
    try:
        seen, panels = {}, {}
        for name, img in frames:
            seen[name] = seen.get(name, 0) + 1
            file = f"{name}_{seen[name]}" if seen[name] > 1 else name
            if not cv2.imwrite(str(folder / f"{file}.png"), img):
                raise OSError(f"could not write {folder / file}.png")   # before older sets are pruned
            # panel tops per frame: the --panel argument of tools/cut_arch_glyphs.py
            panels[file] = [{"top": int(t), "locked": bool(lk), "kind": None if lk else _card_kind(img, t)}
                            for t, _b, lk in find_panels(img)]
        atomic_write_json(folder / "read.json", {
            "read_at": data.get("read_at"), "failed": data.get("failed", []), "rows": data.get("rows", []),
            "popup_text": data.get("popup_text", {}), "locked_stages": data.get("locked_stages", []),
            "panels": panels})
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)   # a partial set must not push a whole one out
        raise
    sets = sorted(p for p in root.iterdir() if p.is_dir())
    for old in sets[:-FRAMES_KEEP]:
        shutil.rmtree(old, ignore_errors=True)
    return folder


def _usable(data) -> bool:
    """True when a read carries stats. An aborted read carries none: no rows,
    no popup, no balances. Cards alone do not count since the Cards page is
    read after a stats abort too (2026-12-30): a read of only cards must not
    replace the stats of the last good one."""
    return any((data or {}).get(key) for key in ("rows", "popup", "fragments", "split"))


def save(data, now=None, out_dir=None) -> Path:
    """Write the timestamped copy always; advance `latest.json` only when the
    read carries something.

    An aborted read used to replace a good `latest.json` with nulls, so every
    consumer - `arch_apply`, `tools/arch_plan.py`, the optimizer's
    `--from-game` - got nothing until the next good read. That happened live on
    2026-12-26 23:41:03: a `KeyError` ended the read and wiped a `latest.json`
    that had held a complete row list. The timestamped file is still written
    either way, so nothing is lost for diagnosis.
    """
    out = Path(out_dir) if out_dir else OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now if now is not None else time.time()))
    path = out / f"arch_{stamp}.json"
    atomic_write_json(path, data)
    latest = out / "latest.json"
    if _usable(data) or not latest.is_file():
        atomic_write_json(latest, data)
    return path


def latest_path():
    path = OUT_DIR / "latest.json"
    return path if path.is_file() else None
