# features/policy/chain.py - the Chain bomb table (design 7.3)
"""The Chain bomb's table, phase 4c. One pure function for the actuator
(features/floors.py) and the arbiter (features/arbiter.py); the journal holds
its answer next to the legacy path's (reverse shadow):

   1 crit floor       - the exact floor has a crit requirement (Game fact,
                        `facts.crit_floor`: today Super / Ultra crit+ only
                        floors, 50 and 55-56); Chain always runs
   2 Grainbow hunting  - the `rainbow` activity hunts an exact floor; running
   3 inverted hold     - paused while the inverted hold presses on this floor
                        (`f.hold_mode` "inverted", floors.hold_fact: its
                        worker pressing or ready; PR #11, docs/INVERTED_HOLD.md
                        6): the Chain bomb clears rock sets on its own, so the
                        hand-pressed bomb would no longer be the only clear.
                        Beats the strategy rows (the challenge's
                        always_running included), not crit floors or hunting
   4 strategy rows     - `chain.always_running` (the old no-upgrades rule,
                        now a stored row), then `chain.run_floor` (the old
                        CHAIN_RUN_FLOOR: run from this floor down)
   last otherwise      - the strategy's `chain.default`, running unless set

Owner decision f (2026-12-11): Chain is flexible and runs by default; the
old `CRAFT_BUY_UPGRADES` coupling is gone (a migrated challenge run carries
`chain.always_running` instead).

Guard 2 (design 7.8) applies: a floor-dependent row never changes Chain on a
guessed floor; the answer is None (leave the toggle as the game has it).
Guard 6: nothing actuates while "Pause after current" is set.

`running` / `paused` are the game's two looks (drone_pause.TOGGLES["chain"]).
"""
from features.policy import facts

RUNNING = "running"
PAUSED = "paused"
DEFAULT = RUNNING
STATES = (RUNNING, PAUSED)


def decide(f):
    """(state, reason): `state` is running, paused or None (leave as is)."""
    if f.paused:
        return None, "guard 6 (paused): Chain left as is"
    if not f.floor_exact:
        return None, "guard 2 (uncertain floor): Chain left as is"
    if f.crit_floor:
        return RUNNING, f"crit floor {f.floor}: Chain always runs"
    if f.hunting is True:
        return RUNNING, f"Grainbow hunting on floor {f.floor}: Chain runs"
    if f.hold_mode == "inverted" and f.hunting is False:
        return PAUSED, f"transmute+pulse presses on floor {f.floor}: Chain paused (the hand bomb clears)"
    chain = facts._mapping(f.strategy.get("chain"))
    if chain.get("always_running") is True:
        return RUNNING, "strategy row: Chain always running (buying coupling removed)"
    try:
        run_floor = int(chain.get("run_floor") or 0)
    except (TypeError, ValueError):
        run_floor = 0
    if run_floor > 0 and f.floor is not None and f.floor >= run_floor:
        return RUNNING, f"strategy row: from floor {run_floor} down"
    default = str(chain.get("default") or DEFAULT).strip().lower()
    if default not in STATES:
        default = DEFAULT
    return default, f"otherwise: the strategy's chain default ({default})"
