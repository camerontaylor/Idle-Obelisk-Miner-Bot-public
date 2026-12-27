"""The nine activities and their claim memory (phase 4a, design section 6).

Pure unit tests: no settings store, no ADB, no game. `tests/test_policy_facts.py`
covers the facts; this file pins each activity, the owner's priorities and the
one mutable piece (the claim memory in config.app_state).
"""
import unittest
from unittest import mock

import config.app_state as state
from config import strategies
from features.beliefs import Belief
from features.policy import activities
from features.policy import strategy as ps

NOW = 1000.0
CFG = {"excess": 1050, "excess_range": 100, "destruct_floor": 60, "destruct_min": 50,
       "star_max_floor": 60, "star_prefer": None, "star_zone": None,
       "resource_bombs": True, "resource_min": None, "grainbow_max_floor": 30,
       "chain_floor": 60, "mine_holds": False, "mine_holds_bomb_min": 300,
       "transmute_hold": "off", "transmute_hold_force": "off", "exp_buff_autofire": True,
       "deepest_floor": 40, "star_exp_min_floor": 25, "veinmorph_min_floor": 0,
       "tiers": None, "climb_floor": 48, "deep_hold_floor": 0, "delve_hold_s": 45.0,
       "vein_excess": False, "vein_yield": False}


def deep(activities_set=None, floor_mode="delve_stars", prestige="never"):
    return ps.Strategy(name="deep",
                       prestige=ps.Prestige(rule=prestige),
                       floor_mode=floor_mode,
                       activities=frozenset(activities_set if activities_set is not None else
                                            {"target_farm", "delve", "star_park",
                                             "star_follow", "vein_spend"}),
                       bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER))


def belief(value, exact=True):
    return Belief(value, "test", NOW, exact)


def make(floor=30, exact=True, applied="plenty", strategy=None, cfg=None,
         star_floors=(), **kw):
    b = {
        "floor": belief(floor, exact), "floor_guess": belief(floor if exact else None),
        "applied": belief(applied), "automation_paused": belief(False),
        "smart_craft_trip": belief(False), "star_floor_active": belief(False),
        "parked_floor": belief(None), "parked_final": belief(False),
        "target_hold": belief(""), "target_floor": belief(None),
        "target_veins": belief(""), "target_ore": belief(False),
        "target_armed": belief(""), "saving": belief(""),
        "delve_live": belief(False), "grainbow_release_until": belief(0.0),
        "floor_hold_until": belief(0.0), "exp_buff": belief(False),
        "star_buff": belief(False), "prestige_running": belief(False),
        "max_floor": belief(kw.pop("max_floor", 40)), "world1_done": belief(True),
        "drone_mode": belief(None), "rainbow_lasting_s": belief(0.0),
        "star_floors": belief(tuple(star_floors)),
        "cfg": belief({**CFG, **(cfg or {})}),
        "strategy": belief((strategy or deep()).as_dict()),
    }
    for name in ("exp", "plenty", "transmuter", "mega", "infinity", "veinmorph"):
        b[f"bombs.{name}"] = belief(kw.pop(name, 0))
    for key, value in kw.items():
        b[key] = belief(value)
    return b


def claim(beliefs, now=NOW, memory=None, strategy=None):
    strategy = strategy or beliefs["strategy"].value
    params = activities.params_from(strategy, beliefs, now=now, memory=memory)
    return activities.decide(beliefs, params)


def called(name, beliefs, now=NOW, memory=None):
    strategy = beliefs["strategy"].value
    params = activities.params_from(strategy, beliefs, now=now, memory=memory)
    return getattr(activities, name)(beliefs, params)


class PrestigeActivityTest(unittest.TestCase):
    def test_the_prestige_sequence_claims_only_while_its_workflow_runs(self):
        b = make()
        self.assertIsNone(called("prestige", b))
        b["prestige_running"] = belief(True)
        c = called("prestige", b)
        self.assertEqual((c.activity, c.floor), ("prestige", activities.HOLD))
        self.assertEqual(claim(b).activity, "prestige")


class RainbowActivityTest(unittest.TestCase):
    def test_a_paused_rainbow_floor_holds_with_the_grainbow_deadline(self):
        b = make(strategy=deep({"rainbow"}))
        b["drone_mode"] = belief("grainbow")
        b["rainbow_lasting_s"] = belief(30.0)
        c = called("rainbow", b)
        self.assertEqual((c.activity, c.floor), ("rainbow", activities.HOLD))
        self.assertEqual(c.expires, NOW - 30.0 + activities.GRAINBOW_HOLD_S)

    def test_no_rainbow_claim_without_the_pause_mode(self):
        b = make()
        b["rainbow_lasting_s"] = belief(30.0)
        self.assertIsNone(called("rainbow", b))

    def test_target_farm_outranks_rainbow(self):
        # Review follow-up 1 (B1): the proposal and arbiter.priority() keep
        # target above Grainbow; only the star buff moved above target.
        b = make(strategy=deep({"target_farm", "rainbow"}))
        b["target_hold"] = belief("Jungle")
        b["target_floor"] = belief(18)
        b["drone_mode"] = belief("grainbow")
        b["rainbow_lasting_s"] = belief(30.0)
        self.assertEqual(claim(b).activity, "target_farm")


