# web/config_api.py - Configuration API routes
"""
/api/config/* endpoints for settings and workflows.
"""
import threading
from pathlib import Path

from flask import Blueprint, request, jsonify
from config import registry
from config.user_overrides import dropped_settings, normalize_user_settings, salvage_user_settings
from config.settings_migration import MOVED
from config.validation import validate_workflows
from config.json_store import atomic_write_json, document_lock, read_json
from werkzeug.exceptions import BadRequest, UnsupportedMediaType

BASE_DIR = Path(__file__).resolve().parent.parent

config_bp = Blueprint("config_api", __name__)

# Serialises every read-modify-write of user_settings.json (Flask serves requests on threads).
_settings_file_lock = threading.Lock()


def _push_log(msg):
    from web.app import push_log
    push_log(msg)


def settings_defaults():
    """Current values per section from the settings module (before user overrides)."""
    from config import settings as s
    defaults = {
        "tapping": {
            "TAP_HUMANIZE_ENABLED": s.TAP_HUMANIZE_ENABLED,
            "TAP_HOLD_MS": s.TAP_HOLD_MS,
            "TAP_HOLD_VARIANCE_PCT": s.TAP_HOLD_VARIANCE_PCT,
            "TAP_JITTER_PX": s.TAP_JITTER_PX,
            "INPUT_METHOD": getattr(s, "INPUT_METHOD", "adb"),
            "INPUT_MIN_GAP_MS": getattr(s, "INPUT_MIN_GAP_MS", 40),
        },
        "adb": {
            "DEVICE": s.DEVICE,
            "ADB_AUTO_CONNECT": s.ADB_AUTO_CONNECT,
            "ADB_CONNECT_TIMEOUT": s.ADB_CONNECT_TIMEOUT,
            "ADB_MAX_RETRIES": s.ADB_MAX_RETRIES,
            "ADB_SCAN_PORTS": s.ADB_SCAN_PORTS,
            "EMULATOR_GRPC_DISCOVERY_FILE": getattr(s, "EMULATOR_GRPC_DISCOVERY_FILE", ""),
        },
        "startup_defaults": {
            "gem_statistics_enabled": s.GEM_STATISTICS_ENABLED_DEFAULT,
            "screenshot_visible": s.SCREENSHOT_VISIBLE_DEFAULT,
            "freebies_enabled": getattr(s, "FREEBIES_ENABLED_DEFAULT", True),
            "lootbug_enabled": getattr(s, "LOOTBUG_ENABLED_DEFAULT", False),
            "FOUNDERS_ENABLED": s.FOUNDERS_ENABLED,
            "NOTICES_ENABLED": s.NOTICES_ENABLED,
            "SMART_CRAFT_ENABLED": s.SMART_CRAFT_ENABLED,
            "detect_level_enabled": getattr(s, "DETECT_LEVEL_ENABLED", True),
            "detect_floor_enabled": getattr(s, "DETECT_FLOOR_ENABLED", True),
            "STAR_CATCHER_ENABLED": s.STAR_CATCHER_ENABLED,
        },
        "detect_level": {
            "DETECT_LEVEL_ROI": list(getattr(s, "DETECT_LEVEL_ROI", (0, 61, 60, 89))),
            "DETECT_LEVEL_INTERVAL_S": getattr(s, "DETECT_LEVEL_INTERVAL_S", 60.0),
            "DETECT_LEVEL_THRESHOLD": getattr(s, "DETECT_LEVEL_THRESHOLD", 0.85),
            "DETECT_LEVEL_CACHE_MAX_AGE_S": getattr(s, "DETECT_LEVEL_CACHE_MAX_AGE_S", 15.0),
            "DETECT_LEVEL_NMS_MIN_DX_PX": getattr(s, "DETECT_LEVEL_NMS_MIN_DX_PX", 8),
            "DETECT_LEVEL_LOG_LEVEL": getattr(s, "DETECT_LEVEL_LOG_LEVEL", "FULL"),
        },
        "detect_floor": {
            "DETECT_FLOOR_ROI": list(getattr(s, "DETECT_FLOOR_ROI", (150, 250, 790, 1040))),
            "DETECT_FLOOR_INTERVAL_S": getattr(s, "DETECT_FLOOR_INTERVAL_S", 10.0),
            "DETECT_FLOOR_MAX_DIST": getattr(s, "DETECT_FLOOR_MAX_DIST", 0.35),
            "DETECT_FLOOR_MARGIN": getattr(s, "DETECT_FLOOR_MARGIN", 0.05),
            "DETECT_FLOOR_CACHE_MAX_AGE_S": getattr(s, "DETECT_FLOOR_CACHE_MAX_AGE_S", 10.0),
            "DETECT_FLOOR_LEARN": getattr(s, "DETECT_FLOOR_LEARN", True),
            "DETECT_FLOOR_LOG_LEVEL": getattr(s, "DETECT_FLOOR_LOG_LEVEL", "TXT"),
        },
        "workflows": {
            "WF_INTERVAL_VARIANCE_PCT": getattr(s, "WF_INTERVAL_VARIANCE_PCT", 15.0),
            "WORKFLOWS_TAP_JITTER_PX": getattr(s, "WORKFLOWS_TAP_JITTER_PX", 4),
            "WORKFLOWS_SCREEN_REUSE_AGE_S": getattr(s, "WORKFLOWS_SCREEN_REUSE_AGE_S", 2.0),
            "WORKFLOWS_BUSY_RETRY_S": getattr(s, "WORKFLOWS_BUSY_RETRY_S", 10.0),
            "WORKFLOWS_MAX_IF_DEPTH": getattr(s, "WORKFLOWS_MAX_IF_DEPTH", 3),
            "WORKFLOWS_LOG_LEVEL": getattr(s, "WORKFLOWS_LOG_LEVEL", "FULL"),
            "WORKFLOWS_LOG_LEVEL_STEP": getattr(s, "WORKFLOWS_LOG_LEVEL_STEP", "FULL"),
            "WORKFLOWS_LOG_LEVEL_BUSY": getattr(s, "WORKFLOWS_LOG_LEVEL_BUSY", "FULL"),
        },
        "running_detection": {
            "RUNNING_ROI": list(s.RUNNING_ROI),
            "RUNNING_MATCH_THRESHOLD": s.RUNNING_MATCH_THRESHOLD,
            "RUNNING_CHECK_CACHE_AGE_S": s.RUNNING_CHECK_CACHE_AGE_S,
            "RUNNING_LOG_LEVEL": s.RUNNING_LOG_LEVEL,
        },
        "freebies": {
            "FREEBIES_CHECK_INTERVAL_S_FIRST": s.FREEBIES_CHECK_INTERVAL_S_FIRST,
            "FREEBIES_CHECK_INTERVAL_S_SLOW": s.FREEBIES_CHECK_INTERVAL_S_SLOW,
            "FREEBIES_GAUGE_TRIGGER": s.FREEBIES_GAUGE_TRIGGER,
            "FREEBIES_GAUGE_EVERY_S": s.FREEBIES_GAUGE_EVERY_S,
            "FREEBIES_SAFETY_INTERVAL_S": s.FREEBIES_SAFETY_INTERVAL_S,
            "FREEBIES_DETECT_ROI": list(s.FREEBIES_DETECT_ROI),
            "FREEBIES_CLAIM_ROI": list(s.FREEBIES_CLAIM_ROI),
            "FREEBIES_MATCH_THRESHOLD": s.FREEBIES_MATCH_THRESHOLD,
            "FREEBIES_SCROLL_ATTEMPTS": s.FREEBIES_SCROLL_ATTEMPTS,
            "FREEBIES_SCROLL_TO_TOP_COUNT": s.FREEBIES_SCROLL_TO_TOP_COUNT,
            "FREEBIES_POST_OPEN_DELAY_S": s.FREEBIES_POST_OPEN_DELAY_S,
            "FREEBIES_TAP_JITTER_PX": s.FREEBIES_TAP_JITTER_PX,
            "FREEBIES_DIAMONDS_PER_CLAIM": s.FREEBIES_DIAMONDS_PER_CLAIM,
            "FREEBIES_LOG_LEVEL": s.FREEBIES_LOG_LEVEL,
            "FREEBIES_LOG_LEVEL_CLAIMED": s.FREEBIES_LOG_LEVEL_CLAIMED,
            "FREEBIES_CLOSE_ROI": list(s.FREEBIES_CLOSE_ROI),
            "FREEBIES_CLOSE_TEMPLATE": s.FREEBIES_CLOSE_TEMPLATE,
            "FREEBIES_POST_CLAIM_DELAY_S": s.FREEBIES_POST_CLAIM_DELAY_S,
        },
        "notices": {key: getattr(s, key) for key in s.NOTICE_DEFAULTS},
        "founders": {
            "FOUNDERS_CHECK_INTERVAL_S_FIRST": s.FOUNDERS_CHECK_INTERVAL_S_FIRST,
            "FOUNDERS_CHECK_INTERVAL_S_SLOW": s.FOUNDERS_CHECK_INTERVAL_S_SLOW,
            "FOUNDERS_BUSY_RETRY_S": s.FOUNDERS_BUSY_RETRY_S,
            "FOUNDERS_MAX_CLAIMS_PER_CYCLE": s.FOUNDERS_MAX_CLAIMS_PER_CYCLE,
            "FOUNDERS_DETECT_ROI": list(s.FOUNDERS_DETECT_ROI),
            "FOUNDERS_TEMPLATE": s.FOUNDERS_TEMPLATE,
            "FOUNDERS_MATCH_THRESHOLD": s.FOUNDERS_MATCH_THRESHOLD,
            "FOUNDERS_SCREEN_REUSE_AGE_S": s.FOUNDERS_SCREEN_REUSE_AGE_S,
            "FOUNDERS_TAP_JITTER_PX": s.FOUNDERS_TAP_JITTER_PX,
            "FOUNDERS_LOG_LEVEL": s.FOUNDERS_LOG_LEVEL,
            "FOUNDERS_LOG_LEVEL_CLICK": s.FOUNDERS_LOG_LEVEL_CLICK,
            "FOUNDERS_LOG_LEVEL_BUSY": s.FOUNDERS_LOG_LEVEL_BUSY,
        },
        "bombs": {},   # generated from config/registry.py below (keeps the section position)
        "star_catcher": {
            "STAR_CATCHER_INTERVAL_S": s.STAR_CATCHER_INTERVAL_S,
            "STAR_CATCHER_SETTLE_S": s.STAR_CATCHER_SETTLE_S,
        },
        "flight_recorder": {
            "FLIGHT_RECORDER_ENABLED": s.FLIGHT_RECORDER_ENABLED,
            "FLIGHT_RECORDER_SECONDS": s.FLIGHT_RECORDER_SECONDS,
            "FLIGHT_RECORDER_MAX_FRAMES": s.FLIGHT_RECORDER_MAX_FRAMES,
            "FLIGHT_RECORDER_MAX_MB": s.FLIGHT_RECORDER_MAX_MB,
            "FLIGHT_RECORDER_AUTO_DUMP": s.FLIGHT_RECORDER_AUTO_DUMP,
            "FLIGHT_RECORDER_INCIDENTS_KEEP": s.FLIGHT_RECORDER_INCIDENTS_KEEP,
        },
        "stuck_guard": {
            "STUCK_GUARD_MODE": s.STUCK_GUARD_MODE,
            "STUCK_GUARD_REPEAT_TAPS": s.STUCK_GUARD_REPEAT_TAPS,
            "STUCK_GUARD_REPEAT_WINDOW_S": s.STUCK_GUARD_REPEAT_WINDOW_S,
            "STUCK_GUARD_SAME_DIFF": s.STUCK_GUARD_SAME_DIFF,
            "STUCK_GUARD_LOOP_TAPS": s.STUCK_GUARD_LOOP_TAPS,
            "STUCK_GUARD_LOOP_WINDOW_S": s.STUCK_GUARD_LOOP_WINDOW_S,
            "STUCK_GUARD_STEP_REPEATS": s.STUCK_GUARD_STEP_REPEATS,
            "STUCK_GUARD_STEP_FAILS": s.STUCK_GUARD_STEP_FAILS,
            "STUCK_GUARD_STEP_WINDOW_S": s.STUCK_GUARD_STEP_WINDOW_S,
            "STUCK_GUARD_NO_PROGRESS_MIN": s.STUCK_GUARD_NO_PROGRESS_MIN,
        },
        "emulator": {
            "EMULATOR_RESTART_ENABLED": s.EMULATOR_RESTART_ENABLED,
            "EMULATOR_RESTART_INTERVAL_H": s.EMULATOR_RESTART_INTERVAL_H,
            "EMULATOR_RESTART_MEMORY_GB": s.EMULATOR_RESTART_MEMORY_GB,
            "EMULATOR_RESTART_CHECK_S": s.EMULATOR_RESTART_CHECK_S,
            "EMULATOR_HD_PLAYER_PATH": s.EMULATOR_HD_PLAYER_PATH,
            "EMULATOR_INSTANCE": s.EMULATOR_INSTANCE,
            "EMULATOR_GAME_PACKAGE": s.EMULATOR_GAME_PACKAGE,
            "EMULATOR_BOOT_TIMEOUT_S": s.EMULATOR_BOOT_TIMEOUT_S,
        },
        "items": {
            "ITEMS_ENABLED": s.ITEMS_ENABLED,
            "ITEMS_CHECK_INTERVAL_S": s.ITEMS_CHECK_INTERVAL_S,
            "ITEMS_KEEP_RUNNING": s.ITEMS_KEEP_RUNNING,
            "ITEMS_RESERVE": s.ITEMS_RESERVE,
            "ITEMS_STRAWBERRIES_WHEN_UNCAPPED": s.ITEMS_STRAWBERRIES_WHEN_UNCAPPED,
            "ITEMS_USE_BLUE_COW": s.ITEMS_USE_BLUE_COW,
            "ITEMS_OPEN_CHESTS": s.ITEMS_OPEN_CHESTS,
            "ITEMS_OPEN_RELICS": s.ITEMS_OPEN_RELICS,
            "ITEMS_CHESTS_INTERVAL_S": s.ITEMS_CHESTS_INTERVAL_S,
            "ITEMS_COMBINE_SKILL_BITS": s.ITEMS_COMBINE_SKILL_BITS,
            "ITEMS_SKILL_TREE": s.ITEMS_SKILL_TREE,
            "ITEMS_SKILL_TREE_INTERVAL_S": s.ITEMS_SKILL_TREE_INTERVAL_S,
            "ITEMS_SKILL_TREE_DRY_RUN": s.ITEMS_SKILL_TREE_DRY_RUN,
        },
        "smart_craft": {
            "SMART_CRAFT_INTERVAL_S": s.SMART_CRAFT_INTERVAL_S,
            "SMART_CRAFT_BUSY_RETRY_S": s.SMART_CRAFT_BUSY_RETRY_S,
            "SMART_CRAFT_BUY_UPGRADES": s.SMART_CRAFT_BUY_UPGRADES,
            "SMART_CRAFT_BUY_GOLD_UPGRADES": s.SMART_CRAFT_BUY_GOLD_UPGRADES,
            "SMART_CRAFT_MAX_BUYS": s.SMART_CRAFT_MAX_BUYS,
            "SMART_CRAFT_MAX_ROUNDS": s.SMART_CRAFT_MAX_ROUNDS,
            "SMART_CRAFT_USE_5X": s.SMART_CRAFT_USE_5X,
            "SMART_CRAFT_CRAFT_TARGET": s.SMART_CRAFT_CRAFT_TARGET,
            "SMART_CRAFT_WORKSHOP": s.SMART_CRAFT_WORKSHOP,
            "SMART_CRAFT_YIELD": s.SMART_CRAFT_YIELD,
            "SMART_CRAFT_YIELD_PRIORITY": s.SMART_CRAFT_YIELD_PRIORITY,
            "SMART_CRAFT_YIELD_MIN_WAIT_S": s.SMART_CRAFT_YIELD_MIN_WAIT_S,
            "SMART_CRAFT_FLOOR_TRIPS": s.SMART_CRAFT_FLOOR_TRIPS,
            "SMART_CRAFT_FLOOR_TRIP_S": s.SMART_CRAFT_FLOOR_TRIP_S,
            "FLOOR_AUTO_GUARD": s.FLOOR_AUTO_GUARD,
            "FLOOR_AUTO_CHECK_INTERVAL_S": s.FLOOR_AUTO_CHECK_INTERVAL_S,
            "SMART_CRAFT_SELL_SURPLUS_ORE": s.SMART_CRAFT_SELL_SURPLUS_ORE,
            "SMART_CRAFT_MAX_PRESSES_PER_BAR": s.SMART_CRAFT_MAX_PRESSES_PER_BAR,
            "SMART_CRAFT_MAX_BATCH": s.SMART_CRAFT_MAX_BATCH,
            "SMART_CRAFT_MAX_SCROLL_PAGES": s.SMART_CRAFT_MAX_SCROLL_PAGES,
            "SMART_CRAFT_SCROLL_PX": s.SMART_CRAFT_SCROLL_PX,
            "SMART_CRAFT_SCROLL_MS": s.SMART_CRAFT_SCROLL_MS,
            "SMART_CRAFT_UI_DELAY_S": s.SMART_CRAFT_UI_DELAY_S,
            "SMART_CRAFT_SCROLL_SETTLE_S": s.SMART_CRAFT_SCROLL_SETTLE_S,
            "SMART_CRAFT_CRAFT_TAP_GAP_S": s.SMART_CRAFT_CRAFT_TAP_GAP_S,
            "SMART_CRAFT_TIMING_SCALE": s.SMART_CRAFT_TIMING_SCALE,
            "SMART_CRAFT_TIMING_LOG": s.SMART_CRAFT_TIMING_LOG,
            "SMART_CRAFT_LIST_ROI": list(s.SMART_CRAFT_LIST_ROI),
            "SMART_CRAFT_ICON_THRESHOLD": s.SMART_CRAFT_ICON_THRESHOLD,
            "SMART_CRAFT_BUTTON_THRESHOLD": s.SMART_CRAFT_BUTTON_THRESHOLD,
            "SMART_CRAFT_GLYPH_MAX_RATIO": s.SMART_CRAFT_GLYPH_MAX_RATIO,
            "SMART_CRAFT_TAP_JITTER_PX": s.SMART_CRAFT_TAP_JITTER_PX,
            "SMART_CRAFT_LOG_LEVEL": s.SMART_CRAFT_LOG_LEVEL,
        },
        "lootbug": {
            "LOOTBUG_CHECK_INTERVAL_S": s.LOOTBUG_CHECK_INTERVAL_S,
            "LOOTBUG_INTERVAL_VARIANCE_PCT": s.LOOTBUG_INTERVAL_VARIANCE_PCT,
            "LOOTBUG_BUSY_RETRY_S": s.LOOTBUG_BUSY_RETRY_S,
            "LOOTBUG_LOCK_WAIT_S": s.LOOTBUG_LOCK_WAIT_S,
            "LOOTBUG_DETECT_ROI": list(s.LOOTBUG_DETECT_ROI),
            "LOOTBUG_MATCH_THRESHOLD": s.LOOTBUG_MATCH_THRESHOLD,
            "LOOTBUG_SCREEN_REUSE_AGE_S": s.LOOTBUG_SCREEN_REUSE_AGE_S,
            "LOOTBUG_TAP_JITTER_PX": s.LOOTBUG_TAP_JITTER_PX,
            "LOOTBUG_POST_CLICK_DELAY_S": s.LOOTBUG_POST_CLICK_DELAY_S,
            "LOOTBUG_BUY_RETRY_S": s.LOOTBUG_BUY_RETRY_S,
            "LOOTBUG_BUY_MAX_ATTEMPTS": s.LOOTBUG_BUY_MAX_ATTEMPTS,
            "LOOTBUG_TRIGGER_FOUNDERS_ON_BUY_FAILURE": s.LOOTBUG_TRIGGER_FOUNDERS_ON_BUY_FAILURE,
            "LOOTBUG_FOUNDERS_LOOKAHEAD_S": s.LOOTBUG_FOUNDERS_LOOKAHEAD_S,
            "LOOTBUG_BONUS_BUY_TEMPLATE": s.LOOTBUG_BONUS_BUY_TEMPLATE,
            "LOOTBUG_BONUS_BUY_ROI": list(s.LOOTBUG_BONUS_BUY_ROI),
            "LOOTBUG_BONUS_TAP_JITTER_PX": getattr(s, "LOOTBUG_BONUS_TAP_JITTER_PX", 4),
            "LOOTBUG_CLOSE_POPUP": s.LOOTBUG_CLOSE_POPUP,
            "LOOTBUG_POPUP_CLOSE_TEMPLATE": s.LOOTBUG_POPUP_CLOSE_TEMPLATE,
            "LOOTBUG_POPUP_CLOSE_ROI": list(s.LOOTBUG_POPUP_CLOSE_ROI),
            "LOOTBUG_BANK_TEMPLATE": s.LOOTBUG_BANK_TEMPLATE,
            "LOOTBUG_BANK_ROI": list(s.LOOTBUG_BANK_ROI),
            "LOOTBUG_BANK_THRESHOLD": s.LOOTBUG_BANK_THRESHOLD,
            "LOOTBUG_LOG_LEVEL": s.LOOTBUG_LOG_LEVEL,
            "LOOTBUG_LOG_LEVEL_DETECT": s.LOOTBUG_LOG_LEVEL_DETECT,
            "LOOTBUG_LOG_LEVEL_CLICK": s.LOOTBUG_LOG_LEVEL_CLICK,
            "LOOTBUG_LOG_LEVEL_BUSY": s.LOOTBUG_LOG_LEVEL_BUSY,
            "LOOTBUG_LOG_LEVEL_BONUS": getattr(s, "LOOTBUG_LOG_LEVEL_BONUS", "FULL"),
        },
        "screenshot_viewer": {
            "SCREENSHOT_VIEWER_FILES": getattr(s, "SCREENSHOT_VIEWER_FILES", ["game_scr.png", "freebie_scr.png", "lootbug_scr.png"]),
        },
        "screenshot_capture": {
            "SCREENSHOT_CAPTURE_ATTEMPTS": s.SCREENSHOT_CAPTURE_ATTEMPTS,
            "SCREENSHOT_RETRY_DELAY_S": s.SCREENSHOT_RETRY_DELAY_S,
            "SCREENSHOT_LOG_LEVEL": s.SCREENSHOT_LOG_LEVEL,
            "SCREENSHOT_LOG_CACHE_HITS": s.SCREENSHOT_LOG_CACHE_HITS,
            "SCREENSHOT_CAPTURE_METHOD": s.SCREENSHOT_CAPTURE_METHOD,
        },
        "scroll": {
            "SCROLL_DEFAULT_AREA": list(s.SCROLL_DEFAULT_AREA),
            "SCROLL_DEFAULT_SPEED": s.SCROLL_DEFAULT_SPEED,
            "SCROLL_DURATION_SLOW_MS": s.SCROLL_DURATION_SLOW_MS,
            "SCROLL_DURATION_MID_MS": s.SCROLL_DURATION_MID_MS,
            "SCROLL_DURATION_FAST_MS": s.SCROLL_DURATION_FAST_MS,
            "SCROLL_DISTANCE_SLOW_PX": s.SCROLL_DISTANCE_SLOW_PX,
            "SCROLL_DISTANCE_MID_PX": s.SCROLL_DISTANCE_MID_PX,
            "SCROLL_DISTANCE_FAST_PX": s.SCROLL_DISTANCE_FAST_PX,
            "SCROLL_EDGE_PADDING_PX": s.SCROLL_EDGE_PADDING_PX,
            "SCROLL_LOG_LEVEL": s.SCROLL_LOG_LEVEL,
        },
    }
    defaults.update(registry.api_defaults(s))   # migrated sections (bombs, arbiter, star_stream)
    return defaults


