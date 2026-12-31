# features/detect_level.py - the level fact and the prestige-level watcher
"""
The `level` watcher reads the HUD level from each Frame the frame loop
publishes (features/watch_list.py), once a second (owner 2026-12-31). It is
the only reader of the level digits: every good reading goes to
`state.current_level`, and one every NOTE_LEVEL_EVERY_S to
`run_tracker.note_level`. `_record_xp` keeps its once-per-60-s HUD
sample for the XP stall rule and temp/metrics.csv.

The digits are images/level/digit_*_tpl.png, loaded at startup; a match
per template above DETECT_LEVEL_THRESHOLD survives NMS by horizontal
distance and the left-to-right digits form the level (1..999).

A failed read keeps the last good level; after 120 s without a good one it
becomes None. A prestige (`run_tracker.mark_prestige`) or a confirmed level
drop clears it at once. Every reader asks `current_level(now)` for the
freshness rule, so menus, a failed capture or a stopped game need no
special case. The `prestige_level` watcher runs after `level`, every
5 s, never parses digits, and compares the run tracker
snapshot with the strategy's floor-mode prestige level. It returns nothing
unless the prestige interlock allows a prestige.

Workflow if-conditions (level_eq / level_gte / level_lte) consume
`current_level(now)` -> None when unavailable or stale.
"""
import glob
import os
import re
import time

import cv2
from core.image_io import read_image

import config.app_state as state
import config.settings as s

from features import run_tracker
from core.file_logger import bot_log


_DIGIT_RE = re.compile(r"digit_(\d)_tpl\.png$", re.IGNORECASE)

_started = False

# Loaded at startup: list of (digit:int, template_gray:np.ndarray, w:int, h:int)
_digit_templates = []


def _log(msg: str):
    level = getattr(s, "DETECT_LEVEL_LOG_LEVEL", "FULL")
    bot_log(msg, level)


def current_level(now=None):
    """The current HUD level, or None when unknown or older than 120 s.

    The one freshness rule for every reader: a stopped game, a menu or a
    failed capture simply lets the last good reading age out.
    """
    level = getattr(state, "current_level", None)
    if level is None:
        return None
    ts = float(getattr(state, "current_level_ts", 0.0) or 0.0)
    if not ts:
        return None
    now = time.time() if now is None else float(now)
    if now - ts > run_tracker.LEVEL_STALE_AFTER_S:
        return None
    return int(level)


def _load_digit_templates():
    """Discover images/level/digit_*_tpl.png files and load them as grayscale."""
    global _digit_templates
    _digit_templates = []
    from config.settings import IMG_DIR
    level_dir = os.path.join(str(IMG_DIR), "level")
    if not os.path.isdir(level_dir):
        return 0
    for path in sorted(glob.glob(os.path.join(level_dir, "digit_*_tpl.png"))):
        m = _DIGIT_RE.search(os.path.basename(path))
        if not m:
            continue
        digit = int(m.group(1))
        img = read_image(path, cv2.IMREAD_GRAYSCALE)
        if img is None:
            continue
        h, w = img.shape[:2]
        _digit_templates.append((digit, img, w, h))
    return len(_digit_templates)


_xp_logged = 0.0
XP_LOG_INTERVAL_S = 300.0
XP_RECORD_INTERVAL_S = 60.0
_last_xp_record_ts = None
_last_error_log_ts = 0.0
_last_error_reason = ""


def _record_xp(level, img):
    """Owner request 2026-12-03: with each level scan, keep XP, XP needed,
    the auto-fire bomb and whether the miner sits on a star floor, to judge
    exp per level (e.g. what star chasing costs). Rows go to
    temp/metrics.csv only; a compact [XP] line is logged every 5 min."""
    global _xp_logged
    from core.digit_reader import read_gold, read_xp
    from features import floors, metrics
    xp = read_xp(img) if img is not None and getattr(img, "ndim", 0) in (2, 3) else None
    bomb = floors.S._applied or "unknown"
    from features import floor_view
    star = 1 if floor_view.star_active() else 0
    metrics.record("level", int(level), log=False)
    if xp:
        metrics.record("xp", xp[0], log=False)
        metrics.record("xp_needed", xp[1], log=False)
        # 2026-12-09: the HUD gold balance with each scan, for the gold
        # economy (Midas income, Buy All spending, Exp Gain on floors 49+).
        gold = read_gold(img)
        if gold is not None:
            metrics.record("gold", gold, log=False)
    metrics.record("autofire_bomb", bomb, log=False)
    if xp:
        from features import run_tracker
        run_tracker.note_xp(level, xp[0], xp[1], bomb)
    metrics.record("star_floor", star, log=False)
    # 2026-12-07: the floor with each scan ("" while unknown or stale), so
    # tools/xp_rates.py can attribute every XP sample to a floor.
    floor = getattr(state, "current_floor", None)
    stale = getattr(state, "current_floor_stale", False)
    metrics.record("xp_floor", "" if floor is None or stale else int(floor), log=False)
    if floor is not None and not stale:
        from features import econ
        econ.note_floor(floor)   # the run's deepest floor (features/econ.py)
    if time.time() - _xp_logged >= XP_LOG_INTERVAL_S:
        _xp_logged = time.time()
        shown = f"{xp[0]:.3g}/{xp[1]:.3g}" if xp else "unread"
        _log(f"[XP] level {level}, xp {shown}, auto-fire {bomb}, star floor {star}, "
             f"deepest floor {floors.S._max_floor}")


