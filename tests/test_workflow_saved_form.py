"""docs/SIMPLIFY_PLAN.md S7: config/user_workflows.json holds only the
workflows that differ from the shipped ones, and a saved workflow that names
a removed step type or condition kind keeps loading."""
import copy
import json
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch

from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config import config_workflows as cw                      # noqa: E402
from config.validation import (CONDITION_LEAF_KINDS, RETIRED_CONDITION_KINDS, STEPS,   # noqa: E402
                               validate_workflows)
from web import config_api                                     # noqa: E402


def shipped():
    return validate_workflows(copy.deepcopy(cw._DEFAULT_WORKFLOWS), max_if_depth=cw.max_if_depth())


class SavedFormTest(unittest.TestCase):
    def test_the_shipped_collection_saves_as_nothing(self):
        self.assertEqual(cw.saved_form(shipped()), {"format": 2, "removed": [], "workflows": {}})

    def test_only_a_changed_a_new_and_a_deleted_workflow_are_written(self):
        data = shipped()
        data["craft_and_buy"]["triggers"] = [{"every_s": 77}]
        data["mine"] = {"triggers": [], "steps": [{"type": "wait", "seconds": 1}]}
        del data["event_collect"]
        del data["lootbug"]                     # restored on load anyway: not recorded
        data = validate_workflows(data, max_if_depth=cw.max_if_depth())
        saved = cw.saved_form(data)
        self.assertEqual(sorted(saved["workflows"]), ["craft_and_buy", "mine"])
        self.assertEqual(saved["removed"], ["event_collect"])
        full = cw.full_collection(json.loads(json.dumps(saved)))
        self.assertEqual(full["craft_and_buy"]["triggers"], [{"every_s": 77}])
        self.assertNotIn("event_collect", full)
        self.assertIn("lootbug", full)
        self.assertEqual(full["floor_manager"], cw._DEFAULT_WORKFLOWS["floor_manager"])
        self.assertIsNot(full["floor_manager"], cw._DEFAULT_WORKFLOWS["floor_manager"])

    def test_a_shipped_change_reaches_an_install_that_did_not_edit_that_workflow(self):
        data = shipped()
        data["craft_and_buy"]["triggers"] = [{"every_s": 77}]
        saved = cw.saved_form(data)
        newer = copy.deepcopy(cw._DEFAULT_WORKFLOWS)
        newer["event_collect"]["description"] = "a later shipped text"
        newer["craft_and_buy"]["description"] = "a later shipped text"
        with patch.object(cw, "_DEFAULT_WORKFLOWS", newer):
            full = cw.full_collection(saved)
        self.assertEqual(full["event_collect"]["description"], "a later shipped text")
        self.assertNotEqual(full["craft_and_buy"].get("description"), "a later shipped text")
        self.assertEqual(full["craft_and_buy"]["triggers"], [{"every_s": 77}])

    def test_a_file_saved_before_the_format_is_the_whole_collection(self):
        old = {"only": {"triggers": [], "steps": []}}
        self.assertIs(cw.full_collection(old), old)

    def test_a_broken_format_two_file_is_refused(self):
        for bad in ({"format": 3, "workflows": {}, "removed": []},
                    {"format": 2, "workflows": [], "removed": []},
                    {"format": 2, "workflows": {}, "removed": "event_collect"},
                    {"format": 2}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cw.full_collection(bad)

    def test_the_save_route_writes_the_differences_and_the_load_gives_the_collection_back(self):
        posted = shipped()
        posted["craft_and_buy"]["triggers"] = [{"every_s": 77}]
        del posted["event_collect"]
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            app = Flask(__name__)
            app.register_blueprint(config_api.config_bp)
            with patch.object(config_api, "BASE_DIR", root), patch.object(config_api, "_push_log"):
                response = app.test_client().post("/api/config/workflows/full", json=posted)
            self.assertEqual(response.status_code, 200, response.get_json())
            written = json.loads((root / "config/user_workflows.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(written), ["format", "removed", "workflows"])
            self.assertEqual(list(written["workflows"]), ["craft_and_buy"])
            self.assertEqual(written["removed"], ["event_collect"])
            with patch.object(cw, "BASE_DIR", root), warnings.catch_warnings():
                warnings.simplefilter("error")
                loaded = cw.load_workflow_definitions()
            self.assertEqual(loaded, validate_workflows(posted, max_if_depth=cw.max_if_depth()))


class RemovedKindsTest(unittest.TestCase):
    def load(self, saved):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            (root / "config/user_workflows.json").write_text(json.dumps(saved), encoding="utf-8")
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                with patch.object(cw, "BASE_DIR", root):
                    return cw.load_workflow_definitions(), [str(w.message) for w in caught]

    def test_no_shipped_workflow_names_a_removed_kind(self):
        text = json.dumps(cw._DEFAULT_WORKFLOWS)
        for kind in cw.REMOVED_STEPS + RETIRED_CONDITION_KINDS:
            self.assertNotIn(f'"{kind}"', text, kind)
        for kind in cw.REMOVED_STEPS:
            self.assertNotIn(kind, STEPS)
        self.assertFalse(set(RETIRED_CONDITION_KINDS) & set(CONDITION_LEAF_KINDS))

    def test_a_saved_workflow_loses_only_the_steps_of_a_removed_type(self):
        steps = [{"type": "tap_xy", "x": 1, "y": 2},
                 {"type": "rainbow_check", "roi": [0, 0, 10, 10]},
                 {"type": "if", "branches": [{"condition": {"kind": "last_step_ok"}, "steps": [
                     {"type": "read_number", "roi": [0, 0, 10, 10], "key": "k"},
                     {"type": "wait", "seconds": 1}]}],
                  "else_steps": [{"type": "item_cooldown", "key": "k", "seconds": 60},
                                 {"type": "click_rotating", "template": "x"},
                                 {"type": "hold_and_wiggle", "roi": [0, 0, 10, 10]}]}]
        for saved in ({"format": 2, "removed": [], "workflows": {"mine": {"triggers": [], "steps": steps}}},
                      {"mine": {"triggers": [], "steps": steps}}):
            with self.subTest(old_file="format" not in saved):
                loaded, messages = self.load(copy.deepcopy(saved))
                kept = loaded["mine"]["steps"]
                self.assertEqual([step["type"] for step in kept], ["tap_xy", "if"])
                self.assertEqual([step["type"] for step in kept[1]["branches"][0]["steps"]], ["wait"])
                self.assertEqual(kept[1]["else_steps"], [])
                self.assertTrue(any("workflow mine: 5 step(s) of a removed type dropped" in m
                                    for m in messages), messages)

    def test_a_saved_workflow_with_a_removed_condition_loads_with_a_warning(self):
        steps = [{"type": "if", "branches": [{"condition": {"kind": "all", "conditions": [
            {"kind": "floor_free"}, {"kind": "not", "condition": {"kind": "delve_on"}}]},
            "steps": [{"type": "wait", "seconds": 1}]}]}]
        loaded, messages = self.load({"format": 2, "removed": [],
                                      "workflows": {"mine": {"triggers": [], "steps": steps}}})
        self.assertEqual(loaded["mine"]["steps"][0]["branches"][0]["condition"]["conditions"][0],
                         {"kind": "floor_free"})
        self.assertTrue(any("workflow mine: condition(s) delve_on, floor_free were removed" in m
                            for m in messages), messages)


if __name__ == "__main__":
    unittest.main()
