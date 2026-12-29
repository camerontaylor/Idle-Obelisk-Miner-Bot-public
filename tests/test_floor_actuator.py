"""Phase 4b: the floor actuator turns the activity claim into an action."""
import unittest
from unittest import mock

import config.app_state as state
from features import floors, targets
from features.actuators import floor as actuator
from features.beliefs import Belief
from features.policy.activities import Claim, FREE, HOLD
from tests.frame_helpers import isolate_temp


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
        isolate_temp(self, "floor-actuator-")
        self._saved = {name: getattr(state, name, None) for name in
                       ("floor_claim", "floor_claim_activity", "floor_claim_hold",
                        "floor_hold_until", "target_floor", "target_hold",
                        "automation_paused", "smart_craft_trip", "star_floor_active",
                        "floor_recheck_now",
                        "star_buff_seen_ts", "buff_frame_ts",
                        "delve_claim_token",
                        "delve_claim_run", "delve_claim_landed")}
        state.floor_claim = None
        state.floor_claim_activity = ""
        state.floor_claim_hold = False
        state.floor_hold_until = 0.0
        state.target_floor = None
        state.target_hold = ""
        state.automation_paused = False
        state.smart_craft_trip = None
        state.star_floor_active = False
        state.floor_recheck_now = False
        state.star_buff_seen_ts = 0.0
        state.buff_frame_ts = 0.0
        state.delve_claim_token = None
        state.delve_claim_run = None
        state.delve_claim_landed = 0.0
        self.logs = []
        self._floors = (floors._buff_parked, floors._parked_final, floors._parked_floor)

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(state, name, value)
        floors._buff_parked, floors._parked_final, floors._parked_floor = self._floors

    def _reconcile(self, claim, beliefs=None, now=1000.0, buff=None):
        # A `star_park` move only lands while the star buff is still running
        # (owner 2026-12-27), so a test that expects one passes `buff=True`.
        # The default leaves the timestamp alone: a live buff makes
        # `floors.floor_waiter()` report a waiting park, which other
        # conditions (delve) branch on.
        if buff is not None:
            state.star_buff_seen_ts = float(now) if buff else 0.0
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

    def test_climb_runs_floor_auto_so_the_game_descends_deeper(self):
        # The free-floor fallback means the game's auto-descend is ON. Floor 72
        # is deeper, so a climb to 72 is this model working, not a reversal.
        claim = Claim("climb", FREE, why="no activity claims the floor")
        self.assertEqual(actuator.plan(claim).kind, actuator.AUTO)
        result, auto = self._reconcile(claim)
        self.assertEqual(result, "auto")
        self.assertIs(auto.call_args.args[0], True)
        self.assertFalse(state.floor_claim_hold)
        self.assertEqual(state.floor_claim_activity, "climb")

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

    def test_a_stars_star_park_is_a_follow_hold_not_a_buff_park(self):
        # `star_park` is only the priority label in `stars`; the legacy view
        # must record a final follow, not a buff park.
        claim = Claim("star_park", HOLD, why="star buff: following", buff_park=False)
        result, _auto = self._reconcile(claim)
        self.assertEqual(result, "auto")
        self.assertTrue(state.star_floor_active)
        self.assertFalse(floors._buff_parked)
        self.assertTrue(floors._parked_final)

    def test_no_star_move_while_a_menu_hides_the_buff_column(self):
        # The buff counts as on behind the menu, but only a buff seen recently
        # may move the miner (owner 2026-12-27); nothing is published.
        state.star_buff_seen_ts = state.buff_frame_ts = 970.0
        with mock.patch("features.targets.move_to") as move:
            result, auto = self._reconcile(Claim("star_park", 76, why="star buff"), _beliefs(floor=90))
        self.assertIn("not visible", result)
        move.assert_not_called()
        auto.assert_not_called()
        self.assertFalse(state.floor_claim_hold)

    def test_a_happybot_star_park_is_a_buff_park(self):
        claim = Claim("star_park", HOLD, why="star buff: keeping the park", buff_park=True)
        result, _auto = self._reconcile(claim)
        self.assertEqual(result, "auto")
        self.assertTrue(state.star_floor_active)
        self.assertTrue(floors._buff_parked)
        self.assertFalse(floors._parked_final)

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

    def test_the_target_status_says_farming_only_on_the_farm_floor(self):
        # Live 2026-12-27 15:58:03: "farming floor 85" with the miner on 73.
        for current, want in ((73, "waiting to move to floor 85 (miner on 73)"),
                              (85, "farming floor 85"), (None, "farming floor 85")):
            with self.subTest(current), mock.patch.object(state, "current_floor", current):
                self.assertEqual(targets._farm_status(85), want)

    def test_a_resume_with_an_unread_floor_takes_no_floor_action(self):
        # Live 2026-12-13 06:05: a hand move while paused. The resume marks the
        # floor stale; until floor_confirm reads the panel, neither the old
        # target floor nor an Auto/hold decision may act on the old belief.
        state.floor_recheck_now = True
        claim = Claim("target_farm", 60, why="the old read floor")
        with mock.patch.object(targets, "move_to", return_value="moved to floor 60") as move:
            result, auto = self._reconcile(claim, _beliefs(60, exact=False))
        self.assertIn("floor not read", result)
        move.assert_not_called()
        auto.assert_not_called()                                  # no Auto on or off
        self.assertIsNone(state.floor_claim)                      # nothing published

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

    def test_a_confirmed_floor_skips_the_panel_until_the_recheck(self):
        # 2026-12-20: the target claim opened Floor Select every ~31 s on its
        # farm floor; failed opens came in bursts and released the target
        actuator._panel_confirmed.clear()
        claim = Claim("target_farm", 73)
        with mock.patch.object(targets, "move_to", return_value="on floor 73") as move, \
                mock.patch.object(targets, "note_farmed") as farmed:
            first, _a = self._reconcile(claim, _beliefs(73), now=1000.0)
            second, auto = self._reconcile(claim, _beliefs(73), now=1031.0)
            guessed, _a = self._reconcile(claim, _beliefs(73, exact=False), now=1062.0)
            later, _a = self._reconcile(claim, _beliefs(73), now=1000.0 + actuator.KNOWN_FLOOR_RECHECK_S + 1)
        self.assertEqual((first, second, later), ("on floor 73", "on floor 73 (tracked)", "on floor 73"))
        self.assertNotEqual(guessed, "on floor 73 (tracked)")      # not exact: no skip
        self.assertEqual(move.call_count, 2)
        self.assertFalse(auto.call_args[0][0])                     # Auto stays off on the farm floor
        self.assertGreaterEqual(farmed.call_count, 2)
        # a move to another floor forgets the confirmation
        with mock.patch.object(targets, "move_to", return_value="moved to floor 54") as move:
            self._reconcile(Claim("star_park", 54), _beliefs(73), now=1400.0, buff=True)
        with mock.patch.object(targets, "move_to", return_value="on floor 73") as move:
            self._reconcile(claim, _beliefs(73), now=1401.0)
        move.assert_called_once()

    def test_already_there_is_reported_by_the_panel(self):
        actuator._panel_confirmed.clear()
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
        # A second tick during the hold must not queue again while the claim
        # token is still owned by a pending trigger entry.
        with mock.patch("features.workflows.queue_run") as queue2, \
                mock.patch("features.workflows.claim_token_pending", return_value=True):
            result, _auto = self._reconcile(claim, now=1010.0)
        self.assertIn("contract floor hold", result)
        queue2.assert_not_called()

    def test_the_hold_length_comes_from_the_claim(self):
        """Audit B8: 45 s was written in three places (the claim's expiry in
        `activities`, `_queue_delve`'s hold and its landed-jump tolerance). A
        120 s hold must hold for 120 s and still accept a jump that landed
        60 s into it."""
        state.floor_hold_until = 0.0
        claim = Claim("delve", 55, expires=1120.0, hold_s=120.0)
        with mock.patch.object(floors, "delve_on", return_value=True), \
                mock.patch("features.workflows.queue_run", return_value=True):
            result, _auto = self._reconcile(claim, now=1000.0)
        self.assertIn("requested", result)
        self.assertEqual(state.floor_hold_until, 1120.0)        # not 1045
        state.delve_claim_landed = 1060.0                       # landed 60 s in
        with mock.patch("features.workflows.claim_token_pending", return_value=False), \
                mock.patch("features.workflows.queue_run") as queue:
            result, _auto = self._reconcile(claim, now=1080.0)
        queue.assert_not_called()
        self.assertIn("contract floor hold", result)

    def test_the_queued_delve_run_passes_the_gate_then_the_hold_blocks_it(self):
        # Review follow-up 2 (B1-cycle): the token is bound to the queued run.
        # `_run_queue` marks `delve_claim_run` for that run only; an inner
        # re-check passes too, while a scheduler run in the window does not.
        import time
        from features import workflows
        now = time.time()
        state.floor_hold_until = 0.0
        claim = Claim("delve", 55, expires=now + 45)
        with mock.patch.object(floors, "delve_on", return_value=True), \
                mock.patch("features.workflows.queue_run", return_value=True):
            result, _auto = self._reconcile(claim, now=now)
            self.assertIn("requested", result)
            self.assertGreater(state.floor_hold_until, now)    # hold set after queue
            token = state.delve_claim_token
            self.assertTrue(token)
            self.assertFalse(workflows._cond_delve_active({}, "delve", None)[0])  # scheduler
            state.delve_claim_run = token
            self.assertTrue(workflows._cond_delve_active({}, "delve", None)[0])
            self.assertTrue(workflows._cond_delve_active({}, "delve", None)[0])   # inner re-check
            state.delve_claim_run = None
            self.assertFalse(workflows._cond_delve_active({}, "delve", None)[0])

    def test_a_star_park_on_another_floor_moves_back(self):
        # Live 01995ed: the remembered park is 46, the floor reads 2. The
        # activity must claim the move, not keep Auto off on floor 2.
        from tests.test_policy_activities import NOW, belief, make
        from features.policy import activities
        b = make(floor=2, star_floors=(46,))
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(46)
        claim = activities.decide(b, activities.params_from(b["strategy"].value, b, now=NOW))
        self.assertEqual((claim.activity, claim.floor), ("star_follow", 46))
        with mock.patch.object(targets, "move_to", return_value="moved to floor 46") as move:
            result, auto = self._reconcile(claim, b)
        self.assertEqual(result, "moved to floor 46")
        self.assertEqual(move.call_args[0][3], 46)
        self.assertFalse(auto.call_args[0][0])                    # Auto off after the move
        self.assertEqual(floors._parked_floor, 46)
        self.assertTrue(state.star_floor_active)

    def test_the_same_star_park_holds_on_the_read_floor(self):
        from tests.test_policy_activities import NOW, belief, make
        from features.policy import activities
        b = make(floor=46, star_floors=(46,))
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(46)
        claim = activities.decide(b, activities.params_from(b["strategy"].value, b, now=NOW))
        self.assertEqual((claim.activity, claim.floor), ("star_follow", HOLD))
        with mock.patch.object(targets, "move_to") as move:
            result, auto = self._reconcile(claim, b)
        move.assert_not_called()
        self.assertEqual(result, "auto")
        self.assertFalse(auto.call_args[0][0])
        self.assertTrue(state.floor_claim_hold)

    def test_a_star_park_move_is_abandoned_when_the_buff_ended_first(self):
        # Live 2026-12-27 15:17: the buff ended after 9 s ("star buff ended
        # after 9s; zodiac box never seen"), and star_park still moved the
        # miner from the run floor back to floor 59 for a maxed star. The
        # claim checks the buff, but the move lands a sign read later, so the
        # actuator checks it again right before the tap (owner: option 1).
        with mock.patch.object(targets, "move_to", return_value="moved to floor 59") as move:
            result, auto = self._reconcile(Claim("star_park", 59), _beliefs(72), buff=False)
        move.assert_not_called()
        self.assertEqual(result, "star buff ended before the move to floor 59")
        auto.assert_not_called()                 # the failed-move path: Auto is left alone
        self.assertIsNone(state.target_floor)
        # and nothing is published: a claim that was not acted on must not keep
        # the floor Auto guard blocked or make a target stand down (PR #245).
        self.assertFalse(state.floor_claim_hold)
        self.assertEqual(state.floor_claim_activity, "")
        self.assertIsNone(state.floor_claim)

    def test_a_follow_move_made_for_the_buff_is_abandoned_too(self):
        # A maxed star star_follow takes only for the buff (PR #244).
        for needs, moves in ((True, 0), (False, 1)):
            with self.subTest(needs), \
                    mock.patch.object(targets, "move_to", return_value="moved to floor 59") as move:
                self._reconcile(Claim("star_follow", 59, needs_buff=needs), _beliefs(72), buff=False)
                self.assertEqual(move.call_count, moves)

    def test_a_star_park_move_still_happens_while_the_buff_runs(self):
        with mock.patch.object(targets, "move_to", return_value="moved to floor 59") as move:
            result, _ = self._reconcile(Claim("star_park", 59), _beliefs(72), buff=True)
        self.assertEqual(move.call_args[0][3], 59)
        self.assertEqual(result, "moved to floor 59")

    def test_another_activitys_move_ignores_the_star_buff(self):
        # Only star_park is gated: a target farm move must not depend on a buff.
        with mock.patch.object(targets, "move_to", return_value="moved to floor 59") as move:
            result, _ = self._reconcile(Claim("target_farm", 59), _beliefs(72), buff=False)
        self.assertEqual(move.call_args[0][3], 59)
        self.assertEqual(result, "moved to floor 59")

    def test_a_refused_delve_queue_leaves_auto_alone(self):
        # Review follow-up 2 (M5): do not turn Auto off for a jump that never
        # got queued, and do not publish a hold that cannot be acted on.
        state.floor_hold_until = 0.0
        claim = Claim("delve", 55, expires=1045.0)
        with mock.patch.object(floors, "delve_on", return_value=True), \
                mock.patch("features.workflows.queue_run", return_value=False):
            result, auto = self._reconcile(claim, now=1000.0)
        self.assertEqual(result, "Deep Delve trigger refused")
        auto.assert_not_called()
        self.assertFalse(state.floor_claim_hold)

    def test_a_live_hold_without_a_landed_jump_requeues(self):
        # Review follow-up 2 (B1-cycle): duplicate-dropped/expired queues must
        # not leave the hold with no retry.
        state.floor_hold_until = 1040.0
        state.delve_claim_token = None
        state.delve_claim_landed = 0.0
        claim = Claim("delve", 55, expires=1045.0)
        with mock.patch.object(floors, "delve_on", return_value=True), \
                mock.patch("features.workflows.queue_run", return_value=True) as queue:
            result, _auto = self._reconcile(claim, now=1000.0)
        self.assertIn("requested", result)
        queue.assert_called_once()
        self.assertEqual(state.floor_hold_until, 1045.0)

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

    def test_the_replay_maps_every_claim_owner(self):
        # The pre-4b reverse shadow's guard decoder now lives in the replay
        # tool, the only reader of old journals (audit 2026-12-13, D6).
        from features import floor_auto
        from tools.strategy_replay import _owner_from_guard
        expected = {"star_park": "star", "star_follow": "star",
                    "hold": "floor_auto", "vein_spend": "star",
                    "target_farm": "target", "delve": "contract",
                    "rainbow": "grainbow", "climb": "floor_auto"}
        for activity, owner in expected.items():
            with self.subTest(activity=activity):
                state.floor_claim_activity = activity
                state.floor_claim_hold = True
                self.assertEqual(_owner_from_guard(floor_auto._blocked()), owner)

    def test_the_replay_map_covers_every_activity(self):
        # A new activity must be given its pre-4b owner name, or an old
        # journal with that claim in it reads as floor_auto. The map keeps
        # `rainbow` (the Grainbow claim; PR 1 of docs/COMBO_ROWS_PLAN.md
        # removed the activity) so an old journal still reads its owner.
        from features.policy import activities
        from tools import strategy_replay
        self.assertEqual(set(activities.ACTIVITY_ORDER),
                         set(strategy_replay.CLAIM_LEGACY_OWNER) - {"rainbow"})
        self.assertEqual(strategy_replay.CLAIM_LEGACY_OWNER["rainbow"], "grainbow")

    def test_trip_and_pause_outrank_the_claim_hold(self):
        # Review follow-up 1 (Muse M4).
        from features import floor_auto
        from tools.strategy_replay import _owner_from_guard
        state.floor_claim_activity = "star_park"
        state.floor_claim_hold = True
        state.smart_craft_trip = "crafting"
        self.assertEqual(floor_auto._blocked(), "floor trip active")
        self.assertEqual(_owner_from_guard(floor_auto._blocked()), "smart_craft")
        state.smart_craft_trip = None
        state.automation_paused = True
        self.assertEqual(floor_auto._blocked(), "automation paused")
        self.assertEqual(_owner_from_guard(floor_auto._blocked()), "paused")


