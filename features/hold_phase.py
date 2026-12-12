# features/hold_phase.py - auto-fire phase from the timer bar, hand-press timing
"""Where is the auto-fire cycle, and when must a hand press go out so the
hand bomb lands a set time after the auto bomb? Pure functions and one small
state object (no capture, no taps), used by the inverted hold's "phase"
timing (features/transmute_hold.py, TRANSMUTE_HOLD_HAND_TIMING phase;
docs/INVERTED_HOLD.md section 12).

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
  - Period 0.582 s (v1 0.5813 mean, sd 0.018 tick to tick; v2 0.579);
    over 45 s a fixed period drifts up to 0.07 s, so the phase is re-read
    from the bar on every frame rather than run from a clock. PERIOD_S is
    only the starting value: the game speed can change (speed items), so
    PhaseClock fits the period over a sliding window of frames. Assumed (not measured at another speed): the bar's
    shape scales with the period, so RAMP0 / RAMP / REFILL are kept in
    periods.
  - The field refills REFILL periods (0.450 s, sd 0.020) after a clear,
    0.133 s before the next auto landing.

Timing model: the auto landings are T_k = anchor + k x period. A hand press
issued at t lands at t + latency (latency: from the tap call to the landing,
on the same clock as the frame timestamps, so a constant screenshot age
cancels out once the latency is calibrated from seen clears). The target is
the landing T_k + offset for the first T_k whose rock set is there, i.e.
after the refill of the last hand clear.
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


class PhaseClock:
    """The auto-fire cycle as last read from the bar, the period and the
    hand latency, with the resync from seen clears.

    observe(ts, fill): a frame captured at ts (the worker's capture clock)
    with this bar fill. plan(now, offset_s, set_ready): when to tap.
    observe_clear(tap_ts, lo_ts, hi_ts): a press at tap_ts was seen landing
    between two frames (not cleared at lo_ts, cleared at hi_ts): the latency
    moves into that bracket."""

    # The period (CodeRabbit F2 and review PR #12, game speed): a least-squares
    # fit over a sliding window. Every frame gets a continuous cycle count c
    # (cycle index + phase); the period is the slope of capture time over c
    # across the last WINDOW_S seconds. The cycle index between two frames:
    # under GAP_MAX periods apart by the fill alone (rose: same cycle,
    # dropped: the next), so no wrong estimate can lock itself in; up to
    # GAP_ROUND_MAX periods (the phase worker captures about once per tick)
    # by rounding the gap against the estimate, where a count more than
    # UNWRAP_TOL off a whole number restarts the window; longer gaps restart
    # it. Full-bar frames (+-0.045 cycles) carry the count but stay out of
    # the fit; a fit whose residual exceeds RESID_MAX (a glitch in the
    # window) is not used. The long baseline averages capture jitter and has
    # no threshold, so any speed change is followed once it fills the window
    # (~6 s). Simulated (tests and docs/INVERTED_HOLD.md 12): steady bar with
    # +-60 ms capture jitter within 1.8 %; changes to 0.68 / 0.70 / 0.40 /
    # 0.80 / 0.291 s within 0.4 %. Limit: a period shorter than the capture
    # interval aliases (as for any sampler).
    WINDOW_S = 6.0
    WINDOW_MAX = 64            # frames kept at most (bounded memory)
    GAP_MAX = 0.5              # periods between two frames counted by the fill alone (rose / dropped; valid
                               # while the game is less than 2x faster than the estimate). A frame about one
                               # true period on shows nearly the same fill, which reads as "rose" (live trial
                               # sim 2026-12-12), so longer gaps are counted by rounding instead
    GAP_ROUND_MAX = 2.5        # ... up to this, counted by rounding against the estimate
    UNWRAP_TOL = 0.4           # cycles: a rounding further off restarts the window (one frame per tick: speed changes up to ~+-30 % count right)
    MIN_FRAMES = 6             # ramp frames needed for a fit (one per tick: ~10 in the window)
    MIN_CYCLES = 3.0           # ... spanning at least this many cycles
    RESID_MAX = 0.05           # s, rms residual above which a fit is not used
    PERIOD_RANGE = (0.25, 4.0)  # x PERIOD_S: a fit outside is not used
    LATENCY_GAIN = 0.5         # share of the distance into the bracket per seen clear
    EDGE_S = 0.005             # ... toward this far inside the violated edge
    LATENCY_BOUNDS = (0.0, 2.0)

    def __init__(self, period_s=PERIOD_S, latency_s=0.3):
        self.period = float(period_s)
        self.latency = float(latency_s)
        self.anchor = None         # time of an auto landing
        self.anchor_full = False   # the anchor came from a full bar (+-0.03 s)
        self.observed = 0
        self.clears = 0            # seen clears used for the latency
        self.track = deque(maxlen=self.WINDOW_MAX)   # (ts, cycle count, phase, in the fit)
        self.fit_rms = None        # rms residual of the last fit (s)

    def _fit_period(self, ts, ph, full):
        c = ph
        if self.track:
            t0, c0, p0, _used = self.track[-1]
            dt = ts - t0
            if 0.0 < dt <= self.GAP_MAX * self.period:
                c = c0 + (0 if ph >= p0 else 1) + (ph - p0)
            elif 0.0 < dt <= self.GAP_ROUND_MAX * self.period:
                # one frame per tick (the phase worker, live trial 2026-12-12):
                # count the cycles against the estimate; an inconsistent
                # count (a glitch, or the speed changed by more than the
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
        used = [x for x in self.track if x[3]]
        if len(used) < self.MIN_FRAMES:
            return
        cs = np.array([x[1] for x in used])
        tt = np.array([x[0] for x in used])
        if cs.max() - cs.min() < self.MIN_CYCLES:
            return
        slope, icpt = np.polyfit(cs, tt, 1)
        self.fit_rms = float(np.sqrt(np.mean((tt - (slope * cs + icpt)) ** 2)))
        lo, hi = self.PERIOD_RANGE
        if self.fit_rms <= self.RESID_MAX and lo * PERIOD_S <= slope <= hi * PERIOD_S:
            self.period = float(slope)

    def observe(self, ts, fill):
        """Re-anchor on this frame's landing estimate; the sliding-window fit
        keeps the period (and so the game speed) current."""
        ph = phase_of(fill)
        if ph is None:
            return False
        full = fill >= 1.0
        self._fit_period(ts, ph, full)
        self.anchor = ts - ph * self.period
        self.anchor_full = full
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
        Moves the latency into [lo - tap, hi - tap]; returns the new value."""
        lo, hi = max(0.0, lo_ts - tap_ts), hi_ts - tap_ts
        if hi < lo:
            return self.latency
        # toward just inside the violated edge: aiming further in (it was a
        # quarter of the bracket) overshot the truth when it sat near that
        # edge, and nothing pulled it back (clock-driven simulation
        # 2026-12-13: 275 ms against 257)
        if self.latency < lo:
            self.latency += self.LATENCY_GAIN * (min(lo + self.EDGE_S, hi) - self.latency)
        elif self.latency > hi:
            self.latency += self.LATENCY_GAIN * (max(hi - self.EDGE_S, lo) - self.latency)
        # inside the bracket: no move. (The pull to the middle it had was
        # biased: the brackets are wide - a capture each side - and lopsided,
        # and in the live trial 2026-12-12 it settled at 280 ms against
        # 226 ms measured in the video.)
        self.latency = min(max(self.latency, self.LATENCY_BOUNDS[0]), self.LATENCY_BOUNDS[1])
        self.clears += 1
        return self.latency
