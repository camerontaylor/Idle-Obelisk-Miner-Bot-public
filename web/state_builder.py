# web/state_builder.py - Bot state dictionary builder
"""
Builds the state dict pushed to dashboard clients every second.
"""
import datetime
import math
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


def _fmt_trigger_interval(seconds):
    """Human duration for a workflow timer trigger, e.g. '30 s', '15 min', '3 h'."""
    value = float(seconds)
    if value >= 3600 and value % 3600 == 0:
        return f"{int(value // 3600)} h"
    if value >= 60 and value % 60 == 0:
        return f"{int(value // 60)} min"
    if value == int(value):
        return f"{int(value)} s"
    return f"{value:g} s"


def _trigger_text(triggers, watcher_says):
    """The Workflows tab trigger line, built once on the server.

    Watchers read their human text from features/watch_list.py (`says`), so the
    line cannot disagree with what the bot runs. An empty trigger list means
    only on demand.
    """
    watcher_parts = []
    timer = None
    for trigger in triggers or []:
        if not isinstance(trigger, dict):
            continue
        if trigger.get("every_s") is not None:
            if timer is None:
                timer = float(trigger.get("every_s") or 0.0)
        elif trigger.get("watcher"):
            name = str(trigger["watcher"])
            says = str((watcher_says or {}).get(name) or name)
            watcher_parts.append(f"when {says}")
    if watcher_parts:
        if len(watcher_parts) == 1:
            text = watcher_parts[0]
        elif len(watcher_parts) == 2:
            text = " or ".join(watcher_parts)
        else:
            text = ", ".join(watcher_parts[:-1]) + ", or " + watcher_parts[-1]
        if timer is not None:
            text += ", or every " + _fmt_trigger_interval(timer)
        return text
    if timer is not None:
        return "every " + _fmt_trigger_interval(timer)
    return "on demand"


def _watcher_says():
    """Watcher name -> `says` text (features/watch_list.py), {} on error."""
    try:
        from features import watch_list
        return {w.name: w.says for w in watch_list.watchers()}
    except Exception:
        return {}


def _referenced_workflows(wf):
    """Slugs called or queued by a workflow definition (helpers included)."""
    out = set()
    if not isinstance(wf, dict):
        return out
    stack = [wf.get("steps") or []]
    while stack:
        steps = stack.pop()
        if not isinstance(steps, list):
            continue
        for step in steps:
            if not isinstance(step, dict) or step.get("_disabled"):
                continue
            if step.get("type") in ("call_workflow", "trigger_workflow"):
                target = step.get("target")
                if isinstance(target, str) and target:
                    out.add(target)
            if step.get("type") == "if":
                for branch in step.get("branches") or []:
                    if isinstance(branch, dict) and isinstance(branch.get("steps"), list):
                        stack.append(branch["steps"])
                if isinstance(step.get("else_steps"), list):
                    stack.append(step["else_steps"])
    return out


def _helper_slugs(workflows):
    """Every workflow slug another workflow calls or triggers."""
    helpers = set()
    for wf in (workflows or {}).values():
        helpers.update(_referenced_workflows(wf))
    return helpers


def _frame_age():
    """Seconds since the frame loop published a frame; None before the first."""
    try:
        from core import frames
        age = frames.age()
        return round(max(0.0, age), 1) if math.isfinite(age) else None
    except Exception:
        return None


def build_state_dict():
    """Build state dict for the web UI."""
    try:
        import config.app_state as state
        import config.settings as s
        import config.config_workflows as workflow_config
        from features.watch_loop import PERIOD_S
        from core.adb_helper import get_active_device, _connected

        now = time.time()
        today = datetime.date.fromtimestamp(now).isoformat()   # local date, as features/workflows._today

        # Build workflows list (sorted by user-defined order)
        wf_list = []
        with state.workflows_lock:
            items = [(slug, wf) for slug, wf in workflow_config.WORKFLOWS.items() if isinstance(wf, dict)]
            runtime = {slug: dict(rt) for slug, rt in state.workflows.items()}
            running = state.workflows_running
            reload_status = state.workflows_reload_status
            reload_error = state.workflows_reload_error
        items.sort(key=lambda kv: (int(kv[1].get("order", 999)), kv[0]))
        try:
            from features.workflows import trigger_snapshot
            pending = trigger_snapshot()
        except Exception:
            pending = {}
        watcher_says = _watcher_says()
        helpers = _helper_slugs(workflow_config.WORKFLOWS)
        for slug, wf in items:
            rt = runtime.get(slug, {})
            next_due = float(rt.get("next_due_ts", 0.0))
            triggers = [dict(t) for t in (wf.get("triggers") or []) if isinstance(t, dict)]
            timer = next((t for t in triggers if "every_s" in t), None)
            wf_list.append({
                "slug": slug,
                "name": wf.get("name", slug),
                "description": wf.get("description", ""),
                "order": int(wf.get("order", 999)),
                "inactive": bool(wf.get("inactive", False)),
                "triggers": triggers,
                "trigger_text": _trigger_text(triggers, watcher_says),
                "helper": slug in helpers,
                "interval_s": float(timer.get("every_s", 0.0)) if timer else 0.0,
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
            "workflows": wf_list,
            "workflows_running": running,
            "workflows_reload_status": reload_status,
            "workflows_reload_error": reload_error,
            "gem_statistics_enabled": getattr(state, 'gem_statistics_enabled', True),
            "screenshot_visible": getattr(state, 'screenshot_visible', True),
            "gem_statistics": _get_gem_statistics() if getattr(state, 'gem_statistics_enabled', True) else {},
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
            "frame_age_s": _frame_age(),
            "automation_paused": bool(getattr(state, 'automation_paused', False)),
            "pause": _pause_status(now),
            "action_lock": {
                "locked": bool(getattr(state, 'ingame_action_lock', None) and state.ingame_action_lock.locked()),
            },
            "star_catcher": {
                "enabled": getattr(state, "star_catcher_enabled", False),
                "taps": getattr(state, "star_catcher_taps", 0),
                "skipped": getattr(state, "star_catcher_skipped", 0),
                "last_tap_ts": getattr(state, "star_catcher_last_tap_ts", 0.0),
                "status": getattr(state, "star_catcher_status", ""),
                "interval_s": float(PERIOD_S),
                "watchers": list(getattr(state, "watcher_status", None) or []),
                "taps_today": (int(getattr(state, "star_catcher_taps_today", 0) or 0)
                               if getattr(state, "star_catcher_taps_day", "") == today else 0),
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
                "interval_s": float(getattr(s, "SMART_CRAFT_INTERVAL_S", 600.0)),
                "runs_today": (int(getattr(state, "smart_craft_runs_today", 0) or 0)
                               if getattr(state, "smart_craft_runs_day", "") == today else 0),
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
                "clicked": state.notices_clicked_count,
                "last_scan_ts": state.notices_last_scan_ts,
                "last_scan_age": max(0, int(now - state.notices_last_scan_ts)) if state.notices_last_scan_ts > 0 else None,
                "status": state.notices_status,
                "error": state.notices_error,
                "score": state.notices_last_score,
            },
        }
    except Exception as e:
        return {"started": False, "error": str(e)}
