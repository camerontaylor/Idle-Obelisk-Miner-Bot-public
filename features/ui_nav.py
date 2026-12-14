# features/ui_nav.py - where am I, and the way back to the mine (experiment)
"""where(img) names the screen from an ordered list of existing templates;
back_to_mine() closes pages until the mine HUD shows.

Screen map: docs/AUTOPLAY.md "Game screen map". Every menu page (Craft,
Upgrades, Contracts, Workshop, Construct, Store, Chests, the Event screen,
the main menu itself) has the shared X at about (550,1512)
(workflows/menu/close_menu_tpl.png: 1.00 on every page fixture in
tests/data, 0.27 on the mine). The floor panel closes with its own button
(floors.PANEL_CLOSE). Anything else - a popup, a dialog, a loading screen -
is "unknown", and back_to_mine never taps blindly on it.

Callers must hold the action lock (this navigates).
"""
import cv2

from core.poll import poll_frames
from features import floors

CLOSE_TPL = "workflows/menu/close_menu_tpl.png"
CLOSE_ROI = (405, 1471, 658, 1546)        # around the shared X (550,1512)
CONSTRUCT_TILE = "workflows/menu/permanent/construct_tpl.png"
MENU_TILE_ROI = (10, 100, 890, 770)

# (name, template, roi, threshold, how to close: "match" = tap the match
# centre, (x, y) = tap there, None = nothing to close). First match wins.
PAGES = (
    ("mine", floors.HUD_UP, floors.HUD_ROI, 0.85, None),
    ("mine", floors.HUD_UP_TOP, floors.HUD_ROI, 0.85, None),   # floor 1: greyed up arrow
    ("floor_panel", floors.PANEL_TITLE, floors.PANEL_TITLE_ROI, 0.85, floors.PANEL_CLOSE),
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
        return name, close
    return "unknown", None


def where(img) -> str:
    """Page name: "mine", "floor_panel", "main_menu", "menu_page", or
    "unknown" / "no screenshot". "mine" only means the HUD floor arrow is
    visible; it does not rule out a popup or dialog over the mine."""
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
