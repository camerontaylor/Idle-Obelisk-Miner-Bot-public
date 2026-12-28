"""Pulse clicks (docs/PULSE_CLICKS.md, owner 2026-12-20): after each phase
pulse's auto landing, rapid manual mine presses over gRPC input. Off by
default (TRANSMUTE_HOLD_CLICKS=0)."""
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

import config.app_state as state
import config.settings as s
from features import transmute_hold as th
from tests.test_transmute_hold import _IO, READY

T0, PERIOD, LATENCY = 1000.05, 0.600, 0.070
FIRE = th.FIRE
MINE = (430, 810)


class _Env:
    """Settings and state for a pulse floor with the click keys available."""

    def __init__(self, floor=76, input_method="grpc", view=None,
                 hand={"bomb": "transmuter", "style": "hold"}, slot="plenty", **over):
        self.floor = floor
        self.input_method = input_method
        self.view = dict(READY, **(view or {}))
        self.hand = hand
        self.slot = slot
        self.over = {"TRANSMUTE_HOLD": "pulse", "TRANSMUTE_HOLD_MIN_FLOOR": 0,
                     "TRANSMUTE_HOLD_PULSE_TIMING": "phase", "TRANSMUTE_HOLD_PULSE_OFFSET_MS": -60,
                     "TRANSMUTE_HOLD_HAND_PRESS_MS": 30, "GAME_SPEED": 1.25 / PERIOD,
                     "TRANSMUTE_HOLD_PHASE_LATENCY_MS": 70,
                     "TAP_HOLD_MS": 30, "INPUT_MIN_GAP_MS": 30,
                     "TRANSMUTE_HOLD_CLICKS": 0, "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR": 73,
                     "TRANSMUTE_HOLD_CLICKS_DELAY_MS": 40, "TRANSMUTE_HOLD_CLICKS_WINDOW_MS": 360,
                     "TRANSMUTE_HOLD_CLICKS_PRESS_MS": 0, "TRANSMUTE_HOLD_CLICKS_GATE": "off",
                     **over}

    def __enter__(self):
        self.lock = threading.Lock()
        self.patches = [mock.patch.object(s, k, v, create=True) for k, v in self.over.items()]
        self.patches += [mock.patch.object(state, "automation_paused", False),
                         mock.patch.object(state, "emulator_restarting", False, create=True),
                         mock.patch.object(state, "game_running", True, create=True),
                         mock.patch.object(state, "workflows_waiting", {}),
                         mock.patch.object(state, "ingame_action_lock", self.lock),
                         mock.patch.object(th, "_hand", return_value=self.hand),
                         mock.patch.object(th, "_slot_bomb", return_value=self.slot),
                         mock.patch.object(th, "_known_floor", return_value=self.floor),
                         # GAME_SPEED here is the speed on the floor (tests/test_floor_speed.py has the factors)
                         mock.patch("features.ore_map.speed_factor", return_value=1.0),
                         mock.patch("features.catcher.rainbow_lasting", return_value=0.0),
                         mock.patch("core.tapper.input_method", return_value=self.input_method),
                         mock.patch.object(th, "read", lambda img, bomb="transmuter": dict(self.view))]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


