# features/econ.py - per-run gold economy state (owner 2026-12-09)
"""Exp Gain first, then sell the surplus ore.

Owner 2026-12-09: the World 2 upgrade "Experience Gain" (Sandcasium bars +
gold, floors 49-50) multiplies all XP by (1 + 0.15 L), so
  - with settings EXP_GAIN_TARGET > 0, Craft + Buy buys only the pickaxe and
    Exp Gain from the first World 2 floor until Exp Gain reaches the target
    (then Buy All again), and the Exp Bomb never goes on auto-fire before
    that (features/floors.py, overriding the floor tiers and excess rules);
  - with SELL_SURPLUS on, each Craft + Buy pass first sells the World 2 ores
    of the floors the previous pass had reached: that pass's Craft All
    crafted them once (their rows got their bars; gold, not bars, limits the
    World 2 rows). Sandcasium is kept while Exp Gain is below the target.
    World 1 ores stay locked (contract bars).

State is per run and in memory: a prestige or a bot restart clears it, and
the next Craft + Buy pass reads Exp Gain again.
"""
import threading

import config.settings as s
from features import ore_map

WORLD2_FIRST_FLOOR = 43
EXP_GAIN_ORE = "Sandcasium"
EXP_GAIN_GIVE_UP = 3        # passes without finding the row before releasing the gate

_lock = threading.RLock()
_exp_gain_level = None      # last level read this run (None: not read yet)
_exp_gain_misses = 0
_released = False           # row not found EXP_GAIN_GIVE_UP times: gate released
_prev_pass_floor = 0        # deepest floor at the previous sell pass (a Craft All followed it)
_run_deepest = 0            # deepest exact floor seen this run (state.current_floor)


def reset_after_prestige():
    global _exp_gain_level, _exp_gain_misses, _released, _prev_pass_floor, _run_deepest
    with _lock:
        _exp_gain_level = None
        _exp_gain_misses = 0
        _released = False
        _prev_pass_floor = 0
        _run_deepest = 0


def target():
    try:
        return max(0, int(getattr(s, "EXP_GAIN_TARGET", 0) or 0))
    except (TypeError, ValueError):
        return 0


def note_exp_gain(level):
    """A level read on the Upgrades page (None: row not found)."""
    global _exp_gain_level, _exp_gain_misses, _released
    with _lock:
        if level is None:
            _exp_gain_misses += 1
            if _exp_gain_misses >= EXP_GAIN_GIVE_UP:
                _released = True
            return
        _exp_gain_misses = 0
        _exp_gain_level = int(level)


def exp_gain_level():
    return _exp_gain_level


def released():
    return _released


def exp_gain_ready():
    """True when the Exp Gain gate is open: no target, the target reached
    this run, or the row could not be found EXP_GAIN_GIVE_UP times."""
    t = target()
    if t <= 0 or _released:
        return True
    return _exp_gain_level is not None and _exp_gain_level >= t


def note_floor(floor):
    """An exact floor reading (the level scan, about once a minute)."""
    global _run_deepest
    try:
        f = int(floor)
    except (TypeError, ValueError):
        return
    with _lock:
        _run_deepest = max(_run_deepest, f)


def deepest_floor():
    """Deepest floor of this run: the floor panel's deepest floor (read
    until World 1 is cleared) or the deepest exact floor seen since."""
    import config.app_state as state
    from features import floors
    if getattr(state, "current_floor", None) is not None and not getattr(state, "current_floor_stale", False):
        note_floor(state.current_floor)
    return max(getattr(floors, "_max_floor", None) or 0, _run_deepest)


def in_world2():
    return deepest_floor() >= WORLD2_FIRST_FLOOR


def exp_gain_pending():
    """Craft + Buy should buy only the pickaxe and Exp Gain."""
    return target() > 0 and in_world2() and not exp_gain_ready()


def world2_ores_up_to(floor):
    """World 2 ores that drop on floors 43..floor (features/ore_map.PAIRS)."""
    out = []
    for first, pair in sorted(ore_map.PAIRS.items()):
        if WORLD2_FIRST_FLOOR <= first <= (floor or 0):
            for ore in pair:
                if ore not in out:
                    out.append(ore)
    return out


def surplus_for_pass():
    """Ores to sell in this Craft + Buy pass, in World 2 order: the World 2
    ores of the floors reached by the previous pass (that pass's Craft All
    crafted them once), without Sandcasium while Exp Gain is below target.
    Remembers the current deepest floor for the next pass."""
    global _prev_pass_floor
    deepest = deepest_floor()          # outside the lock: it updates _run_deepest
    with _lock:
        prev, _prev_pass_floor = _prev_pass_floor, deepest
    keep = set() if exp_gain_ready() else {EXP_GAIN_ORE}
    return [o for o in world2_ores_up_to(prev) if o not in keep]


def summary():
    lvl = "unread" if _exp_gain_level is None else _exp_gain_level
    return (f"Exp Gain {lvl}/{target()}{' (released)' if _released else ''}, "
            f"deepest floor {deepest_floor()} (previous sell pass {_prev_pass_floor})")
