# features/event_collect.py - Event resource collection (the `event_collect` workflow step)
"""
Collects the ores of the seasonal event's Fight page by tapping them.

Event ores spawn on a fixed grid beside the miner's path (Christmas event,
game v2.2.61, 900 x 1600, measured 2026-12-02): two columns at x 250 and
650, eleven rows from y 357 every 80 px (v2.2.62: 427, see _set_layout). A full field holds 22; new ores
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
reached; a queued urgent trigger (`state.workflows_waiting_urgent`) ends the
visit at the next action boundary.

Every hold needs a frame that shows the Fight page (2026-12-04 09:43: the
page closed mid-pass and blind holds landed on the mine HUD): the Fight tab
and the field's dark outline (the other event pages share the tab bar). That frame is
captured during the last CAPTURE_S of the previous hold, so the check costs
no time of its own. The same frames feed a rolling three-frame window that
looks for falling snowflakes and taps them between holds, most valuable
first: rainbow (multi-hue), golden, then the basic flake (blue on snow,
dark purple with a white cross in the corrupted stage, found against the
frame's ground colour). Flakes also fall beside the field (2026-12-05
09:13), so the search covers the page between the top resource bar and
the tab bar (FLAKE_AREA) minus its HUD boxes (NO_TAP), each region against
its own ground colour. Falling blobs of other colours are logged.

With mode "path" (off by default) one finger walks each column over the
plain Baubles in short segments (`segments`: one column, <= 4 stops, <= 1 s
of dwell), resting `dwell_ms` on each; other ores (`plain_bauble` false, by
colour) get a classic `hold_ms` hold. RISKY_SLOTS (over mine HUD controls when the page
closes) are never in a path; each gets a single hold after its own fresh
page check. Every segment starts only after a frame that showed the Fight
page, captured during the end of the previous action.

With mode "click" (the workflow default since 2026-12-14, owner) every
occupied slot gets one ordinary tap (TAP_HOLD_MS press, INPUT_MIN_GAP_MS
between taps) per round, top to bottom with RISKY_SLOTS last; a fresh frame
then judges the round and the next round clicks what remains. Each round logs
its clicks and cleared slots, and a round whose clicks clear nothing is a
warning: the taps probably do not register.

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
from core import tapper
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
CAPTURE_S = 0.22          # first estimate of a capture (adb PNG screencap ~0.19 s, 2026-12-04);
                          # replaced by the measured time of the last capture (_frame): gRPC ~0.01-0.04 s
_capture_s = None         # measured duration of the last capture, None before the first
CAPTURE_MARGIN_S = 0.02   # the frame ends this much before the action's estimated end (thread start, jitter)
ADB_PATH_STOP_S, ADB_PATH_START_S = 0.03, 0.08   # adb shell overhead per path stop and per gesture (none over gRPC)
FIELD_CAP = 20            # "Max On Field" (owner screenshot 2026-12-14; event upgrades raise it)
# A field at or above this share of the cap, reached by a visit that arrived
# late, is reported as a loss too. A 2026-12-25 visit read 19 of 20 after a
# 1064 s gap: the field had certainly been sitting at the cap and shedding
# ores for most of that time, yet "19 >= 20" was false and nothing was logged.
NEAR_FULL_FRAC = 0.9
# How much later than the workflow's own interval a visit must be before a
# near-full field counts as evidence of loss rather than of a lucky burst.
LATE_GAP_FACTOR = 1.5
ARRIVE_POLL_S = 0.1       # frame poll while the event page opens (collect's arrive_s)
ARRIVE_TAB_TAPS, ARRIVE_TAB_RETRY_S = 2, 0.8   # Fight tab taps per arrival, least time between them
ARRIVE_MINE_S = 1.5       # still on the mine this long after the Event tap: the page is not opening
AWAY_POPUP_TPL = "workflows/event/event_away_popup_tpl.png"
AWAY_POPUP_ROI = (250, 450, 700, 600)
# "The Event Is Over!" dialog (2027-01-01, the Christmas event at the month
# rollover): the event has ended and the ore slots are gone. Its panel spans
# x 170-730, y 722-912 and covers the six slots at (250/650, 747/827/907),
# so occupied_slots() read those six as ores on every visit while the Fight
# tab and the field outline still passed on_fight_page(): 36 clicks and six
# dud-round warnings a visit, from 10:00 to 11:01 on 2027-01-01 (210 warnings
# in the hour). The ROI spans y 650-900 so the title is found whether or not
# the field outline is at the old layout. Other event frames score <= 0.29.
EVENT_OVER_TPL = "workflows/event/event_over_tpl.png"
EVENT_OVER_ROI = (150, 650, 750, 900)
# The dialog's message lines are a second template: a reward toast ("+5.0e2%
# Star SpawnRate", frame 2027-01-01 10:00:08) lands over the title and hides
# it, so the title alone missed two of the 15:00-16:00 visits on 2027-01-01
# (15:29 and 15:40) and each clicked 36 times and logged 6 dud warnings. The
# message matched 1.00 under the toast; other event frames score <= 0.20.
# ROI y 740-900 covers the old field layout too (70 px higher).
EVENT_OVER_MSG_TPL = "workflows/event/event_over_msg_tpl.png"
EVENT_OVER_MSG_ROI = (150, 740, 760, 900)
EVENT_OVER_LOG_EVERY_S = 600      # one log line per 10 min while the dialog stays
FLAKE_SPECS = (("blue", catcher.FLAKE), ("gold", catcher.GOLD_FLAKE))
FLAKE_FIELD = catcher.FLAKE["field"]
# Flakes fall across the whole page width (owner 2026-12-05, frame
# eventflake_20261205_091332_1: a purple flake at (838, 695), right of the
# field). Search between the top resource bar (y < 165) and the tab bar
# (y >= 1362), but never in (or tap on) the Player / enemy boxes and the
# Wave line above the field, or the "Seasonal (Christmas)" bar below it
# (its arrow opens a menu). Measured on 900 x 1600 frames, 2026-12-05.
FLAKE_AREA = (0, 165, 900, 1350)
FIELD_RECT = (126, 296, 774, 1186)       # inside: field ground; outside: page background
FIELD_EDGES = ((125, 296, 135, 1186), (766, 296, 776, 1186),   # dark field outline,
               (126, 296, 774, 308), (126, 1176, 774, 1186))   # never part of a flake
NO_TAP = ((120, 160, 780, 306), (120, 1182, 780, 1264))
NO_TAP_MARGIN = 20
OFF_LANES = ((5, 120), (780, 895))       # page background beside the field
# The player's green HP bar (bright green, 18-21 px high, filled) marks the
# player; damage numbers, "+N Coins" and its own colours around it made
# false rainbows (09:10 and 09:18 taps on the player, 2026-12-05).
PLAYER_RADIUS = 110
WHITE_CORE_MIN = 40        # white px within 22 px of a flake's centre (seen 147-494)
FLAKE_ORDER = ("rainbow", "gold", "blue", "purple")   # tap order: most valuable first
CORRUPT_HUES = (125, 165)  # ground hue of the corrupted stage (pink ~140; snow ~107)
# Basic snowflake of the corrupted stage (purple_mask): 2391-2669 px per
# flake in the field (outline only), ~4000 beside it (outline, body and
# cross); other moving blobs <= 900 on the 2026-12-05 frames.
PURPLE_FLAKE = {"area": (1200, 5500)}
# Bright non-ground blobs, classified by flake_kind (rainbow, gold, blue).
COLOURFUL = {"area": (300, 6000)}
# falling(): px/s down per step (flakes seen 35-130 px/s), sideways sway allowance.
FALL_PX_S, FALL_MAX_PX_S, SWAY_PX = 8.0, 400.0, 50
COLOUR_BOX = 30           # px half box for a blob's hue bands
HUE_BANDS = {"red": ((0, 10), (170, 180)), "gold": ((10, 36),), "green": ((36, 85),),
             "blue": ((85, 130),), "magenta": ((130, 170),)}
RAINBOW_BANDS, RAINBOW_SHARE, RAINBOW_MIN_PX = 3, 0.12, 60
CANDIDATE_SAVE_S = 60.0   # at most one saved debug frame set per minute
_candidate_saved = 0.0
# Path mode (measured 2026-12-04 17:45): a held finger hits on touch-down and
# then every ~200-250 ms where it currently rests, so one gesture can walk a
# column. These slots lie on mine HUD controls when the page closes (drone
# toggle (650,1077), bomb panel rows 1077/1157 with the panel open): never in
# a path, always a single hold after its own fresh page check.
RISKY_SLOTS = frozenset({(250, 1077), (650, 1077), (250, 1157), (650, 1157)})
SEGMENT_MAX_SLOTS = 4
SEGMENT_MAX_MS = 1000     # dwell per gesture; with shell overhead ~1.2 s
# Click mode (owner 2026-12-14): one default tap (TAP_HOLD_MS press, INPUT_MIN_GAP_MS
# after the last lift; 40 ms each) per occupied slot, then a fresh frame and
# another round with what remains. ~0.1 s per click over gRPC.
CLICK_CHECK_EVERY = 4     # a fresh Fight-page frame after this many blind clicks (the page can close)
CLICK_SETTLE_S = 0.1      # wait after a round's last click before the frame that judges it
CLICK_DUD_MIN = 2         # a round of at least this many clicks that clears nothing is logged as a warning
_last_visit_end = None    # time the previous collect() finished
_event_over_ts = 0.0      # time the "The Event Is Over" line was last logged

# Page layouts (v2.2.62, 2026-12-06): the "Seasonal (Christmas)" bar moved from
# below the field to above it and the whole field moved 70 px down (outline
# top y 303 -> 373, bottom 1187 -> 1257). The constants above are the old
# layout; _sync_layout() picks the offset from each frame's field outline, so
# old saved frames keep working. Before this, the v2.2.62 visits held 70 px
# above every ore and held two empty top-row slots 6 times each (~17 s).
_BASE = dict(ROW_FIRST=ROW_FIRST, LANE_Y=LANE_Y, FIELD_BORDER_Y=FIELD_BORDER_Y, FIELD_RECT=FIELD_RECT,
             FIELD_EDGES=FIELD_EDGES, NO_TAP=NO_TAP, RISKY_SLOTS=RISKY_SLOTS)
LAYOUT_DYS = (70, 0)          # v2.2.62 first: its Seasonal bar border is dark at the old outline row
_OUTLINE_TOP = 303            # old layout's field outline (top edge row)
layout_dy = 0


def _set_layout(dy):
    """Shift every field coordinate by dy (0 = the old layout)."""
    global ROW_FIRST, LANE_Y, FIELD_BORDER_Y, FIELD_RECT, FIELD_EDGES, NO_TAP, RISKY_SLOTS, layout_dy
    if dy == layout_dy:
        return
    b = _BASE
    ROW_FIRST = b["ROW_FIRST"] + dy
    LANE_Y = (b["LANE_Y"][0] + dy, b["LANE_Y"][1] + dy)
    FIELD_BORDER_Y = (b["FIELD_BORDER_Y"][0] + dy, b["FIELD_BORDER_Y"][1] + dy)
    FIELD_RECT = (b["FIELD_RECT"][0], b["FIELD_RECT"][1] + dy, b["FIELD_RECT"][2], b["FIELD_RECT"][3] + dy)
    FIELD_EDGES = tuple((x1, y1 + dy, x2, y2 + dy) for x1, y1, x2, y2 in b["FIELD_EDGES"])
    if dy:
        # the boxes above the field now end at its outline; nothing but the
        # outline below it (the Seasonal bar moved up)
        NO_TAP = ((120, 160, 780, b["NO_TAP"][0][3] + dy), (120, FIELD_RECT[3] - 4, 780, FIELD_RECT[3] + 8))
    else:
        NO_TAP = b["NO_TAP"]
    # slots over mine HUD controls if the page closes (drone toggle ~(650,1077),
    # bomb panel rows 1077-1231): those controls do not move, so every slot
    # from screen y ~1062 down (old layout 1077/1157; v2.2.62 1067/1147/1227)
    first_risky = min(y for _x, y in b["RISKY_SLOTS"]) - 15
    RISKY_SLOTS = frozenset((x, ROW_FIRST + ROW_PITCH * k) for k in range(ROWS) for x in COLUMNS
                            if ROW_FIRST + ROW_PITCH * k >= first_risky)
    layout_dy = dy


def _sync_layout(gray):
    """Pick the layout whose field outline (a dark full-width row) the frame shows."""
    for dy in LAYOUT_DYS:
        y = _OUTLINE_TOP + dy
        if float((gray[y:y + 2, 140:760] < 70).mean()) > 0.8:
            _set_layout(dy)
            return dy
    return None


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


# Scenery of the corrupted stage (2026-12-05 12:25): teal-crystal thorn
# clusters lie on the field, also inside ore slots; holds never change them,
# so a visit held one up to max_holds times (~9 s) until the map changed.
# Their non-ground pixels are mostly magenta (the thorns: 71-83%) with no red
# or gold; ores are blue (baubles 41-63%) or red/gold (gingerbread, cookies
# 26-74%). On 2827 occupied slots of the saved frames the rule caught 116,
# all clusters.
SCENERY_MAGENTA_MIN, SCENERY_WARM_MAX = 0.6, 0.05


def _scenery(hsv_box, not_ground_box):
    """True when a slot's non-ground pixels look like a thorn cluster."""
    hues = hsv_box[..., 0][not_ground_box]
    if hues.size == 0:
        return False
    warm = float(((hues < 36) | (hues >= 170)).mean())
    magenta = float(((hues >= 130) & (hues < 170)).mean())
    return magenta >= SCENERY_MAGENTA_MIN and warm <= SCENERY_WARM_MAX


