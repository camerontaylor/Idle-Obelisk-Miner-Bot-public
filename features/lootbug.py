# features/lootbug.py - Lootbug detection and bounded Buy action
"""Detect a Lootbug (or an open Buy dialog or banked counter) and buy it.

The Lootbug workflow owns timing, the Auto switch, the action lock and lock
waiting. `check(frame)` is the read-only watcher check on the shared Frame.
`buy(...)` takes one fresh frame, acts only when the check finds something,
and runs the bounded Buy search with fresh verification frames. It never
waits for or acquires the lock itself: the workflow engine's first-tap hook
takes it, or `buy` returns without touching the game when nothing is visible.
"""
import glob
import os
import time

import config.settings as s
from config.settings import BASE_DIR

from core.file_logger import bot_log
from core.screen_cache import get_screen
from core.vision import find_template
from core import stuck_guard
from core.tapper import tap
from features.menu_guard import menu_open as _menu_open


def _log(msg: str, level_attr: str = "LOOTBUG_LOG_LEVEL", log=None):
    if log is not None:
        log(msg)
    else:
        bot_log(msg, getattr(s, level_attr, "FULL"))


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
    single = getattr(s, single_attr, None)
    return [single] if single else []


# Module-level seam kept for tests and callers: the template list.
LOOTBUG_TEMPLATE_GLOB = "Lootbug/lootbug_tpl_*.png"

_BUY_DIALOG_SUPPRESS_S = 60.0
_buy_dialog_suppressed_until = 0.0


def _suppress_buy_dialog():
    """Keep the watcher from retrying an open Buy dialog right after an
    exhausted search (the 15 s trigger cooldown is shorter than a run)."""
    global _buy_dialog_suppressed_until
    _buy_dialog_suppressed_until = time.time() + _BUY_DIALOG_SUPPRESS_S
    _log(f"[LOOTBUG] open Buy dialog ignored by the watcher for "
         f"{_BUY_DIALOG_SUPPRESS_S:.0f}s after an exhausted search",
         "LOOTBUG_LOG_LEVEL_BONUS")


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


def _click(cx: int, cy: int, what: str, log=None):
    j = int(getattr(s, "LOOTBUG_TAP_JITTER_PX", 4))
    _log(f"[LOOTBUG] tap {what} at ({cx},{cy}) jitter=+/-{j}px",
         "LOOTBUG_LOG_LEVEL_CLICK", log)
    stuck_guard.name_next(f"lootbug:{what}")
    ok = tap(cx, cy, jitter=j)
    if not ok:
        _log(f"[LOOTBUG] tap failed: {what} at ({cx},{cy})", "LOOTBUG_LOG_LEVEL_CLICK", log)
    return ok


def _fresh_own_screen():
    slot = getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr")
    img, _, _ = get_screen(slot, max_age=0.0, force=True)
    return img


def _sleep_interruptible(seconds: float, cancelled=lambda: False):
    end = time.monotonic() + max(0.0, float(seconds))
    while True:
        if cancelled():
            return False
        left = end - time.monotonic()
        if left <= 0:
            return True
        time.sleep(min(0.05, left))


def _close_popup(thr: float, reason: str, cancelled=lambda: False, log=None) -> bool:
    """Opt-in: tap the popup's close button if it is visible on a fresh frame.
    Returns True when a close tap was sent."""
    if not getattr(s, "LOOTBUG_CLOSE_POPUP", False) or cancelled():
        return False
    template = s.LOOTBUG_POPUP_CLOSE_TEMPLATE
    roi = tuple(s.LOOTBUG_POPUP_CLOSE_ROI)
    img = _fresh_own_screen()
    if img is None:
        _log("[LOOTBUG] no screenshot for the close check", "LOOTBUG_LOG_LEVEL_BONUS", log)
        return False
    close = find_template(img, template, roi=roi, threshold=thr)
    if not close["found"]:
        _log(f"[LOOTBUG] popup closed already ({reason}; close score={close['score']:.3f})",
             "LOOTBUG_LOG_LEVEL_BONUS", log)
        return False
    if cancelled():
        return False
    if not _click(close["cx"], close["cy"], f"popup close ({reason})", log=log):
        return False
    _sleep_interruptible(0.8, cancelled)
    check = _fresh_own_screen()
    still = check is not None and find_template(check, template, roi=roi, threshold=thr)["found"]
    _log(f"[LOOTBUG] popup {'still open' if still else 'closed'} after close tap",
         "LOOTBUG_LOG_LEVEL_BONUS", log)
    return True


