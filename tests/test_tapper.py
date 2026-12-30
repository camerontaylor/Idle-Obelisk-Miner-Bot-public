"""Tap duration, compatibility and settings round trips without real ADB."""
import json
import random
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from flask import Flask
from config.user_overrides import apply_overrides_to_settings, normalize_user_settings
from test_founders import ROOT, load_module


class TapperTests(unittest.TestCase):
    def setUp(self):
        adb_stub = types.ModuleType("core.adb_helper")
        adb_stub.adb = Mock()
        with patch.dict(sys.modules, {"core.adb_helper": adb_stub}):
            self.tapper = load_module("isolated_tapper", "core/tapper.py")
        self.tapper.s = types.SimpleNamespace(
            TAP_JITTER_PX=4, TAP_HOLD_MS=100,
            TAP_HUMANIZE_ENABLED=True, TAP_HOLD_VARIANCE_PCT=30, INPUT_MIN_GAP_MS=0)
        self.tapper.random = random.Random(42)
        self.adb = adb_stub.adb

    def test_varied_holds_and_positions_stay_in_bounds(self):
        for _ in range(300):
            self.assertTrue(self.tapper.tap(100, 200))
        durations = set()
        for call in self.adb.call_args_list:
            args = call.args
            self.assertEqual(args[:3], ("shell", "input", "swipe"))
            x, y, end_x, end_y, hold = map(int, args[3:])
            self.assertTrue(96 <= x <= 104 and 196 <= y <= 204)
            self.assertEqual((x, y), (end_x, end_y))
            self.assertTrue(100 <= hold <= 130)        # never below the minimum effective press
            durations.add(hold)
        self.assertGreater(len(durations), 20)

    def test_short_or_missing_presses_send_the_minimum_effective_press(self):
        # docs/DEVELOPMENT_NOTES.md "How to click": `input tap` is ignored by the game.
        for hold in (None, 0, 1, 49, 99, 100):
            with self.subTest(hold=hold):
                self.adb.reset_mock()
                self.tapper.s.TAP_HUMANIZE_ENABLED = False
                self.assertTrue(self.tapper.tap(100, 200, jitter=0, hold_ms=hold))
                self.adb.assert_called_once_with("shell", "input", "swipe", "100", "200", "100", "200",
                                                 str(self.tapper.MIN_EFFECTIVE_PRESS_MS))

    def test_longer_holds_stay_exact(self):
        for hold in (101, 250, 1500):
            with self.subTest(hold=hold):
                self.adb.reset_mock()
                self.assertTrue(self.tapper.tap(100, 200, jitter=0, hold_ms=hold))
                self.adb.assert_called_once_with("shell", "input", "swipe", "100", "200", "100", "200",
                                                 str(hold))

    def test_a_setting_of_zero_or_any_variance_never_sends_a_plain_tap(self):
        for enabled, variance, base in ((False, 30, 100), (True, 0, 100), (True, 100, 0),
                                        (True, 100, 1), (True, 30, 250)):
            with self.subTest(enabled=enabled, variance=variance, base=base):
                self.tapper.s.TAP_HUMANIZE_ENABLED = enabled
                self.tapper.s.TAP_HOLD_VARIANCE_PCT = variance
                self.tapper.s.TAP_HOLD_MS = base
                for _ in range(30):
                    self.adb.reset_mock()
                    self.assertTrue(self.tapper.tap(10, 20, jitter=0))
                    args = self.adb.call_args.args
                    self.assertEqual(args[2], "swipe")
                    self.assertGreaterEqual(int(args[-1]), self.tapper.MIN_EFFECTIVE_PRESS_MS)
                if not enabled or not variance:
                    self.assertEqual(int(args[-1]), max(base, self.tapper.MIN_EFFECTIVE_PRESS_MS))

    def test_passive_taps_follow_the_same_rule(self):
        for hold in (None, 0, 250):
            with self.subTest(hold=hold):
                self.adb.reset_mock()
                self.tapper.s.TAP_HUMANIZE_ENABLED = False
                self.assertEqual(self.tapper.passive_tap(5, 6, 1e12, jitter=0, hold_ms=hold), "tapped")
                args = self.adb.call_args.args
                self.assertEqual(args[:3], ("shell", "input", "swipe"))
                self.assertEqual(args[-1], str(250 if hold == 250 else 100))

    def test_adb_failure_is_reported(self):
        self.adb.side_effect = RuntimeError("simulated input failure")
        self.assertFalse(self.tapper.tap(10, 20))


class FakeTouchClient:
    def __init__(self, fail_on=None):
        self.events = []          # (x, y, down)
        self.fail_on = fail_on    # index of the touch call that raises
        self.endpoint = types.SimpleNamespace(device="emulator-5554")

    def touch(self, x, y, down):
        if self.fail_on is not None and len(self.events) == self.fail_on:
            self.events.append(("fail", x, y, down))
            raise RuntimeError("DEADLINE_EXCEEDED")
        self.events.append((x, y, down))


