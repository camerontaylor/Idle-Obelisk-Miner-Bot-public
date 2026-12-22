# features/founders.py - Founders lootbox detection and claim action
"""Detect and claim Founders lootboxes for the Founders Bundle workflow.

The workflow owns timing, the Auto switch and the action lock. `check(frame)`
is the read-only watcher check on the shared Frame. `claim(...)` is the bounded
action: it checks each fresh frame with the same guard before tapping, counts
only successful taps and queues the urgent bomb rotation after each claim.
"""
import time

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from core.file_logger import bot_log
from core.screen_cache import get_screen
from core import stuck_guard
from core.tapper import tap
from features.menu_guard import menu_open as _menu_open


def _log(msg: str, level_attr: str = "FOUNDERS_LOG_LEVEL", log=None):
    if log is not None:
        log(msg)
    else:
        bot_log(msg, getattr(s, level_attr, "FULL"))


def _click(cx: int, cy: int, what: str, log=None):
    j = int(getattr(s, "FOUNDERS_TAP_JITTER_PX", 4))
    _log(f"[FOUNDERS] tap {what} at ({cx},{cy}) jitter=+/-{j}px",
         "FOUNDERS_LOG_LEVEL_CLICK", log)
    stuck_guard.name_next(f"founders:{what}")
    ok = tap(cx, cy, jitter=j)
    if not ok:
        _log(f"[FOUNDERS] tap failed: {what} at ({cx},{cy})", "FOUNDERS_LOG_LEVEL_CLICK", log)
    return ok


def _find_crate_by_color(img_bgr, roi):
    """Find the Founders crate by colour: its orange emblem ring (about 40 x 40
    px at 900 x 1600) with a blue strap on each side. The balloon animates and
    drifts, so a grayscale template scores only 0.5-0.66 on it, while this
    test scored 1.0 on every crate and 0.0 on 250+ other frames (2026-12-03).
    Returns the find_template result shape; score = weaker strap / 250 px.
    The best-scoring crate (the first on a tie) when several are on screen."""
    best = {"found": False, "score": 0.0, "cx": 0, "cy": 0, "x": 0, "y": 0, "w": 0, "h": 0}
    for crate in _crate_candidates(img_bgr, roi):
        if crate["score"] > best["score"]:
            best = crate
    best = dict(best)
    best["found"] = best["score"] >= 0.6
    return best


def find_crates_by_color(img_bgr, roi):
    """Every Founders crate on screen (_find_crate_by_color's test), found
    ones only. 2026-12-05 14:07: two crates fell at once on a space floor and
    the star catcher, which only knew the best one, took the other crate's
    parachute for a star."""
    return [dict(c, found=True) for c in _crate_candidates(img_bgr, roi) if c["score"] >= 0.6]


def _crate_candidates(img_bgr, roi):
    """[result dict] for each emblem-shaped orange ring, scored by its straps."""
    out = []
    x1, y1, x2, y2 = (int(v) for v in roi)
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    hue, sat, val = (hsv[..., i].astype(np.int16) for i in range(3))
    blue = ((hue >= 98) & (hue <= 112) & (sat >= 140) & (val >= 140)).astype(np.uint8)
    orange = ((hue >= 5) & (hue <= 25) & (sat >= 150) & (val >= 170)).astype(np.uint8)
    count, _labels, stats, cents = cv2.connectedComponentsWithStats(orange[y1:y2, x1:x2], 8)
    for i in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[i])
        if not (30 <= w <= 56 and 30 <= h <= 56 and abs(w - h) <= 12 and 450 <= area <= 1500):
            continue
        cx, cy = int(cents[i][0]) + x1, int(cents[i][1]) + y1
        left = int(blue[max(0, cy - 25):cy + 25, max(0, cx - 75):max(0, cx - 22)].sum())
        right = int(blue[max(0, cy - 25):cy + 25, cx + 22:cx + 75].sum())
        score = min(1.0, min(left, right) / 250.0)
        out.append({"found": False, "score": score, "cx": cx, "cy": cy, "x": x + x1, "y": y + y1, "w": w, "h": h})
    return out


def _guard(img):
    """The one Founders guard: a crate found by colour and no full-screen menu."""
    if not isinstance(img, np.ndarray) or img.ndim != 3:
        return None
    roi = tuple(getattr(s, "FOUNDERS_DETECT_ROI", (110, 201, 753, 1021)))
    m = _find_crate_by_color(img, roi)
    if not m["found"] or _menu_open(img):
        return None
    return m


def check(frame):
    """Watcher check: a Founders crate on the shared Frame, or None."""
    img = frame.img if frame is not None else None
    try:
        m = _guard(img)
    except Exception:
        return None
    if m is None:
        return None
    return f"founders crate at ({m['cx']},{m['cy']})"


# Workflow queued after a successful claim: a Founders reward includes free
# Cherry charges ("next bomb is free"). Owner 2026-12-14: run the whole bomb
# rotation at once (Battery, Gem, Cherry, Battery, D20, then Chain/Infinity
# above their excess) so none of the free charges are wasted; it was a
# Battery-only Fire All (bomb_spend_cherry). Queued urgent: Smart Craft yields.
FOLLOWUP_WORKFLOW = "bomb_basic_rotation_all"
FOLLOWUP_PRIORITY = "urgent"


def _queue_followup(log=None):
    try:
        from features import workflows
        if workflows.queue_run(FOLLOWUP_WORKFLOW, priority=FOLLOWUP_PRIORITY):
            _log(f"[FOUNDERS] queued '{FOLLOWUP_WORKFLOW}' ({FOLLOWUP_PRIORITY}) "
                 "to spend the claimed Cherry charges", log=log)
    except Exception as exc:  # never let the follow-up break a claim
        _log(f"[FOUNDERS] could not queue '{FOLLOWUP_WORKFLOW}': {exc}", log=log)


def _fresh_screen():
    slot = getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr")
    img, _, _ = get_screen(slot, max_age=0.0, force=True, color=True)
    return img


def claim(cancelled=lambda: False, log=None):
    """Claim up to FOUNDERS_MAX_CLAIMS_PER_CYCLE crates on fresh frames.

    Runs under the action lock or lock-free through the workflow engine, whose
    tap hook takes the lock at the first tap. Returns the number claimed."""
    limit = int(getattr(s, "FOUNDERS_MAX_CLAIMS_PER_CYCLE", 3))
    claimed = 0
    for _ in range(max(0, limit)):
        if cancelled():
            break
        img = _fresh_screen()
        if img is None:
            _log("[FOUNDERS] no screenshot -> skipping", log=log)
            break
        try:
            m = _guard(img)
        except Exception as exc:
            _log(f"[FOUNDERS] detector error: {type(exc).__name__}: {exc}", log=log)
            break
        if m is None:
            if claimed == 0:
                _log("[FOUNDERS] no crate visible", log=log)
            break
        _log(f"[FOUNDERS] founders lootbox detected (score={m['score']:.3f}) -> clicking", log=log)
        if not _click(m["cx"], m["cy"], "founders-lootbox", log=log):
            _log("[FOUNDERS] detected bundle tap failed -> not counted", log=log)
            break
        claimed += 1
        state.founders_clicked_count = getattr(state, "founders_clicked_count", 0) + 1
        state.founders_last_click_ts = time.time()
        _queue_followup(log=log)
        if cancelled():
            break
    if claimed:
        _log(f"[FOUNDERS] claimed {claimed} bundle(s)", log=log)
    return claimed