class StarParkOutranksTargetTest(unittest.TestCase):
    """Owner 2026-12-12 (live 09:17): a star buff outranks target farming in
    every floor mode; the target yields its farm floor and keeps its prestige
    hold (targets.yield_floor)."""

    def test_the_buff_claims_before_the_target(self):
        b = make(floor=18, star_floors=(20, 24, 30))
        b["star_buff"] = belief(True)
        b["target_hold"] = belief("Jungle")
        b["target_floor"] = belief(18)
        b["target_armed"] = belief("Jungle")
        self.assertEqual(claim(b).activity, "star_park")
        self.assertEqual(claim(b).floor, 30)
        # The floor claim is star park; the target is still armed (prestige hold).
        self.assertEqual(b["target_armed"].value, "Jungle")

    def test_a_buff_without_a_known_star_floor_moves_to_the_remembered_park(self):
        # Review follow-up 1 (Muse B3): a HOLD here left Auto off on whatever
        # floor the miner was on, with no target and no stale-flag release.
        b = make(floor=12, star_floors=())
        b["star_buff"] = belief(True)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(20)
        c = claim(b)
        self.assertEqual((c.activity, c.floor), ("star_park", 20))

    def test_the_target_keeps_its_claim_without_the_buff(self):
        b = make(floor=18, star_floors=(20, 24, 30))
        b["target_hold"] = belief("Jungle")
        b["target_floor"] = belief(18)
        c = claim(b)
        self.assertEqual((c.activity, c.floor), ("target_farm", 18))

    def test_a_yielded_target_drops_the_claim_not_the_armed_state(self):
        b = make(floor=62, star_floors=(55, 59), cfg={"vein_excess": True, "vein_yield": True})
        b["target_hold"] = belief("")          # targets.yield_floor()
        b["target_floor"] = belief(None)
        b["target_armed"] = belief("Jungle")   # still armed: prestige held
        self.assertIsNone(called("target_farm", b))
        self.assertEqual(claim(b).activity, "vein_spend")
        self.assertEqual(b["target_armed"].value, "Jungle")


class VeinSpendTest(unittest.TestCase):
    def test_the_star_floor_is_the_one_the_live_picker_would_choose(self):
        from features.floors import pick_sign
        zone = ((1, 8), (55, 60))          # STAR_PREFER_ZONE valley+stone
        for star_floors in ((5, 20, 58), (5, 20), (20,)):
            with self.subTest(star_floors=star_floors):
                b = make(floor=40, star_floors=star_floors)
                b["strategy"] = belief(deep().as_dict())
                params = activities.params_from(
                    b["strategy"].value,
                    {**b, "cfg": belief({**CFG, "star_zone": zone})})
                self.assertEqual(activities._pick_star(params, 1),
                                 pick_sign(sorted(star_floors), zone))

    def test_the_veinmorpher_uses_the_vein_preference_not_the_star_zone(self):
        # happybot: floors.vein_prefer() is every floor, while the star zone
        # stays the configured one. The spend must follow the former.
        b = make(floor=40, star_floors=(60, 20))
        b["strategy"] = belief(deep(floor_mode="happybot").as_dict())
        params = activities.params_from(
            b["strategy"].value,
            {**b, "cfg": belief({**CFG, "star_zone": ((1, 8),),
                                 "star_prefer": (1, 10 ** 6)})})
        self.assertEqual(activities._pick_star(params, 1, prefer=params.vein_prefer), 60)

    def test_excess_veinmorpher_moves_to_a_star_floor_when_the_held_floor_has_no_veins(self):
        b = make(floor=62, star_floors=(55, 59), veinmorph=1200,
                 cfg={"vein_excess": True, "star_max_floor": 60})
        c = claim(b)
        self.assertEqual((c.activity, c.floor), ("vein_spend", 59))

    def test_no_detour_where_the_veinmorpher_can_already_fire(self):
        b = make(floor=55, star_floors=(55, 59), veinmorph=1200,
                 cfg={"vein_excess": True, "star_max_floor": 60})
        self.assertIsNone(called("vein_spend", b))
        self.assertEqual(claim(b).activity, "star_follow")
        self.assertEqual(claim(b).floor, 59)

    def test_no_claim_below_excess(self):
        b = make(floor=62, star_floors=(55, 59), veinmorph=300,
                 cfg={"vein_excess": False, "star_max_floor": 60})
        self.assertIsNone(called("vein_spend", b))


