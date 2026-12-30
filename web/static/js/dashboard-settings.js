/* ============================================================
   dashboard-settings.js — Settings editor (Obelisk Bot)
   ============================================================ */

let settingsData={};
/* Sections declared in config/registry.py arrive from /api/config/schema:
   {section:{label,note,fields:[{key,kind,min,max,choices,hint,unit,default}]}} */
let settingsSchema={};

const FIELD_HINTS={
  'STAR_CATCHER_ENABLED':'auto-start Stars on bot launch (taps moving zodiac stars on the mine)',
  'STUCK_GUARD_MODE':'off | observe (log [STUCK] + incident bundle, default) | act (also abort the running workflow and return to the mine, never blind taps)',
  'STUCK_GUARD_REPEAT_TAPS':'same named target tapped this many times (2-100) within the window while the screen did not change',
  'STUCK_GUARD_REPEAT_WINDOW_S':'window of the same-target rule (5-3600 s)',
  'STUCK_GUARD_SAME_DIFF':'"screen unchanged" = no cell of an 18x32 grey frame signature changed by this much (0-255)',
  'STUCK_GUARD_LOOP_TAPS':'ALAS click loop: of the last 15 counted taps, one target this often (or two targets half of it each), 4-15',
  'STUCK_GUARD_LOOP_WINDOW_S':'only taps this recent count for the click loop (10-3600 s)',
  'STUCK_GUARD_STEP_REPEATS':'one workflow step entered this many times within 60 s (2-1000)',
  'STUCK_GUARD_STEP_FAILS':'one workflow step aborting its workflow this many times (2-100) ...',
  'STUCK_GUARD_STEP_WINDOW_S':'... within this window (60-86400 s)',
  'STUCK_GUARD_NO_PROGRESS_MIN':'while the bot is running and neither the mine HUD nor a menu a feature is working in seen for this long (1-240 min)',
  'FLIGHT_RECORDER_ENABLED':'keep the last captured frames, inputs and log lines in memory for incident bundles (experiment; off = no cost)',
  'FLIGHT_RECORDER_SECONDS':'how far back the recorder keeps frames, inputs and log lines (5-900 s)',
  'FLIGHT_RECORDER_MAX_FRAMES':'frame limit of the ring buffer (1-1000); the oldest frame is dropped first',
  'FLIGHT_RECORDER_MAX_MB':'PNG data limit of the ring buffer in MiB (1-500); a 900x1600 frame is about 0.1-0.15 MiB',
  'FLIGHT_RECORDER_AUTO_DUMP':'write an incident bundle when a workflow step reports failure and aborts the workflow (at most one per 30 s)',
  'FLIGHT_RECORDER_INCIDENTS_KEEP':'number of bundles kept in temp/incidents/ (1-500); older ones are deleted',
  'NOTICES_SCREEN_REUSE_AGE_S':'maximum game_scr cache age in seconds; follow-ups always capture fresh',
  'NOTICES_TEMPLATE_GLOB':'image-relative frame glob; each frame requires a matching _mask.png',
  'NOTICES_MATCH_THRESHOLD':'minimum score for every masked frame strip, 0-1; higher is stricter',
  'NOTICES_TAP_X':'single dismiss tap X coordinate in screen pixels',
  'NOTICES_TAP_Y':'single dismiss tap Y coordinate in screen pixels',
  'NOTICES_TAP_JITTER_PX':'maximum +/- position jitter; must fit inside the screen',
  'NOTICES_POST_CLICK_DELAY_S':'brief animation settling time before the mandatory fresh recheck',
  'NOTICES_MAX_PER_CYCLE':'maximum taps while holding the action lock, 1-100; then short retry',
  'NOTICES_MAX_ARCHIVE_MB':'storage limit in MiB; stops saving and tapping when full; never deletes unread images',
  'NOTICES_LOG_LEVEL':'FULL = file and WebUI; TXT = file; UI = WebUI only',
  'TAP_HUMANIZE_ENABLED':'vary default tap duration; explicit workflow holds stay exact',
  'TAP_HOLD_MS':'base press duration (0-2000, default 40). 0 or anything under the input backend\'s minimum sends that minimum: 100 ms over adb, 20 ms over gRPC (the game reads touches once per frame, ~17 ms)',
  'TAP_HOLD_VARIANCE_PCT':'bounded +/- duration variation (0-100); values near the base are more frequent',
  'TAP_JITTER_PX':'default +/- position jitter (0-100); feature and workflow jitter settings take precedence',
  'INPUT_METHOD':'adb | grpc. adb (default): every press is an adb input command (~216 ms). grpc: presses, swipes and holds go to the Android Studio emulator over its gRPC API (0.2 ms per event; needs the emulator started with -grpc-use-token and the grpcio package). Key presses stay on adb. After a gRPC failure the bot uses adb until restart. Restart required',
  'INPUT_MIN_GAP_MS':'gRPC input only: least time from one finger lift to the next touch (0-1000, default 40, 0 = off). The game drops a touch that follows another at once; an adb command\'s own start-up already parts two touches, so adb is never paced. A time-critical press queued right behind another input goes out up to this much later. Restart required',
  'EMULATOR_GRPC_DISCOVERY_FILE':'path of the launcher\'s copy of the emulator discovery file (pid_<pid>.ini, holds the gRPC port and token); empty = search the emulator\'s discovery directory. Used only by the grpc methods. Restart required',
  'gem_statistics_enabled':'Gem Statistics tracking + card',
  'screenshot_visible':'show Screenshot card',
  'detect_level_enabled':'auto-start Detect Level feature on bot launch (required by workflow level_* if-conditions)',
  /* detect_level */
  'DETECT_LEVEL_ROI':'x1,y1,x2,y2 search area for digit_*_tpl.png on the base screen',
  'DETECT_LEVEL_THRESHOLD':'0.0-1.0 match score required per digit',
  'DETECT_LEVEL_NMS_MIN_DX_PX':'min horizontal gap between accepted digit centers (prevents stacked matches)',
  'DETECT_LEVEL_LOG_LEVEL':'FULL | TXT | UI',
  'detect_floor_enabled':'auto-start floor tracking on bot launch (required by workflow floor_* if-conditions)',
  /* detect_floor */
  'DETECT_FLOOR_ROI':'x1,y1,x2,y2 play area compared with the floor profiles (avoid HUD, buff column and bomb panel)',
  'DETECT_FLOOR_INTERVAL_S':'seconds between looks at the mine',
  'DETECT_FLOOR_MAX_DIST':'0.0-1.0 histogram distance a floor profile may have and still match',
  'DETECT_FLOOR_MARGIN':'0.0-1.0 how much further the next floor must be for a confident match',
  'DETECT_FLOOR_LEARN':'save a mine sample after every Floor Select read or floor tap (learns profiles in temp/)',
  'DETECT_FLOOR_LOG_LEVEL':'FULL | TXT | UI',
  /* workflows */
  'WF_INTERVAL_VARIANCE_PCT':'global +/- variance applied to each WF interval (per-WF override possible)',
  'WORKFLOWS_TAP_JITTER_PX':'default jitter for tap_roi/tap_xy when step omits it',
  'WORKFLOWS_SCREEN_REUSE_AGE_S':'click_template: reuse wf_scr.png if younger than this (sec)',
  'WORKFLOWS_BUSY_RETRY_S':'retry delay when another feature holds the action lock',
  'WORKFLOWS_MAX_IF_DEPTH':'levels of nested If blocks allowed in a workflow (1 = no If inside an If, 1-6, default 3); checked when workflows are saved or loaded',
  'WORKFLOWS_LOG_LEVEL':'general scheduler log level — FULL | TXT | UI',
  'WORKFLOWS_LOG_LEVEL_STEP':'individual step execution log — FULL | TXT | UI',
  'WORKFLOWS_LOG_LEVEL_BUSY':'postponed/rejected (lock busy) — FULL | TXT | UI',
  /* screenshot capture/viewer */
  'SCREENSHOT_CAPTURE_ATTEMPTS':'full capture attempts per request (1–5); each uses a new Android filename',
  'SCREENSHOT_CAPTURE_METHOD':'exec_out | pull. exec_out (default): the PNG is streamed in one ADB call (measured 0.22 s vs 0.35 s); pull: screencap to the device, pull, delete (the old method). After an exec_out failure the bot uses pull until restart. grpc: raw frame from the Android Studio emulator over gRPC, saved as PNG (~0.04 s; needs the emulator started with -grpc-use-token and the grpcio package); after a gRPC failure the bot uses exec_out until restart',
  'SCREENSHOT_RETRY_DELAY_S':'pause between failed full capture attempts (0–10 sec); ADB reconnect may take longer',
  'SCREENSHOT_LOG_LEVEL':'TXT = file; FULL = file + WebUI; UI = WebUI only',
  'SCREENSHOT_LOG_CACHE_HITS':'verbose cache reuse diagnostics; enable temporarily when investigating problems',
  'SCREENSHOT_VIEWER_FILES':'comma-separated filenames in ./temp/ to check (newest wins)',
  /* running detection */
  'RUNNING_ROI':'x1, y1, x2, y2 search area for game_running.png',
  'RUNNING_MATCH_THRESHOLD':'0.0-1.0 template match score',
  'RUNNING_LOG_LEVEL':'FULL | TXT | UI',
  /* freebies */
  'FREEBIES_GAUGE_TRIGGER':'0.0-1.0 green share of the bottom-right shop button that requests a Store visit (0.75 of a 13-pack bank is about 10 packs)',
  'FREEBIES_CLAIM_ROI':'x1,y1,x2,y2 swipe area for scrolling the Store list',
  'FREEBIES_MATCH_THRESHOLD':'0.0-1.0 template match score',
  'FREEBIES_SCROLL_ATTEMPTS':'max slow scrolls searching the Freebie Pack row',
  'FREEBIES_SCROLL_TO_TOP_COUNT':'fast scrolls used to reach top first',
  'FREEBIES_POST_OPEN_DELAY_S':'minimum wait for the Store page to open (polled, at least 3 s)',
  'FREEBIES_TAP_JITTER_PX':'random +/- pixel jitter on taps',
  'FREEBIES_DIAMONDS_PER_CLAIM':'gems per confirmed claim; used by statistics',
  'FREEBIES_LOG_LEVEL':'general workflow logs — FULL | TXT | UI',
  'FREEBIES_LOG_LEVEL_CLAIMED':'"Freebie Claimed +X Diamonds" line — FULL | TXT | UI',
  'FREEBIES_CLOSE_ROI':'x1,y1,x2,y2 search area for the close button after claim',
  'FREEBIES_CLOSE_TEMPLATE':'close-button template path relative to images/ (default close_menu.png; when it is not found, workflows/menu/close_menu_tpl.png is tried, which matches current game builds)',
  'FREEBIES_POST_CLAIM_DELAY_S':'wait after the claims before searching the close button',
  /* founders */
  'FOUNDERS_MAX_CLAIMS_PER_CYCLE':'maximum Founders taps per cycle (1-100); fresh recheck after every tap; remaining bundles use a short retry',
  'FOUNDERS_DETECT_ROI':'x1,y1,x2,y2 search area for the Founders lootbox',
  'FOUNDERS_TAP_JITTER_PX':'random +/- pixel jitter on Founders taps',
  'FOUNDERS_LOG_LEVEL':'general workflow and detection logs — FULL | TXT | UI',
  'FOUNDERS_LOG_LEVEL_CLICK':'tap event logs — FULL | TXT | UI',
  /* smart craft */
  'SMART_CRAFT_ENABLED':'auto-start Smart Craft on bot launch (requires restart)',
  'SMART_CRAFT_INTERVAL_S':'seconds between Smart Craft cycles',
  'SMART_CRAFT_BUSY_RETRY_S':'retry delay when another feature holds the action lock',
  'SMART_CRAFT_BUY_UPGRADES':'after crafting, tap Buy on each affordable upgrade that costs bars; each purchase is verified on a fresh screenshot; gold-cost upgrades only with SMART_CRAFT_BUY_GOLD_UPGRADES',
  'SMART_CRAFT_MAX_BUYS':'maximum upgrade purchases per cycle (1-200)',
  'SMART_CRAFT_MAX_ROUNDS':'read -> craft -> buy rounds per cycle (1-20); another round runs only while purchases still happen',
  'SMART_CRAFT_FLOOR_TRIPS':'when bars are short only because their ore does not drop on the current floor (World 1 floors 1-20, Tin through VR-Amethyst), move to the lower floor that drops it, switch floor Auto off, and return (Auto restored) after the trip time; turning Smart Craft off also returns',
  'SMART_CRAFT_FLOOR_TRIP_S':'seconds spent mining on the lower floor per trip (60-7200)',
  'SMART_CRAFT_SELL_SURPLUS_ORE':'after buying, lock the ores that buyable bar-cost upgrades still need (plus ores without a known bar), press Sell All twice, then unlock them again; rows you locked yourself stay locked; gold is not spent (drone points are bought only right before a prestige)',
  'SMART_CRAFT_BUY_GOLD_UPGRADES':'also buy upgrades that cost gold (Pickaxe Crit Damage, Free Bomb Chance, ...) after the bar upgrades, whenever their Buy button is lit (affordable); each purchase is verified on a fresh screenshot. Off = Smart Craft never spends gold, so it stays available for drone points before a prestige',
  'SMART_CRAFT_CRAFT_TARGET':'next | all. next (default): per bar type, craft only what the cheapest upgrade still lacking that bar needs, buy it, and craft for the following one in the next round (short cycles, ore stays as ore). all: craft for the sum of every visible upgrade, which usually turns all ore into bars and keeps Smart Craft busy for minutes',
  'SMART_CRAFT_YIELD_PRIORITY':'comma-separated workflow slugs (and lootbug) Smart Craft pauses for as soon as they wait, e.g. obelisk_fight,auto_prestige,lootbug',
  'SMART_CRAFT_YIELD_MIN_WAIT_S':'other waiting workflows (e.g. the bomb rotation) make Smart Craft pause only after they have waited this long (0 = at once, the old behaviour); fewer pauses keep cycles short',
  'EMULATOR_RESTART_ENABLED':'restart BlueStacks (only the instance on the bot ADB port) and relaunch the game when HD-Player has run EMULATOR_RESTART_INTERVAL_H hours or uses EMULATOR_RESTART_MEMORY_GB private memory; waits for the action lock, one retry, switches itself off after a second failure',
  'EMULATOR_RESTART_INTERVAL_H':'restart after HD-Player has run this many hours',
  'EMULATOR_RESTART_MEMORY_GB':'restart when the HD-Player private memory (commit) reaches this many GB',
  'EMULATOR_RESTART_CHECK_S':'seconds between uptime and memory checks (read without the action lock)',
  'EMULATOR_HD_PLAYER_PATH':'full path to BlueStacks HD-Player.exe',
  'EMULATOR_INSTANCE':'BlueStacks instance name (bluestacks.conf: bst.instance.<name>; Pie64 = first instance)',
  'EMULATOR_GAME_PACKAGE':'Android package launched after the restart',
  'EMULATOR_BOOT_TIMEOUT_S':'seconds from starting HD-Player until the game must be seen running',
  'ITEMS_ENABLED':'master switch for items: keep-running buffs, Strawberries, Blue Cow, opening item and relic chests, and the use_items workflow steps (obelisk fight, bombs). Takes the game for a few seconds when something is due',
  'ITEMS_CHECK_INTERVAL_S':'seconds between item checks; the bag is only opened when an item may need using',
  'ITEMS_KEEP_RUNNING':'comma-separated items used whenever their buff is not running (a use adds time, so an early use wastes nothing). Known: apple, bread, drone_juice, banana_coffee, pike, eye_of_newt, rock_cake, juicy_plums, chaos_totem, primal_meat, strawberries, charge_magnet, blue_cow, skill_bit',
  'ITEMS_RESERVE':'keep-running items and Strawberries are used only while more than this many are held',
  'ITEMS_STRAWBERRIES_WHEN_UNCAPPED':'use Strawberries (EXP 3x) whenever not running and the HUD does not show Level Capped',
  'ITEMS_USE_BLUE_COW':'use Blue Cow (2x game speed, 10 min) as soon as one is held',
  'ITEMS_OPEN_CHESTS':'open all item chests (Open All + Confirm) every ITEMS_CHESTS_INTERVAL_S; the yield is logged and saved in item_record.json',
  'ITEMS_OPEN_RELICS':'open all relic chests (Open All, top right) every ITEMS_CHESTS_INTERVAL_S. Reroll (200 gems) is never touched',
  'ITEMS_CHESTS_INTERVAL_S':'seconds between chest and relic openings',
  'ITEMS_COMBINE_SKILL_BITS':'combine 10 Skill Bits into a Skill Point (bag: Use) whenever 10 or more are held; checked every 10 min',
  'ITEMS_SKILL_TREE':'spend Skill Points in the Skill Tree after a combine and every ITEMS_SKILL_TREE_INTERVAL_S: buyable nodes (children of owned ones) top-down, left to right, each when its cost button is lit',
  'ITEMS_SKILL_TREE_INTERVAL_S':'seconds between Skill Tree visits (a visit with 0 points only reads the counter)',
  'ITEMS_SKILL_TREE_DRY_RUN':'only select and log affordable nodes (frames in temp/skill_tree_debug/), never press the cost button',
  'FLOOR_AUTO_GUARD':'keep auto-descend on: when the floor Auto toggle (below the floor button) shows dark red, take the game, confirm on a fresh screenshot and tap it back to green. Works whether Smart Craft is on or off; never during a Smart Craft floor trip or while paused',
  'FLOOR_AUTO_CHECK_INTERVAL_S':'seconds between floor Auto checks; a check only reads the latest screenshot unless Auto is off',
  'SMART_CRAFT_YIELD':'between pages and bars, pause when auto workflows (obelisk fight, bombs, ...) are waiting for the game: close the menu, let them run, then continue with the same scan instead of holding the game for the whole cycle',
  'SMART_CRAFT_WORKSHOP':'also read the permanent Workshop upgrades (Permanent -> Workshop, up to three bar costs per row): their costs join the crafting targets, and after the regular Upgrades are bought every Workshop row whose costs are all met is bought; surplus-ore selling keeps their ores',
  'SMART_CRAFT_USE_5X':'switch the Craft page to 5x before crafting (about five times faster); the game keeps the mode afterwards',
  'SMART_CRAFT_MAX_PRESSES_PER_BAR':'maximum Craft presses per bar type and cycle (1-1000)',
  'SMART_CRAFT_MAX_BATCH':'Craft presses between two verification screenshots (1-100)',
  'SMART_CRAFT_MAX_SCROLL_PAGES':'Upgrades list pages scanned per cycle (0-50)',
  'SMART_CRAFT_SCROLL_PX':'drag distance per list scroll',
  'SMART_CRAFT_SCROLL_MS':'drag duration per list scroll; too short is ignored by the game',
  'SMART_CRAFT_UI_DELAY_S':'wait after navigation taps and craft batches',
  'SMART_CRAFT_SCROLL_SETTLE_S':'wait after a list drag before checking (two equal frames) that the list stands still',
  'SMART_CRAFT_CRAFT_TAP_GAP_S':'gap between Craft presses of one batch; too short shows as "no progress" retries in the log',
  'SMART_CRAFT_TIMING_SCALE':'multiplies the fixed waits (1 = normal, 0.5 = half); each wait is followed by a screen check, so too short shows as retries or skips',
  'SMART_CRAFT_TIMING_LOG':'log how long pages, scrolls and purchases take to show, with a summary per cycle',
  'SMART_CRAFT_LIST_ROI':'x1,y1,x2,y2 scrollable list area on Upgrades and Craft',
  'SMART_CRAFT_ICON_THRESHOLD':'0.0-1.0 match score for bar icons',
  'SMART_CRAFT_BUTTON_THRESHOLD':'0.0-1.0 match score for menu tiles and buttons',
  'SMART_CRAFT_GLYPH_MAX_RATIO':'digit acceptance (0.1-1): nearest/second-nearest distance; lower is stricter, unreadable numbers are skipped',
  'SMART_CRAFT_TAP_JITTER_PX':'random +/- pixel jitter on Smart Craft taps',
  'SMART_CRAFT_LOG_LEVEL':'FULL | TXT | UI',
  /* lootbug */
  'LOOTBUG_DETECT_ROI':'x1,y1,x2,y2 search area for the lootbug',
  'LOOTBUG_MATCH_THRESHOLD':'0.0-1.0 template match score',
  'LOOTBUG_TAP_JITTER_PX':'random +/- pixel jitter on taps',
  'LOOTBUG_BUY_MAX_ATTEMPTS':'maximum Buy screenshot/tap attempts per cycle (1-100); then release the action lock without clicking Close',
  'LOOTBUG_BUY_RETRY_S':'seconds between Buy retries and before fresh post-tap verification; never closes the popup',
  'LOOTBUG_POST_CLICK_DELAY_S':'wait before the first Buy scan after a Lootbug tap or when resuming an open dialog (default 2 seconds)',
  'LOOTBUG_LOG_LEVEL':'general workflow logs — FULL | TXT | UI',
  'LOOTBUG_LOG_LEVEL_DETECT':'template-match outcome logs — FULL | TXT | UI',
  'LOOTBUG_LOG_LEVEL_CLICK':'tap event logs — FULL | TXT | UI',
  'LOOTBUG_LOG_LEVEL_BUSY':'postponed-by-lock logs — FULL | TXT | UI',
  'LOOTBUG_BONUS_TAP_JITTER_PX':'random +/- pixel jitter on buy-box tap',
  'LOOTBUG_BONUS_BUY_TEMPLATE':'buy-box template path relative to images/',
  'LOOTBUG_BONUS_BUY_ROI':'x1,y1,x2,y2 search area for the buy-box template; tap the matched center and verify disappearance',
  'LOOTBUG_LOG_LEVEL_BONUS':'bonus-purchase events — FULL | TXT | UI',
  'LOOTBUG_CLOSE_POPUP':'tap the popup close button (X) when the popup is still open after a verified Buy or after LOOTBUG_BUY_MAX_ATTEMPTS; off = never close (original behaviour)',
  'LOOTBUG_POPUP_CLOSE_TEMPLATE':'popup close-button template path relative to images/',
  'LOOTBUG_BANK_TEMPLATE':'banked-lootbug counter ("All" icon) template path relative to images/; when visible on the mine, tap it twice to loot all banked lootbugs, then Buy Checked as usual',
  'LOOTBUG_BANK_ROI':'x1,y1,x2,y2 search area for the banked-lootbug counter (left HUD column)',
  'LOOTBUG_BANK_THRESHOLD':'0.0-1.0 template match score for the banked-lootbug counter',
  'LOOTBUG_POPUP_CLOSE_ROI':'x1,y1,x2,y2 search area for the popup close button',
  /* scroll */
  'SCROLL_DEFAULT_AREA':'x1, y1, x2, y2 rectangle for scrolls with no area given',
  'SCROLL_DEFAULT_SPEED':'slow | mid | fast',
  'SCROLL_DURATION_SLOW_MS':'drag time for speed=slow',
  'SCROLL_DURATION_MID_MS':'drag time for speed=mid',
  'SCROLL_DURATION_FAST_MS':'drag time for speed=fast',
  'SCROLL_DISTANCE_SLOW_PX':'vertical travel for speed=slow',
  'SCROLL_DISTANCE_MID_PX':'vertical travel for speed=mid',
  'SCROLL_DISTANCE_FAST_PX':'vertical travel for speed=fast',
  'SCROLL_EDGE_PADDING_PX':'safety margin from area edges',
  'SCROLL_LOG_LEVEL':'FULL | TXT | UI',
};

