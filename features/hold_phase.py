# features/hold_phase.py - auto-fire phase from the timer bar, hand-press timing
"""Where is the auto-fire cycle, and when must a hand press go out so the
hand bomb lands a set time after the auto bomb? Pure functions and one small
state object (no capture, no taps), used by the inverted hold's "phase"
timing (features/transmute_hold.py, TRANSMUTE_HOLD_HAND_TIMING phase;
docs/archive/INVERTED_HOLD.md section 12).

Owner 2026-12-12: timing a hand bomb against the auto-fire bomb by reacting
to a detected mark is too slow; tapping at the auto period worked by hand.
The auto-fire button carries a timer bar, so one frame tells where the auto
cycle is, and a seen clear calibrates the next press.

Game facts (screen recordings 2026-12-12, floor 2, ~/obelisk-video/2026-12-12
on triton, v1 Plenty on auto 86 ticks, v2 Transmuter on auto 48 ticks;
tools/phase_calibrate.py re-measures them):

  - The bar sits above the auto-fire Stop button: a white frame with a green
    fill on black, interior BAR_ROI (x 92-147, y 1042-1047, 56 px).
  - The fill grows linearly from the reset: phase since the landing =
    RAMP0 + RAMP * fill periods (0.019 s + 0.514 s x fill at a 0.582 s
    period; residual sd 0.010 s), full at 0.916 of the period, held full
    for the last ~0.053 s, then reset to empty.
  - The auto bomb lands on the reset frame: all 86 v1 clears (the set goes
    dark) and the v2 Transmuter hits (the marked rocks shake) fall on the
    frame where the bar drops to empty, within one frame (17-23 ms).
  - Period 0.582 s in the clips (v1 0.5813 mean, sd 0.018 tick to tick; v2
    0.579), 0.600 s in the live trials; over 45 s a fixed period drifts up
    to 0.07 s, so the phase is re-read from the bar on every frame rather
    than run from a clock. The period itself is 1250 ms / GAME_SPEED
    (owner 2026-12-16; default 2.08x = 600 ms); the
    period the frames imply is only logged. Assumed (not measured at
    another speed): the bar's shape scales with the period, so RAMP0 /
    RAMP / REFILL are kept in periods.
  - The field refills REFILL periods (0.450 s, sd 0.020) after a clear,
    0.133 s before the next auto landing.

Timing model: the auto landings are T_k = anchor + k x period. A hand press
issued at t lands at t + latency (latency: from the tap call to the landing,
on the same clock as the frame timestamps, so a constant screenshot age is
folded in; the setting TRANSMUTE_HOLD_PHASE_LATENCY_MS, not corrected live).
The target is the landing T_k + offset for the first T_k whose rock set is
there, i.e. after the refill of the last hand clear.
"""
from collections import deque

import cv2
import numpy as np

# The timer bar's interior on a 900x1600 frame and its white frame rows.
BAR_ROI = (92, 1042, 148, 1048)
BORDER_ROWS = (1040, 1048)
# Fill -> phase, in periods (measured at PERIOD_S): phase = RAMP0 + RAMP x fill.
PERIOD_S = 0.582
RAMP0 = 0.019 / PERIOD_S
RAMP = 0.514 / PERIOD_S
FULL_PHASE = RAMP0 + RAMP            # the bar is full from here to the reset
REFILL = 0.450 / PERIOD_S            # field refill after a clear, in periods


def refill_s(period):
    """Last rock death to the next set, for this auto-fire period, both in seconds: the
    line through the means of floors 39/41, 78-87 at two game speeds, and 90 (2026-12-29;
    docs/TRANSMUTE_STATS.md, "Period and refill"). About 1.02 s / speed - 18 ms."""
    return 0.819 * period - 0.0185


# The rock field (transmute_marks.ROI) and its dark share: cleared rocks go
# dark with the game's mining indication on. Stone zone, floor 2: a fresh set
# 0.02, a cleared set 0.14 (v1); a half-cleared field 0.08 (v2).
FIELD_ROI = (110, 180, 770, 1040)
DARK_V = 45
FRESH_MAX = 0.05
CLEARED_MIN = 0.10