class GrpcInputTests(unittest.TestCase):
    """INPUT_METHOD=grpc: presses, swipes, paths and holds as touch events."""

    def setUp(self):
        adb_stub = types.ModuleType("core.adb_helper")
        adb_stub.adb = Mock()
        adb_stub.get_active_device = lambda: "emulator-5554"
        self.adb_stub = adb_stub
        with patch.dict(sys.modules, {"core.adb_helper": adb_stub}):
            self.tapper = load_module("isolated_tapper_grpc", "core/tapper.py")
        self.tapper.s = types.SimpleNamespace(
            TAP_JITTER_PX=0, TAP_HOLD_MS=100, TAP_HUMANIZE_ENABLED=False,
            TAP_HOLD_VARIANCE_PCT=30, INPUT_METHOD="grpc", INPUT_MIN_GAP_MS=0)
        self.tapper.GRPC_SWIPE_STEP_S = 0.001
        self.adb = adb_stub.adb
        self.client = FakeTouchClient()
        self.emu = types.SimpleNamespace(get_client=Mock(side_effect=lambda device: self.client),
                                         disable=Mock(), generation=Mock(return_value=0),
                                         disabled_reason=Mock(return_value=None),
                                         awaiting_confirm=Mock(return_value=False),
                                         try_recover=Mock(return_value=False), confirm=Mock())
        self.tapper.emu_grpc = self.emu
        patcher = patch.dict(sys.modules, {"core.adb_helper": adb_stub})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sleeps = []
        self.tapper.time = types.SimpleNamespace(
            time=__import__("time").time, monotonic=__import__("time").monotonic,
            sleep=lambda s: self.sleeps.append(s))

    def test_a_tap_is_down_hold_up_after_the_start_up_lift(self):
        self.tapper.time.sleep = lambda s: self.client.events.append(("sleep", s))   # one timeline
        self.assertTrue(self.tapper.tap(100, 200, hold_ms=150))
        self.assertEqual([e for e in self.client.events if e[0] != "sleep" or e[1] == 0.15],
                         [(450, 800, False), (100, 200, True), ("sleep", 0.15), (100, 200, False)])
        self.tapper.time.sleep = lambda s: self.sleeps.append(s)
        self.client.events[:] = [e for e in self.client.events if e[0] != "sleep"]
        self.adb.assert_not_called()
        self.client.events.clear()
        self.assertTrue(self.tapper.tap(1, 2))                       # no second start-up lift
        self.assertEqual(self.client.events, [(1, 2, True), (1, 2, False)])

    def test_grpc_presses_use_the_per_frame_minimum_not_the_adb_one(self):
        # The game reads touch state once per frame: over gRPC a 40 ms press
        # goes out as 40 ms; only anything under GRPC_MIN_PRESS_MS is raised.
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        for hold, sent in ((None, 40), (0, 20), (5, 20), (20, 20), (40, 40), (150, 150)):
            with self.subTest(hold=hold):
                self.tapper.s.TAP_HOLD_MS = 40
                self.sleeps.clear()
                self.assertTrue(self.tapper.tap(100, 200, hold_ms=hold))
                self.assertIn(sent / 1000.0, self.sleeps)
        self.assertEqual(self.tapper.min_press_ms(), self.tapper.GRPC_MIN_PRESS_MS)
        self.tapper._grpc_input_disabled = True                  # fell back to adb: the adb floor
        self.assertEqual(self.tapper.min_press_ms(), self.tapper.MIN_EFFECTIVE_PRESS_MS)

    def test_a_grpc_press_that_falls_back_to_adb_gets_the_adb_minimum(self):
        # Review (crq #59): the hold is chosen for gRPC (40 ms) before the
        # send; gRPC failing to set up there sends it over adb, which needs 100.
        self.emu.get_client.side_effect = RuntimeError("no emulator")
        self.tapper.flight_recorder = Mock()
        self.assertTrue(self.tapper.tap(100, 200, hold_ms=40))
        self.adb.assert_called_once_with("shell", "input", "swipe", "100", "200", "100", "200",
                                         str(self.tapper.MIN_EFFECTIVE_PRESS_MS))
        self.tapper.flight_recorder.note_input.assert_called_once_with(   # what was sent
            "input", ("swipe", 100, 200, 100, 200, self.tapper.MIN_EFFECTIVE_PRESS_MS), "sent")
        self.adb.reset_mock()
        self.tapper.send_input("swipe", 450, 1000, 450, 600, 30)   # a moving swipe keeps its time
        self.adb.assert_called_once_with("shell", "input", "swipe", "450", "1000", "450", "600", "30")
        self.adb.reset_mock()
        self.tapper.send_input("swipe", 5, 6, 5, 6, -1)            # negative: adb's default, as given
        self.adb.assert_called_once_with("shell", "input", "swipe", "5", "6", "5", "6", "-1")

    def test_when_capture_gives_up_grpc_the_next_input_goes_over_adb(self):
        # 2026-12-15: capture switched to adb after gRPC's fork handlers broke
        # adb calls, input stayed on gRPC, and a later call hung with the
        # action lock held. emu_grpc.disable (screen_cache's give-up) moves input too.
        from core import emu_grpc as eg
        eg.reset()
        self.addCleanup(eg.reset)
        self.addCleanup(eg._clients.clear)                       # runs first: the fake has no close()
        eg._clients["emulator-5554"] = self.client
        self.tapper.emu_grpc = eg
        self.tapper._log = Mock()
        with patch.object(eg, "_blocked", return_value=False):
            self.assertTrue(self.tapper.tap(100, 200, hold_ms=40))
            self.adb.assert_not_called()                         # still gRPC
            eg.disable("gRPC capture gave up (capture)")
            self.assertTrue(self.tapper.tap(100, 200, hold_ms=40))
        self.assertEqual(self.tapper.input_method(), "adb")
        self.adb.assert_called_once_with("shell", "input", "swipe", "100", "200", "100", "200",
                                         str(self.tapper.MIN_EFFECTIVE_PRESS_MS))
        self.assertIn("capture gave up", self.tapper._log.call_args.args[0])

    def test_a_swipe_moves_along_the_line_and_lifts_at_the_end(self):
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        # the first: the DOWN (last_down_at), the last: the lift time (INPUT_MIN_GAP_MS)
        clock = iter([0.0, 0.0, 0.0, 0.05, 0.1, 0.2, 0.2])
        self.tapper.time.monotonic = lambda: next(clock)
        self.tapper.send_input("swipe", 450, 1000, 450, 600, 200)
        ev = self.client.events
        self.assertEqual(ev[0], (450, 1000, True))
        self.assertEqual(ev[1:4], [(450, 1000, True), (450, 900, True), (450, 800, True)])
        self.assertEqual(ev[-2:], [(450, 600, True), (450, 600, False)])
        self.adb.assert_not_called()

    def test_a_newly_active_device_gets_its_own_start_up_lift(self):
        self.assertTrue(self.tapper.tap(1, 2))
        self.assertTrue(self.tapper.tap(1, 2))                       # same device: one lift only
        self.assertEqual(self.client.events.count((450, 800, False)), 1)
        self.adb_stub.get_active_device = lambda: "emulator-5556"
        self.client.events.clear()
        self.assertTrue(self.tapper.tap(3, 4))
        self.assertEqual(self.client.events[0], (1, 2, False))      # lift at the last position
        self.assertEqual(self.client.events[1:], [(3, 4, True), (3, 4, False)])

    def test_a_device_switch_mid_hold_still_lifts_the_first_finger(self):
        # Reviews: DOWN on A, then the active device becomes B; the UP still
        # goes to A, and B is not touched (only a new gesture resolves B).
        a, b = FakeTouchClient(), FakeTouchClient()
        clients = {"emulator-5554": a, "emulator-5556": b}
        self.emu.get_client.side_effect = lambda device: clients[device]
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        device = ["emulator-5554"]
        self.adb_stub.get_active_device = lambda: device[0]

        def stop():
            device[0] = "emulator-5556"                         # switch while A's finger is down
            return True
        result, _, _ = self.tapper.hold_until(300, 400, 1e12, stop=stop, max_s=5, jitter=0)
        self.assertEqual(a.events, [(300, 400, True), (300, 400, False)])   # lifted on A
        self.assertEqual(result, "held")
        self.assertEqual(b.events, [])
        self.adb.assert_not_called()
        self.assertTrue(self.tapper.tap(5, 6))                             # the next gesture uses B
        self.assertEqual(b.events, [(300, 400, False), (5, 6, True), (5, 6, False)])

    def test_keyevents_stay_on_adb(self):
        self.tapper.send_input("keyevent", "4")
        self.adb.assert_called_once_with("shell", "input", "keyevent", "4")
        self.assertEqual(self.client.events, [])

    def test_a_failed_press_is_lifted_reported_and_never_resent_over_adb(self):
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        self.client.fail_on = 1                                     # the lift fails
        self.assertFalse(self.tapper.tap(100, 200))
        self.assertEqual(self.client.events[:2], [(100, 200, True), ("fail", 100, 200, False)])
        self.assertEqual(self.client.events[-1], (100, 200, False))  # the switch's gRPC lift
        self.assertEqual([c.args for c in self.adb.call_args_list],
                         [("shell", "input", "motionevent", "UP", "100", "200")])
        self.assertEqual(self.adb.call_args.kwargs, {"device": "emulator-5554"})   # the DOWN's emulator
        self.assertEqual(self.tapper.input_method(), "adb")
        self.adb.reset_mock()
        self.assertTrue(self.tapper.tap(5, 6))                      # later presses use adb
        self.assertEqual(self.adb.call_args.args[:3], ("shell", "input", "swipe"))

    def test_a_failed_first_down_is_lifted_both_ways_and_never_resent(self):
        # The DOWN call failed but may have landed: lift it, report, stay off gRPC.
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        self.client.fail_on = 0
        self.assertFalse(self.tapper.tap(100, 200))
        self.assertEqual(self.client.events, [("fail", 100, 200, True), (100, 200, False)])
        self.assertEqual([c.args for c in self.adb.call_args_list],
                         [("shell", "input", "motionevent", "UP", "100", "200")])
        self.assertEqual(self.tapper.input_method(), "adb")

    def test_a_failed_gesture_gets_the_adb_up_even_after_its_grpc_lift(self):
        # CodeRabbit queue: a move fails mid-swipe, the swipe's own gRPC lift
        # succeeds; the gesture still ends with the documented adb UP there.
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        self.client.fail_on = 1                                     # the first move fails
        with self.assertRaises(RuntimeError):
            self.tapper.send_input("swipe", 450, 1000, 450, 600, 200)
        self.assertIsNone(self.tapper._grpc_down)                   # the finally lift worked
        x, y = self.tapper._grpc_last_xy
        self.assertEqual([(c.args, c.kwargs) for c in self.adb.call_args_list],   # the UP only,
                         [(("shell", "input", "motionevent", "UP", str(x), str(y)),  # no replay
                           {"device": "emulator-5554"})])

    def test_a_setup_failure_sends_no_adb_up(self):
        self.emu.get_client.side_effect = RuntimeError("no discovery file")
        self.tapper._grpc_client()
        self.adb.assert_not_called()

    def test_hold_time_starts_after_the_target_on_the_monotonic_clock(self):
        clock = [100.0]
        self.tapper.time.monotonic = lambda: clock[0]

        touch = self.client.touch

        def slow_start_up_lift(x, y, down):
            if (x, y, down) == (450, 800, False):
                clock[0] += 3.0                                      # the start-up lift takes 3 s
            touch(x, y, down)                                        # the DOWN does not move it
        self.client.touch = slow_start_up_lift

        def stop():
            clock[0] += 1.0
            return True
        result, held, why = self.tapper.hold_until(300, 400, 1e12, stop=stop, max_s=2, jitter=0)
        self.assertEqual((result, why), ("held", "stop"))           # not "max": setup is no hold time
        self.assertEqual(held, 1.0)

    def test_a_switch_without_a_finger_down_sends_no_lift(self):
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        self.assertTrue(self.tapper.tap(1, 2))                       # pressed and lifted
        self.adb.reset_mock()
        self.client.events.clear()
        self.tapper._grpc_switch_to_adb("test")
        self.assertEqual(self.client.events, [])
        self.adb.assert_not_called()

    def test_a_hold_whose_grpc_lift_keeps_failing_reports_failure(self):
        # CodeRabbit: an adb UP does not free the emulator's gRPC touch slot.
        self.tapper._grpc_lifted_devices.add("emulator-5554")

        class LiftFails(FakeTouchClient):
            def touch(self, x, y, down):
                self.events.append((x, y, down))
                if not down:
                    raise RuntimeError("UNAVAILABLE")
        self.client = LiftFails()
        result, _, _ = self.tapper.hold_until(300, 400, 1e12, stop=lambda: True, max_s=5, jitter=0)
        self.assertEqual(result, "failed")
        lifts = [e for e in self.client.events if e == (300, 400, False)]
        # the UP, the switch's retries, then _lift's retry through the same client
        self.assertEqual(len(lifts), 1 + self.tapper.GRPC_LIFT_ATTEMPTS + 1)
        self.assertIn(("shell", "input", "motionevent", "UP", "300", "400"),
                      [c.args for c in self.adb.call_args_list])

    def test_an_adb_hold_is_judged_by_its_own_down_and_up(self):
        # CodeRabbit queue: a stale gRPC finger of an earlier hold (its lift
        # failed 3x) must not make every later adb hold report "failed".
        self.tapper._grpc_input_disabled = True
        self.tapper._grpc_down = (FakeTouchClient(), 1, 2, "emulator-5554")
        result, _, _ = self.tapper.hold_until(300, 400, 1e12, stop=lambda: True, max_s=5, jitter=0)
        self.assertEqual(result, "held")
        self.assertEqual([(c.args[3], c.kwargs) for c in self.adb.call_args_list],
                         [("DOWN", {"device": "emulator-5554"}), ("UP", {"device": "emulator-5554"})])

    def test_every_release_retry_of_a_hold_targets_the_down_device(self):
        # CodeRabbit queue: after the gRPC UP fails and the device changes,
        # the adb UP retries still go to the emulator that got the DOWN.
        self.tapper._grpc_lifted_devices.add("emulator-5554")

        class LiftFails(FakeTouchClient):
            def touch(self, x, y, down):
                self.events.append((x, y, down))
                if not down:
                    raise RuntimeError("UNAVAILABLE")
        self.client = LiftFails()
        self.adb.side_effect = [RuntimeError("offline"), None, None]   # switch's UP fails, retry lands

        def stop():
            self.adb_stub.get_active_device = lambda: "emulator-5556"
            return True
        result, _, _ = self.tapper.hold_until(300, 400, 1e12, stop=stop, max_s=5, jitter=0)
        self.assertEqual(result, "failed")                       # the gRPC slot still holds it
        ups = [c for c in self.adb.call_args_list if c.args[3:4] == ("UP",)]
        self.assertGreaterEqual(len(ups), 2)
        self.assertTrue(all(c.kwargs == {"device": "emulator-5554"} for c in ups))

    def test_a_hold_retry_lifts_through_its_grpc_client_after_the_switch(self):
        # CodeRabbit queue: the gRPC UP and the switch's retries fail, then
        # _lift's retry goes through the hold's own client again and works.
        self.tapper._grpc_lifted_devices.add("emulator-5554")

        class LiftWorksLater(FakeTouchClient):
            def touch(self, x, y, down):
                self.events.append((x, y, down))
                lifts = sum(1 for e in self.events if e == (x, y, False))
                if not down and lifts <= 1 + 3:
                    raise RuntimeError("UNAVAILABLE")
        self.client = LiftWorksLater()
        result, _, _ = self.tapper.hold_until(300, 400, 1e12, stop=lambda: True, max_s=5, jitter=0)
        self.assertEqual(result, "held")
        self.assertIsNone(self.tapper._grpc_down)
        self.assertEqual(self.tapper.input_method(), "adb")            # new gestures stay on adb
        self.assertEqual(self.client.events.count((300, 400, True)), 1)  # the DOWN is never replayed

    def test_a_negative_swipe_duration_is_300_ms_like_input_swipe(self):
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        self.tapper.send_input("swipe", 450, 1000, 450, 1000, -1)
        self.assertIn(0.3, self.sleeps)

    def test_a_swipe_duration_outside_int32_goes_to_adb(self):
        self.tapper.send_input("swipe", 1, 2, 3, 4, 2**31)
        self.adb.assert_called_once_with("shell", "input", "swipe", "1", "2", "3", "4", str(2**31))
        self.assertEqual(self.client.events, [])

    def test_a_zero_duration_swipe_lifts_at_the_end_without_an_extra_move(self):
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        self.tapper.send_input("swipe", 450, 1000, 450, 600, 0)
        self.assertEqual(self.client.events, [(450, 1000, True), (450, 600, False)])

    def test_integer_strings_follow_javas_parse_int(self):
        self.assertEqual(self.tapper._int_args(["+5", "-3", "200"]), [5, -3, 200])
        for bad in (" 200", "1_000", "2e2", "200.0", "", "9" * 100, "9" * 5000, str(2**31)):
            with self.subTest(value=bad[:20]):
                self.assertIsNone(self.tapper._int_args([bad]))
        self.assertIsNone(self.tapper._int_args([10**100]))          # an int coordinate too
        self.assertEqual(self.tapper._int_args([str(-2**31)]), [-2**31])

    def test_a_float_duration_goes_to_adb_like_input_swipe_parses_it(self):
        self.tapper.send_input("swipe", 450.0, 1000, 450, 600, 100.0)   # integral coordinates are fine
        self.adb.assert_called_once_with("shell", "input", "swipe", "450.0", "1000", "450", "600", "100.0")
        self.assertEqual(self.client.events, [])

    def test_a_path_with_a_point_outside_int32_goes_to_adb_whole(self):
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        self.tapper.path([(10, 20, 50), (2**31, 20, 50)], jitter=0)
        self.assertEqual(self.client.events, [])                        # no partial gRPC gesture
        script = " ".join(str(a) for a in self.adb.call_args_list[0].args)
        self.assertIn("motionevent DOWN 10 20", script)                  # the whole path over adb
        self.assertIn(f"motionevent UP {2**31} 20", script)
        self.assertEqual(self.tapper.input_method(), "grpc")

    def test_a_hold_outside_int32_goes_to_adb(self):
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        self.tapper.hold_until(2**31, 400, 1e12, stop=lambda: True, max_s=5, jitter=0)
        self.assertEqual(self.client.events, [])
        self.assertEqual([c.args[3] for c in self.adb.call_args_list], ["DOWN", "UP"])

    def test_a_fractional_swipe_goes_to_adb_unchanged_and_keeps_grpc(self):
        self.tapper.send_input("swipe", "450.5", 1000, 450, 600, 200)
        self.adb.assert_called_once_with("shell", "input", "swipe", "450.5", "1000", "450", "600", "200")
        self.assertEqual(self.client.events, [])                        # no gRPC setup, no UP
        self.assertEqual(self.tapper.input_method(), "grpc")

    def test_a_retried_grpc_lift_that_succeeds_releases_the_hold(self):
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        self.client = FakeTouchClient(fail_on=1)                            # only the first UP fails
        result, _, _ = self.tapper.hold_until(300, 400, 1e12, stop=lambda: True, max_s=5, jitter=0)
        self.assertEqual(result, "held")
        self.assertIsNone(self.tapper._grpc_down)

    def test_unavailable_grpc_falls_back_to_adb_before_anything_was_sent(self):
        self.emu.get_client.side_effect = RuntimeError("no discovery file")
        self.assertTrue(self.tapper.tap(100, 200))
        self.adb.assert_called_once_with("shell", "input", "swipe", "100", "200", "100", "200", "100")
        self.assertEqual(self.tapper.input_method(), "adb")

    def test_input_returns_to_grpc_only_after_a_confirmed_recovery(self):
        # Owner 2026-12-22: input follows capture back, at a new gesture, no finger down.
        self.emu.get_client.side_effect = RuntimeError("no discovery file")
        self.assertTrue(self.tapper.tap(100, 200))
        self.emu.disable.assert_called_once()                       # capture falls back with it
        self.assertEqual(self.tapper.input_method(), "adb")
        self.emu.get_client.side_effect = lambda device: self.client
        self.emu.disabled_reason.return_value = "gRPC input failed"
        self.emu.generation.return_value = 1
        self.assertTrue(self.tapper.tap(100, 200))                  # still disabled: adb
        self.assertEqual(self.tapper.input_method(), "adb")
        self.emu.disabled_reason.return_value = None
        self.tapper._grpc_down = (self.client, 1, 1, "emulator-5554")
        self.tapper._maybe_resume_grpc()
        self.assertEqual(self.tapper.input_method(), "adb")         # a finger down: wait
        self.tapper._grpc_down = None
        adb_calls = self.adb.call_count
        self.assertTrue(self.tapper.tap(100, 200))
        self.assertEqual(self.tapper.input_method(), "grpc")
        self.assertEqual(self.adb.call_count, adb_calls)            # this tap went over gRPC
        self.assertEqual(self.client.events[0][2], False)           # the start-up lift again first
        self.assertIn((100, 200, True), self.client.events)

    def test_an_unconfirmed_recovery_keeps_input_on_adb(self):
        # CodeRabbit, PR #135: also when this process's input never saw the fallback.
        self.emu.awaiting_confirm.return_value = True
        self.assertEqual(self.tapper.input_method(), "adb")
        self.emu.awaiting_confirm.return_value = False
        self.assertEqual(self.tapper.input_method(), "grpc")

    def test_input_recovers_itself_when_capture_is_not_grpc(self):
        # CodeRabbit, PR #135: no capture audit runs, so a health check confirms.
        self.tapper.s.SCREENSHOT_CAPTURE_METHOD = "exec_out"
        self.emu.get_client.side_effect = RuntimeError("no discovery file")
        self.assertTrue(self.tapper.tap(100, 200))
        self.assertEqual(self.tapper.input_method(), "adb")
        self.emu.get_client.side_effect = lambda device: self.client
        self.emu.disabled_reason.return_value = "gRPC input failed"

        def recover(device):
            self.emu.disabled_reason.return_value = None
            return True

        def confirm():
            self.emu.generation.return_value = 1
        self.emu.try_recover.side_effect = recover
        self.emu.confirm.side_effect = confirm
        self.assertTrue(self.tapper.tap(100, 200))
        self.emu.try_recover.assert_called_once_with("emulator-5554")
        self.assertEqual(self.tapper.input_method(), "grpc")
        self.assertIn((100, 200, True), self.client.events)

    def test_passive_tap_and_path_use_grpc(self):
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        self.assertEqual(self.tapper.passive_tap(5, 6, 1e12, jitter=0), "tapped")
        self.assertEqual(self.client.events, [(5, 6, True), (5, 6, False)])
        self.client.events.clear()
        self.assertTrue(self.tapper.path([(10, 10, 50), (20, 30, 0), (40, 50, 20)], jitter=0))
        self.assertEqual(self.client.events, [(10, 10, True), (20, 30, True), (40, 50, True),
                                              (40, 50, False)])
        self.adb.assert_not_called()

    def test_hold_until_presses_and_lifts_over_grpc(self):
        self.tapper._grpc_lifted_devices.add("emulator-5554")
        result, _, why = self.tapper.hold_until(300, 400, 1e12, stop=lambda: True, max_s=5, jitter=0)
        self.assertEqual((result, why), ("held", "stop"))
        self.assertEqual(self.client.events, [(300, 400, True), (300, 400, False)])
        self.adb.assert_not_called()

    def test_the_replay_sink_stays_ahead_of_the_backend(self):
        sink = Mock()
        self.tapper.set_input_sink(sink)
        self.addCleanup(self.tapper.set_input_sink, None)
        self.assertTrue(self.tapper.tap(1, 2))
        sink.assert_called_once()
        self.emu.get_client.assert_not_called()


