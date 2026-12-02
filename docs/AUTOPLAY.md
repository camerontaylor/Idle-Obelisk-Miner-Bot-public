# Autoplay on saturn: operations and game map

How this copy of the bot plays Idle Obelisk Miner on its own, where it runs,
how to look after it, and a map of the game screens it uses. Written
2026-12-02 for the World 2 account (obelisk level 28, level cap 170, game
v2.2.61). Older World 1 notes from the upstream fork are in
[DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md).

## Where it runs

| Item | Value |
| --- | --- |
| Host | saturn (Apple Silicon Mac; the game is ARM-only and runs natively) |
| Emulator | Android Studio AVD `obelisk`, Android 14 Google Play image, 900 x 1600, serial `emulator-5554`, headless |
| Bot checkout | `~/repos/Idle-Obelisk-Miner-Bot` (Python 3.13 `.venv`, `main.py`; the Windows tray packages are not installed) |
| Dashboard | <http://192.168.0.4:6001> (LAN only, no login) |
| Control script | `~/.local/infra/bin/obelisk-bot start / stop / restart / status / screen / window / logs` (infra repo) |
| Local settings | `config/user_settings.json`: DEVICE `emulator-5554`, ADB_AUTO_CONNECT off (saturn's adb also sees a phone), startup defaults workflows / Freebies / Lootbug on, Smart Craft off |
| Workflows | the built-in defaults in `config/config_workflows.py` (there is no `config/user_workflows.json`) |
| Run state | `temp/run_tracker.json` (current prestige run: start, best level, level-ups) |

### Restarting safely

- **Bot only** (after a code or settings change): wait until the dashboard's
  action lock is free, `kill $(cat ~/.local/state/obelisk-bot/bot.pid)`, wait
  ~3 s, then `obelisk-bot start` (it leaves a running emulator alone). Code
  and built-in workflow changes need this; template image changes do not
  (templates are read from disk on every match).
- **Do not use `obelisk-bot restart` casually.** It also kills the emulator
  (`adb emu kill`). (Its other problem, the new bot exiting with "port 6001
  is already in use", was the bot's port check tripping over TIME_WAIT
  connections; fixed in `web/app.py`.)
- **Before stopping the emulator**, background the game first
  (`adb -s emulator-5554 shell input keyevent KEYCODE_HOME`, wait ~5 s). The
  game writes its local save on pause/quit; on 2026-12-02 an abrupt emulator
  kill brought it back as a fresh level-1 save.

### Recovering a lost save

Main menu -> Miscellaneous -> **Cloud** -> Checkbox Account tab. The
"Checkbox Account Save" box shows play time, obelisk level and version;
"Local Device Save" shows the same for the device. **Download** (two taps:
arm, confirm) replaces the local save with the cloud one, then an Offline
Gains dialog appears (Confirm, then Close). Cloud Auto-Save is on (a timer
beside "Toggle Cloud Auto-Save" counts down to the next upload; the copy
restored on 2026-12-02 was about 20 minutes old).

**Never tap "View Checkbox Account Options"**: it opens "Delete Checkbox
Cloud Save". Upload is greyed out when the local save is worse than the cloud
one.

## What runs automatically

| Workflow / feature | Interval | What it does |
| --- | --- | --- |
| `craft_and_buy` | 60 s | Menu -> Craft -> **Craft All** (tap twice: arm, confirm) -> Menu -> Upgrades -> **Buy All** (twice) -> close. Replaces Smart Craft, which only knows World 1 bars. |
| `auto_prestige` | 60 s | `prestige_check` (below); when due, calls `prestige`. |
| `prestige` (helper) | - | Menu -> Prestige, scroll to the top in the right margin, **Prestige** + **Confirm?**, `mark_prestige`, then four slow 350 px drags down the page with a pass of `tap_lit_buttons` (buys every lit, affordable PP upgrade incl. Summon Artifact) after each, close. Fast flings overshoot into blank space below the list. |
| `event_collect` | 150 s | Event button -> Fight tab -> taps every ore on the event field -> back to the mine. Skips itself when the event button is not shown. |
| Freebies | 15 min | Store -> Freebie Pack -> Claim (one tap claims every banked pack on this account; the bank holds 7+) -> close. |
| Lootbug | 15 s scan | Taps a lootbug and its Buy box. |
| Floor Auto guard | with scans | Turns the floor **Auto** toggle back on when found off. |
| Level detection | 60 s | Reads the level from the HUD; feeds the run tracker. |

Not automated: bombs (the game's own bomb auto-fire is on: the bomb panel
shows **Stop**, and every bomb holds 900+ charges), obelisk fights (obelisk
29 has 18.5t armor; pickaxe damage was about 2m at level 58), drones, cards,
pets, skill tree, the event's Refinery / Training / Snowflakes pages.

## Prestige timing

Prestige Points depend only on the level reached in a run (wiki, Prestige
page): `PP = 12 * 1.084^(level - 10) * multiplier` below level 200. Each level
adds about 8.1 %. PP per hour is highest when you prestige as soon as the
marginal gain rate falls below the run's average rate, which works out to:

> prestige once the time since the last level-up exceeds `ln(1.084) = 0.081`
> times the run time so far.

`prestige_check` (in `auto_prestige`) applies this with `ratio` 0.08, plus
guards: `min_level` 50, `min_run_s` 600, `min_stall_s` 120 (level scans run
every 60 s), and `max_stall_s` 1800 (always prestige after 30 min without a
level-up, e.g. at the level cap). Its log line shows the inputs:
`prestige_check: not due - level 131, run 22.0 min, no level-up for 1.2 min
(threshold 1.8 min)`.

The run tracker (`features/run_tracker.py`) median-filters the level over
three scans, starts a new run on `mark_prestige` or on a confirmed level drop
(manual prestiges count too), and logs `[RUN] new run (...); previous run:
best level L after M min (base PP/h X)`. Compare `base PP/h` between runs to
tune `ratio`.

Observed before automation (2026-12-02 21:37 run, user's account): level 61
after 1 min, 106 after 8 min, 126 after 18 min, then one level every 2-3 min
to 133 at 32 min, and no further level in the next 15 min. With the rule, that
run would have prestiged at about level 130 after about 23 min.

## Game screen map (900 x 1600, English)

Coordinates are full-resolution screen pixels.

- **Mine (main screen)**: HUD top-left level box (`DETECT_LEVEL_ROI`
  (0,61,60,89)), PP `2.35m(+68.4m)` = balance (gain if you prestige now), XP
  bar; top right gold and gems. Right side: obelisk button (843,440) with its
  cooldown timer, floor buttons, floor **Auto** toggle (843,867), **Event**
  button (seasonal icon at about (843,1027); the "Event" label under it at
  (843,1077) does not react to taps). Bottom right: bomb
  panel toggle (816,1302), item bag (816,1395). Bottom bar: pins (craft,
  upgrades, sell by default), main menu (450,1508), Store (765,1512).
- **Main menu** (450,1508): Permanent (Prestige, Drones, Chests, Relics,
  Store, Workshop, Skill-Tree, Challenges, Cards, Pets, Construct,
  Stargazing, three locked tiles at obelisk 30/37/70), This Prestige (Craft
  (168,932), Upgrades (335,932), Sell, Contracts), Miscellaneous (Stats, Cloud,
  Options, Logs). Every page has the **X** at (550,1512)
  (`workflows/menu/close_menu_tpl.png`, 0.98 on pages, 0.53 on the mine).
- **Craft**: rows per bar type; bottom row 1x / 5x / 50x / 500x / Max and
  **Craft All** (632,1432). The first tap turns Craft All orange (armed), the
  second crafts.
- **Upgrades**: list keeps its scroll position; **Buy All** (746,1430), same
  arm/confirm. World 2 rows cost a bar plus gold; rows below the player level
  show "Unlock At Level N". One Buy All at level 133 spent 2.24b of 2.51b
  gold.
- **Prestige**: page keeps its scroll position. Top: the Prestige box with the
  gain `+68.4m (2.35m > 70.8m)` and the **Prestige** button (450,572): first
  tap shows **Confirm?** (orange), second prestiges at once (no popup).
  **A drag that ends on the button arms it**, so scroll only in the right
  margin (x 850-900). Below: Tier 1-3 artifacts (maxed), Tier 4 with
  **Summon Artifact** (120m PP) and upgrade rows (Pickaxe Damage per Statue
  285m, Pickaxe Omega Crit 82.7m, Bar Output Multiplier 33.6m -> 45.4m). An
  affordable button is bright red (BGR about 42,30,166, 120 x 78 px), an
  unaffordable one dark (21,15,83); one tap buys, no confirmation. The Tier 2
  artifact card is red too (around a green Maxed button), so lit-button
  detection also checks the blob's size and fill. After a prestige the level
  reaches about 28 within seconds and 60 within a minute.
- **Obelisk** (843,440): Fight / Rewards / Unlocks tabs. Obelisk 29: HP 331q,
  armor 18.5t, fight 2:25; rewards level cap 170 -> 175. A red warning box says
  when pickaxe damage is below the armor (no damage at all).
- **Bomb panel** (816,1302): every bomb with its charge count, a green
  **Stop** button (the game's auto-fire is running), Fire Slow.
- **Event** (842,1015, Christmas event "Seasonal (Christmas)"): bottom tabs
  Fight (90,1400), Refinery, Training, Snowflakes, Rewards. The Fight page
  shows the miner walking a path, monsters with HP, waves (best 50) and the
  ores on a fixed grid: x 250 and 650, y 357 + 80k for k = 0..10 (22 slots).
  About 6 new ores per minute; a full field overwrites the oldest. A bauble
  breaks with one tap, bags with two, bells and gingerbread need several;
  holding a finger on an ore keeps hitting it ("+1 Bauble",
  "+1 Gingerbread"). Entering the event after time away shows a "While you
  were away..." summary (title about (450,525), tap anywhere closes it) that
  dims the tab bar; `event_collect` dismisses it first. The event changes every other month: check the grid and
  the Fight tab template on a new event before trusting `event_collect`.
- **Store** (menu -> Store): Freebie Pack row with "Banked: N/M" and a green
  Claim button.
- **Cloud** (menu -> Cloud): see "Recovering a lost save" above.
- **On game launch**: an analytics "Agreement" dialog ("I agree, lets play!"
  at (450,1130)) may appear, then an Offline Gains dialog (Confirm, then
  Close at (450,1488)). Neither is handled by the bot.

## Monitoring checklist

`grep -v SCREENSHOT ~/repos/Idle-Obelisk-Miner-Bot/bot.log | tail -100`, or
the dashboard log. Healthy signs:

- `[WF:craft_and_buy] completed` every minute.
- `prestige_check: not due - ...` every minute, then `DUE`, `[RUN] new run
  (prestige confirmed by workflow)` and `tap_lit_buttons: N tap(s)`.
- `[EVENT] collected: N hold(s) ...` every 2.5 min.
- `[FREEBIES] ... tap close-menu` after each claim.
- Level readings rising after each prestige.

Warning signs: `NOT found ... [FAIL]` repeating for the same template (a
screen changed or a popup is in the way), `no recent level reading`, the
level not dropping after `mark_prestige`, `[EVENT] event Fight page not
visible` while an event runs.
