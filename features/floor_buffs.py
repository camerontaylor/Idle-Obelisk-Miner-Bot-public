# features/floor_buffs.py - the buff icons of the left HUD column and the star-buff park
"""Moved out of features/floors.py as they were (docs/SIMPLIFY_PLAN.md S7): the
star generation buff, the Super Star and 3x Experience buffs, the Starburst
buff, what counts as "the buff is on" between two looks, and the end of a
star-buff park (`star_buff_end_detect`, the watcher `star_buff_end`). Call
them here: `floor_buffs.star_buff_active()`. features/floors.py no longer has
these names.
"""
import os
import time
import cv2
import numpy as np
import config.app_state as state
import config.settings as s
from config import strategies
from config.screens import BUFF_COLUMN_BOTTOM
from core.file_logger import bot_log
from core.vision import IMG_DIR
from features import floor_view
from features.policy import strategy as policy
from features.floor_base import S, _found


# Owner 2026-12-08: star chasing follows the star generation buff (telescope
# "2x" in the buff column), not Auto-catch; Founder packs give both and
# Auto-catch lasts longer. Threshold 0.8: buff frames (also dimmed by a menu)
# score 0.83-1.0, 3700+ frames without it <= 0.6. The ROI starts below the
# zodiac-floor telescope box (TELESCOPE_ROI).
STAR_BUFFS = strategies.STAR_BUFFS      # "super" (3x Super Star) and "spawn" (the telescope)
STAR_BUFF = "workflows/hud/star_gen_buff_tpl.png"
STAR_BUFF_ROI = (0, 600, 150, BUFF_COLUMN_BOTTOM)
STAR_BUFF_THR = 0.8
# Owner 2026-12-11: the "3x Super Star" buff (another star buff in the same
# column) counts as the star buff too: star chasing runs while EITHER icon
# shows. The template is cut from a real frame; until it exists the super star
# counts as absent (logged once), see super_star_buff().
SUPER_STAR_BUFF = "workflows/hud/super_star_buff_tpl.png"
SUPER_STAR_BUFF_ROI = STAR_BUFF_ROI
SUPER_STAR_BUFF_THR = 0.8
# Owner 2026-12-11: the Elixir drone's "3x Experience" buff (29x29 icon cut from a
# live frame). TM_CCOEFF_NORMED: 1.00 on screenshots, >= 0.81 on star stream
# frames, <= 0.56 on the 200 other test frames (1,516 saved frames scored
# <= 0.57 on 500-900).
EXP_BUFF = "workflows/hud/exp_3x_buff_tpl.png"
EXP_BUFF_ROI = (0, 500, 200, BUFF_COLUMN_BOTTOM)
EXP_BUFF_THR = 0.75
# Owner 2026-12-18: the Starburst drone fuel buff (green-gold spinning top,
# Drones -> Suits) catches stars by itself, so the bot's own star taps are
# redundant while it runs (features/buff_zone.starburst_detect). 29x29 icon cut
# from a live frame (tests/data/hud/starburst_buff_active.png, top row at
# (14, 620)). Gray TM_CCOEFF_NORMED: 1.00 on live frames (also 45% darker),
# 0.60 on the Void fuel icon in the next row, <= 0.70 on 178 saved buff column
# frames without it. x stops at 80: the timer digits score up to 0.72.
STARBURST_BUFF = "workflows/hud/starburst_buff_tpl.png"
STARBURST_BUFF_ROI = (0, 500, 80, BUFF_COLUMN_BOTTOM)
STARBURST_BUFF_THR = 0.8
BUFF_SEEN_S = 10.0     # a buff seen this recently counts as on (a banner hides the column for a frame or two)
BUFF_LAST_LOOK_S = 2.0      # the last look "still showed" it: at most this long without the icon before it
BUFF_HIDDEN_MAX_S = 600.0   # a star buff the last look still showed stays on this long while a menu hides the column


