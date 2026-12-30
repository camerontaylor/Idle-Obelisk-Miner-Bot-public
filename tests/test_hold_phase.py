"""features/hold_phase.py: the auto-fire timer bar reader, the phase model
and the resync (docs/archive/INVERTED_HOLD.md 12). Fixtures: tests/data/hold_phase,
cropped from the 2026-12-12 floor 2 recordings (manifest.json names the clip,
frame and the fill read there)."""
import json
import unittest
from pathlib import Path

import cv2
import numpy as np

from features import hold_phase as hp

DATA = Path(__file__).parent / "data" / "hold_phase"
MANIFEST = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
BAR_AT = (80, 1030)                     # the bar fixtures are frame[1030:1060, 80:160]


def bar_frame(name):
    img = np.zeros((1600, 900, 3), np.uint8)
    crop = cv2.imread(str(DATA / name))
    x, y = BAR_AT
    img[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
    return img


def synth_bar(fill, base="bar_v1_f304.png"):
    """A frame whose bar shows `fill` (a real bar fixture, interior repainted
    green / black column by column)."""
    img = bar_frame(base)
    x1, y1, x2, y2 = hp.BAR_ROI
    n = int(round(fill * (x2 - x1)))
    green = img[y1:y2, x1:x1 + 1].copy()          # the fixture's first column is green (fill 0.5)
    img[y1:y2, x1:x2] = 0
    img[y1:y2, x1:x1 + n] = green
    return img


def true_fill(t, t0=0.0, period=hp.PERIOD_S):
    """The bar a game with auto landings at t0 + k x period shows at t."""
    ph = (t - t0) % period / period
    return 1.0 if ph >= hp.FULL_PHASE else max(0.0, (ph - hp.RAMP0) / hp.RAMP)


def field_frame(name, img=None):
    """The quarter-scale field fixture back at full size in FIELD_ROI."""
    img = np.zeros((1600, 900, 3), np.uint8) if img is None else img
    x1, y1, x2, y2 = hp.FIELD_ROI
    img[y1:y2, x1:x2] = cv2.resize(cv2.imread(str(DATA / name)), (x2 - x1, y2 - y1),
                                   interpolation=cv2.INTER_NEAREST)
    return img


class BarReaderTest(unittest.TestCase):
    def test_fixtures_read_their_recorded_fill(self):
        bars = {k: v for k, v in MANIFEST.items() if k.startswith("bar_")}
        self.assertGreaterEqual(len(bars), 6)
        for name, meta in bars.items():
            self.assertAlmostEqual(hp.read_fill(bar_frame(name)), meta["fill"], delta=1 / 56, msg=name)

    def test_empty_full_and_half(self):
        self.assertEqual(hp.read_fill(bar_frame("bar_v1_f288.png")), 0.0)      # the reset frame
        self.assertEqual(hp.read_fill(bar_frame("bar_v1_f287.png")), 1.0)      # held full before it
        self.assertAlmostEqual(hp.read_fill(bar_frame("bar_v1_f304.png")), 0.5, delta=1 / 56)

    def test_transmuter_slot_bar_reads_the_same(self):
        self.assertAlmostEqual(hp.read_fill(bar_frame("bar_v2_f3.png")), 0.32, delta=1 / 56)

    def test_star_shower_frame_still_reads(self):
        self.assertAlmostEqual(hp.read_fill(bar_frame("bar_v1_f383.png")), 0.857, delta=1 / 56)

    def test_unreadable_bars_are_none(self):
        self.assertIsNone(hp.read_fill(None))
        self.assertIsNone(hp.read_fill(np.zeros((1600, 900, 3), np.uint8)))      # no white frame
        self.assertIsNone(hp.read_fill(np.zeros((800, 450, 3), np.uint8)))       # other resolution
        covered = bar_frame("bar_v1_f304.png")
        x1, y1, x2, y2 = hp.BAR_ROI
        covered[y1:y2, x1 + 30:x2] = (200, 60, 200)                              # an effect over the bar
        self.assertIsNone(hp.read_fill(covered))
        stray = bar_frame("bar_v1_f304.png")
        stray[y1:y2, x2 - 10:x2] = (80, 160, 60)                                 # green after the run
        self.assertIsNone(hp.read_fill(stray))


class SynthBarTest(unittest.TestCase):
    def test_synthetic_bars_read_back(self):
        for fill in (0.0, 0.25, 0.5, 0.9, 1.0):
            self.assertAlmostEqual(hp.read_fill(synth_bar(fill)), fill, delta=1 / 56)


class FieldStateTest(unittest.TestCase):
    def test_fixtures(self):
        self.assertEqual(hp.field_state(field_frame("field_cleared_v1_f300.png")), "cleared")
        self.assertEqual(hp.field_state(field_frame("field_fresh_v1_f321.png")), "fresh")
        self.assertIsNone(hp.field_state(None))
        self.assertIsNone(hp.field_state(np.zeros((10, 10, 3), np.uint8)))


class PhaseMathTest(unittest.TestCase):
    def test_phase_of_fill(self):
        self.assertAlmostEqual(hp.phase_of(0.5) * hp.PERIOD_S, 0.019 + 0.257, places=3)
        self.assertLess(hp.phase_of(0.0), hp.RAMP0)
        self.assertGreater(hp.phase_of(1.0), hp.FULL_PHASE)
        self.assertLess(hp.phase_of(1.0), 1.0)
        self.assertIsNone(hp.phase_of(None))

    def test_landing_from_one_frame(self):
        clk = hp.PhaseClock()
        self.assertIsNone(clk.next_landing(0.0))
        self.assertIsNone(clk.plan(0.0, 0.06))
        clk.observe(100.0, 0.5)
        last = 100.0 - hp.phase_of(0.5) * hp.PERIOD_S
        self.assertAlmostEqual(clk.next_landing(100.0), last + hp.PERIOD_S, places=6)

    def test_plan_lands_offset_after_the_auto_landing(self):
        clk = hp.PhaseClock(latency_s=0.3)
        clk.observe(100.0, 0.5)                           # next landing at ~100.306
        tap_at, landing = clk.plan(100.0, 0.06)
        self.assertAlmostEqual(landing, 100.0 + hp.PERIOD_S * (1 - hp.phase_of(0.5)), places=6)
        self.assertAlmostEqual(tap_at + clk.latency, landing + 0.06, places=6)
        self.assertGreaterEqual(tap_at, 100.0)

    def test_plan_skips_a_landing_the_tap_cannot_reach(self):
        clk = hp.PhaseClock(latency_s=0.5)
        clk.observe(100.0, 0.5)                           # next landing in 0.306 s < latency
        tap_at, landing = clk.plan(100.0, 0.06)
        self.assertGreater(landing, 100.0 + hp.PERIOD_S)  # the one after
        self.assertGreaterEqual(tap_at, 100.0)

    def test_plan_waits_for_the_set_to_be_back(self):
        """The auto bomb must find the refilled set, or the hand bomb clears
        an unmarked one: a landing before set_ready is skipped."""
        clk = hp.PhaseClock(latency_s=0.3)
        clk.observe(100.0, 0.5)
        _tap, first = clk.plan(100.0, 0.06)
        _tap, landing = clk.plan(100.0, 0.06, set_ready=first + 0.01)
        self.assertAlmostEqual(landing, first + clk.period, places=6)
        _tap, landing = clk.plan(100.0, 0.06, set_ready=first - 0.01)
        self.assertAlmostEqual(landing, first, places=6)

    def test_one_press_per_tick_fits_the_measured_refill(self):
        """Floor 2: with the hand bomb 60 ms after the Transmuter, its clear
        refills before the next auto landing (refill 0.450 s, period 0.582 s),
        so the next tick is usable; at 150 ms it is not."""
        for offset, ticks in ((0.06, 1), (0.15, 2)):
            clk = hp.PhaseClock(latency_s=0.3)
            clk.observe(100.0, 0.5)
            tap, landing = clk.plan(100.0, offset)
            ready = clk.refill_at(tap + clk.latency) + 0.03
            _tap2, nxt = clk.plan(tap + 0.05, offset, set_ready=ready)
            self.assertAlmostEqual(nxt - landing, ticks * clk.period, places=6, msg=offset)

    def test_frames_too_far_apart_do_not_fit(self):
        """Frames more than GAP_ROUND_MAX periods apart cannot be counted:
        the window restarts on every gap, so there is no logged fit and each
        frame syncs alone."""
        clk = hp.PhaseClock(period_s=0.582)
        for k in range(40):
            clk.observe(100.0 + k * 1.6, 0.5)
        self.assertEqual(clk.period, 0.582)
        self.assertIsNone(clk.fit_period)
        self.assertEqual(len(clk.track), 1)
        self.assertEqual(clk.anchor_n, 1)

    def test_one_frame_per_tick_logs_the_implied_period(self):
        """The phase worker captures about once per auto tick: frames ~1
        period apart are counted by rounding, and the period they imply is
        logged (fit_period) while the plan keeps the setting (owner
        2026-12-13: fixed tick length)."""
        import random
        rnd = random.Random(3)
        clk = hp.PhaseClock(period_s=0.582)
        t = 100.0
        for _ in range(60):
            t += 0.600 + rnd.uniform(-0.03, 0.03)
            clk.observe(t + rnd.uniform(-0.01, 0.01), game_fill(t, [(0.0, 100.0, 0.600)]))
        self.assertAlmostEqual(clk.fit_period, 0.600, delta=0.004)
        self.assertEqual(clk.period, 0.582)

    def test_an_inconsistent_count_restarts_the_window(self):
        clk = hp.PhaseClock(period_s=0.582)
        clk.observe(100.0, 0.5)
        clk.observe(100.0 + 1.5 * 0.582, 0.5)             # half a cycle off a whole count
        self.assertEqual(len(clk.track), 1)

    def test_full_bars_alone_do_not_move_the_period(self):
        clk = hp.PhaseClock()
        for k in range(40):
            clk.observe(100.0 + k * 0.2, 1.0)
        self.assertEqual(clk.period, hp.PERIOD_S)
        self.assertIsNone(clk.fit_period)
        self.assertTrue(clk.anchor_full)

    def test_a_steady_bar_logs_its_period_and_keeps_the_setting(self):
        clk = hp.PhaseClock(period_s=0.582)
        t = 100.0
        for _ in range(40):
            t += 0.2
            clk.observe(t, game_fill(t, [(0.0, 100.0, 0.60)]))
        self.assertAlmostEqual(clk.fit_period, 0.60, delta=0.006)
        self.assertLess(clk.fit_rms, 0.02)
        self.assertEqual(clk.period, 0.582)

    def test_the_period_is_whatever_the_caller_sets(self):
        """The plan runs on clk.period (the live setting); nothing in the
        clock moves it, a set value applies to the next plan at once."""
        clk = hp.PhaseClock(period_s=0.600, latency_s=0.2)
        t = 100.0
        for _ in range(30):
            t += 0.43
            clk.observe(t, game_fill(t, [(0.0, 100.0, 0.600)]))
        self.assertEqual(clk.period, 0.600)
        _tap, a = clk.plan(t, 0.06)
        _tap, b = clk.plan(a - clk.latency + 0.06 + 0.001, 0.06)
        self.assertAlmostEqual(b - a, 0.600, places=6)
        clk.set_period(0.450)
        self.assertEqual(clk.period, 0.450)
        _tap, c = clk.plan(t, 0.06)
        _tap, d = clk.plan(c - clk.latency + 0.06 + 0.001, 0.06)
        self.assertAlmostEqual(d - c, 0.450, places=6)
        # the anchor is refitted at once on the new period (not left stale)
        recent = [x for x in clk.track if x[3] and t - x[0] <= clk.ANCHOR_S][-clk.ANCHOR_N:]
        self.assertAlmostEqual(clk.anchor, float(np.median([x[0] - x[1] * 0.450 for x in recent])), places=9)


class AnchorFitTest(unittest.TestCase):
    """Owner 2026-12-13: the cycle position comes from a fit over the recent
    frames (median of ts_i - c_i x period, the period held fixed), so the
    capture jitter averages out; one usable frame syncs alone."""

    @staticmethod
    def landing_errors(fit, jitter=0.026, cadence=0.43, period=0.600, seconds=120.0, seed=0):
        """Error of the predicted next landing after each frame (s), with
        gaussian capture-time jitter (live sd ~26 ms) on the frame stamps."""
        import random
        rnd = random.Random(seed)
        clk = hp.PhaseClock(period_s=period)
        t0, t, errs = 100.013, 100.0, []
        while t < 100.0 + seconds:
            t += cadence
            fill = game_fill(t, [(0.0, t0, period)])
            stamp = t + rnd.gauss(0.0, jitter)
            clk.observe(stamp, fill)
            if not fit:                                    # the old rule: this frame alone
                clk.anchor = stamp - hp.phase_of(fill) * period
            if t > 103.0 and fill < 1.0:
                nxt = clk.next_landing(t + 0.3)
                true = t0 + -(-(t + 0.3 - t0) // period) * period
                err = (nxt - true + period / 2) % period - period / 2
                errs.append(err)
        return np.array(errs)

    def test_jittered_frames_give_a_tighter_anchor(self):
        for seed in range(3):
            fit = self.landing_errors(True, seed=seed)
            one = self.landing_errors(False, seed=seed)
            rms_fit, rms_one = np.sqrt(np.mean(fit ** 2)), np.sqrt(np.mean(one ** 2))
            self.assertGreater(rms_one, 0.02, seed)           # the jitter is there
            self.assertLess(rms_fit, 0.65 * rms_one, (seed, rms_fit, rms_one))
            self.assertLess(abs(np.mean(fit)), 0.01, seed)    # and the fit is not biased

    def test_the_anchor_uses_recent_ramp_frames_only(self):
        clk = hp.PhaseClock(period_s=0.600)
        t = 100.0
        for _ in range(20):
            t += 0.43
            clk.observe(t, game_fill(t, [(0.0, 100.0, 0.600)]))
        self.assertGreaterEqual(clk.anchor_n, 2)
        self.assertLessEqual(clk.anchor_n, clk.ANCHOR_N)
        self.assertFalse(clk.anchor_full)
        self.assertIsNotNone(clk.anchor_spread)
        # exact frames: the anchor is on the true lattice
        self.assertAlmostEqual((clk.anchor - 100.0 + 0.3) % 0.600 - 0.3, 0.0, delta=0.012)

    def test_a_single_frame_syncs_alone(self):
        """The first frame, and the first after a gap (back on the mine, a
        restarted window): the anchor is that frame's, as before."""
        clk = hp.PhaseClock(period_s=0.600)
        clk.observe(100.0, 0.5)
        self.assertEqual(clk.anchor_n, 1)
        self.assertAlmostEqual(clk.anchor, 100.0 - hp.phase_of(0.5) * 0.600, places=9)
        clk.observe(100.43, game_fill(100.43, [(0.0, clk.anchor, 0.600)]))
        self.assertEqual(clk.anchor_n, 2)
        clk.observe(130.0, 0.25)                           # a long gap restarts the window
        self.assertEqual((len(clk.track), clk.anchor_n), (1, 1))
        self.assertAlmostEqual(clk.anchor, 130.0 - hp.phase_of(0.25) * 0.600, places=9)
        clk.observe(160.0, 1.0)                            # a lone full bar: its midpoint, flagged
        self.assertTrue(clk.anchor_full)
        self.assertAlmostEqual(clk.anchor, 160.0 - hp.phase_of(1.0) * 0.600, places=9)

    def test_a_full_bar_after_one_ramp_frame_keeps_the_ramp_frame(self):
        clk = hp.PhaseClock(period_s=0.600)
        clk.observe(100.0, 0.5)
        ramp = clk.anchor
        clk.observe(100.25, 1.0)                           # 0.25 s on: the full bar of the same cycle
        self.assertFalse(clk.anchor_full)
        self.assertAlmostEqual(clk.anchor, ramp, places=9)


def game_fill(t, segments):
    """The bar of a game whose speed changes: `segments` [(from_t, t0, period)],
    the last one starting at or before t applies; quantised to the bar's 56 px."""
    t0, period = next((a, p) for start, a, p in reversed(segments) if t >= start)
    return round(true_fill(t, t0, period) * 56) / 56


class GameSpeedTest(unittest.TestCase):
    """The logged period fit (owner 2026-12-13: logged only, the plan keeps
    the setting) follows the game speed, faster and slower, with no dead
    zone (15-20 % changes), and capture jitter on a steady bar does not move
    it; the clock's own period never moves."""

    def run_clock(self, segments, until, cadence=0.2, seed=1, jitter=0.01):
        import random
        rnd = random.Random(seed)
        clk = hp.PhaseClock()
        t, worst = 0.0, 0.0
        while t < until:
            t += cadence * rnd.uniform(0.8, 1.2)
            clk.observe(t + rnd.uniform(-jitter, jitter), game_fill(t, segments))
            if t > 6.0 and len(segments) == 1 and clk.fit_period is not None:
                worst = max(worst, abs(clk.fit_period / segments[0][2] - 1))
        self.assertEqual(clk.period, hp.PERIOD_S)
        return clk, worst

    def test_steady_bar_with_capture_jitter(self):
        """+-40 and +-60 ms capture jitter at 0.2 s cadence (the review's
        6/30 and 25/30 false re-seeds with the earlier slope rule): the
        period stays within 4 % after the first window, in every run."""
        for jitter in (0.0, 0.02, 0.04, 0.06):
            for seed in range(10):
                _clk, worst = self.run_clock([(0.0, 0.0, 0.582)], 60.0, 0.2, seed, jitter)
                self.assertLess(worst, 0.04, (jitter, seed))

    def test_steady_bar_at_other_cadences(self):
        for cadence in (0.1, 0.15, 0.3):
            clk, worst = self.run_clock([(0.0, 0.0, 0.582)], 60.0, cadence, 2, 0.02)
            self.assertLess(worst, 0.03, cadence)

    def test_small_changes_are_tracked(self):
        """The review's dead zone: 15-20 % changes (0.582 -> 0.68 / 0.70 s,
        and faster -> 0.49 / 0.47 s) settle within 1 %."""
        for period in (0.68, 0.70, 0.49, 0.47):
            for seed in range(3):
                clk, _w = self.run_clock([(0.0, 0.0, 0.582), (20.0, 20.0, period)], 40.0, seed=seed, jitter=0.02)
                self.assertAlmostEqual(clk.fit_period, period, delta=0.01 * period, msg=(period, seed))

    def test_large_changes_are_tracked(self):
        for period, cadence in ((0.40, 0.2), (0.80, 0.25), (0.291, 0.12), (0.291, 0.15)):
            clk, _w = self.run_clock([(0.0, 0.0, 0.582), (20.0, 20.0, period)], 40.0, cadence)
            self.assertAlmostEqual(clk.fit_period, period, delta=0.01 * period, msg=(period, cadence))

    def test_a_glitch_does_not_lock_a_wrong_period(self):
        """A frame stamped wrongly (as v2's recorder did) and a long gap:
        the window restarts or rejects the fit, and the period comes back."""
        clk, _w = self.run_clock([(0.0, 0.0, 0.582)], 10.0)
        clk.observe(10.05, 0.9)                              # a mis-stamped frame
        clk.observe(13.0, 0.3)                               # a gap: the window restarts
        t = 13.0
        for k in range(60):
            t += 0.2
            clk.observe(t, game_fill(t, [(0.0, 0.0, 0.582)]))
        self.assertAlmostEqual(clk.fit_period, 0.582, delta=0.01)

    def test_the_window_is_bounded(self):
        clk, _w = self.run_clock([(0.0, 0.0, 0.582)], 120.0, cadence=0.05)
        self.assertLessEqual(len(clk.track), clk.WINDOW_MAX)


class ResyncTest(unittest.TestCase):
    """Owner 2026-12-13: a seen clear is logged, the latency stays the setting."""

    def test_a_bracket_never_moves_the_latency(self):
        for latency, lo, hi in ((0.3, 10.40, 10.55), (0.6, 10.10, 10.25), (0.2, 10.1, 10.5)):
            clk = hp.PhaseClock(latency_s=latency)
            for _ in range(9):
                bracket = clk.observe_clear(10.0, lo, hi)
            self.assertEqual(clk.latency, latency)
            self.assertAlmostEqual(bracket[0], lo - 10.0, places=9)
            self.assertAlmostEqual(bracket[1], hi - 10.0, places=9)
            self.assertEqual(clk.clears, 9)

    def test_a_lower_edge_before_the_tap_is_clamped(self):
        clk = hp.PhaseClock(latency_s=0.3)
        self.assertEqual(clk.observe_clear(10.0, 9.9, 10.2)[0], 0.0)

    def test_a_reversed_bracket_changes_nothing(self):
        clk = hp.PhaseClock(latency_s=0.3)
        self.assertIsNone(clk.observe_clear(10.0, 10.5, 10.4))
        self.assertEqual((clk.latency, clk.clears), (0.3, 0))

    def test_refill(self):
        clk = hp.PhaseClock()
        self.assertAlmostEqual(clk.refill_at(10.0) - 10.0, 0.450, places=3)


if __name__ == "__main__":
    unittest.main()
