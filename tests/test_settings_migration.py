"""Phase 6 settings migration (plan section 9).

Every test works in a temporary root: no developer's config/user_settings.json
is read or written. The cold-start test applies the migrated document to a copy
of the settings globals and compares every moved key with the value the old
file held, so a rename that loses a value fails here.
"""
import json
import tempfile
import unittest
from pathlib import Path

import config.settings as s
from tests.frame_helpers import isolate_temp
from config import registry, settings_migration, strategies
from config.settings_migration import MOVED, RETIRED, migrate_sections
from config.user_overrides import apply_overrides_to_settings, normalize_user_settings

# The literal contract. A loop over MOVED itself would keep passing if an entry
# were deleted; these lists make a deletion or rename fail here.
EXPECTED_MOVED = {
    ('bombs', 'BOMB_EXCESS'): ('stocks', 'stocks.excess'),
    ('bombs', 'BOMB_EXCESS_RANGE'): ('stocks', 'stocks.band'),
    ('floors', 'AUTO_RESUME_PAUSE_MIN'): ('operation', 'AUTO_RESUME_PAUSE_MIN'),
    ('floors', 'EXP_GAIN_TARGET'): ('prestige', 'EXP_GAIN_TARGET'),
    ('floors', 'FLOOR_PANEL_READ'): ('operation', 'FLOOR_PANEL_READ'),
    ('floors', 'MINE_HOLDS'): ('mine_holds', 'MINE_HOLDS'),
    ('floors', 'MINE_HOLDS_MIN_FLOOR'): ('mine_holds', 'MINE_HOLDS_MIN_FLOOR'),
    ('floors', 'MINE_HOLDS_MS'): ('mine_holds', 'MINE_HOLDS_MS'),
    ('floors', 'OVERLAY_GUARD'): ('tuning', 'OVERLAY_GUARD'),
    ('floors', 'PRESTIGE_HOLD_MAX_MIN'): ('prestige', 'PRESTIGE_HOLD_MAX_MIN'),
    ('floors', 'PRESTIGE_HOLD_XP_FRACTION'): ('prestige', 'PRESTIGE_HOLD_XP_FRACTION'),
    ('floors', 'STAR_CHASE_FROM_FLOOR'): ('stars', 'STAR_CHASE_FROM_FLOOR'),
    ('floors', 'STAR_MAX_FLOOR'): ('account', 'veins_unlocked_to'),
    ('floors', 'TRANSMUTE_HOLD_HAND_PRESS_MS'): ('transmute_hold', 'TRANSMUTE_HOLD_HAND_PRESS_MS'),
    ('floors', 'TRANSMUTE_HOLD_PHASE_LATENCY_MS'): ('transmute_hold', 'TRANSMUTE_HOLD_PHASE_LATENCY_MS'),
    ('smart_craft', 'FLOOR_AUTO_CHECK_INTERVAL_S'): ('operation', 'FLOOR_AUTO_CHECK_INTERVAL_S'),
    ('smart_craft', 'FLOOR_AUTO_GUARD'): ('operation', 'FLOOR_AUTO_GUARD'),
}
EXPECTED_RETIRED = {
    ('operation', 'FLOOR_CHECK_USES_DECISION'),
    ('floors', 'TRANSMUTE_HOLD_TAP_EVERY_MS'),
    ('transmute_hold', 'TRANSMUTE_HOLD_TAP_EVERY_MS'),
    ('floors', 'STAR_PREFER_ZONE'),
    ('floors', 'STAR_SIGN'),
    ('stars', 'STAR_PREFER_ZONE'),
    ('stars', 'STAR_SIGN'),
    ('items', 'ITEMS_CHECK_INTERVAL_S'),
    ('floors', 'BUY_ALL_PASSES'),
    ('floors', 'CHAIN_RUN_FLOOR'),
    ('floors', 'CONTRACT_PLAN'),
    ('floors', 'CRAFT_BUY_UPGRADES'),
    ('floors', 'DRONE_PAUSE_BELOW_FLOOR'),
    ('floors', 'FLOOR_PRIORITY'),
    ('floors', 'GRAINBOW_CHAIN_SUIT'),
    ('floors', 'GRAINBOW_CHAIN_SUIT_RESTORE'),
    ('floors', 'HAPPYBOT_PRESTIGE_LEVEL'),
    ('floors', 'PETS_PRESTIGE_LEVEL'),
    ('floors', 'PRESTIGE_MAX_LEVEL'),
    ('floors', 'PRESTIGE_TARGET_LEVEL'),
    ('floors', 'PRESTIGE_TRANSMUTER'),
    ('floors', 'SELL_SURPLUS'),
    ('tuning', 'SUIT_SWAP_MIN_INTERVAL_S'),
    ('floors', 'TRANSMUTE_HOLD_PHASE_PERIOD_MS'),
    ('transmute_hold', 'TRANSMUTE_HOLD_PHASE_PERIOD_MS'),
    ('floors', 'TRANSMUTE_HOLD_MAX_S'),
    ('transmute_hold', 'TRANSMUTE_HOLD_MAX_S'),
    ('star_stream', 'STAR_STREAM_MODE'),
    ('star_catcher', 'STAR_CATCHER_SETTLE_S'),
    ('star_catcher', 'STAR_CATCHER_INTERVAL_S'),
    ('freebies', 'FREEBIES_GAUGE_EVERY_S'),
    ('startup_defaults', 'FOUNDERS_ENABLED'),
    ('founders', 'FOUNDERS_ENABLED'),
    ('founders', 'FOUNDERS_CHECK_INTERVAL_S'),
    ('founders', 'FOUNDERS_CHECK_INTERVAL_S_FIRST'),
    ('founders', 'FOUNDERS_CHECK_INTERVAL_S_SLOW'),
    ('founders', 'FOUNDERS_BUSY_RETRY_S'),
    ('founders', 'FOUNDERS_TEMPLATE'),
    ('founders', 'FOUNDERS_MATCH_THRESHOLD'),
    ('founders', 'FOUNDERS_SCREEN_REUSE_AGE_S'),
    ('founders', 'FOUNDERS_LOG_LEVEL_BUSY'),
    ('startup_defaults', 'lootbug_enabled'),
    ('lootbug', 'LOOTBUG_CHECK_INTERVAL_S'),
    ('lootbug', 'LOOTBUG_INTERVAL_VARIANCE_PCT'),
    ('lootbug', 'LOOTBUG_BUSY_RETRY_S'),
    ('lootbug', 'LOOTBUG_LOCK_WAIT_S'),
    ('lootbug', 'LOOTBUG_SCREEN_REUSE_AGE_S'),
    ('lootbug', 'LOOTBUG_SHARED_SCREEN_SLOT'),
    ('lootbug', 'LOOTBUG_OWN_SCREEN_SLOT'),
    ('lootbug', 'LOOTBUG_TRIGGER_FOUNDERS_ON_BUY_FAILURE'),
    ('lootbug', 'LOOTBUG_FOUNDERS_LOOKAHEAD_S'),
    ('startup_defaults', 'freebies_enabled'),
    ('freebies', 'FREEBIES_CHECK_INTERVAL_S'),
    ('freebies', 'FREEBIES_CHECK_INTERVAL_S_FIRST'),
    ('freebies', 'FREEBIES_CHECK_INTERVAL_S_SLOW'),
    ('freebies', 'FREEBIES_SAFETY_INTERVAL_S'),
    ('freebies', 'FREEBIES_FULL_TEMPLATE'),
    ('freebies', 'FREEBIES_FULL2_TEMPLATE'),
    ('freebies', 'FREEBIES_CLAIM_TEMPLATE'),
    ('freebies', 'FREEBIES_DETECT_ROI'),
    ('startup_defaults', 'NOTICES_ENABLED'),
    ('notices', 'NOTICES_CHECK_INTERVAL_S'),
    ('notices', 'NOTICES_INTERVAL_VARIANCE_PCT'),
    ('notices', 'NOTICES_RETRY_S'),
    ('running_detection', 'RUNNING_CHECK_CACHE_AGE_S'),
    ('running_detection', 'RUNNING_ACCEPT_SLOTS'),
    ('detect_level', 'DETECT_LEVEL_INTERVAL_S'),
    ('detect_level', 'DETECT_LEVEL_CACHE_MAX_AGE_S'),
    ('detect_level', 'DETECT_LEVEL_OWN_SCREEN_SLOT'),
    ('detect_level', 'DETECT_LEVEL_ACCEPT_SLOTS'),
    ('detect_floor', 'DETECT_FLOOR_CACHE_MAX_AGE_S'),
    ('detect_floor', 'DETECT_FLOOR_ACCEPT_SLOTS'),
    # PR 1 of docs/COMBO_ROWS_PLAN.md: Grainbow hunting and the farm pulse
    ('bombs', 'BOMB_FARM_PULSE'),
    ('bombs', 'BOMB_GRAINBOW_MAX_FLOOR'),
    ('bombs', 'BOMB_GRAINBOW_PAUSE_MODE'),
    ('bombs', 'BOMB_GRAINBOW_FROZEN_PX'),
    # PR 5 of docs/COMBO_ROWS_PLAN.md: the settings of the old bomb rules, the
    # suit protocols and the other hold modes (28 registry keys, and the older
    # name of the per-bomb excess map).
    ('stocks', 'stocks.excess_overrides'),
    ('bombs', 'BOMB_EXCESS_OVERRIDES'),
    ('bombs', 'BOMB_DESTRUCT_ON'),
    ('bombs', 'BOMB_DESTRUCT_FLOOR'),
    ('bombs', 'DEEP_RESOURCE_BOMBS'),
    ('bombs', 'PLENTY_FIRST'),
    ('bombs', 'EXP_MIN_FLOOR'),
    ('prestige', 'HAPPYBOT_EXP_FLOOR'),
    ('prestige', 'HAPPYBOT_EXP_EXCESS_FLOOR'),
    ('prestige', 'EXP_BUFF_AUTOFIRE'),
    ('stars', 'VEINMORPH_MIN_FLOOR'),
    ('stars', 'STAR_EXP_MIN_FLOOR'),
    ('tuning', 'SUIT_SWITCH'),
    ('tuning', 'SUIT_PROTOCOL_ACTUATE'),
    ('tuning', 'COMBO_ROWS_ACTUATE'),
    ('mine_holds', 'MINE_HOLDS_BOMB_MIN'),
    ('transmute_hold', 'TRANSMUTE_HOLD'),
    ('transmute_hold', 'TRANSMUTE_HOLD_BANDS'),
    ('transmute_hold', 'TRANSMUTE_HOLD_HAND_BOMB'),
    ('transmute_hold', 'TRANSMUTE_HOLD_HAND_TIMING'),
    ('transmute_hold', 'TRANSMUTE_HOLD_HAND_EVERY_MS'),
    ('transmute_hold', 'TRANSMUTE_HOLD_PHASE_OFFSET_MS'),
    ('transmute_hold', 'TRANSMUTE_HOLD_FORCE'),
    ('transmute_hold', 'TRANSMUTE_HOLD_MIN_FLOOR'),
    ('transmute_hold', 'TRANSMUTE_HOLD_MAX_S'),
    ('transmute_hold', 'TRANSMUTE_HOLD_CLICKS'),
    ('transmute_hold', 'TRANSMUTE_HOLD_CLICKS_MIN_FLOOR'),
    ('transmute_hold', 'TRANSMUTE_HOLD_CYCLE_MS'),
    ('transmute_hold', 'TRANSMUTE_HOLD_MINE_MS'),
    # The names those keys had in the old `floors` section: dropped there, not
    # moved to a section that no longer has the key.
    ('floors', 'HAPPYBOT_EXP_FLOOR'),
    ('floors', 'HAPPYBOT_EXP_EXCESS_FLOOR'),
    ('floors', 'EXP_BUFF_AUTOFIRE'),
    ('floors', 'VEINMORPH_MIN_FLOOR'),
    ('floors', 'STAR_EXP_MIN_FLOOR'),
    ('floors', 'SUIT_SWITCH'),
    ('floors', 'DEEP_RESOURCE_BOMBS'),
    ('floors', 'EXP_MIN_FLOOR'),
    ('floors', 'MINE_HOLDS_BOMB_MIN'),
    ('floors', 'TRANSMUTE_HOLD'),
    ('floors', 'TRANSMUTE_HOLD_BANDS'),
    ('floors', 'TRANSMUTE_HOLD_HAND_BOMB'),
    ('floors', 'TRANSMUTE_HOLD_HAND_TIMING'),
    ('floors', 'TRANSMUTE_HOLD_HAND_EVERY_MS'),
    ('floors', 'TRANSMUTE_HOLD_PHASE_OFFSET_MS'),
    ('floors', 'TRANSMUTE_HOLD_FORCE'),
    ('floors', 'TRANSMUTE_HOLD_MIN_FLOOR'),
    ('floors', 'TRANSMUTE_HOLD_MAX_S'),
    ('floors', 'TRANSMUTE_HOLD_CYCLE_MS'),
    ('floors', 'TRANSMUTE_HOLD_MINE_MS'),
    # S4 of docs/SIMPLIFY_PLAN.md: one log level per component, and the
    # contract floor follow switch
    ('lootbug', 'LOOTBUG_LOG_LEVEL_DETECT'),
    ('lootbug', 'LOOTBUG_LOG_LEVEL_CLICK'),
    ('lootbug', 'LOOTBUG_LOG_LEVEL_BUSY'),
    ('lootbug', 'LOOTBUG_LOG_LEVEL_BONUS'),
    ('founders', 'FOUNDERS_LOG_LEVEL_CLICK'),
    ('freebies', 'FREEBIES_LOG_LEVEL_CLAIMED'),
    ('workflows', 'WORKFLOWS_LOG_LEVEL_STEP'),
    ('workflows', 'WORKFLOWS_LOG_LEVEL_BUSY'),
    ('floors', 'CONTRACT_FLOOR_FOLLOW'),
    ('contracts', 'CONTRACT_FLOOR_FOLLOW'),
    # S3b: the hold floor is the strategy field `activities.hold.floor`
    ('floors', 'DEEP_HOLD_FLOOR'),
    ('mine_holds', 'DEEP_HOLD_FLOOR'),
    # S6 (docs/SIMPLIFY_PLAN.md): the Smart Craft worker and its settings
    ('startup_defaults', 'SMART_CRAFT_ENABLED'),
    ('smart_craft', 'SMART_CRAFT_BUSY_RETRY_S'),
    ('smart_craft', 'SMART_CRAFT_BUTTON_THRESHOLD'),
    ('smart_craft', 'SMART_CRAFT_BUY_GOLD_UPGRADES'),
    ('smart_craft', 'SMART_CRAFT_BUY_UPGRADES'),
    ('smart_craft', 'SMART_CRAFT_CRAFT_TAP_GAP_S'),
    ('smart_craft', 'SMART_CRAFT_CRAFT_TARGET'),
    ('smart_craft', 'SMART_CRAFT_FLOOR_TRIPS'),
    ('smart_craft', 'SMART_CRAFT_FLOOR_TRIP_S'),
    ('smart_craft', 'SMART_CRAFT_GLYPH_MAX_RATIO'),
    ('smart_craft', 'SMART_CRAFT_ICON_THRESHOLD'),
    ('smart_craft', 'SMART_CRAFT_INTERVAL_S'),
    ('smart_craft', 'SMART_CRAFT_LIST_ROI'),
    ('smart_craft', 'SMART_CRAFT_LOG_LEVEL'),
    ('smart_craft', 'SMART_CRAFT_MAX_BATCH'),
    ('smart_craft', 'SMART_CRAFT_MAX_BUYS'),
    ('smart_craft', 'SMART_CRAFT_MAX_PRESSES_PER_BAR'),
    ('smart_craft', 'SMART_CRAFT_MAX_ROUNDS'),
    ('smart_craft', 'SMART_CRAFT_MAX_SCROLL_PAGES'),
    ('smart_craft', 'SMART_CRAFT_SCROLL_MS'),
    ('smart_craft', 'SMART_CRAFT_SCROLL_PX'),
    ('smart_craft', 'SMART_CRAFT_SCROLL_SETTLE_S'),
    ('smart_craft', 'SMART_CRAFT_SELL_SURPLUS_ORE'),
    ('smart_craft', 'SMART_CRAFT_TAP_JITTER_PX'),
    ('smart_craft', 'SMART_CRAFT_TIMING_LOG'),
    ('smart_craft', 'SMART_CRAFT_TIMING_SCALE'),
    ('smart_craft', 'SMART_CRAFT_UI_DELAY_S'),
    ('smart_craft', 'SMART_CRAFT_USE_5X'),
    ('smart_craft', 'SMART_CRAFT_WORKSHOP'),
    ('smart_craft', 'SMART_CRAFT_YIELD'),
    ('smart_craft', 'SMART_CRAFT_YIELD_MIN_WAIT_S'),
    ('smart_craft', 'SMART_CRAFT_YIELD_PRIORITY'),
}
# The 28 settings that left the registry with the old bomb rules, the suit
# protocols and the other hold modes, as (section, JSON key, a value the old
# validation accepted). Spelled out so that a key cannot leave RETIRED unseen.
REMOVED_SETTINGS = (
    ('stocks', 'stocks.excess_overrides', 'veinmorph=2500'),
    ('bombs', 'BOMB_DESTRUCT_ON', False),
    ('bombs', 'BOMB_DESTRUCT_FLOOR', 75),
    ('bombs', 'DEEP_RESOURCE_BOMBS', 'plenty'),
    ('bombs', 'PLENTY_FIRST', 'on'),
    ('bombs', 'EXP_MIN_FLOOR', 61),
    ('prestige', 'HAPPYBOT_EXP_FLOOR', 30),
    ('prestige', 'HAPPYBOT_EXP_EXCESS_FLOOR', 22),
    ('prestige', 'EXP_BUFF_AUTOFIRE', 'on'),
    ('stars', 'VEINMORPH_MIN_FLOOR', 9),
    ('stars', 'STAR_EXP_MIN_FLOOR', 60),
    ('tuning', 'SUIT_SWITCH', 'on'),
    ('tuning', 'SUIT_PROTOCOL_ACTUATE', True),
    ('tuning', 'COMBO_ROWS_ACTUATE', True),
    ('mine_holds', 'MINE_HOLDS_BOMB_MIN', 100),
    ('transmute_hold', 'TRANSMUTE_HOLD', 'pulse'),
    ('transmute_hold', 'TRANSMUTE_HOLD_BANDS', '1:inverted'),
    ('transmute_hold', 'TRANSMUTE_HOLD_HAND_BOMB', 'plenty'),
    ('transmute_hold', 'TRANSMUTE_HOLD_HAND_TIMING', 'phase'),
    ('transmute_hold', 'TRANSMUTE_HOLD_HAND_EVERY_MS', 400),
    ('transmute_hold', 'TRANSMUTE_HOLD_PHASE_OFFSET_MS', 30),
    ('transmute_hold', 'TRANSMUTE_HOLD_FORCE', True),
    ('transmute_hold', 'TRANSMUTE_HOLD_MIN_FLOOR', 73),
    ('transmute_hold', 'TRANSMUTE_HOLD_MAX_S', 20),
    ('transmute_hold', 'TRANSMUTE_HOLD_CLICKS', 4),
    ('transmute_hold', 'TRANSMUTE_HOLD_CLICKS_MIN_FLOOR', 77),
    ('transmute_hold', 'TRANSMUTE_HOLD_CYCLE_MS', 1000),
    ('transmute_hold', 'TRANSMUTE_HOLD_MINE_MS', 200),
)