# A game message ("You found a Dino Pet Polychrome Shard!", "Dino Level 15!") is
# drawn over the buff column for a few seconds while the mine HUD stays visible.
# Live 2027-01-02 02:36:04 and 02:52:55 it hid the Super Star icon (1:06 and
# 3:02 left) and the star park ended. The box is wider than the column, so its
# fill shows in a strip right of the chips. 2,628 saved mine frames: 0.3 or more
# only with the column covered by a message or a buy menu, else below 0.2.
COVER_STRIP = (165, 600, 225, BUFF_COLUMN_BOTTOM)
COVER_FILLS = ((25, 20, 15), (26, 15, 14))      # BGR: the plain box, the shard box
COVER_ROWS = 100
COVER_MIN = 0.3


def column_covered(img):
    """A game message hides part of the buff column: an icon that is missing
    from this colour frame may still be there."""
    if img is None or getattr(img, "ndim", 0) != 3:
        return False
    x1, y1, x2, y2 = COVER_STRIP
    strip = img[y1:y2, x1:x2]
    if strip.shape[0] < COVER_ROWS or not strip.shape[1]:
        return False
    for fill in COVER_FILLS:
        near = cv2.inRange(strip, tuple(v - 3 for v in fill), tuple(v + 3 for v in fill))
        total = np.concatenate(([0.0], np.cumsum((near > 0).mean(axis=1))))
        if (total[COVER_ROWS:] - total[:-COVER_ROWS]).max() >= COVER_MIN * COVER_ROWS:
            return True
    return False


S.add(_buff_misses=0)


S.add(_super_tpl={"ts": 0.0, "exists": False, "warned": False})


def super_star_template_exists(now=None):
    """True when the 3x Super Star icon template is on disk (re-checked once a
    minute). Logs once while it is missing; the super star then counts as absent."""
    now = time.time() if now is None else now
    if not S._super_tpl["ts"] or now - S._super_tpl["ts"] > 60.0:
        S._super_tpl["ts"] = now
        S._super_tpl["exists"] = os.path.exists(os.path.join(IMG_DIR, SUPER_STAR_BUFF))
    if not S._super_tpl["exists"] and not S._super_tpl["warned"]:
        S._super_tpl["warned"] = True
        bot_log(f"[FLOORS] super star buff template missing ({SUPER_STAR_BUFF}); "
                "only the telescope buff counts as the star buff until it is cut", "TXT")
    return bool(S._super_tpl["exists"])


def telescope_buff(gray):
    """The star generation (telescope "2x") buff shows in the HUD buff column."""
    return _found(gray, STAR_BUFF, STAR_BUFF_ROI, STAR_BUFF_THR)["found"]


def super_star_buff(gray):
    """The 3x Super Star buff shows in the HUD buff column (False without its template)."""
    if not super_star_template_exists():
        return False
    return _found(gray, SUPER_STAR_BUFF, SUPER_STAR_BUFF_ROI, SUPER_STAR_BUFF_THR)["found"]


def star_buffs_on(gray):
    """Which star buffs this frame shows (config.strategies.STAR_BUFFS)."""
    return frozenset(name for name, shown in (("spawn", telescope_buff), ("super", super_star_buff))
                     if shown(gray))


def star_buff(gray):
    """A star buff is on: the telescope 2x OR the 3x Super Star icon."""
    return bool(star_buffs_on(gray))


def wanted_buffs():
    """The star buffs a star activity of this strategy would use (owner
    2027-01-01: each buff is a rule of its own under "Follow stars"). While
    "Always" applies any of them counts: a maxed star is taken only for a buff."""
    from features import floors      # floors imports this module
    if floors.always_applies():
        return frozenset(STAR_BUFFS)
    record = policy.current()
    return frozenset(record.star_buffs) if "star_park" in record.activities else frozenset()


S.add(_exp_tpl={"ts": 0.0, "exists": False, "warned": False})


def exp_buff_template_exists(now=None):
    """True when the 3x Experience icon template is on disk (re-checked once a
    minute). Logs once while it is missing; the buff then counts as absent."""
    now = time.time() if now is None else now
    if not S._exp_tpl["ts"] or now - S._exp_tpl["ts"] > 60.0:
        S._exp_tpl["ts"] = now
        S._exp_tpl["exists"] = os.path.exists(os.path.join(IMG_DIR, EXP_BUFF))
    if not S._exp_tpl["exists"] and not S._exp_tpl["warned"]:
        S._exp_tpl["warned"] = True
        bot_log(f"[FLOORS] 3x Experience buff template missing ({EXP_BUFF}); the buff counts as absent", "TXT")
    return bool(S._exp_tpl["exists"])


