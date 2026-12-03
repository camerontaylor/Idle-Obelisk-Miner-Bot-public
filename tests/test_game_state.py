import unittest
from unittest import mock

import config.app_state as state
from core import game_state


class MissGraceTests(unittest.TestCase):
    def setUp(self):
        game_state._first_miss_ts = None
        state.game_running = True
        state.emulator_restarting = False

    def _check(self, found, now):
        with mock.patch.object(game_state, "get_screen", return_value=(object(), 0, 0)), \
             mock.patch.object(game_state, "get_latest_cached_screen",
                               return_value=(None, 0, 0, None, 0)), \
             mock.patch.object(game_state, "find_template",
                               return_value={"found": found, "score": 0.5}), \
             mock.patch.object(game_state.time, "monotonic", return_value=now), \
             mock.patch.object(game_state, "bot_log"):
            return game_state.is_game_running()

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


if __name__ == "__main__":
    unittest.main()