/* Unit suffixes for settings fields */
const FIELD_UNITS={
  'FLIGHT_RECORDER_SECONDS':'s','FLIGHT_RECORDER_MAX_MB':'MiB',
  'STUCK_GUARD_REPEAT_WINDOW_S':'s','STUCK_GUARD_LOOP_WINDOW_S':'s','STUCK_GUARD_STEP_WINDOW_S':'s',
  'STUCK_GUARD_NO_PROGRESS_MIN':'min',
  'TAP_HOLD_MS':'ms', 'TAP_HOLD_VARIANCE_PCT':'%', 'TAP_JITTER_PX':'px', 'INPUT_MIN_GAP_MS':'ms',
  'SCREENSHOT_RETRY_DELAY_S':'s',
  'FOUNDERS_TAP_JITTER_PX':'px',
  'EMULATOR_RESTART_INTERVAL_H':'h','EMULATOR_RESTART_MEMORY_GB':'GB','EMULATOR_RESTART_CHECK_S':'s',
  'EMULATOR_BOOT_TIMEOUT_S':'s',
  /* adb */
  'ADB_CONNECT_TIMEOUT':'s',
  /* timers */
  /* scroll */
  'SCROLL_DURATION_SLOW_MS':'ms','SCROLL_DURATION_MID_MS':'ms','SCROLL_DURATION_FAST_MS':'ms',
  'SCROLL_DISTANCE_SLOW_PX':'px','SCROLL_DISTANCE_MID_PX':'px','SCROLL_DISTANCE_FAST_PX':'px',
  'SCROLL_EDGE_PADDING_PX':'px',
  /* freebies */
  'FREEBIES_POST_OPEN_DELAY_S':'s','FREEBIES_POST_CLAIM_DELAY_S':'s',
  'FREEBIES_TAP_JITTER_PX':'px',
  /* lootbug */
  'LOOTBUG_BONUS_TAP_JITTER_PX':'px','LOOTBUG_BUY_RETRY_S':'s',
  'DETECT_LEVEL_INTERVAL_S':'s','DETECT_LEVEL_CACHE_MAX_AGE_S':'s',
  'DETECT_LEVEL_NMS_MIN_DX_PX':'px',
  'DETECT_FLOOR_INTERVAL_S':'s',
  'LOOTBUG_POST_CLICK_DELAY_S':'s',
  'LOOTBUG_TAP_JITTER_PX':'px',
  /* smart craft */
  'SMART_CRAFT_INTERVAL_S':'s','SMART_CRAFT_BUSY_RETRY_S':'s','SMART_CRAFT_UI_DELAY_S':'s','SMART_CRAFT_SCROLL_SETTLE_S':'s','SMART_CRAFT_CRAFT_TAP_GAP_S':'s',
  'SMART_CRAFT_SCROLL_PX':'px','SMART_CRAFT_SCROLL_MS':'ms','SMART_CRAFT_TAP_JITTER_PX':'px',
  /* workflows */
  'WF_INTERVAL_VARIANCE_PCT':'%',
  'WORKFLOWS_TAP_JITTER_PX':'px',
  'WORKFLOWS_SCREEN_REUSE_AGE_S':'s',
  'WORKFLOWS_BUSY_RETRY_S':'s',
};

