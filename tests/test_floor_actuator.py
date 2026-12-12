"""Phase 4b: the floor actuator turns the activity claim into an action."""
import unittest
from unittest import mock

import config.app_state as state
from features import floors, targets
from features.actuators import floor as actuator
from features.beliefs import Belief
from features.policy.activities import Claim, FREE, HOLD


def _beliefs(floor=None, exact=True):
    return {"floor": Belief(floor, "test", 1.0, exact)}


class PlanTest(unittest.TestCase):
    def test_no_claim_hands_the_floor_to_auto(self):
        action = actuator.plan(None)
        self.assertEqual((action.kind, action.floor), (actuator.AUTO, FREE))

    def test_free_and_hold(self):
        self.assertEqual(actuator.plan(Claim("rainbow", FREE)).kind, actuator.AUTO)
        self.assertEqual(actuator.plan(Claim("star_park", HOLD)).kind, actuator.HOLD_KIND)

    def test_move(self):
        action = actuator.plan(Claim("target_farm", 40))
        self.assertEqual((action.kind, action.floor), (actuator.MOVE, 40))

    def test_delve_owns_the_jump(self):
        self.assertEqual(actuator.plan(Claim("delve", 55)).kind, actuator.DELVE)

    def test_unreadable_floor_never_moves(self):
        for bad in ("-", None, 0, -3):
            self.assertEqual(actuator.plan(Claim("target_farm", bad)).kind, actuator.AUTO)


