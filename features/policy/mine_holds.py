# features/policy/mine_holds.py - one decision field for the background holds
"""Design 7.5: mine holds stay a background reflex, but the arbiter owns the
one policy field they read. `allowed(f)` answers whether a hold may go out on
this exact floor; features/mine_holds.py publishes it on
`state.mine_holds_allowed` and reads only that (plus its operational guards:
the action lock, a waiting workflow, a paused game).

- setting off                       -> never
- floor unknown or a guess          -> never
- below MINE_HOLDS_MIN_FLOOR        -> never
- otherwise                         -> allowed

MINE_HOLDS_MIN_FLOOR is the whole floor rule. Until PR 5 of
docs/COMBO_ROWS_PLAN.md a 0 there meant "from BOMB_DESTRUCT_FLOOR"; that
setting went with the old bomb rules, and the settings migration wrote its
value into MINE_HOLDS_MIN_FLOOR for a file that still had 0.
"""
from features.policy import facts


def allowed(f):
    """True, False, or None when there is no decision (never hold)."""
    if f.paused:
        return False
    if not bool(f.cfg.get("mine_holds", False)):
        return False
    if not f.floor_exact or f.floor is None:
        return False
    lowest = max(1, facts._int(f.cfg.get("mine_holds_min_floor"), 1))
    return int(f.floor) >= lowest
