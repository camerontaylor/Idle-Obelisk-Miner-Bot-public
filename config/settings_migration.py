"""Phase 6 settings migration (docs/archive/ARCHITECTURE_IMPLEMENTATION_PLAN.md section 9).

One list of moved keys and one list of retired keys, so the registry, the
loader and the tests cannot drift apart. The mapping is applied in memory on
every load (``config.user_overrides.normalize_user_settings``); the old file is
rewritten, once, by ``migrate_file`` after ``features.policy.strategy.
ensure_store`` has seeded the strategy store from those values. Without that
order a retired value (``CHAIN_RUN_FLOOR``, for example) would be deleted
before the store could read it.

The backup keeps the exact pre-migration document next to the settings file:
``user_settings.json.phase6-YYYYmmddTHHMMSS.bak``. Since phase S4 of
docs/SIMPLIFY_PLAN.md (old R12) the rewrite removes the moved and retired keys
from the file as well, so the file holds only names this build reads. A build
from before the change that is started on the rewritten file finds none of its
old keys: a rollback past this point needs the backup. Re-running is a no-op:
a file without old keys is not backed up again or rewritten.

``migrate_file(drop=False)`` is the earlier behaviour (new names added, old
keys left in place). The caller uses it while the strategy store is not safely
saved, because the store is seeded from some of the retired keys.
"""
from datetime import datetime
from pathlib import Path
import shutil

from config import registry
from config.json_store import atomic_write_json, document_lock, read_json

# (old section, old key) -> (new section, new key). The value is unchanged.
MOVED = {
    ("floors", "AUTO_RESUME_PAUSE_MIN"): ("operation", "AUTO_RESUME_PAUSE_MIN"),
    ("floors", "HAPPYBOT_EXP_FLOOR"): ("prestige", "HAPPYBOT_EXP_FLOOR"),
    ("floors", "HAPPYBOT_EXP_EXCESS_FLOOR"): ("prestige", "HAPPYBOT_EXP_EXCESS_FLOOR"),
    ("floors", "PRESTIGE_HOLD_MAX_MIN"): ("prestige", "PRESTIGE_HOLD_MAX_MIN"),
    ("floors", "PRESTIGE_HOLD_XP_FRACTION"): ("prestige", "PRESTIGE_HOLD_XP_FRACTION"),
    ("floors", "EXP_BUFF_AUTOFIRE"): ("prestige", "EXP_BUFF_AUTOFIRE"),
    ("floors", "EXP_GAIN_TARGET"): ("prestige", "EXP_GAIN_TARGET"),
    ("floors", "FLOOR_PANEL_READ"): ("operation", "FLOOR_PANEL_READ"),
    ("floors", "STAR_CHASE_FROM_FLOOR"): ("stars", "STAR_CHASE_FROM_FLOOR"),
    ("floors", "STAR_MAX_FLOOR"): ("account", "veins_unlocked_to"),
    ("floors", "VEINMORPH_MIN_FLOOR"): ("stars", "VEINMORPH_MIN_FLOOR"),
    ("floors", "STAR_EXP_MIN_FLOOR"): ("stars", "STAR_EXP_MIN_FLOOR"),
    ("floors", "SUIT_SWITCH"): ("tuning", "SUIT_SWITCH"),
    ("floors", "DEEP_RESOURCE_BOMBS"): ("bombs", "DEEP_RESOURCE_BOMBS"),
    ("floors", "EXP_MIN_FLOOR"): ("bombs", "EXP_MIN_FLOOR"),
    ("floors", "MINE_HOLDS"): ("mine_holds", "MINE_HOLDS"),
    ("floors", "MINE_HOLDS_MIN_FLOOR"): ("mine_holds", "MINE_HOLDS_MIN_FLOOR"),
    ("floors", "MINE_HOLDS_MS"): ("mine_holds", "MINE_HOLDS_MS"),
    ("floors", "MINE_HOLDS_BOMB_MIN"): ("mine_holds", "MINE_HOLDS_BOMB_MIN"),
    ("floors", "TRANSMUTE_HOLD"): ("transmute_hold", "TRANSMUTE_HOLD"),
    ("floors", "TRANSMUTE_HOLD_BANDS"): ("transmute_hold", "TRANSMUTE_HOLD_BANDS"),
    ("floors", "TRANSMUTE_HOLD_HAND_BOMB"): ("transmute_hold", "TRANSMUTE_HOLD_HAND_BOMB"),
    ("floors", "TRANSMUTE_HOLD_HAND_TIMING"): ("transmute_hold", "TRANSMUTE_HOLD_HAND_TIMING"),
    ("floors", "TRANSMUTE_HOLD_HAND_EVERY_MS"): ("transmute_hold", "TRANSMUTE_HOLD_HAND_EVERY_MS"),
    ("floors", "TRANSMUTE_HOLD_HAND_PRESS_MS"): ("transmute_hold", "TRANSMUTE_HOLD_HAND_PRESS_MS"),
    ("floors", "TRANSMUTE_HOLD_PHASE_OFFSET_MS"): ("transmute_hold", "TRANSMUTE_HOLD_PHASE_OFFSET_MS"),
    ("floors", "TRANSMUTE_HOLD_PHASE_LATENCY_MS"): ("transmute_hold", "TRANSMUTE_HOLD_PHASE_LATENCY_MS"),
    ("floors", "OVERLAY_GUARD"): ("tuning", "OVERLAY_GUARD"),
    ("floors", "TRANSMUTE_HOLD_FORCE"): ("transmute_hold", "TRANSMUTE_HOLD_FORCE"),
    ("floors", "TRANSMUTE_HOLD_MIN_FLOOR"): ("transmute_hold", "TRANSMUTE_HOLD_MIN_FLOOR"),
    ("floors", "TRANSMUTE_HOLD_CYCLE_MS"): ("transmute_hold", "TRANSMUTE_HOLD_CYCLE_MS"),
    ("floors", "TRANSMUTE_HOLD_MINE_MS"): ("transmute_hold", "TRANSMUTE_HOLD_MINE_MS"),
    ("bombs", "BOMB_EXCESS"): ("stocks", "stocks.excess"),
    ("bombs", "BOMB_EXCESS_RANGE"): ("stocks", "stocks.band"),
    # S6 (2026-12-30): the floor Auto guard settings lived in the Smart Craft
    # section, which the retired worker owned; they belong to Operation now.
    ("smart_craft", "FLOOR_AUTO_GUARD"): ("operation", "FLOOR_AUTO_GUARD"),
    ("smart_craft", "FLOOR_AUTO_CHECK_INTERVAL_S"): ("operation", "FLOOR_AUTO_CHECK_INTERVAL_S"),
}

