"""Side-effect-free validation shared by the API and local config loaders.

No imports of settings, features or the web app: validation must never start ADB.
Optional workflow fields keep the editor's existing null/blank defaults.
"""
import math
import copy
import re
from pathlib import PurePosixPath

from config import registry, strategies
from game.bombs import STOCKED_BOMBS


def _error(path, message):
    raise ValueError(f"{path}: {message}")


def number(low=0, high=None, integer=False):
    def check(value, path):
        try:
            finite = math.isfinite(value)
        except (TypeError, OverflowError):
            finite = False
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not finite or value < low
                or (high is not None and value > high)
                or (integer and int(value) != value)):
            _error(path, f"expected {'integer' if integer else 'finite number'} >= {low}"
                   + (f" and <= {high}" if high is not None else ""))
    return check


def boolean(value, path):
    if not isinstance(value, bool):
        _error(path, "expected true or false")


def text(value, path):
    if not isinstance(value, str):
        _error(path, "expected string")


def discovery_file(value, path):
    """A path string (may be empty); no NUL byte."""
    if not isinstance(value, str) or "\x00" in value:
        _error(path, "expected a path without NUL bytes")


def choice(*values):
    def check(value, path):
        if value not in values or not isinstance(value, str):
            _error(path, "expected " + "/".join(values))
    return check


def roi(value, path):
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        _error(path, "expected four coordinates [x1,y1,x2,y2]")
    for i, coordinate in enumerate(value):
        number(integer=True)(coordinate, f"{path}[{i}]")
    if value[0] >= value[2] or value[1] >= value[3]:
        _error(path, "requires x1 < x2 and y1 < y2")


def relative_path(value, path):
    text(value, path)
    normalized = value.replace("\\", "/")
    parts = PurePosixPath(normalized).parts
    if not parts or normalized.startswith("/") or ":" in normalized or ".." in parts or "\x00" in value:
        _error(path, "expected a relative path within the image directory")


def filenames(value, path):
    if not isinstance(value, list):
        _error(path, "expected list of PNG filenames")
    for i, name in enumerate(value):
        relative_path(name, f"{path}[{i}]")
        if "/" in name or "\\" in name or not name.lower().endswith(".png"):
            _error(f"{path}[{i}]", "expected PNG filename without directories")


def ports(value, path):
    if not isinstance(value, list):
        _error(path, "expected list of ports")
    for i, port in enumerate(value):
        number(1, 65535, integer=True)(port, f"{path}[{i}]")


def optional(check):
    def validate(value, path):
        if value is not None and value != "":
            check(value, path)
    return validate


def pattern(regex):
    """A string matching `regex` completely (values passed to commands)."""
    compiled = re.compile(regex)

    def check(value, path):
        if not isinstance(value, str) or not compiled.fullmatch(value):
            _error(path, f"expected text matching {regex}")
    return check


def exe_path(value, path):
    """An absolute Windows path to an .exe file."""
    if (not isinstance(value, str) or "\x00" in value or '"' in value
            or not re.fullmatch(r"[A-Za-z]:[\\/].+\.exe", value, re.IGNORECASE)):
        _error(path, "expected an absolute path to an .exe file")


# Item keys of features/items.py (kept here so validation does not import cv2;
# tests/test_items.py checks both lists are equal).
ITEM_KEYS = ("apple", "bread", "drone_juice", "banana_coffee", "pike", "eye_of_newt", "rock_cake",
             "juicy_plums", "chaos_totem", "primal_meat", "strawberries", "charge_magnet", "blue_cow",
             "skill_bit")


def item_list(value, path):
    """Comma-separated item keys, e.g. "bread, drone_juice"; empty is allowed."""
    text(value, path)
    for name in (n.strip().lower().replace(" ", "_") for n in value.split(",")):
        if name and name not in ITEM_KEYS:
            _error(path, f"unknown item '{name}' (known: {', '.join(ITEM_KEYS)})")


def optional_roi(value, path):
    # The editor serializes an empty ROI/area as [], meaning full/default area.
    if value != []:
        optional(roi)(value, path)


def fields(value, schema, path):
    if not isinstance(value, dict):
        _error(path, "expected object")
    for key, item in value.items():
        if key not in schema:
            _error(f"{path}.{key}", "unknown field")
        schema[key](item, f"{path}.{key}")


N = number()
I = number(integer=True)
POS = number(0.001)
UNIT = number(0, 1)
PERCENT = number(0, 100)
LOG = choice("FULL", "TXT", "UI")


def _schema(**groups):
    result = {}
    for rule, keys in groups.items():
        result.update({key: globals()[rule] for key in keys.split()})
    return result


def hold_bands(value, path):
    """TRANSMUTE_HOLD_BANDS: "from:mode,..." (features/policy/hold_bands.py);
    empty means the legacy TRANSMUTE_HOLD / TRANSMUTE_HOLD_MIN_FLOOR pair."""
    text(value, path)
    from features.policy import hold_bands as bands   # pure module, no side effects
    try:
        bands.parse(value)
    except ValueError as exc:
        _error(path, str(exc))


def stock_overrides(value, path):
    """stocks.excess_overrides: "bomb=count,..." or empty (optional per-bomb
    excess). Rejects an unknown bomb and a non-numeric count."""
    text(value, path)
    for part in str(value).split(","):
        part = part.strip()
        if not part:
            continue
        name, sep, count = part.partition("=")
        name = name.strip().lower()
        if not sep or name not in STOCKED_BOMBS:
            _error(path, f"{part!r}: expected bomb=count with bomb one of "
                         f"{', '.join(STOCKED_BOMBS)}")
        try:
            number(0, 100000, integer=True)(int(count), path)
        except ValueError:
            _error(path, f"{part!r}: the count must be 0 to 100000")


def sell_bar_targets(value, path):
    """SELL_BAR_TARGETS: "ore=bars,..." over World 2 ores, or empty
    (features/policy/sell_targets.py)."""
    text(value, path)
    from features.policy import sell_targets   # pure module, no side effects
    try:
        sell_targets.parse(value)
    except ValueError as exc:
        _error(path, str(exc))


