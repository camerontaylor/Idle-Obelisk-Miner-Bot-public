"""Phase 4b star parity: the sign refresh and mode-aware buff parks."""
import time
import unittest
from unittest import mock

import numpy as np

import config.app_state as state
from features import arbiter, beliefs, catcher, drone_pause, floors, workflows
from features.beliefs import Belief
from features.policy import activities
from tests.test_policy_activities import belief, deep, make


def _mine_frame():
    """A frame accepted by `cv2.cvtColor`; `on_mine` is patched in these tests."""
    return np.zeros((1600, 900, 3), dtype=np.uint8)


class RefreshSignFloorsTest(unittest.TestCase):
    def setUp(self):
        self._saved = (floors._sign_floors, floors._sign_floors_ts,
                       floors._sign_looked, floors._max_floor)
        floors._sign_floors = (46,)
        floors._sign_floors_ts = 123.0
        floors._sign_looked = 123.0
        floors._max_floor = 42

    def tearDown(self):
        (floors._sign_floors, floors._sign_floors_ts,
         floors._sign_looked, floors._max_floor) = self._saved

    def test_one_panel_visit_refreshes_and_closes_without_moving(self):
        taps = []
        logs = []
        with mock.patch.object(floors, "_open_panel", return_value=object()) as opened, \
                mock.patch.object(floors, "_note_panel"), \
                mock.patch.object(floors, "on_mine", return_value=True), \
                mock.patch.object(drone_pause, "_last_mode", None), \
                mock.patch.object(catcher, "rainbow_lasting", return_value=0.0), \
                mock.patch.object(floors, "sign_floors", return_value=[3, 9]), \
                mock.patch.object(floors, "_world2_signs", return_value=[]):
            out = floors.refresh_sign_floors(
                _mine_frame,
                lambda *xy: taps.append(xy),
                lambda _seconds: None,
                logs.append)
        self.assertEqual(out, (3, 9))
        self.assertEqual(floors._sign_floors, (3, 9))
        self.assertGreaterEqual(floors._sign_floors_ts, 123.0)
        self.assertEqual(taps[-1], floors.PANEL_CLOSE)
        self.assertNotIn(floors.floor_button(3), taps)
        opened.assert_called_once()
        self.assertTrue(any("refreshed" in line for line in logs))

    def test_a_failed_frame_leaves_the_remembered_list_alone(self):
        with mock.patch.object(floors, "_open_panel", return_value=object()), \
                mock.patch.object(floors, "_note_panel"), \
                mock.patch.object(drone_pause, "_last_mode", None), \
                mock.patch.object(catcher, "rainbow_lasting", return_value=0.0), \
                mock.patch.object(floors, "sign_floors") as signs:
            out = floors.refresh_sign_floors(lambda: None, lambda *a: None,
                                             lambda _seconds: None)
        self.assertIsNone(out)
        self.assertEqual(floors._sign_floors, (46,))
        self.assertEqual(floors._sign_floors_ts, 123.0)
        signs.assert_not_called()

    def test_off_mine_frame_makes_no_taps_and_keeps_the_list(self):
        taps = []
        with mock.patch.object(floors, "_open_panel") as opened, \
                mock.patch.object(floors, "on_mine", return_value=False), \
                mock.patch.object(drone_pause, "_last_mode", None), \
                mock.patch.object(catcher, "rainbow_lasting", return_value=0.0):
            out = floors.refresh_sign_floors(_mine_frame, lambda *xy: taps.append(xy),
                                             lambda _seconds: None)
        self.assertIsNone(out)
        self.assertEqual(taps, [])
        opened.assert_not_called()
        self.assertEqual(floors._sign_floors, (46,))
        self.assertEqual(floors._sign_floors_ts, 123.0)

    def test_a_possible_drone_pause_skips_before_screen_or_tap(self):
        taps = []
        screen = mock.Mock(return_value=_mine_frame())
        with mock.patch.object(floors, "_open_panel") as opened, \
                mock.patch.object(floors, "on_mine", return_value=True), \
                mock.patch.object(drone_pause, "_last_mode", "grainbow"), \
                mock.patch.object(catcher, "rainbow_lasting", return_value=5.0):
            out = floors.refresh_sign_floors(screen, lambda *xy: taps.append(xy),
                                             lambda _seconds: None)
        self.assertIsNone(out)
        self.assertEqual(taps, [])
        screen.assert_not_called()
        opened.assert_not_called()
        self.assertEqual(floors._sign_floors, (46,))


