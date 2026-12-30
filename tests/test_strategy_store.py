"""The strategy store, its migration and the policy switches
(docs/archive/ARCHITECTURE_IMPLEMENTATION_PLAN.md section 5, tasks 2 to 5).

The store is the `strategy` section of config/user_settings.json; every test
here works in a temporary root (strategy.BASE_DIR), so no developer's file is
read or written. The policy-switch mirror is recorded instead of touching
temp/workflow_auto.json.
"""
import dataclasses
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import config.settings as s
from config import strategies
from config.user_overrides import save_strategy_section
from features import prestige_gate, workflows
from features.policy import strategy

DATA = Path(__file__).resolve().parent / "data" / "strategy" / "live_2026-12-11.json"
LIVE_2026_12_12 = Path(__file__).resolve().parent / "data" / "strategy" / "live_2026-12-12.json"


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="strategy-store-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config" / "user_settings.json"
        self.warnings = []
        self.mirrors = []
        self.persisted = []
        for p in (mock.patch.object(strategy, "BASE_DIR", self.root),
                  mock.patch.object(strategy, "_fallback_section", None),
                  mock.patch.object(strategy, "_warn", self.warnings.append),
                  mock.patch.object(strategy, "_log_change", lambda record: None),
                  mock.patch.object(workflows, "apply_policy_switch", self._mirror),
                  mock.patch.object(workflows, "_auto_file",
                                    return_value=self.root / "temp" / "workflow_auto.json")):
            p.start()
            self.addCleanup(p.stop)
        strategy._invalidate_store()
        self.addCleanup(strategy._invalidate_store)

    def _mirror(self, slug, enabled, log=True, persist=True):
        self.mirrors.append((slug, bool(enabled)))
        self.persisted.append(persist)

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def write(self, doc):
        self.path.write_text(json.dumps(doc), encoding="utf-8")

    def field(self, payload, key):
        return next(f for f in payload["fields"] if f["key"] == key)


class StoreActionsTest(StoreTestCase):
    def test_a_replaced_or_rewritten_file_is_read_again(self):
        """Same size, inode and mtime, different content: the cache must not
        answer for the old file (review follow-up 5, CR F3)."""
        save_strategy_section(self.root, {"active": "deep", "overrides": {}})
        stat = self.path.stat()
        self.assertEqual(strategy.current().name, "deep")
        text = self.path.read_text(encoding="utf-8")
        self.path.write_text(text.replace('"deep"', '"pets"'), encoding="utf-8")
        os.utime(self.path, ns=(stat.st_atime_ns, stat.st_mtime_ns))   # same mtime
        changed = self.path.stat()
        self.assertEqual(changed.st_size, stat.st_size)      # same size
        self.assertEqual(changed.st_ino, stat.st_ino)        # the same file, edited in place
        self.assertEqual(changed.st_mtime_ns, stat.st_mtime_ns)
        if changed.st_ctime_ns == stat.st_ctime_ns:
            # A filesystem with a coarse ctime tick cannot tell a rewrite
            # inside that tick from the old file; the cache key is only the
            # fallback for an external edit (the dashboard's own writes
            # invalidate the cache).
            self.skipTest("this filesystem does not record the rewrite in the ctime")
        self.assertEqual(strategy.current().name, "pets")

    def test_a_missing_store_keeps_the_old_answers_and_writes_nothing(self):
        self.assertEqual(strategy.current(), strategy.legacy_snapshot())
        self.assertFalse(self.path.exists())
        self.assertEqual(strategy.payload()["active"], "deep")
        self.assertFalse(strategy.payload()["changed"])

    def test_field_round_trip_keeps_every_other_key(self):
        self.write({"floors": {"FLOOR_PRIORITY": "veinmorph", "STAR_MAX_FLOOR": 48}})
        payload = strategy.set_field("prestige.at_level", 171)
        self.assertEqual(payload["active"], "deep")
        field = self.field(payload, "prestige.at_level")
        self.assertEqual((field["value"], field["preset_value"], field["changed"]), (171, 0, True))
        saved = self.saved()
        self.assertEqual(saved["floors"], {"FLOOR_PRIORITY": "veinmorph", "STAR_MAX_FLOOR": 48})
        self.assertEqual(saved["strategy"], {"active": "deep",
                                             "overrides": {"deep": {"prestige.at_level": 171}}})
        self.assertEqual(strategy.current().prestige.at_level, 171)
        # Every save mirrors the five policy switches, so a rollback sees them.
        self.assertEqual(dict(self.mirrors), strategy.policy_switch_state(strategy.current()))
        self.assertEqual(len(self.mirrors), 5)
        # An override equal to the preset's own value is not kept as a change.
        strategy.set_field("prestige.at_level", 0)
        self.assertNotIn("deep", self.saved()["strategy"]["overrides"])
        self.assertFalse(strategy.payload()["changed"])

    def test_overrides_survive_a_preset_switch_and_can_be_reset(self):
        strategy.set_field("prestige.at_level", 171)
        leveling = strategy.set_active("leveling")
        self.assertEqual(leveling["active"], "leveling")
        self.assertFalse(self.field(leveling, "prestige.at_level")["changed"])
        self.assertEqual(self.saved()["strategy"]["overrides"]["deep"], {"prestige.at_level": 171})
        deep = strategy.set_active("deep")
        self.assertEqual(self.field(deep, "prestige.at_level")["value"], 171)
        reset = strategy.reset_field("prestige.at_level")
        self.assertFalse(self.field(reset, "prestige.at_level")["changed"])
        self.assertNotIn("deep", self.saved()["strategy"]["overrides"])

    def test_reset_all_only_touches_the_active_preset(self):
        save_strategy_section(self.root, {"active": "deep", "overrides": {
            "deep": {"prestige.at_level": 171}, "leveling": {"buy.sell_surplus": True}}})
        payload = strategy.reset_all()
        self.assertFalse(payload["changed"])
        self.assertEqual(self.saved()["strategy"]["overrides"],
                         {"leveling": {"buy.sell_surplus": True}})

    def test_invalid_changes_are_rejected_and_nothing_is_written(self):
        self.write({"floors": {"STAR_MAX_FLOOR": 48}})
        before = self.path.read_text(encoding="utf-8")
        for key, value in (("nope", 1), ("prestige.rule", "level"), ("prestige.at_level", -1),
                           ("prestige.at_level", "x"), ("floor_mode", "battle"),
                           ("activities.delve", "on"),
                           # JSON Infinity/NaN parse to floats: a ValueError, not
                           # an OverflowError out of int() (follow-up 3, CR F6).
                           ("prestige.at_level", float("inf")),
                           ("prestige.at_level", float("-inf")),
                           ("prestige.at_level", float("nan"))):
            with self.subTest(key=key, value=value):
                with self.assertRaises(ValueError):
                    strategy.set_field(key, value)
        with self.assertRaises(ValueError):
            strategy.set_active("challenge")
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_one_prestige_level_per_preset(self):
        """Plan S2: `prestige.mode_level` merged into `prestige.at_level`. The
        prestige preset answers like the phase 1 adapter, and the level the
        `prestige_level` watcher asks an earlier check for is derived from the
        one level: the "at the latest" level when the Exp buffer is on, else
        the level itself."""
        save_strategy_section(self.root, {"active": "prestige", "overrides": {}})
        with mock.patch.object(s, "FLOOR_PRIORITY", "veinmorph", create=True), \
                mock.patch.object(s, "PRESTIGE_TARGET_LEVEL", 160, create=True), \
                mock.patch.object(s, "PRESTIGE_MAX_LEVEL", 185, create=True):
            record = strategy.current()
            legacy = strategy.legacy_snapshot({"auto_prestige": {"enabled": True}})
        self.assertEqual((record.prestige.rule, record.prestige.at_level), ("level", 160))
        # Same answer as phase 1; only the source names the store now.
        self.assertEqual((record.prestige.rule, record.prestige.at_level,
                          record.prestige.latest_level),
                         (legacy.prestige.rule, legacy.prestige.at_level,
                          legacy.prestige.latest_level))
        self.assertEqual(record.prestige.source, "strategy prestige")
        self.assertEqual(prestige_gate.early_check_level(record.prestige), 185)
        save_strategy_section(self.root, {"active": "pets", "overrides": {}})
        pets = strategy.current()
        self.assertEqual((pets.prestige.at_level, pets.prestige.latest_level), (160, 0))
        self.assertEqual(prestige_gate.early_check_level(pets.prestige), 160)
        # No level rule, no earlier check: the XP rule and never have none.
        self.assertEqual(prestige_gate.early_check_level(strategy.Prestige(rule="xp")), 0)
        self.assertEqual(prestige_gate.early_check_level(
            strategy.Prestige(rule="never", at_level=160)), 0)

    def test_a_hand_edited_store_is_normalized_and_stays_never(self):
        self.write({"strategy": {"active": "nope", "overrides": {
            "deep": {"prestige.at_level": "x", "buy.contracts": "nope"},
            "challenge": {"prestige.at_level": 5}}}})
        record = strategy.current()
        self.assertEqual((record.name, record.prestige.rule), ("deep", "never"))
        self.assertTrue(any("strategy.active" in w for w in self.warnings), self.warnings)
        self.assertTrue(any("challenge" in w for w in self.warnings), self.warnings)
        # A file cannot arm: a non-never rule is dropped with a warning and
        # the preset's own never rule stays (review follow-up 2, Muse M1).
        self.write({"strategy": {"active": "deep", "overrides": {
            "deep": {"prestige.rule": "level", "prestige.at_level": 0}}}})
        self.assertEqual(strategy.current().prestige.rule, "never")
        self.assertTrue(any("Auto-Prestige" in w for w in self.warnings), self.warnings)
        # A contradictory pair (marker and an explicit disarm) reads as never.
        self.write({"strategy": {"active": "deep", "overrides": {
            "deep": {"prestige.rule": "never", "prestige.armed_by_owner": True}}}})
        self.assertEqual(strategy.current().prestige.rule, "never")

    def test_store_values_drive_the_record(self):
        save_strategy_section(self.root, {"active": "deep", "overrides": {}})
        record = strategy.current()
        # "veinmorph" as the parameters it stood for (deep's preset).
        self.assertEqual((record.name, record.star_after_climb, record.star_park_follow,
                          record.lowest_stone), ("deep", False, True, False))
        self.assertEqual(record.activities,
                         frozenset({"target_farm", "delve", "star_park", "star_follow"}))
        self.assertEqual(record.buy.contracts, "deep")
        self.assertEqual(record.prestige.rule, "never")

    def test_a_farm_store_loads_as_deep_and_never_prestiges(self):
        """PR 1 of docs/COMBO_ROWS_PLAN.md removed the `farm` preset: a store
        whose active preset is farm becomes deep, never prestiging, even if
        the old store armed a prestige rule."""
        self.write({"strategy": {"active": "farm", "overrides": {
            "farm": {"prestige.rule": "level", "prestige.armed_by_owner": True,
                     "activities.rainbow": True, "drones.chain_clear": "on"}}}})
        record = strategy.current()
        self.assertEqual(record.name, "deep")
        self.assertEqual(record.prestige.rule, "never")
        self.assertNotIn("rainbow", record.activities)
        self.assertTrue(any("farm" in w and "deep" in w for w in self.warnings), self.warnings)

    def test_a_retired_preset_does_not_inherit_deep_arming(self):
        """The same store with an armed prestige rule on `deep` (the fallback
        preset) must still read prestige never: an unknown active cannot arm
        prestige through deep's own overrides, before or after the rewrite."""
        self.write({"strategy": {"active": "farm", "overrides": {
            "farm": {"prestige.rule": "never"},
            "deep": {"prestige.rule": "level", "prestige.armed_by_owner": True,
                     "prestige.at_level": 5, "activities.target_farm": False}}}})
        record = strategy.current()
        self.assertEqual(record.name, "deep")
        self.assertEqual(record.prestige.rule, "never")
        self.assertNotIn("target_farm", record.activities)   # the rest of the override survives
        # ensure_store rewrites the file from the normalized section
        strategy.ensure_store(self.root)
        saved = self.saved()["strategy"]
        self.assertEqual(saved["active"], "deep")
        deep = saved["overrides"].get("deep", {})
        self.assertEqual(deep.get("prestige.rule"), "never")
        self.assertNotIn("prestige.armed_by_owner", deep)
        self.assertIs(deep.get("activities.target_farm"), False)
        self.assertNotIn("farm", saved["overrides"])
        strategy._invalidate_store()
        again = strategy.current()
        self.assertEqual(again.name, "deep")
        self.assertEqual(again.prestige.rule, "never")

    def test_a_version_8_floor_mode_is_translated_on_the_read(self):
        """Replaces the `setting` sentinel test: the sentinel and the old
        settings key went with the dissolved modes (S3b/S4). A version 8 store
        with a saved floor_mode is translated on the read by
        dissolve_floor_mode; `setting` reads as contracts (the default) and
        the settings attribute is not consulted."""
        self.write({"strategy": {"active": "prestige", "version": 8, "overrides": {
            "prestige": {"floor_mode": "setting"}}}})
        self.assertEqual(strategies.legacy_floor_mode("setting"), "contracts")
        with mock.patch.object(s, "FLOOR_PRIORITY", "veinmorph", create=True):
            record = strategy.current()
        self.assertEqual((record.star_after_climb, record.star_park_follow,
                          record.lowest_stone), (False, False, False))
        self.assertIn("star_park", record.activities)
        self.assertNotIn("star_follow", record.activities)
        self.assertNotIn("hold", record.activities)

    def test_a_preset_keeps_its_activity_fields_in_a_version_8_store(self):
        """Replaces the setting-sentinel test: prestige's own switches still
        arrive through the version 8 translation (LEGACY_PRESET_ACTIVITIES)."""
        save_strategy_section(self.root, {"active": "prestige", "version": 8, "overrides": {}})
        record = strategy.current()
        self.assertTrue({"star_park", "hold"} <= record.activities)
        self.assertNotIn("star_follow", record.activities)

    def test_the_translated_mode_switches_run_through_the_owner_edit(self):
        """Replaces the mode-fallback test: there is no mode fallback any
        more, every switch is stored or the preset's own. A version 8 deep
        store with the old contracts mode reads star_follow off (the mode's
        veto, written out on the read); switching it back on stores nothing,
        because it equals the preset."""
        self.write({"strategy": {"active": "deep", "version": 8, "overrides": {
            "deep": {"floor_mode": "contracts"}}}})
        self.assertNotIn("star_follow", strategy.current().activities)
        payload = strategy.set_field("activities.star_follow", True)
        self.assertTrue(self.field(payload, "activities.star_follow")["value"])
        self.assertNotIn("activities.star_follow",
                         self.saved()["strategy"]["overrides"].get("deep", {}))
        self.assertIn("star_follow", strategy.current().activities)

    def test_ensure_store_persists_the_floor_mode_as_activity_overrides(self):
        """The version 9 upgrade writes the old mode out as parameters inside
        the commit: the store carries the translated switches at the current
        version and never `floor_mode` (replaces the test that the store kept
        the mode)."""
        self.write({"strategy": {"active": "deep", "version": 8, "overrides": {
            "deep": {"floor_mode": "contracts"}}}})
        strategy.ensure_store(self.root)
        saved = self.saved()["strategy"]
        self.assertEqual(saved["version"], strategies.STORE_VERSION)
        fields = saved["overrides"]["deep"]
        self.assertNotIn("floor_mode", fields)
        self.assertIs(fields["activities.star_follow"], False)

    def test_a_saved_floor_mode_override_supplies_the_activities(self):
        """A version 8 store's saved contracts mode is translated on the read:
        star following and the hold are written off, the park stays."""
        self.write({"strategy": {"active": "prestige", "version": 8, "overrides": {
            "prestige": {"floor_mode": "contracts"}}}})
        record = strategy.current()
        self.assertEqual((record.star_after_climb, record.star_park_follow,
                          record.lowest_stone), (False, False, False))
        self.assertIn("star_park", record.activities)
        self.assertNotIn("star_follow", record.activities)
        self.assertNotIn("hold", record.activities)