def _settings_path():
    return BASE_DIR / "config" / "user_settings.json"


def _saved_overrides():
    """The normalized content of user_settings.json ({} when the file is missing).

    A saved document with a key this build does not know - a setting retired by
    an upgrade, or one a rollback brought back - is salvaged key by key here,
    exactly as `load_user_settings` does at startup, and the dropped keys are
    logged. Without it a retired section made GET /api/config/settings answer
    500 and every patch 400 while the file still held the key (2026-12-13, the
    `ARBITER_AUTOFIRE` section), so the page could not even be loaded to save
    the cleaned document. The next save writes the file clean.
    """
    path = _settings_path()
    if not path.exists():
        return {}
    raw = read_json(path)
    try:
        return normalize_user_settings(raw)
    except (ValueError, TypeError):
        if not isinstance(raw, dict):
            raise
        saved = salvage_user_settings(raw)
        dropped = dropped_settings()
        _push_log("[CONFIG] saved settings: kept the valid values, dropped "
                  f"{len(dropped)}: " + "; ".join(f"{k} ({v})" for k, v in dropped.items()))
        return saved


def _effective(overrides):
    """What the Settings form shows: settings-module values with `overrides` on top."""
    result = settings_defaults()
    for section, vals in overrides.items():
        if section in result and isinstance(result[section], dict):
            result[section].update(vals)
        else:
            result[section] = vals
    return result