class InputGapTests(unittest.TestCase):
    """INPUT_MIN_GAP_MS: a touch waits out the gap since the last lift (the
    game dropped a tap sent at once after the drone toggle, 2026-12-13)."""

    def setUp(self):
        GrpcInputTests.setUp(self)      # the gRPC fixture, without its tests
        self.tapper.s.INPUT_MIN_GAP_MS = 120
        self.clock = [1000.0]
        self.tapper.time = types.SimpleNamespace(
            time=__import__("time").time, monotonic=lambda: self.clock[0],
            sleep=lambda s: (self.sleeps.append(s), self.clock.__setitem__(0, self.clock[0] + s)))
        self.tapper._last_lift = 0.0

    def gap_sleeps(self):
        return [round(x, 3) for x in self.sleeps if round(x, 3) not in (0.0, 0.1)]   # the press and path dwells

    def test_next_free_at_matches_what_pace_would_wait(self):
        self.tapper._last_lift = 1000.0
        self.assertAlmostEqual(self.tapper.next_free_at(), 1000.12)     # gRPC
        self.tapper.s.INPUT_MIN_GAP_MS = 0
        self.assertEqual(self.tapper.next_free_at(), 0.0)               # gap off
        self.tapper.s.INPUT_MIN_GAP_MS = 120
        self.tapper._input_sink = lambda *a: None                        # replay / test sink: no pacing
        self.assertEqual(self.tapper.next_free_at(), 0.0)
        self.tapper._input_sink = None
        self.tapper.s.INPUT_METHOD = "adb"
        self.assertEqual(self.tapper.next_free_at(), 0.0)               # adb never paces

    def test_a_passive_tap_can_carry_its_own_gap(self):
        # pulse clicks (TRANSMUTE_HOLD_CLICKS_GAP_MS): a shorter gap for that touch only
        self.tapper.tap(10, 10, hold_ms=100)
        self.assertEqual(self.tapper.passive_tap(20, 20, since_ts=1e12, hold_ms=100, gap_ms=25), "tapped")
        self.tapper.tap(30, 30, hold_ms=100)
        self.assertEqual(self.gap_sleeps(), [0.025, 0.12])
        self.tapper._last_lift = 1000.0
        self.assertAlmostEqual(self.tapper.next_free_at(25), 1000.025)
        self.assertAlmostEqual(self.tapper.next_free_at(0), 1000.12)    # 0 = INPUT_MIN_GAP_MS

    def test_the_down_time_is_the_callers_own(self):
        """Another sender touches between the tap's return and the question."""
        import threading
        self.assertEqual(self.tapper.last_down_at(), 0.0)
        self.tapper.passive_tap(1, 2, since_ts=1e12)
        own = self.tapper.last_down_at()
        self.assertGreater(own, 0.0)
        other = []

        def sender():
            self.tapper.passive_tap(3, 4, since_ts=1e12)
            other.append(self.tapper.last_down_at())
        thread = threading.Thread(target=sender)
        thread.start()
        thread.join()
        self.assertGreater(other[0], own)
        self.assertEqual(self.tapper.last_down_at(), own)

    def test_input_busy_sees_the_gate_held_or_waited_for(self):
        for method in ("grpc", "adb"):
            with self.subTest(method=method):
                self.tapper.s.INPUT_METHOD = method
                self.assertFalse(self.tapper.input_busy())               # free
                with self.tapper._input_lock:
                    self.assertTrue(self.tapper.input_busy())            # held
                self.tapper._waiters = 1
                self.assertTrue(self.tapper.input_busy())                # queued
                self.tapper._waiters = 0

    def test_back_to_back_taps_wait_out_the_gap(self):
        self.assertTrue(self.tapper.tap(10, 10, hold_ms=100))
        self.assertEqual(self.gap_sleeps(), [])
        self.assertTrue(self.tapper.tap(20, 20, hold_ms=100))
        self.assertEqual(self.gap_sleeps(), [0.12])

    def test_only_the_remainder_is_waited(self):
        self.tapper.tap(10, 10, hold_ms=100)
        self.clock[0] += 0.05
        self.tapper.tap(20, 20, hold_ms=100)
        self.assertEqual(self.gap_sleeps(), [0.07])

    def test_no_wait_after_the_gap_has_passed_or_when_off(self):
        self.tapper.tap(10, 10, hold_ms=100)
        self.clock[0] += 0.2
        self.tapper.tap(20, 20, hold_ms=100)
        self.tapper.s.INPUT_MIN_GAP_MS = 0
        self.tapper.tap(30, 30, hold_ms=100)
        self.assertEqual(self.gap_sleeps(), [])

    def test_passive_taps_paths_and_holds_are_paced_too(self):
        self.tapper.tap(10, 10, hold_ms=100)
        self.assertEqual(self.tapper.passive_tap(20, 20, since_ts=1e12, hold_ms=100), "tapped")
        self.assertTrue(self.tapper.path([(30, 30, 0), (40, 40, 0)], jitter=0))
        result, _, why = self.tapper.hold_until(50, 50, since_ts=1e12, stop=lambda: True, max_s=1)
        self.assertEqual((result, why), ("held", "stop"))
        self.tapper.tap(60, 60, hold_ms=100)
        self.assertEqual(self.gap_sleeps(), [0.12] * 4)

    def test_a_failed_press_still_counts_as_a_lift(self):
        self.tapper._send_input_command = Mock(side_effect=RuntimeError("down"))
        self.assertFalse(self.tapper.tap(10, 10, hold_ms=100))
        self.tapper._send_input_command = Mock()
        self.tapper.tap(20, 20, hold_ms=100)
        self.assertEqual(self.gap_sleeps(), [0.12])

    def test_a_failed_hold_press_still_counts_as_a_lift(self):
        real = self.tapper._touch

        def failing_down(x, y, down, target):
            if down:
                raise RuntimeError("down")
            return real(x, y, down, target)
        with patch.object(self.tapper, "_touch", side_effect=failing_down):
            result, _, _ = self.tapper.hold_until(50, 50, since_ts=1e12, stop=lambda: True, max_s=1)
        self.assertEqual(result, "failed")
        self.tapper.tap(20, 20, hold_ms=100)
        self.assertEqual(self.gap_sleeps(), [0.12])

    def test_adb_input_is_never_paced(self):
        self.tapper.s.INPUT_METHOD = "adb"
        for _ in range(3):
            self.tapper.tap(10, 10, hold_ms=100)
        self.tapper.passive_tap(20, 20, since_ts=1e12, hold_ms=100)
        self.assertEqual(self.gap_sleeps(), [])
        self.assertEqual(self.adb.call_count, 4)

    def test_the_replay_sink_is_never_paced(self):
        self.tapper.set_input_sink(lambda kind, args: None)
        self.addCleanup(self.tapper.set_input_sink, None)
        for _ in range(3):
            self.tapper.tap(10, 10, hold_ms=100)
        self.assertEqual(self.sleeps, [])


