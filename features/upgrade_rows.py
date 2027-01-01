"""Upgrade row levels on the Upgrades page (owner 2026-12-14: World 2 upgrade
data for the Dwarf pet quest, "Buy a World 2+ Base Upgrade", recorded after
every Craft + Buy cycle alongside the level and the floor).

Pure frame parsing plus a small icon library; the workflow step
(`read_upgrade_rows`, features/workflows.py) scrolls the list and merges the
frames.

- A row is found by the red frame on its right edge (x 820-832, at least
  `ROW_MIN_H` tall). A greyed (locked) row has no red frame and is skipped.
- Its level box ("14/97") sits above the row's top edge and is drawn only from
  level 1: a pure black outline 40-49 px above the top marks it. No outline
  means level 0; an outline whose digits do not read means unread (None).
- The row is named by its identity crop: its icon (x 74-140) beside the icon
  of its bar cost (x 158-208); two rows share the "P.Dmg Per Statue Owned"
  icon but not the bar (2026-12-14). The library in `ICON_DIR` (tracked,
  `<name>.png`, World 2 rows named `w2_*`) and, for crops not in it yet,
  crops learned at run time in `TEMP_DIR/upgrade_rows/` (`row_<n>.png`) so
  that a later commit can name them.
- Its two cost lines (owner 2026-12-15, Dwarf quest data: runs end with gold
  unspent while the World 2 rows sit well below their cap, so the costs say
  whether bars or gold stop the buying): the bar cost "have/need" beside the
  bar icon and the gold cost "have/need" right of the coin, both at dy 60-83
  of the row, read by core.digit_reader.read_cost_text (the cost font; the
  bar line is dimmed when the row is unaffordable). A side that does not read
  is None, never 0; a maxed row is hidden by the game and so has no cost.
- The list (2026-12-14 frames): "All Worlds Upgrade" (the pickaxe), "World 1
  Upgrades" (collapsed to "All World 1 Upgrades Maxed!" once bought out),
  "World 2 Upgrades" with the unlocked rows, the World 2 rows still locked at
  the run's level ("Unlock At Level 155" ... 200, greyed, not read), then
  World 3. Maxed rows are hidden. The scan starts at the top, finds the
  "World 2 Upgrades" heading (`HEADING_TPL`) and reads downwards until a
  frame shows no unlocked row.
"""

import json
import time
import re
from pathlib import Path

import cv2
import numpy as np

import config.settings as s

