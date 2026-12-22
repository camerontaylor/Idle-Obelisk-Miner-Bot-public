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
| Dashboard | `http://<saturn LAN address>:6001` (LAN only, no login; `obelisk-bot status` prints it) |
| Control script | `~/.local/infra/bin/obelisk-bot start / stop / restart / status / screen / window / logs` (infra repo) |
| Local settings | `config/user_settings.json`: DEVICE `emulator-5554`, ADB_AUTO_CONNECT off (saturn's adb also sees a phone), startup defaults workflows / Freebies / Lootbug / Founders / Notices on, Smart Craft off |
| Workflows | the built-in defaults in `config/config_workflows.py` (there is no `config/user_workflows.json`) |
| Run state | `temp/run_tracker.json` (current prestige run: start, best level, level-ups) |
| Workflow Auto toggles | `temp/workflow_auto.json` (dashboard per-workflow Auto, kept across restarts since 2026-12-04; without an entry a workflow starts at its `enabled_default`) |

### Remote viewing (2026-12-04)

- Dashboard over Tailscale: `http://<saturn tailnet address>:6001` (card
  "Last Screenshot" shows the newest bot frame). Tailscale peers are trusted
  like the LAN (`web/security.py`).
- Live view and control in a browser: ws-scrcpy (NetrisTV/ws-scrcpy, clone in
  `~/apps/ws-scrcpy`, built with mise node 24; `node-pty` rebuilt with
  `npm rebuild node-pty`). Local patch
  [`tools/ws-scrcpy/local-settings.patch`](../tools/ws-scrcpy/local-settings.patch)
  (against upstream `cd6cea6`): `server.listen(port, "127.0.0.1", ...)` in
  `src/server/services/HttpServer.ts`, and every player's default video
  settings set to full size (bounds 1600x1600, so 900x1600 is not scaled),
  10 fps and 8 Mbit/s like `obelisk-bot screen` (owner 2026-12-08: the
  upstream 480 px / 512 kbit default was unreadable and came back on every
  refresh without saved settings). A browser's saved settings (localStorage)
  still override the defaults. All viewers of a device share one stream, and
  upstream "Fit to screen" (on by default for device-list links) re-encoded it
  at the viewer's window size, also on every window resize, and a smaller
  joining viewer shrank it for everyone (288x528 seen 2026-12-10). The patch
  makes "Fit to screen" only scale the picture locally
  (`StreamClientScrcpy.ts`), and a joining viewer adopts the running stream. Re-apply after an
  upstream update with `git apply <repo>/tools/ws-scrcpy/local-settings.patch`,
  then `npm run dist` (mise node 24 on PATH) and `launchctl kickstart -k
  gui/$(id -u)/local.ws-scrcpy`. With the patch, it is not on the LAN; exposed to
  the tailnet only by `tailscale serve --bg --http 8000 http://127.0.0.1:8000`
  -> `http://saturn.<tailnet>.ts.net:8000/`. launchd agent
  `~/Library/LaunchAgents/local.ws-scrcpy.plist` (log
  `~/apps/ws-scrcpy/ws-scrcpy.log`); stop with `launchctl bootout
  gui/$(id -u)/local.ws-scrcpy` and `tailscale serve --http=8000 off`. It
  uses saturn's adb server (port 5037) and starts its own scrcpy server on
  every listed device, also a phone attached by wireless debugging. Taps
  from the viewer reach the game while the bot plays.
- From a Linux machine: scrcpy through an SSH tunnel to saturn's adb server
  (quaoar: `~/bin/saturn-scrcpy`; since 2026-12-22 10 fps, the video height
  of a niri tile, and 4 Mbit/s when saturn answers a ping in under 30 ms,
  else 1 Mbit/s; `SATURN_MAX_SIZE` and `SATURN_BIT_RATE` override).
  Never let a remote client run
  `adb kill-server` or use a mismatched adb version against the tunnel: it
  stops saturn's adb server and with it the bot.
- From neptune (iMac, Retina 5K): `obelisk-screen` (infra `bin/obelisk-screen`,
  linked into `~/.local/bin`; since 2026-12-09). Same idea as quaoar: an ssh
  tunnel to saturn's adb server (local 5038 -> saturn 5037) plus scrcpy's
  socket on 27184 (`--force-adb-forward`; 27184 so it cannot collide with
  quaoar's 27183), both bound to 127.0.0.1 (neptune's ssh config sets
  GatewayPorts yes for saturn, which would publish the adb server on the
  LAN). Full 900x1600, 10 fps, 8 Mbit/s, input on (`--no-control` for
  view-only; `OBELISK_SCREEN_BITRATE` overrides the bitrate). It refuses
  to start unless `adb version` matches on both ends. On saturn itself it
  skips the tunnel and uses the local adb server. scrcpy there is the
  official macOS x86_64 v5.0.1 release in `~/.local/opt` (Homebrew has no
  Intel bottle and compiles ffmpeg from source).
- Bitrate: at full size and 10 fps, 2 Mbit/s smears small and moving text
  (bomb counts, ore rates, the `Auto` label) for a moment after every scene
  change; 8 Mbit/s keeps it legible. Measured 2026-12-09: 8 Mbit/s costs about
  +7 points of the emulator's software encoder (`media.swcodec`, of 400%) and
  no change in bot capture time. Since 2026-12-09 (owner) all three viewers
  (`obelisk-bot screen`, ws-scrcpy, `obelisk-screen`) default to 8 Mbit/s.

### When the bot hangs (stack dumps, since 2026-12-15)

`kill -USR1 <pid of python main.py>` writes every thread's Python stack to
`logs/stacks.log` in the checkout without stopping the bot (faulthandler,
`core/hang_watch.py`). A fatal crash dumps there too. A thread that holds the
action lock for over 5 minutes is reported in bot.log (`[HANG] action lock
held ...` with its stack, again every 5 minutes) and dumped to the same file;
it is not cancelled (a thread stuck in a C call cannot be): restart the bot
after taking the dump.

### Restarting safely

`obelisk-bot` (infra repo) since 2026-12-03:

- `obelisk-bot restart`: **bot only**. Pauses automation ("Pause after
  current"), waits for the action lock, stops the bot and waits for it to
  exit, starts it again and re-applies a pause the owner had set. The emulator
  and the game keep running (about 4 s; verified 2026-12-03). Use it after
  code or built-in workflow changes; template image changes need no restart
  (templates are read from disk on every match).
- `obelisk-bot stop`: **bot only** since infra 4eb81e6 (owner 2026-12-14).
  A running, unpaused bot is paused first (`[CMD] automation_pause_toggle`
  in bot.log, not an owner pause); while the emulator runs, `stop` then
  prints the `obelisk-bot stop-emulator` command, which stops the emulator
  (the game backgrounded first). Before that, `stop` also stopped the
  emulator: on 2026-12-14 10:38 qemu hung again after `reboot -p` and needed
  `kill -KILL`; the save survived (Offline Gains 4m41s). Seen on the
  relaunch (automator screenshots): the bomb panel closed, nothing selected.
- `obelisk-bot restart-all`: bot and emulator. Before `adb emu kill` it sends
  the game to the background (HOME, 8 s wait) so the game writes its save,
  then relaunches the game after boot. `stop-emulator`, `window` and `headless` do the
  same backgrounding. First live run 2026-12-13 16:41: the emulator (up 10
  days) accepted `emu kill` and kept running, a guest `reboot -p` powered
  Android off but left qemu hung at 100 % CPU, and only `kill -KILL` ended it;
  the save survived (game backgrounded, guest powered off first). Infra PR #17
  makes `stop_emulator` wait for the qemu process, fall back to `reboot -p`
  and refuse to start a second emulator, and `launch_game` bring a running
  game to the front. Since then the emulator also starts with
  `-grpc 8554 -grpc-use-token` ([GRPC_MODE.md](GRPC_MODE.md)).
- After any emulator start the game may show an Agreement dialog and an
  Offline Gains dialog; the bot does not handle them (tap them via
  `obelisk-bot screen`).

The game writes its local save only on pause/quit: on 2026-12-02 an abrupt
emulator kill (the old `restart`) brought it back as a fresh level-1 save.

### Where the code lives

- Owner's fork: <https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public>,
  branch `main` (remote `fork`; the working branch was `saturn-autoplay` until
  2026-12-13, when the owner had it merged into `main`). Upstream: `origin` =
  AidanP771's fork (read-only), itself a fork of CookieStealer90's repo.
- saturn's checkout `~/repos/Idle-Obelisk-Miner-Bot` runs the bot; since
  2026-12-16 it is on its local branch `runtime`, which tracks `fork/runtime`;
  it is fast-forwarded to `fork/runtime` and restarted to deploy
  (`~/scratch/obs/deploy_phase.sh` fast-forwards to the branch's upstream).
- Branches (owner 2026-12-16): quick changes that directly tweak the bot,
  especially settings changes, go straight to `runtime` (or through the
  settings API) and are deployed at once, with no PR, merge or review first.
  Significant changes go through a PR into `main` with CI; after such a PR
  merges, `runtime` is rebased onto `main` (`git rebase fork/main`,
  `git push --force-with-lease fork runtime`) and deployed.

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

## Automation status

The single list of what is automated, what is intended next, and what is
deliberately left alone. Keep it current: move rows when something is built,
verified or dropped.

### Automated and verified live

| Workflow / feature | Interval | What it does | Verified |
| --- | --- | --- | --- |
| `craft_and_buy` | 300 s (60 s until 2026-12-03) | Craft pin (or Menu -> Craft when not pinned) -> **Craft All** (tap twice: arm, confirm) -> (only with settings `CRAFT_BUY_UPGRADES` on, default on; owner 2026-12-08: off for a challenge run, the workflow then only crafts) Upgrades pin (or Menu -> Upgrades) -> **Buy All** (twice) -> close. Replaces Smart Craft, which only knows World 1 bars. While the miner farms a World 2 floor for a targeted upgrade (condition `target_farming_w2`; World 1 farming keeps Buy All, owner 2026-12-03 21:30: negligible next to the target and it buys the resource upgrades) Buy All is skipped: scroll to the top and tap the Upgrade Pickaxe Buy (752,400) 20 times instead (owner 2026-12-03: pickaxe only; extra taps on an unaffordable row do nothing). Since 2026-12-14 (owner, Dwarf quest data) every buy cycle ends with `read_upgrade_rows`: it scrolls to the top of the Upgrades list, finds the "World 2 Upgrades" heading and reads the unlocked rows below it until the locked ones (at most 12 frames), names each row by its icon and bar icon (`features/upgrade_rows.py`, library `images/workflows/menu/this_prestige/upgrades/rows/`, unknown icons learned as `temp/upgrade_rows/row_<n>.png`) and its level box, and appends one record to `temp/upgrade_rows.jsonl` with the level, the floor, the deepest floor and since 2026-12-15 the two cost lines of each row (`costs`: `bar_have`, `bar_need`, `gold_need`; unreadable is None) and names in the log line which rows are short of bars or of gold (metric `w2_upgrade_levels`, log `[UPGRADES]`); the pets prestige reads them once more after its Buy All (label `before_prestige`). | 349 runs to 2026-12-03 07:00, all completed While it is false the Chain bomb is also kept unpaused on every floor (owner 2026-12-09, no-upgrades challenge; `floors.chain_kept_running`). |
| `contracts_buy` | 300 s | Menu -> Contracts -> **Complete** (when shown) -> **Buy 1** mode -> scroll to the top -> pass 1 `buy_rows` over the 18 rows of World 1 and 2 in screen order: Exp Gain, Prestige Point Gain and Base Game Speed are bought up, every other row (including the vein rows) gets one level, only to unlock the next row. Strict order: a row that is locked or not affordable yet ends the run, so its points are saved. `hidden_maxed`: a row missing while a later row is shown counts as maxed (the game can hide maxed upgrades; less scrolling). Only when pass 1 finished (Base Game Speed maxed): back to the top, pass 2 buys up Vein Income Multiplier and Golden Vein Chance -> tap the current contract's floor button (moves the miner to the floor whose ore the contract needs; floor Auto then descends again; skipped while parked on a star floor or farming for a targeted upgrade, condition `floor_free`) -> close. While farming for a targeted upgrade (`target_farming`), pass 3 buys up Triple Craft Chance and 10x Craft Chance (not strict; owner 2026-12-03 21:30). Priority Exp > PP > Game Speed > veins (owner, 2026-12-03). That is `CONTRACT_PLAN` `prestige` (default); `deep` (deep-farm build: crafting, bombs, cheap damage, veins, Pickaxe Damage Per Contract, Base Game Speed, Rainbow Floor Multi, Golden Floor) and `fight` (damage first, then deep) buy in the orders of [CONTRACTS.md](CONTRACTS.md) "Bot implementation" (2026-12-11). | first live run 2026-12-03 08:28 (new prestige run): unlocked 3 rows, Exp Gain 0 -> 6/6 Maxed, stopped at Crit Damage (unaffordable) |
| `grainbow_fire` | queued (+600 s) | **Grainbow hunting, off by default** (owner 2026-12-04): while on, floors up to BOMB_GRAINBOW_MAX_FLOOR get auto-fire off and the drone pause mode BOMB_GRAINBOW_PAUSE_MODE; rainbow hold (`features/action_hold.py`) queues this run after three rainbow frames with the pause on (`features/stars.py`): one Transmuter + one Plenty (farm pulse), then two centre holds if still paused, then pause mode off for 3 min. | added 2026-12-04, not live-verified |
| `contracts_delve` | 90 s | **Deep delve only, off by default** (turn it on when deep-delving with the resource bombs overflowing; owner 2026-12-04): Menu -> Contracts -> **Complete** -> the current contract's floor button only while the larger of Plenty/Transmuter is at BOMB_EXCESS (down to excess - range) and no floor hold (`delve_active`); floor Auto then stays off 2 min (`hold_floor_s` 120) -> close; buys nothing. While on, the floor manager keeps Plenty or the Transmuter on auto-fire while either has charges, ahead of the Exp Bomb (`floors.delve_on`). | added 2026-12-04 |
| `bomb_basic_rotation_all` | 600 s | Close a leftover menu; open the bomb panel (cauldron) if closed; **ensure Fire All mode** (helper `bomb_fire_mode_all`: the fire-mode button at (658,1328) can be left on slow/rapid and then Fire All misses; 2026-12-05); one pass of **Battery -> Gem -> Cherry -> Battery -> D20** (since 2026-12-04; the Cherry's free bombs go to the Battery) with **Fire All** (two taps: arm, confirm) on each; then **Chain** (after D20 since 2026-12-08, owner: Battery first spends any free Cherry charges; first from 2026-12-06 for the Grainbow yield), **Infinity** (owner 2026-12-11), **Basic** and **Mega** (owner 2026-12-15) whenever their slot shows more than the excess count (settings `BOMB_EXCESS`, 1050 since 2026-12-04; was 700; condition `bomb_count_gt` value `"excess"`, which ignores `BOMB_EXCESS_CLEAR`, read on a fresh frame; unreadable = skip); close the panel again if it was closed. Owner 2026-12-03 20:45: one pass to cut lock time, the next run spends the refills (no capacity pressure). Until then a Battery first and three passes took 47-49 s (18 select + Fire All pairs at about 2.7 s: 0.2 s screenshot + tap + 0.5 s, then 0.2 s + two taps 0.5 s apart + 1.0 s); now about 4 pairs, roughly 13-15 s. Helpers `bomb_rotation_fire`, `bomb_gem_chain`, `bomb_fire_mode_all`. | 2026-12-03 08:17, every template 0.996-1.000 |
| Founders | 180 s scan (3000 s after a find) | Colour detector (orange emblem between blue straps) on the mine, one tap on the crate. The reward popup closes itself. Each claim queues `bomb_basic_rotation_all` (urgent; owner 2026-12-14, was the Battery-only `bomb_spend_cherry`) so the whole rotation spends the free Cherry charges it grants. | detector: 1.00 on 13 crate frames, 0.00 on 245 others; first automatic claim not yet seen |
| `auto_prestige` | 60 s | `prestige_check` (see Prestige timing); when due, calls `prestige`. Since 2026-12-11 a due prestige is held while the 3x Experience buff or a star buff shows or the XP bar is past half the level, at most `PRESTIGE_HOLD_MAX_MIN` per run (see Hold). Since 2026-12-08 (owner) `rule` "xp": due when the next level is further away than 8% of the run time at the current XP rate (`run_tracker.predict_due`; log "at this rate prestige at level N in M min"); the stall rule (8% / 2 min) only without a rate. Before: 8% / 2 min until the final stretch, then 5% / 90 s (`final_ratio`, `final_min_stall_s`). | 19 prestiges 2026-12-02/03; final-stretch thresholds not yet seen live |
| `prestige` (helper) | - | Owner 2026-12-09: the main-menu tap gets 6 tries x 3 s (~18 s, watcher 2026-12-09: taps are dropped while the run climbs to the hold floor), then (pets / Happy-Bot mode) **Craft All**, **Sell** -> **Sell All** (arm + confirm; owner-locked rows are kept), (pets / Happy-Bot mode, owner 2026-12-14: after the sale, so the sold ore pays for more upgrades) main menu -> Upgrades -> **Buy All**, Drones pin -> Upgrades tab -> scroll to the top -> **Max** -> **Exchange** (gold -> drone points; all optional, a miss never blocks the prestige), main menu again (same 6 tries) -> Prestige, scroll to the top in the right margin, **Prestige** + **Confirm?**, `mark_prestige`, four slow 350 px drags down the page with a pass of `tap_lit_buttons` after each (buys every affordable PP upgrade incl. Summon Artifact), close, then **floor Auto on last** (step `floor_auto`; it was first from 2026-12-08, but the climb it started dropped the menu taps, 16:04). | Prestige yes (PP buying fixed 2026-12-02 23:49); Sell All + exchange added 2026-12-09, templates checked on live frames, first live run pending |
| `buff_totem` (helper) | triggered | Owner 2026-12-10. Watcher `buff_bomb_recharge` (features/buff_zone.py, fast watcher on every frame loop frame; inert until `images/workflows/hud/bomb_recharge_buff_tpl.png` exists; cooldown 30 s) queues it on a Bomb Recharge buff. Uses one Chaos Totem first (`ignore_items_enabled`, `ignore_throttle`; never while a totem runs), then reads the bomb counts (`[BUFFZONE] bombs buffzone_before ...`, t0), waits 20 s with the panel open and reads again (`buffzone_after`). Holds the action lock about 30 s. `BUFF_ZONE_MODE` off/observe stops it. |
| `challenge_claim` (helper) | triggered | Owner 2026-12-09. Watcher `challenge_ready` (features/challenges.py, passive on the frame loop's mine frames every 30 s, cooldown 10 min): the yellow dot on the main-menu button (405-424, 1472-1491; yellow-pixel count >= 150 in (395,1462,435,1502)) means the challenge can be collected. The workflow: close a menu -> main menu (verified by the Challenges **label**, the dot covers the tile icon's corner) -> Challenges tile -> **Complete Challenge** (450,606; optional, tapped up to twice) -> close. Nothing ready: no tap. |
| `target_upgrade` page `challenge` | with `target_upgrade` | Owner 2026-12-09: an ore challenge as a target (first step "Challenge: 666e6 Demonite Ore"): only while Plenty has charges (from `min_charges` 300 down to 0; owner 09:40) holds prestige and farms the ore's best floor (Demonite 18) with Plenty on auto-fire, done when the yellow menu dot appears (then `challenge_claim` collects). |
| `target_upgrade` page `upgrades` | 60 s | Owner 2026-12-16 ([UPGRADE_TARGETS.md](UPGRADE_TARGETS.md)): a run upgrade bought to a level on the Upgrades page (`row`, `level` any 1..cap, `costs` the bar, optional `arm_floor`, optional `farm_floor` floor override; owner 2026-12-17: Rainbow Vein Chance 10 farms floor 70 for Cyrogem because floor 71 drops Pinnaclite, game speed -25 %). Steps "Triple Contract Chance 17" (enabled 2026-12-16), "Fuel Save Chance 13" and "Rainbow Vein Chance 10" in `config/config_workflows.py`. Done when the level box reads >= `level`, or the row is hidden after `level - 1` only when `level` reaches the row's known cap (highest cap read this run or `KNOWN_CAPS`; an unknown cap never completes); levels reset on prestige and are saved under `_upgrade_levels` in `temp/targets.json` for restart restore only. Arms when the run's deepest floor >= `arm_floor`, charges >= `min_charges` (cache cleared before each read), and a read-only complete page check sees the row; an incomplete scan or unread level/bar cost never arms (backs off; an armed hold is released), and cancellation stops between frames/swipes/before the Buy tap. Missing library crop logs once, backs off and never arms. Holds prestige, farms the bar's best floor (`farm_floor` when set), reads level and both numeric cost lines every check: bar short farms, gold short stays on the farm floor (gold is not a constraint, owner 2026-12-16), both met taps the row's own Buy once (never Buy All), counts it only when a fresh frame shows the level rose, then rechecks after 30 s. While armed, Craft + Buy stays pickaxe-only on every floor (`Beliefs.target_pickaxe_only`) to protect the target's bars from Buy All; the armed target's page is saved with its identity so a user-workflow target keeps that hold after a restart. Logs `[TARGET] name: 13/15, Rafflenium have/need ok, gold have/need ok -> bought 14`. Validation rejects empty `level`, missing `row`, `farm: false`, and `farm_floor` outside page `upgrades`. | simulated tests (`tests/test_upgrade_targets.py`); crops and Buy offset (760, 48) calibrated on live frames 2026-12-16 and 2026-12-17 (`tests/test_upgrade_rows.py`); the row's own Buy tap seen live 2026-12-16 on Triple Contract Chance |
| `event_collect` | 150 s (owner 2026-12-14, Auto Mine 78.5 %; was 60 s from 2026-12-06; skips the turn while the action lock is busy); 20 ores on arrival (`field_cap`, the event's Max On Field) logs `[EVENT] ERROR` and saves `temp/catch_debug/eventfull_*` | Close a menu left open -> Event label template, tap 50 px above it on the seasonal icon -> `event_collect` step: `arrive_s` 4 polls fresh frames for the Fight page (no fixed waits; closes "While you were away" and taps the Fight tab only on a frame that shows them; gives up after 1.5 s still on the mine, e.g. no event) -> `mode: "click"` (owner 2026-12-14): rounds of one ordinary tap (40 ms press, 40 ms gap) per occupied slot, top to bottom, HUD-row slots last after their own frame, a page check every 4 clicks; a frame 0.1 s after the round judges it (`[EVENT] round N: ... cleared, still there [...]`, a WARNING when a round clears nothing) and the next round clicks what remains, up to 6 clicks per slot. `mode: "path"`: plain Baubles get one-finger column walks (<= 4 stops, <= 1 s dwell, 260 ms per stop), other ores single holds that grow 0.5 -> 1 -> 1.5 -> 2 s while the slot still shows an ore (up to 6 holds per slot), the four HUD-row slots (y 1077/1157) always a 500 ms hold after their own fresh page check; up to 8 passes, visit cap 60 s; ends early at the next action boundary for "Pause after current" or a queued urgent workflow (e.g. `grainbow_fire`). A frame captured during the end of each gesture (timed by the measured capture time, 20 ms before the lift) is the page check (Fight tab plus field outline), the cleared check and the input of the snowflake catcher (three-frame window, falling-chain tracking, tap order rainbow, gold, basic blue/purple; a last 2-3 frame look before leaving) -> back to the mine. `mode: "hold"` holds every slot. | yes; 2026-12-06: 7-9 ores in 9.5-12 s after ~70 s gaps, 19 in 20.5 s after 138 s, field cleared |
| Freebies | when the shop-button gauge reaches 75% (watcher on the Stars frames), safety net 3 h | Store -> Freebie Pack -> Claim (one tap claims every banked pack; bank cap 13) -> close. No periodic visits (branch `fix/freebie-passive`). | yes |
| Lootbug | 15 s scan | Taps a lootbug and its Buy box. The owner's popup ticks (Game Speed only) are kept by the game. A match is ignored while a menu's red X shows (the Tier 4 artifact row on the Prestige page scored 0.884). On again from 2026-12-03 11:58. **Banked lootbugs** (since about 10:17 on 2026-12-03 no lootbug crawled; they were stored instead): the left buff column shows a bug icon, the count and an "All" bug icon; tapping "All" shows "Tap again to loot all", the second tap loots every banked lootbug (10 at 19:52: +2 gems, item chests, buffs) and opens the buff dialog with Buy Checked (the owner's ticks; total gem cost shown under it). The scan now does this when no lootbug and no open dialog shows (`LOOTBUG_BANK_*`), then the usual Buy Checked step; the Buy template is the "Buy Checked" label only (`lootbug_buy_checked_label.png`; the old one included the total 64 and missed a 30). | bank loot by hand 2026-12-03 19:52; bot's bank step not yet seen live |
| Floor Auto guard | 30 s | Turns the floor **Auto** toggle back on when found off. | yes |
| Level detection + run tracker | 60 s | Reads the HUD level; feeds `features/run_tracker.py`. No failed scan since 2026-12-01. | yes |
| Floor tracking | 0.5 s banner check, 10 s look | `features/detect_floor.py` (2026-12-03): `state.current_floor` from the floor-change banner ("Floor NN", read from cached frames, mostly the frame loop's), Floor Select reads and floor taps (exact), and a colour look at the play area between them (ore pair; the next pair down counts as floor Auto's step, other jumps are approximate). Dashboard tile "Floor" ("17?" = approximate or no longer matching); `[FLOOR]` log lines; metric `floor` on every change; conditions `floor_eq/gte/lte`. Read-only. | replayed offline on 7 h of saved star frames (banners read 26 of 26, looks followed the farm floor 17, the 21:25 climb and a contract jump to Virtual 23/24); not live yet |
| Bomb auto-fire | game | The game fires one chosen bomb on a slow timer (here the Exp Bomb, in the slot above **Stop**). It does not spend the other bombs; `bomb_basic_rotation_all` does. | owner, 2026-12-03 |
| `floor_manager` | 60 s | `star_floor` mode `setting` (since 2026-12-05: settings `FLOOR_PRIORITY` contracts = `buff_only`, stars = `always`, leveling = `off`, progression = `after_world1` up to `STAR_CHASE_FROM_FLOOR` (48; since 2026-12-08 every buff rule follows the **star generation buff** (telescope "2x", `floors.star_buff`) instead of Auto-catch, and with auto_prestige on that buff parks the miner on the deepest star floor reached (>= 19, `STAR_PREFER_ZONE` first) ahead of the climb, the climb-floor hold and Deep Delve jumps until two checks miss it (owner 2026-12-08); before that, with auto_prestige on the Auto-catch buff no longer parked the climb, and once the climb floor is reached the miner holds it until the prestige instead of following star floors: floor 49 is the first that does not insta-clear, owner 2026-12-08); veinmorph (2026-12-07) = stars while the Veinmorpher is in excess, else contracts; pets (owner 2026-12-10) = progression floors with a short run for the Happy-Bot pet (level-ups at 100+) and the Dwarf quest (World 2 upgrade buys): prestige at `PETS_PRESTIGE_LEVEL` (160; was 150 until the owner's 2026-12-10 ore-timing review) without the `PRESTIGE_MAX_LEVEL` buffer, Buy All without the `BUY_ALL_PASSES` limit, and Craft All + Buy All at the start of the `prestige` workflow; happybot (owner 2026-12-11) = pets with shorter runs for Happy-Bot: prestige at `HAPPYBOT_PRESTIGE_LEVEL` (135), the Exp Bomb from floor `HAPPYBOT_EXP_FLOOR` (30; `HAPPYBOT_EXP_EXCESS_FLOOR` 22 while the stock is in excess) instead of after Exp Gain, no floor cap (World 2 when the run gets there), runs reviewed with `tools/run_review.py`; Deep Delve jumps only in contracts). Before: mode `buff_only` with `prefer_floors` "19-24" (since 2026-12-05, owner: back to contract chasing when no star buff; 2026-12-04 22:15 to 2026-12-05 `after_world1`, star chasing for the rest of the run). Mode `buff_only` (2026-12-04 morning to 22:15 and since 2026-12-05, owner: for progression / contract chasing): the climb rule below for the whole run, i.e. park on the deepest World 1 star floor >= 19 only while the Auto-catch buff runs; without the buff floor Auto and the contract floor jumps move freely (no final-stretch parking). Mode `after_world1` (default 2026-12-03): "World 1 cleared" comes from the auto-fire step's floor panel read (every 2 min until a floor above 42 is listed), logged as `[FLOORS] World 1 cleared (N min after the prestige)` plus the metric `world1_clear_min` (21.9 and 23.8 min in the 13:56 and 14:21 runs; a restart mid-run logs the time of the restart instead). While the Auto-catch buff runs during the climb, park on the deepest star floor reached so far if it is floor 19 or deeper (`min_sign_floor`; owner 15:30, Virtual-block veins), until the buff ends; once floor 42 has been reached (clearing it is optional; owner 15:45), follow the deepest World 1 star floor for the rest of the run, buff or not (the bot's own catcher taps the stars): re-pick when the HUD loses the telescope twice (signs move) and look for a deeper one every 10 min; World 2 is only entered by accident; the floor Auto guard is suspended only while the HUD shows the zodiac telescope (two misses drop the hold), and a prestige drops it at once. Mode `immediate` moves as soon as the buff shows. `exp_autofire` (`exp_floor_tiers` "0:38,300:19,excess:1", until 2026-12-04 "...,900:1"; owner policy 2026-12-03, third version): the floor decides the XP per Exp charge, so the Exp Bomb fires from a minimum floor that depends on the stock: since 2026-12-07 (owner, back to prestige runs) any stock from floor 44 and the excess from 38 (`0:44,excess:38`: XP per ore rises from 44, floors insta-clear to at least 48; was under 300 from 38, from 300 from 19, the excess anywhere); once firing it continues until the stock is 200 below the tier (the excess tier: `BOMB_EXCESS_RANGE`, 100, below it). The floor is the parked star floor, else the deepest floor reached. Otherwise Bomb of Plenty or Transmuter (more charges) for contracts, off while parked; `resource_bombs` false (shipped default since 2026-12-03 17:20, owner: bank their charges, about 1200, for targeted Workshop/Construct upgrades) keeps both off outright, so between Exp phases the slot is off. Since 2026-12-04 (owner) the step has `resource_bombs` true with `resource_min` "excess" (700 until the excess setting): the larger of Plenty / Transmuter goes on auto-fire from `BOMB_EXCESS` (1050) charges and comes off below `BOMB_EXCESS` - `BOMB_EXCESS_RANGE` (950), while parked, or while `targets.saving()` reports a target armed or the `target_upgrade` workflow switched on with a purchase still to make (`[FLOORS] auto-fire: off (saving for ...)`). The counts are read whenever the bomb panel is open. Watch `contract.prestige_point_gain` in the `[RUN]` lines: if it stops reaching 5/5, the contracts need the bombs back (or pickaxe-only buying). Supply measured at about 20-30 Exp charges/min (2026-12-03; re-measured from metrics.csv 2026-12-07: ~8/min recharge below the cap, ~48/min fired, so ~17% of the time on auto-fire keeps Exp off the cap; `tools/xp_rates.py` gives levels/min per floor and bomb). Reads the deepest floor from the floor panel every 2 min until World 1 is cleared, and records the Exp charge count (`bombs.exp`) whenever the bomb panel is open. Logs `[FLOORS] auto-fire: <bomb> (<why>)`. **While a target farms a floor** (`state.target_floor`), auto-fire stays off and `farm_pulse` fires one Transmuter and one Plenty about every 50 s by switching auto-fire on for 0.6 s each (`[FLOORS] farm pulse: ... fired once`). Owner: only one Plenty, Exp or Transmuter applies per rock set. Continuous auto-fire burned about 1.3 charges/s. **Veinmorpher** (owner 2026-12-06, `bomb_policy.veinmorph`, arbiter and legacy): on auto-fire while the floor is read, at least `VEINMORPH_MIN_FLOOR` (owner 2026-12-07: 31, Cloud veins are short; 0 = no minimum), at most `STAR_MAX_FLOOR` and either its stock is in excess (`BOMB_EXCESS`, down to excess - range) or the floor is inside the star tracking preference (`STAR_PREFER_ZONE`, else a target short of veins, else 19-24); ahead of the other choices and Grainbow hunting, not of target farming; off again when it no longer qualifies. Since 2026-12-10 (owner) the Exp Bomb replaces it, on the hold floor and on star parks, once Exp Gain reached its target and while the Exp Bomb has charges (`bomb_policy.exp_after_gain`). **3x Experience buff** (owner 2026-12-11, `bomb_policy.exp_buff_fire`, `EXP_BUFF_AUTOFIRE` on): while the Elixir buff shows (seen within 10 s on a star stream frame or the check's own frame), the Exp Bomb goes on auto-fire whenever it has charges (from `BOMB_EXCESS_RANGE`, once firing down to 0), over every other choice (tiers, deep-run value order, Veinmorpher, Exp Gain hold, star-park bomb, contract hold); not while a target farms its floor or Grainbow hunts, and outside prestige runs not on floors from `BOMB_DESTRUCT_FLOOR` (or an unread floor) unless Exp is in excess. Applied in `arbiter.decide` (belief `exp_buff`) and as the last override in `manage_autofire` (only the prestige's forced bomb comes after it); the buff's rising edge queues this workflow at once (watcher `exp_buff`). `STAR_PREFER_ZONE` `deepest` parks on the deepest star floor up to `STAR_MAX_FLOOR`. Third step `floor_confirm` (2026-12-04): when the tracked floor (`features/detect_floor.py`) has been unknown or stale for 60 s, open Floor Select, read the green button and close (`[WF] floor_confirm: panel shows floor N`); skipped while the floor is known, off the mine, and on a possibly drone-paused rainbow floor (pause mode set and the mine rainbow). | star floor: automatic move to floor 22 live 11:38 (signs on 3, 9, 22); auto-fire: ON live 11:25 and 11:29 on the deepest floor, OFF 11:27 when a deeper floor opened (expected flip) and 11:38 after the star-floor move |
| Frame loop and Stars | 0.43 s | `features/watch_loop.py`, `core/frames.py`, `features/watch_list.py`, `features/stars.py` (Controls "Stars"). One thread captures the mine every 0.43 s, publishes a read-only `Frame` and runs the watch list (`watch_list.run(frame)`); the `stars` watcher's rolling three-frame tracker taps steadily moving gold blobs (zodiac stars, about 75 px/s), aiming 0.2 s ahead. Never takes the action lock, so it runs beside workflows; `core.tapper.passive_tap` drops a tap when other input was sent from `TAP_SETTLE_S` (0.1 s) before the triggering frame's capture and never overlaps a touch. HUD buttons inside the mine field (bomb cauldron, panel tabs, ore counters) are excluded. Near misses still go to `temp/catch_debug/`. Replaces the old 2 s Stars worker and the 5 s `catch_stars` workflow (off by default). | PR 1 merged; watch list PR 3 simulated tests only |
| Metrics | - | `[METRIC]` lines and `temp/metrics.csv`: gems before/after each bomb rotation (`gems_from_bombs`), bomb charge counts (Gem, Cherry, Battery, D20, Basic, Chain, Exp, Infinity) every 10 min, Upgrade Pickaxe level every 5 min, contract levels (`contract.exp_gain=6/7`) every 5 min. With every level scan (60 s), only in the CSV: `level`, `xp`, `xp_needed` (HUD "6.72t/7.07t", k/m/b/t parsed), `autofire_bomb`, `star_floor` (0/1); an `[XP]` summary line every 5 min. The `[RUN]` line at a prestige ends with the last values. Reader: `core/digit_reader.py`. | pickaxe and contracts live 11:06-11:07 |
| Notices | 30 s (watcher; was 5 min local, 45 min default) | Saves and dismisses the level / shard notification banners (`docs/NOTICES.md`). Pet level banners ("Axolotl Level 4!") stay until tapped and hide the buff column. | on since 2026-12-03 at the owner's request |

| `target_upgrade` | 60 s | **Targeted upgrade** (`features/targets.py`, owner 2026-12-03). One row of the Workshop, the Construct Research page or the Construct Statues page (Gild Statue; anchored on the gem icon of its cost box, a purchase counts only when the button goes dark), named by a label template, with the bar behind each cost (`costs`, "-" for veins/gems). Waits until Plenty + Transmuter charges reach `min_charges` (owner 2026-12-03 20:55: about 1700 before any farming task, default 1700; the Gild armed at 1456, ran out of charges and farms slowly; the cap is 1061 per bomb, was 1029) and every non-bar cost is met; then **holds prestige** (any duration; the owner accepts it, only a scheduled check that judges it impossible should stop it) and star following pauses; the climb keeps Buy All (pickaxe damage etc.). Once the farm floor is reached the miner is held there (floor Auto guard and contract floor taps blocked) with the Transmuter (else Plenty) on auto-fire, and Craft + Buy switches to pickaxe-only on World 2 farm floors (`target_farming_w2`; World 1 keeps Buy All; verified 2026-12-03 19:13: the Upgrade Pickaxe Buy sits at (752,400) at the top of the list at level 98). The farm floor comes from `features/ore_map.py` (wiki pairs + 80/20 / 50/50 rule): most unmet bars on one floor, then the best share of the scarcest. Every 5 min progress is checked (since 2026-12-19, owner: from the shared data first, `features/game_data.py`: the cost amounts read off the row on its last visit against the Currencies panel balances of its bars and veins, the tabs re-read when older than `check_every_s` and shared with the sale's read; the page stays closed while the data shows a cost short, and opens to buy, when the data cannot tell (amounts unread, gems) and at least every 30 min; a step with `export_key`/`export_done_at` counts as bought once the stats export shows it). Owner 2026-12-19: the target farms the **last missing resource** of its cost list (bars and veins; `pick_resource`), one at a time (Void drone); `veins` may list several zones ("Valley,Jungle,Volcano", World 3 Monument on page `construct_monuments`). Gold and gems come from the mine HUD with each level scan; Upgrades-page targets judge their bar (panel) and gold (HUD) the same way and open the page only to buy; data from before the last prestige counts as missing. On a page visit the row crop goes to `temp/targets/`, each cost is classified by colour (grey 128 = short, white = met), the floor is re-picked and a lit Buy (mean red >= 125) is tapped; a purchase is confirmed by the Buy going dark or the level box changing and counted in `temp/targets.json`. Logs `[TARGET] ...`. First target: Workshop "Transmuter Bomb Multi 9x > 10x" (Beepboopium 4.96m, Radion-73 3.86m, Cranium 2.75m: floor 40, then 42). | first target bought live 2026-12-03 19:53: armed 19:10 (level ~91, floor 23), farm floor 40 reached 19:35, Radion-73 met by 19:42 (-> floor 39), Beepboopium by 19:47 (-> 42), all three met and bought 19:53 (bars then 38.9m / 35.7m / 27.6m of 4.96m / 3.86m / 2.75m); prestige held about 30 min (run 55 min instead of about 25) |
| `grainbow_fire` | helper (queued) | **Grainbow** (owner 2026-12-04). The game's drone pause mode (bomb panel top-middle button, now set to *Drones Paused on G.Rainbow Floors*) stops the drones on a Golden Rainbow floor (×250 ore) until the floor clears. The rainbow hold queues this helper after three rainbow frames with the pause on (`features/action_hold.py`: no lasting-rainbow check, the drone's shower fooled it): it fires one Transmuter and one Plenty (`farm_pulse`, force). Logs `[GRAINBOW] ...`. Mode changes are logged as `[GRAINBOW] drone pause mode: X`; an unknown button look saves `temp/catch_debug/dronepause_*.png`. Since 2026-12-05 the run does no rainbow re-check (owner: the response is cheap); on the frame it reads the bomb panel from it only checks that the green drone pause is on (`drone pause not on` otherwise). With the frame loop (`features/stars.py`), rainbow hold takes the action lock from the first rainbow frame and hands it to this run (`features/action_hold.py`). | not seen live yet |

### Gold economy (owner 2026-12-09, settings in the Floors section)

The World 2 upgrade **Experience Gain** multiplies all XP by (1 + 0.15 L)
(Sandcasium bars, floors 49-50; gold limits it, not bars), so the runs now
go for it first and sell the ore they do not need
(`features/econ.py`; research in DEVELOPMENT_NOTES "Gold economy and Exp
Gain"). Owner values live since 2026-12-09 evening: `PRESTIGE_TARGET_LEVEL`
162, `EXP_GAIN_TARGET` 24, `SELL_SURPLUS` on, `CONTRACT_FLOOR_FOLLOW` off,
`PRESTIGE_TRANSMUTER` on, `BUY_ALL_PASSES` 2.

- **Exp Gain first** (`EXP_GAIN_TARGET`, 0 = off): once the run has reached
  floor 43, `craft_and_buy` buys only the Upgrade Pickaxe (20 taps at the
  top) and Experience Gain (step `exp_gain`: scroll to the bottom, find the
  row, read its level box, tap Buy while lit: every affordable level, owner
  20:45) until the level reaches the target, then Buy All again. The Exp Bomb never goes on
  auto-fire before that in the run (`floors.econ_override`, after every
  other rule and the arbiter): the Veinmorpher where it qualifies, else
  Plenty / Transmuter; on World 2 floors Plenty whenever it has 300
  charges (owner 20:35). If the row is not found 3 passes in a row the gate
  opens (`[ECON] Exp Gain row not found`).
- **Exp Gain rush** (workflow `exp_gain_rush`, every 120 s): from floor 49
  (Sandcasium) until Exp Gain reaches the target it calls `craft_and_buy`,
  so the bars are crafted and bought within minutes (owner 21:45).
- **World 2: Craft + Buy every 2 min** (workflow `world2_craft_buy`, every
  120 s; owner 2026-12-14): on floors 43 and deeper it calls `craft_and_buy`
  (its own 300 s timer keeps running on all floors), for more World 2 upgrade readings.
- **Buy All passes** (`BUY_ALL_PASSES`, 0 = no limit; owner 21:15: 2):
  after that many Buy All passes on World 2 floors in a run, `craft_and_buy`
  goes back to the pickaxe + Exp Gain branch. The last pass waits for the
  climb / hold floor (owner 2026-12-10), so the later ores' rows get bought. Gold is read before and after
  each Buy All (`gold_spent_buy_all`) and each pickaxe + Exp Gain visit
  (`gold_spent_exp_gain`) to compare against the prestige sale
  (`gold_from_sell`).
- **Sell surplus** (`SELL_SURPLUS`): each `craft_and_buy` pass opens Sell
  first; step `sell_surplus` taps **Lock All** (bottom left, closed padlock),
  jumps to the World 2 rows (Quick Jump, second button) and unlocks the rows
  of the World 2 ores up to the deepest floor of the previous pass (that
  pass's Craft All crafted them once), Sandcasium only once Exp Gain reached
  its target, then **Sell All** (arm + confirm). World 1 rows stay locked
  (contract bars). The prestige taps **Unlock All** before its Sell All.
  The bot owns the row locks while this is on. Log `[SELL] unlocked ...;
  Sell All done; gold a -> b`, metric `gold_from_surplus`.
- **Sell by bar targets** (owner 2026-12-18, `SELL_MODE` targets, dashboard card
  "Selling"): the same pass first reads the World 2 tab of the Currencies panel
  (`read_currency_panel` tabs `ores_w2`), then sells only those surplus ores
  that have no target in `SELL_BAR_TARGETS` or whose bars reached it; the rest
  stay locked. Unknown bar counts (a failed read in this pass, or one older than 120 s) keep the ore. Default
  targets: the World 2 bars of Platinize Statues 7-9 (Lapis 3.6e12 ...
  Pinguinus 3.08e12). Log `[SELL] kept by SELL_BAR_TARGETS: Quartz (bars ... <
  target ...)`. Needs `buy.sell_surplus` on in the active preset. Sell-row
  templates exist only for Lapis through Frostbite, so Icebloom, Pinguinus and
  the Jungle/Volcano ores (Macawrock onward) are logged as "not found" and not
  sold yet.
- **Contracts**: `CONTRACT_FLOOR_FOLLOW` off skips the contract floor jump;
  Ore Sell Price (+15 % per level) is bought to level 7 every run
  (`buy_rows` entry `ore_sell_price_tpl@7`) with `CONTRACT_PLAN` prestige;
  `deep` and `fight` keep it at its gate level ([CONTRACTS.md](CONTRACTS.md)).
- **Prestige**: `PRESTIGE_TRANSMUTER` (strategy `buy.prestige_transmuter`) puts a bomb on
  auto-fire right before prestiging: `buy.prestige_bomb`, the Transmuter, or Plenty in pets and
  happybot (owner 2026-12-14). The Transmuter also stays on World 1 floors (deepest floor < 43)
  wherever the policy would choose Plenty / Transmuter or nothing, so the
  early contracts get bars without floor jumps.

### Resource panel: income measurement (2026-12-11)

The mine's top-right corner lists recently collected resources: one opaque
box per resource (fill RGB 105,80,81), right-aligned at the screen edge, rows
46-47 px apart from y 113 (box tops 113, 160, 207, 253, 300, ...). Each row
reads `+284e3/m 143e3 <icon>`; top to bottom ores, bars, veins, stars (the
zodiac signs). What the parts mean, from about 30 min of live frames read
once a second on 2026-12-11 (flower, snow and Transmuter periods) and the
saved `temp/catch_debug` / `temp/grainbow` frames since 2026-12-05:

- **Total** (white): the current stock of that resource. It falls when Craft
  All uses ores, when an upgrade is bought (bars 330e6 -> 21.4e6 at
  22:00) or when ore is sold; bars also rise from crafting. Three significant
  digits from 1e5 up, so a slow rate on a large stock moves in steps.
- **Gain** (green) without "/m", e.g. `+12400` or `+1.53e6`: the amount
  collected **since the row appeared**. A row appears when a resource is
  picked up and it was not listed; it counts up for about 5 s (median 4.5-5 s
  for ores, bars and veins, range 1-6 s) and then switches to "/m". It is not
  specific to bars: bars, veins and stars come in bursts (Transmuter clears,
  vein and star pickups), their rows disappear again before or soon after the
  switch, so they are mostly seen without "/m" (all 21 star rows and 10 of 22
  bar rows in the sample vanished still showing `+X`). Under a steady
  Transmuter auto-fire bar rows show "/m" like ores (`+18.0m/m 456m`).
- **Gain with "/m"**: the game's collection rate per minute. It behaves like
  the average since the row appeared, not a sliding window: between pickups it
  decays smoothly (about 1-3 % per second), a burst makes it jump (a bar row
  13.3e6/m -> 109e6/m in one second), and it lags real changes. For strategy
  comparisons the stock's rises are the better measure.
- A row fades out a while after its last pickup; a fading box is detected
  (its fill drifts by one level first) but not read.

**Reader and log** (`features/resource_panel.py`, setting section "Resource
panel"): `read_panel(img)` finds the boxes by their fill in the right margin,
reads the text with binary glyph templates (`images/digits/panel/`, `g_*`
green, `w_*` white, harvested from labelled real frames; letter units k/m/b
of the old notation too), and matches the icon against
`images/resource_panel/<kind>_<name>[_<n>].png` (33 labelled icons: ores,
bars, veins, zodiac stars; an unknown icon gets a colour signature `u...`
and, between rows of one kind, an inferred kind such as `bar?`). The
watcher `resource_panel` (fast, on the frame loop's frames, never a hit, no
lock, no taps) reads once per `RESOURCE_PANEL_INTERVAL_S` (1 s) while
`RESOURCE_PANEL_LOG` is `on` (both live) and appends the readable rows to
`temp/resource_panel.csv`, rotated at 5 MB (`.1`-`.3`):

`ts, time, floor, row, kind, icon, gain, per_min, total, raw, strategy, autofire`

(`floor`: `detect_floor.known_floor()`, empty when unknown; `strategy`:
`features.transmute_hold.status()` when that module exists, else `n/a`;
`autofire`: the auto-fire slot bomb, `floors.slot_bomb`, empty when the bomb
panel is closed). An unknown icon seen at the same row in two reads in a row
is saved once to `temp/resource_panel_icons/<signature>.png` (log `[RESOURCE]
new panel icon ...`, at most 200) and matched by that name afterwards; to
label it, move it to `images/resource_panel/<kind>_<name>.png` (kind ore,
bar, vein or star; a second look of the same icon gets a `_2` suffix).

Accuracy and cost: 7,470 rows read on 1,612 saved catch frames (2026-12-05
to 11), 300 Grainbow frames (2026-12-07) and 1,677 live frames (2026-12-11);
5 solid rows stayed unread (a sprite, a banner or a differently scaled
frame over the text), fading rows are skipped by design. 72 randomly drawn
reads checked by eye after the last fix were all correct; the one misread
found before it (a green 8 read as 6 on a row one fade step down) led to the
strict fill check. The glyph templates were harvested from 21 labelled frames
of the same sets, so the counts are not a clean holdout. About 1-2 ms per
read with four rows (3-4 ms under `nice` beside the emulator) plus about 1 ms
for the slot bomb, once per second.

**Analysis** (`tools/resource_rates.py`):

```text
python tools/resource_rates.py --by strategy            # transmute hold variants vs plain auto-fire
python tools/resource_rates.py --by floor --by autofire --kind bar
python tools/resource_rates.py --window 10              # per 10-minute window and icon
python tools/resource_rates.py --ready bar_pink=4e9     # minutes until a stock reaches an amount
```

Per icon (and group): `rise/min` (sum of the stock's increases between reads
no more than 10 s apart, per covered minute; spending left out), `net/min`
(spending included), `shown/min` (mean of the panel's own `/m` values),
`bursts` and `burst_sum` (rows that appeared with `+X`: count and the largest
`+X` of each). `--ready` uses the rise rate of the last 30 min, a first step
toward telling targeted builds when their resources are ready.

### Setting up the next target (for agents)

1. Pause the bot (`~/scratch/obs/g.sh pause`), open Menu -> Workshop (or Construct -> Research), screenshot. Maxed rows are hidden; rows that need two resources from one floor are cheapest to farm.
2. Cut the row label (first text line, without the changing "9x > 10x" part) into `images/workflows/targets/<page>_<row>_tpl.png`; check it scores >= 0.85 on the row and well below on the other rows.
3. Name the bar of each cost in row order (icons as in Floor Select; names from the wiki Floors table in `features/ore_map.py`), "-" for veins or gems.
4. Edit the `target_upgrade` step (dashboard workflow editor or `config/user_workflows.json` + `reload_cfg`) with a new `name` (purchases count per name), then resume. Check `[TARGET]` lines and `temp/targets/` crops.
5. Several `target_upgrade` steps in one workflow run in order: a step waits ("queued behind ...") while an earlier one has not reached its purchases. Current queue (2026-12-03 20:30): Transmuter Bomb Multi (bought 19:53) -> Gild Statue (Obsidian 410m, floor 17; the bar icon matched the Floor Select Obsidian bar within 1 colour step) -> Unlock Deepsea Zone Veins (Lapis + Quartz, floor 44; while a target climbs past World 1 its step reads the deepest floor itself; armed 22:26) -> Gild Statue 3 (VR-Demonite 595.73m, floor 23; Virtual veins 8.96k and 1400 gems, both short at 22:41: 4221 veins, 575 gems). Gild Statue 3 bought 2026-12-04 22:50; Gild Statue 4 (Space veins 11.63k, Meteorite 863.81m, 1500 gems) was bought outside the bot's count; since 2026-12-05 20:40 the target is Gild Statue 5 (Cloud veins 15.14k, Angelite 1.25b, 1600 gems); bought 2026-12-07 ~07:48. Since 2026-12-07 Gilds 6-9 are queued (Radion-73, Copper, VR-Tin, Enemite, wiki costs); statue steps queue strictly in order, even while one waits for veins/gems. A row with `veins` (zone of its first cost) makes star following prefer that zone's star floors while the veins are short (owner 2026-12-04 23:10). Since 2026-12-07 a target short of its `veins` farms them itself: armed, prestige held, on the zone's last floor (Virtual -> 24; bars first), with the Veinmorpher on auto-fire while it has the BOMB_EXCESS_RANGE buffer (`state.target_veins`). Gilds follow the wiki's "Gilded Statue Costs" order (Adamant, Obsidian, VR-Demonite, Meteorite, Angelite, Radion-73, Copper, VR-Tin, Enemite; gems 1200 + 100 each). The wiki's statue names don't match the game's. Two-line labels need their own layout entry in `targets.LAYOUTS` first. Owner order (2026-12-03): World 1 Workshop rows now; World 2 Workshop rows only after the Deepsea veins (Construct Research, Lapis + Quartz 85.2m each, floor 44) and their frequency upgrade; Gilding waits for gems (1073/1300).

### When the game speed changes (owner 2026-12-16)

The phase timings (the Transmuter pulse beside a Plenty or Veinmorpher
auto-fire, and transmute+pulse) plan on the auto-fire period, which is
1250 ms / game speed. The live setting `GAME_SPEED` (Settings ->
transmute_hold) must match it. Since 2026-12-17 the hourly workflow "Stats:
export JSON" sets it: after each export it measures the auto-fire period on
the mine (~12 s of timer-bar resets, read only) and patches `GAME_SPEED` to
1250 ms / period, rounded to two decimals like the menu
(`STATS_EXPORT_GAME_SPEED`, on by default). The `[STATS] game speed:` line
logs the export's `game_speed_multi` beside it, which is not used: it can lag
(2026-12-17: 2.2248 at 13:43 against the menu's 2.26 and a measured 553.8 ms;
2.2572 at 18:18 against 553.5 ms, cause unknown). The steps below remain the manual way.
Measured: 2.03x 617 ms, 2.06x 607 ms, 2.08x 600 ms, 2.12x 590 ms. The
speed changes with the contracts buff (missing while delving, or after the
contracts upgrade on deep World 2 before any contract purchase), skins
(Leprechaun ~1.5 %, more as it levels) and speed upgrades. A wrong value
drifts the taps against the auto ticks: at 600 ms against a real 617 ms
the Transmuter landed on an empty field and marked almost nothing.

1. Read the speed in game and set it live, without a restart:
   `curl -s -X POST localhost:6001/api/config/settings/patch -H
   'Content-Type: application/json' -d
   '{"transmute_hold":{"GAME_SPEED":2.12}}'` (back up
   `config/user_settings.json` first; never the full settings POST).
2. Leave `TRANSMUTE_HOLD_TAP_EVERY_MS` at or just above one period
   (607 live): with phase timing it is rounded to whole ticks, so any value
   from ~0.5 to 1.5 periods taps every tick; 1250 taps every other tick.
3. Check, read only, while the pulse runs (a `[TRANSMUTE_HOLD] pulse:
   firing the Transmuter` line in `bot.log` without a later `stopped:`):
   `cd ~/repos/Idle-Obelisk-Miner-Bot && .venv/bin/python
   tools/mark_detector.py track grpc 60`. It prints one row per auto-fire
   clear (Transmuter labels on the last frame before it, marked or not,
   whether the Fire button showed a press) and a summary. Healthy at 2.12x
   (2026-12-16 15:40): 145 of 150 clears marked, a tap seen on 149, median
   clear gap ~587 ms (= the period). Many ticks with a tap but unmarked
   means the timing is off: re-check the speed, then
   `TRANSMUTE_HOLD_PULSE_OFFSET_MS` (-40 live; the set is back ~480-540 ms
   after a clear, so the window before the next clear is ~50-110 ms).
   The median clear gap also shows the real period when the speed shown in
   game is in doubt.
4. Record the change in docs/CHANGELOG.md (settings table).

### Intended next (not built yet)

| Item | Why / how | Notes |
| --- | --- | --- |
| Obelisk fights | Each win raises the level cap by 5, which multiplies PP per run by 1.084^5 = 1.5. Open the obelisk at the end of a run (highest pickaxe damage); fight only when the red armor warning is gone. | Obelisk 29: armor 18.5t, HP 331q; pickaxe damage ~2m at level 58. Read the damage at level ~128 first to see how far off it is. The upstream fork had `obelisk_fight` workflows (DEVELOPMENT_NOTES.md) that can be revived. |
| Drone points before prestige | Done 2026-12-09 (owner): the `prestige` workflow sells all ore and exchanges the gold first. | Sell All was worth about 5x the gold balance on 2026-12-09 (19.1e9 vs 3.7e9). |
| Game restart recovery | After an emulator or game restart the Agreement dialog and Offline Gains dialog block everything. A watchdog could relaunch the game (`monkey -p com.checkbox.minershminer`) and dismiss both. | Coordinates in the screen map below. |
| Chests and relics | `features/items.py` (`ITEMS_ENABLED`, off) opens item and relic chests and keeps buffs running. Needs a check on this account's layout before switching on. | Never automate Relic **Reroll** (200 gems). |
| Event extras | Snowflake catching (falling, moving targets), Training with event coins, Refinery (Gem Bars cost gems: never). | Wiki: the Auto Catch snowflake upgrade automates catching. |
| Gem statistics | Freebies counted 5 gems per Claim tap, but one tap claims all banked packs. | Fixed 2026-12-05 (`fix/freebie-claim-all`): packs counted from the banked drop, 10 gems each. |
| Contract rows beyond Rainbow Floor Multi | Super Star Supernova Chance and the World 3/4 rows (locked until those worlds) are not bought; Rainbow Floor Multi only with `CONTRACT_PLAN` deep or fight. | Add their label templates to `contracts_buy` when the account reaches World 3. |

### Deliberately not automated

- Anything that spends gems (Relic Reroll, Gem Bars, Store purchases, paid
  Lootbug offers).
- Cloud save actions (Download/Upload/account options; "View Checkbox
  Account Options" leads to **Delete Cloud Save**).
- Skill Tree purchases (the upstream feature only dry-runs) and Cards, Pets,
  Construct, Stargazing, Challenges, Monuments: one-off or rare decisions
  that are not "clicking to the next threshold".
- Smart Craft (World 1 only; replaced by Craft All + Buy All).

## Prestige timing

### Buffer: prestige when the Exp Bomb runs out (owner 2026-12-09 21:40)

With Exp Gain bought, almost all of a run's XP comes in the hold on floor
54 with the Exp Bomb firing (level-162 run: 96 % of the XP in its last 20
of 75 minutes). Without the Exp Bomb that rate drops ~7x, so the best level
is where the charges run out (`tools/prestige_hold.py`). Settings:
`PRESTIGE_TARGET_LEVEL` is the lower bound (162), `PRESTIGE_MAX_LEVEL` the
upper (170). From the target to the max, `prestige_check` (every 60 s)
prestiges once the latest `bombs.exp` reading (at most 5 min old) is under
60; at the max it prestiges regardless, so a large stockpile is split over
several runs. An unread stock keeps levelling. With the max at 0 the target
alone decides, as before.

### Hold: a due prestige waits for buffs and a half-full XP bar (owner 2026-12-11)

`features/prestige_hold.py`, asked by `prestige_check` (every rule: target
level, XP predictor, stall, happybot / pets levels) once the prestige is due.
It postpones the prestige ("not due - ...; held: ...") while:

- the Elixir **3x Experience** buff shows (`floors.exp_buff`, template
  `images/workflows/hud/exp_3x_buff_tpl.png`);
- a **star buff** shows (`floors.star_buff`: telescope 2x or 3x Super Star);
- the **XP bar** is past `PRESTIGE_HOLD_XP_FRACTION` (0.5) of the current
  level: the latest HUD XP reading (at most 150 s old, same level as the HUD
  now). The HUD numbers are cumulative, so the fraction is
  `(xp - need/1.2) / (need - need/1.2)`, not `xp / need` (which is always
  above 83 %). Unknown or stale: no hold from this rule.

The buffs come from the latest frame loop frame when one is under 10 s old
(`state.buff_frame_ts`), else from one fresh screenshot in the workflow slot;
a failed capture or a frame off the mine counts as "unknown" (no buff hold)
and an older image is never used. Holding is capped at
`PRESTIGE_HOLD_MAX_MIN` (8, live, 0 = no holds) minutes per run in total
(Elixir buffs roll about every 146 s and can chain); then it prestiges
anyway. The clock restarts with each run (`run_tracker.run_start_ts`
changes, `mark_prestige`, a manual prestige) and on a bot restart. Never held:
a prestige due because the run reached `PRESTIGE_MAX_LEVEL` (the hard cap).
Logs: `[PRESTIGE] prestige held: <reasons> (...)` once per hold (again when
the reasons change), `[PRESTIGE] prestige hold over after N min`,
`[PRESTIGE] prestige hold cap reached`. A held check runs again at the next
`auto_prestige` interval (60 s) or `prestige_level` watcher hit (45 s).

### The rule

Prestige Points depend only on the level reached in a run (wiki, Prestige
page): `PP = 12 * 1.084^(level - 10) * multiplier` below level 200 (above 200
there is an extra `* (1 + 0.05 * (level - 200))`). So **each level is worth
about 8.4 % more PP than the one before** (ln 1.084 = 0.081 in continuous
terms), wherever you are.

What we want to maximise is PP per hour of play, `G / T` (G = PP gain if you
prestige now, T = run time so far). Keep playing while the gain is still
growing faster than that average:

```
dG/dt = G * ln(1.084) * (levels per minute)
keep going while  dG/dt > G / T
<=>  minutes per level < T * ln(1.084) = 0.081 * T
```

> **Prestige once the time since the last level-up exceeds 8 % of the run
> time so far.** Intuition: the next level adds 8 % to the gain; if it costs
> more than 8 % of the time already spent, starting over is faster.

| Run time so far | Prestige when no level-up for |
| --- | --- |
| 10 min | 0.8 min (but `min_stall_s` = 2 min) |
| 20 min | 1.6 min (2 min) |
| 25 min | 2.0 min |
| 30 min | 2.4 min |
| 45 min | 3.6 min |
| 60 min | 4.8 min |

The time since the last level-up is a lower bound for the current level's
duration, so it is safe to act on. The rule ignores the ~30 s spent on the
prestige itself and the first seconds back to level 28 (negligible next to a
25 min run).

### Implementation and guards

`prestige_check` (step in `auto_prestige`) applies the rule with `ratio`
0.08 plus guards: `min_level` 50, `min_run_s` 600, `min_stall_s` 120 (level
scans run every 60 s), and `max_stall_s` 1800 (always prestige after 30 min
without a level-up, e.g. at the level cap: XP past the cap does nothing).
Its log line shows the inputs, e.g. `prestige_check: DUE - level 128, run
25.2 min, no level-up for 2.1 min (threshold 2.0 min)`.

Early bias (owner, 2026-12-03): World 1 time is worth more than World 2
time (veins exist only in World 1), so up to 10% PP/h may be traded for an
earlier prestige. Analysis of 24 logged runs (script idea: rebuild each
run's level curve from `Level scanned` lines, PP/h = 1.084^L / (T + 1.5 min)):
- Runs before contracts and the Exp Bomb peaked at about level 126 after
  20 min; 90% of the peak was reached at about level 123 after 16 min. The
  bot prestiged at 127-129 after 24-26 min (about 91%).
- The two runs with contracts and the Exp Bomb keep levelling once the
  miner reaches the deepest floor and the Exp Bomb fires (11:02 run: 126 at
  23 min, 138 at 36 min); their peak moved to about level 138 after 36 min.
  Any rule that fires on the mid-run plateau (about 28 min) loses 20-40%
  there, and a 5-min level-rate window rule fell to 57%.
So the stall rule stays at 8% / 2 min until the final stretch has begun
(Exp Bomb on auto-fire on the deepest floor, or parked on a star floor in
`after_world1` mode; `floors.final_stretch()`), then uses 5% / 90 s. In
`after_world1` mode the run ends on a World 1 star floor, where levelling is
slower, which brings the prestige forward by itself. Each `[RUN]` line now
ends with `hindsight best: level L at M min, this run X% of it`: if X stays
above 95%, lower `final_ratio`; below 90%, raise it.

The run tracker (`features/run_tracker.py`) median-filters the level over
three scans, starts a new run on `mark_prestige` or on a confirmed level drop
(manual prestiges count too), persists to `temp/run_tracker.json`, and logs
`[RUN] new run (...); previous run: best level L after M min (base PP/h X)`.
`base PP/h` = `12 * 1.084^(L-10) / hours` without the account multiplier:
compare it between runs to tune `ratio`. Paused time counts as run time; a
long pause makes the next check prestige at once.

### Observed levelling rate

- Before automation (2026-12-02 21:37 run, Buy All by hand): level 61 after
  1 min, 106 after 8, 126 after 18, then one level every 2-3 min to 133 at
  32 min and none in the next 15 min. The rule would have prestiged at about
  level 130 after about 23 min.
- With the bot (19 runs, 2026-12-02 22:52 to 2026-12-03 06:46): best level
  **127-129 after 24-29 min** (one run 132 at 31.9 min), base PP/h
  3.6e5-4.4e5. Typical curve: 74 at 2 min, 100 at 7, 111 at 10, 120 at 14,
  121 at 15, then about 2 min per level from ~125.
- Level cap is 170 (obelisk 28); runs end ~40 levels below it, so the cap is
  not what limits a run: levelling speed is.
- Best prestige point from the logged level curves (2026-12-03): PP/h
  peaks at level 128 / 18 min (2 Dec 22:52), 127 / 18 min (23:16) and 131 /
  20 min (3 Dec 08:18, the first run with contracts); the 8 % rule
  prestiged 2-5 levels later. Each level adds 8.4 % PP (HUD gain 69.3m at
  128, 95.7m at 132), and near the optimum PP/h is flat (5 minutes late cost
  about 5 %). The optimum rises when levelling gets faster (contracts,
  Exp Bomb on the deepest floor); the rule follows that by itself, so the
  ratio stays 0.08. Prestiging later only pays if time on the deepest floor
  is worth something outside PP (floor 45 progress, veins).
- Contracts (Exp Gain, Prestige Point Gain) were never bought before
  2026-12-03. The owner bought them by hand in the 06:46 run (paused
  06:54-07:23 and 07:36-07:55): it reached **141** (prestige after 92 min,
  50 of them paused) instead of 128. `contracts_buy` buys them every run
  from 2026-12-03 08:28; compare the `[RUN]` lines from then on.

## Game screen map (900 x 1600, English)

Coordinates are full-resolution screen pixels.

- **Mine (main screen)**: HUD top-left level box (`DETECT_LEVEL_ROI`
  (0,61,60,89)), PP `2.35m(+68.4m)` = balance (gain if you prestige now), XP
  bar; top right gold and gems. Right side: obelisk button (843,440) with its
  cooldown timer, floor buttons, floor **Auto** toggle (843,867), **Event**
  button (seasonal icon at about (843,1027); the "Event" label under it at
  (843,1077) does not react to taps). Bottom right: bomb
  panel toggle (816,1302), item bag (816,1395). Bottom bar: three pins at (100/200/300, 1511), owner-chosen via Setup Pins
  (default craft, upgrades, sell; since 2026-12-06 craft, upgrades, drones; shown on the mine and on every menu page, `features/pins.py`), main menu (450,1508), Store (765,1512).
  Two HUD panels open from the top-right icons and cover the bottom bar (in
  the 2026-12-18 frames the shared menu X is not visible while they are open;
  the older capture `tests/data/metrics/stats_pages_1.png` still showed it, so
  `_close_menu` looks for the menu X first and the panel X second):

  - **Currencies panel** (cart icon, about (837,48); title
    `workflows/hud/currency_panel_tpl.png`, ROI (85,145,265,195); 2026-12-18):
    six tabs in one row at y 173, centres x 296 / 379 / 463 / 546 / 630 /
    713 = chests, World 1 ores, World 2 ores, locked, locked, stars. The
    selected tab is the one whose box has no red (the red count reads 0 for it
    and 830+ for the others; the locked tabs read 0 the same way but are dark,
    box mean 9.4 against 28-50). Rows start at y 200, pitch 33 px, dark fill
    (25,20,15), names in x 110-296, numbers in x 328-470 (one column) or
    x 328-470 (ore) and x 512-700 (bars). Chests: 27 slots, 16 filled (Item /
    Relic / Mythic / Divine Chests, Drone Points, Skill Points, 10 vein
    rows); World 1 ores: 26 rows Tin..Cranium, ore and bars each; World 2
    ores: 20 rows Lapis..Pinnaclite; Stars: 24 slots, 12 filled (Super Stars,
    Aries..Aquarius). `features/currency_panel.py` reads them by label
    templates (`images/currency_panel/names/`, 74 masks cut by
    `tools/cut_currency_names.py`) and number columns.
  - **Stat Pages panel** (icon left of the cart, about (755,48); title
    `workflows/hud/stat_pages_tpl.png`, ROI (370,145,610,195)).
  - Both panels close with the same **X** at (450,1362)
    (`workflows/hud/panel_close_tpl.png`, 1.00 on either panel, at most 0.28
    on every other 900x1600 fixture).
- **Main menu** (450,1508): Permanent (Prestige, Drones, Chests, Relics,
  Store, Workshop, Skill-Tree, Challenges, Cards, Pets, Construct,
  Stargazing, three locked tiles at obelisk 30/37/70), This Prestige (Craft
  (168,932), Upgrades (335,932), Sell, Contracts (667,932)), Miscellaneous (Stats, Cloud,
  Options, Logs). Every page has the **X** at (550,1512)
  (`workflows/menu/close_menu_tpl.png`, 0.98 on pages, 0.53 on the mine).
- **Craft**: rows per bar type; bottom row 1x / 5x / 50x / 500x / Max and
  **Craft All** (632,1432). The first tap turns Craft All orange (armed), the
  second crafts.
- **Upgrades**: list keeps its scroll position; **Buy All** (746,1430), same
  arm/confirm. World 2 rows cost a bar plus gold; rows below the player level
  show "Unlock At Level N". One Buy All at level 133 spent 2.24b of 2.51b
  gold. Each row shows its two costs as "have/need" (2026-12-15): the bar
  cost right of the bar icon (x 213-387) and the gold cost right of the coin
  (x 455-629), both at dy 60-83 of the row, in a 16-19 px tall font with the
  xp "e" and "/" and a 1-2 px point ("3.04e6/101e3", "1.33e9/350e6"). A row
  the player cannot afford dims its bar line to half brightness (peak 128);
  the gold line stays white. `core.digit_reader.read_cost_text` reads both
  (cost font, brightness normalised per box).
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
- **Bomb panel** (cauldron at (816,1302) opens and closes it; needs a held
  tap, the bot's tapper does that): row 1 Gem (139,1131), Cherry (231,1140),
  Battery (320,1131), D20 (411,1131), Founders (502,1142), Veinmorpher (591,1131,
  unlocked 2026-12-06); row 2 Basic
  (140,1231), Chain (232,1243), Plenty (321,1229), Exp (412,1231), Mega
  (501,1231), Infinity (591,1231), Transmute (683,1229). Bomb of Plenty:
  "Marks Rocks to give 10x Ores"; Transmuter: "10x Bars"; Megabomb: "MEGA
  damage"; Founders Bomb: 10% for 10 s 2x game speed (2026-12-03). Their
  art touches the top of the count digits (the reader crops glyphs to the
  shared digit band). Tapping a bomb
  selects it (description, recharge time, damage); the **fire-mode button**
  (658,1328) shows the current mode (mushroom = Fire All, turtle + "zzz" =
  slow, rabbit = rapid) and cycles on a tap (the rotation needs Fire All);
  **Fire All** (658,1413)
  turns orange on the first tap and fires every charge of the selected bomb
  on the second. Cherry: the next N bombs are free; Battery: refills 2
  random bombs per charge; D20: 5% chance to refill 43 charges; Gem: 3%
  chance of a gem per bomb. Chain fires 13 bombs 1.25 s apart. One Gem ->
  Cherry -> Battery -> D20 pass refilled 66 / 63 / 19 Gem / Cherry / Battery
  charges, the next 26 / 26 / 6, the next 12 / 12 / 4. The slot above the
  green **Stop** (100,1015) is the game's auto-fire bomb (Exp Bomb); selecting
  another bomb does not change it. Counts in yellow are at the bomb's cap.
- **Event** (842,1015, Christmas event "Seasonal (Christmas)"): bottom tabs
  Fight (90,1400), Refinery, Training, Snowflakes, Rewards. The Fight page
  shows the miner walking a path, monsters with HP, waves (best 50) and the
  ores on a fixed grid: x 250 and 650, y 357 + 80k for k = 0..10 (22 slots).
  The field cap is 20 ores (owner 2026-12-06, from the player menu dropdown;
  upgrades raise it). About 8 new ores per minute; a full field overwrites the oldest. A bauble
  breaks with one tap, bags with two, bells and gingerbread need several;
  holding a finger on an ore keeps hitting it ("+1 Bauble",
  "+1 Gingerbread"). Entering the event after time away shows a "While you
  were away..." summary (title about (450,525), tap anywhere closes it) that
  dims the tab bar; `event_collect` dismisses it first. The event changes every other month: check the grid and
  the Fight tab template on a new event before trusting `event_collect`.
  From 2026-12-05 the event is in its "corrupted" stage: pink field, waves
  restarted, click damage reset (ores need more hits); slot detection
  measures the ground colour per frame and repeat holds grow longer.
- **Contracts** (menu -> Contracts, (667,932)): header with contract number,
  contract points, Auto Complete box, Reward 10, Respec (refund charges), the
  bars the current contract needs and a **Complete** button (450,461) when
  they are crafted: one tap completes every contract that is already met
  (26 -> 31, +50 points); Auto Complete did not do it while the page was
  open. Below: World 1 and World 2 upgrade rows (label left, level, buy
  button at x 715-835, row pitch 150 px), then locked World 3/4 rows. Bottom:
  **Buy 1** (199,1433), Buy 5, Buy 10, **Buy Max** (698,1433); one tap buys,
  no confirmation. **Prestige resets the upgrades, the contract counter and
  the points** (317 contracts / 764 points before, 26 / 250 three minutes
  after), and every row except the first shows "Need 1 of Previous Upgrade"
  until the row above has one level. Order: Pickaxe Damage Per Contract,
  Triple Craft, Pickaxe Super Crit, Bomb Recharge, **Exp Gain** (max 6),
  Pickaxe Crit Damage, Pickaxe Damage, Upgrade Bar Costs, **Prestige Point
  Gain** (max 4), 10x Craft, then World 2: Bomb Damage Per Contract, Ore
  Sell Price, **Vein Income Multiplier**, Ultra Crit, Golden Floor, **Golden
  Vein Chance**, Super Star Spawn, **Base Game Speed** (max 11), Rainbow
  Floor Multi. Button colours as on the Prestige page; Maxed is green.
- **Founders balloon**: an orange/blue striped balloon labelled FOUNDER
  carrying a crate drifts over the mine (seen at (329,674), (426,794),
  (474,651)). One tap on the crate (orange emblem between blue straps)
  claims it: a popup lists 20 gems, Double Ore / Game Speed / Vein Spawn 3x
  for 10 min, 280 Cherry charges, Fuel 2x, Star Rate 2x, Auto-catch 16 min,
  Item Chests 4x, Relic Chest 2x (2026-12-03), and closes by itself.
- **Floor panel** (HUD button (840,660); title "Floor Select"): World tabs
  1 (582,134), 2 (658,134), 3 and 4 locked (dark). World 1: floors 1-42 in
  two columns (odd x 341, even x 691; floor 1 at y 186, 51.5 px per row),
  world art blocks Stone, Magma, Virtual, Space, Cloud, Atomic. World 2: Deep
  Sea 43-44. The current floor is the green button; X at (450,1296); tapping
  a floor moves there at once, closes the panel and switches floor Auto off.
  Zodiac floors carry a teal square icon (BGR 128,128,0) beside the floor
  (2026-12-03: Taurus 3, Gemini 9, Aries 22); the icon holds the sign's coloured glyph
  (read by `features/zodiac.py` for STAR_SIGN, 2026-12-13); on such a floor the HUD shows a
  telescope + sign box at (0-90, 520-560) and gold sign stars drift across.
  The panel lists only floors reached in this run (17 rows of buttons at
  13 min after a prestige); until floor 42 is cleared the World 2 tab shows
  "Clear Floor 42 To Proceed" and "World 2 Traits: Each Ore has a Modifier"
  instead of buttons (2026-12-03 11:55).
  After a prestige every floor must be cleared again (the HUD shows a
  counter box instead of the down arrow until it is), floors 43-44 included;
  floor 44's box counts the rocks to unlock floor 45 (234 on 2026-12-03).
- **Upgrades** top row: **Upgrade Pickaxe** level box (750,326) "55/171",
  costs pink bars; World 2 rows below.
- **Buff column** (left, y 540-800): Lootbug count, Game Speed, 2x Ore, 3x
  Vein Spawn, Star Rate (telescope 2x), **Auto-catch** (star icon). Timers
  run at half the popup's minutes (16 min Auto-catch showed 7:40).
- **Archaeology** (menu -> Archaeology tile (167,700); frames
  `tests/data/archaeology/`, 2026-12-20): opens on the **Upgrades** tab.
  Header: hamburger (80,155), the stats-popup icon (coloured blocks, (147,155);
  opens the stats popup over y 215-745, two columns of "Label: value"), the
  fragment balances in two rows of four boxes (values x 247-333 / 394-480 /
  541-627 / 689-775, y 115-150 and 165-200: common, rare, epic, legendary;
  the second row is 0 on this account) and a green "i" (813,157). Bottom tabs
  at y ~1395-1445: Digsite (225), Upgrades (375), Idols (525), locked ?????
  (675); the shared menu X (550,1512) and main menu button (450,1508) stay
  visible. The list (y 214-1360) scrolls: top "Stat Points: N" (y 235), the
  five stat panels 200 px apart (value box x 232-269, between the red "-" at
  ~190 and "+" at ~310), the banner "Gem Upgrade Caps scale with Archaeology
  Level", gem rows (blue cards), fragment rows (brown cards), then "Highest
  Stage N To Unlock" rows. Each row: icon x 100-160, description panel
  (25,20,15) x 178-640 (two description lines and the "now > next" effect
  line), level box "level/max" x 664-797 just above the panel top, cost button
  under it (never tapped by the bot). Maxed rows are hidden. Read by the
  `arch_read` workflow (docs/ARCHAEOLOGY.md).
- **Cards** (menu -> Cards tile (167,550)): "Card Odds" (685,131) and an "i"
  at the top, a detail panel (y 180-400) for the last tapped card, then
  sections (Veins, Stars, Archaeology last) with the cards 83 px apart, the
  list y ~490-1360. Archaeology: dirt, common, rare, epic tier 1 at x 80 /
  163 / 247 / 330, 77 px below the section title; frame silver = owned,
  gold = gilded, rainbow = polychrome.
- **Store** (menu -> Store): Freebie Pack row with "Banked: N/M" and a green
  Claim button.
- **Cloud** (menu -> Cloud): see "Recovering a lost save" above.
- **On game launch**: an analytics "Agreement" dialog ("I agree, lets play!"
  at (450,1130)) may appear, then an Offline Gains dialog (Confirm, then
  Close at (450,1488)). Neither is handled by the bot.

## Monitoring checklist

A Paseo agent watches the bot: **"Obelisk bot watcher (saturn, every 3 h)"**
(Claude Sonnet 5.5, labels `cq.role=monitor`, `cq.task=obelisk-bot`, in the Paseo
workspace of this worktree). A heartbeat on itself (`0 * * * *`, hourly since 2026-12-03 at the owner's request,
Australia/Sydney) runs this checklist; it may fix workflows, templates and
code (commit, push to `fork/runtime`, fast-forward the live
checkout, `obelisk-bot restart`), resumes an owner pause only after 3 hours,
and never stops the emulator, touches cloud saves or spends gems. Its
reports stay in that session. (Codex cannot run it on saturn: its ChatGPT
account supports none of the codex models, checked 2026-12-03.) Stop it by deleting the heartbeat and archiving
the agent.


Load and frame rate over time: `python3 tools/perf_logger.py --report --hours 6
--bucket 30` (log written by the launchd job `local.obelisk-perf-logger`,
`~/Library/LaunchAgents/local.obelisk-perf-logger.plist`; stop it with
`launchctl bootout gui/$(id -u)/local.obelisk-perf-logger`). See
DEVELOPMENT_NOTES.md "Load and frame-rate log".

`grep -v SCREENSHOT ~/repos/Idle-Obelisk-Miner-Bot/bot.log | tail -100`, or
the dashboard log. Healthy signs:

- `[WF:craft_and_buy] completed` every 5 min.
- `buy_rows: N purchase(s) ...` every 5 min (`[WF:contracts_buy]`); after a
  prestige the first runs unlock rows and buy Exp Gain. `stopped: '<row>'
  unaffordable` or `locked` is normal (saving points).
- `[WF:bomb_basic_rotation_all] completed` every 10 min, with Fire All taps
  for Battery, Gem, Cherry, Battery again, D20, then Chain, Infinity, Basic
  and Mega above the excess count (settings BOMB_EXCESS). The Fire All mode guard first
  clicks a slow/rapid mode icon back (`click_template
  'bomb_interface/mode/slow_mode_tpl' hit`), normally nothing.
- `[METRIC] ...` lines (bombs, gems, pickaxe_level, contract.*) and a
  `[RUN]` line ending in "at prestige: ..."; `[CATCH] stars: N tap(s)` and
  "N snowflake tap(s)" in `[EVENT]` lines; `[FLOORS] Exp Bomb auto-fire ON`
  late in a run and `OFF` after each prestige.
- `[FOUNDERS] founders lootbox detected ... -> clicking` now and then;
  `founders: not present (template score=..., colour=0.00)` otherwise.
- `prestige_check: not due - ...` every minute, then `DUE`, `[RUN] new run
  (prestige confirmed by workflow)` and `tap_lit_buttons: N tap(s)`.
- `[EVENT] collected: N hold(s) on M slot(s) ..., K slot(s) occupied on arrival, Ts since the last visit, ...` every 2.5 min; `[EVENT] tapped N rainbow|gold|blue|purple snowflake(s) at [...]` per kind; `[EVENT] falling blob(s) of no known snowflake colour` now and then (frames in `temp/catch_debug/eventflake_*`, tapped rainbows in `eventrainbow_*`).
- Trigger queue (2026-12-03, `watchers-impl`): every `'bomb_basic_rotation_all'
  queued by a feature (urgent; N in the last hour)` (the Founders follow-up since
  2026-12-14; `bomb_spend_cherry` before) is followed by `trigger
  'bomb_basic_rotation_all' (queued by a feature, urgent) ran after Ns wait (N
  attempt(s)) -> ok` or by a logged `... expired after Ns ... -> dropped`;
  never by silence. Busy attempts in between log `postponed — another feature
  busy`; while the game is down the run waits 30 s per attempt.
- `[WATCH] auto_prestige: hit (prestige due); N today`, `[WATCH]
  floor_manager: hit (star floor: moved to floor ...)` or `(auto-fire
  switched ...)`, `[WATCH] target_upgrade: hit (armed / bought / ...)`. The
  dashboard Watchers section shows these three as "watching every 60 s · last
  hit ... · N today" (no countdown); they are no longer in the Workflows list.
- `[FREEBIES] ... tap close-menu` after each claim.
- `[TRANSMUTE_HOLD] pulse: ... N Fire tap(s) ... (N on phase -40 ms, 0
  fallback, ...)` every 5 min while the pulse runs; fallback taps mean the
  timer bar was unreadable. After a game-speed change follow "When the game
  speed changes" above.
- Level readings rising after each prestige.

Warning signs: `NOT found ... [FAIL]` repeating for the same template (a
screen changed or a popup is in the way), `no recent level reading`, the
level not dropping after `mark_prestige`, `[EVENT] event Fight page not
visible` while an event runs, `buy_rows: ... stopped: end of list before`
(a contracts label no longer matches), a bomb template `NOT found ... [FAIL]`
(panel hidden, or the fire mode shows none of the three mode icons; the
`bomb_fire_mode_all` guard normally switches slow/rapid back to Fire All),
and no `[FOUNDERS] ... detected` for a day.