class PolicySwitchTest(StoreTestCase):
    def test_a_plain_switch_writes_an_override_and_mirrors_it(self):
        strategy.toggle_policy_switch("target_upgrade")
        self.assertEqual(self.saved()["strategy"]["overrides"]["deep"],
                         {"activities.target_farm": False})
        self.assertIn(("target_upgrade", False), self.mirrors)
        strategy.toggle_policy_switch("target_upgrade")
        self.assertEqual(self.saved()["strategy"]["overrides"], {})
        self.assertIn(("target_upgrade", True), self.mirrors)

    def test_grainbow_fire_is_no_longer_a_policy_switch(self):
        # PR 1 of docs/COMBO_ROWS_PLAN.md: the switch and its activity are gone.
        self.assertNotIn("grainbow_fire", strategy.POLICY_SWITCHES)
        with self.assertRaises(KeyError):
            strategy.toggle_policy_switch("grainbow_fire")

    def test_auto_prestige_on_a_never_preset_follows_decision_c(self):
        strategy.toggle_policy_switch("auto_prestige")
        self.assertEqual(self.saved()["strategy"]["overrides"]["deep"],
                         {strategies.ARMED_KEY: True})
        self.assertEqual(strategy.current().prestige.rule, "xp")
        self.assertIn(("auto_prestige", True), self.mirrors)
        strategy.toggle_policy_switch("auto_prestige")
        self.assertEqual(self.saved()["strategy"]["overrides"], {})
        self.assertEqual(strategy.current().prestige.rule, "never")
        self.assertIn(("auto_prestige", False), self.mirrors)

    def test_auto_prestige_uses_the_preset_level(self):
        strategy.set_active("pets", confirm=True)   # the pets preset prestiges at 160
        strategy.toggle_policy_switch("auto_prestige")   # on -> off
        self.assertEqual(strategy.current().prestige.rule, "never")
        strategy.toggle_policy_switch("auto_prestige")   # off -> on again
        record = strategy.current()
        self.assertEqual((record.prestige.rule, record.prestige.at_level), ("level", 160))

    def test_the_five_switches_follow_the_record(self):
        save_strategy_section(self.root, {"active": "deep", "overrides": {}})
        self.assertEqual(strategy.policy_switch_state(), {
            "auto_prestige": False, "contracts_delve": True,
            "target_upgrade": True, "contracts_buy": True, "exp_gain_rush": False})
        self.assertFalse(strategy.policy_switch_enabled("nope"))
        self.assertFalse(strategy.policy_switch_enabled("grainbow_fire"))

    def test_reset_field_refuses_the_prestige_rule(self):
        with self.assertRaises(ValueError):
            strategy.reset_field("prestige.rule")
        self.assertFalse(self.path.exists())      # nothing was written

    def test_a_stale_preset_edit_is_rejected(self):
        save_strategy_section(self.root, {"active": "pets", "overrides": {}})
        with self.assertRaises(strategy.StalePreset):     # the API answers 409
            strategy.set_field("activities.star_follow", False, preset="deep")
        self.assertEqual(strategy.payload()["active"], "pets")
        # pets' own value for the field the stale edit named.
        self.assertTrue(self.field(strategy.payload(), "activities.star_follow")["value"])

    def test_two_threads_saving_different_fields_both_persist(self):
        """The lock serializes read-modify-write: worker 2 cannot even read the
        section until worker 1's commit is written (review follow-up 5, CR F7).
        Worker 1 is held inside `save`, after its read and before its write."""
        save_strategy_section(self.root, {"active": "deep", "overrides": {}})
        real_load, real_save = (strategy.load_strategy_section,
                                strategy.save_strategy_section)
        reads, errors = [], []
        first_inside, release_first = threading.Event(), threading.Event()

        def load(base):
            reads.append(threading.current_thread().name)
            return real_load(base)

        def save(base, section):
            if threading.current_thread().name == "worker-1" and not first_inside.is_set():
                first_inside.set()
                if not release_first.wait(timeout=10):
                    raise AssertionError("the first commit was never released")
            return real_save(base, section)

        def work(key, value):
            try:
                strategy.set_field(key, value)
            except Exception as exc:      # pragma: no cover - reported below
                errors.append(exc)

        with mock.patch.object(strategy, "load_strategy_section", load), \
                mock.patch.object(strategy, "save_strategy_section", save):
            one = threading.Thread(target=work, name="worker-1",
                                   args=("prestige.at_level", 165))
            one.start()
            self.assertTrue(first_inside.wait(timeout=10), "worker-1 never reached its write")
            two = threading.Thread(target=work, name="worker-2",
                                   args=("buy.buy_all_passes", 3))
            two.start()
            time.sleep(0.2)
            self.assertNotIn("worker-2", reads, "worker-2 read while worker-1 held the lock")
            release_first.set()
            one.join(timeout=10)
            two.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertIn("worker-2", reads)
        self.assertEqual(self.saved()["strategy"]["overrides"]["deep"],
                         {"prestige.at_level": 165, "buy.buy_all_passes": 3})

    def test_toggle_arming_survives_a_reload(self):
        strategy.toggle_policy_switch("auto_prestige")
        saved = self.saved()["strategy"]
        self.assertEqual(saved["overrides"]["deep"], {strategies.ARMED_KEY: True})
        strategy._invalidate_store()
        record = strategy.current()
        self.assertEqual((record.prestige.rule, record.prestige.at_level), ("xp", 0))
        rules = {preset["name"]: preset["rule"] for preset in strategy.payload()["presets"]}
        self.assertEqual((rules["deep"], rules["leveling"]), ("xp", "never"))

    def test_a_delve_stars_floor_mode_override_round_trips(self):
        """Replaces the stored `floor_mode` round trip: the field is gone
        (S3b). A version 8 store with `delve_stars` reads as the parameters
        it stood for (star following and the park follow the buff, no hold)
        and the store upgrade writes them out at the current version."""
        self.write({"strategy": {"active": "prestige", "version": 8, "overrides": {
            "prestige": {"floor_mode": "delve_stars"}}}})
        record = strategy.current()
        self.assertEqual((record.star_after_climb, record.star_park_follow,
                          record.lowest_stone), (False, True, False))
        self.assertTrue({"star_park", "star_follow"} <= record.activities)
        self.assertNotIn("hold", record.activities)
        strategy.ensure_store(self.root)
        saved = self.saved()["strategy"]
        self.assertEqual(saved["version"], strategies.STORE_VERSION)
        self.assertEqual(saved["overrides"]["prestige"], {
            "activities.star_follow": True, "activities.star_park.follow": True,
            "activities.hold": False})
        self.assertEqual(strategy.current(), record)

    def test_the_card_separates_the_stored_limit_from_the_every_pass_flag(self):
        payload = strategy.payload()
        self.assertEqual(self.field(payload, "buy.buy_all_passes")["label"],
                         "Buy All passes (0 = no limit)")
        self.assertFalse(self.field(payload, "buy.every_pass")["value"])
        strategy.set_active("pets", confirm=True)
        self.assertTrue(self.field(strategy.payload(), "buy.every_pass")["value"])


