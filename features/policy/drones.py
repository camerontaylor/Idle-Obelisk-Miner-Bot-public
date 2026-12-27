# features/policy/drones.py - the drone table (design 7.4)
"""The drone decisions of phase 4c, pure functions for the actuators
(features/floors.py, features/drone_pause.py, features/drone_suits.py) and
the arbiter. The journal holds each answer next to the legacy path's.

Pause mode (the button at drone_pause.BUTTON):

   last otherwise     - off

A guessed floor leaves the mode as it is (the stars watcher also leaves an
active pause alone; features/floors._manage_drone_mode keeps that guard).
Grainbow hunting (the old first row, the strategy's pause mode while it
hunted) is gone (PR 1 of docs/COMBO_ROWS_PLAN.md): the button is only ever
kept off. A paused bot leaves it as it is (guard 6).

Suits (up to three since the third drone, owner 2026-12-22; the pairs below
are the first two of each row, the third is in config/strategies.SUIT_PROTOCOLS;
phase 4d, docs/DRONE_SUIT_PROTOCOL.md; the strategy's `drones.protocol`
names the rows, top row wins):

   1 vein_farm       - a build target is locked on its vein zone's
                       last floor farming the short veins (state.target_veins;
                       owner 2026-12-19): Veinseeker + Void, in every protocol
                       that swaps suits
   1b plenty_in_use  - the Bomb of Plenty is the auto-fire bomb, or
                       transmute+pulse pulses it by hand (owner 2026-12-13):
                       Chain Bomber + Midas
   2 veinmorph_in_use - the Veinmorpher is the auto-fire bomb or the bomb
                       transmute+pulse pulses (no protocol uses it since
                       2026-12-16)
   3 transmuter_in_use - the Transmuter is the auto-fire bomb
   3b star_parked    - parked on a star floor (star_park / star_follow on
                       its star floor; owner 2026-12-20: the only row that
                       wears Starburst)
   4 always          - every other bomb

Below the deepest floor with minable veins Frogger replaces Veinseeker
(owner 2026-12-22, `_for_depth`).

Protocol `stars_gold` (owner 2026-12-12: super stars and gold; 2026-12-16:
Midas only with Plenty): Plenty in use (auto-fire or pulsed) -> Chain
Bomber + Midas, every other known slot -> Elixir + Starburst (row 4; was
Void + Elixir for the Veinmorpher and "leave" for the rest). Protocol `stars_bars` (owner
2026-12-13): Plenty in use (auto-fire or pulsed) -> Chain Bomber + Void,
every other known slot (off included; an unknown slot leaves the suits)
-> Elixir + Starburst (row 4). Protocol `el_bear_plus` (owner 2026-12-23):
Elixir + Bomb Bear plus Starburst (star_parked), Veinseeker (vein_farm) or
Frogger (always); no Plenty row, so a golden clear wears no Plenty pair
either. `off` has no rows at all, the
golden clear included. The failure retry and back-off are the actuator's
(features/drone_suits.settle; no hold or interval since owner 2026-12-16,
swaps are immediate); the table does not know about time.

The right "Drones Paused" toggle (owner 2026-12-12, old setting
DRONE_PAUSE_BELOW_FLOOR; the bot drives it, no trigger may read it):

   1 leaving mine  - running: a workflow is about to leave the mine screen
                     (menus, shop, bag, contracts); a Transmuter firing there
                     only wastes charges (owner 2026-12-12)
   2 Transmuter    - running: the Transmuter is the auto-fire bomb and does
                     no damage (a game setting), so paused drones would clear
                     nothing (owner 2026-12-12). Not while the inverted hold
                     presses (`f.hold_mode` "inverted", PR #11: floors.hold_fact
                     says so only while its worker is pressing or ready): the
                     hand-pressed bomb clears then, and the rows below decide
                     as on any floor (paused below pause_below_floor, so the
                     hand bomb is the only clear; running from it, "presses
                     with the drones running on purpose", docs/INVERTED_HOLD.md 6)
   3 setting 0     - running (the old rule)
   4 guessed floor - leave it as it is
   5 below floor   - paused (drones interfere with the auto bomber; bombs
                     clear these floors alone)
   6 otherwise     - running

The fixed toggles (design 7.8 guard 5) leave the right toggle to that row and
keep the Cherry toggle paused. They are not decisions. The owner, 2026-12-12:
"Cherry should always be paused. There is no reason for that feature to
even exist." `FIXED_TOGGLES` is therefore a constant: not a strategy field,
not a settings key, not a dashboard control and not a row with alternatives.
Guard 6 leaves it alone while the bot is paused ("Pause after current": no
toggle is tapped); the next active tick re-enforces it.
"""
from features.policy import facts
from config import strategies

