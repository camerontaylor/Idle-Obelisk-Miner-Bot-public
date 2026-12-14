"""Upgrade row levels on the Upgrades page (owner 2026-12-14: World 2 upgrade
data for the Dwarf pet quest, "Buy a World 2+ Base Upgrade", recorded after
every Craft + Buy cycle alongside the level and the floor).

Pure frame parsing plus a small icon library; the workflow step
(`read_upgrade_rows`, features/workflows.py) scrolls the list and merges the
frames.

- A row is found by the red frame on its right edge (x 820-832, at least
  `ROW_MIN_H` tall). A greyed (locked) row has no red frame and is skipped.
- Its level box ("14/97") sits above the row's top edge and is drawn only from
  level 1: a pure black outline 40-49 px above the top marks it. No outline
  means level 0; an outline whose digits do not read means unread (None).
- The row is named by its icon (x 74-140): the library in `ICON_DIR`
  (tracked, `<name>.png`, World 2 rows named `w2_*`) and, for icons not in it
  yet, crops learned at run time in `TEMP_DIR/upgrade_rows/` (`row_<n>.png`)
  so that a later commit can name them.
"""

import json
import time
from pathlib import Path

import cv2
import numpy as np

import config.settings as s

ROW_X = (820, 832)          # the red frame on the row's right edge
ROW_MIN_H = 85              # a full row is ~97 px; a clipped one is skipped
ROW_SCAN = (150, 1390)      # below the HUD, above the Buy All bar
HEADER_BOTTOM = 162         # the page header hides a level box above this y
ICON_BOX = (74, 140, 12, 82)  # x1, x2, dy1, dy2 from the row top
LEVEL_X = (690, 815)
ICON_MATCH = 0.8            # same row >= 0.89, different rows <= 0.61 (2026-12-14 frames)
ICON_DIR = Path(__file__).resolve().parent.parent / "images" / "workflows" / "menu" / "this_prestige" / "upgrades" / "rows"
LOG_NAME = "upgrade_rows.jsonl"


def find_rows(img):
    """Top y of every full unlocked row in the frame, top to bottom."""
    if img is None or img.ndim != 3:
        return []
    col = img[:, ROW_X[0]:ROW_X[1]].astype(np.int16)
    red = ((col[..., 2] > 120) & (col[..., 1] < 80) & (col[..., 0] < 80)).mean(axis=1) > 0.5
    tops, start = [], None
    for y in range(ROW_SCAN[0], min(ROW_SCAN[1], img.shape[0])):
        if red[y] and start is None:
            start = y
        elif not red[y] and start is not None:
            if y - start >= ROW_MIN_H and start - 50 >= 0:
                tops.append(start)
            start = None
    return tops


def has_level_box(img, top):
    """The level box's pure black outline 40-49 px above the row top."""
    x1, x2 = LEVEL_X[0] + 10, LEVEL_X[1] - 10
    return any(float((img[top - dy, x1:x2].max(axis=1) < 10).mean()) > 0.9
               for dy in range(40, 50) if top - dy >= 0)


def level_at(img, top):
    """The row's level: 0 without a level box, None when the box is unreadable
    or hidden under the page header (review P3: a hidden box is not level 0;
    the frames above read the row again)."""
    if not has_level_box(img, top):
        return None if top - 50 < HEADER_BOTTOM else 0
    from core.digit_reader import read_text
    for min_score in (0.8, 0.6):
        for dy in (41, 38, 44, 35, 47):
            text = read_text(img, (LEVEL_X[0], top - dy, LEVEL_X[1], top - dy + 32), "hud", min_score=min_score)
            if text and text.count("/") == 1:
                level, cap = text.split("/")
                if level.isdigit() and cap.isdigit():
                    return int(level)
    return None


def icon_crop(img, top):
    x1, x2, dy1, dy2 = ICON_BOX
    return img[top + dy1:top + dy2, x1:x2].copy()


def _learned_dir():
    return Path(s.TEMP_DIR) / "upgrade_rows"


class Library:
    """Named icons (tracked) plus icons learned at run time."""

    def __init__(self, named_dir=ICON_DIR, learned_dir=None):
        self.learned_dir = Path(learned_dir) if learned_dir else _learned_dir()
        self.named, self.learned = [], []   # (name, crop)
        for folder, into in ((Path(named_dir), self.named), (self.learned_dir, self.learned)):
            if folder.is_dir():
                for path in sorted(folder.glob("*.png")):
                    if path.stem.startswith("scan_"):
                        continue
                    crop = cv2.imread(str(path))
                    if crop is not None:
                        into.append((path.stem, crop))

    @property
    def icons(self):
        return self.named + self.learned

    @staticmethod
    def _best(big, crop, icons):
        best, best_score = None, ICON_MATCH
        for name, icon in icons:
            if icon.shape != crop.shape:
                continue
            score = float(cv2.matchTemplate(big, icon, cv2.TM_CCOEFF_NORMED).max())
            if score >= best_score:
                best, best_score = name, score
        return best

    def name(self, crop, learn=True):
        """The library name of the icon: a tracked name first (CodeRabbit: a
        learned row_<n> kept after its icon was named must not shadow the
        name), then a learned one; a new icon is saved as row_<n>."""
        big = cv2.copyMakeBorder(crop, 4, 4, 4, 4, cv2.BORDER_REPLICATE)
        best = self._best(big, crop, self.named) or self._best(big, crop, self.learned)
        if best is not None or not learn:
            return best
        taken = {n for n, _ in self.icons}
        n = 1
        while f"row_{n}" in taken:
            n += 1
        name = f"row_{n}"
        try:
            self.learned_dir.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(self.learned_dir / f"{name}.png"), crop)
        except Exception:
            pass
        self.learned.append((name, crop))
        return name


