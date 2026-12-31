# features/arch_crosshairs.py - find the crosshairs on the Archaeology Digsite
"""Detector for the red crosshairs on the Digsite's 6 x 4 dig grid.

The crosshair mode (owner 2026-12-26): `session()` parks the bot on the
Digsite for a few minutes and taps the crosshairs, which are free hits (owner
observation, never measured; docs/DEVELOPMENT_NOTES.md "Digsite crosshairs").
**The bot does not mine while it runs.** On demand only: the workflow has no
triggers and is off by default.

`find` returns nothing unless the frame itself proves the Digsite TAB is open.
The usual Archaeology marker is the tab strip, which every tab draws, and on
the Upgrades tab the grid's own coordinates are the stat "-"/"+" buttons and
the fragment and gem cost buttons (`config/screens.py` `_ARCH_NO_TAP`: grid
columns x 183, 290 and 717). All six columns are tapped (owner 2026-12-26,
told that a tab switch between the frame and the tap could spend fragments and
that this cannot be undone). The risk was accepted, not removed, so the marker
is the only thing left standing between a tab switch and spent fragments:
**a frame that does not prove the Digsite ends the session**, and never just
the one tap. A guard that skips a tap and carries on would quietly become no
guard at all in exactly the case it exists for. One frame authorises taps for
at most TAP_WINDOW_S, so a frame with several crosshairs cannot have its last
tap resting on a check made long before.

Colour, measured on the three frames in tests/data/archaeology/digsite_*.png:
a crosshair has 1029-1157 matching px in its cell at any spin angle, the worst
cell without one 245 (the red HP bar), bare dirt 0. Do not loosen the hue or
saturation limits: hue <= 15 or >= 165 with saturation >= 80 matches about
8,000 px of a BARE DIRT cell, more than it does on many crosshairs.

Gold crosshairs ARE detected (2026-12-27, `find_gold`), from a 15 minute
read-only recording of the live Digsite rather than the earlier owner JPEG:
see the GOLD_* constants for the measurement. The worry that they could not be
told from the gold "XP" and energy mod icons did not survive contact with the
frames - the XP pickup does sit inside a grid cell, but it is a dull ochre and
scores under 40 px against a crosshair's 2,700.
"""
import re
import time
from typing import NamedTuple

import cv2
import numpy as np

import config.app_state as state
from core import stuck_guard

# The Digsite's own panels, which are also what proves the tab (see _numbers).
STAGE_ROI = (120, 335, 300, 365)
STAMINA_ROI = (130, 398, 300, 426)
MARKER_ROIS = (STAGE_ROI, STAMINA_ROI)

COLUMNS = (183, 290, 397, 503, 610, 717)
ROWS = (710, 817, 924, 1031)
CELL_HALF = 45

HUE_LOW, HUE_HIGH = 5, 170     # red wraps: hue <= 5 or >= 170
SAT_MIN, VAL_MIN = 170, 150
MIN_PX = 600
MIN_SPAN = 50                  # px wide and high; a crosshair is ~70, the HP bar 13 high

# Gold, measured 2026-12-27 on a 15 min read-only recording of the live
# Digsite (2,094 frames, 1,383 of them on the tab; the owner called out
# sightings so the events could be labelled by hand). 18 gold crosshairs.
# Their pixels: hue 14-22, saturation 154-195, value 182-230. The window below
# is wider than that on every axis, and against 32,788 labelled cell-samples
# WITHOUT a gold crosshair (a 1.5 s guard band either side of each event, so a
# fade-in cannot land in either class) it scores at most 203 where a crosshair
# scores 2,560 and up: a 6.3x gap with nothing inside it.
# Do not set these from a JPEG. The only earlier picture was one, and its
# chroma subsampling put the hue at "about 17-22"; the true population starts
# at 14, so limits read off that file would have clipped a quarter of it.
GOLD_HUE_LOW, GOLD_HUE_HIGH = 10, 30
GOLD_SAT_MIN, GOLD_VAL_MIN = 150, 175
GOLD_MIN_PX = 800              # 4x the worst cell without one, 1.6x below the faintest with


