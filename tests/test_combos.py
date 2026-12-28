"""The pure combo row model (docs/COMBO_ROWS_PLAN.md sections 3, 4, 11.1).

Pure unit tests: no settings store, no ADB, no bot import.
"""
import copy
import unittest

from config import strategies
from features.policy import combos, facts

BASE_ROW = {
    "auto": "plenty",
    "pulse": "transmuter",
    "extra": {"clicks": 0},
    "drones": ["elixir", "void", "veinseeker"],
    "steps": [],
}
PLENTY_SUITS = ["chain", "midas", "elixir"]
STAR_SUITS = ["elixir", "starburst", "void"]
VEIN_SUITS = ["veinseeker", "void", "elixir"]
ALWAYS_SUITS = ["elixir", "void", "veinseeker"]


def row(**overrides):
    out = copy.deepcopy(BASE_ROW)
    out.update(overrides)
    return out


def counts(**overrides):
    out = {"plenty": 1000, "exp": 1000, "transmuter": 1000, "veinmorph": 1000,
           "mega": 1000, "infinity": 1000}
    out.update(overrides)
    return out


def make_facts(floor=50, exact=True, applied="plenty", counts_map=None,
               cfg=None, **kw):
    config = {"destruct_min": 50, "veins_last_floor": 78}
    config.update(cfg or {})
    return facts.Facts(floor=floor, floor_exact=exact, applied=applied,
                       counts=dict(counts_map or {}), cfg=config, **kw)


def rows_for(**overrides):
    out = {name: row() for name in combos.ROWS}
    out.update(overrides)
    return out


class ValidateRowTest(unittest.TestCase):
    def assert_refused(self, value, part=None):
        with self.assertRaises(ValueError) as caught:
            combos.validate_row(value)
        if part is not None:
            self.assertIn(part, str(caught.exception))
        return str(caught.exception)

    def test_accepts_a_valid_row_and_returns_a_deep_copy(self):
        value = row(
            auto="exp",
            pulse="off",
            extra={"clicks": combos.CLICKS_MAX},
            drones=list(PLENTY_SUITS),
            steps=[{"from": 999, "auto": "mega", "drones": "leave"},
                   {"from": 1, "extra": {"clicks": 0}}],
        )
        before = copy.deepcopy(value)
        clean = combos.validate_row(value)
        self.assertEqual(value, before)                 # input never mutated
        self.assertIsNot(clean, value)
        self.assertIsNot(clean["extra"], value["extra"])
        self.assertIsNot(clean["drones"], value["drones"])
        self.assertIsNot(clean["steps"], value["steps"])
        self.assertEqual(clean["extra"], {"clicks": combos.CLICKS_MAX})
        self.assertEqual([step["from"] for step in clean["steps"]], [1, 999])
        self.assertEqual(clean["steps"][0], {"from": 1, "extra": {"clicks": 0}})
        self.assertEqual(clean["steps"][1], {"from": 999, "auto": "mega", "drones": "leave"})
        for part in combos.PARTS:
            self.assertIn(part, clean)

    def test_steps_are_optional_and_normalised_to_a_sorted_list(self):
        value = row()
        value.pop("steps")
        self.assertEqual(combos.validate_row(value)["steps"], [])
        self.assertEqual(combos.validate_row(row(steps=[]))["steps"], [])
        sorted_row = combos.validate_row(row(steps=[
            {"from": 90, "auto": "mega"},
            {"from": 43, "extra": {"clicks": 4}},
            {"from": 22, "pulse": "off"},
        ]))
        self.assertEqual([step["from"] for step in sorted_row["steps"]], [22, 43, 90])

    def test_drones_accepts_leave_or_up_to_max_suits(self):
        self.assertEqual(combos.validate_row(row(drones="leave"))["drones"], "leave")
        for suits in (["bombbear"], ["bombbear", "elixir"],
                      ["bombbear", "elixir", "midas"]):
            self.assertEqual(combos.validate_row(row(drones=suits))["drones"], suits)

    def test_base_must_be_an_object_with_all_four_parts(self):
        for value in (None, [], "row", 4, True):
            self.assert_refused(value, "row")
        self.assert_refused(row(extra_stuff=1), "unknown")
        for part in combos.PARTS:
            value = row()
            value.pop(part)
            if part == "extra":
                # Optional since 2026-12-28: no `extra` means the card's
                # clicks default decides (combos.with_defaults).
                clean = combos.validate_row(value)
                self.assertNotIn("extra", clean)
                self.assertFalse(combos.names_extra(clean))
            else:
                self.assert_refused(value, part)

    def test_auto_choices(self):
        self.assert_refused(row(auto="Plenty"), "auto")
        self.assert_refused(row(auto="founders"), "auto")
        self.assert_refused(row(auto="off"), "auto")
        self.assert_refused(row(auto=None), "auto")
        self.assert_refused(row(auto=["plenty"]), "auto")

    def test_pulse_choices(self):
        self.assert_refused(row(pulse="on"), "pulse")
        self.assert_refused(row(pulse=True), "pulse")
        self.assert_refused(row(pulse=None), "pulse")

    def test_extra_is_clicks_only(self):
        self.assert_refused(row(extra=None), "extra")
        self.assert_refused(row(extra=[]), "extra")
        self.assert_refused(row(extra={}), "extra")
        self.assert_refused(row(extra={"clicks": 0, "bombs": {}}), "extra")
        self.assert_refused(row(extra={"clicks": True}), "clicks")
        self.assert_refused(row(extra={"clicks": False}), "clicks")
        self.assert_refused(row(extra={"clicks": 4.0}), "clicks")
        self.assert_refused(row(extra={"clicks": "4"}), "clicks")
        self.assert_refused(row(extra={"clicks": -1}), "clicks")
        self.assert_refused(row(extra={"clicks": combos.CLICKS_MAX + 1}), "clicks")

    def test_drones_refusals(self):
        self.assert_refused(row(drones="none"), "drones")
        self.assert_refused(row(drones=[]), "drones")
        self.assert_refused(row(drones=PLENTY_SUITS[0]), "drones")
        self.assert_refused(row(drones={"suit": "elixir"}), "drones")
        self.assert_refused(row(drones=("elixir", "void")), "drones")
        self.assert_refused(row(drones=list(strategies.SUITS[:4])), "drones")
        self.assert_refused(row(drones=["elixir", "elixir"]), "drones")
        self.assert_refused(row(drones=["elixir", "unknown"]), "drones")
        self.assert_refused(row(drones=["elixir", 3]), "drones")

    def test_steps_refusals(self):
        for value in (None, {}, "steps"):
            self.assert_refused(row(steps=value), "steps")
        # STEPS_LIMIT is one more than the owner can save: `with_defaults` may
        # add the clicks default's own step to a row that fills MAX_STEPS.
        self.assertEqual(len(combos.validate_row(
            row(steps=[{"from": i + 1, "pulse": "off"}
                       for i in range(combos.STEPS_LIMIT)]))["steps"]),
            combos.STEPS_LIMIT)
        self.assert_refused(row(steps=[{"from": i + 1, "pulse": "off"}
                                       for i in range(combos.STEPS_LIMIT + 1)]), "steps")
        self.assert_refused(row(steps=["not a step"]), "steps")
        self.assert_refused(row(steps=[{"from": 10, "auto": "exp", "extra": "x"}]), "extra")
        self.assert_refused(row(steps=[{"from": 10, "unknown": 1}]), "unknown")
        self.assert_refused(row(steps=[{"auto": "exp"}]), "from")
        self.assert_refused(row(steps=[{"from": True, "auto": "exp"}]), "from")
        self.assert_refused(row(steps=[{"from": 10.0, "auto": "exp"}]), "from")
        self.assert_refused(row(steps=[{"from": 0, "auto": "exp"}]), "from")
        self.assert_refused(row(steps=[{"from": 1000, "auto": "exp"}]), "from")
        self.assert_refused(row(steps=[{"from": 10}]), "auto")
        self.assert_refused(row(steps=[{"from": 10, "auto": "off"}]), "auto")
        self.assert_refused(row(steps=[{"from": 10, "pulse": "on"}]), "pulse")
        self.assert_refused(row(steps=[{"from": 10, "extra": {"clicks": True}}]), "clicks")
        self.assert_refused(row(steps=[{"from": 10, "drones": ["elixir", "elixir"]}]), "drones")

    def test_step_floors_are_unique(self):
        with self.assertRaises(ValueError) as caught:
            combos.validate_row(row(steps=[{"from": 43, "auto": "exp"},
                                           {"from": 43, "pulse": "off"}]))
        self.assertIn("43", str(caught.exception))
        self.assertIn("from", str(caught.exception))

    def test_max_steps_floor_and_clicks_are_accepted(self):
        steps = [{"from": i + 1, "extra": {"clicks": i % (combos.CLICKS_MAX + 1)}}
                 for i in range(combos.MAX_STEPS)]
        clean = combos.validate_row(row(steps=steps))
        self.assertEqual(len(clean["steps"]), combos.MAX_STEPS)
        combos.validate_row(row(extra={"clicks": 0}))
        combos.validate_row(row(extra={"clicks": combos.CLICKS_MAX}))
        combos.validate_row(row(steps=[{"from": 1, "auto": "exp"},
                                       {"from": 999, "auto": "mega"}]))


