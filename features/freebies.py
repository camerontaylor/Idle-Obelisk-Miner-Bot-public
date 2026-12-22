# features/freebies.py - Auto-claim the Store's Freebie Pack
"""
The Freebie Pack refills one pack every few minutes (3:16 on 2026-12-05) and
banks up to a cap (13 on 2026-12-05; "Banked: N/M" in Store -> Resource
Packs). Visits are triggered passively (owner rule 2026-12-05: prefer a
main-page indicator over periodic navigation): see "When a visit runs" below.
Each visit:

    1. Verify the game is running; the workflow step takes the action lock.
    2. Open the main menu and the Store tile. The bottom-right shop icon is
       not used: it sometimes turns into a promotional sale shortcut.
    3. Find the "Freebie Pack" label (scrolling to the top first, then slowly
       down, if it is not visible) and read "Banked N/M" next to it.
    4. While a claim is banked and the Claim button is lit, tap Claim and
       confirm on a fresh frame (banked count lower, or Claim went dark).
       One tap normally takes the whole bank; the feature taps again while
       packs stay banked (at most _MAX_CLAIM_TAPS) and counts the packs from
       the banked drop (FREEBIES_DIAMONDS_PER_CLAIM gems each).
    5. Close the menu.

The bottom-right shop button doubles as a freebie gauge: it fills green from
the bottom in proportion to the banked packs and turns fully green (chest
icon with a red "!") when the bank is full. Each visit reads that fill from
its first frame; a full gauge after a visit that claimed nothing is logged as
a failure (frame dumped).

The `freebies` workflow owns timing, its Auto switch and the action lock.
Its triggers are the `freebie_gauge` watcher (with a 5 min cooldown while the
gauge stays high) and a 3 h safety net in case the gauge cannot be read or
Stars is off. `check(frame)` is the read-only gauge watcher; `claim(...)` is
one bounded Store visit on fresh workflow frames.
"""
import os
import time

import config.app_state as state
import config.settings as s

from core.file_logger import bot_log
from core.screen_cache import get_screen
from core.vision import find_template
from core import stuck_guard
from core.tapper import tap
from core.scroll import scroll_up, scroll_down

# 2026-12-11 23:20: the scrolls ran down x=740, the Store's price-button
# column; one gesture opened a real-money Google Play purchase (40.99 bundle;
# billing error, the dialog then stalled the bot 35 min). Scroll only in the
# left margin strip (x 5-25: no button there; tested 23:58, a swipe at x=15
# scrolls the Store). Not a setting on purpose: never point it at buttons.
SCROLL_STRIP_X = (5, 25)


def _scroll_area():
    y1, y2 = tuple(getattr(s, "FREEBIES_CLAIM_ROI", (645, 175, 835, 1472)))[1::2]
    return (SCROLL_STRIP_X[0], int(y1), SCROLL_STRIP_X[1], int(y2))
_gauge_failures = 0             # unreadable gauge reads on mine frames since the last log
_gauge_fail_log_ts = 0.0
_GAUGE_FAIL_LOG_EVERY_S = 600.0
_GAUGE_FULL = 0.98              # gauge at the cap: packs may be lost (trigger set too high)
_gauge_full_episode = False     # an overflow warning was logged; reset when the gauge drops
_ctx = {"cancelled": lambda: False, "log": None, "visit_fill": None, "tapped": False}

