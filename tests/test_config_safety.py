"""Configuration validation and real atomic file operations; no bot or ADB."""
from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
import tempfile
import unittest
import warnings
from unittest.mock import patch

from flask import Flask
from config import json_store
from config.user_overrides import normalize_user_settings, load_user_settings, apply_overrides_to_settings
from config.validation import validate_workflows
import test_founders as helpers

ROOT = Path(__file__).resolve().parent.parent


class SettingsValidationTests(unittest.TestCase):
    def test_visibility_overrides_and_legacy_level_switch_have_one_canonical_value(self):
        payload = {"startup_defaults": {"gem_statistics_enabled": False,
                   "screenshot_visible": False, "detect_level_enabled": False},
                   "detect_level": {"DETECT_LEVEL_ENABLED": True}}
        result = normalize_user_settings(payload)
        self.assertNotIn("DETECT_LEVEL_ENABLED", result["detect_level"])
        self.assertTrue(result["startup_defaults"]["detect_level_enabled"])
        self.assertEqual(normalize_user_settings(result), result)
        settings = {}
        apply_overrides_to_settings(settings, result)
        self.assertFalse(settings["GEM_STATISTICS_ENABLED_DEFAULT"])
        self.assertFalse(settings["SCREENSHOT_VISIBLE_DEFAULT"])
        self.assertTrue(settings["DETECT_LEVEL_ENABLED"])
        result["startup_defaults"]["detect_level_enabled"] = False
        apply_overrides_to_settings(settings, result)
        self.assertFalse(settings["DETECT_LEVEL_ENABLED"])

    def test_rejects_invalid_shapes_types_and_ranges(self):
        invalid = [None, [], {"adb": []}, {"unknown": {}},
            {"adb": {"ADB_AUTO_CONNECT": "false"}}, {"adb": {"ADB_MAX_RETRIES": 0}},
            {"adb": {"ADB_SCAN_PORTS": [65536]}}, {"adb": {"ADB_SCAN_PORTS": [True]}},
            {"startup_defaults": {"workflows_enabled": "false"}},
            {"freebies": {"FREEBIES_MATCH_THRESHOLD": 1.1}},
            {"freebies": {"FREEBIES_TAP_JITTER_PX": -1}},
            {"freebies": {"FREEBIES_SCROLL_ATTEMPTS": 1.5}},
            {"founders": {"FOUNDERS_DETECT_ROI": [1, 2, 1, 8]}},
            {"notices": {"NOTICES_MAX_PER_CYCLE": 0}},
            {"lootbug": {"LOOTBUG_MATCH_THRESHOLD": 1.1}},
            {"notices": {"NOTICES_TAP_X": -1}},
            {"workflows": {"WORKFLOWS_SCREEN_REUSE_AGE_S": float("nan")}},
            {"workflows": {"WORKFLOWS_BUSY_RETRY_S": float("inf")}},
            {"workflows": {"WORKFLOWS_BUSY_RETRY_S": 10 ** 1000}},
            {"screenshot_capture": {"SCREENSHOT_RETRY_DELAY_S": 10 ** 1000}},
            {"scroll": {"SCROLL_DEFAULT_SPEED": "typo"}},
            {"scroll": {"SCROLL_DEFAULT_AREA": [0, 0, 10, 10], "SCROLL_EDGE_PADDING_PX": 5}},
            {"screenshot_viewer": {"SCREENSHOT_VIEWER_FILES": ["../secret.png"]}}]
        for data in invalid:
            with self.subTest(data=data), self.assertRaises(ValueError):
                normalize_user_settings(data)

    def test_invalid_local_settings_warn_without_changing_file(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            path = root / "config/user_settings.json"
            path.write_text('{"freebies":{"FREEBIES_MATCH_THRESHOLD":1.1}}')
            original = path.read_bytes()
            with self.assertWarns(RuntimeWarning):
                self.assertEqual(load_user_settings(root), {})
            self.assertEqual(path.read_bytes(), original)

    def test_saved_workflows_enabled_is_kept_and_silent(self):
        from config.user_overrides import startup_workflows_enabled
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            path = root / "config/user_settings.json"
            for saved in (True, False):
                path.write_text(json.dumps(
                    {"startup_defaults": {"workflows_enabled": saved}}), encoding="utf-8")
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    loaded = load_user_settings(root)
                self.assertEqual(caught, [])
                self.assertIs(loaded["startup_defaults"]["workflows_enabled"], saved)
                self.assertIs(startup_workflows_enabled(root), saved)
                settings = {}
                apply_overrides_to_settings(settings, loaded)
                self.assertNotIn("WORKFLOWS_ENABLED_DEFAULT", settings)


class SalvageTests(unittest.TestCase):
    """One bad saved key drops only itself (coordinator 2026-12-12)."""

    def test_one_bad_key_keeps_the_others(self):
        from config import user_overrides
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            (root / "config/user_settings.json").write_text(
                '{"floors":{"FLOOR_PRIORITY":"stars","NO_SUCH_FIELD":1,"STAR_MAX_FLOOR":66},'
                '"freebies":{"FREEBIES_MATCH_THRESHOLD":1.1},"no_such_section":{"X":1}}')
            with self.assertWarns(RuntimeWarning):
                expected = load_user_settings(root)
            self.assertEqual(expected["account"]["veins_unlocked_to"], 66)
            self.assertNotIn("floors", expected)
            self.assertIn("floors.NO_SUCH_FIELD", user_overrides.DROPPED)
            self.assertIn("freebies.FREEBIES_MATCH_THRESHOLD", user_overrides.DROPPED)
            self.assertIn("no_such_section.X", user_overrides.DROPPED)

    def test_retired_star_settings_load_silently_and_keep_other_overrides(self):
        import warnings
        from config import user_overrides
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            (root / "config/user_settings.json").write_text(
                '{"star_stream":{"STAR_STREAM_MODE":"on"},'
                '"star_catcher":{"STAR_CATCHER_SETTLE_S":0.6},'
                '"stars":{"STAR_PREFER_ZONE":"deepest"}}')
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                loaded = load_user_settings(root)
            self.assertEqual(caught, [])
            self.assertEqual(user_overrides.DROPPED, {})
            self.assertEqual(loaded["stars"], {"STAR_PRIORITY": ["deepest"]})   # carried, old key gone

    def test_live_file_loads_without_drops(self):
        from config import user_overrides
        live = Path.home() / "repos/Idle-Obelisk-Miner-Bot/config/user_settings.json"
        if not live.exists():
            self.skipTest("no live settings file here")
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            (root / "config/user_settings.json").write_bytes(live.read_bytes())
            self.assertTrue(load_user_settings(root))
            self.assertEqual(user_overrides.DROPPED, {})


class WorkflowValidationTests(unittest.TestCase):
    def test_rejects_malformed_steps_and_conditions(self):
        bad_steps = [None, {"type": "typo"}, {"type": []},
            {"type": "tap_xy", "x": True, "y": 1},
            {"type": "tap_roi", "roi": [1, 2, 1, 4]},
            {"type": "wait", "seconds": float("nan")},
            {"type": "tap_xy", "x": 1, "y": 2, "count": -1},
            {"type": "call_workflow", "target": "absent"},
            {"type": "click_template", "template": "../secret"},
            {"type": "if", "branches": "bad"},
            {"type": "if", "branches": [{"condition": {"kind": "level_eq", "value": None}}]},
            # four levels of if (default WORKFLOWS_MAX_IF_DEPTH is 3)
            {"type": "if", "else_steps": [{"type": "if", "else_steps": [
                {"type": "if", "else_steps": [{"type": "if"}]}]}]}]
        for step in bad_steps:
            with self.subTest(step=step), self.assertRaises(ValueError):
                validate_workflows({"wf": {"steps": [step]}})
        for data in (None, [], {"wf": []}, {"wf": {"triggers": "bad"}},
                     {"wf": {"ignore_action_lock": "false"}}, {"wf": {"steps": None}}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                validate_workflows(data)

    def test_rejects_workflow_slugs_that_could_collide_with_reserved_hit_keys(self):
        for bad in ("@stars", "@anything", "", " "):
            with self.subTest(slug=bad), self.assertRaises(ValueError):
                validate_workflows({bad: {"steps": []}})
        # names saved by an older version or by hand must not reject the whole file
        validate_workflows({name: {"steps": []} for name in (
            "star_catcher", "freebies", "bad-slug", "Upper", "has space")})

    def test_preserves_optional_semantics_drafts_and_legacy_default_scroll(self):
        data = {"wf": {"triggers": [{"every_s": 60}], "log_level": "", "steps": [
            {"type": "swipe", "area": [0], "count": None, "duration_ms": None},
            {"type": "click_template", "template": "x", "optional": True, "roi": [], "hold_ms": None},
            {"type": "call_workflow", "target": "", "_disabled": True}]}}
        original = copy.deepcopy(data)
        result = validate_workflows(data)
        self.assertEqual(result["wf"]["triggers"], [{"every_s": 60}])
        self.assertIsNone(result["wf"]["steps"][0]["area"])
        self.assertEqual(data, original)
        self.assertEqual(validate_workflows({}), {})  # deleting the last WF stays deleted

    def test_builtins_validate_without_local_json(self):
        module = helpers.load_module("workflow_defaults_validation", "config/config_workflows.py")
        self.assertTrue(validate_workflows(module._DEFAULT_WORKFLOWS))

    def test_local_loader_accepts_empty_document_and_never_mutates_active_definitions(self):
        module = helpers.load_module("workflow_loader_validation", "config/config_workflows.py")
        active = module.WORKFLOWS
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            path = root / "config/user_workflows.json"
            with patch.object(module, "BASE_DIR", root):
                self.assertEqual(module.load_workflow_definitions(), validate_workflows(module._DEFAULT_WORKFLOWS))
                path.write_text("{}")
                with self.assertWarns(RuntimeWarning):
                    restored = module.load_workflow_definitions()
                self.assertEqual(set(restored), set(module.RESTORED_WORKFLOWS))
                for content in ("{broken", "[]", '{"a":{"steps":[{"type":"unknown"}]}}'):
                    path.write_text(content)
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", RuntimeWarning)
                        with self.assertRaises(ValueError):
                            module.load_workflow_definitions()
                    self.assertIs(module.WORKFLOWS, active)
                    self.assertEqual(path.read_text(), content)

    def test_saved_collection_restores_missing_worker_workflows_and_keeps_saved_ones(self):
        module = helpers.load_module("workflow_loader_restore", "config/config_workflows.py")
        saved = {
            "active": {"interval_s": 90, "steps": []},
            "founders": {"triggers": [], "steps": [
                {"type": "tap_xy", "x": 1, "y": 2, "note": "my founders edit"}]},
        }
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            (root / "temp").mkdir()
            path = root / "config/user_workflows.json"
            path.write_text(json.dumps(saved), encoding="utf-8")
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                with patch.object(module, "BASE_DIR", root):
                    loaded = module.load_workflow_definitions()
            self.assertEqual(len(caught), 1)
            message = str(caught[0].message)
            self.assertIn("lootbug, freebies, notices", message)
            self.assertNotIn("\n", message)
            self.assertEqual(loaded["founders"]["steps"], saved["founders"]["steps"])
            self.assertEqual(loaded["active"]["triggers"], [{"every_s": 90}])
            for slug in ("lootbug", "freebies", "notices"):
                self.assertEqual(loaded[slug], module._DEFAULT_WORKFLOWS[slug])
                self.assertIsNot(loaded[slug], module._DEFAULT_WORKFLOWS[slug])
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), saved)
            (root / "temp" / "workflow_auto.json").write_text(json.dumps({"lootbug": True}))
            from features import workflows as wfmod
            with patch.object(wfmod.s, "TEMP_DIR", root / "temp"):
                self.assertTrue(wfmod._new_runtime_entry(loaded["lootbug"], "lootbug")["enabled"])
            # The editor saves the loaded collection back with all four present.
            api = helpers.load_module("workflow_loader_restore_api", "web/config_api.py")
            app = Flask(__name__)
            app.register_blueprint(api.config_bp)
            with patch.object(api, "BASE_DIR", root), patch.object(api, "_push_log"):
                response = app.test_client().post("/api/config/workflows/full", json=loaded)
            self.assertEqual(response.status_code, 200, response.get_json())
            # Only what differs from the shipped workflows is written (S7): the
            # two saved ones, and the shipped ones this old file lacked as removed.
            saved_again = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved_again["format"], 2)
            self.assertEqual(sorted(saved_again["workflows"]), ["active", "founders"])
            self.assertIn("craft_and_buy", saved_again["removed"])
            for slug in ("lootbug", "freebies", "notices"):
                self.assertNotIn(slug, saved_again["removed"])
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                with patch.object(module, "BASE_DIR", root):
                    again = module.load_workflow_definitions()
            self.assertEqual(again, loaded)
            self.assertEqual(caught, [])

    def test_old_user_definitions_translate_to_triggers_and_shipped_watchers(self):
        module = helpers.load_module("workflow_loader_translation", "config/config_workflows.py")
        old = {
            "buff_totem": {"inactive": False, "enabled_default": False, "interval_s": 600,
                           "interval_variance_pct": 0, "display": "watch", "steps": []},
            "stats_panel_open": {"inactive": True, "interval_s": 600, "display": "watch", "steps": []},
            "active": {"inactive": False, "manual_only": False, "interval_s": 90,
                       "interval_variance_pct": 12, "display": "watch", "steps": []},
            "manual": {"manual_only": True, "interval_s": 30, "steps": []},
            "inactive_only": {"inactive": True, "interval_s": 30, "steps": []},
            "prestige": {"inactive": True, "interval_s": 60, "steps": []},
            # the triggers form of 2026-12-22, which still had `inactive`
            "new_inactive": {"inactive": True, "triggers": [{"every_s": 60}], "steps": []},
            "new_active": {"inactive": False, "triggers": [{"every_s": 60}], "steps": []},
            "catch_stars": {"inactive": False, "triggers": [{"every_s": 5}],
                            "steps": [{"type": "catch_moving", "kind": "stars"}]},
        }
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            (root / "config/user_workflows.json").write_text(json.dumps(old), encoding="utf-8")
            with warnings.catch_warnings(), patch.object(module, "BASE_DIR", root):
                warnings.simplefilter("ignore", RuntimeWarning)
                result = module.load_workflow_definitions()
        totem = result["buff_totem"]
        self.assertEqual(totem["triggers"], [
            {"watcher": "buff_bomb_recharge", "priority": "urgent", "expires_s": 45.0, "cooldown_s": 30.0}])
        self.assertTrue(totem["enabled_default"])
        panel = result["stats_panel_open"]
        self.assertEqual(panel["triggers"], [{"watcher": "stats_panel_closed", "cooldown_s": 120.0}])
        self.assertTrue(panel["enabled_default"])
        self.assertEqual(result["active"]["triggers"], [{"every_s": 90, "variance_pct": 12}])
        self.assertEqual(result["manual"]["triggers"], [])
        self.assertEqual(result["inactive_only"]["triggers"], [])
        self.assertEqual(result["prestige"]["triggers"], [])
        self.assertEqual(result["new_inactive"]["triggers"], [])
        self.assertEqual(result["new_active"]["triggers"], [{"every_s": 60}])
        self.assertNotIn("catch_stars", result)
        old.pop("catch_stars")
        for slug in old:
            for removed in ("inactive", "interval_s", "interval_variance_pct", "display"):
                self.assertNotIn(removed, result[slug], (slug, removed))

    def test_loader_rejects_an_inactive_value_that_is_not_a_boolean(self):
        module = helpers.load_module("workflow_loader_bad_inactive", "config/config_workflows.py")
        for shape in ({"triggers": [{"every_s": 60}]}, {"interval_s": 60}):
            with self.subTest(shape), tempfile.TemporaryDirectory(dir=ROOT) as directory:
                root = Path(directory)
                (root / "config").mkdir()
                (root / "config/user_workflows.json").write_text(
                    json.dumps({"a": {"inactive": "no", "steps": [], **shape}}), encoding="utf-8")
                with warnings.catch_warnings(), patch.object(module, "BASE_DIR", root):
                    warnings.simplefilter("ignore", RuntimeWarning)
                    with self.assertRaisesRegex(ValueError, "inactive"):
                        module.load_workflow_definitions()

    def test_saved_workflow_auto_wins_over_a_translated_default(self):
        module = helpers.load_module("workflow_loader_saved_auto", "config/config_workflows.py")
        from features import workflows as wfmod
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            (root / "config/user_workflows.json").write_text(json.dumps({
                "buff_totem": {"inactive": True, "enabled_default": False, "interval_s": 600, "steps": []},
                "active": {"interval_s": 90, "steps": []},
            }), encoding="utf-8")
            with warnings.catch_warnings(), patch.object(module, "BASE_DIR", root):
                warnings.simplefilter("ignore", RuntimeWarning)
                loaded = module.load_workflow_definitions()
            (root / "workflow_auto.json").write_text(
                json.dumps({"buff_totem": False, "active": True}), encoding="utf-8")
            with patch.object(wfmod.s, "TEMP_DIR", root):
                self.assertFalse(wfmod._new_runtime_entry(loaded["buff_totem"], "buff_totem")["enabled"])
                self.assertTrue(wfmod._new_runtime_entry(loaded["active"], "active")["enabled"])

    def test_loader_rejects_a_trigger_with_an_unknown_watcher(self):
        module = helpers.load_module("workflow_loader_watchers", "config/config_workflows.py")
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            path = root / "config/user_workflows.json"
            path.write_text(json.dumps({"a": {"triggers": [{"watcher": "no_such_watcher"}], "steps": []}}),
                            encoding="utf-8")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                with patch.object(module, "BASE_DIR", root), \
                        self.assertRaisesRegex(ValueError, "unknown watcher"):
                    module.load_workflow_definitions()
            path.write_text(json.dumps({"a": {"triggers": [{"watcher": "exp_buff"}], "steps": []}}),
                            encoding="utf-8")
            with warnings.catch_warnings(), patch.object(module, "BASE_DIR", root):
                warnings.simplefilter("ignore", RuntimeWarning)
                self.assertEqual(module.load_workflow_definitions()["a"]["triggers"],
                                 [{"watcher": "exp_buff"}])

    def test_a_saved_grainbow_step_and_workflow_are_dropped_and_the_rest_loads(self):
        """docs/COMBO_ROWS_PLAN.md PR 1: a saved collection with the removed
        `grainbow_fire` workflow (even edited) and a custom workflow with the
        removed `grainbow` / `farm_pulse` steps loads without error and keeps
        everything else."""
        module = helpers.load_module("workflow_loader_grainbow", "config/config_workflows.py")
        saved = {
            "grainbow_fire": {"triggers": [{"watcher": "rainbow_floor"}],
                              "steps": [{"type": "tap_xy", "x": 1, "y": 2}]},
            "edited_grainbow": {"triggers": [{"every_s": 30}],
                                "steps": [{"type": "tap_xy", "x": 10, "y": 20},
                                          {"type": "grainbow"},
                                          {"type": "if",
                                           "branches": [{"condition": {"kind": "star_floor_active"},
                                                         "steps": [{"type": "farm_pulse"}]}],
                                           "else_steps": [{"type": "grainbow"}]},
                                          {"type": "target_upgrade", "target": "x"}]},
        }
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            (root / "config/user_workflows.json").write_text(json.dumps(saved), encoding="utf-8")
            with warnings.catch_warnings(record=True) as caught, patch.object(module, "BASE_DIR", root):
                warnings.simplefilter("always", RuntimeWarning)
                loaded = module.load_workflow_definitions()
        self.assertNotIn("grainbow_fire", loaded)
        steps = loaded["edited_grainbow"]["steps"]
        self.assertEqual([st["type"] for st in steps], ["tap_xy", "if"])
        self.assertEqual(steps[0], {"type": "tap_xy", "x": 10, "y": 20})
        self.assertEqual((steps[1]["branches"][0]["steps"], steps[1]["else_steps"]), ([], []))
        messages = [str(w.message) for w in caught]
        self.assertTrue(any("grainbow_fire" in m for m in messages), messages)
        self.assertTrue(any("3 grainbow/farm_pulse step(s) dropped" in m for m in messages), messages)

    def test_a_step_calling_the_removed_workflow_is_dropped_and_owner_edits_survive(self):
        """Review of PR 1: a `call_workflow` or `trigger_workflow` step naming
        `grainbow_fire` failed validation ("unknown workflow") and the loader
        fell back to the defaults, losing every edit. It is dropped like the
        removed steps are, wherever it sits and even when disabled; the owner's
        other edits in the same collection load untouched."""
        module = helpers.load_module("workflow_loader_grainbow_call", "config/config_workflows.py")
        call = {"type": "call_workflow", "target": "grainbow_fire", "note": "the hunt"}
        trigger = {"type": "trigger_workflow", "target": "grainbow_fire", "priority": "urgent"}
        saved = {
            "my_run": {"name": "My run", "description": "owner copy", "order": 7,
                       "enabled_default": True, "yield_urgent": False,
                       "log_level": "TXT", "log_level_step": "FULL",
                       "triggers": [{"every_s": 45}],
                       "steps": [
                           {"type": "tap_xy", "x": 10, "y": 20, "note": "keep me", "sleep_after": 0.5},
                           call,
                           {"type": "tap_xy", "x": 30, "y": 40},
                           trigger,
                           dict(call, _disabled=True),                      # a disabled one too
                           {"type": "if", "on_missing_template": "false",
                            "branches": [{"condition": {"kind": "star_floor_active"},
                                          "steps": [{"type": "click_template", "template": "menu/x_tpl.png"},
                                                    trigger]},
                                         {"condition": {"kind": "floor_gte", "value": 30},
                                          "steps": [call]}],
                            "else_steps": [{"type": "wait", "seconds": 2},
                                           {"type": "trigger_workflow",
                                            "target": "bomb_rotation_fire"}]},
                           {"type": "call_workflow", "target": "bomb_rotation_fire"},
                       ]},
            "kept": {"triggers": [{"every_s": 30}], "steps": [{"type": "wait", "seconds": 1}]},
            "bomb_rotation_fire": {"triggers": [{"every_s": 60}],
                                   "steps": [{"type": "wait", "seconds": 1}]},
        }
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            (root / "config/user_workflows.json").write_text(json.dumps(saved), encoding="utf-8")
            with warnings.catch_warnings(record=True) as caught, patch.object(module, "BASE_DIR", root):
                warnings.simplefilter("always", RuntimeWarning)
                loaded = module.load_workflow_definitions()
        run = loaded["my_run"]
        self.assertEqual((run["name"], run["order"], run["enabled_default"]), ("My run", 7, True))
        self.assertEqual(run["log_level_step"], "FULL")
        self.assertEqual(run["triggers"], [{"every_s": 45}])
        steps = run["steps"]
        self.assertEqual([st["type"] for st in steps], ["tap_xy", "tap_xy", "if", "call_workflow"])
        self.assertEqual(steps[0], {"type": "tap_xy", "x": 10, "y": 20, "note": "keep me",
                                    "sleep_after": 0.5})
        self.assertEqual(steps[3]["target"], "bomb_rotation_fire")   # a live target stays
        branch0, branch1 = steps[2]["branches"]
        self.assertEqual([st["type"] for st in branch0["steps"]], ["click_template"])
        self.assertEqual(branch0["steps"][0]["template"], "menu/x_tpl.png")
        self.assertEqual(branch1["steps"], [])
        self.assertEqual([st["type"] for st in steps[2]["else_steps"]], ["wait", "trigger_workflow"])
        self.assertEqual(steps[2]["else_steps"][1]["target"], "bomb_rotation_fire")
        self.assertIn("kept", loaded)
        self.assertEqual(loaded["kept"]["steps"], [{"type": "wait", "seconds": 1}])
        messages = [str(w.message) for w in caught]
        self.assertTrue(any("my_run" in m and "5 grainbow/farm_pulse step(s) dropped" in m
                            for m in messages), messages)