def save_scan(images, folder=None):
    """Keep the last scan's frames as scan_<i>.png beside the learned icons
    (2026-12-14: readings missed rows; the frames show which ones and why).
    The frames are staged and replace the kept set only when every write
    succeeded (CodeRabbit: never a mix of two scans); frames of an earlier,
    longer scan are removed. Returns False when a write failed."""
    folder = Path(folder) if folder else _learned_dir()
    staged = []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for i, img in enumerate(images):
            tmp = folder / f"scan_{i}.tmp.png"
            if not cv2.imwrite(str(tmp), img):
                raise OSError(f"cannot write {tmp.name}")
            staged.append((tmp, folder / f"scan_{i}.png"))
        for tmp, final in staged:
            tmp.replace(final)
        for path in folder.glob("scan_*.png"):
            stem = path.stem.split("_", 1)[1]
            if stem.isdigit() and int(stem) >= len(images):
                path.unlink()
        return True
    except Exception:
        for tmp, _final in staged:
            try:
                tmp.unlink()
            except Exception:
                pass
        return False


DIVIDER_BGR = (86, 142, 86)   # the "World N Upgrades" heading's green lines (2026-12-14 frames)


def find_dividers(img):
    """y of every section heading ("World N Upgrades": a green line each side
    of the label), top to bottom."""
    if img is None or img.ndim != 3:
        return []
    near = (np.abs(img.astype(np.int16) - np.array(DIVIDER_BGR, dtype=np.int16)) < 25).all(axis=2)
    left, right = near[:, 90:290].mean(axis=1), near[:, 610:810].mean(axis=1)
    ys, last = [], -10
    for y in range(ROW_SCAN[0], min(ROW_SCAN[1], img.shape[0])):
        if left[y] > 0.9 and right[y] > 0.9:
            if y - last > 10:
                ys.append(y)
            last = y
    return ys


def heading_above(tops, dividers, rows_before):
    """The "World 2 Upgrades" heading's y, or None. The scan runs from the
    bottom of the list upwards: World 3, the locked World 2 rows (no red
    frame, not read), the unlocked World 2 rows, then the heading above them.
    A heading counts once rows were read: above this frame's top row, or
    anywhere in a frame without rows after earlier ones. The World 3 heading
    sits below every World 2 row, so it never stops a scan that has read
    rows."""
    if tops:
        above = [y for y in dividers if y < min(tops)]
    else:
        above = list(dividers) if rows_before else []
    return max(above) if above else None


def read_frame(img, library, below=None):
    """[(name, level, top)] for the full rows in one frame (only those below
    y `below`, the World 2 heading, when given)."""
    out = []
    for top in find_rows(img):
        if below is not None and top <= below:
            continue
        out.append((library.name(icon_crop(img, top)), level_at(img, top), top))
    return out


def merge(frames):
    """One reading per row name over several frames: a read level wins over
    an unread one; two reads of a row keep the higher (a purchase between
    frames only raises it)."""
    rows = {}
    for frame in frames:
        for name, level, _top in frame:
            prev = rows.get(name, "absent")
            if prev == "absent" or prev is None:
                rows[name] = level
            elif level is not None:
                rows[name] = max(prev, level)
    return rows


def world2_total(rows):
    """Summed levels of the named World 2 rows (unread rows count 0)."""
    return sum(level or 0 for name, level in rows.items() if name.startswith("w2_"))


def record(rows, label, level=None, floor=None, deepest=None, now=None, complete=True):
    """Append one reading to TEMP_DIR/upgrade_rows.jsonl; returns the record.
    `complete` false marks a scan cut short (cancel or a failed frame): its
    rows are partial."""
    now = time.time() if now is None else now
    rec = {"ts": round(now, 1), "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
           "label": label, "level": level, "floor": floor, "deepest": deepest,
           "w2_total": world2_total(rows), "complete": bool(complete), "rows": rows}
    try:
        with open(Path(s.TEMP_DIR) / LOG_NAME, "a") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
    except Exception:
        pass
    return rec
