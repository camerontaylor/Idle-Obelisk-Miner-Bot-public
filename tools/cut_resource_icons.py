"""Regenerate web/static/images/game/ from game frames: the in-game icons of the
dashboard's Resources tab (owner 2026-12-23).

Sources, all already in tests/data/ as regression fixtures:

  Currencies panel  one icon per row (two on the ore tabs: ore and bar), on the
                    flat fill of the row box. Rows are named by their position
                    in features/currency_panel.py TAB_ROWS, as in
                    tools/cut_currency_names.py.
  mine HUD          gold, gems and XP.
  bomb panel        the box of the selected bomb (BOMB_FRAMES).

The background is made transparent from the outside in, so dark pixels inside
an icon stay. Icons are saved at the game's screen size.

    python tools/cut_resource_icons.py            write the icons
    python tools/cut_resource_icons.py --check    report icons that differ
"""
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from features import currency_panel as cp     # noqa: E402
from tools.cut_currency_names import FRAMES, NEWER_ROWS, newer_slot     # noqa: E402
from web.resources import BOMBS               # noqa: E402

DATA = ROOT / "tests" / "data"
PANEL = DATA / "currency_panel"
OUT = ROOT / "web" / "static" / "images" / "game"

# x range of the icon columns per tab: (file name suffix, (x1, x2)). The ore
# column starts right of the longest name (Twinklestone ends at x=294).
ICON_COLUMNS = {
    "chests": (("", (366, 402)),),
    "ores_w1": (("_ore", (296, 326)), ("_bar", (476, 508))),
    "ores_w2": (("_ore", (296, 326)), ("_bar", (476, 508))),
    "stars": (("", (294, 326)),),
}
HUD_ICONS = {"gold": (671, 8, 699, 36), "gems": (671, 46, 699, 72), "xp": (79, 46, 109, 74)}
# The bomb panel's box for the selected bomb shows its art without the count and
# the recharge timer the slots draw over it: one fixture per selected bomb. No
# fixture selects the Basic Bomb; its slot art is clear above the count.
BOMB_BOX = (107, 1313, 173, 1370)
BOMB_FRAMES = {
    "veinmorph": "bombs/autofire_slot_veinmorph_on.png", "infinity": "bombs/panel_veinmorpher_1740.png",
    "transmuter": "catcher/magma_floor_16.png", "battery": "catcher/space_star_0.png",
    "exp": "challenges/main_menu_dot.png", "founders": "floors/autofire_on_founders.png",
    "mega": "floors/autofire_on_mega.png", "plenty": "floors/autofire_on_plenty.png",
    "chain": "floors/mine_deepest_floor.png", "d20": "grainbow/floor40_crate_0.png",
    "cherry": "hud/super_star_with_telescope_and_autocatch.png", "gem": "metrics/bomb_panel_counts.png",
}
BASIC_BOMB = ("currency_panel/mine_hud.png", (107, 1205, 173, 1256))
BG_TOL = 10


def cutout(crop, background=None, tol=BG_TOL):
    """BGRA icon cropped to its ink: pixels of the background colour that are
    connected to the edge become transparent. None when nothing is left."""
    if background is None:
        background = np.median(np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]]), axis=0)
    near = (np.abs(crop.astype(int) - np.asarray(background, int)).max(axis=2) <= tol).astype(np.uint8)
    padded = cv2.copyMakeBorder(near, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=1)
    _count, labels = cv2.connectedComponents(padded, connectivity=4)
    ink = (labels != labels[0, 0])[1:-1, 1:-1]
    if not ink.any():
        return None
    ys, xs = np.where(ink)
    box = np.s_[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    alpha = (ink * 255).astype(np.uint8)
    return np.dstack([crop, alpha])[box]


def panel_icons():
    rows = []                                      # (frame, tab, slot, slug)
    for name, tab in FRAMES.items():
        img = cv2.imread(str(PANEL / name))
        if img is None or cp.selected_tab(img) != cp.TAB_NUMBER[tab]:
            raise SystemExit(f"{name}: does not show the {tab} tab")
        filled = [slot for slot in cp.row_slots(img) if cp.row_label_mask(img, *slot) is not None]
        slugs = [slug for slug, _display in cp.TAB_ROWS[tab] if slug not in NEWER_ROWS]
        if len(filled) != len(slugs):
            raise SystemExit(f"{name}: {len(filled)} rows, expected {len(slugs)}")
        rows += [(img, tab, slot, slug) for slot, slug in zip(filled, slugs)]
    for slug, (_name, tab) in NEWER_ROWS.items():
        img, slot = newer_slot(slug)
        rows.append((img, tab, slot, slug))
    icons = {}
    for img, tab, (top, bottom), slug in rows:
        for suffix, (x1, x2) in ICON_COLUMNS[tab]:
            icon = cutout(img[top:bottom + 1, x1:x2], cp.ROW_BOX)
            if icon is None:
                raise SystemExit(f"no icon in row {slug}")
            icons[slug + suffix] = icon
    return icons


def hud_icons():
    img = cv2.imread(str(PANEL / "mine_hud.png"))
    return {name: cutout(img[y1:y2, x1:x2]) for name, (x1, y1, x2, y2) in HUD_ICONS.items()}


def bomb_icons():
    sources = {slug: (name, BOMB_BOX) for slug, name in BOMB_FRAMES.items()}
    sources["basic"] = BASIC_BOMB
    icons = {}
    for slug, _name in BOMBS:
        name, (x1, y1, x2, y2) = sources[slug]
        icons["bomb_" + slug] = cutout(cv2.imread(str(DATA / name))[y1:y2, x1:x2])
    return icons


def main():
    check = "--check" in sys.argv[1:]
    icons = {**panel_icons(), **hud_icons(), **bomb_icons()}
    OUT.mkdir(parents=True, exist_ok=True)
    differ = 0
    for name, icon in sorted(icons.items()):
        path = OUT / f"{name}.png"
        old = cv2.imread(str(path), cv2.IMREAD_UNCHANGED) if path.exists() else None
        if old is not None and old.shape == icon.shape and (old == icon).all():
            continue
        differ += 1
        if check:
            print(f"differs: {path.name}")
        else:
            cv2.imwrite(str(path), icon)
    print(f"{len(icons)} icons, {differ} {'differ' if check else 'written'}")
    return 1 if check and differ else 0


if __name__ == "__main__":
    sys.exit(main())
