# Project Context: Idle Obelisk Miner Bot

Updated: 2026-10-24. Based on existing source code, local configurations,
`README.md` and the former project overview. Primarily a static inventory; the screenshot layer
described below was also checked on the emulator. Local settings and workflows
may change independently of versioned code. Game facts measured in game, the
game wiki (<https://shminer.miraheze.org/wiki/Obelisk_Miner_Wiki>) and the
local workflow setup are recorded in [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md).

## Purpose and Operation

The Python bot automates the Android game **Idle Obelisk Miner** through ADB,
primarily on Windows with MEmu or MuMu. It captures screenshots, detects game
elements, and performs clicks and drag scrolling. The Flask dashboard controls
features and workflows and displays status, logs, screenshots and statistics.
According to the README, the project is unpublished and used privately.

Detection primarily uses OpenCV template matching within fixed regions of
interest (ROIs), without an OCR library. Levels are assembled from digit
templates; Rainbow Floors are detected using HSV values and hue distribution.

## Architecture and Module Dependencies

| Component | Responsibilities and Main Connections |
| --- | --- |
| `main.py` | Sets the working directory to the project root and starts `web.app.run_server()`. |
| `tray_runner.py` | Starts the server in the background and provides the Windows tray menu for the WebUI, logs, restart, exit and local configuration reset. |
| `web/app.py` | Flask/Socket.IO server, command queue, bot thread, status broadcasts every second and dashboard endpoints. `run_server` refuses to start a second bot when the dashboard port is already in use (waits up to 5 s for a restarting instance). |
| `bot_app.py` | Connects ADB, initializes runtime values, starts feature threads, processes commands and checks game state. The source sets `MAIN_LOOP_TICK` to 1.5 seconds. |
| `config/settings.py`, `user_overrides.py` | Central defaults and application of `config/user_settings.json` at import time. |
| `config/app_state.py`, `runtime_flags.py` | Shared mutable runtime state, action lock and exception-handling flag propagation. |
| `config/config_workflows.py` | Default workflows, logging configuration and loading of local workflow definitions. |
| `core/adb_helper.py` | ADB discovery, connection, emulator port scanning and reconnection for certain errors; used by screenshot and input helpers. |
| `core/screen_cache.py`, `game_state.py` | Isolated full-device Android captures, atomic per-slot screenshot files in `temp/`, validated cache and serialized game detection. `core/screenshot.py` uses the same capture pipeline as a compatibility helper. |
| `core/vision.py`, `rotation_cache.py` | Grayscale image matching, cached rotated templates, masking and downscaled matching. Templates reside in `images/`. |
| `core/flight_recorder.py`, `replay.py` | Experiment (branch `exp/flight-recorder`): optional in-memory rings of captures, inputs and log lines, incident bundles in `temp/incidents/`, and a frame-source/input-sink seam in `screen_cache`/`tapper` for `tools/replay.py`. See DEVELOPMENT_NOTES.md "Flight recorder & replay". |
| `core/stuck_guard.py` | Experiment (branch `exp/stuck-guard`): click-loop and stuck detection after AzurLaneAutoScript from named taps, frame signatures, workflow steps and a mine-HUD monitor thread; observe (log + incident bundle) or act (abort the workflow, `ui_nav.back_to_mine`). See RELIABILITY.md "Stuck Guard". |
| `core/tapper.py`, `scroll.py` | Central click and scroll primitives with configurable timing, coordinate jitter and drag gestures. `INPUT_METHOD` picks the backend below them: `adb` (default) or `grpc`. |
| `core/poll.py` | Read-only waits on fresh frames (`poll_frames(screen, predicate, timeout_s, step_s, sleep, now)`): a failed capture is skipped, the poll count and the wall clock are bounded by the timeout, so a timeout costs the old fixed sleep. Used by the workflow `settle` field and the menu, floor, auto-fire and purchase waits. See [WORKFLOW_TIMING_AUDIT.md](WORKFLOW_TIMING_AUDIT.md). |
| `features/rock_frame.py`, `pulse_react.py`, `pulse_record.py` | The reactive Transmuter pulse (`TRANSMUTE_HOLD_PULSE_TIMING` react, from floor `TRANSMUTE_REACT_FROM`, gRPC only): a detector on every pushed frame, a pure decision with a thin loop called from `transmute_hold._pulse_react`, and the record `temp/pulse_react.jsonl`. Falls back to `phase` for 60 s. See TRANSMUTE_REACT_PLAN.md. |
| `core/emu_grpc.py` | Opt-in Android Studio emulator gRPC client (optional package `grpcio`): discovery-file endpoint and token, loopback only, frames and touches for `SCREENSHOT_CAPTURE_METHOD=grpc` and `INPUT_METHOD=grpc`; blocked by `OBELISK_NO_DEVICE`. See GRPC_MODE.md. |
| `features/` | Workflow operations for Freebies, Lootbugs, Founders and Notices (`check(frame)` watchers and bounded action steps) beside Smart Craft, level detection and workflow scheduling; gem statistics with JSON persistence. `features/policy/` is the policy layer of the redesign: `strategy.py` builds one frozen `Strategy` record per call from the strategy store (phase 2; presets in `config/strategies.py`) and answers every "which mode?" question; `facts.py`, `autofire.py` and `guards.py` are the phase 3a auto-fire bomb table (shadow only, see "Auto-fire Bomb Table"); `combos.py` is the PR 2 combo-row decision (shadow only, see "Combo Rows (PR 2 shadow)"), `combos_legacy.py` derives those rows from the old settings and preset, and `combo_diffs.py` holds the shared expected-difference predicates; `chain.py`, `drones.py` and `mine_holds.py` are the phase 4c tables that `features/floors.py` actuates (see "Chain, Drone and Mine-hold Tables"); `activities.py` is the phase 4a floor activity claims, applied by `features/actuators/floor.py` in phase 4b (see "Activity Claims and the Floor Actuator"); the phase 5 prestige shadow table `prestige.py` was deleted on 2026-12-30 (docs/SIMPLIFY_PLAN.md S2: the `prestige_check` step, `features/prestige_gate.py` and `features/prestige_hold.py` are the one prestige mechanism), and `buy.py` is the phase 5 buy table that the four `craft_and_buy` `buy_action_*` conditions ask, with today's expression kept as a reverse shadow. |
| `web/config_api.py`, `state_builder.py`, `security.py` | Configuration/statistics API, dashboard state construction and LAN/origin access checks. |
| `config/registry.py` | Declarative settings registry in four tiers (`account`, `stocks`, `stars`, `prestige`, `contracts`, `mine_holds`, `transmute_hold`, `bombs`, `tuning`, `operation`, `star_stream`, `buff_zone`, `resource_panel`): generates defaults, validation, API defaults, `/api/config/schema` and the dashboard form (grouped by tier). `config/settings_migration.py` moves the pre-phase-6 keys and retires the strategy-owned ones. `LIVE_KEYS` names the settings applied without a restart, `QUICK` those on the Home card "Run settings"; `TUNING` and `DEFAULT_TIERS` are the Settings tab's default view (served by `/api/config/layout`): the Account and Strategy sections and that short list are shown, every other setting is under one closed Advanced fold, and a `TUNING` key is drawn in the list instead of in its own section; `retired` rows stay saved and validated but are set on the Strategy card and hidden from the form. |
| `features/arbiter.py`, `beliefs.py`, `bomb_policy.py` | Arbiter experiment: one pure decision for floor owner, auto-fire, Chain, drone pause mode, suits and mine holds, run in shadow beside the legacy code (`temp/decisions.jsonl`); the record also carries the phase 3a bomb table's answer (`table`) next to the actuated bomb and the phase 4c answers (`chain_table`, `drone_table`, `suit_table`, `right_table`, `mine_holds`) next to the legacy path's (`legacy_chain`, `legacy_drone`, `legacy_suit`, `legacy_right`). Setting `ARBITER_AUTOFIRE` (default `off`; branch `exp/arbiter-cutover`) lets the auto-fire slot follow the arbiter's legacy-chain answer, not the table. See DEVELOPMENT_NOTES.md "Arbiter experiment", "Phase 3a: the bomb table in shadow" and "Phase 4c: the Chain and drone tables live". |
| `config/registry.py` | Declarative settings registry (`floors`, `bombs`, `arbiter`, `star_stream` sections): generates defaults, validation, API defaults, `/api/config/schema` and the dashboard form. `LIVE_KEYS` names the settings applied without a restart, `QUICK` those on the Home card "Run settings"; `retired` rows stay saved and validated but are set on the Strategy card and hidden from the form. |
| `features/arbiter.py`, `beliefs.py`, `bomb_policy.py` | Arbiter experiment: one pure decision for floor owner, auto-fire, Chain and drone pause mode, run in shadow beside the legacy code (`temp/decisions.jsonl`); the record also carries the phase 3a bomb table's answer (`table`) and the phase 4a activity claim (`claim`, `claims`) next to the actuated bomb and floor owner. Setting `ARBITER_AUTOFIRE` (default `off`; branch `exp/arbiter-cutover`) lets the auto-fire slot follow the arbiter's legacy-chain answer, not the table. See DEVELOPMENT_NOTES.md "Arbiter experiment", "Phase 3a: the bomb table in shadow" and "Phase 4a: activity claims in shadow". |
| `web/inspector_api.py` | Recognition inspector (experiment): template match report on the cached screenshot or an upload, no adb capture. |
| `web/templates/`, `web/static/` | HTML/CSS and JavaScript dashboard without a frontend build step: a phone-first shell with seven views (see "Dashboard Layout and Live Settings"). The workflow editor comprises six scripts loaded together. Script and stylesheet URLs carry `?v=<newest mtime>` (`web.app._asset_version`) so an updated page never runs cached old scripts. |
| `tools/w2_upgrade_report.py` | World 2 upgrade levels per prestige run time from `temp/upgrade_rows.jsonl` (runs split at level drops in `temp/metrics.csv`), hidden maxed rows rebuilt at their cap, the live run counted up to now. Read-only. |
| `tools/dashboard_preview.py`, `tools/dashboard_shots.mjs` | Dashboard preview with a replayed state (no bot, no ADB; built-in state replays the shipped workflow and watcher lists; commands only edit the snapshot) and phone-emulated screenshots through the Chrome DevTools protocol. |

**Data flow:** Browser -> HTTP/Socket.IO command -> `command_queue` ->
`bot_app.py` -> feature control. Feature -> screenshot/image detection ->
ADB input -> runtime state/logging -> dashboard.

`state.cfg` references `config_workflows` and supplies the logger with settings
including file path and enablement. The logger connects to the WebUI through
lazy imports to avoid circular imports. The `level` watcher writes
`state.current_level`, the floor watchers `state.current_floor`; workflow
conditions read these values.

## Implemented Features

- **Notices:** `features/notices.py` provides a read-only `check(frame)` for the
  `notice_visible` watcher (every 30 s, `needs_mine=False`) and a bounded
  `dismiss(cancelled, log)` step (`dismiss_notices`). Fresh workflow frames come
  from `wf_scr`; each notice is archived under `workflows.take_lock()` before
  its single dismiss tap, then rechecked on a fresh frame after
  `NOTICES_POST_CLICK_DELAY_S`. A failed archive can therefore leave the run
  holding the lock without sending input. The shipped `notices` workflow is
  off by default. If notices remain after the per-run tap cap, the step queues
  one follow-up run keeping the run origin (a watcher follow-up stops when
  Auto is off; a manual run stays manual). The persistent inbox under **More**,
  acknowledgement, preview, archive size limit and cache-first test detection
  remain unchanged. No OCR. Details: [Notices](NOTICES.md).
- **Freebies:** the `freebie_gauge` watcher reads the shop button every 10 s and
  the shipped `freebies` workflow owns the visit. Its triggers are the gauge
  watcher (`FREEBIES_GAUGE_TRIGGER`, default 0.75, 300 s cooldown) and a fixed
  `every_s: 10800` (3 h) timer. The `claim_freebies` step opens the Store,
  reads "Banked N/2", claims confirmed packs (state, statistics,
  `FREEBIES_DIAMONDS_PER_CLAIM`) and closes the menu; failed or unconfirmed
  frames are saved to `temp/freebies_debug/`. Freebie-Gems statistics follow
  the workflow Auto switch (`workflows.sync_freebies_statistics`), so disabling
  Auto pauses uptime and claim recording. `freebies.py` exposes the claim
  action and `shop_fill()`.
- **Lootbug:** the `lootbug_visible` watcher (2 s, also hits on an open Buy
  dialog or banked counter) and the shipped `lootbug` workflow own the flow.
  After an exhausted Buy search the watcher ignores an open Buy dialog for
  60 s, while a visible Lootbug still hits (a banked counter only when the
  dialog is not matched). The watcher scans
  without the action lock; the workflow's `buy_lootbug` step takes a fresh
  workflow frame and uses the Lootbug action helpers for the bounded Buy
  search, fresh-frame verification, optional `LOOTBUG_CLOSE_POPUP`, and
  `Lootbug/lootbug_free.png` for the Free layout. Smart Craft yields while the
  workflow waits for the lock.
  Before Buy, `LOOTBUG_REWARD_*` (section `lootbug_rewards`, live) sets the
  popup's checkbox per gem reward: `ignore` (default), `check` or `uncheck`.
  Each toggle follows a fresh frame; a reward that stays ticked (or whose
  checkbox stays unreadable) against `uncheck` blocks Buy, one that cannot be
  ticked does not. A row whose icon is not recognised is left as it is.
  When the popup was seen and then closes while the rows are still being read
  (a purchase made elsewhere, a floor change, the game's own close), the run
  ends as `no_lootbug`: no Buy tap, no retry and no incident. A Buy search
  that never finds the popup still ends `exhausted` (60 s dialog suppression).
- **Founders:** the `founders_crate` watcher (colour ring and blue straps,
  `needs_mine=False`, no open menu) and the shipped `founders` workflow own the
  flow. `features/founders.py` provides the guarded crate check and
  `claim_founders` step; each successful tap gets a fresh `wf_scr` recheck up to
  `FOUNDERS_MAX_CLAIMS_PER_CYCLE` and queues the urgent bomb rotation as a
  follow-up. Failed taps do not count; the workflow Auto switch controls its
  trigger.
- **Stats export** (2026-12-17): workflow "Stats: export JSON" (step
  `stats_export`, `features/stats_export.py`; off by default) runs the in-game
  "Export Stats To JSON" and reads the JSON from the emulator clipboard over
  gRPC (`core/emu_grpc.py`; needs the emulator's `-grpc` endpoint, not the
  gRPC input or capture mode). Saves `temp/stats_export/latest.json` and a
  timestamped copy. Levels and multipliers only, no balances; contents in
  DEVELOPMENT_NOTES.md "Stats export". `tools/stats_export.py` runs it once
  outside the bot while it is paused. After each export it measures the
  auto-fire period on the mine and sets `GAME_SPEED` from it
  (`STATS_EXPORT_GAME_SPEED`); the export's own game speed can lag.
- **Archaeology read** (2026-12-20, owner: on demand only): workflow
  "Archaeology: read stats" (`arch_read`, step `arch_read`,
  `features/archaeology.py`) opens Archaeology, reads the stats popup, the
  stat split, every upgrade row and the fragment balances, then the four
  Archaeology cards, and saves `temp/archaeology/latest.json` plus a
  timestamped copy for `tools/arch_optimizer.py --from-game`. Text is read by
  `core/mono_text.py` (the game's monospaced pixel font; glyphs in
  `images/workflows/archaeology/glyphs/`, cut by `tools/cut_arch_glyphs.py`).
  The workflow has `triggers: []` (on demand only, no timer even with Auto
  on); only the Run button or a feature trigger starts it. Details in
  ARCHAEOLOGY.md "Reading the Game Automatically".
- **Archaeology crosshairs** (2026-12-26, owner: on demand only): workflow
  "Archaeology: tap the crosshairs" (`arch_crosshairs`, step
  `arch_crosshairs`, `features/arch_crosshairs.py`) parks on the Digsite and
  taps the red crosshairs on the dig grid for 10 minutes (15 max). They are
  free hits (**owner observation, not measured**), so they push a dig deeper.
  It is a **bounded exclusive mode: the bot does not mine while it runs**, and
  it is not a watcher. `triggers: []` and off by default, so only the Run
  button starts it; it ends early on a pause, a cancel or a due prestige.
  Every frame must prove the Digsite **tab** (the "Banked Seconds:" label,
  which only that tab draws; the tab-strip marker the rest of Archaeology uses
  proves the page only), and a frame that does not ends the session: on the
  Upgrades tab three of the six grid columns are the stat and cost buttons.
  One frame authorises taps for at most `TAP_WINDOW_S` (0.25 s), so the last
  tap of a busy frame cannot rest on a much older check. Gold crosshairs are
  not detected yet. Details in DEVELOPMENT_NOTES "Digsite crosshairs".
- **Archaeology crosshairs, instant** (2026-12-28; on demand, or by itself on the Digsite): workflow
  "Archaeology: tap the crosshairs (instant)" (`arch_crosshairs_fast`,
  `features/arch_crosshairs_fast.py`) is the same mode for spending banked
  seconds. It subscribes to the emulator's frames
  (`emu_grpc.ScreenshotStream`, open only while a slice runs) and taps on the
  frame that shows a crosshair. Every tap has its own proven frame. It needs
  `INPUT_METHOD` grpc, and it never presses the play or rabbit button. It
  holds the action lock until it is done (15 min at most): other workflows
  wait, a prestige too. Leaving the Digsite for 1 s ends it for good (the off
  switch), as do a pause and a cancel.
  **On while the Digsite shows** (owner 2026-12-29): with the workflow's Auto
  switch on (off by default; also on the Arch tab), the `digsite_open` watcher
  (every 1 s, `needs_mine=False`: the "Stage:" label, the action lock free,
  gRPC input) queues it urgently when the Digsite was opened by hand. That
  run takes the action lock before its first frame, opens no page, and after
  "the screen left the Digsite", a pause or a Digsite that is gone by the
  time it starts it leaves the screen where it is (`navigate=False` in
  `arch_crosshairs.session`). The 15 minutes still apply, and then it goes
  back to the mine: a screen left on the Digsite cannot hold the bot for
  good. A bot workflow that visits the Digsite holds the lock, so it does not
  start the mode. Not checked in game yet.
- **Star levels** (2026-12-25): workflow "Star Levels" (step `star_levels`,
  `features/star_levels.py`) buys a star's next level once its collected stars
  cover the cost. It calculates from the stats export (level, cap), the
  Currencies panel's stars tab (balance, read every 5 to 30 min depending on
  the income) and `game/star_costs.py`; the Stargazing page is opened only to
  buy. The page's own numbers decide each tap.
- **Shared game data** (2026-12-19, `features/game_data.py`): the one reader
  of the latest stats export and of the Currencies panel balances (one
  timestamp per tab), so one grab serves every user: the targets (cost
  met/short without opening the page; done from `export_key`), the Craft +
  Buy sale (`econ.world2_count`), star chasing (star levels) and the step
  `read_currency_panel` (`max_age_s` reuses a fresh tab). New readers of the
  export or the panel go through it. Since 2026-12-19 it also holds the mine
  HUD gold and gems (read with each level scan), runs the stats export on
  demand (`ensure_export`, step `stats_export` `max_age_s`) and treats every
  read from before the last prestige (`run_tracker.prestiged_at`) as missing.
- **Smart Craft:** independent worker in `features/smart_craft.py` with its
  own switch (`smart_craft_toggle`), status tile (verified bars crafted and
  upgrades bought; last cycle result as tooltip) and countdown. Settings live
  in the `smart_craft` section (`SMART_CRAFT_*`); `SMART_CRAFT_ENABLED` belongs
  to **Startup Defaults**. Page navigation polls fresh frames every 0.25 s
  until the page is recognised (up to 3 x `SMART_CRAFT_UI_DELAY_S`; the Craft
  page needs a 1x/5x button and no Workshop header). Every Smart Craft tap is
  logged to the file (TXT). A cycle that only sold ore returns `sold_only`.
  One cycle holds `state.ingame_action_lock`
  throughout: open main menu -> Upgrades, scroll from the top through the
  list and read every row that has a Buy button and a bar cost (bar icon +
  `have/need`), stopping at the locked "Unlock At Level" section (no further
  scroll once `unlock_at.png` is visible below every Buy button). Per bar
  type the target depends on `SMART_CRAFT_CRAFT_TARGET` (bars whose icon is on
  no Craft page, e.g. not unlocked after a prestige, are skipped for 5 min): `next` (default) =
  the cheapest need that is not met yet (enough for the next purchase that
  still lacks this bar; met needs are ignored, since 2026-11-25, so a cheap row
  waiting for another bar cannot hide a dearer one; the following round
  crafts for the next one; since 2026-11-25 the Upgrade Pickaxe row, the only
  row above y 480 with the list at the top, raises its bar's target to its own
  need, that bar is crafted first, rows are bought top-down so the pickaxe
  goes first, and a floor trip mines only the pickaxe's ore while it lacks
  one; rows whose cost reads "Free!" (no cost icon, e.g. pickaxe levels made
  free by a prestige upgrade) are bought too, in the same top-down order), `all` = the sum of all needs (before 2026-11-24
  the only mode; it usually turns all ore into bars). Rows with two costs (two bars, or
  bar + gold per the game wiki) are read up to the next cost icon (bar
  templates plus `images/smart_craft/coin.png`). Craft page: switch to 5x
  (`SMART_CRAFT_USE_5X`, `qty_5x.png`; green = active, the game keeps the
  mode), locate each bar's row (scrolling if needed), press its Craft button in batches
  (`SMART_CRAFT_MAX_BATCH`, capped by `SMART_CRAFT_MAX_PRESSES_PER_BAR` and by
  the presses the shown ore covers) and
  re-read the row after every batch. When the ore no longer covers one 5x
  press, the rest is crafted in 1x (`qty_1x.png`; the switch counts only if the
  row's ore cost drops) and 5x is selected again afterwards; in `next` mode
  only when those 1x presses can still reach the target, otherwise the ore is
  kept. One batch without
  progress is retried
  once (the game occasionally drops a press). Then (`SMART_CRAFT_BUY_UPGRADES`) tap
  Buy on each affordable bar-cost row (bright button and `have >= need`), up
  to `SMART_CRAFT_MAX_BUYS`. Buying raises the next level's cost, so the
  read -> craft -> buy round repeats while purchases happen, up to
  `SMART_CRAFT_MAX_ROUNDS` (default 3); then the menu is closed. Bars are never sold.
  Purchase check (2026-11-24): before a Buy tap the row's level box ("5/10"
  above the right end of the row, `read_level`, x 690-830, about 86 px above
  the cost icon) is read; after the tap fresh frames are checked every 0.3 s
  (up to 5). A purchase counts when the level went up or the box appeared
  (level 0 rows on the Upgrades page have no box). Without a readable level
  the row check decides (bar/Workshop: the same affordable have/need row is
  gone; gold: Buy no longer lit or more than 1% of the cost-text pixels changed
  clearly). An unconfirmed row is skipped for the rest of that page; the
  other rows are still bought (before, one unconfirmed tap ended the whole
  buy step).
  Gold (`SMART_CRAFT_BUY_GOLD_UPGRADES`, default off): in game an upgrade costs
  either bars or gold. Off, no row with a gold cost is read or bought, so gold
  stays for drone points. On, after the bar rows of each list page, every
  gold-cost row with a lit (affordable) Buy button is bought (`read_gold_rows`:
  coin icon and no bar icon in the row). The gold amount is not parsed; a
  purchase counts when a fresh frame shows the row no longer affordable or its
  cost text changed, otherwise buying stops.
  Yield policy (2026-11-24): Smart Craft pauses at once for the slugs in
  `SMART_CRAFT_YIELD_PRIORITY` (default `obelisk_fight,auto_prestige,lootbug`);
  other waiting workflows (bombs) only once they have waited
  `SMART_CRAFT_YIELD_MIN_WAIT_S` (45 s; first busy attempt in
  `state.workflows_waiting_since`). Urgent triggered runs
  (`state.workflows_waiting_urgent`, see Workflows below) count as priority.
  During a pause every waiting workflow runs.
  Pausing (`SMART_CRAFT_YIELD`, default on): a cycle holds the action lock for
  minutes. Auto workflows that find the lock busy are recorded in
  `state.workflows_waiting` (slug -> time, entries older than 30 s are ignored).
  Before each page it opens and between bars, Smart Craft checks that list; when
  a workflow waits, it closes the menu (only if the X is gone afterwards),
  releases the lock, calls `workflows.retry_waiting_now()` so they run at the
  next tick, waits until none waits (max 300 s), takes the lock back and
  reopens its page. Scan results stay in memory, so the cycle continues
  instead of rescanning. A cancel during the pause ends the cycle without taps.
  Workshop (`SMART_CRAFT_WORKSHOP`, default on): each round also opens
  Permanent -> Workshop (`workshop_header.png`) and reads the buyable rows
  (up to three bar costs, "have/" above "need"; icons grouped per row). Their
  costs join the Upgrades rows (in `all` mode the crafting target per bar is
  the sum of both; in `next` mode the cheapest unmet one). Buying keeps the user-chosen priority: regular Upgrades first, then
  every Workshop row whose costs are all met and whose Buy button is bright,
  verified on a fresh frame. Workshop upgrades are permanent (survive prestige).
  Maxed rows (green "Maxed", no Buy) are scrolled past: list scans end only at
  the locked section, the list end or the page limit, never because one page
  has no Buy button.
  Surplus ore (`SMART_CRAFT_SELL_SURPLUS_ORE`, default off): only when the
  last round bought nothing (so its upgrade scan is current), the Sell page is
  opened (`sell_all_label.png`). Rows are found by their red Sell button
  (dark = locked) and identified by colour template matching of the small ore
  icon (`images/smart_craft/ores/`, best >= 0.8 and 0.15 ahead of the next).
  Ores of bar types some buyable upgrade costs, and ores without a bar
  template, are locked; an unrecognised row aborts before selling. Sell All is
  tapped twice (first tap arms it, verified in game 2026-11-23; a row's own
  Sell button sells only one ore). The rows locked by the bot are unlocked
  again; rows the player locked are never touched. A sale counts if a sold
  row's count box changes. Gold is not spent here.
  Floor trips (`SMART_CRAFT_FLOOR_TRIPS`, default off): when crafting stopped
  for lack of ore, the missing ore per bar is estimated and, unless the current
  floor drops one of those ores, Smart Craft opens Floor Select (HUD button,
  `images/smart_craft/floors/`), reads the World 1 buttons by colour (fixed
  two-column grid, 21 rows; red = unlocked, green = current), moves to the lower
  floor with the best weighted ore share (`FLOOR_ORE_SHARES`: floors 1-20,
  first floor of a pair 80/20, second 50/50 per the wiki), confirms the new
  green floor, and switches the floor Auto toggle (below the HUD button, green =
  on, dark red = off) off. Auto is read before the move, because picking a
  floor can switch it off by itself. If Auto cannot be read, nothing moves; if
  it cannot be switched off, it moves back at once and switches Auto on again
  when it was on. After
  `SMART_CRAFT_FLOOR_TRIP_S` the next cycle crafts and buys first, then returns
  to the origin floor and restores Auto. Switching Smart Craft off also returns.
  The trip is stored in `smart_craft_trip.json` (project root, git-ignored) so
  a restart still returns. Only World 1 without a scrolled panel is supported;
  the first live floor change has not been verified yet (a confirmation dialog
  after the floor tap would abort the trip with "floor change not confirmed"). The in-game **Buy All** button is not used:
  its first tap only arms it (orange), a second tap buys every affordable
  upgrade.
  Recognition (900x1600 portrait, English): `images/smart_craft/bars/*.png`
  are the large bar icons (Craft output icon = Upgrades cost icon). All bars
  share one sprite in different colours, so a shape match finds an icon and
  the mean colour picks the bar; icons farther than 20 from every known
  colour (dimmed/locked icons, bar types without a template) are ignored.
  Adding a PNG adds a bar type. Numbers: the game renders text at roughly
  1/1.8 scale and upscales it, so glyph pixels vary with position. Glyphs are
  segmented as connected components with a relative brightness threshold
  (core strokes only, excluding the grey drop shadow), described by 3x5 ink
  zones and matched against reference variants in
  `images/smart_craft/digits/<char>_<n>.png`. A glyph is accepted only if its
  nearest reference is within 0.7 and clearly closer than any other character
  (`SMART_CRAFT_GLYPH_MAX_RATIO`, default 0.75); unknown glyphs or stray blobs
  (e.g. "1.2k") make the whole number unreadable, and that row is skipped.
  Safeguards: Upgrades rows and Craft bar counts must read identically on two
  consecutive frames (numbers animate after changes); the Craft bar count must
  equal the Upgrades `have` value before crafting; a batch without progress or
  with an implausible change (> 50 bars per press) stops crafting; purchases
  count only if a fresh frame shows the row changed. The game keeps each
  list's scroll position, so reaching the top starts with one fast 1100 px
  drag (momentum) and normal drags only confirm it (2026-11-25); the first
  page of each list is kept per page tile, and a frame matching it at shift 0
  counts as the top without a confirming drag (2026-11-27). After a drag the
  list is read once two frames in a row show it standing still
  (`SMART_CRAFT_SCROLL_SETTLE_S` first). Speed (2026-11-27): a buy pass runs
  only if the scan (plus the bars just crafted) shows a row it could buy
  (`buy_candidates`: every bar cost met, or a lit free/gold row) and reads no
  page below the lowest such row; rounds 2-3 reuse the Workshop scan with
  refreshed bar counts unless a Workshop row was bought. Waits can be scaled
  for experiments (`SMART_CRAFT_TIMING_SCALE`, `SMART_CRAFT_CRAFT_TAP_GAP_S`)
  and measured (`SMART_CRAFT_TIMING_LOG`: per-action times and a summary per
  cycle). The buy step
  logs rows whose bar cost is met but whose Buy is dark. List scrolling measures
  the real content shift (drags overshoot by momentum) from a textured band
  (two rows, 240 px, then one row) and treats repetitive matches as unknown, ending the scan with the rows read
  so far. Verified on the emulator (2026-11-22, level 37-42, World 1 with
  seven bar types; 2026-11-23 offline on saved frames for Topaz, Obsidian,
  Demonite, VR-Tin and VR-Amethyst, e.g. the Demonite cost of Upgrade
  Pickaxe). Bar types without a template are invisible to the scan; other worlds, larger numbers with suffixes and other
  resolutions are not supported yet.
- **Level detection** (`features/detect_level.py`): the `level` watcher scans
  the HUD from each frame-loop Frame every 5 s (digit templates loaded at
  startup, digit assembly for levels 1-999, filtering of horizontally
  overlapping matches). It is the only level reader and feeds
  `state.current_level` and `run_tracker.note_level` once per reading; a
  failed read keeps the last good level, which becomes unknown after 120 s.
  The 60 s XP metrics sample is unchanged. `prestige_level` runs after it on
  the same Frame and never parses digits: it compares the run's best level
  with `prestige_gate.early_check_level` (the level rule's `prestige.at_level`,
  or `prestige.latest_level` when that is higher) and only queues the
  `auto_prestige` check. There is no level worker or
  screenshot cache; display and manual scan still work.
- **Floor tracking** (`features/detect_floor.py`, 2026-12-03): publishes
  `state.current_floor` (plus `_source`, `_stale`, `_ts`) without opening
  anything or taking the action lock. The HUD shows no floor number (the box
  by the floor arrows is the rock counter). Exact sources: the floor-change
  banner ("Floor NN", read by the `floor_banner` watcher with the `floor`
  digit font from each frame-loop Frame; no capture; only while the
  banner is opaque, and a read more than 2 floors deeper than the known
  floor needs a second frame; on the mine at the centre, over menus and the
  Event screen top-left, also for about a second: `BANNER_SITES`), every Floor
  Select read (`floors._read_max_floor`, `_move_to_deepest_sign`,
  `targets.move_to`, `smart_craft._open_floor_panel` call
  `detect_floor.note_panel` / `note`) and the prestige step (floor 1).
  Between banners, the `floor_look` watcher runs every second and every
  `DETECT_FLOOR_INTERVAL_S` (10 s) compares a hue/saturation histogram of
  the play area (`DETECT_FLOOR_ROI`) with per-floor profiles
  (`images/floors/profiles.npz`, floors 1-72, built by
  `tools/build_floor_profiles.py` from a labelled sweep, the collected
  `temp/floor_new/` frames and the learned samples (`--crops`), plus samples
  learned after panel reads and floor taps in `temp/floor_samples/`). Looks work on ore pairs, because the odd
  and even floor of a pair look alike: same pair keeps the floor, the next
  pair down is floor Auto's exact step, any other pair gives an approximate
  floor (stale, shown as "17?"). Conditions `floor_eq/gte/lte` are False
  while the floor is unknown or stale. `temp/floor_state.json` restores the
  last floor (stale) after a restart. Every Floor Select read is also an
  audit (`floor_check` in `temp/metrics.csv`, `tools/audit_floor_tracking.py`),
  and floors without a shipped profile are collected in `temp/floor_new/`
  from their banners. A tap on the contract floor button (`click_template`
  with `contract_floor_btn`) reads the button's floor number and notes it.
  Workflow step `floor_confirm` (`min_stale_s`) opens Floor Select only
  when the floor has been unknown or stale that long; the `star_floor` step
  runs the same read at once when its claim wants a move and only the exact
  floor is missing, then decides again and moves (2026-12-27). A resume forces one
  read at once, and five consecutive failed post-resume reads log one
  `[FLOOR] WARNING` and set `state.floor_recheck_warning` for the floor
  tile's tooltip (cleared by a successful read; an unreadable panel counts
  as a failure). Dashboard tile "Floor";
  settings section `detect_floor`; startup switch `detect_floor_enabled`.
  The older floor helpers (`floors._max_floor`, `floors.current_floor()`,
  `targets._farm_floor`) are unchanged and do not read it yet.