/* Descriptions shown below certain sections */
const SECTION_NOTES={
  'star_catcher':'<b>Stars</b>: taps moving zodiac stars on the mine from the shared frame loop (one frame every ~0.43 s). It never takes the action lock (a visible star is never behind a button), so it also runs while workflows run, for example with the bomb panel open. A tap is dropped when another feature sent input since shortly before the triggering frame, and never overlaps another touch. The HUD buttons that reach into the mine are never tapped. Toggle it with the Stars button; auto-start is under Startup Defaults. Settings require a bot restart.',
  'stuck_guard':'<b>Stuck Guard</b> (experiment, after AzurLaneAutoScript): watches named taps, frame signatures, workflow steps and the mine HUD for click loops and stuck screens. Repeated taps of star catching, event collection and hold-and-wiggle are never counted. <b>observe</b> logs <code>[STUCK]</code> and writes an incident bundle once per reason per 10 min; <b>act</b> also aborts the running workflow at its next step and closes pages until the mine shows. Settings require a bot restart.',
  'flight_recorder':'<b>Flight Recorder</b> (experiment): keeps the last captured frames (as captured, no re-encoding), every input sent and the log lines with the calling feature/workflow in memory. <b>Save incident</b> in the header (or a workflow step that aborts its workflow, with AUTO_DUMP) writes them with a state snapshot to <code>temp/incidents/&lt;time&gt;_&lt;reason&gt;/</code>; <code>tools/replay.py</code> replays such frames through a feature function with taps recorded, not sent. Settings require a bot restart.',
  'notices':'<b>Notices</b>: the <code>notice_visible</code> watcher checks a shared frame every 30 seconds. The <code>notices</code> workflow (<b>dismiss_notices</b>) captures fresh workflow frames, saves each notice image before its single dismiss tap, takes the action lock before saving an attempt and rechecks on a fresh frame after the animation delay. It supports multiple masked frame variants; text and icons are ignored. Search ROI defaults to 0,740,390,925 to cover both known frame sizes. Templates use a matching _mask.png. Images persist in temp/notices until acknowledged. An unchanged image is never blindly tapped twice. Test detection uses active settings and the cache, capturing a new screenshot if the cache is missing or stale, without clicking.',
  'tapping':'<b>Humanized Taps</b>: varies the default press duration, keeping most values near the base. Default: 40 ms with +/-30% (28-52 ms); over adb every press is raised to 100 ms, over gRPC to at least 20 ms. Explicit workflow hold durations stay exact when at or above that minimum (shorter ones are raised to it); existing feature-specific position jitter takes precedence over the global default. The switch controls duration variation only. Save and restart the bot to apply. This does not guarantee undetectable automation.',
  'screenshot_capture':'All features capture full-device PNGs using separate Android files per slot and attempt. Only validated complete images replace the local cache. Failed fresh captures return no image, never an old fallback. Logs include request/capture IDs, slot, device, attempt, phase and elapsed time. Settings require a process restart.',
  'screenshot_viewer':'Shows the newest valid PNG from <code>./temp/</code> without taking a new screenshot. Plain slot filenames only, e.g. <code>star_stream_scr.png, wf_scr.png</code>. The viewer can display an older last successful image during capture failures.',
  'adb':'<span style="color:var(--yellow)">\u26A0 DEVICE</span> is the <b>main device</b>. If unreachable, the bot tries <b>ADB_SCAN_PORTS</b> as fallbacks.',
  'startup_defaults':'Controls which features are <b>ON</b> or <b>OFF</b> when the bot starts, and which UI panels are visible. Requires <b>restart</b> to take effect.',
  'scroll':'The game requires a <b>drag</b> gesture (finger stays down). Higher <b>duration</b> = more drag-like. Too short = flick, ignored by the game. <b>SCROLL_DEFAULT_AREA</b> is used when a feature calls <code>scroll()</code> without an explicit area.',
  'running_detection':'Detects if the game is foregrounded by matching <code>game_running.png</code> in ROI. Cached screenshots younger than <b>CACHE_AGE</b>s are reused — no extra ADB pull.',
  'freebies':'<b>Freebies</b>: the <code>freebie_gauge</code> watcher reads the green gauge on the bottom-right shop button every 10 seconds. The <code>freebies</code> workflow triggers on the gauge (5 minute cooldown while it stays high) and on a 3 hour safety timer. It opens the main menu and the <b>Store</b> on fresh workflow frames, finds the <b>Freebie Pack</b> row (scrolling through <b>CLAIM_ROI</b> if needed), reads <b>Banked N/M</b> and claims every banked pack (one tap normally takes all), each claim confirmed by a lower banked count, then closes the menu. <b>GAUGE_TRIGGER</b> sets the gauge level that triggers a visit. The workflow owns timing, its Auto switch and the shared action lock.',
  'founders':'<b>Founders Bundle</b>: the <code>founders_crate</code> watcher checks a shared frame every 10 seconds for the crate colour emblem (and no open menu). The <code>founders</code> workflow claims visible crates on fresh workflow frames, up to <b>MAX_CLAIMS_PER_CYCLE</b> per run, verifies each fresh frame before tapping and queues the urgent bomb rotation after each claim. The workflow owns timing, its Auto switch and the action lock. Only enable it if you own the Founders Bundle.',
  'lootbug':'<b>Lootbug</b>: the <code>lootbug_visible</code> watcher checks a shared frame every 2 seconds for a Lootbug, an open Buy dialog or a banked counter, and skips a rainbow floor while a drone pause mode is set. The <code>lootbug</code> workflow buys the visible Lootbug on fresh workflow frames, verifies the Buy box on fresh screenshots and runs a bounded Buy search up to <b>BUY_MAX_ATTEMPTS</b> attempts. Existing Buy dialogs are resumed; successful buys and exhausted searches close the popup only with <b>CLOSE_POPUP</b>. The workflow owns timing, its Auto switch and the action lock.<br><b>Gem-Bonus selection</b>: disable the workflow, wait for a Lootbug popup, select the bonuses you want in-game, then click <b>Buy</b>. The game remembers your selection. Enable the workflow again afterwards.<br><b>Required in-game setting</b>: enable <b>Remove lootbug gem confirmation</b> so buying requires only one click.',
  'smart_craft':'<b>Smart Craft</b>: opens Upgrades, scrolls through the list and reads each buyable upgrade that costs bars (bar icon + have/need). Per bar type the target is the sum of all needs. On the Craft page it presses that bar\'s Craft button in batches, verifying the bar count with a fresh screenshot after each batch; it stops at the target, when ore runs out, or when a batch shows no progress. Then (optional) it taps Buy on each affordable bar-cost upgrade, verifying every purchase on a fresh screenshot, and closes the menu. The in-game Buy All button (first tap arms it, second tap buys every affordable upgrade) is never tapped. Numbers that cannot be read with certainty are skipped, never guessed. Templates live in <code>images/smart_craft/</code>; layout targets 900x1600 portrait, English UI. Bars are never sold. Auto-start is configured under Startup Defaults. Settings require a bot restart.',
  'workflows':'<b>Workflows</b>: user-defined step sequences (taps, swipes, template clicks). Edit them in the <b>Workflows</b> tab above. Each workflow runs from its watcher and timer triggers or the Run button; Pause stops all automation. Timers get a global variance (set here) plus an optional per-trigger override.',
  'detect_level':'<b>Detect Level</b>: the level watcher reads <b>ROI</b> from the frame loop every 5 s for digit templates in <code>images/level/</code> (digit_0_tpl.png … digit_9_tpl.png), composes 1-3 digits left-to-right into the current level (1-999). Consumed by workflow if-conditions <b>level_eq / level_gte / level_lte</b>. Enable or disable it under Startup Defaults; save and restart to apply.',
  'detect_floor':'<b>Detect Floor</b>: tracks the floor without opening anything. Exact floors come from every Floor Select read, floor tap and prestige; between them a colour histogram of <b>ROI</b> is matched against per-floor profiles (<code>images/floors/profiles.npz</code> plus samples learned in <code>temp/floor_samples/</code>). Consumed by workflow if-conditions <b>floor_eq / floor_gte / floor_lte</b>, which are false while the floor is unknown or stale. Enable or disable it under Startup Defaults; save and restart to apply.',
};

