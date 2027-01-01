"""Follow stars and the order of the activities (owner 2027-01-01): one switch
with three rules (super star buff, star spawn rate buff, always), and the main
activities in the order the owner drags them into."""
import itertools
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import config.app_state as state
import config.settings as s
from config import strategies
from features import beliefs, buff_zone, floor_buffs, floor_view, floors, targets, workflows
from features.policy import activities
from features.policy import strategy as ps
from tests import floor_mode_parity as grid
from tests.frame_helpers import make_frame
from tests.test_policy_activities import NOW, belief, called, claim, make

ALL = frozenset({"star_park", "star_follow", "target_farm", "delve", "hold"})
STARS_LAST = ("target_farm", "delve", "hold", "star_park")


def record(acts=ALL, prestige="never", **kw):
    return ps.Strategy(activities=frozenset(acts), prestige=ps.Prestige(rule=prestige), **kw)


def wanting(strategy, running=(), **kw):
    """Beliefs where every activity has a floor it could go to."""
    values = dict(target_hold="Quartz", target_floor=44, target_armed="Quartz", delve_live=True,
                  star_buff=bool(running), star_buffs=tuple(running), max_floor=60)
    return make(floor=30, star_floors=(24, 30, 58), strategy=strategy, **{**values, **kw})


class OldAndNewRulesTest(unittest.TestCase):
    def test_the_default_order_differs_from_the_old_rank_in_three_rules_only(self):
        """Every set of activities, both star parameters, prestiging or not,
        over the belief grid of the floor-mode parity test."""
        cfg = belief({"star_max_floor": 60, "star_priority": (), "climb_floor": grid.CLIMB_FLOOR,
                      "delve_hold_s": 45.0})
        cells = [{**b, "cfg": cfg} for b in grid.belief_grid()]
        always_wins = enough = no_wait = same = 0
        subsets = [c for n in range(len(ALL) + 1) for c in itertools.combinations(sorted(ALL), n)]
        for acts, climb_first, keep_moving, rule in itertools.product(
                subsets, (False, True), (False, True), ("never", "level")):
            view = record(acts, rule, star_after_climb=climb_first, star_park_follow=keep_moving,
                          hold_floor=30).as_dict()
            for b in cells:
                p = activities.params_from(view, b, now=NOW, memory={})
                old, new = grid.decide_as_before(b, p), activities.decide(b, p)
                if (old.activity, old.floor, old.buff_park) == (new.activity, new.floor, new.buff_park):
                    same += 1
                elif new.activity == "star_follow":      # "if both apply, star wins"
                    self.assertEqual(old.activity, "target_farm")
                    self.assertFalse(b["star_buff"].value)
                    always_wins += 1
                elif new.activity == "delve":            # Always waits for the climb: nobody uses the buff
                    self.assertTrue(b["star_buff"].value and climb_first and "star_follow" in acts)
                    self.assertNotIn("star_park", acts)
                    self.assertFalse(activities._always_applies(b, p))
                    no_wait += 1
                else:                                    # "any match is sufficient"
                    self.assertEqual(new.activity, "star_park")
                    self.assertTrue(b["star_buff"].value and climb_first and rule == "never")
                    self.assertNotIn("star_follow", acts)
                    enough += 1
        self.assertGreater(always_wins, 0)
        self.assertGreater(enough, 0)
        self.assertGreater(no_wait, 0)
        self.assertGreater(same, 10 * (always_wins + enough + no_wait))