class Crosshair(NamedTuple):
    x: int                     # the cell's centre: a crosshair sits within 2 px of it
    y: int
    col: int
    row: int
    px: int
    kind: str = "red"          # "red" or "gold"; defaulted so old positional calls still work


def _numbers(img):
    """(stage, stamina, stamina_max) from the Digsite's own panels, or Nones.

    The Digsite proves itself by its numbers: "Stage: N" in the left panel and
    the stamina bar's "N/M" below it. Both are always drawn on the tab and on
    no other, so this is the tab check as well as the reading.

    It replaced a template of the "Banked Seconds:" label (2026-12-26). That
    label is real furniture, but the owner states it "shows there when there
    are more than 0 seconds" - so it is present in every frame anyone happens
    to capture for a fixture and absent exactly when the bank runs dry, which
    nothing predicts. It scored 0.135 on the live Digsite during the owner's
    own recording, and an actuator gated on it would have refused every tap
    and ended every session on "the Digsite tab is not showing" - failing
    safe, but failing silently and blaming the wrong thing. Do not re-adopt
    it as the obvious anchor: a marker must be unconditional, not merely
    usually there.
    """
    from core import mono_text
    if img is None:
        return (None, None, None)

    def line(roi):
        try:
            return mono_text.read_line(img, roi, "large")[0] or ""
        except Exception:
            return ""
    stage = re.search(r"Stage:\s*(\d+)", line(STAGE_ROI))
    bar = re.search(r"(\d+)\s*/\s*(\d+)", line(STAMINA_ROI))
    return (int(stage.group(1)) if stage else None,
            int(bar.group(1)) if bar else None,
            int(bar.group(2)) if bar else None)


def on_digsite(img) -> bool:
    """Does this frame show Archaeology's Digsite tab (not just the page)?

    True only when both of the tab's own numbers read. Checked against every
    saved Archaeology frame: the three Digsite frames and tonight's live ones
    pass; the Upgrades, Cards, stats, popup and main-menu frames all fail, and
    none of them produces a "Stage: N" with an "N/M" beneath it.
    """
    return all(v is not None for v in _numbers(img))


def _red(img):
    h, s, v = cv2.split(cv2.cvtColor(img, cv2.COLOR_BGR2HSV))
    return ((h <= HUE_LOW) | (h >= HUE_HIGH)) & (s >= SAT_MIN) & (v >= VAL_MIN)


def _gold(img):
    h, s, v = cv2.split(cv2.cvtColor(img, cv2.COLOR_BGR2HSV))
    return ((h >= GOLD_HUE_LOW) & (h <= GOLD_HUE_HIGH)
            & (s >= GOLD_SAT_MIN) & (v >= GOLD_VAL_MIN))


def _span(hits) -> int:
    at = np.flatnonzero(hits)
    return int(at[-1] - at[0] + 1) if at.size else 0


def _scan(img, colour, min_px, kind) -> list:
    """Cells of a Digsite frame whose `colour` mask fills one, row by row.

    `on_digsite` is the only thing standing between a tab switch and a tap on
    the Upgrades tab's fragment and gem cost buttons, so every entry point
    goes through it - never add one that does not. It earned that on
    2026-12-27, when the owner opened the stats screen mid-recording: its
    brown-gold panels and "+" buttons cover all 24 grid cells. The GOLD_*
    window as finally chosen happens to refuse that frame on colour as well
    (82 px in the worst cell), but a wider one well inside what anybody might
    have picked - hue 8-38, sat >= 100, val >= 140 - reports 24 crosshairs on
    it. So the colour test's safety there is a property of where these limits
    landed, not of the method, and it is the tab check, asking a different
    question entirely (does "Stage: N" read, with an "N/M" beneath it), that
    refuses the frame whatever the limits are. All 8 such frames were refused.
    """
    if img is None or img.ndim != 3 or not on_digsite(img):
        return []
    return _cells(img, colour, min_px, kind)