class MigrationTest(StoreTestCase):
    def migrate(self, saved_auto, priority="veinmorph", settings=None):
        """Run the one start-up migration; also the phase 1 answer for the same
        configuration, computed inside the same settings.

        `settings` overrides the legacy values the live fixture carries (the
        defaults below are the live values of 2026-12-11)."""
        values = {"CONTRACT_PLAN": "deep", "BUY_ALL_PASSES": 0,
                  "CRAFT_BUY_UPGRADES": True, "PETS_PRESTIGE_LEVEL": 163,
                  "HAPPYBOT_PRESTIGE_LEVEL": 137,
                  "PRESTIGE_TARGET_LEVEL": 0, "PRESTIGE_MAX_LEVEL": 0}
        values.update(settings or {})
        with mock.patch.object(workflows, "saved_auto_raw", lambda: saved_auto), \
                mock.patch.object(s, "FLOOR_PRIORITY", priority, create=True), \
                mock.patch.multiple(s, create=True, **values):
            expected = strategy.legacy_snapshot(strategy._switch_map(saved_auto))
            # The store names the preset as the prestige source (S3b: the old
            # "PRESTIGE_TARGET_LEVEL" / "floor mode ..." strings are gone).
            expected = dataclasses.replace(
                expected, prestige=dataclasses.replace(
                    expected.prestige, source=f"strategy {expected.name}"))
            section = strategy.ensure_store()
        return section, expected

    def backup(self):
        """The one pre-migration copy of the settings file."""
        backups = list((self.root / "config").glob("user_settings.json.phase6-*.bak"))
        self.assertEqual(len(backups), 1, backups)
        return json.loads(backups[0].read_text(encoding="utf-8"))

    def migrated_floors(self, saved):
        """The legacy floors view of a phase-6 document (moved keys only)."""
        from config.settings_migration import MOVED
        out = {}
        for (old_section, old_key), (new_section, new_key) in MOVED.items():
            values = saved.get(new_section)
            if old_section == "floors" and isinstance(values, dict) and new_key in values:
                out[old_key] = values[new_key]
        return out

    def test_the_live_fixture_migrates_to_deep_never_and_the_old_keys_go_to_the_backup(self):
        data = json.loads(DATA.read_text(encoding="utf-8"))
        self.write({"floors": {"FLOOR_PRIORITY": "veinmorph", "STAR_MAX_FLOOR": 48}})
        section, expected = self.migrate(data["workflows"])
        self.assertEqual(section["active"], "deep")
        self.assertEqual(strategy.current().prestige.rule, "never")
        saved = self.saved()
        # Phase 6: the moved keys live in their tier sections now. S4: once
        # the store is saved the old keys leave the file (the store holds
        # floor_mode; the backup holds the old document).
        self.assertNotIn("floors", saved)
        self.assertEqual(self.backup()["floors"], {"FLOOR_PRIORITY": "veinmorph",
                                                   "STAR_MAX_FLOOR": 48})
        self.assertEqual(self.migrated_floors(saved), {"STAR_MAX_FLOOR": 48})
        self.assertEqual(saved["account"], {"veins_unlocked_to": 48})
        overrides = saved["strategy"]["overrides"]
        self.assertEqual(overrides["deep"], {"activities.delve": False, "buy.contracts_on": False})
        # A legacy target of 0 is a real value and becomes an override on the
        # prestige preset (review follow-up 4, CR F15).
        self.assertEqual(overrides["prestige"],
                         {"prestige.at_level": 0, "prestige.latest_level": 0})
        # One level per preset (plan S2): PETS_PRESTIGE_LEVEL 163 is pets'
        # `prestige.at_level`.
        self.assertEqual(overrides["pets"], {"prestige.at_level": 163})
        self.assertEqual(overrides["happybot"], {"prestige.at_level": 137})
        self.assertTrue(any(m.startswith("[STRATEGY] migration:") for m in self.warnings),
                        self.warnings)
        # The record is exactly the phase 1 answer for the same configuration.
        self.assertEqual(strategy.current(), expected)

    def test_a_delve_stars_setting_migrates_to_deep_and_keeps_that_mode(self):
        """The live 2026-12-12 mode (`delve_stars`) migrates to deep with the
        parameters it stood for (stars follow the deepest star during a buff)
        and answers exactly like the phase 1 record (follow-up 6). An unknown
        mode would silently read as contracts."""
        data = json.loads(DATA.read_text(encoding="utf-8"))
        self.write({"floors": {"FLOOR_PRIORITY": "delve_stars", "STAR_MAX_FLOOR": 48}})
        section, expected = self.migrate(data["workflows"], priority="delve_stars")
        self.assertEqual(section["active"], "deep")
        self.assertEqual((expected.star_after_climb, expected.star_park_follow,
                          expected.lowest_stone), (False, True, False))
        record = strategy.current()
        self.assertEqual((record.star_after_climb, record.star_park_follow,
                          record.lowest_stone), (False, True, False))
        self.assertEqual(record.prestige.rule, "never")
        saved = self.saved()
        self.assertNotIn("floors", saved)
        self.assertEqual(self.backup()["floors"], {"FLOOR_PRIORITY": "delve_stars",
                                                   "STAR_MAX_FLOOR": 48})
        self.assertEqual(self.migrated_floors(saved), {"STAR_MAX_FLOOR": 48})
        self.assertEqual(saved["strategy"]["version"], strategies.STORE_VERSION)
        for fields in saved["strategy"]["overrides"].values():
            self.assertNotIn("floor_mode", fields)
        self.assertEqual(strategy.current(), expected)

    def test_the_live_2026_12_12_settings_survive_the_migration(self):
        """The live settings of 2026-12-12 survive the migration: every setting
        the store does not own stays exactly as written, and the Chain and drone
        rows (`chain.default`, `chain.run_floor`, `drones.pause_below_floor`)
        become overrides, never half-written plain settings.

        `DEEP_RESOURCE_BOMBS`, `EXP_MIN_FLOOR` and `SUIT_SWITCH` are retired
        settings: they stay in the old `floors` section of the file and are not
        carried to a new section, and the named suit of `GRAINBOW_CHAIN_SUIT`
        seeds nothing (the combo rows name the suits). The record still equals
        the phase 1 answer for the same file: active deep, the "stars" mode's
        parameters, prestige never."""
        data = json.loads(LIVE_2026_12_12.read_text(encoding="utf-8"))
        floors = dict(data["floors"])
        self.write({"floors": dict(floors)})
        section, expected = self.migrate(
            data["workflows"], priority=floors["FLOOR_PRIORITY"],
            settings={"PRESTIGE_TARGET_LEVEL": floors["PRESTIGE_TARGET_LEVEL"],
                      "PRESTIGE_MAX_LEVEL": floors["PRESTIGE_MAX_LEVEL"],
                      "PRESTIGE_TRANSMUTER": floors["PRESTIGE_TRANSMUTER"],
                      "SELL_SURPLUS": floors["SELL_SURPLUS"],
                      "EXP_GAIN_TARGET": floors["EXP_GAIN_TARGET"]})
        self.assertEqual(section["active"], "deep")
        self.assertEqual((strategy.current().star_after_climb,
                          strategy.current().star_park_follow,
                          strategy.current().lowest_stone), (False, True, False))
        self.assertEqual(strategy.current().prestige.rule, "never")
        saved = self.saved()
        # Byte-for-byte the same values, in the phase 6 sections. The old
        # floors section left the file with the store saved (S4); the backup
        # keeps it.
        self.assertNotIn("floors", saved)
        self.assertEqual(self.backup()["floors"], floors)
        expected_migrated = {key: value for key, value in floors.items()
                             if key not in {"FLOOR_PRIORITY", "PRESTIGE_TARGET_LEVEL",
                                            "PRESTIGE_MAX_LEVEL", "PRESTIGE_TRANSMUTER",
                                            "SELL_SURPLUS", "CRAFT_BUY_UPGRADES",
                                            "BUY_ALL_PASSES", "CONTRACT_PLAN",
                                            "GRAINBOW_CHAIN_SUIT", "GRAINBOW_CHAIN_SUIT_RESTORE",
                                            "CHAIN_RUN_FLOOR", "DRONE_PAUSE_BELOW_FLOOR",
                                            "PETS_PRESTIGE_LEVEL", "HAPPYBOT_PRESTIGE_LEVEL",
                                            "DEEP_RESOURCE_BOMBS", "EXP_MIN_FLOOR", "SUIT_SWITCH",
                                            # retired in S4 (docs/SIMPLIFY_PLAN.md)
                                            "CONTRACT_FLOOR_FOLLOW",
                                            # retired in S3b: it is `activities.hold.floor`
                                            "DEEP_HOLD_FLOOR",
                                            # carried into STAR_PRIORITY (docs/STAR_PRIORITY.md)
                                            "STAR_PREFER_ZONE", "STAR_SIGN"}}
        self.assertNotIn("contracts", saved)
        self.assertEqual(self.migrated_floors(saved), expected_migrated)
        self.assertEqual(floors["STAR_PREFER_ZONE"], "deepest")
        self.assertEqual(saved["stars"]["STAR_PRIORITY"], ["deepest"])
        # A retired setting is not copied to the section it used to move to.
        self.assertNotIn("bombs", saved)
        self.assertNotIn("tuning", saved)
        self.assertEqual(saved["strategy"]["overrides"]["deep"], {
            "activities.delve": False, "buy.contracts_on": False,
            "buy.prestige_transmuter": True, "chain.default": "paused",
            "chain.run_floor": 55, "drones.pause_below_floor": 62,
            "prestige.at_level": 160, "prestige.latest_level": 185})
        fields = set(strategies.field_names())
        # The store has the Chain and drone rows the live base carried, and no
        # suit row: the combo rows name the suits.
        self.assertTrue({"chain.default", "chain.run_floor",
                         "drones.pause_below_floor"} <= fields)
        self.assertFalse(set(strategies.RETIRED_FIELD_KEYS) & fields)
        # The retired settings are not strategy fields either, and the store
        # has no bomb fields.
        self.assertFalse({"DEEP_RESOURCE_BOMBS", "SUIT_SWITCH", "EXP_MIN_FLOOR"} & fields)
        self.assertFalse({key for key in fields if key.startswith("bombs.")})
        # The record is exactly the phase 1 answer for the same configuration.
        self.assertEqual(strategy.current(), expected)

    def test_a_migrated_auto_prestige_becomes_the_armed_marker(self):
        data = json.loads(DATA.read_text(encoding="utf-8"))
        workflows = dict(data["workflows"], auto_prestige=True)
        section, expected = self.migrate(workflows)
        self.assertEqual(expected.prestige.rule, "xp")
        self.assertEqual(strategy.current().prestige.rule, "xp")  # same answer, marker or not
        overrides = self.saved()["strategy"]["overrides"][section["active"]]
        self.assertTrue(overrides[strategies.ARMED_KEY])
        self.assertNotIn("prestige.rule", overrides)

    def test_a_zero_floor_mode_level_takes_the_generic_target(self):
        """PETS_PRESTIGE_LEVEL 0 with a target of 160 gives at_level 160: the
        level rule fires from the target. Since plan S2 that one level is also
        what the watcher asks an earlier check for."""
        with mock.patch.object(workflows, "saved_auto_raw", lambda: {"auto_prestige": True}), \
                mock.patch.object(s, "FLOOR_PRIORITY", "pets", create=True), \
                mock.patch.object(s, "PETS_PRESTIGE_LEVEL", 0, create=True), \
                mock.patch.object(s, "HAPPYBOT_PRESTIGE_LEVEL", 0, create=True), \
                mock.patch.object(s, "PRESTIGE_TARGET_LEVEL", 160, create=True), \
                mock.patch.object(s, "PRESTIGE_MAX_LEVEL", 0, create=True), \
                mock.patch.object(s, "CONTRACT_PLAN", "deep", create=True), \
                mock.patch.object(s, "BUY_ALL_PASSES", 0, create=True), \
                mock.patch.object(s, "CRAFT_BUY_UPGRADES", True, create=True):
            strategy.ensure_store()
            record = strategy.current()
        self.assertEqual((record.name, record.prestige.rule), ("pets", "level"))
        self.assertEqual(record.prestige.at_level, 160)
        self.assertEqual(prestige_gate.early_check_level(record.prestige), 160)
        self.assertNotIn("prestige.mode_level", self.saved()["strategy"]["overrides"].get("pets", {}))

    def test_a_negative_legacy_level_is_dropped_and_the_rest_migrates(self):
        """A negative old level is dropped with a warning, never clamped, and
        the rest of the migration still arrives (review follow-up 5, CR F13)."""
        with mock.patch.object(workflows, "saved_auto_raw", lambda: {"auto_prestige": False}), \
                mock.patch.object(s, "FLOOR_PRIORITY", "veinmorph", create=True), \
                mock.patch.object(s, "CONTRACT_PLAN", "deep", create=True), \
                mock.patch.object(s, "BUY_ALL_PASSES", 0, create=True), \
                mock.patch.object(s, "CRAFT_BUY_UPGRADES", True, create=True), \
                mock.patch.object(s, "PETS_PRESTIGE_LEVEL", 0, create=True), \
                mock.patch.object(s, "HAPPYBOT_PRESTIGE_LEVEL", 0, create=True), \
                mock.patch.object(s, "PRESTIGE_TARGET_LEVEL", -1, create=True), \
                mock.patch.object(s, "PRESTIGE_MAX_LEVEL", -5, create=True):
            strategy.ensure_store()
        self.assertTrue(self.path.exists())
        saved = self.saved()["strategy"]
        self.assertEqual((saved["active"], strategy.current().prestige.rule), ("deep", "never"))
        for name, fields in saved["overrides"].items():
            for key, value in fields.items():
                if key.startswith("prestige.") and key.endswith("_level"):
                    self.assertGreaterEqual(value, 0, (name, key, value))
        self.assertTrue(any("PRESTIGE_TARGET_LEVEL -1" in w for w in self.warnings),
                        self.warnings)
        self.assertTrue(any("PRESTIGE_MAX_LEVEL -5" in w for w in self.warnings), self.warnings)

    def test_a_section_written_during_start_is_kept(self):
        """The migration does not overwrite a section another writer created
        between its read and its commit (review follow-up 5, CR F16)."""
        self.write({"strategy": {"active": "leveling", "overrides": {}}})
        real = strategy.load_strategy_section
        calls = []

        def racing(base):
            calls.append(base)
            # The first look (ensure_store before the commit) misses the
            # section; every later read, under _commit's lock, sees it.
            return None if len(calls) == 1 else real(base)

        with mock.patch.object(strategy, "load_strategy_section", racing), \
                mock.patch.object(workflows, "saved_auto_raw", lambda: {"auto_prestige": True}):
            strategy.ensure_store()
        self.assertGreaterEqual(len(calls), 3)
        self.assertEqual(self.saved()["strategy"]["active"], "leveling")
        self.assertEqual(strategy.payload()["active"], "leveling")
        self.assertEqual(strategy.current().prestige.rule, "never")   # not the armed candidate
        self.assertTrue(any("appeared during start" in w for w in self.warnings), self.warnings)

    def test_an_empty_or_missing_file_migrates_to_a_never_preset(self):
        for label, writer in (("missing", lambda: None), ("empty", lambda: self.write({}))):
            with self.subTest(file=label):
                self.path.unlink(missing_ok=True)
                writer()
                self.migrate({"auto_prestige": False})
                self.assertEqual(strategy.current().prestige.rule, "never")
                self.assertIn("strategy", self.saved())
                self.assertTrue(self.path.exists())

    def test_a_corrupt_file_is_left_alone_and_the_start_cannot_prestige(self):
        self.path.write_text("{not json", encoding="utf-8")
        auto = self.root / "temp" / "workflow_auto.json"
        with mock.patch.object(workflows, "saved_auto_raw", lambda: {"auto_prestige": False}), \
                mock.patch.object(workflows, "_auto_file", return_value=auto):
            strategy.ensure_store()
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{not json")
        self.assertEqual(strategy.current().prestige.rule, "never")
        self.assertTrue(any("cannot read" in w for w in self.warnings), self.warnings)
        self.assertFalse(auto.exists())

    def test_a_repaired_settings_file_seeds_worker_auto_choices(self):
        self.path.write_text("{not json", encoding="utf-8")
        auto = self.root / "temp" / "workflow_auto.json"
        auto.parent.mkdir()
        with mock.patch.object(workflows, "saved_auto_raw", lambda: {}), \
                mock.patch.object(workflows, "_auto_file", return_value=auto):
            strategy.ensure_store()
            self.assertFalse(auto.exists())
            self.path.write_text(json.dumps({"startup_defaults": {"lootbug_enabled": True}}))
            strategy._invalidate_store()
            strategy._set_fallback(None)
            strategy.ensure_store()
        self.assertTrue(json.loads(auto.read_text())["lootbug"])

    def test_auto_write_failure_delays_migration_until_the_next_start(self):
        from config import settings_migration
        self.write({"startup_defaults": {"lootbug_enabled": True},
                    "floors": {"STAR_MAX_FLOOR": 48}})
        auto = self.root / "temp" / "workflow_auto.json"
        with mock.patch.object(workflows, "_write_auto_data",
                               side_effect=OSError("disk full")), \
                mock.patch.object(settings_migration, "migrate_file",
                                  wraps=settings_migration.migrate_file) as migrate:
            strategy.ensure_store()
            migrate.assert_not_called()
        self.assertTrue(self.saved()["startup_defaults"]["lootbug_enabled"])
        self.assertFalse(auto.exists())
        self.assertEqual(list((self.root / "config").glob("user_settings.json.phase6-*.bak")), [])
        self.assertTrue(any("postponed" in w for w in self.warnings), self.warnings)
        strategy._invalidate_store()
        strategy._set_fallback(None)
        strategy.ensure_store()
        self.assertTrue(json.loads(auto.read_text(encoding="utf-8"))["lootbug"])
        self.assertTrue(list((self.root / "config").glob("user_settings.json.phase6-*.bak")))

    def test_an_existing_store_is_not_migrated_again(self):
        save_strategy_section(self.root, {"active": "leveling",
                                          "version": strategies.STORE_VERSION,
                                          "overrides": {}})
        with mock.patch.object(workflows, "saved_auto_raw", lambda: {"auto_prestige": True}):
            strategy.ensure_store()
        self.assertEqual(strategy.current().name, "leveling")
        self.assertFalse(any("migration" in w for w in self.warnings), self.warnings)

    def test_the_old_chain_and_suit_keys_become_overrides(self):
        """An explicit CHAIN_RUN_FLOOR / DRONE_PAUSE_BELOW_FLOOR is the owner's
        choice and is carried as a row, with the old paused default. A named
        GRAINBOW_CHAIN_SUIT seeds nothing. The backup keeps the old keys."""
        legacy = {"FLOOR_PRIORITY": "veinmorph", "CHAIN_RUN_FLOOR": 55,
                  "GRAINBOW_CHAIN_SUIT": "frogger",
                  "GRAINBOW_CHAIN_SUIT_RESTORE": "off",
                  "DRONE_PAUSE_BELOW_FLOOR": 62}
        self.write({"floors": legacy})
        section, expected = self.migrate({"auto_prestige": False, "exp_gain_rush": False})
        self.assertEqual(section["active"], "deep")
        self.assertEqual(section["version"], strategies.STORE_VERSION)
        overrides = self.saved()["strategy"]["overrides"]["deep"]
        self.assertEqual(overrides["chain.run_floor"], 55)
        self.assertEqual(overrides["chain.default"], "paused")
        # A named suit only said "manage the suits" (the combo rows say
        # which), so it seeds nothing; the restore key seeds nothing either.
        self.assertFalse(set(strategies.RETIRED_FIELD_KEYS) & set(overrides))
        self.assertNotIn("drones.switching", overrides)
        self.assertEqual(overrides["drones.pause_below_floor"], 62)
        # The old keys were read once into the store; with the store saved
        # they leave the file (S4) and stay in the backup.
        self.assertNotIn("floors", self.saved())
        self.assertEqual(self.backup()["floors"], legacy)
        self.assertEqual(strategy.current(), expected)

    def test_an_explicit_zero_keeps_the_old_destruct_floor_rule(self):
        self.write({"floors": {"FLOOR_PRIORITY": "veinmorph", "CHAIN_RUN_FLOOR": 0}})
        self.migrate({"auto_prestige": False, "exp_gain_rush": False})
        overrides = self.saved()["strategy"]["overrides"]["deep"]
        # no saved BOMB_DESTRUCT_FLOOR: the setting's last default
        self.assertEqual((overrides["chain.run_floor"], overrides["chain.default"]), (90, "paused"))

    def test_an_explicit_zero_takes_the_saved_destruct_floor(self):
        self.write({"floors": {"FLOOR_PRIORITY": "veinmorph", "CHAIN_RUN_FLOOR": 0},
                    "bombs": {"BOMB_DESTRUCT_FLOOR": 60}})
        self.migrate({"auto_prestige": False, "exp_gain_rush": False})
        overrides = self.saved()["strategy"]["overrides"]["deep"]
        self.assertEqual((overrides["chain.run_floor"], overrides["chain.default"]), (60, "paused"))

    def test_an_existing_store_gets_the_4c_rows_once(self):
        self.write({"floors": {"CHAIN_RUN_FLOOR": 55, "GRAINBOW_CHAIN_SUIT": "midas",
                               "DRONE_PAUSE_BELOW_FLOOR": 62}})
        save_strategy_section(self.root, {"active": "deep", "overrides": {"deep": {"chain.run_floor": 60}}})
        strategy.ensure_store()
        saved = self.saved()["strategy"]
        self.assertEqual(saved["version"], strategies.STORE_VERSION)
        overrides = saved["overrides"]["deep"]
        self.assertEqual(overrides["chain.run_floor"], 60)
        self.assertEqual(overrides["drones.pause_below_floor"], 62)

    def test_a_version_2_store_only_gains_the_pause_below_row(self):
        """PR #6 first shipped store version 2; an owner who already has one
        gets the new row seeded once, without its own edits being overwritten."""
        self.write({"floors": {"DRONE_PAUSE_BELOW_FLOOR": 62, "CHAIN_RUN_FLOOR": 50,
                               "GRAINBOW_CHAIN_SUIT": "midas"}})
        save_strategy_section(self.root, {"active": "deep", "version": 2,
                                          "overrides": {"deep": {"chain.default": "paused"}}})
        strategy.ensure_store()
        saved = self.saved()["strategy"]
        self.assertEqual(saved["version"], strategies.STORE_VERSION)
        overrides = saved["overrides"]["deep"]
        self.assertEqual(overrides["chain.default"], "paused")
        self.assertEqual(overrides["drones.pause_below_floor"], 62)
        # Version 2 already had the Chain and suit rows: seeding their old
        # settings again would overwrite the owner's own edits (F1).
        self.assertNotIn("chain.run_floor", overrides)
        self.assertNotIn("drones.switching", overrides)
        self.assertFalse(set(strategies.RETIRED_FIELD_KEYS) & set(overrides))

    def test_a_version_7_store_loses_mode_level_and_keeps_every_level(self):
        """Plan S2, store version 8: `prestige.mode_level` merges into
        `prestige.at_level`. The check always prestiged at `at_level`, so the
        saved level stays exactly as it was (the live store of 2026-12-30 had
        pets at_level 180 beside mode_level 163), the arming is untouched and
        the two new limits are off."""
        self.write({"strategy": {"active": "pets", "version": 7, "overrides": {
            "pets": {"prestige.mode_level": 163, "prestige.at_level": 180},
            "happybot": {"prestige.mode_level": 137, "prestige.at_level": 137},
            "prestige": {"prestige.at_level": 192, "prestige.mode_level": 192},
            "deep": {"prestige.mode_level": "abc", "prestige.at_level": 160}}}})
        strategy.ensure_store()
        saved = self.saved()["strategy"]
        self.assertEqual(saved["version"], strategies.STORE_VERSION)
        self.assertEqual(saved["overrides"], {
            "pets": {"prestige.at_level": 180}, "happybot": {"prestige.at_level": 137},
            "prestige": {"prestige.at_level": 192}, "deep": {"prestige.at_level": 160}})
        record = strategy.current()
        self.assertEqual((record.name, record.prestige.rule, record.prestige.at_level),
                         ("pets", "level", 180))
        self.assertEqual((record.prestige.after_minutes, record.prestige.at_floor), (0, 0))
        self.assertEqual(prestige_gate.early_check_level(record.prestige), 180)
        # Like the other retired keys it leaves quietly, at any value.
        self.assertFalse(any("prestige.mode_level" in w for w in self.warnings), self.warnings)
        # A retired key, even an unreadable one, neither arms nor disarms.
        self.assertEqual(strategy._record({**saved, "active": "deep"}).prestige.rule, "never")
        # Idempotent: a second start writes nothing.
        before = self.path.read_text(encoding="utf-8")
        strategy.ensure_store()
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        # The API no longer takes the retired field.
        with self.assertRaises(ValueError):
            strategy.set_field("prestige.mode_level", 150)

    def test_the_limits_are_stored_per_preset_and_do_not_arm(self):
        """The two limits are ordinary fields: saved as overrides, off by
        default, and setting one never changes the prestige rule."""
        save_strategy_section(self.root, {"active": "deep", "overrides": {}})
        strategy.ensure_store()
        self.assertEqual(strategy.current().prestige.rule, "never")
        strategy.set_field("prestige.after_minutes", 240)
        strategy.set_field("prestige.at_floor", 96)
        record = strategy.current()
        self.assertEqual((record.prestige.rule, record.prestige.after_minutes,
                          record.prestige.at_floor), ("never", 240, 96))
        self.assertEqual(self.saved()["strategy"]["overrides"]["deep"],
                         {"prestige.after_minutes": 240, "prestige.at_floor": 96})
        for key, bad in (("prestige.after_minutes", -1), ("prestige.at_floor", 1000),
                         ("prestige.after_minutes", 1.5), ("prestige.at_floor", "90"),
                         ("prestige.after_minutes", True)):
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                strategy.set_field(key, bad)
        strategy.reset_field("prestige.after_minutes")
        self.assertEqual(strategy.current().prestige.after_minutes, 0)

    def test_old_suit_off_turns_suit_switching_off(self):
        """GRAINBOW_CHAIN_SUIT off meant no suit management: the migrated store
        has suit switching off (which differs from the preset, so it seeds)."""
        self.write({"floors": {"GRAINBOW_CHAIN_SUIT": "off"}})
        self.migrate({"auto_prestige": False, "exp_gain_rush": False})
        overrides = self.saved()["strategy"]["overrides"]["deep"]
        self.assertIs(overrides["drones.switching"], False)
        self.assertFalse(set(strategies.RETIRED_FIELD_KEYS) & set(overrides))
        self.assertIs(strategy.current().drones.switching, False)

    def test_a_version_3_store_loses_its_suit_rows(self):
        """A version 3 store carries the old suit rows (drones.suit,
        plenty_suit, chain_restore). They are dropped in one commit; on a store
        without combo rows a suit of "off" is kept as suit switching off, and
        named suits leave nothing behind."""
        self.write({"floors": {},
                    "strategy": {"active": "deep", "version": 3, "overrides": {
                        "deep": {"drones.suit": "off", "drones.plenty_suit": "frogger",
                                 "drones.chain_restore": "off"},
                        "leveling": {"drones.suit": "veinseeker", "drones.plenty_suit": "midas",
                                     "drones.chain_restore": "on"}}}})
        strategy.ensure_store()
        saved = self.saved()["strategy"]
        self.assertEqual(saved["version"], strategies.STORE_VERSION)
        self.assertEqual(saved["overrides"], {"deep": {"drones.switching": False}})
        self.assertIs(strategy.current().drones.switching, False)
        # The one value that is carried over is named once; the dropped keys
        # are not.
        self.assertTrue(any("the suit protocol was off -> drones.switching false" in w
                            for w in self.warnings), self.warnings)
        self.assertFalse(any("unknown" in w or "dropped" in w for w in self.warnings),
                         self.warnings)

    def test_a_version_3_store_seeds_nothing_from_the_old_settings(self):
        """CodeRabbit F1 on PR #13: a version-3 store already has every 4c row,
        so a v3 -> v4 upgrade must not re-seed drones.pause_below_floor from the
        old key. An owner who removed that override on purpose keeps the
        preset's value."""
        self.write({"floors": {"DRONE_PAUSE_BELOW_FLOOR": 62, "CHAIN_RUN_FLOOR": 50}})
        save_strategy_section(self.root, {"active": "deep", "version": 3,
                                          "overrides": {"deep": {"chain.run_floor": 60}}})
        strategy.ensure_store()
        saved = self.saved()["strategy"]
        self.assertEqual(saved["version"], strategies.STORE_VERSION)
        self.assertEqual(saved["overrides"]["deep"], {"chain.run_floor": 60})
        self.assertFalse(any("pause_below_floor" in w for w in self.warnings), self.warnings)

    def test_an_out_of_range_seed_is_ignored_not_fatal(self):
        """Review follow-up 1, F1: a seed outside the row's range would make the
        commit reject the whole section, so it is dropped with a note."""
        self.write({"floors": {"CHAIN_RUN_FLOOR": 5000, "DRONE_PAUSE_BELOW_FLOOR": 5000}})
        section, _ = self.migrate({"auto_prestige": False, "exp_gain_rush": False})
        self.assertEqual(section["version"], strategies.STORE_VERSION)
        overrides = self.saved()["strategy"]["overrides"]["deep"]
        self.assertNotIn("chain.run_floor", overrides)
        self.assertNotIn("drones.pause_below_floor", overrides)
        self.assertTrue(any("outside the row's range" in w for w in self.warnings), self.warnings)


class DropRetiredFieldsTest(unittest.TestCase):
    """`strategies.drop_retired_fields`: the override keys of removed fields
    (`strategies.RETIRED_FIELD_KEYS`) leave a preset's overrides."""

    def test_the_retired_keys_are_dropped_without_a_warning(self):
        fields = {"drones.protocol": "el_bear_plus", "drones.suit": "midas",
                  "drones.plenty_suit": "frogger", "drones.chain_restore": "on",
                  "activities.vein_spend": False,
                  "prestige.at_level": 160, "chain.default": "paused"}
        before = dict(fields)
        for rows_set_up in (True, False):
            warnings = []
            out = strategies.drop_retired_fields(fields, "deep", warnings, rows_set_up=rows_set_up)
            self.assertEqual(out, {"prestige.at_level": 160, "chain.default": "paused"})
            self.assertEqual(warnings, [])
        # A new dict: the caller's overrides are not edited.
        self.assertEqual(fields, before)

    def test_fields_without_a_retired_key_come_back_unchanged(self):
        fields = {"prestige.at_level": 192, "drones.switching": True,
                  "activities.star_follow": True}
        warnings = []
        self.assertEqual(strategies.drop_retired_fields(fields, "prestige", warnings,
                                                        rows_set_up=False), fields)
        self.assertEqual(warnings, [])

    def test_off_without_rows_becomes_suit_switching_off(self):
        for key in ("drones.protocol", "drones.suit"):
            for value in ("off", " OFF "):
                warnings = []
                out = strategies.drop_retired_fields({key: value, "prestige.at_level": 180},
                                                     "pets", warnings, rows_set_up=False)
                self.assertEqual(out, {"prestige.at_level": 180, "drones.switching": False},
                                 (key, value))
                self.assertEqual(len(warnings), 1, warnings)
                self.assertIn("strategy.overrides.pets", warnings[0])
                self.assertIn("drones.switching false", warnings[0])

    def test_off_with_rows_set_up_adds_nothing(self):
        warnings = []
        out = strategies.drop_retired_fields({"drones.protocol": "off", "prestige.at_level": 180},
                                             "pets", warnings, rows_set_up=True)
        self.assertEqual(out, {"prestige.at_level": 180})
        self.assertEqual(warnings, [])
        # Rows set up is the default answer.
        self.assertEqual(strategies.drop_retired_fields({"drones.protocol": "off"}, "pets"), {})

    def test_off_never_replaces_a_stored_switching_value(self):
        warnings = []
        out = strategies.drop_retired_fields({"drones.protocol": "off", "drones.switching": True},
                                             "deep", warnings, rows_set_up=False)
        self.assertEqual(out, {"drones.switching": True})
        self.assertEqual(warnings, [])

    def test_only_off_is_carried_over(self):
        # The other retired keys never said "no suit changes", whatever they hold.
        for fields in ({"drones.protocol": "stars_gold"}, {"drones.plenty_suit": "off"},
                       {"drones.chain_restore": "off"}, {"activities.vein_spend": False}):
            self.assertEqual(strategies.drop_retired_fields(fields, "deep", [], rows_set_up=False),
                             {}, fields)

    def test_no_retired_key_is_a_field(self):
        self.assertFalse(set(strategies.RETIRED_FIELD_KEYS) & set(strategies.field_names()))


class RetiredFieldsStoreTest(StoreTestCase):
    """A stored section from before version 7 still carries the suit protocol
    and the `vein_spend` activity as overrides. It loads without them and the
    next `ensure_store` writes the file back without them; nothing else in the
    store may change, the prestige fields least of all."""

    RETIRED = set(strategies.RETIRED_FIELD_KEYS)
    DEEP_ROW = {"auto": "mega", "pulse": "transmuter",
                "drones": ["elixir", "bombbear", "frogger"], "steps": []}

    def section(self):
        """The shape of the owner's store at version 6."""
        return {
            "active": "deep", "version": 6,
            "overrides": {
                "pets": {"activities.target_farm": False, "activities.vein_spend": False,
                         "buy.sell_surplus": True, "drones.protocol": "off",
                         "prestige.at_level": 180, "prestige.mode_level": 163},
                "deep": {"activities.star_follow": False, "chain.default": "paused",
                         "chain.run_floor": 55, "drones.pause_below_floor": 62,
                         "drones.protocol": "el_bear_plus", "floor_mode": "delve_stars",
                         "prestige.at_level": 160, "prestige.latest_level": 185},
                "prestige": {"activities.vein_spend": False, "drones.switching": False,
                             "floor_mode": "pets", "prestige.at_level": 192,
                             "prestige.mode_level": 192}},
            "rows": {"deep": {"other": dict(self.DEEP_ROW)}},
            "combo_defaults": {"clicks": 4, "clicks_from": 90, "vein_swap": "plenty"},
        }

    def translated(self):
        """The fixture's overrides after store version 9: the saved floor
        modes written out as parameters (dissolve_floor_mode) with the
        retired keys gone. `pets` has no saved mode (its own was no
        change); `deep`'s delve_stars keeps its explicit star_follow off and
        adds nothing else; `prestige`'s pets mode turns star following and
        Buy All every pass on and the hold off."""
        return {
            "pets": {"activities.target_farm": False, "buy.sell_surplus": True,
                     "prestige.at_level": 180},
            "deep": {"activities.star_follow": False, "chain.default": "paused",
                     "chain.run_floor": 55, "drones.pause_below_floor": 62,
                     "prestige.at_level": 160, "prestige.latest_level": 185},
            "prestige": {"activities.star_follow": True,
                         "activities.star_follow.after_climb": True,
                         "buy.every_pass": True, "drones.switching": False,
                         "prestige.at_level": 192},
        }

    def prestige_of(self, section, preset):
        fields = strategies.resolve(preset, section["overrides"].get(preset))
        return {key: value for key, value in fields.items() if key.startswith("prestige.")}

    def test_a_version_6_store_loads_without_the_retired_overrides(self):
        before = self.section()
        self.write({"strategy": before})
        record = strategy.current()
        # Nothing is said about the retired keys: no "unknown field" warning,
        # no carry-over note.
        self.assertEqual(self.warnings, [])
        loaded = strategy._read_store()
        self.assertEqual(loaded["overrides"], self.translated())
        self.assertEqual(loaded["rows"], before["rows"])
        self.assertEqual(loaded["combo_defaults"], before["combo_defaults"])
        # The read alone writes nothing.
        self.assertEqual(self.saved()["strategy"], before)
        # The active preset still never prestiges, at the owner's levels.
        self.assertEqual((record.name, record.star_after_climb,
                          record.star_park_follow, record.lowest_stone),
                         ("deep", False, True, False))
        self.assertEqual((record.prestige.rule, record.prestige.at_level,
                          record.prestige.latest_level), ("never", 160, 185))
        self.assertNotIn("star_follow", record.activities)
        self.assertNotIn("vein_spend", record.activities)
        self.assertEqual((record.chain.default, record.chain.run_floor), ("paused", 55))
        self.assertEqual((record.drones.switching, record.drones.pause_below_floor), (True, 62))

    def test_ensure_store_rewrites_it_at_the_current_version_and_changes_nothing_else(self):
        before = self.section()
        self.write({"strategy": before, "bombs": {"BOMB_EXCESS_START": 100}})
        strategy.ensure_store(self.root)
        saved = self.saved()
        after = saved["strategy"]
        self.assertEqual(after["version"], strategies.STORE_VERSION)
        self.assertEqual(after["active"], "deep")
        # Every override except the retired ones, with the modes written out.
        self.assertEqual(after["overrides"], self.translated())
        for fields in after["overrides"].values():
            self.assertFalse(self.RETIRED & set(fields), fields)
        # The rows are set up, so the retired protocol "off" of `pets` adds no
        # suit-switching override.
        self.assertNotIn("drones.switching", after["overrides"]["pets"])
        self.assertIs(after["overrides"]["prestige"]["drones.switching"], False)
        self.assertEqual(after["rows"], before["rows"])
        self.assertEqual(after["combo_defaults"], before["combo_defaults"])
        self.assertEqual(set(after), {"active", "version", "overrides", "rows", "combo_defaults"})
        # The rest of the settings file is not touched.
        self.assertEqual(saved["bombs"], {"BOMB_EXCESS_START": 100})
        self.assertFalse(any(key in w for w in self.warnings for key in self.RETIRED),
                         self.warnings)
        # No preset's prestige rule or level moved.
        for preset in strategies.PRESET_NAMES:
            self.assertEqual(self.prestige_of(after, preset),
                             self.prestige_of({"overrides": self.translated()},
                                              preset), preset)
        self.assertEqual(self.prestige_of(after, "deep")["prestige.rule"], "never")
        self.assertEqual(self.prestige_of(after, "deep")["prestige.at_level"], 160)
        self.assertEqual(self.prestige_of(after, "deep")["prestige.latest_level"], 185)
        self.assertEqual(self.prestige_of(after, "pets")["prestige.rule"], "level")
        self.assertEqual(self.prestige_of(after, "pets")["prestige.at_level"], 180)
        # Store version 8: the second level (163) is gone, the level stays.
        self.assertNotIn("prestige.mode_level", self.prestige_of(after, "pets"))
        self.assertEqual(self.prestige_of(after, "prestige")["prestige.rule"], "level")
        self.assertEqual(self.prestige_of(after, "prestige")["prestige.at_level"], 192)
        self.assertNotIn("prestige.mode_level", self.prestige_of(after, "prestige"))
        record = strategy.current()
        self.assertEqual((record.name, record.prestige.rule), ("deep", "never"))
        self.assertEqual(strategy.effective_rows("deep")["other"]["auto"], "mega")

    def test_the_rewrite_happens_once(self):
        self.write({"strategy": self.section()})
        strategy.ensure_store(self.root)
        first = self.path.read_bytes()
        self.warnings.clear()
        strategy.ensure_store(self.root)
        self.assertEqual(self.path.read_bytes(), first)
        self.assertEqual(self.saved()["strategy"]["version"], strategies.STORE_VERSION)

    def test_without_rows_a_protocol_of_off_is_kept_as_suit_switching_off(self):
        section = self.section()
        del section["rows"]
        self.write({"strategy": section})
        strategy.ensure_store(self.root)
        after = self.saved()["strategy"]
        self.assertEqual(after["version"], strategies.STORE_VERSION)
        expected = self.translated()
        expected["pets"]["drones.switching"] = False
        self.assertEqual(after["overrides"], expected)
        # The other presets had no "off": nothing is added to them.
        self.assertNotIn("drones.switching", after["overrides"]["deep"])
        for preset in ("deep", "pets", "prestige"):
            self.assertEqual(self.prestige_of(after, preset),
                             self.prestige_of({"overrides": self.translated()},
                                              preset), preset)


class PresetShapeTest(unittest.TestCase):
    """Every preset is complete and prestiges only by its own rule (safety
    case 12 lives in test_prestige_safety; this pins the store shape)."""

    def test_every_preset_resolves_every_field(self):
        keys = {field.key for field in strategies.FIELDS}
        for name in strategies.PRESET_NAMES:
            with self.subTest(preset=name):
                flat = strategies.resolve(name)
                self.assertEqual(set(flat), keys)
                for field in strategies.FIELDS:
                    strategies.check_field(field.key, flat[field.key])
                self.assertTrue(strategies.preset_meta(name)["label"])

    def test_the_platinize_preset_is_on_the_card_and_never_prestiges(self):
        payload = strategy.payload({"active": "deep", "overrides": {}})
        presets = {p["name"]: p for p in payload["presets"]}
        self.assertIn("platinize", presets)
        self.assertEqual(presets["platinize"]["rule"], "never")
        self.assertFalse(presets["platinize"]["prestiges"])
        record = strategy._record({"active": "platinize", "overrides": {}})
        self.assertEqual(record.prestige.rule, "never")
        self.assertTrue(record.lowest_stone)
        self.assertTrue(record.star_park_follow)

    def test_a_preset_extends_its_parent_and_can_be_overridden(self):
        self.assertEqual(strategies.preset("happybot")["prestige.rule"], "level")
        self.assertEqual(strategies.preset("happybot")["buy.buy_all_passes"], 0)
        self.assertEqual(strategies.resolve("deep", {"prestige.at_level": 150})["prestige.at_level"], 150)


class FailClosedTest(StoreTestCase):
    """A store the bot cannot trust reads as prestige never and is not written
    over (plan section 2.2 item 4; review follow-up 4, CR F6/F7/F8/F9)."""

    def store(self, body):
        self.write({"strategy": body})
        strategy._invalidate_store()

    def test_a_malformed_overrides_map_reads_as_never(self):
        for body in ({"active": "pets", "overrides": []},
                     {"active": "pets", "overrides": "junk"},
                     {"active": "pets", "overrides": {"pets": 5}},
                     {"active": "prestige", "overrides": {"prestige": ["level", 160]}}):
            with self.subTest(body=body):
                self.warnings.clear()
                self.store(body)
                record = strategy.current()
                # The active name stays what the file said when it is a real
                # preset; the rule is never even for pets, whose own rule
                # prestiges at level 160.
                self.assertEqual((record.name, record.prestige.rule),
                                 (body["active"], "never"))
                self.assertTrue(self.warnings, "a malformed store must warn")

    def test_an_unknown_preset_falls_back_to_deep_without_the_arming_marker(self):
        """The fallback drops deep's own arming: the preset it lands on is not
        allowed to keep what the unknown name asked for (CR F7)."""
        self.store({"active": "nope", "overrides": {
            "deep": {strategies.ARMED_KEY: True}, "leveling": {"buy.sell_surplus": True}}})
        record = strategy.current()
        self.assertEqual((record.name, record.prestige.rule), ("deep", "never"))
        # Normalizing drops deep's marker and keeps the other presets' data.
        section = strategy._read_store()
        self.assertEqual(section["overrides"]["deep"], {"prestige.rule": "never"})
        self.assertEqual(section["overrides"]["leveling"], {"buy.sell_surplus": True})

    def test_an_invalid_threshold_disables_that_preset(self):
        """A present but unreadable threshold reads as never, not as the
        preset's own level (review follow-up 5, CR F2)."""
        self.store({"active": "pets", "overrides": {
            "pets": {"prestige.at_level": "x"}, "happybot": {"prestige.after_minutes": -3},
            "prestige": {"prestige.at_floor": "deep"}}})
        record = strategy.current()
        self.assertEqual((record.name, record.prestige.rule), ("pets", "never"))
        section = strategy._read_store()
        self.assertEqual(section["overrides"]["pets"], {"prestige.rule": "never"})
        self.assertEqual(section["overrides"]["happybot"], {"prestige.rule": "never"})
        self.assertEqual(section["overrides"]["prestige"], {"prestige.rule": "never"})
        self.assertTrue(any("prestige.at_level" in w for w in self.warnings), self.warnings)
        # An absent threshold still inherits the preset's own level.
        self.store({"active": "pets", "overrides": {}})
        record = strategy.current()
        self.assertEqual((record.prestige.rule, record.prestige.at_level), ("level", 160))

    def test_a_fallback_does_not_suppress_another_root_migration(self):
        """Another root's startup fallback is not this root's answer
        (review follow-up 5, CR F5)."""
        self.path.write_text("{not json", encoding="utf-8")
        strategy.ensure_store()
        self.assertTrue(strategy.store_unavailable())
        other = self.root / "second"
        (other / "config").mkdir(parents=True)
        with mock.patch.object(workflows, "saved_auto_raw", lambda: {"auto_prestige": False}):
            strategy.ensure_store(other)
        written = other / "config" / "user_settings.json"
        self.assertTrue(written.exists())
        self.assertIn("strategy", json.loads(written.read_text(encoding="utf-8")))
        # The corrupt file in the first root is still untouched.
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{not json")

    def test_an_explicit_deep_preset_keeps_its_overrides(self):
        self.store({"active": "deep", "overrides": {"deep": {strategies.ARMED_KEY: True}}})
        self.assertEqual(strategy.current().prestige.rule, "xp")

    def test_the_fallback_record_is_the_conservative_one(self):
        record = strategy._record(strategy._fallback_store_section())
        self.assertEqual((record.prestige.rule, record.star_after_climb,
                          record.star_park_follow, record.lowest_stone),
                         ("never", False, False, False))
        self.assertEqual((record.activities, record.buy.contracts, record.buy.upgrades),
                         (frozenset(), "off", True))
        # Same record as the conservative default except the prestige source,
        # which _record derives and the store does not hold (CR F8).
        self.assertEqual(
            dataclasses.replace(record, prestige=dataclasses.replace(record.prestige, source="never")),
            strategy.Strategy())

    def test_a_broken_store_runs_the_fallback_and_leaves_the_switch_file_alone(self):
        self.path.write_text("{not json", encoding="utf-8")
        with mock.patch.object(workflows, "saved_auto_raw", lambda: {"auto_prestige": True}):
            strategy.ensure_store()
        self.assertTrue(strategy.store_unavailable())
        self.assertFalse(strategy.store_available())
        self.assertEqual(strategy.current().prestige.rule, "never")
        payload = strategy.payload()
        self.assertTrue(payload["store_unavailable"])
        self.assertEqual(payload["prestige"]["rule"], "never")
        self.assertFalse(self.field(payload, "activities.delve")["value"])
        self.assertFalse(self.field(payload, "buy.every_pass")["value"])
        # The runtime entries follow the fallback in memory, but the saved
        # switches stand (CR F9): every mirror call asked not to persist.
        self.assertTrue(self.persisted, "the switches are mirrored")
        self.assertFalse(any(self.persisted), self.persisted)
        self.assertFalse(strategy.policy_switch_state()["auto_prestige"])


class ConfirmBindingTest(StoreTestCase):
    """A confirmed change is bound to the candidate the owner was shown (CR
    F4, plan section 5)."""

    SHOWN = {"preset": "pets", "rule": "level", "at_level": 160}

    def test_a_confirmation_matching_the_shown_candidate_writes(self):
        save_strategy_section(self.root, {"active": "deep", "overrides": {}})
        result = strategy.set_active("pets", confirm=True, expect=dict(self.SHOWN))
        self.assertEqual(result["active"], "pets")
        self.assertEqual(self.saved()["strategy"]["active"], "pets")

    def test_a_confirmation_for_another_candidate_asks_again(self):
        save_strategy_section(self.root, {"active": "deep", "overrides": {}})
        result = strategy.set_active("pets", confirm=True, expect=dict(self.SHOWN, at_level=165))
        self.assertTrue(result.get("needs_confirm"))
        self.assertEqual(result["at_level"], 160)      # the server's own answer
        self.assertEqual(self.saved()["strategy"]["active"], "deep")
        self.assertEqual(self.saved()["strategy"]["overrides"], {})
        self.assertTrue(any("asking again" in w for w in self.warnings), self.warnings)

    def test_a_reset_that_arms_takes_the_same_binding(self):
        # A stored "never" on a prestiging preset disarms it; dropping the
        # override arms it again, so reset_all needs the confirmation.
        save_strategy_section(self.root, {"active": "pets", "overrides": {
            "pets": {"prestige.rule": "never", "buy.buy_all_passes": 3}}})
        self.assertEqual(strategy.current().prestige.rule, "never")
        shown = {"preset": "pets", "rule": "level", "at_level": 160}
        result = strategy.reset_all(confirm=True, expect=dict(shown, at_level=165))
        self.assertTrue(result.get("needs_confirm"))
        self.assertEqual(self.saved()["strategy"]["overrides"]["pets"]["prestige.rule"], "never")
        self.assertEqual(strategy.reset_all(confirm=True, expect=shown)["active"], "pets")
        self.assertEqual(strategy.current().prestige.rule, "level")

    def test_an_armed_edit_still_matches_what_the_owner_saw(self):
        """A stale `expect` asks again even when the change is armed-to-armed;
        the unbound form (the switch, scripts) still writes (CR F8)."""
        save_strategy_section(self.root, {"active": "pets", "overrides": {
            "pets": {"prestige.at_level": 170}}})
        shown = {"preset": "pets", "rule": "level", "at_level": 160}
        result = strategy.set_field("prestige.at_level", 175, confirm=True,
                                    expect=dict(shown))
        self.assertTrue(result.get("needs_confirm"), result)
        self.assertEqual(result["at_level"], 175)          # the server's own answer
        self.assertEqual(self.saved()["strategy"]["overrides"]["pets"]["prestige.at_level"], 170)
        payload = strategy.set_field("prestige.at_level", 175, confirm=True)
        self.assertEqual(self.field(payload, "prestige.at_level")["value"], 175)

    def test_the_auto_switches_refuse_to_write_over_the_fallback(self):
        """While the store is unavailable a toggle must not write the deep
        defaults over the fallback the card shows (CR F12)."""
        self.path.write_text("{not json", encoding="utf-8")
        strategy._invalidate_store()
        with mock.patch.object(strategy, "store_initialized", lambda: True):
            self.assertTrue(strategy.store_unavailable())
            for slug in strategy.POLICY_SWITCHES:
                with self.subTest(slug=slug):
                    with self.assertRaises(RuntimeError):
                        strategy.toggle_policy_switch(slug)
            logged = []
            with mock.patch.object(workflows, "_log", logged.append):
                self.assertFalse(workflows.toggle_wf("contracts_delve"))
            self.assertTrue(any("Auto switch failed" in m for m in logged), logged)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{not json")

    def test_a_field_save_threads_the_binding_without_arming(self):
        save_strategy_section(self.root, {"active": "deep", "overrides": {}})
        result = strategy.set_field("buy.buy_all_passes", 3, confirm=True,
                                    expect={"preset": "deep", "rule": "never", "at_level": 0})
        self.assertEqual(self.field(result, "buy.buy_all_passes")["value"], 3)

    def test_a_mirror_failure_does_not_report_the_change_as_failed(self):
        save_strategy_section(self.root, {"active": "deep", "overrides": {}})

        def boom(slug, enabled, log=True, persist=True):
            raise OSError("workflow_auto.json is read-only")

        with mock.patch.object(workflows, "apply_policy_switch", boom):
            payload = strategy.set_field("prestige.at_level", 171)
        # The store write stands; the mirror problem is logged (CR F10).
        self.assertEqual(self.saved()["strategy"]["overrides"]["deep"],
                         {"prestige.at_level": 171})
        self.assertEqual(self.field(payload, "prestige.at_level")["value"], 171)
        self.assertTrue(any("could not mirror" in w for w in self.warnings), self.warnings)

    def test_a_failed_toggle_reports_the_committed_state(self):
        save_strategy_section(self.root, {"active": "deep", "overrides": {}})
        with mock.patch.object(strategy, "toggle_policy_switch",
                               side_effect=ValueError("store locked")), \
                mock.patch.object(strategy, "policy_switch_state",
                                  return_value={"contracts_delve": True}):
            self.assertTrue(workflows.toggle_wf("contracts_delve"))
        with mock.patch.object(strategy, "policy_switch_state",
                               side_effect=ValueError("store locked")):
            self.assertFalse(workflows.toggle_wf("contracts_delve"))


if __name__ == "__main__":
    unittest.main()


class FloorModeTablesTest(unittest.TestCase):
    """Replaces the floor-mode choice-list agreement test: `floor_mode` and
    its choices are dissolved (docs/SIMPLIFY_PLAN.md S3b), and the old mode
    tables in config.strategies are only the translation a store older than
    version 9 is read with (`dissolve_floor_mode`). This pins that they agree
    with each other and with the translation, and that the old keys and
    helpers are gone."""

    def test_the_legacy_mode_tables_agree(self):
        from config import registry
        from features import floors
        modes = set(strategies.LEGACY_FLOOR_MODES)
        self.assertEqual(set(strategies.LEGACY_FLOOR_MODE_ACTIVITIES), modes)
        self.assertEqual(set(strategies.LEGACY_PRESET_FLOOR_MODE), set(strategies.PRESET_NAMES))
        self.assertTrue(set(strategies.LEGACY_PRESET_FLOOR_MODE.values()) <= modes)
        for branch in (strategies.LEGACY_CLIMB_FIRST, strategies.LEGACY_PARK_FOLLOWS,
                       strategies.LEGACY_NO_STAR_FOLLOW, strategies.LEGACY_DELVE,
                       strategies.LEGACY_EVERY_PASS):
            self.assertTrue(set(branch) <= modes, branch)
        self.assertIn("delve_stars", modes)
        self.assertEqual(strategies.legacy_floor_mode("nope"),
                         strategies.LEGACY_FLOOR_MODE_DEFAULT)
        # Every mode's translation carries exactly its table's branches, on
        # every preset (the parity grid is tests/floor_mode_parity.py).
        for name in strategies.PRESET_NAMES:
            base = strategies.preset(name)
            for mode in modes:
                with self.subTest(preset=name, mode=mode):
                    out = strategies.dissolve_floor_mode({"floor_mode": mode}, name)
                    self.assertNotIn("floor_mode", out)
                    flat = {**base, **out}
                    self.assertEqual(flat["activities.star_follow.after_climb"],
                                     mode in strategies.LEGACY_CLIMB_FIRST)
                    self.assertEqual(flat["activities.star_park.follow"],
                                     mode in strategies.LEGACY_PARK_FOLLOWS
                                     or (mode == "leveling" and flat["activities.star_park"]))
                    self.assertEqual(flat["activities.star_follow"],
                                     mode not in strategies.LEGACY_NO_STAR_FOLLOW)
                    self.assertEqual(flat["buy.every_pass"],
                                     mode in strategies.LEGACY_EVERY_PASS)
                    self.assertEqual(flat["stars.lowest_stone"], mode == "platinize")
                    self.assertEqual(flat["activities.delve"],
                                     base["activities.delve"] and mode in strategies.LEGACY_DELVE)
        # The old settings key and the mode lists are gone with the field.
        self.assertIsNone(registry.by_key("FLOOR_PRIORITY"))
        self.assertFalse(hasattr(strategies, "FLOOR_MODE_CHOICES"))
        self.assertFalse(hasattr(floors, "FLOOR_PRIORITY_MODES"))