class OrderTest(unittest.TestCase):
    def test_the_highest_activity_that_wants_the_miner_gets_it_in_every_order(self):
        for order in itertools.permutations(activities.DEFAULT_ORDER):
            with self.subTest(order=order):
                strategy = record(order=order, hold_floor=50)
                b = wanting(strategy)
                b["floor_hold_until"] = belief(0.0)
                want = {"star_park": "star_follow"}.get(order[0], order[0])      # Always, no buff runs
                self.assertEqual(claim(b).activity, want)
                b["star_buff"], b["star_buffs"] = belief(True), belief(("spawn",))
                self.assertEqual(claim(b).activity, order[0])
                b["prestige_running"] = belief(True)
                self.assertEqual(claim(b).activity, "prestige")

    def test_an_activity_that_wants_nothing_leaves_the_miner_to_the_next(self):
        strategy = record(ALL - {"star_follow"})
        b = wanting(strategy)                        # no buff, and Always is off
        self.assertEqual(claim(b).activity, "target_farm")
        b["target_hold"] = b["target_armed"] = belief("")
        self.assertEqual(claim(b).activity, "delve")

    def test_a_running_contract_hold_finishes_whatever_ranks_above_it(self):
        b = wanting(record(), running=("super",), floor_hold_until=NOW + 20)
        self.assertEqual(claim(b).activity, "delve")
        self.assertEqual(claim(b, now=NOW + 21).activity, "star_park")

    def test_deep_delve_waits_only_for_what_ranks_above_it_here_and_live(self):
        for order in itertools.permutations(activities.DEFAULT_ORDER):
            strategy = record(order=order)
            for armed, buff in itertools.product((False, True), repeat=2):
                with self.subTest(order=order, armed=armed, buff=buff):
                    b = wanting(strategy, running=("super",) if buff else (), target_hold="",
                                target_armed="Quartz" if armed else "")
                    p = activities.params_from(b["strategy"].value, b, now=NOW)
                    with mock.patch.object(state, "target_hold", "", create=True), \
                            mock.patch.object(targets, "_armed", armed), \
                            mock.patch.object(ps, "current", return_value=strategy), \
                            mock.patch.object(floor_buffs, "star_buff_active", return_value=buff):
                        live = bool(floors.floor_waiter())
                    self.assertEqual(activities._higher_claim_waiting(b, p), live)
                    above = order[:order.index("delve")]
                    self.assertEqual(live, (armed and "target_farm" in above) or (buff and "star_park" in above))

    def test_nothing_waits_for_the_other_buff_while_always_cannot_apply(self):
        """One buff rule and Always, in a run where "Climb first" keeps Always
        from applying: the buff without a rule takes nobody to a star floor."""
        for rule, max_floor, waits in (("level", 60, False), ("never", 30, False), ("never", 60, True)):
            strategy = record({"star_park", "star_follow", "delve"}, rule, star_after_climb=True,
                              star_buffs=frozenset({"super"}))
            with self.subTest(rule=rule, max_floor=max_floor), \
                    mock.patch.object(ps, "current", return_value=strategy), \
                    mock.patch.object(floors.S, "_max_floor", max_floor), \
                    mock.patch.object(floors, "climb_floor", return_value=48), \
                    mock.patch.object(state, "target_hold", "", create=True), \
                    mock.patch.object(targets, "_armed", False), \
                    mock.patch.object(floor_buffs, "star_buff_active",
                                      side_effect=lambda now=None, buffs=None: buffs is None or "spawn" in buffs):
                b = wanting(strategy, running=("spawn",), max_floor=max_floor, target_hold="", target_armed="")
                p = activities.params_from(b["strategy"].value, b, now=NOW)
                self.assertEqual(activities._higher_claim_waiting(b, p), waits)
                self.assertEqual(bool(floors.floor_waiter()), waits)
                self.assertEqual(floors.stars_wanted_now(), waits)
                self.assertEqual(claim(b).activity, "star_follow" if waits else "delve")

    def test_an_unreadable_order_is_the_default(self):
        for bad in (None, (), ("star_park",), ("star_park",) * 4, "star_park", 3):
            self.assertEqual(activities._order(bad), activities.DEFAULT_ORDER)


