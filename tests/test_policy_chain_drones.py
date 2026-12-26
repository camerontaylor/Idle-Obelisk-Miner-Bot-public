"""Phase 4c/4d policy tables: the Chain bomb, the drone pause mode and suit
protocol, the fixed toggles, the mine-hold decision field and the suit
protocol actuator (docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md "Phase 4c"/"Phase
4d"; docs/DRONE_SUIT_PROTOCOL.md; design 7.3-7.5, owner decisions f and j).

One test per row and per guard, plus the actuator's hold, interval and
back-off. The tables are pure: each test builds facts from the beliefs-like
record `facts.live` takes and the strategy record's rows.
"""
import dataclasses
import unittest
from unittest import mock

import config.settings as s
from config import strategies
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

    def test_the_inverted_hold_pauses_the_chain(self):
        """PR #11: while the inverted hold presses (hold_mode "inverted") the
        Chain is paused, beating the strategy rows (the challenge's
        always_running too); a crit floor and Grainbow hunting still run it,
        and a guess or the paused bot leave it."""
        def ch(**k):
            return chain.decide(live(**k))[0]
        self.assertEqual(ch(floor=2, hold_mode="inverted"), "paused")
        self.assertEqual(ch(floor=2, hold_mode="inverted",
                            strategy=strategy(chain={"always_running": True})), "paused")
        self.assertEqual(ch(floor=50, hold_mode="inverted", crit=True), "running")
        self.assertEqual(ch(floor=2, hold_mode="inverted", hunting=True), "running")
        self.assertIsNone(ch(floor=2, exact=False, hold_mode="inverted"))
        self.assertIsNone(ch(floor=2, hold_mode="inverted", paused=True))
        for mode in ("off", "pulse"):
            self.assertEqual(ch(floor=2, hold_mode=mode), "running", mode)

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

    def test_the_inverted_hold_lifts_the_transmuter_row_only(self):
        """PR #11 (docs/INVERTED_HOLD.md 6): while the inverted hold presses
        (hold_mode "inverted", floors.hold_fact) the hand bomb clears, so the
        Transmuter row no longer forces the drones on; the floor rows decide
        as everywhere: paused below pause_below_floor, running from it, and
        running with the setting 0 or Grainbow on. Other hold kinds keep the
        Transmuter row."""
        rows = self.rows()                         # pause below 55
        def right(**k):
            return drones.right_toggle(live(applied="transmuter", **k))[0]
        self.assertEqual(right(floor=2, hold_mode="inverted", strategy=rows), "paused")
        self.assertEqual(right(floor=65, hold_mode="inverted", strategy=rows), "running")
        self.assertEqual(right(floor=2, hold_mode="inverted", strategy=self.rows(below=0)), "running")
        self.assertEqual(right(floor=2, hold_mode="inverted", strategy=self.rows(rainbow=True)), "running")
        self.assertEqual(right(floor=2, hold_mode="inverted", away=True, strategy=rows), "running")
        self.assertIsNone(right(floor=2, exact=False, hold_mode="inverted", strategy=rows))
        for mode in ("off", "pulse"):
            self.assertEqual(right(floor=2, hold_mode=mode, strategy=rows), "running", mode)

    def test_a_bad_row_reads_as_off(self):
        rows = strategy(drones={"pause_below_floor": "deep"})
        self.assertEqual(drones.right_toggle(live(floor=1, strategy=rows))[0], "running")


