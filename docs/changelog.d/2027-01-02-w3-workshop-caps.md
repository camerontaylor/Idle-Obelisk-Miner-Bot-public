### Build targets: World 3 Workshop caps 37 and 32, Sushi Fishing Ticks (feat/w3-workshop-caps)

- Owner: "Update the max totals for the w3 workshop build targets. Ensure none are missing."
- Caps in `game/upgrade_catalog.py`: Bomb Damage 30 -> 32; Morph Chance, Pickaxe Damage, Turns Ores
  Gold, Hamburger Bonus and Plenty Bomb Multi 35 -> 37. Why they moved: [DEVELOPMENT_NOTES.md](../DEVELOPMENT_NOTES.md).
- New: `workshop_w3_sushi_fishing_ticks` (cap 32), the one unlocked World 3 row that was missing.
  Costs: [UPGRADE_TARGETS.md](../UPGRADE_TARGETS.md), section 12.
- Plenty Bomb Multi reads its level from the export (`workshop_array[23]`): the bot counted 10 while the row showed 19.
- **Local configuration.** `config/build_targets.json`: the six levels raised to the new caps; Sushi added
  right after Plenty Bomb Multi at 32, without `take_turns`, because its cost grows faster.
- Verified: the Workshop page (agent job 2027-01-02 20:11) and the stats export of 19:38; `tests/test_targets.py`,
  `tests/test_target_recheck.py`, `tests/test_build_targets.py`.
- Not verified: a Sushi purchase and its export slot. Not added: the row locked until Obelisk 60.