def _buy_when_visible(thr: float, cancelled=lambda: False, log=None) -> str:
    """Bound the Buy retries with fresh frames. Returns a short result."""
    limit = int(getattr(s, "LOOTBUG_BUY_MAX_ATTEMPTS", 5))
    for attempt in range(1, limit + 1):
        waited_after_tap = False
        if cancelled():
            return "cancelled"
        _log(f"[LOOTBUG] buy attempt {attempt}/{limit}", "LOOTBUG_LOG_LEVEL_BONUS", log)
        popup_img = _fresh_own_screen()
        if popup_img is not None:
            bm = find_template(popup_img, s.LOOTBUG_BONUS_BUY_TEMPLATE,
                               roi=tuple(s.LOOTBUG_BONUS_BUY_ROI), threshold=thr)
            if bm["found"]:
                jitter = int(s.LOOTBUG_BONUS_TAP_JITTER_PX)
                _log(f"[LOOTBUG] buy box detected (score={bm['score']:.3f}) "
                     f"-> tap near target center ({bm['cx']},{bm['cy']}); "
                     f"position jitter +/-{jitter}px per axis applied by tapper",
                     "LOOTBUG_LOG_LEVEL_BONUS", log)
                if cancelled():
                    return "cancelled"
                if tap(bm["cx"], bm["cy"], jitter=jitter):
                    delay = max(0.1, float(s.LOOTBUG_BUY_RETRY_S))
                    if not _sleep_interruptible(delay, cancelled):
                        return "cancelled"
                    waited_after_tap = True
                    check_img = _fresh_own_screen()
                    if check_img is not None:
                        check = find_template(check_img, s.LOOTBUG_BONUS_BUY_TEMPLATE,
                                              roi=tuple(s.LOOTBUG_BONUS_BUY_ROI), threshold=thr)
                        if not check["found"]:
                            _log("[LOOTBUG] Buy box absent after tap; reward not independently verified",
                                 "LOOTBUG_LOG_LEVEL_BONUS", log)
                            _close_popup(thr, "after Buy", cancelled, log)
                            return "bought"
                        _log("[LOOTBUG] Buy box still visible after tap -> retrying",
                             "LOOTBUG_LOG_LEVEL_BONUS", log)
                    else:
                        _log("[LOOTBUG] no verification screenshot -> retrying without counting",
                             "LOOTBUG_LOG_LEVEL_BONUS", log)
                else:
                    _log("[LOOTBUG] buy tap failed -> retrying", "LOOTBUG_LOG_LEVEL_BONUS", log)
            else:
                _log(f"[LOOTBUG] buy box obscured/not found (score={bm['score']:.3f}) -> retrying",
                     "LOOTBUG_LOG_LEVEL_BONUS", log)
        else:
            _log("[LOOTBUG] no buy screenshot -> retrying", "LOOTBUG_LOG_LEVEL_BONUS", log)
        if attempt == limit:
            closing = bool(getattr(s, "LOOTBUG_CLOSE_POPUP", False))
            _log(f"[LOOTBUG] Buy search exhausted after {limit} attempts -> "
                 f"giving up this cycle and releasing action lock "
                 f"({'closing the popup' if closing else 'no Close tap'})",
                 "LOOTBUG_LOG_LEVEL_BONUS", log)
            _close_popup(thr, "Buy not found", cancelled, log)
            return "exhausted"
        if not waited_after_tap:
            delay = max(0.1, float(s.LOOTBUG_BUY_RETRY_S))
            if not _sleep_interruptible(delay, cancelled):
                return "cancelled"
    return "exhausted"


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
    # Recover an open dialog, including one left behind.
    buy = find_template(img, s.LOOTBUG_BONUS_BUY_TEMPLATE,
                        roi=tuple(s.LOOTBUG_BONUS_BUY_ROI), threshold=thr)
    # Banked lootbugs (2026-12-03): a counter with a bug icon and an "All"
    # icon shows in the left column; tapping "All" twice loots them all.
    if not buy["found"] and not _menu_open(img):
        bank = find_template(img, getattr(s, "LOOTBUG_BANK_TEMPLATE", "Lootbug/lootbug_bank_all.png"),
                             roi=tuple(getattr(s, "LOOTBUG_BANK_ROI", (0, 480, 160, 1000))),
                             threshold=float(getattr(s, "LOOTBUG_BANK_THRESHOLD", 0.85)))
        if bank["found"]:
            return dict(bank, bank=True, template="bank"), None
    return m, buy