class ResolveTest(unittest.TestCase):
    def step_row(self):
        return combos.validate_row({
            "auto": "plenty",
            "pulse": "transmuter",
            "extra": {"clicks": 0},
            "drones": list(STAR_SUITS),
            "steps": [
                {"from": 60, "auto": "mega"},
                {"from": 20, "auto": "exp"},
                {"from": 30, "pulse": "off"},
                {"from": 40, "extra": {"clicks": 4}},
                {"from": 50, "drones": list(ALWAYS_SUITS)},
            ],
        })

    def test_each_part_at_below_and_between_steps(self):
        value = self.step_row()
        def got(floor):
            parts = combos.resolve(value, floor, True)
            return (parts["auto"], parts["pulse"], parts["extra"]["clicks"],
                    parts["drones"])
        # below every step
        self.assertEqual(got(19), ("plenty", "transmuter", 0, STAR_SUITS))
        # at the auto step (20), before the pulse step (30): two parts from
        # different steps both apply
        self.assertEqual(got(20), ("exp", "transmuter", 0, STAR_SUITS))
        self.assertEqual(got(25), ("exp", "transmuter", 0, STAR_SUITS))
        # at the pulse step
        self.assertEqual(got(30), ("exp", "off", 0, STAR_SUITS))
        self.assertEqual(got(39), ("exp", "off", 0, STAR_SUITS))
        # at the extra step
        self.assertEqual(got(40), ("exp", "off", 4, STAR_SUITS))
        self.assertEqual(got(49), ("exp", "off", 4, STAR_SUITS))
        # at the drones step
        self.assertEqual(got(50), ("exp", "off", 4, ALWAYS_SUITS))
        self.assertEqual(got(59), ("exp", "off", 4, ALWAYS_SUITS))
        # the later auto step beats the earlier auto step, and the other
        # parts keep their own latest steps
        self.assertEqual(got(60), ("mega", "off", 4, ALWAYS_SUITS))
        self.assertEqual(got(200), ("mega", "off", 4, ALWAYS_SUITS))

    def test_a_later_step_names_one_part_without_clearing_the_others(self):
        value = combos.validate_row(row(steps=[
            {"from": 10, "extra": {"clicks": 4}},
            {"from": 20, "auto": "exp"},
        ]))
        parts = combos.resolve(value, 30, True)
        self.assertEqual(parts["extra"], {"clicks": 4})
        self.assertEqual(parts["auto"], "exp")
        self.assertEqual(parts["pulse"], "transmuter")
        self.assertEqual(parts["drones"], BASE_ROW["drones"])

    def test_inexact_floor_refuses_parts_that_depend_on_the_floor(self):
        value = combos.validate_row({
            "auto": "plenty",
            "pulse": "transmuter",
            "extra": {"clicks": 2},
            "drones": list(STAR_SUITS),
            "steps": [
                {"from": 20, "auto": "exp"},
                {"from": 30, "pulse": "off"},
                {"from": 40, "extra": {"clicks": 6}},
                {"from": 50, "drones": list(ALWAYS_SUITS)},
            ],
        })
        for floor in (60, None):
            parts = combos.resolve(value, floor, False)
            self.assertIs(parts["auto"], combos.KEEP)
            self.assertEqual(parts["pulse"], "off")
            self.assertEqual(parts["extra"], {"clicks": 6})
            self.assertIs(parts["drones"], combos.KEEP)

    def test_inexact_floor_keeps_a_part_that_is_the_same_everywhere(self):
        value = combos.validate_row({
            "auto": "plenty",
            "pulse": "transmuter",
            "extra": {"clicks": 3},
            "drones": list(STAR_SUITS),
            "steps": [
                {"from": 20, "auto": "exp"},
                {"from": 40, "extra": {"clicks": 3}},
            ],
        })
        parts = combos.resolve(value, 60, False)
        self.assertIs(parts["auto"], combos.KEEP)       # auto differs in a step
        self.assertEqual(parts["pulse"], "transmuter")  # no step names pulse
        self.assertEqual(parts["extra"], {"clicks": 3}) # every step says 3
        self.assertIs(parts["drones"], combos.KEEP)     # suits need an exact floor

    def test_inexact_floor_always_keeps_drones_even_when_no_step_changes_them(self):
        value = combos.validate_row(row())
        parts = combos.resolve(value, 70, False)
        self.assertEqual(parts["auto"], "plenty")
        self.assertEqual(parts["pulse"], "transmuter")
        self.assertEqual(parts["extra"], {"clicks": 0})
        self.assertIs(parts["drones"], combos.KEEP)

    def test_unknown_exact_floor_uses_the_base(self):
        value = self.step_row()
        parts = combos.resolve(value, None, True)
        self.assertEqual(parts, {"auto": "plenty", "pulse": "transmuter",
                                 "extra": {"clicks": 0}, "drones": STAR_SUITS})

    def test_resolve_copies_mutable_parts_and_never_mutates_the_row(self):
        value = self.step_row()
        before = copy.deepcopy(value)
        parts = combos.resolve(value, 50, True)
        self.assertEqual(value, before)
        self.assertIsNot(parts["drones"], value["steps"][3]["drones"])
        self.assertIsNot(parts["extra"], value["steps"][2]["extra"])
        parts["drones"].append("midas")
        parts["extra"]["clicks"] = 99
        self.assertEqual(value, before)
        first = combos.resolve(value, 50, True)
        second = combos.resolve(value, 50, True)
        self.assertIsNot(first["drones"], second["drones"])
        self.assertIsNot(first["extra"], second["extra"])


