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
         "libra", "scorpio", "sagittarius", "capricorn", "aquarius", "pisces",
         "ophiuchus", "orion", "hercules", "draco")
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
        # newest by time, not by name: names start with the floor, so 24 old
        # floor-60 crops kept every lower floor's new crop out (2026-12-22)
        old = sorted(UNKNOWN_DIR.glob("*.png"), key=lambda p: p.stat().st_mtime)[:-UNKNOWN_KEEP]
        for path in old:
            path.unlink()
    except Exception:
        pass


# Stargazing wiki "Max Level (base)" (read 2026-12-18, v2.2.64). The stats
# export's `stars_star_level_array` (23 entries, one per star) follows the
# wiki's table order, whose first twelve are the zodiac and whose thirteenth
# is Ophiuchus: on 2026-12-06 the discovered Libra and Aquarius read 0 at
# index 6 and 10, and Scorpio, chased since 2026-12-13, is the highest
# (index 7). Owner 2026-12-18: a maxed star leaves the Stargazing menu but
# still shows on the floors and wastes star time.
#
# These are BASE caps. The effective cap is the base plus CAP_BONUS_INDEX of
# `stars_super_star_upgrades_array` (the "Star Level Caps +1" super star
# upgrade), so a bought cap level un-maxes every star at once; see cap_bonus.
# Read in game 2026-12-24 07:51 with that upgrade at 1/2, and every one of the
# thirteen agreed: the Stargazing Stars tab showed Aries 20/21, Taurus 20/21,
# Leo 3/4, Virgo 25/26, Libra 17/21, Scorpio 45/51, Aquarius 8/11 and
# Ophiuchus 1/3, and hid exactly the five at their cap (Gemini 21, Cancer 21,
# Sagittarius 16, Capricorn 21, Pisces 3).
BASE_CAPS = {"aries": 20, "taurus": 20, "gemini": 20, "cancer": 20, "leo": 3, "virgo": 25,
             "libra": 20, "scorpio": 50, "sagittarius": 15, "capricorn": 20, "aquarius": 10,
             "pisces": 2, "ophiuchus": 2, "orion": 20,      # Orion: "Lvl 1/21" in game 2026-12-25
             "hercules": 20,      # "Lvl 1/21" in game 2026-12-28
             "draco": 20}         # "Lvl 3/22" with two bought cap levels, in game 2026-12-31
# The five floors a star rotates through, from its row on the Stars page
# ("Floors: 65 67 69 73 75", 2026-12-25; Hercules 2026-12-28; Draco 2026-12-31). Only for a star that would make every
# unread glyph a candidate (floors._floor_maxed); a sign not listed may be anywhere.
SIGHTING_FLOORS = {"orion": (65, 67, 69, 73, 75), "hercules": (68, 73, 76, 78, 83),
                   "draco": (82, 84, 86, 88, 90)}
# "Star Level Caps +1" in `stars_super_star_upgrades_array`. The tab's order
# read in game 2026-12-24: 0 Rainbow Vein Chance, 1 Double Contract Points,
# 2 Experience Gain, 3 Item Duration, 4 Base Game Speed, 5 Star Level Caps.
CAP_BONUS_INDEX = 5
_levels_cache = {"mtime": None, "levels": {}}
_noted = {}      # {sign: level} read off the Stars page since (features/star_levels.py)
# {sign: cap} read off the Stars page ("Lvl 24/28"). BASE_CAPS plus the bought
# cap levels is only the least a cap can be: other sources raise single stars
# (2026-12-31 in game: Aries and Gemini 28, Cancer 38, Capricorn 23, Aquarius
# 24, Ophiuchus 7, with a calculated 22, 22, 22, 22, 12 and 4), and the export
# has none of them (searched 2026-12-31: no cap array; some sources are in it,
# the skill tree and the pet skins are not). So a cap seen on the page counts,
# is kept across a restart, and features/star_levels.py reads the whole page
# every `caps_read_s` (owner 2026-12-31: "we need to occasionally read caps
# (30m)").
_noted_caps = {}
_CAPS_PATH = None        # tests set a path; None = temp/star_caps.json
_caps_loaded = [False]


def levels_from_export(data):
    """{sign: level} from a parsed stats export ({} when it has no star levels)."""
    try:
        arr = (data.get("stats") or {}).get("stars_star_level_array") or []
        return {name: int(float(arr[i])) for i, name in enumerate(SIGNS) if i < len(arr)}
    except (AttributeError, TypeError, ValueError):
        return {}


def cap_bonus_from_export(data):
    """The "Star Level Caps" upgrade level in a parsed stats export, which
    raises every star's cap by that much (0 when the export has no array)."""
    try:
        arr = (data.get("stats") or {}).get("stars_super_star_upgrades_array") or []
        return max(0, int(float(arr[CAP_BONUS_INDEX]))) if len(arr) > CAP_BONUS_INDEX else 0
    except (AttributeError, TypeError, ValueError, OverflowError, KeyError, IndexError):
        return 0


