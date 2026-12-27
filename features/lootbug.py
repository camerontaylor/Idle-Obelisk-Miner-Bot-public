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
from typing import NamedTuple

import config.settings as s
from config import registry
from config.settings import BASE_DIR

from core.file_logger import bot_log
from core.screen_cache import get_screen
from core.vision import find_template, to_gray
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


# Reward rows of the popup (real frames 2026-12-03..24): a checkbox, an icon and the text
# per reward, 77 px apart, at a fixed offset from the Buy Checked label. Loot messages
# ("+3 Gems") scroll over the rows for a few seconds and dim or hide them.
_BUY_LABEL_CY = 617                       # label centre on the frames measured below
_ROW_Y, _ROW_PITCH, _ROW_MAX = 716, 77, 9  # centre of the first row
_BOX_X = 90                               # checkbox centre
_BOX_INNER = 12                           # half size of the area inside its gold frame
_ICON_X, _ICON_HALF = 159, 33
_ICON_THRESHOLD = 0.85                    # own icon >= 0.93, best other icon 0.72 (83 rows)
_TICK_SETTLE_S = 0.6                      # checkbox tap -> fresh frame
_TICK_MAX_TAPS = 2                        # per reward and Buy attempt
_TICK_MAX_UNREADABLE = 6                  # frames waited for rows under loot messages


class RewardRow(NamedTuple):
    reward: str | None      # setting key, None = icon not recognised
    checked: bool | None    # None = checkbox not readable
    cy: int
    score: float


def _reward_template(key: str) -> str:
    name = key.removeprefix(registry.LOOTBUG_REWARD_PREFIX).lower()
    return f"Lootbug/rewards/{name}.png"


def _checkbox_state(gray, cy: int):
    """True / False for a clearly readable checkbox, None for anything else."""
    inner = gray[cy - _BOX_INNER:cy + _BOX_INNER, _BOX_X - _BOX_INNER:_BOX_X + _BOX_INNER]
    if (inner > 215).mean() > 0.25:       # white tick: 0.51-0.54, empty box: 0
        return True
    # Empty box: flat dark blue (gray 55). A dimmed tick is neither.
    return False if abs(float(inner.mean()) - 55) < 8 and float(inner.std()) < 8 else None


def read_reward_rows(img, buy_cy: int = _BUY_LABEL_CY) -> list:
    """The reward rows of an open popup, top to bottom (read only)."""
    gray = to_gray(img)
    rows = []
    for k in range(_ROW_MAX):
        cy = _ROW_Y + k * _ROW_PITCH + buy_cy - _BUY_LABEL_CY
        # Not the checkbox column: the popup's edge runs through it, so it is never plain.
        icon = gray[cy - 25:cy + 25, _ICON_X - 25:_ICON_X + 25]
        if icon.shape != (50, 50) or float(icon.std()) < 10:   # plain popup background
            break
        roi = (_ICON_X - _ICON_HALF, cy - _ICON_HALF, _ICON_X + _ICON_HALF, cy + _ICON_HALF)
        score, key = max((find_template(gray, _reward_template(key), roi=roi)["score"], key)
                         for key, _name in registry.LOOTBUG_REWARDS)
        rows.append(RewardRow(key if score >= _ICON_THRESHOLD else None,
                              _checkbox_state(gray, cy), cy, score))
    return rows


def _reward_choices() -> dict:
    """{setting key: wanted tick} for the rewards not set to `ignore`."""
    values = {key: getattr(s, key, "ignore") for key, _name in registry.LOOTBUG_REWARDS}
    return {key: value == "check" for key, value in values.items() if value in ("check", "uncheck")}


