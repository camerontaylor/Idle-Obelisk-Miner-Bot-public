"""Cut the Archaeology card templates (features/archaeology.py) from labelled frames.

Each label is a frame and its cards in reading order with their level (1 silver,
2 gold, 3 rainbow). The card geometry comes from features/archaeology.py. For
every labelled occurrence the sprite window (tile x 8-66, y 10-64, numeral
included) is compared with the median window of its level across all labelled
cards (gold cards occur in the 4-, 13- and 15-card rows); pixels differing by
more than CARD_MASK_DIFF are candidates. Two kinds are taken out again, because
they change when the card is gilded: pixels in one of the level's own background
colours (the shading behind the sprite, which the median misses where sprites
cover it), and pixels that differ between two occurrences. One PNG per card is
saved to images/workflows/archaeology/cards/card_<name>.png with an alpha mask
marking the pixels left on every occurrence. A provenance.tsv beside them records file, frame, rect and cut_on.

  uv run python tools/cut_arch_cards.py            # cut, then check every label
  uv run python tools/cut_arch_cards.py --check    # only check (no writes)

The check reads every label with the saved templates and prints the lowest
right score, the highest wrong score and the smallest margin across all
labelled cells, then checks that read_cards returns the labelled names and
levels with no failures.
"""
import argparse
import datetime
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from features import archaeology as arch  # noqa: E402
from core.image_io import read_image  # noqa: E402

TPL_DIR = ROOT / "images" / arch.CARD_TPL_DIR

CARD_15 = (
    ("dirt1", 3), ("dirt2", 3), ("dirt3", 3),
    ("com1", 3), ("com2", 2), ("com3", 2),
    ("rare1", 3), ("rare2", 1), ("rare3", 1),
    ("epic1", 3), ("epic2", 1),
    ("leg1", 3), ("leg2", 1),
    ("myth1", 2), ("myth2", 1),
)
# Epic II was gilded on 2026-12-26 between 22:02 and 23:38.
CARD_15_EPIC2_GOLD = tuple((name, 2 if name == "epic2" else level) for name, level in CARD_15)
CARD_13 = (
    ("dirt1", 3), ("dirt2", 3), ("dirt3", 2),
    ("com1", 3), ("com2", 2), ("com3", 2),
    ("rare1", 3), ("rare2", 1),
    ("epic1", 3), ("epic2", 1),
    ("leg1", 2), ("leg2", 1),
    ("myth1", 2),
)
CARD_4 = (("dirt1", 3), ("com1", 2), ("rare1", 3), ("epic1", 2))
# Epic III appeared on 2026-12-28 (level 65, highest stage 53): the first 16-card
# row. Tiles 10-12 are the epic tier, so the new one is epic3, which is also an
# engine block id. Its sprite is a purple-and-green crystal axe with the numeral
# III. Only this one occurrence exists, and only in gold, so its mask cannot yet
# drop the pixels that change when it is gilded: re-cut when it reaches another
# level. Every other card gains an occurrence here, which only tightens them.
CARD_16 = (
    ("dirt1", 3), ("dirt2", 3), ("dirt3", 3),
    ("com1", 3), ("com2", 2), ("com3", 2),
    ("rare1", 3), ("rare2", 2), ("rare3", 2),
    ("epic1", 3), ("epic2", 2), ("epic3", 2),
    ("leg1", 3), ("leg2", 2),
    ("myth1", 3), ("myth2", 2),
)
# Legendary III appeared on 2026-12-29 (level 67, highest stage 57): the first
# 17-card row. Tiles 13-15 are the legendary tier, so the new one is leg3, an
# engine block id like epic3. Its sprite is the grey legendary block with a
# pickaxe head and a gold nugget, numeral III. One occurrence, gold only, so
# the same caveat as epic3 applies: re-cut when it reaches another level.
# Common III is polychrome here (it was gold in the 16-card row).
CARD_17 = (
    ("dirt1", 3), ("dirt2", 3), ("dirt3", 3),
    ("com1", 3), ("com2", 2), ("com3", 3),
    ("rare1", 3), ("rare2", 2), ("rare3", 2),
    ("epic1", 3), ("epic2", 2), ("epic3", 2),
    ("leg1", 3), ("leg2", 2), ("leg3", 2),
    ("myth1", 3), ("myth2", 2),
)

# 2026-12-30 (level 69, stage 66): Mythic III, silver, and a "Fish" section
# under Archaeology in the same frame.
CARD_18 = CARD_17 + (("myth3", 1),)

