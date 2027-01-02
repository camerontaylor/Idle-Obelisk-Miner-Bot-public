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
| `core/vision.py` | Grayscale image matching, masking and downscaled matching. Templates reside in `images/`. (`rotation_cache.py` went with the `click_rotating` step, 2026-12-31.) |
| `core/flight_recorder.py`, `replay.py` | Experiment (branch `exp/flight-recorder`): optional in-memory rings of captures, inputs and log lines, incident bundles in `temp/incidents/`, and a frame-source/input-sink seam in `screen_cache`/`tapper` for `tools/replay.py`. See DEVELOPMENT_NOTES.md "Flight recorder & replay". |
| `core/stuck_guard.py` | Experiment (branch `exp/stuck-guard`): click-loop and stuck detection after AzurLaneAutoScript from named taps, frame signatures, workflow steps and a mine-HUD monitor thread; observe (log + incident bundle) or act (abort the workflow, `ui_nav.back_to_mine`). See RELIABILITY.md "Stuck Guard". |
| `core/tapper.py`, `scroll.py` | Central click and scroll primitives with configurable timing, coordinate jitter and drag gestures. `INPUT_METHOD` picks the backend below them: `adb` (default) or `grpc`. |
| `core/poll.py` | Read-only waits on fresh frames (`poll_frames(screen, predicate, timeout_s, step_s, sleep, now)`): a failed capture is skipped, the poll count and the wall clock are bounded by the timeout, so a timeout costs the old fixed sleep. Used by the workflow `settle` field and the menu, floor, auto-fire and purchase waits. See [WORKFLOW_TIMING_AUDIT.md](WORKFLOW_TIMING_AUDIT.md). |
| `features/rock_frame.py`, `pulse_react.py`, `pulse_record.py` | The reactive Transmuter pulse (`TRANSMUTE_HOLD_PULSE_TIMING` react, from floor `TRANSMUTE_REACT_FROM`, gRPC only): a detector on every pushed frame, a pure decision with a thin loop called from `transmute_hold._pulse_react`, and the record `temp/pulse_react.jsonl`. Falls back to `phase` for 60 s. See TRANSMUTE_REACT_PLAN.md. |
| `core/emu_grpc.py` | Opt-in Android Studio emulator gRPC client (optional package `grpcio`): discovery-file endpoint and token, loopback only, frames and touches for `SCREENSHOT_CAPTURE_METHOD=grpc` and `INPUT_METHOD=grpc`; blocked by `OBELISK_NO_DEVICE`. See GRPC_MODE.md. |
| `features/` | Workflow operations for Freebies, Lootbugs, Founders and Notices (`check(frame)` watchers and bounded action steps) beside the screen readers, level detection and workflow scheduling; gem statistics with JSON persistence. `features/policy/` is the policy layer of the redesign: `strategy.py` builds one frozen `Strategy` record per call from the strategy store (phase 2; presets in `config/strategies.py`) and answers every "which mode?" question; `facts.py` is the named facts the tables read; `combos.py` is the combo-row decision for the auto-fire bomb, the Transmuter pulse and the suits (see "Combo Rows"); `chain.py`, `drones.py` and `mine_holds.py` are the phase 4c tables that `features/floors.py` actuates (see "Chain, Drone and Mine-hold Tables"); `activities.py` is the phase 4a floor activity claims, applied by `features/actuators/floor.py` in phase 4b (see "Activity Claims and the Floor Actuator"); the phase 5 prestige shadow table `prestige.py` was deleted on 2026-12-30 (docs/SIMPLIFY_PLAN.md S2: the `prestige_check` step, `features/prestige_gate.py` and `features/prestige_hold.py` are the one prestige mechanism), and `buy.py` is the phase 5 buy table that the four `craft_and_buy` `buy_action_*` conditions ask, with today's expression kept as a reverse shadow. |
| `web/config_api.py`, `state_builder.py`, `security.py` | Configuration/statistics API, dashboard state construction and LAN/origin access checks. |
| `config/registry.py` | Declarative settings registry in four tiers (`account`, `stocks`, `stars`, `prestige`, `contracts`, `mine_holds`, `transmute_hold`, `bombs`, `tuning`, `operation`, `star_stream`, `buff_zone`, `resource_panel`): generates defaults, validation, API defaults, `/api/config/schema` and the dashboard form (grouped by tier). `config/settings_migration.py` moves the pre-phase-6 keys and retires the strategy-owned ones. `LIVE_KEYS` names the settings applied without a restart, `QUICK` those on the Run page (name, plain text, `QUICK_PLACE` = the activity they open under); `TUNING` and `DEFAULT_TIERS` are the Settings tab's default view (served by `/api/config/layout`): the Account and Strategy sections and that short list are shown, every other setting is under one closed Advanced fold, and a `TUNING` key is drawn in the list instead of in its own section; `retired` rows stay saved and validated but are set on the Strategy card and hidden from the form. |
| `features/arbiter.py`, `beliefs.py`, `bomb_policy.py` | Arbiter experiment: one pure decision for floor owner, auto-fire, Chain, drone pause mode, suits and mine holds, run in shadow beside the legacy code (`temp/decisions.jsonl`); the record also carries the phase 3a bomb table's answer (`table`) next to the actuated bomb and the phase 4c answers (`chain_table`, `drone_table`, `suit_table`, `right_table`, `mine_holds`) next to the legacy path's (`legacy_chain`, `legacy_drone`, `legacy_suit`, `legacy_right`). Setting `ARBITER_AUTOFIRE` (default `off`; branch `exp/arbiter-cutover`) lets the auto-fire slot follow the arbiter's legacy-chain answer, not the table. See DEVELOPMENT_NOTES.md "Arbiter experiment", "Phase 3a: the bomb table in shadow" and "Phase 4c: the Chain and drone tables live". |
| `config/registry.py` | Declarative settings registry (`floors`, `bombs`, `arbiter`, `star_stream` sections): generates defaults, validation, API defaults, `/api/config/schema` and the dashboard form. `LIVE_KEYS` names the settings applied without a restart, `QUICK` those on the Run page (name, plain text, `QUICK_PLACE` = the activity they open under); `retired` rows stay saved and validated but are set on the Strategy card and hidden from the form. |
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
  `Lootbug/lootbug_free.png` for the Free layout. A long lock holder yields while
  the workflow waits for the lock.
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
  holds the action lock until it is done: other workflows wait, a prestige
  too. It finishes by itself, back on the mine, when the "Banked Seconds:"
  label was there and has been gone for 3 s (owner 2026-12-31). The 15 minutes
  count from the last drop of the banked number, so they only end a run in
  which nothing is being spent. Leaving the Digsite for 1 s ends it for good (the off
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
- **Star levels** (2026-12-25; since 2026-12-31 a star total on the mine's
  resource panel is a balance too and can open the page by itself): workflow "Star Levels" (step `star_levels`,
  `features/star_levels.py`) buys a star's next level once its collected stars
  cover the cost. It calculates from the stats export (level, cap), the
  Currencies panel's stars tab (balance, read every 5 to 30 min depending on
  the income) and `game/star_costs.py`; the Stargazing page is opened to buy,
  and every `caps_read_s` (30 min, a step field; 2026-12-31) to read the level
  cap of every row, because the export has no caps and other sources raise
  single stars (`zodiac.note_cap`, kept in `temp/star_caps.json`). The page's
  own numbers decide each tap.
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
- **Crafting numbers and the floor Auto guard** (`features/screen_readers.py`,
  2026-12-30): what is left of the retired crafting worker (owner 2026-12-30,
  docs/SIMPLIFY_PLAN.md section 6). Two readers:
  - the pixel-font number reader (`read_text`, `parse_int`): glyphs are
    segmented as connected components with a relative brightness threshold
    (core strokes only, excluding the grey drop shadow), described by 3x5 ink
    zones and matched against reference variants in
    `images/screen_readers/digits/<char>_<n>.png`. A glyph is accepted only if
    its nearest reference is within `_GLYPH_MAX_RATIO` (0.75) and clearly
    closer than any other character; unknown glyphs or stray blobs (e.g.
    "1.2k") make the whole number unreadable, and the caller skips that row.
    Used by the Skill Tree reader
    (`features/skill_tree.py`, skill points) and the Freebies banked counter
    (`features/freebies.py`).
  - the floor Auto toggle reader (`floor_auto_state`, `patch_kind`, `auto_kind`):
    the toggle below the HUD floor button (`images/screen_readers/floors/
    floor_button.png`) is matched at 0.8 and read by colour (green = on, dark
    red = off). `features/floor_auto.py` uses it; its settings are
    `FLOOR_AUTO_GUARD` and `FLOOR_AUTO_CHECK_INTERVAL_S` in the registry's
    `operation` section.
