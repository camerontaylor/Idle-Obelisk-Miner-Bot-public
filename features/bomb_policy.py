# features/bomb_policy.py - the pure helpers left of the old auto-fire policy
"""What is left of the old auto-fire rules, as pure functions: the bomb name
groups, Deep Delve's liveness and the star preference helpers. Every input is
an argument, no state, no settings module, no clock.

Which bomb goes on auto-fire is not decided here any more. The combo rows do
that (features/policy/combos.py, docs/COMBO_ROWS_PLAN.md); the stock tiers,
the excess and available levels, the Exp floors, the deep order, the hold
picks and the legacy chain `wanted()` they belonged to were removed with PR 5
of that plan. Git history has them.
"""
EARLY = ("plenty", "transmuter")     # the resource bombs
DESTRUCT = ("mega", "infinity")
DESTRUCT_RESUME = 3       # back from Founders at this many times BOMB_DESTRUCT_MIN


def delve_next(enabled, live, early, ex, ex_range):
    """Deep Delve live: switched on and the larger resource stock at `ex`
    (down to ex - ex_range once live); unchanged while no count is known.
    `stocks.excess` and `stocks.band` are these two numbers; Deep Delve and
    the bomb rotation are their only readers."""
    if not enabled:
        return False
    known = [v for v in early.values() if v is not None]
    if known:
        return max(known) >= (ex - ex_range if live else ex)
    return live


def prefer_ranges(prefer):
    """The star preference as a list of (first, last) ranges: None, one range
    or several (owner 2026-12-09: STAR_PREFER_ZONE "virtual+cloud")."""
    if not prefer:
        return []
    if isinstance(prefer[0], (tuple, list)):
        return [tuple(r) for r in prefer]
    return [tuple(prefer)]


def in_prefer(prefer, floor):
    return floor is not None and any(a <= floor <= b for a, b in prefer_ranges(prefer))


def prefer_text(prefer):
    return "+".join(f"{a}-{b}" for a, b in prefer_ranges(prefer))
