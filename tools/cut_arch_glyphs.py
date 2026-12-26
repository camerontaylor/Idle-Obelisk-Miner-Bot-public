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

New characters from a live read: when arch_read meets a glyph it has no
template for, it saves the frames it read to temp/archaeology/frames/<time>/
with read.json (the rows read, with "?" for unknown glyphs, and the panel tops
of every frame). Cut the row straight from such a frame, giving the panel top
from read.json and the row's exact text, one argument per line (description
lines, then the effect line), and its level box:

  uv run python tools/cut_arch_glyphs.py --frame temp/archaeology/frames/<time>/list_04.png \
      --panel 1020 --lines "Quake Attacks +1," "Quake Cooldown -2s" "+0/0s > +1/-2s" --box 0/10

Then copy that frame to tests/data/archaeology/ and add the same row to
LABELS below (_panel(top, lines, box)), so the check keeps covering it. A
value box (e.g. a stat) is a plain (roi, "large", [text]) label; see
"upgrades_top_s20".
"""
import argparse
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


# Stage 49 popup (2026-12-26 20:29:33 read): the first frame with the two Ultra
# lines, which had no "U" template in the small font and read as "Dltra"/"Hltra".
POPUP_S49_LEFT = ["Archaeology Level: 62", "Highest Stage: 49", "Max Stamina: 463",
                  "Current Stamina: 355", "Damage: 342", "Armor Penetration: 271",
                  "Atk Speed: 2/sec", "Crit Chance: 60.25%", "Crit Damage: 3.01x",
                  "Super Crit Chance: 12.60%", "Super Crit Damage: 2.80x",
                  "Ultra Crit Chance: 11%", "Ultra Crit Damage: 3x",
                  "Ability Instacharge: 3.90%", "Gold Crosshair Chance: 12.50%",
                  "Gold Crosshair Multi: 3x"]
POPUP_S49_RIGHT = ["Exp Gain: 3.15x", "Fragment Gain: 3.20x", "Exp Mod Chance: 5.60%",
                   "Exp Mod Gain: 3.30x", "Loot Mod Chance: 13.05%", "Loot Mod Gain: 5x",
                   "Speed Mod Chance: 6.20%", "Speed Mod Gain: +25",
                   "Speed Mod Atk Rate: 2x", "Stamina Mod Chance: 7.45%",
                   "Stamina Mod Gain: +8"]

LABELS = {
    # The Cards page's "Archaeology" section title. Its glyphs render
    # differently from the row text every other label was cut from: with 5
    # stored "o" variants the reader still returned "Archaeulugy", losing both
    # o's to u. Not a missing character - a rendering the stored variants do
    # not cover, which is the same fault as a card template cut from one level.
    # Needed because scroll_until wanted to search list text and could not.
    "cards_arch_heading": [((30, 704, 420, 748), "large", ["Archaeology"])],
    "popup_s49": [((98, 220, 447, 745), "small", POPUP_S49_LEFT),
                  ((484, 220, 845, 745), "small", POPUP_S49_RIGHT)],
    # Stage 49 Upgrades list (2026-12-26 20:29:33 read, list_03). Rows 38 and
    # 39 are the two whose text reaches into the panel colour strips; row 39's
    # leading "A" also had no large-font template that matched it.
    "upgrades_s49": _panel(412, ["Super Crit Chance +0.35%,", "Ultra Crit Chance +1%",
                                 "+3.85%/+11% > +4.20%/+12%"], "11/20")
    + _panel(602, ["Exp Mod Gain +0.10x,", "Exp Mod Chance +0.10%",
                   "+0.30x/+0.30% > +0.40x/+0.40%"], "3/20")
    + _panel(792, ["Ability Instacharge Ch. +0.30%,", "Maximum Stamina +4",
                   "+0.90%/+12 > +1.20%/+16"], "3/20")
    + _panel(982, ["Fragment Gain 1.25x", "+0x > +0.25x"], "0/1"),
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
    # First read after stage 20 (live frames 2026-12-20 13:55): split 4/4/23/0/13, rows 23 and 28-31.
    "upgrades_top_s20": [((340, 230, 585, 262), "large", ["Stat Points: 0"])]
    + [((170, 300 + 200 * i, 330, 329 + 200 * i), "large", [name])
       for i, name in enumerate(("Strength", "Agility", "Perception", "Intellect", "Luck"))]
    + [((232, 380 + 200 * i, 269, 409 + 200 * i), "large", [v]) for i, v in enumerate(("4", "4", "23", "0", "13"))],
    # Level 60 / stage 44 (2026-12-26): the stat values after the owner set
    # 12/7/16/0/25 by hand. Perception's "6" read as "?" at 0.796 against
    # MIN_SCORE 0.80 - it is drawn one ink column narrower than the three
    # templates cut at stage 20 - which aborted every arch_apply run.
    # (the "Stat Points" line is covered by upgrades_top_s20; this frame draws
    # it against the header art, which puts extra ink in the same row)
    "upgrades_top_s44": [((170, 302 + 200 * i, 330, 331 + 200 * i), "large", [name])
       for i, name in enumerate(("Strength", "Agility", "Perception", "Intellect", "Luck"))]
    + [((232, 382 + 200 * i, 269, 411 + 200 * i), "large", [v])
       for i, v in enumerate(("12", "7", "16", "0", "25"))],
    "upgrades_s20": _panel(260, ["Max Stamina +4,", "Stamina Mod Gain +1", "+8/+2 > +12/+3"], "2/5")
    + _panel(450, ["Archaeology Exp Gain +5%,", "Maximum Stamina +1%", "+0%/+0% > +5%/+1%"], "0/15")
    + _panel(640, ["Armor Penetration +2%,", "Ability Cooldowns -1s", "+0%/0s > +2%/-1s"], "0/10")
    + _panel(830, ["Crit Damage +2%,", "Super Crit Damage +2%", "+0%/+0% > +2%/+2%"], "0/20")
    + _panel(1020, ["Quake Attacks +1,", "Quake Cooldown -2s", "+0/0s > +1/-2s"], "0/10")
    + [((205, 1232, 695, 1330), "large", ["Highest Stage 22 To Unlock"])],
    # Level box "19/25" (live frames 2026-12-21 20:33): its "9" read as "0" on the second frame.
    "upgrades_box19_a": _panel(827, ["Flat Damage +2,", "Super Crit Chance +0.35%", "+38/+6.65% > +40/+7%"], "19/25"),
    "upgrades_box19_b": _panel(253, ["Flat Damage +2,", "Super Crit Chance +0.35%", "+38/+6.65% > +40/+7%"], "19/25"),
    # The three Cards tooltips (tests/data/agent_jobs/): the name line and
    # both bonus boxes, read inside their dark label boxes. On leg2 and myth2
    # the Gilded lines are dimmed; the missing templates (B, E, H, m, d) made
    # "Card Bonus:" read "Card 8onus:" and the Gilded lines lose glyphs.
    "tests/data/agent_jobs/cards_tooltip_leg2_standard.png": [
        ((61, 210, 600, 233), "large", ["Standard Tier 2 Legendary Arch Card"]),
        ((171, 249, 569, 311), "large", ["Card Bonus:", "-10% Health, +10% Exp/Loot"]),
        ((171, 319, 569, 381), "large", ["Gilded Bonus:", "-20% Health, +20% Exp/Loot"]),
    ],
    "tests/data/agent_jobs/cards_tooltip_myth2_standard.png": [
        ((61, 210, 554, 233), "large", ["Standard Tier 2 Mythic Arch Card"]),
        ((171, 249, 569, 311), "large", ["Card Bonus:", "-10% Health, +10% Exp/Loot"]),
        ((171, 319, 569, 381), "large", ["Gilded Bonus:", "-20% Health, +20% Exp/Loot"]),
    ],
    "tests/data/agent_jobs/cards_tooltip_leg1_polychrome.png": [
        ((61, 210, 630, 233), "large", ["Polychrome Tier 1 Legendary Arch Card"]),
        ((171, 249, 569, 311), "large", ["Gilded Bonus:", "-20% Health, +20% Exp/Loot"]),
        ((171, 319, 569, 381), "large", ["Polychrome Bonus:", "-50% Health, +50% Exp/Loot"]),
    ],
}


def _line_rois(img, roi, n):
    if n == 1:
        return [roi]
    x1, _, x2, _ = roi
    return [(x1, y1, x2, y2) for y1, y2 in mono_text.text_lines(img, roi)]


def _save(font, ch, glyph, dy):
    folder = mono_text.GLYPH_DIR / font
    folder.mkdir(parents=True, exist_ok=True)
    n = len(list(folder.glob(f"{ord(ch):04x}_dy*_*.png")))
    name = f"{ord(ch):04x}_dy{int(dy):+d}_{n:02d}.png"
    cv2.imwrite(str(folder / name), np.round(glyph * 255).astype(np.uint8))
    mono_text.clear_cache()


def _load(frame):
    if str(frame).endswith(".png"):
        path = Path(frame)
        if not path.is_absolute() and not path.is_file():
            path = ROOT / path
    else:
        path = DATA / f"{frame}.png"
    img = cv2.imread(str(path))
    if img is None:
        raise SystemExit(f"cannot read {path}")
    return img


def cut(labels_by_frame=None):
    added = 0
    for frame, labels in (labels_by_frame or LABELS).items():
        img = _load(frame)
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


def check(labels_by_frame=None):
    bad = 0
    for frame, labels in (labels_by_frame or LABELS).items():
        img = _load(frame)
        for roi, font, texts in labels:
            rois = _line_rois(img, roi, len(texts))
            if len(rois) != len(texts):
                bad += 1
                print(f"MISMATCH {frame} {roi}: {len(rois)} line(s) found, {len(texts)} labelled")
                continue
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
    ap.add_argument("--frame", help="a frame outside LABELS (e.g. from temp/archaeology/frames/)")
    ap.add_argument("--panel", type=int, help="with --frame: the row's panel top (read.json \"panels\")")
    ap.add_argument("--lines", nargs="+", help="with --frame: the row's text lines, effect line last")
    ap.add_argument("--box", help="with --frame: the row's level box, e.g. 0/10")
    args = ap.parse_args()
    extra = None
    if args.frame:
        if args.panel is None or not args.lines or not args.box:
            ap.error("--frame needs --panel, --lines and --box")
        extra = {args.frame: _panel(args.panel, args.lines, args.box)}
    if not args.check:
        cut(extra)
    bad = check(extra) if extra else 0
    sys.exit(1 if bad + check() else 0)


if __name__ == "__main__":
    main()
