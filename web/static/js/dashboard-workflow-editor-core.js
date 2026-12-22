/* ============================================================
   dashboard-workflow-editor-core.js — State, constants, helpers
   ============================================================
   Part of the workflow-editor split. Loaded BEFORE the companion
   files (-tpl, -if, -render, -dnd, -mutations). All top-level
   `let`/`const` live in the shared script scope and are visible
   to every companion file.

   Reads from /api/config/workflows/full (slug -> wf dict) and
   saves the same shape back. WF dict shape mirrors config_workflows.py.

   Step types:
     tap_roi, tap_xy, swipe, click_template, wait,
     rainbow_check, call_workflow, trigger_workflow, hold_and_wiggle,
     if (block-step with branches + else)

   Step paths (address a step inside a WF):
     "3"                           -> wf.steps[3]
     "3.branches.0.steps.1"        -> wf.steps[3].branches[0].steps[1]
     "3.else_steps.0"              -> wf.steps[3].else_steps[0]
*/

const WFE_HIDE_INACTIVE_KEY = 'wfe.hideInactive';
const WFE_IF_COLLAPSED_KEY = 'wfe.ifCollapsed';
/* Mirrors config_workflows.WORKER_AUTO_SEEDS: load_workflow_definitions puts
   these shipped workflows back whenever user_workflows.json lacks them. */
const WFE_RESTORED_WORKFLOWS = new Set(['founders', 'lootbug', 'freebies', 'notices']);
/* Levels of nested if blocks (settings WORKFLOWS_MAX_IF_DEPTH, loaded with the
   workflows; the server validates the same limit on save). */
let wfeMaxIfDepth = 3;
/* Set by collectWorkflows when a combinator's JSON does not parse; Save refuses. */
let wfeCondJsonError = '';
let wfeData = {}, wfeLoadedData = null, wfeTpls = [], wfeWatchers = [], wfeHideInactive = (()=>{
  try { return localStorage.getItem(WFE_HIDE_INACTIVE_KEY) === '1'; } catch(e) { return false; }
})();
const wfeForcedWrite = new WeakSet();

const STEP_TYPES = [
  {value:'if',              label:'If / ElseIf / Else (block)'},
  {value:'tap_roi',         label:'Tap (random in ROI)'},
  {value:'tap_xy',          label:'Tap (fixed XY)'},
  {value:'tap_while_lit',   label:'Tap a Buy button while lit'},
  {value:'swipe',           label:'Swipe / Scroll'},
  {value:'click_template',  label:'Click Template'},
  {value:'click_rotating',  label:'Click Rotating Template'},
  {value:'wait',            label:'Wait (Sleep)'},
  {value:'wait_stable',     label:'Wait Until Stable (screen stops changing)'},
  {value:'defer',           label:'Defer Next Run'},
  {value:'read_number',     label:'Read Number (store / compare)'},
  {value:'use_items',       label:'Use Items (item bag)'},
  {value:'item_cooldown',   label:'Item Cooldown'},
  {value:'rainbow_check',   label:'Rainbow Floor Check'},
  {value:'call_workflow',   label:'Call Workflow'},
  {value:'trigger_workflow', label:'Trigger Workflow (queue, runs later)'},
  {value:'hold_and_wiggle', label:'Hold & Wiggle (chained swipes)'},
  {value:'event_collect',   label:'Event: Collect Ores'},
  {value:'claim_founders',  label:'Claim Founders (bundle crates)'},
  {value:'buy_lootbug',     label:'Buy Lootbug (visible or Buy dialog)'},
  {value:'claim_freebies',  label:'Claim Freebies (Store Freebie Pack)'},
  {value:'dismiss_notices', label:'Dismiss Notices (save, then dismiss)'},
  {value:'stats_export',    label:'Stats Export (JSON via the emulator clipboard)'},
  {value:'arch_read',       label:'Archaeology Read (stats, upgrades, cards -> temp/archaeology)'},
  {value:'prestige_check',  label:'Prestige Check (run timing)'},
  {value:'mark_prestige',   label:'Mark Prestige (new run)'},
  {value:'floor_auto',      label:'Floor Auto On (auto-descend)'},
  {value:'tap_lit_buttons', label:'Tap Lit Buttons (affordable)'},
  {value:'buy_rows',        label:'Buy Rows (scroll list, buy by label)'},
  {value:'sell_surplus',    label:'Sell Surplus (Sell page: lock all, unlock crafted World 2 ores, Sell All)'},
  {value:'exp_gain',        label:'Exp Gain (Upgrades page: buy Experience Gain to EXP_GAIN_TARGET)'},
  {value:'read_upgrade_rows', label:'Read Upgrade Rows (Upgrades page: row levels from the bottom, temp/upgrade_rows.jsonl)'},
  {value:'read_currency_panel', label:'Read Currencies (HUD cart panel: chests, ores, stars)'},
  {value:'read_metrics',    label:'Read Metrics (gems, bombs, gold, pickaxe)'},
  {value:'exp_autofire',    label:'Auto-Fire Bomb (Plenty/Transmuter, then Exp)'},
  {value:'farm_pulse',      label:'Fire Transmuter + Plenty once (Grainbow)'},
  {value:'grainbow',        label:'Grainbow: mark a paused rainbow floor, then finish'},
  {value:'floor_confirm',   label:'Floor Confirm (Floor Select read when the floor is unknown)'},
  {value:'bomb_chain',      label:'Bomb Chain (Fire All on each bomb, verified selection)'},
  {value:'star_floor',      label:'Star Floor while Auto-catch'},
  {value:'target_upgrade',  label:'Targeted Upgrade (farm bars, then buy one row)'},
  {value:'catch_moving',    label:'Catch Moving (stars, snowflakes)'},
];

// Post-action settle (owner 2026-12-14): after the step's taps, poll fresh
// frames until this condition holds instead of a fixed Sleep After. Read
// only: it never taps again and never fails the step; a timeout continues
// exactly like the old sleep.
const SETTLE_FIELDS = [
  {k:'settle',           label:'Settle (wait for, read only)', type:'cond', hint:'Optional condition as JSON, e.g. {"kind":"template_visible","template":"menu/this_prestige/contracts_tpl","roi":[10,769,890,1400],"threshold":0.9}. After this step\u0027s taps the engine polls fresh frames until it holds, then continues. Blank = no settle.'},
  {k:'settle_timeout_s', label:'Settle Timeout (s)',           type:'num', step:0.1, hint:'Blank = 1 s. The check is read only; on timeout the step continues as after the old Sleep After.'},
];

