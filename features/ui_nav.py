# features/ui_nav.py - where am I, and the way back to the mine (experiment)
"""where(img) names the screen from an ordered list of existing templates;
back_to_mine() closes pages until the mine HUD shows.

Screen map: docs/AUTOPLAY.md "Game screen map". Every menu page (Craft,
Upgrades, Contracts, Workshop, Construct, Store, Chests, the Event screen,
the main menu itself) has the shared X at about (550,1512)
(workflows/menu/close_menu_tpl.png: 1.00 on every page fixture in
tests/data, 0.27 on the mine). The floor panel closes with its own button
(floors.PANEL_CLOSE). The two HUD panels opened from the top-right buttons
on the mine are pages of their own here: "currency_panel" (the cart button's
"Currencies" panel, features/currency_panel.py) and "stat_pages" (the
"Stat Pages" panel next to it). Both close with their own X at the bottom of
the panel, about (450,1362) (workflows/hud/panel_close_tpl.png: 1.00 on both
panels and on the All Stats page, 0.285 on the next best fixture; the shared
menu X is not on them and scores 0.25 there). Anything else - a popup, a
dialog, a loading screen - is "unknown", and back_to_mine never taps blindly
on it.

Callers must hold the action lock (this navigates).
"""
import cv2

from core.poll import poll_frames
from features import floors

CLOSE_TPL = "workflows/menu/close_menu_tpl.png"
CLOSE_ROI = (405, 1471, 658, 1546)        # around the shared X (550,1512)
CONSTRUCT_TILE = "workflows/menu/permanent/construct_tpl.png"
MENU_TILE_ROI = (10, 100, 890, 770)
# The HUD panels (2026-12-18): the title each panel draws and the X they share
# at the bottom of the panel, well above the menu pages' X.
PANEL_CLOSE_TPL = "workflows/hud/panel_close_tpl.png"
PANEL_CLOSE_ROI = (405, 1320, 495, 1410)
CURRENCY_PANEL_TPL = "workflows/hud/currency_panel_tpl.png"
CURRENCY_PANEL_ROI = (85, 145, 265, 195)  # the "Currencies" title, top left of the panel
STAT_PAGES_TPL = "workflows/hud/stat_pages_tpl.png"
STAT_PAGES_ROI = (370, 145, 610, 195)     # the "Stat Pages" title, top centre

# (name, template, roi, threshold, how to close: "match" = tap the match
# centre, "close_x"/"panel_x" = the shared X / the HUD panel X, (x, y) = tap
# there, None = nothing to close). First match wins.
PAGES = (
    ("mine", floors.HUD_UP, floors.HUD_ROI, 0.85, None),
    ("mine", floors.HUD_UP_TOP, floors.HUD_ROI, 0.85, None),   # floor 1: greyed up arrow
    ("floor_panel", floors.PANEL_TITLE, floors.PANEL_TITLE_ROI, 0.85, floors.PANEL_CLOSE),
    ("currency_panel", CURRENCY_PANEL_TPL, CURRENCY_PANEL_ROI, 0.85, "panel_x"),
    ("stat_pages", STAT_PAGES_TPL, STAT_PAGES_ROI, 0.85, "panel_x"),
    ("main_menu", CONSTRUCT_TILE, MENU_TILE_ROI, 0.85, "close_x"),
    ("menu_page", CLOSE_TPL, CLOSE_ROI, 0.9, "match"),
)


def _gray(img):
    if img is None:
        return None
    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def locate(img):
    """(page name, tap point to close it or None). Name "unknown" when no
    entry of PAGES matches, "no screenshot" for None."""
    gray = _gray(img)
    if gray is None:
        return "no screenshot", None
    for name, tpl, roi, thr, close in PAGES:
        m = floors._found(gray, tpl, roi, thr)
        if not m["found"]:
            continue
        if close == "match":
            return name, (m["cx"], m["cy"])
        if close == "close_x":
            x = floors._found(gray, CLOSE_TPL, CLOSE_ROI, 0.9)
            return name, ((x["cx"], x["cy"]) if x["found"] else None)
        if close == "panel_x":
            x = floors._found(gray, PANEL_CLOSE_TPL, PANEL_CLOSE_ROI, 0.9)
            return name, ((x["cx"], x["cy"]) if x["found"] else None)
        return name, close
    return "unknown", None


def where(img) -> str:
    """Page name: "mine", "floor_panel", "currency_panel", "stat_pages",
    "main_menu", "menu_page", or "unknown" / "no screenshot". "mine" only
    means the HUD floor arrow is visible; it does not rule out a popup or
    dialog over the mine."""
    return locate(img)[0]


