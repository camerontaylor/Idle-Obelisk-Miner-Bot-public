"""Phase 4b star parity: the sign refresh and mode-aware buff parks."""
import time
import unittest
from unittest import mock

import numpy as np

import config.app_state as state
from features import (arbiter, beliefs, catcher, detect_floor, drone_pause, floors,
                      targets, workflows)
from features import zodiac as floors_zodiac
from features.beliefs import Belief
from features.policy import activities
from tests.test_policy_activities import belief, deep, make
from tests.frame_helpers import isolate_temp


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
                mock.patch.object(floors, "_show_tab", side_effect=lambda sc, t, sl, w: sc()), \
                mock.patch.object(floors, "_world_signs", return_value=[]):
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

    def test_a_drone_pause_mode_no_longer_skips_the_read(self):
        """The paused-rainbow skip that used to precede the screen went with
        Grainbow hunting (PR 1 of docs/COMBO_ROWS_PLAN.md): a mode left on is
        switched off by `floors._manage_drone_mode`, and the panel is read."""
        taps = []
        with mock.patch.object(floors, "_open_panel", return_value=object()) as opened, \
                mock.patch.object(floors, "_note_panel"), \
                mock.patch.object(floors, "on_mine", return_value=True), \
                mock.patch.object(drone_pause, "_last_mode", "grainbow"), \
                mock.patch.object(catcher, "rainbow_lasting", return_value=5.0), \
                mock.patch.object(floors, "sign_floors", return_value=[3, 9]), \
                mock.patch.object(floors, "_show_tab", side_effect=lambda sc, t, sl, w: sc()), \
                mock.patch.object(floors, "_world_signs", return_value=[]):
            out = floors.refresh_sign_floors(_mine_frame, lambda *xy: taps.append(xy),
                                             lambda _seconds: None)
        self.assertEqual(out, (3, 9))
        self.assertEqual(floors._sign_floors, (3, 9))
        self.assertEqual(taps[-1], floors.PANEL_CLOSE)
        opened.assert_called_once()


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

    def test_a_failed_look_is_retried_after_a_minute_not_ten(self):
        """2026-12-18: the first look after a restart did not open the panel
        and the next was 600 s away; a star buff ran out meanwhile."""
        decision = mock.Mock(claim={"activity": "climb", "floor": activities.FREE})
        floors._sign_looked = 10000.0                      # failed: no read after it
        with mock.patch.object(floors, "active_priority", return_value="stars"):
            self.assertFalse(workflows._star_signs_due(decision, 10000.0 + floors.SIGN_RETRY_S - 1))
            self.assertTrue(workflows._star_signs_due(decision, 10000.0 + floors.SIGN_RETRY_S))
        # A successful look (read after the look started) keeps the long interval.
        floors._sign_floors = (46,)
        floors._sign_floors_ts = 10001.0
        decision = mock.Mock(claim={"activity": "star_follow", "floor": 46})
        with mock.patch.object(workflows, "_sign_rotation_on_park", return_value=False):
            self.assertFalse(workflows._star_signs_due(decision, 10001.0 + floors.SIGN_RETRY_S + 1))
            self.assertTrue(workflows._star_signs_due(decision, 10001.0 + floors.SIGN_RECHECK_S))

    def test_a_panel_that_does_not_open_is_logged(self):
        lines = []
        img = np.zeros((1600, 900, 3), np.uint8)
        with mock.patch.object(floors, "on_mine", return_value=True), \
                mock.patch.object(floors, "_read_sign_panel", return_value=(None, 1)):
            out = floors.refresh_sign_floors(lambda: img, lambda *a: None, lambda s: None, lines.append)
        self.assertIsNone(out)
        self.assertTrue(any("did not open" in line for line in lines), lines)
        self.assertGreater(floors._sign_looked, 0.0)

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

    def test_a_star_buff_reads_the_signs_in_pets_even_under_a_vein_spend_claim(self):
        # owner 2026-12-15: pets chases stars while a star buff runs
        for activity in ("vein_spend", "target_farm", "climb"):
            decision = mock.Mock(claim={"activity": activity, "floor": 45})
            with self.subTest(activity=activity, buff=True), \
                    mock.patch.object(floors, "active_priority", return_value="progression"), \
                    mock.patch.object(floors, "climb_done", return_value=False), \
                    mock.patch.object(floors, "star_buff_active", return_value=True):
                self.assertTrue(workflows._star_signs_due(decision, 10000.0))
            with self.subTest(activity=activity, buff=False), \
                    mock.patch.object(floors, "active_priority", return_value="progression"), \
                    mock.patch.object(floors, "climb_done", return_value=False), \
                    mock.patch.object(floors, "star_buff_active", return_value=False):
                self.assertFalse(workflows._star_signs_due(decision, 10000.0))