class RowForTest(unittest.TestCase):
    def test_no_claim_is_other(self):
        f = make_facts(floor=18)
        self.assertEqual(combos.row_for(None, f), "other")
        self.assertEqual(combos.row_for({"activity": "climb", "floor": "free"}, f), "other")
        self.assertEqual(combos.row_for({"activity": "delve", "floor": 30}, f), "other")

    def test_star_claims_are_star_only_on_the_star_floor(self):
        on = make_facts(floor=18, exact=True)
        self.assertEqual(combos.row_for({"activity": "star_park", "floor": 18}, on), "star")
        self.assertEqual(combos.row_for({"activity": "star_follow", "floor": 18}, on), "star")
        # on the way to a star
        elsewhere = make_facts(floor=15, exact=True)
        self.assertEqual(combos.row_for({"activity": "star_park", "floor": 18}, elsewhere),
                         "other")
        self.assertEqual(combos.row_for({"activity": "star_follow", "floor": 18}, elsewhere),
                         "other")
        # an unknown floor is not on the claim's floor
        unknown = make_facts(floor=None, exact=False)
        self.assertEqual(combos.row_for({"activity": "star_park", "floor": 18}, unknown),
                         "other")
        self.assertEqual(combos.row_for({"activity": "star_park", "floor": "free"}, on),
                         "other")

    def test_a_guessed_floor_uses_the_guess(self):
        guess = make_facts(floor=18, exact=False)
        self.assertEqual(combos.row_for({"activity": "star_park", "floor": 18}, guess), "star")
        other_guess = make_facts(floor=17, exact=False)
        self.assertEqual(combos.row_for({"activity": "star_follow", "floor": 18},
                                        other_guess), "other")

    def test_a_held_star_claim_is_on_the_star_floor(self):
        f = make_facts(floor=18)
        self.assertEqual(combos.row_for({"activity": "star_park", "floor": "hold"}, f),
                         "star")

    def test_target_farm_picks_the_vein_or_ore_row(self):
        ore = make_facts(target_veins=False, target_ore=True)
        veins = make_facts(target_veins=True, target_ore=False)
        self.assertEqual(combos.row_for({"activity": "target_farm", "floor": 24}, ore),
                         "target_ore")
        self.assertEqual(combos.row_for({"activity": "target_farm", "floor": 24}, veins),
                         "target_veins")
        # target_veins needs the target_farm claim
        self.assertEqual(combos.row_for({"activity": "climb", "floor": 24}, veins), "other")


