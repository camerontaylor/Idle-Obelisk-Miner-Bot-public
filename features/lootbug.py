# features/lootbug.py - Auto-click in-game Lootbug
"""
Periodically checks whether a Lootbug is on screen and taps it.

Flow:
    1. Wait LOOTBUG_CHECK_INTERVAL_S +/- LOOTBUG_INTERVAL_VARIANCE_PCT between scans.
    2. Skip the tick if the game isn't running.
    3. Reuse temp/game_scr.png if younger than LOOTBUG_SCREEN_REUSE_AGE_S,
       otherwise pull a fresh frame into temp/lootbug_scr.png, and match
       LOOTBUG_TEMPLATE inside LOOTBUG_DETECT_ROI without the action lock.
       Nothing visible -> done (no lock taken).
    4. A lootbug (or an open Buy box) is visible: take the global
       ingame_action_lock. If another feature holds it, wait up to
       LOOTBUG_LOCK_WAIT_S (listed in state.workflows_waiting, so Smart Craft
       pauses for it) and re-detect on a fresh frame afterwards; still busy ->
       retry after LOOTBUG_BUSY_RETRY_S.
    5. With the lock: tap the lootbug / resume the Buy dialog.
    6. Tap the matched lootbug (jitter), wait LOOTBUG_POST_CLICK_DELAY_S,
       then find lootbug_buy_bonus.png inside LOOTBUG_BONUS_BUY_ROI and
       verify dismissal after each tap. Retry up to BUY_MAX_ATTEMPTS,
       yielding early when Founders is due. Close is tapped only when
       LOOTBUG_CLOSE_POPUP is enabled (default off): after a verified Buy
       or after exhausted attempts, if the popup's close button is visible.

The worker runs in its own daemon thread, gated by `state.lootbug_enabled`
(toggleable via WebUI).
"""
import glob
import math
import os
from pathlib import Path
import random
import threading
import time

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from config.settings import BASE_DIR

from core.file_logger import bot_log
from core.screen_cache import get_screen, get_cached_screen
from core.vision import find_template
from core import stuck_guard
from core.tapper import tap
from core.game_state import is_game_running


_thread = None
_thread_started = False
_stop_evt = threading.Event()
_wake_evt = threading.Event()   # set to make the worker run a cycle ASAP


def _log(msg: str, level_attr: str = "LOOTBUG_LOG_LEVEL"):
    level = getattr(s, level_attr, "FULL")
    bot_log(msg, level)


def _get_screen_for_scan():
    """Reuse the shared game screenshot if fresh, else pull our own."""
    shared_slot = getattr(s, "LOOTBUG_SHARED_SCREEN_SLOT", "game_scr")
    own_slot = getattr(s, "LOOTBUG_OWN_SCREEN_SLOT", "lootbug_scr")
    max_age = float(getattr(s, "LOOTBUG_SCREEN_REUSE_AGE_S", 5.0))

    img, _, _ = get_cached_screen(shared_slot, max_age=max_age)
    if img is not None:
        return img
    img, _, _ = get_screen(own_slot, max_age=0.0, force=True)
    return img


def _fresh_own_screen():
    own_slot = getattr(s, "LOOTBUG_OWN_SCREEN_SLOT", "lootbug_scr")
    img, _, _ = get_screen(own_slot, max_age=0.0, force=True)
    return img


def _resolve_templates(pattern_attr: str = "LOOTBUG_TEMPLATE_GLOB",
                       single_attr: str = "LOOTBUG_TEMPLATE") -> list:
    """Expand a glob attr into a list of rel-paths under images/.
    Falls back to a single-file attr if no glob configured."""
    img_dir = os.path.join(str(BASE_DIR), "images")
    pattern = getattr(s, pattern_attr, None)
    if pattern:
        abs_pattern = os.path.join(img_dir, pattern.replace("/", os.sep))
        matches = sorted(glob.glob(abs_pattern))
        rels = [os.path.relpath(p, img_dir).replace(os.sep, "/") for p in matches]
        if rels:
            return rels
        _log(f"[LOOTBUG] glob '{pattern}' matched no files under images/")
    single = getattr(s, single_attr, None)
    return [single] if single else []