def _same(a, b):
    """Equal as JSON values (a saved list equals the module's tuple; 165.0 equals 165)."""
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    return a == b


@config_bp.route("/api/config/settings", methods=["GET"])
def settings_get():
    """Return editable settings as JSON."""
    try:
        return jsonify(_effective(_saved_overrides()))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@config_bp.route("/api/config/schema", methods=["GET"])
def settings_schema():
    """Registry-driven sections: label, note and per-field kind/limits/hint/unit/default."""
    return jsonify(registry.schema())


def _log_ignored_strategy():
    """A settings body carried a strategy section: the store is the Strategy
    card's only (review follow-up 3, CR F5). Never raises."""
    try:
        from core.file_logger import bot_log
        bot_log("[STRATEGY] settings save: strategy section in the request ignored "
                "(use the Strategy card)", "TXT")
    except Exception:
        pass


def _drop_posted_strategy(data):
    """Remove a strategy section from a settings body (a copy), logging once."""
    if isinstance(data, dict) and "strategy" in data:
        _log_ignored_strategy()
        return {key: value for key, value in data.items() if key != "strategy"}
    return data


def _translate_legacy_patch(patch):
    """Rename every posted pre-phase-6 key before the patch is merged.

    A PATCH is the latest intent. Translating after the merge is too late when
    the saved document already holds the new name: the migration keeps that
    value and the old-name request silently changes nothing. Colliding keys
    follow the request's order, so the last posted name wins.
    """
    translated = {}
    for section, vals in patch.items():
        for key, value in vals.items():
            new_section, new_key = MOVED.get((section, key), (section, key))
            translated.setdefault(new_section, {})[new_key] = value
    return translated


