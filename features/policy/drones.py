# features/policy/drones.py - the drone table (design 7.4)
"""The drone decisions of phase 4c, pure functions for the actuators
(features/floors.py, features/drone_pause.py, features/drone_suits.py) and
the arbiter. The journal holds each answer next to the legacy path's.

Pause mode (the button at drone_pause.BUTTON):

   1 rainbow activity - Grainbow hunting on an exact floor: the strategy's
                        pause mode (BOMB_GRAINBOW_PAUSE_MODE)
   last otherwise     - off

A guessed floor leaves the mode as it is (the star worker also leaves an
active pause alone; features/floors._manage_drone_mode keeps that guard).
Owner 2026-12-12: `grainbow_fire` fires only from this mode button, never
from the rightmost "all drones paused" toggle; the fixed toggles below do
not read it as a trigger.

Suits (one row list, top row wins; owner decision j):

   1 golden clear - a golden rainbow floor is being cleared: Chain Bomber in
                    place of the configured suit, put back after (the
                    strategy's `drones.chain_clear`; restore switch
                    `drones.chain_restore`)
   2 Plenty in use - the Bomb of Plenty is the auto-fire bomb, or the farm
                    pulse fires it: the strategy's `drones.plenty_suit`
                    (Midas by default)
   3 otherwise     - the strategy's `drones.suit` (Veinseeker by default;
                     `off` disables the two normal rows)

The minimum time between suit changes is the actuator's
(features/drone_suits.ensure, SUIT_SWAP_MIN_INTERVAL_S); the table does not
know about time.

Fixed toggles (design 7.8 guard 5): the right "Drones Paused" toggle runs,
the Cherry toggle stays paused. They are not decisions and no trigger may
read the right toggle (owner 2026-12-12).
"""
from features.policy import facts

FIXED_TOGGLES = {"right": "running", "cherry": "paused"}
GOLDEN_SUIT = "chain"
DEFAULT_SUIT = "veinseeker"
DEFAULT_PLENTY_SUIT = "midas"
STATES = ("bombbear", "chain", "midas", "frogger", "veinseeker")


def _drones(f):
    return facts._mapping(f.strategy.get("drones"))


def pause_mode(f):
    """(mode, reason): the mode to show, or None (leave the button alone)."""
    if f.paused:
        return None, "guard 6 (paused): pause mode left as is"
    if f.hunting is None:
        return None, "uncertain floor: pause mode left as is"
    if f.hunting is True:
        mode = str(f.cfg.get("grainbow_pause_mode") or "grainbow")
        return mode, f"rainbow activity: Grainbow hunting, pause mode {mode}"
    return "off", "otherwise: not hunting, pause mode off"


def fixed_toggles(f):
    """(wants, reason): guard 5's fixed looks, or {} while paused."""
    if f.paused:
        return {}, "guard 6 (paused): fixed toggles left as is"
    return dict(FIXED_TOGGLES), "guard 5: right toggle runs, Cherry paused"


def suit(f):
    """(suit, replace, reason): the wanted suit, the suit it takes the place
    of (None when unknown), and why. `suit` None means no suit change."""
    if f.paused:
        return None, None, "guard 6 (paused): suit left as is"
    drones = _drones(f)
    otherwise = str(drones.get("suit") or DEFAULT_SUIT).strip().lower()
    plenty = str(drones.get("plenty_suit") or DEFAULT_PLENTY_SUIT).strip().lower()
    chain_clear = drones.get("chain_clear")
    chain_clear = True if chain_clear is None else (
        chain_clear not in (False, "off", "no", 0))
    if f.golden_clear and chain_clear:
        return (GOLDEN_SUIT, otherwise if otherwise in STATES else None,
                f"golden clear: Chain Bomber in place of the configured suit ({otherwise})")
    if otherwise == "off":
        return None, None, "otherwise: suit management off"
    if f.plenty_firing:
        return (plenty, otherwise,
                f"Plenty in use: {plenty} in place of {otherwise}")
    return otherwise, plenty, f"otherwise: {otherwise} equipped"
