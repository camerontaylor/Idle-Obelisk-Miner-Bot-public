"""One switch per feature (docs/SIMPLIFY_PLAN.md section 3, phase S3a): the
layout the dashboard draws, the three controls over stored fields (Prestige,
Sell, Chain) and the saved Stars switch."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

import config.app_state as state
import config.settings as s
import core.file_logger as core_log
from config import registry, strategies
from features import prestige_gate, stars, workflows
from features.policy import strategy
from web import config_api as api

ROOT = Path(__file__).resolve().parent.parent


class LayoutTest(unittest.TestCase):
    def test_every_editable_field_has_exactly_one_home(self):
        """A row of the layout, a control that stands for it, or another card."""
        shown = {key for _section, rows in strategies.LAYOUT for key in rows}
        covered = {key for control in strategies.CONTROL_KEYS
                   for key in strategies.CONTROL_FIELDS[control]}
        for field in strategies.FIELDS:
            if not field.editable:
                continue
            places = [field.key in shown, field.key in covered,
                      field.key in strategies.SHOWN_ELSEWHERE]
            self.assertEqual(sum(places), 1, field.key)
        self.assertEqual(shown - {f.key for f in strategies.FIELDS},
                         set(strategies.CONTROL_KEYS))

    def test_the_names_and_descriptions_are_the_plans(self):
        table = {
            "activities.target_farm": ("Build targets", "Farm what the next target costs, then buy it."),
            "activities.star_park": ("Park on star buffs", "Stay on a star floor while a star buff runs."),
            "activities.star_follow": ("Follow star floors",
                                       "Between buffs, move to the best star floor of the chosen zone."),
            "activities.delve": ("Contract farming", "Jump to contract floors and clear them."),
            "buy.contracts_on": ("Contract buys", "Complete contracts and buy the plan's rows."),
            "buy.upgrades": ("Buy upgrades", "Buy on the Upgrades page during Craft + Buy. Off: craft only."),
        }
        for key, (label, hint) in table.items():
            field = strategies.FIELD_BY_KEY[key]
            self.assertEqual((field.label, field.hint), (label, hint), key)
        self.assertEqual(strategies.FIELD_BY_KEY["activities.hold"].label, "Hold a floor")
        self.assertEqual(strategies.CONTROL_TEXT[strategies.CONTROL_PRESTIGE],
                         ("Prestige", "Prestige by itself when the rule below is met."))
        self.assertEqual(strategies.CONTROL_TEXT[strategies.CONTROL_SELL][0], "Sell surplus ore")

    def test_the_main_activities_are_in_one_place_and_again_beside_their_settings(self):
        layout = dict(strategies.LAYOUT)
        self.assertEqual(strategies.LAYOUT[0][0], "Activities")
        for key, section in (("activities.star_park", "Stars"), ("activities.star_follow", "Stars"),
                             ("activities.delve", "Contracts"), ("buy.contracts_on", "Contracts"),
                             (strategies.CONTROL_PRESTIGE, "Prestige"), ("buy.upgrades", "Buying"),
                             (strategies.CONTROL_SELL, "Buying")):
            self.assertIn(key, layout["Activities"], key)
            self.assertIn(key, layout[section], key)
        # Home only, per the plan's table.
        self.assertIn("activities.hold", layout["Activities"])
        self.assertIn("activities.target_farm", layout["Activities"])   # and on the Targets tab
        # Prestige section: the switch, then the limits of S2.
        self.assertEqual(layout["Prestige"][:5], (
            strategies.CONTROL_PRESTIGE, "prestige.at_level", "prestige.latest_level",
            "prestige.after_minutes", "prestige.at_floor"))
        # Drone swapping is on the Bombs & drones card only.
        self.assertNotIn("drones.switching", {key for _s, rows in strategies.LAYOUT for key in rows})

    def test_chain_mode_reads_the_three_fields_as_the_chain_table_does(self):
        cases = ((("running", 0, False), "running"), (("running", 60, False), "running"),
                 (("paused", 0, False), "paused"), (("paused", 60, False), "from_floor"),
                 (("paused", 0, True), "running"), (("paused", 60, True), "running"))
        for (default, floor, always), mode in cases:
            self.assertEqual(strategies.chain_mode(default, floor, always), mode,
                             (default, floor, always))
        for mode, floor in (("running", 0), ("paused", 0), ("from_floor", 73)):
            fields = strategies.chain_fields(mode, floor)
            self.assertEqual(strategies.chain_mode(fields["chain.default"], fields["chain.run_floor"],
                                                   fields["chain.always_running"]), mode)
        for bad in (("from_floor", 0), ("from_floor", 1001), ("sometimes", 0)):
            with self.assertRaises(ValueError):
                strategies.chain_fields(*bad)

    def test_quick_settings_have_their_place(self):
        rows = {row["key"]: row for row in registry.quick(s)}
        for key in ("STAR_PRIORITY", "STAR_CHASE_MAXED", "STAR_CHASE_FROM_FLOOR", "STAR_AVOID_BOMB_PENALTY"):
            self.assertEqual(rows[key]["place"], "stars", key)
        self.assertEqual(rows["PRESTIGE_HOLD_MAX_MIN"]["place"], "prestige")
        self.assertEqual(rows["PRESTIGE_HOLD_MAX_MIN"]["label"], "Wait for buffs, at most")
        self.assertEqual(rows["EXP_GAIN_TARGET"]["place"], "buying")
        self.assertEqual(rows["veins_unlocked_to"]["place"], "run")


class ControlsApiTest(unittest.TestCase):
    def setUp(self):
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
                                    (s, "TEMP_DIR", self.root / "temp"), (s, "SELL_MODE", "pass"),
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
        return json.loads(self.path.read_text(encoding="utf-8"))

    def overrides(self, preset="deep"):
        return self.saved()["strategy"]["overrides"].get(preset, {})

    def post(self, key, value, **extra):
        return self.client.post("/api/strategy/field",
                                json={"key": key, "value": value, "preset": extra.pop("preset", "deep"),
                                      **extra})

    def payload(self):
        return self.client.get("/api/strategy").get_json()

    # ---- the payload the dashboard draws from

    def test_the_payload_carries_the_layout_and_the_three_controls(self):
        data = self.payload()
        self.assertEqual([entry["section"] for entry in data["layout"]],
                         [name for name, _rows in strategies.LAYOUT])
        keys = {f["key"] for f in data["fields"]} | set(data["controls"])
        for entry in data["layout"]:
            for key in entry["rows"]:
                self.assertIn(key, keys, key)
        controls = data["controls"]
        self.assertEqual(set(controls), set(strategies.CONTROL_KEYS))
        self.assertEqual((controls["prestige.on"]["kind"], controls["prestige.on"]["value"]),
                         ("bool", False))
        self.assertEqual((controls["sell.mode"]["value"], controls["sell.mode"]["choices"]),
                         ("off", ["off", "surplus", "targets"]))
        self.assertEqual((controls["chain.mode"]["value"], controls["chain.mode"]["floor"]),
                         ("running", 0))
        for control in controls.values():
            self.assertTrue(control["label"] and control["hint"] and control["control"])
            self.assertFalse(control["changed"])

    # ---- Prestige: the switch keeps the confirm step

    def test_switching_prestige_on_needs_the_owners_confirmation(self):
        r = self.post("prestige.on", True)
        self.assertEqual(r.status_code, 409)
        body = r.get_json()
        self.assertTrue(body["needs_confirm"])
        self.assertEqual((body["preset"], body["rule"]), ("deep", "xp"))
        self.assertEqual(self.overrides(), {})
        self.assertFalse(prestige_gate.prestige_allowed()[0])
        # A bare confirm, not bound to what was shown, cannot arm either.
        r = self.post("prestige.on", True, confirm=True)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.overrides(), {})
        self.assertEqual(strategy.current().prestige.rule, "never")

    def test_a_confirmation_for_another_candidate_asks_again(self):
        r = self.post("prestige.on", True, confirm=True,
                      expect={"preset": "deep", "rule": "level", "at_level": 190})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.overrides(), {})

    def test_a_confirmed_switch_arms_and_switching_off_asks_nothing(self):
        r = self.post("prestige.on", True, confirm=True,
                      expect={"preset": "deep", "rule": "xp", "at_level": 0})
        self.assertEqual(r.status_code, 200, r.get_json())
        body = r.get_json()
        self.assertTrue(body["controls"]["prestige.on"]["value"])
        self.assertTrue(body["controls"]["prestige.on"]["changed"])
        self.assertEqual(self.overrides(), {strategies.ARMED_KEY: True})
        self.assertEqual(strategy.current().prestige.rule, "xp")
        self.assertTrue(strategy.policy_switch_state()["auto_prestige"])
        # Repeating the request changes nothing (an explicit value, not a toggle).
        again = self.post("prestige.on", True, confirm=True,
                          expect={"preset": "deep", "rule": "xp", "at_level": 0})
        self.assertEqual(again.status_code, 200)
        self.assertEqual(self.overrides(), {strategies.ARMED_KEY: True})
        off = self.post("prestige.on", False)
        self.assertEqual(off.status_code, 200)
        self.assertFalse(off.get_json()["controls"]["prestige.on"]["value"])
        self.assertEqual(self.overrides(), {})
        self.assertEqual(strategy.current().prestige.rule, "never")
        self.assertFalse(prestige_gate.prestige_allowed()[0])

    def test_on_a_prestiging_preset_off_stores_never_and_on_asks_again(self):
        strategy.set_active("pets", confirm=True)
        off = self.post("prestige.on", False, preset="pets")
        self.assertEqual(off.status_code, 200)
        self.assertEqual(self.overrides("pets"), {"prestige.rule": "never"})
        self.assertEqual(strategy.current().prestige.rule, "never")
        self.assertEqual(self.post("prestige.on", True, preset="pets").status_code, 409)
        self.assertEqual(self.overrides("pets"), {"prestige.rule": "never"})
        shown = self.post("prestige.on", True, preset="pets").get_json()
        on = self.post("prestige.on", True, preset="pets", confirm=True,
                       expect={"preset": shown["preset"], "rule": shown["rule"],
                               "at_level": shown["at_level"]})
        self.assertEqual(on.status_code, 200)
        self.assertEqual(self.overrides("pets"), {})
        self.assertEqual(strategy.current().prestige.rule, "level")

    def test_the_prestige_switch_and_the_workflow_switch_are_one_value(self):
        strategy.toggle_policy_switch("auto_prestige")            # the old Auto switch path
        self.assertTrue(self.payload()["controls"]["prestige.on"]["value"])
        self.assertEqual(self.post("prestige.on", False).status_code, 200)
        self.assertFalse(strategy.policy_switch_state()["auto_prestige"])

    def test_a_value_that_is_not_true_or_false_is_refused(self):
        for value in ("on", 1, None):
            r = self.post("prestige.on", value)
            self.assertEqual(r.status_code, 400, value)
        self.assertEqual(self.overrides(), {})
        # The rule itself is still not a field anyone can post.
        self.assertEqual(self.post("prestige.rule", "level").status_code, 400)
        self.assertEqual(strategy.current().prestige.rule, "never")

    def test_a_stale_preset_is_refused(self):
        r = self.post("prestige.on", False, preset="pets")
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.get_json()["stale"])

    # ---- Chain: one control over three fields

    def test_the_chain_control_writes_the_three_fields_in_one_save(self):
        r = self.post("chain.mode", "from_floor", floor=73)
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.overrides(), {"chain.default": "paused", "chain.run_floor": 73})
        control = r.get_json()["controls"]["chain.mode"]
        self.assertEqual((control["value"], control["floor"], control["changed"]),
                         ("from_floor", 73, True))
        self.assertEqual(strategy.current().chain.run_floor, 73)
        r = self.post("chain.mode", "paused")
        self.assertEqual(self.overrides(), {"chain.default": "paused"})
        r = self.post("chain.mode", "running")
        self.assertEqual(self.overrides(), {})
        self.assertEqual(r.get_json()["controls"]["chain.mode"]["value"], "running")

    def test_running_clears_an_always_running_row_it_makes_redundant(self):
        strategy.set_field("chain.always_running", True)
        strategy.set_field("chain.default", "paused")
        self.assertEqual(self.payload()["controls"]["chain.mode"]["value"], "running")
        self.post("chain.mode", "paused")
        self.assertEqual(self.overrides(), {"chain.default": "paused"})
        self.assertEqual(self.payload()["controls"]["chain.mode"]["value"], "paused")

    def test_a_bad_chain_value_is_a_400_and_writes_nothing(self):
        for value, extra in (("from_floor", {}), ("from_floor", {"floor": 0}),
                             ("from_floor", {"floor": 5000}), ("sometimes", {})):
            r = self.post("chain.mode", value, **extra)
            self.assertEqual(r.status_code, 400, (value, extra))
        self.assertEqual(self.overrides(), {})

    # ---- Sell: off / surplus / targets

    def test_the_sell_control_sets_the_switch_and_the_mode(self):
        r = self.post("sell.mode", "targets")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["controls"]["sell.mode"]["value"], "targets")
        self.assertEqual(self.overrides(), {"buy.sell_surplus": True})
        self.assertEqual(self.saved()["selling"], {"SELL_MODE": "targets"})
        self.assertEqual(s.SELL_MODE, "targets")                 # live
        self.assertTrue(strategy.current().buy.sell_surplus)
        r = self.post("sell.mode", "surplus")
        self.assertEqual(r.get_json()["controls"]["sell.mode"]["value"], "surplus")
        self.assertEqual(self.saved()["selling"], {"SELL_MODE": "pass"})
        self.assertEqual(self.overrides(), {"buy.sell_surplus": True})
        # Off keeps the mode for the next time it is switched on.
        r = self.post("sell.mode", "off")
        self.assertEqual(r.get_json()["controls"]["sell.mode"]["value"], "off")
        self.assertEqual(self.overrides(), {})
        self.assertEqual(self.saved()["selling"], {"SELL_MODE": "pass"})
        self.assertFalse(strategy.current().buy.sell_surplus)

    def test_a_bad_sell_value_is_a_400_and_writes_nothing(self):
        r = self.post("sell.mode", "everything")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.overrides(), {})
        self.assertNotIn("selling", self.saved())

    def test_an_ordinary_field_still_saves_through_the_same_route(self):
        r = self.post("activities.target_farm", False)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.overrides(), {"activities.target_farm": False})
        self.assertFalse(strategy.policy_switch_state()["target_upgrade"])


class StarsSwitchTest(unittest.TestCase):
    """The Stars switch is saved with the workflow Auto switches, so a restart
    keeps it; the startup setting is only the default."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix="stars-switch-")
        self.addCleanup(self.folder.cleanup)
        self.auto = Path(self.folder.name) / "workflow_auto.json"
        for patcher in (patch.object(workflows, "_auto_file", return_value=self.auto),
                        patch.object(state, "star_catcher_enabled", True),
                        patch.object(stars, "_log")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_default_applies_until_the_switch_is_used(self):
        self.assertTrue(stars.startup_enabled(True))
        self.assertFalse(stars.startup_enabled(False))

    def test_a_toggle_is_saved_and_read_at_the_next_start(self):
        self.assertFalse(stars.toggle())
        self.assertEqual(json.loads(self.auto.read_text())[stars.AUTO_KEY], False)
        self.assertFalse(stars.startup_enabled(True))            # the saved switch wins
        self.assertTrue(stars.toggle())
        self.assertTrue(stars.startup_enabled(False))

    def test_the_saved_switch_does_not_disturb_the_workflow_switches(self):
        workflows._save_auto("lootbug", True)
        stars.toggle()
        self.assertEqual(json.loads(self.auto.read_text()), {"lootbug": True, stars.AUTO_KEY: False})
        self.assertNotIn(stars.AUTO_KEY, workflows.cfg_wf.WORKFLOWS)   # no workflow has this slug

    def test_a_failed_save_still_switches(self):
        with patch.object(workflows, "_save_auto", side_effect=RuntimeError("no file")):
            self.assertFalse(stars.toggle())
        self.assertFalse(state.star_catcher_enabled)

    def test_an_unreadable_file_reads_as_the_default(self):
        self.auto.write_text("{not json")
        self.assertTrue(stars.startup_enabled(True))


if __name__ == "__main__":
    unittest.main()
