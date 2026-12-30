"""The policy tables of the Chain bomb, the drone pause mode, the fixed
toggles, the right "Drones Paused" toggle and the mine-hold decision field
(design 7.3-7.5, owner decisions f and j), and the suit actuator's retry
clock.

One test per row and per guard. The tables are pure: each test builds facts
from the values `facts.live` takes and the strategy record's rows. Which suits
are worn is not a table here: the combo rows decide it.
"""
import dataclasses
import unittest
from unittest import mock

from config import strategies
from features import drone_suits
from features.policy import chain, drones, facts, mine_holds


def live(floor=30, exact=True, applied=None, crit=None, paused=False,
         strategy=None, cfg=None, away=False):
    config = {"mine_holds": True, "mine_holds_min_floor": 60}
    config.update(cfg or {})
    return facts.live(floor=floor, exact=exact, applied=applied,
                      crit=crit, paused=paused, strategy=strategy or {},
                      cfg=config, away=away)


def strategy(**sections):
    return sections


class ChainTableTest(unittest.TestCase):
    def test_guard_6_paused_leaves_chain_alone(self):
        self.assertEqual(chain.decide(live(floor=65, paused=True)), (None, mock.ANY))

    def test_guard_2_guessed_floor_leaves_chain_alone(self):
        state, why = chain.decide(live(floor=65, exact=False))
        self.assertIsNone(state)
        self.assertIn("uncertain floor", why)

    def test_crit_floor_always_runs(self):
        """Floor 50 has a crit requirement (a game fact); even the paused
        default does not stop it."""
        state, why = chain.decide(live(floor=50, strategy=strategy(chain={"default": "paused"})))
        self.assertEqual((state, "crit floor" in why), ("running", True))

    def test_a_crit_floor_beats_every_strategy_row(self):
        rows = strategy(chain={"run_floor": 90, "default": "paused"})
        self.assertEqual(chain.decide(live(floor=50, crit=True, strategy=rows))[0], "running")
        self.assertIsNone(chain.decide(live(floor=50, crit=True, exact=False, strategy=rows))[0])
        self.assertIsNone(chain.decide(live(floor=50, crit=True, paused=True, strategy=rows))[0])

    def test_always_running_row(self):
        state, why = chain.decide(live(floor=20, strategy=strategy(chain={"always_running": True,
                                                                        "default": "paused"})))
        self.assertEqual((state, "always running" in why), ("running", True))

    def test_run_floor_row(self):
        rows = strategy(chain={"run_floor": 65, "default": "paused"})
        self.assertEqual(chain.decide(live(floor=65, strategy=rows))[0], "running")
        self.assertEqual(chain.decide(live(floor=60, strategy=rows))[0], "paused")

    def test_default_row_runs_unless_set(self):
        self.assertEqual(chain.decide(live(floor=60))[0], "running")
        self.assertEqual(chain.decide(live(floor=60, strategy=strategy(chain={"default": "paused"})))[0],
                         "paused")

    def test_a_bad_default_reads_as_running(self):
        self.assertEqual(chain.decide(live(floor=60, strategy=strategy(chain={"default": "sideways"})))[0],
                         "running")


class DronePauseTest(unittest.TestCase):
    def test_guard_6_leaves_the_mode(self):
        self.assertIsNone(drones.pause_mode(live(paused=True))[0])

    def test_the_mode_is_off_everywhere_else(self):
        """Grainbow hunting, the one row that asked for another mode, is gone
        (PR 1 of docs/COMBO_ROWS_PLAN.md): the button is only ever kept off.
        With hunting off today's code answered off on a guessed or unknown
        floor too, so only the owner's pause leaves it alone."""
        mode, _why = drones.pause_mode(live(floor=20))
        self.assertEqual(mode, "off")
        for floor in (1, 20, 30, 55, 90):
            self.assertEqual(drones.pause_mode(live(floor=floor))[0], "off", floor)
        self.assertEqual(drones.pause_mode(live(floor=20, exact=False))[0], "off")
        self.assertEqual(drones.pause_mode(live(floor=None, exact=False))[0], "off")

    def test_guard_5_fixed_toggles(self):
        self.assertEqual(drones.fixed_toggles(live()),
                         ({"cherry": "paused"}, mock.ANY))
        self.assertEqual(drones.fixed_toggles(live(paused=True))[0], {})