def exp_buff(gray):
    """The Elixir "3x Experience" buff shows in the HUD buff column (False without its template)."""
    if gray is None or not exp_buff_template_exists():
        return False
    return _found(gray, EXP_BUFF, EXP_BUFF_ROI, EXP_BUFF_THR)["found"]


def starburst_buff(gray):
    """The Starburst drone fuel buff shows in the HUD buff column."""
    if gray is None:
        return False
    return _found(gray, STARBURST_BUFF, STARBURST_BUFF_ROI, STARBURST_BUFF_THR)["found"]


def note_buffs(gray, now=None, img=None):
    """Look at the buff column of one mine frame and keep when the 3x
    Experience buff and a star buff were last seen (state.exp_buff_seen_ts,
    state.star_buff_seen_ts for either star buff, state.star_buffs_seen for each,
    state.buff_frame_ts). Callers: the buff_zone
    watcher on star stream frames, manage_autofire on its own frame, the
    prestige hold on a fresh screenshot. Returns (exp, star) for this frame.
    A frame of `img` with the column covered is no look (`column_covered`): what
    it shows counts, what it does not show says nothing."""
    now = time.time() if now is None else now
    exp, stars = bool(exp_buff(gray)), star_buffs_on(gray)
    if not column_covered(img):
        state.buff_frame_ts = now
    if exp:
        state.exp_buff_seen_ts = now
    if stars:
        state.star_buff_seen_ts = now
        state.star_buffs_seen = {**state.star_buffs_seen, **dict.fromkeys(stars, now)}
    return exp, bool(stars)


def forget_star_buffs(names=STAR_BUFFS):
    """These star buffs are over now: without this the BUFF_SEEN_S grace for a
    missed look keeps them "on" for another 10 s."""
    state.star_buffs_seen = {name: ts for name, ts in state.star_buffs_seen.items() if name not in names}
    state.star_buff_seen_ts = max(state.star_buffs_seen.values(), default=0.0)


def _star_seen_ts(buffs):
    """The last frame that showed one of `buffs`; None: either star buff."""
    if buffs is None:
        return float(getattr(state, "star_buff_seen_ts", 0.0) or 0.0)
    return max((state.star_buffs_seen.get(name, 0.0) for name in buffs), default=0.0)


def buff_frame_fresh(now=None, max_age=BUFF_SEEN_S):
    """A mine frame's buff column was looked at within `max_age` seconds."""
    now = time.time() if now is None else now
    ts = float(getattr(state, "buff_frame_ts", 0.0) or 0.0)
    return bool(ts) and now - ts <= max_age


def exp_buff_active(now=None):
    """The 3x Experience buff was seen within BUFF_SEEN_S (a missed frame or
    two does not end it; no frame for longer counts as not active)."""
    now = time.time() if now is None else now
    ts = float(getattr(state, "exp_buff_seen_ts", 0.0) or 0.0)
    return bool(ts) and now - ts <= BUFF_SEEN_S


def star_buff_seen_recently(now=None, buffs=None):
    """A star buff (one of `buffs`, or either) was seen within BUFF_SEEN_S."""
    now = time.time() if now is None else now
    ts = _star_seen_ts(buffs)
    return bool(ts) and now - ts <= BUFF_SEEN_S


def star_buff_active(now=None, buffs=None):
    """A star buff (one of `buffs`, or either) is on: seen within BUFF_SEEN_S, or still there at the last
    look at the buff column while a menu has hidden it since (at most
    BUFF_HIDDEN_MAX_S). Not looking is no sign that the buff ended: on
    2026-12-29 every menu open for over 10 s dropped the star park to `climb`,
    floor Auto came back on and the miner left the star floor. A move to a
    star floor needs `star_buff_seen_recently`."""
    now = time.time() if now is None else now
    if star_buff_seen_recently(now, buffs):
        return True
    seen = _star_seen_ts(buffs)
    looked = float(getattr(state, "buff_frame_ts", 0.0) or 0.0)
    return bool(seen and looked) and looked - seen <= BUFF_LAST_LOOK_S and now - seen <= BUFF_HIDDEN_MAX_S


