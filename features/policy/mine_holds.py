# features/policy/mine_holds.py - one decision field for the background holds
"""Design 7.5: mine holds stay a background reflex, but the arbiter owns the
one policy field they read. `allowed(f)` answers whether a hold may go out on
this exact floor and activity; features/mine_holds.py publishes it on
`state.mine_holds_allowed` and reads only that (plus its operational guards:
the action lock, a waiting workflow, a paused game, a rainbow floor).

The floor rule is today's MINE_HOLDS setting without the Grainbow range
accident (inv. 2.2 item 8): a floor at or below the range no longer blocks a
hold unless Grainbow is hunting there.

- setting off                       -> never
- floor unknown or a guess          -> never
- below the hold floor              -> never (MINE_HOLDS_MIN_FLOOR when set,
                                       else the destruct floor)
- in the Grainbow range, hunting    -> never (a tap would end the pause)
- otherwise                         -> allowed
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
    floor = int(f.floor)
    lowest = facts._int(f.cfg.get("mine_holds_min_floor"), 0)
    if lowest <= 0:
        # `deep_floor`, not `destruct_floor`: BOMB_DESTRUCT_ON off means depth
        # no longer switches the bomb, and it must not also stop the holds
        # (owner 2026-12-27)
        lowest = f.deep_floor
    if floor < lowest:
        return False
    grainbow_max = facts._int(f.cfg.get("grainbow_max_floor"), 30)
    if floor <= grainbow_max and f.hunting is True:
        return False
    return True
