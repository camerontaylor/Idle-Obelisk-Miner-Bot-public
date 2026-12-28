"""The combo row store (docs/COMBO_ROWS_PLAN.md section 11.2).

Every write goes through strategy._commit; the rows live beside `overrides`
and never touch a prestige field. These tests use a temporary BASE_DIR like
tests/test_strategy_store.py, so no developer's config file is read.
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from config import settings as s
from config import strategies
from features import workflows
from features.policy import combos, combos_legacy as cl, strategy


def default_row(preset="deep", row="star"):
    return combos.validate_row(strategies.COMBO_ROWS[preset][row])


def legacy_rows(section, preset="deep"):
    settings = {name: getattr(s, name) for name in cl.SETTING_NAMES
                if getattr(s, name, None) is not None}
    return cl.rows_from_legacy(settings, section, preset)


class ComboStoreTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="combos-store-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config" / "user_settings.json"
        self.warnings = []
        self.logs = []
        self.mirrors = []
        for p in (mock.patch.object(strategy, "BASE_DIR", self.root),
                  mock.patch.object(strategy, "_fallback_section", None),
                  mock.patch.object(strategy, "_warn", self.warnings.append),
                  mock.patch.object(strategy, "_log_change", lambda record: None),
                  mock.patch("core.file_logger.bot_log",
                             lambda message, *a, **k: self.logs.append(message)),
                  mock.patch.object(workflows, "apply_policy_switch",
                                    lambda slug, enabled, log=True, persist=True:
                                    self.mirrors.append((slug, bool(enabled)))),
                  mock.patch.object(workflows, "_auto_file",
                                    return_value=self.root / "temp" / "workflow_auto.json")):
            p.start()
            self.addCleanup(p.stop)
        strategy._invalidate_store()
        self.addCleanup(strategy._invalidate_store)

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def saved_strategy(self):
        return self.saved()["strategy"]

    def write(self, doc):
        self.path.write_text(json.dumps(doc), encoding="utf-8")
        strategy._invalidate_store()

    def seed_strategy(self, section):
        self.write({"strategy": section})

    def fixture_section(self):
        custom_star = default_row("deep", "star")
        custom_star.update({"auto": "exp", "pulse": "transmuter",
                            "extra": {"clicks": 2},
                            "drones": ["elixir", "bombbear", "void"],
                            "steps": []})
        custom_leveling = default_row("leveling", "other")
        custom_leveling.update({"auto": "mega", "drones": ["chain", "midas", "elixir"],
                                "steps": []})
        previous_other = default_row("deep", "other")
        previous_other.update({"steps": [{"from": 43, "extra": {"clicks": 4}}]})
        saved_row = default_row("deep", "target_ore")
        saved_row.update({"auto": "transmuter"})
        return {
            "active": "deep",
            "version": strategies.STORE_VERSION,
            "overrides": {"deep": {"prestige.at_level": 171}},
            "rows": {"deep": {"star": copy.deepcopy(custom_star)},
                     "leveling": {"other": copy.deepcopy(custom_leveling)}},
            "rows_previous": {"deep": {"other": copy.deepcopy(previous_other)}},
            "saved_combos": [
                {"name": "one", "value": copy.deepcopy(saved_row)},
                {"name": "combo/two", "value": copy.deepcopy(default_row("deep", "target_veins"))},
            ],
        }


class ComboRowsReadWriteTest(ComboStoreTestCase):
    def test_an_old_store_without_rows_reads_the_defaults_and_round_trips_a_row(self):
        self.seed_strategy({"active": "deep", "overrides": {
            "deep": {"floor_mode": "stars"}}})
        expected = legacy_rows({"active": "deep",
                                "overrides": {"deep": {"floor_mode": "stars"}}})
        effective = strategy.effective_rows()
        self.assertEqual(set(effective), set(combos.ROWS))
        for row_id in combos.ROWS:
            self.assertEqual(effective[row_id], expected[row_id])
        rows = strategy.payload_rows()
        self.assertEqual([row["id"] for row in rows], list(combos.ROWS))
        self.assertTrue(all(row["changed"] is False and row["previous"] is None
                            for row in rows))
        self.assertEqual(rows[0]["label"], "Star floor")

        value = copy.deepcopy(effective["star"])
        value.update({"auto": "exp", "extra": {"clicks": 2},
                      "steps": [{"from": 43, "auto": "veinmorph"}]})
        strategy.set_row("star", value, preset="deep")
        stored = self.saved_strategy()
        self.assertEqual(stored["version"], strategies.STORE_VERSION)
        self.assertEqual(stored["rows"]["deep"]["star"], value)
        self.assertEqual(stored["rows_previous"]["deep"]["star"],
                         expected["star"])
        # The ordinary override and every other saved key survive.
        self.assertEqual(stored["overrides"]["deep"], {"floor_mode": "stars"})
        self.assertEqual(strategy.current().floor_mode, "stars")
        star = next(row for row in strategy.payload_rows() if row["id"] == "star")
        self.assertTrue(star["changed"])
        self.assertEqual(star["value"], value)
        self.assertEqual(star["previous"], expected["star"])
        self.assertTrue(any("[STRATEGY] owner: deep row star:" in line
                            for line in self.logs), self.logs)

        # Saving the same value changes nothing and writes no new previous/log.
        log_count = len(self.logs)
        strategy.set_row("star", copy.deepcopy(value), preset="deep")
        self.assertEqual(self.saved_strategy()["rows_previous"]["deep"]["star"],
                         expected["star"])
        self.assertEqual(len(self.logs), log_count)

        # A second change records the value from before that change.
        value2 = copy.deepcopy(value)
        value2["auto"] = "plenty"
        strategy.set_row("star", value2, preset="deep")
        self.assertEqual(self.saved_strategy()["rows_previous"]["deep"]["star"], value)
        self.assertEqual(strategy.effective_rows()["star"], combos.validate_row(value2))

        # Saving the preset's own row removes the stored row, previous included.
        strategy.set_row("star", default_row("deep", "star"), preset="deep")
        self.assertNotIn("deep", self.saved_strategy().get("rows", {}))
        self.assertEqual(self.saved_strategy()["rows_previous"]["deep"]["star"],
                         combos.validate_row(value2))
        self.assertFalse(next(row for row in strategy.payload_rows()
                              if row["id"] == "star")["changed"])

    def test_reset_row_and_reset_rows_record_previous_and_only_touch_the_active_preset(self):
        section = self.fixture_section()
        self.seed_strategy(section)
        self.logs.clear()
        strategy.reset_row("star", preset="deep")
        stored = self.saved_strategy()
        self.assertNotIn("deep", stored.get("rows", {}))
        self.assertEqual(stored["rows"]["leveling"], section["rows"]["leveling"])
        self.assertEqual(stored["rows_previous"]["deep"]["star"],
                         section["rows"]["deep"]["star"])
        self.assertEqual(stored["rows_previous"]["deep"]["other"],
                         section["rows_previous"]["deep"]["other"])
        self.assertEqual(stored["saved_combos"], section["saved_combos"])
        self.assertEqual(strategy.effective_rows()["star"], default_row("deep", "star"))
        self.assertTrue(any("deep row star: reset" in line for line in self.logs), self.logs)

        # A second reset of an absent row changes nothing and logs nothing.
        log_count = len(self.logs)
        strategy.reset_row("star", preset="deep")
        self.assertEqual(len(self.logs), log_count)

        # Reset all four of the active preset only; the other preset survives.
        strategy.set_row("star", section["rows"]["deep"]["star"], preset="deep")
        strategy.set_row("target_ore", default_row("deep", "target_ore") | {"auto": "exp"},
                         preset="deep")
        self.logs.clear()
        strategy.reset_rows(preset="deep")
        stored = self.saved_strategy()
        self.assertNotIn("deep", stored.get("rows", {}))
        self.assertEqual(stored["rows"]["leveling"], section["rows"]["leveling"])
        target_ore = default_row("deep", "target_ore") | {"auto": "exp"}
        self.assertEqual(stored["rows_previous"]["deep"]["target_ore"],
                         combos.validate_row(target_ore))
        self.assertEqual(stored["rows_previous"]["deep"]["star"],
                         section["rows"]["deep"]["star"])
        self.assertEqual(stored["saved_combos"], section["saved_combos"])
        self.assertTrue(any("rows: all reset" in line for line in self.logs), self.logs)

    def test_reset_all_on_the_strategy_card_leaves_rows_and_saved_combos_alone(self):
        section = self.fixture_section()
        self.seed_strategy(section)
        strategy.reset_all()
        stored = self.saved_strategy()
        self.assertEqual(stored["overrides"], {})
        self.assertEqual(stored["rows"], section["rows"])
        self.assertEqual(stored["rows_previous"], section["rows_previous"])
        self.assertEqual(stored["saved_combos"], section["saved_combos"])
        self.assertEqual(strategy.effective_rows()["star"], section["rows"]["deep"]["star"])

    def test_every_store_action_carries_rows_previous_and_saved_combos(self):
        def set_field():
            strategy.set_field("prestige.at_level", 180)

        def reset_field():
            strategy.reset_field("prestige.at_level")

        def toggle():
            strategy.toggle_policy_switch("contracts_buy")

        def toggle_auto_prestige():
            strategy.toggle_policy_switch("auto_prestige")

        actions = [
            ("set_active", lambda: strategy.set_active("leveling")),
            ("set_field", set_field),
            ("reset_field", reset_field),
            ("reset_all", lambda: strategy.reset_all()),
            ("toggle_policy_switch", toggle),
            ("toggle_auto_prestige", toggle_auto_prestige),
            ("set_row", lambda: strategy.set_row(
                "target_veins", default_row("deep", "target_veins") | {"auto": "exp"},
                preset="deep")),
            ("reset_row", lambda: strategy.reset_row("star", preset="deep")),
            ("reset_rows", lambda: strategy.reset_rows(preset="deep")),
            ("save_combo", lambda: strategy.save_combo(
                "three", default_row("deep", "target_ore") | {"pulse": "off"})),
            ("delete_combo", lambda: strategy.delete_combo("one")),
        ]
        for name, action in actions:
            with self.subTest(action=name):
                section = self.fixture_section()
                self.seed_strategy(section)
                action()
                stored = self.saved_strategy()
                # Every action keeps the other preset's row and both saved combos
                # unless it is a combo action itself.
                leveling_row = stored.get("rows", {}).get("leveling")
                if name != "reset_rows":
                    self.assertEqual(leveling_row, section["rows"]["leveling"])
                else:
                    self.assertEqual(leveling_row, section["rows"]["leveling"])
                remaining = [item["name"] for item in stored.get("saved_combos", [])]
                if name == "save_combo":
                    self.assertEqual(remaining, ["one", "combo/two", "three"])
                elif name == "delete_combo":
                    self.assertEqual(remaining, ["combo/two"])
                else:
                    self.assertEqual(stored["saved_combos"], section["saved_combos"])
                if name not in ("set_row", "reset_row", "reset_rows"):
                    self.assertEqual(stored["rows"], section["rows"])
                if name not in ("set_row", "reset_row", "reset_rows"):
                    self.assertEqual(stored["rows_previous"], section["rows_previous"])
                else:
                    self.assertEqual(stored["rows_previous"]["deep"]["other"],
                                     section["rows_previous"]["deep"]["other"])
                self.assertEqual(stored["version"], strategies.STORE_VERSION)

    def test_copy_section_and_floor_mode_activity_upgrade_carry_the_combo_keys(self):
        section = self.fixture_section()
        section["overrides"]["deep"]["floor_mode"] = "leveling"
        copied = strategy._copy_section(section)
        self.assertEqual(copied["rows"], section["rows"])
        self.assertEqual(copied["rows_previous"], section["rows_previous"])
        self.assertEqual(copied["saved_combos"], section["saved_combos"])
        # A copy must be independent of the original.
        copied["rows"]["deep"]["star"]["auto"] = "mega"
        self.assertNotEqual(copied["rows"]["deep"]["star"]["auto"],
                            section["rows"]["deep"]["star"]["auto"])
        upgraded = strategy._floor_mode_activity_upgrade(strategy._copy_section(section))
        self.assertIsNotNone(upgraded)
        self.assertEqual(upgraded["rows"], section["rows"])
        self.assertEqual(upgraded["rows_previous"], section["rows_previous"])
        self.assertEqual(upgraded["saved_combos"], section["saved_combos"])
        self.assertIn("activities.star_park", upgraded["overrides"]["deep"])

    def test_a_row_change_on_a_version_4_store_writes_version_5(self):
        section = self.fixture_section()
        section["version"] = 4
        self.seed_strategy(section)
        strategy.set_row("star", section["rows"]["deep"]["star"] | {"auto": "plenty"},
                         preset="deep")
        self.assertEqual(self.saved_strategy()["version"], strategies.STORE_VERSION)

    def test_duplicate_payload_rows_are_copies_and_do_not_share_mutable_state(self):
        section = self.fixture_section()
        self.seed_strategy(section)
        rows = strategy.payload_rows()
        rows[0]["value"]["steps"].append({"from": 99, "auto": "exp"})
        self.assertNotIn({"from": 99, "auto": "exp"},
                         strategy.effective_rows()["star"]["steps"])
        self.assertNotIn({"from": 99, "auto": "exp"},
                         self.saved_strategy()["rows"]["deep"]["star"]["steps"])

    def test_an_empty_rows_key_means_set_up_and_an_absent_or_broken_one_never(self):
        base = {"active": "deep", "overrides": {}}
        self.assertFalse(strategy.rows_stored(base))
        self.assertTrue(strategy.rows_stored({**base, "rows": {}}))
        self.assertFalse(strategy.rows_stored({**base, "rows": None}))
        self.assertFalse(strategy.rows_stored({**base, "rows": []}))
        self.assertTrue(strategy.rows_stored({**base, "rows": {"deep": {"star": "bad"}}}))

        # Absent stays absent on both validators and on every copy/rebuild.
        clean, warnings = strategies.normalize_section(base)
        self.assertNotIn("rows", clean)
        self.assertEqual(warnings, [])
        self.assertNotIn("rows", strategies.validate_section(base))
        self.assertNotIn("rows", strategy._section("deep", {}, base))
        self.assertNotIn("rows", strategy._copy_section(base))

        # Empty is kept on both validators, on copies and on ordinary saves.
        empty = {**base, "rows": {}}
        self.assertEqual(strategies.normalize_section(empty), ({"active": "deep",
                                                                 "overrides": {},
                                                                 "rows": {}}, []))
        self.assertEqual(strategies.validate_section(empty),
                         {"active": "deep", "overrides": {}, "rows": {}})
        self.assertEqual(strategy._section("deep", {}, empty)["rows"], {})
        self.assertEqual(strategy._copy_section(empty)["rows"], {})
        self.seed_strategy(empty)
        strategy.set_field("prestige.at_level", 180)
        self.assertEqual(self.saved_strategy()["rows"], {})

        # A rows value that is not an object is absent; a broken row inside
        # is a set-up store with no stored rows.
        for bad in (None, [], "rows", 3):
            with self.subTest(bad=bad):
                clean, warnings = strategies.normalize_section({**base, "rows": bad})
                self.assertNotIn("rows", clean)
                self.assertTrue(warnings)
                with self.assertRaises(ValueError):
                    strategies.validate_section({**base, "rows": bad})
        broken_row = {**base, "rows": {"deep": {"star": "bad"}}}
        clean, warnings = strategies.normalize_section(broken_row)
        self.assertEqual(clean["rows"], {})
        self.assertTrue(warnings)
        with self.assertRaises(ValueError):
            strategies.validate_section(broken_row)

    def test_an_ordinary_field_save_never_adds_rows_to_a_store_without_the_key(self):
        self.seed_strategy({"active": "deep", "overrides": {}})
        self.assertFalse(strategy.rows_stored())
        strategy.set_field("prestige.at_level", 180)
        self.assertNotIn("rows", self.saved_strategy())
        self.assertFalse(strategy.rows_stored())
        strategy.reset_field("prestige.at_level")
        self.assertNotIn("rows", self.saved_strategy())

    def test_set_row_reset_row_and_reset_rows_all_leave_the_rows_key(self):
        base = {"active": "deep", "overrides": {}}
        for name, action, previous in (
            ("set_row default", lambda: strategy.set_row(
                "star", default_row("deep", "star"), preset="deep"), True),
            ("set_row changed", lambda: strategy.set_row(
                "star", default_row("deep", "star") | {"auto": "exp"}, preset="deep"), True),
            ("reset_row", lambda: strategy.reset_row("star", preset="deep"), False),
            ("reset_rows", lambda: strategy.reset_rows(preset="deep"), False),
        ):
            with self.subTest(action=name):
                self.seed_strategy(base)
                action()
                stored = self.saved_strategy()
                self.assertIn("rows", stored)
                self.assertIsInstance(stored["rows"], dict)
                if previous:
                    self.assertIn("rows_previous", stored)
                else:
                    self.assertNotIn("rows_previous", stored)
                self.assertTrue(strategy.rows_stored())

    def test_reset_rows_then_load_save_another_field_and_load_keeps_the_reset(self):
        self.seed_strategy({"active": "deep", "overrides": {}})
        custom = default_row("deep", "star") | {"auto": "exp"}
        strategy.set_row("star", custom, preset="deep")
        strategy.reset_rows(preset="deep")
        stored = self.saved_strategy()
        self.assertEqual(stored["rows"], {})
        self.assertEqual(stored["rows_previous"]["deep"]["star"], custom)

        strategy._invalidate_store()
        self.assertEqual(strategy.effective_rows()["star"], default_row("deep", "star"))
        self.assertTrue(strategy.rows_stored())
        # The next carry-over check must see the reset, not write the old
        # settings over it.
        log_count = len(self.logs)
        strategy.store_rows({"deep": {"star": custom}})
        self.assertEqual(self.saved_strategy()["rows"], {})
        self.assertEqual(len(self.logs), log_count)

        strategy.set_field("prestige.at_level", 180)
        stored = self.saved_strategy()
        self.assertEqual(stored["rows"], {})
        self.assertEqual(stored["overrides"]["deep"]["prestige.at_level"], 180)
        strategy._invalidate_store()
        self.assertTrue(strategy.rows_stored())
        self.assertEqual(strategy.effective_rows()["star"], default_row("deep", "star"))


class ComboRowsFirstWriteTest(ComboStoreTestCase):
    def test_store_rows_writes_only_while_absent_and_leaves_defaults_out(self):
        self.seed_strategy({"active": "deep", "overrides": {}})
        self.logs.clear()
        custom_star = default_row("deep", "star") | {"auto": "exp"}
        custom_leveling = default_row("leveling", "other") | {"auto": "mega"}
        rows = {
            "deep": {"star": custom_star, "other": default_row("deep", "other")},
            "leveling": {"other": custom_leveling},
        }
        strategy.store_rows(rows)
        stored = self.saved_strategy()
        self.assertEqual(stored["rows"], {"deep": {"star": custom_star},
                                          "leveling": {"other": custom_leveling}})
        self.assertNotIn("rows_previous", stored)
        self.assertEqual(stored["version"], strategies.STORE_VERSION)
        self.assertTrue(strategy.rows_stored())
        owners = [line for line in self.logs if "[STRATEGY] owner: deep rows:" in line]
        self.assertEqual(len(owners), 1, self.logs)

        # A second call changes nothing, even with different rows, and logs nothing.
        before = self.path.read_text(encoding="utf-8")
        log_count = len(self.logs)
        strategy.store_rows({"deep": {"star": default_row("deep", "star") | {"auto": "mega"}}})
        self.assertEqual(self.saved_strategy()["rows"], stored["rows"])
        self.assertEqual(len(self.logs), log_count)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_store_rows_with_only_defaults_still_marks_the_store_set_up(self):
        self.seed_strategy({"active": "deep", "overrides": {}})
        self.logs.clear()
        strategy.store_rows({"deep": {"star": default_row("deep", "star")}})
        stored = self.saved_strategy()
        self.assertEqual(stored["rows"], {})
        self.assertTrue(strategy.rows_stored())
        self.assertNotIn("rows_previous", stored)
        self.assertEqual(len([line for line in self.logs
                              if "[STRATEGY] owner: deep rows:" in line]), 1)

    def test_store_rows_refuses_bad_input_without_writing(self):
        self.seed_strategy({"active": "deep", "overrides": {}})
        before = self.path.read_text(encoding="utf-8")
        for bad in ([], None, {"ghost": {}}, {"deep": []},
                    {"deep": {"nope": default_row("deep", "star")}},
                    {"deep": {"star": {"auto": "nope", "pulse": "off",
                                       "extra": {"clicks": 0}, "drones": "leave",
                                       "steps": []}}}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    strategy.store_rows(bad)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertFalse(strategy.rows_stored())


class ComboSavedCombosTest(ComboStoreTestCase):
    def test_twenty_saved_combos_are_allowed_and_the_twenty_first_is_refused(self):
        self.seed_strategy({"active": "deep", "overrides": {}})
        value = default_row()
        for index in range(20):
            strategy.save_combo(f"combo {index}", copy.deepcopy(value))
        self.assertEqual(len(self.saved_strategy()["saved_combos"]), 20)
        before = self.path.read_text(encoding="utf-8")
        with self.assertRaises(ValueError):
            strategy.save_combo("twenty-one", copy.deepcopy(value))
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(len(self.saved_strategy()["saved_combos"]), 20)

        # A repeated name replaces its value and does not need a new slot.
        changed = copy.deepcopy(value)
        changed.update({"auto": "exp", "pulse": "off"})
        strategy.save_combo("combo 0", changed)
        saved = self.saved_strategy()["saved_combos"]
        self.assertEqual(len(saved), 20)
        self.assertEqual(saved[0], {"name": "combo 0", "value": combos.validate_row(changed)})
        strategy.delete_combo("combo 1")
        self.assertEqual(len(self.saved_strategy()["saved_combos"]), 19)
        strategy.save_combo("new one", copy.deepcopy(value))
        self.assertEqual(len(self.saved_strategy()["saved_combos"]), 20)

    def test_names_with_slashes_and_odd_characters_round_trip(self):
        self.seed_strategy({"active": "deep", "overrides": {}})
        value = default_row()
        names = ["a/b", "name with spaces", 'quote " and \\ slash', "ünïcode/日本"]
        for index, name in enumerate(names):
            row = copy.deepcopy(value)
            row["extra"] = {"clicks": index}
            strategy.save_combo(name, row)
        saved = {item["name"]: item["value"] for item in strategy.saved_combos()}
        self.assertEqual(set(saved), set(names))
        for index, name in enumerate(names):
            self.assertEqual(saved[name]["extra"], {"clicks": index})
        strategy.delete_combo("a/b")
        self.assertNotIn("a/b", {item["name"] for item in strategy.saved_combos()})

    def test_names_are_trimmed_and_may_not_start_or_end_with_a_slash(self):
        self.seed_strategy({"active": "deep", "overrides": {}})
        value = default_row()
        strategy.save_combo("  hold me  ", value)
        self.assertEqual([item["name"] for item in strategy.saved_combos()], ["hold me"])
        changed = copy.deepcopy(value)
        changed["auto"] = "exp"
        strategy.save_combo(" hold me ", changed)
        saved = strategy.saved_combos()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0], {"name": "hold me", "value": combos.validate_row(changed)})
        strategy.delete_combo("  hold me  ")
        self.assertEqual(strategy.saved_combos(), [])

        self.seed_strategy(self.fixture_section())
        before = self.path.read_text(encoding="utf-8")
        for bad in ("/", "/lead", "trail/", " /lead ", "trail/ ", "/both/"):
            with self.subTest(name=bad):
                with self.assertRaises(ValueError):
                    strategy.save_combo(bad, value)
                with self.assertRaises(ValueError):
                    strategy.delete_combo(bad)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_saved_names_in_a_file_are_trimmed_and_slash_edges_dropped(self):
        good = default_row()
        section = {
            "active": "deep",
            "overrides": {},
            "saved_combos": [
                {"name": "  trimmed  ", "value": good},
                {"name": "/lead", "value": good},
                {"name": "trail/", "value": good},
                {"name": "/", "value": good},
                {"name": "a/b", "value": good},
            ],
        }
        clean, warnings = strategies.normalize_section(section)
        self.assertEqual([item["name"] for item in clean["saved_combos"]], ["trimmed", "a/b"])
        self.assertEqual(len([w for w in warnings if "saved_combos" in w]), 3, warnings)
        with self.assertRaises(ValueError):
            strategies.validate_section(section)

    def test_saved_combo_writes_refuse_a_missing_or_unreadable_store(self):
        value = default_row()
        self.assertFalse(self.path.exists())
        for action in (lambda: strategy.save_combo("hold", value),
                       lambda: strategy.delete_combo("hold")):
            with self.assertRaisesRegex(ValueError, "strategy store is unavailable"):
                action()
        self.assertFalse(self.path.exists())

        self.write({"startup_defaults": {"lootbug_enabled": True}})
        before = self.path.read_text(encoding="utf-8")
        for action in (lambda: strategy.save_combo("hold", value),
                       lambda: strategy.delete_combo("hold")):
            with self.assertRaisesRegex(ValueError, "strategy store is unavailable"):
                action()
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

        self.path.write_text("{not json", encoding="utf-8")
        strategy._invalidate_store()
        before = self.path.read_text(encoding="utf-8")
        with self.assertRaises(strategy.StoreReadError) as caught:
            strategy.save_combo("hold", value)
        self.assertIsInstance(caught.exception, ValueError)
        self.assertIn("JSONDecodeError", str(caught.exception))
        with self.assertRaises(strategy.StoreReadError):
            strategy.delete_combo("hold")
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_bad_names_values_and_unknown_deletes_write_nothing(self):
        value = default_row()
        section = self.fixture_section()
        self.seed_strategy(section)
        before = self.path.read_text(encoding="utf-8")
        for name in ("", "x" * 41, None, 3):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    strategy.save_combo(name, value)
        for bad in (None, {}, {"auto": "plenty"}, {"auto": "nope", "pulse": "off",
                                                   "extra": {"clicks": 0},
                                                   "drones": "leave", "steps": []}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    strategy.save_combo("name", bad)
                with self.assertRaises(ValueError):
                    strategy.set_row("star", bad, preset="deep")
        with self.assertRaises(strategy.ComboNotFound):
            strategy.delete_combo("missing")
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(self.saved_strategy(), section)

    def test_a_failing_write_leaves_the_old_file_byte_for_byte(self):
        section = self.fixture_section()
        self.seed_strategy(section)
        before = self.path.read_text(encoding="utf-8")
        with mock.patch("config.user_overrides.atomic_write_json",
                        side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                strategy.set_row("star", section["rows"]["deep"]["star"] | {"auto": "plenty"},
                                 preset="deep")
            with self.assertRaises(OSError):
                strategy.save_combo("new", default_row())
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        strategy._invalidate_store()
        self.assertEqual(strategy.effective_rows()["star"], section["rows"]["deep"]["star"])


class ComboCardDefaultsTest(ComboStoreTestCase):
    """The card's own settings (owner 2026-12-28): one value for the card,
    stored beside the rows and carried through every other save."""

    def test_an_absent_key_reads_as_the_repo_defaults(self):
        self.seed_strategy({"active": "deep", "overrides": {}})
        self.assertEqual(strategy.combo_defaults(), combos.repo_defaults())

    def test_a_save_stores_only_a_change_and_a_reset_drops_the_key(self):
        self.seed_strategy({"active": "deep", "overrides": {}})
        strategy.set_combo_defaults({"clicks": 6, "clicks_from": 50}, preset="deep")
        self.assertEqual(self.saved_strategy()["combo_defaults"],
                         {"clicks": 6, "clicks_from": 50, "vein_swap": "plenty"})
        self.assertEqual(strategy.combo_defaults()["clicks_from"], 50)
        self.assertTrue(any("card defaults" in line for line in self.logs), self.logs)
        strategy.set_combo_defaults({"vein_swap": "mega"}, preset="deep")
        self.assertEqual(self.saved_strategy()["combo_defaults"],
                         {"clicks": 4, "clicks_from": 43, "vein_swap": "mega"})
        strategy.reset_combo_defaults(preset="deep")
        self.assertNotIn("combo_defaults", self.saved_strategy())
        self.assertEqual(strategy.combo_defaults(), combos.repo_defaults())

    def test_a_bad_value_is_refused_and_a_broken_stored_one_reads_as_the_defaults(self):
        self.seed_strategy({"active": "deep", "overrides": {}})
        for bad in ({"clicks": -1}, {"vein_swap": "veinmorph"}, {"unknown": 1}, "x"):
            with self.assertRaises(ValueError, msg=bad):
                strategy.set_combo_defaults(bad, preset="deep")
        self.assertNotIn("combo_defaults", self.saved_strategy())
        self.seed_strategy({"active": "deep", "overrides": {},
                            "combo_defaults": {"clicks": "lots"}})
        self.assertEqual(strategy.combo_defaults(), combos.repo_defaults())

    def test_a_row_save_keeps_the_card_settings(self):
        self.seed_strategy({"active": "deep", "overrides": {},
                            "combo_defaults": {"clicks": 6, "clicks_from": 50,
                                               "vein_swap": "exp"}})
        changed = default_row("deep", "star")
        changed["auto"] = "exp"
        strategy.set_row("star", changed, preset="deep")
        self.assertEqual(self.saved_strategy()["combo_defaults"],
                         {"clicks": 6, "clicks_from": 50, "vein_swap": "exp"})
        strategy.reset_rows(preset="deep")
        self.assertEqual(self.saved_strategy()["combo_defaults"]["clicks"], 6)

    def test_the_stale_preset_check_applies(self):
        self.seed_strategy({"active": "deep", "overrides": {}})
        with self.assertRaises(strategy.StalePreset):
            strategy.set_combo_defaults({"clicks": 1}, preset="leveling")


class ComboStoreMigrationTest(ComboStoreTestCase):
    def test_a_version_5_store_hands_the_repeated_clicks_to_the_card(self):
        # Owner 2026-12-28: the clicks moved to the card. Version 6 takes them
        # out of a row that only repeated the old per-row default.
        plain = default_row("deep", "star")
        plain["extra"] = {"clicks": 0}
        plain["steps"] = [{"from": 43, "extra": {"clicks": 4}}]
        own = default_row("deep", "other")
        own["extra"] = {"clicks": 0}
        own["steps"] = [{"from": 43, "extra": {"clicks": 9}}]
        bomb = default_row("leveling", "star")
        bomb.update({"auto": "exp", "extra": {"clicks": 0},
                     "steps": [{"from": 43, "extra": {"clicks": 4}}]})
        self.seed_strategy({"active": "deep", "version": 5, "overrides": {},
                            "rows": {"deep": {"star": plain, "other": own},
                                     "leveling": {"star": bomb}}})
        self.assertIsNotNone(strategy._upgrade_store({}))
        stored = self.saved_strategy()
        self.assertEqual(stored["version"], strategies.STORE_VERSION)
        # The row that only repeated the default is gone: it is the preset's now.
        self.assertNotIn("star", stored["rows"].get("deep", {}))
        self.assertEqual(strategy.effective_rows("deep")["star"],
                         default_row("deep", "star"))
        # Its own 9 clicks are an override and stay, with the bomb row's clicks.
        self.assertEqual(stored["rows"]["deep"]["other"], own)
        kept = stored["rows"]["leveling"]["star"]
        self.assertEqual(kept["auto"], "exp")
        self.assertNotIn("extra", kept)
        self.assertEqual(kept["steps"], [])
        self.assertTrue(any("clicks default" in w for w in self.warnings), self.warnings)


    def test_a_version_4_store_is_upgraded_to_5_with_nothing_else_changed(self):
        section = self.fixture_section()
        section["version"] = 4
        self.seed_strategy(section)
        result = strategy._upgrade_store({})
        self.assertIsNotNone(result)
        stored = self.saved_strategy()
        self.assertEqual(stored["version"], strategies.STORE_VERSION)
        self.assertEqual(stored["active"], section["active"])
        self.assertEqual(stored["overrides"], section["overrides"])
        self.assertEqual(stored["rows"], section["rows"])
        self.assertEqual(stored["rows_previous"], section["rows_previous"])
        self.assertEqual(stored["saved_combos"], section["saved_combos"])
        self.assertEqual(strategy.current().prestige.at_level, 171)
        self.assertEqual(strategy.effective_rows("deep")["star"], section["rows"]["deep"]["star"])

    def test_a_broken_row_beside_an_armed_prestige_rule_leaves_the_rule_alone(self):
        armed = {"active": "deep", "version": 4,
                 "overrides": {"deep": {"prestige.armed_by_owner": True,
                                        "prestige.at_level": 171}}}
        broken = copy.deepcopy(armed)
        good_row = default_row("deep", "other")
        broken["rows"] = {
            "deep": {"star": {"auto": "nope", "pulse": "off",
                              "extra": {"clicks": 0}, "drones": "leave", "steps": []},
                     "other": good_row},
            "ghost": {"star": good_row},
        }
        broken["rows_previous"] = {"deep": {"star": "not a row"}}
        broken["saved_combos"] = [
            {"name": "good", "value": default_row("deep", "star")},
            {"name": "", "value": good_row},
            {"name": "bad part", "value": {"auto": "plenty", "pulse": "transmuter",
                                           "extra": {"clicks": 0}, "drones": "leave",
                                           "steps": [], "junk": 1}},
        ]
        clean = strategies.normalize_section(armed)[0]
        clean_broken, warnings = strategies.normalize_section(broken)
        # The armed rule, level and marker are exactly what they were.
        self.assertEqual(clean_broken["overrides"], clean["overrides"])
        self.assertEqual(clean_broken["overrides"]["deep"],
                         {"prestige.armed_by_owner": True, "prestige.at_level": 171})
        self.assertTrue(strategies.is_prestiging(clean_broken))
        self.assertTrue(strategies.is_prestiging(clean))
        self.assertEqual(strategies.resolve(clean_broken["active"],
                                           clean_broken["overrides"]["deep"]),
                         strategies.resolve(clean["active"], clean["overrides"]["deep"]))
        # The invalid row is dropped with a warning; the good one and good saved combo stay.
        self.assertEqual(clean_broken["rows"], {"deep": {"other": good_row}})
        self.assertNotIn("rows_previous", clean_broken)
        self.assertEqual([item["name"] for item in clean_broken["saved_combos"]], ["good"])
        self.assertTrue(any("strategy.rows.deep.star" in w for w in warnings), warnings)
        self.assertTrue(any("strategy.rows.deep.ghost" in w or "strategy.rows.ghost" in w
                            for w in warnings), warnings)
        self.assertTrue(any("strategy.rows_previous.deep.star" in w for w in warnings), warnings)
        self.assertTrue(any("strategy.saved_combos[1].name" in w for w in warnings), warnings)
        # The same document is refused on the strict API path.
        with self.assertRaises(ValueError):
            strategies.validate_section(broken)
        self.assertEqual(strategies.validate_section({
            "active": "pets", "overrides": {}, "saved_combos": [
                {"name": "ok", "value": good_row}]})["saved_combos"][0]["name"], "ok")

    def test_unknown_parts_never_force_never_or_touch_prestige_fields(self):
        section = {"active": "pets", "version": 5,
                   "overrides": {"pets": {"prestige.armed_by_owner": True}},
                   "rows": {"pets": {"star": {"auto": "plenty", "pulse": "transmuter",
                                               "extra": {"clicks": 0}, "drones": "leave",
                                               "steps": [{"from": 43, "bogus": 1}]}}}}
        clean, warnings = strategies.normalize_section(section)
        self.assertEqual(clean["overrides"], section["overrides"])
        self.assertTrue(strategies.is_prestiging(clean))
        # The rows object is present, so it counts as set up even though its
        # only row was dropped.
        self.assertEqual(clean["rows"], {})
        self.assertTrue(warnings)

    def test_normalize_accepts_a_complete_combo_store_and_strict_validates_it(self):
        section = self.fixture_section()
        self.seed_strategy(section)
        clean, warnings = strategies.normalize_section(section)
        self.assertEqual(warnings, [])
        self.assertEqual(clean, strategies.validate_section(section))
        self.assertEqual(set(clean["saved_combos"][0]), {"name", "value"})
        self.assertEqual(clean["rows_previous"], section["rows_previous"])
        bad = copy.deepcopy(section)
        bad["rows"]["deep"]["star"]["auto"] = "nope"
        with self.assertRaises(ValueError):
            strategies.validate_section(bad)
        bad = copy.deepcopy(section)
        bad["rows"]["ghost"] = {"star": default_row()}
        with self.assertRaises(ValueError):
            strategies.validate_section(bad)
        bad = copy.deepcopy(section)
        bad["saved_combos"][0]["what"] = 1
        with self.assertRaises(ValueError):
            strategies.validate_section(bad)
        bad = copy.deepcopy(section)
        bad["saved_combos"] = [{"name": f"c{i}", "value": default_row()} for i in range(21)]
        with self.assertRaises(ValueError):
            strategies.validate_section(bad)


class SettingsWritesKeepTheRowsTest(unittest.TestCase):
    """2026-12-27, live: every settings patch (also the stats export's
    GAME_SPEED) dropped `strategy.rows`, and the old settings came back."""

    def setUp(self):
        import tempfile
        from web import config_api
        tmp = tempfile.TemporaryDirectory(prefix="combo-settings-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "config").mkdir()
        self.path = root / "config" / "user_settings.json"
        row = copy.deepcopy(strategies.COMBO_ROWS["deep"]["other"])
        row["auto"] = "exp"
        self.stored = {
            "active": "deep", "version": strategies.STORE_VERSION,
            "overrides": {"deep": {"drones.switching": False}},
            "rows": {"deep": {"other": row}},
            "rows_previous": {"deep": {"other": copy.deepcopy(
                strategies.COMBO_ROWS["deep"]["other"])}},
            "saved_combos": [{"name": "Night", "value": row}],
            "combo_defaults": {"clicks": 6, "clicks_from": 50, "vein_swap": "exp"},
        }
        # what the store itself keeps of it, defaults filled in
        self.stored = strategies.validate_section(self.stored)
        self.path.write_text(json.dumps({"strategy": self.stored}), encoding="utf-8")
        self.api = config_api
        for patcher in (mock.patch.object(config_api, "BASE_DIR", root),
                        mock.patch.object(config_api, "_push_log", lambda *a, **k: None),
                        mock.patch("core.file_logger.bot_log", lambda *a, **k: None),
                        mock.patch.object(s, "GAME_SPEED", 2.25, create=True)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["strategy"]

    def test_the_store_has_every_part_this_test_is_about(self):
        for key in ("rows", "rows_previous", "saved_combos", "combo_defaults"):
            self.assertIn(key, self.stored)

    def test_a_settings_patch_keeps_rows_previous_and_saved_combos(self):
        from config import registry
        section = registry.by_key("GAME_SPEED").section
        self.api.patch_settings({section: {"GAME_SPEED": 3.23}}, source="stats export")
        self.assertEqual(self.saved(), self.stored)

    def test_a_restart_loads_the_rows_without_dropping_anything(self):
        from config import user_overrides
        loaded = user_overrides.load_user_settings(self.path.parent.parent)
        self.assertEqual(loaded["strategy"], self.stored)
        self.assertEqual(user_overrides.dropped_settings(), {})

    def test_a_salvage_for_another_bad_key_keeps_the_rows(self):
        data = {"strategy": self.stored, "tuning": {"NO_SUCH_KEY": 1}}
        from config import user_overrides
        kept = user_overrides.salvage_user_settings(data)
        self.assertEqual(kept["strategy"], self.stored)

    def test_every_strategy_store_key_is_known_to_the_settings_check(self):
        from config import user_overrides
        clean = user_overrides.normalize_user_settings({"strategy": self.stored})
        self.assertEqual(clean["strategy"], self.stored)


if __name__ == "__main__":
    unittest.main()