class StarRulesTest(unittest.TestCase):
    def test_any_rule_that_matches_is_enough(self):
        for rules, always, running in itertools.product(
                ((), ("super",), ("spawn",), ("super", "spawn")), (False, True),
                ((), ("super",), ("spawn",), ("super", "spawn"))):
            with self.subTest(rules=rules, always=always, running=running):
                flat = {**strategies.preset("deep"), "activities.star_follow": always,
                        **{key: buff in rules for key, buff in strategies.STAR_BUFF_FIELDS}}
                acts, buffs = ps._star_activities(flat)
                won = claim(wanting(record(acts | {"target_farm"}, star_buffs=buffs), running)).activity
                matches = bool(set(rules) & set(running)) or always
                self.assertEqual(won in ("star_park", "star_follow"), matches)
                # Without the switch on top no rule counts.
                self.assertEqual(ps._star_activities({**flat, "activities.star_park": False})[0], set())

    def test_a_buff_is_enough_after_the_climb_without_always(self):
        strategy = record({"star_park"}, star_after_climb=True)
        b = wanting(strategy, running=("super",))
        self.assertEqual(called("star_park", b).activity, "star_park")
        both = wanting(record({"star_park", "star_follow"}, star_after_climb=True), running=("super",))
        self.assertIsNone(called("star_park", both))                     # Always has the buff too
        self.assertEqual(claim(both).activity, "star_follow")

    def test_a_journal_without_the_two_buffs_reads_as_either(self):
        b = wanting(record({"star_park"}, star_buffs=frozenset({"super"})), running=("super",))
        del b["star_buffs"]
        self.assertEqual(claim(b).activity, "star_park")