class StarSignsDueGateTest(unittest.TestCase):
    """Only a star claim or a free floor may read the panel."""

    def setUp(self):
        self._saved = (floors._sign_floors, floors._sign_floors_ts, floors._sign_looked)
        floors._sign_floors = ()
        floors._sign_floors_ts = 0.0
        floors._sign_looked = 0.0

    def tearDown(self):
        floors._sign_floors, floors._sign_floors_ts, floors._sign_looked = self._saved

    def test_a_non_star_claim_never_opens_the_panel(self):
        for activity in ("grainbow", "target_farm", "delve", "contract", "prestige", "hold"):
            with self.subTest(activity=activity):
                floor = activities.HOLD if activity == "hold" else 46
                decision = mock.Mock(claim={"activity": activity, "floor": floor})
                self.assertFalse(workflows._star_signs_due(decision, 10000.0))

    def test_a_climb_claim_is_a_free_floor_and_is_due(self):
        decision = mock.Mock(claim={"activity": "climb", "floor": activities.FREE})
        with mock.patch.object(floors, "active_priority", return_value="stars"):
            self.assertTrue(workflows._star_signs_due(decision, 10000.0))

    def test_no_claim_with_an_empty_list_is_due_after_the_interval(self):
        with mock.patch.object(floors, "active_priority", return_value="stars"):
            self.assertTrue(workflows._star_signs_due(mock.Mock(claim=None), 10000.0))

    def test_no_claim_with_a_fresh_list_is_not_due(self):
        floors._sign_floors = (46,)
        floors._sign_floors_ts = 10000.0 - floors.SIGN_RECHECK_S + 1.0
        self.assertFalse(workflows._star_signs_due(mock.Mock(claim=None), 10000.0))

    def test_a_non_star_mode_never_reads_a_free_floor(self):
        decision = mock.Mock(claim={"activity": "climb", "floor": activities.FREE})
        for mode in ("leveling", "contracts", "progression", "pets", "happybot"):
            with self.subTest(mode=mode), \
                    mock.patch.object(floors, "active_priority", return_value=mode), \
                    mock.patch.object(floors, "climb_done", return_value=False):
                self.assertFalse(workflows._star_signs_due(decision, 10000.0))
        with mock.patch.object(floors, "active_priority", return_value="progression"), \
                mock.patch.object(floors, "climb_done", return_value=True):
            self.assertTrue(workflows._star_signs_due(decision, 10000.0))