def _read_levels():
    """{sign: level} from the latest stats export (the hourly export, shared
    through features/game_data.py and re-read when it changes); {} without
    an export and under OBELISK_NO_DEVICE.

    A prestige does not reset a star's level, so an export from before the
    last one still counts (game_data.export_permanent). Reading these through
    the run-scoped export() instead left star chasing with no maxed signs to
    skip for most of a pets run, and it parked on maxed stars (floor 41
    Cancer 21/21, 2026-12-26 02:31)."""
    from features import game_data
    data, mtime = game_data.export_permanent_with_mtime()
    if data is None:
        return {}
    if _levels_cache["mtime"] != mtime:
        _levels_cache.update(mtime=mtime, levels=levels_from_export(data))
    return _with_noted(_levels_cache["levels"])


def note_level(name, level):
    """A level seen on the Stars page: newer than the hourly export, so a star
    bought to its cap is skipped by star chasing at once."""
    if name in SIGNS:
        _noted[name] = int(level)


def _caps_file():
    """Where the seen caps are kept; None under OBELISK_NO_DEVICE unless a
    test set _CAPS_PATH (tests must not read or write the live file)."""
    if _CAPS_PATH is not None:
        return Path(_CAPS_PATH)
    return None if os.environ.get("OBELISK_NO_DEVICE") else Path(s.TEMP_DIR) / "star_caps.json"


def _seen_caps():
    """{sign: cap} seen on the Stars page, with the saved ones read once."""
    if not _caps_loaded[0]:
        _caps_loaded[0] = True
        path = _caps_file()
        try:
            from config import json_store
            saved = json_store.read_json(path) if path is not None and path.exists() else {}
            for name, value in (saved if isinstance(saved, dict) else {}).items():
                if name in SIGNS and isinstance(value, int) and not isinstance(value, bool):
                    _noted_caps[name] = max(value, _noted_caps.get(name, 0))
        except Exception:
            pass            # an unreadable file: the calculated caps, as before
    return _noted_caps


def note_cap(name, cap):
    """A cap seen on the Stars page ("Lvl 24/28" -> 28). Caps only rise, so a
    lower one than known is ignored; a new one is saved. True when it is new."""
    if name not in SIGNS or not isinstance(cap, int) or isinstance(cap, bool) or cap <= 0:
        return False
    seen = _seen_caps()
    if cap <= seen.get(name, 0):
        return False
    seen[name] = cap
    path = _caps_file()
    if path is None:
        return True
    try:
        from config import json_store
        path.parent.mkdir(parents=True, exist_ok=True)
        json_store.atomic_write_json(path, dict(sorted(seen.items())))
    except Exception:
        pass                # not saved: still known until the restart
    return True


def forget_noted():
    """Drop what was read off the Stars page (tests)."""
    _noted.clear()
    _noted_caps.clear()
    _caps_loaded[0] = False


def _with_noted(levels):
    return {name: max(level, _noted.get(name, 0)) for name, level in levels.items()}


def permanent_levels():
    """{sign: level}. Kept as the name features/star_levels.py reads: levels()
    itself now counts a pre-prestige export, so the two are the same."""
    return levels()


def permanent_cap_bonus():
    """cap_bonus() under the name star_levels.py reads; see permanent_levels."""
    return cap_bonus()


def levels():
    """{sign: level} from the latest stats export, including one taken before
    the last prestige (star levels survive it); {} without one."""
    return _read_levels()


def cap_bonus():
    """How much every star's cap is raised right now, from the same export
    the levels come from; 0 without one (so the base caps are used, which is
    what the bot did before the bonus was read at all)."""
    from features import game_data
    data = game_data.export_permanent()
    return cap_bonus_from_export(data) if data is not None else 0


def cap(name, bonus=None):
    """The effective level cap of `name`, or None when it has no base cap:
    the base cap plus the bought cap levels, or the cap its row on the Stars
    page showed when that is higher (note_cap)."""
    base = BASE_CAPS.get(name)
    if base is None:
        return None
    return max(base + (cap_bonus() if bonus is None else bonus), _seen_caps().get(name, 0))


def caps(bonus=None):
    """{sign: effective level cap} of every sign; see cap."""
    bonus = cap_bonus() if bonus is None else bonus
    return {name: cap(name, bonus) for name in BASE_CAPS}


def maxed_signs(levels=None, bonus=None):
    """The signs at their effective level cap (`cap`: BASE_CAPS plus the
    bought "Star Level Caps" bonus, or the higher cap seen on the Stars
    page), which star chasing skips, also when STAR_PRIORITY names the sign
    (owner 2026-12-30). Empty when no export is read."""
    levels = _read_levels() if levels is None else levels
    bonus = cap_bonus() if bonus is None else bonus
    return frozenset(name for name, level in (levels or {}).items()
                     if name in BASE_CAPS and level >= cap(name, bonus))