# Navigation (900 x 1600, English; templates relative to images/)
_MAIN_MENU_TPL = "workflows/menu/main_menu_tpl.png"
_MENU_READY_TPL = "workflows/menu/this_prestige/craft_tpl.png"
_MENU_ROI = (10, 769, 890, 1579)
_STORE_TILE_TPL = "workflows/menu/permanent/store_tpl.png"
_TILES_ROI = (10, 100, 890, 1579)
_STORE_READY_TPL = "freebie/store_loot_tables.png"   # "Loot Tables" button, Store only
_STORE_READY_ROI = (600, 100, 900, 170)
_LABEL_TPL = "freebie/freebie_pack_label.png"        # "Freebie Pack" (best other row 0.74)
_LABEL_THRESHOLD = 0.85              # live matches 1.0 and 0.92 (sub-pixel scroll offset)
_LIST_ROI = (0, 160, 900, 1470)
# Relative to the label match's top-left (live frame 2026-11-27: label at (184, 930)).
_BANKED_REL = (551, -2, 631, 30)     # "0/2" inside "Banked: 0/2"
_CLAIM_REL = (506, 55, 621, 125)     # Claim button sample box
_CLAIM_TAP_REL = (563, 90)
_CLAIM_LIT_MIN_GREEN = 0.4          # green share of the box: lit (packs banked) 0.76, dark red 0.0
_MAX_CLAIM_TAPS = 20               # one tap normally takes the whole bank (13 -> 0, 2026-12-05)
# Bottom-right shop button: a strip just inside its left edge (no icon there).
# Rows are green up to the banked share, red above it (frames 2026-12-04/05).
_SHOP_FILL_STRIP = (717, 1474, 732, 1552)
_SHOP_FILL_MIN_ROWS = 40            # coloured rows needed (the button spans ~58)
_SHOP_FILL_FULL = 0.95
_CLOSE_FALLBACK_TPL = "workflows/menu/close_menu_tpl.png"   # 0.98 on every menu page (2026-12-02)
_PAGE_WAIT_S = 3.0


def _log(msg: str):
    if _ctx["log"] is not None:
        _ctx["log"](msg)
    else:
        bot_log(msg, getattr(s, "FREEBIES_LOG_LEVEL", "FULL"))


def _fresh_screen():
    """Force a new screenshot pull and return the color image (or None)."""
    slot = getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr")
    img, _, _ = get_screen(slot, max_age=0.0, force=True, color=True)
    return img


def _gray(img):
    import cv2
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None and getattr(img, "ndim", 2) == 3 else img


def _find(img, template, roi, threshold=None):
    thr = float(getattr(s, "FREEBIES_MATCH_THRESHOLD", 0.8)) if threshold is None else threshold
    return find_template(_gray(img), template, roi=roi, threshold=thr)


def _click_with_log(cx: int, cy: int, what: str):
    j = int(getattr(s, "FREEBIES_TAP_JITTER_PX", 4))
    _log(f"[FREEBIES] tap {what} at ({cx},{cy}) jitter=+/-{j}px")
    stuck_guard.name_next(f"freebies:{what}")
    ok = tap(cx, cy, jitter=j)
    if not ok:
        _log(f"[FREEBIES] tap failed: {what} at ({cx},{cy})")
    else:
        _ctx["tapped"] = True
    return ok


def _cycle_active(generation=None):
    return not _ctx["cancelled"]()


def _cycle_wait(seconds, generation=None):
    """Keep animation timing, but release a cancelled cycle within 100 ms."""
    remaining = max(0.0, float(seconds))
    while remaining > 0:
        if not _cycle_active(generation):
            return False
        delay = min(0.1, remaining)
        time.sleep(delay)
        remaining -= delay
    return _cycle_active(generation)


def _wait_for(ready, generation, timeout=_PAGE_WAIT_S, step=0.25):
    """Poll fresh frames until ready(img) is true. Returns the frame or None."""
    for _ in range(max(1, int(timeout / step))):
        if not _cycle_wait(step, generation):
            return None
        img = _fresh_screen()
        if img is not None and ready(img):
            return img
    return None


def _scroll_to_top(generation):
    """Scroll area hard up (several full scrolls to reach the top)."""
    pre = int(getattr(s, "FREEBIES_SCROLL_TO_TOP_COUNT", 6))
    area = _scroll_area()
    _log(f"[FREEBIES] scrolling to top ({pre}x fast, area={area})")
    for _ in range(pre):
        if not _cycle_active(generation):
            return False
        if not scroll_down(area=area, speed="fast"):  # finger DOWN -> list UP
            _log("[FREEBIES] scroll to top failed -> abort cycle")
            return False
        if not _cycle_wait(0.15, generation):
            return False
    return True


