"""Cut the Archaeology glyph templates (core/mono_text.py) from labelled frames.

Each label is a frame in tests/data/archaeology/, a region holding one or
more text lines, the font, and the exact text of each line. A line whose
glyph count differs from its text (spaces left out) is reported and skipped.
A glyph is saved only when no template of the same character already scores
DEDUP against it, so the set stays small. Run again after adding labels:

  uv run python tools/cut_arch_glyphs.py            # cut, then check every label
  uv run python tools/cut_arch_glyphs.py --check    # only check (no writes)

The check reads every label with the saved templates and prints any line
that does not read back exactly.
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import mono_text  # noqa: E402

DATA = ROOT / "tests" / "data" / "archaeology"
DEDUP = 0.92

POPUP_LEFT = ["Archaeology Level: 44", "Highest Stage: 15", "Max Stamina: 170", "Current Stamina: 145",
              "Damage: 118", "Armor Penetration: 61", "Atk Speed: 1/sec", "Crit Chance: 50.25%",
              "Crit Damage: 2.01x", "Super Crit Chance: 5.60%", "Super Crit Damage: 2x",
              "Ability Instacharge: 0%", "Gold Crosshair Chance: 10.50%", "Gold Crosshair Multi: 3x"]
POPUP_RIGHT = ["Exp Gain: 1.92x", "Fragment Gain: 2.55x", "Exp Mod Chance: 4.20%", "Exp Mod Gain: 3x",
               "Loot Mod Chance: 9.75%", "Loot Mod Gain: 5x", "Speed Mod Chance: 4.80%", "Speed Mod Gain: +10",
               "Speed Mod Atk Rate: 2x", "Stamina Mod Chance: 5.25%", "Stamina Mod Gain: +5"]


def _panel(top, lines, box):
    """An unlocked upgrade row: description panel at `top` (features/archaeology.py geometry)."""
    return [((184, top + 4, 636, top + 124), "large", lines), ((668, top - 8, 794, top + 31), "large", [box])]


def _header(values):
    xs = (247, 394, 541, 689)
    out = [((x, 115, x + 86, 150), "small", [v]) for x, v in zip(xs, values)]
    out += [((x, 165, x + 86, 200), "small", ["0"]) for x in xs]
    return out


LABELS = {
    "popup": [((98, 220, 447, 740), "small", POPUP_LEFT), ((484, 220, 845, 740), "small", POPUP_RIGHT)],
    "upgrades_open": _header(("89.90", "76.62", "38.26", "1.51"))
    + _panel(325, ["Max Stamina +2,", "Stamina Mod Chance +0.05%", "+2/+0.05% > +4/+0.10%"], "1/48")
    + _panel(515, ["Archaeology Exp Gain +5%,", "Exp Mod Chance +0.05%", "+0%/+0% > +5%/+0.05%"], "0/25")
    + _panel(705, ["Fragment Gain +2%,", "Loot Mod Chance +0.05%", "+6%/+0.15% > +8%/+0.20%"], "3/25")
    + _panel(895, ["Flat Damage +2,", "Super Crit Chance +0.35%", "+32/+5.60% > +34/+5.95%"], "16/25")
    + _panel(1085, ["Archaeology Exp Gain +3%,", "Fragment Gain +2%", "+42%/+28% > +45%/+30%"], "14/20"),
    "popup_closed": _header(("89.96", "76.68", "38.26", "1.51")),
    "upgrades_bottom": _header(("90.03", "76.79", "38.26", "1.51"))
    + _panel(358, ["Flurry Stamina Gain +1,", "Flurry Cooldown -1s", "+1/-1s > +2/-2s"], "1/10")
    + _panel(548, ["Max Stamina +4,", "Stamina Mod Gain +1", "+8/+2 > +12/+3"], "2/5")
    + [((205, 752, 695, 850), "large", ["Highest Stage 17 To Unlock"]),
       ((205, 942, 695, 1040), "large", ["Highest Stage 18 To Unlock"]),
       ((205, 1132, 695, 1230), "large", ["Highest Stage 20 To Unlock"])],
    "upgrades_top": [((340, 230, 585, 262), "large", ["Stat Points: 0"])]
    + [((170, 302 + 200 * i, 330, 331 + 200 * i), "large", [name])
       for i, name in enumerate(("Strength", "Agility", "Perception", "Intellect", "Luck"))]
    + [((232, 382 + 200 * i, 269, 411 + 200 * i), "large", [v]) for i, v in enumerate(("3", "2", "18", "0", "21"))],
}


def _line_rois(img, roi, n):
    if n == 1:
        return [roi]
    x1, _, x2, _ = roi
    return [(x1, y1, x2, y2) for y1, y2 in mono_text.text_lines(img, roi)]


def _save(font, ch, glyph, dy):
    folder = mono_text.GLYPH_DIR / font
    folder.mkdir(parents=True, exist_ok=True)
    index_path = folder / "index.json"
    index = json.loads(index_path.read_text()) if index_path.is_file() else {}
    n = sum(1 for meta in index.values() if meta["ch"] == ch)
    name = f"{ord(ch):04x}_{n:02d}.png"
    cv2.imwrite(str(folder / name), np.round(glyph * 255).astype(np.uint8))
    index[name] = {"ch": ch, "dy": int(dy)}
    index_path.write_text(json.dumps(index, indent=1, sort_keys=True) + "\n")
    mono_text.clear_cache()


def cut():
    added = 0
    for frame, labels in LABELS.items():
        img = cv2.imread(str(DATA / f"{frame}.png"))
        for roi, font, texts in labels:
            rois = _line_rois(img, roi, len(texts))
            if len(rois) != len(texts):
                print(f"{frame} {roi}: {len(rois)} lines, expected {len(texts)}; skipped")
                continue
            for line_roi, text in zip(rois, texts):
                chars = text.replace(" ", "")
                gs = mono_text.glyphs(img, line_roi)
                if len(gs) != len(chars):
                    print(f"{frame} {line_roi} {text!r}: {len(gs)} glyphs, expected {len(chars)}; skipped")
                    continue
                for ch, g in zip(chars, gs):
                    same = [t for t in mono_text.templates(font) if t[0] == ch]
                    if any(mono_text.classify(g, [t])[1] >= DEDUP for t in same):
                        continue
                    _save(font, ch, g["patch"], g["dy"])
                    added += 1
    print(f"{added} glyph template(s) added")


def check():
    bad = 0
    for frame, labels in LABELS.items():
        img = cv2.imread(str(DATA / f"{frame}.png"))
        for roi, font, texts in labels:
            rois = _line_rois(img, roi, len(texts))
            for line_roi, text in zip(rois, texts):
                got, score = mono_text.read_line(img, line_roi, font)
                if got != text:
                    bad += 1
                    print(f"MISMATCH {frame} {line_roi}: {got!r} != {text!r} (worst {score:.3f})")
    print("all labels read back exactly" if not bad else f"{bad} line(s) differ")
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only read every label back")
    args = ap.parse_args()
    if not args.check:
        cut()
    sys.exit(1 if check() else 0)


if __name__ == "__main__":
    main()
