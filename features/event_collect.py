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

A slot is occupied when enough of its box differs from the field's ground
colour, measured per frame (snow is bright and unsaturated; the event's
"corrupted" stage, 2026-12-05, tints the ground pink). A held slot that
still shows an ore is held again at once, each hold longer (RISKY_SLOTS
keep `hold_ms`), up to `max_hold_ms` and `max_holds` holds per visit: the corrupted stage reset the
click damage, so ores need many more hits. Passes repeat on fresh
screenshots until the field is empty or `max_passes` or `max_seconds` is
reached; a queued urgent trigger (`state.workflows_waiting_urgent`, e.g.
grainbow_fire) ends the visit at the next action boundary.

Every hold needs a frame that shows the Fight page (2026-12-04 09:43: the
page closed mid-pass and blind holds landed on the mine HUD): the Fight tab
and the field's dark outline (the other event pages share the tab bar). That frame is
captured during the last CAPTURE_S of the previous hold, so the check costs
no time of its own. The same frames feed a rolling three-frame window that
looks for falling snowflakes (blue and golden; other colours are logged as
Rainbow candidates) and taps them between holds.

With mode "path" (off by default) one finger walks each column over the
plain Baubles in short segments (`segments`: one column, <= 4 stops, <= 1 s
of dwell), resting `dwell_ms` on each; other ores (`plain_bauble` false, by
colour) get a classic `hold_ms` hold. RISKY_SLOTS (over mine HUD controls when the page
closes) are never in a path; each gets a single hold after its own fresh
page check. Every segment starts only after a frame that showed the Fight
page, captured during the end of the previous action.

