# config/user_overrides.py
import warnings
from pathlib import Path

from config import registry, settings_migration, strategies
from config.validation import validate_settings
from config.json_store import document_lock, read_json, atomic_write_json


def migrate_founders_settings(overrides: dict) -> dict:
    """Normalize legacy Founders settings without changing the input or disk.

    Snapshot inherited Lootbug overrides once; explicit Founders values win.
    After saving the normalized document, future Lootbug edits are independent.
    """
    result = dict(overrides)
    legacy = result.pop("lootbug_founders", None)
    if isinstance(legacy, dict):
        founders = {}
        lootbug = result.get("lootbug", {})
        for suffix in (
            "CHECK_INTERVAL_S", "BUSY_RETRY_S", "MATCH_THRESHOLD",
            "SCREEN_REUSE_AGE_S", "TAP_JITTER_PX", "LOG_LEVEL_CLICK", "LOG_LEVEL_BUSY",
        ):
            key = "LOOTBUG_" + suffix
            if key in lootbug:
                founders["FOUNDERS_" + suffix] = lootbug[key]
        for key, value in legacy.items():
            if key.startswith("LOOTBUG_FOUNDERS_"):
                founders[key.removeprefix("LOOTBUG_")] = value
        founders.update(result.get("founders", {}))
        result["founders"] = founders
    if "founders" in result:
        founders = dict(result["founders"])
        if "FOUNDERS_CHECK_INTERVAL_S" in founders:
            founders.setdefault("FOUNDERS_CHECK_INTERVAL_S_FIRST",
                                founders.pop("FOUNDERS_CHECK_INTERVAL_S"))
        if "FOUNDERS_ENABLED" in founders:
            startup = dict(result.get("startup_defaults", {}))
            startup.setdefault("FOUNDERS_ENABLED", founders.pop("FOUNDERS_ENABLED"))
            result["startup_defaults"] = startup
        for key in ("FOUNDERS_CLOSE_ROI", "FOUNDERS_CLOSE_TEMPLATE", "FOUNDERS_POST_CLICK_DELAY_S"):
            founders.pop(key, None)
        result["founders"] = founders
    return result


def validate_screenshot_settings(values: dict) -> dict:
    """Validate against the shared schema and retain existing numeric coercion."""
    validate_settings({"screenshot_capture": values})
    result = dict(values)
    if "SCREENSHOT_CAPTURE_ATTEMPTS" in result:
        result["SCREENSHOT_CAPTURE_ATTEMPTS"] = int(result["SCREENSHOT_CAPTURE_ATTEMPTS"])
    if "SCREENSHOT_RETRY_DELAY_S" in result:
        result["SCREENSHOT_RETRY_DELAY_S"] = float(result["SCREENSHOT_RETRY_DELAY_S"])
    return result


def _strategy_section(overrides: dict) -> dict:
    """Clean the strategy store; unreadable values are dropped with a warning and
    a broken section reads as deep with prestige never (plan section 2.2)."""
    clean, problems = strategies.normalize_section(overrides)
    for problem in problems:
        warnings.warn(problem, RuntimeWarning)
    return clean