class ClaimMemoryTest(unittest.TestCase):
    """Audit B3: the contract hold is remembered here, and only for a claim
    that was actually applied. The workflow step and the journal pass no
    longer write the memory, so a paused tick, a resume without a read floor
    or a refused queue cannot leave a phantom 45 s hold behind."""

    def setUp(self):
        self._saved = {name: getattr(state, name, None) for name in
                       ("floor_hold_until", "automation_paused", "floor_recheck_now",
                        "delve_claim_token", "delve_claim_landed", "smart_craft_trip")}
        state.floor_hold_until = 0.0
        state.automation_paused = False
        state.floor_recheck_now = False
        state.delve_claim_token = None
        state.delve_claim_landed = 0.0
        state.smart_craft_trip = None
        self.memory = {}
        self._patch = mock.patch("features.policy.activities.memory", return_value=self.memory)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        for name, value in self._saved.items():
            setattr(state, name, value)

    def reconcile(self, now=1000.0, beliefs=None):
        claim = Claim("delve", 55, expires=now + 45.0)
        with mock.patch.object(actuator, "_auto", return_value="auto"):
            return actuator.reconcile(claim, beliefs if beliefs is not None else _beliefs(55),
                                      lambda: object(), lambda *a, **k: None,
                                      lambda s: None, lambda m: None, now)

    def test_an_applied_delve_claim_is_remembered(self):
        with mock.patch("features.workflows.queue_run", return_value=True):
            result = self.reconcile()
        self.assertIn("requested", result)
        self.assertEqual(self.memory["delve"]["expires"], 1045.0)

    def test_a_paused_tick_remembers_nothing(self):
        state.automation_paused = True
        self.assertIn("paused", self.reconcile())
        self.assertNotIn("delve", self.memory)

    def test_a_resume_without_a_read_floor_remembers_nothing(self):
        state.floor_recheck_now = True
        with mock.patch("features.workflows.queue_run") as queue:
            self.assertIn("pause resume", self.reconcile(beliefs=_beliefs(None, exact=False)))
        queue.assert_not_called()
        self.assertNotIn("delve", self.memory)

    def test_a_refused_queue_remembers_nothing(self):
        with mock.patch("features.workflows.queue_run", return_value=False):
            self.assertEqual(self.reconcile(), "Deep Delve trigger refused")
        self.assertNotIn("delve", self.memory)

    def test_a_live_hold_keeps_the_standing_claim(self):
        state.floor_hold_until = 1040.0
        state.delve_claim_token = "tok"
        with mock.patch("features.workflows.queue_run") as queue, \
                mock.patch("features.workflows.claim_token_pending", return_value=True):
            self.assertIn("contract floor hold", self.reconcile())
        queue.assert_not_called()
        self.assertEqual(self.memory["delve"]["expires"], 1045.0)
