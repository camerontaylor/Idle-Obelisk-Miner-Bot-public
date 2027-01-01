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
ROWS = [row for group in strategies.LAYOUT_GROUPS for row in strategies.LAYOUT[group]]      # the Run page
SHOWN = [key for row, settings in ROWS for key in (row, *settings)]


class LayoutTest(unittest.TestCase):
    def test_every_editable_field_has_exactly_one_home(self):
        """A row of the layout, a control that stands for it, or another card."""
        rows = SHOWN
        shown = set(rows)
        self.assertEqual(len(rows), len(shown))              # each once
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
            "activities.star_park": ("Follow stars",
                                     "Move to the best star floor while at least one rule below applies."),
            "activities.star_park.super_star": ("Super star buff", "While the 3x Super Star buff runs."),
            "activities.star_park.spawn_rate": ("Star spawn rate buff",
                                                "While the 2x star spawn rate buff (the telescope) runs."),
            "activities.star_follow": ("Always", "Also without a buff."),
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

    def test_the_settings_of_an_activity_are_under_its_row(self):
        layout = dict(ROWS)
        # Owner 2027-01-01: the activities are what the miner can be taken for,
        # one at a time; what the bot does beside them is a group of its own.
        self.assertEqual({group: [row for row, _settings in strategies.LAYOUT[group]]
                          for group in strategies.LAYOUT_GROUPS}, {
            "activities": ["activities.star_park", "activities.target_farm", "activities.delve",
                           "activities.hold"],
            "routines": ["buy.contracts_on", "prestige.on", "buy.upgrades", "sell.mode"],
            "settings": ["chain.mode", "drones.pause_below_floor"]})
        self.assertEqual(layout["activities.star_park"][:3], (
            "activities.star_park.super_star", "activities.star_park.spawn_rate", "activities.star_follow"))
        self.assertEqual(strategies.DEFAULT_ORDER,
                         tuple(row for row, _settings in strategies.LAYOUT["activities"]))
        self.assertEqual(layout["buy.contracts_on"], ("buy.contracts",))
        # Prestige: the switch, then the limits of S2.
        self.assertEqual(layout[strategies.CONTROL_PRESTIGE][:4], (
            "prestige.at_level", "prestige.latest_level", "prestige.after_minutes", "prestige.at_floor"))
        # Every place of a quick setting but the general one has its row.
        self.assertEqual(set(strategies.LAYOUT_PLACES.values()) | {"run"}, set(registry.QUICK_PLACES))
        self.assertLessEqual(set(strategies.LAYOUT_PLACES), set(layout))
        # Drone swapping is on the Bombs page only.
        self.assertNotIn("drones.switching", set(SHOWN))

    def test_every_choice_has_a_name(self):
        for key, names in strategies.CHOICE_NAMES.items():
            choices = {strategies.CONTROL_SELL: strategies.SELL_MODES,
                       strategies.CONTROL_CHAIN: strategies.CHAIN_MODES}.get(key) or strategies.FIELD_BY_KEY[key].choices
            self.assertEqual(set(names), set(choices), key)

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
        self.assertEqual([(entry["key"], tuple(entry["settings"])) for entry in data["layout"]], ROWS)
        self.assertEqual([entry["group"] for entry in data["layout"]],
                         [group for group in strategies.LAYOUT_GROUPS for _row in strategies.LAYOUT[group]])
        keys = {f["key"] for f in data["fields"]} | set(data["controls"])
        for entry in data["layout"]:
            for key in (entry["key"], *entry["settings"]):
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