# ============================================================
#  Store page reading
# ============================================================

def _read_banked(gray, roi):
    """'N/2' -> N, or None if unreadable (Smart Craft's pixel-font reader)."""
    from features import smart_craft as sc
    if not sc._glyphs:
        sc.load_templates()
    text = sc.read_text(gray, roi) or ""
    head, _, total = text.partition("/")
    return int(head) if head.isdigit() and total.isdigit() else None


def shop_fill(img):
    """Green share (0..1) of the bottom-right shop button, or None when the
    button is not visible (covered, other page, unusual colour)."""
    if getattr(img, "ndim", 0) != 3 or img.shape[0] < 1600 or img.shape[1] < 900:
        return None
    x1, y1, x2, y2 = _SHOP_FILL_STRIP
    b, g, r = (img[y1:y2, x1:x2, i].astype(int) for i in range(3))
    green = (((g > 120) & (g > r + 50) & (g > b + 50)).mean(axis=1) > 0.6).sum()
    red = (((r > 120) & (r > g + 50) & (r > b + 30)).mean(axis=1) > 0.6).sum()
    if green + red < _SHOP_FILL_MIN_ROWS:
        return None
    return float(green) / float(green + red)


def gauge_detect(img, _gray_img=None, now=None):
    """Watcher detect: a hit (text) when the shop-button gauge reaches
    FREEBIES_GAUGE_TRIGGER. Unreadable gauges are counted and logged at most
    every 10 min (the safety-net visit covers them)."""
    global _gauge_failures, _gauge_fail_log_ts, _gauge_full_episode
    now = time.time() if now is None else now
    fill = shop_fill(img)
    if fill is None:
        _gauge_failures += 1
        if now - _gauge_fail_log_ts >= _GAUGE_FAIL_LOG_EVERY_S:
            bot_log(f"[FREEBIES] shop-button gauge unreadable on {_gauge_failures} mine frame(s) "
                    "since the last report (the 3 h safety-net visit covers them)", "TXT")
            _gauge_failures, _gauge_fail_log_ts = 0, now
        return None
    trigger = float(getattr(s, "FREEBIES_GAUGE_TRIGGER", 0.75))
    if fill >= _GAUGE_FULL:
        if not _gauge_full_episode:
            _gauge_full_episode = True
            state.freebies_gauge_full_count = getattr(state, "freebies_gauge_full_count", 0) + 1
            bot_log(f"[FREEBIES] ERROR gauge full ({fill:.0%}): possible overflow, packs may be lost "
                    f"- lower FREEBIES_GAUGE_TRIGGER (now {trigger:.0%}) "
                    f"[{state.freebies_gauge_full_count}x]", "FULL")
    else:
        _gauge_full_episode = False
    return f"freebie gauge {fill:.0%} >= {trigger:.0%}" if fill >= trigger else None


def check(frame):
    """Watcher check: the Freebie gauge reaches FREEBIES_GAUGE_TRIGGER."""
    img = frame.img if frame is not None else None
    now = frame.ts if frame is not None else None
    return gauge_detect(img, None, now)


def _label(gray):
    return find_template(gray, _LABEL_TPL, roi=_LIST_ROI, threshold=_LABEL_THRESHOLD)


