# bot_app.py
"""Idle Obelisk Miner Bot - Application runtime

No configuration here! Everything lives in config/settings.py.
This file:
  - Propagates SUPPRESS_EXCEPTIONS via runtime_flags
  - Connects ADB
  - Starts feature workers and dispatches dashboard commands
"""

import time

import config.runtime_flags as runtime_flags
import config.app_state as state
from config.settings import (
    ADB,
    SUPPRESS_EXCEPTIONS, MAIN_LOOP_TICK,
)

import config.config_workflows as cfg
from core.adb_helper import ensure_connected, get_active_device
from core.file_logger import file_log, log_exception, bot_log


# ========= Propagate SUPPRESS_EXCEPTIONS =========
runtime_flags.SUPPRESS_EXCEPTIONS = SUPPRESS_EXCEPTIONS

# ========= Wire up config_workflows reference =========
state.cfg = cfg

# ========= ADB CONNECTION =========
if not ensure_connected(log_fn=file_log):
    print("\nWARNING: No emulator found! Bot will retry on first ADB call.\n", flush=True)

# ========= Log startup =========
active_dev = get_active_device()
file_log(f"[STARTUP] ADB: {ADB} | Device: {active_dev}")
file_log(f"[STARTUP] SUPPRESS_EXCEPTIONS={SUPPRESS_EXCEPTIONS} | MAIN_LOOP_TICK={MAIN_LOOP_TICK}s")