ROW_X = (820, 832)          # the red frame on the row's right edge
ROW_MIN_H = 85              # a full row is ~97 px; a clipped one is skipped
ROW_SCAN = (150, 1390)      # below the HUD, above the Buy All bar
HEADER_BOTTOM = 162         # the page header hides a level box above this y
ICON_BOX = (74, 140, 12, 82)  # x1, x2, dy1, dy2 from the row top: the row icon
BAR_BOX = (158, 208)          # x1, x2 of the bar-cost icon (same dy)
LEVEL_X = (690, 815)
COST_BAR_X = (210, 397)       # the bar cost line "3.04e6/101e3" right of the bar icon
COST_GOLD_X = (450, 672)      # the gold cost line "1.33e9/350e6" right of the coin; "667.3e18/661.7e15" ends at 651
COST_LIT = 190                # a met cost line is white (255), a short one grey (128); 2026-12-28 frames
# The coin covers what the bar line has past 16 characters, which is the last
# digit of the need's exponent: "4.722e12/7.382e12" shows as "4.722e12/7.382e1".
# The game's exponents are multiples of 3, so "e1" and "e2" are never whole.
CUT_EXPONENTS = {"e1": (12, 15, 18), "e2": (21, 24, 27)}
COST_Y = (56, 90)             # from the row top: both cost lines sit at dy 60-83
ICON_MATCH = 0.8            # icon_score: same row >= 0.88, different rows <= 0.58 (102 rows, 2026-12-28)
ICON_SPLIT = 66             # crop x: the row icon left of it, the bar icon right of it
BAR_PART = (71, 31)         # crop x, y where the bar icon's part starts: right of the frame, below the title
ICON_DIR = Path(__file__).resolve().parent.parent / "images" / "workflows" / "menu" / "this_prestige" / "upgrades" / "rows"
LOG_NAME = "upgrade_rows.jsonl"
HEADING_TPL = ICON_DIR.parent / "world2_heading_tpl.png"   # "World 2 Upgrades" (pink text)
HEADING_X = (280, 620)
HEADING_MATCH = 0.8                     # with the pink text check below (heading_is_pink)
# 2026-12-14 21:29: a floor banner dimmed the page and the World 2 heading
# scored 0.879 (< the old 0.9), while the grey World 1 heading scores 0.851
# early in a run; the text colour tells them apart: World 2 pink (hue ~175,
# saturation ~130, dimmed or not), World 1 grey (saturation ~46), World 3
# green (hue ~62).
HEADING_MIN_SAT = 90
# Caps of the World 2 rows (saturn log 2026-12-14/15, temp/upgrade_rows.jsonl):
# a row bought from 0 to its cap in one Buy All pass is hidden before its
# level box ("n/cap", drawn from level 1) was ever read, so the run has no
# read cap for it (Pickaxe Super Crit, Golden Vein Chance and Pickaxe Ultra
# Crit at 21:52-21:59 on 2026-12-14 counted 0). The cap reader also takes an
# 8 for a 0: "16/10" Bomb Ultra Crit and "13/10" Lootbug Loot Multi are 18.
# The 13-caps never showed a level above 12; the wiki's 16 for Golden Vein
# Chance and Bar Output (read 2026-12-10) is not what this game shows.
# Increase Upgrade Caps raises caps; a higher read cap wins over this table.
PICKAXE_ROW = "all_upgrade_pickaxe"   # the All Worlds row (see pickaxe_row_top)
KNOWN_CAPS = {
    "w2_bomb_damage": 47, "w2_pdmg_per_statue": 97, "w2_exp_gain": 97,
    "w2_pdmg_per_statue_2": 97, "w2_golden_vein_chance": 13,
    "w2_pickaxe_ultra_crit": 13, "w2_omega_crit": 13, "w2_bar_output": 13,
    "w2_pickaxe_super_crit": 18, "w2_bomb_ultra_crit": 18,
    "w2_lootbug_loot_multi": 18,
    "w2_triple_contract": 20, "w2_fuel_save_chance": 50,   # read in game 2026-12-16
    "w2_rainbow_vein_chance": 30,   # wiki Upgrades (read 2026-12-17; live 4/30 at level 196)
    "w2_rainbow_floor_multi": 40,   # live 4/40 at level 200 (2026-12-18 21:28 scan)
    PICKAXE_ROW: 171,       # "92/171" on the 2026-12-20 list-top frame
    "w3_pickaxe_damage": 50,        # wiki Upgrades (read 2026-12-20); level 0 shows no box
    "w3_galactic_rainbow_chance": 50,   # "19/50" in game 2026-12-28
    "w3_pick_bomb_damage": 50,          # "19/50" in game 2026-12-29
    "w3_base_game_speed": 50,           # "37/50" in game 2027-01-02
}


def find_rows(img):
    """Top y of every full unlocked row in the frame, top to bottom."""
    if img is None or img.ndim != 3:
        return []
    col = img[:, ROW_X[0]:ROW_X[1]].astype(np.int16)
    b, g, r = col[..., 0], col[..., 1], col[..., 2]
    # World 1/2 rows have a red frame (BGR ~69,47,133), World 3 rows a green
    # one (~23,102,17; 2026-12-20 frame). A locked World 3 row is darker
    # green (~12,51,9) and has no Buy, so it is not a row here.
    framed = ((r > 120) & (g < 80) & (b < 80)) | ((g > 85) & (r < 60) & (b < 60))
    red = framed.mean(axis=1) > 0.5
    tops, start = [], None
    for y in range(ROW_SCAN[0], min(ROW_SCAN[1], img.shape[0])):
        if red[y] and start is None:
            start = y
        elif not red[y] and start is not None:
            # a top edge right under the page header is the header's edge, not
            # the row's: its crop is shifted and its box hidden (2026-12-14
            # live scan, top 163); the next frame reads that row whole
            if y - start >= ROW_MIN_H and start - 50 >= 0 and start > HEADER_BOTTOM + 3:
                tops.append(start)
            start = None
    return tops