def read_fill(img):
    """The timer bar's fill, 0.0-1.0, or None when the bar is not readable
    (no white frame, or the interior is not a green run on black: covered by
    an effect, the panel closed, auto-fire off). A full 900x1600 BGR frame."""
    if img is None or img.ndim != 3 or img.shape[:2] != (1600, 900):
        return None
    x1, y1, x2, y2 = BAR_ROI
    frame_rows = img[list(BORDER_ROWS), x1:x2].astype(int)
    if (frame_rows.min(axis=2) > 150).mean() < 0.8:
        return None
    bar = img[y1:y2, x1:x2].astype(int)
    b, g, r = bar[..., 0], bar[..., 1], bar[..., 2]
    green = (g > 90) & (g > r + 30) & (g > b + 10)
    black = bar.max(axis=2) < 50
    if (green | black).mean() < 0.85:
        return None
    cols = green.mean(axis=0) > 0.5
    n = len(cols) if cols.all() else int(np.argmin(cols))
    if n < len(cols) and cols[n:].mean() > 0.1:   # green after the run: not a bar
        return None
    return n / len(cols)


def phase_of(fill):
    """Periods since the last auto landing for a bar fill (None: None). A
    full bar is somewhere in the last ~9 % of the cycle: its midpoint."""
    if fill is None:
        return None
    if fill >= 1.0:
        return (FULL_PHASE + 1.0) / 2.0
    if fill <= 0.0:
        return RAMP0 / 2.0
    return RAMP0 + RAMP * fill


def field_state(img):
    """"cleared" | "fresh" | None (in between, or no frame) from the dark
    share of the rock field. Calibrated on the Stone zone only (as
    features/transmute_marks): the caller checks the floor."""
    if img is None or img.ndim != 3 or img.shape[:2] != (1600, 900):
        return None
    x1, y1, x2, y2 = FIELD_ROI
    v = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)[..., 2]
    dark = float((v < DARK_V).mean())
    return "cleared" if dark >= CLEARED_MIN else "fresh" if dark <= FRESH_MAX else None


PERIOD_FRAMES = 6          # frames best_period needs
PERIOD_SPAN_S = 2.0        # ... over at least this long
PERIOD_MISFIT = 0.10       # cycles of spread that call a period wrong
PERIOD_FIT = 0.05          # ... and right (live frames at the true period: 0.02-0.03)


def period_spread(seen, period):
    """How badly (time, phase) readings fit a period: the circular spread, in
    cycles, of the landing times they imply. It needs no cycle counting, which
    a wrong period would mislead."""
    angle = 2 * np.pi * np.array([t / period - ph for t, ph in seen])
    r = min(1.0, float(np.hypot(np.cos(angle).mean(), np.sin(angle).mean())))
    return float(np.sqrt(-2 * np.log(max(r, 1e-9))) / (2 * np.pi))


def best_period(seen, current, candidates):
    """`current`, or the candidate the bar readings clearly fit instead."""
    if len(seen) < PERIOD_FRAMES or seen[-1][0] - seen[0][0] < PERIOD_SPAN_S:
        return current
    if period_spread(seen, current) < PERIOD_MISFIT:
        return current
    spread, period = min((period_spread(seen, p), p) for p in candidates)
    return period if spread <= PERIOD_FIT else current


