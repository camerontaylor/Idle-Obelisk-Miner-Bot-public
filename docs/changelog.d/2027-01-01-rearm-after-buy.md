### The next target takes the floor in the run that buys (fix/rearm-after-buy)

**Problem.** 2027-01-01 21:23:45 the bot bought Workshop W3 Plenty Bomb Multi 1.
That ended its turn (`take_turns` 1) and released the floor, and the next target
was only picked by the next timer. In that minute the Deep Delve claim sent the
miner from floor 102 to 42; at 21:24:48 it was back on 102. It would happen
after every level bought in turns.

**Change.** `features/target_queue.py`: when a level was bought and no target is
armed, `run` makes another pass (at most `PASSES_AFTER_BUY`, 3). The floor
actuator is queued after the run, so it sees only the next target's floor.

**Verified.** Unit tests (the purchase above, and the bound).

**Unverified.** In game.
