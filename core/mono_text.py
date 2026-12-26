# core/mono_text.py - read lines of the game's monospaced pixel font
"""Read whole lines of text ("Archaeology Level: 44", "Max Stamina +2,",
"1/48") from colour screenshots at 900 x 1600, without OCR libraries.

The game draws its menus in one monospaced pixel font at a few sizes. Every
character is a separate run of ink columns, so a line splits into glyphs at
empty columns (the same idea as core/digit_reader.py, which reads digits
only). Each glyph is cut to its tight ink box and compared with labelled
templates of similar size and the same position against the line's
baseline (`dy`: the glyph's bottom row minus the baseline, so "," and "'"
or "p" and "P" stay apart). A glyph that matches nothing well enough reads
as "?"; callers decide whether a "?" makes the read unusable.

Templates: images/workflows/archaeology/glyphs/<font>/, one greyscale PNG
per sample named <code point hex>_dy<+n>_<nn>.png, e.g. 0041_dy+0_00.png for
"A" (the code point, because macOS file names ignore case; no index file,
because .gitignore drops every *.json). They are cut from
labelled frames by tools/cut_arch_glyphs.py. Fonts:
  small - the Archaeology stats popup (16 px capitals) and the fragment
          balances in the header (17 px), pitch about 12 px;
  large - the upgrade descriptions, level boxes, stat names and values
          (18-19 px capitals), pitch 15 px.
Built 2026-12-20 for features/archaeology.py.

templates() memoises per font in `_cache` and nothing in the bot invalidates
it (the only clear_cache() caller is tools/cut_arch_glyphs.py), so a new
template file is a silent no-op for a font the running process has already
loaded: **deploying a glyph change means restarting the bot**, not just
copying the PNG (2026-12-26, PR #182). Every other image template in this
repo is re-read per match; this one is not.
"""
from pathlib import Path

import cv2
import numpy as np

GLYPH_DIR = Path(__file__).resolve().parents[1] / "images" / "workflows" / "archaeology" / "glyphs"
PITCH = {"small": 11.8, "large": 15.0}
INK_DELTA = 45          # ink: brighter than the area's median by this much
MIN_SCORE = 0.80
_cache = {}


def _gray(img):
    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def _area(img, roi):
    x1, y1, x2, y2 = (int(v) for v in roi)
    h, w = img.shape[:2]
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
    if x2 <= x1 or y2 <= y1:
        return None, 0, 0
    return _gray(img)[y1:y2, x1:x2].astype(np.float32), x1, y1


def _norm(area, delta):
    """(ink mask, brightness on 0..1 between background and text)."""
    bg = float(np.median(area))
    ink = area > bg + delta
    if not ink.any():
        return ink, np.zeros_like(area)
    fg = float(np.percentile(area[ink], 90))
    scale = max(fg - bg, 1.0)
    return ink, np.clip((area - bg) / scale, 0.0, 1.0)


def text_lines(img, roi, delta=INK_DELTA, min_height=6, min_gap=2):
    """Bands (y1, y2) in screen rows of the text lines in roi, top to bottom:
    rows with ink, split at runs of at least `min_gap` empty rows."""
    area, x0, y0 = _area(img, roi)
    if area is None:
        return []
    ink, _ = _norm(area, delta)
    rows = ink.any(axis=1)
    bands, y = [], 0
    while y < len(rows):
        if rows[y]:
            start, gap = y, 0
            end = y
            while y < len(rows) and gap < min_gap:
                if rows[y]:
                    end, gap = y, 0
                else:
                    gap += 1
                y += 1
            if end - start + 1 >= min_height:
                bands.append((y0 + start, y0 + end + 1))
        else:
            y += 1
    return bands