class FixedRuleTest(unittest.TestCase):
    def decide(self, f, claim=None, rows=None, **kw):
        return combos.decide(f, claim, rows or rows_for(), **kw)

    # rule 1: backup
    def test_plenty_with_no_charges_backs_up_to_the_fullest_of_the_others(self):
        f = make_facts(counts_map=counts(plenty=0, exp=100, veinmorph=500, transmuter=300),
                       applied="plenty")
        answer = self.decide(f)
        self.assertEqual(answer.auto, "veinmorph")
        self.assertTrue(answer.backup)
        self.assertTrue(answer.pulse)
        self.assertIn("Veinmorpher", answer.why)
        self.assertIn("the Bomb of Plenty is empty", answer.why)

    def test_a_bomb_counts_empty_at_zero_and_comes_back_at_50(self):
        # firing: continues down to 1, empty at 0
        for count, expected, backup in ((1, "plenty", False), (0, "exp", True)):
            f = make_facts(counts_map=counts(plenty=count, exp=500, veinmorph=0,
                                             transmuter=0), applied="plenty")
            answer = self.decide(f)
            self.assertEqual(answer.auto, expected, count)
            self.assertEqual(answer.backup, backup, count)
        # not firing: stays empty below 50, comes back at 50
        for count, expected, backup in ((49, "exp", True), (50, "plenty", False)):
            f = make_facts(counts_map=counts(plenty=count, exp=500, veinmorph=0,
                                             transmuter=0), applied="exp")
            answer = self.decide(f)
            self.assertEqual(answer.auto, expected, count)
            self.assertEqual(answer.backup, backup, count)

    def test_exp_and_transmuter_back_up_to_plenty_first(self):
        f = make_facts(counts_map=counts(exp=0, plenty=500, veinmorph=800,
                                         transmuter=900), applied="exp")
        answer = self.decide(f, rows=rows_for(other=row(auto="exp")))
        self.assertEqual(answer.auto, "plenty")
        self.assertTrue(answer.backup)
        self.assertIn("the Exp Bomb is empty", answer.why)
        f = make_facts(counts_map=counts(transmuter=0, plenty=500, veinmorph=800,
                                         exp=900), applied="transmuter")
        answer = self.decide(f, rows=rows_for(other=row(auto="transmuter")))
        self.assertEqual(answer.auto, "plenty")
        self.assertTrue(answer.backup)
        self.assertIn("the Transmuter Bomb is empty", answer.why)

    def test_when_plenty_has_none_either_the_fullest_of_the_three_fires(self):
        f = make_facts(counts_map=counts(exp=0, plenty=0, veinmorph=200,
                                         transmuter=300), applied="exp")
        answer = self.decide(f, rows=rows_for(other=row(auto="exp", extra={"clicks": 4})))
        self.assertEqual(answer.auto, "transmuter")
        self.assertTrue(answer.backup)
        self.assertFalse(answer.pulse)                 # rule 5: slot is Transmuter
        self.assertEqual(answer.extra, {"clicks": 0})  # rule 6: extra needs pulse
        self.assertIn("the Bomb of Plenty has none either", answer.why)

    def test_the_fullest_backup_keeps_the_applied_candidate_with_charges(self):
        # a backup from the fullest group stays until empty, not when another
        # group member merely has a few more charges
        f = make_facts(counts_map=counts(plenty=0, exp=500, veinmorph=510,
                                         transmuter=300), applied="exp")
        answer = self.decide(f)
        self.assertEqual(answer.auto, "exp")
        self.assertTrue(answer.backup)
        # without charges the fullest candidate is chosen
        f = make_facts(counts_map=counts(plenty=0, exp=0, veinmorph=510,
                                         transmuter=300), applied="exp")
        self.assertEqual(self.decide(f).auto, "veinmorph")
        # an applied bomb outside the three is not kept
        f = make_facts(counts_map=counts(plenty=0, exp=500, veinmorph=510,
                                         transmuter=300, mega=900), applied="mega")
        self.assertEqual(self.decide(f).auto, "veinmorph")

    def test_the_backup_stays_while_the_applied_one_drains(self):
        # two nearly equal stocks; the applied one goes down one charge at a
        # time: exactly one change of bomb, when it is empty.
        rows = rows_for(other=row(auto="plenty"))
        seen = []
        for exp in range(60, -1, -1):
            f = make_facts(counts_map=counts(plenty=0, exp=exp, veinmorph=0,
                                             transmuter=59),
                           applied="exp")
            seen.append(self.decide(f, rows=rows).auto)
        self.assertEqual(set(seen[:-1]), {"exp"})
        self.assertEqual(seen[-1], "transmuter")
        changes = sum(1 for left, right in zip(seen, seen[1:]) if left != right)
        self.assertEqual(changes, 1)

    def test_a_bomb_ranked_before_the_group_replaces_the_backup(self):
        rows = rows_for(other=row(auto="exp"))
        f = make_facts(counts_map=counts(exp=0, plenty=0, veinmorph=0,
                                         transmuter=500), applied="transmuter")
        self.assertEqual(self.decide(f, rows=rows).auto, "transmuter")
        f = make_facts(counts_map=counts(exp=0, plenty=60, veinmorph=0,
                                         transmuter=500), applied="transmuter")
        answer = self.decide(f, rows=rows)
        self.assertEqual(answer.auto, "plenty")
        self.assertTrue(answer.backup)

    def test_rule_1_never_keeps_an_empty_bomb_while_another_has_charges(self):
        # owner's example: row Exp, Exp 0, Plenty 30, applied exp
        f = make_facts(counts_map=counts(exp=0, plenty=30, veinmorph=0,
                                         transmuter=0), applied="exp")
        answer = self.decide(f, rows=rows_for(other=row(auto="exp")))
        self.assertEqual(answer.auto, "plenty")
        self.assertIn("Bomb of Plenty", answer.why)
        # owner's example: row Plenty, Plenty 30, the others 0, applied exp
        f = make_facts(counts_map=counts(exp=0, plenty=30, veinmorph=0,
                                         transmuter=0), applied="exp")
        answer = self.decide(f, rows=rows_for(other=row(auto="plenty")))
        self.assertEqual(answer.auto, "plenty")
        # nothing usable: the most charges fires, however few
        f = make_facts(counts_map=counts(exp=0, plenty=30, veinmorph=10,
                                         transmuter=20), applied="exp")
        answer = self.decide(f, rows=rows_for(other=row(auto="exp")))
        self.assertEqual(answer.auto, "plenty")
        # all empty keeps what is applied, not the row's empty bomb
        f = make_facts(counts_map=counts(exp=0, plenty=0, veinmorph=0,
                                         transmuter=0), applied="plenty")
        answer = self.decide(f, rows=rows_for(other=row(auto="exp")))
        self.assertIsNone(answer.auto)
        self.assertIn("keeping what is applied", answer.why)

    def test_the_fullest_backup_never_returns_veinmorpher_below_the_last_vein_floor(self):
        f = make_facts(floor=79, exact=True,
                       counts_map=counts(plenty=0, exp=100, veinmorph=1000,
                                         transmuter=200), applied="veinmorph")
        answer = self.decide(f, rows=rows_for(other=row(auto="veinmorph")))
        self.assertEqual(answer.auto, "transmuter")
        self.assertTrue(answer.backup)
        self.assertIn("the Veinmorpher Bomb is below the last vein floor", answer.why)
        # The replacement bomb (`vein_swap`, Plenty by default) is the one the
        # backup chain then names as unusable.
        self.assertIn("the Bomb of Plenty is empty", answer.why)
        # an applied candidate with charges is still kept
        f = make_facts(floor=79, exact=True,
                       counts_map=counts(plenty=0, exp=300, veinmorph=1000,
                                         transmuter=200), applied="exp")
        answer = self.decide(f, rows=rows_for(other=row(auto="veinmorph")))
        self.assertEqual(answer.auto, "exp")

    def test_veinmorpher_is_never_a_backup_below_the_last_vein_floor_for_any_bomb(self):
        for want in ("plenty", "exp", "transmuter"):
            for floor, expected in ((79, None), (78, "veinmorph")):
                counts_map = counts(plenty=0, exp=0, transmuter=0, veinmorph=500)
                counts_map[want] = 0
                f = make_facts(floor=floor, exact=True,
                               counts_map=counts_map, applied=want)
                answer = self.decide(f, rows=rows_for(
                    other=row(auto=want)))
                if expected is None:
                    self.assertNotEqual(answer.auto, "veinmorph", (want, floor))
                    self.assertIsNone(answer.auto, (want, floor))
                    self.assertNotIn("below the last vein floor", answer.why,
                                     (want, floor))
                else:
                    self.assertEqual(answer.auto, expected, (want, floor))

    def test_veinmorpher_below_the_last_vein_floor_backs_up_to_plenty(self):
        f = make_facts(floor=79, exact=True,
                       counts_map=counts(veinmorph=1000, plenty=500), applied="veinmorph")
        answer = self.decide(f, rows=rows_for(other=row(auto="veinmorph")))
        self.assertEqual(answer.auto, "plenty")
        self.assertTrue(answer.backup)
        self.assertIn("the Veinmorpher Bomb is below the last vein floor", answer.why)
        # at the last vein floor itself, and with no known last floor, no backup
        for floor, last in ((78, 78), (79, None), (79, 0)):
            f = make_facts(floor=floor, exact=True,
                           counts_map=counts(veinmorph=1000, plenty=500),
                           cfg={"veins_last_floor": last}, applied="veinmorph")
            answer = self.decide(f, rows=rows_for(other=row(auto="veinmorph")))
            self.assertEqual(answer.auto, "veinmorph", (floor, last))
            self.assertFalse(answer.backup, (floor, last))
        # a guessed floor does not apply the floor part (rule 4)
        f = make_facts(floor=79, exact=False,
                       counts_map=counts(veinmorph=1000, plenty=500), applied="veinmorph")
        answer = self.decide(f, rows=rows_for(other=row(auto="veinmorph")))
        self.assertEqual(answer.auto, "veinmorph")
        self.assertFalse(answer.backup)

    def test_the_vein_floor_backup_does_not_apply_to_target_veins(self):
        rows = rows_for(target_veins=row(auto="veinmorph"))
        f = make_facts(floor=79, exact=True, target_veins=True,
                       counts_map=counts(veinmorph=1000, plenty=500), applied="veinmorph")
        answer = self.decide(f, {"activity": "target_farm", "floor": 79}, rows)
        self.assertEqual(answer.row, "target_veins")
        self.assertEqual(answer.auto, "veinmorph")
        self.assertFalse(answer.backup)
        self.assertEqual(answer.drones, tuple(BASE_ROW["drones"]))
        self.assertTrue(answer.pulse)
        self.assertEqual(answer.extra, {"clicks": 0})

    def test_an_empty_veinmorpher_on_target_veins_gives_the_example_why(self):
        rows = rows_for(target_veins=row(auto="veinmorph", pulse="transmuter",
                                         extra={"clicks": 0}, drones=list(VEIN_SUITS)))
        f = make_facts(floor=18, exact=True, target_veins=True,
                       counts_map=counts(veinmorph=0, plenty=500), applied="veinmorph")
        answer = self.decide(f, {"activity": "target_farm", "floor": 18}, rows)
        self.assertEqual(answer.auto, "plenty")
        self.assertTrue(answer.backup)
        self.assertEqual(answer.why,
                         "Target veins: Bomb of Plenty, the Veinmorpher Bomb is empty")
        self.assertEqual(answer.drones, ("veinseeker", "void", "elixir"))

    def test_an_unknown_count_is_not_empty_and_keeps_what_is_applied(self):
        f = make_facts(counts_map=counts(plenty=None, exp=500), applied="exp")
        answer = self.decide(f)
        self.assertIsNone(answer.auto)
        self.assertFalse(answer.backup)
        self.assertIn("keeping what is applied", answer.why)
        # even when the unknown bomb is the one applied, nothing changes
        f = make_facts(counts_map=counts(exp=None, plenty=500), applied="exp")
        answer = self.decide(f, rows=rows_for(other=row(auto="exp")))
        self.assertIsNone(answer.auto)
        self.assertFalse(answer.backup)

    def test_the_vein_floor_rule_wins_over_an_unknown_count(self):
        f = make_facts(floor=100, exact=True,
                       counts_map=counts(veinmorph=None, plenty=500),
                       applied="veinmorph")
        answer = self.decide(f, rows=rows_for(other=row(auto="veinmorph")))
        self.assertEqual(answer.auto, "plenty")
        self.assertTrue(answer.backup)
        self.assertIn("the Veinmorpher Bomb is below the last vein floor", answer.why)
        # with no known usable backup the applied bomb is kept
        f = make_facts(floor=79, exact=True,
                       counts_map=counts(veinmorph=None, plenty=None,
                                         exp=None, transmuter=None),
                       applied="veinmorph")
        answer = self.decide(f, rows=rows_for(other=row(auto="veinmorph")))
        self.assertIsNone(answer.auto)
        self.assertFalse(answer.backup)
        self.assertIn("keeping what is applied", answer.why)

    # rule 2: mega and infinity
    def test_pick_named_named_bomb_is_preferred(self):
        self.assertEqual(combos.pick_named("mega", "plenty", {"mega": 60, "infinity": 900}, 50),
                         "mega")
        self.assertEqual(combos.pick_named("infinity", "plenty",
                                           {"mega": 900, "infinity": 60}, 50),
                         "infinity")

    def test_pick_named_hysteresis_both_ways(self):
        # the firing named bomb continues until below minimum
        self.assertEqual(combos.pick_named("mega", "mega", {"mega": 50, "infinity": 900}, 50),
                         "mega")
        self.assertEqual(combos.pick_named("mega", "mega", {"mega": 49, "infinity": 900}, 50),
                         "infinity")
        # the other fires when the named runs low; the named comes back at 3x
        self.assertEqual(combos.pick_named("mega", "infinity",
                                           {"mega": 149, "infinity": 900}, 50),
                         "infinity")
        self.assertEqual(combos.pick_named("mega", "infinity",
                                           {"mega": 150, "infinity": 900}, 50),
                         "mega")
        # the firing other continues until below minimum as well
        self.assertEqual(combos.pick_named("mega", "infinity",
                                           {"mega": 10, "infinity": 50}, 50),
                         "infinity")
        self.assertEqual(combos.pick_named("mega", "infinity",
                                           {"mega": 10, "infinity": 49}, 50),
                         "founders")

    def test_pick_named_founders_when_both_are_low_and_resume_at_3x(self):
        self.assertEqual(combos.pick_named("mega", "mega",
                                           {"mega": 10, "infinity": 20}, 50),
                         "founders")
        self.assertEqual(combos.pick_named("mega", "founders",
                                           {"mega": 149, "infinity": 149}, 50),
                         "founders")
        self.assertEqual(combos.pick_named("mega", "founders",
                                           {"mega": 150, "infinity": 149}, 50),
                         "mega")
        self.assertEqual(combos.pick_named("mega", "founders",
                                           {"mega": 149, "infinity": 150}, 50),
                         "infinity")

    def test_pick_named_unknown_counts_keep_applied_or_give_the_named_bomb(self):
        for applied, expected in (("mega", "mega"), ("infinity", "infinity"),
                                  ("founders", "founders")):
            self.assertEqual(combos.pick_named("mega", applied,
                                               {"mega": None, "infinity": None}, 50),
                             expected, applied)
        for applied in ("plenty", "exp", "transmuter"):
            self.assertEqual(combos.pick_named("infinity", applied,
                                               {"mega": None, "infinity": None}, 50),
                             applied, applied)
        self.assertEqual(combos.pick_named("infinity", None,
                                           {"mega": None, "infinity": None}, 50),
                         "infinity")
        # named unknown keeps the applied trio bomb even when the other is known
        self.assertEqual(combos.pick_named("mega", "infinity",
                                           {"mega": None, "infinity": 900}, 50),
                         "infinity")
        # a known good enough named bomb wins even when the other is unknown
        self.assertEqual(combos.pick_named("mega", "mega",
                                           {"mega": 50, "infinity": None}, 50),
                         "mega")
        self.assertEqual(combos.pick_named("mega", "infinity",
                                           {"mega": 150, "infinity": None}, 50),
                         "mega")
        self.assertEqual(combos.pick_named("mega", "founders",
                                           {"mega": 150, "infinity": None}, 50),
                         "mega")
        # a known low named bomb with an unknown other keeps what is applied
        self.assertEqual(combos.pick_named("mega", "mega",
                                           {"mega": 49, "infinity": None}, 50),
                         "mega")
        self.assertEqual(combos.pick_named("mega", "infinity",
                                           {"mega": 149, "infinity": None}, 50),
                         "infinity")
        # unless Founders is applied
        self.assertEqual(combos.pick_named("mega", "founders",
                                           {"mega": 149, "infinity": None}, 50),
                         "founders")
        # with nothing applied the named bomb fires
        self.assertEqual(combos.pick_named("infinity", None,
                                           {"mega": None, "infinity": 0}, 50),
                         "infinity")
        self.assertEqual(combos.pick_named("mega", None,
                                           {"mega": 0, "infinity": None}, 50),
                         "mega")

    def test_rule_2_unknown_other_keeps_any_applied_bomb(self):
        # owner's example: row infinity, its count 0, Mega unknown, Exp applied
        rows = rows_for(other=row(auto="infinity"))
        f = make_facts(counts_map=counts(infinity=0, mega=None, exp=500,
                                         plenty=500, transmuter=500),
                       applied="exp")
        answer = self.decide(f, rows=rows)
        self.assertEqual(answer.auto, "exp")
        self.assertFalse(answer.backup)

    def test_rule_2_never_backs_up_to_plenty(self):
        rows = rows_for(other=row(auto="mega"))
        f = make_facts(floor=100, exact=True,
                       counts_map=counts(mega=0, infinity=0, plenty=1000, exp=1000),
                       applied="plenty")
        answer = self.decide(f, rows=rows)
        self.assertEqual(answer.auto, "founders")
        self.assertFalse(answer.backup)
        f = make_facts(floor=100, exact=True,
                       counts_map=counts(mega=100, infinity=0, plenty=1000),
                       applied="plenty")
        self.assertEqual(self.decide(f, rows=rows).auto, "mega")

    # rule 3: unknown stock or paused keeps what is applied
    def test_paused_keeps_what_is_applied_and_turns_the_actions_off(self):
        f = make_facts(counts_map=counts(), applied="exp")
        answer = self.decide(f, paused=True)
        self.assertEqual(answer.row, "other")
        self.assertIsNone(answer.auto)
        self.assertFalse(answer.pulse)
        self.assertEqual(answer.extra, {"clicks": 0})
        self.assertIsNone(answer.drones)
        self.assertFalse(answer.backup)
        self.assertIn("Paused", answer.why)
        # Facts.paused is the same rule
        f = make_facts(counts_map=counts(), applied="exp", paused=True)
        answer = self.decide(f)
        self.assertIsNone(answer.auto)
        self.assertFalse(answer.pulse)

    # rule 4: guessed floor
    def test_guessed_floor_uses_static_parts_and_drops_floor_dependent_ones(self):
        rows = rows_for(other=row(
            auto="plenty", pulse="transmuter", extra={"clicks": 0},
            drones=list(PLENTY_SUITS),
            steps=[{"from": 22, "auto": "exp"}],
        ))
        f = make_facts(floor=30, exact=False,
                       counts_map=counts(plenty=500, exp=500), applied="plenty")
        answer = self.decide(f, rows=rows)
        self.assertIsNone(answer.auto)                 # auto differs by floor
        self.assertTrue(answer.pulse)                  # pulse is the same everywhere
        self.assertEqual(answer.extra, {"clicks": 0})
        self.assertIsNone(answer.drones)               # suits need an exact floor
        self.assertFalse(answer.backup)
        self.assertIn("guess", answer.why)
        # pulse and extra that depend on the floor are off
        rows = rows_for(other=row(
            steps=[{"from": 30, "pulse": "off", "extra": {"clicks": 4}}]))
        f = make_facts(floor=30, exact=False, counts_map=counts())
        answer = self.decide(f, rows=rows)
        self.assertEqual(answer.auto, "plenty")        # no auto step: same everywhere
        self.assertFalse(answer.pulse)
        self.assertEqual(answer.extra, {"clicks": 0})
        self.assertIsNone(answer.drones)

    def test_guessed_floor_with_static_clicks_keeps_them_when_pulse_is_on(self):
        rows = rows_for(other=row(extra={"clicks": 4},
                                  steps=[{"from": 30, "extra": {"clicks": 4}}]))
        f = make_facts(floor=30, exact=False, counts_map=counts())
        answer = self.decide(f, rows=rows)
        self.assertTrue(answer.pulse)
        self.assertEqual(answer.extra, {"clicks": 4})

    def test_guessed_floor_sends_the_most_clicks_any_step_names(self):
        # Owner 2026-12-27: "Do send pulse clicks if in doubt."
        for base, steps, expected in (
                (0, [{"from": 77, "extra": {"clicks": 4}}], 4),
                (6, [{"from": 77, "extra": {"clicks": 0}}], 6),
                (2, [{"from": 50, "extra": {"clicks": 5}},
                     {"from": 77, "extra": {"clicks": 3}}], 5)):
            rows = rows_for(other=row(extra={"clicks": base}, steps=steps))
            guess = make_facts(floor=30, exact=False, counts_map=counts())
            self.assertEqual(self.decide(guess, rows=rows).extra, {"clicks": expected})
            exact = make_facts(floor=30, exact=True, counts_map=counts())
            self.assertEqual(self.decide(exact, rows=rows).extra, {"clicks": base})

    # rule 5 and 6: pulse and extra
    def test_pulse_waits_for_a_known_transmuter_stock_above_start(self):
        # Owner decision 2026-12-27 (replay 11:56:07): an unread stock counts
        # as none; no pulse starts on unknown, below stocks.start or empty.
        for transmuter, running, expected in (
                (None, False, False), (0, False, False), (0, True, False),
                (50, False, False), (50, True, True), (100, False, True)):
            counts_map = counts(transmuter=transmuter)
            if transmuter is None:
                counts_map.pop("transmuter")
            f = make_facts(counts_map=counts_map, applied="plenty",
                           hold_running=running)
            answer = self.decide(f, rows=rows_for(other=row(
                extra={"clicks": 4})))
            self.assertEqual(answer.pulse, expected, (transmuter, running))
            self.assertEqual(answer.extra["clicks"], 4 if expected else 0,
                             (transmuter, running))

    def test_pulse_is_off_when_the_row_auto_bomb_is_the_transmuter(self):
        rows = rows_for(other=row(auto="transmuter", pulse="transmuter",
                                  extra={"clicks": 4}))
        f = make_facts(counts_map=counts(transmuter=500, plenty=500),
                       applied="transmuter")
        answer = self.decide(f, rows=rows)
        self.assertEqual(answer.auto, "transmuter")
        self.assertFalse(answer.pulse)
        self.assertEqual(answer.extra, {"clicks": 0})
        self.assertIn("Transmuter", answer.why)

    def test_pulse_off_in_the_row_turns_clicks_off(self):
        rows = rows_for(other=row(pulse="off", extra={"clicks": 4}))
        f = make_facts(counts_map=counts(), applied="plenty")
        answer = self.decide(f, rows=rows)
        self.assertTrue(answer.auto == "plenty")
        self.assertFalse(answer.pulse)
        self.assertEqual(answer.extra, {"clicks": 0})

    def test_pulse_on_keeps_clicks_without_sharing_the_row_dict(self):
        rows = rows_for(other=row(extra={"clicks": 4}))
        before = copy.deepcopy(rows)
        f = make_facts(counts_map=counts(), applied="plenty")
        answer = self.decide(f, rows=rows)
        self.assertTrue(answer.pulse)
        self.assertEqual(answer.extra, {"clicks": 4})
        self.assertIsNot(answer.extra, rows["other"]["extra"])
        answer.extra["clicks"] = 99
        self.assertEqual(rows, before)

    # forced prestige bomb
    def test_forced_returns_before_any_row_is_asked(self):
        rows = rows_for()
        f = make_facts(counts_map=counts(plenty=0), applied="exp", paused=True)
        answer = combos.decide(f, {"activity": "star_park", "floor": 50}, rows,
                               forced="plenty")
        self.assertIsNone(answer.row)
        self.assertEqual(answer.auto, "plenty")
        self.assertFalse(answer.pulse)
        self.assertEqual(answer.extra, {"clicks": 0})
        self.assertIsNone(answer.drones)
        self.assertFalse(answer.backup)
        self.assertIn("Prestige", answer.why)
        self.assertIn("forced", answer.why)
        answer = combos.decide(f, None, rows, forced="transmuter")
        self.assertEqual(answer.auto, "transmuter")
        self.assertFalse(answer.pulse)

    # drones in the answer
    def test_drones_leave_and_a_list_become_none_and_a_tuple(self):
        rows = rows_for(other=row(drones="leave"))
        f = make_facts(counts_map=counts(), applied="plenty")
        self.assertIsNone(self.decide(f, rows=rows).drones)
        rows = rows_for(other=row(drones=list(PLENTY_SUITS)))
        self.assertEqual(self.decide(f, rows=rows).drones,
                         ("chain", "midas", "elixir"))

    def test_answer_results_never_share_mutable_state_with_input(self):
        rows = rows_for(other=row(extra={"clicks": 4}, drones=list(PLENTY_SUITS)))
        before = copy.deepcopy(rows)
        f = make_facts(counts_map=counts(), applied="plenty")
        answer = self.decide(f, rows=rows)
        self.assertIsNot(answer.extra, rows["other"]["extra"])
        self.assertEqual(rows, before)