class PhaseClock:
    """The auto-fire cycle as read from the bar, with a fixed period and a
    fixed hand latency (owner 2026-12-13: both come from settings,
    GAME_SPEED and TRANSMUTE_HOLD_PHASE_LATENCY_MS; the
    caller sets `period` and `latency`, nothing here moves them).

    observe(ts, fill): a frame captured at ts (the worker's capture clock)
    with this bar fill. plan(now, offset_s, set_ready): when to tap.
    observe_clear(tap_ts, lo_ts, hi_ts): a press at tap_ts was seen landing
    between two frames; returns the bracket for the trace (logged only).

    Cycle counting: every frame gets a continuous cycle count c (cycle index
    + phase). The cycle index between two frames: under GAP_MAX periods
    apart by the fill alone (rose: same cycle, dropped: the next); up to
    GAP_ROUND_MAX periods (the phase worker gets about one frame per tick)
    by rounding the gap against the period, where a count more than
    UNWRAP_TOL off a whole number restarts the window; longer gaps restart
    it. Full-bar frames (+-0.045 cycles) carry the count but stay out of the
    anchor and the fit.

    The anchor (owner 2026-12-13): with the period fixed, every ramp frame
    gives the time of the landing at count 0 as ts_i - c_i x period; the
    anchor is the median of that over the last ANCHOR_N ramp frames within
    ANCHOR_S, so the capture jitter (sd ~26 ms live) averages out. With one
    usable frame (back on the mine, a restarted window) it is that frame's,
    as before. The window is short on purpose: the game's own tick jitter
    (sd 18 ms per tick) walks the true phase, so old frames would pull the
    anchor behind it.

    The period the frames imply (the least-squares slope of capture time
    over c across WINDOW_S) is computed for the trace only (`fit_period`,
    `fit_rms`); it no longer drives the plan."""

    WINDOW_S = 6.0
    WINDOW_MAX = 64            # frames kept at most (bounded memory)
    GAP_MAX = 0.5              # periods between two frames counted by the fill alone (rose / dropped). A frame
                               # about one true period on shows nearly the same fill, which reads as "rose" (live
                               # trial sim 2026-12-12), so longer gaps are counted by rounding instead
    GAP_ROUND_MAX = 2.5        # ... up to this, counted by rounding against the period
    UNWRAP_TOL = 0.4           # cycles: a rounding further off restarts the window
    MIN_FRAMES = 6             # ramp frames needed for the logged period fit
    MIN_CYCLES = 3.0           # ... spanning at least this many cycles
    ANCHOR_N = 5               # ramp frames in the anchor's median at most
    ANCHOR_S = 2.5             # ... no older than this before the newest frame

    def __init__(self, period_s=PERIOD_S, latency_s=0.3):
        self.period = float(period_s)
        self.latency = float(latency_s)
        self.anchor = None         # time of an auto landing
        self.anchor_full = False   # the anchor came from a full bar alone (+-0.03 s)
        self.anchor_n = 0          # frames in the anchor's median (1: single-frame sync)
        self.anchor_spread = None  # sd of the anchor estimates in the median (s; trace)
        self.observed = 0
        self.clears = 0            # seen clears (bracket observations, logged)
        self.track = deque(maxlen=self.WINDOW_MAX)   # (ts, cycle count, phase, ramp frame)
        self.fit_period = None     # the period the frames in the window imply (s; trace only)
        self.fit_rms = None        # rms residual of that fit (s)
        self.seen = deque(maxlen=12)   # (ts, phase) of ramp frames, for best_period

    def _count(self, ts, ph, full):
        """Append this frame with its continuous cycle count (unwrap)."""
        c = ph
        if self.track:
            t0, c0, p0, _ramp = self.track[-1]
            dt = ts - t0
            if 0.0 < dt <= self.GAP_MAX * self.period:
                c = c0 + (0 if ph >= p0 else 1) + (ph - p0)
            elif 0.0 < dt <= self.GAP_ROUND_MAX * self.period:
                # one frame per tick (the phase worker, live trial 2026-12-12):
                # count the cycles against the period; an inconsistent count
                # (a glitch, or the game speed off the setting by more than the
                # count can absorb) restarts the window instead
                k = dt / self.period - (ph - p0)
                if abs(k - round(k)) <= self.UNWRAP_TOL:
                    c = c0 + round(k) + (ph - p0)
                else:
                    self.track.clear()
            else:
                self.track.clear()
        self.track.append((ts, c, ph, not full))
        while ts - self.track[0][0] > self.WINDOW_S:
            self.track.popleft()

    def _fit_period(self):
        """The logged period: least-squares slope of time over count (None
        while the window holds too few ramp frames)."""
        used = [x for x in self.track if x[3]]
        cs = np.array([x[1] for x in used])
        if len(used) < self.MIN_FRAMES or cs.max() - cs.min() < self.MIN_CYCLES:
            self.fit_period = self.fit_rms = None
            return
        tt = np.array([x[0] for x in used])
        slope, icpt = np.polyfit(cs, tt, 1)
        self.fit_period = float(slope)
        self.fit_rms = float(np.sqrt(np.mean((tt - (slope * cs + icpt)) ** 2)))

    def _fit_anchor(self, ts, ph, full):
        """The anchor from the recent ramp frames (median of ts_i - c_i x
        period), or from this frame alone when it is the only usable one."""
        newest = self.track[-1][0]
        recent = [x for x in self.track if x[3] and newest - x[0] <= self.ANCHOR_S][-self.ANCHOR_N:]
        if len(recent) >= 2:
            est = np.array([t - c * self.period for t, c, _p, _r in recent])
            self.anchor = float(np.median(est))
            self.anchor_full = False
            self.anchor_n = len(recent)
            self.anchor_spread = float(est.std())
            return
        if len(recent) == 1 and full:
            # a full bar now, one ramp frame before it: the ramp frame places
            # the cycle better than the full bar's +-0.03 s
            t, c, _p, _r = recent[0]
            self.anchor = t - c * self.period
            self.anchor_full = False
        else:
            self.anchor = ts - ph * self.period
            self.anchor_full = full
        self.anchor_n = 1
        self.anchor_spread = None

    def set_period(self, period_s):
        """Use this period from now on (the live setting). The window's
        cycle counts stay valid (they are counts, not times); the anchor is
        refitted at once, or the landings would stretch from a stale anchor
        until the next frame."""
        period_s = float(period_s)
        if period_s == self.period:
            return
        self.period = period_s
        if self.track:
            ts, c, ph, ramp = self.track[-1]
            self._fit_anchor(ts, ph, not ramp)

    def observe(self, ts, fill):
        """Count this frame into the window and re-anchor from the recent
        frames; the logged period fit is refreshed alongside."""
        ph = phase_of(fill)
        if ph is None:
            return False
        full = fill >= 1.0
        if self.seen and ts - self.seen[-1][0] > self.WINDOW_S:
            self.seen.clear()
        if 0.0 < fill < 1.0:
            self.seen.append((ts, ph))
        self._count(ts, ph, full)
        self._fit_period()
        self._fit_anchor(ts, ph, full)
        self.observed += 1
        return True

    def next_landing(self, after):
        """The first auto landing at or after `after` (None before any frame)."""
        if self.anchor is None:
            return None
        k = -(-(after - self.anchor) // self.period)     # ceil
        return self.anchor + k * self.period

    def plan(self, now, offset_s, set_ready=None, lead_s=0.0):
        """(tap_at, landing): tap at tap_at so the hand bomb lands at
        landing + offset_s, for the first auto landing that leaves the tap
        at least lead_s from now and comes no earlier than set_ready (the
        refill after the last hand clear: the auto bomb must find the set
        there, or the hand bomb would clear an unmarked set). None before
        any frame."""
        if self.anchor is None:
            return None
        earliest = now + lead_s + self.latency - offset_s
        if set_ready is not None:
            earliest = max(earliest, set_ready)
        landing = self.next_landing(earliest)
        return landing + offset_s - self.latency, landing

    def refill_at(self, clear_ts):
        """When the field is back after a clear at clear_ts."""
        return clear_ts + REFILL * self.period

    def observe_clear(self, tap_ts, lo_ts, hi_ts):
        """A press made at tap_ts cleared the set after lo_ts (a frame not
        cleared, or the tap itself) and by hi_ts (the first cleared frame).
        Owner 2026-12-13: logged only, the latency stays the setting (the
        live correction it had drifted with lopsided brackets; it comes back
        only if the logged brackets show drift). Returns the bracket
        (lo, hi) in seconds after the tap, None when it is reversed."""
        lo, hi = max(0.0, lo_ts - tap_ts), hi_ts - tap_ts
        if hi < lo:
            return None
        self.clears += 1
        return lo, hi
