/* ============================================================
   dashboard-settings.js — the Settings page
   Names, tiers and section notes come from the server (config/registry.py layout());
   the key of a setting is in its detail, and the search finds it too.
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
  'FLIGHT_RECORDER_INCIDENTS_KEEP':'number of bundles kept in the incident list (1-500); older ones are deleted',
  'NOTICES_SCREEN_REUSE_AGE_S':'maximum game_scr cache age in seconds; follow-ups always capture fresh',
  'NOTICES_DETECT_ROI':'x1,y1,x2,y2 search area for the notice frame; the default covers both known sizes',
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
  'INPUT_METHOD':'adb | grpc. adb (default): every press is an adb input command (~216 ms). grpc: presses, swipes and holds go to the Android Studio emulator over its gRPC API (0.2 ms per event; needs the emulator started with -grpc-use-token and the grpcio package). Key presses stay on adb. After a gRPC failure the bot uses adb until restart. ',
  'INPUT_MIN_GAP_MS':'gRPC input only: least time from one finger lift to the next touch (0-1000, default 40, 0 = off). The game drops a touch that follows another at once; an adb command\'s own start-up already parts two touches, so adb is never paced. A time-critical press queued right behind another input goes out up to this much later. ',
  'EMULATOR_GRPC_DISCOVERY_FILE':'path of the launcher\'s copy of the emulator discovery file (pid_<pid>.ini, holds the gRPC port and token); empty = search the emulator\'s discovery directory. Used only by the grpc methods. ',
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
  'DETECT_FLOOR_LEARN':'save a mine sample after every Floor Select read or floor tap ',
  'DETECT_FLOOR_LOG_LEVEL':'FULL | TXT | UI',
  /* workflows */
  'WF_INTERVAL_VARIANCE_PCT':'global +/- variance applied to each WF interval (per-WF override possible)',
  'WORKFLOWS_TAP_JITTER_PX':'default jitter for tap_roi/tap_xy when step omits it',
  'WORKFLOWS_SCREEN_REUSE_AGE_S':'click_template: reuse wf_scr.png if younger than this (sec)',
  'WORKFLOWS_BUSY_RETRY_S':'retry delay when another feature holds the action lock',
  'WORKFLOWS_MAX_IF_DEPTH':'levels of nested If blocks allowed in a workflow (1 = no If inside an If, 1-6, default 3); checked when workflows are saved or loaded',
  'WORKFLOWS_LOG_LEVEL':'where workflow lines go: FULL = file and WebUI; TXT = file; UI = WebUI only. A workflow can set its own',
  /* screenshot capture/viewer */
  'SCREENSHOT_CAPTURE_ATTEMPTS':'full capture attempts per request (1–5); each uses a new Android filename',
  'SCREENSHOT_CAPTURE_METHOD':'exec_out | pull. exec_out (default): the PNG is streamed in one ADB call (measured 0.22 s vs 0.35 s); pull: screencap to the device, pull, delete (the old method). After an exec_out failure the bot uses pull until restart. grpc: raw frame from the Android Studio emulator over gRPC, saved as PNG (~0.04 s; needs the emulator started with -grpc-use-token and the grpcio package); after a gRPC failure the bot uses exec_out until restart',
  'SCREENSHOT_RETRY_DELAY_S':'pause between failed full capture attempts (0–10 sec); ADB reconnect may take longer',
  'SCREENSHOT_LOG_LEVEL':'TXT = file; FULL = file + WebUI; UI = WebUI only',
  'SCREENSHOT_LOG_CACHE_HITS':'verbose cache reuse diagnostics; enable temporarily when investigating problems',
  'SCREENSHOT_VIEWER_FILES':'comma-separated filenames to look at (newest wins)',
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
  'FREEBIES_LOG_LEVEL':'lines outside a workflow run: FULL | TXT | UI (a run logs at the workflow\'s level)',
  'FREEBIES_CLOSE_ROI':'x1,y1,x2,y2 search area for the close button after claim',
  'FREEBIES_CLOSE_TEMPLATE':'close-button template path in the images folder (default close_menu.png; when it is not found, workflows/menu/close_menu_tpl.png is tried, which matches current game builds)',
  'FREEBIES_POST_CLAIM_DELAY_S':'wait after the claims before searching the close button',
  /* founders */
  'FOUNDERS_MAX_CLAIMS_PER_CYCLE':'maximum Founders taps per cycle (1-100); fresh recheck after every tap; remaining bundles use a short retry',
  'FOUNDERS_DETECT_ROI':'x1,y1,x2,y2 search area for the Founders lootbox',
  'FOUNDERS_TAP_JITTER_PX':'random +/- pixel jitter on Founders taps',
  'FOUNDERS_LOG_LEVEL':'lines outside a workflow run: FULL | TXT | UI (a run logs at the workflow\'s level)',
  'EMULATOR_RESTART_ENABLED':'restart BlueStacks (only the instance on the bot ADB port) and relaunch the game when HD-Player has run EMULATOR_RESTART_INTERVAL_H hours or uses EMULATOR_RESTART_MEMORY_GB private memory; waits for the action lock, one retry, switches itself off after a second failure',
  'EMULATOR_RESTART_INTERVAL_H':'restart after HD-Player has run this many hours',
  'EMULATOR_RESTART_MEMORY_GB':'restart when the HD-Player private memory (commit) reaches this many GB',
  'EMULATOR_RESTART_CHECK_S':'seconds between uptime and memory checks (read without the action lock)',
  'EMULATOR_HD_PLAYER_PATH':'full path to BlueStacks HD-Player.exe',
  'EMULATOR_INSTANCE':'BlueStacks instance name (bluestacks.conf: bst.instance.<name>; Pie64 = first instance)',
  'EMULATOR_GAME_PACKAGE':'Android package launched after the restart',
  'EMULATOR_BOOT_TIMEOUT_S':'seconds from starting HD-Player until the game must be seen running',
  'ITEMS_ENABLED':'master switch for items: keep-running buffs, Strawberries, Blue Cow, opening item and relic chests, and the use_items workflow steps (obelisk fight, bombs). Takes the game for a few seconds when something is due',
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
  'ITEMS_SKILL_TREE_DRY_RUN':'only select and log affordable nodes , never press the cost button',
  /* lootbug */
  'LOOTBUG_DETECT_ROI':'x1,y1,x2,y2 search area for the lootbug',
  'LOOTBUG_MATCH_THRESHOLD':'0.0-1.0 template match score',
  'LOOTBUG_TAP_JITTER_PX':'random +/- pixel jitter on taps',
  'LOOTBUG_BUY_MAX_ATTEMPTS':'maximum Buy screenshot/tap attempts per cycle (1-100); then release the action lock without clicking Close',
  'LOOTBUG_BUY_RETRY_S':'seconds between Buy retries and before fresh post-tap verification; never closes the popup',
  'LOOTBUG_POST_CLICK_DELAY_S':'wait before the first Buy scan after a Lootbug tap or when resuming an open dialog (default 2 seconds)',
  'LOOTBUG_LOG_LEVEL':'lines outside a workflow run: FULL | TXT | UI (a run logs at the workflow\'s level)',
  'LOOTBUG_BONUS_TAP_JITTER_PX':'random +/- pixel jitter on buy-box tap',
  'LOOTBUG_BONUS_BUY_TEMPLATE':'buy-box template path in the images folder',
  'LOOTBUG_BONUS_BUY_ROI':'x1,y1,x2,y2 search area for the buy-box template; tap the matched center and verify disappearance',
  'LOOTBUG_CLOSE_POPUP':'tap the popup close button (X) when the popup is still open after a verified Buy or after LOOTBUG_BUY_MAX_ATTEMPTS; off = never close (original behaviour)',
  'LOOTBUG_POPUP_CLOSE_TEMPLATE':'popup close-button template path in the images folder',
  'LOOTBUG_BANK_TEMPLATE':'banked-lootbug counter ("All" icon) template path in the images folder; when visible on the mine, tap it twice to loot all banked lootbugs, then Buy Checked as usual',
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
  /* workflows */
  'WF_INTERVAL_VARIANCE_PCT':'%',
  'WORKFLOWS_TAP_JITTER_PX':'px',
  'WORKFLOWS_SCREEN_REUSE_AGE_S':'s',
  'WORKFLOWS_BUSY_RETRY_S':'s',
};