/* Settings tab layout from /api/config/layout (config/registry.py): the tiers shown
   by default and the short Tuning list. Everything else is under the Advanced fold. */
let settingsLayout={default_tiers:['Account','Strategy'],tuning:[]};
/* The owner's choice for the Advanced fold; a search opens it without changing this. */
let advancedOpen=false;

function loadSettings(){
  const json=(url,fallback)=>fetch(url).then(r=>r.ok?r.json():fallback).catch(()=>fallback);
  Promise.all([json('/api/config/schema',{}),json('/api/config/layout',null)]).then(([schema,layout])=>{
    settingsSchema=schema&&typeof schema==='object'?schema:{};
    if(layout&&Array.isArray(layout.tuning)&&Array.isArray(layout.default_tiers))settingsLayout=layout;
    return fetch('/api/config/settings').then(r=>r.json()).then(data=>{settingsData=data;renderSettings(data);loadPendingRestart()});
  }).catch(()=>{});
}

function schemaField(section,key){
  const s=settingsSchema[section];
  return s&&s.fields?s.fields.find(f=>f.key===key):undefined;
}

/* A row: key (tooltip = hint), optional "live" badge, the hint as a second line
   (two lines, tap to read all of it: touch screens have no tooltips), control, unit. */
function cfgLabel(keyHtml,tooltip,hintHtml,live){
  return `<div class="cfg-label" onclick="toggleCfgHint(this)"><span class="cfg-key" title="${tooltip}">${keyHtml}</span>`
    +(live?'<span class="cfg-badge live" title="Applies as soon as it is saved">live</span>':'')
    +(hintHtml?`<span class="cfg-hint">${hintHtml}</span>`:'')+'</div>';
}
function boolInput(id,tooltip,val,meta){
  return `<input class="cfg-val bool" id="${id}" title="${tooltip}" type="text" value="${esc(val)}" data-on="${esc(val)}" readonly inputmode="none" role="switch" aria-checked="${esc(val)}" onclick="toggleBool(this)" ${meta}>`;
}

