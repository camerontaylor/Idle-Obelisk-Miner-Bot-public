### Build targets: Upgrade Telescope (feat/telescope-target)

- Owner: "Add the upgrade telescope star upgrade to targets. Set to top. Fill out
  remaining levels for it."
- New upgrade `upgrade_telescope` (Stargazing -> Upgrades, cap 23, permanent). The level is
  `stars_regular_upgrades_array[0]` in the stats export (16 on 2027-01-02, when the
  Stars tab asked for "Telescope level 17"). Costs per level: [UPGRADE_TARGETS.md](../UPGRADE_TARGETS.md), section 9.
- `needs` in the catalog can be a `{level: ...}` table. Level 17 needs the Warfront vein
  research, 18 and up the Neon one. An armed target whose next level needs something
  not bought lets go of the floor and the prestige (`target_queue.stale_hold`), so the next target runs.
- The Currencies reader names the "Warfront Veins" row (it logged `rows not in TAB_ROWS: row20`),
  the mine's resource panel its icon (`vein_warfront`, the crop the watcher saved on floor 96),
  and the two-line amounts of the Stargazing cost boxes are read, so progress shows.
- **Local configuration.** `config/build_targets.json`: `upgrade_telescope`, level 23, first in the list.
- Verified on frames (`tests/test_build_targets.py`, `tests/test_targets.py`, `tests/test_currency_panel.py`).
- Not verified: a purchase by the target. Levels 19-23 cost World 4 veins, for which the
  bot knows no floors: after level 18 the target only looks at the page and farms nothing.