def back_to_mine(screen, tap, sleep, log=None, max_steps=4, settle_s=0.8):
    """Close what is open until the mine shows, at most `max_steps` taps,
    re-reading the screen after each one. Never taps on an unknown screen.
    Returns the last page seen ("mine" on success)."""
    if log is None:
        from core.file_logger import bot_log as log
    page, close = locate(screen())
    for _ in range(max_steps):
        if page == "mine" or close is None:
            break
        tap(*close)
        # 2026-12-14: poll for the page to change instead of the fixed settle
        # (0.8 s in all before); a close that did nothing costs the old wait.
        # Only a different *recognised* page ends the poll: a transition frame
        # reads "unknown" and ended it early (review). The next tap is taken
        # from a fresh frame, never from one the poll captured before it ended,
        # so a failed capture cannot repeat a stale tap (review).
        def _changed(img):
            return locate(img)[0] not in (page, "unknown", "no screenshot")

        img, _matched = poll_frames(screen, _changed, settle_s, step_s=0.15, sleep=sleep)
        fresh = screen() if img is not None else None
        if fresh is None:
            page, close = "no screenshot", None     # a failed capture is not a page: never tap again
        else:
            page, close = locate(fresh)
    # A single-step caller (one close before navigating) often leaves a page
    # over the main menu; "out of steps" is expected there and not logged.
    if page != "mine" and (close is None or max_steps > 1):
        log(f"[NAV] back to mine: stopped on {page} ({'not tapping blindly' if close is None else 'out of steps'})")
    return page


# A close that is believed without being confirmed is the shared cause behind
# three 2026-12-24/25 incidents: the currency panel stayed open and the next
# workflow tapped into it (PR #160), and an event_collect close left a menu
# over the mine so the visit collected nothing (PR #167). The frames were
# never the gap - every site already polled. What they lacked was a shared
# decision about what to do when the predicate never becomes true, so this
# returns the outcome and makes the caller handle a failed close explicitly
# instead of hiding the wait.
CLOSE_RETRIES = 1
CLOSE_POLL_S = 0.15


def close_and_confirm(screen, tap, sleep, point, closed, timeout_s, relocate=None,
                      retries=CLOSE_RETRIES, cancelled=None, log=None, what="the panel"):
    """Tap `point` to close something and confirm from frames that it went.

    `closed(img)` says the thing is gone. The result is returned rather than
    assumed: (ok, img, taps). `ok` False means the close never took, which is
    the caller's problem to handle - continuing to tap is what turned a stuck
    panel into a workflow that aborted.

    A retry never reuses `point`. It re-reads the screen through
    `relocate(img)`, which returns the close point that frame shows or None,
    and taps only what a fresh frame confirms is there. A failed capture, or a
    frame that no longer shows the target, ends the attempt instead of tapping
    blind - the rule back_to_mine follows ("a failed capture is not a page").
    Without `relocate` there is no retry, because there would be no way to tell
    a panel that is still open from a mine that has a button under `point`.

    A failed capture is never read as a closed screen either: poll_frames skips
    it and `closed` is re-checked on a real frame.
    """
    taps = 0
    img = None
    target = tuple(point)
    for attempt in range(max(1, int(retries) + 1)):
        if cancelled is not None and cancelled():
            return False, img, taps
        tap(*target)
        taps += 1
        # Sleep-first on purpose (the poll_frames default): a frame captured in
        # the same instant as the tap still shows the screen before it.
        img, matched = poll_frames(screen, closed, timeout_s, step_s=CLOSE_POLL_S,
                                   sleep=sleep, cancelled=cancelled)
        if matched:
            return True, img, taps
        if attempt >= max(1, int(retries) + 1) - 1:
            break
        if relocate is None:
            break                      # no way to confirm the target: never tap twice
        if cancelled is not None and cancelled():
            return False, img, taps
        fresh = screen()
        if fresh is None:
            if log is not None:
                log(f"[NAV] {what}: no frame before the retry, not tapping again")
            return False, img, taps
        img = fresh
        again = relocate(fresh)
        if again is None:
            # The target is gone. Either it closed and `closed` cannot see it,
            # or another screen is up; tapping the old point would hit whatever
            # is there now.
            if log is not None:
                log(f"[NAV] {what}: the close target is gone, not tapping again")
            return False, img, taps
        target = tuple(again)
        if log is not None:
            log(f"[NAV] {what} did not close within {timeout_s:.1f}s -> tapping {target} again")
    if img is None:
        # poll_frames returns no frame when the timeout is zero, and the caller
        # needs one to say *where* it ended rather than "no screenshot".
        img = screen()
    if img is not None and closed(img):
        # The fallback frame is the answer when the poll never got to look.
        return True, img, taps
    if log is not None:
        log(f"[NAV] {what} did not close after {taps} tap(s): reporting rather than tapping on")
    return False, img, taps