class RightToggleTest(unittest.TestCase):
    """Owner 2026-12-12: all drones paused on a read floor below the row;
    running from it; a guessed floor is left alone. 0 is the old rule (always
    running)."""

    def rows(self, below=55):
        return strategy(drones={"pause_below_floor": below})

    def test_guessed_floor_leaves_the_toggle(self):
        self.assertIsNone(drones.right_toggle(live(floor=54, exact=False,
                                                  strategy=self.rows()))[0])

    def test_below_the_floor_pauses_all_drones(self):
        look, why = drones.right_toggle(live(floor=54, strategy=self.rows()))
        self.assertEqual(look, "paused")
        self.assertIn("below 55", why)

    def test_floor_auto_or_delve_runs_below_the_floor(self):
        """Owner 2026-12-20: "When the game switches to auto/delve mode the
        drones should be immediately turned back on"."""
        f = dataclasses.replace(live(floor=54, strategy=self.rows()), auto_floor=True)
        look, why = drones.right_toggle(f)
        self.assertEqual(look, "running")
        self.assertIn("floor Auto on / delve", why)

    def test_the_live_claim_sets_auto_floor(self):
        from config import app_state as state
        from features import floors
        cases = ((("climb", {"activity": "climb"}, False), True),
                 (("delve", {"activity": "delve"}, True), True),
                 (("star_park", {"activity": "star_park"}, True), False),
                 (("target_farm", {"activity": "target_farm"}, True), False))
        for (activity, claim, hold), want in cases:
            with mock.patch.object(state, "floor_claim_published", True, create=True), \
                    mock.patch.object(state, "floor_claim_activity", activity, create=True), \
                    mock.patch.object(state, "floor_claim", claim, create=True), \
                    mock.patch.object(state, "floor_claim_hold", hold, create=True):
                self.assertEqual(floors.claim_auto_floor(), want, activity)
        with mock.patch.object(state, "floor_claim_published", False, create=True):
            self.assertFalse(floors.claim_auto_floor())

    def test_from_the_floor_it_runs(self):
        self.assertEqual(drones.right_toggle(live(floor=55, strategy=self.rows()))[0], "running")
        self.assertEqual(drones.right_toggle(live(floor=65, strategy=self.rows()))[0], "running")

    def test_zero_is_the_old_rule(self):
        self.assertEqual(drones.right_toggle(live(floor=1, strategy=self.rows(below=0)))[0],
                         "running")

    def test_guard_6_paused_leaves_the_toggle(self):
        self.assertIsNone(drones.right_toggle(live(floor=1, paused=True,
                                                  strategy=self.rows()))[0])

    def test_leaving_the_mine_runs_the_drones(self):
        """Owner 2026-12-12: a workflow about to leave the mine screen must
        find the drones running (a Transmuter firing away from the mine only
        wastes charges), even on a pause floor or a guessed floor."""
        look, why = drones.right_toggle(live(floor=20, away=True, strategy=self.rows()))
        self.assertEqual(look, "running")
        self.assertIn("leaving the mine", why)
        self.assertEqual(drones.right_toggle(live(floor=20, exact=False, away=True,
                                                  strategy=self.rows()))[0], "running")

    def test_paused_wins_over_leaving_the_mine(self):
        """Guard 6 stays first: the owner's pause taps nothing, so the away
        row must not queue a tap either."""
        self.assertIsNone(drones.right_toggle(live(floor=20, paused=True, away=True,
                                                  strategy=self.rows()))[0])

    def test_the_transmuter_on_auto_runs_above_the_pause(self):
        """Owner 2026-12-12: the Transmuter does no damage, so with it on
        auto-fire paused drones would clear nothing; it runs even below the
        pause floor and on a guessed floor."""
        look, why = drones.right_toggle(live(floor=20, applied="transmuter",
                                             strategy=self.rows()))
        self.assertEqual(look, "running")
        self.assertIn("Transmuter", why)
        self.assertEqual(drones.right_toggle(live(floor=20, exact=False, applied="transmuter",
                                                  strategy=self.rows()))[0], "running")
        # Another bomb below the pause floor still pauses the drones.
        self.assertEqual(drones.right_toggle(live(floor=20, applied="plenty",
                                                  strategy=self.rows()))[0], "paused")

    def test_a_bad_row_reads_as_off(self):
        rows = strategy(drones={"pause_below_floor": "deep"})
        self.assertEqual(drones.right_toggle(live(floor=1, strategy=rows))[0], "running")