const STEP_FIELDS = {
  'tap_roi': [
    {k:'roi',              label:'ROI (x1,y1,x2,y2)', type:'roi'},
    {k:'jitter',           label:'Jitter (px)',       type:'num', step:1},
    {k:'count',            label:'Count (repeats)',   type:'num', step:1, hint:'Blank/1 = single tap. Higher = repeat N times with interval.'},
    {k:'count_interval_s', label:'Count Interval (s)',type:'num', step:0.05, hint:'Sleep between repeats when Count > 1.'},
    ...SETTLE_FIELDS,
    {k:'sleep_after',      label:'Sleep After (s)',   type:'num', step:0.05},
  ],
  'tap_while_lit': [
    {k:'x',                label:'X',                 type:'num', step:1},
    {k:'y',                label:'Y',                 type:'num', step:1},
    {k:'jitter',           label:'Jitter (px)',       type:'num', step:1},
    {k:'count',            label:'Max taps',          type:'num', step:1, hint:'Taps only while a fresh frame shows the Buy button lit (bright red); stops at the first dark look.'},
    {k:'count_interval_s', label:'Interval (s)',      type:'num', step:0.05},
    {k:'sleep_after',      label:'Sleep After (s)',   type:'num', step:0.05},
  ],
  'tap_xy': [
    {k:'x',                label:'X',                 type:'num', step:1},
    {k:'y',                label:'Y',                 type:'num', step:1},
    {k:'jitter',           label:'Jitter (px)',       type:'num', step:1},
    {k:'hold_ms',          label:'Hold (ms)',         type:'num', step:50, hint:'Blank = default (~100ms). Set e.g. 5000 for 5s burst-fire / long-press.'},
    {k:'count',            label:'Count (repeats)',   type:'num', step:1, hint:'Blank/1 = single tap. Higher = repeat N times with interval.'},
    {k:'count_interval_s', label:'Count Interval (s)',type:'num', step:0.05, hint:'Sleep between repeats when Count > 1.'},
    {k:'expect',              label:'Expect (verified tap)',          type:'expect', hint:'Optional check that the tap was taken: changed (the screen in Expect ROI changed) or one condition as JSON, e.g. {"kind":"template_visible","template":"menu/this_prestige/contracts_tpl","roi":[10,769,890,1400],"threshold":0.9}. Unmet after Expect Timeout: tap again (click_template re-finds its template) up to Expect Retries times, then the step fails and an incident bundle is saved. Blank = no check.'},
    {k:'expect_roi',          label:'Expect ROI (changed)',           type:'roi', hint:'For Expect = changed: compare only this area (blank = full screen). Use the area the tap should change; the mine animates.'},
    {k:'expect_timeout_s',    label:'Expect Timeout (s)',             type:'num', step:0.1, hint:'Blank = 2 s. Fresh frames are checked about every 0.3 s.'},
    {k:'expect_retries',      label:'Expect Retries',                 type:'num', step:1, hint:'Blank = 1. Extra taps when the expectation is not met (0-5).'},
    ...SETTLE_FIELDS,
    {k:'sleep_after',      label:'Sleep After (s)',   type:'num', step:0.05},
  ],
  'swipe': [
    {k:'direction',        label:'Direction',         type:'select', options:['up','down']},
    {k:'speed',            label:'Speed',             type:'select', options:['slow','mid','fast'], default:'mid'},
    {k:'area',             label:'Area (x1,y1,x2,y2, blank=default)', type:'roi'},
    {k:'duration_ms',      label:'Duration (ms)',     type:'num', step:50, hint:'Blank = use speed preset. Longer duration = longer drag hold => faster inertial scroll in-game.'},
    {k:'distance_px',      label:'Distance (px)',     type:'num', step:10, hint:'Blank = use speed preset. Game scroll velocity scales with drag distance.'},
    {k:'count',            label:'Count (repeats)',   type:'num', step:1, hint:'Blank/1 = single swipe. Higher = repeat N times with interval.'},
    {k:'count_interval_s', label:'Count Interval (s)',type:'num', step:0.05, hint:'Sleep between repeats when Count > 1.'},
    ...SETTLE_FIELDS,
    {k:'sleep_after',      label:'Sleep After (s)',   type:'num', step:0.05},
  ],
  'click_template': [
    {k:'template',            label:'Template (./images/workflows/)', type:'tpl'},
    {k:'roi',                 label:'ROI (x1,y1,x2,y2)',              type:'roi'},
    {k:'threshold',           label:'Threshold',                      type:'num', step:0.01},
    {k:'offset_x',            label:'Offset X',                       type:'num', step:1},
    {k:'offset_y',            label:'Offset Y',                       type:'num', step:1},
    {k:'jitter',              label:'Jitter (px)',                    type:'num', step:1},
    {k:'clicks',              label:'Clicks (repeat)',                type:'num', step:1},
    {k:'click_interval_s',    label:'Click Interval (s)',             type:'num', step:0.05},
    {k:'hold_ms',             label:'Hold (ms)',                      type:'num', step:50, hint:'Blank = default (~100ms). Set e.g. 5000 for 5s burst-fire / long-press. Applied to every click when Clicks > 1.'},
    {k:'optional',            label:'Optional (no fail if missing)',  type:'bool'},
    {k:'use_prev_screenshot', label:'Use Prev Screenshot',            type:'bool'},
    {k:'hold_floor_s',        label:'Hold Floor (s)',                 type:'number', hint:'After the tap: the floor Auto guard leaves floor Auto off this many seconds (contract floor jumps keep the miner on the contract floor).'},
    {k:'verify_selected',     label:'Verify Bomb Selected',           type:'bool', hint:'Bomb panel: after the tap the slot must show the gold selection frame (one more tap, then the step fails), so a following Fire All never fires the previous selection.'},
    {k:'expect',              label:'Expect (verified tap)',          type:'expect', hint:'Optional check that the tap was taken: changed (the screen in Expect ROI changed) or one condition as JSON, e.g. {"kind":"template_visible","template":"menu/this_prestige/contracts_tpl","roi":[10,769,890,1400],"threshold":0.9}. Unmet after Expect Timeout: tap again (click_template re-finds its template) up to Expect Retries times, then the step fails and an incident bundle is saved. Blank = no check.'},
    {k:'expect_roi',          label:'Expect ROI (changed)',           type:'roi', hint:'For Expect = changed: compare only this area (blank = full screen). Use the area the tap should change; the mine animates.'},
    {k:'expect_timeout_s',    label:'Expect Timeout (s)',             type:'num', step:0.1, hint:'Blank = 2 s. Fresh frames are checked about every 0.3 s.'},
    {k:'expect_retries',      label:'Expect Retries',                 type:'num', step:1, hint:'Blank = 1. Extra taps when the expectation is not met (0-5).'},
    ...SETTLE_FIELDS,
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'click_rotating': [
    {k:'template',            label:'Template (./images/workflows/)', type:'tpl'},
    {k:'roi',                 label:'ROI (x1,y1,x2,y2)',              type:'roi'},
    {k:'threshold',           label:'Threshold',                      type:'num', step:0.01},
    {k:'rotations',           label:'Rotations (N evenly over 360°)', type:'num', step:1, hint:'How many rotated copies of the template to test. 24 = 15° steps. Higher = better angle precision but slower first match (cached afterwards).'},
    {k:'mask',                label:'Mask',                           type:'select', options:['circle','none'], hint:'circle = use an inscribed circular mask so only the center disk of the template is matched (recommended for round emblems like star signs — avoids corner artifacts from rotation, expect true-match scores ~0.95+). none = match the full square (fall-back for non-circular templates; uses the same metric as click_template, threshold ~0.8).'},
    {k:'downscale',           label:'Downscale (1=full, 2=half)',     type:'num', step:1, hint:'Pre-scale screen + template by 1/N before matching. 2 = ~10x faster overall and usually still accurate enough. Use 1 if precision suffers on small templates. Cached separately per downscale value.'},
    {k:'offset_x',            label:'Offset X',                       type:'num', step:1},
    {k:'offset_y',            label:'Offset Y',                       type:'num', step:1},
    {k:'jitter',              label:'Jitter (px)',                    type:'num', step:1},
    {k:'clicks',              label:'Clicks (repeat)',                type:'num', step:1},
    {k:'click_interval_s',    label:'Click Interval (s)',             type:'num', step:0.05},
    {k:'hold_ms',             label:'Hold (ms)',                      type:'num', step:50, hint:'Blank = default (~100ms). Applied to every click when Clicks > 1.'},
    {k:'optional',            label:'Optional (no fail if missing)',  type:'bool'},
    {k:'use_prev_screenshot', label:'Use Prev Screenshot',            type:'bool'},
    {k:'log_mode',            label:'Log Mode',                       type:'select', options:['both','hit_only','miss_only','none'], hint:'Which log lines to emit (workflow log_level_step still controls FULL/TXT/UI routing).'},
    ...SETTLE_FIELDS,
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'wait': [
    {k:'seconds',             label:'Seconds',                        type:'num', step:0.1},
  ],
  'wait_stable': [
    {k:'roi',                 label:'ROI (blank = full screen)',      type:'roi'},
    {k:'threshold',           label:'Threshold (mean grey diff)',     type:'num', step:0.1, hint:'Frames count as unchanged when the mean absolute grey difference in the ROI is below this (0-255, blank = 2.0).'},
    {k:'stable_s',            label:'Stable For (s)',                 type:'num', step:0.1, hint:'How long the ROI must stay unchanged (blank = 0.5).'},
    {k:'timeout_s',           label:'Timeout (s)',                    type:'num', step:0.5, hint:'Give up after this many seconds (blank = 5).'},
    {k:'interval_s',          label:'Frame Interval (s)',             type:'num', step:0.05, hint:'Pause between fresh captures (blank = 0.2).'},
    {k:'required',            label:'Required',                       type:'bool', hint:'Yes: a timeout fails the step (and the workflow unless On Error = continue). No: the workflow continues after the timeout.'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'read_number': [
    {k:'roi',                 label:'ROI (x1,y1,x2,y2)',              type:'roi'},
    {k:'key',                 label:'Key',                            type:'text', hint:'Name of the value within this run, e.g. drone_points.'},
    {k:'expect',              label:'Expect',                         type:'select', options:['store','increased','changed'], hint:'store: remember the number. increased/changed: compare with the number stored earlier in the same run; otherwise the step fails.'},
    {k:'optional',            label:'Optional (no fail if missing)',  type:'bool', hint:'A failed read or comparison skips the step (an If "last step failed" can react) instead of aborting.'},
    {k:'use_prev_screenshot', label:'Use Prev Screenshot',            type:'bool'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'use_items': [
    {k:'items',               label:'Items',                          type:'text', hint:'Comma-separated: apple, bread, drone_juice, banana_coffee, pike, eye_of_newt, rock_cake, juicy_plums, chaos_totem, primal_meat, strawberries, charge_magnet, blue_cow, skill_bit. Each is used when held above Reserve and its buff is not running. Needs ITEMS_ENABLED.'},
    {k:'reserve',             label:'Reserve',                        type:'num', step:1, hint:'Keep at least this many of each item (0 = use the last one).'},
    {k:'cooldown_key',        label:'Cooldown Key',                   type:'text', hint:'Optional. An Item Cooldown step with the same key blocks this step for a while.'},
    {k:'ignore_items_enabled', label:'Ignore ITEMS_ENABLED',          type:'bool', hint:'Use the items even while ITEMS_ENABLED is off (for example the Chaos Totem reaction to a Bomb Recharge buff).'},
    {k:'ignore_throttle',     label:'Ignore Item Throttle',           type:'bool', hint:'Skip the per-item wait between bag checks. A running buff is still never reused.'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'stats_export': [
    {k:'optional',            label:'Optional',                       type:'bool', hint:'A failed export (clipboard unavailable, button not found) skips the step instead of failing the workflow.'},
    {k:'max_age_s',           label:'Reuse an Export Younger Than (s)', type:'num', step:60, hint:'For a workflow that needs the export: a usable export (taken after the last prestige) younger than this is shared and the step does not export again. Blank = always export.'},
  ],
  'arch_read': [
    {k:'cards',               label:'Read Cards',                     type:'bool', default:true, hint:'Also open the Cards page and read the four Archaeology cards (default on).'},
    {k:'optional',            label:'Optional',                       type:'bool', hint:'A failed read (nothing saved) skips the step instead of failing the workflow. A partial read is saved with its failures listed.'},
  ],
  'read_currency_panel': [
    {k:'tabs',                label:'Tabs',                           type:'text', hint:'Comma list of the tabs to read: chests (chest, point and vein counts), ores_w1 (World 1 ores: ore and bars), ores_w2 (World 2 ores), stars (Super Stars and the zodiac). Blank = all four. The panel is opened with the cart button and closed with its own X; the rows go to state.currency_panel (/api/state "currency_panel").'},
    {k:'optional',            label:'Optional',                       type:'bool', hint:'A failed read (panel did not open, unknown tab name) skips the step instead of failing the workflow.'},
    {k:'max_age_s',           label:'Reuse a Read Younger Than (s)',  type:'num', step:30, hint:'Shared reads: a tab any workflow (or a target) read within this many seconds is not read again; only the older tabs are. Blank = always read.'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'event_collect': [
    {k:'hold_ms',             label:'Hold per Ore (ms)',              type:'num', step:50, hint:'First press on each occupied slot (hold mode, and the HUD-row slots in path mode); a held finger hits on touch-down and about every 200-250 ms.'},
    {k:'max_holds',           label:'Max Holds per Ore',              type:'num', step:1, hint:'Click mode: the most clicks per ore in a visit. Hold modes: a slot that still shows an ore is held again at once, each hold longer (Hold per Ore x 2, x 3, ...), until it empties or had this many holds in the visit.'},
    {k:'max_hold_ms',         label:'Longest Hold (ms)',              type:'num', step:100, hint:'Cap for the growing repeat holds.'},
    {k:'mode',                label:'Mode',                           type:'select', options:['click','hold','path'], default:'hold', hint:'click: one ordinary tap (Tap Hold and Input Gap settings) on each occupied slot, then a fresh screenshot and another round on what remains; Max Holds per Ore caps the clicks. hold: press each occupied slot for Hold per Ore. path: one finger walks each column over the plain (blue) Baubles in short segments (max 4), resting Dwell per Ore on each; other ores and the slots over HUD controls (rows 1077/1157) get single holds.'},
    {k:'dwell_ms',            label:'Dwell per Ore (ms, path)',       type:'num', step:10, hint:'Path mode: rest per plain Bauble. A held finger hits about every 200-250 ms; 260 broke 4/4 in a live test.'},
    {k:'max_passes',          label:'Max Passes',                     type:'num', step:1, hint:'Fresh-screenshot passes over the occupied slots.'},
    {k:'max_seconds',         label:'Max Seconds',                    type:'num', step:5},
    {k:'arrive_s',            label:'Wait for Fight Page (s)',        type:'num', step:0.5, hint:'Polls fresh frames for the Fight page after the Event tap (closes the "While you were away" summary, taps the Fight tab on another event page). 0 = one check, no wait.'},
    {k:'field_cap',           label:'Max On Field',                   type:'num', step:1, hint:'The event field cap (event stats: Max On Field). This many ores on arrival logs an error: ores were lost, shorten the interval. 0 = no check.'},
    {k:'snowflakes',          label:'Tap Snowflakes',                 type:'bool', default:true, hint:'Tap falling snowflakes between holds. Off once the event auto-collect is at 100% (owner 2026-12-09).'},
    {k:'threshold',           label:'Occupied Threshold',             type:'num', step:0.05, hint:'Share of a slot box that differs from the ground colour, measured per frame (snow and the corrupted pink: occupied 0.49-0.76, empty below 0.15).'},
    {k:'optional',            label:'Optional (no fail if missing)',  type:'bool', hint:'When the event Fight page is not visible, skip instead of aborting.'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'prestige_check': [
    {k:'min_level',           label:'Min Level',                      type:'num', step:1},
    {k:'ratio',               label:'Stall Ratio',                    type:'num', step:0.01, hint:'Due when the time since the last level-up exceeds Ratio x run time (ln 1.084 = 0.081 maximises PP per hour).'},
    {k:'min_run_s',           label:'Min Run (s)',                    type:'num', step:60},
    {k:'min_stall_s',         label:'Min Stall (s)',                  type:'num', step:30, hint:'Never due sooner than this after a level-up (level scans run every 60 s).'},
    {k:'max_stall_s',         label:'Max Stall (s)',                  type:'num', step:60, hint:'Always due after this long without a level-up.'},
    {k:'final_ratio',         label:'Final-Stretch Ratio',            type:'num', step:0.01, hint:'Used instead of Stall Ratio once the final stretch runs (Exp Bomb on auto-fire on the deepest floor, or parked on a star floor). Lower = earlier prestige. Empty = off.'},
    {k:'final_min_stall_s',   label:'Final-Stretch Min Stall (s)',    type:'num', step:30},
  ],
  'sell_surplus': [
    {k:'sleep_after',      label:'Sleep After (s)',   type:'num', step:0.05},
  ],
  'exp_gain': [
    {k:'sleep_after',      label:'Sleep After (s)',   type:'num', step:0.05},
  ],
  'read_upgrade_rows': [
    {k:'frames',           label:'Frames',            type:'num', step:1, hint:'Frames read upwards from the bottom of the list, ~3 rows apart (default 4).'},
    {k:'label',            label:'Label',             type:'text', hint:'Names the reading in temp/upgrade_rows.jsonl and the log (e.g. after_buy_all).'},
    {k:'sleep_after',      label:'Sleep After (s)',   type:'num', step:0.05},
  ],
  'mark_prestige': [
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'floor_auto': [
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'bomb_chain': [
    {k:'bombs',               label:'Bombs (in order)',               type:'text', hint:'Comma list: battery, gem, cherry, d20, basic, mega, infinity, chain. One screenshot finds them all and the Fire All button; the panel must be open in Fire All mode.'},
    {k:'arm_interval_s',      label:'Arm -> Fire (s)',                type:'num', step:0.05, hint:'Between the arming and the firing tap of Fire All (blank = 0.5).'},
    {k:'after_fire_s',        label:'After Fire (s)',                 type:'num', step:0.05, hint:'Pause after each Fire All (blank = 0.1); the next selection is verified anyway.'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'tap_lit_buttons': [
    {k:'roi',                 label:'ROI (x1,y1,x2,y2)',              type:'roi'},
    {k:'max_taps',            label:'Max Taps',                       type:'num', step:1},
    {k:'min_red',             label:'Min Red',                        type:'num', step:5, hint:'Lit buttons are about red 166, unaffordable ones 83.'},
    {k:'wait_s',              label:'Wait after Tap (s)',             type:'num', step:0.1},
    {k:'confirm_roi',         label:'Confirm ROI (balance)',          type:'roi', hint:'Optional: a balance display (e.g. the PP counter 730,180,898,220 on the Prestige page). Buying continues while it changes; two taps without a change stop the step.'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'buy_rows': [
    {k:'templates',           label:'Row Label Templates',            type:'text', hint:'Comma-separated templates under ./images/workflows/, in on-screen order (top first). A plain entry is bought up (tapped while lit, Buy 1 mode); an entry ending in @unlock gets one level, only while the row below it is still locked.'},
    {k:'locked_template',     label:'Locked Row Template',            type:'tpl', hint:'Shown instead of the buy button on a locked row (e.g. "Need 1 of Previous Upgrade").'},
    {k:'max_taps_per_row',    label:'Max Taps per Row',               type:'num', step:1},
    {k:'roi',                 label:'List ROI (x1,y1,x2,y2)',         type:'roi'},
    {k:'button_x1',           label:'Button X1',                      type:'num', step:1},
    {k:'button_x2',           label:'Button X2',                      type:'num', step:1},
    {k:'threshold',           label:'Threshold',                      type:'num', step:0.01},
    {k:'min_red',             label:'Min Red',                        type:'num', step:5, hint:'Lit buttons are about red 166, unaffordable ones 83.'},
    {k:'max_scrolls',         label:'Max Scrolls',                    type:'num', step:1},
    {k:'area',                label:'Scroll Area (x1,y1,x2,y2)',      type:'roi', hint:'Drag here; keep it in the margin so a drag never ends on a button.'},
    {k:'distance_px',         label:'Scroll Distance (px)',           type:'num', step:10},
    {k:'duration_ms',         label:'Scroll Duration (ms)',           type:'num', step:50},
    {k:'wait_s',              label:'Wait after Tap (s)',             type:'num', step:0.1},
    {k:'hidden_maxed',        label:'Maxed Rows May Be Hidden',       type:'bool', hint:'A row missing while a later row is shown counts as maxed (the game can hide maxed upgrades); at the end of the list the rest count as maxed too.'},
    {k:'strict_order',        label:'Strict Priority',                type:'bool', hint:'Stop at the first row that cannot be bought yet (locked or unaffordable, not maxed), so rows further down do not spend the balance first.'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'exp_autofire': [
    {k:'exp_floor_tiers',     label:'Exp Bomb Floor Tiers',           type:'text', hint:'charges:floor pairs, e.g. 0:38 or 0:38,300:19,excess:1 (excess = the Bomb stock levels setting stocks.excess; that tier stays on until stocks.excess - stocks.band) = with fewer than 300 Exp charges fire only from floor 38, with 300+ from floor 19, with 900+ anywhere. Keeps firing until 200 below the tier. Otherwise Plenty/Transmuter (off while parked on a star floor).'},
    {k:'resource_bombs',      label:'Use Plenty/Transmuter',          type:'bool', default:true, hint:'Off: never put Bomb of Plenty or Transmuter on auto-fire (bank their charges for targeted upgrades); the Exp Bomb rule is unchanged. Charges keep through a prestige.'},
    {k:'resource_min',        label:'Resource Bomb Min Charges',      type:'text', hint:'Blank: Plenty/Transmuter fire whenever the Exp Bomb is not wanted. "excess": from the Bomb stock levels setting stocks.excess (off below stocks.excess - stocks.band). A number: from that many charges (off stocks.band below it). Never while a targeted upgrade saves them (target_upgrade on with a purchase still to make).'},
    {k:'bomb',                label:'Force Bomb',                     type:'text', hint:'Blank: the policy picks. exp / plenty / transmuter / veinmorph: put that bomb on auto-fire. before_prestige: the strategy\'s prestige bomb (buy.prestige_bomb, Transmuter or Plenty).'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'floor_confirm': [
    {k:'min_stale_s',         label:'Min Unknown (s)',                type:'num', step:1, hint:'Open Floor Select only when the tracked floor has been unknown or stale this long (default 60). Nothing happens while the floor is known.'},
  ],
  'farm_pulse': [
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'target_upgrade': [
    {k:'name',                label:'Target Name',                    type:'text', hint:'Purchases are counted under this name in temp/targets.json; use a new name for the next target.'},
    {k:'page',                label:'Page',                           type:'select', options:['workshop','construct_research','construct_statues','construct_platinize','construct_monuments','challenge','upgrades','stargazing_upgrades'], hint:'upgrades: a run upgrade on the Upgrades page (World 2 rows): progress is the level read from the page, set row/level, gold is implicit. It resets each run; arms once the deepest floor reaches arm_floor and farms its bar. stargazing_upgrades: a row on Stargazing -> Upgrades (row_template, veins).'},
    {k:'row',                 label:'Upgrade Row (library name)',     type:'text', hint:'page upgrades: the upgrade_rows library name, e.g. w2_triple_contract; the crop must exist in images/workflows/menu/this_prestige/upgrades/rows/ or the target waits and never arms.'},
    {k:'level',               label:'Wanted Level',                   type:'num', step:1, hint:'page upgrades: done when the row level box reads >= this. A hidden row completes the target only when this wanted level reaches the row\'s known cap (highest cap read this run or KNOWN_CAPS), after it was read at level - 1; an unknown cap or lower target never completes from a missing row. Replaces Purchases Wanted.'},
    {k:'arm_floor',           label:'Arm Floor (deepest)',            type:'num', step:1, hint:'page upgrades: arm only once the run\'s deepest floor is >= this (optional); arm_floor 72 waits for floor 72.'},
    {k:'skip_unreached',      label:'Skip While Farm Floor Unreached', type:'bool', hint:'page upgrades: when the floor for the cost is not reached yet, release the arm and let the next target farm (looks again after Page Check Every) instead of holding the queue while climbing.'},
    {k:'farm_floor',          label:'Farm Floor Override',            type:'num', step:1, hint:'page upgrades: farm this floor instead of ore_map\'s best floor for the bar cost (optional). E.g. 70 for the Cyrogem cost of Rainbow Vein Chance, because floor 71 drops Pinnaclite (game speed -25%).'},
    {k:'row_template',        label:'Row Label Template',             type:'text', hint:'Template of the row label (images/...), e.g. workflows/targets/workshop_transmuter_bomb_multi_tpl'},
    {k:'costs',               label:'Bar per Cost (in row order)',    type:'text', hint:'Ore/bar names as on the wiki Floors page, comma separated, "-" for a cost that is not a bar (veins, gems: the target waits until it is met). E.g. Beepboopium,Radion-73,Cranium'},
    {k:'purchases',           label:'Purchases Wanted',               type:'num', step:1},
    {k:'min_charges',         label:'Min Plenty+Transmuter Charges',  type:'num', step:50, hint:'Bank this many charges before arming (prestige is held from then on until the row is bought). Owner: about 1700 (cap 1061 per bomb); running out makes farming slow.'},
    {k:'check_every_s',       label:'Page Check Every (s)',           type:'num', step:30},
    {k:'veins',               label:'Vein Zones of the First Costs',  type:'text', hint:'The vein zone of each vein cost, in row order: one zone (Gild Statue, zone unlocks: the first cost) or a comma list (World 3 Monument: Valley,Jungle,Volcano). Zones: Stone, Magma, Virtual, Space, Cloud, Atomic, Deepsea, Beach, Valley, Jungle, Volcano. Short veins are farmed on the zone\'s last floor (Virtual = 24) with the Veinmorpher, and star following prefers that zone. Owner 2026-12-19: the target farms the LAST missing resource of its cost list (bars and veins), one at a time. Stone/Magma: no known floor range, waits.'},
    {k:'veins_by_level',      label:'Vein Zone per Next Level',       type:'text', hint:'Optional: when the vein cost changes zone by level, "next level:zone" pairs, e.g. 11:Jungle,12:Volcano. The level comes from the Stats Export Key (plus purchases since); Vein Zones is the fallback.'},
    {k:'export_key',          label:'Stats Export Key (done)',        type:'text', hint:'Optional: a key of the stats export (temp/stats_export/latest.json "stats"), "name" or "name[index]", that counts this purchase. With Done At, the target counts as bought once the export reads at least that, without opening the page (a purchase made by hand is picked up). Only for keys whose meaning was checked, e.g. vein_researched_array (zone vein research bought: 10 after Jungle).'},
    {k:'export_done_at',      label:'Stats Export Done At',           type:'num', step:1, hint:'The export value that means bought (e.g. 11 for Unlock Volcano Zone Veins).'},
    {k:'export_max_age_s',    label:'Export On Demand Older Than (s)', type:'num', step:60, hint:'With a Stats Export Key: when the usable export is older than this (or from before the last prestige), the target runs the stats export itself (on the mine, holding the action lock) before judging done. Blank/0 = only the scheduled exports.'},
    {k:'label_dy',            label:'Label Offset (px)',              type:'num', step:1, hint:'Moves the row anchor from the label template to where a one-line label sits; a two-line Workshop label with the template on its first line needs +20.'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'star_floor': [
    {k:'prefer_floors',       label:'Preferred Star Floors',          type:'text', hint:'e.g. 19-24 (the Virtual zone): a star floor in this range is chosen first, else the deepest.'},
    {k:'min_sign_floor',      label:'Min Star Floor (climb)',         type:'num', step:1, hint:'after_world1 mode: during the climb, park only on a star floor at least this deep (until the buff ends).'},
    {k:'mode',                label:'Mode (legacy)',                   type:'select', options:['immediate','after_world1','buff_only','always','off','setting'], hint:'Legacy: the floor claim determines the floor. The field is kept so saved workflows stay valid; its mode values do not control the executor.'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'catch_moving': [
    {k:'kind',                label:'Kind',                           type:'select', options:['stars','flakes'], hint:'stars: mine only (HUD visible); flakes: an event tab. Three frames 0.25 s apart; taps blobs moving steadily.'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'read_metrics': [
    {k:'kind',                label:'Kind',                           type:'select', options:['gems','bombs','gold','pickaxe'], hint:'gems: HUD gem count; bombs: charge counts (bomb panel open); gold: HUD gold balance (label after_sell also records gold_from_sell); pickaxe: Upgrade Pickaxe level (Upgrades page at the top). Logged as [METRIC] and saved to temp/metrics.csv.'},
    {k:'label',               label:'Label',                          type:'text', hint:'Optional; gems only. "before_bombs" / "after_bombs" also record the gems the bombs produced.'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'item_cooldown': [
    {k:'key',                 label:'Key',                            type:'text', hint:'Cooldown key of the Use Items steps to block.'},
    {k:'seconds',             label:'Seconds',                        type:'num', step:60},
  ],
  'defer': [
    {k:'seconds',             label:'Seconds',                        type:'num', step:10, hint:'The next automatic run of this workflow (the top-level one, also from a called helper) is not before now + Seconds. The current run continues.'},
  ],
  'rainbow_check': [
    {k:'roi',                    label:'ROI (x1,y1,x2,y2)',           type:'roi'},
    {k:'sat_min',                label:'Saturation Min (0..255)',     type:'num', step:1},
    {k:'val_min',                label:'Value Min (0..255)',          type:'num', step:1},
    {k:'min_sat_pixels',         label:'Min Saturated Pixels',        type:'num', step:100},
    {k:'min_hue_buckets',        label:'Min Active Hue Buckets',      type:'num', step:1},
    {k:'min_pixels_per_bucket',  label:'Min Pixels / Bucket',         type:'num', step:10},
    {k:'hue_buckets',            label:'Hue Buckets (total)',         type:'num', step:1},
    {k:'min_hue_entropy',        label:'Min Hue Entropy (0..log2 N)', type:'num', step:0.05},
    {k:'optional',               label:'Optional (no abort if miss)', type:'bool'},
    {k:'use_prev_screenshot',    label:'Use Prev Screenshot',         type:'bool'},
    {k:'sleep_after',            label:'Sleep After (s)',             type:'num', step:0.05},
  ],
  'call_workflow': [
    {k:'target',              label:'Target Workflow',                type:'wf'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'trigger_workflow': [
    {k:'target',              label:'Target Workflow',                type:'wf', hint:'Queue this workflow on the trigger queue instead of running it inline (Call Workflow). It runs after the current workflow and before any further due one, retried while the action lock is busy or the game is not running. A trigger for a target that is already queued is dropped; one for a running target queues one further run. No data is passed: the target must check the screen itself. Trigger cycles are rejected on save.'},
    {k:'priority',            label:'Priority',                       type:'select', options:['normal','urgent'], hint:'normal: runs after the workflow in progress. urgent: in addition Smart Craft pauses for it at once, like for the workflows in SMART_CRAFT_YIELD_PRIORITY.'},
    {k:'expires_s',           label:'Expires After (s)',              type:'num', step:10, hint:'Drop the run when it could not start within this many seconds (blank = 600). Time in "Pause after current" does not count.'},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  'hold_and_wiggle': [
    {k:'roi',                 label:'ROI (x1,y1,x2,y2)',              type:'roi'},
    {k:'duration_s',          label:'Duration (s)',                   type:'num', step:0.1},
    {k:'step_ms',             label:'Step Duration (ms)',             type:'num', step:10},
    {k:'max_step_px',         label:'Max Step Size (px)',             type:'num', step:5},
    {k:'sleep_after',         label:'Sleep After (s)',                type:'num', step:0.05},
  ],
  /* 'if' is rendered separately (block-step) */
};

const WF_META_FIELDS = [
  {k:'name',                  label:'Name',                  type:'text'},
  {k:'description',           label:'Description',           type:'text'},
  {k:'enabled_default',       label:'Enabled on Startup',    type:'bool'},
  {k:'log_level',             label:'Log Level (general)',   type:'loglevel'},
  {k:'log_level_step',        label:'Log Level (step)',      type:'loglevel'},
  {k:'log_level_busy',        label:'Log Level (busy)',      type:'loglevel'},
  {k:'ignore_action_lock',    label:'Ignore Action Lock',    type:'bool', hint:'Run this workflow even when a feature (for example Smart Craft or Floor Auto) is currently holding the action lock. Use ONLY for very small, defensively-checked workflows (e.g. "if popup is visible, click close — otherwise nothing"). Larger workflows may interleave taps with feature actions and disrupt other flows. Note: this does NOT preempt another running workflow — workflows are still serialized on the scheduler thread. The is_game_running() check is unaffected.'},
  {k:'yield_urgent',          label:'Yield to urgent',       type:'bool', hint:'End the run before its next step while an urgent trigger (e.g. Grainbow) is queued. Only for workflows whose steps may be skipped or repeated: a queued feature or manual run starts again from step 1 after the urgent one, at most twice (a timer or watcher run\'s next run does the rest; the bomb rotation). Do not set it on a workflow with a step that must not be repeated.'},
];

const LOG_LEVELS = ['', 'FULL', 'TXT', 'UI'];

const CONDITION_KINDS = [
  {value:'template_visible',     label:'Template visible'},
  {value:'template_not_visible', label:'Template NOT visible'},
  {value:'level_eq',             label:'Level == value',  needsLevel:true},
  {value:'level_gte',            label:'Level >= value',  needsLevel:true},
  {value:'level_lte',            label:'Level <= value',  needsLevel:true},
  {value:'floor_eq',             label:'Floor == value (tracked floor)'},
  {value:'floor_gte',            label:'Floor >= value (tracked floor)'},
  {value:'floor_lte',            label:'Floor <= value (tracked floor)'},
  {value:'last_step_ok',         label:'Last step was OK'},
  {value:'last_step_failed',     label:'Last step FAILED'},
  {value:'star_floor_active',    label:'Parked on a star floor'},
  {value:'star_floor_inactive',  label:'NOT parked on a star floor'},
  {value:'target_active',        label:'Targeted upgrade armed (prestige held)'},
  {value:'target_inactive',      label:'NO targeted upgrade armed'},
  {value:'target_farming',       label:'Farming a target floor (bars saved)'},
  {value:'target_farming_w2',    label:'Farming a target floor in World 2+'},
  {value:'target_collecting',    label:'A target collects its resources (armed, not waiting for gems/veins)'},
  {value:'bomb_count_gt',        label:'Bomb charges > value (panel open)'},
  {value:'upgrades_buy_on',      label:'Upgrade buying on (settings CRAFT_BUY_UPGRADES)'},
  {value:'upgrades_buy_off',     label:'Upgrade buying off (settings CRAFT_BUY_UPGRADES)'},
  {value:'buy_action_none',      label:'Buy table: nothing (buying off or a target collects)'},
  {value:'buy_action_pickaxe',   label:'Buy table: pickaxe only (World 2 target floor)'},
  {value:'buy_action_exp_gain',  label:'Buy table: pickaxe + Exp Gain'},
  {value:'buy_action_buy_all',   label:'Buy table: Buy All'},
  {value:'exp_gain_pending',     label:'Exp Gain still pending'},
  {value:'exp_gain_rush',        label:'Exp Gain rush (pending and deepest floor reached)'},
  {value:'buy_all_spent',        label:'Buy All passes spent'},
  {value:'sell_surplus_on',      label:'Sell surplus on (settings)'},
  {value:'sell_targets_on',      label:'Sell targeted ores unlocked'},
  {value:'contract_follow_on',   label:'Contract floor follow on (settings)'},
  {value:'prestige_transmuter_on', label:'Prestige transmuter on'},
  {value:'pets_mode',            label:'Pets mode on'},
  {value:'contract_plan_deep',   label:'Contract plan: deep'},
  {value:'contract_plan_fight',  label:'Contract plan: fight'},
  {value:'floor_free',           label:'No floor hold (star floor or target farming)'},
  {value:'delve_active',         label:'The delve activity claimed the floor (Deep Delve jump, contract hold elapsed)'},
  {value:'delve_on',             label:'Deep Delve on, Plenty/Transmuter past the excess count'},
  {value:'all',                  label:'ALL of (combinator, JSON)', combinator:true},
  {value:'any',                  label:'ANY of (combinator, JSON)', combinator:true},
  {value:'not',                  label:'NOT (combinator, JSON)',    combinator:true},
];
const CONDITION_COMBINATORS = ['all','any','not'];

/* Fields every step (including if blocks) may carry. */
const STEP_COMMON_FIELDS = [
  {k:'max_times', label:'Max Times / Run', type:'num', step:1, hint:'Run this step at most N times per top-level run (counts repeated Call Workflow of the same helper). Blank = no limit. A capped step is skipped, not failed.'},
  {k:'on_error',  label:'On Error',        type:'select', options:['','continue','abort'], blankLabel:'(abort)', hint:'continue: a failure of this step (or of a step inside this If block) is logged and the workflow goes on; Last step FAILED becomes true. abort (default): the workflow stops. With continue on a step that opens a page, guard later fixed-coordinate taps with a template condition (If template visible / Last step OK): after a failed open the wrong screen is shown and blind taps hit whatever is there.'},
];

/* The loaded definition is the baseline for omitting untouched defaults:
   a default is left out only when the key was absent in the loaded
   definition and the user never touched the control. */
function _wfeLoaded(){
  if(wfeLoadedData === null){
    try { wfeLoadedData = JSON.parse(JSON.stringify(wfeData || {})); }
    catch(e) { wfeLoadedData = {}; }
  }
  return wfeLoadedData;
}
function _wfeMarkForced(obj){
  if(obj && typeof obj === 'object') wfeForcedWrite.add(obj);
  return obj;
}
function _wfeMarkForcedDeep(value){
  if(!value || typeof value !== 'object') return value;
  if(Array.isArray(value)){ value.forEach(_wfeMarkForcedDeep); return value; }
  wfeForcedWrite.add(value);
  Object.keys(value).forEach(k=>_wfeMarkForcedDeep(value[k]));
  return value;
}
function _wfeIsForced(obj){ return !!(obj && typeof obj === 'object' && wfeForcedWrite.has(obj)); }
function _wfeShouldWrite(obj, loadedObj, k, el, raw, ft){
  if(_wfeIsForced(obj)) return true;
  if(!loadedObj || Object.prototype.hasOwnProperty.call(loadedObj, k)) return true;
  if(obj && Object.prototype.hasOwnProperty.call(obj, k)) return true;
  if(el && el.dataset && el.dataset.wfeTouched) return true;
  return !_wfeIsDefault(el, raw, ft);
}
if(typeof document !== 'undefined' && document.addEventListener){
  const mark = ev=>{ const el = ev && ev.target; if(el && el.dataset) el.dataset.wfeTouched = '1'; };
  document.addEventListener('input', mark, true);
  document.addEventListener('change', mark, true);
}

/* ============ LOAD ============ */
function loadWorkflows(){
  Promise.all([
    fetch('/api/config/workflows/full').then(r=>r.json()),
    fetch('/api/config/templates').then(r=>r.json()),
    fetch('/api/config/watchers').then(r=>r.json()).catch(()=>[]),
    fetch('/api/config/settings').then(r=>r.json()).catch(()=>null),
  ]).then(([wf,tpls,watchers,cfg])=>{
    const depth = parseInt(cfg && cfg.workflows && cfg.workflows.WORKFLOWS_MAX_IF_DEPTH);
    if(depth >= 1 && depth <= 6) wfeMaxIfDepth = depth;
    wfeData = (wf && typeof wf === 'object' && !wf.error) ? wf : {};
    wfeLoadedData = JSON.parse(JSON.stringify(wfeData));
    wfeTpls = Array.isArray(tpls) ? tpls : [];
    wfeWatchers = Array.isArray(watchers) ? watchers
      : (watchers && Array.isArray(watchers.watchers) ? watchers.watchers : []);
    renderWorkflowEditor();
  }).catch(e=>{
    document.getElementById('wfe-container').innerHTML =
      '<div class="scr-placeholder">Error loading workflows: '+esc(String(e))+'</div>';
  });
}

function _wfeGetOpenState(){
  const open = {};
  document.querySelectorAll('.wfe-wf-hdr.open').forEach(hdr=>{
    const body = hdr.nextElementSibling;
    if(body && body.dataset.wfkey) open[body.dataset.wfkey] = true;
  });
  return open;
}

function _detectLevelEnabled(){
  try {
    const dl = (typeof botState !== 'undefined' ? (botState||{}) : {}).detect_level || {};
    return !!dl.enabled && !!dl.armed;
  } catch(e) { return false; }
}

/* ============ PATH HELPERS ============ */
function _walkStep(wf, path){
  if(!wf || !path) return null;
  const parts = String(path).split('.');
  let cur = wf.steps;
  for(let i=0;i<parts.length;i++){
    const p = parts[i];
    if(Array.isArray(cur)){
      const idx = parseInt(p);
      if(isNaN(idx) || idx<0 || idx>=cur.length) return null;
      cur = cur[idx];
    } else if(cur && typeof cur === 'object'){
      cur = cur[p];
    } else return null;
  }
  return cur;
}

function _walkParent(wf, path){
  const parts = String(path).split('.');
  const lastIdx = parseInt(parts[parts.length-1]);
  if(isNaN(lastIdx)) return [null, -1];
  let cur = wf.steps;
  for(let i=0;i<parts.length-1;i++){
    const p = parts[i];
    if(Array.isArray(cur)){
      cur = cur[parseInt(p)];
    } else if(cur && typeof cur === 'object'){
      cur = cur[p];
    } else return [null, -1];
  }
  return [cur, lastIdx];
}

/* Number of if blocks enclosing the step (or container) at `path`. */
function _pathDepth(path){
  const s = '.'+String(path)+'.';
  return (s.match(/\.branches\.\d+\.steps\./g)||[]).length
       + (s.match(/\.else_steps\./g)||[]).length;
}

/* Levels of if blocks inside `step` including itself (0 for a regular step). */
function _ifHeight(step){
  if(!step || step.type !== 'if') return 0;
  let inner = 0;
  const lists = (Array.isArray(step.branches) ? step.branches : []).map(b=>(b && b.steps) || []);
  if(Array.isArray(step.else_steps)) lists.push(step.else_steps);
  lists.forEach(list=>(Array.isArray(list) ? list : []).forEach(s=>{ inner = Math.max(inner, _ifHeight(s)); }));
  return 1 + inner;
}

/* Would placing `step` into a container at if-depth `depth` exceed the limit? */
function _ifTooDeep(step, depth){
  const height = _ifHeight(step);
  return height > 0 && depth + height > wfeMaxIfDepth;
}

/* Used by collect + condition kind change (resolves any dot-path starting at wf.steps). */
function _resolveFromSteps(wf, path){
  if(!wf || !path) return null;
  const parts = String(path).split('.');
  let cur = wf.steps;
  for(let i=0;i<parts.length;i++){
    const p = parts[i];
    if(Array.isArray(cur)){
      cur = cur[parseInt(p)];
    } else if(cur && typeof cur === 'object'){
      cur = cur[p];
    } else return null;
  }
  return cur;
}

/* ============ COLLECT ============ */
function _wfeIsDefault(el, raw, ft){
  const def = el.dataset ? el.dataset.wfeDefault : undefined;
  if(def !== undefined) return String(raw) === String(def);
  if(el.tagName === 'SELECT' && (raw === 'true' || raw === 'false')) return raw === 'false';
  return ft === 'roi' ? String(raw).trim() === '' : raw === '';
}
function collectWorkflows(){
  wfeCondJsonError = '';
  const loadedAll = _wfeLoaded();
  document.querySelectorAll('.wfe-wf-body').forEach(body=>{
    const slug = body.dataset.wfkey;
    if(!wfeData[slug]) return;
    const wf = wfeData[slug];
    const loadedWf = loadedAll[slug];
    /* meta fields (only direct WF-level inputs) */
    body.querySelectorAll(':scope > .wfe-fields [data-wfmeta]').forEach(el=>{
      const k = el.dataset.wfmeta;
      const raw = el.value, ft = el.dataset.ftype;
      if(!_wfeShouldWrite(wf, loadedWf, k, el, raw, ft)) return;
      let v = raw;
      if(el.tagName==='SELECT' && (v==='true'||v==='false')) v = (v==='true');
      else if(ft==='num'){ v = (v===''?null:parseFloat(v)); }
      else if(v==='') v = (k==='log_level'||k==='log_level_step'||k==='log_level_busy') ? null : '';
      wf[k] = v;
    });
    /* Triggers: each rendered row is one watcher or the single timer. */
    const triggerHost = body.querySelector ? body.querySelector('.wfe-triggers') : null;
    if(triggerHost){
      const triggers = [];
      triggerHost.querySelectorAll('.wfe-trigger').forEach(row=>{
        const field = k => {
          const el = row.querySelector(`[data-wf-trigger="${k}"]`);
          return el ? el.value : '';
        };
        if(field('kind') === 'timer'){
          const every = field('every_s');
          const trigger = {every_s: every === '' ? null : parseFloat(every)};
          const variance = field('variance_pct');
          if(variance !== '') trigger.variance_pct = parseFloat(variance);
          triggers.push(trigger);
        } else {
          const trigger = {watcher: field('watcher').trim()};
          const priority = field('priority');
          if(priority) trigger.priority = priority;
          const expires = field('expires_s');
          if(expires !== '') trigger.expires_s = parseFloat(expires);
          const cooldown = field('cooldown_s');
          if(cooldown !== '') trigger.cooldown_s = parseFloat(cooldown);
          triggers.push(trigger);
        }
      });
      wf.triggers = triggers;
    }
    /* All step field inputs have data-path = absolute dot-path like "3.jitter"
       or "3.branches.0.steps.1.roi". Parse path: last segment is the field key. */
    body.querySelectorAll('input[data-path], select[data-path], textarea[data-path]').forEach(el=>{
      const path = el.dataset.path;
      if(!path) return;
      const parts = path.split('.');
      const fieldKey = parts[parts.length-1];
      const stepPath = parts.slice(0, -1).join('.');
      const step = _walkStep(wf, stepPath);
      if(!step) return;
      const ft = el.dataset.ftype, raw = el.value;
      if(!_wfeShouldWrite(step, _walkStep(loadedWf, stepPath), fieldKey, el, raw, ft)) return;
      let v = raw;
      if(el.tagName==='SELECT' && (v==='true'||v==='false')) v = (v==='true');
      else if(ft==='num' && v!=='') v = parseFloat(v);
      else if(ft==='roi') v = v.trim()==='' ? [] : v.split(',').map(s=>Number(s.trim()));
      else if(ft==='num' && v==='') v = null;
      else if(ft==='expect'){
        const r = _parseExpect(v);
        if(r.error){ if(!wfeCondJsonError) wfeCondJsonError = `${slug} ${path}: ${r.error}`; return; }
        v = r.value;
      }
      else if(ft==='cond'){
        const r = _parseCondition(v, 'settle');
        if(r.error){ if(!wfeCondJsonError) wfeCondJsonError = `${slug} ${path}: ${r.error}`; return; }
        v = r.value;
      }
      step[fieldKey] = v;
    });
    /* If-block per-step options (on_missing_template) */
    body.querySelectorAll('[data-ifopt]').forEach(el=>{
      const stepPath = el.dataset.stepPath;
      const k = el.dataset.ifopt;
      const step = _walkStep(wf, stepPath);
      if(step){
        if(!_wfeShouldWrite(step, _walkStep(loadedWf, stepPath), k, el, el.value, '')) return;
        step[k] = el.value;
      }
    });
    /* Condition fields: data-cond-path on wrapper, data-cond-field on input */
    body.querySelectorAll('.wfe-cond').forEach(condBox=>{
      const condPath = condBox.dataset.condPath;
      const condObj = _resolveFromSteps(wf, condPath);
      if(!condObj || typeof condObj !== 'object') return;
      const loadedCond = _resolveFromSteps(loadedWf, condPath);
      condBox.querySelectorAll('[data-cond-field]').forEach(el=>{
        const k = el.dataset.condField;
        const ft = el.dataset.ftype, raw = el.value;
        if(k !== 'kind' && !_wfeShouldWrite(condObj, loadedCond, k, el, raw, ft)) return;
        let v = raw;
        if(el.tagName==='SELECT' && (v==='true'||v==='false')) v = (v==='true');
        else if(k === 'bomb' && v === '') v = null;
        else if(ft==='num' && v!=='') v = parseFloat(v);
        else if(ft==='num' && v==='') v = null;
        else if(ft==='bombvalue'){
          const t = String(v).trim();
          v = t === '' ? null : (Number.isFinite(Number(t)) ? Number(t) : t);
        }
        else if(ft==='roi') v = v.trim()==='' ? [] : v.split(',').map(s=>Number(s.trim()));
        condObj[k] = v;
      });
      /* all/any/not: children edited as JSON (conditions list / condition object) */
      condBox.querySelectorAll('[data-cond-json]').forEach(el=>{
        const key = el.dataset.condJson;
        const err = _applyCondJson(condObj, key, el.value);
        if(err && !wfeCondJsonError) wfeCondJsonError = `${slug} ${condPath}: ${err}`;
      });
    });
  });
  _wfeStripNullSteps(wfeData);
  return wfeData;
}

/* Verified-tap expectation text: blank = none, changed, or one JSON condition object. */
function _parseExpect(text){
  const t = String(text==null?'':text).trim();
  if(t==='') return {value:null};
  if(t==='changed' || t==='"changed"') return {value:'changed'};
  let v;
  try { v = JSON.parse(t); } catch(e){ return {error:'expect: changed or a JSON condition object ('+e.message+')'}; }
  if(!v || typeof v !== 'object' || Array.isArray(v) || typeof v.kind !== 'string')
    return {error:'expect: changed or a JSON condition object with a kind'};
  return {value:v};
}

/* A step's settle: one condition object as JSON, or blank for none. */
function _parseCondition(text, label){
  const t = String(text==null?'':text).trim();
  if(t==='') return {value:null};
  let v;
  try { v = JSON.parse(t); } catch(e){ return {error:`${label}: a JSON condition object (${e.message})`}; }
  if(!v || typeof v !== 'object' || Array.isArray(v) || typeof v.kind !== 'string')
    return {error:`${label}: a JSON condition object with a kind`};
  return {value:v};
}

/* Parse a combinator's JSON children into condObj[key]; returns an error
   message (condObj unchanged) or ''. */
function _applyCondJson(condObj, key, text){
  let v;
  try { v = JSON.parse(text); } catch(e){ return 'invalid JSON ('+e.message+')'; }
  if(key === 'conditions'){
    if(!Array.isArray(v) || !v.length || v.some(c=>!c || typeof c !== 'object' || Array.isArray(c)))
      return 'expected a nonempty JSON list of condition objects';
  } else if(!v || typeof v !== 'object' || Array.isArray(v)){
    return 'expected one JSON condition object';
  }
  condObj[key] = v;
  return '';
}

function _wfeStripNullSteps(data){
  const cleanList = (arr)=>{
    if(!Array.isArray(arr)) return;
    for(let i=arr.length-1;i>=0;i--){
      const st = arr[i];
      if(!st || typeof st !== 'object' || Array.isArray(st)){
        arr.splice(i,1); continue;
      }
      /* Optional common fields: drop blanks so untouched steps keep their shape. */
      if(st.max_times === null || st.max_times === '') delete st.max_times;
      if(st.on_error === '' || st.on_error === null) delete st.on_error;
      if(st.sleep_after == null || st.sleep_after === '') delete st.sleep_after;
      /* Verified taps: unset fields stay out of the saved step. */
      if(st.expect == null || st.expect === '') delete st.expect;
      if(st.expect_roi == null || (Array.isArray(st.expect_roi) && !st.expect_roi.length)) delete st.expect_roi;
      if(st.expect_timeout_s == null || st.expect_timeout_s === '') delete st.expect_timeout_s;
      if(st.expect_retries == null || st.expect_retries === '') delete st.expect_retries;
      /* Post-action settle (2026-12-14): a blank wait stays out of the step. */
      if(st.settle == null || st.settle === '') delete st.settle;
      if(st.settle_timeout_s == null || st.settle_timeout_s === '') delete st.settle_timeout_s;
      if(st.type === 'if'){
        (st.branches||[]).forEach(br=>{ if(br && typeof br==='object') cleanList(br.steps); });
        if(Array.isArray(st.else_steps)) cleanList(st.else_steps);
      }
    }
  };
  for(const slug of Object.keys(data||{})){
    const wf = data[slug];
    if(wf && Array.isArray(wf.steps)) cleanList(wf.steps);
  }
}

/* ============ SAVE ============ */
function saveWorkflows(){
  const data = collectWorkflows();
  if(wfeCondJsonError){
    showToast('Not saved: condition '+wfeCondJsonError, true);
    return;
  }
  fetch('/api/config/workflows/full',{
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify(data)
  }).then(r=>r.json()).then(r=>{
    if(r.ok) showToast('Workflows saved \u2705 — use Reload to apply');
    else showToast('Save failed: '+(r.error||''), true);
  }).catch(e=>showToast('Save error: '+e, true));
}
