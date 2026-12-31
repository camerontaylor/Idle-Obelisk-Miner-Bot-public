# core/digit_reader.py - read numbers drawn in the game's pixel fonts
"""Read short numbers (gems, level boxes such as "55/171", bomb charge counts)
from colour screenshots at 900 x 1600 without OCR libraries.

Fonts, each with glyph templates under images/digits/<font>/ (binary, except
cost):
  hud  - 19 px tall white digits on dark boxes (HUD gems, Upgrades level
         boxes); ink = any channel >= 170.
  cnt  - 16 px tall bomb charge counts drawn over the bomb artwork in green
         (free Cherry charges pending), white or yellow (at the cap).
  floor - the "Floor NN" line of the floor-change banner: the hud font's
         shapes, but each digit comes 8 or 9 px wide (both are templates).
  cost - the Upgrades page cost lines ("3.04e6/101e3"): the same shapes at
         16-19 px, with "e", "/" and a point; greyscale templates cut from
         the game's cost lines (images/digits/cost/, made by
         tools/cut_cost_glyphs.py) and read by read_cost_text, which
         normalises brightness per box so a dimmed (unaffordable) line reads.
Ink pixels are split into glyphs at empty columns; each glyph is compared
with every template of similar width. A glyph that matches nothing well makes
the whole read fail (None) rather than guess. Built 2026-12-03 from labelled
frames (see docs/AUTOPLAY.md, Metrics).
"""
from pathlib import Path

import cv2
import numpy as np

_DIR = Path(__file__).resolve().parents[1] / "images" / "digits"
_FONTS = {"hud": (17, 24), "cnt": (14, 17), "xp": (12, 24), "floor": (17, 24)}  # accepted glyph heights
_cache = {}


def _templates(font, yellow=False):
    """{char: [binary template, ...]}; "6_box.png" is a second template for
    "6" (the contract level boxes draw the same font one pixel smaller).
    "<d>_yellow.png" are the cnt font's capped (yellow) digits, whose shaded
    top-left edge is orange and drops out of the ink (2026-12-13: a capped
    Transmuter 3457 read as None, which kept the inverted hold off); they are
    used only for a yellow glyph run, never for white or green counts (the
    yellow 3 would take a white 5)."""
    key = (font, bool(yellow))
    if key not in _cache:
        tpls = {}
        for p in sorted((_DIR / font).glob("*.png")):
            if p.stem.endswith("_yellow") and not yellow:
                continue
            img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
            if img is not None:
                ch = {"slash": "/", "dot": "."}.get(p.stem.split("_")[0], p.stem.split("_")[0])
                tpls.setdefault(ch, []).append((img > 127).astype(np.uint8))
        _cache[key] = tpls
    return _cache[key]


def _mostly_yellow(area):
    """The count's ink is mostly the capped yellow (cnt font)."""
    b, g, r = (area[..., i].astype(int) for i in range(3))
    yellow = (r >= 110) & (g >= 110) & (np.abs(r - g) < 30) & (b * 2 < r)
    white = (np.minimum(np.minimum(b, g), r) >= 105) & (np.maximum(np.maximum(b, g), r) - np.minimum(np.minimum(b, g), r) < 50)
    return int(yellow.sum()) > 2 * int(white.sum()) and int(yellow.sum()) >= 20


def count_colour(img_bgr, roi, min_px=20):
    """The ink colour of a bomb charge count (cnt font) in roi: "green" (free
    Cherry stacks pending: every count but the Cherry's own turns green),
    "yellow" (at the cap), "white", or None when the box holds too little
    ink to tell. The colour masks are _ink's."""
    if img_bgr is None or img_bgr.ndim != 3:
        return None
    x1, y1, x2, y2 = (int(v) for v in roi)
    area = img_bgr[max(0, y1):y2, max(0, x1):x2]
    if area.size == 0:
        return None
    b, g, r = (area[..., i].astype(int) for i in range(3))
    lo = np.minimum(np.minimum(b, g), r)
    hi = np.maximum(np.maximum(b, g), r)
    px = {"green": int(((g >= 110) & (g > r + 60) & (g > b + 60)).sum()),
          "white": int(((lo >= 105) & (hi - lo < 50)).sum()),
          "yellow": int(((r >= 110) & (g >= 110) & (np.abs(r - g) < 30) & (b * 2 < r)).sum())}
    best = max(px, key=px.get)
    if px[best] < min_px or px[best] <= 2 * (sum(px.values()) - px[best]):
        return None
    return best


