# web/state_builder.py - Bot state dictionary builder
"""
Builds the state dict pushed to dashboard clients every second.
"""
import datetime
import time


def _get_gem_statistics():
    """Safely fetch gem statistics."""
    try:
        from features.gem_statistics import get_gem_statistics
        return get_gem_statistics().get_stats()
    except Exception:
        return {}


def _backend_status():
    """Configured vs actual capture/input method (core/screen_cache), {} on error."""
    try:
        from core import screen_cache
        return screen_cache.backend_status()
    except Exception:
        return {}


def _pause_status(now):
    """features.auto_resume.status(); a failure must never break /api/state."""
    try:
        from features import auto_resume
        return auto_resume.status(now)
    except Exception:
        return None


def build_state_dict():
    """Build state dict for the web UI."""
    try:
        import config.app_state as state
        import config.settings as s
        import config.config_workflows as workflow_config
        from core.adb_helper import get_active_device, _connected

        now = time.time()
        today = datetime.date.fromtimestamp(now).isoformat()   # local date, as features/workflows._today

        # Build workflows list (sorted by user-defined order)
        wf_list = []
        with state.workflows_lock:
            items = [(slug, wf) for slug, wf in workflow_config.WORKFLOWS.items() if isinstance(wf, dict)]
            runtime = {slug: dict(rt) for slug, rt in state.workflows.items()}
            running = state.workflows_running
            master_enabled = state.workflows_master_enabled
            reload_status = state.workflows_reload_status
            reload_error = state.workflows_reload_error
        items.sort(key=lambda kv: (int(kv[1].get("order", 999)), kv[0]))
        try:
            from features.workflows import trigger_snapshot
            pending = trigger_snapshot()
        except Exception:
            pending = {}
        for slug, wf in items:
            rt = runtime.get(slug, {})
            next_due = float(rt.get("next_due_ts", 0.0))
            wf_list.append({
                "slug": slug,
                "name": wf.get("name", slug),
                "description": wf.get("description", ""),
                "order": int(wf.get("order", 999)),
                "inactive": bool(wf.get("inactive", False)),
                "manual_only": bool(wf.get("manual_only", False)),
                "interval_s": float(wf.get("interval_s", 60.0)),
                "enabled": bool(rt.get("enabled", False)),
                "next_due_ts": next_due,
                "next_remaining": max(0, int(next_due - now)) if next_due > 0 else 0,
                "last_run_ts": float(rt.get("last_run_ts", 0.0)),
                "last_status": rt.get("last_status", ""),
                "run_count": int(rt.get("run_count", 0)),
                "running": (running == slug),
                "step_count": len([st for st in (wf.get("steps") or []) if not st.get("_disabled")]),
                # Trigger queue (stage 1): who triggers it, last wait and outcome, pending run
                "trigger_source": rt.get("trigger_source", ""),
                "trigger_last_wait_s": rt.get("trigger_last_wait_s"),
                "trigger_last_outcome": rt.get("trigger_last_outcome", ""),
                "trigger_last_ts": float(rt.get("trigger_last_ts", 0.0) or 0.0),
                "trigger_pending": pending.get(slug),
                # Check-first workflows shown as a schedule (stage 2)
                "display": wf.get("display") or "",
                "last_hit_ts": float(rt.get("last_hit_ts", 0.0) or 0.0),
                "last_hit": rt.get("last_hit", ""),
                "hits_today": int(rt.get("hits_today", 0) or 0) if rt.get("hits_day") == today else 0,
                "last_late_s": rt.get("last_late_s"),
                "late_max_today_s": rt.get("late_max_today_s") if rt.get("late_day") == today else None,
            })

        return {
            "started": True,
            "game_running": state.game_running,
            "adb_connected": _connected,
            "adb_device": get_active_device(),
            "gems": {
                "collected": state.gem_collected,
            },
            "cooldowns": {
                "normal_remaining": max(0, int(state.gem_cooldown_until - now)),
            },
            "workflows_master_enabled": bool(master_enabled),
            "workflows": wf_list,
            "workflows_running": running,
            "workflows_reload_status": reload_status,
            "workflows_reload_error": reload_error,
            "gem_statistics_enabled": getattr(state, 'gem_statistics_enabled', True),
            "screenshot_visible": getattr(state, 'screenshot_visible', True),
            "gem_statistics": _get_gem_statistics() if getattr(state, 'gem_statistics_enabled', True) else {},
            "freebies": {
                "enabled": getattr(state, 'freebies_enabled', True),
                "claimed": getattr(state, 'freebies_claimed_count', 0),
                "diamonds": getattr(state, 'freebies_diamonds_total', 0),
                "last_claim_ts": getattr(state, 'freebies_last_claim_ts', 0.0),
                "next_check_ts": getattr(state, 'freebies_next_check_ts', 0.0),
                "gauge_full_count": getattr(state, 'freebies_gauge_full_count', 0),
                "next_check_remaining": max(0, int(getattr(state, 'freebies_next_check_ts', 0.0) - now)),
            },
            "detect_level": {
                "enabled": getattr(state, 'detect_level_enabled', True),
                "armed": int(getattr(state, 'detect_level_digits_loaded', 0)) > 0,
                "digits_loaded": int(getattr(state, 'detect_level_digits_loaded', 0)),
                "current": getattr(state, 'current_level', None),
                "last_ts": float(getattr(state, 'current_level_ts', 0.0)),
                "last_age": (int(now - getattr(state, 'current_level_ts', 0.0))
                             if getattr(state, 'current_level_ts', 0.0) > 0 else None),
                "next_check_ts": float(getattr(state, 'detect_level_next_check_ts', 0.0)),
                "next_check_remaining": max(0, int(getattr(state, 'detect_level_next_check_ts', 0.0) - now)),
                "last_error": getattr(state, 'detect_level_last_error', ""),
            },
            # The mine HUD's "Currencies" panel (features/currency_panel.py): the
            # dataset of the last scan, exposed like detect_level's current_level.
            "currency_panel": {
                "tabs": dict(getattr(state, 'currency_panel', None) or {}),
                "read": list(getattr(state, 'currency_panel_tabs', None) or []),
                "last_ts": float(getattr(state, 'currency_panel_ts', 0.0)),
                "last_age": (int(now - getattr(state, 'currency_panel_ts', 0.0))
                             if getattr(state, 'currency_panel_ts', 0.0) > 0 else None),
                "last_error": getattr(state, 'currency_panel_last_error', ""),
            },
            "detect_floor": {
                "enabled": getattr(state, 'detect_floor_enabled', True),
                "current": getattr(state, 'current_floor', None),
                "stale": bool(getattr(state, 'current_floor_stale', False)),
                "source": getattr(state, 'current_floor_source', ""),
                "profiles": int(getattr(state, 'detect_floor_profiles', 0)),
                "last_age": (int(now - getattr(state, 'current_floor_ts', 0.0))
                             if getattr(state, 'current_floor_ts', 0.0) > 0 else None),
                "next_check_ts": float(getattr(state, 'detect_floor_next_check_ts', 0.0)),
                "next_check_remaining": max(0, int(getattr(state, 'detect_floor_next_check_ts', 0.0) - now)),
                "last_match": getattr(state, 'detect_floor_last_match', ""),
                "checks": dict(getattr(state, 'detect_floor_checks', None) or {}),
                "last_error": getattr(state, 'detect_floor_last_error', ""),
                "recheck_failures": int(getattr(state, 'floor_recheck_failures', 0) or 0),
                "recheck_warning": str(getattr(state, 'floor_recheck_warning', "") or ""),
            },
            "backend": _backend_status(),
            "automation_paused": bool(getattr(state, 'automation_paused', False)),
            "pause": _pause_status(now),
            "action_lock": {
                "locked": bool(getattr(state, 'ingame_action_lock', None) and state.ingame_action_lock.locked()),
            },
            "lootbug": {
                "enabled": getattr(state, 'lootbug_enabled', False),
                "clicked": getattr(state, 'lootbug_clicked_count', 0),
                "bonus_count": getattr(state, 'lootbug_bonus_count', 0),
                "last_click_ts": getattr(state, 'lootbug_last_click_ts', 0.0),
                "next_check_ts": getattr(state, 'lootbug_next_check_ts', 0.0),
                "next_check_remaining": max(0, int(getattr(state, 'lootbug_next_check_ts', 0.0) - now)),
            },
            "star_catcher": {
                "enabled": getattr(state, "star_catcher_enabled", False),
                "taps": getattr(state, "star_catcher_taps", 0),
                "skipped": getattr(state, "star_catcher_skipped", 0),
                "last_tap_ts": getattr(state, "star_catcher_last_tap_ts", 0.0),
                "status": getattr(state, "star_catcher_status", ""),
                "interval_s": float(getattr(s, "STAR_CATCHER_INTERVAL_S", 2.0)),
                "watchers": list(getattr(state, "watcher_status", None) or []),
            },
            "founders": {
                "enabled": state.founders_enabled,
                "clicked": state.founders_clicked_count,
                "last_click_ts": state.founders_last_click_ts,
                "next_check_ts": state.founders_next_check_ts,
                "next_check_remaining": max(0, int(state.founders_next_check_ts - now)),
            },
            "smart_craft": {
                "enabled": state.smart_craft_enabled,
                "crafted": state.smart_craft_bars_crafted,
                "bought": state.smart_craft_upgrades_bought,
                "last_run_ts": state.smart_craft_last_run_ts,
                "next_check_ts": state.smart_craft_next_check_ts,
                "next_check_remaining": max(0, int(state.smart_craft_next_check_ts - now)),
                "status": state.smart_craft_last_status,
                "trip": state.smart_craft_trip,
            },
            "items": {
                "status": getattr(state, "items_last_status", ""),
                "used": getattr(state, "items_used", 0),
                "chest_batches": getattr(state, "items_chest_batches", 0),
                "relic_batches": getattr(state, "items_relic_batches", 0),
            },
            "emulator": {
                "enabled": getattr(state, "emulator_restart_enabled", False),
                "restarting": getattr(state, "emulator_restarting", False),
                "restarts": getattr(state, "emulator_restarts", 0),
                "last_restart_ts": getattr(state, "emulator_last_restart_ts", 0.0),
                "last_result": getattr(state, "emulator_last_result", ""),
                "status": getattr(state, "emulator_status", ""),
                "uptime_h": round(getattr(state, "emulator_uptime_s", 0.0) / 3600.0, 1),
                "private_gb": round(getattr(state, "emulator_private_gb", 0.0), 1),
                "limit_h": float(getattr(s, "EMULATOR_RESTART_INTERVAL_H", 6.0)),
                "limit_gb": float(getattr(s, "EMULATOR_RESTART_MEMORY_GB", 40.0)),
                "next_check_ts": getattr(state, "emulator_next_check_ts", 0.0),
                "next_check_remaining": max(0, int(getattr(state, "emulator_next_check_ts", 0.0) - now)),
            },
            "notices": {
                "enabled": state.notices_enabled,
                "clicked": state.notices_clicked_count,
                "last_scan_ts": state.notices_last_scan_ts,
                "next_check_ts": state.notices_next_check_ts,
                "last_scan_age": max(0, int(now - state.notices_last_scan_ts)) if state.notices_last_scan_ts > 0 else None,
                "next_check_remaining": max(0, int(state.notices_next_check_ts - now)),
                "status": state.notices_status,
                "error": state.notices_error,
                "score": state.notices_last_score,
            },
        }
    except Exception as e:
        return {"started": False, "error": str(e)}
