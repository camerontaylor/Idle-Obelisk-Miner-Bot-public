"""The Archaeology plan (config/arch_plan.py) and its enactment
(features/arch_actions.py): the plan file and its checks, the button geometry
on frames recorded 2026-12-25, the tap loops on a fake list that follows the
taps, and when the accrual tick is due."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from config import arch_plan  # noqa: E402
from features import arch_actions as act  # noqa: E402
from features import archaeology as arch  # noqa: E402

DATA = Path(__file__).resolve().parent / "data" / "archaeology"

GOOD = {"enabled": True, "split": {"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 23},
        "buys": [{"row": 22, "level": 8, "cost": {"currency": "epic", "amount": 68}},
                 {"row": 36, "level": 20, "note": "the mythic sink"}]}


class PlanTests(unittest.TestCase):
    def test_a_good_plan_passes(self):
        self.assertEqual(arch_plan.validate(GOOD), GOOD)

    def test_defaults_are_valid_and_inert(self):
        plan = arch_plan.with_defaults(arch_plan.validate(arch_plan.DEFAULT_PLAN))
        self.assertFalse(plan["enabled"])
        self.assertFalse(plan["allow_gems"])
        self.assertEqual(plan["buys"], [])
        self.assertIsNone(plan["split"])

    def test_unknown_row_is_refused(self):
        with self.assertRaisesRegex(ValueError, "unknown upgrade row"):
            arch_plan.validate({"buys": [{"row": 99, "level": 1}]})

    def test_level_above_the_cap_is_refused(self):
        with self.assertRaisesRegex(ValueError, "caps at 10"):
            arch_plan.validate({"buys": [{"row": 22, "level": 11}]})

    def test_a_row_listed_twice_is_refused(self):
        with self.assertRaisesRegex(ValueError, "listed twice"):
            arch_plan.validate({"buys": [{"row": 22, "level": 8}, {"row": 22, "level": 9}]})

    def test_gem_rows_need_the_authorisation(self):
        with self.assertRaisesRegex(ValueError, "allow_gems"):
            arch_plan.validate({"buys": [{"row": 3, "level": 8}]})
        arch_plan.validate({"allow_gems": True, "buys": [{"row": 3, "level": 8}]})

    def test_split_must_be_all_five_stats(self):
        with self.assertRaisesRegex(ValueError, "expected exactly"):
            arch_plan.validate({"split": {"Str": 1}})
        with self.assertRaisesRegex(ValueError, "whole number"):
            arch_plan.validate({"split": {"Str": 1, "Agi": 1, "Per": 1, "Int": 1, "Luck": -1}})
        arch_plan.validate({"split": None})

    def test_changing_only_the_remainder_changes_the_revision(self):
        """`due()` re-runs as soon as the revision moves. A field left out of
        it is a field whose change can wait up to max_interval_s - 12 hours -
        to be honoured (CodeRabbit on PR #263)."""
        five = {"Str": 1, "Agi": 1, "Per": 1, "Int": 1, "Luck": 1}
        base = {"split": five}
        self.assertNotEqual(arch_plan.revision(base),
                            arch_plan.revision({**base, "remainder": "Str"}))
        self.assertNotEqual(arch_plan.revision({**base, "remainder": "Str"}),
                            arch_plan.revision({**base, "remainder": "Agi"}))

    def test_the_revision_covers_every_field_that_changes_what_is_enacted(self):
        """A guard against the next field: anything the plan acts on has to be
        in `revision`, or changing it alone is silently deferred."""
        acted_on = set(arch_plan.FIELDS) - {"note", "updated_at", "max_buys_per_run"}
        five = {"Str": 1, "Agi": 1, "Per": 1, "Int": 1, "Luck": 1}
        base = {"split": five, "remainder": "Str"}
        alternatives = {"enabled": True, "dry_run": True, "allow_gems": True,
                        "split": {**five, "Str": 2}, "remainder": "Agi",
                        "buys": [{"row": 22, "level": 8}],
                        "min_interval_s": 999, "max_interval_s": 9999}
        for field in sorted(acted_on):
            self.assertNotEqual(arch_plan.revision(base),
                                arch_plan.revision({**base, field: alternatives[field]}),
                                f"{field} is not in revision()")

    def test_remainder_must_name_a_stat(self):
        five = {"Str": 1, "Agi": 1, "Per": 1, "Int": 1, "Luck": 1}
        with self.assertRaisesRegex(ValueError, "expected one of"):
            arch_plan.validate({"split": five, "remainder": "Strength"})
        with self.assertRaisesRegex(ValueError, "expected one of"):
            arch_plan.validate({"split": five, "remainder": 0})
        arch_plan.validate({"split": five, "remainder": "Luck"})
        arch_plan.validate({"split": five, "remainder": None})

    def test_a_remainder_needs_a_split_to_be_left_over_from(self):
        """Without a split the plan does not touch the stats at all, so the
        field would silently do nothing."""
        with self.assertRaisesRegex(ValueError, "no plan.split"):
            arch_plan.validate({"remainder": "Str"})

    def test_cost_is_checked(self):
        with self.assertRaisesRegex(ValueError, "currency"):
            arch_plan.validate({"buys": [{"row": 22, "level": 8,
                                          "cost": {"currency": "wood", "amount": 1}}]})
        with self.assertRaisesRegex(ValueError, "positive number"):
            arch_plan.validate({"buys": [{"row": 22, "level": 8,
                                          "cost": {"currency": "epic", "amount": 0}}]})

    def test_unknown_fields_are_named(self):
        with self.assertRaisesRegex(ValueError, "plan.wibble"):
            arch_plan.validate({"wibble": 1})
        with self.assertRaisesRegex(ValueError, r"buys\[0\].wibble"):
            arch_plan.validate({"buys": [{"row": 22, "level": 8, "wibble": 1}]})

    def test_intervals_must_agree(self):
        with self.assertRaisesRegex(ValueError, "min_interval_s"):
            arch_plan.validate({"min_interval_s": 7200, "max_interval_s": 3600})

    def test_revision_follows_what_is_asked_for_and_when(self):
        first = arch_plan.revision(GOOD)
        self.assertEqual(first, arch_plan.revision(dict(GOOD, note="a note")))
        self.assertNotEqual(first, arch_plan.revision(dict(GOOD, buys=[{"row": 22, "level": 9}])))
        # Arming a dry run or shortening an interval must make the plan due.
        self.assertNotEqual(first, arch_plan.revision(dict(GOOD, dry_run=True)))
        self.assertNotEqual(first, arch_plan.revision(dict(GOOD, min_interval_s=60)))
        self.assertNotEqual(first, arch_plan.revision(dict(GOOD, max_interval_s=3600)))


class PlanFileTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        arch_plan.PATH = str(Path(self._tmp.name) / "arch_plan.json")
        arch_plan._cache.update(stamp=None, plan=None, error="")

    def tearDown(self):
        arch_plan.PATH = None
        arch_plan._cache.update(stamp=None, plan=None, error="")
        self._tmp.cleanup()

    def test_save_and_load_round_trip(self):
        arch_plan.save(GOOD)
        loaded = arch_plan.load()
        self.assertEqual(loaded["buys"], GOOD["buys"])
        self.assertEqual(loaded["split"], GOOD["split"])
        self.assertIn("updated_at", loaded)
        self.assertEqual(arch_plan.error(), "")
        text = Path(arch_plan.PATH).read_text()
        self.assertIn('"help": "docs/ARCH_PLAN.md"', text)
        self.assertEqual(len([ln for ln in text.splitlines() if '"row"' in ln]), 2)

    def test_no_file_means_the_defaults(self):
        self.assertEqual(arch_plan.load(), arch_plan.validate(arch_plan.DEFAULT_PLAN))

    def test_a_broken_file_keeps_the_last_good_plan(self):
        arch_plan.save(GOOD)
        Path(arch_plan.PATH).write_text('{"plan": {"buys": [{"row": 99, "level": 1}]}}')
        self.assertEqual(arch_plan.load()["buys"], GOOD["buys"])
        self.assertIn("unknown upgrade row", arch_plan.error())

    def test_update_is_refused_while_the_file_is_broken(self):
        arch_plan.save(GOOD)
        Path(arch_plan.PATH).write_text("not json")
        with self.assertRaises(ValueError):
            arch_plan.update({"enabled": False})

    def test_update_sets_and_clears_fields(self):
        arch_plan.save(GOOD)
        arch_plan.update({"enabled": False, "note": "later"})
        self.assertFalse(arch_plan.current()["enabled"])
        arch_plan.update({"note": None})
        self.assertEqual(arch_plan.current()["note"], "")
        arch_plan.update({"split": None})
        self.assertIsNone(arch_plan.current()["split"])


class ButtonTests(unittest.TestCase):
    """The lit test on the frames of 2026-12-25 (read 07:50): 124 common,
    72.37 rare, 144 epic, 43.04 legendary, 0.29 mythic, 6 gems."""

    @classmethod
    def setUpClass(cls):
        cls.list_frame = cv2.imread(str(DATA / "upgrades_buy_mixed.png"))
        cls.top_frame = cv2.imread(str(DATA / "stats_top_2026-12-25.png"))
        assert cls.list_frame is not None and cls.top_frame is not None

    def test_affordable_rows_are_lit(self):
        # row 20 cost 193.22 epic (have 144), 21 159.74 epic, 28 43.34 legendary (have 43.04)
        # -> dark; row 22 18.66 epic, 29 9 legendary, 30 12 legendary -> lit.
        lit = {}
        for r in arch.read_rows(self.list_frame):
            if r.get("row") is not None:
                lit[r["row"]] = act.buy_lit(self.list_frame, r["top"])
        self.assertEqual(lit, {20: False, 21: False, 22: True, 28: False, 29: True, 30: True})

    def test_the_buy_point_is_inside_the_button(self):
        for r in arch.read_rows(self.list_frame):
            x1, y1, x2, y2 = act.buy_box(r["top"])
            self.assertTrue(x1 < act.BUY_X < x2, r)
            self.assertTrue(y1 < r["top"] + act.BUY_DY < y2, r)

    def test_stat_buttons_are_lit_only_when_they_do_something(self):
        top = arch.stat_points_top(self.top_frame)
        split, unspent, _failed = arch.read_split(self.top_frame)
        self.assertEqual((split, unspent), ({"Str": 20, "Agi": 2, "Per": 3, "Int": 0, "Luck": 25}, 0))
        minus = [act.stat_button_lit(self.top_frame, top, i, plus=False) for i in range(5)]
        plus = [act.stat_button_lit(self.top_frame, top, i, plus=True) for i in range(5)]
        self.assertEqual(minus, [True, True, True, False, True])    # Intellect is at 0
        self.assertEqual(plus, [False] * 5)                         # no unspent points


class FakeList:
    """A list that follows the taps: stat values and row levels change as the
    real screens do, including a row vanishing once it is maxed."""

    STAT_TOP = 235

    def __init__(self, split=None, unspent=0, rows=None, affordable=None, dead_minus=(),
                 stuck_rows=(), stuck_stats=(), locked_stage=None, unidentified=0):
        self.split = dict(split or {"Str": 20, "Agi": 2, "Per": 3, "Int": 0, "Luck": 25})
        self.unspent = unspent
        self.rows = dict(rows or {})            # row -> [level, cap]
        self.affordable = set(self.rows) if affordable is None else set(affordable)
        self.dead_minus, self.stuck_rows, self.stuck_stats = set(dead_minus), set(stuck_rows), set(stuck_stats)
        self.taps, self.swipes, self.scrolled, self.names = [], [], 0, []
        self.list_visible = True  # False = something is over the Upgrades list
        self.min_hold_ms = None  # the game ignores a press shorter than this
        self.holds = []
        self.poor_at = None      # the balance runs out at this level
        self.hide_level = False  # the level box cannot be read
        self.leave_after = None  # the list is left after this many buys
        self.bought = 0
        # The real reader appends a locked row as {"top", "locked_stage",
        # "text"} with NO "row" key, and an unidentified one with row None.
        self.locked_stage = locked_stage
        self.unidentified = unidentified

    # --- what the readers see
    def screen(self):
        """A real frame, so the diagnostics write real PNGs."""
        return np.zeros((1600, 900, 3), dtype=np.uint8)

    def read_split(self, _img):
        return dict(self.split), self.unspent, []

    def read_rows(self, _img):
        out, top = [], 300
        for row in sorted(self.rows):
            level, cap = self.rows[row]
            if level >= cap:
                continue                        # the game hides a maxed row
            out.append({"top": top, "row": row, "level": None if self.hide_level else level,
                        "max": cap, "kind": "fragment"})
            top += 190
        for _ in range(self.unidentified):
            out.append({"top": top, "row": None, "level": 0, "max": 20,
                        "kind": "fragment", "text": "something new", "tentative": False})
            top += 190
        if self.locked_stage is not None:
            out.append({"top": top, "locked_stage": self.locked_stage,
                        "text": f"Highest Stage {self.locked_stage} To Unlock"})
            top += 190
        return out

    def buy_lit(self, _img, top):
        for r in self.read_rows(None):
            if r["top"] == top:
                if self.poor_at is not None and self.rows[r["row"]][0] >= self.poor_at:
                    return False
                return r["row"] in self.affordable
        raise AssertionError(f"lit test on a panel that is not there: {top}")

    def stat_button_lit(self, _img, _top, index, plus):
        key = arch.STAT_KEYS[index]
        if plus:
            return self.unspent > 0
        return self.split[key] > 0 and key not in self.dead_minus

    # --- what the taps do
    def tap(self, x, y, hold_ms=None, name=None):
        self.names.append(name)
        self.taps.append((int(x), int(y)))
        self.holds.append((int(x), int(y), hold_ms))
        if self.min_hold_ms is not None and (hold_ms or 0) < self.min_hold_ms and x == act.BUY_X:
            return
        if x in (act.MINUS_X, act.PLUS_X):
            index = (y - act.STAT_BUTTON_DY - self.STAT_TOP) // act.STAT_PITCH
            key = arch.STAT_KEYS[int(index)]
            if key in self.stuck_stats:
                return
            if x == act.MINUS_X and self.split[key] > 0:
                self.split[key] -= 1
                self.unspent += 1
            elif x == act.PLUS_X and self.unspent > 0:
                self.split[key] += 1
                self.unspent -= 1
            return
        if x == act.BUY_X:
            for r in self.read_rows(None):
                if r["top"] + act.BUY_DY == y:
                    if r["row"] in self.stuck_rows or r["row"] not in self.affordable:
                        return
                    self.rows[r["row"]][0] += 1
                    self.bought += 1
                    return
            raise AssertionError(f"buy tap on a panel that is not there: {(x, y)}")
        raise AssertionError(f"unexpected tap {(x, y)}")

    def swipe(self, direction, area, distance, ms):
        self.swipes.append(direction)
        self.scrolled += 1

    # --- the patches the actuator needs
    def patches(self):
        return [
            mock.patch.object(arch, "read_split", self.read_split),
            mock.patch.object(arch, "read_rows", self.read_rows),
            mock.patch.object(arch, "stat_points_top", lambda _i: self.STAT_TOP),
            mock.patch.object(arch, "_on_arch",
                              lambda _i: self.leave_after is None or self.bought < self.leave_after),
            mock.patch.object(arch, "popup_open", lambda _i: False),
            mock.patch.object(arch, "_upgrades_visible", lambda _i: self.list_visible),
            mock.patch.object(arch, "_signature", lambda _i: tuple(sorted(self.rows)) + (self.scrolled,)),
            mock.patch.object(arch, "_settled", lambda s, _sl, _c=None: s()),
            mock.patch.object(arch, "_scroll_to_top", lambda s, *a, **k: s()),
            mock.patch.object(act, "buy_lit", self.buy_lit),
            mock.patch.object(act, "stat_button_lit", self.stat_button_lit),
        ]


class _Fake(unittest.TestCase):
    def run_with(self, game, work):
        for patch in game.patches():
            patch.start()
            self.addCleanup(patch.stop)
        self.logs = []
        return work(lambda m: self.logs.append(m))


class SplitTests(_Fake):
    def apply(self, game, target, **kw):
        return self.run_with(game, lambda log: act.apply_split(
            game.screen, game.tap, lambda _s: None, target, log, **kw))

    def test_points_are_freed_before_they_are_spent(self):
        game = FakeList()
        target = {"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 23}
        record = self.apply(game, target)
        self.assertEqual(game.split, target)
        self.assertEqual(record["after"], target)
        self.assertEqual(record["failed"], [])
        self.assertTrue(record["changed"])
        self.assertEqual(record["taps"], 12)        # 2 + 2 + 2 down, 6 up
        first_plus = next(i for i, (x, _y) in enumerate(game.taps) if x == act.PLUS_X)
        self.assertTrue(all(x == act.MINUS_X for x, _y in game.taps[:first_plus]))

    def test_the_stat_taps_run_in_a_scope_the_stuck_guard_ignores(self):
        # One tap per point means a long move is many taps on one button, and
        # the click-loop detector fired on exactly that twice on 2026-12-26
        # (click_loop:arch_apply@180,780, 12 of the last 15 taps).
        from core import stuck_guard
        game, seen = FakeList(), []
        tap = game.tap

        def watched_tap(x, y, *a, **kw):
            seen.append(stuck_guard.current_scope())
            return tap(x, y, *a, **kw)

        game.tap = watched_tap
        self.apply(game, {"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 23})
        self.assertTrue(seen, "no taps were made")
        self.assertEqual(set(seen), {"arch_split"})
        self.assertIn("arch_split", stuck_guard.EXCLUDED_SCOPES)

    def test_the_scope_is_left_behind_when_the_split_is_done(self):
        from core import stuck_guard
        before = stuck_guard.current_scope()
        self.apply(FakeList(), {"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 23})
        self.assertEqual(stuck_guard.current_scope(), before)

    def test_a_plan_needing_more_points_than_the_account_has_is_refused(self):
        game = FakeList()
        record = self.apply(game, {"Str": 30, "Agi": 8, "Per": 1, "Int": 0, "Luck": 23})
        self.assertEqual(game.taps, [])
        self.assertIn("the account has 50", record["skipped"])

    def test_nothing_to_do(self):
        game = FakeList()
        record = self.apply(game, dict(game.split))
        self.assertEqual(game.taps, [])
        self.assertEqual(record["skipped"], "already set")

    def test_a_dark_minus_stops_that_stat(self):
        game = FakeList(dead_minus={"Str"})
        record = self.apply(game, {"Str": 18, "Agi": 2, "Per": 3, "Int": 0, "Luck": 25})
        self.assertEqual(game.taps, [])
        self.assertIn("minus button is dark", record["failed"][0])

    def test_a_tap_that_changes_nothing_stops_after_one(self):
        game = FakeList(stuck_stats={"Str"})
        record = self.apply(game, {"Str": 18, "Agi": 2, "Per": 3, "Int": 0, "Luck": 25})
        self.assertEqual(len(game.taps), 1)
        self.assertIn("changed nothing", record["failed"][0])

    def test_dry_run_taps_nothing(self):
        game = FakeList()
        target = {"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 23}
        record = self.apply(game, target, dry_run=True)
        self.assertEqual(game.taps, [])
        self.assertEqual(record["skipped"], "dry run")
        self.assertEqual(game.split, FakeList().split)

    def test_the_stat_points_line_must_be_at_the_top(self):
        game = FakeList()
        game.STAT_TOP = 900         # the list has scrolled away from the stat panels
        with self.assertRaises(act.ApplyError):
            self.apply(game, {"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 23})


class RemainderTests(_Fake):
    """A plan's split is absolute; the account's point total is not. The
    remainder stat is where every point the split does not name goes (owner
    2026-12-28: a level-up had just granted a point, which the split would
    have left unspent, and a point put into Strength by hand, which the split
    would have tapped straight back out)."""

    PLAN = {"Str": 20, "Agi": 2, "Per": 3, "Int": 0, "Luck": 25}     # 50 points

    def apply(self, game, target, **kw):
        return self.run_with(game, lambda log: act.apply_split(
            game.screen, game.tap, lambda _s: None, target, log, **kw))

    def test_a_level_ups_unspent_point_is_spent_on_the_remainder(self):
        game = FakeList(split=dict(self.PLAN), unspent=1)
        record = self.apply(game, dict(self.PLAN), remainder="Str")
        self.assertEqual(game.split["Str"], 21)
        self.assertEqual(game.unspent, 0)               # nothing left over
        self.assertEqual(record["taps"], 1)
        self.assertEqual(record["spare"], 1)
        self.assertEqual(record["failed"], [])

    def test_several_spare_points_all_land_on_the_remainder(self):
        game = FakeList(split=dict(self.PLAN), unspent=3)
        self.apply(game, dict(self.PLAN), remainder="Luck")
        self.assertEqual(game.split["Luck"], 28)
        self.assertEqual(game.unspent, 0)

    def test_a_point_the_owner_put_on_the_remainder_is_left_alone(self):
        """The owner's own words: "I just added a new stat point from a level
        to str ... That shouldn't be removed." Without the remainder the plan
        reads Str 21 against a target of 20 and taps it out."""
        game = FakeList(split={**self.PLAN, "Str": 21}, unspent=0)
        record = self.apply(game, dict(self.PLAN), remainder="Str")
        self.assertEqual(record["skipped"], "already set")
        self.assertEqual(record["taps"], 0)
        self.assertEqual(game.split["Str"], 21)

    def test_a_point_put_on_another_stat_is_moved_not_lost(self):
        """The owner was "guessing between that and agi". A point on the stat
        the plan did not choose is moved to the remainder - still spent, and
        now where the plan wants it."""
        game = FakeList(split={**self.PLAN, "Agi": 3}, unspent=0)
        record = self.apply(game, dict(self.PLAN), remainder="Str")
        self.assertEqual(game.split, {**self.PLAN, "Str": 21})
        self.assertEqual(game.unspent, 0)
        self.assertEqual(record["taps"], 2)             # one down on Agi, one up on Str
        self.assertEqual(record["failed"], [])

    def test_without_a_remainder_the_spare_point_stays_unspent(self):
        """The behaviour before this field, kept for a plan that does not set
        one: the split is the whole truth."""
        game = FakeList(split=dict(self.PLAN), unspent=1)
        record = self.apply(game, dict(self.PLAN))
        self.assertEqual(record["skipped"], "already set")
        self.assertEqual(game.unspent, 1)
        self.assertNotIn("spare", record)

    def test_the_record_keeps_what_the_plan_asked_for(self):
        game = FakeList(split=dict(self.PLAN), unspent=2)
        record = self.apply(game, dict(self.PLAN), remainder="Str")
        self.assertEqual(record["asked"], self.PLAN)
        self.assertEqual(record["target"], {**self.PLAN, "Str": 22})
        self.assertEqual(record["remainder"], "Str")

    def test_a_split_that_wants_more_points_than_there_are_still_reports(self):
        """A remainder only ever adds points. A shortfall is still a
        shortfall, and must not be hidden by it."""
        game = FakeList(split=dict(self.PLAN), unspent=0)
        big = {**self.PLAN, "Int": 40}
        record = self.apply(game, big, remainder="Str")
        self.assertIn("the account has 50", record["skipped"])
        self.assertEqual(record["taps"], 0)

    def test_with_remainder_is_pure(self):
        """It is called on the plan's own dict every run; it must not edit it."""
        plan = dict(self.PLAN)
        out = act.with_remainder(plan, 53, "Str")
        self.assertEqual(plan, self.PLAN)
        self.assertEqual(out["Str"], 23)
        self.assertEqual(sum(out.values()), 53)
        # No remainder, and a shortfall, both give the target back unchanged.
        self.assertEqual(act.with_remainder(plan, 53, None), self.PLAN)
        self.assertEqual(act.with_remainder(plan, 40, "Str"), self.PLAN)


class StaleLadderTests(unittest.TestCase):
    """A plan's `amount` covers the whole ladder it was written for. After a
    partial buy `to_go` shrinks but `amount` does not, so without
    `from_level` the same total is spread over fewer levels and every
    remaining level is priced too high (CRQ on PR #188). The error is in the
    safe direction - it delays a buy, never mis-buys - which is why it sat
    unnoticed."""

    def test_the_stale_ladder_nearly_doubles_the_next_level(self):
        # row 30: 1040 legendary for levels 16-20, three already bought
        full = act.level_costs(1040, 5, 1.2)
        self.assertEqual([round(x) for x in full], [140, 168, 201, 241, 290])
        stale = act.level_costs(1040, 2, 1.2)
        self.assertEqual([round(x) for x in stale], [473, 567])
        fixed = act.level_costs(1040, 2, 1.2, 15, 20)
        self.assertEqual([round(x) for x in fixed], [241, 290])
        # the fixed ladder is the tail of the original, to the last decimal
        self.assertEqual(fixed, full[3:])

    def test_a_whole_ladder_is_unchanged(self):
        self.assertEqual(act.level_costs(1040, 5, 1.2, 15, 20),
                         act.level_costs(1040, 5, 1.2))

    def test_a_from_level_that_cannot_be_true_is_ignored(self):
        # from_level at or above the target, or a plan claiming fewer levels
        # than are actually left: fall back rather than return a short ladder
        for frm, to in ((20, 20), (21, 20), (19, 20)):
            got = act.level_costs(1040, 5, 1.2, frm, to)
            self.assertEqual(len(got), 5, (frm, to))
            self.assertEqual(got, act.level_costs(1040, 5, 1.2), (frm, to))

    def test_the_allocator_takes_the_third_cost_field_and_lives_without_it(self):
        # 241 is the real price of level 19; the stale estimate says 473
        pocket = {"legendary": 250.0}
        with_from = act.allocate({30: 20}, [30], {30: (18, 20, True)}, 25,
                                          {30: ("legendary", 1040.0, 15)}, pocket)[0]
        without = act.allocate({30: 20}, [30], {30: (18, 20, True)}, 25,
                                        {30: ("legendary", 1040.0)}, pocket)[0]
        self.assertEqual(with_from.get(30), 1)      # affords the next level
        self.assertNotEqual(without.get(30), 1)     # over-priced, so it waits


class BuyTests(_Fake):
    def apply(self, game, wanted, **kw):
        return self.run_with(game, lambda log: act.apply_buys(
            game.screen, game.tap, game.swipe, lambda _s: None, wanted, log, **kw))

    def test_allocation_follows_the_plan_order(self):
        found = {22: (5, 10, True), 29: (0, 10, True), 20: (16, 25, False)}
        allowance, why = act.allocate({22: 8, 29: 3, 20: 20, 36: 5}, [29, 22, 20, 36], found, 4)
        self.assertEqual(allowance, {29: 3, 22: 1})
        self.assertEqual(why, {20: "cost not affordable", 36: "row not found in the list"})

    def test_the_fragments_are_reserved_in_plan_order(self):
        # The 2026-12-25 21:22 run: row 20 was last in the plan but first on
        # screen, and its one level spent the epic row 21 needed to max out.
        found = {20: (23, 25, True), 21: (19, 20, True), 22: (6, 10, True)}
        wanted = {22: 10, 21: 20, 20: 25}
        costs = {22: ("epic", 122.0), 21: ("epic", 160.0), 20: ("epic", 510.0)}
        balances = {"epic": 308.0}
        allowance, why = act.allocate(wanted, [22, 21, 20], found, 25, costs, balances)
        self.assertEqual(allowance, {22: 4, 21: 1})
        self.assertEqual(why, {20: "the fragments are spoken for by a row higher up the plan"})

    def test_a_row_gets_the_levels_its_purse_can_cover(self):
        found = {30: (0, 20, True)}
        allowance, why = act.allocate({30: 3}, [30], found, 25,
                                      {30: ("legendary", 45.0)}, {"legendary": 31.0})
        self.assertEqual(allowance, {30: 2})        # 12.4 + 14.8 fits in 31
        self.assertEqual(why, {})

    def test_mythic_is_read_from_the_header_slot(self):
        # read_header names the fifth tier slot5, so a plain lookup read 0 and
        # the gate believed a mythic row could never be afforded.
        self.assertEqual(act.have({"slot5": 46.41}, "mythic"), 46.41)
        self.assertIsNone(act.have({"slot5": 46.41}, "gems"))
        found = {36: (3, 20, True)}
        allowance, _why = act.allocate({36: 6}, [36], found, 25,
                                       {36: ("mythic", 38.0)}, {"slot5": 46.41})
        self.assertEqual(allowance, {36: 3})

    def test_the_cost_of_a_level_follows_the_ladder_not_the_average(self):
        # A plan gives one amount for the whole ladder, but a level costs 1.2x
        # the one before it. Splitting evenly asked 208 legendary for row 30's
        # next level when it really costs 140, so the row was refused at 123
        # on 2026-12-26 02:35 with its button nearly lit.
        ladder = act.level_costs(1040.0, 5, act.COST_GROWTH)
        self.assertEqual([round(c) for c in ladder], [140, 168, 201, 241, 290])
        self.assertAlmostEqual(sum(ladder), 1040.0, places=6)
        for before, after in zip(ladder, ladder[1:]):
            self.assertAlmostEqual(after / before, act.COST_GROWTH, places=9)

    def test_a_gem_row_climbs_more_slowly_than_a_fragment_row(self):
        self.assertEqual(act.growth(36), act.COST_GROWTH)
        self.assertEqual(act.growth(3), act.GEM_COST_GROWTH)
        self.assertEqual(act.growth(99999), act.COST_GROWTH)   # unknown: the steeper one
        ladder = act.level_costs(100.0, 4, act.GEM_COST_GROWTH)
        self.assertAlmostEqual(sum(ladder), 100.0, places=6)
        self.assertAlmostEqual(ladder[1] / ladder[0], 1.05, places=9)

    def test_a_single_level_ladder_is_the_whole_amount(self):
        self.assertEqual(act.level_costs(779.0, 1, act.COST_GROWTH), [779.0])
        self.assertEqual(act.level_costs(10.0, 0, act.COST_GROWTH), [])
        self.assertEqual(act.level_costs(90.0, 3, 1.0), [30.0, 30.0, 30.0])

    def test_levels_are_counted_off_the_cheap_end_of_the_ladder(self):
        ladder = [140.0, 168.0, 201.0]
        self.assertEqual(act.affordable_levels(ladder, 0.0), (0, 0.0))
        self.assertEqual(act.affordable_levels(ladder, 139.0), (0, 0.0))
        self.assertEqual(act.affordable_levels(ladder, 140.0), (1, 140.0))
        self.assertEqual(act.affordable_levels(ladder, 307.0), (1, 140.0))
        self.assertEqual(act.affordable_levels(ladder, 308.0), (2, 308.0))

    def test_an_exact_fit_is_affordable_despite_the_float_error(self):
        # level_costs builds the ladder by multiplication, so three levels for
        # 90 sum to 90.00000000000001 and a strict test refused the third on a
        # pocket of exactly 90 - a regression against the even split, which
        # allowed it (CodeRabbit on PR #178).
        ladder = act.level_costs(90.0, 3, act.COST_GROWTH)
        self.assertGreater(sum(ladder), 90.0)          # the error is real
        self.assertEqual(act.affordable_levels(ladder, 90.0)[0], 3)
        self.assertEqual(act.affordable_levels(ladder, 90.01)[0], 3)
        self.assertEqual(act.affordable_levels(ladder, 89.99)[0], 2)
        # A pocket genuinely short of the first level is still refused.
        self.assertEqual(act.affordable_levels(ladder, ladder[0] * 0.999)[0], 0)

    def test_the_row_the_even_split_held_back_is_now_allowed(self):
        # The live row 30 (15 -> 20, 1040 legendary). The even split reserved
        # 208 a level, so 140 in the purse bought nothing; the real level 16
        # costs 139.8.
        found = {30: (15, 20, True)}
        wanted, costs = {30: 20}, {30: ("legendary", 1040.0)}
        held, _why = act.allocate(wanted, [30], found, 25, costs, {"legendary": 123.0})
        self.assertEqual(held, {})                  # 123 is short of 139.8
        allowed, why = act.allocate(wanted, [30], found, 25, costs, {"legendary": 140.0})
        self.assertEqual(allowed, {30: 1})
        self.assertEqual(why, {})
        self.assertLess(140.0, 1040.0 / 5)          # the even split refused this

    def test_a_long_ladder_is_where_the_even_split_hurt_most(self):
        # Row 36 (12 -> 20, 779 mythic): 8 levels, so the average overstated
        # the next level by 2.1x (97.4 against 47.2).
        found = {36: (12, 20, True)}
        allowance, _why = act.allocate({36: 20}, [36], found, 25,
                                       {36: ("mythic", 779.0)}, {"slot5": 50.0})
        self.assertEqual(allowance, {36: 1})

    def test_an_unknown_purse_does_not_block_a_row(self):
        found = {22: (5, 10, True)}
        allowance, why = act.allocate({22: 6}, [22], found, 25,
                                      {22: ("gems", 400.0)}, {"epic": 10.0})
        self.assertEqual(allowance, {22: 1})
        self.assertEqual(why, {})

    def test_a_locked_row_in_the_list_does_not_abort_the_run(self):
        # Live 2026-12-25 23:08: "aborted: KeyError: 'row'". read_rows gives a
        # locked row no "row" key at all, and both passes indexed it. It had
        # stayed hidden because the walk used to stop at the last affordable
        # planned row; once a planned row below got no allowance the walk ran
        # to the bottom of the list and met the locked row.
        game = FakeList(rows={22: [5, 10], 36: [3, 20]}, affordable={22},
                        locked_stage=40, unidentified=2)
        out = self.apply(game, {22: 6, 36: 6})
        self.assertEqual(game.rows[22], [6, 10])
        self.assertEqual([(r["row"], r["bought"]) for r in out], [(22, 1), (36, 0)])

    def test_a_locked_row_is_skipped_by_the_no_tap_scan(self):
        game = FakeList(rows={22: [5, 10]}, locked_stage=40, unidentified=1)
        found = self.run_with(game, lambda _log: act.scan_rows(
            game.screen, game.swipe, lambda _s: None, {22: 10}))
        self.assertEqual(found, {22: (5, 10, True)})

    def test_rows_are_bought_up_to_the_planned_level(self):
        game = FakeList(rows={22: [5, 10], 29: [0, 10]})
        out = self.apply(game, {22: 8, 29: 3})
        self.assertEqual(game.rows, {22: [8, 10], 29: [3, 10]})
        self.assertEqual([(r["row"], r["bought"]) for r in out], [(22, 3), (29, 3)])

    def test_a_row_that_cannot_be_afforded_is_left_alone(self):
        game = FakeList(rows={20: [16, 25], 22: [5, 10]}, affordable={22})
        out = self.apply(game, {20: 20, 22: 6})
        self.assertEqual(game.rows[20], [16, 25])
        self.assertEqual([r["stopped"] for r in out if r["row"] == 20], ["cost not affordable"])
        self.assertEqual(game.rows[22], [6, 10])

    def test_a_buy_that_does_not_take_stops_that_row(self):
        game = FakeList(rows={22: [5, 10]}, stuck_rows={22})
        out = self.apply(game, {22: 8})
        # Two presses at most: the normal one, then the longer one the first
        # live run showed is worth trying (2026-12-25).
        self.assertEqual(len(game.taps), 2)
        self.assertIn("changed nothing", out[0]["stopped"])

    def test_the_first_press_is_the_hold_the_game_needs(self):
        # Live 2026-12-25: the buy buttons ignore the adb minimum, so the
        # proven 320 ms is the first press and nothing is wasted on a short one.
        game = FakeList(rows={22: [5, 10]})
        game.min_hold_ms = 200          # the game ignores a short press
        out = self.apply(game, {22: 6})
        self.assertEqual(game.rows[22], [6, 10])
        self.assertEqual(out[0]["bought"], 1)
        self.assertEqual([h for _x, _y, h in game.holds], [act.BUY_HOLD_MS])

    def test_the_second_press_is_longer_still_and_can_take(self):
        game = FakeList(rows={22: [5, 10]})
        game.min_hold_ms = act.BUY_HOLD_MS + 1      # even the proven hold is too short
        out = self.apply(game, {22: 6})
        self.assertEqual(game.rows[22], [6, 10])
        self.assertEqual(out[0]["bought"], 1)
        self.assertEqual([h for _x, _y, h in game.holds],
                         [act.BUY_HOLD_MS, act.BUY_RETRY_HOLD_MS])
        self.assertGreater(act.BUY_RETRY_HOLD_MS, act.BUY_HOLD_MS)

    def test_frames_are_kept_when_a_buy_does_not_take(self):
        game = FakeList(rows={22: [5, 10]}, stuck_rows={22})
        with tempfile.TemporaryDirectory() as folder:
            self.apply(game, {22: 8}, out_dir=folder)
            sets = list((Path(folder) / "apply_frames").iterdir())
            self.assertEqual(len(sets), 1)
            note = json.loads((sets[0] / "note.json").read_text())
            pngs = sorted(p.name for p in sets[0].glob("*.png"))
        self.assertIn("row 22", note["note"])
        # The frames of both attempts are on disk, not just named in the note.
        self.assertTrue(any(n.startswith("row22_before") for n in pngs), pngs)
        self.assertTrue(any("try1" in n for n in pngs), pngs)
        self.assertTrue(any("try2" in n for n in pngs), pngs)
        self.assertEqual(sorted(note["frames"]), sorted(n[:-4] for n in pngs))

    def test_the_frames_of_a_successful_longer_press_are_kept(self):
        game = FakeList(rows={22: [5, 10]})
        game.min_hold_ms = act.BUY_HOLD_MS + 1
        with tempfile.TemporaryDirectory() as folder:
            out = self.apply(game, {22: 6}, out_dir=folder)
            sets = list((Path(folder) / "apply_frames").iterdir())
            note = json.loads((sets[0] / "note.json").read_text())
        self.assertEqual(out[0]["bought"], 1)
        self.assertIn(f"{act.BUY_RETRY_HOLD_MS} ms press bought", note["note"])

    def test_a_press_that_opens_something_stops_the_run(self):
        game = FakeList(rows={22: [5, 10]})

        def tap_opens(x, y, hold_ms=None, name=None):
            game.taps.append((int(x), int(y)))
            game.list_visible = False       # a dialog the reader does not know
        game.tap = tap_opens
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(act.ApplyError, "left the Archaeology"):
                self.apply(game, {22: 8}, out_dir=folder)
            note = json.loads(next((Path(folder) / "apply_frames").iterdir()).joinpath("note.json").read_text())
        self.assertEqual(len(game.taps), 1)          # it does not press on across the dialog
        self.assertIn("not the Upgrades list", note["note"])

    def test_the_buy_tap_is_named_for_the_stuck_guard(self):
        game = FakeList(rows={22: [5, 10]})
        self.apply(game, {22: 6})
        self.assertEqual(game.names[-1], "arch_buy_row22")

    def test_the_run_budget_is_kept(self):
        game = FakeList(rows={22: [0, 10]})
        out = self.apply(game, {22: 10}, max_buys=4)
        self.assertEqual(game.rows[22], [4, 10])
        self.assertIsNone(out[0]["stopped"])

    def test_the_budget_goes_to_the_plan_order_not_the_screen_order(self):
        # row 22 is higher up the list, but the plan asks for 29 first.
        game = FakeList(rows={22: [5, 10], 29: [0, 10]})
        out = self.apply(game, {22: 8, 29: 3}, max_buys=1, order=[29, 22])
        self.assertEqual(game.rows, {22: [5, 10], 29: [1, 10]})
        self.assertEqual({r["row"]: r["stopped"] for r in out}[22], "run budget spent")

    def test_a_row_whose_fragments_run_out_while_buying_stops(self):
        game = FakeList(rows={22: [5, 10]})
        game.poor_at = 7                # the balance runs out after two levels
        out = self.apply(game, {22: 10})
        self.assertEqual(game.rows[22], [7, 10])
        self.assertEqual(out[0]["stopped"], "cost not affordable")

    def test_a_row_still_on_screen_with_an_unreadable_level_is_not_counted(self):
        game = FakeList(rows={22: [9, 10]}, stuck_rows={22})
        game.hide_level = True          # the level box cannot be read
        out = self.apply(game, {22: 10})
        self.assertEqual(out[0]["bought"], 0)

    def test_what_was_bought_survives_an_abort(self):
        game = FakeList(rows={22: [5, 10]})
        game.leave_after = 2            # the list is gone after two buys
        records = {}
        with self.assertRaises(act.ApplyError):
            self.run_with(game, lambda log: act.apply_buys(
                game.screen, game.tap, game.swipe, lambda _s: None, {22: 10}, log,
                records=records))
        # The second tap's level was never confirmed, so it is not counted;
        # what the first tap did survives the abort.
        self.assertEqual(records[22]["bought"], 1)

    def test_a_row_maxed_by_the_last_buy_counts_as_bought(self):
        game = FakeList(rows={22: [9, 10]})
        out = self.apply(game, {22: 10})
        self.assertEqual(game.rows[22], [10, 10])       # the row is hidden from now on
        self.assertEqual(out[0]["bought"], 1)

    def test_a_row_that_is_not_in_the_list_is_reported(self):
        game = FakeList(rows={22: [5, 10]})
        out = self.apply(game, {36: 20})
        self.assertEqual(game.taps, [])
        self.assertEqual(out[0]["stopped"], "row not found in the list")

    def test_dry_run_taps_nothing(self):
        game = FakeList(rows={22: [5, 10]})
        out = self.apply(game, {22: 8}, dry_run=True)
        self.assertEqual(game.taps, [])
        self.assertEqual(game.rows[22], [5, 10])
        self.assertEqual(out[0]["stopped"], "dry run")

    def test_the_list_is_only_scrolled_while_rows_are_missing(self):
        game = FakeList(rows={22: [5, 10]})
        self.apply(game, {22: 8})
        self.assertEqual(game.swipes, [])


# save() names its files from the wall clock and both save() and baseline()
# only ever look at apply_2*.json, so a record written at epoch 1000 lands in
# 1970 and no scan can see it.
EPOCH = 1798200000              # 2026-12-26


class DueTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)
        # due() consults run_tracker.prestiged_at() on EVERY path, including
        # the two that return True unconditionally, so without this these
        # tests depend on whether the machine has temp/run_tracker.json. CI
        # has none and the real tracker answers 0.0, which is why CI cannot
        # see the difference; the live saturn checkout answers with a real
        # prestige time and these go red (review of PR #175). Patched at the
        # class level so a new test here cannot acquire the dependency by
        # forgetting. PrestigeGuardTests is where the guard itself is tested.
        from features import run_tracker
        quiet = mock.patch.object(run_tracker, "prestiged_at", lambda: 0.0)
        quiet.start()
        self.addCleanup(quiet.stop)

    def tearDown(self):
        self._tmp.cleanup()

    def plan(self, **kw):
        return arch_plan.with_defaults(dict(GOOD, **kw))

    def test_an_affordable_row_means_the_shortest_wait(self):
        plan = self.plan()
        result = {"ts": 1000, "balances": {"epic": 100}, "buys": [{"row": 22, "from": 5, "bought": 0}]}
        when, why = act.next_due(plan, result, None, 1000)
        self.assertEqual(when, 1000 + plan["min_interval_s"])
        self.assertIn("affordable now", why)

    def test_the_wait_comes_from_the_measured_income(self):
        plan = self.plan(min_interval_s=60)
        prev = {"ts": 0, "balances": {"epic": 8}}
        result = {"ts": 3600, "balances": {"epic": 44}, "buys": [{"row": 22, "from": 5, "bought": 0}]}
        when, why = act.next_due(plan, result, prev, 3600)
        self.assertAlmostEqual(when - 3600, (68 - 44) / (36 / 3600), places=0)
        self.assertIn("36/h", why)

    def test_without_income_it_falls_back_to_an_hour(self):
        plan = self.plan(min_interval_s=60)
        result = {"ts": 100, "balances": {"epic": 1}, "buys": [{"row": 22, "from": 5, "bought": 0}]}
        when, _why = act.next_due(plan, result, None, 100)
        self.assertEqual(when, 100 + 3600)

    def test_a_finished_plan_waits_the_longest(self):
        plan = self.plan(buys=[{"row": 22, "level": 8}])
        result = {"ts": 0, "balances": {}, "buys": [{"row": 22, "from": 5, "bought": 3}]}
        when, why = act.next_due(plan, result, None, 0)
        self.assertEqual(when, plan["max_interval_s"])
        self.assertIn("done", why)

    def test_due_needs_a_switched_on_plan(self):
        with mock.patch.object(arch_plan, "current", lambda: self.plan(enabled=False)):
            self.assertEqual(act.due(now=0, out_dir=self.out)[0], False)
        with mock.patch.object(arch_plan, "current", lambda: self.plan(buys=[], split=None)):
            self.assertEqual(act.due(now=0, out_dir=self.out)[0], False)

    def test_due_waits_for_the_time_the_last_run_worked_out(self):
        plan = self.plan()
        act.save({"revision": arch_plan.revision(plan), "next_due_ts": 5000,
                  "next_due_reason": "row 22 needs 24 more epic"}, now=0, out_dir=self.out)
        with mock.patch.object(arch_plan, "current", lambda: plan):
            self.assertFalse(act.due(now=4000, out_dir=self.out)[0])
            self.assertTrue(act.due(now=5001, out_dir=self.out)[0])

    def test_a_changed_plan_is_due_at_once(self):
        plan = self.plan()
        act.save({"revision": "stale", "next_due_ts": 1e12}, now=0, out_dir=self.out)
        with mock.patch.object(arch_plan, "current", lambda: plan):
            ok, why = act.due(now=0, out_dir=self.out)
        self.assertTrue(ok)
        self.assertEqual(why, "the plan changed")

    def test_the_baseline_walks_back_past_a_failed_run(self):
        # Live 2026-12-26: the 00:49 run failed before it could read the
        # header and saved balances {}, so the 02:35 run had nothing to
        # measure income against and fell back to a flat hour even though
        # the 00:18 run before it held a perfectly good reading.
        act.save({"ts": 1000, "balances": {"legendary": 55.0}}, now=EPOCH, out_dir=self.out)
        act.save({"ts": 5000, "balances": {}}, now=EPOCH + 4000, out_dir=self.out)
        self.assertEqual(act.previous(self.out)["ts"], 5000)
        self.assertEqual(act.baseline(self.out)["ts"], 1000)
        self.assertEqual(act.baseline(self.out)["balances"], {"legendary": 55.0})

    def test_the_baseline_is_the_last_run_when_that_one_measured(self):
        act.save({"ts": 1000, "balances": {"legendary": 55.0}}, now=EPOCH, out_dir=self.out)
        act.save({"ts": 5000, "balances": {"legendary": 78.0}}, now=EPOCH + 4000, out_dir=self.out)
        self.assertEqual(act.baseline(self.out)["ts"], 5000)

    def test_with_no_measured_run_at_all_the_baseline_is_empty(self):
        self.assertIsNone(act.baseline(self.out))
        act.save({"ts": 5000, "balances": {}}, now=EPOCH, out_dir=self.out)
        self.assertEqual(act.baseline(self.out)["balances"], {})   # falls back to the last run

    def test_a_carried_baseline_gives_a_real_wait_where_the_last_run_gave_none(self):
        plan = self.plan(min_interval_s=60)
        stale = {"ts": 0, "balances": {"epic": 8}}
        failed = {"ts": 3000, "balances": {}}
        result = {"ts": 3600, "balances": {"epic": 44},
                  "buys": [{"row": 22, "from": 5, "bought": 0}]}
        flat, why = act.next_due(plan, result, failed, 3600)
        self.assertEqual(flat, 3600 + 3600)
        self.assertIn("no income measured yet", why)
        timed, why = act.next_due(plan, result, stale, 3600)
        self.assertLess(timed, flat)
        self.assertIn("36/h", why)

    def test_the_reason_says_which_of_the_two_things_is_missing(self):
        plan = self.plan(min_interval_s=60)
        # Costs that cannot be priced at all (gems are not in the header).
        priceless = self.plan(min_interval_s=60, allow_gems=True,
                              buys=[{"row": 3, "level": 5,
                                     "cost": {"currency": "gems", "amount": 50.0}}])
        result = {"ts": 100, "balances": {"epic": 1},
                  "buys": [{"row": 3, "from": 1, "bought": 0}]}
        _when, why = act.next_due(priceless, result, None, 100)
        self.assertEqual(why, "no planned row has a cost this run could price")
        # A cost that can be priced, but no income to time it with.
        result = {"ts": 100, "balances": {"epic": 1},
                  "buys": [{"row": 22, "from": 5, "bought": 0}]}
        _when, why = act.next_due(plan, result, None, 100)
        self.assertIn("no income measured yet", why)
        self.assertNotIn("no cost in the plan", why)

    def test_results_are_kept_but_not_for_ever(self):
        for i in range(act.RESULTS_KEEP + 5):
            act.save({"ts": i}, now=time.time() + i * 86400, out_dir=self.out)
        self.assertEqual(len(list(self.out.glob("apply_2*.json"))), act.RESULTS_KEEP)
        self.assertTrue((self.out / "apply_latest.json").is_file())


class PlanRunTests(unittest.TestCase):
    """apply_plan as a whole, with the navigation stubbed out."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_a_switched_off_plan_taps_nothing(self):
        taps = []
        out = act.apply_plan(lambda: "frame", lambda x, y: taps.append((x, y)),
                             lambda *a: None, lambda _s: None, lambda _m: None,
                             plan={"enabled": False}, now=0, out_dir=self.out)
        self.assertTrue(out["ok"])
        self.assertEqual(taps, [])
        saved = json.loads((self.out / "apply_latest.json").read_text())
        self.assertEqual(saved["next_due_reason"], "the plan is switched off")

    def test_an_empty_plan_taps_nothing(self):
        taps = []
        out = act.apply_plan(lambda: "frame", lambda x, y: taps.append((x, y)),
                             lambda *a: None, lambda _s: None, lambda _m: None,
                             plan={"enabled": True}, now=0, out_dir=self.out)
        self.assertTrue(out["ok"])
        self.assertEqual(taps, [])

    def test_the_run_times_itself_off_the_last_measured_run(self):
        # The wiring, not the helper: reverting the call site to previous()
        # left every baseline test passing, because they all call baseline()
        # directly. This one fails if finish() goes back to previous().
        from features import ui_nav
        game = FakeList(rows={}, split={"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 24},
                        unspent=1)
        seen = []
        patches = game.patches() + [
            mock.patch.object(ui_nav, "where", lambda _i: "mine"),
            mock.patch.object(arch, "_open_from_menu", lambda *a, **k: "frame"),
            mock.patch.object(arch, "_poll", lambda *a, **k: ("frame", True)),
            mock.patch.object(arch, "_scroll_to_top", lambda *a, **k: "frame"),
            mock.patch.object(arch, "read_header", lambda _i: ({}, [])),
            mock.patch.object(act, "baseline", lambda out_dir=None: seen.append("baseline")),
            mock.patch.object(act, "previous",
                              lambda out_dir=None: self.fail("timed off the last run, "
                                                             "not the last measured one")),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        act.apply_plan(game.screen, game.tap, game.swipe, lambda _s: None, lambda _m: None,
                       plan={"enabled": True, "buys": [],
                             "split": {"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 25}},
                       now=0, out_dir=self.out)
        self.assertEqual(seen, ["baseline"])

    def test_an_over_scrolled_list_is_scrolled_to_the_top_instead_of_failing(self):
        """The list keeps its scroll position between visits. Parked past its
        last row it shows no rows at all, `_upgrades_visible` is correctly
        false, and before this fix the run died with "Upgrades list did not
        show" - a healthy page reported as a broken one. The bot caused the
        state itself: a `scroll_capture` agent job ends at the bottom. Five
        arch_apply runs failed this way on 2026-12-26 from 18:47, and four
        more earlier the same day cost 40 minutes."""
        from features import ui_nav
        game = FakeList(rows={}, split={"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 24},
                        unspent=1)
        game.list_visible = False           # parked past the last row
        game.tap = lambda *a, **k: None     # the tab tap is not what is under test
        scrolled = []

        def scroll_to_top(*_a, **_k):
            scrolled.append(True)
            game.list_visible = True        # the rows come back
            return "frame"

        def poll(_screen, _sleep, test, _timeout, cancelled=None):
            return "frame", bool(test("frame"))

        patches = game.patches() + [
            mock.patch.object(ui_nav, "where", lambda _i: "mine"),
            mock.patch.object(arch, "_open_from_menu", lambda *a, **k: "frame"),
            mock.patch.object(arch, "_poll", poll),
            mock.patch.object(arch, "_find", lambda *a, **k: {"found": True, "cx": 1, "cy": 2}),
            mock.patch.object(arch, "_scroll_to_top", scroll_to_top),
            mock.patch.object(arch, "read_header", lambda _i: ({}, [])),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        out = act.apply_plan(game.screen, game.tap, game.swipe, lambda _s: None, lambda _m: None,
                             plan={"enabled": True, "buys": [],
                                   "split": {"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 25}},
                             now=0, out_dir=self.out)
        self.assertIsNone(out.get("error"))
        self.assertTrue(scrolled, "it gave up without ever scrolling to the top")

    def test_a_list_still_missing_at_the_top_fails_and_says_so(self):
        """Scrolling is a recovery, not a way to paper over a real problem:
        if the rows are still not there at the top, that is a genuine
        failure and the message says the top was tried."""
        from features import ui_nav
        game = FakeList(rows={}, split={"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 24},
                        unspent=1)
        game.list_visible = False
        game.tap = lambda *a, **k: None

        def poll(_screen, _sleep, test, _timeout, cancelled=None):
            return "frame", bool(test("frame"))

        patches = game.patches() + [
            mock.patch.object(ui_nav, "where", lambda _i: "mine"),
            mock.patch.object(arch, "_open_from_menu", lambda *a, **k: "frame"),
            mock.patch.object(arch, "_poll", poll),
            mock.patch.object(arch, "_find", lambda *a, **k: {"found": True, "cx": 1, "cy": 2}),
            mock.patch.object(arch, "_scroll_to_top", lambda *a, **k: "frame"),
            mock.patch.object(arch, "read_header", lambda _i: ({}, [])),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        out = act.apply_plan(game.screen, game.tap, game.swipe, lambda _s: None, lambda _m: None,
                             plan={"enabled": True, "buys": [],
                                   "split": {"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 25}},
                             now=0, out_dir=self.out)
        self.assertIn("even at the top", str(out.get("error")))

    def test_a_plan_with_a_split_and_no_buys_still_sets_the_split(self):
        # The "inert" shorthand is only true when the plan has neither buys
        # nor a split: apply_plan returns early on both being empty, so a
        # split-only plan does go to the Upgrades screen and move points
        # (review of PR #171).
        from features import ui_nav
        game = FakeList(rows={}, split={"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 24},
                        unspent=1)
        patches = game.patches() + [
            mock.patch.object(ui_nav, "where", lambda _i: "mine"),
            mock.patch.object(arch, "_open_from_menu", lambda *a, **k: "frame"),
            mock.patch.object(arch, "_poll", lambda *a, **k: ("frame", True)),
            mock.patch.object(arch, "_scroll_to_top", lambda *a, **k: "frame"),
            mock.patch.object(arch, "read_header", lambda _i: ({}, [])),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        out = act.apply_plan(game.screen, game.tap, game.swipe, lambda _s: None,
                             lambda _m: None,
                             plan={"enabled": True, "buys": [],
                                   "split": {"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 25}},
                             now=0, out_dir=self.out)
        self.assertTrue(out["ok"], out.get("error"))
        saved = json.loads((self.out / "apply_latest.json").read_text())
        self.assertTrue(saved["split"]["changed"])
        self.assertEqual(saved["split"]["after"]["Luck"], 25)
        self.assertNotEqual(saved["next_due_reason"], "the plan is empty")

    def test_not_on_the_mine_is_an_error(self):
        from features import ui_nav
        with mock.patch.object(ui_nav, "where", lambda _i: "shop"), \
                mock.patch.object(ui_nav, "back_to_mine", lambda *a, **k: "shop"):
            out = act.apply_plan(lambda: "frame", lambda x, y: None, lambda *a: None,
                                 lambda _s: None, lambda _m: None, plan=dict(GOOD),
                                 now=0, out_dir=self.out)
        self.assertFalse(out["ok"])
        self.assertIn("not on the mine", out["error"])
        saved = json.loads((self.out / "apply_latest.json").read_text())
        self.assertIn("not on the mine (shop)", saved["failed"])      # every attempt is recorded

    def test_a_whole_run_buys_sets_and_saves(self):
        from features import ui_nav
        game = FakeList(rows={22: [5, 10], 36: [3, 20]})
        patches = game.patches() + [
            mock.patch.object(ui_nav, "where", lambda _i: "mine"),
            mock.patch.object(arch, "_open_from_menu", lambda *a, **k: "frame"),
            mock.patch.object(arch, "_poll", lambda *a, **k: ("frame", True)),
            mock.patch.object(arch, "_scroll_to_top", lambda *a, **k: "frame"),
            mock.patch.object(arch, "read_header", lambda _i: ({"epic": 100.0, "mythic": 2.0}, [])),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        plan = dict(GOOD, split={"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 23},
                    buys=[{"row": 22, "level": 8, "cost": {"currency": "epic", "amount": 68}},
                          {"row": 36, "level": 5}])
        out = act.apply_plan(game.screen, game.tap, game.swipe, lambda _s: None, lambda _m: None,
                             plan=plan, now=0, out_dir=self.out)
        self.assertTrue(out["ok"], out["error"])
        self.assertEqual(game.rows, {22: [8, 10], 36: [5, 20]})
        self.assertEqual(game.split, plan["split"])
        saved = json.loads((self.out / "apply_latest.json").read_text())
        self.assertEqual(saved["ended_on"], "mine")
        self.assertEqual([(b["row"], b["bought"]) for b in saved["buys"]], [(22, 3), (36, 2)])
        self.assertEqual(saved["failed"], [])
        self.assertEqual(saved["revision"], arch_plan.revision(plan))
        self.assertGreater(saved["next_due_ts"], 0)


class ApiTests(unittest.TestCase):
    """/api/arch/plan: what an agent uses to read and write the plan."""

    def setUp(self):
        from flask import Flask
        from web import arch_api
        # due() consults run_tracker.prestiged_at() on EVERY path, including
        # the two that return True unconditionally, so without this these
        # tests depend on whether the machine has temp/run_tracker.json. CI
        # has none and the real tracker answers 0.0, which is why CI cannot
        # see the difference; the live saturn checkout answers with a real
        # prestige time and these go red (review of PR #175). Patched at the
        # class level so a new test here cannot acquire the dependency by
        # forgetting. PrestigeGuardTests is where the guard itself is tested.
        from features import run_tracker
        quiet = mock.patch.object(run_tracker, "prestiged_at", lambda: 0.0)
        quiet.start()
        self.addCleanup(quiet.stop)
        self._tmp = tempfile.TemporaryDirectory()
        arch_plan.PATH = str(Path(self._tmp.name) / "arch_plan.json")
        arch_plan._cache.update(stamp=None, plan=None, error="")
        # The answer now also carries the builds and what the optimizer is
        # doing, and both of those live in files. Without these three the
        # tests read whatever the checkout happens to hold - which on the live
        # saturn checkout is a real plan and a real read, the same ambient
        # dependency the prestige patch above exists for.
        from config import arch_builds
        from features import arch_search, archaeology
        arch_builds.PATH = str(Path(self._tmp.name) / "arch_builds.json")
        arch_builds._cache.update(stamp=None, builds=None, error="")
        self.addCleanup(lambda: (setattr(arch_builds, "PATH", None),
                                 arch_builds._cache.update(stamp=None, builds=None, error="")))
        for module, name in ((arch_search, "OUT_DIR"), (archaeology, "OUT_DIR")):
            patched = mock.patch.object(module, name, Path(self._tmp.name))
            patched.start()
            self.addCleanup(patched.stop)
        app = Flask(__name__)
        app.register_blueprint(arch_api.arch_bp)
        self.client = app.test_client()
        patch = mock.patch.object(arch_api, "_log", lambda _t: None)
        patch.start()
        self.addCleanup(patch.stop)
        out = mock.patch.object(act, "OUT_DIR", Path(self._tmp.name))
        out.start()
        self.addCleanup(out.stop)

    def tearDown(self):
        arch_plan.PATH = None
        arch_plan._cache.update(stamp=None, plan=None, error="")
        self._tmp.cleanup()

    def get(self):
        answer = self.client.get("/api/arch/plan")
        self.assertEqual(answer.status_code, 200, answer.data)
        return answer.get_json()

    def test_get_describes_an_empty_plan(self):
        body = self.get()
        self.assertTrue(body["ok"])
        self.assertFalse(body["plan"]["enabled"])
        self.assertFalse(body["due"])
        self.assertEqual(body["error"], "")

    def test_put_replaces_and_patch_changes(self):
        answer = self.client.put("/api/arch/plan", json={"plan": GOOD})
        self.assertEqual(answer.status_code, 200, answer.data)
        body = answer.get_json()
        self.assertEqual(body["plan"]["split"], GOOD["split"])
        self.assertEqual(len(body["plan"]["buys"]), 2)
        self.assertTrue(body["due"])            # a switched-on plan with no run yet
        body = self.client.patch("/api/arch/plan", json={"enabled": False}).get_json()
        self.assertFalse(body["plan"]["enabled"])

    def test_a_refused_plan_changes_nothing(self):
        self.client.put("/api/arch/plan", json=GOOD)
        answer = self.client.put("/api/arch/plan", json={"buys": [{"row": 3, "level": 9}]})
        self.assertEqual(answer.status_code, 400)
        self.assertIn("allow_gems", answer.get_json()["error"])
        self.assertEqual(len(self.get()["plan"]["buys"]), 2)


class PrestigeGuardTests(unittest.TestCase):
    """The accrual tick defers while the game is still resetting after a
    prestige (live 2026-12-26: two ticks landed 18 s and 14 s after one)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        patch = mock.patch.object(arch_plan, "current",
                                  lambda: arch_plan.with_defaults(dict(GOOD)))
        patch.start()
        self.addCleanup(patch.stop)

    def _at(self, seconds_ago, now=10_000.0):
        from features import run_tracker
        at = 0.0 if seconds_ago is None else now - seconds_ago
        return mock.patch.object(run_tracker, "prestiged_at", lambda: at)

    def test_a_tick_just_after_a_prestige_is_not_due(self):
        with self._at(14):
            ok, why = act.due(now=10_000.0, out_dir=self.out)
        self.assertFalse(ok)
        self.assertIn("prestige", why)

    def test_the_guard_beats_a_changed_plan(self):
        # "the plan changed" returns True unconditionally, which is how the
        # 00:49 tick got through. The guard has to come first.
        act.save({"version": 1, "ts": 9_000.0, "revision": "stale",
                  "next_due_ts": 0, "next_due_reason": ""}, now=9_000.0, out_dir=self.out)
        with self._at(5):
            ok, _why = act.due(now=10_000.0, out_dir=self.out)
        self.assertFalse(ok)
        with self._at(act.PRESTIGE_QUIET_S + 1):
            ok, why = act.due(now=10_000.0, out_dir=self.out)
        self.assertTrue(ok, why)

    def test_a_tick_well_after_a_prestige_is_due(self):
        with self._at(act.PRESTIGE_QUIET_S + 1):
            ok, why = act.due(now=10_000.0, out_dir=self.out)
        self.assertTrue(ok, why)

    def test_no_prestige_ever_seen_does_not_hold_the_tick(self):
        # None means "no reason to wait", never "wait": a fresh install and a
        # run_tracker that cannot answer must not block the plan for ever.
        with self._at(None):
            ok, why = act.due(now=10_000.0, out_dir=self.out)
            self.assertTrue(ok, why)
            self.assertIsNone(act.since_prestige(now=10_000.0))

    def test_an_unreadable_run_tracker_does_not_hold_the_tick(self):
        from features import run_tracker
        with mock.patch.object(run_tracker, "prestiged_at",
                               side_effect=RuntimeError("no state")):
            self.assertIsNone(act.since_prestige(now=10_000.0))
            ok, why = act.due(now=10_000.0, out_dir=self.out)
        self.assertTrue(ok, why)


class WorkflowTests(unittest.TestCase):
    def test_the_workflow_is_off_by_default_and_valid(self):
        import config.config_workflows as cfg_wf
        from config.validation import validate_workflows
        wf = cfg_wf._DEFAULT_WORKFLOWS["arch_apply"]
        # On since 2026-12-25, once a live buy was proven: the step is still
        # inert while the plan is off, or has neither buys nor a split,
        # which is how it ships. A split-only plan still sets the split.
        self.assertTrue(wf["enabled_default"])
        self.assertEqual(wf["triggers"], [{"every_s": 1800}])
        self.assertTrue(any(step.get("type") == "arch_apply" and step.get("accrual")
                            for step in wf["steps"]))
        validate_workflows({"arch_apply": wf})

    def test_it_has_no_step_before_the_accrual_gate(self):
        import config.config_workflows as cfg_wf
        steps = cfg_wf._DEFAULT_WORKFLOWS["arch_apply"]["steps"]
        self.assertEqual([step["type"] for step in steps], ["arch_apply"])

    def test_a_saved_collection_without_it_gets_it_back(self):
        import config.config_workflows as cfg_wf
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "config").mkdir()
            saved = {slug: wf for slug, wf in cfg_wf._DEFAULT_WORKFLOWS.items()
                     if slug != "arch_apply"}
            (root / "config" / "user_workflows.json").write_text(json.dumps(saved))
            with mock.patch.object(cfg_wf, "BASE_DIR", root):
                with self.assertWarnsRegex(RuntimeWarning, "arch_apply"):
                    loaded = cfg_wf.load_workflow_definitions()
        self.assertIn("arch_apply", loaded)
        self.assertIn("arch_apply", cfg_wf.RESTORED_WORKFLOWS)

    def test_a_saved_definition_is_left_alone(self):
        import config.config_workflows as cfg_wf
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "config").mkdir()
            saved = {slug: wf for slug, wf in cfg_wf._DEFAULT_WORKFLOWS.items()}
            saved["arch_apply"] = dict(saved["arch_apply"], triggers=[])
            (root / "config" / "user_workflows.json").write_text(json.dumps(saved))
            with mock.patch.object(cfg_wf, "BASE_DIR", root):
                loaded = cfg_wf.load_workflow_definitions()
        self.assertEqual(loaded["arch_apply"]["triggers"], [])

    def test_the_step_is_registered(self):
        from features import workflows
        self.assertIn("arch_apply", workflows._STEP_EXECUTORS)

    def test_the_accrual_gate_skips_without_touching_the_game(self):
        from features import workflows
        with mock.patch.object(act, "due", lambda: (False, "20 min to go")), \
                mock.patch.object(workflows, "_current_run_origin", lambda *a, **k: "timer"), \
                mock.patch.object(workflows, "_game_io",
                                  side_effect=AssertionError("the game must not be touched")):
            self.assertTrue(workflows._step_arch_apply({"accrual": True}, {"name": "w"}))

    def test_a_manual_run_ignores_the_gate(self):
        from features import workflows
        seen = {}
        with mock.patch.object(act, "due", lambda: (False, "20 min to go")), \
                mock.patch.object(workflows, "_current_run_origin", lambda *a, **k: "manual"), \
                mock.patch.object(act, "apply_plan",
                                  lambda *a, **k: seen.setdefault("ran", True) and None or
                                  {"ok": True, "path": "p", "ended_on": "mine",
                                   "result": {"buys": [], "split": None, "failed": [],
                                              "balances": {}}}), \
                mock.patch.object(workflows, "_game_io",
                                  return_value=(lambda: None, lambda x, y: None, lambda s: None)):
            self.assertTrue(workflows._step_arch_apply({"accrual": True}, {"name": "w"}))
        self.assertTrue(seen.get("ran"))

    def test_a_failed_run_fails_the_step_unless_optional(self):
        from features import workflows
        answer = {"ok": False, "error": "not on the mine (shop)", "path": None,
                  "ended_on": "shop", "result": {"buys": [], "split": None, "failed": [], "balances": {}}}
        with mock.patch.object(act, "apply_plan", lambda *a, **k: answer), \
                mock.patch.object(workflows, "_game_io",
                                  return_value=(lambda: None, lambda x, y: None, lambda s: None)):
            self.assertFalse(workflows._step_arch_apply({}, {"name": "w"}))
            self.assertTrue(workflows._step_arch_apply({"optional": True}, {"name": "w"}))


if __name__ == "__main__":
    unittest.main()