def _cells(img, colour, min_px, kind) -> list:
    """`_scan` without the tab check: only for a caller that has proven this
    very frame itself (`_scan`, and `find_fast` by the "Stage:" label)."""
    x0, y0 = COLUMNS[0] - CELL_HALF, ROWS[0] - CELL_HALF
    mask = colour(img[y0:ROWS[-1] + CELL_HALF, x0:COLUMNS[-1] + CELL_HALF])
    found = []
    for row, y in enumerate(ROWS):
        for col, x in enumerate(COLUMNS):
            top, left = y - CELL_HALF - y0, x - CELL_HALF - x0
            cell = mask[top:top + 2 * CELL_HALF, left:left + 2 * CELL_HALF]
            px = int(cell.sum())
            if px >= min_px and min(_span(cell.any(axis=0)), _span(cell.any(axis=1))) >= MIN_SPAN:
                found.append(Crosshair(x, y, col, row, px, kind))
    return found


def find(img) -> list:
    """The red crosshairs of a BGR frame, row by row; [] off the Digsite tab."""
    return _scan(img, _red, MIN_PX, "red")


def find_gold(img) -> list:
    """The gold crosshairs of a BGR frame, row by row; [] off the Digsite tab.

    Gold crosshairs stay on screen far longer than red ones: over the 18
    recorded on 2026-12-27 the time on screen ran 0.8 s to 23.7 s, median
    5.4 s, against red's 0.9 s median. Each of those is a LOWER bound on the
    real lifetime, because the owner was tapping them as they appeared.
    """
    return _scan(img, _gold, GOLD_MIN_PX, "gold")


def find_all(img) -> list:
    """Every crosshair, red and gold, at most one per cell.

    A cell cannot hold both, and in the recording the two masks never came
    close to firing together - a gold crosshair scored at most 226 red px
    (against MIN_PX 600) and a red one at most 196 gold px (against
    GOLD_MIN_PX 800). The tie-break is here anyway so that a frame nobody has
    seen yet cannot produce two taps on one cell.
    """
    return _one_per_cell(find(img) + find_gold(img))


def _one_per_cell(hits) -> list:
    best = {}
    for hit in hits:
        at = (hit.col, hit.row)
        if at not in best or hit.px > best[at].px:
            best[at] = hit
    return [best[k] for k in sorted(best, key=lambda c: (c[1], c[0]))]


# --- the same check at frame rate (features/arch_crosshairs_fast.py) -----

# `on_digsite` reads two lines of text: 7 ms, and `find_all` does it twice, so
# ~15 ms of a 16.7 ms frame. The word "Stage:" of the same panel is as
# unconditional as its number and takes 0.1 ms to match. Measured 2026-12-28 on
# 3,334 saved frames: at least 0.92 on all 1,409 that `on_digsite` accepts
# (1.00, or 0.92 when an odd digit count moves the text by half a pixel), at
# most 0.47 on every page that is not the Digsite.
STAGE_LABEL_TPL = "workflows/archaeology/stage_label_tpl.png"
STAGE_LABEL_MIN = 0.88
_stage_label = None


def shows_stage_label(img) -> bool:
    """`on_digsite` by the panel's "Stage:" label instead of its numbers."""
    global _stage_label
    if _stage_label is None:
        from config import settings as s
        _stage_label = cv2.imread(str(s.IMG_DIR / STAGE_LABEL_TPL), cv2.IMREAD_GRAYSCALE)
        if _stage_label is None:
            raise SessionError(f"template {STAGE_LABEL_TPL} is missing")
    x1, y1, x2, y2 = STAGE_ROI
    panel = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    return float(cv2.matchTemplate(panel, _stage_label, cv2.TM_CCOEFF_NORMED).max()) >= STAGE_LABEL_MIN