# Removed after the strategy store has read them (phase 2 / 4c / 4d keys). The
# migration seed is in features.policy.strategy; this file only deletes them.
RETIRED = {
    ("floors", "FLOOR_PRIORITY"),
    ("floors", "PETS_PRESTIGE_LEVEL"),
    ("floors", "HAPPYBOT_PRESTIGE_LEVEL"),
    ("floors", "PRESTIGE_TARGET_LEVEL"),
    ("floors", "PRESTIGE_MAX_LEVEL"),
    ("floors", "CRAFT_BUY_UPGRADES"),
    ("floors", "BUY_ALL_PASSES"),
    ("floors", "SELL_SURPLUS"),
    ("floors", "CONTRACT_PLAN"),
    ("floors", "PRESTIGE_TRANSMUTER"),
    ("floors", "GRAINBOW_CHAIN_SUIT"),
    ("floors", "GRAINBOW_CHAIN_SUIT_RESTORE"),
    ("floors", "CHAIN_RUN_FLOOR"),
    ("floors", "DRONE_PAUSE_BELOW_FLOOR"),
    ("tuning", "SUIT_SWAP_MIN_INTERVAL_S"),
    # Owner 2026-12-16: replaced by GAME_SPEED (period = 1250 ms / speed).
    ("floors", "TRANSMUTE_HOLD_PHASE_PERIOD_MS"),
    ("transmute_hold", "TRANSMUTE_HOLD_PHASE_PERIOD_MS"),
    # 2026-12-30: the "long" hold mode went on 2026-12-16 and nothing read
    # this cap since (docs/SIMPLIFY_PLAN.md S0).
    ("floors", "TRANSMUTE_HOLD_MAX_S"),
    ("transmute_hold", "TRANSMUTE_HOLD_MAX_S"),
    # PR 1 (2026-12-22): the frame loop removed the star stream mode and the
    # burst worker's settle setting.
    ("star_stream", "STAR_STREAM_MODE"),
    ("star_catcher", "STAR_CATCHER_SETTLE_S"),
    # PR 3 (2026-12-22): the watch list replaced the watcher tick interval;
    # the frame loop has one fixed period.
    ("star_catcher", "STAR_CATCHER_INTERVAL_S"),
    # PR 3: the freebie_gauge watcher has its cadence in the watch list (10 s).
    ("freebies", "FREEBIES_GAUGE_EVERY_S"),
    # PR 5: worker timing, retries, switches and the template fallback became
    # workflow triggers and one colour guard.
    ("startup_defaults", "FOUNDERS_ENABLED"),
    ("founders", "FOUNDERS_ENABLED"),
    ("founders", "FOUNDERS_CHECK_INTERVAL_S"),
    ("founders", "FOUNDERS_CHECK_INTERVAL_S_FIRST"),
    ("founders", "FOUNDERS_CHECK_INTERVAL_S_SLOW"),
    ("founders", "FOUNDERS_BUSY_RETRY_S"),
    ("founders", "FOUNDERS_TEMPLATE"),
    ("founders", "FOUNDERS_MATCH_THRESHOLD"),
    ("founders", "FOUNDERS_SCREEN_REUSE_AGE_S"),
    ("founders", "FOUNDERS_LOG_LEVEL_BUSY"),
    ("startup_defaults", "lootbug_enabled"),
    ("lootbug", "LOOTBUG_CHECK_INTERVAL_S"),
    ("lootbug", "LOOTBUG_INTERVAL_VARIANCE_PCT"),
    ("lootbug", "LOOTBUG_BUSY_RETRY_S"),
    ("lootbug", "LOOTBUG_LOCK_WAIT_S"),
    ("lootbug", "LOOTBUG_SCREEN_REUSE_AGE_S"),
    ("lootbug", "LOOTBUG_SHARED_SCREEN_SLOT"),
    ("lootbug", "LOOTBUG_OWN_SCREEN_SLOT"),
    ("lootbug", "LOOTBUG_TRIGGER_FOUNDERS_ON_BUY_FAILURE"),
    ("lootbug", "LOOTBUG_FOUNDERS_LOOKAHEAD_S"),
    ("startup_defaults", "freebies_enabled"),
    ("freebies", "FREEBIES_CHECK_INTERVAL_S"),
    ("freebies", "FREEBIES_CHECK_INTERVAL_S_FIRST"),
    ("freebies", "FREEBIES_CHECK_INTERVAL_S_SLOW"),
    ("freebies", "FREEBIES_SAFETY_INTERVAL_S"),
    # P3-7: dead Freebies template constants and the legacy detection ROI.
    ("freebies", "FREEBIES_FULL_TEMPLATE"),
    ("freebies", "FREEBIES_FULL2_TEMPLATE"),
    ("freebies", "FREEBIES_CLAIM_TEMPLATE"),
    ("freebies", "FREEBIES_DETECT_ROI"),
    ("startup_defaults", "NOTICES_ENABLED"),
    ("notices", "NOTICES_CHECK_INTERVAL_S"),
    ("notices", "NOTICES_INTERVAL_VARIANCE_PCT"),
    ("notices", "NOTICES_RETRY_S"),
    # PR 4 (2026-12-22): game running, level and floor read the frame loop;
    # their slot lists, cache ages and own slots are gone.
    ("running_detection", "RUNNING_CHECK_CACHE_AGE_S"),
    ("running_detection", "RUNNING_ACCEPT_SLOTS"),
    ("detect_level", "DETECT_LEVEL_INTERVAL_S"),
    ("detect_level", "DETECT_LEVEL_CACHE_MAX_AGE_S"),
    ("detect_level", "DETECT_LEVEL_OWN_SCREEN_SLOT"),
    ("detect_level", "DETECT_LEVEL_ACCEPT_SLOTS"),
    ("detect_floor", "DETECT_FLOOR_CACHE_MAX_AGE_S"),
    ("detect_floor", "DETECT_FLOOR_ACCEPT_SLOTS"),
    # PR 1 of docs/COMBO_ROWS_PLAN.md (owner 2026-12-27): Grainbow hunting and the
    # farm pulse are gone, with the settings only they read.
    ("bombs", "BOMB_GRAINBOW_MAX_FLOOR"),
    ("bombs", "BOMB_GRAINBOW_PAUSE_MODE"),
    ("bombs", "BOMB_GRAINBOW_FROZEN_PX"),
    ("bombs", "BOMB_FARM_PULSE"),
    # PR 5 of docs/COMBO_ROWS_PLAN.md (2026-12-30): the old bomb rules, the suit
    # protocols and the other hold modes are gone, with the settings only they
    # read. The combo rows (Home card "Bombs & drones") decide instead. The old
    # `floors` names of the ones that had moved are listed too, so a file from
    # before phase 6 loses them in the same load.
    ("stocks", "stocks.excess_overrides"),
    ("bombs", "BOMB_EXCESS_OVERRIDES"),
    ("bombs", "BOMB_DESTRUCT_ON"),
    ("bombs", "BOMB_DESTRUCT_FLOOR"),
    ("bombs", "DEEP_RESOURCE_BOMBS"),
    ("bombs", "PLENTY_FIRST"),
    ("bombs", "EXP_MIN_FLOOR"),
    ("prestige", "HAPPYBOT_EXP_FLOOR"),
    ("prestige", "HAPPYBOT_EXP_EXCESS_FLOOR"),
    ("prestige", "EXP_BUFF_AUTOFIRE"),
    ("stars", "VEINMORPH_MIN_FLOOR"),
    ("stars", "STAR_EXP_MIN_FLOOR"),
    ("tuning", "SUIT_SWITCH"),
    ("tuning", "SUIT_PROTOCOL_ACTUATE"),
    ("tuning", "COMBO_ROWS_ACTUATE"),
    ("mine_holds", "MINE_HOLDS_BOMB_MIN"),
    ("transmute_hold", "TRANSMUTE_HOLD"),
    ("transmute_hold", "TRANSMUTE_HOLD_BANDS"),
    ("transmute_hold", "TRANSMUTE_HOLD_HAND_BOMB"),
    ("transmute_hold", "TRANSMUTE_HOLD_HAND_TIMING"),
    ("transmute_hold", "TRANSMUTE_HOLD_HAND_EVERY_MS"),
    ("transmute_hold", "TRANSMUTE_HOLD_PHASE_OFFSET_MS"),
    ("transmute_hold", "TRANSMUTE_HOLD_FORCE"),
    ("transmute_hold", "TRANSMUTE_HOLD_MIN_FLOOR"),
    ("transmute_hold", "TRANSMUTE_HOLD_MAX_S"),
    ("transmute_hold", "TRANSMUTE_HOLD_CLICKS"),
    ("transmute_hold", "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR"),
    ("transmute_hold", "TRANSMUTE_HOLD_CYCLE_MS"),
    ("transmute_hold", "TRANSMUTE_HOLD_MINE_MS"),
    # Phase S4 of docs/SIMPLIFY_PLAN.md (2026-12-30). One log level per
    # component: the per-event levels are gone (LOOTBUG_LOG_LEVEL_BUSY had no
    # reader at all). A saved value is dropped, not carried to the component's
    # level: two or four saved levels have no single right answer.
    ("lootbug", "LOOTBUG_LOG_LEVEL_DETECT"),
    ("lootbug", "LOOTBUG_LOG_LEVEL_CLICK"),
    ("lootbug", "LOOTBUG_LOG_LEVEL_BUSY"),
    ("lootbug", "LOOTBUG_LOG_LEVEL_BONUS"),
    ("founders", "FOUNDERS_LOG_LEVEL_CLICK"),
    ("freebies", "FREEBIES_LOG_LEVEL_CLAIMED"),
    ("workflows", "WORKFLOWS_LOG_LEVEL_STEP"),
    ("workflows", "WORKFLOWS_LOG_LEVEL_BUSY"),
    # S4: no shipped workflow jumps to a contract's floor; the condition that
    # read the setting stays loadable and is never true.
    ("floors", "CONTRACT_FLOOR_FOLLOW"),
    ("contracts", "CONTRACT_FLOOR_FOLLOW"),
    # S3b: the hold floor is a strategy field (`activities.hold.floor`). The
    # strategy store reads the saved value from the raw file before this drop
    # (features.policy.strategy._seed_hold_floor, store version 9).
    ("floors", "DEEP_HOLD_FLOOR"),
    ("mine_holds", "DEEP_HOLD_FLOOR"),
    # S6 (2026-12-30, docs/SIMPLIFY_PLAN.md section 6, owner: "Retire smart craft"):
    # the worker is gone with every setting it read. The digit reader and the
    # floor Auto guard that remain use fixed defaults (features/screen_readers.py).
    ("startup_defaults", "SMART_CRAFT_ENABLED"),
    ("smart_craft", "SMART_CRAFT_INTERVAL_S"),
    ("smart_craft", "SMART_CRAFT_BUSY_RETRY_S"),
    ("smart_craft", "SMART_CRAFT_BUY_UPGRADES"),
    ("smart_craft", "SMART_CRAFT_BUY_GOLD_UPGRADES"),
    ("smart_craft", "SMART_CRAFT_MAX_BUYS"),
    ("smart_craft", "SMART_CRAFT_MAX_ROUNDS"),
    ("smart_craft", "SMART_CRAFT_USE_5X"),
    ("smart_craft", "SMART_CRAFT_CRAFT_TARGET"),
    ("smart_craft", "SMART_CRAFT_YIELD"),
    ("smart_craft", "SMART_CRAFT_YIELD_PRIORITY"),
    ("smart_craft", "SMART_CRAFT_YIELD_MIN_WAIT_S"),
    ("smart_craft", "SMART_CRAFT_WORKSHOP"),
    ("smart_craft", "SMART_CRAFT_FLOOR_TRIPS"),
    ("smart_craft", "SMART_CRAFT_FLOOR_TRIP_S"),
    ("smart_craft", "SMART_CRAFT_SELL_SURPLUS_ORE"),
    ("smart_craft", "SMART_CRAFT_MAX_PRESSES_PER_BAR"),
    ("smart_craft", "SMART_CRAFT_MAX_BATCH"),
    ("smart_craft", "SMART_CRAFT_MAX_SCROLL_PAGES"),
    ("smart_craft", "SMART_CRAFT_SCROLL_PX"),
    ("smart_craft", "SMART_CRAFT_SCROLL_MS"),
    ("smart_craft", "SMART_CRAFT_UI_DELAY_S"),
    ("smart_craft", "SMART_CRAFT_SCROLL_SETTLE_S"),
    ("smart_craft", "SMART_CRAFT_CRAFT_TAP_GAP_S"),
    ("smart_craft", "SMART_CRAFT_TIMING_SCALE"),
    ("smart_craft", "SMART_CRAFT_TIMING_LOG"),
    ("smart_craft", "SMART_CRAFT_LIST_ROI"),
    ("smart_craft", "SMART_CRAFT_ICON_THRESHOLD"),
    ("smart_craft", "SMART_CRAFT_BUTTON_THRESHOLD"),
    ("smart_craft", "SMART_CRAFT_GLYPH_MAX_RATIO"),
    ("smart_craft", "SMART_CRAFT_TAP_JITTER_PX"),
    ("smart_craft", "SMART_CRAFT_LOG_LEVEL"),
    # Owner 2026-12-30: one tag list, STAR_PRIORITY, replaces both
    # (docs/STAR_PRIORITY.md); _star_priority below carries the saved choice.
    ("stars", "STAR_PREFER_ZONE"),
    ("stars", "STAR_SIGN"),
}

