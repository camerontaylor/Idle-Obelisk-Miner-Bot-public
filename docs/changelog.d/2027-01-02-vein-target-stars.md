### A vein target goes to the star floor of its zone (feat/vein-target-stars)

**Problem.** A target short of veins always farmed the zone's fixed farm floor,
also when another floor of the zone had a star (owner 2027-01-02).

**Change.** `features/targets.py` `vein_star_floor`: a reached floor of the zone
with a star goes first, picked by the star rules; without one the farm floor as
before. `features/workflows.py` `_star_signs_due` reads the signs every 10 min
during a vein farm too (before, a target's claim stopped the reads), and
`features/floors.py` `watched_star_floor` lets a seen star rotation read them at
once. After a restart the run's deepest floor is restored before the farm floor
is judged, because the saved floor may now be a shallower star floor.

**Verified.** Unit tests, and in game on 2027-01-02 with `build_w3_statues` short
of Industrial veins (85-90): at 12:08:06 it chose floor 88, a star floor on the
12:00:30 sign read, and moved there from 85. At 12:30:04 the star left 88; the
signs were read at 12:30:06 and the miner moved to the new star floor 86 at
12:30:44. The target was done at 12:32:09.

**Known limits.** After a rotation the move waits for the next target pass (38 s
here). A false rotation hit at 12:27:14 cost one extra panel read.

**Unverified.** A restart while a target farms on a star floor.