# The "Banked Seconds:" label is drawn only while the bank is above zero: no
# proof of the tab (see `_numbers`), but its absence on a proven frame is how
# the instant mode knows it is done. Measured 2026-12-31 on 1,653 saved Digsite
# frames with a bank: 0.996 or more on 1,647, 0.81 and lower on the 6 where a
# reward toast slid over it.
BANKED_LABEL_TPL = "workflows/archaeology/banked_seconds_tpl.png"
BANKED_LABEL_MIN = 0.75
BANKED_LABEL_ROI = (430, 540, 800, 610)
_banked_label = None


def shows_banked_label(img) -> bool:
    """Are there banked seconds left? Only for a frame that proves the Digsite."""
    global _banked_label
    if _banked_label is None:
        from config import settings as s
        _banked_label = cv2.imread(str(s.IMG_DIR / BANKED_LABEL_TPL), cv2.IMREAD_GRAYSCALE)
        if _banked_label is None:
            raise SessionError(f"template {BANKED_LABEL_TPL} is missing")
    x1, y1, x2, y2 = BANKED_LABEL_ROI
    panel = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    return float(cv2.matchTemplate(panel, _banked_label, cv2.TM_CCOEFF_NORMED).max()) >= BANKED_LABEL_MIN


def find_fast(img):
    """`find_all` in ~1 ms, or None when the frame does not prove the Digsite."""
    if img is None or img.ndim != 3 or not shows_stage_label(img):
        return None
    return _one_per_cell(_cells(img, _red, MIN_PX, "red") + _cells(img, _gold, GOLD_MIN_PX, "gold"))


# --- reading the Digsite's own numbers ---------------------------------

# The Digsite draws these itself, so the stats popup is not needed. Read with
# core.mono_text's "large" font; the stamina bar's end caps read as "?", so the
# numbers are pulled out of the line rather than parsed whole.
BANKED_ROI = (690, 560, 800, 590)
SPEED_ROI = (284, 560, 390, 590)


def read_banked(img):
    """The banked seconds as a number, or None when they do not read cleanly.
    Only for a frame that proves the Digsite. Large banks are drawn rounded
    ("495e3")."""
    from core import mono_text
    try:
        text = (mono_text.read_line(img, BANKED_ROI, "large")[0] or "").strip()
    except Exception:
        return None
    return float(text) if re.fullmatch(r"\d+(\.\d+)?(e\d+)?", text) else None


def read_state(img) -> dict:
    """{"stage", "stamina", "stamina_max", "banked", "speed"} from a Digsite
    frame; a value that did not read cleanly is None. Off the Digsite every
    value is None, so a caller cannot mistake another tab's numbers for these."""
    from core import mono_text
    out = {"stage": None, "stamina": None, "stamina_max": None,
           "banked": None, "speed": None}
    stage, stamina, stamina_max = _numbers(img)
    if stage is None or stamina is None:
        return out
    out["stage"], out["stamina"], out["stamina_max"] = stage, stamina, stamina_max

    def line(roi):
        try:
            return mono_text.read_line(img, roi, "large")[0] or ""
        except Exception:
            return ""
    for key, roi in (("banked", BANKED_ROI), ("speed", SPEED_ROI)):
        text = line(roi).strip()
        if re.fullmatch(r"[\d.]+(e\d+)?", text):
            out[key] = text
    return out


# --- the session --------------------------------------------------------