def _ink(area, font):
    if font in ("hud", "xp", "floor"):
        return (area if area.ndim == 2 else area.max(axis=2)) >= 170
    b, g, r = (area[..., i].astype(int) for i in range(3))
    lo = np.minimum(np.minimum(b, g), r)
    hi = np.maximum(np.maximum(b, g), r)
    # Shaded strokes: include the darker lower part of each digit, so glyph
    # widths stay constant (8-9 px) instead of splitting at the shading.
    green = (g >= 110) & (g > r + 60) & (g > b + 60)
    white = (lo >= 105) & (hi - lo < 50)
    # Maxed counts are yellow, shaded half about RGB 130,130,10 (2026-12-04:
    # 1327 on Basic and Chain read as None with the old r >= 140 rule).
    yellow = (r >= 110) & (g >= 110) & (np.abs(r - g) < 30) & (b * 2 < r)
    return green | white | yellow


def _glyphs(ink, lo, hi, band=False):
    """Split ink at empty columns into glyphs lo..hi px tall. All digits of a
    number share one top and bottom line, so with band=True (bomb counts;
    not the hud font, whose "/" is taller) every chunk is cropped to the
    median band first: bomb art touching a digit (Bomb of Plenty, Megabomb)
    falls away instead of making the glyph too tall."""
    cols = ink.any(axis=0)
    chunks, x = [], 0
    while x < len(cols):
        if cols[x]:
            start = x
            while x < len(cols) and cols[x]:
                x += 1
            rows = np.where(ink[:, start:x].any(axis=1))[0]
            chunks.append((start, x, int(rows.min()), int(rows.max())))
        x += 1
    sized = [c for c in chunks if lo <= c[3] - c[2] + 1 <= hi + 6]
    if band and len(sized) >= 2:
        top = int(np.median([c[2] for c in sized]))
        bottom = int(np.median([c[3] for c in sized]))
    else:
        top, bottom = None, None
    out = []
    for start, end, r0, r1 in chunks:
        if top is None or bottom - top + 1 < lo:
            if lo <= r1 - r0 + 1 <= hi:
                out.append(ink[r0:r1 + 1, start:end].astype(np.uint8))
            continue
        if (start, end, r0, r1) not in sized:
            continue  # e.g. the selected slot's yellow border (24 px tall)
        band = ink[top:bottom + 1, start:end]
        # re-split inside the band: art can bridge two digits above it
        bcols = band.any(axis=0)
        x = 0
        while x < len(bcols):
            if bcols[x]:
                s0 = x
                while x < len(bcols) and bcols[x]:
                    x += 1
                sub = band[:, s0:x]
                rows = np.where(sub.any(axis=1))[0]
                if lo <= rows.max() - rows.min() + 1 <= hi:
                    out.append(sub[rows.min():rows.max() + 1].astype(np.uint8))
            x += 1
    return out


def _classify(glyph, tpls):
    best, best_ch = 0.0, None
    h, w = glyph.shape
    for ch, variants in tpls.items():
        for tpl in variants:
            th, tw = tpl.shape
            if abs(tw - w) > 2 or abs(th - h) > 2:
                continue
            g = cv2.resize(glyph, (tw, th), interpolation=cv2.INTER_NEAREST)
            score = 1.0 - float(np.abs(g.astype(int) - tpl.astype(int)).mean())
            if score > best:
                best, best_ch = score, ch
    return best_ch, best


def read_text(img_bgr, roi, font="hud", min_score=0.8):
    """Characters in roi (x1, y1, x2, y2), or None when nothing or any
    glyph is unreadable."""
    if img_bgr is None or img_bgr.ndim != 3:
        return None
    x1, y1, x2, y2 = (int(v) for v in roi)
    area = img_bgr[max(0, y1):y2, max(0, x1):x2]
    if area.size == 0:
        return None
    lo, hi = _FONTS[font]
    tpls = _templates(font, yellow=(font == "cnt" and _mostly_yellow(area)))
    text = ""
    for glyph in _glyphs(_ink(area, font), lo, hi, band=(font == "cnt")):
        ch, score = _classify(glyph, tpls)
        if ch is None or score < min_score:
            return None
        text += ch
    return text or None


