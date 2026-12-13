"""tools/input_timing_probe.py against a simulated game: a press registers
only when held at least MIN_PRESS and started at least MIN_GAP after the
previous lift; the probe must recover both thresholds from end states.
No emulator, no gRPC."""
import os
import sys
import unittest

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

import input_timing_probe as probe  # noqa: E402
from features import bomb_select  # noqa: E402

GOLD = tuple(int(c) for c in bomb_select.GOLD)


def panel_frame(selected_xy):
    """A dark frame with the gold selection frame around `selected_xy`."""
    img = np.full((1600, 900, 3), 30, np.uint8)
    if selected_xy is not None:
        x, y = selected_xy
        cv2.rectangle(img, (x - 40, y - 40), (x + 40, y + 40), GOLD, 5)
    return img


class FakeGame:
    """Simulated clock and touch rules."""

    def __init__(self, min_press_ms, min_gap_ms, start="gem"):
        self.t = 100.0
        self.min_press = min_press_ms / 1000.0
        self.min_gap = min_gap_ms / 1000.0
        self.selected = probe.SLOTS[start]
        self.down_at = None
        self.last_lift = -1.0
        self.gap_ok = True

    def clock(self):
        self.t += 1e-6                                       # time passes while the probe spins
        return self.t

    def sleep(self, s):
        self.t += max(0.0, s)

    def touch(self, x, y, down):
        self.t += 0.0002                                     # one gRPC call
        if down:
            self.down_at = self.t
            self.gap_ok = self.t - self.last_lift >= self.min_gap - 1e-9
        else:
            if self.down_at is not None and self.gap_ok and self.t - self.down_at >= self.min_press - 1e-9:
                self.selected = (x, y)
            self.last_lift = self.t
            self.down_at = None

    def shot(self):
        return panel_frame(self.selected)


class ProbeTest(unittest.TestCase):
    def make(self, min_press, min_gap):
        game = FakeGame(min_press, min_gap)
        p = probe.Probe(game, game.shot, log=lambda m: None, clock=game.clock, sleep=game.sleep)
        return game, p

    def test_reading_the_selected_slot(self):
        self.assertEqual(probe.slot_of(probe.frame_centre(panel_frame(probe.SLOTS["d20"]))), "d20")
        self.assertIsNone(probe.frame_centre(panel_frame(None)))
        self.assertIsNone(probe.slot_of(probe.frame_centre(panel_frame((600, 1131)))))

    def test_the_press_phase_finds_the_shortest_registered_press(self):
        _game, p = self.make(min_press=25, min_gap=0)
        res = p.press_trials(probe.PRESS_MS, reps=4)
        self.assertEqual(probe.threshold(res, lambda v: v[0] == v[1]), 25)
        self.assertEqual(res[16], (0, 4))

    def test_the_gap_phase_finds_the_shortest_gap_and_names_the_dropped_touch(self):
        _game, p = self.make(min_press=0, min_gap=33)
        res = p.gap_trials(probe.GAP_MS, reps=4, press_ms=50)
        self.assertEqual(probe.threshold(res, lambda v: v["second_ok"] == v["reps"]), 33)
        self.assertEqual(res[16]["second_dropped"], 4)       # the first lands, the second is lost
        self.assertEqual(res[16]["neither"], 0)

    def test_a_too_short_press_reads_as_neither_not_as_a_first_drop(self):
        _game, p = self.make(min_press=25, min_gap=0)
        res = p.gap_trials((50,), reps=3, press_ms=0)
        self.assertEqual((res[50]["neither"], res[50]["second_ok"]), (3, 0))

    def test_a_cycle_ends_on_its_last_slot_only_when_the_gap_suffices(self):
        _game, p = self.make(min_press=0, min_gap=40)
        self.assertTrue(p.cycle_trial(50, 50, rounds=2)["final_ok"])
        bad = p.cycle_trial(50, 10, rounds=2)
        self.assertFalse(bad["final_ok"])
        self.assertEqual(len(bad["sent"]), 2 * len(probe.SLOTS) + 2)

    def test_a_cycle_with_every_touch_dropped_fails(self):
        _game, p = self.make(min_press=100, min_gap=0)
        self.assertFalse(p.cycle_trial(50, 120, rounds=2)["final_ok"])

    def test_ensure_raises_when_the_panel_is_gone(self):
        game, p = self.make(min_press=0, min_gap=0)
        game.shot = lambda: panel_frame(None)
        p.shot = game.shot
        with self.assertRaises(RuntimeError):
            p.ensure("cherry")

    def test_a_press_always_lifts_even_when_the_wait_fails(self):
        game = FakeGame(0, 0)
        events = []
        game.touch = lambda x, y, down: events.append(down)

        def broken_sleep(s):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            probe.press(game, (139, 1131), 50, clock=lambda: 0.0, sleep=broken_sleep)
        self.assertEqual(events, [True, False])

    def test_a_down_that_raises_is_still_lifted(self):
        events = []

        class Flaky:
            def touch(self, x, y, down):
                events.append(down)
                if down:
                    raise TimeoutError("deadline")
        with self.assertRaises(TimeoutError):
            probe.press(Flaky(), (139, 1131), 50, clock=lambda: 0.0, sleep=lambda s: None)
        self.assertEqual(events, [True, False])

    def test_main_sweeps_cycle_gaps_and_restores_the_selection(self):
        from unittest import mock
        from core import emu_grpc
        game = FakeGame(min_press_ms=0, min_gap_ms=30, start="basic")
        game.endpoint = "fake"
        game.close = lambda: None
        game.screenshot = game.shot
        lines = []
        with mock.patch.object(emu_grpc, "get_client", return_value=game), \
                mock.patch.object(emu_grpc, "Client", return_value=game), \
                mock.patch.object(emu_grpc, "_import_grpc", return_value=None), \
                mock.patch.object(probe.time, "perf_counter", game.clock), \
                mock.patch.object(probe.time, "sleep", game.sleep), \
                mock.patch("builtins.print", lambda *a, **k: lines.append(" ".join(map(str, a)))):
            rc = probe.main(["--phases", "cycle", "--press-ms", "33", "--rounds", "1",
                             "--cycle-gaps", "8,50", "--cycle-reps", "3"])
        self.assertEqual(rc, 0)
        summary = [l for l in lines if l.startswith("=> cycle gap")]
        self.assertIn("final right 0/3", summary[0])          # 8 ms < the simulated 30 ms
        self.assertIn("final right 3/3", summary[1])
        self.assertTrue(any("restored the original selection" in l for l in lines))
        self.assertEqual(game.selected, probe.SLOTS["basic"])

    def test_threshold_needs_every_larger_value_to_pass(self):
        res = {0: (0, 4), 8: (4, 4), 16: (3, 4), 25: (4, 4), 33: (4, 4)}
        self.assertEqual(probe.threshold(res, lambda v: v[0] == v[1]), 25)

    def test_touches_never_go_near_fire(self):
        for x, y in probe.SLOTS.values():
            self.assertLess(y, 1300)                         # Fire (658,1413), mode button (658,1328)


if __name__ == "__main__":
    unittest.main()
