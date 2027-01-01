### A reordered list hands the floor over on the mine only (fix/handover-off-mine)

**Problem.** 2027-01-01 21:42:46 the list was reordered while a game menu was
open. The armed Upgrade Pickaxe let go at once, the next target could not arm
("mine HUD not visible"), and the Deep Delve took the miner from floor 97 to 39.

**Change.** `features/target_queue.py`: after a reorder the armed target keeps its
hold until the mine shows (`targets.mine_shows`, up to 2 s per pass); the change
is found again on the next pass. A target that is switched off or removed still
lets go at once. The extra pass after a purchase waits the same way for the page
to close.

**Verified.** Unit tests. The Upgrade Pickaxe reading Vaporium and farming floor
97 (PR #352) was seen live at 21:32:36.

**Unverified.** This change in game.
