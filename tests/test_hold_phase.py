"""features/hold_phase.py: the auto-fire timer bar reader, the phase model
and the resync (docs/INVERTED_HOLD.md 12). Fixtures: tests/data/hold_phase,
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

    def test_period_refines_from_frames_ticks_apart(self):
        clk = hp.PhaseClock(period_s=0.582)
        true = 0.60
        for k in range(40):                               # a frame ~every 1.5 ticks, fill 0.5
            t = 100.0 + k * 2 * true + 0.019 + 0.514 * 0.5 * true / 0.582
            clk.observe(t, 0.5)
        self.assertAlmostEqual(clk.period, true, delta=0.003)

    def test_a_full_bar_does_not_move_the_period(self):
        clk = hp.PhaseClock()
        clk.observe(100.0, 0.5)
        clk.observe(100.9, 1.0)
        clk.observe(101.9, 1.0)
        self.assertEqual(clk.period, hp.PERIOD_S)

    def test_outlier_period_is_ignored(self):
        clk = hp.PhaseClock()
        clk.observe(100.0, 0.5)
        clk.observe(100.0 + 0.582 * 1.5, 0.5)             # half a tick off: no whole number
        self.assertEqual(clk.period, hp.PERIOD_S)


def game_fill(t, segments):
    """The bar of a game whose speed changes: `segments` [(from_t, t0, period)],
    the last one starting at or before t applies; quantised to the bar's 56 px."""
    t0, period = next((a, p) for start, a, p in reversed(segments) if t >= start)
    return round(true_fill(t, t0, period) * 56) / 56


class GameSpeedTest(unittest.TestCase):
    """CodeRabbit F2 (PR #12): the period follows the game speed, faster and
    slower, from the bar's own slope; a steady bar never re-seeds it."""

    def run_clock(self, segments, until, cadence=0.2, seed=1):
        import random
        rnd = random.Random(seed)
        clk = hp.PhaseClock()
        t = 0.0
        while t < until:
            t += cadence * rnd.uniform(0.8, 1.2)
            clk.observe(t + rnd.uniform(-0.01, 0.01), game_fill(t, segments))
        return clk

    def test_steady_bar_keeps_the_period(self):
        for seed in range(5):
            for cadence in (0.15, 0.2, 0.3):
                clk = self.run_clock([(0.0, 0.0, 0.582)], 60.0, cadence, seed)
                self.assertEqual(clk.speed_changes, 0, (seed, cadence))
                self.assertAlmostEqual(clk.period, 0.582, delta=0.01)

    def test_faster_game(self):
        clk = self.run_clock([(0.0, 0.0, 0.582), (20.0, 20.0, 0.40)], 40.0)
        self.assertGreaterEqual(clk.speed_changes, 1)
        self.assertAlmostEqual(clk.period, 0.40, delta=0.012)

    def test_slower_game(self):
        clk = self.run_clock([(0.0, 0.0, 0.582), (20.0, 20.0, 0.80)], 50.0, cadence=0.25)
        self.assertGreaterEqual(clk.speed_changes, 1)
        self.assertAlmostEqual(clk.period, 0.80, delta=0.024)

    def test_twice_as_fast(self):
        clk = self.run_clock([(0.0, 0.0, 0.582), (20.0, 20.0, 0.291)], 40.0, cadence=0.12)
        self.assertAlmostEqual(clk.period, 0.291, delta=0.01)

    def test_slope_reading_needs_one_cycle(self):
        clk = hp.PhaseClock()
        clk.observe(10.0, 0.2)
        self.assertIsNotNone(clk.slope_period(10.2, 0.6))
        self.assertIsNone(clk.slope_period(10.2, 0.1))       # fill dropped: a reset between
        self.assertIsNone(clk.slope_period(10.9, 0.9))       # too far apart to be one cycle
        self.assertIsNone(clk.slope_period(10.2, 1.0))       # a full bar has no slope


class ResyncTest(unittest.TestCase):
    def test_latency_moves_into_the_seen_bracket(self):
        clk = hp.PhaseClock(latency_s=0.3)
        clk.observe_clear(10.0, 10.40, 10.55)             # landed between +0.40 and +0.55
        self.assertAlmostEqual(clk.latency, 0.3 + 0.5 * (0.4375 - 0.3), places=6)
        for _ in range(8):
            clk.observe_clear(10.0, 10.40, 10.55)
        self.assertGreater(clk.latency, 0.40)
        self.assertLessEqual(clk.latency, 0.55)
        self.assertEqual(clk.clears, 9)

    def test_latency_comes_down_too(self):
        clk = hp.PhaseClock(latency_s=0.6)
        clk.observe_clear(10.0, 10.10, 10.25)
        self.assertAlmostEqual(clk.latency, 0.6 + 0.5 * (0.2125 - 0.6), places=6)

    def test_inside_the_bracket_pulls_gently_to_the_middle(self):
        clk = hp.PhaseClock(latency_s=0.2)
        clk.observe_clear(10.0, 10.1, 10.5)
        self.assertAlmostEqual(clk.latency, 0.21, places=6)

    def test_a_reversed_bracket_changes_nothing(self):
        clk = hp.PhaseClock(latency_s=0.3)
        clk.observe_clear(10.0, 10.5, 10.4)
        self.assertEqual((clk.latency, clk.clears), (0.3, 0))

    def test_refill(self):
        clk = hp.PhaseClock()
        self.assertAlmostEqual(clk.refill_at(10.0) - 10.0, 0.450, places=3)


if __name__ == "__main__":
    unittest.main()