- **Level detection** (`features/detect_level.py`): the `level` watcher scans
  the HUD from each frame-loop Frame every second (digit templates loaded at
  startup, digit assembly for levels 1-999, filtering of horizontally
  overlapping matches). It is the only level reader and feeds
  `state.current_level` with each reading and `run_tracker.note_level` with
  one every 5 s (the tracker counts readings: three low ones are a prestige); a
  failed read keeps the last good level, which becomes unknown after 120 s.
  The 60 s XP metrics sample is unchanged. The `hud_balances` watcher
  (`game_data.hud_detect`) reads gold, gems and XP every second, in memory only;
  a value needs two reads that agree. `prestige_level` runs every 5 s and never parses digits: it compares the run's best level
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
  `targets.move_to` call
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
  Steps: `tap_roi`, `tap_xy`, `swipe`, `click_template`, `wait`, `wait_stable`,
  `call_workflow`, `trigger_workflow` and `if` (plus the game-specific steps of
  this fork). Removed 2026-12-31 (docs/SIMPLIFY_PLAN.md S7; no shipped workflow
  used them): `rainbow_check`, `item_cooldown`, `click_rotating`,
  `hold_and_wiggle`, `read_number`; a saved workflow loses only such a step at
  load, with a warning. Fifteen condition kinds went the same day
  (`config/validation.RETIRED_CONDITION_KINDS`): a saved workflow that names
  one still loads, the kind is never true, and the editor shows it as removed.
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
  read-only post-step wait on `tap_roi`, `tap_xy`, `swipe` and
  `click_template`: one condition polled on fresh frames up to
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
  `_since` and `state.workflows_waiting_urgent` while they wait (a yielding
  feature pauses at once); queued manual clicks are listed in `state.workflows_waiting`
  / `_since` only, and every listed run is removed on run, expiry, drop or
  reload. A long lock holder's `retry_waiting_now()` also wakes busy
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
  `core.frames.age()`. The Workflows view joins workflows with triggers and
  the Stars row. The lists (On, Off, On
  demand) are described under "Dashboard Layout and Live Settings". Rows show the
  server `trigger_text`, next timer, and the shared hit record's last hit and today's
  count. Stars taps record into that
  same `state.watch_hits` map under the reserved key `@stars` (workflow
  validation rejects a slug that starts with `@`), and persist in
  `temp/watch_hits.json` with the workflow hits (same day and count reset
  rules, star saves throttled to 5 s), so today's numbers survive restarts.
  The header has one line with what runs now, the next scheduled work and
  capture/input fallback or stale-frame warnings; while paused it says the
  bot is paused and runs continue after resume instead of showing a due timer
  as "now". The old hero subtitle is removed and `updateRunState` keeps that
  line current, including offline (`No connection to the bot`) and
  waiting/error states. Watcher diagnostics move to one folded card under More
  (name, description, last hit age, rate, cost, errors). Scheduling and
  locking are unchanged. A hit is a run in which a check step found something
  to do (`prestige_check` due, `star_floor` moved, `exp_autofire` switched,
  `target_upgrade` armed / moved / bought) or a top-level `if` matched a
  branch (not inside a called helper); a Stars tap counts as a
  hit; logged as `[WATCH] <slug>: hit (...)` and kept in
  `temp/watch_hits.json` across restarts. The list never shows the condition of
  a matched `if`: it names the run's first other hit, or says "ran"
  (`workflows._shown_hit`); the log line keeps every reason.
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

- **Shell** (`index.html`, `dashboard.css`, `dashboard-core.js`): a sticky header with
  the run state, level, floor and one line on what runs now (`#home-runtime`), and
  `#nav` with four places and Pause: a bar at the bottom, from 1100 px a rail on the left.
  `PLACES` maps each place to its views: **Now**; **Plan** (`run`, `targets`, `bombs`,
  `arch`); **Activity** (`workflows`, `log`, `report`); **More** (`more`, `resources`,
  `notices`, `settings`, `editor`, `diagnostics`). A view is a leaf name in `body[data-view]`, the URL hash and
  `localStorage`; `body[data-place]` is its place. `showView(name)` accepts a view, a
  place (its view opened last) and the old `home`. Navigation is plain links, so back
  and forward work; a link opens its view at the top, back where it was left, which
  needs a view to keep its height while it reloads (the place is kept per history entry,
  by an id in `history.state`). On wide screens what the bot did and
  the log stand beside Now, Run, Targets, Bombs and Workflows. Unread notices put a
  badge on More. Card collapse states use `obeliskbot_card_states_v2`.
  **Run** has the strategy, the activities and the live settings, **Bombs** the combo rows,
  **Report** the morning report and the Freebie gems; **More** is a list with four key
  resources on top: Resources, Notices, Settings, Workflow editor, Diagnostics (status tiles,
  Game screen, Why?, Watchers, Incidents with Save incident, Recognition Inspector) and
  Restart bot;
  **Targets** is described in [BUILD_TARGETS.md](BUILD_TARGETS.md), **Archaeology** in
  [ARCH_PLAN.md](ARCH_PLAN.md). Touch screens have no hover: tapping an element marked
  `data-tip` shows its `title` texts as a toast. The scripts share one global scope: a
  top-level name used twice stops the second file (`test_dashboard_shell.cjs` checks it).