def _find_any_template(img, roi, thr,
                       pattern_attr: str = "LOOTBUG_TEMPLATE_GLOB",
                       single_attr: str = "LOOTBUG_TEMPLATE") -> dict:
    """Try each template; return first hit (or last miss with best score)."""
    templates = _resolve_templates(pattern_attr, single_attr)
    if not templates:
        return {"found": False, "score": 0.0, "template": None}

    best = {"found": False, "score": -1.0, "template": None}
    for tpl in templates:
        m = find_template(img, tpl, roi=roi, threshold=thr)
        if m["found"]:
            m["template"] = tpl
            return m
        if m["score"] > best["score"]:
            best = dict(m)
            best["template"] = tpl
    return best


def _click(cx: int, cy: int, what: str):
    j = int(getattr(s, "LOOTBUG_TAP_JITTER_PX", 4))
    _log(f"[LOOTBUG] tap {what} at ({cx},{cy}) jitter=+/-{j}px",
         "LOOTBUG_LOG_LEVEL_CLICK")
    stuck_guard.name_next(f"lootbug:{what}")
    ok = tap(cx, cy, jitter=j)
    if not ok:
        _log(f"[LOOTBUG] tap failed: {what} at ({cx},{cy})", "LOOTBUG_LOG_LEVEL_CLICK")
    return ok


def _founders_due() -> bool:
    if not getattr(state, "founders_enabled", False):
        return False
    if getattr(state, "founders_followup_pending", False):
        return True
    deadline = float(getattr(state, "founders_next_check_ts", 0.0))
    lookahead = float(getattr(s, "LOOTBUG_FOUNDERS_LOOKAHEAD_S", 5.0))
    return deadline <= time.time() + lookahead


def _close_popup(thr: float, reason: str) -> bool:
    """Opt-in: tap the popup's close button if it is visible on a fresh frame.
    Returns True when a close tap was sent (dismissal is checked and logged)."""
    if not getattr(s, "LOOTBUG_CLOSE_POPUP", False):
        return False
    if not state.lootbug_enabled or _stop_evt.is_set():
        return False
    template = s.LOOTBUG_POPUP_CLOSE_TEMPLATE
    roi = tuple(s.LOOTBUG_POPUP_CLOSE_ROI)
    img = _fresh_own_screen()
    if img is None:
        _log("[LOOTBUG] no screenshot for the close check", "LOOTBUG_LOG_LEVEL_BONUS")
        return False
    close = find_template(img, template, roi=roi, threshold=thr)
    if not close["found"]:
        _log(f"[LOOTBUG] popup closed already ({reason}; close score={close['score']:.3f})",
             "LOOTBUG_LOG_LEVEL_BONUS")
        return False
    if not _click(close["cx"], close["cy"], f"popup close ({reason})"):
        return False
    _sleep_interruptible(0.8)
    check = _fresh_own_screen()
    still = check is not None and find_template(check, template, roi=roi, threshold=thr)["found"]
    _log(f"[LOOTBUG] popup {'still open' if still else 'closed'} after close tap",
         "LOOTBUG_LOG_LEVEL_BONUS")
    return True