def glyphs(img, roi, delta=INK_DELTA):
    """The glyphs of one text line in roi: dicts with x (left, screen px),
    w, h, dy (bottom minus the baseline) and patch (0..1 brightness)."""
    area, x0, y0 = _area(img, roi)
    if area is None:
        return []
    ink, norm = _norm(area, delta)
    cols = ink.any(axis=0)
    out, x = [], 0
    while x < len(cols):
        if not cols[x]:
            x += 1
            continue
        start = x
        while x < len(cols) and cols[x]:
            x += 1
        rows = np.where(ink[:, start:x].any(axis=1))[0]
        r0, r1 = int(rows.min()), int(rows.max())
        out.append({"x": x0 + start, "w": x - start, "top": r0, "bottom": r1, "h": r1 - r0 + 1,
                    "patch": norm[r0:r1 + 1, start:x]})
    if not out:
        return out
    tall = max(g["h"] for g in out)
    base = int(np.median([g["bottom"] for g in out if g["h"] >= 0.5 * tall]))
    for g in out:
        g["dy"] = g["bottom"] - base
    return out


def templates(font):
    """[(char, patch, dy)] for `font` (cached)."""
    if font not in _cache:
        folder = GLYPH_DIR / font
        out = []
        for path in sorted(folder.glob("*_dy*_*.png")):
            code, dy, _n = path.stem.split("_")
            img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if img is not None:
                out.append((chr(int(code, 16)), img.astype(np.float32) / 255.0, int(dy[2:])))
        _cache[font] = out
    return _cache[font]


def clear_cache():
    _cache.clear()


def classify(glyph, tpls):
    """(char, score) of the best template of similar size and baseline
    position, or ("?", best score) when none reaches MIN_SCORE."""
    h, w = glyph["h"], glyph["w"]
    best, best_score = "?", 0.0
    for ch, tpl, dy in tpls:
        th, tw = tpl.shape
        if abs(h - th) > max(2, round(0.15 * th)) or abs(w - tw) > max(2, round(0.2 * tw)):
            continue
        if abs(glyph["dy"] - dy) > 2:
            continue
        patch = glyph["patch"]
        if patch.shape != tpl.shape:
            patch = cv2.resize(patch, (tw, th), interpolation=cv2.INTER_AREA)
        score = 1.0 - float(np.mean(np.abs(patch - tpl)))
        if score > best_score:
            best, best_score = ch, score
    return (best if best_score >= MIN_SCORE else "?"), best_score


def read_line(img, roi, font, delta=INK_DELTA):
    """(text, worst glyph score) of the single text line in roi; spaces from
    the gaps between glyph centres (the font is monospaced). ("", 0.0) when
    the roi holds no ink. Unknown glyphs read as "?"."""
    if img is None:
        return "", 0.0
    gs = glyphs(img, roi, delta)
    if not gs:
        return "", 0.0
    tpls = templates(font)
    pitch = PITCH[font]
    text, worst, prev = [], 1.0, None
    for g in gs:
        ch, score = classify(g, tpls)
        centre = g["x"] + g["w"] / 2.0
        if prev is not None:
            spaces = int(round((centre - prev) / pitch)) - 1
            text.append(" " * max(0, spaces))
        text.append(ch)
        worst = min(worst, score)
        prev = centre
    return "".join(text), worst


def read_block(img, roi, font, delta=INK_DELTA):
    """[(text, score, (y1, y2))] for every text line in roi."""
    x1, _y1, x2, _y2 = roi
    out = []
    for y1, y2 in text_lines(img, roi, delta):
        text, score = read_line(img, (x1, y1, x2, y2), font, delta)
        out.append((text, score, (y1, y2)))
    return out


# ---------------------------------------------------------------- read_text

LABEL_COLOR = (25, 20, 15)        # BGR of the dark label panels
LABEL_TOLERANCE = 6               # per channel
LABEL_THIN_OPEN = (1, 9)          # rows x cols: removes the tooltip's thin frame
LABEL_CLOSE = (5, 31)             # rows x cols: bridges glyphs into one label
LABEL_MIN_SIZE = (40, 18)         # width x height below which a component is noise
LABEL_INSET = (3, 1, 3, 1)        # left, top, right, bottom inset when reading a box
FONTS = ("large", "small")


