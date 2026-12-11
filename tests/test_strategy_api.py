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
            "active": "deep", "overrides": {"deep": {"floor_mode": "stars"}}}}),
            encoding="utf-8")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        self.client = app.test_client()
        self.logs = []
        for target, name, value in ((api, "BASE_DIR", self.root), (strategy, "BASE_DIR", self.root)):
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
                self.assertEqual(self.saved()["overrides"], {"deep": {"floor_mode": "stars"}})

    def test_a_malformed_body_is_a_400(self):
        r = self.client.post("/api/strategy/reset", data="{not json",
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.get_json()["ok"])
        self.assertEqual(self.saved()["overrides"], {"deep": {"floor_mode": "stars"}})

    def test_a_field_key_resets_that_override(self):
        r = self.reset({"key": "floor_mode"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.saved()["overrides"], {})
        self.assertEqual(strategy.current().floor_mode, "veinmorph")

    def test_all_must_be_exactly_true_to_reset_every_override(self):
        r = self.reset({"all": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.saved()["overrides"], {})
        # an explicit key still wins over a false `all`
        self.path.write_text(json.dumps({"strategy": {
            "active": "deep", "overrides": {"deep": {"floor_mode": "stars"}}}}), encoding="utf-8")
        strategy._invalidate_store()
        self.assertEqual(self.reset({"all": False, "key": "floor_mode"}).status_code, 200)
        self.assertEqual(self.saved()["overrides"], {})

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
