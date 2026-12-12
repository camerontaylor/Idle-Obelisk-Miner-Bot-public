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


def wanted():
    """settings STAR_SIGN (Floors, live): the sign star chasing goes for, or
    None ("any": the zone / deepest rules alone)."""
    value = str(getattr(s, "STAR_SIGN", "any") or "any").strip().lower()
    return value if value in SIGNS else None
