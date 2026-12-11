# features/prestige_gate.py - the one interlock before a prestige
"""Whether a prestige may happen at all (docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md,
section 2.2 item 2).

A prestige is irreversible: it resets floors, upgrades, ore and gold. From
phase 1 the strategy's prestige rule decides: allowed only while
`strategy.current().prestige.rule` is `level` or `xp`; an unknown rule
string is refused like `never`. Phase 0 allowed one only
while the `auto_prestige` runtime entry existed and its `enabled` was exactly
`True`; the adapter keeps that reading, so a missing entry, a missing key or
any non-`True` value still means never.

The gate fails closed: any exception while building the strategy means *not
allowed*. Callers treat a refusal as a hard stop (the workflow ends as
failed, nothing is tapped). `why` is meant for the
`[PRESTIGE] refused: <why>` log line.
"""
AUTO_PRESTIGE = "auto_prestige"
PRESTIGE = "prestige"


def prestige_allowed():
    """(allowed: bool, why: str) - phase 1: only while the strategy's prestige
    rule is `level` or `xp`.

    Never raises. The strategy module is resolved per call so tests that
    replace `config.app_state` see their replacement (and the gate never keeps
    a stub bound at import time).
    """
    try:
        from features.policy import strategy
        rule = strategy.current().prestige.rule
        if rule in ("level", "xp"):
            return True, f"strategy prestige rule {rule}"
        return False, f"strategy prestige rule {rule}"
    except Exception as exc:  # fail closed
        return False, f"prestige gate error: {type(exc).__name__}: {exc}"