def _changed_value(setting):
    """A valid value that differs from the registered default."""
    if setting.kind == "bool":
        return not setting.default
    if setting.kind == "choice":
        return next((c for c in setting.choices if c != setting.default), setting.default)
    if setting.kind == "text":
        return ""
    value = (setting.default or 0) + 1
    if setting.max is not None:
        value = min(value, setting.max)
    return value


def _legacy_document():
    """A realistic pre-phase-6 file: every moved key and every retired key with a
    valid value that differs from today's default, plus unrelated keys that must
    survive untouched."""
    document = {}
    for section, key in sorted(MOVED):
        target = registry.by_key(MOVED[(section, key)][1])
        document.setdefault(section, {})[key] = _changed_value(target)
    for section, key in sorted(RETIRED):
        document.setdefault(section, {})[key] = f"retired-{key}"
    # The two live values that must keep their exact meaning and number.
    document["floors"]["STAR_MAX_FLOOR"] = 60
    document["bombs"]["BOMB_EXCESS"] = 4321
    document["bombs"]["BOMB_EXCESS_RANGE"] = 77
    document["buff_zone"] = {"BUFF_ZONE_MODE": "observe"}   # untouched section
    return document


class PinnedMigrationListsTest(unittest.TestCase):
    def test_the_moved_and_retired_contract_is_literal(self):
        self.assertEqual(len(EXPECTED_MOVED), 17)
        self.assertEqual(len(EXPECTED_RETIRED), 167)
        self.assertEqual(MOVED, EXPECTED_MOVED)
        self.assertEqual(RETIRED, EXPECTED_RETIRED)


