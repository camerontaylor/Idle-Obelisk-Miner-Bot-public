# features/resource_panel.py - read the mine's "collected resources" panel (top right)
"""The mine screen lists recently collected resources in its top-right corner:
one opaque box per resource (fill RGB 105,80,81), right-aligned at the screen
edge, rows 46-47 px apart from y 113 (900 x 1600). A row reads
"+284e3/m 143e3 <icon>":

  gain   green text. "+X/m" is the game's collection rate per minute. "+X"
         without "/m" is the amount collected since the row (re)appeared: a
         row appears when a resource is picked up after a pause, counts up
         "+X" for its first seconds, then switches to "+X/m"; it fades out a
         while after the last pickup. Bars (Transmuter clears), veins and
         stars come in bursts, so their rows mostly show "+X"; bars under a
         steady Transmuter show "/m" too (docs/AUTOPLAY.md, Resource panel).
  total  white text: the current stock of that resource (it drops when the
         bot crafts or sells).
  icon   the resource. Order top to bottom: ores, bars, veins, stars.

`read_panel(img)` is pure and cheap (about 1 ms on a frame with four rows):
the boxes are found by their fill colour in the right margin (no fixed x),
a fading box (fill off by even one level) is not read, the glyphs are
matched against binary templates in images/digits/panel/ (harvested from
real frames; "g_*" green gain font, "w_*" white total font), and the icon is
compared with the labelled crops in images/resource_panel/
(`<kind>_<name>[_<n>].png`, kind ore/bar/vein/star; the icons added since
2026-12-30 carry the resource's name, `ore_steamstone`, `vein_industrial`,
`star_leo`, the 40 older ones a description, `ore_roman_helmet`). An icon not in the
library gets a colour signature "u<rgb><size>"; its kind is inferred from the
row order when the rows around it are known ("ore?"). Nothing here raises
into the caller; unreadable parts are None.

The `resource_panel` watcher in features/watch_list.py reads the panel at most
once per RESOURCE_PANEL_INTERVAL_S and does two things with it (owner
2026-12-31). It never takes the action lock and never taps:

  totals  the stocks of the top TOTAL_ROWS rows go to the recorded balances
          (`note_totals` -> features/game_data.py), always;
  log     every readable row goes to temp/resource_panel.csv while
          RESOURCE_PANEL_LOG is "on".

Both settings are live registry settings. Unknown
icons seen in two reads in a row are saved to temp/resource_panel_icons/
(capped) and matched by that name from then on; moving such a file to
images/resource_panel/ under a `<kind>_<name>.png` name labels it.
Analysis: tools/resource_rates.py.
"""
import csv
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

from core.rotate import rotate
from core.two_reads import TwoReads

_ROOT = Path(__file__).resolve().parents[1]
GLYPH_DIR = _ROOT / "images" / "digits" / "panel"
ICON_DIR = _ROOT / "images" / "resource_panel"

FILL = np.array((81, 80, 105), np.int16)    # BGR of the box interior (opaque)
FILL_TOL = 6              # box detection (a fading box still counts as a row)
SOLID_TOL = 0             # reading: fade steps seen 104,79,80 and 103,78,79 (text already dim)
SCAN_X = (886, 899)       # right margin of every box, right of the icon
SCAN_Y = (100, 560)       # up to nine rows
ROW_H = (34, 40)          # fill run height of one box (36-37 on real frames)
MIN_LEFT, MAX_LEFT = 380, 760   # box left edge (real frames: 605-730)
GAP_MAX = 6               # occlusion tolerated while scanning for the box edge; the HUD
                          # button left of row 2 has a fill-coloured rim at x 605
ICON_X = (838, 884)       # icon column (text ends at x <= 832)
ICON_H = 30
TEXT_PAD = 8              # text starts about 20 px right of the box edge
CANVAS_H, CANVAS_W = 24, 14
BASE_ROW = 19             # canvas row of the text baseline
MATCH_MAX = 0.16          # mismatched / inked pixels for a glyph (real reads: 99 % <= 0.09)
ICON_MATCH_MAX = 15.0     # IconSet.match distance (mean abs BGR difference over the icon mask): the same
                          # icon 0.0, distinct icons >= 29.9, but for bar_blue and bar_runite at 21.7
