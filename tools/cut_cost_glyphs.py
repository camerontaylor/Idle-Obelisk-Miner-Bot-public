"""Regenerate images/digits/cost/ from the Upgrades page frames (owner
2026-12-15, Dwarf quest data).

The cost lines under an upgrade row are read by core.digit_reader.read_cost_text
with templates cut from the game's own cost lines: the hud/xp templates read
the "8" as a "0" at these widths (9 of 609 glyphs, all "8") and have no "."
or "e". One template is kept per character and glyph height - the mean of
the instances in the six frames, because the render jitters by a pixel -
and brightness is normalised per box, so a dimmed line reads from the same
template.

The cost strings below were transcribed from the six frames by eye at 2x
(tests/data/metrics/upgrades_*.png); tests/test_upgrade_rows.py asserts the
reader reproduces them (56/56 lines). Out of sample, templates built from
three frames only read the other three exactly (24/24 lines, 227/227 glyphs,
lowest score 0.893, 2026-12-15).

    python tools/cut_cost_glyphs.py            write the templates
    python tools/cut_cost_glyphs.py --check    report templates that differ
"""
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import digit_reader as dr     # noqa: E402
from features import upgrade_rows as ur  # noqa: E402

DATA = ROOT / "tests" / "data" / "metrics"
OUT = ROOT / "images" / "digits" / "cost"
# frame: [(bar line, gold line)] per row top to bottom, as find_rows returns them
LABELS = {
    "upgrades_w2_rows_gold_1.33e9.png": [
        ("3.04e6/101e3", "1.33e9/350e6"), ("0/1615", "1.33e9/8.75e6"),
        ("0/6460", "1.33e9/47.2e6"), ("0/8075", "1.33e9/50.7e6"),
        ("0/9690", "1.33e9/54.2e6"), ("0/11305", "1.33e9/68.2e6")],
    "upgrades_w2_exp_gain_1_97.png": [
        ("330e6/12113", "840e9/3.50e6"), ("98.2e6/1817", "840e9/6.30e6"),
        ("102e6/3230", "840e9/17.5e6"), ("27.2e6/6460", "840e9/47.2e6"),
        ("84.0e6/8075", "840e9/50.7e6"), ("1.26e6/9690", "840e9/54.2e6")],
    "upgrades_w2_unlocked_above_locked.png": [
        ("13.7e6/8075", "11.8e12/50.7e6"), ("0/9690", "11.8e12/54.2e6"),
        ("0/11305", "11.8e12/68.2e6"), ("0/12920", "11.8e12/75.2e6")],
    "upgrades_top_world2_heading.png": [
        ("3.35e6/6.18e6", "11.2e12/13.4e9"), ("7.76e6/33.5e6", "11.2e12/116e9"),
        ("90.5e6/169e6", "11.2e12/916e9"), ("0/11305", "11.2e12/68.2e6")],
    "upgrades_w2_rows_lootbug_statue2_caps.png": [
        ("90.5e6/169e6", "11.2e12/916e9"), ("0/11305", "11.2e12/68.2e6"),
        ("0/12920", "11.2e12/75.2e6"), ("0/4038", "11.2e12/11.7e6"),
        ("0/4.03e6", "11.2e12/1.75e9")],
    "upgrades_early_world2_heading_dimmed.png": [
        ("0/850", "7.05e9/1.75e6"), ("0/4250", "7.05e9/2.45e6"),
        ("0/12750", "7.05e9/3.50e6")],
}


def name_of(ch):
    return {".": "dot", "/": "slash"}.get(ch, ch)


def collect():
    """{(char, height): [prepared glyph, ...]} from the labelled lines.

    A glyph's render jitters by a pixel as the text moves, so the template of
    each (character, height) is the mean of every instance in the frames
    instead of one of them: a single instance read a "0" as an "8" in 7 of the
    56 lines, the mean read all 56 (2026-12-15).
    """
    found = {}
    for frame, rows in LABELS.items():
        img = cv2.imread(str(DATA / frame))
        tops = ur.find_rows(img)
        if len(tops) != len(rows):
            raise SystemExit(f"{frame}: {len(tops)} rows found, {len(rows)} labelled")
        for top, (bar, gold) in zip(tops, rows):
            for roi, text in ((ur.cost_roi("bar", top), bar), (ur.cost_roi("gold", top), gold)):
                x1, y1, x2, y2 = roi
                norm = dr._cost_norm(img[y1:y2, x1:x2])
                chunks = dr._cost_chunks(norm) if norm is not None else []
                if len(chunks) != len(text):
                    raise SystemExit(f"{frame} top {top} {roi}: {len(chunks)} glyphs for {text!r}")
                for ch, glyph in zip(text, chunks):
                    if ch == ".":
                        continue   # the point is matched by size, not a template
                    found.setdefault((ch, glyph.shape[0]), []).append(dr._cost_prep(glyph))
    return found


def main():
    check = "--check" in sys.argv[1:]
    found = collect()
    OUT.mkdir(parents=True, exist_ok=True)
    written = []
    for (ch, h), preps in sorted(found.items()):
        path = OUT / f"{name_of(ch)}_{h}.png"
        glyph = np.mean(preps, axis=0)
        img = (glyph * 255.0 + 0.5).astype("uint8")
        written.append(path.name)
        if check:
            have = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if have is None or have.shape != img.shape or not np.abs(have.astype(int) - img.astype(int)).max() <= 1:
                print("would rewrite", path.name)
        else:
            cv2.imwrite(str(path), img)
    for path in sorted(OUT.glob("*.png")):
        if path.name not in written:
            print("stale", path.name)
    print(f"{len(written)} templates in {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