The step only works on the event's Fight page; the workflow opens it.
Another event (every other month) can use another grid or background; check
`occupied_slots` on a screenshot of it before relying on this step.
"""
import threading
import time

import cv2
import numpy as np

import config.app_state as state
from core.file_logger import bot_log
from core.screen_cache import get_screen
from core.tapper import path as tap_path, tap
from core.vision import find_template
from features import catcher

COLUMNS = (250, 650)
ROW_FIRST = 357
ROW_PITCH = 80
ROWS = 11
BOX_HALF_W, BOX_HALF_H = 26, 28
LANE_Y, LANE_HALF_W = (320, 1170), 60      # ground-colour sample around each column
HUE_TOLERANCE = 20
FIELD_BORDER_X, FIELD_BORDER_Y = (129, 772), (310, 1180)
FIELD_BORDER_MIN = 0.8    # Fight frames 0.91-1.0, other pages <= 0.66 (2026-12-04/05 frames)
FIGHT_TAB_TPL = "workflows/event/event_fight_tab_tpl.png"
FIGHT_TAB_ROI = (20, 1415, 175, 1475)     # the obelisk page has its own Fight tab at x 250
SCREEN_SLOT = "wf_scr"
CAPTURE_S = 0.22          # PNG screencap ~0.19 s (bot.log "elapsed", 2026-12-04)
FLAKE_SPECS = (("blue", catcher.FLAKE), ("gold", catcher.GOLD_FLAKE))
BLUE_HUES, GOLD_HUES = (85, 110), (12, 38)
CANDIDATE_SAVE_S = 60.0   # at most one saved Rainbow-candidate frame set per minute
_candidate_saved = 0.0
# Path mode (measured 2026-12-04 17:45): a held finger hits on touch-down and
# then every ~200-250 ms where it currently rests, so one gesture can walk a
# column. These slots lie on mine HUD controls when the page closes (drone
# toggle (650,1077), bomb panel rows 1077/1157 with the panel open): never in
# a path, always a single hold after its own fresh page check.
RISKY_SLOTS = frozenset({(250, 1077), (650, 1077), (250, 1157), (650, 1157)})
SEGMENT_MAX_SLOTS = 4
SEGMENT_MAX_MS = 1000     # dwell per gesture; with shell overhead ~1.2 s
_last_visit_end = None    # time the previous collect() finished


def slots():
    return [(x, ROW_FIRST + ROW_PITCH * k) for k in range(ROWS) for x in COLUMNS]


def _ground(hsv):
    """Median (hue, saturation, value) of the two ore lanes: the field's
    ground colour, since ores cover well under half of a lane. Snow is about
    (107, 63, 221); the "corrupted" stage (2026-12-05) tints it pink,
    about (140, 107, 222)."""
    lanes = np.concatenate([hsv[LANE_Y[0]:LANE_Y[1]:2, x - LANE_HALF_W:x + LANE_HALF_W:2].reshape(-1, 3)
                            for x in COLUMNS])
    return np.median(lanes, axis=0)


def occupied_slots(img_bgr, threshold=0.3):
    """Slots whose box is mostly not ground. A pixel is not ground when it is
    much darker or more saturated than the field's ground colour, or
    saturated with another hue. On snow the first two terms are the old rule (value
    < 150 or saturation > 90); measuring the ground per frame keeps it
    working under the corrupted stage's pink tint, where every pixel has
    saturation ~107 and every slot read as occupied."""
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV).astype(np.int16)
    gh, gs, gv = _ground(hsv)
    dh = np.abs(hsv[..., 0] - int(gh))
    dh = np.minimum(dh, 180 - dh)
    not_ground = ((hsv[..., 2] < gv - 72) | (hsv[..., 1] > gs + 27)
                  | ((dh > HUE_TOLERANCE) & (hsv[..., 1] > 60)))
    found = []
    for x, y in slots():
        box = not_ground[y - BOX_HALF_H:y + BOX_HALF_H, x - BOX_HALF_W:x + BOX_HALF_W]
        if box.size and float(box.mean()) > threshold:
            found.append((x, y))
    return found


def _field_visible(gray):
    """The Fight page's field has a dark outline at x 129 and x 772 (y 305
    to 1185). The other event pages (Refinery, Training, ...) share the tab
    bar, so the Fight tab template alone also matched them (2026-12-05
    05:36 and 05:56: holds landed on the Refinery and Training pages)."""
    for x in FIELD_BORDER_X:
        if float((gray[FIELD_BORDER_Y[0]:FIELD_BORDER_Y[1], x] < 70).mean()) < FIELD_BORDER_MIN:
            return False
    return True


def on_fight_page(img_bgr):
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    if not _field_visible(gray):
        return False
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


def _act_then_frame(act, duration_s):
    """Run act() (one touch input, about duration_s long) and capture a frame
    during its end. Returns (act result, image, capture end time)."""
    done = {}
    worker = threading.Thread(target=lambda: done.__setitem__("ok", act()), daemon=True)
    worker.start()
    time.sleep(max(0.0, duration_s - CAPTURE_S))
    img, ts = _frame()
    worker.join()
    return bool(done.get("ok")), img, ts


def _hold_then_frame(x, y, hold_ms):
    """Hold (x, y) for hold_ms and capture a frame during the end of the
    hold. Returns (tapped, image, capture end time)."""
    return _act_then_frame(lambda: tap(x, y, jitter=6, hold_ms=int(hold_ms)), hold_ms / 1000.0)


def _path_then_frame(points):
    """Walk one path segment [(x, y, dwell_ms)] and capture a frame during
    its end (duration estimated on the long side: shell overhead ~30 ms per
    stop plus the ADB round trip)."""
    duration = sum(ms for _x, _y, ms in points) / 1000.0 + 0.03 * len(points) + 0.08
    return _act_then_frame(lambda: tap_path(points), duration)


def plain_bauble(img_bgr, slot):
    """True for a plain (blue) Bauble, which breaks with one hit. Anything
    else (Cookies, Gingerbread, Bells, golden ores: 2-3 hits measured) is
    held classically in path mode: a 780 ms one-ore gesture was slower than
    a 500 ms hold (live 2026-12-04 18:30, 14 of 19 ores heavy, 21.7 s)."""
    x, y = slot
    box = cv2.cvtColor(img_bgr[y - 22:y + 22, x - 22:x + 22], cv2.COLOR_BGR2HSV).reshape(-1, 3)
    box = box[(box[:, 1] > 120) & (box[:, 2] > 120)]
    blue = int(((box[:, 0] >= 95) & (box[:, 0] <= 125)).sum())
    return blue > 300 and len(box) - blue < 100


def segments(stops, max_slots=SEGMENT_MAX_SLOTS, max_ms=SEGMENT_MAX_MS):
    """Split [(x, y, dwell_ms)] into path segments: one column each, top to
    bottom, at most max_slots stops and max_ms of dwell (a single longer
    stop gets a segment of its own). RISKY_SLOTS are left out."""
    out = []
    for col in COLUMNS:
        cur, total = [], 0
        for x, y, ms in sorted(p for p in stops if p[0] == col and (p[0], p[1]) not in RISKY_SLOTS):
            if cur and (len(cur) >= max_slots or total + ms > max_ms):
                out.append(cur)
                cur, total = [], 0
            cur.append((x, y, ms))
            total += ms
        if cur:
            out.append(cur)
    return out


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


def hold_duration(n, hold_ms, max_hold_ms):
    """Length of the (n+1)-th hold on one slot in a visit: hold_ms, then
    2x, 3x, ... up to max_hold_ms. Since the corrupted stage reset the click
    damage (2026-12-05) ores need many more hits; a longer press costs less
    shell and screenshot overhead per hit."""
    return int(min(max(hold_ms, max_hold_ms), hold_ms * (n + 1)))


def collect(hold_ms=500, max_passes=6, max_seconds=45.0, threshold=0.3,
            cancelled=lambda: False, log=print, mode="hold", dwell_ms=260,
            max_holds=6, max_hold_ms=2000):
    """Run collection passes. Returns (ok, held): ok is False when the Fight
    page was not visible or a screenshot failed. mode "path" walks each
    column with one finger in short segments (RISKY_SLOTS still get single
    holds); "hold" holds every occupied slot. A held slot that still shows
    an ore is held again at once, each hold longer (hold_duration), until it
    empties, it had max_holds holds this visit, or max_seconds is up."""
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
    max_holds = max(1, int(max_holds))
    holds = {}
    tally = {}
    held = flakes = 0
    page = True       # the latest frame shows the Fight page
    p = 0

    urgent_seen = []

    def out_of_time():
        # Dashboard "Pause after current" also ends the visit between actions,
        # and so does a queued urgent trigger (e.g. grainbow_fire): a 60 s
        # visit must not hold up a time-critical workflow.
        urgent = getattr(state, "workflows_waiting_urgent", None)
        if urgent and not urgent_seen:
            urgent_seen.append(sorted(urgent))
            log(f"[EVENT] urgent workflow(s) waiting {sorted(urgent)} -> ending the visit")
        return (cancelled() or bool(getattr(state, "automation_paused", False)) or bool(urgent)
                or time.time() - started > float(max_seconds))

    gestures = 0
    for p in range(max(1, int(max_passes))):
        targets = [xy for xy in occupied_slots(img, threshold) if holds.get(xy, 0) < max_holds]
        if not targets:
            break
        if mode == "path":
            # Hybrid: plain Baubles in path segments, other ores held. A
            # Bauble that survived a visit (path or hold) is held from then on.
            safe = [xy for xy in targets if xy not in RISKY_SLOTS]
            plain = [xy for xy in safe if not holds.get(xy) and plain_bauble(img, xy)]
            actions = [("path", seg) for seg in segments([(x, y, int(dwell_ms)) for x, y in plain])]
            actions += [("hold", [(x, y, hold_ms)]) for x, y in safe if (x, y) not in plain]
            actions += [("risky", [(x, y, hold_ms)]) for x, y in targets if (x, y) in RISKY_SLOTS]
        else:
            actions = [("hold", [(x, y, hold_ms)]) for x, y in targets]
        for kind, pts in actions:
            if out_of_time():
                break
            if kind == "path":
                # `img` is at most one action old and showed the Fight page:
                # when the page closes, the grid lies over the mine HUD
                # (2026-12-04 09:43: a hold on (650,1077) paused the drones).
                ok, img, ts = _path_then_frame(pts)
                gestures += 1
                if ok:
                    for x, y, _ms in pts:
                        holds[(x, y)] = holds.get((x, y), 0) + 1
                        held += 1
                page = img is not None and on_fight_page(img)
                if not page:
                    break
                win.add(img, ts)
                flakes += _tap_flakes(win, tally)
                continue
            xy = (pts[0][0], pts[0][1])
            while holds.get(xy, 0) < max_holds and not out_of_time():
                if kind == "risky":
                    # Slots over HUD controls: a fresh frame of their own.
                    img, ts = _frame()
                    page = img is not None and on_fight_page(img)
                    if not page:
                        break
                    win.add(img, ts)
                    if xy not in occupied_slots(img, threshold):
                        break
                # HUD-row slots keep the base length: a page that closes
                # mid-hold must not leave a long press on the mine HUD.
                ms = hold_ms if kind == "risky" else hold_duration(holds.get(xy, 0), hold_ms, max_hold_ms)
                ok, img, ts = _hold_then_frame(xy[0], xy[1], ms)
                if ok:
                    holds[xy] = holds.get(xy, 0) + 1
                    held += 1
                page = img is not None and on_fight_page(img)
                if not page:
                    break
                win.add(img, ts)
                flakes += _tap_flakes(win, tally)
                if not ok or xy not in occupied_slots(img, threshold):
                    break
            if not page:
                break
        if not page:
            log("[EVENT] left the Fight page during collection -> stopping")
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
        log(f"[EVENT] pass {p + 1}: {len(targets)} target(s), {held} hold(s) so far, "
            f"{len(occupied_slots(img, threshold))} occupied, {time.time() - started:.1f}s")
        if out_of_time():
            break
    if page and not cancelled():
        flakes += _catch_flakes(win, tally)  # one more look before leaving the event
    final = occupied_slots(img, threshold) if img is not None else None
    left = len(final) if final is not None else -1
    cleared = len([xy for xy in holds if final is not None and xy not in final])
    gave_up = len([xy for xy in holds if holds[xy] >= max_holds and final is not None and xy in final])
    _last_visit_end = time.time()
    kinds = ", ".join(f"{k} {n}" for k, n in sorted(tally.items()))
    how = f" ({gestures} path gesture(s))" if mode == "path" else ""
    log(f"[EVENT] collected: {held} hold(s){how} on {len(holds)} slot(s) in {p + 1} pass(es), "
        f"{time.time() - started:.1f}s, {arrived} slot(s) occupied on arrival{gap}, "
        f"{cleared} cleared, {left} still occupied ({gave_up} after {max_holds} holds), "
        f"{flakes} snowflake tap(s){f' ({kinds})' if kinds else ''}")
    return True, held