class StarFollowTest(unittest.TestCase):
    def test_stars_follow_in_delve_stars_only_while_delve_is_not_live(self):
        b = make(floor=30, star_floors=(20, 24))
        self.assertEqual(claim(b).activity, "star_follow")
        b["delve_live"] = belief(True)
        self.assertIsNone(called("star_follow", b))
        self.assertEqual(claim(b).activity, "delve")

    def test_contracts_mode_does_not_follow(self):
        b = make(floor=30, star_floors=(20, 24), strategy=deep(floor_mode="contracts"))
        self.assertIsNone(called("star_follow", b))
        self.assertEqual(claim(b).activity, "climb")

    def test_a_prestiging_run_holds_instead_of_following(self):
        b = make(floor=48, star_floors=(20, 24), max_floor=48,
                 strategy=deep({"target_farm", "star_park", "star_follow", "vein_spend", "hold"},
                               floor_mode="progression", prestige="level"))
        self.assertIsNone(called("star_follow", b))
        c = claim(b)
        self.assertEqual((c.activity, c.floor), ("hold", activities.HOLD))

    def test_a_never_progression_run_follows_after_the_climb_floor(self):
        b = make(floor=48, star_floors=(20, 24), max_floor=48,
                 strategy=deep(floor_mode="progression", prestige="never"))
        self.assertEqual(claim(b).activity, "star_follow")

    def test_a_never_progression_run_does_not_follow_before_the_climb_floor(self):
        b = make(floor=30, star_floors=(20, 24), max_floor=30,
                 strategy=deep(floor_mode="progression", prestige="never"))
        self.assertIsNone(called("star_follow", b))
        self.assertEqual(claim(b).activity, "climb")

    def test_after_the_climb_a_buff_follows_rather_than_parks(self):
        b = make(floor=48, star_floors=(20, 24), max_floor=48)
        b["star_buff"] = belief(True)
        b["strategy"] = belief(deep(floor_mode="progression", prestige="never").as_dict())
        self.assertIsNone(called("star_park", b))
        self.assertEqual(claim(b).activity, "star_follow")

    def test_star_floors_past_the_cap_are_ignored(self):
        """Owner 2026-12-06 (STAR_MAX_FLOOR): a sign floor past the cap is
        skipped; the deepest floor at or below it is the pick."""
        b = make(floor=46, star_floors=(46, 55, 60), max_floor=60,
                 cfg={"star_max_floor": 60})
        self.assertEqual(called("star_follow", b).floor, 60)
        b["cfg"] = belief({**CFG, "star_max_floor": 55})
        self.assertEqual(called("star_follow", b).floor, 55)


class OffParkTest(unittest.TestCase):
    """A star park/follow holds only while the read floor is the parked floor.

    The old star step's `_off_park()` guard (saturn 01995ed, deleted with the
    step): an external move (a test session left the miner on floor 2 while
    the flag still said 46) must not keep the follower on the wrong floor."""

    @staticmethod
    def _parked(floor=2, exact=True, buff=False, star_floors=(46,)):
        b = make(floor=floor, exact=exact, star_floors=star_floors)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(46)
        if buff:
            b["star_buff"] = belief(True)
        return b

    def test_a_star_park_moves_back_when_another_floor_is_read(self):
        b = self._parked(buff=True)
        c = claim(b)
        self.assertEqual((c.activity, c.floor), ("star_park", 46))
        # The read floor is the parked floor: the same claim holds it.
        self.assertEqual(called("star_park", self._parked(floor=46, buff=True)).floor,
                         activities.HOLD)

    def test_a_star_follow_moves_back_when_another_floor_is_read(self):
        self.assertEqual(claim(self._parked()).floor, 46)
        self.assertEqual(called("star_follow", self._parked(floor=46)).floor,
                         activities.HOLD)

    def test_a_guessed_floor_does_not_disprove_the_park(self):
        b = self._parked(floor=2, exact=False)
        c = called("star_follow", b)
        self.assertEqual((c.activity, c.floor), ("star_follow", activities.HOLD))

    def test_without_a_known_star_floor_only_the_exact_park_holds(self):
        # Off the remembered park: the buff returns to it (B3), while the
        # follower releases to Auto (there is no target to keep Auto off for).
        b = self._parked(buff=True, star_floors=())
        c = called("star_park", b)
        self.assertEqual((c.activity, c.floor), ("star_park", 46))
        self.assertIsNone(called("star_follow", self._parked(star_floors=())))
        # On the exact read floor both hold it, with the same claim vocabulary.
        self.assertEqual(called("star_park", self._parked(floor=46, buff=True,
                                                          star_floors=())).floor,
                         activities.HOLD)
        self.assertEqual(called("star_follow", self._parked(floor=46,
                                                            star_floors=())).floor,
                         activities.HOLD)