def _clamped_roi(img, roi):
    """roi clipped to img as (x1, y1, x2, y2), or None when it is empty."""
    if img is None or roi is None:
        return None
    try:
        x1, y1, x2, y2 = (int(v) for v in roi)
    except (TypeError, ValueError, OverflowError):
        return None
    h, w = img.shape[:2]
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2, y2


def _rect_list(roi):
    """The caller's roi as a plain list of ints for the result."""
    if roi is None:
        return []
    try:
        return [int(v) for v in roi]
    except (TypeError, ValueError, OverflowError):
        return []


def label_boxes(img, roi):
    """(x1, y1, x2, y2) boxes of the dark label panels inside roi, sorted top
    to bottom then left to right. A label is background colour LABEL_COLOR
    within LABEL_TOLERANCE; components smaller than LABEL_MIN_SIZE are noise.
    """
    box = _clamped_roi(img, roi)
    if box is None or img.ndim != 3:
        return []
    x1, y1, x2, y2 = box
    area = img[y1:y2, x1:x2]
    diff = np.abs(area.astype(np.int16) - np.array(LABEL_COLOR, dtype=np.int16))
    mask = (diff <= LABEL_TOLERANCE).all(axis=2).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    # The tooltip's thin dark outer frame would be glued to the label beside
    # it by the wide close below; a 1-row x 9-column opening removes it, while
    # the solid label rows above and below the text keep their full width.
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones(LABEL_THIN_OPEN, np.uint8))
    # Pad with zeros so closing cannot grow a box to the edge of roi.
    pad = max(LABEL_CLOSE) // 2 + 1
    padded = cv2.copyMakeBorder(mask, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
    closed = cv2.morphologyEx(padded, cv2.MORPH_CLOSE, np.ones(LABEL_CLOSE, np.uint8))
    closed = closed[pad:pad + mask.shape[0], pad:pad + mask.shape[1]]
    count, labels = cv2.connectedComponents(closed, connectivity=8)
    boxes = []
    for i in range(1, count):
        # The box comes from the component's pixels in the original mask, not
        # from the closed shape, so it is the label itself and not its growth.
        ys, xs = np.where((mask > 0) & (labels == i))
        if len(xs) == 0:
            continue
        bx1, by1 = int(xs.min()), int(ys.min())
        bx2, by2 = int(xs.max()) + 1, int(ys.max()) + 1
        if bx2 - bx1 < LABEL_MIN_SIZE[0] or by2 - by1 < LABEL_MIN_SIZE[1]:
            continue
        boxes.append((x1 + bx1, y1 + by1, x1 + bx2, y1 + by2))
    return sorted(boxes, key=lambda b: (b[1], b[0]))


def _ranked(glyph, tpls):
    """(char, score, best, second, second_score, margin) for one glyph.

    `best` is the best template's character even when it does not reach
    MIN_SCORE (so `char` is "?"); `second` is the best character different
    from `best`, or None. The same size and dy filters as classify apply.
    """
    h, w = glyph["h"], glyph["w"]
    by_char = {}
    for ch, tpl, dy in tpls:
        th, tw = tpl.shape
        if abs(h - th) > max(2, round(0.15 * th)) or abs(w - tw) > max(2, round(0.2 * tw)):
            continue
        if abs(glyph["dy"] - dy) > 2:
            continue
        patch = glyph["patch"]
        if patch.shape != tpl.shape:
            patch = cv2.resize(patch, (tw, th), interpolation=cv2.INTER_AREA)
        score = 1.0 - float(np.mean(np.abs(patch - tpl)))
        if score > by_char.get(ch, -1.0):
            by_char[ch] = score
    if not by_char:
        return "?", 0.0, None, None, 0.0, 0.0
    ranked = sorted(by_char.items(), key=lambda item: item[1], reverse=True)
    best, score = ranked[0]
    char = best if score >= MIN_SCORE else "?"
    if len(ranked) > 1:
        second, second_score = ranked[1]
    else:
        second, second_score = None, 0.0
    return char, score, best, second, float(second_score), score - float(second_score)


def _line_detail(img, roi, font, delta=INK_DELTA):
    """One line, same text as read_line for `font`, with every glyph's score,
    best/second candidates and margin."""
    gs = glyphs(img, roi, delta)
    tpls = templates(font)
    pitch = PITCH[font]
    parts, records, prev = [], [], None
    total = 0.0
    for g in gs:
        char, score, best, second, second_score, margin = _ranked(g, tpls)
        centre = g["x"] + g["w"] / 2.0
        if prev is not None:
            parts.append(" " * max(0, int(round((centre - prev) / pitch)) - 1))
        parts.append(char)
        records.append({"x": int(g["x"]), "char": char, "score": float(score),
                        "best": best, "second": second,
                        "second_score": float(second_score), "margin": float(margin)})
        total += score
        prev = centre
    scores = [r["score"] for r in records]
    return {"text": "".join(parts), "font": font,
            "worst_score": float(min(scores)) if scores else 0.0,
            "mean_score": float(total / len(scores)) if scores else 0.0,
            "unknown": sum(1 for r in records if r["char"] == "?"),
            "glyphs": records}


def read_text(img, roi, font="auto", snap=True):
    """Read the text lines in roi with the monospaced font, snapping to the
    dark label boxes inside roi first (Cards tooltips and similar panels).

    With snap, each label box found by label_boxes() is read inset by
    LABEL_INSET; if no box is found, roi itself is read and `snapped` is
    False. font is "large", "small" or "auto" (both, keeping the read with
    fewer "?", then the higher mean glyph score). Anything else raises
    ValueError.

    Returns a dict: text (lines joined with "\\n"), worst_score, unknown (the
    number of "?"), snapped, rect (roi as given), and lines; each line has
    text, font, worst_score, box (the screen area read) and glyphs. Each
    glyph record has x, char, score, best, second, second_score and margin
    (score - second_score); `second` is the best different character.

    A "?" usually means the crop, not the font, so tighten the rectangle
    first. A wrong character can score above MIN_SCORE, so look at `margin`
    as well, though a letter with no template at all can still win by a
    clear margin.
    """
    if font not in ("auto",) + FONTS:
        raise ValueError(f"font: expected 'auto', 'large' or 'small', got {font!r}")
    rect = _rect_list(roi)
    empty = {"text": "", "worst_score": 0.0, "unknown": 0, "snapped": False,
             "rect": rect, "lines": []}
    box = _clamped_roi(img, roi)
    if box is None:
        return empty
    boxes = label_boxes(img, roi) if snap else []
    regions = []
    if boxes:
        for bx1, by1, bx2, by2 in boxes:
            x1, y1 = bx1 + LABEL_INSET[0], by1 + LABEL_INSET[1]
            x2, y2 = bx2 - LABEL_INSET[2], by2 - LABEL_INSET[3]
            if x2 <= x1 or y2 <= y1:
                continue
            for ly1, ly2 in text_lines(img, (x1, y1, x2, y2)):
                regions.append((x1, ly1, x2, ly2))
        snapped = True
    else:
        x1, y1, x2, y2 = box
        for ly1, ly2 in text_lines(img, (x1, y1, x2, y2)):
            regions.append((x1, ly1, x2, ly2))
        snapped = False
    fonts = FONTS if font == "auto" else (font,)
    lines = []
    for region in regions:
        details = [_line_detail(img, region, f) for f in fonts]
        picked = (details[0] if len(details) == 1
                  else min(details, key=lambda d: (d["unknown"], -d["mean_score"])))
        lines.append({"text": picked["text"], "font": picked["font"],
                      "worst_score": picked["worst_score"],
                      "box": [int(v) for v in region], "glyphs": picked["glyphs"]})
    scores = [g["score"] for line in lines for g in line["glyphs"]]
    return {"text": "\n".join(line["text"] for line in lines),
            "worst_score": float(min(scores)) if scores else 0.0,
            "unknown": sum(1 for line in lines for g in line["glyphs"] if g["char"] == "?"),
            "snapped": snapped, "rect": rect, "lines": lines}