- **Now** (`dashboard-now-store.js`, `dashboard-now-view.js`, Preact): draws only what other
  scripts already have: `nowStore` keeps the bot's state (`renderBotState`) and the XP, the
  rest comes from `targetsStore`, `runStore` and `combosStore`. It shows the floor and why, the
  target being collected for, the strategy (`StrategySelect`), the combo row in use
  (`ComboNowRow`, a tap opens its sheet), the next targets and "What it did". That list has the latest hit per
  workflow with today's count, from `watch_hits`: the bot stores no history of hits.
- **Log** (`dashboard-log.js`): on a phone "What it did" first, with a button to the raw log
  and its filters (`body[data-log]`, remembered); wide screens show both.
- **Report** (`dashboard-report.js`, `dashboard-gem-stats.js`): the facts of `features/report.py`
  as names and values, the rest under Details. Targets are named by `targets.names` of the
  reply. Counts are written by `fmtCount` (English, whatever the browser's language).
- **Visual system** (`dashboard.css`, [DASHBOARD_REDESIGN.md](DASHBOARD_REDESIGN.md)):
  five text sizes, three radii, a 44 px tap target and one meaning per colour
  (green on, running or met; blue can be pressed; amber paused, waiting or
  unsaved; red destructive or failed), all as CSS variables. The comment at the top of the stylesheet lists the
  tokens and the shared classes (switch, button, stepper, field, row, card, chip,
  bar, sheet). The monospace font is only in the raw logs. Icons of actions are
  Lucide (`dashboard-icons.js`, `icon('name')`), things of the game keep their
  pixel art. `dashboard-sheet.js` opens a native `<dialog class="sheet">` and
  closes it on a press beside it. `tests/test_dashboard_visual.cjs` fails on a
  font size or radius outside the tokens, an undefined variable, an unused or
  missing icon and an icon-only button without a label.
- **Pause** (`dashboard-status.js` `runState`, `pauseView`, `updateRunState`,
  `pausePress`, `pauseTap`): one button, `#btn-pause`, in the middle of the bar on phones and
  at the foot of the rail on wide screens. States: running (Pause),
  pausing (an action still holds the lock), paused (Resume), offline. The
  offline state covers two cases: reconnecting has failed (see RELIABILITY.md
  "Global Pause"), and a live connection whose bot has not started yet, shown
  as *Starting...* with the bot's error or "Waiting for the bot". It sends
  `automation_pause` / `automation_resume`, never the toggle, and ignores taps
  until the pushed state confirms the change (6 s limit, then a toast).
  `pausePress` also drops a tap within 0.6 s of another: the bot can confirm between
  the two taps of a double tap, and the second would undo the first.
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
  Bombs page; `/api/combos` names a suit icon only when its file exists,
  and Angler, Prism and Minotaur have none yet (never seen worn).
- **Workflows page** (`dashboard-workflows-store.js`, `dashboard-workflows-view.js`, Preact):
  three lists, On, Off and On demand (no trigger; folded). A row says when it runs, what is next
  and the last result in the words of "What it did" (`nowHitText`); a tap opens a sheet with
  what it does (`summary` of `/api/state`, from `config/workflow_summaries.py`), how the last
  run ended and Run now. The lists are made when the page opens or a workflow comes or goes, so
  a row that is switched stays where it is. New states wait while a finger is on the page (10 s
  at most). A switch rests for 1.5 s after a command. A workflow that an activity
  switches (`RUN_WORKFLOWS`) shows On/Off and leads to that row on the Run page.
- **Targets** (`dashboard-targets-store.js`, `dashboard-targets-view.js`,
  `/api/targets`): the build targets in priority order
  ([BUILD_TARGETS.md](BUILD_TARGETS.md)); Off and Done fold into a line each. Drawn
  with Preact and htm from `web/static/vendor/` (one file, no build step). The
  store holds every rule and no markup: requests go out in order, the list takes
  an answer only when the last one is back and no finger is on it, and a poll asked
  before a change is dropped. A row opens a sheet with a draft of its own: polls do
  not touch it, Save sends what differs in one PATCH (the counted level goes to
  `/progress`), and a problem keeps the sheet open. Other pages can draw `TargetRow`,
  `CostBars` and `CostAmounts` with `useTargets()`; `targetsStore.openTarget(id)` opens
  the sheet over any page (the list is polled on Targets, on Now and while a sheet
  is open). A cost shows the balance and
  the amount needed with a bar; the balance alone until the cost was read; the last
  reading, dimmed with its age, once `game_data.balance` no longer trusts it
  (`last` and `age_s` of `targets.cost_status`, display only: decisions use
  `have` and `met`, which stay unknown); or only the name.
- **Run page** (`dashboard-run-store.js`, `dashboard-run-view.js`; mounted on
  `#run-page`; `GET /api/strategy`, `GET /api/config/live`): the strategy, then the
  three groups of `config/strategies.LAYOUT`: `activities` (what the miner can be taken
  for, in the order of the field `activities.order`; dragging a number saves the new
  order), `routines` (done beside it) and `settings`. A row has its switch or
  choice; one with settings opens them with a separate button: its fields, and the
  live settings whose place it holds (`strategies.LAYOUT_PLACES`,
  `registry.QUICK_PLACE`). The rest is in the group Settings. Every control is there
  once; only the Build targets switch is repeated in the header of Targets
  (`StrategySwitch`). Names of choices come from `strategies.CHOICE_NAMES`. Dragging is
  `useDragOrder` in `dashboard-ui.js`, shared with the list on Targets.
  A change is sent at once, a stepper 0.7 s after the last tap, typed text when the
  field is left. Until the answer the control shows what was asked, then what is
  stored. Changes go out one after the other, with one waiting per key (the latest).
  The preset on screen is sent along; `409 needs_confirm` asks with the server's rule
  and resends with `confirm` and `expect`; `stale` reads the strategy again.
  Three rows are controls over stored fields (`strategies.CONTROL_KEYS`, in the
  payload's `controls`): `prestige.on` (`strategy.set_prestige`), `sell.mode` (off /
  surplus / targets over `buy.sell_surplus` and `SELL_MODE`) and `chain.mode`
  (running / paused / from a floor over the three `chain.*` fields,
  `strategy.set_chain`). What differs from the preset is listed under the strategy
  with a reset each and one for all. The Stars switch is
  saved in `temp/workflow_auto.json` under `stars` (`stars.startup_enabled`).
- **Bombs page** (`dashboard-combos-rules.js`, `-store.js`, `-view.js`; mounted on
  `#bombs-page`; `/api/combos`): the four combo rows to read, each opening a sheet with
  a draft and one Save ([COMBO_ROWS_PLAN.md](COMBO_ROWS_PLAN.md) section 5). The rules
  are pure functions; the store keeps one draft per row with the preset it was made on.
- **Shared by the Preact pages** (`dashboard-ui.js`): `Switch`, `Select`, `Stepper`,
  `Line`, `GameIcon`, `Sheet`, `SheetFoot`, `useStore`, `mountSheets` (sheets open over
  any page), `holdWhileTouched` (no new data under a finger) and `pollWhileSeen`. An
  element that shows run or combo data names it in `data-needs`; it is refreshed while
  it can be seen. For other pages: `StrategySelect`, `StrategySwitch`, `ComboNowRow`,
  `ComboRow`, `useRun()`, `useCombos()`.
- **Tag list** (`dashboard-tags.js`): chips in order, "Add" is a sheet where several
  tags are picked and saved once. Names, icons, orders and the implied last tag come
  from the payload (`registry.TAG_DETAILS`). The Settings page uses the same component
  through `tagListHtml`.
- **Settings form** (`dashboard-settings.js`): sections with live fields first,
  registry sections in registry order. Rows show a name from `config/setting_names.py`
  (`registry.layout()`); a tap shows the whole hint and the key, and the search finds both.
  "needs a restart" marks a row, or the section title when nothing in it is live. Save posts only the fields changed
  since the form was loaded to the patch route and reports what was applied
  and what needs a restart; `GET /api/config/pending` feeds the "saved but not
  applied yet" note with its Restart button. Opening the view reloads an
  untouched form.
- **Live settings**: every `floors`, `bombs` and `arbiter` key is read with
  `getattr(s, KEY)` at use, so setting the module attribute is enough. The
  Stars setting `STAR_CATCH_LEAD_MS` is live too. Other hand-written sections
  are not live: several are copied into
  `app_state` or read once when a worker starts.

Tests: `tests/test_dashboard_shell.cjs` (template, places, hashes, back),
`tests/test_dashboard_strategy.cjs` (Run page and its store), `tests/test_dashboard_combos.cjs`
(Bombs page, rules and store), `tests/test_dashboard_tags.cjs` (tag list),
`tests/test_dashboard_now.cjs` (Now: targets, texts of hits; the four share
`tests/helpers/dashboard_page.cjs`), `tests/test_dashboard_visual.cjs` (tokens, icons, sheet),
`tests/test_resources.py` and `tests/test_dashboard_resources.cjs` (Resources
page), `tests/test_dashboard_workflows.cjs` (Workflows: rows, lists, order, held finger,
sheet, activity links), `tests/test_dashboard_status.cjs` (run state, pause,
header line, shared hit fields, watcher diagnostics),
`tests/test_dashboard_state.py` (trigger text, frame age, shared feature
hits, state fields), `tests/test_dashboard_editors.cjs` (patch save, names,
restart marks, forced defaults and engine-default parity),
`tests/test_dashboard_connection.cjs` (per-command switch
debounce, destructive-run confirms), `tests/test_watch_display.py` (shared
hit persistence and throttle), `tests/test_settings_patch_api.py` (patch,
live, pending routes; live keys are never read at import time).

## Dashboard Scan Countdowns

The floor and Emulator status tiles use a fixed,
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
tiles or countdowns; their workflows show Auto state and watcher schedule.
Reduced-motion preferences disable the short transform transition.

Regression tests: `tests/test_dashboard_status.cjs` and
`tests/test_dashboard_notices.cjs` cover node preservation, schedule resets,
disabled states, compact times and tooltip details without game access.

## Technologies, Startup and Configuration

- Python 3.10+ according to the type annotation syntax used.
  The README retains 3.10-3.13 as the existing setup recommendation. CI
  runs Python 3.13 (the live bot's version) on Ubuntu, and on Windows nightly;
  3.10 and 3.14 run only on request:
  `gh workflow run tests.yml --ref BRANCH -f all_pythons=true`. Configured coverage alone does not confirm
  successful CI runs or real-game compatibility. The initial inventory did not
  verify installed interpreter/package versions; subsequent automated checks
  used the available local Python 3.10.
- `requirements.txt`: `opencv-python`, `flask>=3.0`, `flask-socketio>=5.3`,
  `pystray`, `pillow`, `pywin32`. NumPy is used directly but is not listed
  separately; OpenCV supplies it as a dependency.
- ADB runs through `subprocess`. The WebUI uses native JavaScript and a Socket.IO
  4.7.5 client from `web/static/vendor/` (unchanged from cdnjs, with its
  licence beside it), so the dashboard loads without internet access. When
  updating the client, update the SHA-384 in `tests/test_dashboard_shell.cjs`.
- Development: `python main.py [port]`; default port 6001. Tray operation:
  `pythonw tray_runner.py`, also through `StartWebUI.bat` or `.vbs`.
  The server binds to `0.0.0.0` by default and is reachable on the LAN.
- Settings: defaults in `config/settings.py`, then local overrides from
  `config/user_settings.json`. Overrides mutate the settings module's globals
  at import time. Later assignments would not update values already copied
  through `from ... import ...`.
- Workflows: `config/user_workflows.json` holds only the workflows that differ
  from the shipped ones and the shipped slugs the user deleted (`format` 2,
  written by `config_workflows.saved_form` since 2026-12-31); loading lays them
  over the Python defaults per workflow, without a deep merge inside one
  (`full_collection`). A file without `format` is the complete collection as
  saved before, and replaces the defaults completely. In both forms a
  collection missing `founders`, `lootbug`, `freebies`, `notices` or another
  restored workflow gets the shipped definition back at load (a saved
  definition for the slug is kept). A missing file selects built-in defaults.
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
  a yielding feature pauses. The step takes a fresh workflow frame under the lock.
- Global pause ("Pause after current", commands `automation_pause` and
  `automation_resume` from the dashboard, `automation_pause_toggle` for scripts;
  runtime flag `state.automation_paused`, not persisted): every feature checks
  the flag right before it takes `state.ingame_action_lock` for new work and
  takes its postpone path instead (Workflows: the scheduler starts nothing and
  keeps queued manual runs on the trigger queue).
  Work already holding the lock finishes: a nested `call_workflow` is not
  gated. The
  dashboard derives *Pausing…* from `action_lock.locked`. A new feature that
  takes the action lock must check the flag too.
- Workflow `if` conditions accept `use_prev_screenshot` (reuse the workflow's
  last frame if it is at most `WORKFLOWS_SCREEN_REUSE_AGE_S` old) like click steps.
- Workflow step `read_number`: removed on 2026-12-31 (no shipped workflow used
  it); the screen reader it called stays for the readers below.
- Items (`features/items.py`, Settings section `items`, `ITEMS_ENABLED` default
  off; 2026-11-25). The workflow `items` ("Items", `every_s` 60, step
  `items_cycle` -> `items.tick`; a thread of its own with the setting
  `ITEMS_CHECK_INTERVAL_S` until 2026-12-31) checks every minute and opens
  the bag only when something is due; a cycle that stopped leaves the bag
  alone for 5 minutes. `ITEMS_ENABLED` stays the master switch for it and
  for every `use_items` step; the workflow's own Auto switch is on by default. Its Level Capped check reads the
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
- Skill Bits and Skill Tree (the `items` workflow, same run): with
  `ITEMS_COMBINE_SKILL_BITS` (default on) the bag pass uses Skill Bit (combine
  10 into a Skill Point) while 10 or more are held, checked at most every
  10 min. With `ITEMS_SKILL_TREE` (default off) `features/skill_tree.py`
  visits the tree after a combine and every `ITEMS_SKILL_TREE_INTERVAL_S`
  (1800 s): main menu -> Skill-Tree (`skill_tree/header.png`), Skill Points
  read with `screen_readers.read_text` (0 -> close), fast drags in the left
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
- Workflow step `use_items` (`items` comma-separated, `reserve`): use items
  inside a workflow (its lock); skipped while `ITEMS_ENABLED` is off; never
  fails the workflow (no use -> `last_step_failed`). The `item_cooldown` step
  was removed on 2026-12-31; a saved `cooldown_key` loads and has no effect.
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
  through `core.tapper.passive_tap` (never the action lock). The watch
  list runs `game_running`, `stars`, `floor_banner`, `sign_rotation`,
  `floor_look`, `level`, `prestige_level`, `star_buff_start`, `star_buff_over`
  (the end, parked or not; queues `target_upgrade`), `star_buff_end`,
  `exp_buff`, `start_targets`, `start_floor` (features/start_check.py: the
  first floor check after a start), `buff_bomb_recharge`, `starburst_buff`, `resource_panel`,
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
  panel (gain, stock, icon per row) once a second, records the stocks of the
  top six rows as balances (`game_data.note_totals`, one timestamp per value;
  `panel_value` and `balance` use the newer of it and the tab's scan) and, with
  the log on, appends the rows to `temp/resource_panel.csv`; read only. Analysis `tools/resource_rates.py`;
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
  lock, confirms on a fresh frame, taps it and verifies green. Shadow of
  SIMPLIFY_PLAN S5d (2026-12-31): once per "Auto is off" episode it journals
  whether an urgent `floor_manager` run could have been requested instead
  (stage `floor_auto`, event `off` with `would_request`, then event `on` with
  `after_s` and `by` tap / request / other, in `temp/decisions.jsonl`;
  counters `state.floor_auto_would_request` / `floor_auto_requested`). With
  the live setting `FLOOR_AUTO_GUARD_REQUEST` (default off, a trial) it
  queues that run (`queue_run`, urgent, origin `watcher`, expires after 20 s)
  and takes no lock and no capture; it still taps when `floor_manager`'s Auto
  is off, the queue refuses, or Auto is not on 20 s after the request
  (`REQUEST_GRACE_S`). A hold or pause ends the episode. After `wake()`
  it waits for a frame captured after the wake so an old floor cannot trigger
  it. Skipped while paused, when the button is not visible, and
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
  rules in [STANDING_RULES.md](STANDING_RULES.md) section 1.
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
    due: both need a level reading no older than 30 s that can belong to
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
    `bomb` to force a bomb (the prestige's Transmuter); without it the bomb is
    the combo row's. The 3x Experience
    buff (`floors.exp_buff`, state `exp_buff_seen_ts` from the `exp_buff`
    watcher on frame loop frames and from the check's own frame) is read by
    the prestige hold only; it no longer changes the bomb (the
    `EXP_BUFF_AUTOFIRE` rule went with the old bomb table). `buy_rows`
    entries ending in `@N` stop at level N. Per-run state (Exp Gain level,
    deepest floor from the exact floor readings, the previous sell pass's
    floor) resets with the prestige.
  - `exp_autofire` (the old step parameters `exp_floor_tiers`,
    `resource_bombs` and `resource_min` are still accepted from a saved
    workflow and ignored; settings `stocks.excess` / `stocks.band` are the
    default of `bomb_count_gt` and Deep Delve's threshold), `star_floor` (`mode` immediate / after_world1 /
    buff_only, `min_sign_floor`); `buy_rows` also takes `hidden_maxed`: `features/floors.py`; the floor Auto guard is blocked
    while a star claim is applied (`features/floor_view.star_active()`) and the HUD shows the zodiac telescope;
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
a replacing write all apply at once). One decision reads one record
(`strategy.current_snapshot_context()` for a beliefs snapshot,
`econ.buy_all_spent()` for a buy pass), so a preset switch inside a decision
cannot combine two presets.

- **Presets** (`config/strategies.py`, pure data): `deep`, `leveling`,
  `prestige`, `pets` (extends `prestige`), `happybot` (extends `pets`) and
  `platinize` (extends `deep`, never prestiges), with an owner rationale per
  preset (`farm` is a retired preset: a store that names it loads as `deep`).
  `platinize` tracks stars permanently on the lowest Stone floor
  (1-8), follows the Stone veins after the Veinmorpher, and has no contract
  jump and no Exp row. `FIELDS` declares every stored field
  (dotted key, group, kind, limits) and which are editable; the dashboard
  form is generated from it. `challenge` is not built (open).
- **One star switch and an order** (store version 10, owner 2027-01-01).
  `activities.star_park` is the switch "Follow stars". Its three rules are
  fields of their own and any match is enough:
  `activities.star_park.super_star`, `activities.star_park.spawn_rate` and
  `activities.star_follow` ("Always", which alone keeps the "Climb first, then
  stars" gate). `strategy._star_activities` turns them into the two star
  activities of the claim table and `Strategy.star_buffs`. `activities.order`
  lists the four main activities, highest priority first (`Strategy.order`);
  a list that does not name each once reads as the default, stars > targets >
  contracts > hold. `strategies.stars_one_switch` translates an older store:
  only "follow on, park off" reads differently (the switch on, Always, neither
  buff). An older build does not know version 10 and would translate the store
  as if it had none: going back needs the backup of `config/user_settings.json`.
- **No floor modes** (store version 9, 2026-12-31, docs/SIMPLIFY_PLAN.md
  S3b): the old `floor_mode` (setting `FLOOR_PRIORITY`) is dissolved into
  stored parameters, and nothing at runtime reads a mode.
  `activities.star_follow.after_climb` ("Climb first, then stars"),
  `activities.star_park.follow` ("Keep moving during a buff"; off is a kept
  park on floor 19 or deeper), `stars.lowest_stone`, `activities.hold.floor`
  (the old setting `DEEP_HOLD_FLOOR`) and `buy.every_pass` (Buy All on every
  pass, the old pets rule) are fields of each preset; star following and Deep
  Delve are plain switches (the modes' vetoes are written into them). The
  record carries them as `Strategy.star_after_climb`, `star_park_follow`,
  `lowest_stone`, `hold_floor`; `floors.climbs_first()` and
  `floors.park_follows()` are the floor code's two readers. A store older
  than version 9 is translated on the read by
  `config.strategies.dissolve_floor_mode` (the `LEGACY_*` tables beside it
  are its only data) and written at version 9 by `strategy.ensure_store`,
  which also copies a saved `DEEP_HOLD_FLOOR` into every preset's hold floor.
  `tests/test_floor_mode_parity.py` compares the floor owner over 3,432
  store cells times 96 belief cells with golden answers written by the
  mode-based code.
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
- **Combo rows**: the same section holds `rows`, `rows_previous`,
  `saved_combos` and `combo_defaults` beside `overrides`. A row that is not
  stored is the preset's default (`config.strategies.COMBO_ROWS`), also for a
  store that never had a `rows` key: nothing is derived from old settings any
  more. `beliefs.combo_rows_belief()` gives the active preset's four rows,
  each with the card's clicks default written in, only from a genuinely read
  store; a missing store, the conservative fallback or an invalid row yields
  no `combo_rows` belief (one log line per distinct error). The arbiter takes
  the bomb, the hand and the suits from `features/policy/combos.py` on
  `Decision.combo`; a pulse hand requires `combos.pulse_stocked()` (a known
  Transmuter stock at or above `stocks.start`, or any while the pulse runs).
  Without rows or after a row error there is no second rule set: the decision
  has no bomb, so the slot keeps what is firing, no pulse goes out and the
  suits stay (`[COMBO] decision unavailable: ...`, `[DECIDE] no bomb decision,
  slot kept: ...`). The hold worker reads the row from the fresh decision and
  resolves floor steps on its own floor; a forced or paused decision has no
  row, sends nothing and reports "no combo row in charge now". The one suit
  actuator is `drone_suits.settle`. `save_combo` and `delete_combo` require a
  real saved section, leaving a missing or unreadable file untouched
  (`StoreReadError`). A write on an unreadable store answers 500 with "The
  saved strategy file cannot be read, so nothing was changed." and logs the
  parser detail; a GET failure returns a JSON error the card shows while it
  retries. The Bombs page shows `now` on the row in use, keeps unsaved drafts
  through refreshes and closed sheets, says when a row was changed elsewhere
  meanwhile, and offers Undo after a save or a reset (COMBO_ROWS_PLAN.md section 5).
  Store version 7 drops the override keys the rows replaced
  (`strategies.RETIRED_FIELD_KEYS`: `drones.protocol`, the 4c suit rows,
  `activities.vein_spend`): they load quietly and the next start writes the
  file without them. One value is carried: a protocol of "off" on a store
  whose rows were never set up becomes `drones.switching` false.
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
  added and the old keys stay. The settings module holds every registered
  setting under its key since 2026-12-30: the old attribute names
  (`STAR_MAX_FLOOR`, `BOMB_EXCESS`, `BOMB_EXCESS_START`, `BOMB_EXCESS_RANGE`)
  are gone, and a key that is not an identifier (`stocks.excess`) is read with
  `registry.read(settings, key)`. A save from the new WebUI
  writes the new names only, so a rollback after a settings change restores
  the backup file.
- **Policy switches**: `auto_prestige`, `contracts_delve`, `target_upgrade`
  and `contracts_buy` are views of strategy fields, and `exp_gain_rush` is on
  exactly while the setting `EXP_GAIN_TARGET` is above 0 (it has no switch
  since 2026-12-31; `grainbow_fire` went with Grainbow hunting, PR 1 of
  `docs/COMBO_ROWS_PLAN.md`). On the dashboard these rows show On/Off and
  lead to the one control (Activities and its sections) instead of a switch. Scheduling reads the strategy (fail closed); their Auto button in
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
  `prestige.mode_level` left in a store from before version 8 is dropped on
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

## Facts and the Decision

`features/arbiter.decide(beliefs, now, claim_memory)` is one decision per
check: first the activity claim, then the Chain, the drone pause mode, the
fixed toggles, the right toggle and the mine-hold field from their tables,
and then the combo row that claim selects for the bomb, the Transmuter pulse
and the suits. It is pure. `floors.manage_autofire` actuates its bomb, hand
and suits, and since 2026-12-31 (S5b) also its Chain, pause mode, toggles and
mine-hold field: the floor check reads, decides once and then switches, and
asks no table itself. What a decision could not decide is
counted in `state.policy_errors` and shown on the Why? card. The bomb table
of phases 3a to 3c (`features/policy/autofire.py`), its guards
(`guards.py`) and the legacy chain kept beside it as a reverse shadow
(`legacy_autofire.py`) were deleted with PR 5 of `docs/COMBO_ROWS_PLAN.md`;
git history has them.

- **`features/policy/facts.py`**: the named facts the tables read: the floor
  and its exactness, the applied bomb, the last fresh count per bomb (an
  unread count is None, never 0), `stocks.start`, the crit floor, the owner's
  pause, whether a target farms its veins, whether a workflow is leaving the
  mine, whether the pulse already runs, and whether the floor claim climbs or
  delves. `build(beliefs, strategy)` makes them from a snapshot; `live(...)`
  from values an actuator already observed. Who claims the miner is not a
  fact: `activities.py` decides it. The stock levels (`unknown`, `empty`,
  `available`, `excess`), the bomb order and the old claim list are gone.
- **`features/beliefs.config_belief()`**: the settings the policy reads:
  `stocks_start`, `destruct_min`, the mine-hold switch and floor, the star
  cap, zone and chase switch, the last vein floor, the card's `vein_swap`,
  the Deep Delve hold length and the two hold floors (`deep_hold_floor`,
  `climb_floor`; 0 = off).
- **The journal** (`temp/decisions.jsonl`, `arbiter.shadow_check` after the
  `exp_autofire` step and `shadow_star` after `star_floor`): the decision, its
  `because` lines, the claim, the combo answer (the rows themselves only when
  they change), the beliefs, and `differs` when the slot the check ended with
  is not the decided bomb. `tools/arbiter_journal.py` summarises it. The old
  table's replay tool (`tools/strategy_replay.py`) went with the table.
- **Tests**: `tests/test_policy_facts.py`, `tests/test_arbiter.py`,
  `tests/test_arbiter_cutover.py` (the check actuating a decision),
  `tests/test_policy_journal.py`. All pure: no ADB, no store.

## Combo Rows

`docs/COMBO_ROWS_PLAN.md` (all of it built except the skipped trial and PR 6)
replaced the bomb rules, the suit protocols and the hold modes with one
editable row per situation on the Bombs page: `star`,
`target_ore`, `target_veins` and `other`. `features/policy/combos.py` is the
pure model: a row has an auto-fire bomb, the Transmuter pulse (on or off),
clicks and drones, each optionally changed from a floor (`steps`);
`row_for(claim, facts)` picks the row, `resolve(row, floor, exact)` its parts
on a floor, and `decide(facts, claim, rows, forced, paused)` applies the six
fixed rules (backup bomb, Mega and Infinity by name, unknown stock keeps what
is applied, a guessed floor uses only what is the same on every floor, no
pulse while the slot shows the Transmuter or its stock is short, clicks need
the pulse). The store, the API (`/api/combos`) and the card are described
under the strategy store above. There is no switch and no fallback: the rows
are the only bomb, pulse and suit decision. Tests: `tests/test_combos.py`,
`tests/test_combos_store.py`, `tests/test_combos_api.py`,
`tests/test_combo_cutover.py`, `tests/test_combo_shadow.py`,
`tests/test_combo_worker.py`, `tests/test_dashboard_combos.cjs`.

## Chain, Drone and Mine-hold Tables (phase 4c)

Phase 4c (plan section 7) moved the Chain bomb, the drone pause mode, the
right "Drones Paused" toggle and the mine-hold floor rule into pure tables.
Their answers actuate. The drone suits were a table here too (the suit
protocols of phase 4d); they are the combo row's `drones` now.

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
  charges away from the mine), then the Transmuter-on-auto row (running: it
  does no damage, so paused drones would clear nothing), the floor-Auto row
  (running while the claim climbs or delves, owner 2026-12-20), then
  `drones.pause_below_floor` (paused on an exact floor below it, running
  from it, left alone on a guessed floor; 0 keeps the old always-running
  rule). The away input comes from `core.tapper`'s leave hook through
  `floors.resume_drones_for_leaving`, which asks the table with
  `facts.live(away=True)` and acts only on "running"; guard 6 keeps the
  owner's pause tapping nothing. The fixed look
  guard 5 (`cherry` paused; the right toggle belongs to its row; the owner,
  2026-12-12: "Cherry should always be paused. There is no reason for that
  feature to even exist." It is a constant, not a strategy field, setting or
  dashboard control, and the next active tick re-enforces it). The suits
  are not decided here: the combo row names them (`Decision.suit`), the
  strategy's `drones.switching` turns every suit change off, and a guessed
  floor, the owner's pause and a forced prestige bomb leave them alone.
- **`features/policy/mine_holds.py`**: the one `mine_holds` field. It is
  allowed only with the setting on and an exact floor at or above
  `MINE_HOLDS_MIN_FLOOR` (default 90; the old 0 meant "from
  `BOMB_DESTRUCT_FLOOR`", and the settings migration wrote that floor into a
  file that still had 0). The holds choose no bomb.
  `floors.manage_autofire` publishes it on
  `state.mine_holds_allowed`, with the floor it judged on
  `state.mine_holds_floor`; no shadow or pre-step decision publishes it.
  `features/mine_holds.py` reads only that plus its operational guards
  (lock, waiting workflow, pause, game, rainbow) and denies a hold when
  `state.current_floor` differs from the judged floor.
  Its picture of the mine is a capture of its own per round, or with the
  live setting `MINE_HOLDS_FRAMES` = `shared` (trial, 2026-12-31) the frame
  loop's newest frame (`core.frames.latest`, at most 1 s old); in `own` mode
  the five-minute summary says how often the shared frame was fresh and agreed.
- **One evaluation per floor check** (S5b, 2026-12-31): `_manage_autofire`
  switches the Chain, the toggles and the pause mode from its Decision
  (`floors._decision_controls`), also when no row names a bomb. Without a
  usable Decision the old fallback applies: `_table_fallback` keeps the
  Chain by the strategy's run-floor rule, the pause mode is off, Cherry
  stays paused, the right toggle is left as it is and mine holds are denied.
- **The `floors` modules** (S7, 2026-12-31): `features/floors.py` is the
  floor check and the panel visits; its state is the one object
  `floor_base.S`. `floor_base.py` (state, `_found`, shared constants,
  `on_mine`), `floor_buffs.py` (buff reads), `floor_drones.py` (drone pause
  mode, leave hook), `floor_panel.py` (Floor Select readers), `floor_slot.py`
  (auto-fire slot and charge readers). `tools/floors_state_rewrite.py` and
  `tools/floors_split.py` bring an older branch across.
- **`features/hud_record.py`** (2026-12-31, shadow): the watcher `hud_record`
  keeps a passive record of the auto-fire slot, five bomb counts and the
  drone toggles from the frame loop's frame (every 2 s, at most 6 s old).
  Nothing acts on it; the floor check compares its own slot and counts with
  it and journals differences (stage `hud_record`).
- **`features/bomb_rotation.py`** (2026-12-31): the watcher
  `bomb_rotation_full` (every 30 s, mine frame, bomb panel open) hits when
  Battery, Gem, Cherry or D20 has 7,000 charges and starts
  `bomb_basic_rotation_all`, which keeps its 600 s timer.
- **`features/drone_suits.py`**: `settle(want, blocked)` wears the decision's
  suits at once (owner 2026-12-16: no hold, no interval); only a
  failed visit waits 120 s, repeated failures double to a 30 min cap, suits
  in place are checked again after 30 min. It is the only suit actuator: the
  interim pair switcher and the switches `SUIT_SWITCH` and
  `SUIT_PROTOCOL_ACTUATE` are gone. Two or three slots: the count comes from the
  grid ("Capped!" on
  the other owned tiles = all full, `slots_full`), not from the header. One
  slot changes at a time, a failed equip puts the freed suit back once, and an owned-but-
  locked target is skipped with a notice. The reader is the whole grid
  anchored on the panel's top border (`read_grid`: equipped ring, padlock,
  "Capped!"), so a row-2 suit is never mistaken for a free slot.
- **Strategy rows**: `chain.run_floor`, `chain.default`,
  `chain.always_running`, `drones.switching` and `drones.pause_below_floor`.
  A missing store uses the preset defaults (the drones row 55, owner
  2026-12-12); a migration or an older store seeds explicit old keys
  (`CHAIN_RUN_FLOOR` 0 -> the destruct floor that file saved, else 60, with
  paused above; `GRAINBOW_CHAIN_SUIT` off -> `drones.switching` false;
  `DRONE_PAUSE_BELOW_FLOOR`; `CRAFT_BUY_UPGRADES` false ->
  `chain.always_running`). A saved store value wins over the old settings.
  Since phase 6 the old keys are retired by the migration (hidden from the
  settings form) and the seeding reads them from the raw document, because
  the in-memory normalization drops them before the settings module loads.

## Activity Claims and the Floor Actuator (phases 4a and 4b)

Phase 4a (proposal section 6) asks "who owns the miner?" as seven pure
activities: `prestige` always first, the main activities in the strategy's
order, `climb` always last. The default is `star_park` and `star_follow` (one
row, "Follow stars"), `target_farm`, `delve`, `hold`. Until 2027-01-01 the order
was fixed, with `star_follow` below `target_farm`. (`vein_spend`, which
moved the miner to a vein floor while the Veinmorpher was in excess, went
with the excess rules in PR 5 of `docs/COMBO_ROWS_PLAN.md`.)
`features/policy/activities.py` returns a `Claim(activity, floor, expires,
why)` for each; `arbiter.decide()` runs them on the same beliefs as the
tables, journals the winner as `claim` and the order as `claims`, and picks
the combo row from the winner. An error is journaled as `claim_error` and
never raised. Phase 4b applies the winning claim through
`features/actuators/floor.py`.

- **Order and owner rules**: `activities.ranked(order)` is the sequence and
  `activities.outranking(name, ...)` the claim that beats one activity. A target
  yields its farm floor to whatever ranks above it and claims the miner
  (`floors.target_yield()` asks the claim table; stars first is the owner's
  2026-12-12 rule, "if both apply, star wins" for Always 2027-01-01).
  `features/targets.yield_floor()` clears the
  farm floor while keeping the target armed for the prestige hold, so with Always
  above targets in a run that prestiges, a target that was already armed holds
  the prestige until it is switched off or moved up. A target that yielded
  its floor has no `target_farm` claim; its prestige hold is the separate
  `target_prestige_hold` journal field.
- **Two star buffs**: `floor_buffs.star_buffs_on()` tells the 3x Super Star
  icon (`super`) from the telescope (`spawn`); `state.star_buffs_seen` has a
  time for each and `state.star_buff_seen_ts` the later one. `star_park`, the
  move check in the actuator, the end of a park and the watchers
  `star_buff_start` / `star_buff_over` follow the buffs the strategy goes for
  (`floor_buffs.wanted_buffs()`); the prestige hold, the log and the metric
  follow either.
- **Activity switches are the control**: the claims read
  `Strategy.activities`, not a floor-mode string. Turning `star_follow` off
  removes that claim, and `contracts` never follows stars. The floor modes
  `veinmorph` and `delve_stars` used to follow stars only while the
  Veinmorpher was in excess; they follow stars now, and Deep Delve starts
  whenever its switch is on and the resource bombs are in excess.
  `StrategySwitchClaimTest` drives the real `_step_star_floor`.
- **Floors come from the live pickers**: `floors.pick_sign` over
  `floors.star_priority()` for `star_park` / `star_follow`. The setting
  `STAR_PRIORITY` (owner 2026-12-30; it replaced `STAR_PREFER_ZONE` and
  `STAR_SIGN`) is one ordered list of tags (vein zones, worlds, stars, and
  the orders `cheapest`, `most_left`, `least_level`, `deepest`, `shallowest`):
  an earlier tag decides and a later one chooses among the floors it left;
  [STAR_PRIORITY.md](STAR_PRIORITY.md) has the rule. The activities do not
  parse the tags; the belief carries the list (`cfg["star_priority"]`). The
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
  hunting (PR 1 of `docs/COMBO_ROWS_PLAN.md`). A floor-owning claim (delve,
  contract, prestige) never refreshes; a target or hold claim only while stars rank
  above it and a rule applies now (`floors.stars_wanted_now()`); `climb` is the free-floor
  fallback, not an owner, so a cold start with no signs reads on the first
  pass and claims `star_follow` in `stars` mode, but only while the resolved
  strategy follows stars: while a rule applies now, and ahead of the buff with
  `floors.park_follows()` or `floors.climbs_first()` after the climb floor. Until
  2027-01-01 a strategy with both of those off never read the panel, so its buff
  park had no star floor to go to. This restores live `stars` following to the deepest
  usable star floor on each re-check, buff or not, without tapping over
  another activity.
- **`star_park` is also a label**: in `stars`/`platinize` the claim carries
  `buff_park=False`; it is the priority label that lets a star buff outrank
  target farming, not a park. In the `_buff_only` modes
  (progression/pets/happybot/contracts)
  `buff_park=True` and an existing park holds even when a deeper star floor is
  known. The actuator notes the flag with the applied claim (`features/floor_view.py`, `buff_parked()`); old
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
  until its 45 s expiry, and no next hold starts while a star or
  `target_farm` claim that ranks above `delve` waits (owner C1, 2026-12-12). An armed
  target waits only while `target_farm` is switched on, and a star buff only
  while `star_park` or `star_follow` is (2026-12-28). The floor step advances
  the Deep Delve latch (`floors.delve_on()`) before the snapshot.
  `reconcile()` runs inside the
  `floor_manager` workflow under the action lock, publishes
  `state.floor_claim` / `floor_claim_activity` / `floor_claim_hold`, and
  once the action succeeded, notes the claim as applied in
  `features/floor_view.py` (`state.floor_applied`, `state.floor_star_floor`).
  The questions the rest of the bot asks are views of that one record
  (`star_active()`, `buff_parked()`, `parked_final()`, `parked_floor()`);
  the four flags they replace (`state.star_floor_active`,
  `floors._buff_parked`, `_parked_final`, `_parked_floor`) and the
  actuator's `_sync_legacy` are gone since 2026-12-30 (SIMPLIFY_PLAN S5c).
  The record is memory only, so after a restart nothing is parked until
  the first claim is applied, as before. The actuator still clears
  `target_floor` while another activity holds the floor. The `star_floor` step is now only a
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
- **Conditions**: `delve_active` remains a leaf kind and reads the claim
  (`floor_free` was retired on 2026-12-31: it validates and is never true).
  `delve_active` is the `delve` claim while
  Deep Delve is live and either the claim-owned run (`state.delve_claim_run`)
  or the elapsed contract hold allows it. A refusal logs its reason once
  (`[WF] delve_active: no contract jump (...)`); the Run button does not
  bypass it.
- **Presets**: `config/strategies.py` gains `activities` per preset (until
  store version 9 derived from the transitional `floor_mode`, since then
  plain switches of the preset).
- **Tests**: `tests/test_policy_activities.py` (one per activity, the owner
  priorities, the live picker parity, purity and claim
  memory), `tests/test_activity_order.py` (every order, the star rules, the old
  rank against the new one over every set of switches, the store), `tests/test_floor_actuator.py` (plan, Auto on/off, move, delve
  queue and hold, pause, legacy views, guard); the journal tests carry the
  claim fields.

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
  real game access. The screen readers (number reading from the shipped glyphs,
  floor Auto toggle) and the floor Auto guard: `tests/test_screen_readers.py`
  and `tests/test_floor_auto.py`; editor controls:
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