class StarStepRefreshTest(unittest.TestCase):
    """The workflow refreshes before it decides, then decides again."""

    def setUp(self):
        self._saved = (floors._sign_floors, floors._sign_floors_ts,
                       floors._sign_looked, getattr(state, "policy_claims", None))
        floors._sign_floors = (46,)
        floors._sign_floors_ts = 0.0
        floors._sign_looked = 0.0
        state.policy_claims = {}

    def tearDown(self):
        (floors._sign_floors, floors._sign_floors_ts,
         floors._sign_looked, state.policy_claims) = self._saved

    @staticmethod
    def _decide(beliefs, intents, now, claim_memory=None):
        params = activities.params_from(beliefs["strategy"].value, beliefs, now=now,
                                        memory=claim_memory)
        return mock.Mock(claim=activities.decide(beliefs, params))

    @staticmethod
    def _strategy():
        return deep({"target_farm", "star_park", "star_follow", "vein_spend"},
                    floor_mode="stars", prestige="never")

    def _beliefs(self, star_floors):
        b = make(floor=46, star_floors=star_floors, max_floor=60,
                 strategy=self._strategy())
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(46)
        return b

    def test_a_deeper_sign_after_the_last_read_moves_at_the_next_recheck(self):
        pre = self._beliefs((46,))
        post = self._beliefs((46, 55))
        seen = []
        with mock.patch.object(workflows, "_game_io",
                               return_value=(lambda: object(), lambda *a: None, lambda s: None)), \
                mock.patch("features.beliefs.snapshot", side_effect=[pre, post]), \
                mock.patch.object(arbiter, "intents_from", return_value=[]), \
                mock.patch.object(arbiter, "decide", side_effect=self._decide), \
                mock.patch.object(floors, "refresh_sign_floors", return_value=(46, 55)) as refresh, \
                mock.patch.object(arbiter, "shadow_star"), \
                mock.patch("features.actuators.floor.reconcile",
                           side_effect=lambda claim, *a, **k: seen.append(claim) or "moved to floor 55"):
            self.assertTrue(workflows._step_star_floor({"type": "star_floor"}, {}))
        refresh.assert_called_once()
        self.assertEqual((seen[0].activity, seen[0].floor), ("star_follow", 55))

    def test_a_fresh_sign_list_is_not_read_again(self):
        floors._sign_floors_ts = time.time()
        pre = self._beliefs((46,))
        with mock.patch.object(workflows, "_game_io",
                               return_value=(lambda: object(), lambda *a: None, lambda s: None)), \
                mock.patch("features.beliefs.snapshot", return_value=pre), \
                mock.patch.object(arbiter, "intents_from", return_value=[]), \
                mock.patch.object(arbiter, "decide", side_effect=self._decide), \
                mock.patch.object(floors, "refresh_sign_floors") as refresh, \
                mock.patch.object(arbiter, "shadow_star"), \
                mock.patch("features.actuators.floor.reconcile", return_value="on floor 46"):
            self.assertTrue(workflows._step_star_floor({"type": "star_floor"}, {}))
        refresh.assert_not_called()

    def test_a_floor_claim_with_no_star_floor_makes_no_panel_tap(self):
        floors._sign_floors = ()
        pre = self._beliefs(())
        for activity in ("grainbow", "target_farm", "delve", "contract", "prestige"):
            with self.subTest(activity=activity):
                taps = []
                decision = mock.Mock(claim={"activity": activity, "floor": 46})
                with mock.patch.object(workflows, "_game_io",
                                       return_value=(lambda: _mine_frame(),
                                                     lambda *xy: taps.append(xy),
                                                     lambda s: None)), \
                        mock.patch("features.beliefs.snapshot", return_value=pre), \
                        mock.patch.object(arbiter, "intents_from", return_value=[]), \
                        mock.patch.object(arbiter, "decide", return_value=decision), \
                        mock.patch.object(floors, "on_mine", return_value=True), \
                        mock.patch.object(drone_pause, "_last_mode", None), \
                        mock.patch.object(catcher, "rainbow_lasting", return_value=0.0), \
                        mock.patch.object(arbiter, "shadow_star"), \
                        mock.patch("features.actuators.floor.reconcile",
                                   return_value="on floor 46"):
                    self.assertTrue(workflows._step_star_floor({"type": "star_floor"}, {}))
                self.assertEqual(taps, [])