/* `label` (the Tuning list) replaces the key as the row's name; the key stays
   findable by the search box through data-find. */
function rowOpen(wide,key,label){
  return `<div class="cfg-row${wide?' wide':''}"${label?` data-find="${esc(key)}"`:''}>`;
}

function schemaRow(section,field,val,label){
  const id=`cfg-${section}-${field.key}`;
  const key=field.key,hint=esc(field.hint||key);
  const name=esc(label||key);
  const meta=`data-section="${esc(section)}" data-key="${esc(key)}"`;
  const live=field.restart_required===false;
  if(field.kind==='bool'){
    return `${rowOpen(false,key,label)}${cfgLabel(name,hint,esc(field.hint||''),live)}${boolInput(id,hint,val,meta)}<span class="cfg-unit"></span></div>`;
  }
  if(field.kind==='choice'){
    const opts=field.choices.map(c=>`<option value="${esc(c)}"${c===val?' selected':''}>${esc(c)}</option>`).join('');
    return `${rowOpen(false,key,label)}${cfgLabel(name,hint,esc(field.hint||''),live)}<select class="cfg-val" id="${id}" title="${hint}" ${meta}>${opts}</select><span class="cfg-unit">${esc(field.unit||'')}</span></div>`;
  }
  if(field.kind==='text'){
    return `${rowOpen(true,key,label)}${cfgLabel(name,hint,esc(field.hint||''),live)}<input class="cfg-val" id="${id}" type="text" title="${hint}" value="${esc(val==null?'':val)}" ${meta}><span class="cfg-unit">${esc(field.unit||'')}</span></div>`;
  }
  const range=(field.min!=null||field.max!=null)?` [${field.min!=null?field.min:''}..${field.max!=null?field.max:''}]`:'';
  return `${rowOpen(false,key,label)}${cfgLabel(name,hint,esc(field.hint||'')+esc(range),live)}<input class="cfg-val" id="${id}" type="text" inputmode="decimal" value="${esc(val)}" ${meta}><span class="cfg-unit">${esc(field.unit||'')}</span></div>`;
}

