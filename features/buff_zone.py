# features/buff_zone.py - passive buff / star zone detector on the star stream frames
"""Owner 2026-12-10 (docs/BUFF_ZONE_DETECTOR.md): the left buff column of the
mine HUD tells us two things the bot used to learn late or never.

1. The star generation (telescope) buff. `star_buff_start` fires the floor
   manager urgently on the rising edge (cooldown 30 s, not when already
   parked for the buff); the falling edge is `floor_buffs.star_buff_end_detect`
   (fast, debounced). The zodiac box (telescope plus zodiac glyph, about
   (12, 524)) confirms that we are on a telescope+zodiac floor: with the buff
   but no box the buff is running and we are not parked on a star floor yet.
   That is logged, never acted on.
2. A Bomb Recharge buff (Elixir 10x, lootbug, anything else): the watcher
   `buff_bomb_recharge` queues the helper workflow `buff_totem`, which uses
   exactly one Chaos Totem (ITEMS_ENABLED and the item throttle ignored, a
   running totem is never reused) and logs the bomb charge counts before and
   20 s after with the [BUFFZONE] prefix. The icon template
   `images/workflows/hud/bomb_recharge_buff_tpl.png` does not exist until a
   real frame is cut (the observe capture below saves the fixtures), and the
   reaction stays inert without it.

3. The 3x Super Star buff (owner 2026-12-11). `floor_buffs.star_buff()` is true
   when the telescope 2x icon OR the super star icon
   (`floor_buffs.SUPER_STAR_BUFF`) shows, so the start watcher, the fast end
   watcher, the floor manager and the buff park all treat either as "the star
   buff on" and stop only when both are gone. Without the template file the
   super star counts as absent (logged once) and the capture below keeps
   saving frames when a buff row appears.

4. The Elixir 3x Experience buff (owner 2026-12-11). `exp_buff_detect`
   feeds `floor_buffs.note_buffs` on every frame (state.exp_buff_seen_ts,
   state.star_buff_seen_ts, state.buff_frame_ts: the prestige hold reads
   them) and logs the buff's start and end. It queues nothing: the rule that
   put the Exp Bomb on auto-fire for the buff went with the old bomb table
   (PR 5 of docs/COMBO_ROWS_PLAN.md); the combo rows choose the bomb.

5. The panel itself (owner 2026-12-14 ~21:00). The buff rows sit in a
   collapsible stats panel (bar chart icon and an arrow, about (0-100, 526);
   it moves down with the HUD above it, seen at y 573). Collapsed (arrow
   ">") it hides every row above, so none of 1-4 can see a buff. The watcher
   `stats_panel_closed` finds the collapsed arrow (PANEL_TEMPLATE in
   PANEL_ROI: 1.0 collapsed, 0.565 open) and triggers the helper workflow
   `stats_panel_open`, which re-checks under the action lock and taps the
   arrow once (owner: "When that is toggled shut send a single click to it to
   open it"). Every 30 s, cooldown 2 min: a tap that did not open it never
   loops.

6. The Starburst drone fuel buff (owner 2026-12-18). It catches stars by
   itself, so our star logic is redundant while it runs: `starburst_detect`
   keeps the debounced state (state.starburst_buff_on) and `skip_stars()`
   (mode act and the buff on) makes `stars.check` skip star detection and
   taps. The frames are still taken and still feed the floor and level
   readers, the rainbow (Grainbow) check and the watchers.

The detectors run in the watch list (features/watch_list.py) on every frame
loop frame; they hold no lock and send nothing. An edge is debounced: the first
frame after start (or after a gap over GAP_S) is only a baseline, so a buff
that was already active at start causes no reaction; a rise needs RISE_FRAMES
hits in a row, a fall FALL_MISSES misses spanning FALL_MIN_S (a notice banner
hides the column for a frame or two).

BUFF_ZONE_MODE (registry, live): off (nothing here, the old slow buff end
watcher), observe (log, metrics and capture only), act (default).
"""
import os
import time

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from config.screens import BUFF_COLUMN_BOTTOM
from core.file_logger import bot_log
from core.vision import IMG_DIR, find_template

