"""Phase 4c policy tables: the Chain bomb, the drone pause mode and suits,
the fixed toggles, the mine-hold decision field and the suit actuator
(docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md "Phase 4c"; design 7.3-7.5, owner
decisions f and j).

One test per row and per guard, plus the actuator's minimum interval. The
tables are pure: each test builds facts from the beliefs-like record
`facts.live` takes and the strategy record's rows.
"""
import unittest
from unittest import mock

import config.settings as s
from features import drone_suits
from features.policy import chain, drones, facts, mine_holds


def live(floor=30, exact=True, applied=None, hunting=False, crit=None, paused=False,
         golden_clear=False, plenty_firing=None, strategy=None, cfg=None, away=False,
         hold_mode="off"):
    config = {"grainbow_pause_mode": "grainbow", "farm_pulse": False,
              "destruct_floor": 60, "grainbow_max_floor": 30,
              "mine_holds": True, "mine_holds_min_floor": 0}
    config.update(cfg or {})
    return facts.live(floor=floor, exact=exact, applied=applied, hunting=hunting,
                      crit=crit, paused=paused, golden_clear=golden_clear,
                      plenty_firing=plenty_firing, strategy=strategy or {},
                      cfg=config, away=away, hold_mode=hold_mode)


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

    def test_grainbow_hunting_runs_chain(self):
        state, why = chain.decide(live(floor=20, hunting=True,
                                       strategy=strategy(chain={"default": "paused"})))
        self.assertEqual(state, "running")
        self.assertIn("Grainbow hunting", why)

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
    def test_guard_6_and_guess_leave_the_mode(self):
        self.assertIsNone(drones.pause_mode(live(hunting=True, paused=True))[0])
        self.assertIsNone(drones.pause_mode(live(hunting=None))[0])

    def test_hunting_shows_the_strategys_mode(self):
        mode, why = drones.pause_mode(live(hunting=True))
        self.assertEqual(mode, "grainbow")
        self.assertIn("hunting", why)

    def test_not_hunting_switches_off(self):
        self.assertEqual(drones.pause_mode(live(hunting=False))[0], "off")

    def test_guard_5_fixed_toggles(self):
        self.assertEqual(drones.fixed_toggles(live()),
                         ({"cherry": "paused"}, mock.ANY))
        self.assertEqual(drones.fixed_toggles(live(paused=True))[0], {})


class RightToggleTest(unittest.TestCase):
    """Owner 2026-12-12: all drones paused on a read floor below the row while
    Grainbow is off; running from it or with Grainbow on; a guessed floor is
    left alone. 0 is the old rule (always running)."""

    def rows(self, below=55, rainbow=False):
        activities = ["rainbow"] if rainbow else []
        return strategy(drones={"pause_below_floor": below}, activities=activities)

    def test_guessed_floor_leaves_the_toggle(self):
        self.assertIsNone(drones.right_toggle(live(floor=54, exact=False,
                                                  strategy=self.rows()))[0])

    def test_below_the_floor_pauses_all_drones(self):
        look, why = drones.right_toggle(live(floor=54, strategy=self.rows()))
        self.assertEqual(look, "paused")
        self.assertIn("below 55", why)

    def test_from_the_floor_it_runs(self):
        self.assertEqual(drones.right_toggle(live(floor=55, strategy=self.rows()))[0], "running")
        self.assertEqual(drones.right_toggle(live(floor=65, strategy=self.rows()))[0], "running")

    def test_grainbow_on_runs_above_the_pause(self):
        look, why = drones.right_toggle(live(floor=20, strategy=self.rows(rainbow=True)))
        self.assertEqual(look, "running")
        self.assertIn("Grainbow on", why)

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

    def test_the_inverted_hold_would_keep_the_drones_paused(self):
        """The planned inverted hold (docs/INVERTED_HOLD.md section 6, not
        built) has hand-fired Plenty clearing, so its row pauses the drones
        above the Transmuter row. With today's "off" or "long" it never
        fires."""
        rows = self.rows()
        self.assertEqual(drones.right_toggle(live(floor=2, applied="transmuter", hold_mode="inverted",
                                                  strategy=rows))[0], "paused")
        self.assertEqual(drones.right_toggle(live(floor=2, applied="transmuter", hold_mode="off",
                                                  strategy=rows))[0], "running")
        self.assertEqual(drones.right_toggle(live(floor=2, applied="transmuter", hold_mode="long",
                                                  strategy=rows))[0], "running")

    def test_a_bad_row_reads_as_off(self):
        rows = strategy(drones={"pause_below_floor": "deep"})
        self.assertEqual(drones.right_toggle(live(floor=1, strategy=rows))[0], "running")


