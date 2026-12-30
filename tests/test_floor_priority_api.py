"""The strategy card's field route (POST /api/strategy/field). The older
/api/floor_priority route was removed on 2026-12-30 (docs/SIMPLIFY_PLAN.md S0)
and the floor mode field went with the dissolved modes (S3b)."""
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
                self.assertEqual(client.get("/api/floor_priority").status_code, 404)
                self.assertEqual(client.post("/api/floor_priority", json={"mode": "contracts"}).status_code, 404)
                r = client.post("/api/strategy/field",
                                json={"key": "activities.star_follow", "value": False})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(s.FLOOR_PRIORITY, "stars")     # phase 6: no old-key write
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(saved["floors"]["FLOOR_PRIORITY"], "stars")
                self.assertEqual(saved["floors"]["STAR_MAX_FLOOR"], 48)
                self.assertEqual(saved["bombs"]["BOMB_EXCESS"], 1050)
                # Phase 2/6: the store is the only home of the setting.
                self.assertIs(saved["strategy"]["overrides"]["deep"]
                              ["activities.star_follow"], False)
                before = path.read_text(encoding="utf-8")
                # The retired floor mode field and an invalid value are 400s.
                for body in ({"key": "floor_mode", "value": "contracts"},
                             {"key": "activities.star_follow", "value": "nope"}):
                    r = client.post("/api/strategy/field", json=body)
                    self.assertEqual(r.status_code, 400, body)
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
                                json={"key": "activities.delve", "value": True,
                                      "preset": "deep"})
                self.assertEqual(r.status_code, 409)                     # reload, do not land
                self.assertTrue(r.get_json()["stale"])
                self.assertFalse(r.get_json()["ok"])
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["strategy"],
                                 {"active": "leveling", "overrides": {}})


if __name__ == "__main__":
    unittest.main()