def _apply_reward_choices(thr: float, cancelled=lambda: False, log=None, seen=None) -> str:
    """Bring the popup's checkboxes in line with LOOTBUG_REWARD_*.

    Returns "ok" (Buy may be tapped), "blocked" (no Buy: a reward set to
    `uncheck` is still ticked, its checkbox stays unreadable or the capture
    failed), "gone" (the popup is no longer on the fresh frame, although the
    caller saw it) or "cancelled". A tap toggles, so each one follows a fresh frame that shows
    the open popup and the wrong state; a reward that cannot be ticked does
    not block the others. A row whose icon stays unrecognised counts as
    `ignore`, unless `seen` (last tick read per reward, kept over the Buy
    attempts of one popup) holds an unwanted tick."""
    wanted = _reward_choices()
    if not wanted:
        return "ok"
    names = dict(registry.LOOTBUG_REWARDS)
    seen = {} if seen is None else seen
    taps, unreadable = {}, 0
    while not cancelled():
        img = _fresh_own_screen()
        if img is None:
            # A failed capture says nothing about the popup: the caller retries.
            _log("[LOOTBUG] no screenshot while reading reward rows -> no Buy tap",
                 "LOOTBUG_LOG_LEVEL_BONUS", log)
            return "blocked"
        popup = find_template(
            img, s.LOOTBUG_BONUS_BUY_TEMPLATE, roi=tuple(s.LOOTBUG_BONUS_BUY_ROI), threshold=thr)
        if not popup["found"]:
            # 2026-12-27 15:07: the caller had seen the popup; it closed while
            # this loop waited out an unreadable row (Fishing Ticks, then
            # without a template), the checked rewards bought by a tap from
            # outside the bot's input recorder. No checkbox was mis-set and
            # there is no dialog left to buy from: say so, do not retry.
            _log("[LOOTBUG] popup closed while reading reward rows -> nothing left to set",
                 "LOOTBUG_LOG_LEVEL_BONUS", log)
            return "gone"
        rows = read_reward_rows(img, popup["cy"])
        seen.update({r.reward: r.checked for r in rows if r.reward and r.checked is not None})
        wrong = [r for r in rows if r.reward in wanted and r.checked is not None
                 and r.checked != wanted[r.reward]]
        row = next((r for r in wrong if taps.get(r.reward, 0) < _TICK_MAX_TAPS), None)
        if row is not None:
            if cancelled():
                return "cancelled"
            taps[row.reward] = taps.get(row.reward, 0) + 1
            action = "check" if wanted[row.reward] else "uncheck"
            _click(_BOX_X, row.cy, f"{action} {names[row.reward]}", log=log)
            if not _sleep_interruptible(_TICK_SETTLE_S, cancelled):
                return "cancelled"
            continue
        blocked = [names[r.reward] for r in wrong if not wanted[r.reward]]
        if blocked:
            _log(f"[LOOTBUG] could not uncheck {', '.join(blocked)} -> no Buy tap",
                 "LOOTBUG_LOG_LEVEL_BONUS", log)
            return "blocked"
        unclear = [r for r in rows if r.reward is None or (r.reward in wanted and r.checked is None)]
        if (unclear or not rows) and unreadable < _TICK_MAX_UNREADABLE:
            unreadable += 1
            if not _sleep_interruptible(0.5, cancelled):
                return "cancelled"
            continue
        hidden = sorted({names[r.reward] for r in unclear if r.reward and not wanted[r.reward]}
                        | {names[key] for key, tick in wanted.items() if not tick and seen.get(key)})
        if hidden:
            _log(f"[LOOTBUG] checkbox of {', '.join(hidden)} not readable -> no Buy tap",
                 "LOOTBUG_LOG_LEVEL_BONUS", log)
            return "blocked"
        for r in unclear:
            _log(f"[LOOTBUG] reward row at y={r.cy} not readable (best icon score={r.score:.3f}, "
                 f"checked={r.checked}) -> left as it is", "LOOTBUG_LOG_LEVEL_BONUS", log)
        for r in wrong:
            _log(f"[LOOTBUG] could not check {names[r.reward]} -> buying without it",
                 "LOOTBUG_LOG_LEVEL_BONUS", log)
        return "ok"
    return "cancelled"


def _buy_when_visible(thr: float, cancelled=lambda: False, log=None) -> str:
    """Bound the Buy retries with fresh frames. Returns a short result."""
    limit = int(getattr(s, "LOOTBUG_BUY_MAX_ATTEMPTS", 5))
    seen_ticks = {}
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
                state = _apply_reward_choices(thr, cancelled, log, seen_ticks)
                if state == "cancelled":
                    return "cancelled"
                if state == "gone":
                    # The dialog closed after this run saw it (a purchase made
                    # from outside, a floor change, the game's own close): no
                    # Buy tap is possible and nothing was mis-set, so this is
                    # the end of the run, not an exhausted search (no incident).
                    return "no_lootbug"
                if state == "blocked":
                    _log("[LOOTBUG] reward checkboxes not as set -> retrying",
                         "LOOTBUG_LOG_LEVEL_BONUS", log)
                else:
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
                lb = _find_any_template(
                    popup_img, tuple(getattr(s, "LOOTBUG_DETECT_ROI", (253, 650, 463, 952))), thr)
                if lb["found"] and not lb.get("bank") and not _menu_open(popup_img) and attempt < limit:
                    # The earlier tap missed (a floor change under the
                    # critter, or it moved): no dialog opens on its own, so
                    # polling the (never-opened) Buy box would just exhaust
                    # the attempts. Re-tap the Lootbug itself instead
                    # (docs/DEVELOPMENT_NOTES.md, "Open: re-tap the Lootbug
                    # ... 2026-12-27"). Only when a next attempt remains to
                    # check whether it landed (CodeRabbit on PR #260): a
                    # re-tap on the last attempt would be thrown away by the
                    # exhaustion return right below, and wrongly suppress
                    # watcher recovery of a dialog it just opened.
                    _log(f"[LOOTBUG] buy box not found but Lootbug still visible "
                         f"(score={lb['score']:.3f}) -> re-tapping",
                         "LOOTBUG_LOG_LEVEL_BONUS", log)
                    if cancelled():
                        return "cancelled"
                    _click(lb["cx"], lb["cy"], "lootbug (re-tap)", log=log)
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


def check(frame):
    """Watcher check: Lootbug, open Buy dialog or banked counter on the Frame.

    The rule that skipped a rainbow floor while a drone pause mode was set
    went with Grainbow hunting (PR 1 of docs/COMBO_ROWS_PLAN.md); the pause
    mode is kept off now. Does not take the action lock and does not log on
    misses. An open Buy dialog is hidden for 60 s after a run ended exhausted;
    a visible Lootbug still hits during that time, a banked counter only when
    the dialog is not matched (_detect looks for the dialog first)."""
    if frame is None or frame.img is None or frame.gray is None:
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
    "tap_failed" | "cancelled" | "exhausted"."""
    if cancelled():
        return "cancelled"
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
