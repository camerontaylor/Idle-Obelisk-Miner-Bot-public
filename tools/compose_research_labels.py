"""Label templates for Construct -> Research rows without a native screenshot.

The page shows only the next row of each chain, so a future zone's title cannot
be cut from a screenshot. Its letters can: every title is in one fixed-width
font (15 px per character), centred on x 417. This puts a label together from
the letters of the titles in tests/data/targets/.

A font pixel is 2.5 screen pixels wide, so a letter looks slightly different in
titles with an odd and an even number of characters. Letters from a title of
the same parity are preferred; with them a rebuilt label is pixel-identical.
A letter from the other parity sits about 1 px off in its cell and is moved.

    uv run python tools/compose_research_labels.py     # writes images/workflows/targets/

Replace a composed label by a real crop once its row has been seen.
"""
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "data" / "targets"
OUT = ROOT / "images" / "workflows" / "targets"
ADVANCE, HEIGHT, CENTRE_X = 15, 30, 417

# (frame, text, y of its middle, x of its first cell; None = a title centred on CENTRE_X)
TITLES = (
    ("research_roman_veins_jurassic_spawn_unmet.png", "Unlock Roman Zone Veins", 469, None),
    ("research_roman_veins_jurassic_spawn_unmet.png", "Jurassic Vein Spawn Rate 2x", 769, None),
    ("research_jurassic_veins_unmet.png", "Unlock Jurassic Zone Veins", 469, None),
    ("research_jungle_spawn_rate_unmet.png", "Unlock Volcano Zone Veins", 469, None),
    ("research_volcano_spawn_rate_unmet.png", "Volcano Vein Spawn Rate 2x", 769, None),
    # Only for letters no title has. The x were measured on the "Unlock" and "n" in them.
    ("workshop_page.png", "Reach World 3 To Unlock", 1379, 277),                 # "d"
    ("workshop_page.png", "Chance for Transmuter to apply", 1026, 192),          # "f"
    ("research_roman_veins_jurassic_spawn_unmet.png", "Inf", 1062, 432),         # "I", of the Vein Info button
)
OTHER_PARITY_DX = (-1, 1)       # into a title with an even / odd number of characters (measured)
BACKGROUND, PEAK = 19, 226      # gray of the title box and of its yellow letters

# file -> (label, the row's whole title). No clean "W" or "N" is on disk, so
# those labels start at the second letter. A rate label goes to the "S" of
# "Spawn": the locked row reads "Requires <Zone> Vein To Unlock", and the whole
# word made a short zone's label match other zones ("eon Vein Spawn" 0.89).
LABELS = {
    "research_roman_spawn_rate_tpl.png": ("Roman Vein S", "Roman Vein Spawn Rate 2x"),
    "research_industrial_veins_tpl.png": ("Industrial Zone", "Unlock Industrial Zone Veins"),
    "research_industrial_spawn_rate_tpl.png": ("Industrial Vein S", "Industrial Vein Spawn Rate 2x"),
    "research_warfront_veins_tpl.png": ("arfront Zone", "Unlock Warfront Zone Veins"),
    "research_warfront_spawn_rate_tpl.png": ("arfront Vein S", "Warfront Vein Spawn Rate 2x"),
    "research_neon_veins_tpl.png": ("eon Zone", "Unlock Neon Zone Veins"),
    "research_neon_spawn_rate_tpl.png": ("eon Vein S", "Neon Vein Spawn Rate 2x"),
}


def _cell(frame, text, y, x0, index, dx=0):
    """One letter in the brightness of a title, moved right by `dx`."""
    gray = cv2.imread(str(FRAMES / frame), cv2.IMREAD_GRAYSCALE)
    if x0 is None:
        x0 = int(np.floor(CENTRE_X - len(text) * ADVANCE / 2))
    line = gray[y - HEIGHT // 2:y + HEIGHT // 2, x0:x0 + ADVANCE * len(text)].astype(float)
    back = np.median(line)
    line[:4] = back                 # above the capitals: the edge of a Workshop title box
    line = (line - back) / (line.max() - back) * (PEAK - BACKGROUND) + BACKGROUND
    cell = np.full((HEIGHT, ADVANCE), float(BACKGROUND))
    ink = line[:, index * ADVANCE:(index + 1) * ADVANCE]
    cell[:, max(0, dx):ADVANCE + min(0, dx)] = ink[:, max(0, -dx):ADVANCE - max(0, dx)]
    return np.clip(np.rint(cell), 0, 255).astype(np.uint8)


def compose(label, title, skip=()):
    """`label` as it looks inside `title`, without letters from the frames in
    `skip`. KeyError: a letter that no title has."""
    parity = len(title) % 2
    titles = sorted((t for t in TITLES if t[0] not in skip),
                    key=lambda t: (t[3] is not None, len(t[1]) % 2 != parity))
    cells = []
    for letter in label:
        found = next(((t, t[1].index(letter)) for t in titles if letter in t[1]), None)
        if found is None:
            raise KeyError(letter)
        source, index = found
        dx = 0 if len(source[1]) % 2 == parity else OTHER_PARITY_DX[parity]
        cells.append(_cell(*source, index, dx))
    return np.hstack(cells)


def main():
    for name, (label, title) in LABELS.items():
        if not cv2.imwrite(str(OUT / name), compose(label, title)):
            raise OSError(f"could not write {OUT / name}")
        print(f"{name}: {label!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