DEFAULT_MINUTES = 10.0
MAX_MINUTES = 15.0             # the pre-authorised data-collection hold
# Reasons that END A SLICE but not the MODE (owner 2026-12-27). The workflow
# engine takes the action lock at a run's first tap and holds it until the run
# is fully done, so a ten minute session would block every other workflow for
# ten minutes. Instead the mode runs in slices: each one gives the lock back
# and the step re-queues itself until the deadline, so the bot steps aside for
# whatever is waiting and then comes back - the transmute hold's pattern
# (`features/transmute_hold.blocked`), applied to a mode that needs its own
# screen rather than the mine.
#
# A lost tab is in here, not in the fatal list, and that is the whole point of
# the 2026-12-27 debut: one frame that did not prove the Digsite ended an
# approved ten minute window after 18 seconds. The per-tap proving frame is
# the safety property - it is what keeps a tap off the fragment and gem cost
# buttons that sit under the grid on the Upgrades tab - and re-opening does
# not weaken it, because every tap after the re-open proves its own frame.
# Ending the SESSION was always a stronger rule than that argument supports.
#
# No cap on re-opens (owner 2026-12-27: "Leave the cap off ... Because it is
# expected behaviour it doesn't need a cap (just the time limit)"). The
# deadline bounds the mode; IDLE_BACKOFF_S below paces a slice that achieved
# nothing so a Digsite that will not open cannot spin.
RESUMABLE = ("a workflow is waiting", "the Digsite tab is not showing",
             "no fresh frame")
IDLE_BACKOFF_S = 5.0           # pacing after a slice that tapped nothing, not a cap
ARRIVE_S = 4.0                 # for the Digsite tab to come up after its tap
DIGSITE_TAB = (225, 1430)      # config/screens.py "archaeology" -> taps -> digsite
FRAME_WAIT_S = 3.0             # no frame in this long: the loop stopped, end the session
# How long a frame may authorise taps. The marker is checked once per frame and
# then every crosshair on it is tapped, so without this the last tap of a busy
# frame would rest on a check made much earlier. A tap is ~30 ms (the input
# gap), so four of them fit well inside this.
TAP_WINDOW_S = 0.25
FRAME_MAX_AGE_S = 1.5          # older than this proves nothing about the screen now
# A tapped cell is free again as soon as a later frame shows it clear. While its
# crosshair stays, it is tapped again after RETRY_S, then at growing intervals.
# Measured 2026-12-28 while banked seconds were spent (227 taps): 100-200 ms
# after a tap 2 of 47 crosshairs still showed.
RETRY_S = 0.1
RETRY_MAX_S = 1.0
# The press and gap of a crosshair tap over gRPC (adb keeps its own minimum).
# The game samples touches once per 16.7 ms frame: 25 ms down and 25 ms up
# registered 60 of 60, 20 ms lost up to 6 % (docs/DEVELOPMENT_NOTES.md "Touch
# timing is per frame"). Neither delays the first tap on a frame.
HOLD_MS = 25
GAP_MS = 25
# A session started because the Digsite is already showing (`navigate=False`,
# the `digsite_open` watcher) did not open the page, so after these endings it
# does not close it either: somebody else is using the screen.
LEFT = "the screen left the Digsite"
NOT_SHOWING = "the Digsite is not on the screen"
LEFT_ALONE = "left alone"
STAYS = (LEFT, NOT_SHOWING, "paused")
MAX_UNPROVEN_FRAMES = 12       # ~5 s at the frame loop's 0.43 s: then the page really is gone


class SessionError(RuntimeError):
    pass


def _default_next_frame(after_ts, timeout):
    from core import frames
    frame = frames.wait_after(after_ts, timeout, max_age=FRAME_MAX_AGE_S)
    return (frame.img, frame.ts) if frame is not None else (None, None)


def _open_digsite(screen, tap, sleep, log, cancelled):
    """Mine -> main menu -> Archaeology -> the Digsite tab. Returns the frame
    that proves the tab; raises SessionError when it never showed."""
    from features import archaeology as arch
    from features import ui_nav
    page = ui_nav.where(screen())
    if page != "mine":
        page = ui_nav.back_to_mine(screen, tap, sleep, log)
        if page != "mine":
            raise SessionError(f"not on the mine ({page})")
    img = arch._open_from_menu(screen, tap, sleep, arch.ARCH_TILE_TPL, arch._on_arch,
                               "Archaeology", cancelled)
    if on_digsite(img):
        return img                     # the page opens on the tab last used
    tap(*DIGSITE_TAB)
    img, ok = arch._poll(screen, sleep, on_digsite, ARRIVE_S, cancelled=cancelled)
    if not ok:
        raise SessionError("the Digsite tab did not open")
    return img