def parse_level(img):
    """The HUD level read from one frame (no capture; gray, or BGR converted):
    (level | None, reason)."""
    if not _digit_templates:
        return None, "no digit templates loaded"
    if img is not None and getattr(img, "ndim", 2) == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    roi = tuple(getattr(s, "DETECT_LEVEL_ROI", (0, 61, 60, 89)))
    threshold = float(getattr(s, "DETECT_LEVEL_THRESHOLD", 0.85))
    min_dx = int(getattr(s, "DETECT_LEVEL_NMS_MIN_DX_PX", 8))

    x1, y1, x2, y2 = roi
    h_img, w_img = img.shape[:2]
    x1 = max(0, min(int(x1), w_img))
    y1 = max(0, min(int(y1), h_img))
    x2 = max(x1, min(int(x2), w_img))
    y2 = max(y1, min(int(y2), h_img))
    if x2 <= x1 or y2 <= y1:
        return None, f"invalid ROI {roi}"
    area = img[y1:y2, x1:x2]

    # Collect all candidate peaks above threshold across all digit templates.
    # Each peak: (score, cx_in_roi, digit)
    peaks = []
    for digit, tpl, tw, th in _digit_templates:
        if area.shape[0] < th or area.shape[1] < tw:
            continue
        res = cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED)
        # Grab all matches above threshold
        ys, xs = (res >= threshold).nonzero()
        for py, px in zip(ys, xs):
            score = float(res[py, px])
            cx = int(px) + tw // 2
            peaks.append((score, cx, digit))

    if not peaks:
        return None, f"no digits matched above threshold {threshold:.2f}"

    # NMS: sort by score desc, accept peak if it's not within min_dx of
    # an already-accepted peak (on X axis — digits don't overlap horizontally).
    peaks.sort(key=lambda p: p[0], reverse=True)
    accepted = []
    for score, cx, digit in peaks:
        if any(abs(cx - acx) < min_dx for _s, acx, _d in accepted):
            continue
        accepted.append((score, cx, digit))

    if len(accepted) > 3:
        # Keep the 3 highest-confidence digits — extras are likely false positives.
        accepted.sort(key=lambda p: p[0], reverse=True)
        dropped = len(accepted) - 3
        accepted = accepted[:3]
        _log(f"[LEVEL] NMS kept 3 highest-confidence digits, dropped {dropped}")

    if len(accepted) < 1:
        return None, "no digits survived NMS"

    # Left-to-right by X
    accepted.sort(key=lambda p: p[1])
    digits_str = "".join(str(d) for _s, _x, d in accepted)
    try:
        value = int(digits_str)
    except ValueError:
        return None, f"parse failed from '{digits_str}'"

    if value < 1 or value > 999:
        return None, f"out of range: {value}"
    return value, ""


# The run tracker counts readings, not seconds: three low ones in a row are a
# prestige. At one a second a sprite over the digits for two seconds would be
# one, so it keeps the spacing it was built on.
NOTE_LEVEL_EVERY_S = 5.0
_last_note_ts = None

PRESTIGE_LEVEL_MIN_RUN_S = 600.0   # the prestige_check step's min_run_s


def _log_failure(reason, now):
    """Log a failed read at most once a minute unless the reason changes."""
    global _last_error_log_ts, _last_error_reason
    if reason != _last_error_reason or now - _last_error_log_ts >= 60.0:
        _last_error_reason = reason
        _last_error_log_ts = now
        _log(f"[LEVEL] Level scan failed: {reason}")


