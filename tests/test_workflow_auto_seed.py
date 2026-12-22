"""Saved worker choices seed workflow Auto switches once; no bot or ADB."""
import json
import os
from pathlib import Path
import tempfile
import threading
import types
import unittest
from unittest.mock import Mock, patch

import test_screenshot_consumers as consumers

ROOT = Path(__file__).resolve().parent.parent
SLUGS = ("founders", "lootbug", "freebies", "notices")


class WorkflowAutoSeedTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "config").mkdir()

    def write_settings(self, data):
        (self.root / "config" / "user_settings.json").write_text(json.dumps(data))

    def workflow(self):
        fixture = consumers.WorkflowScreenshotTests()
        fixture.setUp()
        workflows = fixture.workflow
        workflows.s.BASE_DIR = self.root
        workflows.s.TEMP_DIR = self.root / "temp"
        workflows.state = types.SimpleNamespace(
            workflows_lock=threading.RLock(), workflows={}, workflows_running=None,
            ingame_action_lock=threading.Lock(), workflows_reload_status="idle",
            workflows_reload_error="", workflows_waiting={},
            workflows_waiting_since={}, automation_paused=False)
        workflows.cfg_wf = types.SimpleNamespace(
            WORKFLOWS={slug: {"name": slug, "enabled_default": False,
                              "inactive": False, "triggers": [], "steps": []}
                       for slug in SLUGS},
            load_workflow_definitions=Mock())
        return workflows

    def start(self, workflows):
        worker = Mock()
        worker.start = Mock()
        with patch.object(workflows, "threading",
                          types.SimpleNamespace(Thread=Mock(return_value=worker))), \
             patch.object(workflows, "sync_freebies_statistics"):
            workflows.start()
        worker.start.assert_called_once()
        return {slug: workflows.state.workflows[slug]["enabled"] for slug in SLUGS}

    def auto_file(self):
        return json.loads((self.root / "temp" / "workflow_auto.json").read_text())

    def test_first_start_seeds_and_second_start_keeps_saved_choices(self):
        self.write_settings({"startup_defaults": {
            "FOUNDERS_ENABLED": True, "lootbug_enabled": True,
            "freebies_enabled": False, "NOTICES_ENABLED": True}})
        first = self.start(self.workflow())
        self.assertEqual(first, {
            "founders": True, "lootbug": True, "freebies": False, "notices": True})
        self.assertEqual(self.auto_file(), first)

        self.write_settings({"startup_defaults": {
            "FOUNDERS_ENABLED": False, "lootbug_enabled": False,
            "freebies_enabled": True, "NOTICES_ENABLED": False}})
        second = self.start(self.workflow())
        self.assertEqual(second, first)

    def test_toggle_survives_restart_over_startup_defaults(self):
        self.write_settings({"startup_defaults": {
            "FOUNDERS_ENABLED": False, "lootbug_enabled": False,
            "freebies_enabled": False, "NOTICES_ENABLED": False}})
        workflows = self.workflow()
        self.start(workflows)
        self.assertTrue(workflows.toggle_wf("founders"))
        self.assertTrue(workflows.toggle_wf("notices"))
        self.assertEqual(self.auto_file()["founders"], True)
        self.assertEqual(self.auto_file()["notices"], True)
        self.write_settings({"startup_defaults": {
            "FOUNDERS_ENABLED": True, "lootbug_enabled": True,
            "freebies_enabled": True, "NOTICES_ENABLED": True}})
        restarted = self.start(self.workflow())
        self.assertEqual(restarted, {
            "founders": True, "lootbug": False, "freebies": False, "notices": True})

    def test_nothing_saved_uses_off_defaults(self):
        self.assertEqual(self.start(self.workflow()), {slug: False for slug in SLUGS})
        self.assertEqual(self.auto_file(), {slug: False for slug in SLUGS})

    def test_unreadable_or_unparsable_settings_write_nothing_until_repaired(self):
        path = self.root / "config" / "user_settings.json"
        auto = self.root / "temp" / "workflow_auto.json"
        for label, setup in (
            ("corrupt", lambda: path.write_text('{"startup_defaults": {"lootbug_enabled": true,}')),
            ("read error", lambda: path.write_text("{}")),
        ):
            with self.subTest(settings=label):
                auto.unlink(missing_ok=True)
                setup()
                workflows = self.workflow()
                if label == "read error":
                    with patch.object(workflows.Path, "read_text", side_effect=OSError("denied")):
                        first = workflows.seed_saved_auto()
                else:
                    first = workflows.seed_saved_auto()
                self.assertEqual(first.choices, {})
                self.assertFalse(first.persisted)
                self.assertFalse(auto.exists())
                path.write_text(json.dumps({"startup_defaults": {"lootbug_enabled": True}}))
                second = workflows.seed_saved_auto()
                self.assertTrue(second.persisted)
                self.assertTrue(second.choices["lootbug"])
                self.assertTrue(self.auto_file()["lootbug"])

    def test_null_or_list_settings_use_defaults_without_writing(self):
        auto = self.root / "temp" / "workflow_auto.json"
        path = self.root / "config" / "user_settings.json"
        for content in ("null", "[]"):
            with self.subTest(content=content):
                auto.unlink(missing_ok=True)
                path.write_text(content)
                workflows = self.workflow()
                data = workflows.seed_saved_auto()
                self.assertEqual(data.choices, {slug: False for slug in SLUGS})
                self.assertTrue(data.persisted)
                self.assertFalse(auto.exists())
                skipped = workflows.seed_saved_auto([])
                self.assertEqual(skipped.choices, {slug: False for slug in SLUGS})
                self.assertTrue(skipped.persisted)
                self.assertFalse(auto.exists())

    def test_legacy_founders_switch_locations_are_seeded(self):
        cases = (
            ({"startup_defaults": {"FOUNDERS_ENABLED": True}}, True),
            ({"founders": {"FOUNDERS_ENABLED": True}}, True),
            ({"lootbug_founders": {"LOOTBUG_FOUNDERS_ENABLED": True}}, True),
            ({"startup_defaults": {"FOUNDERS_ENABLED": False},
              "founders": {"FOUNDERS_ENABLED": True}}, False),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                (self.root / "temp" / "workflow_auto.json").unlink(missing_ok=True)
                workflows = self.workflow()
                with patch.object(workflows, "sync_freebies_statistics"):
                    data = workflows.seed_saved_auto(raw)
                self.assertIs(data.choices["founders"], expected)

    def test_write_failure_keeps_the_file_and_the_next_start_seeds_again(self):
        self.write_settings({"startup_defaults": {"lootbug_enabled": True}})
        workflows = self.workflow()
        with patch.object(workflows, "_write_auto_data", side_effect=OSError("disk full")):
            first = workflows.seed_saved_auto()
        self.assertFalse(first.persisted)
        self.assertFalse((self.root / "temp" / "workflow_auto.json").exists())
        second = workflows.seed_saved_auto()
        self.assertTrue(second.persisted)
        self.assertTrue(second.choices["lootbug"])
        self.assertTrue(self.auto_file()["lootbug"])

    def test_no_device_guard_refuses_the_repository_auto_file(self):
        workflows = self.workflow()
        repo_auto = ROOT / "temp" / "workflow_auto.json"
        before = (repo_auto.stat().st_mtime_ns, repo_auto.stat().st_size) if repo_auto.exists() else None
        with patch.dict(os.environ, {"OBELISK_NO_DEVICE": "1"}), \
                patch.object(workflows, "_auto_file", return_value=repo_auto):
            with self.assertRaisesRegex(RuntimeError, "OBELISK_NO_DEVICE"):
                workflows._write_auto_data({"lootbug": True})
        after = (repo_auto.stat().st_mtime_ns, repo_auto.stat().st_size) if repo_auto.exists() else None
        self.assertEqual(after, before)

    def test_no_device_guard_allows_a_redirected_auto_file(self):
        workflows = self.workflow()
        with patch.dict(os.environ, {"OBELISK_NO_DEVICE": "1"}):
            workflows._write_auto_data({"lootbug": True})
        self.assertTrue(self.auto_file()["lootbug"])


if __name__ == "__main__":
    unittest.main()
