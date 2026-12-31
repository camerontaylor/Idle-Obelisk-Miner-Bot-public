"""Settings tab layout (docs/SIMPLIFY_PLAN.md S4): the short Tuning list names
real settings, once each, and the route serves it."""
import unittest

from flask import Flask

from config import registry, settings
from web import security
from web.config_api import config_bp, settings_defaults


class SettingsLayoutTest(unittest.TestCase):
    def test_every_tuning_entry_is_a_setting_the_form_shows(self):
        defaults = settings_defaults()
        for section, key in registry.TUNING:
            with self.subTest(key=key):
                self.assertIn(section, defaults)
                self.assertIn(key, defaults[section])

    def test_every_setting_has_one_plain_name(self):
        shown = {key for section, values in settings_defaults().items() if section != "strategy" for key in values}
        names = registry.names()
        self.assertEqual(shown, set(names))
        self.assertEqual(len(names), len(set(names.values())), "two settings share a name")
        for key, name in names.items():
            with self.subTest(key=key):
                self.assertRegex(name, r"^[A-Z][^_]{2,49}$")
        self.assertEqual(names["STAR_PRIORITY"], registry.quick(settings)[0]["label"])

    def test_sections_have_labels_and_notes_for_the_reader(self):
        layout, schema = registry.layout(), registry.schema()
        sections = {section for section, values in settings_defaults().items() if section != "strategy"}
        self.assertEqual(sections, set(layout["sections"]) | set(schema))
        texts = [section["note"] for section in [*layout["sections"].values(), *schema.values()]]
        texts += [field["hint"] for section in schema.values() for field in section["fields"]]
        for text in texts:
            with self.subTest(text=text[:60]):
                self.assertNotRegex(text, r"(features|docs|tools|temp|core|images)/|[Oo]wner|\b[Pp]hase \d|\d{4}-\d\d-\d\d")

    def test_tuning_list_is_short_and_has_no_duplicates(self):
        pairs = list(registry.TUNING)
        self.assertEqual(len(pairs), len(set(pairs)))
        self.assertLessEqual(len(pairs), 12)

    def test_tuning_list_stays_out_of_the_strategy_store(self):
        # The strategy store is edited on the Home cards; the form never draws it.
        self.assertNotIn("strategy", {section for section, _key in registry.TUNING})

    def test_default_tiers_are_declared_tiers(self):
        tiers = {section.tier for section in registry.SECTIONS}
        for tier in registry.DEFAULT_TIERS:
            self.assertIn(tier, tiers)
        # Something is left for the Advanced fold.
        self.assertTrue(tiers - set(registry.DEFAULT_TIERS))

    def test_layout_route_is_local_only_and_serves_the_registry_layout(self):
        app = Flask(__name__)
        app.before_request(security.enforce_dashboard_access_policy)
        app.register_blueprint(config_bp)
        client = app.test_client()
        ok = client.get("/api/config/layout", environ_overrides={"REMOTE_ADDR": "127.0.0.1"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.get_json(), registry.layout())
        self.assertEqual(ok.get_json()["default_tiers"], ["Account", "Strategy"])
        self.assertEqual(ok.get_json()["tuning"][0],
                         {"section": "transmute_hold", "key": "GAME_SPEED"})
        self.assertEqual(ok.get_json()["names"]["GAME_SPEED"], "Game speed")
        denied = client.get("/api/config/layout", environ_overrides={"REMOTE_ADDR": "8.8.8.8"})
        self.assertEqual(denied.status_code, 403)


if __name__ == "__main__":
    unittest.main()