def occupied_slots(img_bgr, threshold=0.3):
    """Slots whose box is mostly not ground. A pixel is not ground when it is
    much darker or more saturated than the field's ground colour, or
    saturated with another hue. On snow the first two terms are the old rule (value
    < 150 or saturation > 90); measuring the ground per frame keeps it
    working under the corrupted stage's pink tint, where every pixel has
    saturation ~107 and every slot read as occupied. Thorn-cluster scenery
    (_scenery) is not an ore."""
    _sync_layout(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY))
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV).astype(np.int16)
    gh, gs, gv = _ground(hsv)
    dh = np.abs(hsv[..., 0] - int(gh))
    dh = np.minimum(dh, 180 - dh)
    not_ground = ((hsv[..., 2] < gv - 72) | (hsv[..., 1] > gs + 27)
                  | ((dh > HUE_TOLERANCE) & (hsv[..., 1] > 60)))
    found = []
    for x, y in slots():
        box = not_ground[y - BOX_HALF_H:y + BOX_HALF_H, x - BOX_HALF_W:x + BOX_HALF_W]
        if box.size and float(box.mean()) > threshold and not _scenery(
                hsv[y - BOX_HALF_H:y + BOX_HALF_H, x - BOX_HALF_W:x + BOX_HALF_W], box):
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
    if _sync_layout(gray) is None or not _field_visible(gray):
        return False
    return bool(find_template(gray, FIGHT_TAB_TPL, roi=FIGHT_TAB_ROI, threshold=0.85).get("found"))