class SuitTableTest(unittest.TestCase):
    def test_golden_clear_equips_chain_bomber_first(self):
        suit, replace, why = drones.suit(live(golden_clear=True))
        self.assertEqual((suit, replace), ("chain", "veinseeker"))
        self.assertIn("golden clear", why)

    def test_golden_clear_row_off_falls_through_to_plenty(self):
        rows = strategy(drones={"chain_clear": "off"})
        self.assertEqual(drones.suit(live(golden_clear=True, plenty_firing=True, strategy=rows))[0],
                         "midas")

    def test_plenty_in_use_equips_midas(self):
        suit, replace, why = drones.suit(live(plenty_firing=True))
        self.assertEqual((suit, replace), ("midas", "veinseeker"))
        self.assertIn("Plenty", why)

    def test_otherwise_equips_the_configured_suit(self):
        self.assertEqual(drones.suit(live())[:2], ("veinseeker", "midas"))
        rows = strategy(drones={"suit": "frogger", "plenty_suit": "bombbear"})
        self.assertEqual(drones.suit(live(strategy=rows))[:2], ("frogger", "bombbear"))

    def test_suit_off_disables_the_normal_rows(self):
        rows = strategy(drones={"suit": "off", "chain_clear": "off"})
        self.assertEqual(drones.suit(live(plenty_firing=True, strategy=rows))[0], None)

    def test_suit_off_disables_the_golden_clear_row_too(self):
        """The card says off means no normal suit changes and the golden-clear
        row is off too (review follow-up 1, M3)."""
        rows = strategy(drones={"suit": "off"})
        self.assertEqual(drones.suit(live(golden_clear=True, strategy=rows))[0], None)

    def test_guard_6_paused(self):
        self.assertEqual(drones.suit(live(paused=True))[0], None)


class MineHoldDecisionTest(unittest.TestCase):
    def test_setting_off_and_guard_6_never_hold(self):
        f = live()
        f.cfg["mine_holds"] = False
        self.assertFalse(mine_holds.allowed(f))
        self.assertFalse(mine_holds.allowed(live(paused=True)))

    def test_a_guessed_or_unknown_floor_never_holds(self):
        self.assertFalse(mine_holds.allowed(live(floor=70, exact=False)))
        self.assertFalse(mine_holds.allowed(live(floor=None, exact=False)))

    def test_below_the_destruct_floor_never_holds(self):
        self.assertFalse(mine_holds.allowed(live(floor=54)))
        self.assertTrue(mine_holds.allowed(live(floor=60)))

    def test_min_floor_replaces_the_destruct_floor(self):
        self.assertTrue(mine_holds.allowed(live(floor=55, cfg={"mine_holds_min_floor": 55})))
        self.assertFalse(mine_holds.allowed(live(floor=54, cfg={"mine_holds_min_floor": 55})))

    def test_the_grainbow_range_blocks_only_while_hunting(self):
        rows = {"mine_holds_min_floor": 20}
        self.assertFalse(mine_holds.allowed(live(floor=20, hunting=True, cfg=rows)))
        self.assertTrue(mine_holds.allowed(live(floor=20, hunting=False, cfg=rows)))

    def test_a_deep_floor_holds(self):
        self.assertTrue(mine_holds.allowed(live(floor=70)))


