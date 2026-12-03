# features/event_collect.py - Event resource collection (the `event_collect` workflow step)
"""
Collects the ores of the seasonal event's Fight page by tapping them.

Event ores spawn on a fixed grid beside the miner's path (Christmas event,
game v2.2.61, 900 x 1600, measured 2026-12-02): two columns at x 250 and
650, eleven rows from y 357 every 80 px. A full field holds 22; new ores
spawn about every 10 s and, once the field is full, replace the oldest
(wiki Events page). Ores have hit points: a bauble breaks with one tap,
bags need two, bells and gingerbread more. Holding a finger on an ore keeps
hitting it, so each occupied slot is held for `hold_ms`.

A slot is occupied when enough of its box is not snow (snow is bright and
unsaturated). Passes repeat on fresh screenshots until the field is empty,
`max_passes` or `max_seconds` is reached, or a slot stayed occupied for
three holds (it is then left alone for this visit).

The step only works on the event's Fight page; the workflow opens it.
Another event (every other month) can use another grid or background; check
`occupied_slots` on a screenshot of it before relying on this step.
"""
import time

import cv2

from core.screen_cache import get_screen
from core.tapper import tap
from core.vision import find_template

COLUMNS = (250, 650)
ROW_FIRST = 357
ROW_PITCH = 80
ROWS = 11
BOX_HALF_W, BOX_HALF_H = 26, 28
FIGHT_TAB_TPL = "workflows/event/event_fight_tab_tpl.png"
FIGHT_TAB_ROI = (20, 1415, 175, 1475)     # the obelisk page has its own Fight tab at x 250
SCREEN_SLOT = "wf_scr"


def slots():
    return [(x, ROW_FIRST + ROW_PITCH * k) for k in range(ROWS) for x in COLUMNS]


def occupied_slots(img_bgr, threshold=0.3):
    """Slots whose box is mostly not snow."""
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    not_snow = (hsv[..., 2] < 150) | (hsv[..., 1] > 90)
    found = []
    for x, y in slots():
        box = not_snow[y - BOX_HALF_H:y + BOX_HALF_H, x - BOX_HALF_W:x + BOX_HALF_W]
        if box.size and float(box.mean()) > threshold:
            found.append((x, y))
    return found


def on_fight_page(img_bgr):
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    return bool(find_template(gray, FIGHT_TAB_TPL, roi=FIGHT_TAB_ROI, threshold=0.85).get("found"))


def _screen():
    img, _w, _h = get_screen(SCREEN_SLOT, max_age=0.0, force=True, color=True)
    return img


def _catch_flakes():
    """Snowflakes fall on every event tab: three frames 0.25 s apart, tap the
    ones moving steadily (features/catcher.py). About 0.8 s per call."""
    from features import catcher
    return catcher.catch(_screen, lambda x, y: tap(x, y, jitter=0), time.sleep, catcher.FLAKE)


def collect(hold_ms=500, max_passes=6, max_seconds=45.0, threshold=0.3,
            cancelled=lambda: False, log=print):
    """Run collection passes. Returns (ok, held): ok is False when the Fight
    page was not visible or a screenshot failed."""
    img = _screen()
    if img is None:
        log("[EVENT] no screenshot")
        return False, 0
    if not on_fight_page(img):
        log("[EVENT] event Fight page not visible -> nothing collected")
        return False, 0
    started = time.time()
    holds = {}
    held = flakes = 0
    p = 0
    for p in range(max(1, int(max_passes))):
        targets = [xy for xy in occupied_slots(img, threshold) if holds.get(xy, 0) < 3]
        if not targets:
            break
        for x, y in targets:
            if cancelled() or time.time() - started > float(max_seconds):
                break
            # A fresh frame before every hold: when the page closes mid-pass
            # the grid lies over the mine HUD (2026-12-04 09:43: a hold on
            # (650,1077) paused the drones; row 1157 holds select bombs).
            cur = _screen()
            if cur is None or not on_fight_page(cur):
                img = cur
                log("[EVENT] left the Fight page during collection -> stopping")
                break
            if tap(x, y, jitter=6, hold_ms=int(hold_ms)):
                holds[(x, y)] = holds.get((x, y), 0) + 1
                held += 1
        if cancelled() or time.time() - started > float(max_seconds) or img is None or not on_fight_page(img):
            break
        flakes += _catch_flakes()
        img = _screen()
        if img is None or not on_fight_page(img):
            log("[EVENT] left the Fight page during collection -> stopping")
            break
    if not cancelled():
        flakes += _catch_flakes()  # one more look before leaving the event
    left = len(occupied_slots(img, threshold)) if img is not None else -1
    log(f"[EVENT] collected: {held} hold(s) in {p + 1} pass(es), {time.time() - started:.1f}s, "
        f"{left} slot(s) still occupied, {flakes} snowflake tap(s)")
    return True, held