ICON_SHORTLIST = 8        # icons compared with the row offset allowed for (the right one ranks first or second)

# The recorded balances (note_totals). A purchase is decided from them, so they
# ask for more than the log does: a row the HUD widget below cannot cover, an
# icon that is the library's own and a total that the read before it or the
# recorded balance confirms.
TOTAL_ROWS = 6
TOTAL_MAX_Y = 113 + 47 * TOTAL_ROWS - 24    # box tops 113, 160, ... 348; the seventh is at 395
TOTAL_ICON_MAX = 10.0     # live icons match their own crop at 0.0, any other at 21.7+ (2026-12-31)
# Library names that are not the slug of features/currency_panel.py TAB_ROWS: the
# first icons are named by what they show. Checked 2026-12-31 against the
# Currencies panel's icons (web/static/images/game/) and its balances.
ICON_SLUGS = {
    "bar_blue": "mithril", "bar_blue_crystal": "elysium", "bar_earthc137": "earth_c_137",
    "bar_gold": "topaz", "bar_green_crystal": "carnivorian", "bar_ice_drop": "frostbite",
    "bar_mvpd1988": "mvpd_1988", "ore_mvpd1988": "mvpd_1988",
    "bar_orange_flask": "rafflenium", "bar_pink": "amethyst", "bar_pink_orb": "icebloom",
    "bar_radion73": "radion_73", "bar_red_x": "blasphemite", "bar_roman_helmet": "phalanxite",
    "bar_roman_shield": "guardium", "bar_white": "halium", "bar_white_blue": "angelite",
    "ore_blue_flower": "icebloom", "ore_blue_rocks": "mithril", "ore_blue_tree": "elysium",
    "ore_brown_rocks": "copper", "ore_dark_spike": "frostbite", "ore_earthc137": "earth_c_137",
    "ore_gold_nugget": "citrine", "ore_green_pod": "carnivorian", "ore_orange_rock": "topaz",
    "ore_purple_cluster": "amethyst", "ore_radion73": "radion_73", "ore_red_cross": "blasphemite",
    "ore_red_flower": "rafflenium", "ore_roman_helmet": "phalanxite", "ore_roman_shield": "guardium",
    "ore_scroll": "halium", "ore_white_wing": "angelite",
    "vein_anchor": "cloud", "vein_brazier": "magma", "vein_skull": "stone", "vein_snowman": "valley",
    "star_super": "super_stars",
}

GAIN_RE = re.compile(r"^\+(?P<num>[0-9.]+(?:e[0-9]+|[kmbt])?)(?P<pm>/m)?$")
TOTAL_RE = re.compile(r"^[0-9.]+(?:e[0-9]+|[kmbt])?$")
KINDS = ("ore", "bar", "vein", "star")
_NAMES = {"plus": "+", "slash": "/", "dot": "."}


@dataclass
class Row:
    index: int                  # 0 = top row
    y: int                      # box top
    x: int                      # box left edge
    gain: Optional[float]       # None when unreadable
    per_min: bool               # "+X/m" (rate) rather than "+X" (since the row appeared)
    total: Optional[float]
    raw: str                    # "+284e3/m 143e3"; "?" for an unreadable part,
                                # "-" for a gain the row does not show, "(fading)"
    icon: str                   # library name ("ore_red_flower") or "u<signature>"
    kind: str                   # ore | bar | vein | star, "ore?" (inferred from the order), unknown
    known_icon: bool = False    # icon matched the library (or a learned icon)
    gain_shown: bool = True     # the row draws a gain at all (see read_text)
    icon_dist: float = float("inf")   # distance to the matched icon (0 = the same pixels)
    crop: Any = field(default=None, repr=False, compare=False)   # icon crop (BGR)

    @property
    def ok(self) -> bool:
        """Everything the row shows was read. Since 2026-12-28 the rows carry
        no gain, only the total, and a row that shows none is read in full
        without one (otherwise no icon is ever learned again: every live row
        read "unknown" from that day)."""
        return self.total is not None and (self.gain is not None or not self.gain_shown)