class SuitTableTest(unittest.TestCase):
    def test_golden_clear_wears_the_plenty_pair_urgently(self):
        want, urgent, why = drones.suit(live(golden_clear=True))
        self.assertEqual(want, ("chain", "midas", "elixir"))
        self.assertTrue(urgent)
        self.assertIn("golden clear", why)

    def test_golden_clear_row_off_falls_through_to_plenty(self):
        rows = strategy(drones={"chain_clear": "off"})
        want, urgent, _why = drones.suit(live(golden_clear=True, plenty_firing=True, strategy=rows))
        self.assertEqual((want, urgent), (("chain", "midas", "elixir"), False))

    def test_plenty_in_use_wears_the_chain_bomber_and_midas(self):
        want, urgent, why = drones.suit(live(applied="plenty"))
        self.assertEqual((want, urgent), (("chain", "midas", "elixir"), False))
        self.assertIn("plenty_in_use", why)

    def test_veinmorph_in_use_wears_elixir_and_void(self):
        """Owner 2026-12-16: Midas only with Plenty; owner 2026-12-20:
        Starburst only on a star park, so the Veinmorpher off a park wears
        Elixir + Void like every bomb that is not Plenty."""
        want, urgent, why = drones.suit(live(applied="veinmorph"))
        self.assertEqual((want, urgent), (("elixir", "void", "veinseeker"), False))
        self.assertIn("always", why)

    def test_other_bombs_wear_elixir_and_void(self):
        for applied in ("exp", "transmuter", "mega", "infinity", "off"):
            self.assertEqual(drones.suit(live(applied=applied))[:2], (("elixir", "void", "veinseeker"), False),
                             applied)
        self.assertEqual(drones.suit(live(applied=None))[:2], (None, False))   # unknown slot: leave
        unsure = dataclasses.replace(live(applied="exp"), applied_exact=False)
        self.assertEqual(drones.suit(unsure)[:2], (None, False))              # remembered, unsure: leave

    def test_starburst_only_on_a_star_park(self):
        """Owner 2026-12-20: "Starburst should never be used when not on a
        star parked": star_park / star_follow on the star floor wears Elixir +
        Starburst (Plenty keeps its pair), any other activity does not."""
        for protocol in ("stars_gold", "stars_bars"):
            rows = strategy(drones={"protocol": protocol})
            for activity in ("star_park", "star_follow"):
                f = dataclasses.replace(live(applied="veinmorph", strategy=rows),
                                        activity=activity, parked=True)
                want, _urgent, why = drones.suit(f)
                self.assertEqual(want, ("elixir", "starburst", "void"), (protocol, activity))
                self.assertIn("star_parked", why)
                # not yet on the star floor: no Starburst
                off_floor = dataclasses.replace(f, parked=False)
                self.assertEqual(drones.suit(off_floor)[0], ("elixir", "void", "veinseeker"), (protocol, activity))
            for activity in ("climb", "target_farm", "vein_spend", "delve"):
                f = dataclasses.replace(live(applied="exp", strategy=rows), activity=activity, parked=True)
                self.assertNotIn("starburst", drones.suit(f)[0], (protocol, activity))

    def test_vein_farm_wears_veinseeker_and_void(self):
        """Owner 2026-12-19: locked on a floor to harvest veins -> Veinseeker +
        Void, over every bomb row, in both swapping protocols."""
        for protocol in ("stars_gold", "stars_bars"):
            rows = strategy(drones={"protocol": protocol})
            for applied in ("veinmorph", "plenty", "transmuter", None):
                f = dataclasses.replace(live(applied=applied, strategy=rows), target_veins=True)
                want, urgent, why = drones.suit(f)
                self.assertEqual((want, urgent), (("veinseeker", "void", "elixir"), False), (protocol, applied))
                self.assertIn("vein_farm", why)
            # not farming veins: the bomb rows decide as before
            self.assertNotEqual(drones.suit(live(applied="veinmorph", strategy=rows))[0], ("veinseeker", "void", "elixir"))
        # a guessed floor or the owner's pause still leave the suits alone
        guessed = dataclasses.replace(live(exact=False, applied="veinmorph"), target_veins=True)
        self.assertIsNone(drones.suit(guessed)[0])
        paused = dataclasses.replace(live(paused=True, applied="veinmorph"), target_veins=True)
        self.assertIsNone(drones.suit(paused)[0])

    def test_frogger_replaces_veinseeker_below_the_minable_veins(self):
        """Owner 2026-12-22. Unknown depth or floor keeps the Veinseeker."""
        vein, frog = ("elixir", "void", "veinseeker"), ("elixir", "void", "frogger")
        for protocol in ("stars_gold", "stars_bars"):
            rows = strategy(drones={"protocol": protocol})
            for floor, last, want in ((78, 78, vein), (79, 78, frog), (89, 78, frog), (89, None, vein),
                                      (47, 78, vein), (None, 78, vein)):
                f = live(floor=floor, exact=floor is not None, applied="exp", strategy=rows,
                         cfg={"veins_last_floor": last})
                self.assertEqual(drones.suit(f)[0], want, (protocol, floor, last))
            deep = live(floor=89, applied="exp", strategy=rows, cfg={"veins_last_floor": 78})
            self.assertIn("frogger", drones.suit(deep)[2])
            plenty = live(floor=89, applied="plenty", strategy=rows, cfg={"veins_last_floor": 78})
            self.assertNotIn("frogger", drones.suit(plenty)[0])
            # a vein farm in a zone the export does not know yet keeps it
            farm = dataclasses.replace(deep, target_veins=True)
            self.assertEqual(drones.suit(farm)[0], ("veinseeker", "void", "elixir"))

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

    def test_protocol_off_has_no_rows(self):
        rows = strategy(drones={"protocol": "off"})
        self.assertEqual(drones.suit(live(applied="plenty", strategy=rows))[:2], (None, False))
        self.assertEqual(drones.suit(live(golden_clear=True, strategy=rows))[:2], (None, False))
        self.assertIn("no suit changes", drones.suit(live(strategy=rows))[2])

    def test_switching_off_leaves_every_suit(self):
        """Owner 2026-12-13: the Suit switching toggle off means no suit
        changes at all, golden clears included; the protocol is kept."""
        rows = strategy(drones={"switching": False})
        for f in (live(applied="plenty", strategy=rows), live(applied="veinmorph", strategy=rows),
                  live(golden_clear=True, strategy=rows)):
            want, urgent, why = drones.suit(f)
            self.assertEqual((want, urgent), (None, False))
            self.assertIn("suit switching off", why)

    def test_switching_off_reaches_the_record(self):
        from features.policy import strategy as strategy_store
        off = strategy_store._record({"active": "deep",
                                      "overrides": {"deep": {"drones.switching": False}}})
        self.assertIs(off.drones.switching, False)
        self.assertEqual(off.drones.protocol, "stars_gold")
        on = strategy_store._record({"active": "deep", "overrides": {}})
        self.assertIs(on.drones.switching, True)
        self.assertEqual(strategies.check_field("drones.switching", False), False)

    def test_transmuter_and_always_rows(self):
        custom = {"label": "custom",
                  "rows": (("transmuter_in_use", ("elixir", "frogger")),
                           ("always", ("bombbear", "chain")))}
        with mock.patch.dict(strategies.SUIT_PROTOCOLS, {"custom": custom}):
            rows = strategy(drones={"protocol": "custom"})
            self.assertEqual(drones.suit(live(applied="transmuter", strategy=rows))[0],
                             ("elixir", "frogger"))
            self.assertEqual(drones.suit(live(applied="exp", strategy=rows))[0],
                             ("bombbear", "chain"))
            self.assertEqual(drones.suit(live(applied="transmuter", paused=True, strategy=rows))[:2],
                             (None, False))

    def test_an_unknown_protocol_has_no_rows(self):
        rows = strategy(drones={"protocol": "nope"})
        self.assertEqual(drones.suit(live(applied="plenty", strategy=rows))[:2], (None, False))
        self.assertIn("no suit changes", drones.suit(live(strategy=rows))[2])

    def test_guard_1_guessed_floor_only_keeps(self):
        self.assertEqual(drones.suit(live(floor=30, exact=False, applied="plenty"))[:2], (None, False))
        self.assertIn("guessed floor", drones.suit(live(floor=30, exact=False))[2])
        # An unknown floor is not a guess (the workflow step knows the bomb).
        self.assertEqual(drones.suit(live(floor=None, exact=False, applied="plenty"))[0],
                         ("chain", "midas", "elixir"))

    def test_the_rainbow_activity_owns_the_suits_between_clears(self):
        self.assertEqual(drones.suit(live(applied="plenty", hunting=True))[:2], (None, False))
        self.assertIn("Grainbow run", drones.suit(live(applied="plenty", hunting=True))[2])
        self.assertEqual(drones.suit(live(applied="plenty", hunting=True, golden_clear=True))[0],
                         ("chain", "midas", "elixir"))

    def test_guard_6_paused(self):
        self.assertEqual(drones.suit(live(paused=True))[:2], (None, False))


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