def _grainbow_floor() -> bool:
    """A drone pause mode is set and the Stars frames show a rainbow floor."""
    try:
        from features import catcher, drone_pause
        return drone_pause._last_mode not in (None, "off") and catcher.rainbow_lasting() > 0
    except Exception:
        return False


def check(frame):
    """Watcher check: Lootbug, open Buy dialog or banked counter on the Frame.

    No hit on a rainbow floor while a drone pause mode is set. Does not take
    the action lock and does not log on misses. An open Buy dialog is hidden
    for 60 s after a run ended exhausted; a visible Lootbug still hits during
    that time, a banked counter only when the dialog is not matched
    (_detect looks for the dialog first)."""
    if frame is None or frame.img is None or frame.gray is None:
        return None
    if _grainbow_floor():
        return None
    m, buy = _detect(frame.gray)
    if m["found"]:
        if m.get("bank"):
            return f"banked lootbugs at ({m['cx']},{m['cy']})"
        return f"lootbug at ({m['cx']},{m['cy']})"
    if buy is not None and buy["found"]:
        if time.time() < _buy_dialog_suppressed_until:
            return None
        return f"open Buy dialog at ({buy['cx']},{buy['cy']})"
    return None


def buy(cancelled=lambda: False, log=None) -> str:
    """One bounded Lootbug action on fresh frames.

    Returns: "bought" | "banked" | "no_lootbug" | "no_screenshot" |
    "tap_failed" | "rainbow_paused" | "cancelled" | "exhausted"."""
    if cancelled():
        return "cancelled"
    if _grainbow_floor():
        _log("[LOOTBUG] rainbow floor with a drone pause mode set -> no tap",
             "LOOTBUG_LOG_LEVEL_BUSY", log)
        return "rainbow_paused"
    img = _fresh_own_screen()
    if img is None:
        _log("[LOOTBUG] no screenshot -> skipping cycle", log=log)
        return "no_screenshot"
    thr = float(getattr(s, "LOOTBUG_MATCH_THRESHOLD", 0.8))
    m, buy_match = _detect(img)
    if not m["found"] and not (buy_match is not None and buy_match["found"]):
        return "no_lootbug"

    if not m["found"]:
        _log("[LOOTBUG] existing Buy box detected -> resuming bounded Buy search",
             "LOOTBUG_LOG_LEVEL_BONUS", log)
        result = _buy_when_visible(thr, cancelled, log)
        if result == "exhausted":
            _suppress_buy_dialog()
        return result

    if m.get("bank"):
        _log(f"[LOOTBUG] banked lootbugs (score={m['score']:.3f}) -> loot all",
             "LOOTBUG_LOG_LEVEL_DETECT", log)
        if cancelled():
            return "cancelled"
        if not _click(m["cx"], m["cy"], "banked lootbugs (All)", log=log):
            return "tap_failed"
        if not _sleep_interruptible(0.4, cancelled):
            return "cancelled"
        if cancelled():
            return "cancelled"
        if not _click(m["cx"], m["cy"], "banked lootbugs (All, confirm)", log=log):
            return "tap_failed"
        if not _sleep_interruptible(float(s.LOOTBUG_POST_CLICK_DELAY_S) + 2.0, cancelled):
            return "cancelled"
        result = _buy_when_visible(thr, cancelled, log)
        if result == "exhausted":
            _suppress_buy_dialog()
        return "banked" if result in ("bought", "exhausted") else result

    _log(f"[LOOTBUG] lootbug detected via {m.get('template')} (score={m['score']:.3f}) -> clicking",
         "LOOTBUG_LOG_LEVEL_DETECT", log)
    if cancelled():
        return "cancelled"
    if not _click(m["cx"], m["cy"], "lootbug", log=log):
        return "tap_failed"
    if not _sleep_interruptible(float(s.LOOTBUG_POST_CLICK_DELAY_S), cancelled):
        return "cancelled"
    result = _buy_when_visible(thr, cancelled, log)
    if result == "exhausted":
        _suppress_buy_dialog()
    return result
