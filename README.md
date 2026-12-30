<p align="center">
  <img src="web/static/images/header-web.png" width="650" alt="IOM:Bot — WebUI">
</p>

# Idle Obelisk Miner Bot

Automate **Idle Obelisk Miner** with Python, ADB and a browser dashboard. Collect Freebies, handle Lootbugs and Founders Bundles, save game notices, and build custom workflows with visual steps and conditions.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?logo=windows&logoColor=white)
![WebUI](https://img.shields.io/badge/WebUI-Flask-000000?logo=flask&logoColor=white)
![Socket.IO](https://img.shields.io/badge/Realtime-Socket.IO-010101?logo=socketdotio&logoColor=white)
![OpenCV](https://img.shields.io/badge/Vision-OpenCV-5C3EE8?logo=opencv&logoColor=white)
![ADB](https://img.shields.io/badge/Input-ADB-3DDC84?logo=android&logoColor=white)
![Resolution](https://img.shields.io/badge/Current%20ROIs-900%20%C3%97%201600-2ea44f)

The bot uses Android screenshots, fixed screen regions and OpenCV template matching. It requires no root, overlay or OCR library. MEmu and MuMu are the primary emulator targets.

## Contents

- [Features](#features)
- [Dashboard tour](#dashboard-tour)
- [Configuration: Settings](#configuration-settings)
- [Configuration: Workflows](#configuration-workflows)
- [Statistics](#statistics)
- [Last Screenshot and Notices](#last-screenshot-and-notices)
- [Requirements](#requirements)
- [Getting started](#getting-started)
- [Saving, reloading and restarting](#saving-reloading-and-restarting)
- [Configuration files and backups](#configuration-files-and-backups)
- [ADB and multiple emulator instances](#adb-and-multiple-emulator-instances)
- [How it works](#how-it-works)
- [Troubleshooting](#troubleshooting)
- [Further documentation](#further-documentation)
- [Limitations and responsible use](#limitations-and-responsible-use)
- [License](#license)

## Features

| Feature | What it does |
| --- | --- |
| **Freebies** | The `freebies` workflow opens the Store through the main menu, finds the Freebie Pack, claims every banked pack (confirmed by the banked count), closes the menu and updates Freebie-Gems statistics. The `freebie_gauge` watcher triggers it when the shop-button gauge is nearly full (5 minute cooldown) and a 3 hour timer covers a missing gauge. |
| **Lootbug** | The `lootbug` workflow buys a Lootbug on fresh frames using the bonus selection remembered by the game. The `lootbug_visible` watcher also sees an open Buy dialog or banked counter; the Buy search is bounded and verifies on fresh screenshots. |
| **Founders Bundle** | The `founders` workflow claims Founders lootboxes detected by the `founders_crate` watcher (by the crate's orange ring and blue straps, with no open menu), verifies on fresh frames and queues the urgent bomb rotation after each claim. Enable only if you own the bundle. |
| **Smart Craft** | Reads which bars the buyable upgrades cost, crafts the missing bars and buys those upgrades, verifying every step on a fresh screenshot. Never sells bars or spends coins. |
| **Core loop (default workflows)** | *Craft All + Buy All* every 5 minutes; *Contracts* unlocks and buys Exp Gain, Prestige Point Gain, vein and game-speed contract upgrades every 5 minutes; *Bomb-Rotation* fires all Gem, Cherry, Battery and D20 bombs (three passes), then Basic, Infinity and Chain every 10 minutes; *Auto-Prestige* prestiges when levelling slows (time since the last level-up above 8% of the run time, which maximises Prestige Points per hour) and then buys the affordable PP upgrades; *Event: Collect Ores* taps the seasonal event's ores (and falling snowflakes) every 2.5 minutes; *Floors* moves to a zodiac floor while Auto-catch runs and keeps the Exp Bomb on auto-fire only on the deepest floor; *Catch moving stars* taps falling stars every 5 seconds; numbers (gems, bomb charges, pickaxe and contract levels) are logged as `[METRIC]` lines. See [docs/AUTOPLAY.md](docs/AUTOPLAY.md). |
| **Notices** | The `notices` workflow saves an image of a supported game notice before its single dismiss tap; the `notice_visible` watcher checks a shared frame every 30 seconds. A persistent inbox provides review and acknowledgement. |
| **Level detection** | Recognizes levels 1–999 from digit templates and supplies level-based workflow conditions. |
| **Workflows** | Runs custom sequences on watcher hits, a timer (with optional variance) or on demand, with image checks, branches and reusable subworkflows. |
| **Workflow editor** | Creates, duplicates, sorts and edits workflows in the browser, with comments, disabled steps, drag-and-drop and searchable template selection. |
| **Gem statistics** | Tracks estimated Freebie-Gems and active time for the session, rolling 24 hours, rolling seven days and all time. |
| **Live dashboard** | Provides feature switches, scan countdowns, workflow controls, log filtering and a last-screenshot viewer, including access from trusted LAN devices. |
| **Input and connection settings** | Configures ADB discovery, fallback ports, drag scrolling, tap duration variation and position jitter. |

Screenshots below show a running local installation. Workflow names, enabled features, counters and settings are examples from that installation, not factory defaults.

## Dashboard tour

![Dashboard with bot status, controls, workflows, live logs, statistics and Notices](images/assets/readme-dashboard.jpg)

The image shows the layout before the 2026-12-10 redesign.

The dashboard is built for a phone first. A top bar shows the run state (**Running**, **Pausing…**, **Paused**, **Game not running** or **Offline**), the level and the floor, with seven views below it: **Home**, **Targets**, **Workflows**, **Log**, **Resources**, **Settings** and **More**. The **Pause** button is docked at the bottom of every view. From 1100 px width Home, Workflows and Log are shown side by side and the pause button moves into the top bar. The chosen view is kept in the URL (`#home`, `#log`, ...), so a home-screen bookmark opens on it.

### Home

The status tiles show game detection, the current action-lock state, the detected level, the tracked floor and the emulator restart worker. A runtime line under the status heading shows what runs now, what is next (or that scheduled work waits for a trigger), and warnings for a capture/input fallback or a stale frame. The floor tile has a progress bar and countdown; the Level tile shows the last detection age in a plain line (its watcher runs every 5 s). **Off** means disabled, **Ready** means due and **Setup** identifies a level-detection setup issue. Tap (or hover) a tile or a workflow row for scan ages and error details. Countdowns reflect actual schedules, including applicable variance and retries.

**Strategy** is the mode the bot runs: a preset (Deep run, Leveling, Prestige runs, Pets, Happy-Bot) and that preset's fields (prestige level, floor mode, activities, buying), each marked when it differs from the preset, with a reset. The bot reads the saved strategy at once, no restart. Switching to a preset that prestiges while the current one does not asks for confirmation. **Run settings** lists the other targets and tuning that change between runs (star zone, Exp Gain target, star floor, bomb excess, mine holds, transmute hold). A change is saved and applied at once; tap a label for its description. **Bombs & drones** edits the four combo rows (Star floor, Target ore, Target veins, Everything else; tap one to open it, tap bombs and drones on or off, and add a change at a floor per setting; Save can be undone) that decide the bomb, pulse mode, clicks and drone suits while the live Tuning switch `COMBO_ROWS_ACTUATE` is on; with it off (the default) the card is read-only and the old rules decide. **Game screen** shows the newest cached screenshot on request.

### Controls

| Control | Effect |
| --- | --- |
| **Freebies workflow** | Its **Auto** switch on the Workflows view enables or pauses the gauge watcher, the 3 hour safety timer and statistics tracking. |
| **Lootbug workflow** | Its **Auto** switch enables or pauses the watcher and the bounded Buy-box flow. The watcher checks a shared frame every 2 seconds without the action lock; the engine takes the lock at the workflow's first input and Smart Craft yields while it waits. |
| **Founders workflow** | Its **Auto** switch enables or pauses the crate watcher and claim flow. |
| **Smart Craft** | Enables (and immediately runs) or pauses Smart Craft; switching OFF cancels a running cycle at the next step. |
| **Notices workflow** | Its **Auto** switch enables or pauses automatic saving and dismissal. The saved inbox remains available while OFF. |
| *(setting)* Emulator restart | With `EMULATOR_RESTART_ENABLED` (Settings -> Emulator Restart, off by default; restart): restarts the BlueStacks instance the bot is connected to when it has run `EMULATOR_RESTART_INTERVAL_H` hours (6) or uses `EMULATOR_RESTART_MEMORY_GB` private memory (40), waiting for the current action first, then relaunches the game. One retry; after a second failure it switches itself off. The dashboard "Emulator" tile shows uptime, memory and the last result. |
| *(setting)* Items | With `ITEMS_ENABLED` (Settings -> Items, off by default; restart): keeps Bread, Drone Juice, Banana Coffee and Eye of Newt running while more than `ITEMS_RESERVE` (2) are held, Strawberries while not Level Capped, Blue Cow at once; opens item chests and relic chests every 30 min (never Reroll) and records counts and chest yields in `item_record.json`; combines 10 Skill Bits into a Skill Point (`ITEMS_COMBINE_SKILL_BITS`). With `ITEMS_SKILL_TREE` it also spends Skill Points in the Skill Tree, top-down and left to right over the nodes that can be bought; `ITEMS_SKILL_TREE_DRY_RUN` (on by default) only logs what it would buy. Workflows can use items with the `use_items` step (obelisk fight, bombs). |
| *(automatic)* Floor Auto guard | When the floor **Auto** toggle (auto-descend) is found off, it is switched back on (`FLOOR_AUTO_GUARD`, on by default; not during Smart Craft floor trips). |
| **Pause** (docked button) | Lets whatever currently drives the game (a workflow or a Smart Craft cycle) finish, then starts nothing new: no workflow (including Freebies, Lootbug, Founders or Notices; queued manual runs wait) or Smart Craft cycle until **Resume**. The button shows *Pausing…* while the last action finishes and *Paused – Resume* afterwards. Level detection keeps reading. Not kept across restarts. |
| **Reload** | Requests application of saved workflow definitions after the current execution finishes. |
| **Restart bot** (More) | Restarts the process to apply saved settings that are not live, and startup defaults. |

The pause button sends an explicit pause or resume, so a double tap or a second browser cannot undo it; it shows *Offline* while the bot cannot be reached. The **Stars** and **Smart Craft** switches are rows of the Workflows list and affect the running session; set their initial states separately in **Settings → Startup Defaults**. **Reload** is on the Workflows view and beside **Save workflows**.

### Workflow panel

One list joins triggered workflows, **Stars** and **Smart Craft**, with on rows before off rows (saved order within each group). Running and queued state changes the badge and border, not the order; the list keeps a stable order while the list is touched and for a short hold after release, and recomputes it when the view opens or rows change. Each workflow row shows its name, trigger line (built from the watchers' own descriptions and the timer), next timer, and the last hit with today's count from the shared hit record. **Auto** controls its watcher and timer triggers, and turning a running workflow's Auto off cancels it. **▶** requests one execution at once, whatever Auto says; it is queued while another workflow runs, and running Prestige, Auto Prestige or turning Auto Prestige on asks for confirmation first. Rows without triggers fold under **On demand**.

A workflow without triggers never starts by itself; it can be run with **▶** or called by another workflow as a helper. **More → Watchers** is the diagnostics list for the shared frame loop: each watcher's description, last hit age, rate, cost and error.

### Log Stream

Open the filter icon, enter a term and press Enter. Click a filter label to switch between inclusion and exclusion, or remove it with its close button. Matching is case-insensitive: any inclusion term may match, while an exclusion term hides matching messages. Filters synchronize between connected browsers.

Scroll up to inspect earlier messages; return to the bottom to resume automatic scrolling. Log routing is configurable: **FULL** writes to both file and dashboard, **TXT** to the file and **UI** to the dashboard.

## Configuration: Settings

Open the **Settings** view. It shows **Account** (what the account has unlocked), the **Strategy** sections (what the plan is) and a short **Tuning** list of the values changed most often. Every other setting (detection areas, thresholds, timings, logging, device and system options) is under one **Advanced** fold, closed until you tap it. Sections open independently. The search box filters by name, key or description across all of them and opens the fold when a match is inside it. Fields provide descriptions and units where available; tap a label to read a long description in full. Fields marked **live** apply as soon as they are saved.

<img src="images/assets/readme-settings.jpg" width="680" alt="Configuration Settings with Freebies expanded">

| Section | What to configure |
| --- | --- |
| **adb** | Preferred device, automatic connection, fallback ports, timeouts and retries. |
| **detect_level** | Detection enablement, digit ROI, interval, threshold and cache age. |
| **detect_floor** | Floor tracking: play-area ROI, look interval, match distance and margin, cache age, sample learning and logging. |
| **FOUNDERS BUNDLE** | Crate ROI, tap jitter, claim limit and logging. The schedule is the `founders_crate` watcher trigger. |
| **Smart Craft** | Interval, purchase switch and limits, pausing for waiting workflows, floor trips and trip time, craft batch size, list scrolling, recognition thresholds and logging. |
| **freebies** | Gauge trigger, Store scroll and close ROIs, close-button template, scrolling, waits, gems per claim and logging. |
| **lootbug** | Detection and Buy ROIs/templates, Buy retry delay and limit, optional popup close, jitter and logging. |
| **Notices** | Masked frame templates, detection ROI, dismiss coordinates, follow-up delay, run limit and archive size limit. |
| **running_detection** | Search ROI, threshold and screenshot reuse for game detection. |
| **screenshot_capture** | Capture attempts, retry delays and diagnostics. |
| **screenshot_viewer** | Candidate PNG filenames in `temp/`; the newest valid matching image is displayed. |
| **scroll** | Default area, speed presets, drag durations, distances and edge padding. |
| **Startup Defaults** | Initial feature states when the process starts. |
| **Humanized Taps** | Default press duration, bounded duration variation and global position jitter. |
| **workflows** | Global variance, tap jitter, screenshot reuse, busy retries and logging. |

Changing a field on the Settings view does nothing until it is saved: edited rows, their section and the Settings tab are marked **not saved**, the save bar shows how many there are, and **Discard** puts them back. (Controls on Home save themselves.) **Save settings** validates and writes only the changed fields to `config/user_settings.json`. Fields marked **live** (the Account, Strategy and Tuning sections listed above) take effect at once; for everything else the view lists what is saved but not applied yet and offers **Restart bot**. Browser refresh and **Reload** do not apply general settings.

ROIs use **`x1, y1, x2, y2`**, in Android screen pixels. Thresholds are match scores from 0 to 1; higher means stricter, not a probability. Timings are seconds unless explicitly marked milliseconds.

### Feature-specific setup

- **Freebies:** the Freebie Pack adds one claim every 10 minutes and banks two. The `freebie_gauge` watcher checks every 10 seconds; the workflow triggers on a high gauge with a 5 minute cooldown and on its 3 hour safety timer. Only claims confirmed by a lower banked count are counted; `FREEBIES_DIAMONDS_PER_CLAIM` is the estimated gem amount per claim used by the statistics. If the shop stays open after a claim (log: `close button NOT found`), set `FREEBIES_CLOSE_TEMPLATE` to `workflows/menu/close_menu_tpl.png` and restart.
- **Lootbug:** while the workflow is OFF, choose your bonuses in the game and confirm with **Buy**. The game remembers that selection. Enable **Remove lootbug gem confirmation** before enabling automation. By default the bot leaves the bonus checkboxes alone; **Settings > Strategy > Lootbug rewards** sets each reward to `ignore`, `check` or `uncheck`, applied before the next Buy that offers it. It verifies Buy-box disappearance on a fresh image after each tap and retries within a limit. By default it never closes the dialog; the optional setting *LOOTBUG_CLOSE_POPUP* taps the dialog's X after a verified Buy or exhausted attempts. If your Lootbug dialog shows a **Free** offer instead of **Buy Checked**, set the Buy template to `Lootbug/lootbug_free.png`.
- **Founders:** the `founders_crate` watcher checks every 10 seconds; the workflow claims up to three visible crates per run by default, rechecks a fresh frame after every tap and queues the urgent bomb rotation after each claim. Its Auto switch and schedule are independent of Lootbug.
- **Smart Craft:** every 600 seconds by default it opens **Upgrades**, reads each buyable upgrade that costs bars (for example *Upgrade Pickaxe 6/35*), crafts the missing bars on the **Craft** page (switching it to 5x) and then taps **Buy** on the upgrades that became affordable, repeating for further levels while purchases still happen (up to three rounds per cycle). Ore left over for less than one 5x press is crafted in 1x. Permanent **Workshop** upgrades are included (on by default): their bar costs are crafted too, and affordable Workshop rows are bought after the regular upgrades. Optional **surplus ore selling** (off by default): ores that no buyable bar-cost upgrade needs are sold with **Sell All** while the needed ores are temporarily locked. Optional **floor trips** (off by default): if bars are short only because their ore does not drop on the current floor, it moves to the lower floor that drops it, switches the floor **Auto** toggle off, and after the trip time returns to the original floor and restores Auto. By default (*SMART_CRAFT_CRAFT_TARGET* = `next`) it crafts per bar type only what the cheapest buyable upgrade needs, buys it, and crafts for the following one in the next round, so a cycle stays short; **Upgrade Pickaxe** is the exception: its bar is crafted first and up to its full need, it is bought before cheaper rows, and floor trips mine its ore first; rows that show **Free!** instead of a cost (for example pickaxe levels made free by a prestige upgrade) are bought as well; `all` crafts for every visible upgrade at once (usually all ore). Numbers it cannot read with certainty are skipped, never guessed; a crafting batch without visible progress stops crafting. Upgrades that cost **gold** are bought only with *SMART_CRAFT_BUY_GOLD_UPGRADES* (off by default, so gold stays for drone points); then every affordable gold upgrade is bought after the bar upgrades. The in-game **Buy All** button is not used. A cycle can take several minutes; with *SMART_CRAFT_YIELD* (on by default) it pauses between pages and bars when auto workflows such as the obelisk fight or bombs are waiting, lets them run and then continues; workflows listed in *SMART_CRAFT_YIELD_PRIORITY* (obelisk fight, auto prestige, Lootbug) get a pause at once, others such as bombs once they have waited *SMART_CRAFT_YIELD_MIN_WAIT_S* (45 s). Supports twelve World 1 bar types (Tin through Demonite, VR-Tin and VR-Amethyst) at 900 × 1600 in English; disable the *upgrades & contracts* / *Craft & upgrades* workflows while it is ON so they do not compete for the menu.
- **Notices:** supported frames are matched without reading their text. The `notice_visible` watcher checks a shared frame every 30 seconds; the workflow saves each notice image under the action lock before its single dismiss tap and rechecks on a fresh frame. Saving must succeed before dismissal. A full archive stops further saves and taps rather than deleting unread images.
- **Humanized Taps:** defaults are 40 ms with ±30% duration variation (28-52 ms) and a 40 ms gap between gRPC touches; a press never goes out shorter than the input backend's minimum (adb 100 ms, gRPC 20 ms). Explicit workflow hold durations remain exact. Feature/step jitter can override global position jitter. Variation does not guarantee undetectable automation.

Under Startup Defaults, `gem_statistics_enabled` controls statistics tracking and its card; `screenshot_visible` controls the screenshot card. Both apply after restart. The level startup switch appears only here. Legacy `detect_level.DETECT_LEVEL_ENABLED` migrates to this switch, preserving its previous effective precedence; saving removes the duplicate field.

## Configuration: Workflows

Select **Workflows** inside Configuration to manage definitions, including helpers without triggers.

<img src="images/assets/readme-workflows.jpg" width="680" alt="Workflow list with duplication, ordering and creation controls">

### Create and edit

1. Enter a name in **new workflow name** and select **+ New Workflow**, or duplicate an existing workflow with **⧉**.
2. Expand its header. Set name, description, **Enabled on Startup** and its triggers: one or more watchers (with optional priority, expiry and cooldown) and at most one timer (every N seconds, optional variance).
3. Add steps, choose templates and enter coordinates, thresholds and waits.
4. Reorder with drag-and-drop or arrows. Add comments and temporarily disable steps with **◎**.
5. Select **Save Workflows**, then **Reload**. Check the reload status before relying on the new definition.

<img src="images/assets/readme-workflow-editor.jpg" width="680" alt="Expanded workflow with metadata, template-click steps and an If branch">

Blank timer variance uses the global setting. A workflow with no triggers runs only on demand (Run click or an explicit feature or workflow request). Older saved definitions are translated when loaded: their interval becomes a timer, definitions once marked inactive or manual-only get no triggers of their own, and shipped watcher triggers are restored. The shipped **Founders**, **Lootbug**, **Freebies** and **Notices** workflows are added back whenever a saved collection lacks them, so the editor shows a "restored if deleted" hint instead of a delete control for those four. Header arrows change workflow order. Both workflows and individual steps have duplicate controls; steps can also be moved between branches.

### Available step types

| Step | Purpose |
| --- | --- |
| **Tap (random in ROI)** | Random point in a rectangle, with repeats, interval, jitter and hold duration. |
| **Tap (fixed XY)** | Specified coordinate, with optional jitter, repeats and hold duration. |
| **Swipe / Scroll** | Drag gesture with area, speed/duration/distance options and repeats. |
| **Click Template** | Image match and tap, with offsets, repeated clicks and press duration. |
| **Click Rotating Template** | Rotated image matching with rotation, masking and downscale options. |
| **Wait (Sleep)** | Configured pause. |
| **Rainbow Floor Check** | Checks color distribution within an ROI for a Rainbow Floor. |
| **Call Workflow** | Runs another workflow inline; failure propagates to the caller. |
| **Hold & Wiggle** | Chained drag movements within an ROI for a configured duration. |
| **If / ElseIf / Else** | Runs the first matching branch, or Else if none matches. |

**Sleep After** adds a delay after a step. Explicit **Hold (ms)** overrides the global duration, including `0` for a plain tap. Keep sequences manageable: a normal workflow holds the shared game-action lock throughout execution, so other features wait.

**Settle** is the read-only alternative to a fixed **Sleep After** on a tap or swipe. Give it one condition as JSON, for example the menu close button or the page row the tap should open, and the engine polls fresh frames until it holds, then continues. It never taps again and never fails the step; **Settle Timeout** is the old sleep it replaces, so a condition that never holds costs the same and a normal page costs one or two frames. Use it on navigation taps; a colour, an animation or a server answer with no template still needs a fixed wait. The built-in definitions use it for the menu closes and page opens, and docs/WORKFLOW_TIMING_AUDIT.md lists the measured waits it replaced.

**Ignore Action Lock** is an advanced exception for tiny, defensively checked workflows. It permits interleaving with feature actions and can disrupt them. It does not interrupt another running workflow.

### Conditions and templates

Conditions test template visibility/absence, compare the detected level (`==`, `>=`, `<=`), or inspect the previous regular step's result. Level conditions require level detection. The editor supports one If-block level, without another If block inside a branch.

For a template-visible condition, a missing match can mean **condition = false (continue)** or **fail workflow (abort)**. For template clicks, **Optional** permits a missing match, not an ADB input failure. A skipped optional match still counts as unsuccessful for a later **Last step** condition.

<img src="images/assets/readme-template-picker.jpg" width="680" alt="Searchable template picker organized by folders beneath images/workflows">

The picker browses `images/workflows/` and supports search. Templates, ROIs and Android resolution must agree. **Use Prev Screenshot** reuses a frame according to the step's capture rules; only use it when that frame still represents the expected screen.

Built-in definitions include bomb rotation, Rainbow Floor bombs, prestige, drone switching and upgrades/contracts. Local definitions replace these defaults, so installations can differ. Review sequences against your current game layout before enabling them.

<details>
<summary>Built-in workflow help</summary>

The information icon beside the list opens a guide to steps, conditions and editor controls.

<img src="images/assets/readme-workflow-guide.jpg" width="680" alt="Built-in Workflows Overview help dialog">

</details>

## Statistics

<img src="images/assets/readme-statistics.jpg" width="680" alt="Freebie-Gems session, 24-hour, seven-day and cumulative statistics">

Statistics estimate Freebie-Gems from successful claim inputs and the configured amount per claim. They do not read the actual game balance or independently confirm rewards.

**Only regular Freebie-Gems are counted; additional "Stonks" bonus gems are excluded.** This feature still has substantial room for improvement and will be revisited in a future update. More complete tracking is challenging without OCR, but there is already an idea for an alternative approach.

| Row or column | Meaning |
| --- | --- |
| **Session** | Gems and active time since process start or statistics reset. |
| **last 24h / last 7 days** | Rolling wall-clock windows with hourly buckets; available after 24 hours / seven days from the period's first activation. |
| **Date / All-Time** | Cumulative totals since the period began, preserved across restarts and pruning of old hourly buckets. |
| **Uptime** | Time while the Freebies workflow Auto switch is on, including searching and waiting. Disabled and offline periods are excluded. |
| **Total** | Estimated gems for the row. |
| **⌀/h** | Click to switch between wall-clock and active-uptime averages. Session always uses active session time. |

Averages require at least one hour of their reference time. Hover an hourglass for availability details. Legacy files may preserve gems while showing unavailable historical All-Time uptime.

**Gem** and **Actions** control panel sections; the information icon opens the guide. **+ add freebie-gem** records one configured claim amount without game input or a cooldown change, and requires the Freebies workflow Auto switch to be on. **Reset all Statistics** clears history and counters.

Freebies Auto OFF pauses uptime and claim recording and shows **Freebies inactive**. Wall-clock windows keep aging. Restart clears session values while preserving saved history.

## Last Screenshot and Notices

### Last Screenshot

Expand the panel and enable **Show newest screenshot** to view an existing cached image. It refreshes every five seconds; clicking it refreshes manually. The viewer does not request a new Android capture.

Configure candidate filenames under **Settings → screenshot_viewer**. An older last successful image may remain available when captures fail, so this viewer alone does not prove the game is still active.

### Notices inbox

<img src="images/assets/readme-notices.jpg" width="680" alt="Notices inbox with scan status, Test detection and an empty unread list">

The inbox shows saved notices, unread count and workflow scan information. This example is empty. When populated, it lists images oldest first: **Enlarge** opens a preview and **Tap to delete** acknowledges and deletes the selected saved image. **Show more** loads further batches.

**Test detection** uses active templates on the frame loop's newest frame when it is fresh enough (within `NOTICES_SCREEN_REUSE_AGE_S`). It never captures, dismisses, archives or enables automation, and reports unavailable while no fresh frame exists. Acknowledging an image also sends no game input.

Images survive browser and bot restarts until acknowledged. They live in `temp/notices/`; cleaning that directory deletes unread images too. An unchanged notice is not blindly archived and tapped repeatedly; visually identical consecutive notices may need manual dismissal.

## Requirements

- **Windows** with Python **3.10+**. Python 3.10–3.13 is the existing setup recommendation. Windows CI runs Python 3.13 by default, and 3.10 and 3.14 only on request (`all_pythons`); this does not imply every interpreter/package combination or real-game setup has been tested.
- **ADB** from the emulator or on `PATH`.
- Idle Obelisk Miner in an Android emulator; primary targets are **MEmu Android 9** and **MuMu Android 12**.
- Packages from [`requirements.txt`](requirements.txt), including Flask, Flask-SocketIO, OpenCV, Pillow and tray integration.
- A modern browser. The Socket.IO client loads from an external CDN.

**Set the game language to English.** Templates depend on the game's visual appearance.

**Current default ROIs target a 900 × 1600 portrait Android screenshot.** Check actual capture dimensions, not just emulator window size or device-profile labels. Landscape 1600 × 900 and other resolutions require matching ROIs/templates; there is no automatic adaptation. Earlier README orientation guidance was inconsistent.

Other devices or renderers may require calibration. The existing setup recommends DirectX for MEmu and Vulkan for MuMu; verify matching quality on your installation.

## Getting started

1. Start the emulator and game in English. Confirm Android capture dimensions and the ADB device address.
2. Put the project in a writable directory. Discovery checks emulator paths, `adb.exe` in the project's parent directory and finally `PATH`.
3. Run `INSTALL-ENVIRONMENT.bat`. It creates a project-local `.venv` and installs `requirements.txt` into that interpreter. Installation errors remain visible. The equivalent command is:

   ```powershell
   py -3 tools/python_environment.py --install
   ```

4. Optionally run `TEST-ENVIRONMENT.bat` to check dependencies and ADB. It prefers the project's `.venv`, otherwise searches Python 3.14 down to 3.10 through `py`, then tries Python 3.10+ on `PATH`. It performs imports, can contact ADB and writes temporary files; it is not a read-only regression test.
5. Run `StartWebUI.vbs` or `StartWebUI.bat` for tray operation. For a console session:

   ```powershell
   .\.venv\Scripts\python.exe main.py
   ```

6. Open **http://localhost:6001**. From another trusted LAN device, open **http://HOST-LAN-IP:6001**, replacing `HOST-LAN-IP` with the bot computer's address. A phone's `localhost` refers to the phone itself.
7. Review Settings, especially ADB, ROIs and Startup Defaults. Save and restart for general settings; review workflow definitions before enabling automation.

The tray menu provides the WebUI, logs, restart and exit. Both launchers prefer the project's `.venv`, independent of global `python`/`pythonw` PATH entries. Existing global installations can still launch without a `.venv`; running the installer makes interpreter selection deterministic. An incomplete `.venv` reports an error rather than silently selecting another Python. No existing settings or workflows are replaced by installation.

Use `StartWebUI.bat 7000` or `.\.venv\Scripts\python.exe main.py 7000` for another WebUI port. Tray links and restarts retain that port. Quit and Restart intentionally terminate the process immediately; the latest uncheckpointed statistics time can be lost.

Starting the process starts the bot backend too. Saved startup defaults and workflows can trigger immediate game actions; the dashboard is not a separate preview-only mode.

### LAN access

The server binds to `0.0.0.0` and restricts clients to local/LAN addresses by default. Allow its port through Windows Firewall on your trusted private network if needed.

There is **no user authentication**: trusted LAN clients can control the bot. HTTP and Socket.IO check origins, including scheme, host and port. Public exposure and reverse proxies need separate access controls. `OBELISKBOT_ALLOW_PUBLIC=1` disables the IP restriction only; it does not add authentication or disable origin checks, and is not required for normal LAN use.

## Saving, reloading and restarting

| Change | Save with | Apply with |
| --- | --- | --- |
| The strategy (Home → Strategy), live targets and priorities (Home → Run settings; Settings: Account, Strategy, Tuning) | Changing the control on Home, or **Save settings** | At once, no restart. |
| Other general settings, ROIs, timing or Startup Defaults | **Save settings** | **Restart bot** (More, or the note under the Save button). |
| Workflow steps, names, ordering or definitions | **Save workflows** | **Reload**, after the running workflow and its subworkflows finish. |
| Runtime feature switches or per-workflow Auto | Dashboard controls | Current session; configure startup behavior separately. |
| Browser display/filter controls | Panel controls | No process restart. |

Validation reports invalid values. Reload distinguishes pending, applied and error states; failure retains the active definitions. Reload preserves runtime flags and counters for surviving slugs, so changing **Enabled on Startup** does not replace current Auto state.

## Configuration files and backups

| File or directory | Purpose |
| --- | --- |
| `config/settings.py` | Central defaults, followed by local overrides at import. |
| `config/user_settings.json` | Local settings saved through the WebUI. |
| `config/config_workflows.py` | Built-in workflows used when the local workflow file is missing. |
| `config/user_workflows.json` | Complete local workflow collection, replacing the defaults, except that a missing `founders`, `lootbug`, `freebies` or `notices` definition is added back when it loads. Switch those off with Auto; deleting them does not last. |
| `gem_statistics.json` | Persistent estimated gems, uptime and rolling buckets. |
| `temp/notices/` | Notice images and dismissal bookkeeping; preserve during temporary-file cleanup. |
| `config/web_secret.json` | Automatically generated per-installation Flask signing key. Keep private. |
| `bot.log` | Rotating application log. |

Tray messages, stdout/stderr and bot messages share this one active log and the same rotation lock. The existing `bot.log.1` and later rotation copies remain available.

Settings/workflow saves use validation and atomic JSON writes. Concurrent browser edits are not merged: the last successful whole-document save wins. Back up settings, workflows, statistics and unread notices before moving installations. JSON files, logs and temporary captures are excluded from Git; committing the source does not back up your local setup.

## ADB and multiple emulator instances

The bot tries **DEVICE**, then **ADB_SCAN_PORTS** if automatic connection is enabled and the preferred address is unavailable. Logs show the selected executable and device. With several instances, verify the selected address before enabling automation. Fallback scanning discovers a connection; it does not coordinate multiple devices.

Use your emulator's ADB executable or an ADB on `PATH` to inspect connections:

```powershell
adb devices
adb connect 127.0.0.1:16384
```

The port is an example; use your instance's actual address. Save and restart after changing the preferred device or fallback ports.

### FAQ: Can I run two emulator instances at the same time?

Yes. Run one bot process per emulator from **separate project directories**, with separate local settings, screenshot caches, statistics and logs. Create each Python environment in its own directory; do not copy an existing `.venv` between locations. Each installation should generate its own `config/web_secret.json`.

For example, assign emulator A to `DEVICE=127.0.0.1:16384` and WebUI port 6001, and emulator B to `DEVICE=127.0.0.1:16416` and WebUI port 6002. These device ports are examples; inspect your actual emulator addresses first.

Set **ADB_AUTO_CONNECT=false** in each copy to disable automatic connection, fallback scanning and device switching. Establish the desired emulator connection externally first, for example with `adb connect ADDRESS`, then start that copy. A fixed DEVICE alone does not disable fallback when automatic connection remains enabled. Start the second dashboard with `StartWebUI.bat 6002` and verify its displayed device before enabling automation.

There is intentionally no global single-instance restriction. Action locks and file locks apply within one process. Starting two copies from the same directory would share files and is not the supported two-emulator setup. During ADB timeouts, dashboard commands may wait for the central watchdog; this dispatch behavior is unchanged.

## How it works

The browser sends HTTP/Socket.IO commands to Flask. `bot_app.py` processes the queue; the frame loop's watch list, the workflow scheduler and Smart Craft use `core/` helpers for screenshots, matching and input.

Game actions normally share a lock to avoid overlapping menu operations. Captures use isolated slots, device-bound ADB commands, PNG validation and atomic publication. Features enforce image-age limits; a failed forced capture does not return an old image as fallback. The browser viewer independently displays an available valid capture.

Template matching searches fixed ROIs, level detection assembles digit templates and Rainbow Floor checks use color distribution. These mechanisms do not adapt automatically to arbitrary resolutions or game languages.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Dashboard cannot connect | Process, host, port, Socket.IO CDN availability and, for LAN clients, the host firewall. |
| Game not detected | Selected device, foreground screen, English language, resolution, detection ROI/template and capture errors. A capture failure can report the game as absent. |
| Workflow Auto on but waiting | Watcher status and logs: action-lock waits, game-detection retries or the trigger schedule may explain it. |
| Lootbug dialog stays open | Remembered selection, confirmation setting, Buy ROI/template and bounded retry logs. By default the bot does not close it; enable *LOOTBUG_CLOSE_POPUP* to tap its X. |
| Manual workflow rejected | Check the rejection toast: an unknown workflow name is refused; a valid click is queued while another workflow or feature holds the action lock. |
| Saved settings unchanged | Save settings; fields not marked **live** also need **Restart bot** (the Settings view lists what is saved but not applied yet). Reload applies workflows only. |
| Workflow edits have no effect | Save Workflows, Reload and check completion/errors. Enabled on Startup is separate from current Auto state; only Auto lets a workflow's triggers fire. |
| Level conditions unavailable | Enable/configure level detection, save and restart; check digit ROI/templates. |
| Statistics grey or unavailable | Turn on the Freebies workflow Auto switch for tracking; averages/windows need sufficient time. Legacy uptime cannot be reconstructed. |
| Old or unavailable screenshot | Enable the viewer; check configured filenames and capture logs. The viewer does not capture a new frame. |
| Smart Craft crafts nothing | Tile tooltip and `[SMART_CRAFT]` logs: unreadable numbers, a Craft/Upgrades count mismatch or missing ore skip a bar on purpose. Check resolution, English UI and that the bar type has an icon in `images/smart_craft/bars/`. |
| Notice saving stops | Archive errors, size limit, captures and supported frame templates. Preserve unread images before cleanup. |

## Further documentation

- [Project context](docs/PROJECT_CONTEXT.md): architecture, feature behavior, known discrepancies and verification.
- [Reliability and LAN access](docs/RELIABILITY.md): action results, validation, reloads and origin checks.
- [Screenshot pipeline](docs/SCREENSHOTS.md): capture slots, cache rules and diagnostics.
- [Statistics](docs/STATISTICS.md): uptime, averages, persistence and migration.
- [Notices](docs/NOTICES.md): masked detection, scheduling, storage and acknowledgement.
- [Autoplay on saturn](docs/AUTOPLAY.md): where this copy runs, the core loop, prestige timing, the game screen map and save recovery.
- [Development notes](docs/DEVELOPMENT_NOTES.md): game facts verified in game, game wiki references, local workflow setup and open items.
- [Change log](docs/CHANGELOG.md): dated changes on this fork and local configuration changes.
- [Notice template guide](tools/CREATE_NOTICE_TEMPLATE.md): creating and sanitizing frame/mask pairs.

## Limitations and responsible use

A successful ADB command confirms input submission, not an in-game reward. Counters and configured gem estimates are not balance measurements. Lootbug's fresh Buy-box disappearance check is not independent reward verification. Real-game behavior depends on timing, layout, templates and the game version.

This unofficial project is not affiliated with the game developer. Use at your own risk and in accordance with the game's rules. Input variation does not guarantee protection from detection or account restrictions.

## License

This project's original software is licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE.md).

Required Notice: Copyright (c) 2026 CookieStealer90

- Private and noncommercial use is permitted under the license, including personal hobby use without any anticipated commercial application.
- You may modify and further develop the source code for purposes permitted by the license.
- You may publish and redistribute modified versions free of charge for noncommercial purposes, subject to the license terms. Free distribution alone does not make a commercial purpose noncommercial.
- Commercial use, sale and commercial marketing are not permitted without separate permission from the rights holder, except where the license expressly treats a use as a permitted purpose (including its Noncommercial Organizations provision).
- When redistributing any part of the software, provide the license terms or their official URL and preserve all required copyright notices, including the Required Notice above.

The license does not require you to publish your source code. This section is a summary; the full [license text](LICENSE.md) governs.

Third-party libraries and services retain their own licenses and terms. Game artwork, screenshots, templates derived from the game and other third-party material remain subject to their respective owners' rights; this project license does not grant rights that the project author does not hold.