def read_pack(img):
    """Freebie Pack row on a Store frame: {banked, lit, claim: (x, y)} or None."""
    gray = _gray(img)
    label = _label(gray)
    if not label["found"]:
        return None
    lx, ly = label["x"], label["y"]
    bx1, by1, bx2, by2 = _BANKED_REL
    cx1, cy1, cx2, cy2 = _CLAIM_REL
    h, w = gray.shape[:2]
    if ly + cy2 > min(h, _LIST_ROI[3]):
        # Row cut off at the bottom: the Claim button sits under the bottom
        # toolbar (y >= 1470), reads dark and the banked count loses its '/'.
        # Seen live 2026-12-05 from 06:38 (label at y 1445, "Banked: 13/13").
        return None
    patch = img[ly + cy1:ly + cy2, lx + cx1:lx + cx2]
    green = 0.0
    if getattr(img, "ndim", 2) == 3 and patch.size:
        b, g, r = (patch[:, :, i].astype(int) for i in range(3))
        green = float(((g > 120) & (g > r + 50) & (g > b + 50)).mean())   # the lit Claim is green
    return {"banked": _read_banked(gray, (lx + bx1, ly + by1, lx + bx2, ly + by2)),
            "lit": green >= _CLAIM_LIT_MIN_GREEN,
            "claim": (lx + _CLAIM_TAP_REL[0], ly + _CLAIM_TAP_REL[1])}


def _store_open(img):
    return _find(img, _STORE_READY_TPL, _STORE_READY_ROI, 0.9)["found"]


def _open_store(generation):
    """Main menu -> Store. Returns the first Store frame or None."""
    img = _fresh_screen()
    if img is None:
        _log("[FREEBIES] no screenshot -> skipping cycle")
        return None
    _ctx["visit_fill"] = shop_fill(img)
    if _ctx["visit_fill"] is not None:
        _log(f"[FREEBIES] shop button freebie gauge {_ctx['visit_fill']:.0%}")
    if _store_open(img):
        return img
    if not _find(img, _MENU_READY_TPL, _MENU_ROI)["found"]:
        button = _find(img, _MAIN_MENU_TPL, _MENU_ROI)
        if not button["found"]:
            _log(f"[FREEBIES] main menu button not found (score={button['score']:.3f}) -> skipping cycle")
            return None
        if not _cycle_active(generation) or not _click_with_log(button["cx"], button["cy"], "main menu"):
            return None
        img = _wait_for(lambda i: _find(i, _MENU_READY_TPL, _MENU_ROI)["found"], generation)
        if img is None:
            _log("[FREEBIES] main menu did not open -> abort cycle")
            return None
    tile = _find(img, _STORE_TILE_TPL, _TILES_ROI, 0.9)   # 0.97 on the menu, up to 0.79 elsewhere
    if not tile["found"]:
        _log(f"[FREEBIES] Store tile not found (score={tile['score']:.3f}) -> abort cycle")
        return None
    if not _cycle_active(generation) or not _click_with_log(tile["cx"], tile["cy"], "Store"):
        return None
    wait = max(_PAGE_WAIT_S, float(getattr(s, "FREEBIES_POST_OPEN_DELAY_S", 1.0)))
    img = _wait_for(_store_open, generation, timeout=wait)
    if img is None:
        _log("[FREEBIES] Store did not open -> abort cycle")
    return img


def _find_pack(img, generation):
    """Return (frame, pack) with the Freebie Pack row visible, or (None, None)."""
    pack = read_pack(img)
    if pack is not None:
        return img, pack
    if _label(_gray(img))["found"]:
        # The label is on screen but the row is cut off at the bottom: the
        # row is just below, so scroll on from here instead of from the top.
        _log("[FREEBIES] Freebie Pack row cut off at the bottom -> scrolling down")
    else:
        _log("[FREEBIES] Freebie Pack row not visible -> scrolling")
        if not _scroll_to_top(generation) or not _cycle_wait(0.4, generation):
            return None, None
    attempts = int(getattr(s, "FREEBIES_SCROLL_ATTEMPTS", 4))
    area = _scroll_area()
    for attempt in range(attempts + 1):
        img = _fresh_screen()
        pack = read_pack(img) if img is not None else None
        if pack is not None:
            return img, pack
        if attempt == attempts or not _cycle_active(generation):
            break
        _log(f"[FREEBIES] slow-scroll searching attempt {attempt + 1}/{attempts}")
        if not scroll_up(area=area, speed="slow"):
            _log("[FREEBIES] search scroll failed -> abort cycle")
            return None, None
        if not _cycle_wait(0.4, generation):
            return None, None
    _log(f"[FREEBIES] Freebie Pack row NOT found after {attempts} scrolls -> abort cycle")
    return None, None


