# features/auto_resume.py - end a forgotten "Pause after current"
"""
Owner 2026-12-11: a pause of 61 min (12:53-13:54) was an error and cost the
run (prestige level 137 reached, prestiged at 146 after 77 min). A pause
that has lasted AUTO_RESUME_PAUSE_MIN minutes (floors section, live; 0 = off)
is resumed by the main loop, exactly like the dashboard's Resume.
"""
import time

import config.app_state as state
import config.settings as s


_startup_hold = False


def hold_startup_pause():
    """A saved workflows_enabled: false paused the bot at startup."""
    global _startup_hold
    _startup_hold = True


def clear_startup_pause():
    """A manual resume ends the startup hold (bot_app automation_resume)."""
    global _startup_hold
    _startup_hold = False


def startup_pause_requested(base_dir=None) -> bool:
    """A saved startup_defaults.workflows_enabled: false pauses the bot at startup."""
    from config import user_overrides
    return not user_overrides.startup_workflows_enabled(base_dir or s.BASE_DIR)


def apply_startup_pause(start_paused: bool, dispatch) -> bool:
    """Bot startup: hold auto-resume, then pause through the normal command path."""
    if not start_paused:
        return False
    hold_startup_pause()
    dispatch("automation_pause")
    return True


def pause_command_wants_paused(command: str, paused: bool) -> bool:
    """The pause state a dashboard command asks for. Every resume clears the
    startup hold, including a toggle to running and a repeated resume."""
    want = (not paused) if command == "automation_pause_toggle" else command == "automation_pause"
    if not want:
        clear_startup_pause()
    return want


def note_pause(paused, now=None):
    """Record when the pause began (bot_app's pause command)."""
    state.automation_paused_since = (time.time() if now is None else now) if paused else 0.0


def due(now=None):
    """Minutes paused when the pause should end now, else None."""
    if _startup_hold:
        return None
    if not getattr(state, "automation_paused", False):
        return None
    try:
        limit = float(getattr(s, "AUTO_RESUME_PAUSE_MIN", 15) or 0)
    except (TypeError, ValueError):
        return None
    since = getattr(state, "automation_paused_since", 0.0) or 0.0
    now = time.time() if now is None else now
    if limit <= 0:
        return None
    if not since:            # paused before this was tracked: start the clock now
        state.automation_paused_since = now
        return None
    paused_min = (now - since) / 60.0
    return paused_min if paused_min >= limit else None


def status(now=None):
    """/api/state "pause" (owner 2026-12-12): when the pause began, how long it
    lasts, and when the auto-resume ends it. Read only (due() starts an
    untracked clock; this never writes). auto_resume_min 0 = auto-resume off;
    a restart re-pauses and starts the clock again."""
    now = time.time() if now is None else now
    paused = bool(getattr(state, "automation_paused", False))
    try:
        limit = float(getattr(s, "AUTO_RESUME_PAUSE_MIN", 15) or 0)
    except (TypeError, ValueError):
        limit = 0.0
    since = float(getattr(state, "automation_paused_since", 0.0) or 0.0) if paused else 0.0
    at = since + limit * 60.0 if (paused and not _startup_hold and since and limit > 0) else None
    return {
        "paused": paused,
        "since_ts": since or None,
        "paused_s": int(now - since) if since else None,
        "auto_resume_min": limit,
        "auto_resume_at_ts": at,
        "auto_resume_in_s": max(0, int(at - now)) if at else None,
    }