# ------------------------------------------------------------------ templates

class IconSet:
    """Icon crops stacked for one vectorised comparison."""

    def __init__(self, entries=()):
        self.names, self.kinds = [], []
        self._crops, self._masks = [], []
        self.stack = np.zeros((0, ICON_H, ICON_X[1] - ICON_X[0], 3), np.int16)
        self.masks = np.zeros((0, ICON_H, ICON_X[1] - ICON_X[0]), bool)
        for name, kind, crop in entries:
            self.add(name, kind, crop, rebuild=False)
        self._rebuild()

    def _rebuild(self):
        if self._crops:
            self.stack = np.stack(self._crops)
            self.masks = np.stack(self._masks)

    def add(self, name, kind, crop, rebuild=True):
        if crop is None or crop.shape != (ICON_H, ICON_X[1] - ICON_X[0], 3):
            return False
        self.names.append(name)
        self.kinds.append(kind)
        self._crops.append(crop.astype(np.int16))
        self._masks.append(_icon_mask(crop))
        if rebuild:
            self._rebuild()
        return True

    def __len__(self):
        return len(self.names)

    def match(self, crop):
        """(name, kind, distance) of the nearest icon, or None.

        The game draws an icon in one of two ways, depending on where its row
        lands: some of the art's pixel rows sit one screen pixel higher or
        lower. So each pixel may match its vertical neighbour, both ways
        round. On 2026-12-31 that took the 25 icons saved in two looks from
        22-38 apart to 0.0, and kept different icons at 21.7 or more. Only the
        nearest few by the plain difference are compared that way (time)."""
        if not len(self) or crop is None or crop.shape != self.stack.shape[1:]:
            return None
        union = self.masks | _icon_mask(crop)[None]
        n = union.sum(axis=(1, 2))
        diff = np.abs(self.stack - crop.astype(np.int16)[None]).sum(axis=3)
        d = (diff * union).sum(axis=(1, 2)) / np.maximum(1, 3 * n)
        d[n == 0] = np.inf
        near = np.argsort(d, kind="stable")[:ICON_SHORTLIST]
        if d[near[0]] > 0:
            near_d = _offset_distance(self.stack[near], crop.astype(np.int16), union[near], n[near])
            best = int(near_d.argmin())
            i, dist = int(near[best]), float(near_d[best])
        else:
            i, dist = int(near[0]), 0.0
        return self.names[i], self.kinds[i], dist


def _offset_distance(stack, crop, union, n):
    """The distances of `match` with one pixel of vertical play."""
    def nearest(fixed, moving):
        """Per pixel of `fixed`, the smallest difference to `moving` in the
        same column, at most one row away."""
        rows = np.pad(moving, ((0, 0), (1, 1), (0, 0), (0, 0)), mode="edge")
        return np.min([np.abs(rows[:, dy:dy + ICON_H] - fixed).sum(axis=3) for dy in range(3)], axis=0)
    diff = np.maximum(nearest(crop[None], stack), nearest(stack, crop[None]))
    d = (diff * union).sum(axis=(1, 2)) / np.maximum(1, 3 * n)
    d[n == 0] = np.inf
    return d


_tpl = {"glyphs": None, "icons": None}
_tpl_lock = threading.Lock()


def _load_glyphs():
    """{"g"|"w": (labels, bool canvases (N, H, W))}."""
    found = {"g": ([], []), "w": ([], [])}
    for p in sorted(GLYPH_DIR.glob("*.png")):
        parts = p.stem.split("_")          # g_3_01, w_e_02, g_slash_01
        if len(parts) < 2 or parts[0] not in found:
            continue
        img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
        if img is None or img.shape != (CANVAS_H, CANVAS_W):
            continue
        found[parts[0]][0].append(_NAMES.get(parts[1], parts[1]))
        found[parts[0]][1].append(img > 127)
    return {c: (labels, np.stack(canvases) if canvases else np.zeros((0, CANVAS_H, CANVAS_W), bool))
            for c, (labels, canvases) in found.items()}