class DefaultsTest(unittest.TestCase):
    PRESETS = ("deep", "prestige", "pets", "happybot", "platinize", "leveling")

    def test_every_default_row_passes_validate_row(self):
        self.assertEqual(set(strategies.COMBO_ROWS), set(self.PRESETS))
        self.assertNotIn("farm", strategies.COMBO_ROWS)
        for preset, rows in strategies.COMBO_ROWS.items():
            self.assertEqual(set(rows), set(combos.ROWS), preset)
            for name, value in rows.items():
                with self.subTest(preset=preset, row=name):
                    self.assertEqual(combos.validate_row(value), value)
                    self.assertEqual(value["pulse"], "transmuter")
                    # No clicks of their own: the card's default supplies them.
                    self.assertNotIn("extra", value)
                    self.assertEqual(combos.with_defaults(value)["extra"],
                                     {"clicks": 0})

    def test_shared_prestige_rows_are_distinct_objects(self):
        for name in combos.ROWS:
            rows = [strategies.COMBO_ROWS[preset][name]
                    for preset in ("prestige", "pets", "happybot")]
            self.assertEqual(len({id(value) for value in rows}), 3, name)
            for value in rows[1:]:
                for i, step in enumerate(value["steps"]):
                    self.assertIsNot(step, rows[0]["steps"][i], name)
                    if "drones" in step:
                        self.assertIsNot(step["drones"],
                                         rows[0]["steps"][i]["drones"], name)

    def test_default_autos_and_steps_match_section_4(self):
        expected = {
            "deep": {"star": ("plenty", {}), "target_ore": ("plenty", {}),
                     "target_veins": ("veinmorph", {}), "other": ("plenty", {})},
            "prestige": {"star": ("plenty", {22: "exp"}), "target_ore": ("plenty", {}),
                         "target_veins": ("veinmorph", {}),
                         "other": ("plenty", {22: "exp"})},
            "pets": {"star": ("plenty", {22: "exp"}), "target_ore": ("plenty", {}),
                     "target_veins": ("veinmorph", {}),
                     "other": ("plenty", {22: "exp"})},
            "happybot": {"star": ("plenty", {22: "exp"}), "target_ore": ("plenty", {}),
                         "target_veins": ("veinmorph", {}),
                         "other": ("plenty", {22: "exp"})},
            "platinize": {"star": ("veinmorph", {}), "target_ore": ("plenty", {}),
                          "target_veins": ("veinmorph", {}),
                          "other": ("veinmorph", {})},
            "leveling": {"star": ("plenty", {}), "target_ore": ("plenty", {}),
                         "target_veins": ("veinmorph", {}),
                         "other": ("veinmorph", {79: "plenty", 90: "mega"})},
        }
        for preset, rows in expected.items():
            for name, (base_auto, steps) in rows.items():
                value = strategies.COMBO_ROWS[preset][name]
                self.assertEqual(value["auto"], base_auto, (preset, name))
                self.assertEqual({step["from"]: step["auto"] for step in value["steps"]
                                  if "auto" in step}, steps, (preset, name))
                # a bomb change names the drones too (stars_* depends on the bomb)
                for step in value["steps"]:
                    if "auto" in step:
                        self.assertIn("drones", step, (preset, name, step))

    def test_default_drones_follow_the_stars_gold_protocol(self):
        def check(preset, name, base, steps):
            value = strategies.COMBO_ROWS[preset][name]
            self.assertEqual(value["drones"], base, (preset, name))
            got = {step["from"]: step["drones"] for step in value["steps"]
                   if "drones" in step}
            self.assertEqual(got, steps, (preset, name))
        for preset in ("prestige", "pets", "happybot"):
            check(preset, "star", PLENTY_SUITS,
                  {22: STAR_SUITS})
            check(preset, "target_ore", PLENTY_SUITS, {})
            check(preset, "target_veins", VEIN_SUITS, {})
            check(preset, "other", PLENTY_SUITS, {22: ALWAYS_SUITS})
        for name in ("star", "target_ore", "other"):
            check("deep", name, PLENTY_SUITS, {})
        check("deep", "target_veins", VEIN_SUITS, {})
        check("platinize", "star", STAR_SUITS, {})
        check("platinize", "target_ore", PLENTY_SUITS, {})
        check("platinize", "target_veins", VEIN_SUITS, {})
        check("platinize", "other", ALWAYS_SUITS, {})
        check("leveling", "star", PLENTY_SUITS, {})
        check("leveling", "target_ore", PLENTY_SUITS, {})
        check("leveling", "target_veins", VEIN_SUITS, {})
        check("leveling", "other", ALWAYS_SUITS,
              {79: PLENTY_SUITS, 90: ALWAYS_SUITS})

    def test_every_default_row_pulses_and_clicks(self):
        # Owner 2026-12-28: "Pulse should always default on." A reset goes
        # back to these rows, so they must never switch the clicks off.
        for preset, rows in strategies.COMBO_ROWS.items():
            for name, stored in rows.items():
                self.assertEqual(combos.validate_row(stored), stored, (preset, name))
                # The rows name no clicks of their own: the card's defaults
                # supply them, which is what the bot sees (beliefs).
                self.assertFalse(combos.names_extra(stored), (preset, name))
                value = combos.with_defaults(stored)
                for floor, clicks in ((42, 0), (43, 4), (78, 4), (100, 4)):
                    parts = combos.resolve(value, floor, True)
                    self.assertEqual(parts["pulse"], "transmuter", (preset, name, floor))
                    self.assertEqual(parts["extra"], {"clicks": clicks}, (preset, name, floor))
                guess = combos.resolve(value, None, False)
                self.assertEqual((guess["pulse"], guess["extra"]),
                                 ("transmuter", {"clicks": 4}), (preset, name))

    def test_default_rows_resolve_from_the_table(self):
        deep = strategies.COMBO_ROWS["deep"]
        self.assertEqual(combos.resolve(deep["other"], 120, True)["auto"], "plenty")
        prestige = strategies.COMBO_ROWS["prestige"]
        self.assertEqual(combos.resolve(prestige["other"], 21, True)["auto"], "plenty")
        self.assertEqual(combos.resolve(prestige["other"], 22, True)["auto"], "exp")
        leveling = strategies.COMBO_ROWS["leveling"]
        self.assertEqual(combos.resolve(leveling["other"], 78, True)["auto"], "veinmorph")
        self.assertEqual(combos.resolve(leveling["other"], 79, True)["auto"], "plenty")
        self.assertEqual(combos.resolve(leveling["other"], 90, True)["auto"], "mega")