def event_over(gray):
    """True when the page shows the "The Event Is Over!" dialog: the seasonal
    event has ended, so there is no ore to collect and the dialog panel is not
    one either (see EVENT_OVER_TPL). The message lines count as well as the
    title, because a reward toast can cover the title (EVENT_OVER_MSG_TPL)."""
    if gray is None:
        return False
    for tpl, roi in ((EVENT_OVER_TPL, EVENT_OVER_ROI), (EVENT_OVER_MSG_TPL, EVENT_OVER_MSG_ROI)):
        if find_template(gray, tpl, roi=roi, threshold=0.85).get("found"):
            return True
    return False


def _log_over(log):
    """One line per EVENT_OVER_LOG_EVERY_S while the dialog stays: the visit
    repeats every 100 s and each one would otherwise log again."""
    global _event_over_ts
    now = time.time()
    if now - _event_over_ts >= EVENT_OVER_LOG_EVERY_S:
        _event_over_ts = now
        log("[EVENT] the event is over (\"The Event Is Over!\" dialog on the page) -> nothing "
            "collected; the ores are gone until the next event")


def _screen():
    img, _w, _h = get_screen(SCREEN_SLOT, max_age=0.0, force=True, color=True)
    return img


def _frame():
    """(image, capture end time); image is None when the capture failed. A
    successful capture's duration becomes the estimate the hold and path
    frames are timed by (_capture_estimate)."""
    global _capture_s
    began = time.time()
    img = _screen()
    ended = time.time()
    if img is not None:
        _capture_s = ended - began
    return img, ended


def _capture_estimate():
    """Seconds a capture takes: the last measured one, CAPTURE_S before the
    first. The adb-era constant 0.22 took the "end of hold" frame ~0.18 s
    before the finger lifted over gRPC (captures ~0.01-0.04 s), so ores broken
    by the hold's last hit read as occupied and were held again."""
    return CAPTURE_S if _capture_s is None else _capture_s


