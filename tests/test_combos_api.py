"""The Bombs & drones HTTP API (docs/COMBO_ROWS_PLAN.md section 11.3)."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from flask import Flask

import config.app_state as state
import config.settings as s
from config import registry, strategies
from features import arbiter, beliefs, workflows
from features.policy import combos, combos_legacy as cl, strategy
from web import combos_api as api

ROOT = Path(__file__).resolve().parent.parent


def default_row(preset="deep", row="star"):
    return combos.validate_row(strategies.COMBO_ROWS[preset][row])


def legacy_rows(section, preset="deep"):
    settings = {name: getattr(s, name) for name in cl.SETTING_NAMES
                if getattr(s, name, None) is not None}
    return cl.rows_from_legacy(settings, section, preset)


class CombosApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="combos-api-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config" / "user_settings.json"
        self.section = {"active": "deep", "version": strategies.STORE_VERSION,
                        "overrides": {}}
        self.path.write_text(json.dumps({"strategy": self.section}), encoding="utf-8")
        self.logs = []
        self.warnings = []
        self.queued = []
        self.actuate = True
        self.latest = {"decision": {"floor": None, "floor_exact": False}}
        self.real_vein_last_floor = api._vein_last_floor

        def queue_run(slug, priority="normal", expires_s=None, source="a feature"):
            self.queued.append({"slug": slug, "priority": priority,
                                "expires_s": expires_s, "source": source})
            return True

        for p in (mock.patch.object(strategy, "BASE_DIR", self.root),
                  mock.patch.object(strategy, "_fallback_section", None),
                  mock.patch.object(strategy, "_warn", self.warnings.append),
                  mock.patch.object(strategy, "_log_change", lambda record: None),
                  mock.patch.object(workflows, "apply_policy_switch",
                                    lambda slug, enabled, log=True, persist=True: None),
                  mock.patch.object(workflows, "_auto_file",
                                    return_value=self.root / "temp" / "workflow_auto.json"),
                  mock.patch.object(workflows, "queue_run", side_effect=queue_run),
                  mock.patch.object(state, "workflows", {}),
                  mock.patch.object(s, "TEMP_DIR", self.root / "temp"),
                  mock.patch("core.file_logger.bot_log",
                             lambda message, *a, **k: self.logs.append(message)),
                  mock.patch("web.combos_api._vein_last_floor", return_value=78),
                  mock.patch.object(arbiter, "latest", side_effect=lambda *a, **k: self.latest),
                  mock.patch(
                      "web.combos_api._actuate",
                      side_effect=lambda: self.actuate)):
            p.start()
            self.addCleanup(p.stop)
        app = Flask(__name__)
        app.register_blueprint(api.combos_bp)
        self.client = app.test_client()
        strategy._invalidate_store()
        self.addCleanup(strategy._invalidate_store)

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["strategy"]

    def get(self):
        r = self.client.get("/api/combos")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def custom_star(self):
        value = default_row("deep", "star")
        value.update({"auto": "exp", "pulse": "off", "extra": {"clicks": 2},
                      "drones": ["midas"],
                      "steps": [{"from": 50, "auto": "veinmorph"}]})
        return value

    def put_row(self, row, value, preset="deep"):
        return self.client.put(f"/api/combos/{row}",
                               json={"preset": preset, "value": value})

    def delete_row(self, row, preset="deep"):
        return self.client.delete(f"/api/combos/{row}", json={"preset": preset})

    def put_saved(self, name, value):
        return self.client.put("/api/combos/saved/" + quote(name, safe=""),
                               json={"value": value})

    def delete_saved(self, name):
        return self.client.delete("/api/combos/saved/" + quote(name, safe=""))

    def test_get_lists_the_choices_from_game_and_strategy_and_the_four_rows(self):
        data = self.get()
        self.assertTrue(data["ok"])
        self.assertTrue(data["actuate"])
        self.assertEqual(data["preset"], "deep")
        self.assertEqual([b["id"] for b in data["bombs"]], list(combos.AUTO_CHOICES))
        for bomb in data["bombs"]:
            self.assertTrue(bomb["label"])
            self.assertTrue(bomb["icon"])
            self.assertTrue((ROOT / "web" / "static" / "images" / "game"
                             / (bomb["icon"] + ".png")).exists(), bomb)
        self.assertEqual([s["id"] for s in data["suits"]], list(strategies.SUITS))
        self.assertTrue(all(suit["label"] and suit["label"] != suit["id"]
                            for suit in data["suits"]))
        icons = {suit["id"]: suit["icon"] for suit in data["suits"]}
        for suit, icon in icons.items():       # an icon is named only when its file exists
            if icon:
                self.assertEqual(icon, f"suit_{suit}")
                self.assertTrue((ROOT / "web" / "static" / "images" / "game"
                                 / (icon + ".png")).exists(), suit)
        self.assertEqual({suit for suit, icon in icons.items() if not icon},
                         {"angler", "prism", "minotaur"})   # never seen worn: no art yet
        self.assertEqual(data["pulses"], ["transmuter", "off"])
        self.assertEqual((data["clicks_max"], data["max_suits"], data["max_steps"]),
                         (12, 3, 8))
        self.assertEqual([row["id"] for row in data["rows"]], list(combos.ROWS))
        self.assertEqual([row["label"] for row in data["rows"]],
                         ["Star floor", "Target ore", "Target veins", "Everything else"])
        expected = legacy_rows(self.section)
        for row in data["rows"]:
            self.assertEqual(row["value"], expected[row["id"]])
            self.assertEqual(row["preset_value"], default_row("deep", row["id"]))
            self.assertFalse(row["changed"])
            self.assertIsNone(row["previous"])
        self.assertEqual(data["saved"], [])
        self.assertIsNone(data["now"])
        self.assertEqual(data["vein_last_floor"], 78)
        self.assertIsInstance(data["drone_pause_below"], int)
        self.assertTrue(data["switching"])
        # The card's own settings, not a row's (owner 2026-12-28).
        self.assertEqual(data["defaults"], combos.repo_defaults())
        self.assertEqual(data["defaults_repo"], combos.repo_defaults())
        self.assertEqual(data["vein_swaps"], list(combos.VEIN_SWAP_CHOICES))
        self.assertNotIn("veinmorph", data["vein_swaps"])

    def test_get_caches_the_legacy_row_derivation_across_polls(self):
        with mock.patch.object(beliefs, "_combo_cache", {}), \
                mock.patch.object(cl, "rows_from_legacy",
                                  wraps=cl.rows_from_legacy) as rows:
            first = self.get()
            second = self.get()
        self.assertEqual(rows.call_count, 1)
        self.assertEqual(first["rows"], second["rows"])

    def test_get_reports_the_pause_and_switching_and_the_active_preset(self):
        strategy.set_active("leveling")
        strategy.set_field("drones.switching", False)
        strategy.set_field("drones.pause_below_floor", 60)
        data = self.get()
        self.assertEqual(data["preset"], "leveling")
        self.assertFalse(data["switching"])
        self.assertEqual(data["drone_pause_below"], 60)
        expected = legacy_rows({"active": "leveling", "overrides": {}}, "leveling")
        self.assertEqual(data["rows"][0]["value"], expected["star"])
        self.assertEqual(data["rows"][0]["preset_value"], default_row("leveling", "star"))

    def test_now_maps_the_last_decision_combo_and_is_null_until_it_exists(self):
        self.latest = {"decision": {
            "floor": 71, "floor_exact": True,
            "combo": {"row": "other", "auto": "plenty", "pulse": True,
                      "extra": {"clicks": 4},
                      "drones": ("elixir", "bombbear", "void"),
                      "backup": False, "why": "Everything else: Bomb of Plenty"}}}
        now = self.get()["now"]
        self.assertEqual(set(now), {"row", "floor", "exact", "auto", "pulse", "clicks",
                                    "backup", "drones", "suit_status", "why"})
        self.assertEqual(now["row"], "other")
        self.assertEqual((now["floor"], now["exact"]), (71, True))
        self.assertEqual(now["auto"], "plenty")
        self.assertTrue(now["pulse"])
        self.assertEqual(now["clicks"], 4)
        self.assertFalse(now["backup"])
        self.assertEqual(now["drones"], ["elixir", "bombbear", "void"])
        self.assertEqual(now["suit_status"],
                         "Elixir + Bomb Bear + Void (drone swapping on)")
        self.assertEqual(now["why"], "Everything else: Bomb of Plenty")

        self.latest = {"decision": {"floor": 71, "floor_exact": False,
                                    "combo": {"row": "star", "auto": "exp", "pulse": False,
                                              "extra": {"clicks": 0}, "drones": None,
                                              "backup": True,
                                              "suit_status": "custom status",
                                              "why": "why"}}}
        now = self.get()["now"]
        self.assertFalse(now["exact"])
        self.assertEqual(now["drones"], None)
        self.assertEqual(now["suit_status"], "custom status")
        self.assertTrue(now["backup"])

        for latest in ({"decision": {}}, {"decision": {"combo": None}},
                       {"decision": {"combo": "not a dict"}}, {}):
            self.latest = latest
            self.assertIsNone(self.get()["now"], latest)
        self.latest = None
        self.assertIsNone(self.get()["now"])

    def test_get_now_suit_status_follows_switching_off(self):
        strategy.set_field("drones.switching", False)
        self.latest = {"decision": {"floor": 71, "floor_exact": True,
                                    "combo": {"row": "other", "auto": "plenty",
                                              "pulse": False, "extra": {"clicks": 0},
                                              "drones": ["elixir"], "backup": False,
                                              "why": "w"}}}
        now = self.get()["now"]
        self.assertIn("drone swapping off", now["suit_status"])

    def test_get_now_is_null_when_arbiter_latest_raises(self):
        with mock.patch.object(arbiter, "latest", side_effect=RuntimeError("no snapshot")):
            self.assertIsNone(self.get()["now"])

    def test_vein_last_floor_reads_floors_star_max_floor_and_the_belief(self):
        with mock.patch("features.floors.star_max_floor", return_value=123) as cap, \
                mock.patch("features.beliefs.veins_last_floor", return_value=120) as last:
            self.assertEqual(self.real_vein_last_floor(), 120)
        cap.assert_called_once_with()
        last.assert_called_once_with(123)
        with mock.patch("features.floors.star_max_floor", side_effect=RuntimeError("x")):
            self.assertIsNone(self.real_vein_last_floor())

    def test_put_row_round_trip_queues_floor_manager_and_keeps_other_keys(self):
        value = self.custom_star()
        r = self.put_row("star", value)
        self.assertEqual(r.status_code, 200, r.get_json())
        data = r.get_json()
        star = next(row for row in data["rows"] if row["id"] == "star")
        self.assertTrue(star["changed"])
        self.assertEqual(star["value"], value)
        expected = legacy_rows(self.section)["star"]
        self.assertEqual(star["previous"], expected)
        stored = self.saved()
        self.assertEqual(stored["rows"]["deep"]["star"], value)
        self.assertEqual(stored["rows_previous"]["deep"]["star"],
                         expected)
        self.assertEqual(stored["overrides"], {})
        self.assertEqual(stored["version"], strategies.STORE_VERSION)
        self.assertEqual(len(self.queued), 1)
        self.assertEqual(self.queued[0]["slug"], "floor_manager")
        self.assertIn("Bombs & drones", self.queued[0]["source"])
        self.assertTrue(any("[STRATEGY] owner: deep row star:" in line
                            for line in self.logs), self.logs)

        r = self.delete_row("star")
        self.assertEqual(r.status_code, 200, r.get_json())
        star = next(row for row in r.get_json()["rows"] if row["id"] == "star")
        self.assertFalse(star["changed"])
        self.assertEqual(star["previous"], value)
        self.assertNotIn("deep", self.saved().get("rows", {}))
        self.assertEqual(self.saved()["rows_previous"]["deep"]["star"], value)
        self.assertEqual(len(self.queued), 2)

        # Reset all four rows from the card.
        self.put_row("star", value)
        self.put_row("target_ore", default_row("deep", "target_ore") | {"auto": "exp"})
        r = self.client.delete("/api/combos", json={"preset": "deep"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(all(not row["changed"] for row in r.get_json()["rows"]))
        self.assertNotIn("deep", self.saved().get("rows", {}))
        self.assertEqual(self.saved()["rows_previous"]["deep"]["star"], value)
        self.assertEqual(len(self.queued), 5)

    def put_defaults(self, value, preset="deep"):
        return self.client.put("/api/combos/defaults",
                               json={"preset": preset, "value": value})

    def test_the_card_defaults_round_trip_and_queue_floor_manager(self):
        r = self.put_defaults({"clicks": 6, "clicks_from": 50, "vein_swap": "mega"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        data = r.get_json()
        self.assertEqual(data["defaults"],
                         {"clicks": 6, "clicks_from": 50, "vein_swap": "mega"})
        self.assertEqual(data["defaults_repo"], combos.repo_defaults())
        self.assertEqual([item["slug"] for item in self.queued], ["floor_manager"])
        stored = json.loads(self.path.read_text(encoding="utf-8"))["strategy"]
        self.assertEqual(stored["combo_defaults"],
                         {"clicks": 6, "clicks_from": 50, "vein_swap": "mega"})
        # DELETE puts the repo defaults back and drops the key.
        r = self.client.delete("/api/combos/defaults", json={"preset": "deep"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["defaults"], combos.repo_defaults())
        stored = json.loads(self.path.read_text(encoding="utf-8"))["strategy"]
        self.assertNotIn("combo_defaults", stored)

    def test_the_card_defaults_route_status_codes(self):
        before = self.path.read_text(encoding="utf-8")
        for body in ({"preset": "deep", "value": {"clicks": -1}},
                     {"preset": "deep", "value": {"vein_swap": "veinmorph"}},
                     {"preset": "deep", "value": {"unknown": 1}},
                     {"preset": "deep", "value": "x"},
                     {"value": {"clicks": 1}},
                     []):
            r = self.client.put("/api/combos/defaults", json=body)
            self.assertEqual(r.status_code, 400, (body, r.get_json()))
            self.assertFalse(r.get_json()["ok"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(self.queued, [])
        # "defaults" is its own route, never read as a row name.
        strategy.set_active("leveling")
        after_switch = self.path.read_text(encoding="utf-8")
        r = self.put_defaults({"clicks": 1}, preset="deep")
        self.assertEqual(r.status_code, 409, r.get_json())
        self.assertTrue(r.get_json()["stale"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), after_switch)
        self.assertEqual(self.queued, [])

    def test_the_card_defaults_are_read_only_while_actuate_is_off(self):
        self.actuate = False
        before = self.path.read_text(encoding="utf-8")
        for r in (self.put_defaults({"clicks": 1}),
                  self.client.delete("/api/combos/defaults", json={"preset": "deep"})):
            self.assertEqual(r.status_code, 409, r.get_json())
            payload = r.get_json()
            self.assertFalse(payload["ok"])
            self.assertIn("read-only", payload["error"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(self.queued, [])

    def test_a_row_may_leave_its_clicks_to_the_card(self):
        value = default_row("deep", "star")
        value.pop("extra", None)
        value["auto"] = "exp"
        r = self.put_row("star", value)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        row = next(item for item in r.get_json()["rows"] if item["id"] == "star")
        self.assertNotIn("extra", row["value"])
        self.assertTrue(row["changed"])

    def test_row_route_status_codes(self):
        value = self.custom_star()
        before = self.path.read_text(encoding="utf-8")
        # 404 for an unknown row, on both methods, before touching actuate.
        for r in (self.put_row("nope", value), self.delete_row("nope")):
            self.assertEqual(r.status_code, 404)
            self.assertFalse(r.get_json()["ok"])
            self.assertTrue(r.get_json()["error"])
        # 400 for an invalid value, a missing preset or a non-object body.
        bad_bodies = [
            {"preset": "deep", "value": {"auto": "nope", "pulse": "off",
                                         "extra": {"clicks": 0}, "drones": "leave",
                                         "steps": []}},
            {"preset": "deep", "value": None},
            {"preset": "deep"},
            {"value": value},
            [],
        ]
        for body in bad_bodies:
            r = self.client.put("/api/combos/star", json=body)
            self.assertEqual(r.status_code, 400, (body, r.get_json()))
            self.assertFalse(r.get_json()["ok"])
        for raw in ("{not json", json.dumps(["a"])):
            r = self.client.put("/api/combos/star", data=raw,
                                content_type="application/json")
            self.assertEqual(r.status_code, 400, raw)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(self.queued, [])

        # 409 stale on PUT, DELETE row and DELETE all; nothing written or queued.
        strategy.set_active("leveling")
        after_switch = self.path.read_text(encoding="utf-8")
        for r in (self.put_row("star", value, preset="deep"),
                  self.delete_row("star", preset="deep"),
                  self.client.delete("/api/combos", json={"preset": "deep"})):
            self.assertEqual(r.status_code, 409, r.get_json())
            payload = r.get_json()
            self.assertFalse(payload["ok"])
            self.assertTrue(payload["stale"])
            self.assertIn("preset", payload["error"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), after_switch)
        self.assertEqual(self.queued, [])

    def test_read_only_when_actuate_is_off_refuses_every_row_change(self):
        self.actuate = False
        data = self.get()
        self.assertFalse(data["actuate"])
        before = self.path.read_text(encoding="utf-8")
        value = self.custom_star()
        for r in (self.put_row("star", value),
                  self.delete_row("star"),
                  self.client.delete("/api/combos", json={"preset": "deep"})):
            self.assertEqual(r.status_code, 409, r.get_json())
            payload = r.get_json()
            self.assertFalse(payload["ok"])
            self.assertNotIn("stale", payload)
            self.assertIn("read-only", payload["error"])
            self.assertIn("COMBO_ROWS_ACTUATE", payload["error"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(self.queued, [])
        # Saved-combo routes are behind the same switch as the row routes.
        saved_value = self.custom_star()
        for r in (self.put_saved("hold", saved_value), self.delete_saved("hold")):
            self.assertEqual(r.status_code, 409, r.get_json())
            payload = r.get_json()
            self.assertFalse(payload["ok"])
            self.assertNotIn("stale", payload)
            self.assertIn("read-only", payload["error"])
            self.assertIn("COMBO_ROWS_ACTUATE", payload["error"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(self.queued, [])

    def test_saved_combo_routes_names_with_slashes_and_status_codes(self):
        value = self.custom_star()
        names = ["a/b", "odd name \"x\"", "ünïcode/日本"]
        for index, name in enumerate(names):
            row = copy.deepcopy(value)
            row["extra"] = {"clicks": index}
            r = self.put_saved(name, row)
            self.assertEqual(r.status_code, 200, (name, r.get_json()))
            saved = {item["name"]: item["value"] for item in r.get_json()["saved"]}
            self.assertEqual(saved[name]["extra"], {"clicks": index})
        self.assertEqual(len(self.saved()["saved_combos"]), len(names))

        # Replacing an existing name updates it in place (no duplicate).
        replacement = default_row("deep", "star") | {"auto": "mega"}
        r = self.put_saved("a/b", replacement)
        self.assertEqual(r.status_code, 200, r.get_json())
        saved = r.get_json()["saved"]
        self.assertEqual(len(saved), len(names))
        self.assertEqual(next(item for item in saved if item["name"] == "a/b")["value"],
                         combos.validate_row(replacement))

        # Bad names and values are 400 and change nothing.
        before = self.path.read_text(encoding="utf-8")
        for name, body in (("x" * 41, {"value": value}),
                           ("a/b", {"value": {"auto": "nope"}}),
                           ("a/b", {})):
            r = self.client.put("/api/combos/saved/" + quote(name, safe=""),
                                json=body)
            self.assertEqual(r.status_code, 400, (name, body, r.get_json()))
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        # A 21st saved combo is a 400.
        for index in range(20 - len(names)):
            self.assertEqual(self.put_saved(f"extra {index}", value).status_code, 200)
        refused = self.put_saved("twenty-one", value)
        self.assertEqual(refused.status_code, 400, refused.get_json())
        self.assertFalse(refused.get_json()["ok"])
        # 404 for an unknown name on DELETE.
        self.assertEqual(self.delete_saved("missing").status_code, 404)
        self.assertFalse(self.delete_saved("missing").get_json()["ok"])
        # Delete with no body (the card sends none); the slash name works too.
        r = self.delete_saved("a/b")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertNotIn("a/b", [item["name"] for item in r.get_json()["saved"]])
        self.assertEqual(self.queued, [])

    def test_saved_names_are_trimmed_and_slash_edges_are_400(self):
        value = self.custom_star()
        r = self.put_saved("  spaced name  ", value)
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual([item["name"] for item in r.get_json()["saved"]],
                         ["spaced name"])
        r = self.put_saved("trail/", value)
        self.assertEqual(r.status_code, 400, r.get_json())
        self.assertFalse(r.get_json()["ok"])
        r = self.delete_saved("trail/")
        self.assertEqual(r.status_code, 400, r.get_json())
        # A leading slash is normalized away by Flask's routing before the
        # view runs; the store function refuses it directly.
        for bad in ("/lead", "/"):
            with self.subTest(name=bad):
                with self.assertRaises(ValueError):
                    strategy.save_combo(bad, value)
                with self.assertRaises(ValueError):
                    strategy.delete_combo(bad)
        self.assertEqual([item["name"] for item in self.get()["saved"]], ["spaced name"])
        r = self.delete_saved("  spaced name  ")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["saved"], [])

    def test_a_queue_failure_is_logged_and_does_not_fail_the_save(self):
        value = self.custom_star()
        with mock.patch.object(workflows, "queue_run",
                               side_effect=RuntimeError("queue down")):
            r = self.put_row("star", value)
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.saved()["rows"]["deep"]["star"], value)
        self.assertTrue(any("floor_manager not queued" in line
                            and "RuntimeError: queue down" in line
                            for line in self.logs), self.logs)
        self.assertTrue(any("[COMBOS] card:" in line for line in self.logs), self.logs)
        # A refusal (False) is logged too, and the save still stands.
        with mock.patch.object(workflows, "queue_run", return_value=False):
            r = self.put_row("target_ore", default_row("deep", "target_ore") | {"auto": "exp"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(any("the workflow queue refused it" in line
                            for line in self.logs), self.logs)

    def test_the_registry_has_the_live_tuning_switch_off_by_default(self):
        setting = registry.by_key("COMBO_ROWS_ACTUATE")
        self.assertIsNotNone(setting)
        self.assertEqual((setting.section, setting.kind, setting.default),
                         ("tuning", "bool", False))
        self.assertIn("COMBO_ROWS_ACTUATE", registry.LIVE_KEYS)
        self.assertEqual(setting.hint,
                         "on: the Bombs & drones card decides; off: the old rules "
                         "decide and the card is read-only")

    def test_saved_combo_writes_refuse_a_missing_store_or_section_and_leave_the_file(self):
        value = self.custom_star()
        self.path.write_text(json.dumps({"startup_defaults": {"lootbug_enabled": True}}),
                             encoding="utf-8")
        strategy._invalidate_store()
        before = self.path.read_text(encoding="utf-8")
        for r in (self.put_saved("hold", value), self.delete_saved("hold")):
            self.assertEqual(r.status_code, 400, r.get_json())
            self.assertFalse(r.get_json()["ok"])
            self.assertIn("strategy store is unavailable", r.get_json()["error"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

        self.path.unlink()
        strategy._invalidate_store()
        for r in (self.put_saved("hold", value), self.delete_saved("hold")):
            self.assertEqual(r.status_code, 400, r.get_json())
            self.assertFalse(r.get_json()["ok"])
        self.assertFalse(self.path.exists())
        self.assertEqual(self.queued, [])

    def test_a_write_on_an_unreadable_store_is_plain_and_logged(self):
        value = self.custom_star()
        self.path.write_text("{not json", encoding="utf-8")
        before = self.path.read_text(encoding="utf-8")
        for r in (self.put_saved("hold", value), self.put_row("star", value),
                  self.delete_saved("hold")):
            self.assertEqual(r.status_code, 500, r.get_json())
            payload = r.get_json()
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["error"],
                             "The saved strategy file cannot be read, so nothing was changed.")
            self.assertNotIn("Expecting value", payload["error"])
            self.assertNotIn("JSONDecodeError", payload["error"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertTrue(any("[COMBOS] card: write failed: saved strategy unreadable:"
                            in line and "JSONDecodeError" in line
                            for line in self.logs), self.logs)

    def test_a_get_failure_is_a_json_500(self):
        with mock.patch.object(api, "_payload", side_effect=RuntimeError("boom")):
            r = self.client.get("/api/combos")
        self.assertEqual(r.status_code, 500)
        payload = r.get_json()
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"],
                         "Could not read the combo rows from the saved strategy. Retrying.")
        self.assertNotIn("boom", payload["error"])
        self.assertTrue(any("[COMBOS] card: load failed: RuntimeError: boom" in line
                            for line in self.logs), self.logs)


if __name__ == "__main__":
    unittest.main()