if __name__ == "__main__":
    unittest.main()


class CardDefaultsTest(unittest.TestCase):
    """The card's own settings: the clicks every row without its own takes,
    and the bomb that replaces the Veinmorpher past the last vein floor
    (owner 2026-12-28)."""

    def test_repo_defaults_are_the_committed_values(self):
        self.assertEqual(combos.repo_defaults(),
                         {"clicks": 4, "clicks_from": 43, "vein_swap": "plenty"})
        self.assertEqual(combos.validate_defaults(None), combos.repo_defaults())
        self.assertEqual(combos.validate_defaults({}), combos.repo_defaults())
        self.assertIsNot(combos.repo_defaults(), strategies.COMBO_DEFAULTS)

    def test_each_key_is_optional_and_checked(self):
        self.assertEqual(combos.validate_defaults({"clicks": 0})["clicks"], 0)
        self.assertEqual(combos.validate_defaults({"clicks_from": 1})["clicks_from"], 1)
        self.assertEqual(combos.validate_defaults({"vein_swap": "mega"})["vein_swap"], "mega")
        for value in (None, [], "x", 4):
            if value is not None:
                with self.assertRaises(ValueError):
                    combos.validate_defaults(value)
        for bad in ({"unknown": 1}, {"clicks": True}, {"clicks": -1},
                    {"clicks": combos.CLICKS_MAX + 1}, {"clicks": 4.0},
                    {"clicks_from": 0}, {"clicks_from": 1000}, {"clicks_from": True},
                    {"vein_swap": "veinmorph"}, {"vein_swap": "founders"},
                    {"vein_swap": None}):
            with self.assertRaises(ValueError, msg=bad):
                combos.validate_defaults(bad)

    def test_with_defaults_fills_only_a_row_that_names_no_clicks(self):
        bare = row()
        bare.pop("extra")
        filled = combos.with_defaults(bare, {"clicks": 4, "clicks_from": 43})
        self.assertEqual(filled["extra"], {"clicks": 0})
        self.assertEqual(filled["steps"], [{"from": 43, "extra": {"clicks": 4}}])
        self.assertNotIn("extra", bare)                 # the input is not touched
        # An own `extra`, in the base or at a floor, is left alone.
        own = row(extra={"clicks": 2})
        self.assertEqual(combos.with_defaults(own)["extra"], {"clicks": 2})
        at_floor = row()
        at_floor.pop("extra")
        at_floor["steps"] = [{"from": 60, "extra": {"clicks": 1}}]
        self.assertNotIn("extra", combos.with_defaults(at_floor))
        # From floor 1, or none at all, needs no step.
        self.assertEqual(combos.with_defaults(bare, {"clicks": 3, "clicks_from": 1}),
                         {**bare, "extra": {"clicks": 3}, "steps": []})
        self.assertEqual(combos.with_defaults(bare, {"clicks": 0, "clicks_from": 43})["steps"], [])

    def test_with_defaults_uses_a_step_that_is_already_there(self):
        bare = row()
        bare.pop("extra")
        bare["steps"] = [{"from": 43, "auto": "exp"}, {"from": 90, "auto": "mega"}]
        filled = combos.with_defaults(bare, {"clicks": 4, "clicks_from": 43})
        self.assertEqual(filled["steps"], [{"from": 43, "auto": "exp", "extra": {"clicks": 4}},
                                          {"from": 90, "auto": "mega"}])
        self.assertEqual(combos.validate_row(filled)["steps"], filled["steps"])

    def test_a_full_row_may_grow_one_step_beyond_the_owners_limit(self):
        bare = row()
        bare.pop("extra")
        bare["steps"] = [{"from": i + 1, "pulse": "off"} for i in range(combos.MAX_STEPS)]
        filled = combos.with_defaults(bare, {"clicks": 4, "clicks_from": 43})
        self.assertEqual(len(filled["steps"]), combos.MAX_STEPS + 1)
        self.assertEqual(combos.validate_row(filled), filled)   # still a valid row

    def test_resolve_without_an_extra_sends_no_clicks(self):
        bare = row()
        bare.pop("extra")
        self.assertEqual(combos.resolve(bare, 90, True)["extra"], {"clicks": 0})
        self.assertEqual(combos.resolve(bare, None, False)["extra"], {"clicks": 0})


