# features/prestige_gate.py - the one interlock before a prestige
"""Whether a prestige may happen at all (docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md,
section 2.2 item 2, phase 0 rule).

A prestige is irreversible: it resets floors, upgrades, ore and gold. Phase 0
allows one only while the `auto_prestige` runtime entry exists and its
`enabled` is exactly `True`. From phase 1 the strategy's prestige rule
decides instead.

The gate fails closed: a missing entry, a missing `enabled` key or any
exception while reading the runtime state means *not allowed*. Callers treat
a refusal as a hard stop (the workflow ends as failed, nothing is tapped).
`why` is meant for the `[PRESTIGE] refused: <why>` log line.
"""
import config.app_state as state

AUTO_PRESTIGE = "auto_prestige"
PRESTIGE = "prestige"


def prestige_allowed():
    """(allowed: bool, why: str) - phase 0: only while auto_prestige is on.

    Pure apart from reading `state.workflows`. Never raises. The state module
    is resolved per call so tests that replace `config.app_state` see their
    replacement (and the gate never keeps a stub bound at import time).
    """
    try:
        import config.app_state as state
        workflows = getattr(state, "workflows", None) or {}
        entry = workflows.get(AUTO_PRESTIGE) if hasattr(workflows, "get") else None
        if not isinstance(entry, dict):
            return False, "auto_prestige has no runtime entry"
        if "enabled" not in entry:
            return False, "auto_prestige has no enabled flag"
        if entry.get("enabled") is not True:
            return False, "auto_prestige is off"
        return True, "auto_prestige is on"
    except Exception as exc:  # fail closed
        return False, f"prestige gate error: {type(exc).__name__}: {exc}"