class FloorModeDissolvedTest(unittest.TestCase):
    """Store version 9 (docs/SIMPLIFY_PLAN.md S3b): a saved `floor_mode` is
    read as the parameters it stood for, written once, and never read again.
    The same floor owner before and after is tests/test_floor_mode_parity.py."""

    # The shape of the live store on 2026-12-31 (version 6, two saved modes).
    LIVE = {"active": "deep", "version": 6, "overrides": {
        "deep": {"floor_mode": "delve_stars", "activities.star_follow": False},
        "prestige": {"floor_mode": "pets", "buy.buy_all_passes": 0,
                     "activities.vein_spend": False, "activities.target_farm": False,
                     "activities.star_park": False, "activities.hold": False},
        "pets": {"activities.target_farm": False, "activities.vein_spend": False}}}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="floor-mode-dissolved-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config" / "user_settings.json"
        self.warnings = []
        for p in (patch.object(strategy, "BASE_DIR", self.root),
                  patch.object(strategy, "_fallback_section", None),
                  patch.object(strategy, "_warn", self.warnings.append),
                  patch.object(strategy, "_log_change", lambda record: None),
                  patch.object(workflows, "apply_policy_switch", lambda *a, **k: None),
                  patch.object(workflows, "saved_auto_raw", lambda: {}),
                  patch.object(workflows, "_auto_file",
                               return_value=self.root / "temp" / "workflow_auto.json")):
            p.start()
            self.addCleanup(p.stop)
        strategy._invalidate_store()
        self.addCleanup(strategy._invalidate_store)

    def write(self, section, **settings):
        self.path.write_text(json.dumps({"strategy": section, **settings}), encoding="utf-8")
        strategy._invalidate_store()

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_the_live_shaped_store_is_written_without_modes(self):
        self.write(self.LIVE)
        before = strategy._record(strategies.normalize_section(self.LIVE)[0])
        strategy.ensure_store()
        section = self.saved()["strategy"]
        self.assertEqual(section["version"], strategies.STORE_VERSION)
        self.assertEqual(section["overrides"], {
            # delve_stars: a buff follows the deepest star, which is the preset's own.
            "deep": {"activities.star_follow": False},
            # pets: climb first, Buy All every pass; its star following and hold
            # came from the mode, the park and hold switches were saved off.
            # Following without the park is the one star switch with Always only.
            "prestige": {"buy.buy_all_passes": 0, "activities.target_farm": False,
                         "activities.star_park.super_star": False,
                         "activities.star_park.spawn_rate": False, "activities.hold": False,
                         "activities.star_follow": True,
                         "activities.star_follow.after_climb": True, "buy.every_pass": True},
            "pets": {"activities.target_farm": False}})
        record = strategy.current()
        self.assertEqual(record, before)
        self.assertEqual(record.activities, frozenset({"target_farm", "star_park", "delve"}))
        self.assertEqual((record.star_park_follow, record.star_after_climb), (True, False))
        self.assertEqual(record.prestige.rule, "never")
        self.assertTrue(any("floor modes written out as switches" in w for w in self.warnings),
                        self.warnings)
        # A second start changes nothing.
        text = self.path.read_text(encoding="utf-8")
        strategy._invalidate_store()
        strategy.ensure_store()
        self.assertEqual(self.path.read_text(encoding="utf-8"), text)

    def test_the_old_hold_floor_setting_becomes_every_presets_hold_floor(self):
        self.write(self.LIVE, mine_holds={"DEEP_HOLD_FLOOR": 65, "MINE_HOLDS": "on"})
        strategy.ensure_store()
        saved = self.saved()
        for name in strategies.PRESET_NAMES:
            self.assertEqual(saved["strategy"]["overrides"][name]["activities.hold.floor"], 65, name)
        self.assertEqual(strategy.current().hold_floor, 65)
        from features import floors
        self.assertEqual(floors.deep_hold_floor(), 65)
        # The settings migration then drops the retired key; the rest stays.
        self.assertEqual(saved["mine_holds"], {"MINE_HOLDS": "on"})
        self.assertTrue(any("hold floor 65 from DEEP_HOLD_FLOOR" in w for w in self.warnings))

    def test_a_hold_floor_of_0_seeds_nothing_and_a_stored_one_wins(self):
        self.write(self.LIVE, mine_holds={"DEEP_HOLD_FLOOR": 0})
        strategy.ensure_store()
        self.assertNotIn("activities.hold.floor",
                         json.dumps(self.saved()["strategy"]["overrides"]))
        overrides = {"deep": {"activities.hold.floor": 30}}
        self.assertEqual(strategy._seed_hold_floor(overrides, {"mine_holds": {"DEEP_HOLD_FLOOR": 65}}), 65)
        self.assertEqual(overrides["deep"]["activities.hold.floor"], 30)
        self.assertEqual(overrides["pets"]["activities.hold.floor"], 65)
        for bad in ("65", True, -1, 5000, None):
            self.assertEqual(strategy._legacy_hold_floor({"mine_holds": {"DEEP_HOLD_FLOOR": bad}}), 0)

    def test_an_old_store_is_translated_on_the_read_and_a_write_is_not_translated_twice(self):
        """Stars mode saved on the Prestige preset: star following explicitly
        on. Read again through the preset's old mode (contracts) it would be
        vetoed, so a write must carry the version that says "translated"."""
        self.write({"active": "prestige", "version": 8,
                    "overrides": {"prestige": {"floor_mode": "stars"}}})
        record = strategy.current()                    # no ensure_store: read only
        self.assertIn("star_follow", record.activities)
        self.assertTrue(record.star_park_follow)
        self.assertEqual(self.saved()["strategy"]["version"], 8)       # a read writes nothing
        strategy.set_field("buy.buy_all_passes", 3, preset="prestige")
        section = self.saved()["strategy"]
        self.assertEqual(section["version"], strategies.STORE_VERSION)
        self.assertNotIn("floor_mode", section["overrides"]["prestige"])
        self.assertEqual(section["overrides"]["prestige"]["activities.star_follow"], True)
        strategy._invalidate_store()
        self.assertEqual(strategy.current().activities, record.activities)
        self.assertTrue(strategy.current().star_park_follow)

    def test_a_version_9_store_ignores_a_stray_floor_mode_and_the_api_refuses_one(self):
        clean, _warnings = strategies.normalize_section(
            {"active": "prestige", "version": 9,
             "overrides": {"prestige": {"floor_mode": "stars", "buy.buy_all_passes": 3}}})
        self.assertEqual(clean["overrides"], {"prestige": {"buy.buy_all_passes": 3}})
        self.assertNotIn("star_follow", strategy._record(clean).activities)
        self.assertNotIn("floor_mode", strategies.FIELD_BY_KEY)
        with self.assertRaises(ValueError):
            strategies.check_field("floor_mode", "stars")

    def test_the_new_parameters_are_ordinary_fields_with_a_place(self):
        layout = dict(ROWS)
        self.assertIn("activities.star_follow.after_climb", layout["activities.star_park"])
        self.assertIn("activities.hold.floor", layout["activities.hold"])
        self.assertIn("buy.every_pass", layout["buy.upgrades"])
        self.assertIn("stars.lowest_stone", layout["activities.star_park"])
        self.assertEqual(strategies.FIELD_BY_KEY["activities.star_follow.after_climb"].label,
                         "Climb first, then stars")
        self.write({"active": "deep", "version": 9, "overrides": {}})
        payload = strategy.set_field("activities.hold.floor", 65, preset="deep")
        self.assertEqual(strategy.current().hold_floor, 65)
        self.assertNotIn("floor_mode", payload)
        self.assertNotIn("buy_all_unlimited", payload)
        strategy.set_field("buy.every_pass", True, preset="deep")
        self.assertTrue(strategy.current().buy.buy_all_unlimited)
        self.assertTrue(strategy.current().buy.craft_buy_before_prestige)

    def test_nothing_at_runtime_reads_a_floor_mode(self):
        import re
        pattern = re.compile(r"\.floor_mode\b|active_priority\(|floor_priority\(|FLOOR_PRIORITY_MODES"
                             r"|getattr\([^,]+,\s*[\"']DEEP_HOLD_FLOOR")
        offenders = []
        for folder in ("features", "web", "core"):
            for path in sorted((ROOT / folder).rglob("*.py")):
                for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                    if pattern.search(line.split("#", 1)[0]):
                        offenders.append(f"{path.relative_to(ROOT)}:{number}")
        self.assertEqual(offenders, [])
        self.assertIsNone(registry.by_key("DEEP_HOLD_FLOOR"))