# Registry text settings with a format of their own (default: any string).
TEXT_RULES = {"TRANSMUTE_HOLD_BANDS": hold_bands,
              "stocks.excess_overrides": stock_overrides,
              "SELL_BAR_TARGETS": sell_bar_targets}


def rule_for(setting):
    """Validation rule for one registry Setting (same checkers as the hand-written rules)."""
    if setting.kind == "bool":
        return boolean
    if setting.kind == "text":
        return TEXT_RULES.get(setting.key, text)
    if setting.kind == "choice":
        return choice(*setting.choices)
    return number(setting.min, setting.max, integer=setting.kind == "int")


def registry_rules(section):
    return {s.key: rule_for(s) for s in registry.for_section(section)}


def _strategy_overrides(value, path):
    """The strategy store's per-preset override maps (config/strategies.py).

    The arming marker is a boolean, as in the store's own validation (review
    follow-up 3, CR F7): without this a stored `prestige.armed_by_owner` made
    every settings read and patch fail with "unknown strategy field". The
    settings endpoints never write this section (CR F5), so this only has to
    accept what the store writes and what a hand-edited file may hold."""
    if not isinstance(value, dict):
        _error(path, "expected object")
    for preset, fields in value.items():
        if preset not in strategies.PRESETS:
            _error(f"{path}.{preset}", "unknown preset")
        if not isinstance(fields, dict):
            _error(f"{path}.{preset}", "expected object")
        for key, item in fields.items():
            if key == strategies.ARMED_KEY:
                boolean(item, f"{path}.{preset}.{key}")
                continue
            try:
                strategies.check_field(key, item)
            except ValueError as exc:
                _error(f"{path}.{preset}", str(exc))