def _claimed(before, after):
    if after is None:
        return False
    if before["banked"] is not None and after["banked"] is not None:
        return after["banked"] < before["banked"]
    return before["lit"] and not after["lit"]


def _packs_taken(before, after):
    """Packs one confirmed tap took: the banked drop, or 1 when unreadable."""
    if before["banked"] is not None and after["banked"] is not None:
        return max(1, before["banked"] - after["banked"])
    return 1


def _record_claim(amount, packs=1):
    state.freebies_claimed_count = getattr(state, "freebies_claimed_count", 0) + packs
    state.freebies_diamonds_total = getattr(state, "freebies_diamonds_total", 0) + amount
    state.freebies_last_claim_ts = time.time()
    # Freebie-Gems statistics (survive restarts, tracked per hourly bucket)
    try:
        from features.gem_statistics import get_gem_statistics
        recorded = (get_gem_statistics().record_claim("gem", amount=amount, in_flight=True)
                    if getattr(state, "gem_statistics_enabled", True) else None)
        if recorded is not None:
            _log(f"[FREEBIES] Freebie-Gems stats updated (+{recorded})")
    except Exception as e:
        _log(f"[FREEBIES] stats update failed: {type(e).__name__}: {e}")


def _close_menu(generation):
    if not _cycle_wait(getattr(s, "FREEBIES_POST_CLAIM_DELAY_S", 1.0), generation):
        return False
    img = _fresh_screen()
    if img is None:
        return False
    close_roi = tuple(getattr(s, "FREEBIES_CLOSE_ROI", (3, 1472, 898, 1547)))
    close_tpl = getattr(s, "FREEBIES_CLOSE_TEMPLATE", _CLOSE_FALLBACK_TPL)
    cm = _find(img, close_tpl, close_roi)
    if not cm["found"] and close_tpl != _CLOSE_FALLBACK_TPL:
        # The shipped close_menu.png scores about 0.66 on current game builds,
        # which left the Store open after every visit (2026-12-02).
        cm = _find(img, _CLOSE_FALLBACK_TPL, close_roi)
    if not cm["found"]:
        _log(f"[FREEBIES] close button NOT found (score={cm['score']:.3f}) -> menu stays open")
        return False
    if not _cycle_active(generation):
        return False
    return bool(_click_with_log(cm["cx"], cm["cy"], "close-menu"))


def _dump(img, reason):
    try:
        import cv2
        folder = os.path.join(str(getattr(s, "BASE_DIR", ".")), "temp", "freebies_debug")
        os.makedirs(folder, exist_ok=True)
        cv2.imwrite(os.path.join(folder, f"{time.strftime('%Y%m%d_%H%M%S')}_{reason}.png"), img)
    except Exception:
        pass


