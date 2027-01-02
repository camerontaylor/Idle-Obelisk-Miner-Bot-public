### Build targets: Gild World 3 Statues and Capper Upper (feat/w3-gild-capper)

- Owner: "Add w3 statue gilding as a target. All 9 levels. Also add the new star
  upgrades that was unlocked."
- `gild_w3_statues` (Construct -> Statues, cap 9, permanent): needs the nine built statues and the
  Warfront vein research, from level 4 the Neon one. Level = `statue_*_set2` values of 2 or more.
- `capper_upper` (Stargazing -> Upgrades, cap 5, permanent): the only star upgrade Telescope
  level 17 unlocked. Level = `stars_regular_upgrades_array[8]`, by the page order.
- Costs: [UPGRADE_TARGETS.md](../UPGRADE_TARGETS.md), sections 10 and 11.
- **Local configuration.** `config/build_targets.json`: both added at the end of the list, at their highest level;
  the amount of Capper Upper level 1 given by hand in `temp/targets.json` (the page read left it empty).
- Verified on frames and with `tests/test_build_targets.py`, `tests/test_targets.py`.
- Not verified: a purchase of either, and that the export shows 2 for a gilded World 3 statue
  (World 1 statues read 3 when platinized).