# Old (section, key) pairs that MOVED sends to a key retired above. The move
# is skipped for them, so the value is dropped where it stands instead of
# being carried to a section that no longer has the key.
MOVED = {old: new for old, new in MOVED.items() if new not in RETIRED}
# The items worker became the workflow `items` (2026-12-31): its cadence is
# the workflow's `every_s` trigger.
RETIRED |= {("items", "ITEMS_CHECK_INTERVAL_S")}
# The trial switch of S5b (2026-12-31): the floor check always switches its
# controls from the one Decision now.
RETIRED |= {("operation", "FLOOR_CHECK_USES_DECISION")}
# Owner 2026-12-31: the pulse follows the calculated auto-fire period, one tap
# per tick; a fixed interval halved it once the game speed had grown.
RETIRED |= {("floors", "TRANSMUTE_HOLD_TAP_EVERY_MS"), ("transmute_hold", "TRANSMUTE_HOLD_TAP_EVERY_MS")}
RETIRED |= {
    ("floors", "STAR_PREFER_ZONE"), ("floors", "STAR_SIGN"),
    ("floors", "HAPPYBOT_EXP_FLOOR"), ("floors", "HAPPYBOT_EXP_EXCESS_FLOOR"),
    ("floors", "EXP_BUFF_AUTOFIRE"), ("floors", "VEINMORPH_MIN_FLOOR"),
    ("floors", "STAR_EXP_MIN_FLOOR"), ("floors", "SUIT_SWITCH"),
    ("floors", "DEEP_RESOURCE_BOMBS"), ("floors", "EXP_MIN_FLOOR"),
    ("floors", "MINE_HOLDS_BOMB_MIN"), ("floors", "TRANSMUTE_HOLD"),
    ("floors", "TRANSMUTE_HOLD_BANDS"), ("floors", "TRANSMUTE_HOLD_HAND_BOMB"),
    ("floors", "TRANSMUTE_HOLD_HAND_TIMING"), ("floors", "TRANSMUTE_HOLD_HAND_EVERY_MS"),
    ("floors", "TRANSMUTE_HOLD_PHASE_OFFSET_MS"), ("floors", "TRANSMUTE_HOLD_FORCE"),
    ("floors", "TRANSMUTE_HOLD_MIN_FLOOR"), ("floors", "TRANSMUTE_HOLD_MAX_S"),
    ("floors", "TRANSMUTE_HOLD_CYCLE_MS"), ("floors", "TRANSMUTE_HOLD_MINE_MS"),
}

