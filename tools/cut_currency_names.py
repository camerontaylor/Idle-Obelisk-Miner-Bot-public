"""Regenerate images/currency_panel/names/ from the Currencies panel frames
(owner 2026-12-18).

A row of the panel is named by its label text: features/currency_panel.py
(read_rows, match_label) compares the row's name text as a binary ink mask
with one template per row of TAB_ROWS, cut here from the frame in
tests/data/currency_panel/ that shows the tab. The filled rows of a frame are
the first rows of its tab, in TAB_ROWS order (the game lists every entry of
the tab and leaves the ones not found yet empty).

The frames are the cut source and the regression fixtures at once
(tests/test_currency_panel.py asserts every row reads back by name).

    python tools/cut_currency_names.py            write the templates
    python tools/cut_currency_names.py --check    report templates that differ
"""
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from features import currency_panel as cp     # noqa: E402

DATA = ROOT / "tests" / "data" / "currency_panel"
OUT = ROOT / "images" / "currency_panel" / "names"
# fixture: the tab it shows (TAB_NUMBER selects it in the frame)
FRAMES = {
    "panel_chests.png": "chests",
    "panel_ores_w1.png": "ores_w1",
    "panel_ores_w2.png": "ores_w2",
    "panel_stars.png": "stars",
}


# A row unlocked after its tab's frame above was taken, cut from a newer frame
# (a toast covers another row of it, so it does not replace the full fixture).
NEWER_ROWS = {"jurassic_veins": ("panel_chests_jurassic.png", "chests")}


def newer_slot(slug):
    """(frame image, (top, bottom)) of a NEWER_ROWS row: the last filled row
    (counted from the top, the toast would shift the index)."""
    img = cv2.imread(str(DATA / NEWER_ROWS[slug][0]))
    return img, [slot for slot in cp.row_slots(img) if cp.row_label_mask(img, *slot) is not None][-1]


def collect():
    """{slug: mask} from the labelled frames; a frame must show its tab."""
    found = {}
    for frame, tab in FRAMES.items():
        img = cv2.imread(str(DATA / frame))
        if img is None:
            raise SystemExit(f"{frame}: not readable")
        selected = cp.selected_tab(img)
        if selected != cp.TAB_NUMBER[tab]:
            raise SystemExit(f"{frame}: tab {selected} selected, expected {cp.TAB_NUMBER[tab]} ({tab})")
        expected = cp.TAB_ROWS[tab]
        filled = 0
        for top, bottom in cp.row_slots(img):
            mask = cp.row_label_mask(img, top, bottom)
            if mask is None:
                continue
            if filled >= len(expected):
                raise SystemExit(f"{frame}: more filled rows than TAB_ROWS[{tab!r}]")
            slug, _display = expected[filled]
            found[slug] = mask
            filled += 1
    for slug in NEWER_ROWS:
        img, slot = newer_slot(slug)
        found[slug] = cp.row_label_mask(img, *slot)
    return found


def main():
    check = "--check" in sys.argv[1:]
    found = collect()
    OUT.mkdir(parents=True, exist_ok=True)
    written = []
    for slug, mask in sorted(found.items()):
        path = OUT / f"{slug}.png"
        img = (mask.astype("uint8") * 255)
        written.append(path.name)
        if check:
            have = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if have is None or have.shape != img.shape or not ((have >= 128) == (img >= 128)).all():
                print("would rewrite", path.name)
        else:
            cv2.imwrite(str(path), img)
    for path in sorted(OUT.glob("*.png")):
        if path.name not in written:
            print("stale", path.name)
    print(f"{len(written)} templates in {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
