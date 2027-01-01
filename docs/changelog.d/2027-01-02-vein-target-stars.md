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

**Verified.** Unit tests.

**Unverified.** In game.