def icon_name_kind(stem):
    """File stem -> (name, kind): "vein_snowman_2" is a second look of "vein_snowman"."""
    name = re.sub(r"_\d+$", "", stem)
    kind = name.split("_")[0]
    return name, kind if kind in KINDS else "unknown"


def load_icons(directory=None):
    entries = []
    for p in sorted(Path(directory or ICON_DIR).glob("*.png")):
        img = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if img is not None:
            entries.append((*icon_name_kind(p.stem), img))
    return IconSet(entries)


def _templates():
    with _tpl_lock:
        if _tpl["glyphs"] is None:
            _tpl["glyphs"] = _load_glyphs()
            _tpl["icons"] = load_icons()
        return _tpl["glyphs"], _tpl["icons"]


def reload_templates():
    with _tpl_lock:
        _tpl["glyphs"] = None
        _tpl["icons"] = None


# ------------------------------------------------------------------ boxes

def _fill_mask(area):
    return np.abs(area.astype(np.int16) - FILL).max(axis=2) <= FILL_TOL


def find_boxes(img):
    """[(x_left, y_top, y_bottom)] of the panel boxes, top to bottom."""
    y0, y1 = SCAN_Y
    on = _fill_mask(img[y0:y1, SCAN_X[0]:SCAN_X[1]]).mean(axis=1) >= 0.6
    runs, y, n = [], 0, len(on)
    while y < n:
        if on[y]:
            start = y
            while y < n and on[y]:
                y += 1
            if ROW_H[0] <= y - start <= ROW_H[1]:
                runs.append((start + y0, y + y0))
        y += 1
    boxes = []
    for top, bottom in runs:
        # The margins above and below the text band hold nothing but fill.
        band = np.vstack([img[top + 1:top + 6, :SCAN_X[1]], img[bottom - 5:bottom - 1, :SCAN_X[1]]])
        col = _fill_mask(band).mean(axis=0) >= 0.5
        x, left, gap = SCAN_X[0], None, 0
        while x >= MIN_LEFT - GAP_MAX:
            if col[x]:
                left, gap = x, 0
            else:
                gap += 1
                if gap > GAP_MAX:
                    break
            x -= 1
        if left is not None and MIN_LEFT <= left <= MAX_LEFT:
            boxes.append((left, top, bottom))
    return boxes


def solid(img, box):
    """False while the box fades in or out (its fill drifts from FILL and the
    text dims, which turned a green 8 into a 6): such a row is not read."""
    left, top, _bottom = box
    fill = np.median(img[top + 2:top + 6, left + 4:SCAN_X[1]].reshape(-1, 3), axis=0)
    return bool(np.abs(fill - FILL).max() <= SOLID_TOL)


# ------------------------------------------------------------------ glyphs

def _ink(area):
    """(green, white) masks at half the blend between the fill and the text
    (green 150,235,150 and white 255 over the fill 105,80,81)."""
    b, g, r = (area[..., i].astype(np.int16) for i in range(3))
    lo = np.minimum(np.minimum(b, g), r)
    green = (g >= 158) & (g - b >= 30)
    white = (lo >= 168) & (g - b < 30)
    return green, white