class DelveAndHoldTest(unittest.TestCase):
    def test_deep_delve_claims_and_keeps_a_45_second_hold(self):
        b = make(floor=35, exact=True)
        b["delve_live"] = belief(True)
        c = claim(b, memory={})
        self.assertEqual(c.activity, "delve")
        self.assertEqual(c.floor, 35)
        self.assertEqual(c.expires, NOW + 45.0)
        # The remembered hold outlives the trigger.
        held = claim(b, now=NOW + 10, memory={"delve": {"floor": 35, "expires": NOW + 45}})
        self.assertEqual((held.activity, held.floor, held.expires), ("delve", 35, NOW + 45))
        b["delve_live"] = belief(False)
        expired = claim(b, now=NOW + 46,
                        memory={"delve": {"floor": 35, "expires": NOW + 45}})
        self.assertEqual(expired.activity, "climb")

    def test_the_claim_carries_the_hold_the_plan_asked_for(self):
        """Audit B8: the actuator's hold must be the claim's own, so one
        `delve_hold_s` sets both the expiry and `floor_hold_until`."""
        b = make(floor=35, exact=True, cfg={"delve_hold_s": 90.0})
        b["delve_live"] = belief(True)
        c = claim(b, memory={})
        self.assertEqual((c.expires, c.hold_s), (NOW + 90.0, 90.0))
        self.assertEqual(c.to_json()["hold_s"], 90.0)      # the journal keeps it

    def test_an_excess_veinmorpher_pre_empts_deep_delve(self):
        b = make(floor=62, star_floors=(55, 59), veinmorph=1200,
                 cfg={"vein_excess": True, "star_max_floor": 60})
        b["delve_live"] = belief(True)
        self.assertIsNone(called("delve", b))
        self.assertEqual(claim(b).activity, "vein_spend")

    def test_the_veinmorpher_pre_empts_delve_in_every_preset_with_both(self):
        # Owner 2026-12-12: not only delve_stars. Live contracts mode lets a
        # contract hold start while the Veinmorpher is in excess (shadow
        # difference); the claim table must not.
        for mode in ("contracts", "veinmorph", "delve_stars"):
            with self.subTest(mode=mode):
                b = make(floor=62, star_floors=(55, 59), veinmorph=1200,
                         strategy=deep(floor_mode=mode),
                         cfg={"vein_excess": True, "star_max_floor": 60})
                b["delve_live"] = belief(True)
                self.assertIsNone(called("delve", b))
                self.assertEqual(claim(b).activity, "vein_spend")

    def test_the_latch_keeps_delve_blocked_below_the_excess_count(self):
        # The owner's rule is latched, until below the hysteresis floor. The
        # count alone (1000 < 1050, > 950) is not enough to let delve run.
        common = dict(floor=62, star_floors=(55, 59), veinmorph=1000,
                      strategy=deep(floor_mode="contracts"), cfg={"star_max_floor": 60})
        latched = make(**{**common, "cfg": {**common["cfg"], "vein_excess": True}})
        latched["delve_live"] = belief(True)
        self.assertIsNone(called("delve", latched))
        self.assertNotEqual(claim(latched).activity, "delve")
        released = make(**{**common, "cfg": {**common["cfg"], "vein_excess": False}})
        released["delve_live"] = belief(True)
        self.assertEqual(claim(released).activity, "delve")

    def test_an_excess_veinmorpher_blocks_delve_with_no_known_spend_floor(self):
        b = make(floor=62, star_floors=(), veinmorph=1200,
                 strategy=deep(floor_mode="contracts"), cfg={"vein_excess": True})
        b["delve_live"] = belief(True)
        self.assertIsNone(called("delve", b))
        self.assertNotEqual(claim(b).activity, "delve")

    def test_hold_uses_the_climb_floor_or_the_deep_hold_floor(self):
        holding = {"target_farm", "star_park", "star_follow", "vein_spend", "hold"}
        b = make(floor=20, max_floor=48,
                 strategy=deep(holding, floor_mode="progression", prestige="level"))
        self.assertEqual(called("hold", b).floor, 48)
        b = make(floor=20, max_floor=65,
                 strategy=deep(holding, floor_mode="contracts"),
                 cfg={"deep_hold_floor": 65})
        self.assertEqual(called("hold", b).floor, 65)
        b = make(floor=20, max_floor=65,
                 strategy=deep(holding, floor_mode="contracts"),
                 cfg={"deep_hold_floor": 0})
        self.assertIsNone(called("hold", b))

    def test_an_explicit_hold_switch_holds_in_stars_mode(self):
        """2026-12-13 08:49: activities.hold on + DEEP_HOLD_FLOOR 2 in stars
        mode climbed; the switch, not the floor mode, decides."""
        b = make(floor=20, max_floor=65, strategy=deep({"hold"}, floor_mode="stars"),
                 cfg={"deep_hold_floor": 2})
        self.assertEqual(called("hold", b).floor, 2)
        self.assertEqual(claim(b).activity, "hold")
        b = make(floor=20, max_floor=65, strategy=deep(set(), floor_mode="stars"),
                 cfg={"deep_hold_floor": 2})
        self.assertIsNone(called("hold", b))