class MigrateSectionsTest(unittest.TestCase):
    def test_every_moved_key_keeps_its_value(self):
        document = _legacy_document()
        before = json.loads(json.dumps(document))
        clean, changed = migrate_sections(document)
        self.assertTrue(changed)
        self.assertEqual(document, before, "migrate_sections must not mutate its input")
        for (section, key), (new_section, new_key) in MOVED.items():
            with self.subTest(key=key):
                self.assertEqual(clean[new_section][new_key], before[section][key])
        self.assertEqual(clean["account"]["veins_unlocked_to"], 60)
        self.assertEqual(clean["stocks"]["stocks.excess"], 4321)
        self.assertEqual(clean["stocks"]["stocks.band"], 77)
        # The old available threshold was the band; preserve it on the move.
        self.assertEqual(clean["stocks"]["stocks.start"], 77)
        self.assertEqual(clean["buff_zone"], {"BUFF_ZONE_MODE": "observe"})

    def test_retired_keys_are_gone(self):
        clean, _ = migrate_sections(_legacy_document())
        for section, key in RETIRED:
            self.assertNotIn(key, clean.get(section, {}), key)
        self.assertNotIn("floors", clean)
        self.assertNotIn("smart_craft", clean)
        self.assertNotIn("SUIT_SWAP_MIN_INTERVAL_S", clean.get("tuning", {}))

    def test_new_value_wins_over_old(self):
        document = _legacy_document()
        document["account"] = {"veins_unlocked_to": 71}
        document["stocks"] = {"stocks.excess": 2222}
        clean, _ = migrate_sections(document)
        self.assertEqual(clean["account"]["veins_unlocked_to"], 71)
        self.assertEqual(clean["stocks"]["stocks.excess"], 2222)
        # An explicit new start is not overwritten by the band's old twin.
        document["stocks"]["stocks.start"] = 55
        clean, _ = migrate_sections(document)
        self.assertEqual(clean["stocks"]["stocks.start"], 55)

    def test_migrated_document_is_a_no_op(self):
        clean, _ = migrate_sections(_legacy_document())
        again, changed = migrate_sections(clean)
        self.assertFalse(changed)
        self.assertEqual(again, clean)

    def test_keep_legacy_adds_new_names_and_leaves_the_old_ones(self):
        before = _legacy_document()
        clean, changed = migrate_sections(before, keep_legacy=True)
        self.assertTrue(changed)
        for (section, key), (new_section, new_key) in MOVED.items():
            with self.subTest(key=key):
                self.assertEqual(clean[section][key], before[section][key])
                self.assertEqual(clean[new_section][new_key], before[section][key])
        for section, key in RETIRED:
            self.assertEqual(clean[section][key], before[section][key])
        # Once every target exists the file needs no further rewrite.
        again, changed = migrate_sections(clean, keep_legacy=True)
        self.assertFalse(changed)
        self.assertEqual(again, clean)

    def test_empty_and_odd_documents(self):
        for document in ({}, {"floors": {}}, {"floors": None}, None, []):
            with self.subTest(document=document):
                clean, changed = migrate_sections(document)
                self.assertFalse(changed)
                self.assertEqual(clean, document)

    def test_every_target_is_a_registered_setting(self):
        for (section, key), (new_section, new_key) in MOVED.items():
            with self.subTest(key=key):
                self.assertIsNotNone(registry.by_key(new_key), new_key)
                self.assertIn(new_section, registry.section_names())
        # Retired keys must not come back through the registry.
        for section, key in RETIRED:
            self.assertIsNone(registry.by_key(key), key)


class MigrationFileTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="settings-migration-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config" / "user_settings.json"

    def _write(self, document):
        self.path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")

    def _backups(self):
        return sorted((self.root / "config").glob("user_settings.json.phase6-*.bak"))

    def test_missing_file_is_a_no_op(self):
        self.assertIsNone(settings_migration.migrate_file(self.root))
        self.assertEqual(self._backups(), [])

    def test_file_without_old_keys_is_not_rewritten_or_backed_up(self):
        clean, _ = migrate_sections(_legacy_document())
        self._write(clean)
        before = self.path.read_text(encoding="utf-8")
        self.assertIsNone(settings_migration.migrate_file(self.root))
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(self._backups(), [])

    def test_file_is_backed_up_and_rewritten_once(self):
        self._write(_legacy_document())
        before = self.path.read_text(encoding="utf-8")
        backup = settings_migration.migrate_file(self.root)
        self.assertIsNotNone(backup)
        self.assertTrue(backup.exists())
        self.assertEqual(backup.read_text(encoding="utf-8"), before)
        rewritten = json.loads(self.path.read_text(encoding="utf-8"))
        # S4 (old R12): the new names are written and the old keys leave the
        # file. The backup is the only copy of them.
        self.assertEqual(rewritten["account"]["veins_unlocked_to"], 60)
        self.assertEqual(rewritten["stocks"],
                         {"stocks.excess": 4321, "stocks.band": 77, "stocks.start": 77})
        self.assertNotIn("floors", rewritten)
        for section, key in {*MOVED, *RETIRED}:
            self.assertNotIn(key, rewritten.get(section, {}), (section, key))
        self.assertEqual(rewritten, migrate_sections(_legacy_document())[0])
        # An untouched section survives, and the file still loads.
        self.assertEqual(rewritten["buff_zone"], {"BUFF_ZONE_MODE": "observe"})
        normalize_user_settings(rewritten)
        saved = json.loads(backup.read_text(encoding="utf-8"))
        self.assertEqual(saved["floors"]["STAR_MAX_FLOOR"], 60)
        self.assertEqual(saved["floors"]["FLOOR_PRIORITY"], "retired-FLOOR_PRIORITY")
        # Idempotent: a second start finds nothing to move.
        self.assertIsNone(settings_migration.migrate_file(self.root))
        self.assertEqual(len(self._backups()), 1)

    def test_without_drop_the_new_names_are_added_and_the_old_keys_stay(self):
        """The caller's mode while the strategy store is not safely saved: the
        store is seeded from some retired keys, so they must survive."""
        self._write(_legacy_document())
        backup = settings_migration.migrate_file(self.root, drop=False)
        self.assertIsNotNone(backup)
        rewritten = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(rewritten["account"]["veins_unlocked_to"], 60)
        self.assertEqual(rewritten["floors"]["STAR_MAX_FLOOR"], 60)
        self.assertEqual(rewritten["floors"]["FLOOR_PRIORITY"], "retired-FLOOR_PRIORITY")
        self.assertEqual(rewritten["bombs"]["BOMB_EXCESS"], 4321)
        # Nothing more to add: no second rewrite in this mode.
        self.assertIsNone(settings_migration.migrate_file(self.root, drop=False))
        self.assertEqual(len(self._backups()), 1)
        # The next start with a saved store removes them, with its own backup.
        self.assertIsNotNone(settings_migration.migrate_file(self.root))
        self.assertNotIn("floors", json.loads(self.path.read_text(encoding="utf-8")))
        self.assertEqual(len(self._backups()), 2)

    def test_a_file_holding_only_retired_keys_is_cleaned_too(self):
        self._write({"lootbug": {"LOOTBUG_LOG_LEVEL_BUSY": "TXT", "LOOTBUG_TAP_JITTER_PX": 6},
                     "workflows": {"WORKFLOWS_LOG_LEVEL_STEP": "TXT"},
                     "contracts": {"CONTRACT_FLOOR_FOLLOW": False}})
        self.assertIsNotNone(settings_migration.migrate_file(self.root))
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")),
                         {"lootbug": {"LOOTBUG_TAP_JITTER_PX": 6}})
        self.assertEqual(len(self._backups()), 1)

    def test_the_floor_auto_guard_moves_out_of_the_retired_smart_craft_section(self):
        """S6 (2026-12-30): the worker is gone, but the floor Auto guard it used
        to own keeps its saved values: the two keys move to the registry's
        operation section and the section that also held the retired worker's
        settings leaves the file."""
        self._write({"operation": {"FLOOR_PANEL_READ": True},
                     "smart_craft": {"FLOOR_AUTO_GUARD": False,
                                     "FLOOR_AUTO_CHECK_INTERVAL_S": 9.0,
                                     "SMART_CRAFT_INTERVAL_S": 300}})
        self.assertIsNotNone(settings_migration.migrate_file(self.root))
        rewritten = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(rewritten, {"operation": {"FLOOR_PANEL_READ": True,
                                                   "FLOOR_AUTO_GUARD": False,
                                                   "FLOOR_AUTO_CHECK_INTERVAL_S": 9.0}})
        self.assertNotIn("smart_craft", rewritten)
        # The in-memory path keeps the values too.
        normalized = normalize_user_settings({
            "smart_craft": {"FLOOR_AUTO_GUARD": False, "FLOOR_AUTO_CHECK_INTERVAL_S": 9.0}})
        self.assertEqual(normalized, {"operation": {"FLOOR_AUTO_GUARD": False,
                                                    "FLOOR_AUTO_CHECK_INTERVAL_S": 9.0}})
        self.assertEqual(len(self._backups()), 1)

    def test_normalize_applies_the_same_mapping_in_memory(self):
        document = _legacy_document()
        before = json.loads(json.dumps(document))
        normalized = normalize_user_settings(document)
        self.assertEqual(document, before)
        self.assertNotIn("floors", normalized)
        self.assertEqual(normalized["account"]["veins_unlocked_to"], 60)
        self.assertEqual(normalized["stocks"]["stocks.excess"], 4321)


