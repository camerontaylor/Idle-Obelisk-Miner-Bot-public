"""tools/input_timing_probe.py against a simulated game: a press registers
only when held at least MIN_PRESS and started at least MIN_GAP after the
previous lift; the probe must recover both thresholds from end states.
No emulator, no gRPC."""
import os
import sys
import unittest
import unittest.mock

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

import input_timing_probe as probe  # noqa: E402
from features import bomb_select  # noqa: E402

GOLD = tuple(int(c) for c in bomb_select.GOLD)
probe.SPIN_S = 0.003          # the fake clock advances 1 us per read: keep the spins short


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
        self.panel = True              # the bomb panel is on screen
        self.hidden = set()            # slots whose frame the reader cannot see
        self.touches = 0

    def clock(self):
        self.t += 1e-6                                       # time passes while the probe spins
        return self.t

    def sleep(self, s):
        self.t += max(0.0, s)

    def touch(self, x, y, down):
        self.t += 0.0002                                     # one gRPC call
        self.touches += 1
        if down:
            self.down_at = self.t
            self.gap_ok = self.t - self.last_lift >= self.min_gap - 1e-9
        else:
            if self.down_at is not None and self.gap_ok and self.t - self.down_at >= self.min_press - 1e-9:
                self.selected = (x, y)
            self.last_lift = self.t
            self.down_at = None

    def shot(self):
        return panel_frame(None if self.selected in self.hidden else self.selected)


