### The first floor check comes at once after a start, after buffs and targets (feat/first-floor-check)

Owner 2027-01-02: "Yes, check immediately, ensuring the correct ordering."

**Problem.** Without a first `floor_manager` run there is no bomb decision, and the Transmuter pulse stood
still for 35 to 45 s after every start (that run came with its 30 s timer). The order was left to chance
too: at 19:18 that day the floor check ran before the armed build target, so the floor went to
`climb` (floor Auto on), then the Deep Delve jumped away from the target.

**Change.** New `features/start_check.py`, two rows of the watch list after the buff readers:
`start_targets` queues `target_upgrade` and `start_floor` queues `floor_manager`, each once per start.
Order: the buff column really looked at (2 looks when a wanted buff shows, else 4 over 1.5 s), then the
targets (skipped while a wanted star buff runs or when a saved target floor is restored), then floor and
bomb. The 30 s and 60 s timers stay as the fallback.

**Cold start.** Fresh process: as above. Saved target floor: restored by the floor step, as before. Paused:
nothing is asked until the pause ends. Once a claim is published both rows do nothing.

**Verified.** Tests `test_start_check`, `test_watch_list` and the related ones.