LABELS = {
    "tests/data/agent_jobs/cards_arch_section.png": CARD_15,
    "tests/data/agent_jobs/cards_arch_epic2_gilded.png": CARD_15_EPIC2_GOLD,
    "tests/data/agent_jobs/cards_arch_section_low.png": CARD_15,
    "tests/data/agent_jobs/cards_arch_13_cards.png": CARD_13,
    "tests/data/agent_jobs/cards_refused_ambiguous_rect.png": CARD_15,
    "tests/data/agent_jobs/cards_tooltip_leg1_polychrome.png": CARD_15,
    "tests/data/agent_jobs/cards_tooltip_leg2_standard.png": CARD_15,
    "tests/data/agent_jobs/cards_tooltip_myth2_standard.png": CARD_15,
    "tests/data/agent_jobs/cards_arch_16_cards.png": CARD_16,
    "tests/data/agent_jobs/cards_arch_17_cards.png": CARD_17,
    "tests/data/agent_jobs/cards_arch_18_cards.png": CARD_18,
    "tests/data/archaeology/cards_bottom.png": CARD_4,
    "tests/data/archaeology/cards_gold_stray.png": CARD_4,
}


NUMERAL_BOX = (37, 0, 54, 16)     # the tier numeral (x1, y1, x2, y2) in the sprite window
BACKGROUND_SHARE = 0.06           # a background colour fills this much of a window
COLOUR_BIN = 6                    # colours are counted in steps of this many grey levels