def read_int(img_bgr, roi, font="hud"):
    text = read_text(img_bgr, roi, font)
    return int(text) if text and text.isdigit() else None


_cut_cache = {}


def _cut_templates(yellow):
    """The cnt templates without their top row, trimmed to the ink left (a "7"
    loses its bar and gets narrower), as _glyphs trims a glyph."""
    if yellow not in _cut_cache:
        def cut(tpl):
            rest = tpl[1:]
            rows, cols = np.where(rest.any(axis=1))[0], np.where(rest.any(axis=0))[0]
            return rest[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
        _cut_cache[yellow] = {ch: [cut(t) for t in v] for ch, v in _templates("cnt", yellow).items()}
    return _cut_cache[yellow]


def read_int_cut_top(img_bgr, roi, min_score=0.8, min_margin=0.02):
    """A bomb charge count whose top pixel row is covered by the bomb's art
    (the Founders coin joins two digits there, so read_int never reads it).
    roi starts one row below the digits' top. Without that row a 3 and a 5 can
    score within 0.01 of each other: a digit that does not win by min_margin
    makes the whole read None, never a guess."""
    if img_bgr is None or img_bgr.ndim != 3:
        return None
    x1, y1, x2, y2 = (int(v) for v in roi)
    area = img_bgr[max(0, y1):y2, max(0, x1):x2]
    if area.size == 0:
        return None
    lo, hi = _FONTS["cnt"]
    tpls = _cut_templates(_mostly_yellow(area))
    text = ""
    for glyph in _glyphs(_ink(area, "cnt"), lo - 1, hi - 1, band=True):
        ranked = sorted(((_classify(glyph, {ch: v})[1], ch) for ch, v in tpls.items()), reverse=True)
        if ranked[0][0] < min_score or ranked[0][0] - ranked[1][0] < min_margin:
            return None
        text += ranked[0][1]
    return int(text) if text.isdigit() else None


def read_fraction(img_bgr, roi, font="hud"):
    """(level, max) from a box such as "55/171", or None."""
    text = read_text(img_bgr, roi, font)
    if not text or text.count("/") != 1:
        return None
    a, b = text.split("/")
    return (int(a), int(b)) if a.isdigit() and b.isdigit() else None


# HUD "XP 6.72t/7.07t" (after the XP label). With four significant digits
# (game option, 2026-12-28) "2.443e21/2.519e21" ends at x 377, past its box; the
# old right edge 360 cut it to "2.519e2". The miner sprite starts near x 398.
XP_ROI = (118, 40, 390, 80)
_SUFFIX = {"": 1.0, "k": 1e3, "m": 1e6, "b": 1e9, "t": 1e12}


def read_xp_text(img_bgr, roi=XP_ROI, min_score=0.8):
    """The HUD XP text such as "6.72t/7.07t" or "4.94e15/5.01e15", or None.
    The xp font is the hud digits plus the unit letters and the exponent "e"
    (13-18 px) and a 1-2 px decimal point."""
    if img_bgr is None or img_bgr.ndim not in (2, 3):
        return None   # grayscale works too (ink = brightness >= 170)
    x1, y1, x2, y2 = roi
    ink = _ink(img_bgr[y1:y2, x1:x2], "xp")
    cols = ink.any(axis=0)
    tpls = {ch: v for ch, v in _templates("xp").items() if ch != "."}
    text, x = "", 0
    while x < len(cols):
        if cols[x]:
            start = x
            while x < len(cols) and cols[x]:
                x += 1
            sub = ink[:, start:x]
            rows = np.where(sub.any(axis=1))[0]
            h = rows.max() - rows.min() + 1
            if h <= 3 and x - start <= 3:
                text += "."
            elif h >= 12:
                ch, score = _classify(sub[rows.min():rows.max() + 1].astype(np.uint8), tpls)
                if ch is None or score < min_score:
                    return None
                text += ch
        x += 1
    return text or None


def parse_amount(text):
    """"6.72t" -> 6.72e12, "378k" -> 378000.0, "4.94e15" -> 4.94e15; None
    when malformed. The letter units end at "t" (the next unit, about 1e15,
    has no template), so past ~999t the owner's game shows engineering
    notation (since 2026-12-06: "4.94e15/5.01e15")."""
    if not text:
        return None
    if "e" in text[1:-1]:
        mant, _, exp = text.partition("e")
        if not exp.isdigit():
            return None
        try:
            return float(mant) * 10.0 ** int(exp)
        except ValueError:
            return None
    suffix = text[-1] if text[-1].isalpha() else ""
    num = text[:-1] if suffix else text
    if suffix not in _SUFFIX:
        return None
    try:
        return float(num) * _SUFFIX[suffix]
    except ValueError:
        return None


def is_clipped(text):
    """True when an amount lost its end to the box edge ("2.519e2" or "52.50"
    of "2.519e21", "52.50e12"): the game's exponents are multiples of 3, and an
    amount with a point always carries an exponent or a unit letter. Such a
    prefix still parses, so a reader has to reject it. A cut inside the leading
    digits ("52" of "52.50e12") cannot be told from a whole number."""
    if "e" in (text or ""):
        exp = text.partition("e")[2]
        return not exp.isdigit() or int(exp) % 3 != 0
    return bool(text) and "." in text and not text[-1].isalpha()


GOLD_ROI = (540, 6, 670, 38)   # HUD gold balance "3.74e9" / "170e6" (left of the coin)


def read_gold(img_bgr, roi=GOLD_ROI):
    """The HUD gold balance as a float, or None (2026-12-09, gold economy
    data). Same pixel font as the XP text; its "e" sits one pixel lower in
    the doubled rows, hence the xp/e_gold.png variant."""
    text = read_xp_text(img_bgr, roi)
    if not text or "/" in text:
        return None
    return parse_amount(text)


def read_xp(img_bgr, roi=XP_ROI):
    """(xp, xp_needed) as floats from the HUD, or None (also when clipped)."""
    text = read_xp_text(img_bgr, roi)
    if not text or text.count("/") != 1 or any(is_clipped(s) for s in text.split("/")):
        return None
    a, b = (parse_amount(s) for s in text.split("/"))
    return (a, b) if a is not None and b is not None else None


# ------------------------------------------------------------------ cost lines
# The cost lines under an upgrade row ("3.04e6/101e3", "1.33e9/350e6"; owner
# 2026-12-15, Dwarf quest data) are the hud/xp digit shapes drawn at 16-19 px
# tall and 8-10 px wide, with the xp font's "e" (11-14 px) and "/" (21-24 px)
# and a 1-2 px decimal point. Two things defeat the hud path here:
#   - an unaffordable row dims its bar-cost line to a peak of ~128, and the
#     white gold line stays at 255: the hud ink threshold (any channel >= 170)
#     sees nothing at all in the dimmed line (every dimmed row read None);
#   - at these widths and heights the crisp 19 x 8 templates read the "8" as
#     a "0" (2026-12-15: 9 of 609 glyphs in the 6 Upgrades fixtures, all "8",
#     mostly the "11.8e12" and "840e9" lines), and there are no "."/"e"
#     templates in the hud font.
# So the cost font carries its own templates, one per character and glyph
# height, the mean of the game's instances (images/digits/cost/<char>_<height>.png,
# regenerated by tools/cut_cost_glyphs.py), and every glyph is compared on one
# grid from its own peak-relative brightness: a dimmed line reads like a bright
# one, and 16-19 px glyphs and their stroke widths compare directly.
COST_GRID = (20, 10)   # every cost glyph is resampled to this (height, width)
COST_INK = 0.4          # ink = brightness >= 0.4 of the box's own peak
COST_SOFT = 0.4         # grid blur that forgives sub-pixel stroke phase
COST_SHIFT = 1          # +-1 grid cell of slack: crop edges jitter one pixel
COST_MIN_SCORE = 0.85   # below this a glyph is unread (None), never a guess
# Glyph height classes: the gap between them is real in every frame (digits
# 16-19, the "e" 11-14, the "/" 21-24, the point 1-2), so the height picks the
# candidates and the templates only choose among them.
COST_CLASSES = (("digit", 15, 20), ("e", 6, 14), ("slash", 21, 40))
_cost_cache = {}


def _cost_prep(glyph):
    """A cost glyph on the common grid: normalised to its own peak, resampled
    and blurred, so that 16-19 px renders of the same digit compare."""
    g = glyph.astype(np.float32)
    g = g / max(float(g.max()), 1e-6)
    g = cv2.resize(g, (COST_GRID[1], COST_GRID[0]), interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(g, (0, 0), COST_SOFT)


def _cost_templates():
    """{"digit"|"e"|"slash": [(char, prepared template)]} from
    images/digits/cost/<char>_<height>.png: one greyscale glyph per character
    and glyph height, already on COST_GRID and blurred (the mean of the game's
    instances, tools/cut_cost_glyphs.py), so it is loaded as it is."""
    if not _cost_cache:
        for kind, _lo, _hi in COST_CLASSES:
            _cost_cache[kind] = []
        for p in sorted((_DIR / "cost").glob("*.png")):
            img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
            if img is None:
                continue
            ch = {"slash": "/", "dot": "."}.get(p.stem.split("_")[0], p.stem.split("_")[0])
            kind = "digit" if ch.isdigit() else ("slash" if ch == "/" else "e")
            _cost_cache[kind].append((ch, img.astype(np.float32) / 255.0))
    return _cost_cache


def _cost_norm(area):
    """The box's text brightness on 0..1 relative to its own background and
    peak, or None when there is no text: a dimmed (unaffordable) line peaks
    near 128 and a bright one at 255, and both normalise the same."""
    v = (area if area.ndim == 2 else area.max(axis=2)).astype(np.float32)
    bg, peak = float(np.median(v)), float(v.max())
    if peak - bg < 40:
        return None
    return np.clip((v - bg) / (peak - bg), 0.0, 1.0)


def _cost_chunks(norm):
    """Glyph crops of a normalised cost line, split at empty columns."""
    ink = norm >= COST_INK
    cols = ink.any(axis=0)
    out, x = [], 0
    while x < len(cols):
        if cols[x]:
            start = x
            while x < len(cols) and cols[x]:
                x += 1
            rows = np.where(ink[:, start:x].any(axis=1))[0]
            out.append(norm[rows.min():rows.max() + 1, start:x])
        x += 1
    return out


def _cost_class(glyph, tpls):
    """(char, score) of a cost glyph among the templates of its height class."""
    h = glyph.shape[0]
    kind = next((k for k, lo, hi in COST_CLASSES if lo <= h <= hi), None)
    if kind is None:
        return None, 0.0
    g = _cost_prep(glyph)
    gh, gw = g.shape
    pad_g = np.zeros((gh + 2 * COST_SHIFT, gw + 2 * COST_SHIFT), np.float32)
    pad_g[COST_SHIFT:COST_SHIFT + gh, COST_SHIFT:COST_SHIFT + gw] = g
    best, best_ch = 0.0, None
    for ch, tpl in tpls[kind]:
        for dy in range(-COST_SHIFT, COST_SHIFT + 1):
            for dx in range(-COST_SHIFT, COST_SHIFT + 1):
                pad_t = np.zeros_like(pad_g)
                pad_t[COST_SHIFT + dy:COST_SHIFT + dy + gh,
                      COST_SHIFT + dx:COST_SHIFT + dx + gw] = tpl
                score = 1.0 - float(np.abs(pad_t - pad_g).mean())
                if score > best:
                    best, best_ch = score, ch
    return best_ch, best


def read_cost_text(img_bgr, roi, min_score=COST_MIN_SCORE):
    """The cost line in roi ("1.33e9/350e6", "0/1615", "3.04e6/101e3"), or
    None when the box is empty or any glyph is unread (a wrong number is worse
    than a missing one: the caller records None, never 0)."""
    if img_bgr is None or img_bgr.ndim != 3:
        return None
    x1, y1, x2, y2 = (int(v) for v in roi)
    area = img_bgr[max(0, y1):y2, max(0, x1):x2]
    if area.size == 0:
        return None
    norm = _cost_norm(area)
    if norm is None:
        return None
    tpls = _cost_templates()
    text = ""
    for glyph in _cost_chunks(norm):
        if glyph.shape[0] <= 3 and glyph.shape[1] <= 4:
            text += "."
            continue
        ch, score = _cost_class(glyph, tpls)
        if ch is None or score < min_score:
            return None
        text += ch
    return text or None