class OnlyMaxedSignsTest(unittest.TestCase):
    """2026-12-27: the signs read early in a run were all maxed, so the list
    was never read again and Orion (floors 65-75) stayed unseen."""

    def setUp(self):
        from features import zodiac
        others = frozenset(zodiac.SIGNS) - {"orion"}
        climb = {"activity": "climb", "floor": activities.FREE}
        self.climb = mock.Mock(claim=climb)
        for patch in (mock.patch.object(floors, "_sign_floors", (2, 9, 17)),
                      mock.patch.object(floors, "_sign_names", {2: "capricorn", 9: "taurus", 17: "virgo"}),
                      mock.patch.object(floors, "_sign_floors_ts", 1000.0),
                      mock.patch.object(floors, "_sign_looked", 999.0),
                      mock.patch.object(floors, "_max_floor", 80),
                      mock.patch.object(floors, "star_max_floor", return_value=78),
                      mock.patch.object(floors, "active_priority", return_value="stars"),
                      mock.patch.object(floors, "star_buff_active", return_value=True),
                      mock.patch.object(zodiac, "maxed_signs", return_value=others),
                      mock.patch.object(state, "star_floor_active", False, create=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_list_is_read_again_after_the_interval(self):
        self.assertFalse(workflows._star_signs_due(self.climb, 1000.0 + floors.SIGN_RECHECK_S - 1))
        self.assertTrue(workflows._star_signs_due(self.climb, 1000.0 + floors.SIGN_RECHECK_S))

    def test_a_target_claim_does_not_stop_the_read_during_the_buff(self):
        target = mock.Mock(claim={"activity": "target_farm", "floor": 78})
        self.assertTrue(workflows._star_signs_due(target, 5000.0))

    def test_no_visit_before_orion_can_show(self):
        with mock.patch.object(floors, "_max_floor", 64):
            self.assertFalse(workflows._star_signs_due(self.climb, 5000.0))

    def test_a_maxed_star_is_looked_for_during_a_buff_when_chased(self):
        for on, buff, want in ((True, True, True), (True, False, False), (False, True, False)):
            with self.subTest(on=on, buff=buff), \
                    mock.patch.object(floors, "_max_floor", 30), \
                    mock.patch.object(floors, "star_buff_active", return_value=buff), \
                    mock.patch.object(floors.s, "STAR_CHASE_MAXED", on, create=True):
                self.assertEqual(workflows._star_signs_due(self.climb, 5000.0), want)

    def test_the_target_yields_only_once_orion_is_known(self):
        self.assertEqual(floors.target_yield(), "")
        with mock.patch.object(floors, "_sign_floors", (2, 9, 75)), \
                mock.patch.object(floors, "_sign_names", {2: "capricorn", 9: "taurus", 75: "orion"}):
            self.assertEqual(floors.star_target(), 75)
            self.assertEqual(floors.target_yield(), "the star buff is on")
            self.assertFalse(workflows._star_signs_due(self.climb, 5000.0))


    def test_no_yield_when_neither_star_activity_is_switched_on(self):
        # Owner 2026-12-27: "Targets don't need to yield to star buff when
        # star follow is not toggled on." Live 17:15:32, with both activities
        # already off in the strategy, target_upgrade still logged "yielding
        # the floor (the star buff is on)": star_floor_ready() asks whether a
        # star floor could take the miner, not whether anything may move it.
        with mock.patch.object(floors, "_sign_floors", (2, 9, 75)), \
                mock.patch.object(floors, "_sign_names", {2: "capricorn", 9: "taurus", 75: "orion"}):
            self.assertEqual(floors.target_yield(), "the star buff is on")
            for acts in (("target_farm", "hold"), ()):
                with self.subTest(acts=acts), \
                        mock.patch.object(floors.policy, "current",
                                          return_value=mock.Mock(activities=acts)):
                    self.assertEqual(floors.target_yield(), "")

    def test_either_star_activity_alone_still_yields(self):
        with mock.patch.object(floors, "_sign_floors", (2, 9, 75)), \
                mock.patch.object(floors, "_sign_names", {2: "capricorn", 9: "taurus", 75: "orion"}):
            for acts in (("star_park",), ("star_follow",), ("star_park", "star_follow")):
                with self.subTest(acts=acts), \
                        mock.patch.object(floors.policy, "current",
                                          return_value=mock.Mock(activities=acts)):
                    self.assertEqual(floors.target_yield(), "the star buff is on")

    def test_chase_maxed_yields_to_a_maxed_star_but_keeps_looking(self):
        with mock.patch.object(floors.s, "STAR_CHASE_MAXED", True, create=True):
            self.assertEqual(floors.target_yield(), "the star buff is on")
            self.assertTrue(workflows._star_signs_due(self.climb, 5000.0))

    def test_an_outgrown_maxed_list_is_read_before_it_is_chased(self):
        star = mock.Mock(claim={"activity": "star_park", "floor": 17})
        soon = 1000.0 + floors.SIGN_RETRY_S
        with mock.patch.object(floors, "_sign_read_max", 20):
            self.assertTrue(workflows._star_signs_due(star, soon))
            self.assertFalse(workflows._star_signs_due(star, soon - 1))
        with mock.patch.object(floors, "_sign_read_max", 80):
            self.assertFalse(workflows._star_signs_due(star, soon))


class IncompleteSignReadTest(unittest.TestCase):
    """Live 2026-12-27: Orion, the only star below its cap, was missing from
    three reads and the bot parked on a maxed star."""

    NAMES = ("_sign_floors", "_sign_floors_ts", "_sign_looked", "_sign_names", "_sign_read_max",
             "_sign_missing", "_max_floor", "_world1_done", "_climb_logged")

    def setUp(self):
        for name in self.NAMES:
            self.addCleanup(setattr, floors, name, getattr(floors, name))
        floors._max_floor, floors._sign_missing = 94, False
        floors._world1_done = floors._climb_logged = True
        levels = {name: 50 for name in floors_zodiac.SIGNS}
        levels["orion"] = 2
        for patch in (mock.patch.object(floors_zodiac, "levels", return_value=levels),
                      mock.patch.object(floors_zodiac, "maxed_signs",
                                        return_value=frozenset(floors_zodiac.SIGNS) - {"orion"}),
                      mock.patch.object(floors.s, "STAR_MAX_FLOOR", 78, create=True),
                      mock.patch.object(floors, "active_priority", return_value="stars"),
                      mock.patch.object(floors, "_open_panel", return_value=object()),
                      mock.patch.object(floors, "_note_panel")):
            patch.start()
            self.addCleanup(patch.stop)

    def _read(self, passes, econ_floor=0):
        """`passes`: {floor: sign} per pass over the tabs, split by world.
        Returns (floors read, tabs shown, log)."""
        shown, logged = [], []
        state_ = {"pass": -1}

        def tab(_screen, _tap, _sleep, world):
            state_["pass"] += world == 1
            shown.append(world)
            return world

        def signs(world):
            now = passes[min(state_["pass"], len(passes) - 1)]
            low, high = {1: (1, 42), 2: (43, 72), 3: (73, 999)}[world]
            return {f: n for f, n in now.items() if low <= f <= high}

        def world_signs(screen, tap, sleep, world, names):
            tab(screen, tap, sleep, world)
            names.update(signs(world))
            return sorted(signs(world))

        with mock.patch.object(floors, "_show_tab", tab), \
                mock.patch.object(floors, "settled_sign_frame", side_effect=lambda _sc, _sl, img: img), \
                mock.patch.object(floors, "sign_floors", side_effect=lambda w: sorted(signs(w))), \
                mock.patch.object(floors, "sign_map", side_effect=lambda w: signs(w)), \
                mock.patch.object(floors, "_world_signs", world_signs), \
                mock.patch("features.econ.deepest_floor", return_value=econ_floor), \
                mock.patch.object(floors, "bot_log", lambda m, *a: logged.append(m)):
            out, _tab = floors._read_sign_panel(None, lambda *xy: None, lambda _s: None)
        return out, shown, logged

    def test_a_restart_restores_the_deepest_floor_before_the_read(self):
        floors._max_floor = None
        out, shown, _log = self._read([{4: "libra", 60: "gemini", 73: "orion"}], econ_floor=94)
        self.assertEqual((out, shown), ([4, 60, 73], [1, 2, 3]))
        self.assertEqual(floors.star_target(), 73)

    def test_a_covered_star_is_found_on_another_pass(self):
        whole = {6: "taurus", 59: "scorpio", 67: "orion"}
        out, shown, logged = self._read([{6: "taurus", 59: "scorpio"}, whole])
        self.assertEqual((out, shown), ([6, 59, 67], [1, 2, 3] * 2))
        self.assertFalse(floors.signs_incomplete())
        self.assertTrue(any("without orion" in line and "found" in line for line in logged), logged)

    def test_a_star_still_missing_is_looked_for_again_soon(self):
        out, shown, _log = self._read([{6: "taurus", 59: "scorpio"}])
        self.assertEqual(out, [6, 59])
        self.assertEqual(len(shown), 3 * (1 + floors.SIGN_REREADS))      # bounded
        self.assertTrue(floors.signs_incomplete())
        floors._sign_floors_ts = floors._sign_looked = 1000.0
        soon = 1000.0 + floors.SIGN_RETRY_S
        for activity in ("star_park", "climb"):
            decision = mock.Mock(claim={"activity": activity, "floor": 59})
            with mock.patch.object(workflows, "_star_following_now", return_value=True):
                self.assertTrue(workflows._star_signs_due(decision, soon), activity)
                self.assertFalse(workflows._star_signs_due(decision, soon - 1), activity)

    def test_no_extra_pass_when_the_star_need_not_show(self):
        short = {6: "taurus", 59: "scorpio"}
        for why, setup in (("shallow run", lambda: setattr(floors, "_max_floor", 74)),
                           ("an unread glyph on its floor", lambda: short.update({67: None}))):
            with self.subTest(why):
                floors._max_floor = 94
                setup()
                _out, shown, _log = self._read([short])
                self.assertEqual(shown.count(1), 1)
        short.pop(67)
        floors._max_floor = 94
        with mock.patch.object(floors_zodiac, "maxed_signs", return_value=frozenset(floors_zodiac.SIGNS)):
            self.assertEqual(self._read([short])[1].count(1), 1)
        with mock.patch.object(floors_zodiac, "levels", return_value={}):
            self.assertEqual(self._read([short])[1].count(1), 1)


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
    def _decide(beliefs, now, claim_memory=None):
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
                        mock.patch.object(arbiter, "decide", return_value=decision), \
                        mock.patch.object(floors, "on_mine", return_value=True), \
                        mock.patch.object(drone_pause, "_last_mode", None), \
                        mock.patch.object(catcher, "rainbow_lasting", return_value=0.0), \
                        mock.patch.object(arbiter, "shadow_star"), \
                        mock.patch("features.actuators.floor.reconcile",
                                   return_value="on floor 46"):
                    self.assertTrue(workflows._step_star_floor({"type": "star_floor"}, {}))
                self.assertEqual(taps, [])


class StrategySwitchClaimTest(unittest.TestCase):
    """The claims read the strategy's activities, not the old floor-mode
    string: turning `star_follow` or `vein_spend` off, or leaving `contracts`
    without an excess Veinmorpher, must remove the claim through the real
    `_step_star_floor`."""

    def setUp(self):
        self._saved_floors = (floors._sign_floors, floors._sign_floors_ts,
                              floors._sign_looked)
        self._saved_state = {name: getattr(state, name, None) for name in
                             ("policy_claims", "automation_paused",
                              "smart_craft_trip", "floor_recheck_now")}
        now = time.time()
        floors._sign_floors = (55, 59)
        floors._sign_floors_ts = now
        floors._sign_looked = now
        state.policy_claims = {}
        state.automation_paused = False
        state.smart_craft_trip = None
        state.floor_recheck_now = False

    def tearDown(self):
        (floors._sign_floors, floors._sign_floors_ts,
         floors._sign_looked) = self._saved_floors
        for name, value in self._saved_state.items():
            if value is None and not hasattr(state, name):
                continue
            setattr(state, name, value)

    def _run(self, strategy, floor=30, **beliefs):
        b = make(floor=floor, star_floors=(55, 59), max_floor=60,
                 strategy=strategy, **beliefs)
        seen = []
        with mock.patch.object(workflows, "_game_io",
                               return_value=(_mine_frame, lambda *a: None,
                                             lambda _seconds: None)), \
                mock.patch("features.beliefs.snapshot", return_value=b), \
                mock.patch.object(arbiter, "shadow_star"), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch("features.actuators.floor.reconcile",
                           side_effect=lambda claim, *a, **k: seen.append(claim) or "ok"):
            self.assertTrue(workflows._step_star_floor({"type": "star_floor"}, {}))
        self.assertEqual(len(seen), 1)
        return seen[0]

    def test_star_follow_off_removes_the_star_follow_claim(self):
        off = deep({"star_park"}, floor_mode="stars")
        on = deep({"star_park", "star_follow"}, floor_mode="stars")
        self.assertEqual(self._run(off)["activity"], "climb")
        self.assertEqual(self._run(on)["activity"], "star_follow")

    def test_vein_spend_off_removes_the_pre_empting_claim(self):
        kwargs = dict(floor=62, veinmorph=1200,
                      cfg={"vein_excess": True, "star_max_floor": 60},
                      delve_live=True)
        off = deep({"delve", "star_follow"}, floor_mode="contracts")
        on = deep({"delve", "star_follow", "vein_spend"}, floor_mode="contracts")
        self.assertEqual(self._run(off, **kwargs)["activity"], "climb")
        self.assertEqual(self._run(on, **kwargs)["activity"], "vein_spend")

    def test_contracts_without_an_excess_veinmorpher_makes_no_star_move(self):
        strategy = deep({"star_park", "star_follow", "vein_spend"},
                        floor_mode="contracts")
        claim = self._run(strategy, cfg={"vein_excess": False})
        self.assertEqual(claim["activity"], "climb")
        self.assertNotIn(claim["activity"], ("star_park", "star_follow", "vein_spend"))


class DelveLatchTest(unittest.TestCase):
    """Live 2026-12-28: with the combo rows on nothing advanced the Deep Delve
    latch before the claim that needs it, so `delve` never got the floor."""

    def _claim(self, plenty):
        """The claim of one real floor step after a restart, real snapshot."""
        from features import targets
        strategy = deep({"delve"}, floor_mode="delve_stars")
        _record, section, genuine = floors.policy.current_snapshot_context()
        seen = []
        with mock.patch.object(workflows, "_game_io",
                               return_value=(_mine_frame, lambda *a: None, lambda _s: None)), \
                mock.patch.object(floors.policy, "current", return_value=strategy), \
                mock.patch.object(floors.policy, "current_snapshot_context",
                                  return_value=(strategy, section, genuine)), \
                mock.patch.object(floors.policy, "combo_rows_actuate", return_value=True), \
                mock.patch.object(floors, "excess", return_value=(10000, 300)), \
                mock.patch.object(floors, "_last_early", {"plenty": plenty, "transmuter": 5}), \
                mock.patch.object(floors, "_delve_live", False), \
                mock.patch.object(targets, "_armed", False), \
                mock.patch.object(state, "target_hold", "", create=True), \
                mock.patch.object(state, "policy_claims", {}, create=True), \
                mock.patch.object(state, "floor_hold_until", 0.0, create=True), \
                mock.patch.object(state, "star_buff_seen_ts", 0.0, create=True), \
                mock.patch.object(arbiter, "shadow_star"), \
                mock.patch.object(workflows, "_star_signs_due", return_value=False), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch.object(workflows.state, "workflows_running", None, create=True), \
                mock.patch("features.floor_auto.restore_target_once"), \
                mock.patch("features.actuators.floor.reconcile",
                           side_effect=lambda claim, *a, **k: seen.append(claim) or "ok"):
            self.assertTrue(workflows._step_star_floor({"type": "star_floor"}, {}))
        self.assertEqual(len(seen), 1)
        return seen[0]["activity"]

    def test_excess_stocks_give_delve_the_floor_with_combo_rows_on(self):
        self.assertEqual(self._claim(34103), "delve")

    def test_stocks_below_the_excess_leave_the_floor_free(self):
        self.assertEqual(self._claim(900), "climb")


class ResumeAfterExternalMoveTest(unittest.TestCase):
    """A pause can hide a hand move (live 2026-12-13 06:05: 60 -> 2). The
    resume marks the floor stale; no claim may move or hold on the old belief
    until floor_confirm reads the panel, then the star claim returns to the
    star floor."""

    def setUp(self):
        isolate_temp(self, "star-resume-")
        self._missing = object()
        self._saved_floors = {name: getattr(floors, name) for name in
                              ("_sign_floors", "_sign_floors_ts", "_sign_looked",
                               "_max_floor", "_parked_floor", "_parked_final")}
        self._saved_state = {name: getattr(state, name, self._missing) for name in
                             ("star_floor_active", "policy_claims", "current_floor",
                              "current_floor_stale", "current_floor_stale_since",
                              "current_floor_ts", "current_floor_source",
                              "floor_recheck_now", "floor_claim", "floor_claim_activity",
                              "floor_claim_hold")}
        now = time.time()
        floors._sign_floors = (60,)
        floors._sign_floors_ts = now
        floors._sign_looked = now
        floors._max_floor = 60
        floors._parked_floor = 60
        floors._parked_final = True
        state.star_floor_active = True
        state.policy_claims = {}
        state.current_floor = 60
        state.current_floor_stale = False
        state.current_floor_stale_since = 0.0
        state.current_floor_ts = now
        state.current_floor_source = "move"
        state.floor_recheck_now = False
        state.floor_claim = None
        state.floor_claim_activity = ""
        state.floor_claim_hold = False

    def tearDown(self):
        for name, value in self._saved_floors.items():
            setattr(floors, name, value)
        for name, value in self._saved_state.items():
            if value is self._missing:
                if hasattr(state, name):
                    delattr(state, name)
            else:
                setattr(state, name, value)

    @staticmethod
    def _strategy():
        return deep({"star_park", "star_follow"}, floor_mode="stars", prestige="never")

    def _beliefs(self, floor, exact):
        b = make(floor=floor, exact=exact, star_floors=(60,), max_floor=60,
                 strategy=self._strategy(), parked_floor=60)
        b["star_floor_active"] = belief(True)
        return b

    @staticmethod
    def _decide(beliefs, now, claim_memory=None):
        params = activities.params_from(beliefs["strategy"].value, beliefs, now=now,
                                        memory=claim_memory)
        return mock.Mock(claim=activities.decide(beliefs, params))

    def _step(self, pre, logs):
        with mock.patch.object(workflows, "_game_io",
                               return_value=(_mine_frame, lambda *a: None,
                                             lambda _seconds: None)), \
                mock.patch("features.beliefs.snapshot", return_value=pre), \
                mock.patch.object(arbiter, "decide", side_effect=self._decide), \
                mock.patch.object(arbiter, "shadow_star"), \
                mock.patch.object(workflows, "_log_step",
                                  side_effect=lambda msg, *a: logs.append(msg)), \
                mock.patch("features.actuators.floor._auto") as auto, \
                mock.patch.object(targets, "move_to", return_value="moved to floor 60") as move:
            self.assertTrue(workflows._step_star_floor({"type": "star_floor"}, {}))
        return auto, move

    def test_a_resume_waits_for_the_read_then_returns_to_the_star_floor(self):
        detect_floor.recheck_after_pause()
        stale = beliefs.snapshot()
        self.assertFalse(stale["floor"].exact)
        self.assertIsNone(detect_floor.known_floor())

        logs = []
        auto, move = self._step(self._beliefs(60, exact=False), logs)
        self.assertTrue(any("floor not read" in line for line in logs), logs)
        auto.assert_not_called()
        move.assert_not_called()
        self.assertIsNone(state.floor_claim)

        taps = []
        def _read_panel(_img):
            detect_floor.note(2, "panel")
            return 2
        with mock.patch.object(workflows, "_game_io",
                               return_value=(_mine_frame, lambda *xy: taps.append(xy),
                                             lambda _seconds: None)), \
                mock.patch.object(floors, "on_mine", return_value=True), \
                mock.patch.object(floors, "_open_panel", return_value=object()), \
                mock.patch.object(detect_floor, "note_panel", side_effect=_read_panel), \
                mock.patch.object(drone_pause, "_last_mode", None), \
                mock.patch.object(catcher, "rainbow_lasting", return_value=0.0), \
                mock.patch("features.metrics.record"), \
                mock.patch.object(workflows, "_log_step"):
            self.assertTrue(workflows._step_floor_confirm({"min_stale_s": 60}, {}))
        self.assertEqual((state.current_floor, state.current_floor_stale), (2, False))
        self.assertFalse(state.floor_recheck_now)
        self.assertEqual(detect_floor.known_floor(), 2)
        self.assertTrue(beliefs.snapshot()["floor"].exact)
        self.assertEqual(taps, [floors.PANEL_CLOSE])

        logs.clear()
        auto, move = self._step(self._beliefs(2, exact=True), logs)
        move.assert_called_once()
        self.assertEqual(move.call_args[0][3], 60)     # the star floor, now an exact read
        auto.assert_called_once()                     # Auto off after the move
        self.assertEqual(state.floor_claim_activity, "star_follow")
        self.assertTrue(state.floor_claim_hold)


class BlockedMoveReadsThePanelTest(ResumeAfterExternalMoveTest):
    """Live 2026-12-27 15:57:23-15:58:47: a claim for another floor, and the
    tracked floor went stale before the move. The step reads the panel and
    moves in the same pass instead of holding until the floor is known."""

    test_a_resume_waits_for_the_read_then_returns_to_the_star_floor = None

    def _beliefs(self, floor, exact):
        return make(floor=floor, exact=exact, max_floor=60, target_floor=60,
                    target_hold="upgrade_pickaxe",
                    strategy=deep({"target_farm"}, prestige="never"))

    def _pass(self, panel_floor):
        """One star step with the real floor_confirm; the panel shows `panel_floor`."""
        def read_panel(_img):
            if panel_floor is not None:
                detect_floor.note(panel_floor, "panel")
            return panel_floor

        def snapshot():
            known = detect_floor.known_floor()
            return self._beliefs(known or state.current_floor, exact=known is not None)

        logs, taps = [], []
        with mock.patch.object(workflows, "_game_io",
                               return_value=(_mine_frame, lambda *xy: taps.append(xy),
                                             lambda _seconds: None)), \
                mock.patch("features.beliefs.snapshot", side_effect=snapshot), \
                mock.patch.object(arbiter, "decide", side_effect=self._decide) as decide, \
                mock.patch.object(arbiter, "shadow_star"), \
                mock.patch.object(workflows, "_star_signs_due", return_value=False), \
                mock.patch.object(workflows, "_log_step",
                                  side_effect=lambda msg, *a: logs.append(msg)), \
                mock.patch.object(floors, "on_mine", return_value=True), \
                mock.patch.object(floors, "_open_panel", return_value=object()) as opened, \
                mock.patch.object(detect_floor, "note_panel", side_effect=read_panel), \
                mock.patch("features.metrics.record"), \
                mock.patch("features.actuators.floor._auto"), \
                mock.patch.object(targets, "move_to", return_value="moved to floor 60") as move:
            self.assertTrue(workflows._step_star_floor({"type": "star_floor"}, {}))
        return logs, opened, move, decide

    def _stale(self, seconds=19.0):
        state.current_floor = 42
        state.current_floor_stale = True
        state.current_floor_stale_since = time.time() - seconds

    def test_a_freshly_stale_floor_is_read_and_the_move_made_in_one_pass(self):
        self._stale()                                  # well below floor_confirm's 60 s
        logs, opened, move, decide = self._pass(42)
        opened.assert_called_once()
        move.assert_called_once()
        self.assertEqual(move.call_args[0][3], 60)
        self.assertEqual(decide.call_count, 2)         # decided again on the read floor
        self.assertFalse(any("guessed floor" in line for line in logs), logs)

    def test_an_unreadable_panel_still_never_moves_on_a_guess(self):
        self._stale()
        logs, opened, move, _decide = self._pass(None)
        opened.assert_called_once()
        move.assert_not_called()
        self.assertTrue(any("guessed floor" in line for line in logs), logs)

    def test_a_known_floor_needs_no_extra_read(self):
        state.current_floor = 42
        _logs, opened, move, decide = self._pass(42)
        opened.assert_not_called()
        move.assert_called_once()
        self.assertEqual(decide.call_count, 1)

    def test_a_pause_or_a_craft_trip_opens_nothing(self):
        for name, value in (("automation_paused", True), ("smart_craft_trip", "crafting")):
            with self.subTest(name), mock.patch.object(state, name, value, create=True):
                self._stale()
                _logs, opened, move, _decide = self._pass(42)
                opened.assert_not_called()
                move.assert_not_called()


class _ColdStartBase:
    """A fresh process has no sign list and decides `climb`."""

    def setUp(self):
        self._missing = object()
        self._saved_floors = {name: getattr(floors, name) for name in
                              ("_sign_floors", "_sign_floors_ts", "_sign_looked",
                               "_max_floor", "_parked_floor", "_parked_final")}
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
    """The first pass must read the panel and claim `star_follow`, like the old
    star step on a restart."""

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
                mock.patch.object(floors, "_show_tab", side_effect=lambda sc, t, sl, w: sc()), \
                mock.patch.object(floors, "_world_signs", return_value=[]), \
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


class StarLabelTest(unittest.TestCase):
    def test_the_replay_maps_both_star_activities_to_the_old_owner(self):
        """The pre-4b owner names now live in tools/strategy_replay.py, the
        only reader of old journals (audit 2026-12-13, D6)."""
        from tools.strategy_replay import _owner_from_guard
        self.assertEqual(_owner_from_guard("holding the floor for star_park"), "star")
        self.assertEqual(_owner_from_guard("holding the floor for star_follow"), "star")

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