class ContractHoldPrecedenceTest(unittest.TestCase):
    """Owner 2026-12-12 (C1): a 45 s contract hold runs out before a waiting
    higher claim; it cannot start a new hold while one waits."""

    def _active(self, strategy=None, **kw):
        b = make(floor=62, strategy=strategy or deep(floor_mode="contracts"), **kw)
        b["floor_hold_until"] = belief(NOW + 20)
        b["delve_live"] = belief(True)
        return b

    def test_an_active_hold_finishes_before_an_armed_target(self):
        b = self._active()
        b["target_hold"] = belief("Jungle")
        b["target_floor"] = belief(62)
        c = claim(b)
        self.assertEqual(c.activity, "delve")
        self.assertEqual(c.expires, NOW + 20)
        # The target stays armed while it waits.
        self.assertEqual(b["target_hold"].value, "Jungle")

    def test_after_the_hold_the_target_wins_and_no_new_delve_starts(self):
        b = self._active()
        b["target_hold"] = belief("Jungle")
        b["target_floor"] = belief(62)
        later = NOW + 21
        self.assertEqual(claim(b, now=later).activity, "target_farm")
        self.assertIsNone(called("delve", b, now=later))

    def test_without_a_waiting_claim_delve_starts_the_next_hold(self):
        b = self._active()
        later = NOW + 21
        c = called("delve", b, now=later)
        self.assertEqual((c.activity, c.expires), ("delve", later + 45.0))

    def test_a_star_park_also_waits_for_the_active_hold(self):
        b = self._active(star_floors=(20, 24, 30))
        b["star_buff"] = belief(True)
        self.assertEqual(claim(b).activity, "delve")
        self.assertEqual(claim(b, now=NOW + 21).activity, "star_park")

    def test_an_excess_veinmorpher_also_waits_for_the_active_hold(self):
        b = self._active(star_floors=(55, 59), veinmorph=1200,
                         strategy=deep(floor_mode="contracts"),
                         cfg={"vein_excess": True})
        self.assertEqual(claim(b).activity, "delve")
        self.assertEqual(claim(b, now=NOW + 21).activity, "vein_spend")

    def test_the_three_waiters_match_the_live_floor_waiter(self):
        # Live ac3c24c: floors.floor_waiter() is the authority. The claim
        # must see the same three waiters, including an armed target still
        # climbing and a star buff with no known star floor.
        from features import floors, targets
        for hold in ("", "Platinize Statue 1"):
            for armed in (False, True):
                for buff in (False, True):
                    for vein in (False, True):
                        b = make(floor=62, strategy=deep(floor_mode="contracts"),
                                 cfg={"vein_excess": vein})
                        b["target_hold"] = belief(hold)
                        b["target_armed"] = belief("Jungle" if armed else "")
                        b["star_buff"] = belief(buff)
                        p = activities.params_from(b["strategy"].value, b, now=NOW)
                        with mock.patch.object(state, "target_hold", hold, create=True), \
                                mock.patch.object(targets, "_armed", armed), \
                                mock.patch.object(floors, "star_buff_active", return_value=buff), \
                                mock.patch.object(floors, "_vein_excess", return_value=vein):
                            live = bool(floors.floor_waiter())
                        claimed = activities._higher_claim_waiting(b, p)
                        self.assertEqual(claimed, live,
                                         (hold, armed, buff, vein, live))