class SuitRowsTest(unittest.TestCase):
    """The drone table decides no suits; the strategy keeps the one switch
    that stops every suit change."""

    def test_the_drone_table_has_no_suit_decision(self):
        self.assertFalse(hasattr(drones, "suit"))
        self.assertEqual({name for name in ("pause_mode", "fixed_toggles", "right_toggle")
                          if callable(getattr(drones, name, None))},
                         {"pause_mode", "fixed_toggles", "right_toggle"})

    def test_veins_last_floor_from_the_export_else_the_setting(self):
        from features import beliefs, game_data
        from game import zones
        for count, last in ((7, 48), (9, 60), (10, 66), (11, 72), (12.0, 78), (13, 84), (99, 102),
                            (0, None), (None, None)):
            self.assertEqual(zones.veins_last_floor(count), last, count)
        with mock.patch.object(game_data, "export_value", return_value=12.0):
            self.assertEqual(beliefs.veins_last_floor(66), 78)
        with mock.patch.object(game_data, "export_value", return_value=None):
            self.assertEqual(beliefs.veins_last_floor(66), 66)
            self.assertIsNone(beliefs.veins_last_floor(None))

    def test_switching_off_reaches_the_record(self):
        from features.policy import strategy as strategy_store
        off = strategy_store._record({"active": "deep",
                                      "overrides": {"deep": {"drones.switching": False}}})
        self.assertIs(off.drones.switching, False)
        on = strategy_store._record({"active": "deep", "overrides": {}})
        self.assertIs(on.drones.switching, True)
        self.assertEqual(strategies.check_field("drones.switching", False), False)
        self.assertEqual(set(on.as_dict()["drones"]), {"switching", "pause_below_floor"})


class MineHoldDecisionTest(unittest.TestCase):
    def test_setting_off_and_guard_6_never_hold(self):
        f = live()
        f.cfg["mine_holds"] = False
        self.assertFalse(mine_holds.allowed(f))
        self.assertFalse(mine_holds.allowed(live(paused=True)))

    def test_a_guessed_or_unknown_floor_never_holds(self):
        self.assertFalse(mine_holds.allowed(live(floor=70, exact=False)))
        self.assertFalse(mine_holds.allowed(live(floor=None, exact=False)))

    def test_below_the_min_floor_never_holds(self):
        self.assertFalse(mine_holds.allowed(live(floor=59)))
        self.assertTrue(mine_holds.allowed(live(floor=60)))
        self.assertTrue(mine_holds.allowed(live(floor=55, cfg={"mine_holds_min_floor": 55})))
        self.assertFalse(mine_holds.allowed(live(floor=54, cfg={"mine_holds_min_floor": 55})))

    def test_the_min_floor_is_the_whole_floor_rule(self):
        """No other floor stands in for it: a 0, a missing or an unreadable
        value reads as floor 1, whatever else the configuration carries."""
        for cfg in ({"mine_holds_min_floor": 0}, {"mine_holds_min_floor": None},
                    {"mine_holds_min_floor": "deep"},
                    {"mine_holds_min_floor": 0, "destruct_floor": 90, "destruct_min": 50}):
            with self.subTest(cfg=cfg):
                self.assertTrue(mine_holds.allowed(live(floor=1, cfg=cfg)))
        f = live(floor=1)
        del f.cfg["mine_holds_min_floor"]
        self.assertTrue(mine_holds.allowed(f))

    def test_a_deep_floor_holds(self):
        self.assertTrue(mine_holds.allowed(live(floor=70)))

    def test_the_removed_grainbow_range_blocks_nothing(self):
        """The Grainbow range exemption is gone with the feature (PR 1 of
        docs/COMBO_ROWS_PLAN.md); min_floor alone decides."""
        rows = {"mine_holds_min_floor": 20}
        self.assertTrue(mine_holds.allowed(live(floor=20, cfg=rows)))