def normalize_user_settings(overrides: dict) -> dict:
    """Migrate feature settings and remove obsolete Lootbug bonus selection settings.

    The strategy store is cleaned on its own (review follow-up 4, CR F5): a
    null or broken `strategy` section must not cost the other sections (an
    unreadable ADB override, for example) by failing the whole load. The
    generic section check still applies to every other section."""
    if not isinstance(overrides, dict):
        raise ValueError("settings: expected object")
    result = dict(overrides)
    # Phase 6: moved keys and the keys kept for a rollback since phase 2 are
    # renamed or dropped in memory here. The file itself is rewritten once by
    # settings_migration.migrate_file after the strategy store has read the old
    # values (features.policy.strategy.ensure_store).
    result, _ = settings_migration.migrate_sections(result)
    has_strategy = "strategy" in result
    strategy_value = result.pop("strategy", None)
    for section, values in result.items():
        if not isinstance(values, dict):
            raise ValueError(f"settings.{section}: expected object")
    result = migrate_founders_settings(result)
    if "detect_level" in result:
        level = dict(result["detect_level"])
        if "DETECT_LEVEL_ENABLED" in level:
            startup = dict(result.get("startup_defaults", {}))
            # Preserve the old effective precedence once, then expose one switch.
            startup["detect_level_enabled"] = level.pop("DETECT_LEVEL_ENABLED")
            result["startup_defaults"] = startup
        result["detect_level"] = level
    if "freebies" in result:
        freebies = dict(result["freebies"])
        if "FREEBIES_CHECK_INTERVAL_S" in freebies:
            freebies.setdefault("FREEBIES_CHECK_INTERVAL_S_FIRST",
                                freebies.pop("FREEBIES_CHECK_INTERVAL_S"))
        result["freebies"] = freebies
    if "screenshot_capture" in result:
        result["screenshot_capture"] = validate_screenshot_settings(result["screenshot_capture"])
    if "lootbug" in result:
        lootbug = dict(result["lootbug"])
        for key in (
            "LOOTBUG_BUY_GEM_UPGRADES_ENABLED", "LOOTBUG_BONUS_DETECT_ROI",
            "LOOTBUG_BONUS_DOUBLE_CLICK_DELAY_S", "LOOTBUG_BONUS_TEMPLATE_GLOB",
            "LOOTBUG_BONUS_TEMPLATE", "LOOTBUG_CLOSE_ROI", "LOOTBUG_CLOSE_TEMPLATE",
        ):
            lootbug.pop(key, None)
        for key, old, new in (
            ("LOOTBUG_BONUS_BUY_ROI", (540, 846, 695, 914), (310, 370, 505, 672)),
        ):
            if isinstance(lootbug.get(key), (list, tuple)) and tuple(lootbug[key]) == old:
                lootbug[key] = list(new)
        result["lootbug"] = lootbug
    if "startup_defaults" in result:
        startup = dict(result["startup_defaults"])
        startup.pop("lootbug_buy_bonus", None)
        result["startup_defaults"] = startup
    if has_strategy:
        result["strategy"] = _strategy_section(strategy_value)
    if "transmute_hold" in result:
        # Owner 2026-12-13: the "inverted" hold mode is now called
        # "transmute+pulse"; a saved old name is rewritten here (validation
        # knows only the new one) instead of being dropped to "off".
        from features.policy import hold_bands
        hold = dict(result["transmute_hold"])
        if isinstance(hold.get("TRANSMUTE_HOLD"), str) and \
                hold_bands.canon(hold["TRANSMUTE_HOLD"]) in hold_bands.LABELS:
            hold["TRANSMUTE_HOLD"] = hold_bands.label(hold_bands.canon(hold["TRANSMUTE_HOLD"]))
        if isinstance(hold.get("TRANSMUTE_HOLD_BANDS"), str):
            hold["TRANSMUTE_HOLD_BANDS"] = hold_bands.rename_text(hold["TRANSMUTE_HOLD_BANDS"])
        result["transmute_hold"] = hold
    if "stars" in result and result["stars"].get("STAR_PREFER_ZONE") == "stone_2_6":
        # Owner 2026-12-13: the strict 2-6 Stone target became the plain 2-7
        # one; the saved old name is rewritten instead of dropped to "auto".
        result["stars"] = {**result["stars"], "STAR_PREFER_ZONE": "stone_2_7"}
    if "tuning" in result:
        # Phase 4d (CodeRabbit F2): `tuning.SUIT_ACTUATE` was phase 4c's key for
        # the single-suit actuator. It is DROPPED, deliberately not migrated:
        # `SUIT_PROTOCOL_ACTUATE` gates a different actuator (the pair protocol),
        # and the live interim switch is `floors.SUIT_SWITCH`, whose own value is
        # preserved here. Left unknown, one old key would fail the whole file's
        # validation and silently drop every other owner override.
        tuning = dict(result["tuning"])
        if tuning.pop("SUIT_ACTUATE", None) is not None:
            warnings.warn("settings.tuning.SUIT_ACTUATE: retired in phase 4d; dropped (not migrated: "
                          "tuning.SUIT_PROTOCOL_ACTUATE is a different switch, floors.SUIT_SWITCH is "
                          "the live one)", RuntimeWarning)
        result["tuning"] = tuning
    return validate_settings(result)


def settings_path(base_dir: Path) -> Path:
    return base_dir / "config" / "user_settings.json"