RECHARGE_TPL = "workflows/hud/bomb_recharge_buff_tpl.png"   # missing until cut from a real frame
RECHARGE_ROI = (0, 500, 150, BUFF_COLUMN_BOTTOM)
RECHARGE_THR = 0.75   # real frames 2026-12-10: buff 0.85 (dimmed under a menu) to 0.999, other HUD frames <= 0.38
FLOOR_WORKFLOW = "floor_manager"

GAP_S = 60.0           # frames further apart than this restart the baseline
RISE_FRAMES = 2
FALL_MISSES = 4
FALL_MIN_S = 1.5
MISMATCH_S = 45.0      # buff this long without ever seeing the zodiac box = mismatch

COLUMN_ROI = (0, 380, 160, BUFF_COLUMN_BOTTOM)    # left column crop saved by the capture
SIG_X = (2, 6)                       # dark chip margin, left of the icons
SIG_BAND = 12
CAPTURE_DIR = "buffzone"
CAPTURE_MIN_GAP_S = 20.0
CAPTURE_MAX_FILES = 300            # saves (column PNG + full-frame JPEG each)
CAPTURE_MAX_BYTES = 150 * 1024 * 1024


def mode() -> str:
    """off | observe | act, read at call time (the key is live)."""
    value = str(getattr(s, "BUFF_ZONE_MODE", "act")).strip().lower()
    return value if value in ("off", "observe", "act") else "act"


