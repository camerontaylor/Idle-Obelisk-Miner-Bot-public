# features/event_collect.py - Event resource collection (the `event_collect` workflow step)
"""
Collects the ores of the seasonal event's Fight page by tapping them.

Event ores spawn on a fixed grid beside the miner's path (Christmas event,
game v2.2.61, 900 x 1600, measured 2026-12-02): two columns at x 250 and
650, eleven rows from y 357 every 80 px. A full field holds 22; new ores
spawn about every 10 s and, once the field is full, replace the oldest
(wiki Events page). Ores have hit points (wiki: Bauble 10, Cookies 40,
Gingerbread 70, Sleigh Bells 110); holding a finger on an ore keeps hitting
it, so each occupied slot is held for `hold_ms`.

A slot is occupied when enough of its box is not snow (snow is bright and
unsaturated). Passes repeat on fresh screenshots until the field is empty,
`max_passes` or `max_seconds` is reached, or a slot stayed occupied for
three holds (it is then left alone for this visit).

Every hold needs a frame that shows the Fight page (2026-12-04 09:43: the
page closed mid-pass and blind holds landed on the mine HUD). That frame is
captured during the last CAPTURE_S of the previous hold, so the check costs
no time of its own. The same frames feed a rolling three-frame window that
looks for falling snowflakes (blue and golden; other colours are logged as
Rainbow candidates) and taps them between holds.

The step only works on the event's Fight page; the workflow opens it.
Another event (every other month) can use another grid or background; check
`occupied_slots` on a screenshot of it before relying on this step.
"""
import threading
import time

import cv2

from core.file_logger import bot_log
from core.screen_cache import get_screen
from core.tapper import tap
from core.vision import find_template
from features import catcher

COLUMNS = (250, 650)
ROW_FIRST = 357
ROW_PITCH = 80
ROWS = 11
BOX_HALF_W, BOX_HALF_H = 26, 28
FIGHT_TAB_TPL = "workflows/event/event_fight_tab_tpl.png"
FIGHT_TAB_ROI = (20, 1415, 175, 1475)     # the obelisk page has its own Fight tab at x 250
SCREEN_SLOT = "wf_scr"
CAPTURE_S = 0.22          # PNG screencap ~0.19 s (bot.log "elapsed", 2026-12-04)
FLAKE_SPECS = (("blue", catcher.FLAKE), ("gold", catcher.GOLD_FLAKE))
BLUE_HUES, GOLD_HUES = (85, 110), (12, 38)
CANDIDATE_SAVE_S = 60.0   # at most one saved Rainbow-candidate frame set per minute
_candidate_saved = 0.0
_last_visit_end = None    # time the previous collect() finished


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


def _frame():
    """(image, capture end time); image is None when the capture failed."""
    img = _screen()
    return img, time.time()


class _Window:
    """The latest three Fight-page frames and their capture times."""

    def __init__(self):
        self.frames, self.stamps, self._blobs = [], [], []

    def add(self, img, ts):
        self.frames = (self.frames + [img])[-3:]
        self.stamps = (self.stamps + [ts])[-3:]
        self._blobs = (self._blobs + [{}])[-3:]

    def blobs(self, name, spec):
        """The frames' blob lists for one spec, each frame analysed once
        while it stays in the window (~0.08 s per frame and spec on saturn)."""
        out = []
        for img, cache in zip(self.frames, self._blobs):
            if name not in cache:
                cache[name] = catcher._blob_list(img, spec)
            out.append(cache[name])
        return out

    def full(self):
        return len(self.frames) == 3


def _hold_then_frame(x, y, hold_ms):
    """Hold (x, y) for hold_ms and capture a frame during the end of the
    hold. Returns (tapped, image, capture end time)."""
    done = {}
    worker = threading.Thread(
        target=lambda: done.__setitem__("ok", tap(x, y, jitter=6, hold_ms=int(hold_ms))), daemon=True)
    worker.start()
    time.sleep(max(0.0, hold_ms / 1000.0 - CAPTURE_S))
    img, ts = _frame()
    worker.join()
    return bool(done.get("ok")), img, ts