@config_bp.route("/api/config/settings", methods=["POST"])
def settings_save():
    """Replace user_settings.json with the posted document (nothing is applied live;
    the dashboard form uses /api/config/settings/patch).

    The strategy section always comes from the store, never from the request,
    so these routes cannot become a second way to arm prestige without
    `_commit`'s confirmation (review follow-up 3, CR F5): a posted section is
    ignored and the stored one is kept. An unreadable current file aborts
    without writing, and once the bot has initialized the store a document
    without a section gets the deep/never one instead of none (review
    follow-up 2, Muse M2 / CR F4)."""
    try:
        data = _drop_posted_strategy(request.json)
        data = normalize_user_settings(data)
        with _settings_file_lock, document_lock():
            from config import strategies as strategy_schema
            from config.user_overrides import load_strategy_section
            from features.policy import strategy as policy
            try:
                kept = load_strategy_section(BASE_DIR)
            except (OSError, ValueError) as exc:
                raise RuntimeError(
                    f"settings: cannot read the current strategy store "
                    f"({type(exc).__name__}: {exc}); nothing was written")
            if kept:
                data["strategy"] = kept[0]
            elif policy.store_initialized():
                data["strategy"] = dict(strategy_schema.EMPTY_SECTION)
            atomic_write_json(_settings_path(), data)
        _push_log("[CONFIG] Settings saved - Restart the bot to apply")
        return jsonify({"ok": True, "apply": "restart"})
    except (TypeError, ValueError, BadRequest, UnsupportedMediaType) as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ============ PATCH + LIVE SETTINGS ============