def has_level_box(img, top):
    """The level box's pure black outline 40-49 px above the row top, or a
    World 3 box's green outline 34-40 px above it (2026-12-20: "6/50" over
    the green Pickaxe Damage row read as level 0, so six real buys looked
    unconfirmed)."""
    x1, x2 = LEVEL_X[0] + 10, LEVEL_X[1] - 10
    if any(float((img[top - dy, x1:x2].max(axis=1) < 10).mean()) > 0.9
           for dy in range(40, 50) if top - dy >= 0):
        return True
    for dy in range(34, 41):
        if top - dy < 0:
            continue
        line = img[top - dy, x1:x2].astype(np.int16)
        b, g, r = line[:, 0], line[:, 1], line[:, 2]
        if float(((g > 85) & (g > r + 50) & (g > b + 50)).mean()) > 0.9:
            return True
    return False


def level_at(img, top):
    """The row's level: 0 without a level box, None when the box is unreadable
    or hidden under the page header (review P3: a hidden box is not level 0;
    the frames above read the row again)."""
    return level_cap_at(img, top)[0]


def level_cap_at(img, top):
    """(level, cap) from the row's "level/cap" box; cap None when there is no
    box (level 0) or it did not read."""
    if not has_level_box(img, top):
        return (None if top - 50 < HEADER_BOTTOM else 0), None
    from core.digit_reader import read_cost_text, read_text
    # The cost font first: at these 8-9 px widths the hud templates read an
    # "8" as a "0" ("48/50" read 40, and the caps 18 read 10, 2026-12-15), and
    # the cost reader is the one built for that confusion (one template per
    # glyph height, brightness normalised, a pixel of shift allowed). It reads
    # the box border as a leading point, and on many rows it reads nothing at
    # all, so the hud reader stays as the fallback.
    for min_score in LEVEL_COST_SCORES:
        for dy in LEVEL_DY:
            found = _level_text(read_cost_text(img, box_at(top, dy), min_score))
            if found:
                return found
    for min_score in (0.8, 0.6):
        for dy in LEVEL_DY:
            found = _level_text(read_text(img, box_at(top, dy), "hud", min_score=min_score))
            if found:
                return found
    return None, None


LEVEL_DY = (41, 38, 44, 35, 47)   # the box sits this far above the row top
# The cost font's own 0.85 leaves the odd box unread ("48/50" on one frame of
# the 2026-12-28 scan, where the border reads as a glyph); 0.80 reads it, and
# is what features/star_levels.py uses on the same font.
LEVEL_COST_SCORES = (0.85, 0.80)


def box_at(top, dy):
    """The ROI of the row's level box, dy above the row top."""
    return (LEVEL_X[0], top - dy, LEVEL_X[1], top - dy + 32)


def _level_text(text):
    """(level, cap) of a box text such as "48/50" or the cost font's ".48/50"
    (the box border reads as a point or a slash of its own, at either end), or
    None. A level above its cap is a misread, not a row."""
    m = re.fullmatch(r"[./]?(\d{1,3})/(\d{1,4})[./]?", text or "")
    if not m or not int(m[2]):
        return None
    return (int(m[1]), int(m[2])) if int(m[1]) <= int(m[2]) else None


def icon_crop(img, top):
    """The row's identity: its icon beside its bar-cost icon."""
    x1, x2, dy1, dy2 = ICON_BOX
    return np.hstack([img[top + dy1:top + dy2, x1:x2], img[top + dy1:top + dy2, BAR_BOX[0]:BAR_BOX[1]]]).copy()


def icon_score(icon, crop):
    """How well two row crops (icon_crop) show the same row: the worse of the
    row icon's and the bar icon's match. The crop also holds the first letters
    of the centred row title, which move when its text changes: on 2026-12-28
    they took Galactic Rainbow Chance from 1.0 at level 19 to 0.79-0.83 from
    level 21, and its row was missed. They are left out here."""
    if icon is None or crop is None or icon.shape != crop.shape:
        return 0.0
    x, y = BAR_PART

    def match(a, b):
        big = cv2.copyMakeBorder(a, 4, 4, 4, 4, cv2.BORDER_REPLICATE)
        return float(cv2.matchTemplate(big, b, cv2.TM_CCOEFF_NORMED).max())
    return min(match(icon[:, :ICON_SPLIT], crop[:, :ICON_SPLIT]), match(icon[y:, x:], crop[y:, x:]))