SETTINGS = {
    "strategy": {"active": choice(*strategies.PRESET_NAMES), "overrides": _strategy_overrides,
                 "version": optional(number(1, strategies.STORE_VERSION, integer=True))},
    "tapping": {"TAP_HUMANIZE_ENABLED": boolean,
                "TAP_HOLD_MS": number(0, 2000, integer=True),
                "TAP_HOLD_VARIANCE_PCT": PERCENT,
                "TAP_JITTER_PX": number(0, 100, integer=True),
                "INPUT_METHOD": choice("adb", "grpc"),
                "INPUT_MIN_GAP_MS": number(0, 1000, integer=True)},
    "adb": {"DEVICE": text, "ADB_AUTO_CONNECT": boolean, "ADB_CONNECT_TIMEOUT": POS,
            "ADB_MAX_RETRIES": number(1, integer=True), "ADB_SCAN_PORTS": ports,
            "EMULATOR_GRPC_DISCOVERY_FILE": discovery_file},
    "startup_defaults": {key: boolean for key in (
        "FOUNDERS_ENABLED", "NOTICES_ENABLED", "SMART_CRAFT_ENABLED",
        "freebies_enabled", "lootbug_enabled", "workflows_enabled",
        "detect_level_enabled", "detect_floor_enabled", "gem_statistics_enabled", "screenshot_visible",
        "STAR_CATCHER_ENABLED")},
    "running_detection": {"RUNNING_ROI": roi, "RUNNING_MATCH_THRESHOLD": UNIT,
                          "RUNNING_CHECK_CACHE_AGE_S": N, "RUNNING_LOG_LEVEL": LOG},
    "freebies": _schema(POS="FREEBIES_CHECK_INTERVAL_S_FIRST FREEBIES_CHECK_INTERVAL_S_SLOW "
                            "FREEBIES_GAUGE_EVERY_S FREEBIES_SAFETY_INTERVAL_S",
        N="FREEBIES_POST_OPEN_DELAY_S FREEBIES_POST_CLAIM_DELAY_S",
        I="FREEBIES_SCROLL_ATTEMPTS FREEBIES_SCROLL_TO_TOP_COUNT FREEBIES_TAP_JITTER_PX FREEBIES_DIAMONDS_PER_CLAIM",
        roi="FREEBIES_DETECT_ROI FREEBIES_CLAIM_ROI FREEBIES_CLOSE_ROI",
        UNIT="FREEBIES_MATCH_THRESHOLD FREEBIES_GAUGE_TRIGGER", LOG="FREEBIES_LOG_LEVEL FREEBIES_LOG_LEVEL_CLAIMED",
        relative_path="FREEBIES_CLOSE_TEMPLATE"),
    "lootbug": _schema(POS="LOOTBUG_CHECK_INTERVAL_S LOOTBUG_BUSY_RETRY_S LOOTBUG_BUY_RETRY_S",
        N="LOOTBUG_SCREEN_REUSE_AGE_S LOOTBUG_POST_CLICK_DELAY_S LOOTBUG_FOUNDERS_LOOKAHEAD_S LOOTBUG_LOCK_WAIT_S",
        I="LOOTBUG_TAP_JITTER_PX LOOTBUG_BONUS_TAP_JITTER_PX",
        roi="LOOTBUG_DETECT_ROI LOOTBUG_BONUS_BUY_ROI LOOTBUG_POPUP_CLOSE_ROI LOOTBUG_BANK_ROI",
        UNIT="LOOTBUG_MATCH_THRESHOLD LOOTBUG_BANK_THRESHOLD",
        PERCENT="LOOTBUG_INTERVAL_VARIANCE_PCT",
        relative_path="LOOTBUG_BONUS_BUY_TEMPLATE LOOTBUG_POPUP_CLOSE_TEMPLATE LOOTBUG_BANK_TEMPLATE",
        LOG="LOOTBUG_LOG_LEVEL LOOTBUG_LOG_LEVEL_DETECT LOOTBUG_LOG_LEVEL_CLICK LOOTBUG_LOG_LEVEL_BUSY LOOTBUG_LOG_LEVEL_BONUS")
        | {"LOOTBUG_BUY_MAX_ATTEMPTS": number(1, 100, integer=True),
           "LOOTBUG_TRIGGER_FOUNDERS_ON_BUY_FAILURE": boolean,
           "LOOTBUG_CLOSE_POPUP": boolean},
    "founders": _schema(POS="FOUNDERS_CHECK_INTERVAL_S_FIRST FOUNDERS_CHECK_INTERVAL_S_SLOW FOUNDERS_BUSY_RETRY_S",
        N="FOUNDERS_SCREEN_REUSE_AGE_S", I="FOUNDERS_TAP_JITTER_PX",
        roi="FOUNDERS_DETECT_ROI", relative_path="FOUNDERS_TEMPLATE", UNIT="FOUNDERS_MATCH_THRESHOLD",
        LOG="FOUNDERS_LOG_LEVEL FOUNDERS_LOG_LEVEL_CLICK FOUNDERS_LOG_LEVEL_BUSY")
        | {"FOUNDERS_MAX_CLAIMS_PER_CYCLE": number(1, 100, integer=True)},
    "bombs": registry_rules("bombs"),   # generated from config/registry.py
    "account": registry_rules("account"),
    "stocks": registry_rules("stocks"),
    "stars": registry_rules("stars"),
    "prestige": registry_rules("prestige"),
    "contracts": registry_rules("contracts"),
    "mine_holds": registry_rules("mine_holds"),
    "transmute_hold": registry_rules("transmute_hold"),
    "operation": registry_rules("operation"),
    "star_stream": registry_rules("star_stream"),
    "buff_zone": registry_rules("buff_zone"),
    "resource_panel": registry_rules("resource_panel"),
    "selling": registry_rules("selling"),
    "tuning": registry_rules("tuning"),
    "star_catcher": {"STAR_CATCHER_INTERVAL_S": number(0.5, 600),
                     "STAR_CATCHER_SETTLE_S": number(0, 5)},
    "flight_recorder": {"FLIGHT_RECORDER_ENABLED": boolean,
                        "FLIGHT_RECORDER_SECONDS": number(5, 900),
                        "FLIGHT_RECORDER_MAX_FRAMES": number(1, 1000, integer=True),
                        "FLIGHT_RECORDER_MAX_MB": number(1, 500),
                        "FLIGHT_RECORDER_AUTO_DUMP": boolean,
                        "FLIGHT_RECORDER_INCIDENTS_KEEP": number(1, 500, integer=True)},
    "stuck_guard": {"STUCK_GUARD_MODE": choice("off", "observe", "act"),
                    "STUCK_GUARD_REPEAT_TAPS": number(2, 100, integer=True),
                    "STUCK_GUARD_REPEAT_WINDOW_S": number(5, 3600),
                    "STUCK_GUARD_SAME_DIFF": number(0, 255),
                    "STUCK_GUARD_LOOP_TAPS": number(4, 15, integer=True),
                    "STUCK_GUARD_LOOP_WINDOW_S": number(10, 3600),
                    "STUCK_GUARD_STEP_REPEATS": number(2, 1000, integer=True),
                    "STUCK_GUARD_STEP_FAILS": number(2, 100, integer=True),
                    "STUCK_GUARD_STEP_WINDOW_S": number(60, 86400),
                    "STUCK_GUARD_NO_PROGRESS_MIN": number(1, 240)},
    "emulator": {"EMULATOR_RESTART_ENABLED": boolean,
                 "EMULATOR_RESTART_INTERVAL_H": number(1, 168),
                 "EMULATOR_RESTART_MEMORY_GB": number(2, 1024),
                 "EMULATOR_RESTART_CHECK_S": number(30, 3600),
                 "EMULATOR_HD_PLAYER_PATH": exe_path,
                 "EMULATOR_INSTANCE": pattern(r"[A-Za-z0-9_]{1,40}"),
                 "EMULATOR_GAME_PACKAGE": pattern(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+"),
                 "EMULATOR_BOOT_TIMEOUT_S": number(60, 900)},
    "items": {"ITEMS_ENABLED": boolean, "ITEMS_CHECK_INTERVAL_S": number(10, 3600),
              "ITEMS_KEEP_RUNNING": item_list, "ITEMS_RESERVE": number(0, 100000, integer=True),
              "ITEMS_STRAWBERRIES_WHEN_UNCAPPED": boolean, "ITEMS_USE_BLUE_COW": boolean,
              "ITEMS_OPEN_CHESTS": boolean, "ITEMS_OPEN_RELICS": boolean,
              "ITEMS_CHESTS_INTERVAL_S": number(300, 86400),
              "ITEMS_COMBINE_SKILL_BITS": boolean, "ITEMS_SKILL_TREE": boolean,
              "ITEMS_SKILL_TREE_INTERVAL_S": number(300, 86400), "ITEMS_SKILL_TREE_DRY_RUN": boolean},
    "smart_craft": _schema(POS="SMART_CRAFT_INTERVAL_S SMART_CRAFT_BUSY_RETRY_S",
        N="SMART_CRAFT_UI_DELAY_S", roi="SMART_CRAFT_LIST_ROI", I="SMART_CRAFT_TAP_JITTER_PX",
        UNIT="SMART_CRAFT_ICON_THRESHOLD SMART_CRAFT_BUTTON_THRESHOLD", LOG="SMART_CRAFT_LOG_LEVEL")
        | {"SMART_CRAFT_BUY_UPGRADES": boolean,
           "SMART_CRAFT_BUY_GOLD_UPGRADES": boolean,
           "SMART_CRAFT_MAX_BUYS": number(1, 200, integer=True),
           "SMART_CRAFT_MAX_ROUNDS": number(1, 20, integer=True),
           "SMART_CRAFT_USE_5X": boolean,
           "SMART_CRAFT_CRAFT_TARGET": choice("next", "all"),
           "SMART_CRAFT_WORKSHOP": boolean,
           "SMART_CRAFT_YIELD": boolean,
           "SMART_CRAFT_YIELD_PRIORITY": text,
           "SMART_CRAFT_YIELD_MIN_WAIT_S": number(0, 3600),
           "SMART_CRAFT_FLOOR_TRIPS": boolean,
           "SMART_CRAFT_FLOOR_TRIP_S": number(60, 7200),
           "FLOOR_AUTO_GUARD": boolean,
           "FLOOR_AUTO_CHECK_INTERVAL_S": number(5, 3600),
           "SMART_CRAFT_SELL_SURPLUS_ORE": boolean,
           "SMART_CRAFT_MAX_PRESSES_PER_BAR": number(1, 1000, integer=True),
           "SMART_CRAFT_MAX_BATCH": number(1, 100, integer=True),
           "SMART_CRAFT_MAX_SCROLL_PAGES": number(0, 50, integer=True),
           "SMART_CRAFT_SCROLL_PX": number(50, 1600, integer=True),
           "SMART_CRAFT_SCROLL_MS": number(100, 5000, integer=True),
           "SMART_CRAFT_SCROLL_SETTLE_S": number(0, 3),
           "SMART_CRAFT_CRAFT_TAP_GAP_S": number(0, 2),
           "SMART_CRAFT_TIMING_SCALE": number(0.1, 2),
           "SMART_CRAFT_TIMING_LOG": boolean,
           "SMART_CRAFT_GLYPH_MAX_RATIO": number(0.1, 1)},
    "notices": _schema(POS="NOTICES_CHECK_INTERVAL_S NOTICES_RETRY_S",
        PERCENT="NOTICES_INTERVAL_VARIANCE_PCT", N="NOTICES_SCREEN_REUSE_AGE_S NOTICES_POST_CLICK_DELAY_S",
        roi="NOTICES_DETECT_ROI", relative_path="NOTICES_TEMPLATE_GLOB",
        UNIT="NOTICES_MATCH_THRESHOLD", I="NOTICES_TAP_X NOTICES_TAP_Y NOTICES_TAP_JITTER_PX",
        LOG="NOTICES_LOG_LEVEL") | {"NOTICES_MAX_PER_CYCLE": number(1, 100, integer=True),
                                   "NOTICES_MAX_ARCHIVE_MB": number(1, 10000)},
    "detect_level": _schema(roi="DETECT_LEVEL_ROI",
        POS="DETECT_LEVEL_INTERVAL_S", UNIT="DETECT_LEVEL_THRESHOLD",
        N="DETECT_LEVEL_CACHE_MAX_AGE_S", I="DETECT_LEVEL_NMS_MIN_DX_PX", LOG="DETECT_LEVEL_LOG_LEVEL"),
    "detect_floor": _schema(roi="DETECT_FLOOR_ROI", POS="DETECT_FLOOR_INTERVAL_S",
        UNIT="DETECT_FLOOR_MAX_DIST DETECT_FLOOR_MARGIN", N="DETECT_FLOOR_CACHE_MAX_AGE_S",
        boolean="DETECT_FLOOR_LEARN", LOG="DETECT_FLOOR_LOG_LEVEL"),
    "workflows": _schema(PERCENT="WF_INTERVAL_VARIANCE_PCT", I="WORKFLOWS_TAP_JITTER_PX",
        N="WORKFLOWS_SCREEN_REUSE_AGE_S", POS="WORKFLOWS_BUSY_RETRY_S",
        LOG="WORKFLOWS_LOG_LEVEL WORKFLOWS_LOG_LEVEL_STEP WORKFLOWS_LOG_LEVEL_BUSY")
        | {"WORKFLOWS_MAX_IF_DEPTH": number(1, 6, integer=True)},
    "screenshot_viewer": {"SCREENSHOT_VIEWER_FILES": filenames},
    "screenshot_capture": {"SCREENSHOT_CAPTURE_ATTEMPTS": number(1, 5, integer=True),
        "SCREENSHOT_RETRY_DELAY_S": number(0, 10), "SCREENSHOT_LOG_LEVEL": LOG,
        "SCREENSHOT_LOG_CACHE_HITS": boolean,
        "SCREENSHOT_CAPTURE_METHOD": choice("exec_out", "pull", "grpc")},
    "scroll": _schema(roi="SCROLL_DEFAULT_AREA", LOG="SCROLL_LOG_LEVEL",
        I="SCROLL_EDGE_PADDING_PX"),
}
SETTINGS["scroll"]["SCROLL_DEFAULT_SPEED"] = choice("slow", "mid", "fast")
for _speed in ("SLOW", "MID", "FAST"):
    SETTINGS["scroll"][f"SCROLL_DURATION_{_speed}_MS"] = number(1, integer=True)
    SETTINGS["scroll"][f"SCROLL_DISTANCE_{_speed}_PX"] = number(1, integer=True)


def validate_settings(data):
    if not isinstance(data, dict):
        _error("settings", "expected object")
    for section, values in data.items():
        if section not in SETTINGS:
            _error(f"settings.{section}", "unknown section")
        fields(values, SETTINGS[section], f"settings.{section}")
        if section in registry.CROSS_CHECKS:
            registry.CROSS_CHECKS[section](values, f"settings.{section}")
    scroll = data.get("scroll", {})
    if "SCROLL_DEFAULT_AREA" in scroll and "SCROLL_EDGE_PADDING_PX" in scroll:
        x1, y1, x2, y2 = scroll["SCROLL_DEFAULT_AREA"]
        if 2 * scroll["SCROLL_EDGE_PADDING_PX"] >= min(x2 - x1, y2 - y1):
            _error("settings.scroll.SCROLL_EDGE_PADDING_PX", "padding must fit inside the scroll area")
    return data


COMMON = {"type": text, "_disabled": boolean, "note": text, "sleep_after": N,
          # max_times: executions per top-level run (repeated call_workflow of a helper);
          # on_error: "continue" keeps the run going after this step fails.
          "max_times": optional(number(1, 10000, integer=True)),
          "on_error": optional(choice("continue", "abort"))}
REPEAT = {"count": optional(number(1, 10000, integer=True)), "count_interval_s": optional(N)}
TAP = {"jitter": I, "hold_ms": optional(I)}
# Verified taps (features/workflows.py _expect_*): `expect` is "changed" or a
# condition, checked in _validate_steps (it needs the condition validator).
EXPECT = {"expect": lambda v, p: None, "expect_roi": optional_roi,
          "expect_timeout_s": optional(number(0, 60)),
          "expect_retries": optional(number(0, 5, integer=True))}
# Post-action settle (features/workflows.py _settle_*): one condition polled
# on fresh frames after the step's own taps; read only, never re-taps.
SETTLE = {"settle": lambda v, p: None, "settle_timeout_s": optional(number(0, 60))}
MATCH = {"template": text, "roi": optional_roi, "threshold": UNIT,
         "offset_x": number(-100000, integer=True), "offset_y": number(-100000, integer=True),
         "optional": boolean, "use_prev_screenshot": boolean, "verify_selected": boolean, "hold_floor_s": number(0, 3600),
         "clicks": optional(number(1, 10000, integer=True)), "click_interval_s": optional(N), **TAP}
def _resource_min(value, path):
    """exp_autofire resource_min: "excess" (settings BOMB_EXCESS) or a count."""
    if value == "excess" or (isinstance(value, str) and value.strip().isdigit()):
        return
    number(0, 100000, integer=True)(value, path)


_VEIN_ZONES = ("Stone", "Magma", "Virtual", "Space", "Cloud", "Atomic", "Deepsea", "Beach",
               "Valley", "Jungle", "Volcano")


def _vein_zones(value, path):
    """target_upgrade `veins`: "" or one zone, or a comma list of zones for
    the first costs in row order ("Valley,Jungle,Volcano", World 3 Monument)."""
    if not isinstance(value, str):
        _error(path, "expected a vein zone or a comma list of them")
    for part in value.split(","):
        if part.strip() and part.strip() not in _VEIN_ZONES:
            _error(path, "expected " + "/".join(_VEIN_ZONES) + " (comma list allowed)")


def _level_veins(value, path):
    """target_upgrade `veins_by_level`: "next level:zone" pairs, comma
    separated ("11:Jungle,12:Volcano"), each zone one of _VEIN_ZONES."""
    if not isinstance(value, str):
        _error(path, 'expected "level:zone" pairs, e.g. 11:Jungle,12:Volcano')
    for part in value.split(","):
        if not part.strip():
            continue
        lvl, sep, zone = part.partition(":")
        if not sep or not lvl.strip().isdigit() or zone.strip().capitalize() not in _VEIN_ZONES:
            _error(path, 'expected "level:zone" pairs with zones ' + "/".join(_VEIN_ZONES))


def _on_done(value, path):
    """target_upgrade `on_done`: {section: {key: value}} of live registry
    settings (config/registry.py LIVE_KEYS), applied once the target is bought."""
    if not isinstance(value, dict):
        _error(path, "expected {section: {key: value}}")
    for section, vals in value.items():
        if not isinstance(vals, dict) or not vals:
            _error(f"{path}.{section}", "expected {key: value}")
        for key, val in vals.items():
            where = f"{path}.{section}.{key}"
            setting = registry.by_key(key)
            if setting is None or setting.section != section or key not in registry.LIVE_KEYS:
                _error(where, "not a live setting of this section")
            if setting.kind == "choice" and val not in setting.choices:
                _error(where, f"expected one of {', '.join(map(str, setting.choices))}")
            if setting.kind == "bool" and not isinstance(val, bool):
                _error(where, "expected true or false")
            if setting.kind in ("int", "float"):
                if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
                    _error(where, "expected a number")
                if setting.kind == "int" and val != int(val):
                    _error(where, "expected an integer")
                # the registry bounds, or patch_settings would refuse it after the purchase (CodeRabbit, PR #44)
                if (setting.min is not None and val < setting.min) or (setting.max is not None and val > setting.max):
                    _error(where, f"expected {setting.min} to {setting.max}")


STEPS = {
    "tap_roi": {"roi": roi, "jitter": I, **REPEAT, **SETTLE},
    "tap_xy": {"x": I, "y": I, **TAP, **REPEAT, **EXPECT, **SETTLE},
    "tap_while_lit": {"x": I, "y": I, "jitter": I, **REPEAT},
    "swipe": {"direction": choice("up", "down"), "speed": choice("slow", "mid", "fast"),
              "area": optional_roi, "duration_ms": optional(number(1, integer=True)),
              "distance_px": optional(number(1, integer=True)), **REPEAT, **SETTLE},
    "click_template": {**MATCH, **EXPECT, **SETTLE},
    "click_rotating": {**MATCH, "rotations": optional(number(1, 3600, integer=True)),
                       "mask": choice("circle", "none"), "downscale": optional(number(1, integer=True)),
                       "log_mode": choice("both", "hit_only", "miss_only", "none"), **SETTLE},
    "wait": {"seconds": N},
    "wait_stable": {"roi": optional_roi, "threshold": optional(number(0, 255)),
                    "stable_s": optional(number(0, 60)), "timeout_s": optional(number(0, 600)),
                    "interval_s": optional(number(0.02, 10)), "required": boolean},
    "defer": {"seconds": POS},
    "use_items": {"items": item_list, "reserve": optional(number(0, 100000, integer=True)),
                  "cooldown_key": text, "ignore_items_enabled": boolean, "ignore_throttle": boolean},
    "item_cooldown": {"key": text, "seconds": POS},
    "read_number": {"roi": roi, "key": text, "expect": choice("store", "increased", "changed"),
                    "optional": boolean, "use_prev_screenshot": boolean},
    "rainbow_check": {"roi": roi, "sat_min": optional(number(0, 255, integer=True)),
        "val_min": optional(number(0, 255, integer=True)), "min_sat_pixels": optional(I),
        "min_hue_buckets": optional(number(1, 180, integer=True)),
        "min_pixels_per_bucket": optional(I), "hue_buckets": optional(number(1, 180, integer=True)),
        "min_hue_entropy": optional(N), "optional": boolean, "use_prev_screenshot": boolean},
    "call_workflow": {"target": text},
    "trigger_workflow": {"target": text, "priority": optional(choice("normal", "urgent")),
                         "expires_s": optional(number(1, 86400))},
    "event_collect": {"hold_ms": optional(number(1, 10000, integer=True)),
                      "max_passes": optional(number(1, 50, integer=True)),
                      "max_seconds": optional(POS), "threshold": optional(UNIT), "optional": boolean,
                      "mode": optional(choice("hold", "path", "click")),
                      "dwell_ms": optional(number(50, 1000, integer=True)),
                      "max_holds": optional(number(1, 50, integer=True)),
                      "max_hold_ms": optional(number(1, 10000, integer=True)),
                      "arrive_s": optional(number(0, 30)),
                      "field_cap": optional(number(0, 100, integer=True)),
                      "snowflakes": optional(boolean)},
    "stats_export": {"optional": boolean, "max_age_s": optional(number(0, 604800))},
    "arch_read": {"optional": boolean, "cards": optional(boolean)},
    "read_currency_panel": {"tabs": text, "optional": boolean, "max_age_s": optional(number(0, 86400))},
    "prestige_check": {"min_level": optional(number(20, 999, integer=True)), "ratio": optional(N),
                       "min_run_s": optional(N), "min_stall_s": optional(N), "max_stall_s": optional(POS),
                       "final_ratio": optional(N), "final_min_stall_s": optional(N),
                       "rule": optional(choice("stall", "xp"))},
    "mark_prestige": {},
    "floor_auto": {},
    "tap_lit_buttons": {"roi": optional_roi, "max_taps": optional(number(1, 100, integer=True)),
                        "min_red": optional(number(1, 255, integer=True)), "wait_s": optional(N),
                        "confirm_roi": optional_roi},
    "buy_rows": {"templates": text, "roi": optional_roi,
                 "button_x1": optional(number(0, 2000, integer=True)),
                 "button_x2": optional(number(0, 2000, integer=True)),
                 "threshold": optional(UNIT), "min_red": optional(number(1, 255, integer=True)),
                 "max_scrolls": optional(number(0, 50, integer=True)), "area": optional_roi,
                 "distance_px": optional(number(1, integer=True)),
                 "duration_ms": optional(number(1, integer=True)), "wait_s": optional(N),
                 "strict_order": boolean, "hidden_maxed": boolean, "locked_template": text,
                 "max_taps_per_row": optional(number(1, 100, integer=True))},
    "exp_autofire": {"exp_floor_tiers": text, "resource_bombs": boolean, "resource_min": optional(_resource_min),
                     "bomb": optional(choice("exp", "plenty", "transmuter", "veinmorph", "before_prestige"))},
    "farm_pulse": {},
    "grainbow": {},
    "floor_confirm": {"min_stale_s": optional(POS)},
    "bomb_chain": {"bombs": text, "jitter": optional(number(0, 50, integer=True)),
                   "arm_interval_s": optional(number(0, 5)), "after_fire_s": optional(number(0, 5))},
    "target_upgrade": {"name": text, "page": choice("workshop", "construct_research", "construct_statues", "construct_platinize", "construct_monuments", "challenge", "upgrades", "stargazing_upgrades"),
                       "row": optional(text),
                       "level": optional(number(1, 1000, integer=True)),
                       "arm_floor": optional(number(1, 999, integer=True)),
                       "farm_floor": optional(number(1, 999, integer=True)),
                       "row_template": optional(text),
                       "costs": text, "purchases": optional(number(1, 1000, integer=True)),
                       "min_charges": optional(number(0, 100000, integer=True)), "check_every_s": optional(POS),
                       "label_dy": optional(number(-500, 500, integer=True)),
                       "farm": boolean, "on_done": _on_done, "gems_short_ok": optional(boolean),
                       "skip_unreached": optional(boolean),
                       "veins_by_level": optional(_level_veins),
                       "export_key": optional(text), "export_done_at": optional(number(0, 1e9)),
                       "export_max_age_s": optional(number(0, 604800)),
                       "veins": optional(_vein_zones)},
    "star_floor": {"mode": optional(choice("immediate", "after_world1", "buff_only", "always", "off", "setting")),
                   "min_sign_floor": optional(number(1, 999, integer=True)),
                   "prefer_floors": optional(text)}, "catch_moving": {"kind": choice("stars", "flakes")},
    "read_metrics": {"kind": choice("gems", "bombs", "gold", "pickaxe"), "label": text},
    "sell_surplus": {},
    "exp_gain": {},
    "read_upgrade_rows": {"frames": optional(number(1, 10, integer=True)), "label": optional(text)},
    "hold_and_wiggle": {"roi": roi, "duration_s": optional(POS),
        "step_ms": optional(number(30, integer=True)), "max_step_px": optional(number(10, integer=True))},
    "if": {"on_missing_template": choice("false", "fail_wf"),
           "branches": lambda v, p: None, "else_steps": lambda v, p: None},
}
def _validate_triggers(value, path):
    """Shape of a workflow's triggers list. Watcher names are checked by the
    engine against features.watchers.NAMES when definitions load."""
    if not isinstance(value, list):
        _error(path, "expected a list")
    seen_timer = False
    for i, trigger in enumerate(value):
        p = f"{path}[{i}]"
        if not isinstance(trigger, dict):
            _error(p, "expected object")
        has_watcher = "watcher" in trigger
        has_timer = "every_s" in trigger
        if has_watcher == has_timer:
            _error(p, "expected exactly one of watcher or every_s")
        if has_watcher:
            fields(trigger, {"watcher": text, "priority": optional(choice("normal", "urgent")),
                             "expires_s": optional(POS), "cooldown_s": optional(number(0))}, p)
            if not trigger["watcher"].strip():
                _error(f"{p}.watcher", "expected a watcher name")
        else:
            if seen_timer:
                _error(p, "at most one every_s trigger per workflow")
            seen_timer = True
            fields(trigger, {"every_s": POS, "variance_pct": optional(PERCENT)}, p)


WF = {"name": text, "description": text, "order": number(-100000, integer=True),
      "enabled_default": boolean, "inactive": boolean, "manual_only": boolean,
      "ignore_action_lock": boolean, "yield_urgent": boolean,
      "triggers": _validate_triggers,
      "log_level": optional(LOG), "log_level_step": optional(LOG), "log_level_busy": optional(LOG),
      "steps": lambda v, p: None}
# Leaf condition kinds of features/workflows.py (@condition registry; kept here
# so validation does not import the engine, tests/test_workflow_engine.py
# checks both lists are equal).
CONDITION_LEAF_KINDS = ("template_visible", "template_not_visible", "level_eq", "level_gte",
    "level_lte", "floor_eq", "floor_gte", "floor_lte", "last_step_ok", "last_step_failed", "star_floor_active",
    "star_floor_inactive", "target_active", "target_inactive", "target_farming", "target_farming_w2", "target_collecting",
    "floor_free", "delve_on", "delve_active", "bomb_count_gt", "upgrades_buy_on", "upgrades_buy_off",
    "buy_action_none", "buy_action_pickaxe", "buy_action_exp_gain", "buy_action_buy_all",
    "exp_gain_pending", "exp_gain_rush", "buy_all_spent", "sell_surplus_on", "sell_targets_on", "contract_follow_on", "prestige_transmuter_on",
    "pets_mode", "contract_plan_deep", "contract_plan_fight")
CONDITION_COMBINATORS = ("all", "any", "not")
MAX_CONDITION_DEPTH = 6          # combinator nesting (features/workflows.py has the same bound)
MAX_IF_DEPTH = 3                 # default of settings.WORKFLOWS_MAX_IF_DEPTH
CONDITION = {"kind": choice(*CONDITION_LEAF_KINDS), "template": text,
    "bomb": optional(choice("gem", "cherry", "battery", "d20", "basic", "chain", "exp", "mega", "infinity")),
    "roi": optional_roi, "threshold": UNIT,
    # bomb_count_gt also takes "excess" (settings.BOMB_EXCESS without the BOMB_EXCESS_CLEAR switch)
    "value": optional(lambda v, p: None if v == "excess" else number(0, 100000, integer=True)(v, p)),
    "use_prev_screenshot": boolean}


def _validate_condition(cond, path, enabled, depth=1):
    """One condition: a leaf kind or an all/any/not combinator, nested at
    most MAX_CONDITION_DEPTH levels (the outermost condition is level 1)."""
    if depth > MAX_CONDITION_DEPTH:
        _error(path, f"conditions nested deeper than {MAX_CONDITION_DEPTH} levels")
    if not isinstance(cond, dict):
        _error(path, "expected object")
    if "kind" not in cond:
        _error(f"{path}.kind", "required")
    kind = cond["kind"]
    if kind in ("all", "any"):
        fields(cond, {"kind": text, "conditions": lambda v, p: None}, path)
        children = cond.get("conditions")
        if not isinstance(children, list) or not children:
            _error(f"{path}.conditions", f"'{kind}' needs a nonempty list of conditions")
        for i, child in enumerate(children):
            _validate_condition(child, f"{path}.conditions[{i}]", enabled, depth + 1)
        return
    if kind == "not":
        fields(cond, {"kind": text, "condition": lambda v, p: None}, path)
        if not isinstance(cond.get("condition"), dict):
            _error(f"{path}.condition", "'not' needs one condition object")
        _validate_condition(cond["condition"], f"{path}.condition", enabled, depth + 1)
        return
    if not isinstance(kind, str) or kind not in CONDITION_LEAF_KINDS:
        _error(f"{path}.kind", "expected " + "/".join(CONDITION_LEAF_KINDS + CONDITION_COMBINATORS))
    fields(cond, CONDITION, path)
    if enabled:
        if kind.startswith("template_"):
            relative_path(cond.get("template", ""), f"{path}.template")
        if kind.startswith("level_"):
            number(1, 999, integer=True)(cond.get("value"), f"{path}.value")


def _uses_prev_screenshot(cond) -> bool:
    if not isinstance(cond, dict):
        return False
    if cond.get("use_prev_screenshot"):
        return True
    children = cond.get("conditions") if isinstance(cond.get("conditions"), list) else []
    return any(_uses_prev_screenshot(c) for c in children + [cond.get("condition")])


def _validate_expect(value, path, enabled):
    """A verified tap's expectation: "changed" or one condition. Its
    template checks must look at fresh frames, so use_prev_screenshot is
    rejected anywhere inside (it would compare the frame before the tap)."""
    if value == "changed":
        return
    if not isinstance(value, dict):
        _error(path, 'expected "changed" or a condition object')
    _validate_condition(value, path, enabled)
    if _uses_prev_screenshot(value):
        _error(path, "use_prev_screenshot is not allowed in an expectation (it needs fresh frames)")


def _validate_settle(value, path, enabled):
    """A step's post-action settle: one condition, polled on fresh frames
    after the step's own taps (read only, never re-taps). Conditions only (no
    "changed"), and no use_prev_screenshot anywhere inside."""
    if not isinstance(value, dict):
        _error(path, "expected a condition object")
    _validate_condition(value, path, enabled)
    if _uses_prev_screenshot(value):
        _error(path, "use_prev_screenshot is not allowed in a settle (it needs fresh frames)")


def _validate_steps(steps, path, definitions, depth=0, inactive=False, max_if_depth=MAX_IF_DEPTH):
    if not isinstance(steps, list):
        _error(path, "expected list of steps")
    for i, step in enumerate(steps):
        sp = f"{path}[{i}]"
        if (not isinstance(step, dict) or not isinstance(step.get("type"), str)
                or step["type"] not in STEPS):
            _error(sp, "unknown or missing step type")
        kind = step["type"]
        if kind == "swipe" and step.get("area") == [0]:
            # Older editor versions encoded a blank area as [0]; runtime used
            # the default area. Preserve that behavior without accepting other
            # malformed rectangles.
            step["area"] = None
        fields(step, {**COMMON, **STEPS[kind]}, sp)
        if kind == "target_upgrade" and step.get("page") == "challenge" and step.get("farm") is False:
            # a challenge has no row to buy (CodeRabbit, PR #44)
            _error(f"{sp}.farm", "a challenge target cannot be buy-only")
        if kind == "target_upgrade" and step.get("page") == "upgrades":
            if not isinstance(step.get("row"), str) or not step["row"].strip():
                _error(f"{sp}.row", "required for page upgrades")
            level = step.get("level")
            if level is None or (isinstance(level, str) and not level.strip()):
                _error(f"{sp}.level", "required for page upgrades")
            if step.get("farm") is False:
                _error(f"{sp}.farm", "page upgrades cannot be buy-only (farm: false)")
        if kind == "target_upgrade" and step.get("farm_floor") not in (None, "") \
                and step.get("page") != "upgrades":
            _error(f"{sp}.farm_floor", "only for page upgrades")
        disabled = inactive or step.get("_disabled", False)
        if not disabled:
            for key in {"tap_roi": ("roi",), "tap_xy": ("x", "y"), "tap_while_lit": ("x", "y"),
                        "rainbow_check": ("roi",), "hold_and_wiggle": ("roi",),
                        "call_workflow": ("target",), "trigger_workflow": ("target",),
                        "use_items": ("items",),
                        "item_cooldown": ("key",),
                        "click_template": ("template",), "click_rotating": ("template",)}.get(kind, ()):
                if step.get(key) is None or step.get(key) == "":
                    _error(f"{sp}.{key}", "required for enabled step")
            if kind in ("call_workflow", "trigger_workflow") and step["target"] not in definitions:
                _error(f"{sp}.target", "unknown workflow")
        if kind in ("click_template", "click_rotating") and step.get("template"):
            relative_path(step["template"], f"{sp}.template")
        if kind in ("click_template", "tap_xy") and step.get("expect") not in (None, ""):
            _validate_expect(step["expect"], f"{sp}.expect", not disabled)
        if kind in ("click_template", "click_rotating", "tap_xy", "tap_roi", "swipe") \
                and step.get("settle") not in (None, ""):
            _validate_settle(step["settle"], f"{sp}.settle", not disabled)
        if kind == "rainbow_check":
            buckets = step.get("hue_buckets") or 12
            minimum = step.get("min_hue_buckets") if step.get("min_hue_buckets") not in (None, "") else 5
            if minimum > buckets:
                _error(f"{sp}.min_hue_buckets", "must not exceed hue_buckets")
        if kind == "if":
            if depth >= max_if_depth:
                _error(sp, f"if blocks nested deeper than {max_if_depth} levels "
                           "(settings WORKFLOWS_MAX_IF_DEPTH)")
            branches = step.get("branches", [])
            if not isinstance(branches, list):
                _error(f"{sp}.branches", "expected list")
            for bi, branch in enumerate(branches):
                bp = f"{sp}.branches[{bi}]"
                fields(branch, {"condition": lambda v, p: None, "steps": lambda v, p: None}, bp)
                _validate_condition(branch.get("condition", {}), f"{bp}.condition", not disabled)
                _validate_steps(branch.get("steps", []), f"{bp}.steps", definitions, depth + 1, disabled,
                                max_if_depth)
            otherwise = step.get("else_steps")
            _validate_steps([] if otherwise is None else otherwise,
                            f"{sp}.else_steps", definitions, depth + 1, disabled, max_if_depth)


def _step_edges(steps, triggers, calls):
    """trigger_workflow and call_workflow targets of enabled steps, including
    the steps inside if branches and else."""
    for step in steps if isinstance(steps, list) else ():
        if not isinstance(step, dict) or step.get("_disabled"):
            continue
        kind, target = step.get("type"), step.get("target")
        if kind == "trigger_workflow" and target:
            triggers.add(target)
        elif kind == "call_workflow" and target:
            calls.add(target)
        elif kind == "if":
            for branch in step.get("branches") or []:
                if isinstance(branch, dict):
                    _step_edges(branch.get("steps"), triggers, calls)
            _step_edges(step.get("else_steps"), triggers, calls)


def _check_trigger_cycles(data):
    """Reject every cycle of trigger_workflow edges. A workflow triggers what
    its own steps trigger and what the workflows it calls trigger. A cycle
    behind an if is rejected too: validation cannot tell whether the
    condition ever turns false."""
    direct = {}
    for slug, workflow in data.items():
        triggers, calls = set(), set()
        _step_edges(workflow.get("steps"), triggers, calls)
        direct[slug] = (triggers, calls)

    def reachable(slug):
        seen, todo, out = set(), [slug], set()
        while todo:
            current = todo.pop()
            if current in seen or current not in direct:
                continue
            seen.add(current)
            triggers, calls = direct[current]
            out |= triggers
            todo.extend(calls)
        return out

    graph = {slug: sorted(t for t in reachable(slug) if t in direct) for slug in direct}
    done, path = set(), []

    def visit(slug):
        if slug in path:
            cycle = path[path.index(slug):] + [slug]
            _error(f"workflows.{cycle[0]}.steps", "trigger cycle: " + " -> ".join(cycle))
        if slug in done:
            return
        path.append(slug)
        for target in graph[slug]:
            visit(target)
        path.pop()
        done.add(slug)

    for slug in sorted(graph):
        visit(slug)


def validate_workflows(data, max_if_depth=MAX_IF_DEPTH):
    """Validate workflow definitions; `max_if_depth` is the caller's
    settings.WORKFLOWS_MAX_IF_DEPTH (validation does not import settings)."""
    if not isinstance(data, dict):
        _error("workflows", "expected object keyed by workflow slug")
    data = copy.deepcopy(data)
    for slug, workflow in data.items():
        if not isinstance(slug, str) or not slug.strip():
            _error("workflows", "workflow slug must be a nonempty string")
        path = f"workflows.{slug}"
        fields(workflow, WF, path)
        for trigger in workflow.get("triggers") or []:
            for key in ("priority", "expires_s", "cooldown_s", "variance_pct"):
                if trigger.get(key) == "":
                    trigger[key] = None
        _validate_steps(workflow.get("steps", []), f"{path}.steps", data,
                        inactive=workflow.get("inactive", False), max_if_depth=max_if_depth)
    _check_trigger_cycles(data)
    return data
