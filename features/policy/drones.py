# features/policy/drones.py - the drone table (design 7.4)
"""The drone decisions, pure functions for the actuators (features/floors.py,
features/drone_pause.py) and the arbiter.

Pause mode (the button at drone_pause.BUTTON):

   last otherwise     - off

Grainbow hunting (the old first row, the strategy's pause mode while it
hunted) is gone (PR 1 of docs/COMBO_ROWS_PLAN.md): the button is only ever
kept off. A paused bot leaves it as it is (guard 6).

Suits are not decided here any more. Which suits to wear is the combo row's
`drones` part (features/policy/combos.py, the Home card "Bombs & drones");
`features/arbiter.py` puts it on `Decision.suit` and features/drone_suits.py
wears it. The suit protocols and their rows (vein farm, Plenty in use, star
parked, always) and the Frogger-for-Veinseeker depth rule went with PR 5 of
the plan. The strategy's `drones.switching` still turns every suit change off.

The right "Drones Paused" toggle (owner 2026-12-12, old setting
DRONE_PAUSE_BELOW_FLOOR; the bot drives it, no trigger may read it):

   1 leaving mine  - running: a workflow is about to leave the mine screen
                     (menus, shop, bag, contracts); a Transmuter firing there
                     only wastes charges (owner 2026-12-12)
   2 Transmuter    - running: the Transmuter is the auto-fire bomb and does
                     no damage (a game setting), so paused drones would clear
                     nothing (owner 2026-12-12)
   3 floor Auto    - running: the floor claim climbs or delves (owner
                     2026-12-20)
   4 setting 0     - running (the old rule)
   5 guessed floor - leave it as it is
   6 below floor   - paused (drones interfere with the auto bomber; bombs
                     clear these floors alone)
   7 otherwise     - running

The fixed toggles (design 7.8 guard 5) leave the right toggle to that row and
keep the Cherry toggle paused. They are not decisions. The owner, 2026-12-12:
"Cherry should always be paused. There is no reason for that feature to
even exist." `FIXED_TOGGLES` is therefore a constant: not a strategy field,
not a settings key, not a dashboard control and not a row with alternatives.
Guard 6 leaves it alone while the bot is paused ("Pause after current": no
toggle is tapped); the next active tick re-enforces it.
"""
from features.policy import facts

FIXED_TOGGLES = {"cherry": "paused"}


def _drones(f):
    return facts._mapping(f.strategy.get("drones"))


def pause_mode(f):
    """(mode, reason): the mode to show, or None (leave the button alone).
    Off everywhere except while paused (guard 6): Grainbow hunting, the one
    row that asked for another mode, is gone (PR 1 of docs/COMBO_ROWS_PLAN.md).
    Only the owner's pause leaves the button alone."""
    if f.paused:
        return None, "guard 6 (paused): pause mode left as is"
    return "off", "otherwise: pause mode off"


def fixed_toggles(f):
    """(wants, reason): guard 5's fixed looks, or {} while paused. The right
    toggle is not fixed: `right_toggle` decides it."""
    if f.paused:
        return {}, "guard 6 (paused): fixed toggles left as is"
    return dict(FIXED_TOGGLES), "guard 5: Cherry paused"


def right_toggle(f):
    """(look, reason): the right "Drones Paused" toggle's wanted look, or
    None (leave it as it is)."""
    if f.paused:
        return None, "guard 6 (paused): right toggle left as is"
    if f.away:
        return "running", "leaving the mine: right toggle runs"
    if f.applied == "transmuter":
        return "running", "Transmuter on auto: right toggle runs (it does no damage)"
    if f.auto_floor:
        # Owner 2026-12-20: "When the game switches to auto/delve mode the
        # drones should be immediately turned back on" - over the
        # pause-below-floor rule, which is for a held floor.
        return "running", "floor Auto on / delve: right toggle runs"
    try:
        below = max(0, int(_drones(f).get("pause_below_floor") or 0))
    except (TypeError, ValueError):
        below = 0
    if below <= 0:
        return "running", "pause below 0: right toggle runs (old rule)"
    if not f.floor_exact or f.floor is None:
        return None, "guessed floor: right toggle left as is"
    if f.floor < below:
        return "paused", f"floor {f.floor} below {below}: all drones paused"
    return "running", f"floor {f.floor} from {below}: right toggle runs"