# MINE_HOLDS_MIN_FLOOR 0 meant "from BOMB_DESTRUCT_FLOOR" until that setting
# went (PR 5 of docs/COMBO_ROWS_PLAN.md). The floor is now always the mine
# holds' own number: a saved 0 becomes the saved destruct floor, or its
# default of the time when the file never named one.
OLD_DESTRUCT_FLOOR_DEFAULT = 90


def _mine_holds_floor(result):
    """Rewrite a saved MINE_HOLDS_MIN_FLOOR of 0 in `result`. True when it did."""
    holds = result.get("mine_holds")
    if not isinstance(holds, dict) or holds.get("MINE_HOLDS_MIN_FLOOR") != 0 \
            or isinstance(holds.get("MINE_HOLDS_MIN_FLOOR"), bool):
        return False
    bombs = result.get("bombs") if isinstance(result.get("bombs"), dict) else {}
    floor = bombs.get("BOMB_DESTRUCT_FLOOR")
    if isinstance(floor, bool) or not isinstance(floor, int) or not 1 <= floor <= 1000:
        floor = OLD_DESTRUCT_FLOOR_DEFAULT
    holds["MINE_HOLDS_MIN_FLOOR"] = floor
    return True


# STAR_PREFER_ZONE choices that were not one tag of today's list. roman_or_w2w1
# was "the deepest star floor 79 or deeper, then the deepest 66 or shallower":
# the zones of those floors, deepest first, are the same order.
LEGACY_STAR_ZONES = {
    "auto": ("target_veins",),
    "virtual+cloud": ("cloud", "virtual"),
    "valley+stone": ("valley", "stone"),
    "stone_lowest": ("stone", "shallowest"),
    "stone_2_7": ("stone",),
    "stone_2_6": ("stone",),
    "roman_or_w2w1": ("neon", "warfront", "industrial", "roman",
                      "jungle", "valley", "beach", "deepsea", "w1"),
}


