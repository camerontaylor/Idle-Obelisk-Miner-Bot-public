"""Phase 4b star parity: the sign refresh and mode-aware buff parks."""
import time
import unittest
from unittest import mock

import config.app_state as state
from features import arbiter, floors, workflows
from features.policy import activities
from tests.test_policy_activities import belief, deep, make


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
                mock.patch.object(floors, "sign_floors", return_value=[3, 9]), \
                mock.patch.object(floors, "_world2_signs", return_value=[]):
            out = floors.refresh_sign_floors(
                lambda: object(),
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
                mock.patch.object(floors, "sign_floors") as signs:
            out = floors.refresh_sign_floors(lambda: None, lambda *a: None,
                                             lambda _seconds: None)
        self.assertIsNone(out)
        self.assertEqual(floors._sign_floors, (46,))
        self.assertEqual(floors._sign_floors_ts, 123.0)
        signs.assert_not_called()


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