class ColdStartEqualityTest(unittest.TestCase):
    """The migrated file, applied through settings, gives exactly the values the
    old file gave: every moved key, the two threshold values and the four
    settings this phase explicitly places in a new tier."""

    def test_every_moved_value_survives_the_settings_load(self):
        document = normalize_user_settings(_legacy_document())
        namespace = dict(vars(s))
        apply_overrides_to_settings(namespace, document)
        for (section, key), (new_section, new_key) in MOVED.items():
            setting = registry.by_key(new_key)
            with self.subTest(key=key):
                expected = document[new_section][new_key]
                self.assertEqual(namespace[setting.name], expected, setting.name)

    def test_phase_six_placements_and_attrs(self):
        namespace = dict(vars(s))
        apply_overrides_to_settings(namespace, normalize_user_settings(_legacy_document()))
        # The live value 60 moves to account.veins_unlocked_to. The module
        # holds each value under its key; the old attribute names are gone
        # (old R12, 2026-12-30).
        self.assertEqual(namespace["veins_unlocked_to"], 60)
        self.assertEqual(registry.by_key("veins_unlocked_to").section, "account")
        self.assertEqual(namespace["stocks.excess"], 4321)
        self.assertEqual(namespace["stocks.band"], 77)
        # The old available threshold was the band (77 here), so the migration
        # carries it to stocks.start; a fresh file takes the 100 default.
        self.assertEqual(namespace["stocks.start"], 77)

    OLD_ATTRIBUTE_NAMES = ("STAR_MAX_FLOOR", "BOMB_EXCESS", "BOMB_EXCESS_START",
                           "BOMB_EXCESS_RANGE", "BOMB_EXCESS_OVERRIDES")

    def test_the_old_attribute_names_are_gone_and_one_accessor_reads_the_new_ones(self):
        for name in self.OLD_ATTRIBUTE_NAMES:
            with self.subTest(name=name):
                self.assertFalse(hasattr(s, name))
        namespace = dict(vars(s))
        apply_overrides_to_settings(namespace, normalize_user_settings(_legacy_document()))
        for name in self.OLD_ATTRIBUTE_NAMES:
            self.assertNotIn(name, namespace)
        # Every registered setting is stored under its key.
        for setting in registry.SETTINGS:
            self.assertEqual(setting.name, setting.key)
            self.assertTrue(hasattr(s, setting.key), setting.key)

        class Module:
            pass
        module = Module()
        self.assertEqual(registry.read(module, "stocks.excess"), 1050)      # the default
        self.assertEqual(registry.read(module, "veins_unlocked_to"), 0)
        setattr(module, "stocks.excess", 4321)
        self.assertEqual(registry.read(module, "stocks.excess"), 4321)

    def test_no_reader_names_an_old_attribute(self):
        import re
        root = Path(__file__).resolve().parent.parent
        pattern = re.compile(r"""(?:\bs\.|settings\.|getattr\([^,]+,\s*["'])("""
                             + "|".join(self.OLD_ATTRIBUTE_NAMES) + r""")\b""")
        offenders = []
        for folder in ("features", "core", "web", "config", "tools"):
            for path in sorted((root / folder).rglob("*.py")):
                for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                    if pattern.search(line.split("#", 1)[0]):
                        offenders.append(f"{path.relative_to(root)}:{number}")
        self.assertEqual(offenders, [])

    def test_retired_settings_are_not_installed(self):
        for section, key in RETIRED:
            with self.subTest(key=key):
                self.assertIsNone(registry.by_key(key))
        # install_defaults only defines registered names; a stale attr would
        # otherwise make `_bool_setting` read a retired key again.
        for name in ("FLOOR_PRIORITY", "CRAFT_BUY_UPGRADES", "CHAIN_RUN_FLOOR"):
            self.assertFalse(hasattr(s, name), name)