def star_priority_from_legacy(zone, sign):
    """The STAR_PRIORITY tag list for a saved STAR_PREFER_ZONE and STAR_SIGN
    (either may be None: its default of the time, "auto" and "any"). The sign
    came before the zone, so it is the first tag."""
    zone = zone.strip().lower() if isinstance(zone, str) and zone.strip() else "auto"
    sign = sign.strip().lower() if isinstance(sign, str) else "any"
    known = registry.by_key("STAR_PRIORITY").tags
    tags = [sign] if sign in known else []
    # An old value this build does not know is left out, not carried: one bad
    # tag would fail the validation of the whole file.
    tags += [tag for tag in LEGACY_STAR_ZONES.get(zone, (zone,)) if tag in known and tag not in tags]
    return tags


def _star_priority(result):
    """Add stars.STAR_PRIORITY to `result` from a saved STAR_PREFER_ZONE /
    STAR_SIGN (section stars, or floors from before phase 6), unless it is
    saved already. True when it did. The old keys are RETIRED rows."""
    stars = result.get("stars") if isinstance(result.get("stars"), dict) else {}
    floors = result.get("floors") if isinstance(result.get("floors"), dict) else {}
    old = {key: stars.get(key, floors.get(key)) for key in ("STAR_PREFER_ZONE", "STAR_SIGN")}
    if "STAR_PRIORITY" in stars or all(value is None for value in old.values()):
        return False
    result["stars"] = {**stars, "STAR_PRIORITY": star_priority_from_legacy(old["STAR_PREFER_ZONE"],
                                                                         old["STAR_SIGN"])}
    return True