class _Sim:
    """A simulated bar clock (as PulsePhaseTest) whose ptap records clicks and
    advances the clock by the press + INPUT_MIN_GAP_MS for each mine press."""

    def __init__(self, seconds=6.0, capture=0.005, floor=76, input_method="grpc",
                 hook=None, wait_fn=None, screen_fn=None, **over):
        from tests.test_hold_phase import true_fill
        self.clock = {"t": 1000.0}
        self.sent = []
        self.click_down = []       # [{"t", "ms", "result"}]
        self.pulse_taps = []
        self.logs = []
        self.host = th._Host()
        self.io = _IO()
        self.hook = hook or (lambda x, y, since, ms, n: "tapped")
        self.env = _Env(floor=floor, input_method=input_method, **over)
        clock = self.clock
        touch = {"lift": None}

        def do_screen():
            if screen_fn is not None:
                return screen_fn(clock)
            before = clock["t"]
            clock["t"] += capture
            return th_hold_bar(true_fill), before

        def ptap(x, y, since, ms):
            self.sent.append(("ptap", x, y, ms))
            res = self.hook(x, y, since, ms, len(self.click_down))
            if res != "tapped":
                if (x, y) == MINE:
                    self.click_down.append({"t": clock["t"], "ms": ms, "result": res})
                return res
            gap = float(getattr(s, "INPUT_MIN_GAP_MS", 40)) / 1000.0
            if touch["lift"] is not None and input_method == "grpc":
                clock["t"] = max(clock["t"], touch["lift"] + gap)
            if (x, y) == FIRE:
                self.pulse_taps.append(clock["t"])
            if (x, y) == MINE:
                self.click_down.append({"t": clock["t"], "ms": ms, "result": res})
            clock["t"] += ms / 1000.0
            touch["lift"] = clock["t"]
            return res

        def wait(sec):
            if wait_fn is not None:
                return wait_fn(clock, sec)
            clock["t"] += max(0.0, sec)
            return True

        def free_at():
            gap = float(getattr(s, "INPUT_MIN_GAP_MS", 40)) / 1000.0
            return touch["lift"] + gap if touch["lift"] is not None and input_method == "grpc" else 0.0

        self.io.io.update(screen=do_screen, ptap=ptap, free_at=free_at, clock=lambda: clock["t"],
                          mono=lambda: clock["t"], pulse_wait=wait, sleep=lambda _s: None)

        def th_hold_bar(fill_fn):
            from tests.test_hold_phase import synth_bar
            return synth_bar(fill_fn(clock["t"] - 0.01, T0, PERIOD))

        self.seconds = seconds

    def run(self):
        with self.env:
            end = self.clock["t"] + self.seconds
            while self.clock["t"] < end:
                w = th.step(self.host, io=self.io.io, log=self.logs.append)
                self.clock["t"] += max(w, 0.001)
        return self


def _landing(pulse_t):
    """The planned landing of a pulse tap made at pulse_t (offset -60 ms)."""
    return pulse_t + LATENCY - (-0.060)


def _split_bursts(sim):
    """(pulse tap time, [click downs]) for each pulse tap with clicks before
    the next pulse tap."""
    out = []
    for i, pt in enumerate(sim.pulse_taps):
        nxt = sim.pulse_taps[i + 1] if i + 1 < len(sim.pulse_taps) else 1e18
        downs = [c for c in sim.click_down if pt < c["t"] < nxt]
        out.append((pt, downs))
    return out


class OffByDefaultTest(unittest.TestCase):
    def test_the_registry_default_is_zero(self):
        self.assertEqual(s.TRANSMUTE_HOLD_CLICKS, 0)

    def test_no_extra_ptap_by_default(self):
        sim = _Sim(seconds=4.0).run()
        self.assertEqual(sim.click_down, [])
        self.assertGreaterEqual(len(sim.pulse_taps), 3)
        self.assertEqual(th.status(), "pulse@phase-60:tapping")
        self.assertEqual((sim.host.clicks_sent, sim.host.click_bursts), (0, 0))