class OrderAndPurityTest(unittest.TestCase):
    def test_a_star_buff_without_a_star_floor_leaves_the_target_its_floor(self):
        # Owner 2026-12-27 "It blocks targets": every known sign was maxed, the
        # target yielded and the climb took the miner for the whole buff.
        b = make(floor=18)
        b["star_buff"] = belief(True)
        b["target_hold"] = belief("Jungle")
        b["target_floor"] = belief(18)
        self.assertEqual((claim(b).activity, claim(b).floor), ("target_farm", 18))

    def test_only_maxed_signs_leave_the_target_its_floor(self):
        from features import floors
        b = make(floor=18, star_floors=(20, 24))
        b["star_buff"] = belief(True)
        b["target_hold"] = belief("Jungle")
        b["target_floor"] = belief(18)
        with mock.patch.object(floors, "pick_sign", return_value=None):
            self.assertEqual(claim(b).activity, "target_farm")
        self.assertEqual(claim(b).activity, "star_park")

    def test_chase_maxed_parks_for_the_buff_and_follows_only_at_depth(self):
        from features import zodiac
        from features import floors
        names = {20: "aries", 24: "leo", 75: "orion"}
        for on, buff, deepest, signs, want in (
                (False, True, 90, (20, 24), ("climb", activities.FREE)),
                (True, True, 30, (20, 24), ("star_park", 24)),
                (True, False, 30, (20, 24), ("climb", activities.FREE)),   # still climbing to Orion's floors
                (True, False, 90, (20, 24), ("star_follow", 24)),
                (True, True, 90, (20, 24, 75), ("star_park", 75)),
                (True, False, 90, (20, 75), ("star_follow", 75))):
            with self.subTest(on=on, buff=buff, deepest=deepest, signs=signs), \
                    mock.patch.object(floors, "_sign_names", names), \
                    mock.patch.object(floors, "star_rank_mode", return_value=None), \
                    mock.patch.object(zodiac, "wanted", return_value=None), \
                    mock.patch.object(zodiac, "maxed_signs", return_value=frozenset({"aries", "leo"})):
                b = make(floor=12, star_floors=signs, max_floor=deepest,
                         cfg={"star_chase_maxed": on, "star_max_floor": 78},
                         strategy=deep({"star_park", "star_follow"}, floor_mode="stars", prestige="never"))
                b["star_buff"] = belief(buff)
                self.assertEqual((claim(b).activity, claim(b).floor), want)

    def test_chase_maxed_follows_for_the_buff_after_the_progression_climb(self):
        """star_park leaves a never-prestige progression run to star_follow
        after the climb, which then has to take the maxed star (PR #244)."""
        from features import floors, zodiac
        for on, buff, want in ((True, True, ("star_follow", 24)),
                               (True, False, ("climb", activities.FREE)),
                               (False, True, ("climb", activities.FREE))):
            with self.subTest(on=on, buff=buff), \
                    mock.patch.object(floors, "_sign_names", {20: "aries", 24: "leo"}), \
                    mock.patch.object(floors, "star_rank_mode", return_value=None), \
                    mock.patch.object(zodiac, "wanted", return_value=None), \
                    mock.patch.object(zodiac, "maxed_signs", return_value=frozenset({"aries", "leo"})):
                b = make(floor=48, star_floors=(20, 24), max_floor=48,
                         cfg={"star_chase_maxed": on, "star_max_floor": 78, "climb_floor": 42},
                         strategy=deep({"star_park", "star_follow"}, floor_mode="progression", prestige="never"))
                b["star_buff"] = belief(buff)
                self.assertEqual((claim(b).activity, claim(b).floor), want)
                self.assertEqual(claim(b).needs_buff, on and buff)

    def test_a_park_whose_sign_left_is_released_when_only_maxed_signs_remain(self):
        from features import floors
        for buff in (True, False):
            with self.subTest(buff=buff), mock.patch.object(floors, "pick_sign", return_value=None):
                b = make(floor=75, star_floors=(2, 9), max_floor=80,
                         strategy=deep({"star_park", "star_follow"}, floor_mode="stars", prestige="never"))
                b["star_buff"] = belief(buff)
                b["star_floor_active"] = belief(True)
                b["parked_floor"] = belief(75)
                self.assertEqual(claim(b).activity, "climb")

    def test_climb_is_the_floor_free_fallback(self):
        b = make(floor=30, exact=False)
        c = claim(b)
        self.assertEqual((c.activity, c.floor), ("climb", activities.FREE))

    def test_the_fixed_order(self):
        self.assertEqual(activities.ACTIVITY_ORDER,
                         ("prestige", "star_park", "target_farm", "rainbow",
                          "vein_spend", "star_follow", "delve", "hold", "climb"))

    def test_the_shadow_never_moves_the_live_latches_or_flags(self):
        from features import floors
        b = make(floor=62, star_floors=(55, 59), veinmorph=1200,
                 cfg={"vein_excess": True, "vein_yield": True})
        b["target_hold"] = belief("Jungle")
        with mock.patch.object(floors, "_vein_stars", False), \
                mock.patch.object(floors, "_delve_live", False), \
                mock.patch.object(state, "target_hold", "Jungle", create=True), \
                mock.patch.object(state, "target_floor", 62, create=True):
            self.assertEqual(claim(b).activity, "vein_spend")
            self.assertIs(floors._vein_stars, False)
            self.assertIs(floors._delve_live, False)
            self.assertEqual((state.target_hold, state.target_floor), ("Jungle", 62))

    def test_a_prestige_clears_the_claim_memory(self):
        from features import floors
        with mock.patch.object(state, "policy_claims", {"delve": {"floor": 35, "expires": NOW + 30}}):
            floors.reset_after_prestige()
            self.assertEqual(state.policy_claims, {})

    def test_claim_memory_is_pruned_and_updated_once_per_tick(self):
        with mock.patch.object(state, "policy_claims", {}):
            activities.remember(activities.Claim("delve", 35, NOW + 45, "hold"), NOW)
            self.assertEqual(state.policy_claims["delve"]["expires"], NOW + 45)
            activities.remember(None, NOW + 46)
            self.assertEqual(state.policy_claims, {})
            # A dict from Decision.to_json() is accepted too.
            activities.remember({"activity": "delve", "floor": 35,
                                 "expires": NOW + 60, "why": "hold"}, NOW + 50)
            self.assertEqual(state.policy_claims["delve"]["floor"], 35)


