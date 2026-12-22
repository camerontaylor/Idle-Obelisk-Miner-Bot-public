"""features/watch_loop.py: one always-running frame loop."""
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import config.app_state as state
from core import frames
from features import watch_loop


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
        self.on_frame = patch.object(watch_loop.stars, "on_frame")
        self.on_frame_mock = self.on_frame.start()
        self.addCleanup(self.on_frame.stop)
        self.expire = patch.object(watch_loop.action_hold, "expire")
        self.expire_mock = self.expire.start()
        self.addCleanup(self.expire.stop)
        self.on_mine = patch.object(watch_loop.floors, "on_mine", return_value=True)
        self.on_mine_mock = self.on_mine.start()
        self.addCleanup(self.on_mine.stop)
        p = patch.object(watch_loop.s, "STAR_CATCHER_INTERVAL_S", 2.0)
        p.start()
        self.addCleanup(p.stop)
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
        self.on_frame_mock.assert_not_called()
        self.assertIsNone(frames.latest())
        self.expire_mock.assert_called_once_with()

    def test_failed_capture_publishes_nothing_and_retries_in_two_seconds(self):
        self.get_screen_mock.return_value = (None, 0, 0)
        wait = watch_loop.tick()
        self.assertEqual(wait, 2.0)
        self.on_frame_mock.assert_not_called()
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


if __name__ == "__main__":
    unittest.main()