def _load(frame):
    path = Path(frame)
    if not path.is_absolute():
        path = ROOT / path
    img = read_image(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise SystemExit(f"cannot read {path}")
    return img


def _top(img, frame):
    m = arch._find(img, arch.CARDS_LABEL_TPL, arch.CARDS_LABEL_ROI, arch.CARDS_LABEL_THRESHOLD)
    if not m["found"]:
        raise SystemExit(f"{frame}: Archaeology section label not found")
    return m["y"] + arch.CARD_DY


def _card_xy(index):
    row, col = divmod(index, arch.CARD_COLS)
    x = arch.CARD_X0 + round(col * arch.CARD_DX_NUM / arch.CARD_DX_DEN)
    return x, row * arch.CARD_ROW_DY


def _occurrences():
    occ = []
    for frame, cards in LABELS.items():
        img = _load(frame)
        top = _top(img, frame)
        for index, (name, level) in enumerate(cards):
            rx, row_dy = _card_xy(index)
            x, y = rx, top + row_dy
            x1, y1, x2, y2 = arch.CARD_WINDOW
            if y + arch.CARD_H > arch.VIEW_BOTTOM or x + x2 + 1 > img.shape[1]:
                raise SystemExit(f"{frame}: card {name!r} lies outside the view")
            win = img[y + y1:y + y2, x + x1:x + x2].copy()
            occ.append({
                "frame": frame, "name": name, "level": level, "x": x, "y": y,
                "rect": (x + x1, y + y1, x + x2, y + y2), "win": win,
            })
    return occ


def _backgrounds(occ):
    """{level: [BGR]}: colours that fill at least BACKGROUND_SHARE of the window
    on at least half of the level's different cards. The numeral box is left out:
    its black and white fill windows too, and they tell the tiers apart."""
    x1, y1, x2, y2 = NUMERAL_BOX
    out = {}
    for level in {o["level"] for o in occ}:
        cards = {o["name"]: o["win"] for o in occ if o["level"] == level}
        found = defaultdict(int)
        for win in cards.values():
            keep = np.ones(win.shape[:2], bool)
            keep[y1:y2, x1:x2] = False
            colours, counts = np.unique(win[keep] // COLOUR_BIN, axis=0, return_counts=True)
            for colour, count in zip(colours, counts):
                if count >= BACKGROUND_SHARE * keep.size:
                    found[tuple(int(c) for c in colour)] += 1
        out[level] = [np.array(colour) * COLOUR_BIN + COLOUR_BIN // 2
                      for colour, seen in sorted(found.items()) if seen >= max(2, len(cards) / 2)]
    return out


def _masks(occ):
    """{name: bool mask}: the pixels of each card that stay when its level changes."""
    by_level = defaultdict(list)
    for o in occ:
        by_level[o["level"]].append(o["win"])
    median = {level: np.median(np.stack(wins).astype(np.float32), axis=0)
              for level, wins in by_level.items()}
    colours = _backgrounds(occ)
    by_name = defaultdict(list)
    for o in occ:
        win = o["win"].astype(np.int16)
        mask = np.abs(win - median[o["level"]].astype(np.int16)).max(axis=2) > arch.CARD_MASK_DIFF
        for colour in colours[o["level"]]:
            mask &= np.abs(win - colour).max(axis=2) > arch.CARD_PIXEL_TOL
        by_name[o["name"]].append((win, mask))
    masks = {}
    for name, seen in by_name.items():
        wins = np.stack([win for win, _mask in seen])
        same = (wins.max(axis=0) - wins.min(axis=0)).max(axis=2) <= arch.CARD_PIXEL_TOL
        masks[name] = np.logical_and.reduce([mask for _win, mask in seen]) & same
    return masks


def cut():
    occ = _occurrences()
    masks = _masks(occ)
    by_name = defaultdict(list)
    for o in occ:
        by_name[o["name"]].append(o)
    TPL_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.date.today().isoformat()
    provenance = ["file\tframe\trect\tcut_on"]
    for name in sorted(by_name):
        occurrences = by_name[name]
        mask = masks[name]
        if not mask.any():
            raise SystemExit(f"{name}: empty sprite mask")
        rgb = np.median(np.stack([o["win"] for o in occurrences]).astype(np.float32), axis=0)
        rgb = np.round(rgb).astype(np.uint8)
        out = np.dstack([rgb, np.where(mask, 255, 0).astype(np.uint8)])
        file = f"{arch.CARD_TPL_PREFIX}{name}.png"
        if not cv2.imwrite(str(TPL_DIR / file), out):
            raise SystemExit(f"could not write {TPL_DIR / file}")
        ref = occurrences[0]
        x1, y1, x2, y2 = ref["rect"]
        provenance.append(f"{file}\t{ref['frame']}\t{x1},{y1},{x2},{y2}\t{today}")
        print(f"{file}: {int(mask.sum())} sprite pixel(s) from {ref['frame']} "
              f"({len(occurrences)} labelled occurrence(s))")
    (TPL_DIR / "provenance.tsv").write_text("\n".join(provenance) + "\n")
    print(f"{len(by_name)} card template(s) written to {TPL_DIR}")
    arch._CARD_TEMPLATES = None


def _saved_templates():
    templates = arch._card_templates()
    if not templates:
        raise SystemExit(f"no card templates in {TPL_DIR}; run tools/cut_arch_cards.py first")
    return templates


def check():
    saved = _saved_templates()
    ordered = sorted(saved.items())
    lowest_right = None
    highest_wrong = None
    smallest_margin = None
    bad = 0
    for frame, cards in LABELS.items():
        img = _load(frame)
        top = _top(img, frame)
        expected = {}
        for index, (name, level) in enumerate(cards):
            x, row_dy = _card_xy(index)
            y = top + row_dy
            expected[name] = level
            if not arch._card_present(img, x, y):
                bad += 1
                print(f"MISMATCH {frame} card {index + 1}: tile not present")
                continue
            region = arch._card_region(img, x, y)
            scores = [(n, arch._card_score(rgb, mask, region)) for n, (rgb, mask) in ordered]
            right = dict(scores).get(name)
            if right is None:
                bad += 1
                print(f"MISMATCH {frame} card {index + 1} {name}: template missing")
                continue
            wrong = max((s for n, s in scores if n != name), default=0.0)
            margin = right - wrong
            if lowest_right is None or right < lowest_right[0]:
                lowest_right = (right, frame, index + 1, name)
            if highest_wrong is None or wrong > highest_wrong[0]:
                highest_wrong = (wrong, frame, index + 1, name)
            if smallest_margin is None or margin < smallest_margin[0]:
                smallest_margin = (margin, frame, index + 1, name)
        got, failed = arch.read_cards(img)
        if got != expected or failed:
            bad += 1
            print(f"MISMATCH {frame}: read_cards returned {got!r}, failed {failed!r}")
    if lowest_right:
        print(f"lowest right score: {lowest_right[0]:.3f} "
              f"({lowest_right[1]} card {lowest_right[2]} {lowest_right[3]})")
        print(f"highest wrong score: {highest_wrong[0]:.3f} "
              f"({highest_wrong[1]} card {highest_wrong[2]} {highest_wrong[3]})")
        print(f"smallest margin: {smallest_margin[0]:.3f} "
              f"({smallest_margin[1]} card {smallest_margin[2]} {smallest_margin[3]})")
    print("all labels read back exactly" if not bad else f"{bad} mismatch(es)")
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only check the saved templates against every label")
    args = ap.parse_args()
    if not args.check:
        cut()
    sys.exit(1 if check() else 0)


if __name__ == "__main__":
    main()