/* One setting's row: from the registry schema when the section has one, else from
   the value's own type (hand-written sections). */
function settingRow(section,key,val,label){
  const field=schemaField(section,key);
  if(field)return schemaRow(section,field,val,label);
  const id=`cfg-${section}-${key}`;
  const unit=FIELD_UNITS[key]||'';
  const hint=FIELD_HINTS[key]||'';
  const tooltip=esc(hint||key);
  const name=label?esc(label):key;
  const meta=`data-section="${section}" data-key="${key}"`;
  if(typeof val==='boolean'){
    return `${rowOpen(false,key,label)}${cfgLabel(name,tooltip,esc(hint),false)}${boolInput(id,tooltip,val,meta)}<span class="cfg-unit"></span></div>`;
  }
  if(Array.isArray(val)){
    return `${rowOpen(true,key,label)}${cfgLabel(name,tooltip,esc(hint),false)}<input class="cfg-val" id="${id}" type="text" value="${esc(val.join(', '))}" ${meta} data-ftype="array"><span class="cfg-unit"></span></div>`;
  }
  const wide=typeof val==='string'&&!/^(FULL|TXT|UI)$/.test(val);
  return `${rowOpen(wide,key,label)}${cfgLabel(name,tooltip,esc(hint),false)}<input class="cfg-val" id="${id}" type="text"${typeof val==='number'?' inputmode="decimal"':''} value="${esc(val)}" ${meta}><span class="cfg-unit">${unit}</span></div>`;
}