class SuitActuatorTest(unittest.TestCase):
    def setUp(self):
        drone_suits.reset_actuator()
        self.addCleanup(drone_suits.reset_actuator)
        p = mock.patch.object(s, "SUIT_SWAP_MIN_INTERVAL_S", 120.0, create=True)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(s, "SUIT_ACTUATE", True, create=True)
        p.start()
        self.addCleanup(p.stop)

    def call(self, on, off=None, urgent=False, now=1000.0):
        log = []
        with mock.patch.object(drone_suits, "swap", return_value=True) as swap:
            ok = drone_suits.ensure(None, None, None, log.append, on, off=off, urgent=urgent, now=now)
        return ok, swap, log

    def test_a_kept_answer_does_not_navigate_again(self):
        self.assertTrue(self.call("midas", off="veinseeker", now=1000)[0])
        self.assertEqual(drone_suits.current_suit(), "midas")
        ok, swap, _ = self.call("midas", off="veinseeker", now=1001)
        self.assertTrue(ok)
        swap.assert_not_called()

    def test_the_interval_holds_a_second_change(self):
        self.call("midas", off="veinseeker", now=1000)
        ok, swap, log = self.call("veinseeker", off="midas", now=1060)
        self.assertFalse(ok)
        swap.assert_not_called()
        self.assertIn("minimum 120s", log[0])

    def test_after_the_interval_the_change_goes_out(self):
        self.call("midas", off="veinseeker", now=1000)
        ok, swap, _ = self.call("veinseeker", off="midas", now=1130)
        self.assertTrue(ok)
        swap.assert_called_once()
        self.assertEqual(swap.call_args.args[-2:], ("veinseeker", "midas"))
        self.assertEqual(drone_suits.current_suit(), "veinseeker")

    def test_urgent_ignores_the_interval(self):
        self.call("midas", off="veinseeker", now=1000)
        ok, swap, _ = self.call("chain", off="midas", urgent=True, now=1001)
        self.assertTrue(ok)
        swap.assert_called_once()
        self.assertEqual(drone_suits.current_suit(), "chain")

    def test_unequip_leaves_the_slot_free(self):
        self.call("chain", off="veinseeker", now=1000)
        with mock.patch.object(drone_suits, "swap", return_value=True) as swap:
            self.assertTrue(drone_suits.unequip(None, None, None, lambda _m: None, "chain", now=1200))
        swap.assert_called_once()
        self.assertEqual(swap.call_args.args[-2:], (None, "chain"))
        self.assertIsNone(drone_suits.current_suit())

    def test_zero_interval_means_no_limit(self):
        with mock.patch.object(s, "SUIT_SWAP_MIN_INTERVAL_S", 0.0, create=True):
            self.call("midas", off="veinseeker", now=1000)
            ok, swap, _ = self.call("veinseeker", off="midas", now=1001)
        self.assertTrue(ok)
        swap.assert_called_once()

    def test_a_failed_swap_forgets_the_suit_and_starts_the_interval(self):
        """Review follow-up 1, F7: a failed attempt may have changed the page,
        so `_current` must not keep claiming the target is equipped. Owner
        2026-12-12 (Elixir finding): it also starts the minimum interval - a
        failed swap (the game's "Capped!") must not reopen the Drones menu on
        every floor check."""
        with mock.patch.object(drone_suits, "swap", return_value=False):
            self.assertFalse(drone_suits.ensure(None, None, None, lambda _m: None,
                                                "midas", off="veinseeker", now=1000))
        self.assertIsNone(drone_suits.current_suit())
        ok, swap, _ = self.call("midas", off="veinseeker", now=1001)
        self.assertFalse(ok)
        swap.assert_not_called()                 # inside the interval after the failure
        ok, swap, _ = self.call("midas", off="veinseeker", now=1120)
        self.assertTrue(ok)
        swap.assert_called_once()

    def test_a_failed_unequip_starts_the_interval(self):
        """The restore-off path is a swap attempt too: its failure must hold the
        next floor check's ensure() (no Drones menu on every check)."""
        with mock.patch.object(drone_suits, "swap", return_value=False):
            self.assertFalse(drone_suits.unequip(None, None, None, lambda _m: None, "chain", now=1000))
        ok, swap, _ = self.call("midas", off="veinseeker", now=1001)
        self.assertFalse(ok)
        swap.assert_not_called()


if __name__ == "__main__":
    unittest.main()