class ProbeTest(unittest.TestCase):
    def make(self, min_press, min_gap):
        game = FakeGame(min_press, min_gap)
        p = probe.Probe(game, game.shot, log=lambda m: None, clock=game.clock, sleep=game.sleep,
                        is_open=lambda img: game.panel)
        return game, p

    def test_reading_the_selected_slot(self):
        self.assertEqual(probe.slot_of(probe.frame_centre(panel_frame(probe.SLOTS["d20"]))), "d20")
        self.assertIsNone(probe.frame_centre(panel_frame(None)))
        self.assertIsNone(probe.slot_of(probe.frame_centre(panel_frame((600, 1131)))))

    def test_the_press_phase_finds_the_shortest_registered_press(self):
        _game, p = self.make(min_press=25, min_gap=0)
        res = p.press_trials(probe.PRESS_MS, reps=4)
        self.assertEqual(probe.threshold(res, lambda v: v[0] == v[1]), 25)
        self.assertEqual(res[16], (0, 4, 0))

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

    def test_ensure_raises_when_no_frame_appears(self):
        game, p = self.make(min_press=0, min_gap=0)
        game.shot = lambda: panel_frame(None)
        p.shot = game.shot
        with self.assertRaises(RuntimeError):
            p.ensure("cherry")

    def test_a_closed_panel_stops_before_any_touch(self):
        game, p = self.make(min_press=0, min_gap=0)
        game.panel = False
        with self.assertRaises(probe.PanelGone):
            p.ensure("cherry")
        with self.assertRaises(probe.PanelGone):
            p.press_trials((50,), reps=1)
        self.assertEqual(game.touches, 0)

    def test_panel_open_needs_the_bomb_panel_not_just_a_gold_blob(self):
        data = os.path.join(ROOT, "tests", "data")
        for rel, want in (("targets/floor_panel_on_29.png", False),     # gold theme label passes the blob
                          ("items/bag_qty_1x.png", False),              # gold card border passes the blob
                          ("metrics/bomb_panel_counts.png", True),
                          ("transmute_hold/plenty_auto_chain_selected.png", True)):
            img = cv2.imread(os.path.join(data, rel))
            self.assertIsNotNone(img, rel)
            self.assertEqual(probe.panel_open(img), want, rel)
        self.assertIsNotNone(probe.frame_centre(cv2.imread(os.path.join(data, "items/bag_qty_1x.png"))))

    def test_an_unreadable_end_is_not_counted_as_a_drop(self):
        game, p = self.make(min_press=0, min_gap=300)        # < SETTLE_S: only a back-to-back second drops
        game.hidden = {probe.SLOTS["cherry"]}                 # gem -> cherry lands, but reads as None
        self.assertEqual(p.press_trials((50,), reps=1)[50], (0, 1, 1))
        game.selected = probe.SLOTS["gem"]
        res = p.gap_trials((0,), reps=1, press_ms=50)          # second dropped, end on cherry
        self.assertEqual((res[0]["unreadable"], res[0]["second_dropped"]), (1, 0))

    def test_a_dead_recorder_is_reported_not_counted(self):
        _game, p = self.make(min_press=0, min_gap=0)

        def broken():
            raise TimeoutError("deadline")
        row = p.cycle_trial(50, 50, rounds=1, recorder_shot=broken)
        self.assertIn("TimeoutError", row["recorder_error"])
        self.assertIsNone(row["missing"])
        self.assertTrue(row["final_ok"])

    def test_every_trial_starts_after_a_settle(self):
        game, p = self.make(min_press=0, min_gap=0)
        downs = []
        real = game.touch

        def touch(x, y, down):
            if down:
                downs.append(game.t)
            real(x, y, down)
        game.touch = touch
        t0 = game.t
        p.gap_trials((0,), reps=1, press_ms=50)
        self.assertGreaterEqual(downs[0] - t0, probe.SETTLE_S)     # the first touch of a run

    def test_restore_retries_a_failed_capture_and_verifies(self):
        game, p = self.make(min_press=0, min_gap=0)
        original = probe.SLOTS["basic"]
        fails = [TimeoutError("capture")]

        def shot():
            if fails:
                raise fails.pop()
            return game.shot()
        p.shot = shot
        lines = []
        self.assertTrue(probe.restore(p, original, log=lines.append))
        self.assertEqual(game.selected, original)
        self.assertIn("capture failed", lines[0])

    def test_restore_verifies_after_its_last_press(self):
        game, p = self.make(min_press=0, min_gap=0)
        presses = []
        real = game.touch

        def touch(x, y, down):
            real(x, y, down)
            if not down:
                presses.append(1)
                if len(presses) < 3:
                    game.selected = probe.SLOTS["gem"]      # the first two presses do not stick
        game.touch = touch
        lines = []
        self.assertTrue(probe.restore(p, probe.SLOTS["basic"], log=lines.append))
        self.assertEqual(len(presses), 3)
        self.assertIn("restored", lines[-1])

    def test_a_cycle_stops_its_taps_when_the_recorder_sees_the_panel_close(self):
        import threading
        game, p = self.make(min_press=0, min_gap=0)
        closed, rec = threading.Event(), []

        def recorder():
            rec[:] = [threading.current_thread()]
            if game.touches >= 2:                # the first tap is done: the panel goes
                game.panel = False
                closed.set()
            return game.shot()
        real = game.touch

        def touch(x, y, down):
            real(x, y, down)
            if not down and game.touches == 2:   # handshake: the recorder has seen it and stopped
                self.assertTrue(closed.wait(2))
                rec[0].join(2)
                self.assertFalse(rec[0].is_alive())
        game.touch = touch
        with self.assertRaises(probe.PanelGone):
            p.cycle_trial(50, 50, rounds=1, recorder_shot=recorder)
        self.assertEqual(game.touches, 2)        # only the first tap went out

    def test_wait_until_sleeps_only_to_spin_s_before_the_deadline(self):
        now = [0.0]
        slept = []

        def clock():
            now[0] += 1e-5
            return now[0]

        def sleep(sec):
            slept.append(sec)
            now[0] += sec + 0.04                 # the measured overshoot: up to 40 ms
        with unittest.mock.patch.object(probe, "SPIN_S", 0.05):
            probe.wait_until(1.0, clock, sleep)
        self.assertEqual(len(slept), 1)
        self.assertAlmostEqual(slept[0], 1.0 - 0.05, delta=1e-3)
        self.assertLess(now[0] - 1.0, 1e-3)          # the spin lands within a clock tick, not 40 ms late

    def test_the_hold_runs_from_the_down_calls_return(self):
        now = [0.0]
        events = []

        class Slow:
            def touch(self, x, y, down):
                if down:
                    now[0] += 0.03               # a 30 ms DOWN call
                events.append((down, now[0]))

        def clock():
            now[0] += 1e-6
            return now[0]
        probe.press(Slow(), (139, 1131), 20, clock=clock, sleep=lambda s_: None)
        (_d, t_down), (_u, t_up) = events
        self.assertGreaterEqual(t_up - t_down, 0.020)    # held 20 ms after the DOWN returned
        self.assertLess(t_up - t_down, 0.021)

    def test_main_exits_nonzero_when_the_restore_is_not_verified(self):
        from unittest import mock
        game = FakeGame(min_press_ms=0, min_gap_ms=0, start="basic")
        with mock.patch.object(probe, "restore", return_value=False):
            rc, _lines = self.run_main(game, ["--phases", "press", "--reps", "1"])
        self.assertEqual(rc, 4)
        self.assertEqual(game.closed, 1)

    def test_a_failed_lift_is_retried_and_the_press_reported_invalid(self):
        events = []

        class FlakyUp:
            fails = 1

            def touch(self, x, y, down):
                events.append(down)
                if not down and self.fails:
                    self.fails -= 1
                    raise TimeoutError("deadline")
        with self.assertRaises(probe.LiftRetried):
            probe.press(FlakyUp(), (139, 1131), 0, clock=lambda: 0.0, sleep=lambda s_: None)
        self.assertEqual(events, [True, False, False])          # the finger is up
        self.assertEqual(probe.PENDING_LIFT, [])

    def test_main_lifts_a_pending_finger_before_the_restore(self):
        game = FakeGame(min_press_ms=0, min_gap_ms=0, start="basic")
        real = game.touch
        events = []
        ups_failing = [probe.LIFT_TRIES]                    # the first press's UP fails every try

        def touch(x, y, down):
            if not down and ups_failing[0]:
                ups_failing[0] -= 1
                events.append(("up-failed", (x, y)))
                raise TimeoutError("deadline")
            events.append(("down" if down else "up", (x, y)))
            real(x, y, down)
        game.touch = touch
        with self.assertRaises(TimeoutError):            # exit 1 (traceback) after the cleanup
            self.run_main(game, ["--phases", "press", "--reps", "1"])
        lines = self.main_lines
        first_up = next(i for i, e in enumerate(events) if e[0] == "up")
        self.assertEqual(events[first_up - 1][0], "up-failed")  # the retry comes right after the failures
        self.assertTrue(any(l.startswith("lifted the finger") for l in lines))
        self.assertTrue(any("restored" in l for l in lines))
        self.assertEqual(probe.PENDING_LIFT, [])

    def test_a_lift_that_never_succeeds_is_left_pending_for_main(self):
        class DeadUp:
            def touch(self, x, y, down):
                if not down:
                    raise TimeoutError("deadline")
        with self.assertRaises(TimeoutError):
            probe.press(DeadUp(), (139, 1131), 0, clock=lambda: 0.0, sleep=lambda s_: None)
        self.assertEqual(probe.PENDING_LIFT[0][1:], (139, 1131))
        probe.PENDING_LIFT.clear()

    def test_main_stops_cleanly_when_the_selection_changes_during_a_settle(self):
        game = FakeGame(min_press_ms=0, min_gap_ms=0, start="basic")
        real = probe.Probe.idle

        def idle(self_):
            real(self_)
            game.selected = probe.SLOTS["d20"]
        from unittest import mock
        with mock.patch.object(probe.Probe, "idle", idle):
            rc, lines = self.run_main(game, ["--phases", "press", "--reps", "1"])
        self.assertEqual(rc, 5)
        self.assertTrue(any(l.startswith("STOPPED: selection changed") for l in lines))

    def test_main_rejects_bad_phases(self):
        for bad in ("", "press,warp", " , "):
            with self.assertRaises(SystemExit):
                probe.main(["--phases", bad])

    def test_main_rejects_bad_cycle_gaps(self):
        for bad in ("8,x", "8,-5"):
            with self.assertRaises(SystemExit):
                probe.main(["--phases", "cycle", "--cycle-gaps", bad])
        for args in (["--press-ms", "-1"], ["--gap-ms", "-1"]):
            with self.assertRaises(SystemExit):
                probe.main(["--phases", "cycle"] + args)

    def test_an_unreadable_first_frame_does_not_let_the_start_selection_count(self):
        _game, p = self.make(min_press=0, min_gap=0)
        frames = iter([panel_frame(None)])

        def recorder():                                  # one unreadable frame, then the start (gem)
            return next(frames, panel_frame(probe.SLOTS["gem"]))
        row = p.cycle_trial(50, 50, rounds=1, recorder_shot=recorder)
        self.assertEqual(row["observed"], [])
        self.assertIsNone(row["recorder_error"])

    def test_no_readable_frame_before_the_first_tap_is_a_recorder_failure(self):
        from unittest import mock
        _game, p = self.make(min_press=0, min_gap=0)
        lines = []
        p.log = lines.append
        with mock.patch.object(probe, "BASELINE_WAIT_S", 0.05):
            row = p.cycle_trial(50, 50, rounds=1, recorder_shot=lambda: panel_frame(None))
        self.assertIn("no readable selection frame", row["recorder_error"])
        self.assertIsNone(row["missing"])
        self.assertIn("recorder failed", lines[-1])

    def test_a_selection_seen_again_after_an_unreadable_frame_counts_once(self):
        import threading
        game, p = self.make(min_press=0, min_gap=0)
        frames = [probe.SLOTS["gem"], probe.SLOTS["cherry"], None, probe.SLOTS["cherry"]]
        consumed = threading.Event()

        def recorder():                         # gem (before the taps), cherry, unreadable, cherry again
            if frames:
                xy = frames.pop(0)
                if not frames:
                    consumed.set()
                return panel_frame(xy)
            return panel_frame(probe.SLOTS["cherry"])
        real = game.touch

        def touch(x, y, down):                  # handshake: the first UP waits until the recorder used all four
            real(x, y, down)
            if not down and game.touches == 2:
                self.assertTrue(consumed.wait(2))
        game.touch = touch
        row = p.cycle_trial(50, 50, rounds=1, recorder_shot=recorder)
        self.assertEqual(row["observed"], ["cherry"])

    def test_a_recorder_still_alive_after_the_join_marks_the_cycle_incomplete(self):
        import threading
        from unittest import mock
        game, p = self.make(min_press=0, min_gap=0)
        release, blocking = threading.Event(), threading.Event()
        calls = []

        def recorder():                         # the second frame hangs until the test ends
            calls.append(1)
            if len(calls) > 1:
                blocking.set()
                release.wait(5)
            return panel_frame(probe.SLOTS["gem"])
        real = game.touch

        def touch(x, y, down):                  # handshake: the cycle goes on only once the recorder hangs
            real(x, y, down)
            if not down and game.touches == 2:
                self.assertTrue(blocking.wait(2))
        game.touch = touch
        try:
            with mock.patch.object(probe, "RECORDER_JOIN_S", 0.05):
                row = p.cycle_trial(50, 50, rounds=1, recorder_shot=recorder)
        finally:
            release.set()
        self.assertIn("still running", row["recorder_error"])
        self.assertIsNone(row["missing"])

    def test_main_stops_with_exit_5_when_a_trial_lift_needed_a_retry(self):
        game = FakeGame(min_press_ms=0, min_gap_ms=0, start="basic")
        real = game.touch
        fail_once = [True]

        def touch(x, y, down):
            if not down and fail_once[0]:
                fail_once[0] = False
                raise TimeoutError("deadline")
            real(x, y, down)
        game.touch = touch
        rc, lines = self.run_main(game, ["--phases", "press", "--reps", "1"])
        self.assertEqual(rc, 5)
        self.assertTrue(any(l.startswith("STOPPED:") and "needed 2 tries" in l for l in lines))
        self.assertTrue(any("restored" in l for l in lines))

    def test_a_lift_interrupted_mid_try_is_left_pending(self):
        class Interrupted:
            def touch(self, x, y, down):
                if not down:
                    raise KeyboardInterrupt      # not an Exception: no retry, nothing cleared
        probe.PENDING_LIFT.clear()
        with self.assertRaises(KeyboardInterrupt):
            probe.lift(Interrupted(), 139, 1131, sleep=lambda s_: None)
        self.assertEqual(probe.PENDING_LIFT[0][1:], (139, 1131))
        probe.PENDING_LIFT.clear()

    def test_the_restore_settles_before_its_first_read(self):
        game, p = self.make(min_press=0, min_gap=0)
        events = []
        real_sleep, real_shot = p.sleep, p.shot
        p.sleep = lambda sec: (events.append(("sleep", sec)), real_sleep(sec))
        p.shot = lambda: (events.append(("shot",)), real_shot())[1]
        self.assertTrue(probe.restore(p, probe.SLOTS["gem"], log=lambda m: None))
        self.assertEqual(events[0], ("sleep", probe.SETTLE_S))
        self.assertEqual(events[1], ("shot",))

    def test_the_cycle_summary_counts_frames_only_from_recorded_cycles(self):
        class DeadRecorder:
            def screenshot(self):
                raise TimeoutError("deadline")

            def close(self):
                pass
        game = FakeGame(min_press_ms=0, min_gap_ms=0, start="basic")
        rc, lines = self.run_main(game, ["--phases", "cycle", "--press-ms", "33", "--rounds", "1",
                                         "--cycle-gaps", "50", "--cycle-reps", "2"], recorder=DeadRecorder())
        self.assertEqual(rc, 0)
        summary = [l for l in lines if l.startswith("=> cycle gap")][0]
        self.assertIn("final right 2/2", summary)
        self.assertIn("frames saw 0 selections for 0 taps in 0/2 recorded cycles", summary)

    def test_the_cleanup_lift_reports_a_retried_lift_as_lifted(self):
        lines = []

        class FlakyUp:
            fails = 1

            def touch(self, x, y, down):
                if not down and self.fails:
                    self.fails -= 1
                    raise TimeoutError("deadline")
        probe.PENDING_LIFT[:] = [(FlakyUp(), 139, 1131)]
        probe.recover_pending_lift(lines.append)
        self.assertEqual(lines, ["lifted the finger left down at (139, 1131) (after a retry)"])
        self.assertEqual(probe.PENDING_LIFT, [])

    def test_a_trial_stops_when_the_selection_changes_during_the_settle(self):
        game, p = self.make(min_press=0, min_gap=0)
        real = p.idle

        def idle():
            real()
            game.selected = probe.SLOTS["d20"]          # foreign input during the settle
        p.idle = idle
        with self.assertRaises(RuntimeError):
            p.press_trials((50,), reps=1)
        self.assertEqual(game.touches, 0)               # no trial touch was sent

    def test_the_cycle_count_excludes_the_selection_before_the_first_tap(self):
        _game, p = self.make(min_press=0, min_gap=0)
        row = p.cycle_trial(50, 50, rounds=1, recorder_shot=lambda: panel_frame(probe.SLOTS["gem"]))
        self.assertEqual(row["observed"], [])     # only the pre-tap gem was ever recorded

    def test_main_rejects_nonpositive_reps(self):
        with self.assertRaises(SystemExit):
            probe.main(["--reps", "0"])

    def test_restore_never_taps_when_the_panel_is_gone(self):
        game, p = self.make(min_press=0, min_gap=0)
        game.panel = False
        lines = []
        self.assertFalse(probe.restore(p, probe.SLOTS["basic"], log=lines.append))
        self.assertEqual(game.touches, 0)
        self.assertIn("NOT restored", lines[0])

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

    def run_main(self, game, argv, recorder=None):
        from unittest import mock
        from core import emu_grpc
        game.endpoint = "fake"
        game.closed = 0
        game.close = lambda: setattr(game, "closed", game.closed + 1)
        game.screenshot = lambda: game.shot()
        lines = self.main_lines = []
        with mock.patch.object(emu_grpc, "get_client", return_value=game), \
                mock.patch.object(emu_grpc, "Client", return_value=recorder or game), \
                mock.patch.object(emu_grpc, "_import_grpc", return_value=None), \
                mock.patch.object(probe, "panel_open", lambda img: game.panel), \
                mock.patch("builtins.print", lambda *a, **k: lines.append(" ".join(map(str, a)))):
            # The simulated clock goes in as arguments, not by patching the time
            # module: a patched time.sleep is called by every other thread in the
            # test process too (CI flake: their sleeps stretched the 8 ms gaps).
            rc = probe.main(argv, clock=game.clock, sleep=game.sleep)
        return rc, lines

    def test_main_aborts_without_a_touch_when_the_panel_is_not_open(self):
        game = FakeGame(min_press_ms=0, min_gap_ms=0, start="basic")
        game.panel = False                                    # a gold frame is still drawn
        rc, lines = self.run_main(game, ["--phases", "press"])
        self.assertEqual(rc, 2)
        self.assertEqual(game.touches, 0)
        self.assertEqual(game.closed, 1)
        self.assertTrue(lines[0].startswith("ABORT"))

    def test_main_stops_when_the_panel_closes_mid_run(self):
        game = FakeGame(min_press_ms=0, min_gap_ms=0, start="basic")
        real = game.touch

        def touch(x, y, down):
            real(x, y, down)
            if game.touches >= 6:
                game.panel = False                            # e.g. a popup took the screen
        game.touch = touch
        rc, lines = self.run_main(game, ["--phases", "press", "--reps", "5"])
        self.assertEqual(rc, 3)
        self.assertEqual(game.touches, 6)                     # nothing after the panel went
        self.assertTrue(any("NOT restored" in l for l in lines))
        self.assertEqual(game.closed, 1)

    def test_main_sweeps_cycle_gaps_and_restores_the_selection(self):
        game = FakeGame(min_press_ms=0, min_gap_ms=30, start="basic")
        rc, lines = self.run_main(game, ["--phases", "cycle", "--press-ms", "33", "--rounds", "1",
                                         "--cycle-gaps", "8,50", "--cycle-reps", "3"])
        self.assertEqual(rc, 0)
        self.assertEqual(sum(l.startswith("cycle press") for l in lines), 6)   # Probe logs go through print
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