FIXED_TOGGLES = {"cherry": "paused"}
DEFAULT_PROTOCOL = "stars_gold"


def _drones(f):
    return facts._mapping(f.strategy.get("drones"))


def pause_mode(f):
    """(mode, reason): the mode to show, or None (leave the button alone).
    Off everywhere except while paused (guard 6): Grainbow hunting, the one
    row that asked for another mode, is gone (PR 1 of docs/COMBO_ROWS_PLAN.md).
    With hunting switched off today's code answered off on a guessed or
    unknown floor too (`bp.hunting` was False when not enabled), so only the
    owner's pause leaves the button alone."""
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
    # The inverted hold (PR #11, docs/INVERTED_HOLD.md 6): while it presses the
    # hand bomb clears, so the Transmuter row does not force the drones on;
    # the floor rows below decide as everywhere else.
    if f.applied == "transmuter" and f.hold_mode != "inverted":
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


def _condition_holds(condition, f):
    if condition == "vein_farm":
        # A target holds the floor for its short veins (targets.tick sets
        # state.target_veins only on the vein farm floor, bars already met).
        return bool(f.target_veins)
    if condition == "plenty_in_use":
        return bool(f.plenty_engaged)
    if condition == "veinmorph_in_use":
        return bool(f.veinmorph_engaged)
    if condition == "transmuter_in_use":
        return bool(f.transmuter_in_use)
    if condition == "star_parked":
        # Owner 2026-12-20: Starburst only while parked on a star floor (the
        # star_park or star_follow activity, the miner on its star floor),
        # with a known slot like "always".
        return (f.activity in ("star_park", "star_follow") and bool(f.parked)
                and f.applied is not None and bool(f.applied_exact))
    if condition == "always":
        # review P2 (PR #29): an unknown slot (an unsure icon after a restart
        # or prestige) may be Plenty firing; "every other bomb" needs a known
        # one ("off" counts as known). CodeRabbit on PR #96: a remembered,
        # unsure slot is not known either, so it leaves the suits too.
        return f.applied is not None and bool(f.applied_exact)
    return False


def _for_depth(condition, suits, f):
    """Owner 2026-12-22: "if out of the depth where veins can even be mined
    then use frogger in the place of veinseeker". Only on an exact floor below
    the last minable vein floor (`cfg["veins_last_floor"]`, None: unknown). Not
    on the vein farm row: a target farming veins stands on a vein floor, and
    the export can lag behind a zone that was just unlocked."""
    last = f.cfg.get("veins_last_floor")
    if (condition == "vein_farm" or not last or not f.floor_exact or f.floor is None
            or f.floor <= int(last) or "frogger" in suits):
        return suits
    return tuple("frogger" if name == "veinseeker" else name for name in suits)


def suit(f):
    """(want, urgent, why): the suits to wear (two or three names, by priority), whether
    it is urgent (a golden clear is about to fire, so no hold), and the row
    that decided. `want` None means the suits are left as they are.

    Guards first (design 2.2): the owner's pause (guard 6), a protocol with no
    rows and a guessed floor (guard 1: a guess only keeps). An unknown
    floor is not a guess: the workflow's auto-fire step knows the bomb without
    reading the floor, so the rows still answer there. The golden-clear and
    Grainbow suit rows are gone (PR 1 of docs/COMBO_ROWS_PLAN.md), so `urgent`
    is always False; the third value stays for the journal and the actuator."""
    if f.paused:
        return None, False, "guard 6 (paused): suits left as is"
    drones = _drones(f)
    if drones.get("switching") is False:
        return None, False, "suit switching off: suits left as is"
    protocol = str(drones.get("protocol") or DEFAULT_PROTOCOL).strip().lower()
    rows = strategies.suit_rows(protocol)
    if not rows:
        return None, False, f"protocol {protocol}: no suit changes"
    if f.floor is not None and not f.floor_exact:
        return None, False, "guard 1 (guessed floor): suits left as is"
    for condition, pair in rows:
        if _condition_holds(condition, f):
            pair = _for_depth(condition, pair, f)
            return pair, False, f"{condition}: {'+'.join(pair)} ({protocol})"
    return None, False, f"{protocol}: no row holds, suits left as is"