/* From /api/config/layout (config/registry.py): the tiers shown by default, the short
   Tuning list (everything else is under the Advanced fold), the name of every setting,
   and label and note of the sections that are not in the schema. */
let settingsLayout={default_tiers:['Account','Strategy'],tuning:[],names:{},sections:{}};
/* The owner's choice for the Advanced fold; a search opens it without changing this. */
let advancedOpen=false;

function loadSettings(){
  const json=(url,fallback)=>fetch(url).then(r=>r.ok?r.json():fallback).catch(()=>fallback);
  Promise.all([json('/api/config/schema',{}),json('/api/config/layout',null)]).then(([schema,layout])=>{
    settingsSchema=schema&&typeof schema==='object'?schema:{};
    if(layout&&Array.isArray(layout.tuning)&&Array.isArray(layout.default_tiers))settingsLayout={...settingsLayout,...layout};
    return fetch('/api/config/settings').then(r=>r.json()).then(data=>{settingsData=data;renderSettings(data);loadPendingRestart()});
  }).catch(()=>{});
}

function schemaField(section,key){
  const s=settingsSchema[section];
  return s&&s.fields?s.fields.find(f=>f.key===key):undefined;
}

const settingName=key=>settingsLayout.names[key]||key;
/* A hint names other settings by their key: say their name instead. */
function plainHint(text){
  return String(text||'').replace(/^[a-z](?=[a-z ])/,first=>first.toUpperCase()).replace(/\b(?:[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|stocks\.\w+|veins_unlocked_to)\b/g,key=>settingsLayout.names[key]?`"${settingsLayout.names[key]}"`:key);
}
const RESTART_BADGE='<span class="cfg-badge">needs a restart</span>';

/* The name of a row: a tap shows the whole hint and the key. */
function cfgLabel(key,hint,restart){
  return `<button type="button" class="cfg-label" aria-expanded="false" onclick="toggleCfgHint(this)"><span class="cfg-key">${esc(settingName(key))}${restart?` ${RESTART_BADGE}`:''}</span>`
    +(hint?`<span class="cfg-hint">${esc(hint)}</span>`:'')+`<code class="cfg-id">${esc(key)}</code></button>`;
}
function boolInput(id,name,val,meta){
  return `<input class="cfg-val bool" id="${id}" aria-label="${name}" type="text" value="${esc(val)}" data-on="${esc(val)}" readonly inputmode="none" role="switch" aria-checked="${esc(val)}" onclick="toggleBool(this)" ${meta}>`;
}

const cfgRow=(wide,label,control,unit)=>`<div class="cfg-row${wide?' wide':''}">${label}${control}${unit==null?'':`<span class="cfg-unit">${esc(unit)}</span>`}</div>`;

/* `restart`: mark this row; a section that needs one for every row says so in its title. */
function schemaRow(section,field,val,restart){
  const {key,kind}=field,id=`cfg-${section}-${key}`,name=esc(settingName(key));
  const meta=`data-section="${esc(section)}" data-key="${esc(key)}" aria-label="${name}"`;
  let hint=plainHint(field.hint);
  if((kind==='int'||kind==='float')&&(field.min!=null||field.max!=null))
    hint+=`${hint?'. ':''}${field.min==null?`Up to ${field.max}`:field.max==null?`From ${field.min}`:`${field.min} to ${field.max}`}`;
  if(hint===settingName(key))hint='';     /* a Lootbug reward says it all in its name */
  const label=cfgLabel(key,hint,restart&&field.restart_required!==false);
  if(kind==='bool')return cfgRow(false,label,boolInput(id,name,val,meta.replace(/ aria-label=.*/,'')),'');
  if(kind==='choice')return cfgRow(false,label,`<select class="cfg-val" id="${id}" ${meta}>${field.choices.map(c=>`<option value="${esc(c)}"${c===val?' selected':''}>${esc(c)}</option>`).join('')}</select>`,field.unit||'');
  if(kind==='tags'){
    /* The chips edit a hidden .cfg-val, so collecting, "not saved" and Discard work as for any array. */
    const list=Array.isArray(val)?val:[];
    return cfgRow(true,label,`<input class="cfg-val" id="${id}" type="hidden" value="${esc(list.join(', '))}" ${meta} data-ftype="array">${tagListHtml('tags-'+id,field,list,settingName(key),next=>cfgTagsChanged(id,next))}`);
  }
  if(kind==='text')return cfgRow(true,label,`<input class="cfg-val" id="${id}" type="text" value="${esc(val==null?'':val)}" ${meta}>`,field.unit||'');
  return cfgRow(false,label,`<input class="cfg-val" id="${id}" type="text" inputmode="decimal" value="${esc(val)}" ${meta}>`,field.unit||'');
}

function cfgTagsChanged(id,list){
  const el=document.getElementById(id);
  if(el)el.value=list.join(', ');
  markUnsaved();
}

/* One setting's row: from the registry schema when the section has one, else from
   the value's own type (hand-written sections, which all need a restart). */
function settingRow(section,key,val,restart){
  const field=schemaField(section,key);
  if(field)return schemaRow(section,field,val,restart);
  const id=`cfg-${section}-${key}`,unit=FIELD_UNITS[key]||'',name=esc(settingName(key));
  const meta=`data-section="${section}" data-key="${key}"`,label=cfgLabel(key,plainHint(FIELD_HINTS[key]),restart);
  if(typeof val==='boolean')return cfgRow(false,label,boolInput(id,name,val,meta),'');
  if(Array.isArray(val))return cfgRow(true,label,`<input class="cfg-val" id="${id}" type="text" aria-label="${name}" value="${esc(val.join(', '))}" ${meta} data-ftype="array">`,'');
  const wide=typeof val==='string'&&!/^(FULL|TXT|UI)$/.test(val);
  return cfgRow(wide,label,`<input class="cfg-val" id="${id}" type="text" aria-label="${name}"${typeof val==='number'?' inputmode="decimal"':''} value="${esc(val)}" ${meta}>`,unit);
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
    /* The strategy store (nested rows and overrides) is edited on the Run and Bombs pages; the
       settings routes ignore it. As text fields it read "[object Object]" and always unsaved. */
    if(section==='strategy')continue;
    const told=settingsLayout.sections[section]||{label:section,note:''};
    const sch=settingsSchema[section];
    const tier=sch&&sch.tier&&groups[sch.tier]?sch.tier:'System';
    /* Registry sections keep the registry's field order (the API sorts keys by name). */
    const order=sch&&sch.fields?sch.fields.map(f=>f.key):[];
    const entries=Object.entries(vals).filter(([key])=>!inShort.has(section+'\n'+key))
      .sort((a,b)=>(order.indexOf(a[0])<0?order.length:order.indexOf(a[0]))-(order.indexOf(b[0])<0?order.length:order.indexOf(b[0])));
    if(!entries.length)continue;         /* every key of the section is on the Tuning list */
    const open=tier==='Account';        /* one short section: no tap needed to read it */
    /* A section with nothing live says it once, in its title. */
    const restart=!hasLive(section);
    let h=`<div class="cfg-section"><button type="button" class="cfg-section-title${open?' open':''}" aria-expanded="${open}" onclick="toggleCfgSection(this)"><span>${esc((sch||told).label)}${restart?` ${RESTART_BADGE}`:''}</span></button><div class="cfg-fields${open?' open':''}">`;
    const note=(sch||told).note;
    if(note)h+=`<div class="cfg-note">${note}</div>`;
    for(const[key,val]of entries)h+=settingRow(section,key,val,!restart);
    h+='</div></div>';
    groups[tier].push(h);
    if(!shown.includes(tier))folded+=entries.length;
  }
  /* Account is one section of the same name: its own title is enough. */
  const tierHtml=tier=>groups[tier].length?`<div class="cfg-tier">${tier==='Account'?'':`<h2 class="cfg-tier-title">${tier}</h2>`}`+groups[tier].join('')+'</div>':'';
  let html=TIERS.filter(t=>shown.includes(t)).map(tierHtml).join('');
  if(short.length){
    html+='<div class="cfg-tier"><h2 class="cfg-tier-title">Tuning</h2><div class="cfg-section cfg-short"><div class="cfg-fields open">'
      +short.map(t=>settingRow(t.section,t.key,data[t.section][t.key],true)).join('')+'</div></div></div>';
  }
  const advanced=TIERS.filter(t=>!shown.includes(t)).map(tierHtml).join('');
  if(advanced){
    html+=`<div class="cfg-advanced${advancedOpen?' open':''}"><button type="button" class="cfg-advanced-title" aria-expanded="${advancedOpen}" onclick="toggleAdvanced()">Advanced<span class="cfg-count">${folded} setting${folded===1?'':'s'}</span></button>`
      +`<div class="cfg-advanced-body"${advancedOpen?'':' hidden'}><div class="cfg-note">Detection areas, thresholds, timings and logging. The defaults suit the supported setup.</div>${advanced}</div></div>`;
  }
  c.innerHTML=html;
  const search=document.getElementById('cfg-search');
  if(search&&search.value&&typeof filterSettings==='function')filterSettings(search.value);
  markUnsaved();
}