def _rainbow_candidates(win):
    """Falling flake-sized blobs that are neither blue nor gold: log them with
    their hue and save the frames (rate-limited). Never tapped."""
    global _candidate_saved
    found = catcher.moving_targets(win.frames, catcher.FALLING_ANY, lead=0.0, times=win.stamps,
                                   blobs=win.blobs("any", catcher.FALLING_ANY))
    if not found:
        return []
    hsv = cv2.cvtColor(win.frames[2], cv2.COLOR_BGR2HSV)
    odd = []
    for x, y in found:
        box = hsv[max(0, y - 12):y + 12, max(0, x - 12):x + 12]
        bright = box[(box[..., 1] >= 120) & (box[..., 2] >= 150)]
        if not len(bright):
            continue
        hue = int(sorted(bright[:, 0])[len(bright) // 2])
        if not (BLUE_HUES[0] <= hue <= BLUE_HUES[1] or GOLD_HUES[0] <= hue <= GOLD_HUES[1]):
            odd.append(((x, y), hue))
    if odd:
        note = ""
        if time.time() - _candidate_saved >= CANDIDATE_SAVE_S:
            _candidate_saved = time.time()
            name = catcher._save_set("eventflake_", win.frames)
            note = f" -> saved temp/catch_debug/{name}_*.png" if name else ""
        bot_log(f"[EVENT] falling non-blue/non-gold blob(s) (Rainbow snowflake?) {odd}{note}", "TXT")
    return odd


def _tap_flakes(win, tally):
    """Tap the falling snowflakes seen in the window; returns the number of
    taps and adds them to tally[kind]."""
    if not win.full():
        return 0
    lead = catcher.LEAD + max(0.0, time.time() - win.stamps[2])
    aims = []
    for kind, spec in FLAKE_SPECS:
        for x, y in catcher.moving_targets(win.frames, spec, lead=lead, times=win.stamps,
                                           blobs=win.blobs(kind, spec)):
            if all((x - ax) ** 2 + (y - ay) ** 2 > catcher.DEDUP_PX ** 2 for _k, ax, ay in aims):
                aims.append((kind, x, y))
    _rainbow_candidates(win)
    taps = 0
    for kind, x, y in aims:
        if tap(x, y, jitter=0):
            taps += 1
            tally[kind] = tally.get(kind, 0) + 1
    return taps


def _catch_flakes(win=None, tally=None):
    """A last look for snowflakes before leaving: two or three more frames
    catcher.DT apart, each processed with the window. About 0.6-0.9 s."""
    win = win if win is not None else _Window()
    tally = tally if tally is not None else {}
    taps = 0
    for _ in range(2 if win.frames else 3):
        if win.frames:
            time.sleep(catcher.DT)
        img, ts = _frame()
        if img is None or not on_fight_page(img):
            break
        win.add(img, ts)
        taps += _tap_flakes(win, tally)
    return taps


def collect(hold_ms=500, max_passes=6, max_seconds=45.0, threshold=0.3,
            cancelled=lambda: False, log=print):
    """Run collection passes. Returns (ok, held): ok is False when the Fight
    page was not visible or a screenshot failed."""
    global _last_visit_end
    img, ts = _frame()
    if img is None:
        log("[EVENT] no screenshot")
        return False, 0
    if not on_fight_page(img):
        log("[EVENT] event Fight page not visible -> nothing collected")
        return False, 0
    started = time.time()
    gap = "" if _last_visit_end is None else f", {started - _last_visit_end:.0f}s since the last visit"
    win = _Window()
    win.add(img, ts)
    arrived = len(occupied_slots(img, threshold))
    holds = {}
    tally = {}
    held = flakes = 0
    page = True       # the latest frame shows the Fight page
    p = 0

    def out_of_time():
        return cancelled() or time.time() - started > float(max_seconds)

    for p in range(max(1, int(max_passes))):
        targets = [xy for xy in occupied_slots(img, threshold) if holds.get(xy, 0) < 3]
        if not targets:
            break
        for x, y in targets:
            if out_of_time():
                break
            # `img` is at most one hold old and showed the Fight page: when
            # the page closes, the grid lies over the mine HUD (2026-12-04
            # 09:43: a hold on (650,1077) paused the drones).
            ok, img, ts = _hold_then_frame(x, y, hold_ms)
            if ok:
                holds[(x, y)] = holds.get((x, y), 0) + 1
                held += 1
            page = img is not None and on_fight_page(img)
            if not page:
                break
            win.add(img, ts)
            flakes += _tap_flakes(win, tally)
        if not page:
            log("[EVENT] left the Fight page during collection -> stopping")
            break
        if out_of_time():
            break
        # A fresh frame for the next pass: an ore broken at the end of the
        # last hold may still show in the frame taken during that hold.
        img, ts = _frame()
        page = img is not None and on_fight_page(img)
        if not page:
            log("[EVENT] left the Fight page during collection -> stopping")
            break
        win.add(img, ts)
        flakes += _tap_flakes(win, tally)
    if page and not cancelled():
        flakes += _catch_flakes(win, tally)  # one more look before leaving the event
    left = len(occupied_slots(img, threshold)) if img is not None else -1
    _last_visit_end = time.time()
    kinds = ", ".join(f"{k} {n}" for k, n in sorted(tally.items()))
    log(f"[EVENT] collected: {held} hold(s) on {len(holds)} slot(s) in {p + 1} pass(es), "
        f"{time.time() - started:.1f}s, {arrived} slot(s) occupied on arrival{gap}, "
        f"{left} still occupied, {flakes} snowflake tap(s){f' ({kinds})' if kinds else ''}")
    return True, held
