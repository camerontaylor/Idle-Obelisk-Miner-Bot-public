# Change Log (fork)

Changes on the fork branch `smart-craft-early-game`
(<https://github.com/AidanP771/Idle-Obelisk-Miner-Bot-public>), based on
upstream `main` at `7aec193`. Newest first. Each entry names the commit, what
changed for the user, and how it was verified. Game facts and research behind
the changes are in [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md); behavior is in
[PROJECT_CONTEXT.md](PROJECT_CONTEXT.md).

**Closed on 2026-12-31.** New entries are files in
[changelog.d/](changelog.d/README.md), one per change, so that two open PRs
never edit the same lines. Do not add entries here.

Local, unversioned changes (`config/user_workflows.json`,
`config/user_settings.json`) are listed separately because git ignores them.

## Entries by month

| Month | Days with entries | File |
| --- | --- | --- |
| 2026-12 | 33 | [changelog/2026-12.md](changelog/2026-12.md) |
| 2026-11 | 5 | [changelog/2026-11.md](changelog/2026-11.md) |

## Local Configuration Changes (not versioned)

Backups of each step are kept in the session scratchpad, not in the repo.

| Date | File | Change |
| --- | --- | --- |
| 2026-11-23 | `user_workflows.json` | `auto_prestige` triggers on the "Level Capped" HUD template; unconditional floor-Auto tap removed. |
| 2026-11-23 | `user_workflows.json` | `prestige` opens the page, scrolls to the top, and only then calls the new helper `prestige_execute` (Sell All, drone points, Prestige). |
| 2026-11-23 | `user_workflows.json` | `buy_drone_points`: three fast swipes to the top, Max and exchange by template (a miss aborts the prestige). |
| 2026-11-23 | `user_workflows.json` | `obelisk_fight_attack`: fixed tap (843,440), Claim Victory branch. |
| 2026-11-23 | `user_workflows.json` | `bomb_rotation_early_game`: single 5-round rotation; other bomb rotation inactive. |
| 2026-11-23 | `user_workflows.json` | Intervals: `obelisk_fight` 60 s (user had set 250 s), `bomb_rotation_early_game` 90 s. |
| 2026-11-23 | `user_settings.json` | Lootbug Free/close templates and `LOOTBUG_CLOSE_POPUP`; `FREEBIES_CLOSE_TEMPLATE = workflows/menu/close_menu_tpl.png`. |
| 2026-11-23 | `user_settings.json` | Set by the user: `SMART_CRAFT_FLOOR_TRIPS`, `SMART_CRAFT_SELL_SURPLUS_ORE` on, `SMART_CRAFT_INTERVAL_S` 300. |
| 2026-11-24 | `user_workflows.json` | `bomb_rotation_early_game`: close a leftover menu first, then one round per run, interval 30 s (was 5 rounds every 90 s). |
| 2026-11-24 | `user_workflows.json` | `buy_drone_points`: tap the "Drone Upgrades" top tab; swipe area [80,420,820,1350]; Max/Exchange optional, each followed by `if last_step_failed` -> close menu and abort. |
| 2026-11-24 | `user_workflows.json` | `buy_drone_points` swipe area [80,420,820,1350] (the default area started the finger on the Drone Suits tab); confirmed live 10:50. |
| 2026-11-24 | `user_settings.json` | `LOOTBUG_CHECK_INTERVAL_S` 180 -> 15 (scans no longer take the action lock). |
| 2026-11-24 | `user_workflows.json` | `obelisk_fight_attack`: `defer` 900 s in the damage-warning branch (needs the restart that brings the new step type). |
| 2026-11-24 | `user_workflows.json` | `bomb_rotation_early_game`: Plenty/Basic/Chain conditions `use_prev_screenshot` (needs the restart). |
| 2026-11-24 | `user_settings.json` | `startup_defaults.freebies_enabled` and `lootbug_enabled` true (both stayed off after every restart). |
| 2026-11-24 | `user_settings.json` | `FREEBIES_DIAMONDS_PER_CLAIM` 28 -> 5 (the pack gives 5; earlier gem statistics are overcounted). |
| 2026-11-24 | `user_workflows.json` | `buy_drone_points`: `read_number` of the drone point counter before Max and after Exchange; unreadable or not increased -> close menu, abort (needs the restart). |
| 2026-11-24 | `user_settings.json` | `SMART_CRAFT_BUY_GOLD_UPGRADES` true (set by the user in the WebUI; gold rows are bought with the bar upgrades). |
| 2026-11-25 | `user_workflows.json` | `bomb_rotation_early_game`: four `if template_not_visible(count_zero_tpl)` drain steps after Basic (wait 2.4 s + Fire); reloaded live 06:00. Backup before the edit in the session scratchpad. |
| 2026-11-25 | `user_workflows.json` | `obelisk_fight`: `use_items` pickaxe items (cooldown key `obelisk`) before the fight; `obelisk_fight_attack` damage-warning branch: `item_cooldown obelisk 7200`; `bomb_rotation_early_game`: `use_items chaos_totem` (reserve 2). Inactive until `ITEMS_ENABLED`; needs the restart that brings the new step types. Backup in the session scratchpad. |
| 2026-11-27 | `user_settings.json` | `SMART_CRAFT_TIMING_LOG` true (timing experiment, step 1; switch off afterwards). Backup in the session scratchpad. |
| 2026-11-27 | `user_settings.json` | `ITEMS_COMBINE_SKILL_BITS` true, `ITEMS_SKILL_TREE` true, `ITEMS_SKILL_TREE_INTERVAL_S` 1800, `ITEMS_SKILL_TREE_DRY_RUN` true (no node is bought until dry run is switched off). Backup in the session scratchpad. |
| 2026-11-27 | `user_settings.json` | `FREEBIES_CHECK_INTERVAL_S_SLOW` 2700 -> 900 (Store visits every 15 min; the pack banks two 10-min claims). Backup in the session scratchpad. |
| 2026-11-25 | `user_workflows.json` | `bomb_rotation_early_game`: Infinity Bomb (select + Fire) after Plenty, plus four drain steps on the slot-5 count (ROI [510,1245,550,1285]); reloaded live. Backup in the session scratchpad. |
