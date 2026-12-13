# core/digit_reader.py - read numbers drawn in the game's pixel fonts
"""Read short numbers (gems, level boxes such as "55/171", bomb charge counts)
from colour screenshots at 900 x 1600 without OCR libraries.

Two fonts, each with binary glyph templates under images/digits/<font>/:
  hud  - 19 px tall white digits on dark boxes (HUD gems, Upgrades level
         boxes); ink = any channel >= 170.
  cnt  - 16 px tall bomb charge counts drawn over the bomb artwork in green
         (free Cherry charges pending), white or yellow (at the cap).
  floor - the "Floor NN" line of the floor-change banner: the hud font's
         shapes, but each digit comes 8 or 9 px wide (both are templates).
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


def read_fraction(img_bgr, roi, font="hud"):
    """(level, max) from a box such as "55/171", or None."""
    text = read_text(img_bgr, roi, font)
    if not text or text.count("/") != 1:
        return None
    a, b = text.split("/")
    return (int(a), int(b)) if a.isdigit() and b.isdigit() else None


XP_ROI = (118, 40, 360, 80)   # HUD "XP 6.72t/7.07t" (after the XP label)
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
    """(xp, xp_needed) as floats from the HUD, or None."""
    text = read_xp_text(img_bgr, roi)
    if not text or text.count("/") != 1:
        return None
    a, b = (parse_amount(s) for s in text.split("/"))
    return (a, b) if a is not None and b is not None else None