class SuitActuatorTest(unittest.TestCase):
    """`drone_suits.settle` with the visit itself replaced: when it visits,
    waits and backs off."""

    def setUp(self):
        drone_suits.reset()
        self.addCleanup(drone_suits.reset)

    def call(self, want, now=1000.0, ok=True, blocked=""):
        log = []
        with mock.patch.object(drone_suits, "_apply_pair", return_value=(ok, "" if ok else "no")) as apply:
            rec = drone_suits.settle(None, None, None, log.append, want, now=now,
                                     blocked=blocked)
        return rec, apply, log

    def test_a_new_pair_is_applied_at_once(self):
        """Owner 2026-12-16: the swap is triggered and enacted immediately."""
        rec, apply, _ = self.call(("chain", "midas"), now=1000)
        self.assertEqual(rec["status"], "switched")
        apply.assert_called_once()

    def test_the_pair_in_place_is_not_applied_again(self):
        self.call(("chain", "midas"), now=1000)
        rec, apply, _ = self.call(("chain", "midas"), now=1100)
        self.assertEqual(rec["status"], "in place")
        apply.assert_not_called()

    def test_a_second_change_right_after_a_swap_is_applied_at_once(self):
        self.call(("chain", "midas"), now=1000)
        rec, apply, _ = self.call(("elixir", "starburst"), now=1001)
        self.assertEqual(rec["status"], "switched")
        apply.assert_called_once()

    def test_a_failure_starts_the_retry_wait_and_backs_off(self):
        rec, apply, _ = self.call(("chain", "midas"), now=1075, ok=False)
        self.assertEqual((rec["status"], rec["fails"]), ("failed", 1))
        rec, apply, _ = self.call(("chain", "midas"), now=1080)
        self.assertEqual(rec["status"], "wait")
        apply.assert_not_called()
        self.call(("chain", "midas"), now=1195, ok=False)
        self.call(("chain", "midas"), now=1315, ok=False)
        self.assertEqual(drone_suits.status()["fails"], 3)
        # 120 s, 120 s, then doubling: 240 s on the third failure, capped at 30 min.
        self.assertEqual(drone_suits.status()["next_ts"] - 1315, 240.0)
        self.call(("chain", "midas"), now=1555, ok=False)
        self.call(("chain", "midas"), now=2035, ok=False)
        self.call(("chain", "midas"), now=2995, ok=False)
        self.assertEqual(drone_suits.status()["next_ts"] - 2995, drone_suits.BACKOFF_MAX_S)

    def test_blocked_swaps_once_unblocked(self):
        rec, apply, _ = self.call(("chain", "midas"), now=1075, blocked="paused")
        self.assertEqual(rec["status"], "blocked (paused)")
        apply.assert_not_called()
        rec, apply, _ = self.call(("chain", "midas"), now=1076)
        self.assertEqual(rec["status"], "switched")

    def test_leave_opens_no_menu(self):
        rec, apply, _ = self.call(None, now=1060)
        self.assertEqual(rec["status"], "leave")
        apply.assert_not_called()


if __name__ == "__main__":
    unittest.main()