function renderSettings(data){
  const c=document.getElementById('cfg-container');
  /* The registry sorts every section into a tier (Account, Strategy, Tuning, System;
     hand-written sections read as System). The default view is the tiers the layout
     names (Account, Strategy) and the short Tuning list; the other tiers, with every
     remaining setting, are under one closed Advanced fold. Each setting has exactly
     one control: a Tuning-list key is left out of its own section. */
  const TIERS=['Account','Strategy','Tuning','System'];
  const shown=settingsLayout.default_tiers||[];
  const isSection=vals=>typeof vals==='object'&&vals!==null;
  const short=(settingsLayout.tuning||[]).filter(t=>t.section!=='strategy'&&isSection(data[t.section])&&t.key in data[t.section]);
  const inShort=new Set(short.map(t=>t.section+'\n'+t.key));
  const groups={};TIERS.forEach(t=>groups[t]=[]);
  const hasLive=section=>!!(settingsSchema[section]&&(settingsSchema[section].fields||[]).some(f=>f.restart_required===false));
  const sections=Object.entries(data).sort((a,b)=>Number(hasLive(b[0]))-Number(hasLive(a[0])));
  let folded=0;
  for(const[section,vals]of sections){
    if(!isSection(vals))continue;
    /* The strategy store (nested rows and overrides) is edited on the Home cards; the
       settings routes ignore it. As text fields it read "[object Object]" and always unsaved. */
    if(section==='strategy')continue;
    const sectionLabel = section==='tapping' ? 'Humanized Taps' : section==='founders' ? 'FOUNDERS BUNDLE' : section==='smart_craft' ? 'Smart Craft' : section==='items' ? 'Items' : section==='emulator' ? 'Emulator Restart' : section==='star_catcher' ? 'Stars' : section==='flight_recorder' ? 'Flight Recorder' : section==='stuck_guard' ? 'Stuck Guard' : section==='notices' ? 'Notices' : section==='startup_defaults' ? 'Startup Defaults' : section;
    const sch=settingsSchema[section];
    const tier=sch&&sch.tier&&groups[sch.tier]?sch.tier:'System';
    /* Registry sections keep the registry's field order (the API sorts keys by name). */
    const order=sch&&sch.fields?sch.fields.map(f=>f.key):[];
    const entries=Object.entries(vals).filter(([key])=>!inShort.has(section+'\n'+key))
      .sort((a,b)=>(order.indexOf(a[0])<0?order.length:order.indexOf(a[0]))-(order.indexOf(b[0])<0?order.length:order.indexOf(b[0])));
    if(!entries.length)continue;         /* every key of the section is on the Tuning list */
    const label=sch?esc(sch.label):sectionLabel;
    const open=tier==='Account'?' open':'';     /* one short section: no tap needed to read it */
    let h=`<div class="cfg-section"><div class="cfg-section-title${open}" onclick="toggleCfgSection(this)">${label}${hasLive(section)?'<span class="cfg-badge live">live</span>':''}</div><div class="cfg-fields${open}">`;
    const note=sch?sch.note:SECTION_NOTES[section];
    if(note){
      h+=`<div class="cfg-note">${note}</div>`;
    }
    for(const[key,val]of entries)h+=settingRow(section,key,val);
    h+='</div></div>';
    groups[tier].push(h);
    if(!shown.includes(tier))folded+=entries.length;
  }
  const tierHtml=tier=>groups[tier].length?`<div class="cfg-tier"><div class="cfg-tier-title">${tier}</div>`+groups[tier].join('')+'</div>':'';
  let html=TIERS.filter(t=>shown.includes(t)).map(tierHtml).join('');
  if(short.length){
    html+='<div class="cfg-tier"><div class="cfg-tier-title">Tuning</div><div class="cfg-section cfg-short"><div class="cfg-fields open">'
      +short.map(t=>settingRow(t.section,t.key,data[t.section][t.key],t.label)).join('')+'</div></div></div>';
  }
  const advanced=TIERS.filter(t=>!shown.includes(t)).map(tierHtml).join('');
  if(advanced){
    html+=`<div class="cfg-advanced${advancedOpen?' open':''}"><button type="button" class="cfg-advanced-title" aria-expanded="${advancedOpen}" onclick="toggleAdvanced()">Advanced<span class="cfg-count">${folded} setting${folded===1?'':'s'}</span></button>`
      +`<div class="cfg-advanced-body"${advancedOpen?'':' hidden'}><div class="cfg-note">Detection areas, thresholds, timings and logging. The defaults suit the supported setup; use the search box to find one by name.</div>${advanced}</div></div>`;
  }
  c.innerHTML=html;
  const search=document.getElementById('cfg-search');
  if(search&&search.value&&typeof filterSettings==='function')filterSettings(search.value);
  markUnsaved();
}

function toggleCfgSection(el){el.classList.toggle('open');el.nextElementSibling.classList.toggle('open')}
function toggleCfgHint(el){el.parentElement.classList.toggle('open')}
function toggleBool(el){
  el.value=el.value==='true'?'false':'true';
  if(el.dataset)el.dataset.on=el.value;
  if(el.setAttribute)el.setAttribute('aria-checked',el.value);
  markUnsaved();                       /* a value set by script fires no input event */
}

/* Show or hide the Advanced fold's content without changing the owner's choice. */
function showAdvanced(open){
  const fold=document.querySelector('#cfg-container .cfg-advanced');
  if(!fold)return;
  fold.classList.toggle('open',open);
  fold.querySelector('.cfg-advanced-title').setAttribute('aria-expanded',String(open));
  fold.querySelector('.cfg-advanced-body').hidden=!open;
}
function toggleAdvanced(){
  const fold=document.querySelector('#cfg-container .cfg-advanced');
  if(!fold)return;
  /* During a search the fold shows its hits; a tap then acts on what is on screen. */
  advancedOpen=fold.querySelector('.cfg-advanced-body').hidden;
  showAdvanced(advancedOpen);
}

/* Search: show only rows whose name, key or hint contains every word; open their
   sections, and the Advanced fold when a hit is inside it. */
function filterSettings(query){
  const words=String(query||'').toLowerCase().split(/\s+/).filter(Boolean);
  const container=document.getElementById('cfg-container');
  let shown=0;
  container.querySelectorAll('.cfg-section').forEach(section=>{
    const title=section.querySelector('.cfg-section-title'), fields=section.querySelector('.cfg-fields');
    const inTitle=!!title&&words.length>0&&words.every(w=>title.textContent.toLowerCase().includes(w));
    let hits=0;
    section.querySelectorAll('.cfg-row').forEach(row=>{
      const text=(row.textContent+' '+(row.dataset.find||'')).toLowerCase();
      const match=!words.length||inTitle||words.every(w=>text.includes(w));
      row.hidden=!match;
      if(match)hits++;
    });
    section.hidden=words.length>0&&!hits;
    const note=section.querySelector('.cfg-note');
    if(note)note.hidden=words.length>0;
    if(title&&words.length){
      /* Remember how the section stood, so clearing the search puts it back. */
      if(!('was' in section.dataset))section.dataset.was=title.classList.contains('open')?'1':'';
      title.classList.toggle('open',hits>0);fields.classList.toggle('open',hits>0);
    }else if(title&&'was' in section.dataset){
      const was=!!section.dataset.was;
      title.classList.toggle('open',was);fields.classList.toggle('open',was);
      delete section.dataset.was;
    }
    shown+=hits;
  });
  container.querySelectorAll('.cfg-tier').forEach(tier=>{
    tier.hidden=words.length>0&&!tier.querySelector('.cfg-section:not([hidden])');
  });
  const fold=container.querySelector('.cfg-advanced');
  if(fold){
    const inside=!!fold.querySelector('.cfg-section:not([hidden])');
    fold.hidden=words.length>0&&!inside;
    const about=fold.querySelector('.cfg-advanced-body>.cfg-note');
    if(about)about.hidden=words.length>0;
    showAdvanced(words.length?inside:advancedOpen);
  }
  let empty=document.getElementById('cfg-empty');
  if(!empty){
    empty=document.createElement('div');empty.id='cfg-empty';empty.className='cfg-empty';
    container.after(empty);
  }
  empty.textContent=shown?'':'No setting matches "'+query+'".';
  empty.hidden=shown>0;
}