def migrate_sections(document, keep_legacy=False):
    """(new document, changed) with every moved key renamed and, by default,
    every retired key dropped. A value already present under the new name wins;
    the input is not modified.

    ``keep_legacy`` leaves the old keys in the result and only adds the new
    names (``migrate_file(drop=False)``). The in-memory loader and the normal
    file rewrite use the default and remove the old keys.
    """
    if not isinstance(document, dict):
        return document, False
    result = {section: (dict(values) if isinstance(values, dict) else values)
              for section, values in document.items()}
    changed = False
    for (section, key), (new_section, new_key) in MOVED.items():
        values = result.get(section)
        if not isinstance(values, dict) or key not in values:
            continue
        value = values.pop(key) if not keep_legacy else values[key]
        target = result.get(new_section)
        if not isinstance(target, dict):
            target = {}
        added = new_key not in target
        if added:
            target[new_key] = value
        # The old stock model started a bomb at the band (`Stocks.start = band`);
        # keep that exact rule when the band moves, unless the new key exists.
        if (section, key) == ("bombs", "BOMB_EXCESS_RANGE") and "stocks.start" not in target:
            target["stocks.start"] = value
            added = True
        result[new_section] = target
        if added:
            changed = True
        if not keep_legacy:
            changed = True
            if not values:
                result.pop(section, None)
            else:
                result[section] = values
    # Before the retired keys go: this one reads a value among them.
    if _mine_holds_floor(result):
        changed = True
    if _star_priority(result):
        changed = True
    for section, key in RETIRED:
        values = result.get(section)
        if not isinstance(values, dict) or key not in values:
            continue
        if not keep_legacy:
            values.pop(key)
            changed = True
            if not values:
                result.pop(section, None)
            else:
                result[section] = values
    return result, changed