def cost_roi(side, top):
    """The box of a row's cost line, side "bar" (the resource cost) or "gold".
    The bar icon ends at x 208 and the coin starts at x 400 with the gold text
    at 455, so the two lines never reach into each other (2026-12-15 frames)."""
    x1, x2 = COST_BAR_X if side == "bar" else COST_GOLD_X
    return (x1, top + COST_Y[0], x2, top + COST_Y[1])


def _cost_amount(text, side):
    """One side ("have" or "need") of a "have/need" cost line as a float, or
    None when the line did not read or that side is not a number."""
    from core.digit_reader import parse_amount
    if not text or text.count("/") != 1:
        return None
    have, need = text.split("/")
    return parse_amount(have if side == "have" else need)


def _bar_need(img, top, text):
    """The need of the bar cost line `text`. When the coin hides the last digit
    of its exponent, the line's colour decides: grey = short, so the smallest
    amount above the have; white = met, so the largest one within it. None when
    no amount fits (a wrong number is worse than a missing one)."""
    need = _cost_amount(text, "need")
    if need is None or text[-2:] not in CUT_EXPONENTS:
        return need
    have = _cost_amount(text, "have")
    if have is None:
        return None
    mantissa = float(text.split("/")[1][:-2])
    amounts = [mantissa * 10.0 ** exp for exp in CUT_EXPONENTS[text[-2:]]]
    x1, y1, x2, y2 = cost_roi("bar", top)
    if img[y1:y2, x1:x2].min(axis=2).max() >= COST_LIT:
        return max((a for a in amounts if a <= have), default=None)
    return min((a for a in amounts if a > have), default=None)


def cost_at(img, top):
    """The cost lines of the row at `top`: {"bar_have", "bar_need",
    "gold_need"}, each a float or None (owner 2026-12-15, Dwarf quest data).
    An unreadable side is None, never 0. The gold have is the frame's gold
    balance (the same on every row, and the HUD gold in the record), so it is
    not read here again."""
    from core.digit_reader import read_cost_text
    bar = read_cost_text(img, cost_roi("bar", top))
    gold = read_cost_text(img, cost_roi("gold", top))
    return {"bar_have": _cost_amount(bar, "have"), "bar_need": _bar_need(img, top, bar),
            "gold_need": _cost_amount(gold, "need")}


def shortfall(costs, gold=None):
    """{name: "bars" | "gold" | "bars+gold"} for the read rows whose next
    level the lines show unaffordable: bar_have < bar_need for the bar cost,
    and `gold` (the HUD gold, when known) < gold_need for the gold cost. A
    side that did not read is left out of the verdict."""
    out = {}
    for name, cost in costs.items():
        short = []
        have, need = cost.get("bar_have"), cost.get("bar_need")
        if have is not None and need is not None and have < need:
            short.append("bars")
        need = cost.get("gold_need")
        if gold is not None and need is not None and gold < need:
            short.append("gold")
        if short:
            out[name] = "+".join(short)
    return out


def _learned_dir():
    return Path(s.TEMP_DIR) / "upgrade_rows"


class Library:
    """Named icons (tracked) plus icons learned at run time."""

    def __init__(self, named_dir=ICON_DIR, learned_dir=None):
        self.learned_dir = Path(learned_dir) if learned_dir else _learned_dir()
        self.named, self.learned = [], []   # (name, crop)
        for folder, into in ((Path(named_dir), self.named), (self.learned_dir, self.learned)):
            if folder.is_dir():
                for path in sorted(folder.glob("*.png")):
                    if path.stem.startswith("scan_"):
                        continue
                    crop = cv2.imread(str(path))
                    if crop is not None:
                        into.append((path.stem, crop))

    @property
    def icons(self):
        return self.named + self.learned

    def get(self, name):
        """The library icon crop named `name` (tracked or learned), or None."""
        for icon_name, crop in self.icons:
            if icon_name == name:
                return crop
        return None

    @staticmethod
    def _best(crop, icons):
        best, best_score = None, ICON_MATCH
        for name, icon in icons:
            score = icon_score(icon, crop)
            if score >= best_score:
                best, best_score = name, score
        return best

    def name(self, crop, learn=True):
        """The library name of the icon: a tracked name first (CodeRabbit: a
        learned row_<n> kept after its icon was named must not shadow the
        name), then a learned one; a new icon is saved as row_<n>."""
        best = self._best(crop, self.named) or self._best(crop, self.learned)
        if best is not None or not learn:
            return best
        taken = {n for n, _ in self.icons}
        n = 1
        while f"row_{n}" in taken:
            n += 1
        name = f"row_{n}"
        try:
            self.learned_dir.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(self.learned_dir / f"{name}.png"), crop)
        except Exception:
            pass
        self.learned.append((name, crop))
        return name