class BurstTest(unittest.TestCase):
    def test_n_presses_after_landing_plus_delay(self):
        # every press at the mine point, CLICKS_PRESS_MS 0 -> TAP_HOLD_MS 30
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
            trace = fh.name
        old = os.environ.get("OBELISK_PHASE_TRACE")
        os.environ["OBELISK_PHASE_TRACE"] = trace
        try:
            sim = _Sim(seconds=6.0, TRANSMUTE_HOLD_CLICKS=5,
                       TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        finally:
            if old is None:
                os.environ.pop("OBELISK_PHASE_TRACE", None)
            else:
                os.environ["OBELISK_PHASE_TRACE"] = old
        bursts = [(pt, d) for pt, d in _split_bursts(sim) if d]
        self.assertGreaterEqual(len(bursts), 3)
        for pt, downs in bursts:
            L = _landing(pt)
            self.assertEqual(len(downs), 5, (pt, downs))
            self.assertTrue(all(d["result"] == "tapped" and d["ms"] == 30 for d in downs))
            self.assertTrue(all(d["t"] >= L + 0.040 - 1e-6 for d in downs), downs)
            self.assertTrue(all(d["t"] + d["ms"] / 1000.0 <= L + 0.360 + 1e-6 for d in downs), downs)
        self.assertEqual(th.status(), "pulse@phase-60+c5d40w360x:tapping")
        self.assertEqual(sim.host.clicks_sent, 5 * len(bursts))
        self.assertEqual(sim.host.click_bursts, len(bursts))
        with open(trace, encoding="utf-8") as fh:
            events = [json.loads(line) for line in fh if line.strip()]
        os.unlink(trace)
        clicks = [e for e in events if e["event"] == "clicks"]
        self.assertGreaterEqual(len(clicks), sim.host.click_bursts)
        ev = next(e for e in clicks if e["reason"] == "count")
        for key in ("landing", "start", "end", "presses", "gate", "labels", "reason"):
            self.assertIn(key, ev)
        self.assertEqual(ev["reason"], "count")
        self.assertEqual(ev["gate"], "off")
        self.assertEqual(len(ev["presses"]), 5)
        self.assertEqual([r for _t, r in ev["presses"]], ["tapped"] * 5)
        self.assertAlmostEqual(ev["start"], ev["landing"] + 0.040, places=6)

    def test_press_ms_setting(self):
        sim = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=1,
                   TRANSMUTE_HOLD_CLICKS_PRESS_MS=25,
                   TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        self.assertTrue(sim.click_down)
        self.assertTrue(all(c["ms"] == 25 for c in sim.click_down))

    def test_clamped_to_the_next_transmuter_tap_c8x(self):
        # GATE_VALID_S lifted so the clamp to the next Transmuter tap is the limit
        with mock.patch.object(th, "GATE_VALID_S", 5.0):
            base = _Sim(seconds=6.0, TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
            sim = _Sim(seconds=6.0, TRANSMUTE_HOLD_CLICKS=8,
                       TRANSMUTE_HOLD_CLICKS_WINDOW_MS=1000,
                       TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        self.assertTrue(sim.click_down)
        n = min(len(base.pulse_taps), len(sim.pulse_taps))
        self.assertGreaterEqual(n, 5)
        for a, b in zip(base.pulse_taps[:n], sim.pulse_taps[:n]):
            self.assertAlmostEqual(a, b, delta=0.02)   # the Transmuter timing does not move
        bursts = [(pt, d) for pt, d in _split_bursts(sim) if d]
        self.assertTrue(bursts)
        for pt, downs in bursts:
            L = _landing(pt)
            next_tap = L + PERIOD - 0.060 - LATENCY   # every tick (TAP_EVERY 600)
            end = min(L + 1.000, next_tap - max(0.030, 0.005 + th.PULSE_RECAPTURE_S))   # capture reserve
            self.assertLessEqual(len(downs), 8)
            self.assertLess(len(downs), 8)             # the clamp cuts the burst short
            self.assertTrue(all(d["t"] + d["ms"] / 1000.0 <= end + 1e-6 for d in downs), downs)
        self.assertTrue(any(len(d) == 5 for _pt, d in bursts), [len(d) for _pt, d in bursts])

    def test_frame_expiry_drops_late_presses(self):
        sim = _Sim(seconds=6.0, TRANSMUTE_HOLD_CLICKS=8,
                   TRANSMUTE_HOLD_CLICKS_WINDOW_MS=1000,
                   TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        bursts = [(pt, d) for pt, d in _split_bursts(sim) if d]
        self.assertTrue(bursts)
        self.assertTrue(all(len(d) < 8 for _pt, d in bursts))   # GATE_VALID_S from the pulse frame

    def test_adb_input_method_never_clicks(self):
        sim = _Sim(seconds=4.0, input_method="adb", TRANSMUTE_HOLD_CLICKS=5,
                   TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        self.assertEqual(sim.click_down, [])
        self.assertEqual(th.status(), "pulse@phase-60:tapping")

    def test_below_the_min_floor_never_clicks(self):
        sim = _Sim(seconds=4.0, floor=72, TRANSMUTE_HOLD_CLICKS=5,
                   TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        self.assertEqual(sim.click_down, [])
        sim = _Sim(seconds=4.0, floor=73, TRANSMUTE_HOLD_CLICKS=5,
                   TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        self.assertTrue(sim.click_down)

    def test_no_room_skips_without_waiting(self):
        # CodeRabbit PR #127: delay 400 past window 360 must not wait into the reserve
        waits = []
        sim = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=5, TRANSMUTE_HOLD_CLICKS_DELAY_MS=400,
                   TRANSMUTE_HOLD_TAP_EVERY_MS=600,
                   wait_fn=lambda clock, sec: (waits.append(sec), clock.__setitem__("t", clock["t"] + sec))[-1] or True)
        base = _Sim(seconds=4.0, TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        sim.run()
        self.assertEqual(sim.click_down, [])
        self.assertGreater(sim.host.clicks_skipped, 0)
        n = min(len(base.pulse_taps), len(sim.pulse_taps))
        self.assertGreaterEqual(n, 4)
        for a_, b_ in zip(base.pulse_taps[:n], sim.pulse_taps[:n]):
            self.assertAlmostEqual(a_, b_, delta=0.02)

    def test_min_floor_raised_during_the_wait_stops_the_burst(self):
        # CodeRabbit PR #127: the live minimum is re-read after the wait
        def wait_fn(clock, sec):
            clock["t"] += sec
            s.TRANSMUTE_HOLD_CLICKS_MIN_FLOOR = 80
            return True
        sim = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=5, TRANSMUTE_HOLD_TAP_EVERY_MS=600,
                   wait_fn=wait_fn).run()
        self.assertEqual(sim.click_down, [])

    def test_presses_end_by_the_window_with_the_input_gap(self):
        # CodeRabbit PR #127: the gap before each press counts against the window end
        sim = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=8, TRANSMUTE_HOLD_CLICKS_WINDOW_MS=200,
                   TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        bursts = [(pt, d) for pt, d in _split_bursts(sim) if d]
        self.assertTrue(bursts)
        for pt, downs in bursts:
            end = _landing(pt) + 0.200
            self.assertTrue(all(d["t"] + d["ms"] / 1000.0 <= end + 1e-6 for d in downs), downs)


class InterruptTest(unittest.TestCase):
    def test_busy_mid_burst_stops_it(self):
        sim = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=5, TRANSMUTE_HOLD_TAP_EVERY_MS=600)

        def busy(ignore_rainbow=False, waiters=True):
            return "action lock busy" if len(sim.click_down) >= 2 else ""
        with mock.patch.object(th, "busy", side_effect=busy):
            sim.run()
        self.assertEqual(len(sim.click_down), 2)
        self.assertEqual(sim.host.clicks_sent, 2)
        self.assertEqual(sim.host.click_bursts, 1)
        self.assertGreater(sim.host.clicks_skipped, 0)

    def test_input_wanted_mid_burst_stops_it(self):
        sim = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=5, TRANSMUTE_HOLD_TAP_EVERY_MS=600)
        sim.io.io["wanted"] = lambda: len(sim.click_down) >= 2
        sim.run()
        self.assertEqual(len(sim.click_down), 2)
        self.assertEqual(sim.host.clicks_sent, 2)
        self.assertEqual(sim.host.click_bursts, 1)

    def test_a_skipped_ptap_ends_the_burst(self):
        state = {"n": 0}

        def hook(x, y, since, ms, _n):
            if (x, y) == FIRE:
                state["n"] = 0
            elif (x, y) == MINE:
                state["n"] += 1
                if state["n"] == 3:
                    return "skipped"
            return "tapped"
        sim = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=5, TRANSMUTE_HOLD_TAP_EVERY_MS=600,
                   hook=hook).run()
        bursts = [(pt, d) for pt, d in _split_bursts(sim) if d]
        self.assertGreaterEqual(len(bursts), 2)
        for _pt, downs in bursts:
            self.assertEqual([c["result"] for c in downs], ["tapped", "tapped", "skipped"])
        self.assertEqual(sim.host.clicks_sent, 2 * len(bursts))
        self.assertEqual(sim.host.click_bursts, len(bursts))


class GateTest(unittest.TestCase):
    def _run(self, labels):
        with mock.patch("features.transmute_marks.count_icons", return_value=labels):
            return _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=5,
                        TRANSMUTE_HOLD_CLICKS_GATE="marks",
                        TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()

    def test_unmarked_frame_skips_the_burst(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
            trace = fh.name
        old = os.environ.get("OBELISK_PHASE_TRACE")
        os.environ["OBELISK_PHASE_TRACE"] = trace
        try:
            sim = self._run(2)
        finally:
            if old is None:
                os.environ.pop("OBELISK_PHASE_TRACE", None)
            else:
                os.environ["OBELISK_PHASE_TRACE"] = old
        self.assertEqual(sim.click_down, [])
        self.assertGreater(sim.host.click_gate_off, 0)
        self.assertGreater(sim.host.clicks_skipped, 0)
        self.assertEqual(th.status(), "pulse@phase-60+c5d40w360g:tapping")
        with open(trace, encoding="utf-8") as fh:
            events = [json.loads(line) for line in fh if line.strip()]
        os.unlink(trace)
        clicks = [e for e in events if e["event"] == "clicks"]
        self.assertTrue(clicks)
        self.assertEqual(clicks[0]["gate"], "marks")
        self.assertEqual(clicks[0]["labels"], 2)
        self.assertEqual(clicks[0]["reason"], "unmarked")
        self.assertEqual(clicks[0]["presses"], [])

    def test_marked_frame_clicks(self):
        sim = self._run(10)
        self.assertTrue(sim.click_down)
        self.assertEqual(sim.host.click_gate_off, 0)
        bursts = [(pt, d) for pt, d in _split_bursts(sim) if d]
        # a burst whose pulse frame ages out takes a fresh frame (its capture
        # costs one press slot), so a burst sends 4 or 5
        self.assertTrue(all(len(d) in (4, 5) for _pt, d in bursts), [len(d) for _pt, d in bursts])
        self.assertGreaterEqual(sum(1 for _pt, d in bursts if len(d) == 5), len(bursts) - 2)


class NoPulseNoClicksTest(unittest.TestCase):
    def test_a_fallback_pulse_never_clicks(self):
        with _Env(floor=76, TRANSMUTE_HOLD_CLICKS=5, TRANSMUTE_HOLD_TAP_EVERY_MS=600) as _env:
            io = _IO()
            host = th._Host()
            th.step(host, io=io.io, log=lambda m: None)
        self.assertEqual(io.sent, [("ptap", *FIRE, th.TAP_MS)])
        self.assertEqual((host.pulse_fallback, host.clicks_sent), (1, 0))

    def test_a_skipped_pulse_never_clicks(self):
        sim = _Sim(seconds=3.0, TRANSMUTE_HOLD_CLICKS=5, TRANSMUTE_HOLD_TAP_EVERY_MS=600,
                   wait_fn=lambda clock, sec: False).run()
        self.assertEqual(sim.pulse_taps, [])
        self.assertEqual(sim.click_down, [])
        self.assertGreater(sim.host.pulse_skips, 0)


class SummaryTest(unittest.TestCase):
    def test_the_summary_adds_the_clicks_line(self):
        with _Env(TRANSMUTE_HOLD_CLICKS=5):
            host = th._Host()
            host.taps = 1
            host.clicks_sent, host.click_bursts, host.clicks_skipped = 7, 2, 3
            host.summary_ts -= th.SUMMARY_EVERY_S + 1
            logs = []
            th._summary(host, host.summary_ts + th.SUMMARY_EVERY_S + 2, logs.append)
        self.assertTrue(any("clicks 7 in 2 bursts (avg 3.5/tick, 3 skipped, 0 fresh frame(s))" in m for m in logs), logs)
        self.assertEqual((host.clicks_sent, host.click_bursts, host.clicks_skipped), (0, 0, 0))

    def test_unchanged_without_clicks(self):
        with _Env():
            host = th._Host()
            host.taps = 1
            host.summary_ts -= th.SUMMARY_EVERY_S + 1
            logs = []
            th._summary(host, host.summary_ts + th.SUMMARY_EVERY_S + 2, logs.append)
        self.assertTrue(logs)
        self.assertNotIn("clicks", logs[-1])


if __name__ == "__main__":
    unittest.main()


class FastClicksTest(unittest.TestCase):
    """Owner 2026-12-20: clicks as fast as possible, filling the window up to
    the next Transmuter tap; compare with one held press."""

    def test_refresh_lets_presses_go_past_the_pulse_frame(self):
        with mock.patch.object(th, "GATE_VALID_S", 0.35):
            with mock.patch.object(th, "_click_refresh", return_value=None):
                cut = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=12, TRANSMUTE_HOLD_CLICKS_WINDOW_MS=1000,
                           TRANSMUTE_HOLD_CLICKS_RESERVE_MS=60, TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
            full = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=12, TRANSMUTE_HOLD_CLICKS_WINDOW_MS=1000,
                        TRANSMUTE_HOLD_CLICKS_RESERVE_MS=60, TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        self.assertGreater(len(full.click_down), len(cut.click_down))
        self.assertGreater(full.host.click_refreshes, 0)

    def test_an_off_mine_refresh_stops_the_burst(self):
        sim = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=12, TRANSMUTE_HOLD_CLICKS_WINDOW_MS=1000,
                   TRANSMUTE_HOLD_CLICKS_RESERVE_MS=60, TRANSMUTE_HOLD_TAP_EVERY_MS=600)
        with mock.patch.object(th, "GATE_VALID_S", 0.35):
            def refresh(io):
                return None                     # a menu on the fresh frame
            with mock.patch.object(th, "_click_refresh", side_effect=refresh):
                sim.run()
        self.assertEqual(sim.host.click_refreshes, 0)

    def test_reserve_setting_ends_the_burst_closer_to_the_next_tap(self):
        base = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=12, TRANSMUTE_HOLD_CLICKS_WINDOW_MS=1000,
                    TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        fast = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=12, TRANSMUTE_HOLD_CLICKS_WINDOW_MS=1000,
                    TRANSMUTE_HOLD_CLICKS_RESERVE_MS=60, TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        self.assertGreater(len(fast.click_down), len(base.click_down))
        for pt, downs in _split_bursts(fast):
            if downs:
                next_tap = _landing(pt) + PERIOD - 0.060 - LATENCY
                self.assertTrue(all(d["t"] + d["ms"] / 1000.0 <= next_tap - 0.060 + 1e-6 for d in downs))
        n = min(len(base.pulse_taps), len(fast.pulse_taps))
        for a_, b_ in zip(base.pulse_taps[:n], fast.pulse_taps[:n]):
            self.assertAlmostEqual(a_, b_, delta=0.02)      # the Transmuter does not move

    def test_hold_style_sends_one_long_press_over_the_window(self):
        sim = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=5, TRANSMUTE_HOLD_CLICKS_STYLE="hold",
                   TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        bursts = [(pt, d) for pt, d in _split_bursts(sim) if d]
        self.assertTrue(bursts)
        for pt, downs in bursts:
            self.assertEqual(len(downs), 1)
            end = _landing(pt) + 0.360
            self.assertGreater(downs[0]["ms"], 150)
            self.assertLessEqual(downs[0]["t"] + downs[0]["ms"] / 1000.0, end + 0.002)
        self.assertTrue(th.status().endswith("h:tapping"), th.status())

    def test_clicks_use_their_own_gap_through_cptap(self):
        calls = []
        sim = _Sim(seconds=3.0, TRANSMUTE_HOLD_CLICKS=3, TRANSMUTE_HOLD_CLICKS_GAP_MS=25,
                   TRANSMUTE_HOLD_CLICKS_PRESS_MS=22, TRANSMUTE_HOLD_TAP_EVERY_MS=600)
        ptap = sim.io.io["ptap"]
        sim.io.io["cptap"] = lambda x, y, since, ms, gap: (calls.append((ms, gap)), ptap(x, y, since, ms))[1]
        sim.io.io["click_free_at"] = lambda gap=None: 0.0
        sim.run()
        self.assertTrue(calls)
        self.assertTrue(all(c == (22, 25) for c in calls), calls[:3])
        self.assertIn("p22q25", th.status())


class FastClicksReviewTest(unittest.TestCase):
    def test_reserve_never_below_the_global_input_gap(self):
        # CodeRabbit PR #129: the Transmuter tap waits INPUT_MIN_GAP_MS after the last click
        sim = _Sim(seconds=4.0, TRANSMUTE_HOLD_CLICKS=12, TRANSMUTE_HOLD_CLICKS_WINDOW_MS=1000,
                   TRANSMUTE_HOLD_CLICKS_RESERVE_MS=10, TRANSMUTE_HOLD_CLICKS_GAP_MS=10,
                   INPUT_MIN_GAP_MS=80, TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        for pt, downs in _split_bursts(sim):
            if downs:
                next_tap = _landing(pt) + PERIOD - 0.060 - LATENCY
                self.assertTrue(all(d["t"] + d["ms"] / 1000.0 <= next_tap - 0.080 + 1e-6 for d in downs))

    def test_a_long_hold_is_capped_by_its_frame_and_never_loops(self):
        # CodeRabbit PR #129: a window past GATE_VALID_S of a fresh frame
        calls = []

        def refresh(io):
            calls.append(1)
            return io["screen"]()[1], th._mono(io)()
        with mock.patch.object(th, "GATE_VALID_S", 0.2), \
                mock.patch.object(th, "_click_refresh", side_effect=refresh):
            sim = _Sim(seconds=3.0, TRANSMUTE_HOLD_CLICKS=1, TRANSMUTE_HOLD_CLICKS_STYLE="hold",
                       TRANSMUTE_HOLD_CLICKS_WINDOW_MS=1000, TRANSMUTE_HOLD_CLICKS_RESERVE_MS=60,
                       TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        self.assertTrue(sim.click_down)
        self.assertTrue(all(d["ms"] <= 200 for d in sim.click_down), [d["ms"] for d in sim.click_down])
        self.assertLessEqual(len(calls), 2 * len(sim.pulse_taps))


    def test_a_hold_refreshes_once_to_use_the_whole_window(self):
        calls = []

        def refresh(io):
            calls.append(1)
            return io["screen"]()[1], th._mono(io)()
        with mock.patch.object(th, "GATE_VALID_S", 0.35), \
                mock.patch.object(th, "_click_refresh", side_effect=refresh):
            sim = _Sim(seconds=3.0, TRANSMUTE_HOLD_CLICKS=1, TRANSMUTE_HOLD_CLICKS_STYLE="hold",
                       TRANSMUTE_HOLD_CLICKS_WINDOW_MS=1000, TRANSMUTE_HOLD_CLICKS_RESERVE_MS=60,
                       TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        bursts = [(pt, d) for pt, d in _split_bursts(sim) if d]
        self.assertTrue(bursts)
        for pt, downs in bursts:
            next_tap = _landing(pt) + PERIOD - 0.060 - LATENCY
            d = downs[0]
            # ends at the clamp (the helper ignores the pulse's lateness
            # correction, up to a few tens of ms earlier), well past the
            # stale frame's GATE_VALID_S
            self.assertLessEqual(d["t"] + d["ms"] / 1000.0, next_tap - 0.060 + 0.002)
            self.assertGreater(d["t"] + d["ms"] / 1000.0, next_tap - 0.060 - 0.04)
            self.assertGreater(d["ms"], 250)

    def test_an_off_mine_refresh_stops_a_hold(self):
        with mock.patch.object(th, "GATE_VALID_S", 0.35), \
                mock.patch.object(th, "_click_refresh", return_value=None):
            sim = _Sim(seconds=3.0, TRANSMUTE_HOLD_CLICKS=1, TRANSMUTE_HOLD_CLICKS_STYLE="hold",
                       TRANSMUTE_HOLD_CLICKS_WINDOW_MS=1000, TRANSMUTE_HOLD_CLICKS_RESERVE_MS=60,
                       TRANSMUTE_HOLD_TAP_EVERY_MS=600).run()
        self.assertEqual(sim.click_down, [])