function openCfgSection(title,open){
  title.classList.toggle('open',open);
  title.setAttribute('aria-expanded',String(open));
  title.nextElementSibling.classList.toggle('open',open);
}
function toggleCfgSection(el){openCfgSection(el,!el.classList.contains('open'));}
function toggleCfgHint(el){el.setAttribute('aria-expanded',String(el.parentElement.classList.toggle('open')));}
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
    const title=section.querySelector('.cfg-section-title');
    const inTitle=!!title&&words.length>0&&words.every(w=>title.textContent.toLowerCase().includes(w));
    let hits=0;
    section.querySelectorAll('.cfg-row').forEach(row=>{
      const text=row.textContent.toLowerCase();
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
      openCfgSection(title,hits>0);
    }else if(title&&'was' in section.dataset){
      const was=!!section.dataset.was;
      openCfgSection(title,was);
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
   in the meantime (another browser, the Run page) is never written back. */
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
      if(Array.isArray(v)&&typeof tagListSet==='function')tagListSet('tags-'+el.id,v);
      if(typeof v==='boolean'){el.dataset.on=String(v);if(el.setAttribute)el.setAttribute('aria-checked',String(v));}
    }
  }
  markUnsaved();
}

/* Show what is edited but not saved (owner 2026-12-27: an edited row looked applied):
   the row, its section title, the Settings page and the save bar with the count.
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
    if(live.length)parts.push('Applied now: '+live.map(settingName).join(', '));
    if(restart.length)parts.push('Saved, restart to apply: '+restart.map(settingName).join(', '));
    showToast(parts.join('\n')||'Saved (no value changed)',false,{ms:restart.length?7000:4000});
    setSaveStatus(count+' change'+(count===1?'':'s')+' saved');
    loadPendingRestart();
    if(live.length&&typeof runStore!=='undefined')runStore.load();
  }).catch(e=>showToast('Save error: '+e,true)).then(done);
}

/* Saved settings the running bot has not picked up (they need a restart). */
function loadPendingRestart(){
  if(typeof document==='undefined'||!document.getElementById)return;
  const note=document.getElementById('cfg-restart-note'), text=document.getElementById('cfg-restart-text');
  if(!note||!text||note===text)return;
  fetch('/api/config/pending',{cache:'no-store'}).then(r=>r.json()).then(r=>{
    const keys=(r&&r.restart)||[];
    text.textContent=keys.length?'Saved but not applied yet: '+keys.slice(0,6).map(settingName).join(', ')+(keys.length>6?' and '+(keys.length-6)+' more':'')+'.':'';
    note.hidden=!keys.length;
    const more=document.getElementById('more-restart');
    if(more)more.textContent=keys.length?`Applies ${keys.length} saved setting${keys.length===1?'':'s'}. The game keeps running`:'The game keeps running';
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
    if(view==='more')loadPendingRestart();
    if(view!=='settings')return;
    let dirty=false;
    try{dirty=Object.keys(settingsChanges()).length>0;}catch(e){}
    if(dirty)loadPendingRestart();else loadSettings();
  });
}

loadSettings();