# The All Worlds "Upgrade Pickaxe" row above World 1 (owner 2026-12-20
# target): a grey frame the colour of the page header, so find_rows cannot
# see it; it is found below its "All Worlds Upgrade" heading instead and has
# a single bar cost (no gold) centred under the label. Measured on the
# 2026-12-20 list-top frame (tests/data/metrics/upgrades_all_pickaxe_92_171.png):
# heading crop top 252, row top 352 (the level box "92/171" reads there and
# the Buy is at top + 48 = 400, the Craft + Buy workflow's pickaxe tap).
PICKAXE_HEADING_TPL = ICON_DIR.parent / "all_worlds_heading_tpl.png"
PICKAXE_HEADING_X = (250, 650)
PICKAXE_HEADING_MATCH = 0.85
PICKAXE_TOP_DY = 100           # heading crop top -> row top
PICKAXE_COST_X = (330, 470, 650)   # left-edge scan start/end, right edge
_pickaxe_tpl = []


def pickaxe_row_top(img):
    """Top y of the Upgrade Pickaxe row (below the "All Worlds Upgrade"
    heading), or None when the heading is not on the frame or the row would
    be cut off by the page header or the Buy All bar."""
    if img is None or img.ndim != 3:
        return None
    if not _pickaxe_tpl:
        _pickaxe_tpl.append(cv2.imread(str(PICKAXE_HEADING_TPL)))
    tpl = _pickaxe_tpl[0]
    if tpl is None:
        return None
    y1, y2 = ROW_SCAN[0], min(ROW_SCAN[1], img.shape[0])
    band = img[y1:y2, PICKAXE_HEADING_X[0]:PICKAXE_HEADING_X[1]]
    if band.shape[0] < tpl.shape[0] or band.shape[1] < tpl.shape[1]:
        return None
    _min, best, _minloc, loc = cv2.minMaxLoc(cv2.matchTemplate(band, tpl, cv2.TM_CCOEFF_NORMED))
    if best < PICKAXE_HEADING_MATCH:
        return None
    top = y1 + loc[1] + PICKAXE_TOP_DY
    if top - 50 < HEADER_BOTTOM or top + ROW_MIN_H > ROW_SCAN[1]:
        return None
    return top


def pickaxe_cost_at(img, top):
    """The Upgrade Pickaxe row's cost {"bar_have", "bar_need", "gold_need"}:
    one "have/need" bar line centred under the label (its icon moves with the
    text width), so the box's left edge is scanned rightwards and the first
    clean read wins (a box starting on the icon does not read). No gold cost:
    gold_need is 0."""
    from core.digit_reader import read_cost_text
    x_from, x_to, x2 = PICKAXE_COST_X
    for x1 in range(x_from, x_to, 2):
        text = read_cost_text(img, (x1, top + COST_Y[0], x2, top + COST_Y[1]))
        have, need = _cost_amount(text, "have"), _cost_amount(text, "need")
        if have is not None and need is not None:
            return {"bar_have": have, "bar_need": need, "gold_need": 0.0}
    return {"bar_have": None, "bar_need": None, "gold_need": 0.0}