def _buy_when_visible(thr: float) -> bool:
    """Bound Buy retries while retaining the caller's action lock."""
    limit = int(getattr(s, "LOOTBUG_BUY_MAX_ATTEMPTS", 5))
    for attempt in range(1, limit + 1):
        waited_after_tap = False
        if not state.lootbug_enabled or _stop_evt.is_set():
            return False
        if _founders_due():
            _log("[LOOTBUG] Founders check due -> aborting Buy search and releasing action lock",
                 "LOOTBUG_LOG_LEVEL_BONUS")
            return False
        _log(f"[LOOTBUG] buy attempt {attempt}/{limit}", "LOOTBUG_LOG_LEVEL_BONUS")
        popup_img = _fresh_own_screen()
        if popup_img is not None:
            bm = find_template(popup_img, s.LOOTBUG_BONUS_BUY_TEMPLATE,
                               roi=tuple(s.LOOTBUG_BONUS_BUY_ROI), threshold=thr)
            if bm["found"]:
                jitter = int(s.LOOTBUG_BONUS_TAP_JITTER_PX)
                _log(f"[LOOTBUG] buy box detected (score={bm['score']:.3f}) "
                     f"-> tap near target center ({bm['cx']},{bm['cy']}); "
                     f"position jitter +/-{jitter}px per axis applied by tapper",
                     "LOOTBUG_LOG_LEVEL_BONUS")
                if not state.lootbug_enabled or _stop_evt.is_set():
                    return False
                if tap(bm["cx"], bm["cy"], jitter=jitter):
                    # ADB success does not mean the game accepted the purchase.
                    delay = max(0.1, float(s.LOOTBUG_BUY_RETRY_S))
                    state.lootbug_next_check_ts = time.time() + delay
                    _sleep_interruptible(delay)
                    waited_after_tap = True
                    if not state.lootbug_enabled or _stop_evt.is_set():
                        return False
                    check_img = _fresh_own_screen()
                    if check_img is not None:
                        check = find_template(check_img, s.LOOTBUG_BONUS_BUY_TEMPLATE,
                                              roi=tuple(s.LOOTBUG_BONUS_BUY_ROI), threshold=thr)
                        if not check["found"]:
                            state.lootbug_bonus_count = getattr(state, "lootbug_bonus_count", 0) + 1
                            _log("[LOOTBUG] Buy box absent after tap; reward not independently verified",
                                 "LOOTBUG_LOG_LEVEL_BONUS")
                            _close_popup(thr, "after Buy")
                            return True
                        _log("[LOOTBUG] Buy box still visible after tap -> retrying",
                             "LOOTBUG_LOG_LEVEL_BONUS")
                    else:
                        _log("[LOOTBUG] no verification screenshot -> retrying without counting",
                             "LOOTBUG_LOG_LEVEL_BONUS")
                else:
                    _log("[LOOTBUG] buy tap failed -> retrying", "LOOTBUG_LOG_LEVEL_BONUS")
            else:
                _log(f"[LOOTBUG] buy box obscured/not found (score={bm['score']:.3f}) -> retrying",
                     "LOOTBUG_LOG_LEVEL_BONUS")
        else:
            _log("[LOOTBUG] no buy screenshot -> retrying", "LOOTBUG_LOG_LEVEL_BONUS")
        if attempt == limit:
            closing = bool(getattr(s, "LOOTBUG_CLOSE_POPUP", False))
            _log(f"[LOOTBUG] Buy search exhausted after {limit} attempts -> "
                 f"giving up this cycle and releasing action lock "
                 f"({'closing the popup' if closing else 'no Close tap'})",
                 "LOOTBUG_LOG_LEVEL_BONUS")
            if _close_popup(thr, "Buy not found"):
                return False
            if (getattr(s, "LOOTBUG_TRIGGER_FOUNDERS_ON_BUY_FAILURE", False)
                    and state.lootbug_enabled and not _stop_evt.is_set()):
                from features import founders
                _log("[LOOTBUG] Buy attempts exhausted -> triggering Founders recovery",
                     "LOOTBUG_LOG_LEVEL_BONUS")
                founders.recover_from_lootbug(
                    cancelled=lambda: not state.lootbug_enabled or _stop_evt.is_set())
            return False
        if not waited_after_tap:
            delay = max(0.1, float(s.LOOTBUG_BUY_RETRY_S))
            state.lootbug_next_check_ts = time.time() + delay
            _sleep_interruptible(delay)
    return False


MENU_CLOSE_TEMPLATE = Path(__file__).resolve().parents[1] / "images" / "workflows" / "menu" / "close_menu_tpl.png"
MENU_CLOSE_ROI = (400, 1440, 700, 1590)
_menu_tpl = None