class Edge:
    """Debounced edge tracker for one icon. update(raw, now) returns "rise",
    "fall" or None; `present` is the debounced state."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.present = False
        self.started = False       # the baseline frame was taken
        self.last_ts = 0.0
        self.hits = 0
        self.misses = 0
        self.miss_since = 0.0
        self.gap_fall_s = 0.0      # >0: the last "fall" was inferred across a frame gap

    def update(self, raw: bool, now: float, covered: bool = False):
        if covered and not raw:
            # A message hides the column: not a look. Longer than GAP_S, the
            # next real look infers the end as after any other gap.
            return None
        if not self.started or now - self.last_ts > GAP_S:
            # Frames this far apart mean the loop stopped feeding this watcher:
            # the bot spent over GAP_S off the mine, which craft_and_buy,
            # buy_rows, star_levels and agent jobs all do. The baseline has to
            # restart -- nothing can be inferred about what happened in the gap.
            #
            # But an icon that WAS present and is now gone did end, even though
            # we cannot say when. Adopting the new value silently dropped that
            # end: no "fall" was emitted, so the caller never cleared its
            # rise_ts and no later "rise" could be logged either. On 2026-12-27
            # that held the star buff "running" for 21.6 min (06:44:09, no end)
            # and then logged a second "started" at 07:09:58 with no end
            # between them -- impossible for an edge tracker, which is what
            # identified this branch. run_review counts rising edges, so two
            # whole runs reported "stars: 0 buff(s)" while the game was
            # granting buffs normally.
            gap = now - self.last_ts if self.started else 0.0
            was_present = self.started and self.present
            self.reset()
            self.started = True
            self.last_ts = now
            self.present = bool(raw)
            if was_present and not self.present:
                self.gap_fall_s = gap
                return "fall"
            return None
        # Consumed by the caller on the "fall" that set it, i.e. before this
        # next ordinary frame. Clearing it here keeps a later real fall from
        # being logged as gap-inferred and losing its duration metric.
        self.gap_fall_s = 0.0
        self.last_ts = now
        if raw:
            self.misses = 0
            self.miss_since = 0.0
            if self.present:
                return None
            self.hits += 1
            if self.hits >= RISE_FRAMES:
                self.present = True
                self.hits = 0
                return "rise"
            return None
        self.hits = 0
        if not self.present:
            return None
        if not self.miss_since:
            self.miss_since = now
        self.misses += 1
        if self.misses >= FALL_MISSES and now - self.miss_since >= FALL_MIN_S:
            self.present = False
            self.misses = 0
            self.miss_since = 0.0
            return "fall"
        return None


_star = Edge()        # either star buff: the log lines, the metric and the zodiac box
_wanted = Edge()      # the star buffs the strategy goes for: what queues the workflows
_recharge = Edge()
_exp = Edge()
_starburst = Edge()
_zone = {"rise_ts": 0.0, "box_seen": False, "box_ts": 0.0, "mismatch": False, "box": None, "exp_rise_ts": 0.0,
         "ended": False}
_tpl_state = {"ts": 0.0, "exists": False}
_cap = {"sig": None, "pending": None, "last_eval": 0.0, "last_saved": 0.0, "saved": 0}


def reset() -> None:
    """Forget every edge (tests, restarts)."""
    _star.reset()
    _wanted.reset()
    _recharge.reset()
    _exp.reset()
    _starburst.reset()
    state.starburst_buff_on = False
    _zone.update(rise_ts=0.0, box_seen=False, box_ts=0.0, mismatch=False, box=None, exp_rise_ts=0.0, ended=False)
    _tpl_state.update(ts=0.0, exists=False)
    _cap.update(sig=None, pending=None, last_eval=0.0, last_saved=0.0, saved=0)


def _log(text: str, level: str = "TXT") -> None:
    bot_log(f"[BUFFZONE] {text}", level)


def _publish(**extra) -> None:
    info = dict(getattr(state, "buff_zone", None) or {})
    info.update(star_buff=_star.present, recharge=_recharge.present, exp_buff=_exp.present, starburst=_starburst.present, box=_zone["box"],
                mismatch=_zone["mismatch"], mode=mode())
    info.update(extra)
    state.buff_zone = info


def _gray(img, gray):
    if gray is not None:
        return gray
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None


def recharge_template_exists(now: float = None) -> bool:
    """True when the Bomb Recharge icon template is on disk (re-checked once a minute)."""
    now = time.time() if now is None else now
    if now - _tpl_state["ts"] > 60.0 or not _tpl_state["ts"]:
        _tpl_state["ts"] = now
        _tpl_state["exists"] = os.path.exists(os.path.join(IMG_DIR, RECHARGE_TPL))
    return bool(_tpl_state["exists"])


def recharge_visible(gray) -> bool:
    return bool(find_template(gray, RECHARGE_TPL, roi=RECHARGE_ROI, threshold=RECHARGE_THR)["found"])


# ---------- star buff ----------

def star_buff_start_detect(frame):
    """Watcher detect: a hit on the rising edge of a star buff the strategy
    goes for, when the floor manager should move to a star floor (mode act, not
    parked for the buff already). The log, the metric and the zodiac box /
    mismatch bookkeeping follow either star buff."""
    img, now = frame.img, frame.ts
    m = mode()
    if m == "off":
        return None
    from features import floors
    from features import floor_buffs
    gray = _gray(img, frame.gray)
    if gray is None:
        return None
    shown, wanted = floor_buffs.star_buffs_on(gray), floor_buffs.wanted_buffs()
    covered = floor_buffs.column_covered(img)
    edge = _star.update(bool(shown), now, covered)
    change = _wanted.update(bool(shown & wanted), now, covered)
    hit = None
    if change == "rise" and m == "act" and not floor_buffs.buff_parked():
        hit = "star buff started"
    elif change == "fall":
        _zone["ended"] = m == "act"
        if not _wanted.gap_fall_s:
            floor_buffs.forget_star_buffs(wanted)      # see the end of either buff below
    box = None
    if _star.present or edge:
        box = bool(floors.on_star_floor(gray))
        _zone["box"] = box
    if edge == "rise":
        _zone.update(rise_ts=now, box_seen=box, box_ts=now if box else 0.0, mismatch=False)
        parked = bool(floor_buffs.buff_parked())
        _log(f"star buff started; zodiac box {'seen' if box else 'not seen'}; "
             f"{'already parked' if parked else 'not parked'}; {' and '.join(sorted(shown))}"
             + ("" if shown & wanted else " (not one this strategy follows stars for)")
             + (" (observe only)" if m == "observe" else ""))
        _publish(star_start_ts=now)
        return hit
    if edge == "fall":
        gap = _star.gap_fall_s
        lasted = now - _zone["rise_ts"] if _zone["rise_ts"] else 0.0
        if gap:
            # Do not record a duration here: rise_ts predates the gap, so
            # `lasted` would count the menu time as buff time. An inflated
            # number is worse than none -- buffzone_star_seconds is already
            # biased towards short buffs for exactly this reason.
            # `now - gap` is the last frame that still saw the icon, so the
            # difference from rise_ts is the running time actually observed;
            # `lasted` itself spans the gap and must not be reported here.
            seen = max(0.0, (now - gap) - _zone["rise_ts"]) if _zone["rise_ts"] else 0.0
            _log(f"star buff ended during a {gap:.0f}s gap in frames; "
                 f"duration unknown (seen running {seen:.0f}s before the gap)")
        elif _zone["rise_ts"]:
            _log(f"star buff ended after {lasted:.0f}s; zodiac box "
                 f"{'was seen' if _zone['box_seen'] else 'never seen'}")
        else:
            _log("star buff ended (it was already running when tracking started)")
        if not gap:
            # The buff has genuinely ended: this edge needed FALL_MISSES
            # frames without the icon spanning FALL_MIN_S, not one missed
            # look. `state.star_buff_seen_ts` keeps a BUFF_SEEN_S (10 s)
            # grace for exactly that missed look, so without clearing it here
            # `floor_buffs.star_buff_active()` stays true for another 10 s after
            # the end -- and everything that asks "is a star buff running"
            # (the park claim, the prestige hold, the floor waiter, the move
            # re-check) answers yes while it is not. `release_buff_park`
            # already clears it for the same reason, but only when the bot was
            # parked; the unparked path (2026-12-27 15:17:15, the buff ended
            # after 9 s and star_park still moved to floor 59 "was None") had
            # no one to clear it. A gap fall is deliberately excluded: there
            # the icon's absence is unobserved menu time, not an ended buff.
            floor_buffs.forget_star_buffs()
            try:
                from features import metrics
                metrics.record("buffzone_star_seconds", round(lasted, 1), log=False)
            except Exception:
                pass
        _zone.update(rise_ts=0.0, box_seen=False, box_ts=0.0, mismatch=False)
        _publish(star_end_ts=now)
        return hit
    if _star.present and _zone["rise_ts"]:
        if box and not _zone["box_seen"]:
            _zone["box_seen"] = True
            _zone["box_ts"] = now
            _log(f"zodiac box seen {now - _zone['rise_ts']:.0f}s after the star buff started (parked)")
            _publish()
        elif (not _zone["box_seen"] and not _zone["mismatch"]
              and now - _zone["rise_ts"] >= MISMATCH_S):
            _zone["mismatch"] = True
            _log(f"MISMATCH: star buff running {now - _zone['rise_ts']:.0f}s but no telescope+zodiac "
                 f"box (not parked on a star floor)")
            _publish()
    return hit


def star_buff_over_detect(frame):
    """Watcher detect: one hit when `star_buff_start_detect` (the row before
    this one) saw the star buff end, parked or not (mode act). A build target
    gives its floor to the buff and takes it back in its own pass, so the hit
    queues `target_upgrade` (owner 2026-12-27). `star_buff_end` only watches a
    park, and the floor manager it queues has no target floor to go to yet."""
    ended, _zone["ended"] = _zone["ended"], False
    return "star buff ended" if ended else None


# ---------- 3x Experience ----------

def exp_buff_detect(frame):
    """Watcher detect: keep the buff column state fresh (floor_buffs.note_buffs),
    which the prestige hold reads, and log the 3x Experience buff's start and
    its end with its length. It never hits: the rule that put the Exp Bomb on
    auto-fire for the buff (EXP_BUFF_AUTOFIRE) went with the old bomb table
    (PR 5 of docs/COMBO_ROWS_PLAN.md), so no floor manager run is queued."""
    img, now = frame.img, frame.ts
    m = mode()
    if m == "off":
        return None
    from features import floor_buffs
    gray = _gray(img, frame.gray)
    if gray is None:
        return None
    exp, _star_seen = floor_buffs.note_buffs(gray, now, img)
    edge = _exp.update(exp, now, floor_buffs.column_covered(img))
    if edge == "rise":
        _zone["exp_rise_ts"] = now
        _log("3x Experience buff started" + (" (observe only)" if m == "observe" else ""))
        _publish(exp_start_ts=now)
    if edge == "fall":
        gap = _exp.gap_fall_s
        start, _zone["exp_rise_ts"] = _zone["exp_rise_ts"], 0.0
        lasted = now - start if start else 0.0
        # Same as the star buff: a gap-inferred end has no usable duration,
        # because `start` predates the gap. The 1051s this logged on
        # 2026-12-27 was menu time, not buff time.
        _log(f"3x Experience buff ended during a {gap:.0f}s gap in frames; duration unknown"
             if gap else
             (f"3x Experience buff ended after {lasted:.0f}s" if start
              else "3x Experience buff ended (it was already running when tracking started)"))
        try:
            from features import metrics
            if not gap:
                metrics.record("buffzone_exp_seconds", round(lasted, 1), log=False)
        except Exception:
            pass
        _publish(exp_end_ts=now)
    return None


# ---------- Starburst drone fuel ----------

def skip_stars() -> bool:
    """True while the Starburst buff runs (it catches stars itself) and
    BUFF_ZONE_MODE is act: star detection and star taps are skipped."""
    return mode() == "act" and bool(getattr(state, "starburst_buff_on", False))


def starburst_detect(frame):
    """Watcher detect (never a hit): keep the debounced Starburst buff state
    (state.starburst_buff_on) and log its start and end."""
    img, now = frame.img, frame.ts
    m = mode()
    if m == "off":
        if getattr(state, "starburst_buff_on", False):
            state.starburst_buff_on = False
            _starburst.reset()
        return None
    from features import floor_buffs
    gray = _gray(img, frame.gray)
    if gray is None:
        return None
    was = bool(getattr(state, "starburst_buff_on", False))
    _starburst.update(bool(floor_buffs.starburst_buff(gray)), now, floor_buffs.column_covered(img))
    state.starburst_buff_on = _starburst.present
    # A change of the debounced state, also a buff already on at start
    # (the Edge baseline frame), which a rise edge alone would miss.
    if _starburst.present and not was:
        _log("Starburst buff on: star detection and taps skipped" if m == "act"
             else "Starburst buff on (observe only, star logic still runs)")
        _publish(starburst_start_ts=now)
    elif was and not _starburst.present:
        _log("Starburst buff gone: star detection and taps back on")
        _publish(starburst_end_ts=now)
    return None


# ---------- Bomb Recharge ----------

def recharge_detect(frame):
    """Watcher detect: a hit on the rising edge of a Bomb Recharge buff
    (inert while the template is missing).

    The Chaos Totem has one switch (docs/SIMPLIFY_PLAN.md S3c): the workflow
    `buff_totem`, which triggers on this hit. BUFF_ZONE_MODE does not gate it
    any more: before, the totem needed that setting on `act` as well as the
    workflow switched on. A hit with the workflow off queues nothing."""
    img, now = frame.img, frame.ts
    if not recharge_template_exists(now):
        return None
    gray = _gray(img, frame.gray)
    if gray is None:
        return None
    from features import floor_buffs
    edge = _recharge.update(recharge_visible(gray), now, floor_buffs.column_covered(img))
    if edge == "rise":
        _log("Bomb Recharge buff appeared")
        _publish(recharge_ts=now)
        return "bomb recharge buff"
    if edge == "fall":
        _log("Bomb Recharge buff gone")
        _publish()
    return None


# ---------- observe capture (fixtures for the recharge template) ----------

def _signature(img):
    """Which 12 px bands of the left column have a dark chip row (the margin
    left of the icons is chip background). Timer digits are further right."""
    x1, x2 = SIG_X
    strip = img[COLUMN_ROI[1]:COLUMN_ROI[3], x1:x2]
    if strip.size == 0:
        return None
    dark = (strip.astype(np.int32).sum(axis=2) < 120).mean(axis=1)
    n = len(dark) // SIG_BAND
    bands = dark[:n * SIG_BAND].reshape(n, SIG_BAND).mean(axis=1) >= 0.7
    return tuple(bool(b) for b in bands)


def _capture_dir():
    return os.path.join(str(s.TEMP_DIR), CAPTURE_DIR)


def _dir_state(path):
    try:
        files = [os.path.join(path, f) for f in os.listdir(path)]
    except OSError:
        return 0, 0
    return len(files), sum(os.path.getsize(f) for f in files if os.path.isfile(f))


def capture_detect(frame):
    """Watcher detect (never a hit): while observing, or while the recharge or
    the 3x Super Star template is missing (a new row, such as the super star
    icon, changes the row signature), save the left column crop and the full frame to
    temp/buffzone/ when the set of buff rows changes (rate limited, capped)."""
    img, now = frame.img, frame.ts
    m = mode()
    if m == "off" or img is None:
        return None
    if m == "act":
        from features import floor_buffs
        if recharge_template_exists(now) and floor_buffs.super_star_template_exists(now):
            return None
    if now - _cap["last_eval"] < 1.0:
        return None
    _cap["last_eval"] = now
    sig = _signature(img)
    if sig is None:
        return None
    if _cap["sig"] is None:
        _cap["sig"] = sig
        return None
    if sig == _cap["sig"]:
        _cap["pending"] = None
        return None
    if _cap["pending"] != sig:          # must hold for two looks (a banner flickers)
        _cap["pending"] = sig
        return None
    _cap["sig"], _cap["pending"] = sig, None
    if now - _cap["last_saved"] < CAPTURE_MIN_GAP_S or _cap["saved"] >= CAPTURE_MAX_FILES:
        return None
    path = _capture_dir()
    try:
        os.makedirs(path, exist_ok=True)
        count, size = _dir_state(path)
        if count >= CAPTURE_MAX_FILES * 2 or size >= CAPTURE_MAX_BYTES:
            return None
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
        x1, y1, x2, y2 = COLUMN_ROI
        cv2.imwrite(os.path.join(path, f"column_{stamp}.png"), img[y1:y2, x1:x2])
        cv2.imwrite(os.path.join(path, f"full_{stamp}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        _cap["last_saved"] = now
        _cap["saved"] += 1
        _log(f"buff rows changed -> saved temp/{CAPTURE_DIR}/*_{stamp}.*", "FULL")
    except OSError as exc:
        _log(f"capture failed: {exc}", "FULL")
    return None


PANEL_TEMPLATE = "hud/stats_panel_closed_tpl"
PANEL_TPL_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "images", "workflows", PANEL_TEMPLATE + ".png")
PANEL_ROI = (0, 380, 160, 800)          # x1, y1, x2, y2 on 900 x 1600
PANEL_THRESHOLD = 0.85
_panel_tpl = []


def panel_closed_score(img):
    """(best score, (x, y) top-left) of the collapsed panel arrow in
    PANEL_ROI; (0.0, None) when the frame or the template is unusable."""
    if img is None or getattr(img, "ndim", 0) != 3:
        return 0.0, None
    if not _panel_tpl:
        _panel_tpl.append(cv2.imread(PANEL_TPL_PATH))
    tpl = _panel_tpl[0]
    x1, y1, x2, y2 = PANEL_ROI
    h, w = img.shape[:2]
    if tpl is None or h < y2 or w < x2:
        return 0.0, None
    _min, best, _minloc, loc = cv2.minMaxLoc(cv2.matchTemplate(img[y1:y2, x1:x2], tpl, cv2.TM_CCOEFF_NORMED))
    return float(best), (x1 + loc[0], y1 + loc[1])


def panel_closed_detect(frame):
    """Watcher detector: a hint string when the stats panel is collapsed
    (BUFF_ZONE_MODE act only: off and observe never trigger the tap;
    CodeRabbit)."""
    if mode() != "act":
        return None
    score, at = panel_closed_score(frame.img)
    return f"stats panel collapsed (arrow {score:.2f} at {at})" if score >= PANEL_THRESHOLD else None
