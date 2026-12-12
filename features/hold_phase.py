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
    PhaseClock measures the period from the bar's slope and from landings
    whole ticks apart. Assumed (not measured at another speed): the bar's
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

    PERIOD_GAIN = 0.1          # EWMA weight of one whole-tick period measurement
    PERIOD_TOL = 0.15          # a whole-tick measurement further off than this share is ignored
    PERIOD_MAX_TICKS = 20      # longer gaps re-anchor without a period update
    # Game speed (CodeRabbit F2, PR #12): the bar's own slope between two
    # frames of one cycle measures the period directly, at any speed. One
    # slope reading is coarse (the fill has 56 steps: ~5-10 % per reading),
    # so it only re-seeds the period when SPEED_READINGS readings in a row
    # agree on a change beyond SPEED_CHANGE; the whole-tick refinement then
    # fine-tunes. Tuned on the v1 / v2 clips (no speed change): 0 false
    # re-seeds in 200 simulated runs at 0.1-0.3 s capture cadence.
    SLOPE_MIN_DFILL = 0.30     # fill gain needed for a slope reading
    SPEED_READINGS = 3
    SLOPE_MAX_DT = 0.45        # ... within this share of the current period (same cycle even at 2x faster)
    SPEED_CHANGE = 0.20        # relative change two slope readings must both show
    SPEED_RANGE = (0.5, 2.0)   # one re-seed moves the period at most this much
    LATENCY_GAIN = 0.5         # share of the distance into the bracket per seen clear
    LATENCY_BOUNDS = (0.0, 2.0)

    def __init__(self, period_s=PERIOD_S, latency_s=0.3):
        self.period = float(period_s)
        self.latency = float(latency_s)
        self.anchor = None         # time of an auto landing
        self.anchor_full = False   # the anchor came from a full bar (+-0.03 s)
        self.observed = 0
        self.clears = 0            # seen clears used for the latency
        self.last = None           # (ts, fill) of the last readable frame
        self.slope_pending = []    # slope periods in a row that disagree with self.period
        self.speed_changes = 0

    def slope_period(self, ts, fill):
        """The period from the bar's slope between the last frame and this
        one, or None: both on the ramp (0 < fill < 1), the fill grown by at
        least SLOPE_MIN_DFILL within SLOPE_MAX_DT periods (a fill that grew
        within less than one true period is the same cycle; SLOPE_MAX_DT
        keeps that true for a game up to 2x faster than the estimate)."""
        if self.last is None:
            return None
        t0, f0 = self.last
        dt, df = ts - t0, fill - f0
        if not (0.0 < f0 < 1.0 and 0.0 < fill < 1.0) or df < self.SLOPE_MIN_DFILL:
            return None
        if not 0.0 < dt <= self.SLOPE_MAX_DT * self.period:
            return None
        return dt / (df * RAMP)

    def _speed(self, ts, fill):
        """Re-seed the period on a game-speed change (faster or slower):
        SPEED_READINGS slope readings in a row, each off by more than
        SPEED_CHANGE in the same direction, set it to their median."""
        p = self.slope_period(ts, fill)
        if p is None:
            return
        lo, hi = self.SPEED_RANGE
        p = min(max(p, lo * self.period), hi * self.period)
        if abs(p - self.period) <= self.SPEED_CHANGE * self.period:
            self.slope_pending = []
            return
        if self.slope_pending and (self.slope_pending[-1] > self.period) != (p > self.period):
            self.slope_pending = []
        self.slope_pending.append(p)
        if len(self.slope_pending) >= self.SPEED_READINGS:
            self.period = float(np.median(self.slope_pending))
            self.slope_pending = []
            self.anchor = None             # the old anchor was placed with the old period
            self.speed_changes += 1

    def observe(self, ts, fill):
        """Re-anchor on this frame's landing estimate; a later landing a
        whole number of periods on refines the period; a changed bar slope
        re-seeds it (game speed)."""
        ph = phase_of(fill)
        if ph is None:
            return False
        self._speed(ts, fill)
        self.last = (ts, fill)
        landing = ts - ph * self.period
        full = fill >= 1.0
        if self.anchor is not None and not full and not self.anchor_full:
            ticks = round((landing - self.anchor) / self.period)
            if 1 <= ticks <= self.PERIOD_MAX_TICKS:
                measured = (landing - self.anchor) / ticks
                if abs(measured - self.period) <= self.PERIOD_TOL * self.period:
                    self.period += self.PERIOD_GAIN * (measured - self.period)
        self.anchor = landing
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
        if self.latency < lo:       # aim a quarter into the bracket, so it gets inside
            self.latency += self.LATENCY_GAIN * (lo + 0.25 * (hi - lo) - self.latency)
        elif self.latency > hi:
            self.latency += self.LATENCY_GAIN * (hi - 0.25 * (hi - lo) - self.latency)
        else:                       # inside: a small pull to the middle
            self.latency += 0.1 * ((lo + hi) / 2 - self.latency)
        self.latency = min(max(self.latency, self.LATENCY_BOUNDS[0]), self.LATENCY_BOUNDS[1])
        self.clears += 1
        return self.latency