def _record_xp_sometimes(level, img, now):
    """Call _record_xp at most once per 60 s (the XP rule needs minutes)."""
    global _last_xp_record_ts
    if _last_xp_record_ts is not None and now - _last_xp_record_ts < XP_RECORD_INTERVAL_S:
        return
    _last_xp_record_ts = now
    try:
        _record_xp(level, img)
    except Exception as e:
        _log(f"[LEVEL] xp metrics failed: {type(e).__name__}: {e}")


def level_detect(frame):
    """Watcher check: read the HUD level from one Frame and record it.

    Every second this parses the digits and updates state.current_level (and
    its timestamp); every NOTE_LEVEL_EVERY_S it also feeds
    run_tracker.note_level once. A failed read keeps the
    last good level until 120 s have passed without a good one. _record_xp
    still runs once per 60 s. Returns None: this watcher records a fact."""
    global _last_note_ts
    if not getattr(state, "detect_level_enabled", True):
        state.current_level = None
        return None
    if frame is None or getattr(frame, "img", None) is None:
        return None
    now = float(frame.ts)
    img = frame.gray if getattr(frame, "gray", None) is not None else frame.img
    level, reason = parse_level(img)
    if level is None:
        state.detect_level_last_error = reason
        current = getattr(state, "current_level", None)
        last_ts = float(getattr(state, "current_level_ts", 0.0) or 0.0)
        if current is not None and current_level(now) is None:
            state.current_level = None
            _log(f"[LEVEL] no good reading for {now - last_ts:.0f} s -> level unknown")
        _log_failure(reason, now)
        return None
    state.current_level = int(level)
    state.current_level_ts = now
    state.detect_level_last_error = ""
    if _last_note_ts is not None and 0 <= now - _last_note_ts < NOTE_LEVEL_EVERY_S:
        return None
    _last_note_ts = now
    try:
        run_tracker.note_level(level, now)
    except Exception as e:
        _log(f"[LEVEL] run tracker update failed: {type(e).__name__}: {e}")
    # note_level clears the level when it confirms a drop / new run.
    if state.current_level is not None:
        _record_xp_sometimes(level, img, now)
    return None


def prestige_level_detect(frame):
    """Watcher check: compare the run tracker snapshot with the strategy's
    prestige level (`prestige_gate.early_check_level`: the level rule's level,
    or its "at the latest" level when that is higher). Never reads digits; the
    `level` watcher runs before this one on the same Frame and feeds
    run_tracker.note_level once. Returns a hit only while the prestige
    interlock allows a prestige and the current level reading is fresh
    (within 120 s). A hit only queues the `auto_prestige` check."""
    from features import prestige_gate
    from features.policy import strategy
    if not prestige_gate.prestige_allowed()[0]:
        return None
    target = prestige_gate.early_check_level(strategy.current().prestige)
    if not target:
        return None
    now = float(getattr(frame, "ts", time.time()) or time.time())
    level = current_level(now)
    if level is None or run_tracker.drop_pending(level):
        # No reading, or one far below the tracked run's best: a prestige the
        # tracker has not confirmed yet. The best level is then the old run's.
        return None
    snap = run_tracker.snapshot()
    if (snap.get("best_level") or 0) >= target and (snap.get("run_s") or 0) >= PRESTIGE_LEVEL_MIN_RUN_S:
        return f"level {snap['best_level']} >= prestige level {target}"
    return None


def _reset_watchers():
    try:
        from features import watch_list
        for name in ("level", "prestige_level"):
            w = watch_list.get(name)
            if w is not None:
                w.last_run_ts = 0.0
    except Exception:
        pass


def start():
    """Load digit templates once at startup (idempotent). No worker thread:
    the `level` watcher on the frame loop does the scans."""
    global _started
    if _started:
        return
    _started = True
    n = _load_digit_templates()
    state.detect_level_digits_loaded = n
    if n == 0:
        bot_log("[LEVEL] Level detection disabled: no digit templates found in images/level/",
                getattr(s, "DETECT_LEVEL_LOG_LEVEL", "FULL"))
        return
    bot_log(f"[LEVEL] Level detection armed ({n} digit templates loaded)",
            getattr(s, "DETECT_LEVEL_LOG_LEVEL", "FULL"))


def toggle() -> bool:
    """Flip state.detect_level_enabled. Returns the new value."""
    new = not bool(getattr(state, "detect_level_enabled", True))
    state.detect_level_enabled = new
    if new:
        _reset_watchers()
    else:
        state.current_level = None
        state.current_level_ts = 0.0
    _log(f"[LEVEL] toggled -> {'ON' if new else 'OFF'}")
    return new


def trigger_now():
    """Make the next frame scan immediately (dashboard Scan now)."""
    _reset_watchers()