class _Window:
    """The latest three Fight-page frames and their capture times."""

    def __init__(self):
        self.frames, self.stamps, self._blobs = [], [], []

    def add(self, img, ts):
        self.frames = (self.frames + [img])[-3:]
        self.stamps = (self.stamps + [ts])[-3:]
        self._blobs = (self._blobs + [{}])[-3:]

    def ground(self, i):
        """Ground colour (_ground) of frame i, computed once."""
        cache = self._blobs[i]
        if "ground" not in cache:
            cache["ground"] = tuple(float(c) for c in _ground(
                cv2.cvtColor(self.frames[i], cv2.COLOR_BGR2HSV).astype(np.int16)))
        return cache["ground"]

    def off_ground(self, i):
        """Page background colour beside the field (_off_ground) of frame i."""
        cache = self._blobs[i]
        if "off_ground" not in cache:
            cache["off_ground"] = tuple(float(c) for c in _off_ground(
                cv2.cvtColor(self.frames[i], cv2.COLOR_BGR2HSV).astype(np.int16)))
        return cache["off_ground"]

    def blobs(self, name, spec, mask=None):
        """The frames' blob lists for one spec, each frame analysed once
        while it stays in the window (~0.08 s per frame and spec on saturn).
        `mask(img)` may supply the colour tuple (per-frame ground colour)."""
        out = []
        for img, cache in zip(self.frames, self._blobs):
            if name not in cache:
                wide = dict(spec, field=FLAKE_AREA)
                found = catcher._blob_list(img, wide, colour=mask(img) if mask else None)
                cache[name] = [b for b in found if not _no_tap(b[0], b[1], 0)]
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
    time.sleep(max(0.0, duration_s - _capture_estimate() - CAPTURE_MARGIN_S))
    img, ts = _frame()
    worker.join()
    return bool(done.get("ok")), img, ts


def _hold_then_frame(x, y, hold_ms):
    """Hold (x, y) for hold_ms and capture a frame during the end of the
    hold. Returns (tapped, image, capture end time)."""
    return _act_then_frame(lambda: tap(x, y, jitter=6, hold_ms=int(hold_ms)), hold_ms / 1000.0)


def _path_then_frame(points):
    """Walk one path segment [(x, y, dwell_ms)] and capture a frame during
    its end. Over adb the duration is estimated on the long side (shell
    overhead ~30 ms per stop plus the ADB round trip); gRPC touches have
    none, so there it is the dwell alone."""
    duration = sum(ms for _x, _y, ms in points) / 1000.0
    if tapper.input_method() != "grpc":
        duration += ADB_PATH_STOP_S * len(points) + ADB_PATH_START_S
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


def corrupted(ground):
    """True when the ground colour (_ground) is the corrupted stage's pink
    (hue ~140) rather than snow (hue ~107)."""
    return CORRUPT_HUES[0] <= ground[0] <= CORRUPT_HUES[1]


def _hue_dist(h, ref):
    d = np.abs(h - int(ref))
    return np.minimum(d, 180 - d)


def _no_tap(x, y, margin=NO_TAP_MARGIN):
    """True inside a NO_TAP box (plus margin) or outside FLAKE_AREA."""
    ax1, ay1, ax2, ay2 = FLAKE_AREA
    if not (ax1 <= x < ax2 and ay1 <= y < ay2):
        return True
    return any(x1 - margin <= x <= x2 + margin and y1 - margin <= y <= y2 + margin
               for x1, y1, x2, y2 in NO_TAP)


def _off_ground(hsv):
    """Median (hue, saturation, value) of the page background beside the
    field: about (128, 145, 163) in the corrupted stage (2026-12-05)."""
    y1, y2 = FIELD_RECT[1] + 24, FIELD_RECT[3] - 16
    lanes = np.concatenate([hsv[y1:y2:2, x1:x2:2].reshape(-1, 3) for x1, x2 in OFF_LANES])
    return np.median(lanes, axis=0)