def load_strategy_section(base_dir: Path):
    """(section, warnings) from user_settings.json, or None when the file or the
    strategy section is missing. Raises OSError/ValueError when the file itself
    cannot be read (the caller then keeps a never-prestige strategy)."""
    path = settings_path(base_dir)
    if not path.exists():
        return None
    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError("settings: expected an object")
    if "strategy" not in data:
        return None
    return strategies.normalize_section(data["strategy"])


def save_strategy_section(base_dir: Path, section: dict) -> dict:
    """Write the validated strategy section, leaving every other saved key in
    place (the old mode settings stay for a rollback until phase 6)."""
    path = settings_path(base_dir)
    clean = strategies.validate_section(section)
    with document_lock():
        data = read_json(path) if path.exists() else {}
        if not isinstance(data, dict):
            raise ValueError("settings: expected an object")
        data["strategy"] = clean
        atomic_write_json(path, data)
    return clean


# Keys dropped by the last load_user_settings (section.KEY: reason); the bot
# logs them at startup. Coordinator 2026-12-12: one bad key (an unknown field
# after a rollback, a value outside a tightened range) used to drop EVERY
# saved override and start the bot on defaults.
DROPPED = {}


def salvage_user_settings(raw: dict) -> dict:
    """Normalize `raw` keeping every override that validates on its own
    next to the ones already kept; record the others (a retired key, an
    unknown section, a value outside a tightened range) in DROPPED.

    Shared by `load_user_settings` at startup and the dashboard's settings
    API (`web/config_api._saved_overrides`), so a file written by an older or
    a newer build never costs the other overrides - nor a 500 on the settings
    page (2026-12-13, the `ARBITER_AUTOFIRE` section)."""
    DROPPED.clear()
    kept = {}
    for section, values in raw.items():
        if not isinstance(values, dict):
            DROPPED[str(section)] = "expected object"
            continue
        for key, value in values.items():
            trial = {s: dict(v) for s, v in kept.items()}
            trial.setdefault(section, {})[key] = value
            try:
                normalize_user_settings(trial)
            except (ValueError, TypeError) as exc:
                DROPPED[f"{section}.{key}"] = str(exc)
                continue
            kept = trial
    return normalize_user_settings(kept) if kept else {}
def dropped_settings() -> dict:
    """What the last `salvage_user_settings` (or `load_user_settings`) dropped."""
    return dict(DROPPED)


def startup_workflows_enabled(base_dir: Path) -> bool:
    """Whether a saved startup_defaults.workflows_enabled lets the bot start
    running. The setting no longer has a default or applies to a feature, but
    its saved boolean stays valid and is not dropped by normalization; a saved
    false starts the bot paused (docs/WATCHERS_PROPOSAL.md). Missing or invalid
    is True."""
    try:
        data = read_json(Path(base_dir) / "config" / "user_settings.json")
    except (OSError, ValueError, TypeError):
        return True
    startup = data.get("startup_defaults") if isinstance(data, dict) else None
    if not isinstance(startup, dict):
        return True
    return startup.get("workflows_enabled") is not False


def load_user_settings(base_dir: Path) -> dict:
    p = base_dir / "config" / "user_settings.json"
    if not p.exists():
        DROPPED.clear()
        return {}
    try:
        raw = read_json(p)
    except (OSError, ValueError, TypeError) as exc:
        DROPPED.clear()
        warnings.warn(f"Cannot load user settings; using defaults: {exc}", RuntimeWarning)
        return {}
    try:
        DROPPED.clear()
        return normalize_user_settings(raw)
    except (ValueError, TypeError) as exc:
        if not isinstance(raw, dict):
            DROPPED.clear()
            warnings.warn(f"Cannot load user settings; using defaults: {exc}", RuntimeWarning)
            return {}
        result = salvage_user_settings(raw)
        warnings.warn(f"User settings: kept the valid overrides, dropped {len(DROPPED)}: "
                      + "; ".join(f"{k} ({v})" for k, v in DROPPED.items()), RuntimeWarning)
        return result