class TapSettingsTests(unittest.TestCase):
    def test_grpc_settings_validation(self):
        self.assertEqual(normalize_user_settings({"tapping": {"INPUT_METHOD": "grpc"}}),
                         {"tapping": {"INPUT_METHOD": "grpc"}})
        for section, key, value in (("tapping", "INPUT_METHOD", "fast"),
                                    ("adb", "EMULATOR_GRPC_DISCOVERY_FILE", "a\x00b"),
                                    ("adb", "EMULATOR_GRPC_DISCOVERY_FILE", 5),
                                    ("screenshot_capture", "SCREENSHOT_CAPTURE_METHOD", "ftp")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                normalize_user_settings({section: {key: value}})

    def test_invalid_values_rejected(self):
        for key, value in (("TAP_HUMANIZE_ENABLED", 1), ("TAP_HOLD_MS", -1),
                           ("TAP_HOLD_MS", 2001), ("TAP_HOLD_MS", 1.5),
                           ("TAP_HOLD_VARIANCE_PCT", 101),
                           ("TAP_HOLD_VARIANCE_PCT", float("nan")),
                           ("TAP_JITTER_PX", -1), ("TAP_JITTER_PX", 101),
                           ("INPUT_MIN_GAP_MS", -1), ("INPUT_MIN_GAP_MS", 1001), ("INPUT_MIN_GAP_MS", 1.5)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                normalize_user_settings({"tapping": {key: value}})

    def test_a_saved_zero_press_loads_and_keeps_every_other_override(self):
        from config.user_overrides import load_user_settings
        saved = {"tapping": {"TAP_HOLD_MS": 0, "TAP_JITTER_PX": 7}}
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "config").mkdir()
            (Path(d) / "config" / "user_settings.json").write_text(json.dumps(saved))
            self.assertEqual(load_user_settings(Path(d)), saved)

    def test_old_configs_need_no_migration(self):
        self.assertEqual(normalize_user_settings({"freebies": {"FREEBIES_TAP_JITTER_PX": 7}}),
                         {"freebies": {"FREEBIES_TAP_JITTER_PX": 7}})

    def test_api_save_read_and_runtime_application(self):
        api = load_module("tap_config_api", "web/config_api.py")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        values = dict(TAP_HUMANIZE_ENABLED=False, TAP_HOLD_MS=120,
                      TAP_HOLD_VARIANCE_PCT=25, TAP_JITTER_PX=6, INPUT_METHOD="grpc",
                      INPUT_MIN_GAP_MS=80)
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            root = Path(folder)
            (root / "config").mkdir()
            with patch.object(api, "BASE_DIR", root), patch.object(api, "_push_log"):
                client = app.test_client()
                defaults = client.get("/api/config/settings")
                self.assertEqual(defaults.status_code, 200)
                self.assertIn("TAP_HUMANIZE_ENABLED", defaults.json["tapping"])
                response = client.post("/api/config/settings/patch", json={"tapping": values})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json["apply"], "restart")
                self.assertEqual(client.get("/api/config/settings").json["tapping"], values)
                runtime = {}
                apply_overrides_to_settings(runtime, {"tapping": values})
                self.assertEqual(runtime, values)