def patch_settings(patch, source="dashboard"):
    """Merge `patch` ({section: {key: value}}) into user_settings.json and apply the
    changed live settings (config/registry.py LIVE_KEYS) to the settings module at once.

    Only the posted keys are touched, so a form loaded before another change (a second
    browser, the Home card, a hand edit of the file) cannot write its stale values back.
    The merged document is validated as a whole before anything is written or applied.
    Returns {"live": [{"key", "old", "new"}], "restart": [key, ...]}: what changed.
    `source` names who changed it in bot.log (the dashboard, or e.g. the stats export).
    """
    from config import settings as s
    patch = _drop_posted_strategy(patch)
    if not isinstance(patch, dict) or not all(isinstance(v, dict) for v in patch.values()):
        raise ValueError("settings: expected {section: {key: value}}")
    patch = _translate_legacy_patch(patch)
    with _settings_file_lock, document_lock():
        saved = _saved_overrides()
        before = _effective(saved)
        merged = {section: dict(vals) for section, vals in saved.items()}
        for section, vals in patch.items():
            merged.setdefault(section, {}).update(vals)
        merged = normalize_user_settings(merged)
        live, restart = [], []
        changes = []        # (key, old, new) in bot.log, phase 0 (inv. 5.16)
        seen = set()
        for section, vals in patch.items():
            for key in vals:
                # The patch was translated before the merge, so a stale tab or
                # script posting a pre-phase-6 key overwrote the saved new-name
                # value and is reported under the new name.
                new_section, new_key = MOVED.get((section, key), (section, key))
                if (new_section, new_key) in seen:
                    continue
                seen.add((new_section, new_key))
                if new_key not in merged.get(new_section, {}):
                    continue            # dropped or moved by a migration in normalize_user_settings
                setting = registry.by_key(new_key)
                if setting is not None and setting.section != new_section:
                    setting = None
                if setting is not None and setting.kind == "int":
                    merged[new_section][new_key] = int(merged[new_section][new_key])
                new = merged[new_section][new_key]
                if setting is not None and not setting.restart_required:
                    old = getattr(s, setting.name, None)
                    if not _same(old, new):
                        live.append({"key": new_key, "old": old, "new": new, "name": setting.name})
                        changes.append((new_key, old, new))
                elif not _same(before.get(new_section, {}).get(new_key), new):
                    restart.append(new_key)
                    changes.append((new_key, before.get(new_section, {}).get(new_key), new))
        atomic_write_json(_settings_path(), merged)
        for change in live:
            setattr(s, change.pop("name"), change["new"])
    if changes:
        # bot.log, not only the dashboard (inv. 5.16): a run review can see when a mode changed.
        from core.file_logger import bot_log
        for key, old, new in changes:
            bot_log(f"[SETTINGS] {key}: {old} -> {new} ({source})", "TXT")
    for change in live:
        _push_log(f"[CONFIG] {change['key']} {change['old']} -> {change['new']} (live, saved)")
    if restart:
        _push_log(f"[CONFIG] saved, restart the bot to apply: {', '.join(restart)}")
    return {"live": live, "restart": restart}


