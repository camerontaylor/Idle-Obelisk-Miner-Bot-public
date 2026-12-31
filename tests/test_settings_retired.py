"""Settings retired or merged in phase S4 of docs/SIMPLIFY_PLAN.md: what a
saved value, a saved workflow and the log lines do afterwards."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config.settings as s
from config import registry, settings_migration, strategies
from config.user_overrides import apply_overrides_to_settings, normalize_user_settings
from config.validation import CONDITION_LEAF_KINDS, RETIRED_CONDITION_KINDS, validate_workflows
from features import founders, freebies, lootbug, workflows
from features.policy import strategy
from web.config_api import settings_defaults

RETIRED_LOG_LEVELS = (
    ("lootbug", "LOOTBUG_LOG_LEVEL_DETECT"), ("lootbug", "LOOTBUG_LOG_LEVEL_CLICK"),
    ("lootbug", "LOOTBUG_LOG_LEVEL_BUSY"), ("lootbug", "LOOTBUG_LOG_LEVEL_BONUS"),
    ("founders", "FOUNDERS_LOG_LEVEL_CLICK"), ("freebies", "FREEBIES_LOG_LEVEL_CLAIMED"),
    ("workflows", "WORKFLOWS_LOG_LEVEL_STEP"), ("workflows", "WORKFLOWS_LOG_LEVEL_BUSY"),
)


class RetiredKeysTest(unittest.TestCase):
    def test_retired_keys_are_gone_from_the_module_the_form_and_the_registry(self):
        shown = settings_defaults()
        for section, key in (*RETIRED_LOG_LEVELS, ("contracts", "CONTRACT_FLOOR_FOLLOW")):
            with self.subTest(key=key):
                self.assertFalse(hasattr(s, key))
                self.assertNotIn(key, shown.get(section, {}))
                self.assertIsNone(registry.by_key(key))
                self.assertIn((section, key), settings_migration.RETIRED)
        self.assertNotIn("contracts", shown)
        self.assertNotIn("contracts", registry.section_names())

    def test_one_log_level_per_component_is_left(self):
        shown = settings_defaults()
        levels = sorted(key for values in shown.values() for key in values if "LOG_LEVEL" in key)
        self.assertEqual(levels, [
            "DETECT_FLOOR_LOG_LEVEL", "DETECT_LEVEL_LOG_LEVEL", "FOUNDERS_LOG_LEVEL",
            "FREEBIES_LOG_LEVEL", "LOOTBUG_LOG_LEVEL", "NOTICES_LOG_LEVEL", "RUNNING_LOG_LEVEL",
            "SCREENSHOT_LOG_LEVEL", "SCROLL_LOG_LEVEL", "WORKFLOWS_LOG_LEVEL"])

    def test_a_saved_file_with_retired_keys_loads_and_keeps_every_other_value(self):
        saved = {
            "lootbug": {"LOOTBUG_LOG_LEVEL": "UI", "LOOTBUG_LOG_LEVEL_DETECT": "FULL",
                        "LOOTBUG_LOG_LEVEL_CLICK": "TXT", "LOOTBUG_LOG_LEVEL_BUSY": "TXT",
                        "LOOTBUG_LOG_LEVEL_BONUS": "TXT", "LOOTBUG_TAP_JITTER_PX": 6},
            "founders": {"FOUNDERS_LOG_LEVEL_CLICK": "TXT", "FOUNDERS_TAP_JITTER_PX": 5},
            "freebies": {"FREEBIES_LOG_LEVEL_CLAIMED": "TXT", "FREEBIES_LOG_LEVEL": "FULL"},
            "workflows": {"WORKFLOWS_LOG_LEVEL_STEP": "TXT", "WORKFLOWS_LOG_LEVEL_BUSY": "UI",
                          "WORKFLOWS_LOG_LEVEL": "TXT", "WORKFLOWS_TAP_JITTER_PX": 3},
            "contracts": {"CONTRACT_FLOOR_FOLLOW": False},
            "floors": {"CONTRACT_FLOOR_FOLLOW": False},
            "stars": {"STAR_CHASE_MAXED": True},
        }
        clean = normalize_user_settings(saved)
        self.assertEqual(clean, {
            "lootbug": {"LOOTBUG_LOG_LEVEL": "UI", "LOOTBUG_TAP_JITTER_PX": 6},
            "founders": {"FOUNDERS_TAP_JITTER_PX": 5},
            "freebies": {"FREEBIES_LOG_LEVEL": "FULL"},
            "workflows": {"WORKFLOWS_LOG_LEVEL": "TXT", "WORKFLOWS_TAP_JITTER_PX": 3},
            "stars": {"STAR_CHASE_MAXED": True},
        })
        runtime = {}
        apply_overrides_to_settings(runtime, saved)
        self.assertEqual(runtime, {
            "LOOTBUG_LOG_LEVEL": "UI", "LOOTBUG_TAP_JITTER_PX": 6, "FOUNDERS_TAP_JITTER_PX": 5,
            "FREEBIES_LOG_LEVEL": "FULL", "WORKFLOWS_LOG_LEVEL": "TXT",
            "WORKFLOWS_TAP_JITTER_PX": 3, "STAR_CHASE_MAXED": True})


class ContractFollowConditionTest(unittest.TestCase):
    """The setting is gone; a saved workflow that names its condition must
    still load and run, with the branch skipped."""

    WORKFLOW = {"saved_contracts": {"steps": [
        {"type": "if", "branches": [{
            "condition": {"kind": "all", "conditions": [{"kind": "last_step_ok"},
                                                         {"kind": "contract_follow_on"}]},
            "steps": [{"type": "tap_xy", "x": 100, "y": 200}]}]}]}}

    def test_a_saved_workflow_with_the_condition_still_validates(self):
        self.assertIn("contract_follow_on", RETIRED_CONDITION_KINDS)
        self.assertNotIn("contract_follow_on", CONDITION_LEAF_KINDS)
        clean = validate_workflows(json.loads(json.dumps(self.WORKFLOW)))
        condition = clean["saved_contracts"]["steps"][0]["branches"][0]["condition"]
        self.assertEqual(condition["conditions"][1], {"kind": "contract_follow_on"})

    def test_the_condition_is_never_true_whatever_an_old_attribute_says(self):
        for stale in (True, False):
            with mock.patch.object(s, "CONTRACT_FLOOR_FOLLOW", stale, create=True):
                self.assertEqual(
                    workflows._eval_condition({"kind": "contract_follow_on"}, {}, True, "false"),
                    (False, False))
        self.assertEqual(
            workflows._eval_condition({"kind": "not", "condition": {"kind": "contract_follow_on"}},
                                      {}, True, "false"), (True, False))


class OneLogLevelPerComponentTest(unittest.TestCase):
    def test_lootbug_and_founders_lines_use_the_component_level_outside_a_run(self):
        for module, attr in ((lootbug, "LOOTBUG_LOG_LEVEL"), (founders, "FOUNDERS_LOG_LEVEL")):
            with self.subTest(attr=attr), mock.patch.object(module, "bot_log") as bot_log, \
                    mock.patch.object(s, attr, "UI"):
                module._log("line")
                bot_log.assert_called_once_with("line", "UI")

    def test_lootbug_and_founders_lines_go_to_the_workflow_logger_during_a_run(self):
        for module in (lootbug, founders):
            seen = []
            with self.subTest(module=module.__name__), mock.patch.object(module, "bot_log") as bot_log:
                module._log("line", log=seen.append)
                bot_log.assert_not_called()
            self.assertEqual(seen, ["line"])

    def test_the_lootbug_suppress_line_follows_the_run_logger(self):
        seen = []
        # The call sets a module timer; patching it puts the old value back.
        with mock.patch.object(lootbug, "bot_log") as bot_log, \
                mock.patch.object(lootbug, "_buy_dialog_suppressed_until", 0.0):
            lootbug._suppress_buy_dialog(seen.append)
            bot_log.assert_not_called()
        self.assertEqual(len(seen), 1)
        self.assertIn("open Buy dialog ignored by the watcher", seen[0])

    def test_freebies_lines_share_one_logger(self):
        seen = []
        with mock.patch.dict(freebies._ctx, {"log": seen.append}), \
                mock.patch.object(freebies, "bot_log") as bot_log:
            freebies._log("claimed line")
            bot_log.assert_not_called()
        self.assertEqual(seen, ["claimed line"])
        with mock.patch.dict(freebies._ctx, {"log": None}), \
                mock.patch.object(freebies, "bot_log") as bot_log, \
                mock.patch.object(s, "FREEBIES_LOG_LEVEL", "UI"):
            freebies._log("claimed line")
            bot_log.assert_called_once_with("claimed line", "UI")

    def test_workflow_step_and_busy_lines_fall_back_to_the_one_workflow_level(self):
        for log in (workflows._log, workflows._log_step, workflows._log_busy):
            with self.subTest(log=log.__name__), mock.patch.object(workflows, "bot_log") as bot_log, \
                    mock.patch.object(s, "WORKFLOWS_LOG_LEVEL", "UI"):
                log("line", {})
                bot_log.assert_called_once_with("line", "UI")

    def test_a_workflow_keeps_its_own_three_levels(self):
        wf = {"log_level": "TXT", "log_level_step": "UI", "log_level_busy": "FULL"}
        for log, level in ((workflows._log, "TXT"), (workflows._log_step, "UI"),
                           (workflows._log_busy, "FULL")):
            with self.subTest(log=log.__name__), mock.patch.object(workflows, "bot_log") as bot_log:
                log("line", wf)
                bot_log.assert_called_once_with("line", level)


class OldKeysLeaveTheFileOnlyWithASavedStoreTest(unittest.TestCase):
    """The strategy store is seeded from retired keys, so the file keeps them
    until the store is saved (old R12, with the rollback note in the log)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="settings-retired-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config" / "user_settings.json"
        self.warnings = []
        for p in (mock.patch.object(strategy, "BASE_DIR", self.root),
                  mock.patch.object(strategy, "_fallback_section", None),
                  mock.patch.object(strategy, "_warn", self.warnings.append),
                  mock.patch.object(strategy, "_log_change", lambda record: None),
                  mock.patch.object(workflows, "apply_policy_switch", lambda *a, **k: None),
                  mock.patch.object(workflows, "saved_auto_raw", lambda: {}),
                  mock.patch.object(workflows, "_auto_file",
                                    return_value=self.root / "temp" / "workflow_auto.json")):
            p.start()
            self.addCleanup(p.stop)
        strategy._invalidate_store()
        self.addCleanup(strategy._invalidate_store)
        self.legacy = {"floors": {"FLOOR_PRIORITY": "veinmorph", "STAR_MAX_FLOOR": 48,
                                  "CONTRACT_FLOOR_FOLLOW": False},
                       "lootbug": {"LOOTBUG_LOG_LEVEL_BUSY": "TXT", "LOOTBUG_TAP_JITTER_PX": 6}}
        self.path.write_text(json.dumps(self.legacy), encoding="utf-8")

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def backups(self):
        return list((self.root / "config").glob("user_settings.json.phase6-*.bak"))

    def test_a_saved_store_lets_the_old_keys_go_and_says_where_the_backup_is(self):
        strategy.ensure_store()
        saved = self.saved()
        self.assertNotIn("floors", saved)
        self.assertEqual(saved["lootbug"], {"LOOTBUG_TAP_JITTER_PX": 6})
        self.assertEqual(saved["account"], {"veins_unlocked_to": 48})
        self.assertEqual(saved["strategy"]["active"], "deep")
        self.assertEqual(saved["strategy"]["version"], strategies.STORE_VERSION)
        self.assertEqual(len(self.backups()), 1)
        # The backup is the file as it stood just before the rewrite: the old
        # keys, with the store that was saved from them.
        backup = json.loads(self.backups()[0].read_text(encoding="utf-8"))
        self.assertEqual(backup.pop("strategy"), saved["strategy"])
        self.assertEqual(backup, self.legacy)
        self.assertTrue(any("removed from config/user_settings.json" in w
                            and "an older build needs that backup" in w
                            for w in self.warnings), self.warnings)
        # The next start changes nothing.
        before = self.path.read_text(encoding="utf-8")
        strategy._invalidate_store()
        strategy.ensure_store()
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(len(self.backups()), 1)

    def test_a_store_that_could_not_be_saved_keeps_the_old_keys(self):
        with mock.patch.object(strategy, "_commit", side_effect=OSError("disk full")):
            strategy.ensure_store()
        self.assertTrue(strategy.store_unavailable())
        saved = self.saved()
        self.assertNotIn("strategy", saved)
        # The keys the store is seeded from are still there for the next start.
        self.assertEqual(saved["floors"], self.legacy["floors"])
        self.assertEqual(saved["lootbug"], self.legacy["lootbug"])
        self.assertEqual(saved["account"], {"veins_unlocked_to": 48})
        self.assertTrue(any("old keys kept until the strategy store is saved" in w
                            for w in self.warnings), self.warnings)
        # The next start saves the store from those keys, then removes them.
        strategy._invalidate_store()
        strategy._set_fallback(None)
        strategy.ensure_store()
        saved = self.saved()
        self.assertEqual(saved["strategy"]["version"], strategies.STORE_VERSION)
        self.assertNotIn("floors", saved)
        self.assertEqual(saved["lootbug"], {"LOOTBUG_TAP_JITTER_PX": 6})


if __name__ == "__main__":
    unittest.main()
