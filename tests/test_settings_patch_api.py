"""Dashboard settings without a restart (owner 2026-12-10): POST /api/config/settings/patch
saves only the posted keys and applies the live ones (config/registry.py LIVE_KEYS) to the
settings module; GET /api/config/live feeds the Home card; GET /api/config/pending lists
what still needs a restart."""
import ast
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

import config.settings as s
from config import registry
import core.file_logger as core_log
from web import config_api as api

ROOT = Path(__file__).resolve().parent.parent


class SettingsPatchApiTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.folder.cleanup)
        root = Path(self.folder.name)
        (root / "config").mkdir()
        self.path = root / "config/user_settings.json"
        self.path.write_text(json.dumps({"account": {"veins_unlocked_to": 48},
                                         "stars": {"STAR_PRIORITY": ["scorpio"]},
                                         "stocks": {"stocks.excess": 1050}}), encoding="utf-8")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        self.client = app.test_client()
        self.logs = []
        for target, name, value in ((api, "BASE_DIR", root), (s, "STAR_PRIORITY", ["scorpio"]),
                                    (s, "veins_unlocked_to", 48), (s, "stocks.excess", 1050),
                                    (s, "FLIGHT_RECORDER_SECONDS", 90.0),
                                    (s, "NOTICES_SCREEN_REUSE_AGE_S", 5.0)):
            patcher = patch.object(target, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(api, "_push_log", self.logs.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def post(self, body):
        return self.client.post("/api/config/settings/patch", json=body)

    def test_live_key_is_applied_saved_and_logged_and_nothing_else_is_touched(self):
        r = self.post({"account": {"veins_unlocked_to": 60}})
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body["apply"], "live")
        self.assertEqual(body["live"], [{"key": "veins_unlocked_to", "old": 48, "new": 60}])
        self.assertEqual(body["restart"], [])
        self.assertEqual(s.veins_unlocked_to, 60)
        self.assertEqual(self.saved(), {"account": {"veins_unlocked_to": 60},
                                        "stars": {"STAR_PRIORITY": ["scorpio"]},
                                        "stocks": {"stocks.excess": 1050}})
        self.assertEqual(self.logs, ["[CONFIG] veins_unlocked_to 48 -> 60 (live, saved)"])

    def test_mixed_patch_reports_restart_keys_and_leaves_them_unapplied(self):
        r = self.post({"account": {"veins_unlocked_to": 54},
                       "flight_recorder": {"FLIGHT_RECORDER_SECONDS": 120.0},
                       "notices": {"NOTICES_SCREEN_REUSE_AGE_S": 12.0}})
        body = r.get_json()
        self.assertEqual(body["apply"], "mixed")
        self.assertEqual([c["key"] for c in body["live"]], ["veins_unlocked_to"])
        self.assertEqual(sorted(body["restart"]), ["FLIGHT_RECORDER_SECONDS", "NOTICES_SCREEN_REUSE_AGE_S"])
        self.assertEqual(s.veins_unlocked_to, 54)
        self.assertEqual(s.FLIGHT_RECORDER_SECONDS, 90.0)        # restart-required
        self.assertEqual(s.NOTICES_SCREEN_REUSE_AGE_S, 5.0)
        self.assertEqual(self.saved()["flight_recorder"], {"FLIGHT_RECORDER_SECONDS": 120.0})
        self.assertEqual(self.saved()["notices"], {"NOTICES_SCREEN_REUSE_AGE_S": 12.0})
        pending = self.client.get("/api/config/pending").get_json()["restart"]
        self.assertEqual(sorted(pending), ["FLIGHT_RECORDER_SECONDS", "NOTICES_SCREEN_REUSE_AGE_S"])
        self.assertIn("restart the bot to apply", self.logs[-1])

    def test_an_old_key_name_applies_live_as_its_new_name(self):
        """A stale tab or script still posting `floors.MINE_HOLDS_MS` must
        apply the live setting and be reported under the new name, not
        silently save it with apply: none."""
        with patch.object(s, "MINE_HOLDS_MS", 500, create=True):
            body = self.post({"floors": {"MINE_HOLDS_MS": 432}}).get_json()
            self.assertEqual(body["apply"], "live")
            self.assertEqual(body["live"],
                             [{"key": "MINE_HOLDS_MS", "old": 500, "new": 432}])
            self.assertEqual(body["restart"], [])
            self.assertEqual(s.MINE_HOLDS_MS, 432)
        saved = self.saved()
        self.assertNotIn("floors", saved)
        self.assertEqual(saved["mine_holds"]["MINE_HOLDS_MS"], 432)
        self.assertIn("[CONFIG] MINE_HOLDS_MS 500 -> 432 (live, saved)", self.logs)

    def test_a_patch_of_a_removed_setting_saves_and_applies_nothing(self):
        """A stale tab may still post a setting that was removed with the old
        bomb rules and hold modes. It is neither saved nor set on the settings
        module, under its last name or its old `floors` name."""
        before = self.saved()
        for patch_body in ({"transmute_hold": {"TRANSMUTE_HOLD_BANDS": "60:pulse"}},
                           {"bombs": {"BOMB_DESTRUCT_FLOOR": 75, "PLENTY_FIRST": "on"}},
                           {"floors": {"TRANSMUTE_HOLD": "pulse", "SUIT_SWITCH": "on"}},
                           # replaced by STAR_PRIORITY, which this file has saved
                           {"stars": {"STAR_PREFER_ZONE": "deepest", "STAR_SIGN": "leo"}}):
            r = self.post(patch_body)
            self.assertEqual(r.status_code, 200, patch_body)
            body = r.get_json()
            self.assertEqual((body["apply"], body["live"], body["restart"]), ("none", [], []), patch_body)
        self.assertEqual(self.saved(), before)
        for name in ("TRANSMUTE_HOLD_BANDS", "BOMB_DESTRUCT_FLOOR", "PLENTY_FIRST",
                     "TRANSMUTE_HOLD", "SUIT_SWITCH"):
            self.assertFalse(hasattr(s, name), name)
        self.assertEqual(self.logs, [])

    def test_an_old_key_patch_overwrites_a_saved_new_key(self):
        """The saved document already has `account.veins_unlocked_to` (48).
        An old-name PATCH is the latest intent and must replace that value,
        apply live and leave only the new name saved."""
        body = self.post({"floors": {"STAR_MAX_FLOOR": 60}}).get_json()
        self.assertEqual(body["apply"], "live")
        self.assertEqual(body["live"],
                         [{"key": "veins_unlocked_to", "old": 48, "new": 60}])
        self.assertEqual(body["restart"], [])
        self.assertEqual(s.veins_unlocked_to, 60)
        saved = self.saved()
        self.assertNotIn("floors", saved)
        self.assertEqual(saved["account"], {"veins_unlocked_to": 60})
        self.assertIn("[CONFIG] veins_unlocked_to 48 -> 60 (live, saved)", self.logs)

    def test_a_tag_list_is_applied_live_in_its_order(self):
        body = self.post({"stars": {"STAR_PRIORITY": ["roman", "w2", "cheapest"]}}).get_json()
        self.assertEqual(body["live"], [{"key": "STAR_PRIORITY", "old": ["scorpio"],
                                         "new": ["roman", "w2", "cheapest"]}])
        self.assertEqual(s.STAR_PRIORITY, ["roman", "w2", "cheapest"])
        self.assertEqual(self.saved()["stars"], {"STAR_PRIORITY": ["roman", "w2", "cheapest"]})
        self.assertEqual(self.post({"stars": {"STAR_PRIORITY": []}}).get_json()["apply"], "live")
        self.assertEqual(s.STAR_PRIORITY, [])
        for bad in ("cheapest", ["nope"], ["w1", "w1"], [1], None):
            r = self.post({"stars": {"STAR_PRIORITY": bad}})
            self.assertEqual(r.status_code, 400, bad)
        self.assertEqual(s.STAR_PRIORITY, [])

    def test_unchanged_values_report_nothing(self):
        body = self.post({"stars": {"STAR_PRIORITY": ["scorpio"]},
                          "stocks": {"stocks.excess": 1050}}).get_json()
        self.assertEqual((body["apply"], body["live"], body["restart"]), ("none", [], []))
        self.assertEqual(self.logs, [])
        self.assertEqual(self.client.get("/api/config/pending").get_json(), {"restart": []})

    def test_invalid_patch_changes_neither_the_file_nor_the_module(self):
        before = self.path.read_text(encoding="utf-8")
        for bad in ({"account": {"veins_unlocked_to": -1}}, {"bombs": {"BOMB_DESTRUCT_MIN": "x"}},
                    {"stars": {"NOPE": 1}}, {"nope": {"X": 1}}, {"stars": 3}, [1, 2], None):
            r = self.post(bad)
            self.assertEqual(r.status_code, 400, bad)
            self.assertFalse(r.get_json()["ok"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual((s.STAR_PRIORITY, s.veins_unlocked_to), (["scorpio"], 48))

    def test_a_transmute_hold_patch_is_validated_and_applied_live(self):
        """The pulse timing settings are live fields; a value out of range is
        refused and changes nothing."""
        for name, value in (("TRANSMUTE_HOLD_HAND_PRESS_MS", 100),
                            ("TRANSMUTE_HOLD_PHASE_LATENCY_MS", 300), ("GAME_SPEED", 2.08)):
            patcher = patch.object(s, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        before = self.path.read_text(encoding="utf-8")
        for bad in ({"TRANSMUTE_HOLD_PHASE_LATENCY_MS": 2001}, {"TRANSMUTE_HOLD_PHASE_LATENCY_MS": "soon"},
                    {"GAME_SPEED": 0.9}, {"GAME_SPEED": 10.5}, {"GAME_SPEED": "fast"}):
            r = self.post({"transmute_hold": bad})
            self.assertEqual(r.status_code, 400, bad)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual((s.TRANSMUTE_HOLD_PHASE_LATENCY_MS, s.GAME_SPEED), (300, 2.08))
        r = self.post({"transmute_hold": {"TRANSMUTE_HOLD_HAND_PRESS_MS": 100,
                                          "TRANSMUTE_HOLD_PHASE_LATENCY_MS": 450, "GAME_SPEED": 2.12}})
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body["apply"], "live")
        self.assertEqual(body["restart"], [])
        self.assertEqual((s.TRANSMUTE_HOLD_HAND_PRESS_MS, s.TRANSMUTE_HOLD_PHASE_LATENCY_MS, s.GAME_SPEED),
                         (100, 450, 2.12))
        self.assertEqual(self.saved()["transmute_hold"]["TRANSMUTE_HOLD_PHASE_LATENCY_MS"], 450)

    def test_a_settings_save_keeps_the_strategy_store(self):
        self.path.write_text(json.dumps({"stars": {"STAR_PRIORITY": ["scorpio"]},
                                         "strategy": {"active": "leveling", "overrides": {}}}),
                             encoding="utf-8")
        r = self.post({"account": {"veins_unlocked_to": 50}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.saved()["strategy"], {"active": "leveling", "overrides": {}})
        self.assertEqual(self.saved()["stars"], {"STAR_PRIORITY": ["scorpio"]})
        # A posted strategy section is ignored, not written (follow-up 3, CR F5).
        posted = self.post({"account": {"veins_unlocked_to": 52},
                            "strategy": {"active": "deep", "overrides": {}}})
        self.assertEqual(posted.status_code, 200)
        self.assertEqual(self.saved()["strategy"], {"active": "leveling", "overrides": {}})
        self.assertEqual(self.saved()["account"], {"veins_unlocked_to": 52})

    def test_a_settings_save_on_an_unreadable_file_writes_nothing(self):
        from features.policy import strategy
        self.path.write_text("{not json", encoding="utf-8")
        with patch.object(strategy, "_initialized_dir", str(Path(self.folder.name))):
            r = self.post({"account": {"veins_unlocked_to": 50}})
        self.assertGreaterEqual(r.status_code, 400)
        self.assertFalse(r.get_json()["ok"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{not json")
        self.assertEqual(s.veins_unlocked_to, 48)       # nothing applied either

    def test_whole_number_floats_are_stored_and_applied_as_integers(self):
        self.post({"stocks": {"stocks.excess": 1500.0}})
        self.assertIs(type(registry.read(s, "stocks.excess")), int)
        self.assertEqual(registry.read(s, "stocks.excess"), 1500)
        self.assertIs(type(self.saved()["stocks"]["stocks.excess"]), int)

    def test_a_missing_file_is_created_with_only_the_patch(self):
        self.path.unlink()
        self.assertEqual(self.post({"stars": {"STAR_PRIORITY": ["scorpio"]}}).status_code, 200)
        self.assertEqual(self.saved(), {"stars": {"STAR_PRIORITY": ["scorpio"]}})
        self.assertEqual(s.STAR_PRIORITY, ["scorpio"])

    def test_live_endpoint_lists_the_quick_fields_with_the_values_in_use(self):
        fields = self.client.get("/api/config/live").get_json()["fields"]
        self.assertEqual([f["key"] for f in fields], list(registry.QUICK_KEYS))
        zone = fields[0]
        self.assertEqual((zone["key"], zone["label"], zone["section"], zone["value"]),
                         ("STAR_PRIORITY", "Which star floor first", "stars", ["scorpio"]))
        self.assertEqual(zone["kind"], "tags")
        self.assertEqual([g["label"] for g in zone["groups"]], ["By rule", "Vein zones", "Stars", "Worlds"])
        self.assertIn("cheapest", zone["groups"][0]["tags"])
        excess = next(f for f in fields if f["key"] == "stocks.excess")
        self.assertEqual((excess["kind"], excess["min"], excess["max"]), ("int", 1, 100000))
        self.assertTrue(all(f["restart_required"] is False and f["hint"] for f in fields))
        # Phase 6: the phase 2 / 4c / 4d keys are gone from the registry (their
        # values live in the strategy store, which the Home Strategy card edits).
        for key in ("FLOOR_PRIORITY", "PRESTIGE_TARGET_LEVEL", "PRESTIGE_MAX_LEVEL",
                    "PETS_PRESTIGE_LEVEL", "CRAFT_BUY_UPGRADES", "BUY_ALL_PASSES",
                    "SELL_SURPLUS", "CONTRACT_PLAN", "PRESTIGE_TRANSMUTER",
                    "GRAINBOW_CHAIN_SUIT", "CHAIN_RUN_FLOOR", "DRONE_PAUSE_BELOW_FLOOR"):
            self.assertIsNone(registry.by_key(key), key)
        shown = {f["key"] for f in registry.schema()["stars"]["fields"]}
        self.assertIn("STAR_PRIORITY", shown)
        self.assertFalse({"STAR_PREFER_ZONE", "STAR_SIGN"} & shown)

    def _saved_retired_section(self, floors=None):
        """A file an older build wrote: the retired `arbiter` section next to
        valid overrides (2026-12-13, the ARBITER_AUTOFIRE section)."""
        self.path.write_text(json.dumps({"arbiter": {"ARBITER_AUTOFIRE": "on"},
                                         "floors": dict(floors or {"STAR_MAX_FLOOR": 44,
                                                                   "FLOOR_PRIORITY": "stars"}),
                                         "bombs": {"BOMB_EXCESS": 1050}}), encoding="utf-8")

    def test_a_retired_section_is_salvaged_and_reported_instead_of_a_500(self):
        """`_saved_overrides` salvages like `load_user_settings`: a saved key
        this build no longer knows must not take the settings page down."""
        self._saved_retired_section()
        r = self.client.get("/api/config/settings")
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertNotIn("arbiter", body)
        self.assertNotIn("floors", body)
        self.assertEqual(body["account"]["veins_unlocked_to"], 44)
        self.assertEqual(body["stocks"]["stocks.excess"], 1050)
        self.assertTrue(any("arbiter.ARBITER_AUTOFIRE" in line and "dropped" in line
                            for line in self.logs), self.logs)

    def test_a_patch_works_with_a_retired_section_saved_and_writes_the_file_clean(self):
        self._saved_retired_section()
        r = self.post({"account": {"veins_unlocked_to": 48}})
        self.assertEqual(r.status_code, 200, r.get_json())
        saved = self.saved()
        self.assertNotIn("arbiter", saved)
        self.assertNotIn("floors", saved)
        self.assertEqual(saved["account"], {"veins_unlocked_to": 48})
        self.assertEqual(saved["stocks"], {"stocks.excess": 1050})

    def test_an_unknown_key_in_a_good_section_costs_only_that_key(self):
        """Per key as well as per section: the rest of the section survives."""
        self._saved_retired_section(floors={"STAR_MAX_FLOOR": 44, "NO_SUCH_FIELD": 3})
        r = self.client.get("/api/config/settings")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["account"]["veins_unlocked_to"], 44)
        self.assertNotIn("floors", r.get_json())
        self.assertTrue(any("floors.NO_SUCH_FIELD" in line for line in self.logs), self.logs)
        self.assertEqual(self.post({"account": {"veins_unlocked_to": 40}}).status_code, 200)
        self.assertEqual(self.saved()["account"], {"veins_unlocked_to": 40})

    def test_an_invalid_patch_with_a_retired_section_saved_answers_400_and_writes_nothing(self):
        """Salvage is a read path only: a rejected patch writes nothing, so the
        saved document keeps its valid values and the retired section until a
        valid save writes it clean."""
        self._saved_retired_section()
        before = self.path.read_text(encoding="utf-8")
        r = self.post({"account": {"veins_unlocked_to": "not a number"}})
        self.assertEqual(r.status_code, 400)
        self.assertIn("error", r.get_json())
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(self.post({"account": {"veins_unlocked_to": 48}}).status_code, 200)
        saved = self.saved()
        self.assertNotIn("arbiter", saved)
        self.assertEqual(saved["account"]["veins_unlocked_to"], 48)

    def test_the_full_replace_route_is_gone(self):
        """POST /api/config/settings made its body the whole file, so a partial
        body wiped every other saved setting (2026-12-10). Removed in S4 of
        docs/SIMPLIFY_PLAN.md; the patch route is the one way to save."""
        before = self.path.read_text(encoding="utf-8")
        r = self.client.post("/api/config/settings", json={"stars": {"STAR_PRIORITY": ["leo"]}})
        self.assertEqual(r.status_code, 405)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(s.STAR_PRIORITY, ["scorpio"])
        self.assertEqual(self.client.get("/api/config/settings").status_code, 200)


class SettingsStrategyIsolationTest(unittest.TestCase):
    """The settings endpoints never write the strategy section: the Strategy
    card and /api/strategy/* (with _commit's confirmation) are the only way
    (review follow-up 3, CR F5). A stored arming marker must not break them
    (CR F7)."""

    def setUp(self):
        from features.policy import strategy
        self.folder = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config/user_settings.json"
        self.path.write_text(json.dumps({"strategy": {"active": "deep", "overrides": {}}}),
                             encoding="utf-8")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        self.client = app.test_client()
        self.logs = []
        for target, name, value in ((api, "BASE_DIR", self.root), (strategy, "BASE_DIR", self.root),
                                    (s, "veins_unlocked_to", 48)):
            patcher = patch.object(target, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        for patcher in (patch.object(api, "_push_log", self.logs.append),
                        patch.object(core_log, "bot_log",
                                     lambda message, *a, **k: self.logs.append(message))):
            patcher.start()
            self.addCleanup(patcher.stop)
        strategy._invalidate_store()
        self.addCleanup(strategy._invalidate_store)
        self.strategy = strategy

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_the_removed_full_replace_route_cannot_arm_prestige(self):
        from features import prestige_gate
        before = self.path.read_text(encoding="utf-8")
        r = self.client.post("/api/config/settings", json={
            "account": {"veins_unlocked_to": 50},
            "strategy": {"active": "deep",
                         "overrides": {"deep": {"prestige.armed_by_owner": True}}}})
        self.assertEqual(r.status_code, 405)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertFalse(prestige_gate.prestige_allowed()[0])

    def test_a_patch_with_other_settings_cannot_arm_prestige_either(self):
        from features import prestige_gate
        r = self.client.post("/api/config/settings/patch", json={
            "account": {"veins_unlocked_to": 50},
            "strategy": {"active": "deep",
                         "overrides": {"deep": {"prestige.armed_by_owner": True}}}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.saved()["strategy"], {"active": "deep", "overrides": {}})
        self.assertEqual(self.saved()["account"], {"veins_unlocked_to": 50})
        self.assertFalse(prestige_gate.prestige_allowed()[0])
        self.assertTrue(any("strategy section in the request ignored" in m for m in self.logs),
                        self.logs)

    def test_a_patch_cannot_arm_prestige(self):
        from features import prestige_gate
        r = self.client.post("/api/config/settings/patch", json={
            "strategy": {"overrides": {"deep": {"prestige.armed_by_owner": True}}}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["apply"], "none")
        self.assertEqual(self.saved()["strategy"], {"active": "deep", "overrides": {}})
        self.assertFalse(prestige_gate.prestige_allowed()[0])
        self.assertTrue(any("strategy section in the request ignored" in m for m in self.logs),
                        self.logs)

    def test_a_patch_cannot_switch_or_disarm_the_stored_preset_either(self):
        self.path.write_text(json.dumps({"strategy": {"active": "leveling", "overrides": {
            "leveling": {"prestige.armed_by_owner": True}}}}), encoding="utf-8")
        self.strategy._invalidate_store()
        r = self.client.post("/api/config/settings/patch", json={
            "strategy": {"active": "deep", "overrides": {}}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.saved()["strategy"], {"active": "leveling", "overrides": {
            "leveling": {"prestige.armed_by_owner": True}}})

    def test_an_armed_store_does_not_break_settings_reads_or_patches(self):
        self.path.write_text(json.dumps({"strategy": {"active": "leveling", "overrides": {
            "leveling": {"prestige.armed_by_owner": True}}}}), encoding="utf-8")
        self.strategy._invalidate_store()
        self.assertEqual(self.client.get("/api/config/settings").status_code, 200)
        r = self.client.post("/api/config/settings/patch", json={"account": {"veins_unlocked_to": 50}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["apply"], "live")
        self.assertEqual(self.saved()["account"], {"veins_unlocked_to": 50})
        self.assertEqual(self.saved()["strategy"]["overrides"]["leveling"],
                         {"prestige.armed_by_owner": True})

    def test_the_arming_marker_must_be_a_boolean(self):
        from config.validation import validate_settings
        with self.assertRaises(ValueError):
            validate_settings({"strategy": {"active": "deep", "overrides": {
                "deep": {"prestige.armed_by_owner": "yes"}}}})
        validate_settings({"strategy": {"active": "deep", "overrides": {
            "deep": {"prestige.armed_by_owner": False}}}})


class LiveKeysTest(unittest.TestCase):
    def test_schema_marks_live_and_restart_fields(self):
        schema = registry.schema()
        self.assertFalse(any(f["restart_required"] for f in schema["stars"]["fields"]))
        self.assertFalse(schema["stars"]["restart_required"])
        self.assertFalse(any(f["restart_required"] for f in schema["star_stream"]["fields"]))
        self.assertFalse(schema["star_stream"]["restart_required"])
        self.assertTrue(set(registry.QUICK_KEYS) <= registry.LIVE_KEYS)
        self.assertEqual(len(set(registry.QUICK_KEYS)), len(registry.QUICK_KEYS))

    def test_live_keys_are_never_read_at_import_time(self):
        """A live key must be read from the settings module inside a function (at use).
        A module-level read, or `from config.settings import KEY`, would copy the value
        once and make the dashboard's "applied at once" untrue."""
        names = {registry.by_key(key).name for key in registry.LIVE_KEYS}
        offenders = []
        for path in sorted(ROOT.glob("*.py")) + sorted((ROOT / "features").glob("*.py")) \
                + sorted((ROOT / "core").glob("*.py")) + sorted((ROOT / "web").glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module == "config.settings":
                    offenders += [f"{path.name}: from config.settings import {a.name}"
                                  for a in node.names if a.name in names]
            for node in tree.body:                      # module level only: not inside def/class
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                for sub in ast.walk(node):
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                        break
                    if isinstance(sub, ast.Attribute) and sub.attr in names:
                        offenders.append(f"{path.name}:{sub.lineno}: module-level read of {sub.attr}")
                    if isinstance(sub, ast.Constant) and sub.value in names and isinstance(node, (ast.Assign, ast.AnnAssign)) \
                            and any(isinstance(c, ast.Call) and getattr(c.func, "id", "") == "getattr" for c in ast.walk(node)):
                        offenders.append(f"{path.name}:{sub.lineno}: module-level getattr of {sub.value}")
                    # registry.read(s, KEY): the accessor for keys that are not identifiers
                    if isinstance(sub, ast.Call) and getattr(sub.func, "attr", "") == "read" \
                            and getattr(getattr(sub.func, "value", None), "id", "") == "registry" \
                            and any(isinstance(a, ast.Constant) and a.value in names for a in sub.args):
                        offenders.append(f"{path.name}:{sub.lineno}: module-level registry.read of a live key")
        self.assertEqual(offenders, [])


class RetiredTuningKeyTest(unittest.TestCase):
    """`tuning.SUIT_ACTUATE` (the key of the first single-suit actuator) is
    dropped on load, not migrated. Left unknown, one old key would fail
    validation and silently drop every other owner override."""

    def setUp(self):
        from config.user_overrides import normalize_user_settings
        self.normalize = normalize_user_settings

    def test_loading_a_file_with_the_old_key_keeps_the_other_settings(self):
        import warnings
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            out = self.normalize({"tuning": {"SUIT_ACTUATE": True, "OVERLAY_GUARD": "on"},
                                  "stocks": {"stocks.excess": 1050}})
        self.assertEqual(out["tuning"], {"OVERLAY_GUARD": "on"})
        self.assertEqual(out["stocks"], {"stocks.excess": 1050})
        self.assertTrue(any("SUIT_ACTUATE: retired" in str(w.message) for w in caught),
                        [str(w.message) for w in caught])

    def test_the_later_suit_switches_are_dropped_with_it(self):
        out = self.normalize({"floors": {"SUIT_SWITCH": "on"},
                              "tuning": {"SUIT_ACTUATE": True, "SUIT_PROTOCOL_ACTUATE": True,
                                         "COMBO_ROWS_ACTUATE": True},
                              "stocks": {"stocks.excess": 1050}})
        self.assertFalse(out.get("tuning"))
        self.assertNotIn("floors", out)
        self.assertEqual(out["stocks"], {"stocks.excess": 1050})


class PauseCommandTest(unittest.TestCase):
    def test_dispatch_handles_explicit_pause_and_resume(self):
        source = (ROOT / "bot_app.py").read_text(encoding="utf-8")
        self.assertIn('c in ("automation_pause_toggle", "automation_pause", "automation_resume")', source)
        self.assertIn("want = auto_resume.pause_command_wants_paused(c, state.automation_paused)", source)
        self.assertIn("auto_resume.note_pause(want)", source)
        self.assertIn("workflows_feature.note_pause_change()", source)
        self.assertIn("start_paused = auto_resume.startup_pause_requested(_settings_mod.BASE_DIR)", source)
        self.assertIn("if start_paused:\n        auto_resume.apply_startup_pause(start_paused, _dispatch)", source)


if __name__ == "__main__":
    unittest.main()
