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


def note_pause(paused, now=None):
    """Record when the pause began (bot_app's pause command)."""
    state.automation_paused_since = (time.time() if now is None else now) if paused else 0.0


def due(now=None):
    """Minutes paused when the pause should end now, else None."""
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
