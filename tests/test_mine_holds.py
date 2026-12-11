import threading
import unittest
from unittest import mock

import numpy as np

import config.app_state as state
import config.settings as s
from features import bomb_policy as bp
from features import mine_holds as mh


class _Env:
    """Settings and state for a deep floor with MINE_HOLDS on."""

    def __init__(self, **over):
        self.over = {"MINE_HOLDS": "on", "MINE_HOLDS_MS": 500, "BOMB_GRAINBOW_MAX_FLOOR": 60,
                     "BOMB_DESTRUCT_FLOOR": 60, **over}

    def __enter__(self):
        self.patches = [mock.patch.object(s, k, v, create=True) for k, v in self.over.items()]
        self.patches += [mock.patch.object(state, "automation_paused", False),
                         mock.patch.object(state, "emulator_restarting", False, create=True),
                         mock.patch.object(state, "game_running", True, create=True),
                         mock.patch.object(state, "workflows_waiting", {}),
                         mock.patch.object(state, "ingame_action_lock", threading.Lock()),
                         mock.patch("features.detect_floor.known_floor", return_value=70),
                         mock.patch("features.catcher.rainbow_lasting", return_value=0.0),
                         mock.patch.object(mh, "_on_mine", return_value=(True, ""))]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


def _run(host=None, result="tapped", during=None):
    host = host or mh._Host()
    sent, logs = [], []

    def hold(x, y, since, ms):
        sent.append((x, y, ms))
        if during:
            during()
        return result
    wait = mh.step(host, screen=lambda: (np.zeros((4, 4, 3), np.uint8), 1.0), hold=hold, log=logs.append)
    return wait, sent, logs, host


class BlockedTest(unittest.TestCase):
    def test_one_hold_on_a_deep_floor(self):
        # owner 2026-12-11: the pickup radius clears the field with a single hold
        with _Env():
            wait, sent, logs, _ = _run()
        self.assertEqual(sent, [(430, 810, 500)])
        self.assertLess(wait, 0.5)
        self.assertEqual(logs, ["[MINE_HOLDS] holding the mine field"])

    def test_min_floor_holds_from_55(self):
        """Owner 2026-12-10: MINE_HOLDS_MIN_FLOOR 55 holds on 55-60 (inside the
        Grainbow range and above the destruct floor) unless Grainbow hunts."""
        with _Env(), mock.patch.object(mh.s, "MINE_HOLDS_MIN_FLOOR", 55, create=True), \
                mock.patch.object(mh.s, "BOMB_GRAINBOW_MAX_FLOOR", 60, create=True), \
                mock.patch.object(mh.s, "BOMB_DESTRUCT_FLOOR", 60, create=True), \
                mock.patch("features.floors.grainbow_hunting", return_value=False) as hunting:
            self.assertEqual(mh.blocked(55), "")
            self.assertEqual(mh.blocked(60), "")
            self.assertEqual(mh.blocked(54), "floor 54 above MINE_HOLDS_MIN_FLOOR 55")
            hunting.return_value = True
            self.assertIn("while Grainbow hunts", mh.blocked(58))
            self.assertEqual(mh.blocked(61), "")

    def test_off_by_default(self):
        with _Env(MINE_HOLDS="off"):
            _w, sent, logs, _ = _run()
        self.assertEqual((sent, logs), ([], []))

    def test_never_in_the_grainbow_range_or_above_the_destruct_floor(self):
        for floor in (60, 45, None):
            with _Env(), mock.patch("features.detect_floor.known_floor", return_value=floor):
                _w, sent, _l, _ = _run()
            self.assertEqual(sent, [], floor)

    def test_never_while_the_lock_is_held_or_wanted_or_paused(self):
        with _Env():
            state.ingame_action_lock.acquire()
            self.assertEqual(_run()[1], [])
        with _Env():
            state.workflows_waiting["grainbow_fire"] = 1.0
            self.assertEqual(_run()[1], [])
        with _Env():
            state.automation_paused = True
            self.assertEqual(_run()[1], [])

    def test_rainbow_stops_the_holds(self):
        with _Env(), mock.patch("features.catcher.rainbow_lasting", return_value=0.4):
            self.assertEqual(_run()[1], [])
        with _Env(), mock.patch.object(mh, "_on_mine", return_value=(False, "rainbow floor")):
            self.assertEqual(_run()[1], [])

    def test_a_feature_taking_the_lock_stops_the_next_hold(self):
        with _Env(), mock.patch.object(mh, "HOLDS", ((1, 2), (3, 4))):
            wait, sent, _l, _ = _run(during=lambda: state.ingame_action_lock.acquire(blocking=False))
        self.assertEqual(len(sent), 1)

    def test_a_skipped_passive_hold_ends_the_round(self):
        with _Env(), mock.patch.object(mh, "HOLDS", ((1, 2), (3, 4))):
            _w, sent, _l, host = _run(result="skipped")
        self.assertEqual((len(sent), host.skipped), (1, 1))

    def test_giving_way_is_counted_not_logged(self):
        with _Env():
            host = _run()[3]
            state.ingame_action_lock.acquire()
            logs = _run(host)[2] + _run(host)[2]
            state.ingame_action_lock.release()
            logs += _run(host)[2]
        self.assertEqual((logs, host.yields), ([], 1))

    def test_a_real_stop_is_logged_once(self):
        with _Env():
            host = _run()[3]
            with mock.patch.object(mh, "_on_mine", return_value=(False, "not on the mine")):
                logs = _run(host)[2] + _run(host)[2]
        self.assertEqual(logs, ["[MINE_HOLDS] stopped: not on the mine"])


class DeepEarlyPolicyTest(unittest.TestCase):
    KW = dict(tiers=bp.EXP_FLOOR_TIERS, resource_bombs=True, resource_min="excess", saving="",
              delve=lambda: False, prefer=False, parked=False, ex=1050, ex_range=100, destruct_floor=60)

    def test_threshold_with_hysteresis(self):
        self.assertTrue(bp.deep_early(True, "mega", {"plenty": 400, "transmuter": 10}, 300))
        self.assertFalse(bp.deep_early(True, "mega", {"plenty": 200, "transmuter": 10}, 300))
        self.assertTrue(bp.deep_early(True, "plenty", {"plenty": 200, "transmuter": 10}, 300))
        self.assertFalse(bp.deep_early(True, "plenty", {"plenty": 100, "transmuter": 10}, 300))
        self.assertFalse(bp.deep_early(False, "mega", {"plenty": 2000}, 300))

    def test_resource_bomb_replaces_destruct_on_deep_floors_only(self):
        early = {"plenty": 400, "transmuter": 400}
        self.assertEqual(bp.wanted(70, 500, "mega", early, deep_resource=True, **self.KW), "early")
        self.assertEqual(bp.wanted(70, 500, "mega", early, deep_resource=False, **self.KW), "destruct")
        self.assertNotEqual(bp.wanted(30, 500, "mega", early, deep_resource=True, **self.KW), "destruct")


if __name__ == "__main__":
    unittest.main()