def segment(img, box):
    """[(colour "g"/"w", x, canvas or ".")] for the text of one box, or None
    when the ink cannot be split cleanly. Canvases are CANVAS_H x CANVAS_W,
    left-aligned, with the text baseline on BASE_ROW."""
    left, top, bottom = box
    x0 = left + TEXT_PAD
    area = img[top + 2:bottom - 2, x0:ICON_X[0]]
    green, white = _ink(area)
    ink = green | white
    cols = ink.any(axis=0)
    chunks, x, n = [], 0, len(cols)
    while x < n:
        if cols[x]:
            start = x
            while x < n and cols[x]:
                x += 1
            chunks.append((start, x))
        x += 1
    parts, bottoms = [], []
    for start, end in chunks:
        rows = np.where(ink[:, start:end].any(axis=1))[0]
        r0, r1 = int(rows.min()), int(rows.max())
        colour = "g" if int(green[:, start:end].sum()) >= int(white[:, start:end].sum()) else "w"
        parts.append((colour, start, end, r0, r1))
        if r1 - r0 + 1 >= 12:
            bottoms.append(r1)
    if not bottoms:
        return None
    base = int(np.median(bottoms))
    src_top = base - BASE_ROW
    out = []
    for colour, start, end, r0, r1 in parts:
        h, w = r1 - r0 + 1, end - start
        if h <= 4 and w <= 4 and r1 >= base - 2:
            out.append((colour, x0 + start, "."))
            continue
        if w > CANVAS_W + 2 or h > CANVAS_H:
            return None
        canvas = np.zeros((CANVAS_H, CANVAS_W), bool)
        a, b = max(0, src_top), min(ink.shape[0], src_top + CANVAS_H)
        if a < b:
            canvas[a - src_top:b - src_top, :min(w, CANVAS_W)] = ink[a:b, start:start + min(w, CANVAS_W)]
        out.append((colour, x0 + start, canvas))
    return out


def _classify(colour, canvas, sets):
    labels, stack = sets.get(colour, ([], None))
    if stack is None or not len(labels):
        return None, 1.0
    diff = (stack != canvas).sum(axis=(1, 2))
    i = int(diff.argmin())
    return labels[i], float(diff[i]) / max(1, int(canvas.sum()) + int(stack[i].sum()))


NO_GAIN = ""      # read_text: the row draws no gain, as against None (unread)


def read_text(img, box, sets=None):
    """(gain text, total text) of one box; a part is None when unreadable, and
    the gain is NO_GAIN when the row draws no green text at all (2026-12-28:
    the rows show the total alone)."""
    if sets is None:
        sets = _templates()[0]
    glyphs = segment(img, box)
    if not glyphs:
        return None, None
    texts = {"g": "", "w": ""}
    bad = {"g": False, "w": False}
    seen_white = False
    for colour, _x, canvas in glyphs:
        if colour == "w":
            seen_white = True
        elif seen_white:
            return None, None          # green after white: not a panel row
        if isinstance(canvas, str):
            texts[colour] += canvas
            continue
        ch, score = _classify(colour, canvas, sets)
        if ch is None or score > MATCH_MAX:
            bad[colour] = True
            texts[colour] += "?"
        else:
            texts[colour] += ch
    gain = None if bad["g"] else (texts["g"] or NO_GAIN)
    total = None if bad["w"] or not texts["w"] else texts["w"]
    return gain, total


def _amount(text):
    from core.digit_reader import parse_amount
    if text.count(".") > 1 or text.startswith(".") or text.endswith("."):
        return None
    return parse_amount(text)


def parse_gain(text):
    """"+284e3/m" -> (284000.0, True); "+12400" -> (12400.0, False); else None."""
    m = GAIN_RE.match(text or "")
    if not m:
        return None
    value = _amount(m.group("num"))
    return None if value is None else (value, bool(m.group("pm")))


def parse_total(text):
    """"2.43e6" -> 2430000.0, "23115" -> 23115.0, "1.40b" -> 1.4e9; else None."""
    if not text or not TOTAL_RE.match(text):
        return None
    return _amount(text)


# ------------------------------------------------------------------ icons

def _icon_mask(crop):
    return np.abs(crop.astype(np.int16) - FILL).max(axis=2) > 24


def icon_crop(img, box):
    """ICON_H x 46 crop around the box's vertical centre (box runs are 36-37 px)."""
    _left, top, bottom = box
    y = (top + bottom) // 2 - ICON_H // 2
    return img[y:y + ICON_H, ICON_X[0]:ICON_X[1]]


