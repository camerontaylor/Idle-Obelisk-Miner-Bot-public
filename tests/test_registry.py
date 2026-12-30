"""Settings registry: the generated bomb section must equal the hand-written one.

tests/golden/bombs_section.json was captured from the hand-written code before
the BOMB_* migration (validation rules, API defaults, override application).
Regenerate it only for a deliberate behavior change:
    python -B tests/test_registry.py --write-golden
"""
import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

GOLDEN = Path(__file__).parent / "golden" / "bombs_section.json"
PROBES = [0, 1, 2, 50, 1050, 100000, 100001, 1000000, 1000001, -1, 1.5, 0.5, True, False,
          "x", "", "grainbow", "rainbow", "golden", "Grainbow", None, [], [1], {},
          float("inf"), float("nan")]
OVERRIDES = {"bombs": {"BOMB_EXCESS_CLEAR": True, "BOMB_DESTRUCT_MIN": 4}}


def probe_label(value):
    return "nan" if isinstance(value, float) and math.isnan(value) else repr(value)


def capture_validation():
    """key -> {probe: 'ok' | error message} through validate_settings."""
    from config.validation import SETTINGS, validate_settings
    out = {}
    for key in SETTINGS["bombs"]:
        row = {}
        for probe in PROBES:
            try:
                validate_settings({"bombs": {key: probe}})
                row[probe_label(probe)] = "ok"
            except ValueError as exc:
                row[probe_label(probe)] = str(exc)
        out[key] = row
    return out


def capture_api_defaults():
    from web import config_api
    section = config_api.settings_defaults()["bombs"]
    return {"keys": list(section), "values": section}


def capture_overrides():
    """Apply the bomb overrides to a scratch globals dict; return what changed."""
    from config import user_overrides
    scratch = {}
    user_overrides.apply_overrides_to_settings(scratch, OVERRIDES)
    return {k: v for k, v in scratch.items() if k.startswith("BOMB_")}


def capture():
    return {"validation": capture_validation(), "api_defaults": capture_api_defaults(),
            "overrides": capture_overrides()}


class BombRegistryGolden(unittest.TestCase):
    def setUp(self):
        self.golden = json.loads(GOLDEN.read_text())

    def test_validation_matches_hand_written_rules(self):
        self.assertEqual(capture_validation(), self.golden["validation"])

    def test_api_defaults_match(self):
        self.assertEqual(capture_api_defaults(), self.golden["api_defaults"])

    def test_override_application_matches(self):
        self.assertEqual(capture_overrides(), self.golden["overrides"])


class RegistryShape(unittest.TestCase):
    def test_schema_describes_every_bomb_key(self):
        from config import registry
        schema = registry.schema()["bombs"]
        keys = [f["key"] for f in schema["fields"]]
        self.assertEqual(keys, list(self.golden_keys()))
        for field in schema["fields"]:
            self.assertTrue(field["hint"], field["key"])
            self.assertIn("default", field)
            self.assertFalse(field["restart_required"])    # live since 2026-12-10 (registry.LIVE_KEYS)
        self.assertEqual(keys, ["BOMB_EXCESS_CLEAR", "BOMB_DESTRUCT_MIN"])
        kinds = {f["key"]: f["kind"] for f in schema["fields"]}
        self.assertEqual(kinds, {"BOMB_EXCESS_CLEAR": "bool", "BOMB_DESTRUCT_MIN": "int"})
        # The Grainbow settings and the settings of the old bomb rules are not
        # in the section (docs/COMBO_ROWS_PLAN.md).
        self.assertNotIn("BOMB_FARM_PULSE", keys)
        self.assertFalse([key for key in keys if key.startswith("BOMB_GRAINBOW")])
        self.assertFalse({"BOMB_DESTRUCT_ON", "BOMB_DESTRUCT_FLOOR", "DEEP_RESOURCE_BOMBS",
                          "PLENTY_FIRST", "EXP_MIN_FLOOR"} & set(keys))

    def test_schema_defaults_equal_settings_module(self):
        from config import registry, settings as s
        for field in registry.schema()["bombs"]["fields"]:
            if not self._overridden():
                self.assertEqual(getattr(s, field["key"]), field["default"])

    @staticmethod
    def _overridden():
        return (ROOT / "config" / "user_settings.json").exists()

    @staticmethod
    def golden_keys():
        return json.loads(GOLDEN.read_text())["api_defaults"]["keys"]

    def test_numeric_min_is_explicit_and_negative_allowed(self):
        from config import registry
        from config.validation import rule_for
        with self.assertRaises(ValueError):
            registry.Setting("X_B", "x", 1, "int")
        rule = rule_for(registry.Setting("X_C", "x", -1, "int", min=-5, max=5))
        rule(-5, "p")
        with self.assertRaises(ValueError):
            rule(-6, "p")

    def test_a_setting_is_stored_under_its_key_and_read_through_the_accessor(self):
        """There is no attribute alias (old R12, 2026-12-30): the settings name
        is the key, also for a key that is not an identifier."""
        from config import registry
        row = registry.Setting("section.json_key", "bombs", 3, "int", min=0)
        self.assertEqual(row.name, "section.json_key")
        with self.assertRaises(TypeError):
            registry.Setting("json_key", "bombs", 3, "int", min=0, attr="SETTINGS_NAME")
        old = registry.SETTINGS
        registry.SETTINGS = old + (row,)
        try:
            ns = {}
            registry.install_defaults(ns, "bombs")
            self.assertEqual(ns["section.json_key"], 3)
            registry.apply_overrides({"bombs": {"section.json_key": 9}}, ns)
            self.assertEqual(ns["section.json_key"], 9)

            class Module:
                pass
            module = Module()
            self.assertEqual(registry.read(module, "section.json_key"), 3)
            setattr(module, "section.json_key", 9)
            self.assertEqual(registry.read(module, "section.json_key"), 9)
        finally:
            registry.SETTINGS = old

    def test_cross_check_hook_runs_after_key_rules(self):
        from config import registry
        from config.validation import validate_settings

        def check(values, path):
            if values.get("stocks.band", 0) > values.get("stocks.excess", 10**9):
                raise ValueError(path + ": band above excess")
        registry.CROSS_CHECKS["stocks"] = check
        try:
            with self.assertRaises(ValueError):
                validate_settings({"stocks": {"stocks.excess": 5, "stocks.band": 9}})
            validate_settings({"stocks": {"stocks.excess": 50, "stocks.band": 9}})
        finally:
            registry.CROSS_CHECKS.clear()

    def test_duplicate_keys_are_rejected(self):
        from config import registry
        one = registry.Setting("X_A", "x", 1, "int", min=0)
        with self.assertRaises(ValueError):
            registry.check_unique([one, one])


class SchemaEndpoint(unittest.TestCase):
    def test_schema_route_and_access_policy(self):
        from flask import Flask
        from web import security
        from web.config_api import config_bp
        app = Flask(__name__)
        app.before_request(security.enforce_dashboard_access_policy)
        app.register_blueprint(config_bp)
        client = app.test_client()
        ok = client.get("/api/config/schema", environ_overrides={"REMOTE_ADDR": "127.0.0.1"})
        self.assertEqual(ok.status_code, 200)
        self.assertIn("bombs", ok.get_json())
        denied = client.get("/api/config/schema", environ_overrides={"REMOTE_ADDR": "8.8.8.8"})
        self.assertEqual(denied.status_code, 403)


if __name__ == "__main__":
    if "--write-golden" in sys.argv:
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(json.dumps(capture(), indent=1, sort_keys=False) + "\n")
        print("wrote", GOLDEN)
    else:
        unittest.main()
