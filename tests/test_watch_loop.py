"""features/watch_loop.py: one always-running frame loop."""
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import config.app_state as state
from core import frames
from features import stars, watch_loop


class WatchLoopTest(unittest.TestCase):
    def setUp(self):
        self.img = np.full((1600, 900, 3), 40, np.uint8)
        for name, value in (("_latest", None), ("_off_mine_ts", 0.0)):
            p = patch.object(frames, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.get_screen = patch.object(watch_loop, "get_screen", return_value=(self.img, 900, 1600))
        self.get_screen_mock = self.get_screen.start()
        self.addCleanup(self.get_screen.stop)
        self.on_frame = patch.object(watch_loop.watch_list, "run")
        self.on_frame_mock = self.on_frame.start()
        self.addCleanup(self.on_frame.stop)
        self.expire = patch.object(watch_loop.action_hold, "expire")
        self.expire_mock = self.expire.start()
        self.addCleanup(self.expire.stop)
        self.on_mine = patch.object(watch_loop.floors, "on_mine", return_value=True)
        self.on_mine_mock = self.on_mine.start()
        self.addCleanup(self.on_mine.stop)
        watch_loop._hurry_evt.clear()
        self.addCleanup(watch_loop._hurry_evt.clear)

    def test_tick_captures_publishes_and_runs_the_consumer(self):
        with patch.object(watch_loop.time, "time", side_effect=[100.0, 100.1, 100.2]):
            wait = watch_loop.tick()
        self.assertAlmostEqual(wait, watch_loop.PERIOD_S - 0.2)
        self.get_screen_mock.assert_called_once_with(watch_loop.SLOT, max_age=0.0, force=True, color=True)
        gray = cv2.cvtColor(self.img, cv2.COLOR_BGR2GRAY)
        self.on_mine_mock.assert_called_once()
        self.assertTrue(np.array_equal(self.on_mine_mock.call_args.args[0], gray))
        frame = frames.latest()
        self.assertIsNotNone(frame)
        self.assertIs(frame.img, self.img)
        self.assertEqual((frame.before, frame.ts, frame.on_mine), (100.0, 100.1, True))
        self.assertTrue(np.array_equal(frame.gray, gray))
        self.assertFalse(frame.img.flags.writeable, "consumers share a read-only image")
        self.on_frame_mock.assert_called_once_with(frame)
        self.expire_mock.assert_called_once_with()

    def test_emulator_restart_stops_the_capture(self):
        with patch.object(state, "emulator_restarting", True):
            wait = watch_loop.tick()
        self.assertEqual(wait, 2.0)
        self.get_screen_mock.assert_not_called()
        self.on_frame_mock.assert_called_once_with(None)
        self.assertIsNone(frames.latest())
        self.expire_mock.assert_called_once_with()

    def test_failed_capture_publishes_nothing_and_retries_in_two_seconds(self):
        self.get_screen_mock.return_value = (None, 0, 0)
        wait = watch_loop.tick()
        self.assertEqual(wait, 2.0)
        self.on_frame_mock.assert_called_once_with(None)
        self.assertIsNone(frames.latest())
        self.expire_mock.assert_called_once_with()

    def test_frames_are_published_while_paused_or_with_stars_off(self):
        with patch.object(state, "automation_paused", True), \
                patch.object(state, "star_catcher_enabled", False), \
                patch.object(state, "game_running", False):
            watch_loop.tick()
        self.assertIsNotNone(frames.latest())
        self.assertEqual(frames.latest().img.ndim, 3)
        self.on_frame_mock.assert_called_once()

    def test_after_an_emulator_restart_a_frame_is_offered_while_game_is_not_running(self):
        with patch.object(state, "emulator_restarting", True):
            self.assertEqual(watch_loop.tick(), 2.0)
        self.on_frame_mock.assert_called_once_with(None)
        self.on_frame_mock.reset_mock()
        with patch.object(state, "emulator_restarting", False), \
                patch.object(state, "game_running", False):
            watch_loop.tick()
        self.assertIsNotNone(frames.latest())
        self.on_frame_mock.assert_called_once_with(frames.latest())

    def test_hurry_asks_for_the_next_frame_at_once(self):
        def consumer(_frame):
            watch_loop.hurry()

        self.on_frame_mock.side_effect = consumer
        wait = watch_loop.tick()
        self.assertEqual(wait, 0.0)
        self.assertFalse(watch_loop._hurry_evt.is_set())

    def test_an_error_in_the_consumer_is_logged_and_retried(self):
        self.on_frame_mock.side_effect = RuntimeError("boom")
        with patch.object(watch_loop, "bot_log") as log:
            wait = watch_loop.tick()
        self.assertEqual(wait, 2.0)
        self.assertIsNotNone(frames.latest())
        self.assertIn("error", log.call_args.args[0])
        self.assertIn("boom", log.call_args.args[0])


class WatchLoopNoFrameHoldTest(unittest.TestCase):
    """A pass without a frame still reaches the consumer, so a live rainbow
    hold releases the action lock at once (review PR #136)."""

    def setUp(self):
        for name, value in (("_latest", None), ("_off_mine_ts", 0.0)):
            p = patch.object(frames, name, value)
            p.start()
            self.addCleanup(p.stop)
        # A failed capture has a recent frame behind it; the long-gap rule
        # must not mistake it for a game that stopped.
        p = patch.object(frames, "age", return_value=0.43)
        p.start()
        self.addCleanup(p.stop)
        for name, value in (("star_catcher_enabled", True),
                            ("automation_paused", False),
                            ("emulator_restarting", False),
                            ("game_running", True)):
            p = patch.object(state, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.get_screen = patch.object(watch_loop, "get_screen")
        self.get_screen_mock = self.get_screen.start()
        self.addCleanup(self.get_screen.stop)
        self.host = patch.object(stars, "_host", stars._Host())
        self.host.start()
        self.addCleanup(self.host.stop)
        from features import action_hold
        self.action_hold = action_hold
        self.lock = state.ingame_action_lock
        self.addCleanup(self._free)

    def _free(self):
        if self.action_hold.holder():
            self.action_hold._clear()
        if self.lock.locked():
            self.lock.release()

    def _live_hold(self):
        host = stars._host
        self.assertTrue(self.action_hold.try_hold(stars.HOLD_OWNER, 5.0))
        host.hold = {"since": 100.0, "phase": "confirming", "locked": True, "mode": "rainbow"}
        host.frame_ts = 99.0
        host.stream.frames.append(object())
        host.stream.tracks.append(
            stars.Track(1, 0.0, {"px": 100, "py": 200, "vx": 0, "vy": 0}))
        self.assertTrue(self.lock.locked())

    def _assert_released(self, status):
        self.assertFalse(self.lock.locked())
        self.assertIsNone(self.action_hold.holder())
        host = stars._host
        self.assertIsNone(host.hold)
        self.assertEqual(list(host.stream.frames), [])
        self.assertEqual(host.stream.tracks, [])
        self.assertIsNone(host.frame_ts)
        self.assertEqual(state.star_catcher_status, status)

    def test_failed_capture_ends_a_live_hold(self):
        self.get_screen_mock.return_value = (None, 0, 0)
        self._live_hold()
        self.assertEqual(watch_loop.tick(), 2.0)
        self._assert_released("no screenshot")

    def test_get_screen_exception_ends_a_live_hold(self):
        self.get_screen_mock.side_effect = RuntimeError("capture failed")
        self._live_hold()
        with patch.object(watch_loop, "bot_log") as log:
            self.assertEqual(watch_loop.tick(), 2.0)
        self.assertIn("capture failed", log.call_args.args[0])
        self._assert_released("no screenshot")

    def test_error_while_preparing_the_frame_ends_a_live_hold(self):
        self.get_screen_mock.return_value = (np.zeros((1600, 900, 3), np.uint8), 900, 1600)
        self._live_hold()
        with patch.object(watch_loop.floors, "on_mine", side_effect=RuntimeError("bad frame")), \
                patch.object(watch_loop, "bot_log"):
            self.assertEqual(watch_loop.tick(), 2.0)
        self.assertIsNone(frames.latest())
        self._assert_released("no screenshot")

    def test_emulator_restart_ends_a_live_hold(self):
        self._live_hold()
        with patch.object(state, "emulator_restarting", True):
            self.assertEqual(watch_loop.tick(), 2.0)
        self.get_screen_mock.assert_not_called()
        self._assert_released("emulator restarting")


if __name__ == "__main__":
    unittest.main()