# Owner 2026-12-21: the Upgrade Pickaxe row's cost resource "always changes,
# through every resource" (Omeletite 92-94, Resinite 95-97, Tricerastone 98:
# not the ore_map order, Impactium was skipped). Its bar icon is matched
# against the wiki's 32 px bar sprites (`<Name>.png`, wiki "File:<Name>
# Bar.png", read 2026-12-21), drawn at 54 px over the cost box's background:
# the game scales the sprites by 27/16. Checked on frames: Omeletite 471 vs
# 900 next, Tricerastone 228 vs 966, four World 2 rows 289-480 vs 3236+.
BAR_SPRITE_DIR = ICON_DIR.parent / "bars"
PICKAXE_BAR_BAND = (250, 660, 36, 100)   # x1, x2, dy1, dy2 from the row top
PICKAXE_BAR_PX = 54
PICKAXE_BAR_MAX = 800.0       # mean squared difference per channel, at most
PICKAXE_BAR_RATIO = 1.5       # the runner-up at least this much worse
_bar_sprites = []


def _sprites():
    if not _bar_sprites:
        for path in sorted(BAR_SPRITE_DIR.glob("*.png")):
            img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
            if img is None or img.ndim != 3:
                continue
            if img.shape[2] == 3:
                img = np.dstack([img, np.full(img.shape[:2], 255, np.uint8)])
            big = cv2.resize(img, (PICKAXE_BAR_PX, PICKAXE_BAR_PX),
                             interpolation=cv2.INTER_AREA).astype(np.float32)
            _bar_sprites.append((path.stem, big[:, :, :3], big[:, :, 3:4] / 255.0))
    return _bar_sprites


def bar_icon_scores(band):
    """[(score, bar name)] best first for the bar icon somewhere in `band`
    (BGR): each sprite over the band's median colour, lowest mean squared
    difference."""
    if band is None or band.ndim != 3 or band.shape[0] < PICKAXE_BAR_PX \
            or band.shape[1] < PICKAXE_BAR_PX:
        return []
    bg = np.median(band.reshape(-1, 3), axis=0).astype(np.float32)
    n = float(PICKAXE_BAR_PX * PICKAXE_BAR_PX * 3)
    out = []
    for name, rgb, alpha in _sprites():
        comp = (rgb * alpha + bg * (1.0 - alpha)).astype(np.uint8)
        out.append((float(cv2.matchTemplate(band, comp, cv2.TM_SQDIFF).min()) / n, name))
    return sorted(out)


def pickaxe_cost_bar(img, top):
    """The bar the Upgrade Pickaxe row costs now (a wiki bar name such as
    "Tricerastone"), or None when no sprite matches clearly."""
    if img is None or top is None or img.ndim != 3:
        return None
    x1, x2, dy1, dy2 = PICKAXE_BAR_BAND
    scores = bar_icon_scores(img[max(0, top + dy1):top + dy2, x1:x2])
    if not scores or scores[0][0] > PICKAXE_BAR_MAX:
        return None
    if len(scores) > 1 and scores[1][0] < scores[0][0] * PICKAXE_BAR_RATIO:
        return None
    return scores[0][1]


def named_row_top(img, crop, below=None):
    """Top y of the full row in `img` whose icon crop matches `crop` at
    ICON_MATCH, or None. Only rows below y `below` when given."""
    if img is None or crop is None:
        return None
    for top in find_rows(img):
        if below is not None and top <= below:
            continue
        if icon_score(crop, icon_crop(img, top)) >= ICON_MATCH:
            return top
    return None


def save_scan(images, folder=None):
    """Keep the last scan's frames as scan_<i>.png beside the learned icons
    (2026-12-14: readings missed rows; the frames show which ones and why).
    The frames are staged and replace the kept set only when every write
    succeeded (CodeRabbit: never a mix of two scans); frames of an earlier,
    longer scan are removed. Returns False when a write failed."""
    folder = Path(folder) if folder else _learned_dir()
    staged = []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for i, img in enumerate(images):
            tmp = folder / f"scan_{i}.tmp.png"
            if not cv2.imwrite(str(tmp), img):
                raise OSError(f"cannot write {tmp.name}")
            staged.append((tmp, folder / f"scan_{i}.png"))
        for tmp, final in staged:
            tmp.replace(final)
        for path in folder.glob("scan_*.png"):
            stem = path.stem.split("_", 1)[1]
            if stem.isdigit() and int(stem) >= len(images):
                path.unlink()
        return True
    except Exception:
        for tmp, _final in staged:
            try:
                tmp.unlink()
            except Exception:
                pass
        return False