class RemovedSettingsTest(unittest.TestCase):
    """The settings of the old bomb rules, the suit protocols and the other
    hold modes: a saved file may still carry them, and the load drops them."""

    def _document(self):
        document = {}
        for section, key, value in REMOVED_SETTINGS:
            document.setdefault(section, {})[key] = value
        return document

    def test_the_list_is_the_28_keys_and_each_is_retired(self):
        self.assertEqual(len(REMOVED_SETTINGS), 28)
        self.assertEqual(len({key for _section, key, _value in REMOVED_SETTINGS}), 28)
        for section, key, _value in REMOVED_SETTINGS:
            with self.subTest(key=key):
                self.assertIn((section, key), RETIRED)
                self.assertIsNone(registry.by_key(key))
                self.assertNotIn(key, registry.LIVE_KEYS)
                self.assertNotIn(key, registry.QUICK_KEYS)
                self.assertFalse(hasattr(s, key), key)

    def test_a_file_with_only_those_keys_loads_as_an_empty_document(self):
        document = self._document()
        before = json.loads(json.dumps(document))
        clean, changed = migrate_sections(document)
        self.assertTrue(changed)
        # A saved MINE_HOLDS_MIN_FLOOR is not among them and none is invented.
        self.assertEqual(clean, {})
        self.assertEqual(document, before)
        self.assertEqual(normalize_user_settings(document), {})

    def test_the_other_keys_of_those_sections_survive_the_load(self):
        document = self._document()
        keep = {"stocks": ("stocks.start", 150), "bombs": ("BOMB_DESTRUCT_MIN", 40),
                "prestige": ("EXP_GAIN_TARGET", 24), "stars": ("STAR_CHASE_FROM_FLOOR", 60),
                "tuning": ("OVERLAY_GUARD", registry.by_key("OVERLAY_GUARD").default),
                "mine_holds": ("MINE_HOLDS_MS", registry.by_key("MINE_HOLDS_MS").default),
                "transmute_hold": ("TRANSMUTE_HOLD_HAND_PRESS_MS",
                                   registry.by_key("TRANSMUTE_HOLD_HAND_PRESS_MS").default)}
        for section, (key, value) in keep.items():
            document[section][key] = value
        normalized = normalize_user_settings(document)
        self.assertEqual(normalized, {section: {key: value}
                                      for section, (key, value) in keep.items()})
        namespace = {}
        apply_overrides_to_settings(namespace, normalized)
        for _section, key, _value in REMOVED_SETTINGS:
            self.assertNotIn(key, namespace)
        self.assertEqual(namespace["stocks.start"], 150)
        self.assertEqual(namespace["BOMB_DESTRUCT_MIN"], 40)

    def test_an_old_floors_section_loses_them_without_a_new_entry(self):
        # `floors` was the home of these before the sections were split. They
        # are dropped where they stand: nothing is carried to `transmute_hold`,
        # `bombs`, `tuning`, `prestige` or `stars` for them.
        document = {"floors": {"TRANSMUTE_HOLD": "inverted", "TRANSMUTE_HOLD_BANDS": "60:pulse",
                               "TRANSMUTE_HOLD_MIN_FLOOR": 73, "DEEP_RESOURCE_BOMBS": "plenty",
                               "EXP_MIN_FLOOR": 1000, "SUIT_SWITCH": "on",
                               "EXP_BUFF_AUTOFIRE": "on", "VEINMORPH_MIN_FLOOR": 9,
                               "STAR_CHASE_FROM_FLOOR": 48},
                    "bombs": {"PLENTY_FIRST": "on"}}
        clean, changed = migrate_sections(document)
        self.assertTrue(changed)
        self.assertEqual(clean, {"stars": {"STAR_CHASE_FROM_FLOOR": 48}})
        self.assertEqual(normalize_user_settings(document), {"stars": {"STAR_CHASE_FROM_FLOOR": 48}})
        # The file rewrite keeps the old keys where they are and adds only the
        # one key that still moves.
        kept, changed = migrate_sections(document, keep_legacy=True)
        self.assertTrue(changed)
        self.assertEqual(kept, {**document, "stars": {"STAR_CHASE_FROM_FLOOR": 48}})
        again, changed = migrate_sections(kept, keep_legacy=True)
        self.assertFalse(changed)
        self.assertEqual(again, kept)

    def test_no_moved_key_points_at_a_retired_one(self):
        for old, new in MOVED.items():
            self.assertNotIn(new, RETIRED, old)
            self.assertNotIn(old, RETIRED, old)