def _menu_open(img) -> bool:
    """A full-screen menu is open (its red X replaces the main-menu button).
    Matched directly with OpenCV on a real 900 x 1600 frame; anything else
    counts as no menu."""
    global _menu_tpl
    if not isinstance(img, np.ndarray) or img.ndim not in (2, 3) or img.shape[0] < MENU_CLOSE_ROI[3]:
        return False
    if _menu_tpl is None:
        _menu_tpl = cv2.imread(str(MENU_CLOSE_TEMPLATE), cv2.IMREAD_GRAYSCALE)
        if _menu_tpl is None:
            return False
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    x1, y1, x2, y2 = MENU_CLOSE_ROI
    area = gray[y1:y2, x1:x2]
    if area.shape[0] < _menu_tpl.shape[0] or area.shape[1] < _menu_tpl.shape[1]:
        return False
    return float(cv2.minMaxLoc(cv2.matchTemplate(area, _menu_tpl, cv2.TM_CCOEFF_NORMED))[1]) >= 0.9


def _detect(img):
    """(lootbug match, Buy-box match or None) on `img`. The Buy box is only
    checked when no lootbug is visible (an open dialog to resume)."""
    thr = float(getattr(s, "LOOTBUG_MATCH_THRESHOLD", 0.8))
    roi = tuple(getattr(s, "LOOTBUG_DETECT_ROI", (253, 650, 463, 952)))
    m = _find_any_template(img, roi, thr)
    if m["found"] and _menu_open(img):
        # Lootbugs only crawl on the mine. The Tier 4 artifact row on the
        # Prestige page scored 0.884 here (2026-12-03 11:42).
        m = dict(m, found=False)
    if m["found"]:
        return m, None
    # Recover an open dialog, including one left behind by a Founders yield.
    # This cached match is only a hint; Buy always uses a fresh capture.
    buy = find_template(img, s.LOOTBUG_BONUS_BUY_TEMPLATE,
                        roi=tuple(s.LOOTBUG_BONUS_BUY_ROI), threshold=thr)
    # Banked lootbugs (2026-12-03): the game now stores lootbugs instead of
    # letting them crawl across the mine; a counter with a bug icon and an
    # "All" icon shows in the left column. Tapping "All" twice loots them all
    # and opens the usual buff dialog (Buy Checked).
    if not buy["found"] and not _menu_open(img):
        bank = find_template(img, getattr(s, "LOOTBUG_BANK_TEMPLATE", "Lootbug/lootbug_bank_all.png"),
                             roi=tuple(getattr(s, "LOOTBUG_BANK_ROI", (0, 480, 160, 1000))),
                             threshold=float(getattr(s, "LOOTBUG_BANK_THRESHOLD", 0.85)))
        if bank["found"] and getattr(state, "target_saves_gems", False):
            # A targeted upgrade needs its gems (Gild Statue): Buy Checked
            # would spend them, so the banked lootbugs wait.
            bank = dict(bank, found=False)
        if bank["found"]:
            return dict(bank, bank=True, template="bank"), None
    return m, buy