def _run_claim_cycle() -> str:
    """One Store visit; returns a short outcome for the workflow step."""
    generation = None
    if not _cycle_active(generation):
        return "cancelled"
    _ctx["visit_fill"] = None
    img = _open_store(generation)
    if img is None:
        return "unavailable" if _cycle_active(generation) else "cancelled"
    img, pack = _find_pack(img, generation)
    if pack is None:
        if _cycle_active(generation):
            _close_menu(generation)
            return "not_found"
        return "cancelled"
    banked_at_start = pack["banked"]
    amount = int(getattr(s, "FREEBIES_DIAMONDS_PER_CLAIM", 0))
    claimed = 0      # packs
    taps = 0
    for _ in range(_MAX_CLAIM_TAPS):
        if pack["banked"] == 0 or not pack["lit"]:
            if pack["banked"] and not pack["lit"]:
                _log(f"[FREEBIES] {pack['banked']} banked but Claim is dark -> not claiming")
                _dump(img, "banked_but_dark")
            break
        if not _cycle_active(generation):
            return "cancelled"
        if not _click_with_log(*pack["claim"], "claim-button"):
            return "cancelled" if not _cycle_active(generation) else "tap_failed"
        after = None
        for _attempt in range(6):
            if not _cycle_wait(0.3, generation):
                return "cancelled"
            frame = _fresh_screen()
            after = read_pack(frame) if frame is not None else None
            if _claimed(pack, after):
                break
        if not _claimed(pack, after):
            _log(f"[FREEBIES] claim not confirmed (banked {pack['banked']} -> "
                 f"{after['banked'] if after else 'row not visible'}) -> stopping")
            if frame is not None:
                _dump(frame, "claim_unconfirmed")
            break
        packs = _packs_taken(pack, after)
        claimed += packs
        taps += 1
        _record_claim(amount * packs, packs)
        pack = after
    banked = "?" if banked_at_start is None else banked_at_start
    if claimed:
        outcome = "claimed"
        claimed_level = getattr(s, "FREEBIES_LOG_LEVEL_CLAIMED", getattr(s, "FREEBIES_LOG_LEVEL", "FULL"))
        bot_log(f"[FREEBIES] claimed {claimed} of {banked} banked in {taps} tap(s) (confirmed); "
                f"estimated +{claimed * amount} "
                f"Diamonds (totals: {state.freebies_diamonds_total} estimated gems / "
                f"{state.freebies_claimed_count}x)", claimed_level)
    else:
        outcome = "visited"
        _log(f"[FREEBIES] nothing claimed ({banked} banked)")
        fill = _ctx["visit_fill"]
        if fill is not None and fill >= _SHOP_FILL_FULL:
            bot_log(f"[FREEBIES] shop button shows a full freebie bank ({fill:.0%}) but nothing "
                    f"was claimed (banked {banked}, Claim {'lit' if pack['lit'] else 'dark'}) "
                    "-> the gauge watcher asks again after its cooldown", "FULL")
            _dump(img, "full_not_claimed")
            outcome = "full_not_claimed"
    closed = _close_menu(generation)
    if outcome == "claimed" and not closed:
        return "claimed_not_closed"
    return outcome


def claim(cancelled=lambda: False, log=None) -> str:
    """One Store visit on fresh workflow frames, then leave the Store safely."""
    previous = dict(_ctx)
    _ctx["cancelled"] = cancelled
    _ctx["log"] = log
    _ctx["visit_fill"] = None
    _ctx["tapped"] = False
    try:
        try:
            return _run_claim_cycle()
        finally:
            if _ctx.get("tapped"):
                try:
                    _leave_store()
                except Exception as exc:
                    _log(f"[FREEBIES] leaving the Store failed: {type(exc).__name__}: {exc}")
    finally:
        _ctx.clear()
        _ctx.update(previous)


def _leave_store():
    from features import ui_nav
    img = _fresh_screen()
    page = ui_nav.where(img)
    if page in ("mine", "no screenshot"):
        return
    after = ui_nav.back_to_mine(_fresh_screen, lambda x, y: _click_with_log(x, y, "leave-store"),
                                time.sleep, _log, max_steps=3)
    _log(f"[FREEBIES] left open after the visit: {page} -> {after}")


def sync_statistics(active):
    """Keep statistics failures from stopping game automation or its switch."""
    try:
        from features.gem_statistics import get_gem_statistics
        get_gem_statistics().set_active(active and getattr(state, "gem_statistics_enabled", True))
    except Exception as exc:
        _log(f"[FREEBIES] statistics state update failed: {type(exc).__name__}: {exc}")