class MineHoldsFloorTest(unittest.TestCase):
    """MINE_HOLDS_MIN_FLOOR 0 used to mean "from BOMB_DESTRUCT_FLOOR". The floor
    is the mine holds' own number now: a saved 0 becomes the saved destruct
    floor, or 90 when the file names none."""

    def test_zero_becomes_the_saved_destruct_floor(self):
        document = {"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 0, "MINE_HOLDS": "on"},
                    "bombs": {"BOMB_DESTRUCT_FLOOR": 75, "BOMB_DESTRUCT_MIN": 40}}
        before = json.loads(json.dumps(document))
        clean, changed = migrate_sections(document)
        self.assertTrue(changed)
        self.assertEqual(clean, {"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 75, "MINE_HOLDS": "on"},
                                 "bombs": {"BOMB_DESTRUCT_MIN": 40}})
        self.assertEqual(document, before)
        self.assertEqual(normalize_user_settings(document)["mine_holds"]["MINE_HOLDS_MIN_FLOOR"], 75)

    def test_zero_without_a_saved_destruct_floor_becomes_90(self):
        for document in ({"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 0}},
                         {"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 0}, "bombs": {"BOMB_DESTRUCT_MIN": 40}}):
            with self.subTest(document=document):
                clean, changed = migrate_sections(document)
                self.assertTrue(changed)
                self.assertEqual(clean["mine_holds"], {"MINE_HOLDS_MIN_FLOOR": 90})
        self.assertEqual(registry.by_key("MINE_HOLDS_MIN_FLOOR").default, 90)

    def test_an_unusable_destruct_floor_reads_as_90(self):
        for floor in (0, -5, 1001, "75", 75.0, True, None):
            with self.subTest(floor=floor):
                clean, _ = migrate_sections({"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 0},
                                             "bombs": {"BOMB_DESTRUCT_FLOOR": floor}})
                self.assertEqual(clean, {"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 90}})

    def test_a_non_zero_floor_is_untouched(self):
        for floor in (1, 60, 90, 120):
            with self.subTest(floor=floor):
                clean, _ = migrate_sections({"mine_holds": {"MINE_HOLDS_MIN_FLOOR": floor},
                                             "bombs": {"BOMB_DESTRUCT_FLOOR": 75}})
                self.assertEqual(clean, {"mine_holds": {"MINE_HOLDS_MIN_FLOOR": floor}})
        # Without a retired key beside it, nothing changes at all.
        document = {"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 60}}
        clean, changed = migrate_sections(document)
        self.assertFalse(changed)
        self.assertEqual(clean, document)

    def test_a_file_that_never_saved_the_floor_gets_none(self):
        document = {"mine_holds": {"MINE_HOLDS": "on"}, "bombs": {"BOMB_DESTRUCT_FLOOR": 75}}
        clean, _ = migrate_sections(document)
        self.assertEqual(clean, {"mine_holds": {"MINE_HOLDS": "on"}})

    def test_a_file_without_any_of_the_removed_keys_is_unchanged(self):
        document = {"mine_holds": {"MINE_HOLDS": "on", "MINE_HOLDS_MIN_FLOOR": 90},
                    "bombs": {"BOMB_DESTRUCT_MIN": 40},
                    "stocks": {"stocks.excess": 1050, "stocks.start": 100},
                    "transmute_hold": {"TRANSMUTE_HOLD_PULSE_TIMING": "react"}}
        for keep_legacy in (False, True):
            clean, changed = migrate_sections(document, keep_legacy=keep_legacy)
            self.assertFalse(changed)
            self.assertEqual(clean, document)

    def test_an_old_floors_zero_moves_and_takes_the_destruct_floor(self):
        document = {"floors": {"MINE_HOLDS_MIN_FLOOR": 0}, "bombs": {"BOMB_DESTRUCT_FLOOR": 60}}
        clean, _ = migrate_sections(document)
        self.assertEqual(clean, {"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 60}})

    def test_the_loaded_floor_passes_validation(self):
        # The registry no longer accepts 0, so the load must have replaced it.
        from config.validation import validate_settings
        with self.assertRaises(ValueError):
            validate_settings({"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 0}})
        normalized = normalize_user_settings({"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 0}})
        self.assertEqual(normalized, {"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 90}})


class RemovedSettingsFileTest(unittest.TestCase):
    """`migrate_file` and the settings the combo rows retired: they leave the
    file once, with one backup, and a migrated file is not rewritten again.
    With `drop=False` (the strategy store could not be saved) they stay."""

    setUp = MigrationFileTest.setUp
    _write = MigrationFileTest._write
    _backups = MigrationFileTest._backups

    def _settled(self, drop=True):
        after = self.path.read_text(encoding="utf-8")
        for _start in range(3):
            self.assertIsNone(settings_migration.migrate_file(self.root, drop=drop))
        self.assertEqual(self.path.read_text(encoding="utf-8"), after)

    def test_the_retired_keys_leave_the_file_once(self):
        document = {}
        for section, key, value in REMOVED_SETTINGS:
            document.setdefault(section, {})[key] = value
        document["mine_holds"]["MINE_HOLDS_MIN_FLOOR"] = 60
        self._write(document)
        self.assertIsNotNone(settings_migration.migrate_file(self.root))
        rewritten = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(rewritten, {"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 60}})
        self._settled()
        self.assertEqual(len(self._backups()), 1)

    def test_without_drop_a_file_with_only_retired_keys_is_left_alone(self):
        document = {}
        for section, key, value in REMOVED_SETTINGS:
            document.setdefault(section, {})[key] = value
        document["mine_holds"]["MINE_HOLDS_MIN_FLOOR"] = 60
        self._write(document)
        self._settled(drop=False)
        self.assertEqual(self._backups(), [])

    def test_a_zero_mine_holds_floor_takes_the_saved_destruct_floor(self):
        document = {"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 0},
                    "bombs": {"BOMB_DESTRUCT_FLOOR": 75, "PLENTY_FIRST": "on"},
                    "transmute_hold": {"TRANSMUTE_HOLD": "pulse"}}
        self._write(document)
        self.assertIsNotNone(settings_migration.migrate_file(self.root))
        rewritten = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(rewritten, {"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 75}})
        self._settled()
        self.assertEqual(len(self._backups()), 1)

    def test_without_drop_only_the_mine_holds_floor_changes(self):
        document = {"mine_holds": {"MINE_HOLDS_MIN_FLOOR": 0},
                    "bombs": {"BOMB_DESTRUCT_FLOOR": 75, "PLENTY_FIRST": "on"},
                    "transmute_hold": {"TRANSMUTE_HOLD": "pulse"}}
        self._write(document)
        self.assertIsNotNone(settings_migration.migrate_file(self.root, drop=False))
        rewritten = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(rewritten, {**document, "mine_holds": {"MINE_HOLDS_MIN_FLOOR": 75}})
        self._settled(drop=False)
        self.assertEqual(len(self._backups()), 1)

    def test_an_old_floors_file_is_rewritten_once(self):
        document = {"floors": {"TRANSMUTE_HOLD": "inverted", "DEEP_RESOURCE_BOMBS": "plenty",
                               "MINE_HOLDS_MIN_FLOOR": 0, "STAR_CHASE_FROM_FLOOR": 48}}
        self._write(document)
        self.assertIsNotNone(settings_migration.migrate_file(self.root))
        rewritten = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(rewritten, {"stars": {"STAR_CHASE_FROM_FLOOR": 48},
                                     "mine_holds": {"MINE_HOLDS_MIN_FLOOR": 90}})
        self._settled()
        self.assertEqual(len(self._backups()), 1)


class RetiredKeysSeedTheStoreTest(unittest.TestCase):
    """The retired keys are gone from the settings module before the strategy
    store migrates, so the seeding must read them from the saved document."""

    def setUp(self):
        isolate_temp(self, "settings-seed-")
        import config.app_state  # noqa: F401  (strategy reads state.workflows)
        from features import workflows
        from features.policy import strategy
        self.strategy = strategy
        self.workflows = workflows
        self._tmp = tempfile.TemporaryDirectory(prefix="settings-seed-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config" / "user_settings.json"
        self.warnings = []
        from unittest import mock
        for patcher in (
                mock.patch.object(strategy, "BASE_DIR", self.root),
                mock.patch.object(strategy, "_fallback_section", None),
                mock.patch.object(strategy, "_warn", self.warnings.append),
                mock.patch.object(strategy, "_log_change", lambda record: None),
                mock.patch.object(workflows, "saved_auto_raw", lambda: {}),
                mock.patch.object(workflows, "apply_policy_switch",
                                  lambda *args, **kwargs: None)):
            patcher.start()
            self.addCleanup(patcher.stop)
        strategy._invalidate_store()
        self.addCleanup(strategy._invalidate_store)

    def test_a_retired_contract_plan_and_challenge_switch_survive(self):
        document = {
            "floors": {
                "FLOOR_PRIORITY": "pets",
                "CONTRACT_PLAN": "deep",
                "CRAFT_BUY_UPGRADES": False,
                "BUY_ALL_PASSES": 2,
                "SELL_SURPLUS": True,
                "PRESTIGE_TRANSMUTER": True,
                "PETS_PRESTIGE_LEVEL": 140,
                "PRESTIGE_TARGET_LEVEL": 50,
            },
        }
        self.path.write_text(json.dumps(document), encoding="utf-8")
        self.strategy.ensure_store(self.root)
        record = self.strategy.current()
        self.assertEqual(record.name, "deep")       # auto-prestige is off in this file
        # The saved FLOOR_PRIORITY pets, as its parameters (S3b).
        self.assertTrue(record.star_after_climb)
        self.assertTrue(record.buy.buy_all_unlimited)
        self.assertEqual(record.prestige.at_level, 140)
        self.assertFalse(record.buy.upgrades)
        self.assertEqual(record.buy.contracts, "deep")
        self.assertEqual(record.buy.buy_all_passes, 2)
        self.assertTrue(record.buy.sell_surplus)
        self.assertEqual(record.buy.before_prestige, ("transmuter",))
        self.assertTrue(record.chain.always_running)   # challenge: no buying
        # Retired keys are read from the raw document into the store, which is
        # saved; only then do they leave the file (S4), with a backup.
        rewritten = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertNotIn("floors", rewritten)
        self.assertEqual(rewritten["strategy"]["version"], strategies.STORE_VERSION)
        backups = list(self.path.parent.glob("user_settings.json.phase6-*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads(backups[0].read_text(encoding="utf-8"))["floors"],
                         document["floors"])
        # The next start reads the same record from the store alone.
        self.strategy._invalidate_store()
        self.strategy.ensure_store(self.root)
        self.assertEqual(self.strategy.current(), record)

    def test_a_file_with_the_new_sections_only_seeds_nothing_old(self):
        document = {"account": {"veins_unlocked_to": 48},
                    "stars": {"STAR_CHASE_FROM_FLOOR": 40}}
        self.path.write_text(json.dumps(document), encoding="utf-8")
        self.strategy.ensure_store(self.root)
        record = self.strategy.current()
        self.assertEqual(record.buy.contracts, "prestige")
        self.assertTrue(record.buy.upgrades)
        self.assertFalse(record.buy.sell_surplus)
        rewritten = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(rewritten["account"], {"veins_unlocked_to": 48})
        self.assertEqual(rewritten["stars"], {"STAR_CHASE_FROM_FLOOR": 40})


if __name__ == "__main__":
    unittest.main()