def _run_scan_cycle(img=None, detected=None) -> bool:
    """Open a Lootbug or resume an existing Buy dialog and verify Buy taps.
    `img`/`detected` reuse a detection made just before the lock was taken.
    Return True for a Lootbug tap or observed Buy dismissal."""
    if img is None:
        img = _get_screen_for_scan()
    if img is None:
        _log("[LOOTBUG] no screenshot -> skipping cycle")
        return False

    thr = float(getattr(s, "LOOTBUG_MATCH_THRESHOLD", 0.8))
    m, buy = detected if detected is not None else _detect(img)

    # --- Regular lootbug ---
    lootbug_clicked = False
    if not m["found"]:
        if buy is not None and buy["found"]:
            _log("[LOOTBUG] existing Buy box detected -> resuming bounded Buy search",
                 "LOOTBUG_LOG_LEVEL_BONUS")
            _sleep_interruptible(float(s.LOOTBUG_POST_CLICK_DELAY_S))
            return _buy_when_visible(thr)
        _log(f"[LOOTBUG] no lootbug present (best_score={m['score']:.3f} thr={thr} tpl={m.get('template')})",
             "LOOTBUG_LOG_LEVEL_DETECT")
    elif m.get("bank"):
        _log(f"[LOOTBUG] banked lootbugs (score={m['score']:.3f}) -> loot all",
             "LOOTBUG_LOG_LEVEL_DETECT")
        # First tap shows "Tap again to loot all", the second loots.
        if not _click(m["cx"], m["cy"], "banked lootbugs (All)"):
            return False
        _sleep_interruptible(0.4)
        if not _click(m["cx"], m["cy"], "banked lootbugs (All, confirm)"):
            return False
        state.lootbug_clicked_count = getattr(state, "lootbug_clicked_count", 0) + 1
        state.lootbug_last_click_ts = time.time()
        lootbug_clicked = True
        # The loot summary floats over Buy Checked for a few seconds.
        _sleep_interruptible(float(s.LOOTBUG_POST_CLICK_DELAY_S) + 2.0)
        _buy_when_visible(thr)
    else:
        _log(f"[LOOTBUG] lootbug detected via {m.get('template')} (score={m['score']:.3f}) -> clicking",
             "LOOTBUG_LOG_LEVEL_DETECT")
        if not _click(m["cx"], m["cy"], "lootbug"):
            return False

        state.lootbug_clicked_count = getattr(state, "lootbug_clicked_count", 0) + 1
        state.lootbug_last_click_ts = time.time()
        lootbug_clicked = True

        # Keep the action lock only for this bounded Buy search.
        _sleep_interruptible(float(s.LOOTBUG_POST_CLICK_DELAY_S))
        _buy_when_visible(thr)

    return lootbug_clicked


def _acquire_when_seen(lock) -> str:
    """A lootbug is visible: take the action lock, waiting up to
    LOOTBUG_LOCK_WAIT_S for its holder. While waiting, the lootbug is listed in
    state.workflows_waiting so Smart Craft pauses for it like for a workflow.
    Returns "now" (free at once), "waited" or "" (not taken)."""
    if lock.acquire(blocking=False):
        return "now"
    wait_s = float(getattr(s, "LOOTBUG_LOCK_WAIT_S", 45.0))
    if wait_s <= 0:
        _log("[LOOTBUG] another feature is busy -> postponing", "LOOTBUG_LOG_LEVEL_BUSY")
        return ""
    _log(f"[LOOTBUG] lootbug visible, another feature is busy -> waiting up to {wait_s:.0f}s "
         "for the action lock", "LOOTBUG_LOG_LEVEL_BUSY")
    waiting = getattr(state, "workflows_waiting", None)
    since = getattr(state, "workflows_waiting_since", None)
    if since is not None:
        since.setdefault("lootbug", time.time())
    slices = max(1, int(math.ceil(wait_s / 5.0)))
    try:
        for _ in range(slices):  # 5 s slices so the waiting entry stays fresh
            if waiting is not None:
                waiting["lootbug"] = time.time()
            if (getattr(state, "automation_paused", False) or not state.lootbug_enabled
                    or _stop_evt.is_set()):
                return ""
            if lock.acquire(timeout=min(5.0, wait_s)):
                return "waited"
    finally:
        if waiting is not None:
            waiting.pop("lootbug", None)
        if since is not None:
            since.pop("lootbug", None)
    _log("[LOOTBUG] action lock still busy -> postponing", "LOOTBUG_LOG_LEVEL_BUSY")
    return ""


def _grainbow_floor() -> bool:
    """A drone pause mode is set and the Stars worker's last frames show a
    rainbow floor (owner 2026-12-04: a lootbug tap ended a paused floor)."""
    try:
        from features import catcher, drone_pause
        return drone_pause._last_mode not in (None, "off") and catcher.rainbow_lasting() > 0
    except Exception:
        return False


