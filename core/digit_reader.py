# core/digit_reader.py - read numbers drawn in the game's pixel fonts
"""Read short numbers (gems, level boxes such as "55/171", bomb charge counts)
from colour screenshots at 900 x 1600 without OCR libraries.

Two fonts, each with binary glyph templates under images/digits/<font>/:
  hud  - 19 px tall white digits on dark boxes (HUD gems, Upgrades level
         boxes); ink = any channel >= 170.
  cnt  - 16 px tall bomb charge counts drawn over the bomb artwork in green
         (free Cherry charges pending), white or yellow (at the cap).
Ink pixels are split into glyphs at empty columns; each glyph is compared
with every template of similar width. A glyph that matches nothing well makes
the whole read fail (None) rather than guess. Built 2026-12-03 from labelled
frames (see docs/AUTOPLAY.md, Metrics).
"""
from pathlib import Path

import cv2
import numpy as np

_DIR = Path(__file__).resolve().parents[1] / "images" / "digits"
_FONTS = {"hud": (17, 24), "cnt": (14, 17)}  # accepted glyph heights
_cache = {}


def _templates(font):
    """{char: [binary template, ...]}; "6_box.png" is a second template for
    "6" (the contract level boxes draw the same font one pixel smaller)."""
    if font not in _cache:
        tpls = {}
        for p in sorted((_DIR / font).glob("*.png")):
            img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
            if img is not None:
                ch = {"slash": "/"}.get(p.stem.split("_")[0], p.stem.split("_")[0])
                tpls.setdefault(ch, []).append((img > 127).astype(np.uint8))
        _cache[font] = tpls
    return _cache[font]


def _ink(area, font):
    if font == "hud":
        return area.max(axis=2) >= 170
    b, g, r = (area[..., i].astype(int) for i in range(3))
    lo = np.minimum(np.minimum(b, g), r)
    hi = np.maximum(np.maximum(b, g), r)
    # Shaded strokes: include the darker lower part of each digit, so glyph
    # widths stay constant (8-9 px) instead of splitting at the shading.
    green = (g >= 110) & (g > r + 60) & (g > b + 60)
    white = (lo >= 105) & (hi - lo < 50)
    yellow = (r >= 140) & (g >= 120) & (b < r - 60)
    return green | white | yellow


def _glyphs(ink, lo, hi):
    cols = ink.any(axis=0)
    out, x = [], 0
    while x < len(cols):
        if cols[x]:
            start = x
            while x < len(cols) and cols[x]:
                x += 1
            sub = ink[:, start:x]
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
    tpls = _templates(font)
    text = ""
    for glyph in _glyphs(_ink(area, font), lo, hi):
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
