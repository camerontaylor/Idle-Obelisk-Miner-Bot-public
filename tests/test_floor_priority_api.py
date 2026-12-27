"""Dashboard floor priority drop-down (owner 2026-12-06): GET/POST /api/floor_priority."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

import config.settings as s
from features.policy import strategy as policy
from web import config_api as api
from tests.frame_helpers import isolate_temp

ROOT = Path(__file__).resolve().parent.parent


class FloorPriorityApiTest(unittest.TestCase):
    def setUp(self):
        isolate_temp(self, "floor-priority-api-")
        # strategy.set_field mirrors the policy switches into state.workflows
        # (features/workflows.apply_policy_switch), and features/policy/strategy
        # derives the activities from that map. Restore it, or every later test
        # that asks the table sees delve + target_farm claims (found by the
        # order-dependent test_forces_plenty_on_the_hold_floor, 2026-12-12).
        import config.app_state as state
        saved = state.workflows
        state.workflows = {}
        self.addCleanup(setattr, state, "workflows", saved)

    def test_set_is_live_saved_and_keeps_other_settings(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            root = Path(folder)
            (root / "config").mkdir()
            path = root / "config/user_settings.json"
            path.write_text(json.dumps({"floors": {"FLOOR_PRIORITY": "stars", "STAR_MAX_FLOOR": 48},
                                        "bombs": {"BOMB_EXCESS": 1050}}), encoding="utf-8")
            app = Flask(__name__)
            app.register_blueprint(api.config_bp)
            with patch.object(api, "BASE_DIR", root), patch.object(api, "_push_log"), \
                    patch.object(policy, "BASE_DIR", root), \
                    patch.object(s, "FLOOR_PRIORITY", "stars", create=True):
                client = app.test_client()
                got = client.get("/api/floor_priority").get_json()
                self.assertEqual(got["mode"], "stars")
                self.assertIn("contracts", got["choices"])
                r = client.post("/api/floor_priority", json={"mode": "contracts"})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(s.FLOOR_PRIORITY, "stars")     # phase 6: no old-key write
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(saved["floors"]["FLOOR_PRIORITY"], "stars")
                self.assertEqual(saved["floors"]["STAR_MAX_FLOOR"], 48)
                self.assertEqual(saved["bombs"]["BOMB_EXCESS"], 1050)
                # Phase 2/6: the store is the only home of the floor mode.
                self.assertEqual(saved["strategy"]["overrides"]["deep"]["floor_mode"], "contracts")
                self.assertEqual(client.get("/api/floor_priority").get_json()["mode"], "contracts")
                before = path.read_text(encoding="utf-8")
                self.assertEqual(client.post("/api/floor_priority", json={"mode": "nope"}).status_code, 400)
                self.assertEqual(s.FLOOR_PRIORITY, "stars")
                self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_a_stale_field_edit_answers_409_and_changes_nothing(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            root = Path(folder)
            (root / "config").mkdir()
            path = root / "config/user_settings.json"
            path.write_text(json.dumps({"strategy": {"active": "leveling", "overrides": {}}}),
                            encoding="utf-8")
            app = Flask(__name__)
            app.register_blueprint(api.config_bp)
            with patch.object(api, "BASE_DIR", root), patch.object(api, "_push_log"), \
                    patch.object(policy, "BASE_DIR", root):
                client = app.test_client()
                r = client.post("/api/strategy/field",
                                json={"key": "floor_mode", "value": "stars", "preset": "deep"})
                self.assertEqual(r.status_code, 409)                     # reload, do not land
                self.assertTrue(r.get_json()["stale"])
                self.assertFalse(r.get_json()["ok"])
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["strategy"],
                                 {"active": "leveling", "overrides": {}})


if __name__ == "__main__":
    unittest.main()