class _ColdStartBase:
    """A fresh process has no sign list and decides `climb`."""

    def setUp(self):
        self._missing = object()
        self._saved_floors = {name: getattr(floors, name) for name in
                              ("_sign_floors", "_sign_floors_ts", "_sign_looked",
                               "_max_floor", "_parked_floor", "_parked_final",
                               "_tele_misses", "_sign_prefer")}
        self._saved_state = {name: getattr(state, name, self._missing) for name in
                             ("star_floor_active", "policy_claims", "current_floor",
                              "current_floor_stale", "current_floor_ts",
                              "current_floor_source")}
        self._cold()

    def tearDown(self):
        for name, value in self._saved_floors.items():
            setattr(floors, name, value)
        for name, value in self._saved_state.items():
            if value is self._missing:
                if hasattr(state, name):
                    delattr(state, name)
            else:
                setattr(state, name, value)

    def _cold(self):
        floors._sign_floors = ()
        floors._sign_floors_ts = 0.0
        floors._sign_looked = 0.0
        floors._max_floor = 60
        floors._parked_floor = None
        floors._parked_final = False
        floors._tele_misses = 0
        floors._sign_prefer = None
        state.star_floor_active = False
        state.policy_claims = {}
        state.current_floor = 48
        state.current_floor_stale = False
        state.current_floor_ts = time.time()
        state.current_floor_source = "test"

    @staticmethod
    def _strategy():
        return deep({"star_park", "star_follow"}, floor_mode="stars", prestige="never")

    def _beliefs(self, signs):
        return make(floor=48, star_floors=signs, max_floor=60, strategy=self._strategy())


class ColdStartStarTest(_ColdStartBase, unittest.TestCase):
    """The first pass must read the panel and claim `star_follow`, like live
    `manage_star_floor` on a restart."""

    def test_the_first_pass_reads_the_signs_and_claims_star_follow(self):
        strategy = self._strategy()
        seen = []
        taps = []
        with mock.patch.object(workflows, "_game_io",
                               return_value=(_mine_frame, lambda *xy: taps.append(xy),
                                             lambda _seconds: None)), \
                mock.patch.object(beliefs, "strategy_belief",
                                  return_value=Belief(strategy.as_dict(), "test", 0.0, True)), \
                mock.patch.object(floors, "active_priority", return_value="stars"), \
                mock.patch.object(arbiter, "shadow_star"), \
                mock.patch.object(floors, "_open_panel", return_value=object()) as opened, \
                mock.patch.object(floors, "_note_panel"), \
                mock.patch.object(floors, "on_mine", return_value=True), \
                mock.patch.object(drone_pause, "_last_mode", None), \
                mock.patch.object(catcher, "rainbow_lasting", return_value=0.0), \
                mock.patch.object(floors, "sign_floors", return_value=[46, 55]), \
                mock.patch.object(floors, "_world2_signs", return_value=[]), \
                mock.patch("features.actuators.floor.reconcile",
                           side_effect=lambda claim, *a, **k: seen.append(claim) or "moved to floor 55"):
            self.assertTrue(workflows._step_star_floor({"type": "star_floor"}, {}))
            # Immediate second pass: the fresh list is trusted for the interval.
            self.assertTrue(workflows._step_star_floor({"type": "star_floor"}, {}))
        self.assertEqual(opened.call_count, 1)
        self.assertEqual(floors._sign_floors, (46, 55))
        self.assertEqual(seen[0]["activity"], "star_follow")
        self.assertEqual(seen[0]["floor"], 55)
        self.assertIn(floors.PANEL_CLOSE, taps)

    def test_a_non_star_mode_makes_no_panel_tap_on_a_free_floor(self):
        for mode in ("leveling", "progression"):
            with self.subTest(mode=mode):
                taps = []
                with mock.patch.object(
                        beliefs, "strategy_belief",
                        return_value=Belief(deep({"star_park", "star_follow"},
                                                 floor_mode=mode).as_dict(),
                                            "test", 0.0, True)), \
                        mock.patch.object(floors, "active_priority", return_value=mode), \
                        mock.patch.object(floors, "climb_done", return_value=False), \
                        mock.patch.object(arbiter, "shadow_star"), \
                        mock.patch.object(floors, "_open_panel") as opened, \
                        mock.patch.object(floors, "on_mine", return_value=True), \
                        mock.patch.object(drone_pause, "_last_mode", None), \
                        mock.patch.object(catcher, "rainbow_lasting", return_value=0.0), \
                        mock.patch("features.actuators.floor.reconcile",
                                   return_value="on floor 48"), \
                        mock.patch.object(workflows, "_game_io",
                                          return_value=(_mine_frame,
                                                        lambda *xy: taps.append(xy),
                                                        lambda _seconds: None)):
                    self.assertTrue(workflows._step_star_floor({"type": "star_floor"}, {}))
                    opened.assert_not_called()
                    self.assertEqual(taps, [])
                    self.assertEqual(floors._sign_floors, ())