class ReconcileTest(unittest.TestCase):
    def setUp(self):
        self._saved = {name: getattr(state, name, None) for name in
                       ("floor_claim", "floor_claim_activity", "floor_claim_hold",
                        "floor_hold_until", "target_floor", "target_hold",
                        "automation_paused", "smart_craft_trip", "star_floor_active",
                        "delve_claim_queued")}
        state.floor_claim = None
        state.floor_claim_activity = ""
        state.floor_claim_hold = False
        state.floor_hold_until = 0.0
        state.target_floor = None
        state.target_hold = ""
        state.automation_paused = False
        state.smart_craft_trip = None
        state.star_floor_active = False
        state.delve_claim_queued = 0.0
        self.logs = []
        self._floors = (floors._buff_parked, floors._parked_final, floors._parked_floor)

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(state, name, value)
        floors._buff_parked, floors._parked_final, floors._parked_floor = self._floors

    def _reconcile(self, claim, beliefs=None, now=1000.0):
        with mock.patch.object(actuator, "_auto", return_value="auto") as auto:
            result = actuator.reconcile(claim, beliefs or _beliefs(), lambda: object(),
                                        lambda *a, **k: None, lambda s: None,
                                        self.logs.append, now)
        return result, auto

    def test_free_switches_auto_on(self):
        result, auto = self._reconcile(None)
        self.assertEqual(result, "auto")
        auto.assert_called_once()
        self.assertFalse(state.floor_claim_hold)
        self.assertEqual(state.floor_claim_activity, "")

    def test_hold_switches_auto_off(self):
        claim = Claim("star_park", HOLD, why="star buff")
        result, auto = self._reconcile(claim)
        self.assertEqual(result, "auto")
        auto.assert_called_once()
        self.assertFalse(auto.call_args[0][0])                   # _auto(on=False)
        self.assertTrue(state.floor_claim_hold)
        self.assertEqual(state.floor_claim_activity, "star_park")
        self.assertTrue(state.star_floor_active)
        self.assertTrue(floors._buff_parked)

    def test_move_reaches_the_target_floor(self):
        state.target_hold = "gild"
        claim = Claim("target_farm", 40)
        with mock.patch.object(targets, "move_to", return_value="moved to floor 40") as move, \
                mock.patch.object(targets, "note_farmed") as noted:
            result, auto = self._reconcile(claim, _beliefs(39))
        self.assertEqual(result, "moved to floor 40")
        move.assert_called_once()
        self.assertEqual(move.call_args[0][3], 40)
        noted.assert_called_once_with(40)
        auto.assert_called_once()
        self.assertTrue(state.floor_claim_hold)

    def test_a_guessed_floor_holds_instead_of_moving(self):
        # Review follow-up 1 (Muse B4, guard 1): the claim may have been chosen
        # from a guessed floor; do not move until the floor is read.
        claim = Claim("target_farm", 40)
        with mock.patch.object(targets, "move_to", return_value="moved to floor 40") as move:
            result, auto = self._reconcile(claim, _beliefs(None, exact=False))
        self.assertIn("guessed floor", result)
        move.assert_not_called()
        self.assertFalse(auto.call_args[0][0])                    # _auto(on=False)
        self.assertTrue(state.floor_claim_hold)

    def test_a_smart_craft_trip_holds_instead_of_moving(self):
        # Review follow-up 1 (Muse B4): never tap the floor panel while Smart
        # Craft owns the screen.
        state.smart_craft_trip = "crafting"
        claim = Claim("target_farm", 40)
        with mock.patch.object(targets, "move_to") as move:
            result, auto = self._reconcile(claim, _beliefs(39))
        self.assertIn("Smart Craft trip", result)
        move.assert_not_called()
        self.assertFalse(auto.call_args[0][0])

    def test_already_there_is_reported_by_the_panel(self):
        claim = Claim("star_follow", 40)
        with mock.patch.object(targets, "move_to", return_value="on floor 40") as move:
            result, _auto = self._reconcile(claim, _beliefs(40))
        self.assertEqual(result, "on floor 40")
        move.assert_called_once()

    def test_delve_queues_the_jump_once_after_the_hold(self):
        state.floor_hold_until = 0.0
        claim = Claim("delve", 55, expires=1045.0)
        seen = []
        def _queued(*a, **k):
            # Review follow-up 1 (Muse B1 / CR F2): the gate must see the old
            # (expired) hold when the queued run starts, or it refuses the run.
            seen.append(state.floor_hold_until)
            return True
        with mock.patch.object(floors, "delve_on", return_value=True), \
                mock.patch("features.workflows.queue_run", side_effect=_queued) as queue:
            result, auto = self._reconcile(claim, now=1000.0)
        self.assertIn("requested", result)
        queue.assert_called_once()
        self.assertEqual(seen, [0.0])
        auto.assert_called_once()
        self.assertFalse(auto.call_args[0][0])
        self.assertEqual(state.floor_hold_until, 1045.0)
        # A second tick during the hold must not queue again.
        with mock.patch("features.workflows.queue_run") as queue2:
            result, _auto = self._reconcile(claim, now=1010.0)
        self.assertIn("contract floor hold", result)
        queue2.assert_not_called()

    def test_the_queued_delve_run_passes_the_gate_then_the_hold_blocks_it(self):
        # Review follow-up 1 (Muse B1): full claim -> queue -> gate cycle. The
        # queued run is asynchronous: queue_run returns before the gate runs,
        # and the hold is already in the future by then. The one-shot token
        # lets that run pass; the next check waits for the hold.
        import time
        from features import workflows
        now = time.time()
        state.floor_hold_until = 0.0
        state.delve_claim_queued = 0.0
        claim = Claim("delve", 55, expires=now + 45)
        with mock.patch.object(floors, "delve_on", return_value=True), \
                mock.patch("features.workflows.queue_run", return_value=True):
            result, _auto = self._reconcile(claim, now=now)
            self.assertIn("requested", result)
            self.assertGreater(state.floor_hold_until, now)        # hold set after queue
            self.assertTrue(workflows._cond_delve_active({}, "delve", None)[0])
            self.assertFalse(workflows._cond_delve_active({}, "delve", None)[0])
        self.assertEqual(state.delve_claim_queued, 0.0)

    def test_paused_does_nothing(self):
        state.automation_paused = True
        claim = Claim("target_farm", 40)
        with mock.patch.object(actuator, "_auto") as auto, \
                mock.patch.object(targets, "move_to") as move:
            result = actuator.reconcile(claim, _beliefs(), lambda: object(),
                                        lambda *a, **k: None, lambda s: None,
                                        self.logs.append, 1000.0)
        self.assertIn("paused", result)
        auto.assert_not_called()
        move.assert_not_called()
        self.assertIsNone(state.floor_claim)                          # nothing published
        self.assertFalse(state.floor_claim_hold)

    def test_another_activity_clears_the_target_floor_view(self):
        state.target_hold = "gild"
        state.target_floor = 40
        self._reconcile(Claim("star_park", HOLD))
        self.assertIsNone(state.target_floor)                    # target stays armed
        self.assertEqual(state.target_hold, "gild")

    def test_dict_claim_is_accepted(self):
        # arbiter.Decision.claim is Claim.to_json(), not a Claim object.
        claim = {"activity": "target_farm", "floor": 40, "expires": None, "why": "arbiter"}
        state.target_hold = "gild"
        with mock.patch.object(targets, "move_to", return_value="moved to floor 40") as move:
            result, _auto = self._reconcile(claim, _beliefs(39))
        self.assertEqual(result, "moved to floor 40")
        move.assert_called_once()

    def test_auto_switches_only_when_needed(self):
        from features import floor_auto
        taps = []
        with mock.patch.object(floor_auto, "_read", side_effect=[(False, (11, 22)), (True, (11, 22))]):
            result = actuator._auto(True, lambda: object(), lambda x, y: taps.append((x, y)),
                                    lambda s: None, self.logs.append)
        self.assertEqual(result, "floor Auto on")
        self.assertEqual(taps, [(11, 22)])
        taps.clear()
        with mock.patch.object(floor_auto, "_read", return_value=(True, (11, 22))):
            result = actuator._auto(True, lambda: object(), lambda x, y: taps.append((x, y)),
                                    lambda s: None, self.logs.append)
        self.assertEqual(result, "floor Auto on")
        self.assertEqual(taps, [])

    def test_floor_guard_reads_the_claim(self):
        from features import floor_auto
        state.floor_claim_activity = "star_park"
        state.floor_claim_hold = True
        self.assertEqual(floor_auto._blocked(), "holding the floor for star_park")
        state.floor_claim_hold = False
        self.assertEqual(floor_auto._blocked(), "")

    def test_the_reverse_shadow_knows_every_claim_owner(self):
        # Review follow-up 1 (Muse B2): "holding the floor for <activity>" used
        # to read floor_auto for every held tick.
        from features import arbiter, floor_auto
        expected = {"star_park": "star", "star_follow": "star", "hold": "star",
                    "target_farm": "target", "delve": "contract",
                    "rainbow": "grainbow", "climb": "floor_auto"}
        for activity, owner in expected.items():
            with self.subTest(activity=activity):
                state.floor_claim_activity = activity
                state.floor_claim_hold = True
                self.assertEqual(arbiter.legacy_owner(floor_auto._blocked()), owner)

    def test_trip_and_pause_outrank_the_claim_hold(self):
        # Review follow-up 1 (Muse M4).
        from features import arbiter, floor_auto
        state.floor_claim_activity = "star_park"
        state.floor_claim_hold = True
        state.smart_craft_trip = "crafting"
        self.assertEqual(floor_auto._blocked(), "floor trip active")
        self.assertEqual(arbiter.legacy_owner(floor_auto._blocked()), "smart_craft")
        state.smart_craft_trip = None
        state.automation_paused = True
        self.assertEqual(floor_auto._blocked(), "automation paused")
        self.assertEqual(arbiter.legacy_owner(floor_auto._blocked()), "paused")