/* Typed form values: {section:{key:value}} for every field. */
function collectSettings(){
  const inputs=document.querySelectorAll('#cfg-container .cfg-val');
  const data={};
  inputs.forEach(inp=>{
    const s=inp.dataset.section,k=inp.dataset.key;
    if(!data[s])data[s]={};
    let v=inp.value.trim();
    const original=settingsData[s]?.[k];
    if(inp.dataset.ftype==='array'){
      const numeric=Array.isArray(original)&&typeof original[0]==='number';
      v=v===''?[]:v.split(',').map(x=>numeric?Number(x.trim()):x.trim());
    }else if(typeof original==='boolean')v=(v==='true');
    else if(typeof original==='number')v=v===''?null:Number(v.replace(',','.'));

    data[s][k]=v;
  });
  return data;
}

function sameSetting(a,b){
  if(Array.isArray(a)||Array.isArray(b))return JSON.stringify(a)===JSON.stringify(b);
  if((b===null||b===undefined)&&a==='')return true;
  return a===b;
}

/* Only the fields changed since the form was loaded: a value changed elsewhere
   in the meantime (another browser, Home > Run settings) is never written back. */
function settingsChanges(){
  const all=collectSettings(), changes={};
  for(const[s,vals]of Object.entries(all)){
    for(const[k,v]of Object.entries(vals)){
      if(sameSetting(v,settingsData[s]?.[k]))continue;
      if(!changes[s])changes[s]={};
      changes[s][k]=v;
    }
  }
  return changes;
}

/* Values saved elsewhere (or just now): make the form and its baseline agree. */
function settingsApplied(patch){
  for(const[s,vals]of Object.entries(patch||{})){
    for(const[k,v]of Object.entries(vals)){
      if(settingsData[s])settingsData[s][k]=v;
      const el=typeof document!=='undefined'&&document.getElementById?document.getElementById(`cfg-${s}-${k}`):null;
      if(!el||!el.dataset||el.dataset.key!==k)continue;
      el.value=Array.isArray(v)?v.join(', '):v==null?'':String(v);
      if(typeof v==='boolean'){el.dataset.on=String(v);if(el.setAttribute)el.setAttribute('aria-checked',String(v));}
    }
  }
  markUnsaved();
}

/* Show what is edited but not saved (owner 2026-12-27: an edited row looked applied):
   the row, its section title, the Settings tab and the save bar with the count.
   Uses settingsChanges(), so the marks are exactly what Save would post. */
let unsavedCount=0, savesPending=0;
function markUnsaved(){
  if(typeof document==='undefined'||!document.querySelectorAll||!document.getElementById)return;
  const changes=settingsChanges();
  const count=Object.values(changes).reduce((n,vals)=>n+Object.keys(vals).length,0);
  document.querySelectorAll('#cfg-container .cfg-val').forEach(inp=>{
    const row=inp.closest&&inp.closest('.cfg-row');
    if(row)row.classList.toggle('unsaved',inp.dataset.key in (changes[inp.dataset.section]||{}));
  });
  /* A section, and the Advanced fold around it, say so while an edited row is inside:
     a closed fold must not hide that Save is still owed. */
  for(const group of ['#cfg-container .cfg-section','#cfg-container .cfg-advanced']){
    document.querySelectorAll(group).forEach(section=>{
      if(section.querySelector)section.classList.toggle('has-unsaved',!!section.querySelector('.cfg-row.unsaved'));
    });
  }
  if(document.body&&document.body.classList)document.body.classList.toggle('settings-unsaved',count>0);
  const save=document.getElementById('cfg-save'), discard=document.getElementById('cfg-discard');
  if(save)save.textContent=count?`Save ${count} change${count===1?'':'s'}`:'Save settings';
  if(discard){discard.hidden=!count;discard.disabled=savesPending>0;}
  if(count)setSaveStatus('Not saved yet: the bot still uses the old value'+(count===1?'':'s'));
  else if(unsavedCount)setSaveStatus('');
  unsavedCount=count;
}

/* Put every edited field back to the value the form was loaded with. */
function discardSettings(){
  /* A save in flight still writes what Discard would seem to undo. */
  if(savesPending)return;
  const original={};
  for(const[s,vals]of Object.entries(settingsChanges())){
    original[s]={};
    for(const k of Object.keys(vals))original[s][k]=settingsData[s]?.[k];
  }
  settingsApplied(original);
}

function setSaveStatus(text){
  const el=typeof document!=='undefined'&&document.getElementById?document.getElementById('cfg-save-status'):null;
  if(el)el.textContent=text;
}

function saveSettings(){
  const changes=settingsChanges();
  const count=Object.values(changes).reduce((n,vals)=>n+Object.keys(vals).length,0);
  if(!count){showToast('No changes to save');return;}
  savesPending++;
  markUnsaved();
  const done=()=>{savesPending--;markUnsaved();};
  fetch('/api/config/settings/patch',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(changes)}).then(r=>r.json()).then(r=>{
    if(!r.ok){showToast('Save failed: '+(r.error||''),true);return;}
    settingsApplied(changes);
    const live=(r.live||[]).map(c=>c.key), restart=r.restart||[];
    const parts=[];
    if(live.length)parts.push('Applied now: '+live.join(', '));
    if(restart.length)parts.push('Saved, restart to apply: '+restart.join(', '));
    showToast(parts.join('\n')||'Saved (no value changed)',false,{ms:restart.length?7000:4000});
    setSaveStatus(count+' change'+(count===1?'':'s')+' saved');
    loadPendingRestart();
    if(live.length&&typeof loadRunSettings==='function')loadRunSettings();
  }).catch(e=>showToast('Save error: '+e,true)).then(done);
}

/* Saved settings the running bot has not picked up (they need a restart). */
function loadPendingRestart(){
  if(typeof document==='undefined'||!document.getElementById)return;
  const note=document.getElementById('cfg-restart-note'), text=document.getElementById('cfg-restart-text');
  if(!note||!text||note===text)return;
  fetch('/api/config/pending',{cache:'no-store'}).then(r=>r.json()).then(r=>{
    const keys=(r&&r.restart)||[];
    text.textContent=keys.length?'Saved but not applied yet: '+keys.slice(0,6).join(', ')+(keys.length>6?' and '+(keys.length-6)+' more':'')+'.':'';
    note.hidden=!keys.length;
  }).catch(()=>{});
}

if(typeof document!=='undefined'&&document.addEventListener){
  /* Selects and text fields; the container's rows are re-rendered, the document stays. */
  ['input','change'].forEach(type=>document.addEventListener(type,event=>{
    if(event.target&&event.target.closest&&event.target.closest('#cfg-container'))markUnsaved();
  }));
}
if(typeof window!=='undefined'&&window.addEventListener){
  window.addEventListener('beforeunload',event=>{
    if(unsavedCount){event.preventDefault();event.returnValue='';}
  });
}

if(typeof onViewChange==='function'){
  /* Opening Settings with an untouched form reloads it, so it never shows stale values. */
  onViewChange(view=>{
    if(view!=='settings')return;
    let dirty=false;
    try{dirty=Object.keys(settingsChanges()).length>0;}catch(e){}
    if(dirty)loadPendingRestart();else loadSettings();
  });
}

loadSettings();
