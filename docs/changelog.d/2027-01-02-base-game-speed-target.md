### Build targets: Base Game Speed (feat/base-game-speed-target)

- Owner: "Add the base game speed upgrade to targets. At top, all levels. (Newly unlocked.)"
- New upgrade `base_game_speed` (Upgrades page, World 3, +0.10 % per level, cap 50,
  unlocks at player level 260, Equinine + gold, farmed on floor 90). Row crop
  `w3_base_game_speed.png`; the level comes from the page and the stats export
  (`regular_upgrades_array[64]`: 0 in the export before the unlock, 37 in the one of
  2027-01-02 00:35 while the page showed 37/50).
- **Local configuration.** `config/build_targets.json`: `base_game_speed`, level 50,
  first in the list. Costs in [UPGRADE_TARGETS.md](../UPGRADE_TARGETS.md), section 8.
- Verified on a frame an agent job took at 37/50 (`tests/test_upgrade_rows.py`).
- Deployed to `runtime` 2027-01-02 00:30; the target armed at once and farms floor 90.
- Not verified: a purchase by the target itself.