# ===========================================================
# run() - Feature lifecycle, command dispatch and game watchdog
# ===========================================================
def run():
    """Start the bot main loop."""
    file_log("[STARTUP] Idle Obelisk Miner Bot started - main loop running")
    try:  # one bad saved key no longer drops every override (config/user_overrides.DROPPED)
        from config import user_overrides
        for key, why in user_overrides.DROPPED.items():
            file_log(f"[STARTUP] WARNING: saved setting {key} dropped ({why}); its default applies")
    except Exception:
        pass
    print("Bot main loop started.", flush=True)

    # Apply startup defaults to runtime state
    _settings_mod = __import__("config.settings",
                               fromlist=["FREEBIES_ENABLED_DEFAULT", "LOOTBUG_ENABLED_DEFAULT"])
    state.freebies_enabled = bool(getattr(_settings_mod, "FREEBIES_ENABLED_DEFAULT", True))
    state.lootbug_enabled = bool(getattr(_settings_mod, "LOOTBUG_ENABLED_DEFAULT", False))
    state.founders_enabled = bool(getattr(_settings_mod, "FOUNDERS_ENABLED", False))
    state.notices_enabled = bool(getattr(_settings_mod, "NOTICES_ENABLED", False))
    state.smart_craft_enabled = bool(getattr(_settings_mod, "SMART_CRAFT_ENABLED", False))
    from config import user_overrides
    start_paused = not user_overrides.startup_workflows_enabled(_settings_mod.BASE_DIR)
    state.detect_level_enabled = bool(getattr(_settings_mod, "DETECT_LEVEL_ENABLED", True))
    state.detect_floor_enabled = bool(getattr(_settings_mod, "DETECT_FLOOR_ENABLED", True))
    state.star_catcher_enabled = bool(getattr(_settings_mod, "STAR_CATCHER_ENABLED", True))
    state.gem_statistics_enabled = _settings_mod.GEM_STATISTICS_ENABLED_DEFAULT
    state.screenshot_visible = _settings_mod.SCREENSHOT_VISIBLE_DEFAULT

    # Start features
    from features import freebies as freebies_feature
    from features import lootbug as lootbug_feature
    from features import founders as founders_feature
    from features import notices as notices_feature
    from features import workflows as workflows_feature
    from features import detect_level as detect_level_feature
    from features import detect_floor as detect_floor_feature
    from features import smart_craft as smart_craft_feature
    from features import floor_auto as floor_auto_feature
    from features import items as items_feature
    from features import emulator_restart as emulator_restart_feature
    from features import star_catcher as star_catcher_feature
    from features import mine_holds as mine_holds_feature
    from features import transmute_hold as transmute_hold_feature
    from features import overlay_guard as overlay_guard_feature
    freebies_feature.start()
    lootbug_feature.start()
    founders_feature.start()
    notices_feature.start()
    workflows_feature.start()
    detect_level_feature.start()
    detect_floor_feature.start()
    smart_craft_feature.start()
    floor_auto_feature.start()
    items_feature.start()
    emulator_restart_feature.start()
    star_catcher_feature.start()
    mine_holds_feature.start()
    transmute_hold_feature.start()
    overlay_guard_feature.start()
    from features.policy import strategy as strategy_policy
    strategy_policy.current()   # [STRATEGY] line at start (phase 1)
    bot_log(f"[STARTUP] Freebies feature armed (enabled={state.freebies_enabled})")
    bot_log(f"[STARTUP] Lootbug feature armed (enabled={state.lootbug_enabled})")
    bot_log(f"[STARTUP] Founders feature armed (enabled={state.founders_enabled})")
    bot_log(f"[STARTUP] Star catcher armed (enabled={state.star_catcher_enabled})")
    bot_log(f"[STARTUP] Workflows feature armed (start_paused={start_paused})")
    from core import flight_recorder, stuck_guard
    flight_recorder.log_startup()
    stuck_guard.start()

    # Main loop: central game-running watchdog + command dispatch.
    # Features consume state.game_running via their own is_game_running() checks.
    from core.game_state import is_game_running
    from web.app import command_queue
    from queue import Empty

    def _dispatch(c: str):
        bot_log(f"[CMD] {c}")
        if c == "freebies_toggle":
            freebies_feature.toggle()
        elif c == "lootbug_toggle":
            lootbug_feature.toggle()
        elif c == "founders_toggle":
            founders_feature.toggle()
        elif c == "notices_toggle":
            notices_feature.toggle()
        elif c == "star_catcher_toggle":
            star_catcher_feature.toggle()
        elif c == "smart_craft_toggle":
            smart_craft_feature.toggle()
        elif c == "detect_level_toggle":
            detect_level_feature.toggle()
        elif c == "detect_level_now":
            detect_level_feature.trigger_now()
        elif c == "detect_floor_toggle":
            detect_floor_feature.toggle()
        elif c == "detect_floor_now":
            detect_floor_feature.trigger_now()
        elif c in ("automation_pause_toggle", "automation_pause", "automation_resume"):
            # The dashboard sends the explicit commands: a toggle sent twice (double tap,
            # two browsers, a buffered resend after a reconnect) would undo itself.
            want = (not state.automation_paused) if c == "automation_pause_toggle" else c == "automation_pause"
            from features import auto_resume
            if c == "automation_resume":
                auto_resume.clear_startup_pause()
            if want == state.automation_paused:
                bot_log("[PAUSE] already " + ("paused" if want else "running"))
                return
            state.automation_paused = want
            auto_resume.note_pause(want)
            workflows_feature.note_pause_change()
            bot_log("[PAUSE] " + ("automation paused after the current action"
                                  if state.automation_paused else "automation resumed"))
            if not state.automation_paused:
                from features import drone_suits
                # Owner pause -> running: the protocol forgets the pair it wore and
                # restarts its hold (a manual suit change during the pause is re-read).
                drone_suits.resume_protocol()
                from features import detect_floor
                detect_floor.recheck_after_pause()   # the floor may have changed by hand
                workflows_feature.wake()
        elif c == "reload_cfg":
            workflows_feature.reload_workflows()
            bot_log("[CMD] reload_cfg: settings require process restart; workflow reload requested")
        elif c.startswith("wf_auto:"):
            workflows_feature.toggle_wf(c.split(":", 1)[1])
        elif c.startswith("wf_run:"):
            workflows_feature.manual_trigger(c.split(":", 1)[1])
        # Unknown commands are logged only — no-op.

    if start_paused:
        from features import auto_resume
        auto_resume.hold_startup_pause()
        _dispatch("automation_pause")

    while True:
        try:
            # Drain queued UI commands
            while True:
                try:
                    cmd_str = command_queue.get_nowait()
                except Empty:
                    break
                _dispatch(cmd_str)

            from features import auto_resume
            paused_min = auto_resume.due()
            if paused_min is not None:
                bot_log(f"[PAUSE] paused for {paused_min:.0f} min (AUTO_RESUME_PAUSE_MIN) "
                        "-> resuming automatically")
                _dispatch("automation_resume")

            is_game_running()
            time.sleep(MAIN_LOOP_TICK)
        except KeyboardInterrupt:
            print("\nBye.")
            break
        except Exception as e:
            log_exception(e, "main_loop")
            time.sleep(1.5)