def _backup_path(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    candidate = path.with_name(f"{path.name}.phase6-{stamp}.bak")
    counter = 1
    while candidate.exists():
        candidate = path.with_name(f"{path.name}.phase6-{stamp}-{counter}.bak")
        counter += 1
    return candidate


def migrate_file(base_dir: Path, drop: bool = True):
    """Back up and rewrite config/user_settings.json once.

    With ``drop`` (the default) the moved and retired keys leave the file; the
    backup is then the only copy of them. Without it the new names are added
    and the old keys stay, for a start on which the strategy store could not
    be saved.

    Returns the backup path when the file changed, else None. Never raises for
    an unreadable document (the caller keeps its in-memory migration); a failed
    write propagates, because a half-migrated file is worse than a retry at the
    next start.
    """
    path = Path(base_dir) / "config" / "user_settings.json"
    if not path.exists():
        return None
    try:
        raw = read_json(path)
    except (OSError, ValueError):
        # A malformed file is not ours to rewrite; load_user_settings already
        # warned and the in-memory migration still runs.
        return None
    clean, changed = migrate_sections(raw, keep_legacy=not drop)
    if not changed:
        return None
    with document_lock():
        # Re-read under the lock: another process may have migrated or saved
        # between the read above and this write.
        try:
            raw = read_json(path)
        except (OSError, ValueError):
            return None
        clean, changed = migrate_sections(raw, keep_legacy=not drop)
        if not changed:
            return None
        backup = _backup_path(path)
        shutil.copy2(path, backup)
        atomic_write_json(path, clean)
    return backup