_heading_tpl = []


def find_heading(img):
    """y (top) of the "World 2 Upgrades" heading in the frame, or None."""
    if img is None or img.ndim != 3:
        return None
    if not _heading_tpl:
        _heading_tpl.append(cv2.imread(str(HEADING_TPL)))
    tpl = _heading_tpl[0]
    if tpl is None:
        return None
    y1, y2 = ROW_SCAN[0], min(ROW_SCAN[1], img.shape[0])
    band = img[y1:y2, HEADING_X[0]:HEADING_X[1]]
    if band.shape[0] < tpl.shape[0] or band.shape[1] < tpl.shape[1]:
        return None
    _min, best, _minloc, loc = cv2.minMaxLoc(cv2.matchTemplate(band, tpl, cv2.TM_CCOEFF_NORMED))
    if best < HEADING_MATCH:
        return None
    x, y = HEADING_X[0] + loc[0], y1 + loc[1]
    th, tw = tpl.shape[:2]
    return y if heading_is_pink(img[y:y + th, x:x + tw]) else None


THUMB_X = (886, 898)        # the list's scrollbar thumb, right of the row frames
THUMB_TRACK = (165, 1395)   # its track; the thumb top sits at ~165-170 at the list top
THUMB_AT_TOP = 175
THUMB_MIN_H = 60            # the thumb is ~110 px (2026-12-14 frames)


def scroll_thumb(img):
    """(top, bottom) y of the Upgrades list's scrollbar thumb, or None. The
    thumb is drawn in every frame (a light bar on the darker track), so it
    tells the list position even in the blank space below the last rows,
    where two frames look alike (2026-12-14 21:41)."""
    if img is None or img.ndim != 3 or img.shape[0] < THUMB_TRACK[1] or img.shape[1] < THUMB_X[1]:
        return None
    col = img[THUMB_TRACK[0]:THUMB_TRACK[1], THUMB_X[0]:THUMB_X[1]].mean(axis=(1, 2))
    ys = np.where(col > np.median(col) + 30)[0]
    if len(ys) < THUMB_MIN_H or ys[-1] - ys[0] > 2 * len(ys):
        return None   # no bar, or scattered bright pixels (not one thumb)
    return THUMB_TRACK[0] + int(ys[0]), THUMB_TRACK[0] + int(ys[-1])


def heading_is_pink(box):
    """The heading text's colour is World 2's pink: the brightest pixels of
    the box (the text) have a pink/magenta hue and real saturation."""
    hsv = cv2.cvtColor(box, cv2.COLOR_BGR2HSV)
    text = hsv[..., 2] >= np.percentile(hsv[..., 2], 85)
    if not text.any():
        return False
    hue, sat = hsv[..., 0][text], hsv[..., 1][text]
    # the share of pink text pixels, not a median hue: pink straddles the
    # 0/180 wrap of OpenCV's hue (review P3)
    pink = ((hue >= 150) | (hue <= 5)) & (sat >= HEADING_MIN_SAT)
    return float(pink.mean()) >= 0.5


def read_frame(img, library, below=None, caps=None, costs=None):
    """[(name, level, top)] for the full rows in one frame (only those below
    y `below`, the World 2 heading, when given: the rows above it are World 1
    rows). A `caps` dict gets each read row's cap (owner 2026-12-14: a maxed
    row is hidden, its levels still count); a `costs` dict gets each read
    row's cost line reading (cost_at), a value a later frame fails to read
    keeping the earlier one."""
    out = []
    for top in find_rows(img):
        if below is not None and top <= below:
            continue
        name = library.name(icon_crop(img, top))
        level, cap = level_cap_at(img, top)
        if caps is not None and cap is not None:
            caps[name] = max(cap, caps.get(name, 0))
        if costs is not None:
            prev = costs.get(name) or {}
            now = cost_at(img, top)
            costs[name] = {k: (v if v is not None else prev.get(k)) for k, v in now.items()}
        out.append((name, level, top))
    return out