class ExpGainRushSwitchTest(unittest.TestCase):
    """S3c: the Exp Gain rush has no switch. An Exp Gain target above 0 (the
    setting EXP_GAIN_TARGET) is the switch; before, it needed its own switch
    as well, and the target was 0 on the live bot."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config/user_settings.json"
        self.path.write_text(json.dumps({"strategy": {
            "active": "deep", "version": strategies.STORE_VERSION, "overrides": {}}}),
            encoding="utf-8")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        self.client = app.test_client()
        self.mirrored, self.persisted = [], []
        for target, name, value in ((api, "BASE_DIR", self.root), (strategy, "BASE_DIR", self.root),
                                    (s, "TEMP_DIR", self.root / "temp"), (s, "EXP_GAIN_TARGET", 0),
                                    (state, "workflows", {})):
            patcher = patch.object(target, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        for patcher in (patch.object(api, "_push_log", lambda message: None),
                        patch.object(core_log, "bot_log", lambda message, *a, **k: None),
                        patch.object(workflows, "apply_policy_switch",
                                     lambda slug, enabled, log=True, persist=True:
                                     (self.mirrored.append((slug, bool(enabled))),
                                      self.persisted.append(persist)))):
            patcher.start()
            self.addCleanup(patcher.stop)
        strategy._invalidate_store()
        self.addCleanup(strategy._invalidate_store)

    def test_the_workflow_is_on_exactly_while_a_target_is_set(self):
        self.assertFalse(strategy.policy_switch_state()["exp_gain_rush"])
        for preset in strategies.PRESET_NAMES:           # whatever the preset
            with patch.object(s, "EXP_GAIN_TARGET", 24):
                record = strategy._record({"active": preset, "overrides": {}})
                self.assertTrue(strategy.policy_switch_state(record)["exp_gain_rush"], preset)
            self.assertFalse(strategy.policy_switch_state(
                strategy._record({"active": preset, "overrides": {}}))["exp_gain_rush"], preset)
        with patch.object(s, "EXP_GAIN_TARGET", "abc"):   # unreadable means off
            self.assertFalse(strategy.policy_switch_state()["exp_gain_rush"])

    def test_setting_the_target_mirrors_the_workflow_at_once(self):
        r = self.client.post("/api/config/settings/patch", json={"prestige": {"EXP_GAIN_TARGET": 24}})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertIn(("exp_gain_rush", True), self.mirrored)
        self.mirrored.clear()
        self.client.post("/api/config/settings/patch", json={"prestige": {"EXP_GAIN_TARGET": 0}})
        self.assertIn(("exp_gain_rush", False), self.mirrored)
        self.assertTrue(all(self.persisted), self.persisted)       # a readable store: saved too

    def test_on_the_fallback_store_the_mirror_does_not_rewrite_the_saved_switches(self):
        """Review of PR #319: with the store unavailable the bot runs on the
        conservative fallback record. A target change still updates the
        runtime entries, but must not persist that record's switches over the
        owner's saved ones (the same rule as at startup)."""
        with patch.object(strategy, "store_unavailable", return_value=True):
            r = self.client.post("/api/config/settings/patch",
                                 json={"prestige": {"EXP_GAIN_TARGET": 24}})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertIn(("exp_gain_rush", True), self.mirrored)
        self.assertTrue(self.persisted)
        self.assertFalse(any(self.persisted), self.persisted)

    def test_there_is_no_field_and_no_toggle(self):
        self.assertNotIn("buy.exp_gain_rush", strategies.FIELD_BY_KEY)
        self.assertNotIn("buy.exp_gain_rush", set(SHOWN))
        self.assertNotIn("exp_gain_rush", strategy.POLICY_FIELDS)
        self.assertFalse(hasattr(strategy.current().buy, "exp_gain_rush"))
        r = self.client.post("/api/strategy/field",
                             json={"key": "buy.exp_gain_rush", "value": True, "preset": "deep"})
        self.assertEqual(r.status_code, 400)
        with self.assertRaises(RuntimeError):
            strategy.toggle_policy_switch("exp_gain_rush")
        # The dashboard command reports the state that still stands.
        self.assertFalse(workflows.toggle_wf("exp_gain_rush"))
        with patch.object(s, "EXP_GAIN_TARGET", 24):
            self.assertTrue(workflows.toggle_wf("exp_gain_rush"))

    def test_a_saved_switch_loads_quietly_and_is_written_no_more(self):
        clean, warnings = strategies.normalize_section({
            "active": "deep", "version": strategies.STORE_VERSION,
            "overrides": {"deep": {"buy.exp_gain_rush": True, "buy.buy_all_passes": 3}}})
        self.assertEqual(clean["overrides"], {"deep": {"buy.buy_all_passes": 3}})
        self.assertEqual(warnings, [])
        for preset in strategies.PRESET_NAMES:
            self.assertNotIn("buy.exp_gain_rush", strategies.preset(preset))

    def test_the_rush_itself_still_needs_the_floor_and_a_level_below_the_target(self):
        """The workflow's own condition is unchanged: the switch only decides
        whether it is scheduled."""
        from config import config_workflows as cw
        from features import econ
        steps = cw.WORKFLOWS["exp_gain_rush"]["steps"]
        self.assertEqual(steps[0]["branches"][0]["condition"], {"kind": "exp_gain_rush"})
        with patch.object(econ, "exp_gain_pending", return_value=True), \
                patch.object(econ, "deepest_floor", return_value=econ.EXP_GAIN_FIRST_FLOOR - 1):
            self.assertFalse(econ.exp_gain_rush())
        with patch.object(econ, "exp_gain_pending", return_value=True), \
                patch.object(econ, "deepest_floor", return_value=econ.EXP_GAIN_FIRST_FLOOR):
            self.assertTrue(econ.exp_gain_rush())