- **Workflows:** per-workflow `triggers` (watcher hits and at most one timer
  with optional random variance), automatic/manual execution, per-workflow
  Auto and activation, status and counters. There is no master switch.
  Steps: `tap_roi`, `tap_xy`, `swipe`, `click_template`, `click_rotating`, `wait`,
  `rainbow_check`, `call_workflow`, `trigger_workflow`, `hold_and_wiggle` and
  `if` (plus the game-specific steps of this fork).
  Supports repeats, long presses, optional image matches and If/ElseIf/Else
  branches based on image visibility, level or the previous step result.
  Experiment branch `exp/workflow-engine` (not deployed): condition kinds in a
  `@condition` registry with `all`/`any`/`not` combinators, `if` nesting up to
  `WORKFLOWS_MAX_IF_DEPTH` (default 3), a `wait_stable` step and per-step
  `max_times` / `on_error`; see DEVELOPMENT_NOTES "Workflow engine".
  Experiment branch `exp/verified-taps` (not deployed): `click_template` and
  `tap_xy` take `expect` (a condition or `"changed"`): a dropped tap is
  re-tapped, then the step fails with an incident bundle; see RELIABILITY
  "Verified Taps".
  `settle` (2026-12-14): a
  read-only post-step wait on `tap_roi`, `tap_xy`, `swipe`, `click_template`
  and `click_rotating`: one condition polled on fresh frames up to
  `settle_timeout_s` (default 1.0, normally the fixed `sleep_after` it
  replaces); it never taps again and never fails the step. `core/poll.py`
  (`poll_frames`) is the shared read-only poll it uses; see
  [WORKFLOW_TIMING_AUDIT.md](WORKFLOW_TIMING_AUDIT.md).
  **Trigger queue** (2026-12-03, [WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md)
  stage 1): `workflows.queue_run(slug, priority, expires_s, source)` (Founders
  after a claim), the `trigger_workflow` step and manual dashboard clicks
  (`manual_trigger`, 2026-12-21) queue a run in `_triggers`; a click entry has
  `manual=True`, `source="dashboard"` and expires after `MANUAL_EXPIRES_S`
  (600 s). A queued run is retried after `WORKFLOWS_BUSY_RETRY_S` while the
  action lock is busy (and after a paused first input) and after 30 s while
  the game is not running; it expires after `expires_s` (default 600 s) of
  unpaused time ("Pause after current" stops the clock) and the expiry is
  logged; the pause clock is recorded at the dashboard pause/resume command
  (`note_pause_change`) as well as at each tick, and each drained entry
  re-checks its expiry before it starts. At most one pending run per target:
  a trigger or click for a queued target (including an entry reserved to run
  next) is dropped as a duplicate, one for the actually running target queues
  one further run. A click that coalesces onto a queued trigger preserves its
  priority and claim and gives it manual semantics and a manual lifetime from
  the first click (repeated clicks do not restart that clock). A queued
  feature or manual run whose `yield_urgent` workflow gave way to an urgent
  trigger stays queued and starts again from step 1 after the urgent one, at
  most twice more and never past its expiry (its origin, priority and claim
  stay). The retry waits for the urgent entries' retry time while they remain
  queued, and stops waiting when those entries have gone. A retry that expires
  finishes as an `ok` run once (run count 1, its first-pass hits recorded
  once) and keeps a newer coalesced request queued. A watcher run or timer
  run still reports `ok` and its next run does the rest. Do not set
  `yield_urgent` on a workflow with a step that must not be repeated.
  A yielded run is subject to pause, cancel, Auto off and expiry like any
  waiting run, and is listed while it waits. The scheduler runs urgent
  triggers, yielded urgent retries, dashboard clicks, then normal triggers,
  at the start of a tick and again between due workflows. `urgent` triggers
  are listed in `state.workflows_waiting` /
  `_since` and `state.workflows_waiting_urgent` while they wait (Smart Craft
  yields at once); queued manual clicks are listed in `state.workflows_waiting`
  / `_since` only, and every listed run is removed on run, expiry, drop or
  reload. The Smart Craft `retry_waiting_now()` also wakes busy
  triggers and clicks. A manual click keeps manual semantics (takes the action
  lock at its start, runs regardless of the Auto switch) and
  is only rejected (toast) for an unknown slug. No payload: the target checks
  the screen itself.
  Load-time validation rejects every
  `trigger_workflow` cycle (through `call_workflow` and `if` branches; disabled
  steps ignored). Log lines: `'<slug>' queued by <source> (<priority>; N in the
  last hour)`, `trigger '<slug>' (...) ran after Ns wait (N attempt(s)) ->
  <result>`, `... expired after Ns ... -> dropped`, `... dropped (<reason>)`,
  and for manual clicks `manual '<slug>' queued` (with "waits for ..." when
  another workflow runs), `manual '<slug>' ran after ...`, `manual '<slug>'
  expired ...`, `manual '<slug>' dropped (...)`. The dashboard shows a
  triggered helper with "on trigger: <source>" or a manual run as "manual
  run", its last wait and outcome (runtime only, reset by a bot restart).
  **Workflow triggers** (2026-12-22, [WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md)
  PR 2): each definition has `triggers`, a list of watcher triggers (`watcher`,
  optional `priority`, `expires_s`, `cooldown_s` default 15) and at most one
  timer (`every_s`, optional `variance_pct`); the old `interval_s`,
  `interval_variance_pct`, `display` and worker-trigger fields are rejected.
  Load and reload check watcher names against `features.watch_list.names()` and
  translate an old saved definition: an active timed workflow's interval
  becomes a timer (none when the shipped definition has only watchers),
  definitions once marked `inactive` or `manual_only` drop the timer, and the
  shipped watcher triggers for that slug are restored (adding watchers also
  takes the shipped `enabled_default`). The `inactive` field was removed on
  2026-12-23: no triggers means on demand only. In a saved definition that
  already has `triggers`, `inactive: true` empties them, and a saved
  `catch_stars` is dropped. A saved collection
  missing `founders`, `lootbug`, `freebies` or `notices` restores those shipped
  worker workflows with one warning, while a saved definition for the slug is
  kept. A saved `temp/workflow_auto.json` choice still wins. Dashboard save also checks
  watcher names, but requires the current shape and does not translate legacy
  fields. Each workflow's Auto switch
  controls its watcher and timer triggers only; turning Auto off cancels the
  running top-level workflow and a queued watcher or timer run is dropped when
  its turn comes (re-checked after `_run_top` is set). A Run click, a feature
  `queue_run` and `trigger_workflow` still start it, and a click or feature
  queue merged into a watcher entry keeps its explicit origin and still runs.
  An empty `triggers` list means no timer. A watcher calls
  `workflows.on_watcher_hit(watcher, hit)`, which checks the Auto switch and
  pause, applies the trigger cooldown (a paused hit sets no cooldown), then
  calls `queue_run(..., source="watcher <name>")`. Auto-off blocks hits; a
  direct `queue_run` still works. Watcher hits and timer runs record hits and
  lateness; `temp/watch_hits.json` holds `[WATCH]` hit records and `_note_hit`
  records across restarts. The saved startup default `workflows_enabled: false` starts
  the bot paused and auto-resume stays off until a resume command (including
  the pause toggle back to running, which clears the hold before its
  unchanged-state return); `/api/state` reports no countdown during the hold
  (saved definitions and the key stay readable; there is no dashboard master
  switch). Normal triggered runs are listed in `workflows_waiting` only after
  an attempt returned busy or yielded to retry, like timer runs. Queue runs and notices
  continuations take their origin from `_current_run_origin` (the running
  trigger entry's `manual`, `watcher` or `feature` origin); timer runs use its
  `"timer"` fallback. The `starting` line and the notices `queue_run` call use
  that one helper, and the value changes no run semantics.
  **Unified Workflows list (PR 6):** `/api/state` adds `trigger_text` (built
  from `watch_list.watchers().says` plus `_fmt_trigger_interval`, joining
  phrases with commas and one final "or") and `frame_age_s` from
  `core.frames.age()`. The Workflows view joins workflows with triggers,
  Stars and Smart Craft rows. The order is snapshotted on page load, when the
  Workflows tab opens, or when row membership changes: on rows first, then off
  rows, saved order within each group. Running/queued only changes the badge
  and border, and state updates do not reorder or replace the list while a
  pointer that went down on the list is held or for 400 ms after the last one
  lifts or is cancelled; page hidden, window blur, tab changes and a 10 s
  event-free watchdog clear stuck pointers, and the newest state renders
  afterwards. Rows without triggers fold under **On
  demand**, while a helper with triggers stays in the main list. The fold uses
  the shared card toggle, starts closed and remembers its state as
  `cardStates['wf-demand']`. Rows show the server `trigger_text`, next timer,
  and the shared hit record's last hit and today's count. Stars taps and Smart
  Craft started cycles record into that same `state.watch_hits` map under
  reserved keys `@stars` and `@smart_craft` (workflow validation rejects a
  slug that starts with `@`), and persist in
  `temp/watch_hits.json` with the workflow hits (same day and count reset
  rules, star saves throttled to 5 s), so today's numbers survive restarts.
  Home gains one line with what runs now, the next scheduled work and
  capture/input fallback or stale-frame warnings; while paused it says the
  bot is paused and runs continue after resume instead of showing a due timer
  as "now". The old hero subtitle is removed and `updateRunState` keeps that
  line current, including offline (`No connection to the bot`) and
  waiting/error states. Watcher diagnostics move to one folded card under More
  (name, description, last hit age, rate, cost, errors). Scheduling and
  locking are unchanged. A hit is a run in which a check step found something
  to do (`prestige_check` due, `star_floor` moved, `exp_autofire` switched,
  `target_upgrade` armed / moved / bought) or a top-level `if` matched a
  branch (not inside a called helper), and a Stars tap or Smart Craft cycle
  hit; logged as `[WATCH] <slug>: hit (...)` and kept in
  `temp/watch_hits.json` across restarts.
- **Workflow editor:** creation, duplication, deletion, sorting, drag-and-drop,
  step comments, disabled steps and hierarchical template selection. Save
  preserves every shipped definition unchanged through validation: untouched
  loaded fields keep their loaded value/absence, while new, copied or
  kind-changed objects write their visible defaults (including Plenty/
  Transmuter and event snowflakes true, and a condition's shown `bomb`), and
  every editor bool/select default matches the engine missing-key default. All
  validation condition kinds and `star_floor.mode` choices render, and
  `bomb_count_gt.value` accepts a number or `"excess"` in a text input.
  The shipped `founders`, `lootbug`, `freebies` and `notices` workflows are
  restored by `load_workflow_definitions` when a saved collection lacks them,
  so the editor shows a `restored if deleted` hint instead of a delete button
  for those four and `delWorkflow` refuses them. Other workflows keep Delete.
  `dashboard-workflow-editor.js` is an intentionally retained placeholder;
  `web/templates/index.html` lists the scripts actually loaded.
- **Gem statistics:** Freebie yields, hourly buckets, session/all-time counters,
  24-hour/7-day summaries, manual additions and reset. Uptime and claim recording
  pause with the Freebie switch; the dashboard greys values and shows
  **Freebies inactive**. Wall-clock windows continue while paused. The statistics
  period starts on first activation, independently of the first claim. All-time
  uptime is a permanent sum even after hourly pruning. The amount per Freebie
  comes from configuration, not a measurement of the actual game balance.
  Lifecycle, legacy migration and verification: [Statistics](STATISTICS.md).
- **Agent jobs:** a short, read-only visit to a game page that an agent
  submits (`POST /api/agent_jobs`, `tools/agent_job.py`), run by the shipped
  `agent_jobs` workflow one job per run: the same trigger queue, action lock
  and pause rule as any other workflow, so the bot is not paused for it.
  `config/screens.py` holds the page table (how to open each page, the marker
  that proves it is open, its named taps, scroll strip, scrollbar track and
  list tops, and no-tap boxes).
  Steps: `goto`, `tap_named`, `tap_seen` (tap a rectangle an earlier capture
  shows, if it is still there and is the only one of its kind), `tap` (a point
  found from a landmark, or a fixed one, checked in place), `capture`, `read_text`,
  `scroll_capture` (records `from_top`, each frame pair's `moved_px` and
  `overlap_px`, and `complete`), `scroll_top` (drags a list to its top, confirmed with the
  scrollbar thumb), `scroll_until` (drags toward `top`/`bottom` until a
  picture condition matches or its end is seen; `found` true/false/null with
  `from_end`/`covered`, so an `end_of_list` miss is false/`done` only when
  both are true, otherwise `inconclusive`; condition and tap anchors use the
  condition capture, not the saved `scroll_until` name),
  `call_workflow` (readers only), `wait`, `wait_stable`.
  Jobs look and never spend: buy columns are no-tap boxes, page bodies are
  locked unless mapped,
  Cloud, the obelisk and the event are out of reach, and the gem count is
  recorded before and after. A page without a marker of its own is reported
  `page_confirmed: false` and is never tapped. Captures and `result.json` go
  to `temp/agent_jobs/<id>/`. Design and rules: [AGENT_JOBS.md](AGENT_JOBS.md).
- **Operation:** ADB reconnection, screenshot viewer, log streaming/filtering,
  rotating file log, and restart through the dashboard or tray.

Default workflows include Bomb Rotation, Prestige, Drone Switch,
Upgrades/Contracts and Rainbow Floor Bombs. The inspected local
`user_workflows.json` also contains a Stargazing Collector. Definitions document
the available flow, not its current reliability in the game.

## Dashboard Layout and Live Settings

Redesigned 2026-12-10 (owner: usable from a phone, pause is the most common
action, "Why?" is seldom read, targets/modes/priorities without a restart).

- **Shell** (`index.html`, `dashboard.css`, `dashboard-core.js`): sticky top
  bar with the run state, level, floor and eight view tabs; one view at a time
  below 1100 px (`body[data-view]`, kept in `localStorage` and the URL hash);
  from 1100 px Home, Workflows and Log are a three-column grid and their tabs
  collapse into Home. Card collapse states use `obeliskbot_card_states_v2`.
  Views: **Home** (status tiles and runtime line, Strategy, Run settings,
  Game screen), **Targets** (the build target list, [BUILD_TARGETS.md](BUILD_TARGETS.md)),
  **Arch** (the stat build buttons, the last Archaeology read, the crosshair
  workflows and the optimizer, [ARCH_PLAN.md](ARCH_PLAN.md)),
  **Workflows** (one unified list and Reload), **Log**,
  **Resources** (balances with the game's names and icons),
  **Settings** (settings form with search, workflow editor), **More**
  (Notices, Statistics, Morning report, Why?, Watchers diagnostics, Incident
  viewer, Recognition inspector, Restart bot, Save incident). Touch screens
  have no hover: tapping an element marked
  `data-tip` shows its `title` texts as a toast.
- **Pause** (`dashboard-status.js` `runState`, `pauseView`, `updateRunState`,
  `pauseTap`): one button docked at the bottom on phones (`#btn-pause`) and one
  in the top bar on wide screens (`#btn-pause-top`). States: running (Pause),
  pausing (an action still holds the lock), paused (Resume), offline. The
  offline state covers two cases: reconnecting has failed (see RELIABILITY.md
  "Global Pause"), and a live connection whose bot has not started yet, shown
  as *Starting...* with the bot's error or "Waiting for the bot". It sends
  `automation_pause` / `automation_resume`, never the toggle, and ignores taps
  until the pushed state confirms the change (6 s limit, then a toast).
- **Amounts** (`dashboard-format.js`, `fmtGame`): the Resources and Targets views
  write amounts in the game's engineering notation (plain integer below 1e5,
  otherwise three digits and an exponent that is a multiple of 3: `13.6e12`).
  `features/targets.py` `_fmt_amount` writes status and log text the same way.
- **Resources** (`dashboard-resources.js`, `web/resources.py`,
  `GET /api/resources`): gold, gems, level and XP, bomb charges, chests, points
  and veins, ores and bars per world, stars (with their level from the stats
  export). It is passive: it shows what other readers last stored, with the age
  per card, also after a purchase, a failed scan or a prestige, when
  `features/game_data.py` already treats the value as unknown. A tab not read
  since the bot started says so. The tab fetches every 5 s only while it is
  open. **Read all now** queues the `currency_panel` workflow, which opens the
  Currencies panel in the game. A row the reader cannot name is shown last as
  "Not named yet". The icons in `web/static/images/game/` are cut from the test
  fixtures by `tools/cut_resource_icons.py`; after adding a row to
  `currency_panel.TAB_ROWS`, run it and `tools/cut_currency_names.py`
  (`tests/test_resources.py` checks that every row has its icon). The same tool cuts
  the bomb icons and the drone suit icons (`suit_<id>.png`, `SUIT_FRAMES`) of the
  Bombs & drones card; `/api/combos` names a suit icon only when its file exists,
  and Angler, Prism and Minotaur have none yet (never seen worn).
- **Workflows list** (`dashboard-status.js`): workflows with triggers, Stars
  and Smart Craft use one fixed on-then-off order computed at page load, when
  the Workflows tab opens, or when row membership changes; running and queued
  only change the badge and border. State updates wait while a pointer that
  went down on the list is held and for 400 ms after the last one lifts or
  cancels; hidden, blur, tab changes and a 10 s event-free watchdog clear
  stuck pointers. Switches (class `switch`; `_switchHtml` sets on/off and
  `aria-checked`) ignore taps for 1.5 s after a command is sent, not after a
  cancelled confirmation.
- **Targets** (`dashboard-targets.js`, `/api/targets`): its own view; the build
  targets in priority order with level, mode and options
  ([BUILD_TARGETS.md](BUILD_TARGETS.md)). Rows are not drawn again while a
  finger is down, a field is edited or a save runs.
- **Run settings** (`dashboard-run.js`, `GET /api/config/live`): the registry
  `QUICK` settings with the value in use. Selects and switches apply on
  change, steppers 0.7 s after the last tap, through
  `POST /api/config/settings/patch`; a failed save restores the control. The
  card refreshes every 30 s unless a number is being edited.
- **Strategy** (`dashboard-strategy.js`, `GET /api/strategy`, phase 2 of the
  redesign): the preset selector and the active preset's fields generated
  from `config/strategies.FIELDS`. Each field changed from the preset shows a
  `not preset` mark, its preset value and a reset; the header shows the
  effective prestige rule, the floor mode and how many fields differ, with
  Reset all for the active preset. A save posts
  `POST /api/strategy/field` (`active` / `reset` for the others) and the
  response re-renders the card; no restart. Switching to a preset that
  prestiges while the current one does not asks "This strategy prestiges at
  level N. Switch?", and the API refuses the same request without
  `confirm: true` (`409 needs_confirm`). The Buying group separates the two
  Buy All meanings: the stored field reads "Buy All passes (0 = no limit)"
  and a read-only row "Buy All every pass (pets/happybot)" shows the flag the
  pets and Happy-Bot floor modes derive. The strategy store is the source:
  see "Strategy store and migration" below.
- **Settings form** (`dashboard-settings.js`): sections with live fields first,
  registry sections in registry order, a `live` badge per field, hints as a
  second line (tap to expand), search. Save posts only the fields changed
  since the form was loaded to the patch route and reports what was applied
  and what needs a restart; `GET /api/config/pending` feeds the "saved but not
  applied yet" note with its Restart button. Opening the view reloads an
  untouched form.
- **Live settings**: every `floors`, `bombs` and `arbiter` key is read with
  `getattr(s, KEY)` at use, so setting the module attribute is enough. The
  Stars setting `STAR_CATCH_LEAD_MS` is live too. Other hand-written sections
  are not live: several are copied into
  `app_state` or read once when a worker starts.

Tests: `tests/test_dashboard_shell.cjs` (template, views, Run settings),
`tests/test_resources.py` and `tests/test_dashboard_resources.cjs` (Resources
tab), `tests/test_dashboard_status.cjs` (run state, pause, unified list order hold,
Home line, shared hit fields, escaping, watcher diagnostics),
`tests/test_dashboard_state.py` (trigger text, frame age, shared feature
hits, state fields), `tests/test_dashboard_editors.cjs` (patch save, live
badges, forced defaults and engine-default parity),
`tests/test_dashboard_connection.cjs` (On demand fold, per-command switch
debounce, destructive-run confirms), `tests/test_watch_display.py` (shared
hit persistence and throttle), `tests/test_settings_patch_api.py` (patch,
live, pending routes; live keys are never read at import time).

## Dashboard Scan Countdowns

The floor, Smart Craft and Emulator status tiles use a fixed,
single-line footer: a slim progress track and compact `m:ss` / `h:mm:ss`
countdown. The Level tile is a passive watcher (every 5 s) with no countdown;
it shows the last detection age and errors in a plain line. Disabled scans hide the entire progress/countdown footer; due scans show `Ready`.
Level setup issues use `Setup`. Last-detection/scan ages and errors remain in
the footer tooltip and accessible label instead of extending the tile height.
All visible countdown text stays dim grey, including Ready; status colors apply
to the bar. Countdown initialization replaces the entire footer even when a
cached older template still nests the timer beside legacy last-scan text.
Tiles use content-driven height without an imposed minimum height; the compact
footer keeps only four pixels of spacing above the progress track and timer.

Existing one-second Socket.IO state updates drive the display. Footer nodes
are created once, and subsequent updates change only text, attributes and a
CSS transform. Unchanged status value markup is retained. There is no added
polling loop or full status-panel replacement. Progress fills from the first
observed remaining time for a deadline to its expiry; a changed deadline or
feature reactivation resets it. Reloading the page starts a new observation.
The remaining time always comes from the owner's published schedule, including
variance and busy retries. Freebies, Lootbug, Founders and Notices no longer have
Home tiles or countdowns; their workflows show Auto state and watcher schedule.
Reduced-motion preferences disable the short transform transition.

Regression tests: `tests/test_dashboard_status.cjs` and
`tests/test_dashboard_notices.cjs` cover node preservation, schedule resets,
disabled states, compact times and tooltip details without game access.

## Technologies, Startup and Configuration

- Python 3.10+ according to the type annotation syntax used.
  The README retains 3.10-3.13 as the existing setup recommendation. Windows CI
  runs Python 3.13 (the live bot's version); 3.10 and 3.14 run only on request:
  `gh workflow run tests.yml --ref BRANCH -f all_pythons=true`. Configured coverage alone does not confirm
  successful CI runs or real-game compatibility. The initial inventory did not
  verify installed interpreter/package versions; subsequent automated checks
  used the available local Python 3.10.
- `requirements.txt`: `opencv-python`, `flask>=3.0`, `flask-socketio>=5.3`,
  `pystray`, `pillow`, `pywin32`. NumPy is used directly but is not listed
  separately; OpenCV supplies it as a dependency.
- ADB runs through `subprocess`. The WebUI uses native JavaScript and a Socket.IO
  4.7.5 client loaded from cdnjs over HTTPS with SHA-384 Subresource Integrity
  and anonymous CORS. When updating the client, update the integrity hash to
  match the exact CDN file. Dashboard loading still requires CDN access.
- Development: `python main.py [port]`; default port 6001. Tray operation:
  `pythonw tray_runner.py`, also through `StartWebUI.bat` or `.vbs`.
  The server binds to `0.0.0.0` by default and is reachable on the LAN.
- Settings: defaults in `config/settings.py`, then local overrides from
  `config/user_settings.json`. Overrides mutate the settings module's globals
  at import time. Later assignments would not update values already copied
  through `from ... import ...`.
- Workflows: after validation, `config/user_workflows.json` replaces the Python
  defaults completely, without a deep merge, except that a saved collection
  missing `founders`, `lootbug`, `freebies` or `notices` gets those shipped
  definitions restored at load (a saved definition for the slug is kept) with
  one warning. A missing file selects built-in defaults.
- **Reload only reloads workflows. General settings require a process restart.**
  The API initially saves only the JSON files.
- Persistent statistics: `gem_statistics.json`; screenshots: `temp/`; file log:
  `bot.log`. `.gitignore` excludes all JSON files, logs and temporary
  screenshots, among other files. A Git checkout therefore does not necessarily
  reproduce the local configuration.
- Flask signing key: the first Web-App import creates a random 256-bit key in
  `config/web_secret.json`, which is reused afterwards. The existing `*.json`
  ignore rule excludes it; do not publish it or copy it between independent
  installations. Missing write permissions or a damaged file cause startup to
  fail without a fixed fallback key. To rotate it intentionally, delete the
  file while the server is stopped; existing signed sessions become invalid.
  This does not add authentication or change the LAN/origin policy.
  Tests: `tests/test_secret_key.py`, without bot startup or ADB.
  Creation atomically publishes a fully written, flushed temporary file without
  replacing an existing key (Windows rename, POSIX hard link). Concurrent
  threads/processes reuse the winning key. Reads retry Windows access/sharing/
  lock errors (5, 32, 33) up to six times, with exponential delays totaling
  0.63 seconds, because concurrent renames can briefly block readers. Persistent
  failures still abort startup; invalid content is never retried or replaced.

## Existing Architecture Decisions and Conventions

These points are supported by code or documentation; further historical
rationale is not documented:

- Communicate with the user in German. Use English throughout the project
  directory and all project content, including file and directory names, code,
  comments, logs, UI text, tests, documentation and working instructions
  (`AGENTS.md`). German requests do not change this policy unless the user
  explicitly requests an exception. Check added or edited content before
  completing a change.
- Central settings and reusable ADB/image/input helpers are preferred over
  scattered feature configuration.
- ROIs use `(x1, y1, x2, y2)` in screen pixels. Templates, game language and
  coordinates belong together; the README requires the game to use English.
- Clicks normally use a zero-distance swipe to control hold duration.
  `hold_ms=0` uses a normal tap. Scrolling uses drag gestures with speed presets.
  Default tap holds now use bounded triangular duration variation (enabled by
  default: 40 ms +/-30%, concentrating values near 40 ms; since 2026-12-14,
  100 ms before; a press is raised to the backend minimum, adb 100 ms, gRPC 20 ms). The WebUI's
  **Humanized Taps** section (`tapping`) exposes the switch, base duration,
  variation and global position jitter. Explicit workflow `hold_ms` values
  remain exact, including zero; a zero global base disables duration variation.
  Feature/step-specific position jitter still takes precedence. Settings require
  a process restart; old configuration files need no migration. No extra waits
  or gesture-path changes are introduced. Detection avoidance is not verified.
  `tests/test_tapper.py` covers duration/position bounds, exact explicit holds,
  disabled variation, plain taps, ADB failures and API/configuration round trips
  without game access. The dashboard editor tests cover rendering and saving
  the new controls. Real-game registration of the varied holds is unverified.
- Game actions normally coordinate through
  `state.ingame_action_lock`; pure detection does not need this lock. Workflows
  postpone if it is busy. A scheduled workflow runs
  its checks without the lock and takes it at its first input (owner
  2026-12-13; `core.tapper.set_lock_hook` -> `workflows._lock_at_input`): a
  run that sends no input never holds it, except `dismiss_notices`, which
  takes the lock before archiving its first notice, so an archive failure can
  leave that run holding the lock without sending input; a busy lock at that
  first input
  postpones the run, and an input from elsewhere during its checks makes the
  run start over under the lock. Dashboard runs and reserved locks
  (`action_hold`) take it at the start; nested calls share the outer run's
  lock. `state.workflow_lock_holder` names the workflow holding it. The
  `lootbug_visible`, `freebie_gauge`, `founders_crate` and `notice_visible`
  watchers scan without the lock; when a hit queues a workflow that needs the
  lock, the engine lists it in `state.workflows_waiting` while it waits, so
  Smart Craft yields. The step takes a fresh workflow frame under the lock.
- Global pause ("Pause after current", commands `automation_pause` and
  `automation_resume` from the dashboard, `automation_pause_toggle` for scripts;
  runtime flag `state.automation_paused`, not persisted): every feature checks
  the flag right before it takes `state.ingame_action_lock` for new work and
  takes its postpone path instead (Workflows: the scheduler starts nothing and
  keeps queued manual runs on the trigger queue; Smart Craft returns `paused`).
  Work already holding the lock finishes: nested `call_workflow`,
  Smart Craft's re-lock after a yield (it stops yielding while paused) and the
  floor-trip return when Smart Craft is switched off are not gated. The
  dashboard derives *Pausing…* from `action_lock.locked`. A new feature that
  takes the action lock must check the flag too.
- Workflow `if` conditions accept `use_prev_screenshot` (reuse the workflow's
  last frame if it is at most `WORKFLOWS_SCREEN_REUSE_AGE_S` old) like click steps.
- Workflow step `read_number` (`roi`, `key`, `expect`: store | increased |
  changed, `optional`): reads digits with the Smart Craft glyph reader and
  remembers them for the current top-level run; increased/changed compare with
  the stored value. A failed read or comparison fails the step (with
  `optional`: `last_step_failed` is true). Used for the drone point counter.
- Items (`features/items.py`, Settings section `items`, `ITEMS_ENABLED` default
  off; 2026-11-25). Every `ITEMS_CHECK_INTERVAL_S` (60 s) the worker takes the
  action lock only when something is due. Its Level Capped check reads the
  newest frame-loop frame within 120 s and treats no frame as capped (no
  screenshot capture). It opens the item bag (backpack
  button; open = open-button template AND the Use button, because the dimmed
  button behind a menu matches the open template), finds each item by its
  template (best template per 80 px slot, >= 0.9), reads its count (own digit
  references `images/items/digits/` with variants, no '9' yet: such counts read as unknown
  and the item is skipped) and whether its green buff timer runs. Items in
  `ITEMS_KEEP_RUNNING` are used when not running and held above
  `ITEMS_RESERVE`; Strawberries the same while the HUD is not Level Capped;
  Blue Cow at once. A use = tap slot, check the selected icon and a lit Use,
  tap Use, confirm by a lower count, a running timer or the slot vanishing.
  Every `ITEMS_CHESTS_INTERVAL_S` (30 min): bag counts, Chests -> Open All
  (quantity All) -> Confirm, Relics -> Open All (match only in x 600-830,
  Reroll is never tapped) -> close the loot list, bag counts again; the
  difference is the chest yield. `item_record.json` (repo root, git-ignored)
  keeps bag snapshots, chest yields and use counts.
- Emulator restart (`features/emulator_restart.py`, `EMULATOR_RESTART_ENABLED`,
  default off): every `EMULATOR_RESTART_CHECK_S` the worker finds the
  HD-Player.exe listening on the bot's ADB port (`netstat -ano`, image name
  checked with `tasklist`) and reads its uptime and private memory (ctypes).
  At `EMULATOR_RESTART_INTERVAL_H` hours or `EMULATOR_RESTART_MEMORY_GB` it
  waits for the action lock (listed in `state.workflows_waiting`), holds it
  and kills that PID, starts `EMULATOR_HD_PLAYER_PATH --instance
  EMULATOR_INSTANCE --cmd launchApp --package EMULATOR_GAME_PACKAGE`, waits
  for `sys.boot_completed`, launches the game with `monkey` if needed and
  requires the game on a fresh screenshot within `EMULATOR_BOOT_TIMEOUT_S`.
  `state.emulator_restarting` makes `is_game_running()` return False without
  a capture. One retry; a second failure switches the feature off until the
  next start. Pause after current postpones it. Windows only.
- Skill Bits and Skill Tree (items worker, same lock): with
  `ITEMS_COMBINE_SKILL_BITS` (default on) the bag pass uses Skill Bit (combine
  10 into a Skill Point) while 10 or more are held, checked at most every
  10 min. With `ITEMS_SKILL_TREE` (default off) `features/skill_tree.py`
  visits the tree after a combine and every `ITEMS_SKILL_TREE_INTERVAL_S`
  (1800 s): main menu -> Skill-Tree (`skill_tree/header.png`), Skill Points
  read with Smart Craft's `read_text` (0 -> close), fast drags in the left
  margin to the top, then page by page (600 px drags) down. Nodes are
  components of non-background pixels (connecting lines removed by an
  opening) classified by their frame ring: gold share >= 0.25 owned, stone
  brightness >= 65 buyable; dark and locked nodes are ignored. Buyable nodes
  in y 215-1200 are tapped top-down, left to right; a lit cost button (mean
  red > 115) is pressed and the purchase counts only when the node turns gold
  or the points drop, else the visit stops (frame in
  `temp/skill_tree_debug/`). It stops at 0 points, at a page without owned or
  buyable nodes, at the tree end (unchanged frame) or after 12 pages.
  `ITEMS_SKILL_TREE_DRY_RUN` (default on) selects nodes and logs affordable
  ones without pressing the cost button. Item count digits may have variants
  (`images/items/digits/4_2.png` etc.).
- Workflow steps `use_items` (`items` comma-separated, `reserve`,
  `cooldown_key`) and `item_cooldown` (`key`, `seconds`): use items inside a
  workflow (its lock); skipped while `ITEMS_ENABLED` is off or the key is
  blocked; never fail the workflow (no use -> `last_step_failed`).
- Frame loop and stars (`features/watch_loop.py`, `core/frames.py`,
  `features/stars.py`, `features/watch_list.py`, `features/watchers.py`): one
  daemon thread captures the mine every
  `watch_loop.PERIOD_S` = 0.43 s into slot `star_stream_scr`, wraps the image
  and its gray copy, off-mine flag, capture start and arrival time in an
  immutable `core.frames.Frame`, publishes it to the latest-frame store and
  calls `watch_list.run(frame)`. The watch list is one ordered table; every due
  watcher gets `check(frame)` with `every_s` = 0 (every frame) or 1-30 s and
  `needs_mine`. A hit calls `workflows.on_watcher_hit`; errors are logged and
  counted without stopping the other watchers (the error line logs at most
  once a minute per watcher, with the latest error and skipped count). A
  failed frame or a pass while
  the game is not running calls watcher `on_gap` hooks instead; `stars.on_gap()`
  resets the stream. The store keeps the latest frame, the
  newest three published frames (`frames.recent(3)`, for the `rainbow` watcher) and the
  newest off-mine timestamp so `transmute_hold` can share the same frames
  (`frames.wait_after`, `frames.off_mine_since`). Off the mine (menus, the
  Event screen, popups) the loop still captures at the same period and hands
  every frame to the watch list; the `stars` check skips star taps, colour
  masks and tap audits while keeping status and track resets. It runs
  always, also with Stars switched off, while paused and while the game is not
  running; only an emulator restart suppresses captures; it and a
  failed capture are retried every 2 s (`watch_loop.RETRY_S`). `stars.py` keeps the
  rolling three-frame star/rainbow tracker, taps steadily moving gold blobs
  through `core.tapper.passive_tap` (never the action lock). The 25-row watch
  list runs `game_running`, `stars`, `floor_banner`, `sign_rotation`,
  `floor_look`, `level`, `prestige_level`, `star_buff_start`, `star_buff_over`
  (the end, parked or not; queues `target_upgrade`), `star_buff_end`,
  `exp_buff`, `buff_bomb_recharge`, `starburst_buff`, `resource_panel`,
  `buff_zone_capture`, `drone_pause`, `super_star_log`, `rainbow`,
  `galactic_rainbow` (hits once when a Galactic Rainbow floor starts; no
  shipped trigger names it), `stats_panel_closed`, `challenge_ready`, `freebie_gauge`, `lootbug_visible`,
  `founders_crate` and `notice_visible`; `game_running`, `stars`,
  `floor_banner`, `lootbug_visible`, `founders_crate` and `notice_visible` do
  not require the mine. A
  star tap is dropped when other input
  went out from `stars.TAP_SETTLE_S` (0.1 s) before the triggering frame's
  capture onwards; the triggering frame must show the mine. The Stars switch
  (startup default `STAR_CATCHER_ENABLED` on) stops only `stars.check`, which
  resets its stream; the other watchers keep running. `catcher.clear_last()`
  clears only the remembered star set when no set is built or the stream
  resets; the `rainbow` watcher judges the last three published frames and
  owns the rainbow time. The
  tile shows the last catch instead of a countdown; the
  watcher tooltip lists each watcher's last hit, hits per hour and last
  error. The rainbow hold and its reserved action lock
  (`features/action_hold.py`) went with Grainbow hunting (PR 1 of
  `docs/COMBO_ROWS_PLAN.md`), and so did `watch_loop.hurry()`: the frame loop
  only captures and hands over.
- Resource panel (`features/resource_panel.py`, registry section "Resource
  panel": `RESOURCE_PANEL_LOG` on/off, `RESOURCE_PANEL_INTERVAL_S`, both live):
  a watcher on the frame loop's frames reads the top-right collected-resources
  panel (gain, stock, icon per row) and appends it to
  `temp/resource_panel.csv`; read only. Analysis `tools/resource_rates.py`;
  panel semantics in AUTOPLAY.md "Resource panel".
- Screen navigation (`features/ui_nav.py`, experiment branch `exp/watchers`):
  `where(img)` names the screen (mine, floor_panel, currency_panel,
  stat_pages, main_menu, menu_page or unknown); `back_to_mine` closes pages,
  re-checks after each tap and never taps on an unknown screen. It is used by
  `targets._close_page` and `features/currency_panel.py`. The two HUD panels
  (Currencies, Stat Pages; top-right buttons) close with their own X at
  (450,1362), not the shared menu X; `config_workflows._close_menu` branches
  on `_menu_page_open()` and falls back to the panel X, so every workflow that
  closes a menu page closes a HUD panel too. `core/stuck_guard.KNOWN_MENUS`
  and `features/overlay_guard.MENU_PAGES` name both pages.
- Currency panel (`features/currency_panel.py`, no worker, no setting):
  `scan(screen, tap, sleep, log, tabs)` opens the "Currencies" panel with the
  cart button from the mine, taps only the tabs named (`tabs` blank = all five
  readable; an unknown name raises ValueError), reads their rows by label
  templates (`images/currency_panel/names/`, cut by
  `tools/cut_currency_names.py`) and numbers (`core.digit_reader`). Each tab is
  read from a settled frame (`grid_regular`, `settled_frame`): the row boxes
  must be evenly drawn and unchanged from the frame before, because a tab
  button settles before its list and a half-drawn list loses rows. A tab whose
  rows do not settle is not read and keeps its earlier rows and age. Then it closes the
  panel with its X and publishes `state.currency_panel` = `{tab: rows}`
  (`chests` and `stars`: slug -> number; `ores_w1` to `ores_w3`: slug ->
  `{"ore", "bars"}`), plus `currency_panel_ts`, `currency_panel_tabs` and
  `currency_panel_last_error`. `/api/state` exposes it under
  `"currency_panel"` (`tabs`, `read`, `last_ts`, `last_age`, `last_error`) and
  `currency_panel.value(tab, name, field)` reads one value. Called from the
  workflow step `read_currency_panel` (`tabs`, `optional`) or from the
  built-in workflow `currency_panel` (disabled by default, every 900 s). It
  taps, so the caller holds the action lock. Layout and measurements in
  AUTOPLAY.md "Game screen map" and DEVELOPMENT_NOTES.md.
- Input gate (`core/tapper.py`): every `adb shell input` command goes through
  `send_input`, which serialises single commands (a tap never lands inside a
  hold or swipe) and records the last active input; `passive_tap` is the only
  input sent without the action lock on purpose.
- Floor Auto guard (`features/floor_auto.py`, `FLOOR_AUTO_GUARD`, default on,
  every `FLOOR_AUTO_CHECK_INTERVAL_S` = 5 s): reads the toggle on the newest
  `core.frames.Frame` within the interval (no lock, no fallback capture); only
  if it is dark red (off) it takes the action
  lock, confirms on a fresh frame, taps it and verifies green. After `wake()`
  it waits for a frame captured after the wake so an old floor cannot trigger
  it. Skipped during a
  Smart Craft floor trip, while paused, when the button is not visible, and
  while the floor actuator's claimant holds the floor
  (`state.floor_claim_hold`, phase 4b).
- Prestige interlock (`features/prestige_gate.py`, phases 1-2 of the
  redesign): `prestige_allowed()` allows the `prestige` workflow only while
  `features/policy/strategy.current().prestige.rule` is `level` or `xp`; an
  unknown rule string is refused like `never`. From phase 2 the rule comes
  from the strategy store (migrated once at start; a missing or corrupt
  store means `deep` with prestige never). While no store exists, the phase
  1 adapter answers from the old settings and reads `auto_prestige` as on
  only when its runtime entry exists and its `enabled` is exactly `True`;
  it fails closed to `never` on any error or on a prestige level setting
  that is present but not an integer, so a missing entry or key still means
  never. `_run_workflow` and
  `_step_call_workflow` refuse
  the `prestige` slug (manual "Run now" included), `_step_click_template`
  refuses before either prestige tap, `queue_run("auto_prestige")` is
  refused and `prestige_level_detect` returns nothing; each refusal logs
  `[PRESTIGE] refused: ...`. Every reader takes the same rule from the
  strategy record (`prestige.rule`); the old `floors.deep_run()` helper that
  also encoded it was deleted with the 2026-12-13 audit cleanup. Tests:
  `tests/test_prestige_safety.py` and `tests/test_strategy_adapter.py`;
  rules in
  [ARCHITECTURE_IMPLEMENTATION_PLAN.md](ARCHITECTURE_IMPLEMENTATION_PLAN.md)
  section 2.
- Workflow step `defer` (`seconds`): the next automatic run of the top-level
  workflow (also when reached inside a called helper) is not before now +
  seconds; the current run continues. Used to back off when a check cannot
  succeed for a while (obelisk damage warning).
- Core-loop steps (2026-12-02; operations and game map in
  [AUTOPLAY.md](AUTOPLAY.md)):
  - `prestige_check` (`min_level`, `ratio`, `min_run_s`, `min_stall_s`,
    `max_stall_s`, `final_ratio`, `final_min_stall_s`): never fails; `last_step_ok` is true when a prestige is due
    according to `features/run_tracker.py` (stall since the last level-up >=
    ratio x run time, or >= max_stall_s). The run tracker is fed by every
    `level` watcher (`detect_level.level_detect` -> `run_tracker.note_level`),
    median-filters three readings, starts a new run on `mark_prestige` or a
    confirmed level drop, and persists to `temp/run_tracker.json`. A reading
    older than 120 s blocks the decision.
    While a fresh level reading is more than 5 levels below the tracked run's
    best (`run_tracker.drop_pending`: a prestige by hand that the tracker
    has not confirmed yet), the step answers not due before any rule and the
    `prestige_level` watcher stays silent.
    A due prestige is then offered to `features/prestige_hold.py` (owner
    2026-12-11): held while the Elixir 3x Experience buff or a star buff
    shows (latest frame loop frame under 10 s old, else one fresh
    screenshot; a failed capture is "unknown", never an older image) or the
    XP bar is past `PRESTIGE_HOLD_XP_FRACTION` of the level (cumulative HUD
    XP, `run_tracker.level_fraction`), at most `PRESTIGE_HOLD_MAX_MIN` per run
    (clock keyed on `run_tracker.run_start_ts`); never at
    `PRESTIGE_MAX_LEVEL`.
    Two limits can make the check due besides the level (2026-12-30, Strategy
    card, group Prestige; `features/prestige_gate.limits_due`):
    `prestige.after_minutes` (the run is this old) and `prestige.at_floor`
    (the deepest floor reached in this run is this floor). Both are 0 (off)
    in every preset. They apply only while the rule is `level` or `xp`, after
    the target hold and before the buff hold, and a missing fact is never
    due: both need a level reading no older than 120 s that can belong to
    the tracker's run (`run_tracker.level_in_run`; a manual prestige the
    tracker has not confirmed yet reads as a level far below the run's
    best), the time limit then needs the run age, the floor limit
    `econ.deepest_floor()`, an exact current floor and a run at least
    `min_run_s` old. The log line names every set
    limit: `prestige_check: DUE - ...; limit after 240 min: run 241.3 min,
    reached`.
  - `mark_prestige`: starts a new run in the tracker (the prestige workflow
    calls it right after Confirm, so the next check does not see the old
    run's stall).
  - `tap_lit_buttons` (`roi`, `max_taps`, `min_red`, `wait_s`, `confirm_roi`):
    taps bright red (affordable) buttons inside the ROI, topmost first, one per
    fresh colour frame; stops when none is lit or after `max_taps`. Without
    `confirm_roi` it also stops when one button stays lit after three taps;
    with it (the prestige workflow passes the PP balance 730,180,898,220) it
    stops after two taps that did not change that region, so a button that
    stays affordable (Summon Artifact) keeps being bought. Never fails; no
    tap -> `last_step_failed`.
  - `event_collect` (`hold_ms`, `max_passes`, `max_seconds`, `threshold`,
    `optional`): on the event Fight page (`workflows/event/event_fight_tab_tpl`
    in ROI 20,1415,175,1475), holds every occupied slot of the 2 x 11 ore grid
    (`features/event_collect.py`), repeating on fresh frames. Fails (or, with
    `optional`, skips) when the Fight page is not visible.
  - `buy_rows` (`templates`, `locked_template`, `roi`, `button_x1`,
    `button_x2`, `threshold`, `min_red`, `max_scrolls`, `max_taps_per_row`,
    `area`, `distance_px`, `duration_ms`, `wait_s`, `strict_order`;
    2026-12-03): walks a scrolling list top to bottom. `templates` is a
    comma-separated list of row-label templates in on-screen order; a plain
    entry is tapped while its button (between the two x bounds, same row) is
    lit, an `@unlock` entry gets one tap only while `locked_template` shows in
    the next row's button column. Row states: lit, locked, unaffordable (dark
    red), maxed (anything else). With `strict_order` a locked or unaffordable
    row ends the step. Reuses a frame until a tap or scroll; stops at the end
    of the list (a drag that changes nothing). Never fails; no purchase ->
    `last_step_failed`. Used by `contracts_buy`. last_step_ok is true when
    every entry was handled (no strict stop), which gates its second pass.
  - `read_metrics` (`kind` gems / bombs / gold / pickaxe / contracts, `label`): reads
    numbers with `core/digit_reader.py` (glyph templates in
    `images/digits/hud`, `cnt` and `xp`) and records them via
    `features/metrics.py` (`[METRIC]` log lines, `temp/metrics.csv`,
    `temp/metrics_latest.json`). Never fails. `contracts` reads the Contracts
    page header with `core/mono_text.py` and records `contracts_completed`
    (the contract in progress minus one). `gold` with label
    `after_sell` also records `gold_from_sell` (the `prestige` workflow
    reads gold before and after Sell All and after the exchange). The level
    watcher (`features/detect_level.py`) records the HUD `gold` with each XP
    reading.
  - `sell_surplus` and `exp_gain` (owner 2026-12-09, `features/econ.py`,
    settings `SELL_SURPLUS` / `EXP_GAIN_TARGET` in the Floors section): on
    the Sell page, Lock All, unlock the World 2 rows of
    `econ.surplus_for_pass()` (row label templates
    `menu/this_prestige/sell/row_<ore>_tpl`, lock box at x 80, 19 px below
    the label), Sell All; on the Upgrades page, find the Experience Gain row
    from the bottom of the list, read its level box (no box = level 0) and
    tap Buy while lit up to the target (`econ.note_exp_gain`). Both never
    fail. With `SELL_MODE` "targets" (owner 2026-12-18, registry section
    `selling`, live) `econ.apply_bar_targets` filters the candidates by
    `SELL_BAR_TARGETS` ("ore=bars,..." over World 2 ores,
    `features/policy/sell_targets.py`; default the Platinize Statue 7-9 World
    2 bars) against `state.currency_panel["ores_w2"][slug]["bars"]` (at most
    `econ.BAR_COUNTS_MAX_AGE_S` 120 s old and no `currency_panel_last_error`; unknown keeps the ore); the
    `craft_and_buy` sell branch reads that tab first under condition
    `sell_targets_on`. Conditions `exp_gain_pending`, `sell_surplus_on`, `sell_targets_on`,
    `contract_follow_on` (kept so a saved workflow loads; never true since its
    setting `CONTRACT_FLOOR_FOLLOW` was retired on 2026-12-30),
    `prestige_transmuter_on`, `contract_plan_deep` /
    `contract_plan_fight` (settings `CONTRACT_PLAN`, the `contracts_buy`
    order; docs/CONTRACTS.md). `exp_autofire` takes
    `bomb` to force a bomb (the prestige's Transmuter); `floors.econ_override`
    holds the Exp Bomb until Exp Gain reached the target and keeps the
    Transmuter on World 1 floors with `PRESTIGE_TRANSMUTER`. The 3x Experience
    buff (`floors.exp_buff`, state `exp_buff_seen_ts` from the `exp_buff`
    watcher on frame loop frames and from the check's own frame) puts the
    Exp Bomb on auto-fire as the last override (`bomb_policy.exp_buff_fire`,
    also in `arbiter.decide` via the `exp_buff` belief; setting
    `EXP_BUFF_AUTOFIRE`). `buy_rows`
    entries ending in `@N` stop at level N. Per-run state (Exp Gain level,
    deepest floor from the exact floor readings, the previous sell pass's
    floor) resets with the prestige.
  - `exp_autofire` (`exp_floor_tiers` with an "excess" tier, `resource_bombs`,
    `resource_min` a count or "excess", with `targets.saving()`; settings
    `BOMB_EXCESS` / `BOMB_EXCESS_RANGE`, also the default of
    `bomb_count_gt`), `star_floor` (`mode` immediate / after_world1 /
    buff_only, `min_sign_floor`); `buy_rows` also takes `hidden_maxed`: `features/floors.py`; the floor Auto guard is blocked
    while `state.star_floor_active` and the HUD shows the zodiac telescope;
    `floors.reset_after_prestige()` (from `mark_prestige`) clears the hold.
    if-conditions `star_floor_active` / `star_floor_inactive` read the hold.
  - `build_targets` (no fields; the only step of the workflow
    `target_upgrade`): one pass over the build targets
    ([BUILD_TARGETS.md](BUILD_TARGETS.md)). `config/build_targets.py` holds the
    owner's list, `game/upgrade_catalog.py` the facts,
    `features/target_queue.py` resolves both into the run order, and
    `features/targets.py` with `features/ore_map.py` does the work. It sets
    `state.target_hold` (prestige_check holds, condition `target_active`,
    star following pauses) and `state.target_floor` (floor Auto guard
    blocked; condition `target_farming` switches Craft + Buy to
    pickaxe-only, `floor_free` gates the contract floor tap);
    `Beliefs.target_pickaxe_only` applies on every floor for an Upgrades-page
    target. Progress is a level per upgrade id in `temp/targets.json`, raised
    by the stats export; run-upgrade levels (`_upgrade_levels`) are cleared by
    `reset_after_prestige`. The pass is skipped without the action lock when
    no target would act (`target_queue.idle`). The dashboard writes the same
    files through `web/targets_api.py`, so changes to the progress go through
    `targets._editing()` (lock) and to the list through `config/build_targets.py`.
    `click_template` takes `verify_selected` (bomb panel: the tapped slot
    must show the gold selection frame, `features/bomb_select.py`; one more
    tap, then the step fails) so a Fire All never fires the previous
    selection; every select step of the bomb rotations sets it.
    `floors.final_stretch()` (World 1 cleared, or parked) switches
    `prestige_check` to `final_ratio` / `final_min_stall_s` when set.
- Freebies closes the Store with `FREEBIES_CLOSE_TEMPLATE` and falls back to
  `workflows/menu/close_menu_tpl.png` when that is not found (the shipped
  `close_menu.png` scores about 0.66 on game v2.2.61).
- Workflows run serially and normally hold the lock for the full flow, including
  subworkflows. `ignore_action_lock` is an existing intentional exception that
  allows interaction with other features. Use `call_workflow` when the caller
  needs the result or the menu it opened, `trigger_workflow` (trigger queue)
  for follow-up work that may run later.
- `yield_urgent` (workflow flag, 2026-12-05): before each step, including
  inside called helpers, the run ends early while an urgent trigger is queued
  (`state.workflows_waiting_urgent`, e.g. the lootbug run) and releases the
  lock. A queued feature or manual run stays in the queue and starts again
  from step 1 after the urgent one, at most twice more and until its expiry;
  only then (or for a timer or watcher run, whose next run does the rest)
  does the top-level run report `ok`. Do not set it on a workflow with a step
  that must not be repeated. Set on
  the bomb rotation workflows (Bomb-Rotation, its fire and gem-chain helpers,
  Cherry spend). Not for workflows that must close a page they opened
  (`event_collect` ends its visit inside its step instead).
- Turning a running workflow's Auto switch OFF cooperatively cancels only that
  top-level workflow; a different workflow, a queued click or a feature trigger
  is not cancelled, and a direct Run click still starts an Auto-off workflow.
  An in-flight ADB call is not interrupted immediately.
  Subworkflow calls have recursion protection and a configurable depth limit
  (default 5); If blocks are limited to one level.
- Logging routes: `FULL` = file and UI, `TXT` = file, `UI` = UI only.

## Known Observations and Statically Identifiable Risks

These observations are not failure reports reproduced in the running bot:

| Code Observation | Implications for Changes |
| --- | --- |
| Features and workflow steps propagate click failures; failed actions do not increment their counters. | A successful ADB command still does not verify a reward. Freebie-Gems are labelled as calculated yields. |
| Settings/workflow APIs and local loaders share schema/value validation; storage uses atomic replacement and an in-process lock. | Migrations remain supported. Invalid API data does not overwrite a valid file; concurrently saved whole documents are not merged. |
| The worker applies workflow reloads between complete executions; metadata uses a shared lock. | Parent/subworkflows retain one definition generation; the dashboard and logs show requests, completion or errors. |
| The dashboard remains reachable on the LAN and checks origin scheme, host and port, including Socket.IO. There is no authentication. | LAN devices remain trusted. Foreign private origins and `null` are blocked; local JSON scripts without Origin remain supported. `OBELISKBOT_ALLOW_PUBLIC` can disable the IP restriction. |
| Statistics retain hourly buckets for seven days and permanent all-time gem/active-uptime sums. | Legacy files preserve gems but cannot reconstruct historical active uptime; the dashboard marks all-time uptime unavailable until an explicit reset. Rolling windows intentionally retain hourly precision. |
| Statistics tracking/card and screenshot visibility startup options are applied by the override loader and bot startup. | General settings still require restart; level startup enablement has one canonical field with legacy migration. |

Other details: many current ROIs target **900 x 1600**; automatic adaptation to
arbitrary resolutions is not implemented. The WebUI explicitly distinguishes live
settings, settings that need a restart, and safe workflow reload. Dependencies are mostly unpinned. Frequent
exception suppression makes troubleshooting harder.

## Strategy Store and Migration

Phase 2 of the redesign (plan section 5). The owner's mode is one record:
`features/policy/strategy.current()` returns a frozen `Strategy` from the
store below on every call (the parsed store is cached by the file's identity,
inode change time, mtime and size, so a dashboard change, an in-place edit and
a replacing write all apply at once). One decision reads one record: the floor
bomb override (`floors.econ_override`, `exp_gate_open(floor, record)`) and
`econ.buy_all_spent()` take a single record, so a preset switch inside a
decision cannot combine two presets.

- **Presets** (`config/strategies.py`, pure data): `deep`, `leveling`,
  `prestige`, `pets` (extends `prestige`), `happybot` (extends `pets`) and
  `platinize` (extends `deep`, never prestiges), with an owner rationale per
  preset (`farm` is a retired preset: a store that names it loads as `deep`).
  `platinize` tracks stars permanently on the lowest Stone floor
  (1-8), follows the Stone veins after the Veinmorpher, and has no contract
  jump and no Exp row. `FIELDS` declares every stored field
  (dotted key, group, kind, limits) and which are editable; the dashboard
  form is generated from it. `challenge` is not built (open).
- **Floor modes**: `config/strategies.FLOOR_MODE_CHOICES` is the one list
  (`setting`, `progression`, `stars`, `contracts`, `leveling`, `veinmorph`,
  `pets`, `happybot`, `delve_stars`, `platinize`); `features/policy/strategy` derives its
  own from it without the `setting` sentinel, and
  `tests/test_strategy_store.FloorModeChoicesTest` compares both with
  `features/floors.FLOOR_PRIORITY_MODES` and the registry's retired
  `FLOOR_PRIORITY` choices. A mode missing from the stored list reads as
  `contracts`, so a new mode must be added here in the same commit (the
  live `delve_stars` mode, 2026-12-12, was added by follow-up 6).
- **Store**: the `strategy` section of `config/user_settings.json`:
  `{"active": "<preset>", "overrides": {"<preset>": {"<dotted.field>":
  value}}}`. Overrides stay with their preset, so tuning one does not touch
  another. Writes merge into the existing document atomically under
  `config.json_store.document_lock()` (also held by the settings patch route).
  Every write goes through one choke point, `strategy._commit()`: it re-reads
  the store under a module lock, applies the change, validates, saves and
  mirrors the derived policy switches, so no path can overwrite a concurrent
  write or skip the checks. Two dashboard saves on different keys both
  persist. `set_field` / `reset_field` / `reset_all` also take the preset the
  owner had selected and reject the edit if the active preset changed in the
  meantime: `strategy.StalePreset` answers 409 `stale: true` and the card
  reloads, so a stale click does not land on another preset.
- **Combo rows (PR 3)**: the same section holds `rows`, `rows_previous`,
  `saved_combos` and `combo_defaults` beside `overrides`; `strategy.rows_stored()` treats a present
  `rows` object (even `{}`) as set up and an absent key as never written. While
  `COMBO_ROWS_ACTUATE` (live Tuning bool, default off) is on, only the floor
  check's own `beliefs.snapshot(..., carry_rows=True)` derives every preset's
  four rows from the old settings through `features/policy/combos_legacy.rows_from_legacy`
  and stores them once (`strategy.store_rows`, defaults omitted, no prestige
  fields touched); every other snapshot defaults to read-only. Carry-over runs
  only from a genuinely read store: a missing store, the conservative fallback
  or an unreadable file yields no `combo_rows` belief and no write. A first
  card edit (`set_row`, `reset_row`, `reset_rows`) before that check carries
  every preset into the same commit and records the carried value in
  `rows_previous` (a derivation failure refuses the edit). The arbiter then
  takes the bomb, hand and suits from `features/policy/combos.py` on
  `Decision.combo` (`actuated: true`); a pulse hand requires the shared
  `combos.pulse_stocked()` rule (known Transmuter stock at/above `stocks.start`,
  or any while a hold runs); failures fall back to the old rules for that
  check and log one line per distinct error. The hold worker and `floors`
  readers (`transmute_hold_mode`, `transmute_hold_on`, `transmute_hold_here`,
  `hold_fact`) read pulse from the fresh decision row, resolving floor steps
  on their own floor; an actuated forced/paused decision has no row, sends
  nothing and reports "no combo row in charge now" (not a malformed row, no
  log). The one suit actuator is
  `drone_suits.settle` and the interim `manage_pair` path is skipped. With the
  switch off all of those return to the old settings at the next decision;
  stored rows stay and win again when it is switched on, while old controls
  edited meanwhile are not merged into stored rows. Legacy derivation is
  cached once and shared by beliefs and the API/card. Saved-combo routes are
  refused with 409 while the switch is off; `save_combo` and `delete_combo`
  require a real saved section, leaving a missing or unreadable file untouched
  (`StoreReadError`). A write on an unreadable store answers 500 with "The
  saved strategy file cannot be read, so nothing was changed." and logs the
  parser detail; a GET failure returns a JSON error the card shows while it
  retries. The arbiter's `Decision.because` drops the retired bomb-table/hand
  lines while a row is actuated and keeps the floor, Chain, drone-pause and
  suit lines plus the combo row reason (a forced no-row decision keeps its
  answer). The Bombs & drones card preserves focus and selection across
  changed redraws, skips unchanged answers, keeps a typed saved-combo name
  until saved or closed and gives every control 44 px touch height. It shows
  `now` on the row in use, keeps unsaved drafts through refreshes and closed
  rows, and offers Undo after a save or a reset (COMBO_ROWS_PLAN.md section 5). With the
  switch on,
  floor modes `veinmorph` and `delve_stars` follow stars regardless of the
  Veinmorpher stock, the old excess pre-emption of `contracts` and the excess
  floor waiter are retired, and `vein_spend` claims stay retired. The Home Run
  settings hide `PLENTY_FIRST`, `BOMB_DESTRUCT_ON`, `BOMB_DESTRUCT_FLOOR` and
  `TRANSMUTE_HOLD`, and the Strategy card hides `drones.protocol`, while the
  switch is on (the API still accepts them). When `rows` is absent,
  `effective_rows()` and the read-only Bombs & drones card show the legacy
  carry-over; `payload_rows()` reports `changed` only once rows are stored.
- **The card's own settings (owner 2026-12-28)**: `strategy.combo_defaults`
  (store version 6) holds the clicks every row without its own `extra` takes
  (`clicks` 4 from `clicks_from` 43) and `vein_swap` (Plenty), the bomb that
  replaces a row's Veinmorpher past the last vein floor; one value for the whole
  card, not per preset, and the repo values (`strategies.COMBO_DEFAULTS`) apply
  while the key is absent or unreadable. `extra` is optional in a row and
  `combos.with_defaults` writes the default in inside `beliefs.combo_rows_belief`,
  so the decision, the journal and the hold worker all see whole rows; the
  replacement bomb reaches the decision as `cfg["vein_swap"]` and is then
  treated as the row's own bomb. `PUT`/`DELETE /api/combos/defaults` save and
  reset it behind the same switch and stale-preset check as a row; the card
  shows it above the rows and again beside the bomb of a row set to the
  Veinmorpher. The version-6 upgrade and the legacy carry-over drop a row's
  clicks when they only repeat the default (`strategy.strip_default_clicks`) and
  leave a real override alone.
- **Migration**: `web.app.run_server` calls `strategy.ensure_store()` before
  the bot thread. With no section it derives the nearest preset from the old
  settings and `temp/workflow_auto.json` (the phase 1 adapter), stores one
  override per differing field, seeds `PETS_PRESTIGE_LEVEL` /
  `HAPPYBOT_PRESTIGE_LEVEL` / the generic target and latest levels onto their
  presets, and logs `[STRATEGY] migration: ...`. Anything unreadable gives
  `deep` with prestige never and a warning; a corrupt file is not replaced. A
  negative legacy level is dropped with a migration warning rather than
  failing the whole candidate (dropped, not clamped to 0: it is not a level
  the owner configured), and the migration writes only while the store is
  still absent (checked under the commit lock): a section written during
  start is kept and logged.
  Since phase 6 the old keys are moved to their tier sections and the
  retired ones leave the registry and the in-memory load
  (`config/settings_migration`, after the store has read them: one timestamped
  backup, then one rewrite). Since 2026-12-30 (S4 of SIMPLIFY_PLAN.md, old
  R12) the rewrite removes the moved and retired keys from the file once the
  strategy store is saved at the current version; a build from before that
  change needs the backup (`user_settings.json.phase6-<time>.bak`) to start
  on the old values. While the store could not be saved the new names are
  added and the old keys stay. `config/settings.py` keeps the old attribute names for one
  release (`STAR_MAX_FLOOR`, `BOMB_EXCESS`, `BOMB_EXCESS_START`,
  `BOMB_EXCESS_RANGE`, `BOMB_EXCESS_OVERRIDES`). A save from the new WebUI
  writes the new names only, so a rollback after a settings change restores
  the backup file.
- **Policy switches**: `auto_prestige`, `contracts_delve`, `target_upgrade`,
  `contracts_buy` and `exp_gain_rush` are views of strategy fields
  (`grainbow_fire` went with Grainbow hunting, PR 1 of
  `docs/COMBO_ROWS_PLAN.md`). Scheduling reads the strategy (fail closed); their Auto button in
  the Workflows card writes the field and logs `[STRATEGY] owner: ...`. Every
  change also mirrors the derived on/off into `temp/workflow_auto.json` and
  the runtime entries (the rollback mirror). The Auto-Prestige switch on a
  prestiging preset with an overridden rule clears the override (back to the
  preset's rule); off sets `never` on a prestiging preset; on a never preset
  it writes the armed marker (see below). The click on the switch *is* the
  arming: the toggle passes `confirm` itself, so that path shows no separate
  prompt (preset switches, resets and field saves that would arm do ask).
- **How a prestige can start**: three ways, and the docs must not claim
  fewer. (1) The owner's dashboard actions, after the confirmation below.
  (2) A hand-edited or scripted `config/user_settings.json` can arm: a raw
  `prestige.rule` other than `never` is dropped on load with a warning
  (`prestige.rule: ... needs the Auto-Prestige switch (dropped)`), but
  `prestige.armed_by_owner: true` in the active preset's overrides is accepted
  (bool only) and resolves to `level`/`xp` exactly like the switch, and
  choosing `"active": "pets"` / `"happybot"` / `"prestige"` normally prestiges
  at that preset's level. (3) The one start-up migration, when
  `temp/workflow_auto.json` said `auto_prestige: true`. So the store is a
  file the owner controls; the confirmation protects the dashboard path (and
  the settings endpoints, which cannot write the strategy section at all), not
  a hostile editor. `validate_section()` still rejects a non-never rule on
  save, `current()` treats a contradictory `prestige.rule: "never"` as the
  final answer, and the prestige gate stays fail-closed on any exception.
  `config/strategies.resolve()` treats the marker as internal-only.
- **A broken store fails closed**: on load, a non-object `overrides` map or a
  non-object entry for the active preset reads as prestige `never`, not as the
  preset's own rule, and an unknown `active` falls back to `deep` with that
  preset's own arming marker dropped (an unknown name is not a permission).
  The normalized section keeps `prestige.rule: never` for the fallback so a
  later save cannot rediscover the preset's default. A present but invalid
  `prestige.at_level`, `prestige.after_minutes` or `prestige.at_floor` does
  the same for that preset: the unreadable threshold means never, not the
  preset's own value (an absent threshold still inherits). A
  `prestige.mode_level` left in a store from before version 7 is dropped on
  the read whatever its value (it merged into `prestige.at_level`). If the file cannot be
  read at all, `ensure_store()` runs on the conservative record
  (`Strategy()`: prestige never, no activities, contracts off, upgrades on),
  logs it, and mirrors the switches in memory only: `temp/workflow_auto.json`
  is not rewritten, so a failed start leaves the saved switches as they were.
  The card then shows that same conservative record with a
  "strategy store unavailable" note (`payload()["store_unavailable"]`), never
  the deep preset's defaults (which would turn Deep Delve back on). The
  fallback belongs to the root it was made in: a start in another root (tests,
  tools, the preview) migrates instead of inheriting it. While the store is
  unavailable the six Auto switches are refused (the fallback is not what a
  save would start from); `toggle_wf` logs the refusal and reports the state
  still shown.
- **A null strategy section costs nothing else**: `normalize_user_settings()`
  takes `strategy` out before the generic section check, so
  `"strategy": null` or a broken value is normalized on its own (warning, deep
  with never) and the other sections, such as an ADB override, still load.
- **Confirming a change that starts a prestige**: any store call that would
  take a preset from `never` to `level` / `xp` returns
  `{"needs_confirm": true, "preset", "rule", "at_level"}` instead of writing
  unless called with `confirm=True` **and** the confirmation names that same
  candidate. That covers the Auto-Prestige switch (which passes `confirm=True`
  itself, because the click on the switch is the owner's explicit arming),
  selecting a prestiging preset from a never preset, and Reset / Reset all on
  a preset whose rule was overridden to `never`. The server answers 409 with
  that payload and a sentence naming the rule and level; the dashboard prompts
  with it, and only after the owner clicked OK repeats the request with
  `confirm: true` and `expect: {preset, rule, at_level}`. Inside the lock the
  server recomputes the candidate: if it no longer matches `expect` (another
  tab or a restart changed the store meanwhile) it answers 409 again and
  writes nothing, and the card reloads instead of retrying blindly. The
  check applies to every confirmed change, not only an arming one: an
  armed-to-armed edit with a stale `expect` asks again too. Over HTTP a
  confirmation needs both `confirm: true` and a valid `expect`; a `confirm:
  true` without it cannot arm. The unbound form (the Auto-Prestige switch
  calling the store directly, and scripts) is unchanged, and the card always
  binds. The card captures the preset it
  showed once and sends it with both posts, so a refresh between them cannot
  move the edit; a `GET /api/strategy` that resolves while the owner is typing
  is dropped, and a mutation response never replaces a control the owner is
  editing (the accepted payload renders when editing ends); a GET that began
  before a completed mutation is discarded by a generation counter;
  `POST /api/strategy/reset` needs `{"all": true}` or a field key, so an empty
  body cannot reset every override; a non-object body on any of the three
  strategy routes and a non-finite number in a field body are 400s. A mirror
  failure after the store write is logged and the committed change is
  returned, not reported as failed.
- **Prestige safety**: the store is validated on load and save; a missing,
  unreadable or unknown value means never; a `level` rule with no level reads
  as `xp`; `current()` never falls back to the legacy settings adapter once
  `ensure_store()` has run (a store that disappears afterwards reads as
  `deep` with prestige never, not as the old keys, so a broken file cannot
  revive a stale prestige config). `features/prestige_gate.prestige_allowed()`
  still allows a prestige only for `level` / `xp`, and the engine interlocks
  are unchanged (safety cases 10-16 cover the migration, the arming marker and
  the fallback).
- **The settings endpoints never write the store**: a patch
  (`/api/config/settings/patch`; the full replace `POST /api/config/settings`
  was removed on 2026-12-30) drops
  any `strategy` section in the request, logs
  `[STRATEGY] settings save: strategy section in the request ignored`, and
  carry the stored section over; if it cannot be read the save aborts and
  writes nothing (no strategyless document, no silent reset to `deep`). The
  Strategy card and `/api/strategy/*` are the only writers, so no settings
  body is a second way to arm prestige. `config/validation.py` accepts the
  arming marker only as a boolean, like the store.
- **Tests**: `tests/test_strategy_store.py` (store actions, preset switches,
  reset, validation, migration parity with the phase 1 record, the armed
  marker, two concurrent saves, a stale preset click, corrupt files, malformed
  overrides, an unknown preset falling back unarmed, the conservative
  fallback record, a fallback start that leaves the switch file alone, the
  confirmation binding and a mirror failure),
  `tests/test_strategy_adapter.py` (the legacy adapter and the parity grid),
  `tests/test_prestige_safety.py` cases 8-16,
  `tests/test_strategy_api.py` (the reset body, a non-finite number, a
  non-object body, the confirmation candidate, the fallback payload),
  `tests/test_floor_priority_api.py`, `tests/test_settings_patch_api.py` (the
  settings endpoints ignoring a posted strategy section, an armed store still
  readable and patchable), `tests/test_dashboard_strategy.cjs` (the card's
  confirm flow: `confirm` is only sent after OK, a cancelled prompt sends
  nothing, the captured preset, a dropped refresh while editing).
  Tests point `strategy.BASE_DIR` at a temporary root: a local
  `config/user_settings.json` must not decide a test's answer.

## Auto-fire Bomb Table (phase 3a, shadow)

Phase 3a of the redesign (plan section 6) builds the one table for the
auto-fire slot and runs it in shadow: `arbiter.decide()` computes it on the
same beliefs as the legacy-chain answer and journals `table` and
`table_because` next to `actuated` in `temp/decisions.jsonl`. Nothing actuates
from it; the cutover is phase 3c. There is no behaviour change and no new
setting.

- **`features/policy/facts.py`**: the named facts the rows read (floor and
  its exactness, applied bomb, counts, the 3x Experience buff, crit floor,
  the claiming activity, the strategy's bomb data) and the
  four stock levels `unknown` / `empty` / `available` / `excess`. The levels
  come from `stocks.excess`, `stocks.start` and `stocks.band` (read through
  the `BOMB_EXCESS*` attributes for one release; `stocks.excess_overrides`
  optionally gives one bomb its own count); `unknown` is never `empty`, and the excess
  hysteresis starts from the bomb firing in the slot (guard 4). The hold
  claims read `deep_hold_floor` and `climb_floor`, which
  `features/beliefs.config_belief()` supplies (0 = off, the current
  `DEEP_HOLD_FLOOR` since the owner turned the floor 65 hold off on
  2026-12-12); a malformed strategy's `bombs`/`exp` reads as empty and a
  non-numeric parked floor skips only that claim, so the table still answers.
  `config_belief` also carries `vein_yield` (`floors.vein_yield()`,
  `delve_stars` only): while it is set, a target has released its farm floor
  for an excess Veinmorpher, so the claims skip `target_farm` and the vein
  spend fires (saturn `305fa2a`). The belief uses the pure
  `vein_yield(peek=True)` / `floors.vein_excess_peek()`: `_last_vein`,
  `excess()` and the current latch are read, but the latch is not moved and
  no `[FLOORS]` line is logged; the live callers keep the mutating path.
- **`features/policy/autofire.py`**: eligibility per bomb (Exp start floor
  and Exp Gain gate, Veinmorpher floor/cap/preference, the resource bombs
  and mine holds, destructive bombs from `BOMB_DESTRUCT_FLOOR`), then one
  ordered table: prestige forced bomb (an input, not an actuation), target
  farming, the 3x buff, the contract floor (Deep Delve next), a star floor's
  park order, the strategy's value order, else `off`. The Grainbow hunting
  rows and the farm pulse went in PR 1 of `docs/COMBO_ROWS_PLAN.md`.
  The adopted `TRANSMUTE_HOLD=long` rule is an input after the rows: a
  resource pick with both stocks charged puts Plenty on auto-fire and holds
  the Transmuter. The trial variants (`pulse`, `alternate`) and
  `TRANSMUTE_HOLD_FORCE` are not owner rules and are not modelled. Floor
  modes never branch here: `floors.active_priority` resolves `delve_stars`
  to Contracts (the `delve` activity) while Deep Delve is live and to Stars
  otherwise, and the table only follows those claims.
- **`features/policy/guards.py`**: guards 1-4 and 6 of design 7.8 (guard 5
  is drones, phase 4). A guessed floor keeps the applied bomb (switching off
  is not safer, owner 2026-12-12), destructive bombs need an exact floor, an
  `unknown` stock is never started, and a paused bot keeps the slot. Founders
  has no tracked stock, so guard 3 never rejects it.
- **Preset data**: `config/strategies.py` gains `bombs.order`, `bombs.park`
  and `bombs.exp` per preset (`bomb_data()`, `bomb_entries()`). They are
  internal preset data, not stored fields: `resolve()` and `field_names()`
  do not expose them and the dashboard has no editor (phase 6 grouped the
  settings; it did not add an order editor). Owner
  decisions a and b are the prestige order/park and Exp rule; decision h is
  the deep order (excess first) with no park; decision g is the buff row.
- **Replay**: `python tools/strategy_replay.py temp/decisions.jsonl` rebuilds
  each `exp_autofire` record's beliefs and strategy, recomputes the table,
  and compares it with `actuated` and the arbiter's `autofire`, grouped by
  table/actuated pair. It skips trial `TRANSMUTE_HOLD` records in a separate
  count (FORCE on, or a mode other than `long`/`off`); `long` is replayed
  because it is the owner's adopted rule. The command runs from the repo root
  and exits 2 only when no input file could be opened; a readable empty
  journal succeeds.
- **Tests**: `tests/test_policy_facts.py`, `tests/test_policy_autofire.py`
  (one per row, guard and owner decision a/b/c/g/h),
  `tests/test_policy_journal.py` (the journal fields and a table error
  journaled, never raised) and `tests/test_strategy_replay.py` (trial skip,
  grouping, no strategy, a table error). All pure: no ADB, no store.

## Combo Rows (PR 2 shadow)

PR 2 of `docs/COMBO_ROWS_PLAN.md` adds the combo-row policy in shadow:
`features/policy/combos.py` is the pure decision for a claim, the facts and the
rows (`row_for`, `resolve`, `decide`, plus validation and the six fixed
rules); `features/policy/combos_legacy.py` derives the same rows from the old
settings, store and preset (`rows_from_legacy`, `rows_from_cfg`,
`legacy_cfg`, probe counts) for the shadow journal and replays, and
`features/policy/combo_diffs.py` holds the named expected-difference
predicates shared by the grid test and the replay. `beliefs.combo_rows_belief()`
is the cached rows belief; `arbiter` journals the row answer in
`decision.combo` (without `row_value`) and the rows themselves as
`combo_rows` only when they change, rewriting them after a journal rotation or
a failed write. The rows are not actuated: the old tables still decide and
`features/floors.py` is unchanged (PR 3 adds the switch). `tools/strategy_replay.py --combos`
replays the rows, compares `auto`, `pulse`, `clicks` and `drones` against the
old decision, reports `older_build` as a JSON-safe list, and compares clicks
from the record's journaled click settings (or `--settings` for old records;
records with neither are reported as not compared, not silently equal). Tests:
`tests/test_combos.py`, `tests/test_combos_grid.py`,
`tests/test_combo_shadow.py`.

## Chain, Drone and Mine-hold Tables (phase 4c)

Phase 4c (plan section 7) moves the Chain bomb, the drone pause mode, the
drone suits, the right "Drones Paused" toggle and the mine-hold floor rule
into pure tables. Their answers actuate today; the old code path stays in
`floors.last_trace` and the arbiter journal as `legacy_chain`,
`legacy_drone`, `legacy_suit` and `legacy_right` (the reverse shadow).

- **`features/policy/chain.py`**: guard 6 (paused), guard 2 (uncertain
  floor), the crit floor (`facts.crit_floor`, a game fact), then the strategy
  rows `chain.always_running`, `chain.run_floor` and
  `chain.default` (running unless the preset sets paused). Owner decision f:
  Chain runs by default; the old `CRAFT_BUY_UPGRADES` coupling is only a
  migrated row.
- **`features/policy/drones.py`**: the pause mode ("off" everywhere except
  while paused, where guard 6 leaves it; a guessed floor decides nothing),
  the right
  toggle rows: "leaving the mine" first (a workflow is about to leave the
  mine screen -> running; owner 2026-12-12, the Transmuter only wastes
  charges away from the mine), then the inverted-hold row (paused, because
  hand-fired Plenty clears; `facts.hold_mode` is "off" or the configured kind
  today, so it is inert) and the Transmuter-on-auto row (running: it does no
  damage, so paused drones would clear nothing), then
  `drones.pause_below_floor` (paused on an exact floor below it, running
  from it, left alone on a guessed floor; 0 keeps the old always-running
  rule). The away input comes from `core.tapper`'s leave hook through
  `floors.resume_drones_for_leaving`, which asks the table with
  `facts.live(away=True)` and acts only on "running"; guard 6 keeps the
  owner's pause tapping nothing. The fixed look
  guard 5 (`cherry` paused; the right toggle belongs to its row; the owner,
  2026-12-12: "Cherry should always be paused. There is no reason for that
  feature to even exist." It is a constant, not a strategy field, setting or
  dashboard control, and the next active tick re-enforces it) and the
  suit protocol rows (phase 4d, `docs/DRONE_SUIT_PROTOCOL.md`): `vein_farm`
  -> Veinseeker + Void +
  Elixir; `plenty_in_use` -> Chain Bomber + Midas + Elixir (`stars_gold`) or
  Chain Bomber + Void + Elixir (`stars_bars`); `star_parked` -> Elixir +
  Starburst + Void; `always` -> Elixir + Void + Veinseeker for every other
  known slot (Veinmorpher, Exp, Transmuter, destructive, off), with Frogger
  for Veinseeker below the deepest minable vein floor
  (`cfg["veins_last_floor"]`, owner 2026-12-22). Rows name two
  or three suits in priority order (third drone, 2026-12-22); with two slots
  the first two are worn. `veinmorph_in_use` and
  `transmuter_in_use` remain conditions for other protocols; no row holding
  (an unknown slot) leaves the suits as they are. The protocol is the strategy row `drones.protocol`
  (`stars_gold` default; `el_bear_plus`, owner 2026-12-23: Elixir + Bomb Bear
  plus Starburst star parked, Veinseeker on a vein farm, else Frogger, no
  Plenty row; `el_bear_void`, owner 2026-12-27: the same with Void instead of
  Frogger; `off` = no rows at all). Guards: the owner's pause, suit switching
  off, a guessed floor and a protocol with no rows answer "leave".
  The failure retry (120 s after a failed visit, doubling to 30 min)
  belongs to `features/drone_suits.settle`, not the table; there is no hold
  before a swap and no wait after a successful one (owner 2026-12-16).
  Suit actuation itself is gated by `SUIT_PROTOCOL_ACTUATE` (Tuning, default
  off, live): with it off the decision is journaled as
  `suit_table`/`suit_urgent`/`suit_because` plus `suit_actuate` and nothing
  opens the Drones menu. Off is deliberate
  (shadow before control): the live bot's interim pair switcher
  (`SUIT_SWITCH`, `manage_pair`/`queue_when_due`) is then the only actuator,
  and the two never act on the same pass; with the switch on, `settle` acts
  and every caller skips the interim. Each keeps its own clock.
- **`features/policy/mine_holds.py`**: the one `mine_holds` field. It is
  allowed only with the setting on and an exact floor at or under
  `MINE_HOLDS_MIN_FLOOR` (or the destruct floor); the Grainbow range that used
  to block a hold went with Grainbow hunting (PR 1 of `docs/COMBO_ROWS_PLAN.md`).
  `floors.manage_autofire` publishes it on
  `state.mine_holds_allowed`, with the floor it judged on
  `state.mine_holds_floor`; no shadow or pre-step decision publishes it.
  `features/mine_holds.py` reads only that plus its operational guards
  (lock, waiting workflow, pause, game, rainbow) and denies a hold when
  `state.current_floor` differs from the judged floor.
- **`features/drone_suits.py`**: `settle(want, urgent, blocked)` applies the
  protocol's pair at once (owner 2026-12-16: no hold, no interval); only a
  failed visit waits 120 s, repeated failures double to a 30 min cap, a
  pair in place is checked again after 30 min; `urgent=True` skips the failure
  wait, and no caller sets it. Two or three slots: the count comes from the
  grid ("Capped!" on
  the other owned tiles = all full, `slots_full`), not from the header. One
  slot changes at a time, a failed equip puts the freed suit back once, and an owned-but-
  locked target is skipped with a notice. The reader is the whole grid
  anchored on the panel's top border (`read_grid`: equipped ring, padlock,
  "Capped!"), so a row-2 suit is never mistaken for a free slot.
- **Strategy rows and store version 4**: `chain.run_floor`,
  `chain.default`, `chain.always_running`, `drones.protocol` and
  `drones.pause_below_floor` (`drones.chain_clear` went with Grainbow hunting,
  PR 1 of `docs/COMBO_ROWS_PLAN.md`). A missing store uses
  the new preset defaults (the drones row 55, owner 2026-12-12); a migration
  or an older store seeds explicit old keys (`CHAIN_RUN_FLOOR` 0 -> destruct
  floor with paused above, `GRAINBOW_CHAIN_SUIT` off -> protocol off,
  `DRONE_PAUSE_BELOW_FLOOR`), `CRAFT_BUY_UPGRADES` false ->
  `chain.always_running`. Version 4 maps a 4c store's `drones.suit` to
  `drones.protocol` and drops `drones.plenty_suit` / `drones.chain_restore`
  (`config.strategies.map_retired_suit_rows`, with a warning). A saved store
  value wins over the old settings.
  Since phase 6 the old keys are retired by the migration (hidden from the
  settings form) and the seeding reads them from the raw document, because
  the in-memory normalization drops them before the settings module loads.
## Activity Claims and the Floor Actuator (phases 4a and 4b)

Phase 4a (proposal section 6) asks "who owns the miner?" as eight pure
activities in one fixed order: `prestige`, `star_park`,
`target_farm`, `vein_spend`, `star_follow`, `delve`, `hold`, `climb`.
`features/policy/activities.py` returns a `Claim(activity, floor, expires,
why)` for each; `arbiter.decide()` runs them on the same beliefs as the
table and journals the winner as `claim` and the order as `claims`, next to
the arbiter's own floor owner. An error is journaled as `claim_error` and
never raised. Phase 4b applies the winning claim through
`features/actuators/floor.py`; the arbiter's own floor owner stays in the
journal as the legacy reverse-shadow value.

- **Order and owner rules**: a star buff outranks target farming in every
  floor mode (owner 2026-12-12; `features/targets.yield_floor()` clears the
  farm floor while keeping the target armed for the prestige hold). An
  excess Veinmorpher pre-empts `delve` and moves the miner only where the
  current or held floor cannot spend it (decision i). A target that yielded
  its floor has no `target_farm` claim; its prestige hold is the separate
  `target_prestige_hold` journal field.
- **Activity switches are the control**: the claims read
  `Strategy.activities`, not a floor-mode string. Turning `star_follow` or
  `vein_spend` off removes that claim (with an excess Veinmorpher, `delve`
  still refuses and nothing pre-empts), and `contracts` follows stars only
  through an excess Veinmorpher. `StrategySwitchClaimTest` drives the real
  `_step_star_floor` for both switches and the plain `contracts` case.
- **Floors come from the live pickers**: `floors.pick_sign` over
  `floors.star_prefer(...)[0]` for `star_park` / `star_follow`, and
  `floors.vein_prefer()` for `vein_spend` (every floor in happybot). The
  activities do not parse `STAR_PREFER_ZONE`; the belief carries the ranges,
  including the several-range forms (`virtual+cloud`, `valley+stone`). The
  star floors are the ones remembered from the last floor-panel look
  (`floors._sign_floors`), so the claim can be based on a stale list. Phase 4b
  refreshes that list through `floors.refresh_sign_floors()`: while a
  `star_park`/`star_follow` claim is active, or the floor is free (`climb`,
  or no claim) and no list has been read yet, and `_sign_floors_ts` is older
  than `SIGN_RECHECK_S` (600 s; `SIGN_RETRY_S`, 60 s, after an incomplete read:
  a discovered star below its cap whose `zodiac.SIGHTING_FLOORS` are all
  reached was not on the panel even after `SIGN_REREADS` more passes, and no
  other known star floor is worth going to), the
  `star_floor` step makes one verified `_open_panel` visit, closes the panel,
  takes a fresh beliefs snapshot and decides again. A failed frame leaves the
  remembered list alone. Before any tap, the refresh checks for a fresh frame
  on the mine (`floors.on_mine(gray)`) and skips without opening the panel
  otherwise; the paused-rainbow skip it used to make went with Grainbow
  hunting (PR 1 of `docs/COMBO_ROWS_PLAN.md`). A floor-owning claim (target,
  delve, contract, prestige, hold) never refreshes; `climb` is the free-floor
  fallback, not an owner, so a cold start with no signs reads on the first
  pass and claims `star_follow` in `stars` mode, but only while the resolved
  mode follows stars (`floors.active_priority()` stars/platinize, or
  progression/pets/happybot after the climb floor; leveling and plain
  contracts never visit). This restores live `stars` following to the deepest
  usable star floor on each re-check, buff or not, without tapping over
  another activity.
- **`star_park` is also a label**: in `stars`/`platinize` the claim carries
  `buff_park=False`; it is the priority label that lets a star buff outrank
  target farming, not a park. In the `_buff_only` modes
  (progression/pets/happybot/contracts and the no-excess Veinmorpher modes)
  `buff_park=True` and an existing park holds even when a deeper star floor is
  known. The actuator uses the flag for the legacy `_buff_parked` view; old
  journal claims without the field keep the previous park reading.
- **No star floor known, remembered park**: while the star activity is
  latched (`star_floor_active`) and `parked_floor` is set but the last panel
  look has no usable star floor, `star_park` holds when the exact read floor
  already equals the park and otherwise moves back to it; `star_follow`
  holds only on the exact park and otherwise releases to Auto. The
  difference is intentional: a running buff is worth returning for, while a
  follower with no known target must not keep Auto off for a stale park.
  Both trust only an exact floor read; a guessed or unknown floor cannot
  disprove the park (live `floors._off_park()`, saturn `01995ed`).
- **Claim memory**: `config.app_state.policy_claims` keeps a claim that must
  outlive its trigger (the 45 s contract hold). `activities.remember()` is
  called once per shadow tick after the decision; it prunes expired entries
  and stores the current claim. The floor manager (phase 4b) reads and updates
  it; the shadow check still runs beside it.
- **The floor actuator (phase 4b)**: `features/actuators/floor.py` turns one
  claim into one action. `plan()` is pure: `auto` (floor Auto on), `hold`
  (Auto off), `move` (Auto off and `targets.move_to()`), `delve` (Auto off and
  `contracts_delve` queued once per hold). An active contract hold is not
  cut: the `delve` claim stays at the top of the order (below `prestige`)
  until its 45 s expiry, and no next hold starts while a `star_park`,
  `target_farm` or `vein_spend` claim waits (owner C1, 2026-12-12). An armed
  target waits only while `target_farm` is switched on, and a star buff only
  while `star_park` or `star_follow` is (2026-12-28). The floor step advances
  the Deep Delve latch (`floors.delve_on()`) before the snapshot.
  `reconcile()` runs inside the
  `floor_manager` workflow under the action lock, publishes
  `state.floor_claim` / `floor_claim_activity` / `floor_claim_hold`, and
  syncs the legacy views the rest of the bot still reads
  (`star_floor_active`, `floors._parked_final`, `floors._buff_parked`,
  `floor_hold_until`, `target_floor`). The `star_floor` step is now only a
  call to the claim and the actuator; its old `mode`/`prefer_floors` fields
  remain valid JSON but decide nothing.
  A resume marks the floor stale and asks `floor_confirm` to read at once
  (`detect_floor.recheck_after_pause()`); while `state.floor_recheck_now` is
  set and the floor belief is not exact, `reconcile()` publishes nothing and
  makes no move, hold or Auto change. The next step after the panel read
  claims on the read floor, so a hand move made while paused cannot be
  acted on from the old belief.
- **Targets request, the actuator moves**: `targets.tick` and
  `targets.challenge_tick` set `state.target_floor` and a provisional
  `target_farm` claim; `targets.move_to()` is called only by the actuator.
  `targets.note_farmed()` records the reached floor and its saved
  `_farm_floor` mark only after a move succeeds. `contracts_buy` no longer
  taps the contract floor button (owner decision d); only the `delve` claim
  and the `contracts_delve` workflow move the miner for a contract.
- **Conditions**: `floor_free` and `delve_active` remain leaf kinds so saved
  user workflows keep validating, but they read the claim now. `floor_free`
  is `not state.floor_claim_hold`; `delve_active` is the `delve` claim while
  Deep Delve is live and either the claim-owned run (`state.delve_claim_run`)
  or the elapsed contract hold allows it. A refusal logs its reason once
  (`[WF] delve_active: no contract jump (...)`); the Run button does not
  bypass it.
- **Presets**: `config/strategies.py` gains `activities` per preset, derived
  from the transitional `floor_mode`; a saved `floor_mode` override becomes
  matching activity overrides in the store migration.
- **Replay**: `tools/strategy_replay.py` recomputes each record's claim and
  reports claim vs legacy owner (`CLAIM_LEGACY_OWNER`) and claim recompute
  agreement, in addition to the table groups.
- **Tests**: `tests/test_policy_activities.py` (one per activity, the owner
  priorities, the fixed order, the live picker parity, purity and claim
  memory), `tests/test_floor_actuator.py` (plan, Auto on/off, move, delve
  queue and hold, pause, legacy views, guard); the journal and replay tests
  carry the new fields.

## Guidance for Future Development and Verification

To see what a game screen looks like while the bot runs, submit an agent job
(`python3 tools/agent_job.py look PAGE --why "..."`) rather than pausing the
bot: it navigates and captures under the bot's own action lock and comes back
to the mine. Pausing is for what a job cannot do.

The screenshot layer was hardened on 2026-10-23. All captures remain full-device
emulator screenshots. Each capture and retry uses its own Android file with a
slot name and UUID. Local files are published atomically only after PNG
validation; readers and writers use the same lock per destination path.
`get_cached_screen()` reads only sufficiently
fresh local images; the frame loop and converted consumers read
`core.frames.latest()` (or `wait_after()`) instead of ranking cache slots.
File timestamps up to 50 ms ahead of Python's wall clock
are treated as age zero to tolerate Windows timestamp precision/rounding;
larger future offsets and expired frames remain invalid. This also prevents
the viewer from rejecting just-published PNGs with slightly negative ages.
If the shared cache is unavailable, converted workflow steps capture fresh
frames in the workflow slot (`wf_scr`). Forced or failed fresh captures never
return old images as a fallback. Rainbow Check receives its color image directly from
the validated capture/cache access. The dashboard displays an independent copy
of the last valid image and may therefore still show an older frame. Run
Detection serializes its checks; exhausted capture retries preserve the
existing `game_running=False` behavior, explicitly noting that an actual game
stop remains unconfirmed.

`REMOTE_SCREEN` now only determines the Android directory, not a shared output
file. Related ADB commands are bound to a device ID; a device switch caused by
reconnection requires a new complete capture attempt. Locks apply within one
process; two bot processes should not share a local temporary directory.
Terminated processes can leave their own temporary files behind; there is
intentionally no blanket deletion of other or older Android files.

Settings, logging and verification details: [Screenshots](SCREENSHOTS.md).

- Preserve existing working features; keep changes small, understandable and
  testable. Present a concrete plan before larger changes; agree fundamental
  architecture changes with the user.
- Reread relevant source files and local overrides before changes. This context
  does not replace checking the current state. Record important new architecture
  decisions here or in relevant documentation. Do not include secrets in
  documentation or output.
- For settings/workflow changes, consider the backend, editor fields, JSON
  format, reload behavior and dashboard state together. For feature changes,
  consider locks, screenshot age and menu/popup state.
- Converted workflow regression tests: `tests/test_founders.py`,
  `tests/test_lootbug.py`, `tests/test_freebies.py` and `tests/test_notices.py`
  cover the `check(frame)` watchers, bounded steps, fresh-frame verification,
  locking, cancellation, settings migration and retired timing keys without
  real game access. Smart Craft (number reading from the shipped glyphs,
  list-shift measurement, craft and purchase verification, locking, settings):
  `tests/test_smart_craft.py`; editor controls:
  `tests/test_dashboard_editors.cjs`. Run `python -B -m unittest discover -s
  tests -v`. There is no complete end-to-end suite for all real game flows.
  Windows CI runs Python and JavaScript regression tests.
  `tests/test_screen_cache.py` and `tests/test_screenshot_consumers.py` cover
  isolated capture paths, actual PNG decoding, failures/retries, concurrency,
  atomic replacement, device binding, all feature consumers, Run Detection,
  Rainbow color images, dashboard and configuration API without real ADB calls.
  A separate local emulator check confirmed six parallel slots, two competing
  requests for one slot and Run-template matching at 900 x 1600 pixels; it
  performed no game actions or bot starts.
  `TEST-ENVIRONMENT.bat` prefers the project's `.venv`, then searches `py`
  versions 3.14 down to 3.10 and finally Python 3.10+ on `PATH`; Python 3.14 is
  no longer excluded. It checks dependencies and ADB, executes imports and writes
  temporary files; it is neither a read-only check nor a feature regression
  test. `INSTALL-ENVIRONMENT.bat` installs packages.
- `tools/calibrate_rainbow.py` analyzes existing images for calibration.
- `tools/create_notice_template.py` creates sanitized Notices frame/mask pairs
  from local screenshots using known-frame presets, explicit crop/region
  coordinates or interactive selection. Defaults to staging under `temp/`;
  `--install` explicitly activates new pairs. Validation uses the existing
  detector without starting the bot. See [template guide](../tools/CREATE_NOTICE_TEMPLATE.md).
  `tools/sync_workflows.py` writes local workflows into
  `config/config_workflows.py`, modifying source code.
- Bot starts are not side-effect-free checks: importing `bot_app.py` already
  connects ADB and logs. A statistics request can initialize the background
  ticker, which later writes JSON. Local startup flags can immediately enable
  game actions.
- Before game-related functional tests, establish the emulator/game version,
  resolution, language, active ADB device and approved test flows. These
  operating details and a binding manual acceptance checklist are not yet fully
  documented.
- New settings must also be configurable in the WebUI.

Further sources: [README](../README.md),
[Collaboration Instructions](../AGENTS.md). Resolve conflicts against current
code and state documentation discrepancies explicitly.

## Action, Configuration, Reload and LAN Hardening

[RELIABILITY.md](RELIABILITY.md) describes these changes, their limitations,
tests and manual acceptance. New regression tests:
`tests/test_action_results.py`, `tests/test_config_safety.py`,
`tests/test_workflow_safety.py`, `tests/test_dashboard_security.py` and
`tests/test_dashboard_editors.cjs`. Local settings and workflows were also
checked against the new validator without overwriting their files.


## Maintenance fixes and intentionally retained behavior (2026-10-24)

- Multiple processes are supported for multiple emulators. Use separate project
  directories, distinct WebUI ports and fixed DEVICE values with
  ADB_AUTO_CONNECT=false to prevent fallback switching. See the README FAQ.
  Command dispatch, ADB selection/reconnection, hard process termination,
  workflow swipe repetitions and the screenshot capture pipeline are retained.
- Workflow action waits ignore scheduler wake events; master cancellation and
  stop remain interruptible. If-condition fail_wf aborts on a missing match,
  unavailable template or screenshot. Default inverted-condition semantics remain.
- Freebies cancels old activation generations before further actions. It does
  not perform cleanup taps after cancellation. A successful in-flight claim
  remains counted even if statistics was paused during ADB completion.
- Settings migration consolidates level activation into startup_defaults.
  Legacy detailed enablement preserves its old effective precedence once;
  normalized saves contain only the canonical startup switch. Statistics/card
  and screenshot visibility startup settings now affect runtime state.
- core/image_io.py decodes file bytes for Unicode-safe template loading across
  vision, rotation, notices, level detection and rainbow calibration. Templates
  still use their original resolution and matching algorithms.
- Dashboard text escapes HTML attribute quotes; dynamic inline-handler
  arguments also use JSON string encoding before HTML encoding.
- Notice listings cache PNG metadata by file signature, stat on each refresh
  and invalidate additions, replacements and deletions. Polling stays at 5s.
- Statistics use UTC hour keys and monotonic duration accounting. Legacy keys
  migrate once in the installation's current timezone without resetting totals.
  Already merged DST buckets are unrecoverable. Only changed data is persisted;
  failed saves retain the dirty state for retry. See STATISTICS.md.
- Tray output really does log: its own messages and stdout/stderr now share
  core.file_logger's file lock, path and rotation. One active bot.log remains,
  together with the existing rotation copies. No separate tray log is created.
- Installation creates a project-local .venv and uses requirements.txt. Both
  launchers prefer it, and no packages are installed merely by launching.
  Legacy global installations remain usable. Installation was not run as a test.
- Removed unreferenced ADB/device-byte helpers, WebUI emit wrappers, old select
  helpers, unused imports/state duplication and retired Wave-Pilot CSS rules.
  Retained screenshot_gray, clear_cache, legacy state response fields, registered
  routes/executors and the documented editor placeholder for compatibility.
- Added regression coverage for timing/cancellation, settings migration, quote
  roundtrips, notice cache invalidation, UTC migration, idle writes, Unicode
  templates, concurrent file rotation and mocked interpreter installation/launch.
  No bot or emulator acceptance run was performed for these changes.