def merge(frames):
    """One reading per row name over several frames: a read level wins over
    an unread one; two reads of a row keep the higher (a purchase between
    frames only raises it)."""
    rows = {}
    for frame in frames:
        for name, level, _top in frame:
            prev = rows.get(name, "absent")
            if prev == "absent" or prev is None:
                rows[name] = level
            elif level is not None:
                rows[name] = max(prev, level)
    return rows


def world2_total(rows, maxed=None):
    """Summed levels of the named World 2 rows (unread rows count 0), plus
    the rows `maxed` (hidden by the game at their cap)."""
    rows = {**(maxed or {}), **rows}
    return sum(level or 0 for name, level in rows.items() if name.startswith("w2_"))


# A hidden row is taken as maxed only when its cap is at most this far above
# its last read level: one Buy All pass takes a 13- or 18-cap row from 0 to
# its cap, but a 97-cap row from 40 to 97 in one cycle is a missed read (the
# 2026-12-14 15:40-16:20 scans dropped Exp Gain and P.Dmg Per Statue from
# "complete" scans; costs rise x1.3 per level past 10).
MAX_MAXED_JUMP = 20


def maxed_level(name, last, read_cap=None):
    """What a hidden row counts: the highest of the cap read this run, the
    row's `KNOWN_CAPS` entry and its last read level (a misread cap below a
    read level is impossible); its last level when that cap is more than
    `MAX_MAXED_JUMP` above it (the row was missed, not maxed)."""
    last = last or 0
    cap = max(read_cap or 0, KNOWN_CAPS.get(name, 0), last)
    return cap if cap - last <= MAX_MAXED_JUMP else last


def maxed_rows(rows, caps, since, path=None, player_level=None):
    """{name: level} for the World 2 rows an earlier reading of this run
    (ts >= `since`) saw that a complete scan no longer shows: the game hides a
    row at its cap (2026-12-14 20:45 Pickaxe Ultra Crit 12, gone at 20:47).
    The level is `maxed_level`: the cap read this run, else the known cap,
    else its last level. Rows are never locked again within a run, so
    absent = maxed.
    A record with a higher `player_level` than now is an earlier run's (the
    run start is detected a few readings after a prestige; review P3)."""
    if not since:   # run start unknown (0.0): earlier runs' rows must not count
        return {}
    path = Path(path) if path else Path(s.TEMP_DIR) / LOG_NAME
    last, cap_seen = {}, dict(caps)
    try:
        with open(path) as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if (rec.get("ts") or 0) < since:
                    continue
                if player_level is not None and rec.get("level") is not None and rec["level"] > player_level:
                    continue
                for name, level in {**(rec.get("maxed") or {}), **(rec.get("rows") or {})}.items():
                    if level is not None:
                        last[name] = max(level, last.get(name, 0))
                for name, cap in (rec.get("caps") or {}).items():
                    cap_seen[name] = max(cap, cap_seen.get(name, 0))
    except OSError:
        return {}
    return {name: maxed_level(name, level, cap_seen.get(name)) for name, level in last.items()
            if name.startswith("w2_") and name not in rows}


def record(rows, label, level=None, floor=None, deepest=None, now=None, complete=True,
           caps=None, maxed=None, gold=None, costs=None):
    """Append one reading to TEMP_DIR/upgrade_rows.jsonl; returns the record.
    `complete` false marks a scan cut short (cancel or a failed frame): its
    rows are partial. `caps` (read caps), `maxed` (hidden rows at their cap,
    counted in w2_total), `gold` (the scan frame's HUD gold, owner 2026-12-15:
    the same screen as the cost lines; the step falls back to the gold metric
    when the HUD does not read) and `costs` ({name: {"bar_have",
    "bar_need", "gold_need"}}, owner 2026-12-15) go along when given; a record
    from before then has no "costs" key and still reads."""
    now = time.time() if now is None else now
    rec = {"ts": round(now, 1), "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
           "label": label, "level": level, "floor": floor, "deepest": deepest,
           "w2_total": world2_total(rows, maxed), "complete": bool(complete), "rows": rows,
           "caps": dict(caps or {}), "maxed": dict(maxed or {}), "gold": gold,
           "costs": dict(costs or {})}
    try:
        with open(Path(s.TEMP_DIR) / LOG_NAME, "a") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
    except Exception:
        pass
    return rec