class ColdStartParityTest(_ColdStartBase, unittest.TestCase):
    """Legacy and the new step read the signs at the same moments."""

    def _legacy_pass(self, logs):
        taps = []
        with mock.patch.object(floors, "_open_panel", return_value=object()) as opened, \
                mock.patch.object(floors, "_note_panel"), \
                mock.patch.object(floors, "on_mine", return_value=True), \
                mock.patch.object(drone_pause, "_last_mode", None), \
                mock.patch.object(catcher, "rainbow_lasting", return_value=0.0), \
                mock.patch.object(floors, "sign_floors", return_value=[46, 55]), \
                mock.patch.object(floors, "_world2_signs", return_value=[]):
            first = floors.manage_star_floor(_mine_frame, lambda *xy: taps.append(xy),
                                             lambda _seconds: None, logs.append, mode="always")
            second = floors.manage_star_floor(_mine_frame, lambda *xy: taps.append(xy),
                                              lambda _seconds: None, logs.append, mode="always")
        return opened.call_count, first, second

    def test_both_paths_read_on_the_first_pass_and_not_the_second(self):
        legacy_opens, first, _second = self._legacy_pass([])
        self.assertEqual(legacy_opens, 1)
        self.assertTrue(first.startswith("moved to floor 55"), first)
        self.assertEqual(floors._sign_floors, (46, 55))

        self._cold()
        pre, post = self._beliefs(()), self._beliefs((46, 55))
        with mock.patch.object(workflows, "_game_io",
                               return_value=(_mine_frame, lambda *a: None,
                                             lambda _seconds: None)), \
                mock.patch("features.beliefs.snapshot", side_effect=[pre, post, post]), \
                mock.patch.object(arbiter, "shadow_star"), \
                mock.patch.object(floors, "active_priority", return_value="stars"), \
                mock.patch.object(floors, "_open_panel", return_value=object()) as opened, \
                mock.patch.object(floors, "_note_panel"), \
                mock.patch.object(floors, "on_mine", return_value=True), \
                mock.patch.object(drone_pause, "_last_mode", None), \
                mock.patch.object(catcher, "rainbow_lasting", return_value=0.0), \
                mock.patch.object(floors, "sign_floors", return_value=[46, 55]), \
                mock.patch.object(floors, "_world2_signs", return_value=[]), \
                mock.patch("features.actuators.floor.reconcile",
                           return_value="moved to floor 55"):
            workflows._step_star_floor({"type": "star_floor"}, {})
            workflows._step_star_floor({"type": "star_floor"}, {})
        self.assertEqual(opened.call_count, 1)
        self.assertEqual(floors._sign_floors, (46, 55))


class StarLabelTest(unittest.TestCase):
    def test_the_legacy_owner_maps_both_star_activities_to_star(self):
        self.assertEqual(arbiter.legacy_owner("holding the floor for star_park"), "star")
        self.assertEqual(arbiter.legacy_owner("holding the floor for star_follow"), "star")

    def test_a_stars_priority_claim_is_not_a_buff_park(self):
        b = make(floor=46, star_floors=(46, 55), max_floor=60,
                 strategy=deep({"star_park", "star_follow"}, floor_mode="stars"))
        b["star_buff"] = belief(True)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(46)
        params = activities.params_from(b["strategy"].value, b, now=1000.0)
        claim = activities.star_park(b, params)
        self.assertEqual(claim.activity, "star_park")   # priority label
        self.assertFalse(claim.buff_park)               # but a follow, not a park
        self.assertIn("following", claim.why)


if __name__ == "__main__":
    unittest.main()