class PlatinizePresetTest(unittest.TestCase):
    """Owner 2026-12-12: the platinize preset collects Stone resources after
    contracts: permanent lowest-Stone star tracking, Veinmorpher before the
    resource bombs, no Exp and no prestige."""

    def test_the_preset_activity_data(self):
        flat = strategies.preset("platinize")
        self.assertEqual(flat["prestige.rule"], "never")
        self.assertEqual(flat["floor_mode"], "platinize")
        self.assertTrue(flat["activities.star_follow"])
        self.assertTrue(flat["activities.star_park"])
        self.assertTrue(flat["activities.vein_spend"])
        self.assertTrue(flat["activities.target_farm"])
        self.assertFalse(flat["activities.hold"])
        self.assertFalse(flat["activities.delve"])
        self.assertFalse(flat["activities.rainbow"])

    def test_the_bomb_order_is_veinmorpher_then_resources_without_exp(self):
        order = strategies.bomb_entries(strategies.preset("platinize")["bombs.order"])
        self.assertEqual(order[0], ("veinmorph", None))
        self.assertTrue(all(bomb == "resource" for bomb, _ in order[1:]))
        self.assertNotIn("exp", [bomb for bomb, _ in order])
        self.assertFalse(strategies.preset("platinize")["buy.exp_gain_rush"])

    def test_the_record_never_prestiges_and_keeps_the_hold_mode_free(self):
        from features.policy import strategy
        record = strategy._record({"active": "platinize", "overrides": {}})
        self.assertEqual(record.prestige.rule, "never")
        self.assertEqual(record.floor_mode, "platinize")
        self.assertIn("star_follow", record.activities)
        self.assertNotIn("delve", record.activities)
        self.assertEqual(record.bombs.order[0], ("veinmorph", None))
        # TRANSMUTE_HOLD and the floor bands stay live inputs: the preset
        # stores no hold mode.
        self.assertNotIn("transmute_hold", strategies.preset("platinize"))

    def test_nothing_migrates_into_platinize(self):
        from features.policy import strategy
        self.assertNotEqual(strategy._build({}).name, "platinize")


class StonePickerTest(unittest.TestCase):
    def test_platinize_takes_the_lowest_stone_floor(self):
        from types import SimpleNamespace
        from features import floors
        with mock.patch.object(floors.policy, "current",
                               return_value=SimpleNamespace(floor_mode="platinize")):
            prefer, note = floors.star_prefer()
            vein = floors.vein_prefer()
        self.assertEqual(floors.pick_sign([2, 5, 7], prefer), 2)
        self.assertIn("lowest Stone", note)
        # The Veinmorpher's picker is the same preference.
        self.assertEqual(floors.pick_sign([2, 5, 7], vein), 2)

    def test_setting_stone_lowest_is_a_sibling_of_stone(self):
        from types import SimpleNamespace
        from features import floors
        with mock.patch.object(floors.policy, "current",
                               return_value=SimpleNamespace(floor_mode="stars")), \
                mock.patch.object(floors.s, "STAR_PREFER_ZONE", "stone_lowest", create=True), \
                mock.patch("features.targets.vein_prefer", return_value=None):
            prefer, _ = floors.star_prefer()
        self.assertEqual(floors.pick_sign([2, 5, 7], prefer), 2)
        with mock.patch.object(floors.policy, "current",
                               return_value=SimpleNamespace(floor_mode="stars")), \
                mock.patch.object(floors.s, "STAR_PREFER_ZONE", "stone", create=True), \
                mock.patch("features.targets.vein_prefer", return_value=None):
            prefer, _ = floors.star_prefer()
        self.assertEqual(floors.pick_sign([2, 5, 7], prefer), 7)


class StoneTwoToSevenTest(unittest.TestCase):
    """Owner 2026-12-13: "change the 2-6 stone target to 2-7. Remove the
    'strict'. Outside of 2-7 just fall back as usual." """

    def _prefer(self):
        from types import SimpleNamespace
        from features import floors
        with mock.patch.object(floors.policy, "current",
                               return_value=SimpleNamespace(floor_mode="deep")), \
                mock.patch.object(floors.s, "STAR_PREFER_ZONE", "stone_2_7", create=True), \
                mock.patch("features.targets.vein_prefer", return_value=(19, 24)):
            return floors.star_prefer()

    def test_the_deepest_floor_in_2_to_7_else_the_deepest(self):
        from features import floors
        prefer, note = self._prefer()
        self.assertEqual(tuple(prefer), (2, 7))
        self.assertIn("2-7", note)
        self.assertEqual(floors.pick_sign([1, 3, 7, 9], prefer), 7)
        self.assertEqual(floors.pick_sign([1, 8, 30], prefer), 30)

    def test_star_follow_falls_back_outside_the_range(self):
        prefer, _ = self._prefer()
        b = make(floor=30, star_floors=(3, 8, 12), cfg={"star_zone": prefer})
        self.assertEqual(called("star_follow", b).floor, 3)
        b = make(floor=30, star_floors=(8, 12), cfg={"star_zone": prefer})
        self.assertEqual(called("star_follow", b).floor, 12)

    def test_a_saved_stone_2_6_becomes_stone_2_7(self):
        from config import user_overrides
        out = user_overrides.normalize_user_settings({"stars": {"STAR_PREFER_ZONE": "stone_2_6"}})
        self.assertEqual(out["stars"]["STAR_PREFER_ZONE"], "stone_2_7")