def due(hits, tapped, ts) -> list:
    """The crosshairs to tap now, on a frame taken at `ts`: new ones before
    retries, gold (worth more) before red. `tapped` is {(col, row): (time of
    the last tap, taps so far)}; cells the frame shows clear are dropped from
    it, so the next crosshair there is a new one."""
    here = {(h.col, h.row) for h in hits}
    for cell in [c for c, (at, _n) in tapped.items() if c not in here and ts > at]:
        del tapped[cell]
    ready = []
    for hit in hits:
        at, tries = tapped.get((hit.col, hit.row), (0.0, 0))
        if not tries or ts - at >= min(RETRY_MAX_S, RETRY_S * 2 ** (tries - 1)):
            ready.append((tries, hit.kind != "gold", hit.row, hit.col, hit))
    return [r[-1] for r in sorted(ready)]


def session(screen, tap, sleep, log, minutes=DEFAULT_MINUTES, cancelled=None,
            prestige_due=None, next_frame=None, now=time.time, yield_when=None, watch=None, hit_tap=None,
            navigate=True):
    """Park on the Digsite and tap crosshairs for `minutes`, then back to the
    mine. The bot does not mine for the whole of it.

    Ends at the first of: the deadline, `cancelled`, "Pause after current",
    `prestige_due` (a prestige is worth more than any of this), no fresh frame,
    or `MAX_UNPROVEN_FRAMES` frames in a row that do not prove the Digsite tab.
    A single unproven frame is skipped, not fatal: it means "do not tap on
    this frame", which is all it ever meant. Returns a record.

    `watch(out, why_stop)` replaces the frame loop below and returns the
    reason it ended (features/arch_crosshairs_fast.py). It may set
    `out["clock"]` to restart the time limit from there. `hit_tap` taps the
    crosshairs (default `tap`, which also navigates).

    `navigate=False` is the start on a Digsite somebody else opened: it never
    opens the page (not showing: it ends without a tap), and after an ending
    in `STAYS` it leaves the screen where it is, `ended_on` `LEFT_ALONE`."""
    minutes = max(0.0, min(float(minutes), MAX_MINUTES))
    cancelled = cancelled or (lambda: False)
    prestige_due = prestige_due or (lambda: False)
    yield_when = yield_when or (lambda: False)
    next_frame = next_frame or _default_next_frame
    hit_tap = hit_tap or tap
    out = {"minutes": minutes, "taps": 0, "gold": 0, "seen": 0, "retapped": 0, "frames": 0,
           "unproven": 0, "ended": None, "ended_on": None, "seconds": 0.0,
           "resumable": False}
    start = out["clock"] = now()
    tapped, last_ts, unproven = {}, 0.0, 0

    def deadline():
        return out["clock"] + minutes * 60.0

    def stop(reason):
        out["ended"] = reason
        return reason

    def why_stop():
        """The reason to end the session now, or None. Checked before the
        frame wait, after it, and before every tap: a frame that arrived
        while the owner paused must not authorise taps."""
        if now() >= deadline():
            return "the time was up"
        if cancelled():
            return "cancelled"
        if getattr(state, "automation_paused", False):
            return "paused"
        if prestige_due():
            return "a prestige is due"
        # Checked last: a real stop beats a yield when both are true, so the
        # mode cannot be kept alive by a waiting workflow after a pause.
        if yield_when():
            return "a workflow is waiting"
        return None

    try:
        if navigate:
            _open_digsite(screen, tap, sleep, log, cancelled)
        elif find_fast(screen()) is None:
            raise SessionError(NOT_SHOWING)
        # `frames.wait_after` honours `max_age` (1.5 s), so asking from 0.0
        # can hand back a frame captured BEFORE the navigation finished - the
        # mine, or the page sliding in. That frame cannot prove the tab, and
        # it was the first thing nine of the fifteen runs of 2026-12-27 saw.
        last_ts = now()
        log(f"[XHAIR] on the Digsite for up to {minutes:.0f} min: the bot does not mine until it is done")
        with stuck_guard.scope("arch_crosshairs"):
            if watch is not None:
                stop(watch(out, why_stop))
            while not out["ended"]:
                reason = why_stop()
                if reason:
                    stop(reason)
                    break
                # Never wait past the deadline for a frame.
                img, ts = next_frame(last_ts, min(FRAME_WAIT_S, max(0.0, deadline() - now())))
                # A pause, a cancel or a due prestige that arrives DURING the
                # wait (up to FRAME_WAIT_S) has to beat a missing frame: "no
                # fresh frame" is RESUMABLE, so stopping on it would hand a
                # paused mode back to the caller to re-queue (CodeRabbit #240).
                reason = why_stop()
                if reason:
                    stop(reason)
                    break
                if img is None:
                    stop("no fresh frame")
                    break
                last_ts, out["frames"] = ts, out["frames"] + 1
                hits = find_fast(img)
                if hits is None:
                    # An unproven frame means DO NOT TAP ON THIS FRAME. It has
                    # never meant more than that: the proving frame is a
                    # per-tap property, and every tap after a gap still proves
                    # its own frame. Ending the slice on one was a non
                    # sequitur, and an expensive one - on 2026-12-27 nine of
                    # the owner's fifteen runs died on their first frame.
                    # Skip it and keep watching; a run of them in a row means
                    # the page really is gone, so hand the lock back then.
                    unproven += 1
                    out["unproven"] += 1
                    if unproven >= MAX_UNPROVEN_FRAMES:
                        stop("the Digsite tab is not showing")
                        break
                    continue
                unproven = 0
                for hit in due(hits, tapped, ts):
                    if now() - ts > TAP_WINDOW_S:
                        break               # this frame is too old to prove the screen now
                    reason = why_stop()
                    if reason:
                        stop(reason)
                        break
                    if not hit_tap(hit.x, hit.y, name="arch_crosshair"):
                        stop("the tap failed")   # the input is broken: do not keep firing
                        break
                    cell = (hit.col, hit.row)
                    tries = tapped.get(cell, (0.0, 0))[1]
                    tapped[cell] = (now(), tries + 1)
                    if tries:
                        out["retapped"] += 1
                    else:
                        out["seen"] += 1
                        out["gold"] += hit.kind == "gold"
                    out["taps"] += 1
                    log(f"[XHAIR] tap {hit.kind} at ({hit.x}, {hit.y}) cell {cell} {hit.px} px: "
                        f"frame captured {ts:.3f}, tap sent +{now() - ts:.3f}s")
                if out["ended"]:
                    break
    except SessionError as exc:
        stop(str(exc))
    finally:
        out["seconds"] = round(now() - start, 1)
        out["resumable"] = out["ended"] in RESUMABLE
        from features import ui_nav
        try:
            if not navigate and out["ended"] in STAYS:
                out["ended_on"] = LEFT_ALONE
            else:
                out["ended_on"] = ui_nav.back_to_mine(screen, tap, sleep, log)
        except Exception as exc:                        # never leave the bot in a menu silently
            out["ended_on"] = f"error: {type(exc).__name__}: {exc}"
        log(f"[XHAIR] done: {out['taps']} tap(s) ({out['gold']} gold) on {out['seen']} crosshair(s) in "
            f"{out['seconds']:.0f}s, {out['frames']} frame(s), {out['unproven']} unproven, {out['retapped']} retapped "
            f"-> {out['ended']} (on {out['ended_on']})")
    return out
