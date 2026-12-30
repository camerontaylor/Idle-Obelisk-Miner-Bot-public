"""The strategy store's HTTP routes: the reset body is validated (review
follow-up 3, CR F4) and a non-finite number is a 400 (CR F6). The store
actions themselves are tested in tests/test_strategy_store.py; the 409 flows
in tests/test_floor_priority_api.py (stale preset) and
tests/test_dashboard_strategy.cjs (the card)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

import config.app_state as state
import config.settings as s
import core.file_logger as core_log
from features.policy import strategy
from web import config_api as api

ROOT = Path(__file__).resolve().parent.parent


class StrategyApiTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config/user_settings.json"
        self.path.write_text(json.dumps({"strategy": {
            "active": "deep", "overrides": {"deep": {"activities.star_follow": False}}}}),
            encoding="utf-8")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        self.client = app.test_client()
        self.logs = []
        # A store write mirrors the policy switches into temp/workflow_auto.json
        # and into state.workflows: keep both out of the following tests, which
        # read the phase 1 record (strategy legacy snapshot) from them.
        for target, name, value in ((api, "BASE_DIR", self.root), (strategy, "BASE_DIR", self.root),
                                    (s, "TEMP_DIR", self.root / "temp"),
                                    (state, "workflows", {})):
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

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["strategy"]

    def reset(self, body, **kwargs):
        return self.client.post("/api/strategy/reset", json=body, **kwargs)

    def test_an_empty_or_ambiguous_reset_body_is_a_400_and_changes_nothing(self):
        for body in ({}, {"all": False}, {"all": "yes"}, {"key": ""}, {"key": 3}):
            with self.subTest(body=body):
                r = self.reset(body)
                self.assertEqual(r.status_code, 400)
                self.assertFalse(r.get_json()["ok"])
                self.assertEqual(self.saved()["overrides"],
                                 {"deep": {"activities.star_follow": False}})

    def test_a_malformed_body_is_a_400(self):
        r = self.client.post("/api/strategy/reset", data="{not json",
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.get_json()["ok"])
        self.assertEqual(self.saved()["overrides"],
                         {"deep": {"activities.star_follow": False}})

    def test_a_field_key_resets_that_override(self):
        r = self.reset({"key": "activities.star_follow"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.saved()["overrides"], {})
        record = strategy.current()
        self.assertIn("star_follow", record.activities)          # deep's own again
        self.assertFalse(record.star_after_climb)

    def test_all_must_be_exactly_true_to_reset_every_override(self):
        r = self.reset({"all": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.saved()["overrides"], {})
        # an explicit key still wins over a false `all`
        self.path.write_text(json.dumps({"strategy": {
            "active": "deep", "overrides": {"deep": {"activities.star_follow": False}}}}),
            encoding="utf-8")
        strategy._invalidate_store()
        self.assertEqual(self.reset({"all": False, "key": "activities.star_follow"}).status_code,
                         200)
        self.assertEqual(self.saved()["overrides"], {})

    def test_a_non_object_body_is_a_400_on_every_strategy_route(self):
        """A list or a bare string cannot reach the store (review follow-up 4,
        CR F14)."""
        before = self.path.read_text(encoding="utf-8")
        for route in ("/api/strategy/active", "/api/strategy/field", "/api/strategy/reset"):
            for body in ([], ["pets"], "pets", 3):
                with self.subTest(route=route, body=body):
                    r = self.client.post(route, json=body)
                    self.assertEqual(r.status_code, 400)
                    self.assertFalse(r.get_json()["ok"])
                    self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_the_confirmation_candidate_is_echoed_and_bound(self):
        """The 409 carries the candidate; a retry with another one is a second
        409 and writes nothing (review follow-up 4, CR F4)."""
        r = self.client.post("/api/strategy/active", json={"preset": "pets"})
        self.assertEqual(r.status_code, 409)
        need = r.get_json()
        self.assertEqual((need["preset"], need["rule"], need["at_level"]), ("pets", "level", 160))
        r = self.client.post("/api/strategy/active", json={
            "preset": "pets", "confirm": True,
            "expect": {"preset": "pets", "rule": "level", "at_level": 165}})
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.get_json()["needs_confirm"])
        self.assertEqual(self.saved()["active"], "deep")
        r = self.client.post("/api/strategy/active", json={
            "preset": "pets", "confirm": True,
            "expect": {"preset": need["preset"], "rule": need["rule"],
                       "at_level": need["at_level"]}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.saved()["active"], "pets")

    def test_a_confirm_without_the_candidate_cannot_arm_over_http(self):
        """Over HTTP `confirm` alone is not a confirmation: the request must
        also carry the `expect` candidate it was shown (CR F10). The Auto-
        Prestige switch keeps its unbound confirm because it calls the store
        directly."""
        r = self.client.post("/api/strategy/active", json={"preset": "pets", "confirm": True})
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.get_json()["needs_confirm"])
        self.assertEqual(self.saved()["active"], "deep")
        # A reset that would arm needs the candidate too.
        self.path.write_text(json.dumps({"strategy": {"active": "pets", "overrides": {
            "pets": {"prestige.rule": "never"}}}}), encoding="utf-8")
        strategy._invalidate_store()
        r = self.client.post("/api/strategy/reset", json={"all": True, "confirm": True})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.saved()["overrides"]["pets"]["prestige.rule"], "never")
        r = self.client.post("/api/strategy/reset", json={
            "all": True, "confirm": True,
            "expect": {"preset": "pets", "rule": "level", "at_level": 160}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["prestige"]["rule"], "level")

    def test_a_broken_store_is_shown_with_the_fallback_record(self):
        """The card shows the record the bot runs on and says the store is
        unavailable (review follow-up 4, CR F8)."""
        self.path.write_text("{not json", encoding="utf-8")
        strategy._invalidate_store()
        with patch.object(strategy, "store_initialized", lambda: True):
            payload = self.client.get("/api/strategy").get_json()
        self.assertTrue(payload["store_unavailable"])
        self.assertEqual(payload["prestige"]["rule"], "never")
        fields = {f["key"]: f["value"] for f in payload["fields"]}
        # The conservative record: no activities, contracts off, upgrade buying on.
        self.assertFalse(fields["activities.delve"]
                         or fields["activities.target_farm"])
        self.assertNotIn("activities.rainbow", fields)
        self.assertEqual(fields["buy.contracts_on"], False)
        self.assertTrue(fields["buy.upgrades"])

    def test_a_non_finite_number_is_a_400_and_writes_nothing(self):
        before = self.path.read_text(encoding="utf-8")
        for literal in ("Infinity", "-Infinity", "NaN"):
            with self.subTest(literal=literal):
                r = self.client.post("/api/strategy/field", data=(
                    '{"key": "prestige.at_level", "value": %s}' % literal),
                    content_type="application/json")
                self.assertEqual(r.status_code, 400)
                self.assertIn("whole number", r.get_json()["error"])
                self.assertEqual(self.path.read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