class ProtocolActuatorTest(unittest.TestCase):
    def setUp(self):
        drone_suits.reset_protocol()
        self.addCleanup(drone_suits.reset_protocol)
        p = mock.patch.object(s, "SUIT_PROTOCOL_ACTUATE", True, create=True)
        p.start()
        self.addCleanup(p.stop)

    def call(self, want, now=1000.0, urgent=False, ok=True, blocked=""):
        log = []
        with mock.patch.object(drone_suits, "_apply_pair", return_value=(ok, "" if ok else "no")) as apply:
            rec = drone_suits.settle(None, None, None, log.append, want, now=now,
                                     urgent=urgent, blocked=blocked)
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

    def test_urgent_ignores_the_failure_wait(self):
        self.call(("chain", "midas"), now=1000, ok=False)
        rec, apply, _ = self.call(("chain", "midas"), now=1001, urgent=True)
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

    def test_off_means_shadow(self):
        with mock.patch.object(s, "SUIT_PROTOCOL_ACTUATE", False, create=True):
            rec, apply, log = self.call(("chain", "midas"), now=1075)
        self.assertEqual(rec["status"], "shadow")
        apply.assert_not_called()
        self.assertTrue(any("SUIT_PROTOCOL_ACTUATE off" in m for m in log), log)
