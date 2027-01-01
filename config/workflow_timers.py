# config/workflow_timers.py - workflow timers that are a live setting
"""Some workflows take their timer from a setting in minutes (config/registry.py),
changed on the Run page without a restart, instead of their trigger's `every_s`."""

TIMER_SETTINGS = {"craft_and_buy": "CRAFT_EVERY_MIN"}


def timer_s(slug, trigger):
    """Seconds between two timer runs of a workflow, for its timer trigger. Read at
    every call, so a change of the setting counts at once."""
    from config import settings
    minutes = getattr(settings, TIMER_SETTINGS.get(slug, ""), None)
    return float(trigger.get("every_s") or 60.0) if minutes is None else 60.0 * float(minutes)