class PlatinizeStarParkTest(unittest.TestCase):
    def test_the_mode_preference_survives_into_the_star_park_claim(self):
        from features import floors
        with mock.patch.object(floors.policy, "current",
                               return_value=mock.Mock(floor_mode="platinize")):
            zone = floors.star_prefer()[0]
        b = make(floor=7, star_floors=(2, 5, 7),
                 cfg={"star_zone": zone, "star_max_floor": 66},
                 strategy=deep(floor_mode="platinize"))
        b["star_buff"] = belief(True)
        c = called("star_park", b)
        self.assertEqual((c.activity, c.floor), ("star_park", 2))


class StarParkModeParityTest(unittest.TestCase):
    """Phase 4b parity: `star_park` is a buff park only in the modes that
    park; `stars` uses the same priority label while following."""

    def _parked(self, mode, prestige="never"):
        b = make(floor=46, star_floors=(46, 55), max_floor=40,
                 strategy=deep({"target_farm", "star_park", "star_follow", "vein_spend"},
                               floor_mode=mode, prestige=prestige))
        b["star_buff"] = belief(True)
        b["star_floor_active"] = belief(True)
        b["parked_floor"] = belief(46)
        return b

    def test_happybot_keeps_the_buff_park_with_a_deeper_floor_known(self):
        b = self._parked("happybot")
        c = called("star_park", b)
        self.assertEqual((c.activity, c.floor), ("star_park", activities.HOLD))
        self.assertTrue(c.buff_park)
        self.assertIn("keeping the park", c.why)

    def test_a_buff_park_whose_sign_rotated_away_moves(self):
        """Owner 2026-12-20 ("floor not star"): floor 55 was parked, the signs
        rotated (50, 51, 58, 59 read): the park moves to the deepest star floor
        instead of holding a floor that has no star any more."""
        b = self._parked("happybot")
        b["star_floors"] = belief((50, 51, 58, 59))
        c = called("star_park", b)
        self.assertEqual((c.activity, c.floor), ("star_park", 59))
        self.assertTrue(c.buff_park)

    def test_stars_follows_the_deeper_floor_during_the_buff(self):
        b = self._parked("stars")
        c = called("star_park", b)
        self.assertEqual((c.activity, c.floor), ("star_park", 55))
        self.assertFalse(c.buff_park)
        self.assertIn("following", c.why)
        self.assertFalse(c.to_json()["buff_park"])

    def test_a_maxed_park_is_not_kept(self):
        """Owner 2026-12-18: a star at its level cap wastes star time; the
        buff park leaves it for a star floor that still levels, or releases."""
        names = {46: "sagittarius", 55: "scorpio"}
        with mock.patch("features.floors._sign_names", names), \
                mock.patch("features.zodiac.maxed_signs", return_value=frozenset({"sagittarius"})):
            c = called("star_park", self._parked("happybot"))
            self.assertEqual((c.activity, c.floor), ("star_park", 55))
            only = self._parked("happybot")
            only["star_floors"] = belief((46,))
            self.assertIsNone(called("star_park", only))
            follow = self._parked("stars")
            follow["star_floors"] = belief((46,))
            follow["star_buff"] = belief(False)
            self.assertIsNone(called("star_follow", follow))
        with mock.patch("features.floors._sign_names", names), \
                mock.patch("features.zodiac.maxed_signs", return_value=frozenset()):
            self.assertEqual(called("star_park", self._parked("happybot")).floor, activities.HOLD)
            self.assertEqual(called("star_follow", follow).floor, activities.HOLD)

    def test_happybot_releases_the_park_when_the_buff_ends(self):
        b = self._parked("happybot")
        b["star_buff"] = belief(False)
        self.assertIsNone(called("star_park", b))
        self.assertIsNone(called("star_follow", b))
        self.assertEqual(claim(b).activity, "climb")

    def test_a_buff_park_needs_floor_19_and_a_sign_floor_from_it(self):
        """Owner 2026-12-08: a buff park starts at sign floor 19; below it the
        miner stays on the climb (the old step's "no floor >= 19" rule)."""
        b = make(floor=12, star_floors=(3, 9), max_floor=12,
                 strategy=deep({"star_park"}, floor_mode="contracts"))
        b["star_buff"] = belief(True)
        self.assertIsNone(called("star_park", b))
        b["max_floor"] = belief(20)
        b["star_floors"] = belief((9, 19, 29))
        self.assertEqual(called("star_park", b).floor, 29)


class PresetActivityDataTest(unittest.TestCase):
    def test_every_preset_has_the_activity_fields(self):
        for name in strategies.PRESET_NAMES:
            flat = strategies.resolve(name)
            with self.subTest(preset=name):
                for key, _activity in strategies.ACTIVITY_FIELDS:
                    self.assertIsInstance(flat[key], bool)

    def test_the_floor_mode_mapping_matches_the_presets(self):
        deep = strategies.preset("deep")
        self.assertEqual(strategies.FLOOR_MODE_ACTIVITIES[deep["floor_mode"]],
                         {activity: deep[key] for key, activity in strategies.ACTIVITY_FIELDS})


if __name__ == "__main__":
    unittest.main()