def _try_run_with_lock() -> str:
    """Look for a lootbug without the action lock; take the lock (waiting for
    it if needed) only when one is visible, then run a cycle.
    Returns: "ok" | "busy" | "no_game" | "founders_due"
    """
    if _founders_due():
        _log("[LOOTBUG] Founders check due soon/pending -> waiting without action lock",
             "LOOTBUG_LOG_LEVEL_BUSY")
        return "founders_due"
    if not is_game_running():
        _log("[LOOTBUG] game not running -> skipping tick")
        return "no_game"

    lock = getattr(state, "ingame_action_lock", None)
    if lock is None:
        # No lock available — just run.
        _run_scan_cycle()
        return "founders_due" if _founders_due() else "ok"

    if getattr(state, "automation_paused", False):
        _log("[LOOTBUG] automation paused -> postponing", "LOOTBUG_LOG_LEVEL_BUSY")
        return "busy"
    # Detection is read-only: no lock while nothing is there.
    img = _get_screen_for_scan()
    if img is None:
        _log("[LOOTBUG] no screenshot -> skipping cycle")
        return "ok"
    detected = _detect(img)
    m, buy = detected
    if not m["found"] and not (buy is not None and buy["found"]):
        thr = float(getattr(s, "LOOTBUG_MATCH_THRESHOLD", 0.8))
        _log(f"[LOOTBUG] no lootbug present (best_score={m['score']:.3f} thr={thr} tpl={m.get('template')})",
             "LOOTBUG_LOG_LEVEL_DETECT")
        return "ok"
    if _grainbow_floor():
        _log("[LOOTBUG] rainbow floor with a drone pause mode set -> waiting (a tap ends the pause)",
             "LOOTBUG_LOG_LEVEL_BUSY")
        return "busy"
    taken = _acquire_when_seen(lock)
    if not taken:
        return "busy"
    try:
        if _founders_due():
            return "founders_due"
        if taken == "now":
            _run_scan_cycle(img, detected)   # the frame is at most LOOTBUG_SCREEN_REUSE_AGE_S old
        else:
            _run_scan_cycle(_fresh_own_screen())  # waited: the lootbug may have moved or gone
    finally:
        lock.release()
    return "founders_due" if _founders_due() else "ok"


def _next_scan_delay(interval: float) -> float:
    """Sample once per regular cycle; the worker publishes this same delay."""
    variance = min(100.0, max(0.0, float(s.LOOTBUG_INTERVAL_VARIANCE_PCT)))
    factor = 1.0 + random.uniform(-variance, variance) / 100.0 if variance else 1.0
    return max(0.1, interval * factor)


def _worker():
    _log("[LOOTBUG] worker thread started")
    _sleep_interruptible(3.0)
    while not _stop_evt.is_set():
        try:
            interval = float(getattr(s, "LOOTBUG_CHECK_INTERVAL_S", 180.0))
            busy_retry = float(getattr(s, "LOOTBUG_BUSY_RETRY_S", 15.0))

            if not getattr(state, "lootbug_enabled", False):
                state.lootbug_next_check_ts = 0.0
                # Use interruptible sleep so a toggle-ON wake doesn't get
                # buffered and trigger an extra cycle after the first run.
                _sleep_interruptible(min(5.0, interval))
                continue

            result = _try_run_with_lock()
            if not state.lootbug_enabled:
                state.lootbug_next_check_ts = 0.0
                continue
            if result == "founders_due":
                wait = min(1.0, interval)
            elif result == "busy":
                wait = min(busy_retry, interval)
            elif result == "no_game":
                wait = min(30.0, interval)
            else:
                wait = _next_scan_delay(interval)

            state.lootbug_next_check_ts = time.time() + wait
            _sleep_interruptible(wait)
        except Exception as e:
            _log(f"[LOOTBUG] worker error: {type(e).__name__}: {e}")
            state.lootbug_next_check_ts = time.time() + 5.0 if state.lootbug_enabled else 0.0
            _sleep_interruptible(5.0)


def _sleep_interruptible(seconds: float):
    if _wake_evt.wait(timeout=seconds):
        _wake_evt.clear()


def start():
    """Start the background worker (idempotent)."""
    global _thread, _thread_started
    if _thread_started:
        return
    _thread_started = True
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="lootbug-worker")
    _thread.start()


def toggle() -> bool:
    """Toggle Lootbug on/off; also interrupt any pending buy retry."""
    state.lootbug_enabled = not state.lootbug_enabled
    state.lootbug_next_check_ts = 0.0
    _wake_evt.set()
    _log(f"[LOOTBUG] toggled -> {'ON' if state.lootbug_enabled else 'OFF'}")
    return state.lootbug_enabled