class AtomicStorageTests(unittest.TestCase):
    def test_briefly_locked_target_is_retried_and_persistent_lock_raises(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            path = Path(folder) / "config.json"
            real_replace = json_store.os.replace
            calls = []

            def flaky(src, dst):
                calls.append(1)
                if len(calls) < 3:
                    raise PermissionError(5, "Access is denied")
                return real_replace(src, dst)
            with patch.object(json_store.os, "replace", side_effect=flaky), patch.object(json_store.time, "sleep"):
                json_store.atomic_write_json(path, {"saved": True})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"saved": True})
            self.assertEqual(len(calls), 3)
            with patch.object(json_store.os, "replace", side_effect=PermissionError(5, "Access is denied")) as rep_mock, \
                    patch.object(json_store.time, "sleep"):
                with self.assertRaises(PermissionError):
                    json_store.atomic_write_json(path, {"saved": False})
            self.assertEqual(rep_mock.call_count, json_store._REPLACE_ATTEMPTS)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"saved": True})
            self.assertEqual(list(Path(folder).glob("*.tmp")), [])

    def test_replace_or_fsync_failure_preserves_original_and_cleans_staging(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            path = Path(folder) / "config.json"
            json_store.atomic_write_json(path, {"old": True})
            original = path.read_bytes()
            for phase in ("replace", "fsync"):
                with self.subTest(phase=phase), patch.object(json_store.os, phase, side_effect=OSError("disk failure")):
                    with self.assertRaises(OSError):
                        json_store.atomic_write_json(path, {"new": True})
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(list(path.parent.iterdir()), [path])
            with self.assertRaises(ValueError):
                json_store.atomic_write_json(path, {"bad": float("nan")})
            self.assertEqual(path.read_bytes(), original)

    def test_parallel_readers_and_writers_only_see_complete_documents(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            path = Path(folder) / "config.json"
            json_store.atomic_write_json(path, {"n": 0, "payload": "x" * 20000})
            def work(n):
                if n % 2:
                    json_store.atomic_write_json(path, {"n": n, "payload": "x" * 20000})
                read = json_store.read_json(path)
                self.assertEqual(read["payload"], "x" * 20000)
                self.assertIsInstance(read["n"], int)
            with ThreadPoolExecutor(max_workers=6) as pool:
                list(pool.map(work, range(60)))
            self.assertEqual(list(path.parent.iterdir()), [path])


class ConfigApiSafetyTests(unittest.TestCase):
    def test_save_rejects_an_unknown_watcher_without_writing(self):
        api = helpers.load_module("safe_watcher_config_api", "web/config_api.py")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            with patch.object(api, "BASE_DIR", root), patch.object(api, "_push_log"):
                client = app.test_client()
                bad = {"a": {"triggers": [{"watcher": "buff_bomb_rechage"}], "steps": []}}
                response = client.post("/api/config/workflows/full", json=bad)
                self.assertEqual(response.status_code, 400, response.get_json())
                self.assertIn("unknown watcher", response.get_json()["error"])
                self.assertFalse((root / "config" / "user_workflows.json").exists())
                good = {"a": {"triggers": [{"watcher": "exp_buff"}], "steps": []}}
                response = client.post("/api/config/workflows/full", json=good)
                self.assertEqual(response.status_code, 200, response.get_json())
                self.assertTrue((root / "config" / "user_workflows.json").exists())

    def test_invalid_payloads_and_disk_failures_never_overwrite_and_return_json(self):
        api = helpers.load_module("safe_config_api", "web/config_api.py")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            (root / "config").mkdir()
            with patch.object(api, "BASE_DIR", root), patch.object(api, "_push_log"):
                client = app.test_client()
                for endpoint, filename, good, bad in (
                    ("settings/patch", "user_settings.json", {"adb": {"ADB_AUTO_CONNECT": False}},
                     {"adb": {"ADB_AUTO_CONNECT": "false"}}),
                    ("workflows/full", "user_workflows.json", {"a": {"steps": []}},
                     {"a": {"steps": [{"type": "call_workflow", "target": "absent"}]}})):
                    url = "/api/config/" + endpoint
                    self.assertEqual(client.post(url, json=good).status_code, 200)
                    path = root / "config" / filename
                    original = path.read_bytes()
                    for payload in (bad, [], None):
                        response = client.post(url, data=json.dumps(payload), content_type="application/json")
                        self.assertEqual(response.status_code, 400, response.get_json())
                        self.assertFalse(response.get_json()["ok"])
                        self.assertEqual(path.read_bytes(), original)
                    for kwargs in ({"data": "{broken", "content_type": "application/json"},
                                   {"data": "{}", "content_type": "text/plain"}):
                        self.assertEqual(client.post(url, **kwargs).status_code, 400)
                        self.assertEqual(path.read_bytes(), original)
                    with patch.object(json_store.os, "replace", side_effect=OSError("blocked")):
                        self.assertEqual(client.post(url, json=good).status_code, 500)
                    self.assertEqual(path.read_bytes(), original)
                    self.assertFalse(list(path.parent.glob("*.tmp")))


if __name__ == "__main__":
    unittest.main()


class FreebiesCloseTemplateTests(unittest.TestCase):
    def test_close_template_override_is_validated_and_applied(self):
        data = normalize_user_settings({"freebies": {"FREEBIES_CLOSE_TEMPLATE": "workflows/menu/close_menu_tpl.png"}})
        settings = {}
        apply_overrides_to_settings(settings, data)
        self.assertEqual(settings["FREEBIES_CLOSE_TEMPLATE"], "workflows/menu/close_menu_tpl.png")
        for bad in ("../outside.png", 5):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                normalize_user_settings({"freebies": {"FREEBIES_CLOSE_TEMPLATE": bad}})
