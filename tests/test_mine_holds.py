import threading
import unittest
from unittest import mock

import numpy as np

import config.app_state as state
import config.settings as s
from features import mine_holds as mh
from features.policy import facts
from features.policy import mine_holds as policy_holds


class _Env:
    """Settings and state for a deep floor with MINE_HOLDS on."""

    def __init__(self, **over):
        self.over = {"MINE_HOLDS": "on", "MINE_HOLDS_MS": 500, **over}
        self.allowed = self.over.pop("mine_holds_allowed", True)
        self.floor = self.over.pop("floor", 70)

    def __enter__(self):
        self.patches = [mock.patch.object(s, k, v, create=True) for k, v in self.over.items()]
        self.patches += [mock.patch.object(state, "automation_paused", False),
                         mock.patch.object(state, "mine_holds_allowed", self.allowed, create=True),
                         mock.patch.object(state, "mine_holds_floor", self.floor, create=True),
                         mock.patch.object(state, "current_floor", self.floor),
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

    def test_the_arbiter_decision_is_the_only_policy(self):
        """Phase 4c: the floor, range and setting rules are the table's
        (tests/test_policy_chain_drones.py); the worker reads one field."""
        with _Env(mine_holds_allowed=False):
            self.assertEqual(mh.blocked(), "not allowed by the arbiter decision")
        with _Env():
            self.assertEqual(mh.blocked(), "")
            # No floor is consulted: a decision of allowed holds on any floor.
            with mock.patch("features.detect_floor.known_floor", return_value=45):
                self.assertEqual(mh.blocked(), "")

    def test_a_missing_decision_never_holds(self):
        with _Env(mine_holds_allowed=None):
            _w, sent, logs, _ = _run()
        self.assertEqual((sent, logs), ([], []))

    def test_a_permission_does_not_survive_a_floor_change(self):
        """Review follow-up 1, F8: the decision was published on floor 70; a
        hold must wait for the next floor check once the floor moved."""
        with _Env():
            state.current_floor = 71
            self.assertEqual(mh.blocked(), "floor changed")
            self.assertEqual(_run()[1], [])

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


class AllowedTest(unittest.TestCase):
    """policy/mine_holds.allowed: the one field the worker reads."""

    @staticmethod
    def _facts(floor=95, exact=True, paused=False, **cfg):
        return facts.live(floor=floor, exact=exact, paused=paused,
                          cfg={"mine_holds": True, "mine_holds_min_floor": 90, **cfg})

    def test_allowed_from_the_minimum_floor_on(self):
        self.assertFalse(policy_holds.allowed(self._facts(floor=89)))
        self.assertTrue(policy_holds.allowed(self._facts(floor=90)))
        self.assertTrue(policy_holds.allowed(self._facts(floor=120)))

    def test_the_minimum_floor_is_the_whole_floor_rule(self):
        self.assertTrue(policy_holds.allowed(self._facts(floor=20, mine_holds_min_floor=20)))
        self.assertFalse(policy_holds.allowed(self._facts(floor=19, mine_holds_min_floor=20)))

    def test_a_missing_or_zero_minimum_floor_reads_as_floor_1(self):
        for value in (0, None, "", -5):
            with self.subTest(value=value):
                self.assertTrue(policy_holds.allowed(self._facts(floor=1, mine_holds_min_floor=value)))
        f = facts.live(floor=1, exact=True, cfg={"mine_holds": True})
        self.assertTrue(policy_holds.allowed(f))

    def test_never_with_the_setting_off(self):
        self.assertFalse(policy_holds.allowed(self._facts(mine_holds=False)))
        self.assertFalse(policy_holds.allowed(facts.live(floor=95, exact=True, cfg={"mine_holds_min_floor": 90})))

    def test_never_on_a_guessed_or_unknown_floor(self):
        self.assertFalse(policy_holds.allowed(self._facts(floor=95, exact=False)))
        self.assertFalse(policy_holds.allowed(self._facts(floor=None, exact=False)))
        self.assertFalse(policy_holds.allowed(self._facts(floor=None, exact=True)))

    def test_never_while_paused(self):
        self.assertFalse(policy_holds.allowed(self._facts(paused=True)))


if __name__ == "__main__":
    unittest.main()