def _area_hsv(img):
    """(hsv crop of FLAKE_AREA plus a 2 px margin, its top-left (ox, oy),
    in-field bool map, field ground, off-field ground)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).astype(np.int16)
    x1, y1, x2, y2 = FLAKE_AREA
    ox, oy = max(0, x1 - 2), max(0, y1 - 2)
    crop = hsv[oy:y2 + 2, ox:x2 + 2]
    inside = np.zeros(crop.shape[:2], bool)
    fx1, fy1, fx2, fy2 = FIELD_RECT
    inside[fy1 - oy:fy2 - oy, fx1 - ox:fx2 - ox] = True
    return crop, ox, oy, inside, _ground(hsv), _off_ground(hsv)


def _searchable(mask, ox, oy):
    """mask inside FLAKE_AREA, without NO_TAP boxes and the field outline."""
    keep = np.zeros(mask.shape, bool)
    x1, y1, x2, y2 = FLAKE_AREA
    keep[y1 - oy:y2 - oy, x1 - ox:x2 - ox] = True
    for bx1, by1, bx2, by2 in NO_TAP + FIELD_EDGES:
        keep[max(0, by1 - oy):max(0, by2 - oy), max(0, bx1 - ox):max(0, bx2 - ox)] = False
    return mask & keep


def players(img_bgr):
    """[(x, y)] centres of the player sprite(s), from the green HP bar under
    it: a filled bright-green bar 15-23 px high (green "+1 Bauble" text is
    taller and sparse; the Player box above the field is ignored)."""
    x1, y1, x2, y2 = FIELD_RECT
    hsv = cv2.cvtColor(img_bgr[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    m = ((hsv[..., 0] >= 50) & (hsv[..., 0] <= 70) & (hsv[..., 1] > 200) & (hsv[..., 2] > 200)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((1, 11), np.uint8))
    n, _l, st, _c = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for i in range(1, n):
        bx, by, bw, bh, area = (int(v) for v in st[i])
        if 15 <= bh <= 23 and bw >= 20 and area >= 0.85 * bw * bh:
            out.append((x1 + bx + 34, y1 + by - 45))   # bar starts at the sprite's left
    return out


def near_player(xy, people):
    return any((xy[0] - px) ** 2 + (xy[1] - py) ** 2 <= PLAYER_RADIUS ** 2 for px, py in people)


def white_core(img_bgr, xy, half=22):
    """White pixels (saturation < 50, value > 215) within `half` px of xy:
    every flake kind has a white centre or tag (147-494 seen)."""
    x, y = xy
    hsv = cv2.cvtColor(img_bgr[max(0, y - half):y + half, max(0, x - half):x + half], cv2.COLOR_BGR2HSV)
    return int(((hsv[..., 1] < 50) & (hsv[..., 2] > 215)).sum())


def purple_mask(img):
    """_blob_list colour tuple for the corrupted stage's basic snowflake
    (observed 2026-12-05): a ~60 px sprite with a dark purple outline (HSV
    ~(143, 176, 84)), a greyish-lavender body (~(144, 76, 171)) and a white
    cross in the centre. Its outline is the only part far from the pink
    ground (~(140, 107, 222)) but on the same hue: much darker and more
    saturated. The path (~(147, 69, 133)) and the vines are not that dark.
    The value limit is relative so it holds in frames whose ground is dimmed
    by a page fade (083714_1: ground value 171, outline still 84).

    Beside the field the page background is darker and more saturated,
    ~(128, 145, 163), with cliff shadows ~(126, 189, 101): there the flake's
    outline is barely darker, so its pale body and white cross (saturation
    under 0.6 x the background's) mark it, plus the outline below 0.6 x the
    background's value."""
    crop, ox, oy, inside, field, off = _area_hsv(img)
    h, s, v = crop[..., 0], crop[..., 1], crop[..., 2]
    gh, gs, gv = field
    in_mask = (_hue_dist(h, gh) <= 25) & (v < gv * 0.55) & (s > gs + 30)
    oh, os_, ov = off
    out_mask = (((_hue_dist(h, oh) <= 25) & (v < ov * 0.6) & (s > os_))
                | ((s < os_ * 0.6) & (v > ov * 0.65)))
    mask = np.where(inside, in_mask, out_mask)
    return _searchable(mask, ox, oy), h, ox, oy


def colourful_mask(img):
    """_blob_list colour tuple: bright saturated pixels whose hue is not the
    ground's (the pink ground's own texture reaches saturation ~136 and was
    logged as "Rainbow candidates" at hue 148 all morning, 2026-12-05)."""
    crop, ox, oy, inside, field, off = _area_hsv(img)
    h, s, v = crop[..., 0], crop[..., 1], crop[..., 2]
    gh = np.where(inside, int(field[0]), int(off[0]))
    mask = (s >= 120) & (v >= 150) & (np.minimum(np.abs(h - gh), 180 - np.abs(h - gh)) > 25)
    return _searchable(mask, ox, oy), h, ox, oy


def hue_bands(img_bgr, xy, ground_hue, half=COLOUR_BOX):
    """{band: share} of the bright saturated non-ground pixels around xy
    (bands: HUE_BANDS), and their count."""
    x, y = xy
    hsv = cv2.cvtColor(img_bgr[max(0, y - half):y + half, max(0, x - half):x + half],
                       cv2.COLOR_BGR2HSV).astype(np.int16).reshape(-1, 3)
    px = hsv[(hsv[:, 1] >= 120) & (hsv[:, 2] >= 150) & (_hue_dist(hsv[:, 0], ground_hue) > 25)]
    if not len(px):
        return {}, 0
    out = {}
    for name, ranges in HUE_BANDS.items():
        n = sum(int(((px[:, 0] >= lo) & (px[:, 0] < hi)).sum()) for lo, hi in ranges)
        if n:
            out[name] = n / len(px)
    return out, len(px)


def flake_kind(img_bgr, xy, ground_hue):
    """Classify a falling blob by its colours: "rainbow" when at least
    RAINBOW_BANDS hue bands each hold RAINBOW_SHARE of its colourful pixels,
    else "gold" / "blue" by the dominant band, else "other"."""
    bands, n = hue_bands(img_bgr, xy, ground_hue)
    if n < RAINBOW_MIN_PX:
        return "other", bands
    if sum(1 for share in bands.values() if share >= RAINBOW_SHARE) >= RAINBOW_BANDS:
        return "rainbow", bands
    top = max(bands, key=bands.get)
    if bands[top] >= 0.6 and top in ("gold", "blue"):
        return top, bands
    return "other", bands


def falling(blobs, times, lead):
    """Aim points [(x, y)] for blobs falling through three frames. Unlike
    catcher.moving_targets this does not fit a constant velocity: the frames
    lie up to ~2 s apart since holds grew (2026-12-05) and the flakes sway
    sideways (074011: x 397 -> 386 -> 427 while y 818 -> 949 -> 1019). Each
    step must go down by FALL_PX_S to FALL_MAX_PX_S, sideways at most SWAY_PX
    plus half the drop, keep the blob's area (catcher.AREA_RATIO), and the two
    steps' fall speeds must agree within a factor of 3. A blob whose spot is
    still occupied in another frame is static. The aim leads only downwards.
    Returns [(aim x, aim y, frame-2 y, fall speed px/s)]."""
    f0, f1, f2 = blobs
    g0, g1 = max(0.05, times[1] - times[0]), max(0.05, times[2] - times[1])
    r_lo, r_hi = catcher.AREA_RATIO
    fx1, fy1, fx2, fy2 = FLAKE_AREA

    def static(p, frame):
        return any((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 < catcher.STATIC_PX ** 2 for q in frame)

    def vstep(a, b, g):
        dx, dy = b[0] - a[0], b[1] - a[1]
        if not (FALL_PX_S * g <= dy <= FALL_MAX_PX_S * g and abs(dx) <= SWAY_PX + 0.5 * dy
                and r_lo <= b[2] / max(1, a[2]) <= r_hi):
            return None
        return dy / g

    found = []
    for b2 in f2:
        if static(b2, f1) or static(b2, f0):
            continue
        best = None
        for b1 in f1:
            v1 = vstep(b1, b2, g1)
            if v1 is None or static(b1, f0) or static(b1, f2):
                continue
            for b0 in f0:
                v0 = vstep(b0, b1, g0)
                if v0 is None or static(b0, f1) or not (1 / 3 <= v1 / v0 <= 3):
                    continue
                if best is None or abs(v1 - v0) < best[0]:
                    best = (abs(v1 - v0), v1)
        if best is None:
            continue
        ax = int(min(max(b2[0], fx1), fx2 - 1))
        ay = int(min(max(b2[1] + best[1] * lead, fy1), fy2 - 1))
        found.append((b2[2], ax, ay, int(b2[1]), float(best[1])))
    out = []
    for _area, x, y, y2, vy in sorted(found, reverse=True):      # biggest blob of a flake wins
        if all((x - tx) ** 2 + (y - ty) ** 2 > catcher.DEDUP_PX ** 2 for tx, ty, _y, _v in out):
            out.append((x, y, y2, vy))
    return out


def _save_rate_limited(prefix, frames):
    global _candidate_saved
    if time.time() - _candidate_saved < CANDIDATE_SAVE_S:
        return ""
    _candidate_saved = time.time()
    name = catcher._save_set(prefix, frames)
    return f" -> saved temp/catch_debug/{name}_*.png" if name else ""


def find_flakes(win, lead):
    """[(kind, x, y, vy)] of the falling snowflakes in a full window (aim
    point for `lead`, fall speed in px/s for re-aiming), in tap order: rainbow (wiki: x25 a normal flake), gold (x5+), then basic
    (blue on snow, purple in the corrupted stage).

    Rainbow flakes come from the falling() chain of colourful blobs,
    classified by flake_kind. Gold and blue use their narrow colour specs
    with both the strict constant-velocity fit (catcher.moving_targets) and
    the sway-tolerant chain: on the 2026-12-04/05 snow frames the chain found
    swaying blue and golden flakes the strict fit missed, while the chain on
    the broad colourful mask also paired walking enemies (the orange
    Pudding) and gold ores, so "gold" from that mask is not used. Falling
    colourful blobs of no known kind are logged (frames saved, rate-limited),
    except mostly green ones (the miner and the "+1 Bauble" pickup text).

    A rainbow or a logged unknown blob needs a white core (every flake has
    one) and must not lie near the player: its HP bar, damage numbers and
    "+N Coins" popup made false rainbows (2026-12-05 09:10, 09:18). Mostly
    red blobs (enemy HP bars, damage numbers) are not logged either. Aims
    in or near a NO_TAP box are dropped."""
    ground = win.ground(2)
    times = win.stamps
    found = {"rainbow": [], "gold": [], "blue": [], "purple": []}
    odd = []
    people = players(win.frames[2])
    for x, y, y2, vy in falling(win.blobs("colourful", COLOURFUL, colourful_mask), times, lead):
        seen = (x, y2)                                   # where it was seen
        if near_player(seen, people) or white_core(win.frames[2], seen) < WHITE_CORE_MIN:
            continue
        kind, bands = flake_kind(win.frames[2], seen, ground[0] if FIELD_RECT[0] <= x < FIELD_RECT[2]
                                 and FIELD_RECT[1] <= y2 < FIELD_RECT[3] else win.off_ground(2)[0])
        if kind == "rainbow":
            found[kind].append((x, y, vy))
        elif kind == "other" and bands.get("green", 0.0) < 0.75 and bands.get("red", 0.0) < 0.75:
            odd.append(((x, y), {k: round(v, 2) for k, v in bands.items()}))
    for kind, spec in FLAKE_SPECS:
        wide = dict(spec, field=FLAKE_AREA)
        blobs = win.blobs(kind, spec)
        found[kind] += [(d["x"], d["y"], max(0.0, float(d["vy"]))) for d in catcher.moving_targets(
            win.frames, wide, lead=lead, times=times, blobs=blobs, detail=True)]
        found[kind] += [(x, y, vy) for x, y, _y2, vy in falling(blobs, times, lead)]
    if corrupted(ground):
        found["purple"] += [(x, y, vy) for x, y, _y2, vy in
                            falling(win.blobs("purple", PURPLE_FLAKE, purple_mask), times, lead)]
    aims = []
    for kind in FLAKE_ORDER:
        for x, y, vy in found[kind]:
            if _no_tap(x, y):
                continue
            if all((x - ax) ** 2 + (y - ay) ** 2 > catcher.DEDUP_PX ** 2 for _k, ax, ay, _v in aims):
                aims.append((kind, x, y, vy))
    if odd:
        note = _save_rate_limited("eventflake_", win.frames)
        bot_log(f"[EVENT] falling blob(s) of no known snowflake colour {odd}{note}", "TXT")
    return aims


def _tap_flakes(win, tally):
    """Tap the falling snowflakes seen in the window (rainbow first); returns
    the number of taps, adds them to tally[kind] and logs one line per kind.

    Each tap is one ADB call of ~0.15-0.2 s, so with several flakes the last
    tap lands well after the aims were computed (a burst of 10: ~2 s, while
    a flake falls 35-130 px/s and is ~60 px wide). Every aim is therefore
    moved down by its own fall speed times the time since the aims were
    computed, just before its tap; a flake predicted below FLAKE_AREA or
    onto a HUD box is skipped. Taps use the default press (TAP_HOLD_MS)."""
    if not win.full():
        return 0
    lead = catcher.lead_s() + max(0.0, time.time() - win.stamps[2])
    aims = find_flakes(win, lead)
    aimed_at = time.time()
    taps = 0
    done = {}
    for kind, x, y0, vy in aims:
        y = int(round(y0 + vy * (time.time() - aimed_at)))
        if y >= FLAKE_AREA[3] or _no_tap(x, y):
            continue
        if tap(x, y, jitter=0):
            taps += 1
            tally[kind] = tally.get(kind, 0) + 1
            done.setdefault(kind, []).append((x, y))
    for kind in FLAKE_ORDER:
        if kind in done:
            note = _save_rate_limited("eventrainbow_", win.frames) if kind == "rainbow" else ""
            bot_log(f"[EVENT] tapped {len(done[kind])} {kind} snowflake(s) at {done[kind]}{note}", "TXT")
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


def _tab_bar(gray):
    """The event's Fight tab template (it matches every event page: they
    share the tab bar) or None."""
    m = find_template(gray, FIGHT_TAB_TPL, roi=FIGHT_TAB_ROI, threshold=0.85)
    return m if m.get("found") else None


def arrive(arrive_s, cancelled=lambda: False, log=print):
    """Wait for the Fight page after the Event tap: poll fresh frames every
    ARRIVE_POLL_S for up to arrive_s, instead of fixed sleeps (the workflow
    slept 1.5 s after the Event tap and tapped the Fight tab with 1.0 s after
    it on every visit). On a frame that shows the "While you were away"
    summary, tap it closed; on one that shows the event's tab bar but another
    page, tap the Fight tab (the summary once, the tab up to ARRIVE_TAB_TAPS
    times ARRIVE_TAB_RETRY_S apart). Every tap goes out on the
    frame that showed its target. Returns (image, capture end time) of the
    last frame; the caller checks it (on_fight_page). Ends early when the
    frame still shows the mine ARRIVE_MINE_S after the start (the Event tap
    did not open the page, or no event is running)."""
    from features import floors
    started = time.time()
    tapped = set()
    tab_taps = []
    while True:
        img, ts = _frame()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
        # the summary lies over the field: a frame that shows it is never the
        # Fight page to collect on, even when the page check passes (CRQ 8783c307)
        popup = (find_template(gray, AWAY_POPUP_TPL, roi=AWAY_POPUP_ROI, threshold=0.85)
                 if gray is not None else {})
        if img is not None and not popup.get("found") and on_fight_page(img):
            return img, ts
        waited = time.time() - started
        if waited >= arrive_s or cancelled():
            if popup.get("found"):
                log("[EVENT] \"While you were away\" summary still open -> nothing collected")
                return None, ts
            return img, ts
        if img is not None:
            tab = _tab_bar(gray)
            if popup.get("found") and "away" not in tapped:
                tapped.add("away")
                log("[EVENT] \"While you were away\" summary -> closed")
                tap(popup["cx"], popup["cy"])
            elif tab and len(tab_taps) < ARRIVE_TAB_TAPS and (not tab_taps or time.time() - tab_taps[-1] >= ARRIVE_TAB_RETRY_S):
                # the tab bar without the Fight field: another event page (the
                # event remembers its last tab) or the page still drawing; a
                # Fight tab tap on the Fight page changes nothing
                tab_taps.append(time.time())
                log("[EVENT] event page without the Fight field -> Fight tab")
                tap(tab["cx"], tab["cy"])
            elif not tab and waited >= ARRIVE_MINE_S and floors.on_mine(gray):
                return img, ts
        time.sleep(ARRIVE_POLL_S)


def _click_visit(img, win, threshold, max_passes, max_clicks, out_of_time, snowflakes, log):
    """Click mode: rounds of one default tap per occupied slot (HUD-row
    RISKY_SLOTS last, each after a fresh frame that shows the page and the
    ore), a fresh Fight-page frame after every CLICK_CHECK_EVERY clicks, and
    a judging frame CLICK_SETTLE_S after the round. Each round logs its
    clicks, how many of the clicked slots emptied and which did not; a round
    of CLICK_DUD_MIN or more clicks that empties none is a warning (frame
    saved, rate-limited): the clicks are probably not registering.
    Returns a stats dict for collect's summary line."""
    clicks = {}            # slot -> clicks this visit
    st = {"sent": 0, "failed": 0, "cleared": 0, "rounds": 0, "duds": 0, "flakes": 0,
          "tally": {}, "page": True, "img": img, "clicks": clicks}
    started = time.time()
    for r in range(max(1, int(max_passes))):
        if event_over(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)):
            # the dialog turned up after the arrival frame (a toast had covered
            # its title, or it was still drawing): stop instead of clicking it
            _log_over(log)
            break
        targets = [xy for xy in occupied_slots(img, threshold) if clicks.get(xy, 0) < max_clicks]
        if not targets or out_of_time():
            break
        order = [xy for xy in targets if xy not in RISKY_SLOTS] + [xy for xy in targets if xy in RISKY_SLOTS]
        clicked = []
        blind = 0          # clicks since the last frame that showed the page
        for xy in order:
            if out_of_time():
                break
            risky = xy in RISKY_SLOTS
            if risky or blind >= CLICK_CHECK_EVERY:
                img, ts = _frame()
                st["page"] = img is not None and on_fight_page(img)
                if not st["page"]:
                    break
                win.add(img, ts)
                blind = 0
                if risky and xy not in occupied_slots(img, threshold):
                    continue
            if tap(xy[0], xy[1], jitter=6):
                clicks[xy] = clicks.get(xy, 0) + 1
                st["sent"] += 1
                clicked.append(xy)
                blind += 1
            else:
                st["failed"] += 1
        if st["page"]:
            time.sleep(CLICK_SETTLE_S)
            img, ts = _frame()
            st["page"] = img is not None and on_fight_page(img)
        if not st["page"]:
            log("[EVENT] left the Fight page during collection -> stopping")
            break
        win.add(img, ts)
        st["img"] = img
        st["rounds"] = r + 1
        now = set(occupied_slots(img, threshold))
        cleared = [xy for xy in clicked if xy not in now]
        missed = sorted(xy for xy in clicked if xy in now)
        st["cleared"] += len(cleared)
        log(f"[EVENT] round {r + 1}: {len(clicked)} click(s) -> {len(cleared)} cleared"
            f"{f', still there {missed}' if missed else ''}, {len(now)} occupied now, "
            f"{time.time() - started:.1f}s")
        if len(clicked) >= CLICK_DUD_MIN and not cleared:
            st["duds"] += 1
            note = _save_rate_limited("eventdud_", [img])
            bot_log(f"[EVENT] WARNING: round {r + 1}: {len(clicked)} click(s) cleared no ore: the clicks may "
                    f"not register (press TAP_HOLD_MS, gap INPUT_MIN_GAP_MS){note}", "FULL")
        if snowflakes:
            st["flakes"] += _tap_flakes(win, st["tally"])
    return st


def collect(hold_ms=500, max_passes=6, max_seconds=45.0, threshold=0.3,
            cancelled=lambda: False, log=print, mode="hold", dwell_ms=260,
            max_holds=6, max_hold_ms=2000, snowflakes=True, arrive_s=0.0, field_cap=FIELD_CAP,
            expected_gap_s=0.0):
    """Run collection passes. `snowflakes` False: no snowflake taps (owner
    2026-12-09: the event's 100% auto-collect was bought). Returns (ok, held): ok is False when the Fight
    page was not visible or a screenshot failed. mode "click" (_click_visit)
    sends one default tap per occupied slot per round and repeats with what
    remains; max_holds caps the clicks per slot. mode "path" walks each
    column with one finger in short segments (RISKY_SLOTS still get single
    holds); "hold" holds every occupied slot. A held slot that still shows
    an ore is held again at once, each hold longer (hold_duration), until it
    empties, it had max_holds holds this visit, or max_seconds is up.
    `arrive_s` > 0 waits up to that long for the Fight page (arrive); 0
    checks one frame. `field_cap` (Max On Field): an error is logged when at
    least that many slots are occupied on arrival; 0 = no check.
    `expected_gap_s` (the workflow's own interval, 0 = unknown) additionally
    reports a field at NEAR_FULL_FRAC of the cap when the visit arrived more
    than LATE_GAP_FACTOR times later than that, which is the case the bare cap
    check missed."""
    global _last_visit_end
    img, ts = arrive(float(arrive_s), cancelled, log) if arrive_s and arrive_s > 0 else _frame()
    if img is None:
        log("[EVENT] no screenshot")
        return False, 0
    if event_over(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)):
        # ok True: the page was reached and there is nothing to do, so the
        # workflow's one-retry-on-miss does not queue a second useless visit
        _log_over(log)
        return True, 0
    if not on_fight_page(img):
        log("[EVENT] event Fight page not visible -> nothing collected")
        return False, 0
    started = time.time()
    gap = "" if _last_visit_end is None else f", {started - _last_visit_end:.0f}s since the last visit"
    win = _Window()
    win.add(img, ts)
    arrived = len(occupied_slots(img, threshold))
    cap = max(0, int(field_cap or 0))
    gap_s = None if _last_visit_end is None else started - _last_visit_end
    # ceil(cap * NEAR_FULL_FRAC) without importing math
    near_full = -(-cap * int(NEAR_FULL_FRAC * 100) // 100) if cap else 0
    expected = max(0.0, float(expected_gap_s or 0.0))
    late = bool(gap_s is not None and expected and gap_s > LATE_GAP_FACTOR * expected)
    if cap and arrived >= cap:
        # Owner 2026-12-14: a full field means ores were lost since the last
        # visit (the field holds field_cap, Max On Field).
        note = _save_rate_limited("eventfull_", [img])
        bot_log(f"[EVENT] ERROR: the field was full on arrival ({arrived} occupied, cap {cap})"
                f"{gap}: ores were lost; shorten the event_collect interval{note}", "FULL")
    elif cap and near_full and arrived >= near_full and late:
        # 2026-12-25: the cap check alone under-reported. A saturated field
        # that has shed a slot reads just under the cap, so a visit that
        # arrived long after it was due logged nothing at all. Being late is
        # what separates this from an ordinary burst on a punctual visit.
        note = _save_rate_limited("eventfull_", [img])
        bot_log(f"[EVENT] ERROR: the field was effectively full on arrival ({arrived} occupied, "
                f"cap {cap}){gap}, {gap_s / expected:.1f}x the {expected:.0f}s interval: the field "
                f"had almost certainly been at the cap, so ores were lost. The visit being late is "
                f"the fault here, not the interval{note}", "FULL")
    max_holds = max(1, int(max_holds))
    holds = {}
    tally = {}
    held = flakes = 0
    page = True       # the latest frame shows the Fight page
    p = 0

    urgent_seen = []

    def out_of_time():
        # Dashboard "Pause after current" also ends the visit between actions,
        # and so does a queued urgent trigger: a 60 s visit must not hold up a
        # time-critical workflow.
        urgent = getattr(state, "workflows_waiting_urgent", None)
        if urgent and not urgent_seen:
            urgent_seen.append(sorted(urgent))
            log(f"[EVENT] urgent workflow(s) waiting {sorted(urgent)} -> ending the visit")
        return (cancelled() or bool(getattr(state, "automation_paused", False)) or bool(urgent)
                or time.time() - started > float(max_seconds))

    if mode == "click":
        st = _click_visit(img, win, threshold, max_passes, max_holds, out_of_time, snowflakes, log)
        img = st["img"]
        if st["page"] and not cancelled() and snowflakes:
            st["flakes"] += _catch_flakes(win, st["tally"])
        clicks = st["clicks"]
        final = occupied_slots(img, threshold) if st["page"] else None
        left = len(final) if final is not None else -1
        gave_up = len([xy for xy in clicks if clicks[xy] >= max_holds and final is not None and xy in final])
        _last_visit_end = time.time()
        kinds = ", ".join(f"{k} {n}" for k, n in sorted(st["tally"].items()))
        rate = f"{st['cleared'] / st['sent']:.0%}" if st["sent"] else "-"
        log(f"[EVENT] collected: {st['sent']} click(s) on {len(clicks)} slot(s) in {st['rounds']} round(s), "
            f"{time.time() - started:.1f}s, {arrived} slot(s) occupied on arrival{gap}, "
            f"{st['cleared']} cleared ({rate} of clicks), {left} still occupied ({gave_up} after {max_holds} clicks), "
            f"{st['duds']} round(s) clearing nothing, {st['failed']} click(s) not sent, "
            f"{st['flakes']} snowflake tap(s){f' ({kinds})' if kinds else ''}")
        return True, st["sent"]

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
                flakes += _tap_flakes(win, tally) if snowflakes else 0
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
                flakes += _tap_flakes(win, tally) if snowflakes else 0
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
        flakes += _tap_flakes(win, tally) if snowflakes else 0
        log(f"[EVENT] pass {p + 1}: {len(targets)} target(s), {held} hold(s) so far, "
            f"{len(occupied_slots(img, threshold))} occupied, {time.time() - started:.1f}s")
        if out_of_time():
            break
    if page and not cancelled() and snowflakes:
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