class VeinSwapTest(unittest.TestCase):
    """Fixed rule 1 past the last vein floor: the card's replacement bomb."""

    def decide(self, facts_obj, rows=None, claim=None):
        return combos.decide(facts_obj, claim or {"activity": "climb", "floor": 50},
                             rows or rows_for(other=row(auto="veinmorph")))

    def test_the_replacement_bomb_fires_and_the_reason_names_the_rule(self):
        f = make_facts(floor=79, exact=True, cfg={"vein_swap": "exp"},
                       counts_map=counts(), applied="veinmorph")
        answer = self.decide(f)
        self.assertEqual(answer.auto, "exp")
        self.assertTrue(answer.backup)
        self.assertEqual(answer.why, "Everything else: Exp Bomb, the Veinmorpher "
                                     "Bomb is below the last vein floor")

    def test_mega_as_the_replacement_goes_through_the_named_rule(self):
        f = make_facts(floor=79, exact=True, cfg={"vein_swap": "mega"},
                       counts_map=counts(mega=1000), applied="veinmorph")
        self.assertEqual(self.decide(f).auto, "mega")
        # Both named bombs low: Founders, never the Veinmorpher.
        f = make_facts(floor=79, exact=True, cfg={"vein_swap": "mega"},
                       counts_map=counts(mega=0, infinity=0), applied="veinmorph")
        self.assertEqual(self.decide(f).auto, "founders")
        # An unknown count keeps what is applied, but not the Veinmorpher.
        f = make_facts(floor=79, exact=True, cfg={"vein_swap": "mega"},
                       counts_map=counts(mega=None), applied="veinmorph")
        self.assertEqual(self.decide(f).auto, "mega")

    def test_an_unusable_replacement_falls_back_as_any_bomb_does(self):
        f = make_facts(floor=79, exact=True, cfg={"vein_swap": "exp"},
                       counts_map=counts(exp=0, plenty=0, transmuter=900),
                       applied="veinmorph")
        answer = self.decide(f)
        self.assertEqual(answer.auto, "transmuter")
        self.assertTrue(answer.backup)
        self.assertIn("the Veinmorpher Bomb is below the last vein floor", answer.why)
        # The Veinmorpher is never the backup there, however full it is.
        f = make_facts(floor=79, exact=True, cfg={"vein_swap": "exp"},
                       counts_map=counts(exp=0, plenty=0, transmuter=0, veinmorph=9000),
                       applied="veinmorph")
        self.assertIsNone(self.decide(f).auto)

    def test_an_unknown_or_invalid_setting_reads_as_the_repo_default(self):
        for value in (None, "", "veinmorph", "nonsense", 7):
            f = make_facts(floor=79, exact=True, cfg={"vein_swap": value},
                           counts_map=counts(), applied="veinmorph")
            self.assertEqual(self.decide(f).auto, "plenty", value)

    def test_target_veins_and_the_floors_up_to_the_last_one_are_untouched(self):
        rows = rows_for(target_veins=row(auto="veinmorph"))
        f = make_facts(floor=79, exact=True, target_veins=True,
                       cfg={"vein_swap": "exp"}, counts_map=counts(), applied="veinmorph")
        answer = combos.decide(f, {"activity": "target_farm", "floor": 79}, rows)
        self.assertEqual((answer.row, answer.auto, answer.backup),
                         ("target_veins", "veinmorph", False))
        f = make_facts(floor=78, exact=True, cfg={"vein_swap": "exp"},
                       counts_map=counts(), applied="veinmorph")
        self.assertEqual(self.decide(f).auto, "veinmorph")