class LiveAnswersTest(unittest.TestCase):
    """The floor code outside the claim table: the target's yield, the sign
    reads and the two buffs on the HUD."""

    def setUp(self):
        for name in ("star_buff_seen_ts", "star_buffs_seen", "buff_frame_ts", "floor_applied",
                     "floor_star_floor", "floor_hold_until", "target_hold", "target_floor"):
            self.addCleanup(setattr, state, name, getattr(state, name, None))
        state.star_buff_seen_ts = state.buff_frame_ts = state.floor_hold_until = 0.0
        state.star_buffs_seen, state.floor_applied, state.floor_star_floor = {}, None, None
        state.target_hold, state.target_floor = "", None
        for patch in (mock.patch.object(floors.S, "_sign_floors", (24, 58)),
                      mock.patch.object(floors.S, "_sign_names", {}),
                      mock.patch.object(floors.S, "_sign_floors_ts", 0.0),
                      mock.patch.object(floors.S, "_sign_looked", 0.0),
                      mock.patch.object(floors.S, "_max_floor", 60),
                      mock.patch.object(floors, "star_max_floor", return_value=60),
                      mock.patch.object(s, "STAR_CHASE_MAXED", False, create=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def strategy(self, acts=ALL, **kw):
        return mock.patch.object(ps, "current", return_value=record(acts, **kw))

    def sees(self, *buffs):
        now = time.time()
        with mock.patch.object(floor_buffs, "star_buffs_on", return_value=frozenset(buffs)), \
                mock.patch.object(floor_buffs, "exp_buff", return_value=False):
            floor_buffs.note_buffs(None, now)
        return now

    def test_the_target_yields_to_what_ranks_above_it(self):
        buff_only, always = {"target_farm", "star_park"}, {"target_farm", "star_follow"}
        with self.strategy(buff_only):
            self.assertEqual(floors.target_yield(), "")
            self.sees("spawn")
            self.assertEqual(floors.target_yield(), "the star buff is on")
            with mock.patch.object(floors.S, "_sign_floors", ()):
                self.assertEqual(floors.target_yield(), "")              # nowhere to go (2026-12-27)
        with self.strategy(buff_only, star_buffs=frozenset({"super"})):
            self.assertEqual(floors.target_yield(), "")                  # the other buff runs
        with self.strategy(buff_only, order=STARS_LAST):
            self.assertEqual(floors.target_yield(), "")
        state.star_buff_seen_ts, state.star_buffs_seen = 0.0, {}
        with self.strategy(always):
            self.assertEqual(floors.target_yield(), "following stars comes first")
        holding = {"target_farm", "hold"}
        with self.strategy(holding, hold_floor=30):
            self.assertEqual(floors.target_yield(), "")
        with self.strategy(holding, hold_floor=30, order=("hold", "star_park", "target_farm", "delve")):
            self.assertEqual(floors.target_yield(), "holding a floor comes first")
        with self.strategy({"target_farm", "delve"}, order=("delve", "target_farm", "star_park", "hold")), \
                mock.patch.object(floors.S, "_delve_live", True):
            self.assertEqual(floors.target_yield(), "contract farming comes first")

    def test_the_signs_are_read_when_a_rule_applies_in_every_strategy(self):
        """Before, a strategy with "Keep moving during a buff" and "Climb
        first, then stars" both off never looked for a star floor, so its buff
        park had none to go to."""
        climb = mock.Mock(claim={"activity": "climb", "floor": activities.FREE})
        with mock.patch.object(floors.S, "_sign_floors", ()):
            with self.strategy({"star_park"}):
                self.assertFalse(workflows._star_signs_due(climb, 10000.0))
                self.sees("super")
                self.assertTrue(workflows._star_signs_due(climb, 10000.0))
            with self.strategy({"star_park"}, star_buffs=frozenset({"spawn"})):
                self.assertFalse(workflows._star_signs_due(climb, 10000.0))
            with self.strategy({"star_follow"}):
                self.assertTrue(workflows._star_signs_due(climb, 10000.0))
            with self.strategy({"target_farm"}, star_park_follow=True):   # the switch is off
                self.assertFalse(workflows._star_signs_due(climb, 10000.0))

    def test_a_claim_ranked_below_stars_does_not_stop_the_sign_read(self):
        with mock.patch.object(floors.S, "_sign_floors", ()):
            for activity, order, want in (("target_farm", activities.DEFAULT_ORDER, True),
                                          ("hold", activities.DEFAULT_ORDER, True),
                                          ("target_farm", STARS_LAST, False),
                                          ("hold", STARS_LAST, False),
                                          ("delve", activities.DEFAULT_ORDER, False)):
                with self.subTest(activity=activity, order=order), self.strategy(order=order):
                    decision = mock.Mock(claim={"activity": activity, "floor": 45})
                    self.assertEqual(workflows._star_signs_due(decision, 10000.0), want)

    def test_each_buff_is_remembered_on_its_own(self):
        now = self.sees("spawn", "super")
        self.assertEqual(beliefs.star_buffs_belief(now).value, ("super", "spawn"))
        floor_buffs.forget_star_buffs({"super"})
        self.assertEqual(beliefs.star_buffs_belief(now).value, ("spawn",))
        self.assertTrue(floor_buffs.star_buff_active(now))               # what the prestige hold asks
        floor_buffs.forget_star_buffs()
        self.assertFalse(floor_buffs.star_buff_active(now))

    def test_only_a_buff_the_strategy_goes_for_starts_and_ends_something(self):
        gray, shown = np.zeros((10, 10), np.uint8), set()
        buff_zone.reset()
        self.addCleanup(buff_zone.reset)

        def run(t0, *buffs):
            shown.clear()
            shown.update(buffs)
            hits = []
            for k in range(6):
                frame = make_frame(None, gray=gray, ts=t0 + 0.5 * k)
                hits += [buff_zone.star_buff_start_detect(frame), buff_zone.star_buff_over_detect(frame)]
            return [hit for hit in hits if hit]

        with self.strategy({"star_park"}, star_buffs=frozenset({"super"})), \
                mock.patch.object(s, "BUFF_ZONE_MODE", "act", create=True), \
                mock.patch.object(buff_zone, "bot_log"), \
                mock.patch.object(floors, "on_star_floor", return_value=True), \
                mock.patch.object(floor_buffs, "star_buffs_on", side_effect=lambda g: frozenset(shown)):
            self.assertEqual(run(1000.0), [])
            self.assertEqual(run(1010.0, "spawn"), [])
            # The super star starts while the other buff already runs.
            self.assertEqual(run(1020.0, "spawn", "super"), ["star buff started"])
            state.star_buff_seen_ts, state.star_buffs_seen = 1022.5, {"spawn": 1022.5, "super": 1022.5}
            self.assertEqual(run(1030.0, "spawn"), ["star buff ended"])
            self.assertEqual(state.star_buffs_seen, {"spawn": 1022.5})

    def test_the_park_ends_with_its_own_buff(self):
        state.floor_applied = floor_view.record("star_park")
        self.sees("spawn", "super")
        gray = np.zeros((10, 10), np.uint8)
        floors.S._buff_misses, floors.S._buff_miss_since, floors.S._buff_eval_ts = 0, 0.0, 0.0
        with self.strategy({"star_park"}, star_buffs=frozenset({"super"})), \
                mock.patch.object(s, "BUFF_ZONE_MODE", "act", create=True), \
                mock.patch.object(floor_buffs, "bot_log"), mock.patch("features.floor_auto.wake"), \
                mock.patch.object(floor_buffs, "star_buffs_on", return_value=frozenset({"spawn"})):
            hits = [floor_buffs.star_buff_end_detect(make_frame(None, gray=gray, ts=100.0 + 0.5 * k))
                    for k in range(4)]
        self.assertIn("star buff gone", hits[-1])
        self.assertEqual(set(state.star_buffs_seen), {"spawn"})


class StoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="activity-order-")
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "config/user_settings.json"
        self.path.parent.mkdir()
        for patch in (mock.patch.object(ps, "BASE_DIR", Path(folder.name)),
                      mock.patch.object(ps, "_warn"), mock.patch.object(ps, "_log_change"),
                      mock.patch.object(ps, "_log_owner"), mock.patch.object(ps, "sync_policy_switches")):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(ps._invalidate_store)

    def write(self, overrides, version=strategies.STORE_VERSION, active="deep"):
        self.path.write_text(json.dumps({"strategy": {
            "active": active, "version": version, "overrides": {active: overrides}}}), encoding="utf-8")
        ps._invalidate_store()

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["strategy"]

    def test_a_version_9_store_follows_stars_for_the_same_reasons(self):
        park, follow = "activities.star_park", "activities.star_follow"
        for name, was_park, was_follow in itertools.product(strategies.PRESET_NAMES, (False, True), (False, True)):
            with self.subTest(preset=name, park=was_park, follow=was_follow):
                self.write({park: was_park, follow: was_follow}, version=9, active=name)
                now = ps.current()
                self.assertEqual(("star_park" in now.activities, "star_follow" in now.activities),
                                 (was_park, was_follow))
                if was_park:
                    self.assertEqual(now.star_buffs, frozenset(strategies.STAR_BUFFS))
        for name in strategies.PRESET_NAMES:      # a preset without changes needs no translation
            self.assertEqual(strategies.stars_one_switch({}, name), {})

    def test_a_write_is_not_translated_twice(self):
        self.write({"activities.star_park": True, "activities.star_follow": True}, version=9)
        ps.set_field("activities.star_park", False, preset="deep")       # the switch off, Always kept
        self.assertEqual(self.saved()["version"], strategies.STORE_VERSION)
        ps._invalidate_store()
        self.assertFalse(activities.STAR_ACTIVITIES & ps.current().activities)

    def test_the_order_is_saved_per_strategy_and_shown_by_the_page(self):
        self.write({})
        order = ["activities.target_farm", "activities.star_park", "activities.hold", "activities.delve"]
        shown = ps.set_field(strategies.ORDER_FIELD, order, preset="deep")
        self.assertEqual([row["key"] for row in shown["layout"] if row["group"] == "activities"], order)
        self.assertEqual(self.saved()["overrides"]["deep"], {strategies.ORDER_FIELD: order})
        self.assertEqual(ps.current().order, ("target_farm", "star_park", "hold", "delve"))
        field = next(f for f in shown["fields"] if f["key"] == strategies.ORDER_FIELD)
        self.assertTrue(field["changed"])
        self.assertEqual(field["tag_names"]["activities.star_park"], "Follow stars")
        ps.set_field(strategies.ORDER_FIELD, list(strategies.DEFAULT_ORDER), preset="deep")
        self.assertEqual(self.saved()["overrides"], {"deep": {}} if "deep" in self.saved()["overrides"] else {})
        self.assertEqual(ps.current().order, activities.DEFAULT_ORDER)

    def test_an_order_names_every_activity_once(self):
        good = list(strategies.DEFAULT_ORDER)
        for bad in (good[:3], good + good[:1], good[:3] + ["buy.upgrades"], good[:3] + [3], "abc", None, {}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    strategies.check_field(strategies.ORDER_FIELD, bad)
                self.write({strategies.ORDER_FIELD: bad})                # a hand-edited file
                self.assertEqual(ps.current().order, activities.DEFAULT_ORDER)


if __name__ == "__main__":
    unittest.main()
