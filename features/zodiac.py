"""Which zodiac sign a star floor carries (owner 2026-12-13: "Change star
chasing to a new mode that chases a particular star. In this case scorpio").

The floor panel marks a zodiac floor with a teal square beside the floor
button; the square holds the sign's coloured glyph (Aries red, Taurus green,
Gemini yellow, Cancer white, Capricorn grey, Sagittarius purple, read from
saved panels 2026-12-03..13). `icon` cuts the teal square out (54 x 43-44
px at 900 x 1600) and `classify` matches it against the labelled crops in
images/floors/signs/<sign>.png: the same sign scores >= 0.97, two different
signs <= 0.26 (TM_CCOEFF_NORMED on 32 x 32), so MATCH_MIN 0.80 is far from
both. A sign without a labelled crop yet reads as None, and its crop is kept
in temp/zodiac_unknown/ so it can be labelled (copy it to
images/floors/signs/<sign>.png).

Pure apart from the template cache and the unknown-crop save (skipped under
OBELISK_NO_DEVICE)."""
import os
import time
from pathlib import Path

import cv2
import numpy as np

import config.settings as s

SIGNS = ("aries", "taurus", "gemini", "cancer", "leo", "virgo",
         "libra", "scorpio", "sagittarius", "capricorn", "aquarius", "pisces")
SIGN_DIR = Path(s.IMG_DIR) / "floors" / "signs"
UNKNOWN_DIR = Path(s.TEMP_DIR) / "zodiac_unknown"
UNKNOWN_KEEP = 24
MATCH_MIN = 0.80
SIZE = (32, 32)
_cache = {"mtime": None, "tpl": {}}


def teal_mask(img_bgr):
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    return (np.abs(b - 128) <= 20) & (np.abs(g - 128) <= 20) & (r <= 40)


def icon(img_bgr, x1, x2, y, mask=None):
    """The teal sign square in the panel cell (x1..x2, y +- 25), or None."""
    mask = teal_mask(img_bgr) if mask is None else mask
    cell = mask[max(0, y - 25):y + 25, x1:x2]
    if int(cell.sum()) < 150:
        return None
    ys, xs = np.nonzero(cell)
    top = max(0, y - 25)
    return img_bgr[top + ys.min():top + ys.max() + 1, x1 + xs.min():x1 + xs.max() + 1]


def _norm(crop):
    return cv2.resize(crop, SIZE, interpolation=cv2.INTER_AREA)


def templates():
    """{sign: normalised crop} from images/floors/signs (re-read when the folder changes)."""
    try:
        mtime = SIGN_DIR.stat().st_mtime
    except OSError:
        return {}
    if _cache["mtime"] != mtime:
        tpl = {}
        for name in SIGNS:
            img = cv2.imread(str(SIGN_DIR / f"{name}.png"))
            if img is not None:
                tpl[name] = _norm(img)
        _cache.update(mtime=mtime, tpl=tpl)
    return _cache["tpl"]


def classify(crop):
    """(sign or None, best score). None: no labelled crop matches."""
    if crop is None or crop.size == 0:
        return None, 0.0
    probe = _norm(crop)
    best, score = None, -1.0
    for name, tpl in templates().items():
        value = float(cv2.matchTemplate(probe, tpl, cv2.TM_CCOEFF_NORMED)[0][0])
        if value > score:
            best, score = name, value
    return (best, score) if score >= MATCH_MIN else (None, max(score, 0.0))


def save_unknown(crop, floor):
    """Keep an unlabelled sign crop for labelling (newest UNKNOWN_KEEP)."""
    if crop is None or os.environ.get("OBELISK_NO_DEVICE"):
        return
    try:
        UNKNOWN_DIR.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(UNKNOWN_DIR / f"f{int(floor):03d}_{time.strftime('%Y%m%d_%H%M%S')}.png"), crop)
        old = sorted(UNKNOWN_DIR.glob("*.png"))[:-UNKNOWN_KEEP]
        for path in old:
            path.unlink()
    except Exception:
        pass


# Stargazing wiki "Max Level (base)" (read 2026-12-18, v2.2.64). The stats
# export's `stars_star_level_array` (23 entries, one per star) follows the
# wiki's table order, whose first twelve are SIGNS: on 2026-12-06 the
# discovered Libra and Aquarius read 0 at index 6 and 10, and Scorpio, chased
# since 2026-12-13, is the highest (index 7). Cap bonuses (super star upgrade
# "Star Level Caps +1", skill tree, pets, ...) raise these; none is seen yet
# (no level above its base cap; Sagittarius stuck at 15 since 2026-12-18
# 04:13 while parked on it). Owner 2026-12-18: a maxed star leaves the
# Stargazing menu but still shows on the floors and wastes star time.
BASE_CAPS = {"aries": 20, "taurus": 20, "gemini": 20, "cancer": 20, "leo": 3, "virgo": 25,
             "libra": 20, "scorpio": 50, "sagittarius": 15, "capricorn": 20, "aquarius": 10,
             "pisces": 2}
LATEST_EXPORT = Path(s.TEMP_DIR) / "stats_export" / "latest.json"   # stats_export.save
_levels_cache = {"mtime": None, "levels": {}}


def levels_from_export(data):
    """{sign: level} from a parsed stats export ({} when it has no star levels)."""
    try:
        arr = (data.get("stats") or {}).get("stars_star_level_array") or []
        return {name: int(float(arr[i])) for i, name in enumerate(SIGNS) if i < len(arr)}
    except (AttributeError, TypeError, ValueError):
        return {}


def _read_levels():
    """{sign: level} from temp/stats_export/latest.json (the hourly export),
    re-read when it changes; {} without an export and under OBELISK_NO_DEVICE."""
    if os.environ.get("OBELISK_NO_DEVICE"):
        return {}
    try:
        import json
        path = LATEST_EXPORT
        if not path.is_file():
            return {}
        mtime = path.stat().st_mtime
        if _levels_cache["mtime"] != mtime:
            with open(path, encoding="utf-8") as fh:
                _levels_cache.update(mtime=mtime, levels=levels_from_export(json.load(fh)))
        return _levels_cache["levels"]
    except Exception:
        return {}


def maxed_signs(levels=None):
    """The signs at their level cap (BASE_CAPS), which star chasing skips.
    The STAR_SIGN choice is never skipped. Empty when no export is read."""
    levels = _read_levels() if levels is None else levels
    keep = wanted()
    return frozenset(name for name, level in (levels or {}).items()
                     if name != keep and name in BASE_CAPS and level >= BASE_CAPS[name])


def wanted():
    """settings STAR_SIGN (Floors, live): the sign star chasing goes for, or
    None ("any": the zone / deepest rules alone)."""
    value = str(getattr(s, "STAR_SIGN", "any") or "any").strip().lower()
    return value if value in SIGNS else None