@config_bp.route("/api/config/settings/patch", methods=["POST"])
def settings_patch():
    """Save only the posted settings; live ones apply at once, the rest after a restart."""
    try:
        result = patch_settings(request.get_json(silent=True))
        apply = ("mixed" if result["live"] and result["restart"] else "live" if result["live"]
                 else "restart" if result["restart"] else "none")
        return jsonify({"ok": True, "apply": apply, **result})
    except (TypeError, ValueError, BadRequest, UnsupportedMediaType) as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


def pending_restart():
    """Saved settings the running bot does not use yet: keys whose value in
    user_settings.json differs from the settings module (live keys never do for long)."""
    saved = _saved_overrides()
    current = settings_defaults()
    return [key for section, vals in saved.items() for key, value in vals.items()
            if key in current.get(section, {}) and not _same(current[section][key], value)]


@config_bp.route("/api/config/pending", methods=["GET"])
def settings_pending():
    """What a restart would change: {"restart": [key, ...]}."""
    try:
        return jsonify({"restart": pending_restart()})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@config_bp.route("/api/config/live", methods=["GET"])
def settings_live():
    """Home card "Run settings": the quick fields (registry.QUICK_KEYS) with the values in use."""
    from config import settings as s
    try:
        return jsonify({"fields": registry.quick(s)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ============ FLOOR PRIORITY (kept for scripts; the dashboard uses the patch route) ============

def _floor_priority_setting():
    """The legacy drop-down's choices and hint. FLOOR_PRIORITY itself was a
    settings key until phase 6; the choices are the strategy's floor modes now."""
    from config import strategies
    return {"choices": strategies.FLOOR_MODE_CHOICES,
            "hint": "Who decides the floor mode (the Home Strategy card's field)."}


@config_bp.route("/api/floor_priority", methods=["GET"])
def floor_priority_get():
    """Current floor priority mode and the choices (owner 2026-12-06: a mode drop-down)."""
    from features.policy import strategy
    setting = _floor_priority_setting()
    return jsonify({"mode": strategy.current().floor_mode, "choices": list(setting["choices"]),
                    "hint": setting["hint"]})


@config_bp.route("/api/floor_priority", methods=["POST"])
def floor_priority_set():
    """Set the floor mode through the strategy store (phase 2: FLOOR_PRIORITY is
    no longer read), and keep the old key in sync for a rollback."""
    try:
        body = request.get_json(silent=True) or {}
        mode = str(body.get("mode", "")).strip().lower()
        choices = _floor_priority_setting()["choices"]
        if mode not in choices:
            return jsonify({"ok": False, "error": f"mode must be one of {', '.join(choices)}"}), 400
        from features.policy import strategy
        strategy.set_field("floor_mode", mode)
        return jsonify({"ok": True, "mode": mode, "apply": "live"})
    except (TypeError, ValueError, BadRequest, UnsupportedMediaType) as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ============ STRATEGY (the Strategy card and its selector) ============

@config_bp.route("/api/strategy", methods=["GET"])
def strategy_get():
    """Active preset, presets, effective prestige and the active preset's fields."""
    try:
        from features.policy import strategy
        return jsonify(strategy.payload())
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@config_bp.route("/api/strategy/active", methods=["POST"])
def strategy_active():
    """Switch the active preset ({"preset", "confirm"}). A change that would
    arm prestige, judged on the target preset's effective rule including its
    overrides, needs {"confirm": true}: the card asks first, and a stale or
    accidental request cannot start a prestige run (plan section 5)."""
    from features.policy import strategy
    try:
        body = _strategy_body()
        if body is None:
            return jsonify({"ok": False, "error": "expected a JSON object"}), 400
        confirm, expect = _strategy_confirmation(body)
        result = strategy.set_active(body.get("preset"), confirm=confirm, expect=expect)
        if result.get("needs_confirm"):
            return _strategy_needs_confirm(result)
        return jsonify({"ok": True, **result})
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


def _strategy_body():
    """The request body of a strategy action: 400 (None) when it is not a JSON
    object, so a list or a bare string cannot reach the store (CR F14)."""
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else None


def _strategy_confirmation(body):
    """The owner's confirmation over HTTP: `confirm: true` together with the
    candidate it refers to (`expect`). A confirm without the candidate cannot
    arm (review follow-up 5, CR F10); the Auto-Prestige switch keeps its
    unbound confirm because it calls the store directly."""
    expect = body.get("expect")
    expect = expect if isinstance(expect, dict) else None
    return body.get("confirm") is True and expect is not None, expect


def _strategy_needs_confirm(result):
    """409 for a change that would arm prestige, with the server's own text."""
    rule, level = result.get("rule"), result.get("at_level")
    what = (f"prestiges at level {level}" if rule == "level"
            else "prestiges by the XP bar" if rule == "xp" else "would start prestiging")
    return jsonify({"ok": False, **result,
                    "error": f"{result.get('preset')} {what}; confirm the change "
                             f"(server: {result.get('preset')} {rule}"
                             + (f" at {level}" if rule == "level" else "") + ")"}), 409


@config_bp.route("/api/strategy/field", methods=["POST"])
def strategy_field():
    """Save one strategy field on the active preset ({"key", "value", "preset",
    "confirm"}). `preset` is the active preset the card was showing; a stale
    edit is refused instead of landing on another preset."""
    from features.policy import strategy
    try:
        body = _strategy_body()
        if body is None:
            return jsonify({"ok": False, "error": "expected a JSON object"}), 400
        confirm, expect = _strategy_confirmation(body)
        result = strategy.set_field(body.get("key"), body.get("value"),
                                    preset=body.get("preset"),
                                    confirm=confirm, expect=expect)
        if result.get("needs_confirm"):
            return _strategy_needs_confirm(result)
        return jsonify({"ok": True, **result})
    except strategy.StalePreset as e:
        return jsonify({"ok": False, "stale": True, "error": str(e)}), 409
    except (TypeError, ValueError) as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@config_bp.route("/api/strategy/reset", methods=["POST"])
def strategy_reset():
    """Drop one override ({"key"}) or every override of the active preset
    ({"all": true}); both take the same preset and confirm fields as the other
    store actions, because a reset can arm prestige."""
    from features.policy import strategy
    try:
        body = _strategy_body()
        if body is None:
            return jsonify({"ok": False, "error": "expected a JSON object"}), 400
        confirm, expect = _strategy_confirmation(body)
        kwargs = {"preset": body.get("preset"), "confirm": confirm, "expect": expect}
        if body.get("all") is True:
            result = strategy.reset_all(**kwargs)
        elif isinstance(body.get("key"), str) and body["key"]:
            result = strategy.reset_field(body["key"], **kwargs)
        else:
            # `all` must be exactly true; anything else needs a field key, so an
            # accidental or empty body cannot reset every override (review
            # follow-up 3, CR F4).
            return jsonify({"ok": False,
                            "error": 'expected {"key": "<field>"} or {"all": true}'}), 400
        if result.get("needs_confirm"):
            return _strategy_needs_confirm(result)
        return jsonify({"ok": True, **result})
    except strategy.StalePreset as e:
        return jsonify({"ok": False, "stale": True, "error": str(e)}), 409
    except (TypeError, ValueError) as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ============ WORKFLOWS ============

@config_bp.route("/api/config/workflows/full", methods=["GET"])
def workflows_get():
    """Return full workflow definitions."""
    try:
        import config.config_workflows as workflow_config
        from config.app_state import workflows_lock
        with workflows_lock:
            return jsonify(workflow_config.WORKFLOWS)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@config_bp.route("/api/config/workflows/full", methods=["POST"])
def workflows_save():
    """Save workflow definitions to user_workflows.json."""
    try:
        from config.config_workflows import max_if_depth
        data = validate_workflows(request.json, max_if_depth=max_if_depth())
        override_path = BASE_DIR / "config" / "user_workflows.json"
        atomic_write_json(override_path, data)
        _push_log("[CONFIG] Workflows saved - Use Reload to apply")
        return jsonify({"ok": True, "apply": "reload"})
    except (TypeError, ValueError, BadRequest, UnsupportedMediaType) as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@config_bp.route("/api/config/templates", methods=["GET"])
def templates_list():
    """Return list of workflow template image filenames (PNG/JPG/BMP) found
    recursively under images/workflows/. Paths are returned relative to that
    directory (without extension) so the editor can hand them to
    click_template steps verbatim."""
    try:
        from config.config_workflows import WORKFLOW_IMG_DIR
        tpls = []
        if WORKFLOW_IMG_DIR.is_dir():
            for f in sorted(WORKFLOW_IMG_DIR.rglob("*")):
                if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".bmp"):
                    rel = f.relative_to(WORKFLOW_IMG_DIR).with_suffix("").as_posix()
                    tpls.append(rel)
        return jsonify(tpls)
    except Exception:
        return jsonify([])


@config_bp.route("/api/config/watchers", methods=["GET"])
def watchers_list():
    """Watcher names the engine accepts in workflow triggers."""
    try:
        from features.watchers import NAMES
        return jsonify(list(NAMES))
    except Exception:
        return jsonify([])


# ============ GEM STATISTICS ============

@config_bp.route("/api/gem_stats/reset", methods=["POST"])
def gem_stats_reset():
    """Reset gem statistics."""
    try:
        from features.gem_statistics import get_gem_statistics
        gs = get_gem_statistics()
        gs.reset()
        _push_log("[STATS] Gem statistics reset")
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@config_bp.route("/api/gem_stats/manual_add", methods=["POST"])
def gem_stats_manual_add():
    """Manually add a gem claim to statistics."""
    try:
        from features.gem_statistics import get_gem_statistics
        gem_type = request.json.get("type", "gem")
        gs = get_gem_statistics()
        amount = gs.record_claim(gem_type)
        if amount is None:
            return jsonify({"ok": False, "error": "Freebies inactive"}), 409
        return jsonify({"ok": True, "amount": amount})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