def star_buff_wanted(now=None):
    """A star buff runs that a star activity of this strategy would use."""
    buffs = wanted_buffs()
    return bool(buffs) and star_buff_active(now, None if buffs == frozenset(STAR_BUFFS) else buffs)


BUFF_WATCH_EVERY_S = 4.0   # legacy star_buff_end cadence (BUFF_ZONE_MODE off)
BUFF_WATCH_MISSES = 3      # legacy: misses in a row (>= 8 s) before it queues the floor manager
BUFF_FAST_MISSES = 4       # BUFF_ZONE_MODE observe/act: stream frames without the icon ...
BUFF_FAST_MIN_S = 1.5      # ... spanning at least this long (a banner hides it for a frame or two)
S.add(_buff_miss_since=0.0)
S.add(_buff_eval_ts=0.0)


def buff_parked():
    """Parked on a star floor only because of the star buff (prestige-run
    buff park, or the buff_only / immediate modes); not the final follow."""
    return floor_view.buff_parked()


def release_buff_park(log, why="star buff ended"):
    """Leave a buff park at once (owner 2026-12-11: "immediately leaving the
    floor when buff is done"): clear the park and wake the floor Auto guard,
    which switches Auto back on as soon as it gets the action lock (before:
    its next 30 s check, up to ~45 s after the buff ended). The final follow
    (`floor_view.parked_final`) is not a buff park and is left alone."""
    if not floor_view.release_buff_park():
        return False
    # Owner 2026-12-20 ("drone unpause is happening too slowly"): the watcher
    # has seen the icon missing over several frames, so the buff is over now.
    # Without this the BUFF_SEEN_S grace kept `star_buff` true for the floor
    # check the end queued, which kept the park, and the climb (floor Auto on,
    # drones running) waited for the next 30 s check. A buff the strategy does
    # not go for may still run: its sighting stays (the prestige hold asks).
    forget_star_buffs(policy.current().star_buffs)
    log(f"[FLOORS] {why} -> leaving the star floor (floor Auto guard woken)")
    try:
        from features import floor_auto
        floor_auto.wake()
    except Exception:
        pass
    return True


def star_buff_end_detect(frame):
    """Watcher (owner 2026-12-10: the buff end was noticed 1-2 min late by the
    30 s floor manager): while parked for the buff, a frame without the icon of
    a buff the strategy goes for counts as a miss (shared with the floor manager's count, so the
    triggered run leaves at once). It runs on every star stream frame
    (Watcher.fast): BUFF_FAST_MISSES misses spanning BUFF_FAST_MIN_S is a hit.
    BUFF_ZONE_MODE off keeps the old pace: one look per BUFF_WATCH_EVERY_S,
    BUFF_WATCH_MISSES in a row."""
    img, gray, now = frame.img, frame.gray, frame.ts
    if not buff_parked():
        S._buff_miss_since = 0.0
        return None
    fast = str(getattr(s, "BUFF_ZONE_MODE", "act")).strip().lower() != "off"
    if not fast and now - S._buff_eval_ts < BUFF_WATCH_EVERY_S:
        return None
    S._buff_eval_ts = now
    if gray is None:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if star_buffs_on(gray) & policy.current().star_buffs:
        S._buff_misses = 0
        S._buff_miss_since = 0.0
        return None
    if column_covered(img):
        return None
    if not S._buff_miss_since:
        S._buff_miss_since = now
    S._buff_misses += 1
    need = BUFF_FAST_MISSES if fast else BUFF_WATCH_MISSES
    if S._buff_misses < need or (fast and now - S._buff_miss_since < BUFF_FAST_MIN_S):
        return None
    release_buff_park(bot_log, f"star buff gone ({S._buff_misses} checks)")
    return f"star buff gone ({S._buff_misses} checks)"