def icon_signature(crop):
    """Colour signature of an unknown icon: "u" + mean R,G,B of its pixels in
    32-steps (hex digits) + its pixel count in 64-steps. Two different icons
    can share one (it is a fallback, not an identity)."""
    mask = _icon_mask(crop)
    n = int(mask.sum())
    if n < 20:
        return "u-empty"
    mean = crop[mask].mean(axis=0)
    return "u" + "".join("%x" % (int(v) // 32) for v in mean[::-1]) + "%02d" % min(99, n // 64)


def match_icon(crop, icons=None):
    """(name, kind, known) for an icon crop: the nearest library icon within
    ICON_MATCH_MAX, else (signature, "unknown", False)."""
    return _nearest_icon(crop, icons)[:3]


def _nearest_icon(crop, icons=None):
    """match_icon plus the distance to the matched icon (inf without one)."""
    if icons is None:
        icons = _templates()[1]
    best = icons.match(crop) if icons is not None else None
    if best and best[2] <= ICON_MATCH_MAX:
        return best[0], best[1], True, best[2]
    return icon_signature(crop), "unknown", False, float("inf")


def infer_kinds(kinds):
    """Fill "unknown" from the panel order (ores, bars, veins, stars): a row
    between two rows of one kind has that kind, a row above the first ore is
    an ore, a row below a star is a star. Inferred kinds end in "?"."""
    out = list(kinds)
    for i, kind in enumerate(kinds):
        if kind != "unknown":
            continue
        above = next((k for k in reversed(kinds[:i]) if k in KINDS), None)
        below = next((k for k in kinds[i + 1:] if k in KINDS), None)
        if above is not None and above == below:
            out[i] = above + "?"
        elif above is None and below == "ore":
            out[i] = "ore?"
        elif below is None and above == "star":
            out[i] = "star?"
    return out


# ------------------------------------------------------------------ reader

def read_panel(img, icons=None):
    """Rows of the collected-resources panel, top to bottom; [] when there is
    no panel or the frame is unusable. `icons` (an IconSet) replaces the
    shipped library (the watcher adds its learned icons). Never raises."""
    try:
        if img is None or getattr(img, "ndim", 0) != 3 or img.shape[0] < SCAN_Y[1] or img.shape[1] < SCAN_X[1]:
            return []
        sets, library = _templates()
        icons = library if icons is None else icons
        rows = []
        for i, box in enumerate(find_boxes(img)):
            crop = icon_crop(img, box)
            name, kind, known, dist = _nearest_icon(crop, icons)
            if not solid(img, box):
                rows.append(Row(i, box[1], box[0], None, False, None, "(fading)", name, kind, known, crop=crop,
                                icon_dist=dist))
                continue
            gain_t, total_t = read_text(img, box, sets)
            g = parse_gain(gain_t)
            shown = gain_t != NO_GAIN
            rows.append(Row(i, box[1], box[0], g[0] if g else None, bool(g and g[1]), parse_total(total_t),
                            f"{'-' if not shown else (gain_t or '?')} {total_t or '?'}",
                            name, kind, known, crop=crop, gain_shown=shown, icon_dist=dist))
        for row, kind in zip(rows, infer_kinds([r.kind for r in rows])):
            row.kind = kind
        return rows
    except Exception:
        return []


# ------------------------------------------------------------------ recorded balances

def balance_key(icon):
    """Where the balances keep the resource of a library icon: (tab, slug,
    field) as in features/game_data.py, or None ("bar_blue" -> ("ores_w1",
    "mithril", "bars"), "vein_jungle" -> ("chests", "jungle_veins", "value"))."""
    kind, _, rest = str(icon or "").partition("_")
    slug = ICON_SLUGS.get(icon, rest)
    if kind == "vein":
        slug += "_veins"
    from features.currency_panel import ORE_TABS, TAB_ROWS
    tabs = {"ore": ORE_TABS, "bar": ORE_TABS, "vein": ("chests",), "star": ("stars",)}.get(kind, ())
    field_name = {"ore": "ore", "bar": "bars"}.get(kind, "value")
    for tab in tabs:
        if any(slug == known for known, _display in TAB_ROWS[tab]):
            return tab, slug, field_name
    return None


def note_totals(rows, ts, taken=None):
    """Hand the totals of `rows` (one read at `ts`, its capture begun at
    `taken`) to the recorded balances. A total counts when the read before it
    or the balance already recorded is within a factor of 2: on a fast delve a
    row can be gone before a second read. Returns (the keys whose balance
    changed, whether a total still waits for a second read)."""
    from features import game_data
    gap_s = max(5.0, 2.5 * interval_s())
    readings, waiting = {}, False
    for r in rows:
        if r.total is None or r.y > TOTAL_MAX_Y or not r.known_icon or r.icon_dist > TOTAL_ICON_MAX:
            continue
        key = balance_key(r.icon)
        if key is None:
            continue
        agreed, recorded = _agreed.accept(key, r.total, ts, gap_s), game_data.recorded(*key)
        if agreed or (recorded is not None and _agreed.close(recorded, r.total)):
            readings[key] = r.total
        else:
            waiting = True
    return game_data.note_totals(readings, ts if taken is None else taken), waiting


# ------------------------------------------------------------------ watcher

CSV_NAME = "resource_panel.csv"
CSV_MAX_BYTES = 5 * 1024 * 1024     # rotated like temp/decisions.jsonl (features/arbiter.py)
CSV_KEEP = 3                        # resource_panel.csv.1 .. .3
COLUMNS = ("ts", "time", "floor", "row", "kind", "icon", "gain", "per_min", "total", "raw",
           "strategy", "autofire")
LEARN_DIR = "resource_panel_icons"
LEARN_MAX = 200

_lock = threading.Lock()
_agreed = TwoReads()
_state = {"last": 0.0, "again": False, "merged": None, "learned": 0, "pending": {}, "rows": [], "rows_ts": 0.0, "written": 0}


def enabled() -> bool:
    """RESOURCE_PANEL_LOG ("on" | "off"), read at call time (live key)."""
    import config.settings as s
    return str(getattr(s, "RESOURCE_PANEL_LOG", "on")).strip().lower() == "on"


def interval_s() -> float:
    import config.settings as s
    try:
        return max(0.2, float(getattr(s, "RESOURCE_PANEL_INTERVAL_S", 1.0)))
    except (TypeError, ValueError):
        return 1.0


def strategy_tag() -> str:
    """features.transmute_hold.status() when that module exists, else "n/a"."""
    try:
        from features import transmute_hold
    except ImportError:
        return "n/a"
    try:
        return str(transmute_hold.status())[:60] or "n/a"
    except Exception:
        return "n/a"


def autofire_tag(gray) -> str:
    """The bomb in the auto-fire slot (floor_slot.slot_bomb, ~1 ms), "" when unknown."""
    if gray is None:
        return ""
    try:
        from features import floor_slot
        return floor_slot.slot_bomb(gray) or ""
    except Exception:
        return ""


def csv_path():
    import config.settings as s
    return os.path.join(str(s.TEMP_DIR), CSV_NAME)


def _rotate(path, max_bytes=None, keep=None):
    max_bytes = CSV_MAX_BYTES if max_bytes is None else max_bytes
    keep = CSV_KEEP if keep is None else keep
    rotate(path, max_bytes, keep)


def csv_rows(rows, now, floor, strategy, autofire):
    """CSV records (lists in COLUMNS order) for the rows with a readable total.
    The gain column is empty when only the total shows (2026-12-12 13:27 on:
    the panel showed bare totals, and the log had stopped; rise/min in
    tools/resource_rates.py needs only the totals)."""
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
    return [[f"{now:.2f}", stamp, "" if floor is None else floor, r.index, r.kind, r.icon,
             "" if r.gain is None else f"{r.gain:g}", int(bool(r.per_min)), f"{r.total:g}", r.raw,
             strategy, autofire]
            for r in rows if r.total is not None]


def append_csv(records, path=None):
    """Append records (with a header for a new file); rotate at CSV_MAX_BYTES."""
    if not records:
        return 0
    path = path or csv_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _rotate(path)
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(COLUMNS)
        w.writerows(records)
    return len(records)


def _learn_dir():
    import config.settings as s
    return os.path.join(str(s.TEMP_DIR), LEARN_DIR)


def _icons():
    """The shipped library plus the icons learned in temp/ (loaded once, cached)."""
    if _state["merged"] is not None:
        return _state["merged"]
    _glyphs, library = _templates()
    entries = [(n, k, c) for n, k, c in zip(library.names, library.kinds, library._crops)]
    try:
        for p in sorted(Path(_learn_dir()).glob("*.png")):
            img = cv2.imread(str(p), cv2.IMREAD_COLOR)
            if img is not None:
                entries.append((*icon_name_kind(p.stem), img))
                _state["learned"] += 1
    except OSError:
        pass
    _state["merged"] = IconSet(entries)
    return _state["merged"]


def _learn(rows, icons):
    """Save an unknown icon seen in two reads in a row, whatever its row (the
    rows move up and down as others come and go; a star or banner crossing
    the icon is not learned); it joins `icons`. Returns whether an icon still
    waits for its second read."""
    pending, _state["pending"] = _state["pending"], {}
    seen = IconSet([(str(i), "unknown", c) for i, c in pending.items()])
    for r in rows:
        if r.known_icon or r.total is None or r.crop is None or r.icon == "u-empty":
            continue
        if _state["learned"] >= LEARN_MAX:
            break
        same = seen.match(r.crop)
        if same is None or same[2] > ICON_MATCH_MAX:
            _state["pending"][r.index] = r.crop.copy()
            continue
        known = icons.match(r.crop)
        if known is not None and known[2] <= ICON_MATCH_MAX:
            continue                            # learned from another row of this read
        name, n = r.icon, 1
        while name in icons.names:
            n += 1
            name = f"{r.icon}x{n}"
        try:
            os.makedirs(_learn_dir(), exist_ok=True)
            cv2.imwrite(os.path.join(_learn_dir(), f"{name}.png"), r.crop)
        except OSError:
            continue
        icons.add(name, "unknown", r.crop)
        _state["learned"] += 1
        r.icon, r.known_icon = name, True
        from core.file_logger import bot_log
        bot_log(f"[RESOURCE] new panel icon {name} (row {r.index}: {r.raw}) -> temp/{LEARN_DIR}/{name}.png", "TXT")
    return bool(_state["pending"])


def latest(max_age_s: float = 10.0):
    """The rows of the last read (list of Row), [] when older than max_age_s."""
    with _lock:
        if time.time() - _state["rows_ts"] > max_age_s:
            return []
        return list(_state["rows"])


def log_detect(frame):
    """Watcher detect (never a hit), rate limited by RESOURCE_PANEL_INTERVAL_S:
    read the panel, record its totals as balances and, with RESOURCE_PANEL_LOG
    on, append the readable rows to temp/resource_panel.csv. When a total or an
    icon waits for its second read, the next frame (~0.43 s) is read too: on a
    fast delve the row may be gone a second later. One such extra read per
    interval, and it is not logged."""
    img, gray, now = frame.img, frame.gray, frame.ts
    extra = now - _state["last"] < interval_s()
    if extra and not _state["again"]:
        return None
    _state["again"] = False
    if not extra:
        _state["last"] = now
    icons = _icons()
    rows = read_panel(img, icons=icons)
    with _lock:
        _state["rows"], _state["rows_ts"] = rows, now
    _changed, waiting = note_totals(rows, now, frame.before)
    if enabled():
        waiting = _learn(rows, icons) or waiting
    _state["again"] = waiting and not extra
    if extra or not enabled():
        return None
    if not any(r.total is not None for r in rows):
        return None
    try:
        from features import detect_floor
        floor = detect_floor.known_floor()
    except Exception:
        floor = None
    records = csv_rows(rows, now, floor, strategy_tag(), autofire_tag(gray))
    try:
        _state["written"] += append_csv(records)
    except OSError as exc:
        from core.file_logger import bot_log
        bot_log(f"[RESOURCE] could not write {CSV_NAME}: {exc}", "FULL")
    return None


def reset() -> None:
    """Forget the rate limit, the learned icons and the last rows (tests)."""
    with _lock:
        _state.update(last=0.0, again=False, merged=None, learned=0, pending={}, rows=[], rows_ts=0.0, written=0)
    _agreed.clear()