def apply_overrides_to_settings(settings_globals: dict, overrides: dict):
    """Apply user_settings.json overrides to settings globals."""
    overrides = normalize_user_settings(overrides)
    for key, value in overrides.get("tapping", {}).items():
        settings_globals[key] = value
    capture = overrides.get("screenshot_capture", {})
    for key in ("SCREENSHOT_CAPTURE_ATTEMPTS", "SCREENSHOT_RETRY_DELAY_S",
                "SCREENSHOT_LOG_LEVEL", "SCREENSHOT_LOG_CACHE_HITS", "SCREENSHOT_CAPTURE_METHOD"):
        if key in capture:
            settings_globals[key] = capture[key]
    adb = overrides.get("adb", {})
    if "DEVICE" in adb:
        settings_globals["DEVICE"] = adb["DEVICE"]
    if "ADB_AUTO_CONNECT" in adb:
        settings_globals["ADB_AUTO_CONNECT"] = adb["ADB_AUTO_CONNECT"]
    if "ADB_CONNECT_TIMEOUT" in adb:
        settings_globals["ADB_CONNECT_TIMEOUT"] = adb["ADB_CONNECT_TIMEOUT"]
    if "ADB_MAX_RETRIES" in adb:
        settings_globals["ADB_MAX_RETRIES"] = adb["ADB_MAX_RETRIES"]
    if "ADB_SCAN_PORTS" in adb:
        settings_globals["ADB_SCAN_PORTS"] = adb["ADB_SCAN_PORTS"]
    if "EMULATOR_GRPC_DISCOVERY_FILE" in adb:
        settings_globals["EMULATOR_GRPC_DISCOVERY_FILE"] = adb["EMULATOR_GRPC_DISCOVERY_FILE"]

    scroll = overrides.get("scroll", {})
    _scroll_keys = (
        "SCROLL_DEFAULT_AREA",
        "SCROLL_DEFAULT_SPEED",
        "SCROLL_DURATION_SLOW_MS",
        "SCROLL_DURATION_MID_MS",
        "SCROLL_DURATION_FAST_MS",
        "SCROLL_DISTANCE_SLOW_PX",
        "SCROLL_DISTANCE_MID_PX",
        "SCROLL_DISTANCE_FAST_PX",
        "SCROLL_EDGE_PADDING_PX",
        "SCROLL_LOG_LEVEL",
    )
    for k in _scroll_keys:
        if k in scroll:
            v = scroll[k]
            # SCROLL_DEFAULT_AREA comes back as list from JSON — coerce to tuple
            if k == "SCROLL_DEFAULT_AREA" and isinstance(v, list):
                try:
                    v = tuple(int(x) for x in v)
                except Exception:
                    continue
            settings_globals[k] = v

    running = overrides.get("running_detection", {})
    _running_keys = (
        "RUNNING_ROI",
        "RUNNING_MATCH_THRESHOLD",
        "RUNNING_CHECK_CACHE_AGE_S",
        "RUNNING_LOG_LEVEL",
    )
    for k in _running_keys:
        if k in running:
            v = running[k]
            if k == "RUNNING_ROI" and isinstance(v, list):
                try:
                    v = tuple(int(x) for x in v)
                except Exception:
                    continue
            settings_globals[k] = v

    freebies = overrides.get("freebies", {})
    _freebies_keys = (
        "FREEBIES_CHECK_INTERVAL_S_FIRST", "FREEBIES_CHECK_INTERVAL_S_SLOW",
        "FREEBIES_GAUGE_TRIGGER", "FREEBIES_GAUGE_EVERY_S", "FREEBIES_SAFETY_INTERVAL_S",
        "FREEBIES_DETECT_ROI",
        "FREEBIES_CLAIM_ROI",
        "FREEBIES_MATCH_THRESHOLD",
        "FREEBIES_SCROLL_ATTEMPTS",
        "FREEBIES_SCROLL_TO_TOP_COUNT",
        "FREEBIES_POST_OPEN_DELAY_S",
        "FREEBIES_TAP_JITTER_PX",
        "FREEBIES_DIAMONDS_PER_CLAIM",
        "FREEBIES_LOG_LEVEL",
        "FREEBIES_LOG_LEVEL_CLAIMED",
        "FREEBIES_CLOSE_ROI",
        "FREEBIES_CLOSE_TEMPLATE",
        "FREEBIES_POST_CLAIM_DELAY_S",
    )
    for k in _freebies_keys:
        if k in freebies:
            v = freebies[k]
            if k in ("FREEBIES_DETECT_ROI", "FREEBIES_CLAIM_ROI", "FREEBIES_CLOSE_ROI") and isinstance(v, list):
                try:
                    v = tuple(int(x) for x in v)
                except Exception:
                    continue
            settings_globals[k] = v

    lootbug = overrides.get("lootbug", {})
    _lootbug_keys = (
        "LOOTBUG_CHECK_INTERVAL_S",
        "LOOTBUG_INTERVAL_VARIANCE_PCT",
        "LOOTBUG_BUSY_RETRY_S",
        "LOOTBUG_DETECT_ROI",
        "LOOTBUG_MATCH_THRESHOLD",
        "LOOTBUG_SCREEN_REUSE_AGE_S",
        "LOOTBUG_TAP_JITTER_PX",
        "LOOTBUG_POST_CLICK_DELAY_S",
        "LOOTBUG_LOG_LEVEL",
        "LOOTBUG_LOG_LEVEL_DETECT",
        "LOOTBUG_LOG_LEVEL_CLICK",
        "LOOTBUG_LOG_LEVEL_BUSY",
        "LOOTBUG_LOG_LEVEL_BONUS",
        "LOOTBUG_BONUS_BUY_TEMPLATE",
        "LOOTBUG_BONUS_BUY_ROI",
        "LOOTBUG_BONUS_TAP_JITTER_PX",
        "LOOTBUG_BUY_RETRY_S",
        "LOOTBUG_BUY_MAX_ATTEMPTS", "LOOTBUG_FOUNDERS_LOOKAHEAD_S",
        "LOOTBUG_TRIGGER_FOUNDERS_ON_BUY_FAILURE",
        "LOOTBUG_CLOSE_POPUP", "LOOTBUG_POPUP_CLOSE_TEMPLATE", "LOOTBUG_POPUP_CLOSE_ROI",
        "LOOTBUG_BANK_TEMPLATE", "LOOTBUG_BANK_ROI", "LOOTBUG_BANK_THRESHOLD",
    )
    _lootbug_roi_keys = ("LOOTBUG_DETECT_ROI", "LOOTBUG_BONUS_BUY_ROI", "LOOTBUG_POPUP_CLOSE_ROI", "LOOTBUG_BANK_ROI")
    for k in _lootbug_keys:
        if k in lootbug:
            v = lootbug[k]
            if k in _lootbug_roi_keys and isinstance(v, list):
                try:
                    v = tuple(int(x) for x in v)
                except Exception:
                    continue
            settings_globals[k] = v

    founders = overrides.get("founders", {})
    for key in (
        "FOUNDERS_CHECK_INTERVAL_S_FIRST", "FOUNDERS_CHECK_INTERVAL_S_SLOW",
        "FOUNDERS_BUSY_RETRY_S",
        "FOUNDERS_MAX_CLAIMS_PER_CYCLE",
        "FOUNDERS_DETECT_ROI", "FOUNDERS_TEMPLATE", "FOUNDERS_MATCH_THRESHOLD",
        "FOUNDERS_SCREEN_REUSE_AGE_S", "FOUNDERS_TAP_JITTER_PX",
        "FOUNDERS_LOG_LEVEL", "FOUNDERS_LOG_LEVEL_CLICK", "FOUNDERS_LOG_LEVEL_BUSY",
    ):
        if key in founders:
            value = founders[key]
            if key == "FOUNDERS_DETECT_ROI" and isinstance(value, list):
                value = tuple(int(x) for x in value)
            settings_globals[key] = value

    for key, value in overrides.get("smart_craft", {}).items():
        settings_globals[key] = tuple(int(c) for c in value) if key == "SMART_CRAFT_LIST_ROI" else value

    for key, value in overrides.get("items", {}).items():
        if key.startswith("ITEMS_"):
            settings_globals[key] = value

    registry.apply_overrides(overrides, settings_globals)  # migrated sections (bombs, arbiter, star_stream)

    for key, value in overrides.get("star_catcher", {}).items():
        if key.startswith("STAR_CATCHER_"):
            settings_globals[key] = value

    for key, value in overrides.get("flight_recorder", {}).items():
        if key.startswith("FLIGHT_RECORDER_"):
            settings_globals[key] = value

    for key, value in overrides.get("stuck_guard", {}).items():
        if key.startswith("STUCK_GUARD_"):
            settings_globals[key] = value

    for key, value in overrides.get("emulator", {}).items():
        if key.startswith("EMULATOR_"):
            settings_globals[key] = value

    sd = overrides.get("startup_defaults", {})
    if "SMART_CRAFT_ENABLED" in sd:
        settings_globals["SMART_CRAFT_ENABLED"] = bool(sd["SMART_CRAFT_ENABLED"])
    for key, target in (("gem_statistics_enabled", "GEM_STATISTICS_ENABLED_DEFAULT"),
                        ("screenshot_visible", "SCREENSHOT_VISIBLE_DEFAULT")):
        if key in sd:
            settings_globals[target] = sd[key]
    for key, value in overrides.get("notices", {}).items():
        settings_globals[key] = tuple(int(c) for c in value) if key == "NOTICES_DETECT_ROI" else value
    if "NOTICES_ENABLED" in sd:
        settings_globals["NOTICES_ENABLED"] = sd["NOTICES_ENABLED"]
    if "STAR_CATCHER_ENABLED" in sd:
        settings_globals["STAR_CATCHER_ENABLED"] = bool(sd["STAR_CATCHER_ENABLED"])
    if "FOUNDERS_ENABLED" in sd:
        settings_globals["FOUNDERS_ENABLED"] = bool(sd["FOUNDERS_ENABLED"])
    if "freebies_enabled" in sd:
        settings_globals["FREEBIES_ENABLED_DEFAULT"] = bool(sd["freebies_enabled"])
    if "lootbug_enabled" in sd:
        settings_globals["LOOTBUG_ENABLED_DEFAULT"] = bool(sd["lootbug_enabled"])
    if "detect_level_enabled" in sd:
        settings_globals["DETECT_LEVEL_ENABLED"] = bool(sd["detect_level_enabled"])
    if "detect_floor_enabled" in sd:
        settings_globals["DETECT_FLOOR_ENABLED"] = bool(sd["detect_floor_enabled"])

    dl = overrides.get("detect_level", {})
    _dl_keys = (
        "DETECT_LEVEL_ROI",
        "DETECT_LEVEL_INTERVAL_S",
        "DETECT_LEVEL_THRESHOLD",
        "DETECT_LEVEL_CACHE_MAX_AGE_S",
        "DETECT_LEVEL_NMS_MIN_DX_PX",
        "DETECT_LEVEL_LOG_LEVEL",
    )
    for k in _dl_keys:
        if k in dl:
            v = dl[k]
            if k == "DETECT_LEVEL_ROI" and isinstance(v, list):
                try:
                    v = tuple(int(x) for x in v)
                except Exception:
                    continue
            settings_globals[k] = v

    df = overrides.get("detect_floor", {})
    for k in ("DETECT_FLOOR_ROI", "DETECT_FLOOR_INTERVAL_S", "DETECT_FLOOR_MAX_DIST",
              "DETECT_FLOOR_MARGIN", "DETECT_FLOOR_CACHE_MAX_AGE_S", "DETECT_FLOOR_LEARN",
              "DETECT_FLOOR_LOG_LEVEL"):
        if k in df:
            v = df[k]
            if k == "DETECT_FLOOR_ROI" and isinstance(v, list):
                try:
                    v = tuple(int(x) for x in v)
                except Exception:
                    continue
            settings_globals[k] = v

    workflows = overrides.get("workflows", {})
    _workflow_keys = (
        "WF_INTERVAL_VARIANCE_PCT",
        "WORKFLOWS_TAP_JITTER_PX",
        "WORKFLOWS_SCREEN_REUSE_AGE_S",
        "WORKFLOWS_BUSY_RETRY_S",
        "WORKFLOWS_MAX_IF_DEPTH",
        "WORKFLOWS_LOG_LEVEL",
        "WORKFLOWS_LOG_LEVEL_STEP",
        "WORKFLOWS_LOG_LEVEL_BUSY",
    )
    for k in _workflow_keys:
        if k in workflows:
            settings_globals[k] = workflows[k]

    scr = overrides.get("screenshot_viewer", {})
    if "SCREENSHOT_VIEWER_FILES" in scr:
        v = scr["SCREENSHOT_VIEWER_FILES"]
        if isinstance(v, list):
            settings_globals["SCREENSHOT_VIEWER_FILES"] = [str(x) for x in v]
