import unittest
from concurrent.futures import ThreadPoolExecutor
import threading
from unittest import mock

import config.app_state as state
from core import frames, game_state
from tests.frame_helpers import make_frame


class MissGraceTests(unittest.TestCase):
    def setUp(self):
        game_state._first_miss_ts = None
        state.game_running = True
        state.emulator_restarting = False

    def _check(self, found, now):
        with mock.patch.object(game_state, "find_template",
                               return_value={"found": found, "score": 0.5}), \
                mock.patch.object(game_state, "bot_log"):
            self.assertIsNone(game_state.check(make_frame(object(), ts=now)))
        return bool(state.game_running)

    def test_short_miss_keeps_running(self):
        self.assertTrue(self._check(False, 100.0))
        self.assertTrue(self._check(False, 120.0))
        self.assertTrue(state.game_running)

    def test_persistent_miss_marks_stopped(self):
        self._check(False, 100.0)
        self.assertFalse(self._check(False, 150.0))
        self.assertFalse(state.game_running)

    def test_hit_resets_streak(self):
        self._check(False, 100.0)
        self._check(True, 110.0)
        self.assertTrue(self._check(False, 140.0))

    def test_stopped_stays_stopped_until_hit(self):
        state.game_running = False
        self.assertFalse(self._check(False, 100.0))
        self.assertTrue(self._check(True, 101.0))


class GameRunningFactTests(unittest.TestCase):
    def setUp(self):
        game_state._first_miss_ts = None
        state.game_running = False
        state.emulator_restarting = False

    def test_a_short_gap_changes_nothing_and_a_long_gap_marks_stopped(self):
        state.game_running = True
        game_state._first_miss_ts = 90.0
        with mock.patch.object(frames, "age", return_value=15.0), \
                mock.patch.object(game_state, "bot_log") as log:
            game_state.on_gap()
        self.assertTrue(state.game_running)
        self.assertEqual(game_state._first_miss_ts, 90.0)
        log.assert_not_called()
        with mock.patch.object(frames, "age", return_value=15.1), \
                mock.patch.object(game_state, "bot_log") as log:
            game_state.on_gap()
        self.assertFalse(state.game_running)
        self.assertIsNone(game_state._first_miss_ts)
        log.assert_called_once()

    def test_a_single_failed_capture_does_not_report_stopped(self):
        state.game_running = True
        game_state._first_miss_ts = 90.0
        with mock.patch.object(frames, "age", return_value=0.43), \
                mock.patch.object(game_state, "bot_log") as log:
            game_state.on_gap()
        self.assertTrue(state.game_running)
        self.assertEqual(game_state._first_miss_ts, 90.0)
        log.assert_not_called()

    def test_is_game_running_reads_the_recorded_fact_without_capturing(self):
        with mock.patch.object(frames, "latest", return_value=make_frame(object())) as latest, \
                mock.patch.object(game_state, "get_screen", side_effect=AssertionError("captured")), \
                mock.patch.object(game_state, "find_template", side_effect=AssertionError("matched")):
            self.assertFalse(game_state.is_game_running())
            state.game_running = True
            self.assertTrue(game_state.is_game_running())
        latest.assert_called_with(max_age=15.0)

    def test_missing_or_stale_frame_is_false_without_changing_the_fact(self):
        state.game_running = True
        with mock.patch.object(frames, "latest", return_value=None):
            self.assertFalse(game_state.is_game_running())
        self.assertTrue(state.game_running)

    def test_emulator_restart_is_false_without_capture(self):
        state.game_running = True
        with mock.patch.object(state, "emulator_restarting", True), \
                mock.patch.object(game_state, "get_screen", side_effect=AssertionError("captured")):
            self.assertFalse(game_state.is_game_running(force=True))
        self.assertFalse(state.game_running)

    def test_force_captures_and_updates_the_fact(self):
        image = object()
        with mock.patch.object(game_state, "get_screen", return_value=(image, 0, 0)) as get, \
                mock.patch.object(game_state, "find_template",
                                  return_value={"found": True, "score": 1.0}) as match, \
                mock.patch.object(game_state, "bot_log"):
            self.assertTrue(game_state.is_game_running(force=True))
        get.assert_called_once_with("game_scr", max_age=0.0, force=True)
        match.assert_called_once_with(image, "game_running.png",
                                      roi=(8, 3, 48, 43), threshold=0.8)
        self.assertTrue(state.game_running)

    def test_failed_force_capture_marks_stopped_without_matching(self):
        state.game_running = True
        with mock.patch.object(game_state, "get_screen", return_value=(None, 0, 0)), \
                mock.patch.object(game_state, "find_template", side_effect=AssertionError("matched")), \
                mock.patch.object(game_state, "bot_log") as log:
            self.assertFalse(game_state.is_game_running(force=True))
        self.assertFalse(state.game_running)
        message = log.call_args.args[0]
        self.assertIn("after retries", message)
        self.assertIn("game stop unconfirmed", message)

    def test_parallel_force_checks_do_not_capture_out_of_order(self):
        entered = threading.Event()
        release = threading.Event()
        second_at_lock = threading.Event()

        def match(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(3))
            return {"found": True, "score": 1.0}

        real_lock = game_state._check_lock

        class WatchedLock:
            owner = None

            def __enter__(self):
                if self.owner is None:
                    self.owner = threading.get_ident()
                elif threading.get_ident() != self.owner:
                    second_at_lock.set()
                real_lock.acquire()
                return self

            def __exit__(self, *exc):
                real_lock.release()

        def second():
            return game_state.is_game_running(True)

        with mock.patch.object(game_state, "get_screen",
                               return_value=(object(), 0, 0)) as get, \
                mock.patch.object(game_state, "find_template", side_effect=match), \
                mock.patch.object(game_state, "_check_lock", WatchedLock()), \
                mock.patch.object(game_state, "bot_log"):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(game_state.is_game_running, True)
                self.assertTrue(entered.wait(3))
                other = pool.submit(second)
                self.assertTrue(second_at_lock.wait(3))
                self.assertEqual(get.call_count, 1)
                release.set()
                self.assertTrue(first.result(timeout=3))
                self.assertTrue(other.result(timeout=3))
        self.assertEqual(get.call_count, 2)


if __name__ == "__main__":
    unittest.main()
