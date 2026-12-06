/* ============================================================
   dashboard-status.js — Status panel, buttons, Workflows
   ============================================================ */

/* ============ TAB TITLE SYNC (status -> after "WebUI") ============ */
let _ttbBaseTitle = null;
let _ttbLastTitleDot = null;

function _ttb_syncTabTitleAfterWebUI(isRunning){
  if(_ttbBaseTitle === null) _ttbBaseTitle = document.title || '';

  const dot = isRunning ? '\uD83D\uDFE2' : '\uD83D\uDD34';
  if(dot === _ttbLastTitleDot) return;
  _ttbLastTitleDot = dot;

  const t = _ttbBaseTitle;

  // Insert dot right after the word "WebUI" (case-insensitive). Fallback: append.
  if(/webui/i.test(t)){
    document.title = t.replace(/(webui)/i, `$1 ${dot}`);
  }else{
    document.title = `${t} ${dot}`.trim();
  }
}


// Countdown nodes are created once; state updates only change text and transform.
const scanSchedules = new Map();
function updateScanCountdown(id, data, options={}) {
  const target=document.getElementById(id);
  if(!target)return;
  // Cached templates may still wrap this ID in a span beside last-scan text.
  // Own the whole footer so the legacy text cannot create another line.
  const host=target.closest?.('.stat-sub')||target;
  if(host!==target){
    target.removeAttribute('id');
    host.id=id;
  }
  if(!host.querySelector('.scan-time')){
    host.classList.add('scan-countdown');
    host.innerHTML='<span class="scan-track" aria-hidden="true"><span class="scan-fill"></span></span><span class="scan-time"></span>';
  }
  const time=host.querySelector('.scan-time'), fill=host.querySelector('.scan-fill');
  host.hidden=!data.enabled;
  const remaining=Math.max(0, Number(data.next_check_remaining)||0);
  const enabled=!!data.enabled && !options.blocked;
  const deadline=Number(data.next_check_ts)||0;
  let schedule=scanSchedules.get(id);
  // Deadlines identify actual schedules, including jitter and short busy retries.
  if(!enabled){
    scanSchedules.delete(id);
    schedule=null;
  }else if(!schedule || schedule.deadline!==deadline || remaining>schedule.previous+1){
    schedule={deadline, total:Math.max(1,remaining), previous:remaining};
    scanSchedules.set(id,schedule);
  }
  if(schedule)schedule.previous=remaining;
  const seconds=Math.ceil(remaining);
  const hours=Math.floor(seconds/3600), minutes=Math.floor(seconds/60)%60;
  const label=!data.enabled?'Off':options.blocked||(!remaining?'Ready':
    (hours?hours+':'+String(minutes).padStart(2,'0'):String(minutes))+':'+String(seconds%60).padStart(2,'0'));
  const mode=!enabled?'off':remaining?'waiting':'ready';
  if(time.textContent!==label)time.textContent=label;
  if(host.dataset.mode!==mode)host.dataset.mode=mode;
  const progress=!enabled?0:remaining?Math.max(0,Math.min(1,1-remaining/schedule.total)):1;
  const transform='scaleX('+progress.toFixed(4)+')';
  if(fill.style.transform!==transform)fill.style.transform=transform;
  const detail=options.detail||'';
  const title=(data.enabled?(options.blocked||('Next scan: '+label)):'Scanning disabled')+(detail?' \u00b7 '+detail:'');
  if(host.title!==title){host.title=title;host.setAttribute('aria-label',title);}
}

const statusMarkup = new WeakMap();
function setStatusMarkup(element, html){
  if(statusMarkup.get(element)===html)return;
  element.innerHTML=html;
  statusMarkup.set(element,html);
}

/* Watchers hosted by the Stars worker (features/watchers.py): one tooltip line each (plain text) */
function watcherLines(list){
  if(!Array.isArray(list)||!list.length)return '';
  const now=Date.now()/1000;
  return '\nWatchers:'+list.map(w=>{
    const last=Number(w.last_hit_ts)||0;
    let line=`\n${w.name}${w.observe_only?' (observe only)':''}: `
      +(last?'last hit '+fmtSec(Math.round(now-last))+' ago':'no hit yet')
      +` · ${Number(w.hits_per_hour)||0}/h`;
    const errTs=Number(w.last_error_ts)||0;
    if(w.last_error) line+=` · error ${errTs?fmtSec(Math.round(now-errTs))+' ago':''}: ${w.last_error}`;
    return line;
  }).join('');
}

function updateStatus(d) {
  const reloadEl = document.getElementById('workflow-reload-status');
  if(reloadEl){
    const status = d.workflows_reload_status;
    reloadEl.textContent = status==='pending' ? ' Reload requested; waiting for an idle scheduler.'
      : status==='applied' ? ' Reload completed.'
      : status==='error' ? ' Reload failed: '+(d.workflows_reload_error||'unknown error') : '';
  }
  const g = d.gems||{}, cd = d.cooldowns||{};

  const gameEl = document.getElementById('s-game');
  const dot = document.getElementById('status-dot');
  if(d.game_running){gameEl.textContent='ACTIVE';gameEl.className='stat-value green';dot.style.background='var(--green)'}
  else{gameEl.textContent='STOPPED';gameEl.className='stat-value red';dot.style.background='var(--red)'}

  // Sync tab favicon with the already-rendered status indicator (status-dot)
  _ttb_syncTabTitleAfterWebUI(!!d.game_running);

  const fb = d.freebies||{};
  const claims = fb.claimed||0;
  const diamonds = fb.diamonds||0;
  document.getElementById('s-gem-val').title = 'Estimated gems from claim taps; reward not verified in game';
  /* Show total diamonds + claim count in parentheses, e.g. "28 💎 (1x)" */
  setStatusMarkup(document.getElementById('s-gem-val'), claims>0
    ? `${diamonds}<span class="ico">\u{1F48E}</span> <span style="font-size:.7em;color:var(--text-dim)">(${claims}x)</span>`
    : `0<span class="ico">\u{1F48E}</span>`);
  updateScanCountdown('s-gem-next',fb);

  /* Action lock indicator under Game tile (small, dim) */
  const al = d.action_lock||{};
  const alEl = document.getElementById('s-action-lock');
  if(alEl){
    setStatusMarkup(alEl, al.locked
      ? `<span style="color:var(--yellow)">action: busy</span>`
      : `<span style="color:var(--text-dim)">action: idle</span>`);
  }

  /* Level tile */
  const dl = d.detect_level||{};
  const lvlVal = document.getElementById('s-level-val');
  const lvlNext = document.getElementById('s-level-next');
  if(lvlVal && lvlNext){
    if(!dl.enabled){
      setStatusMarkup(lvlVal, `<span style="color:var(--text-dim)">disabled</span>`);
      lvlVal.className = 'stat-value';
      updateScanCountdown('s-level-next',dl);
    } else if(!dl.armed){
      setStatusMarkup(lvlVal, `<span style="color:var(--red)">&#x2014;</span>`);
      lvlVal.className = 'stat-value';
      updateScanCountdown('s-level-next',dl,{blocked:'Setup',detail:'Place digit_*_tpl.png into images/level/'});
    } else if(dl.current==null){
      setStatusMarkup(lvlVal, `<span style="color:var(--text-dim)">&#x2014;</span>`);
      lvlVal.className = 'stat-value';
      updateScanCountdown('s-level-next',dl,{detail:dl.last_error||'Level not detected yet'});
    } else {
      const age = (typeof dl.last_age === 'number') ? dl.last_age : null;
      const interval = 60;
      const stale = age!=null && age > interval*2;
      const color = stale ? 'var(--yellow)' : 'var(--green)';
      setStatusMarkup(lvlVal, `<span style="color:${color}">${dl.current}</span>`);
      lvlVal.className = 'stat-value';
      updateScanCountdown('s-level-next',dl,{detail:dl.last_error||(age!=null?'Last detection: '+fmtSec(age)+' ago':'')});
    }
  }

  /* Floor tile (features/detect_floor.py) */
  const df = d.detect_floor||{};
  const flVal = document.getElementById('s-floor-val');
  if(flVal && document.getElementById('s-floor-next')){
    const age = (typeof df.last_age === 'number') ? df.last_age : null;
    const how = df.source ? `${df.source}${age!=null?', '+fmtSec(age)+' ago':''}` : '';
    const ck = df.checks||{};
    const exact = (ck.agree||0)+(ck.wrong||0);
    const profiles = `${df.profiles||0} floor profile(s)`+(exact?`; panel checks ${ck.agree||0}/${exact} right`:'');
    if(!df.enabled){
      setStatusMarkup(flVal, `<span style="color:var(--text-dim)">disabled</span>`);
      updateScanCountdown('s-floor-next',df);
    } else if(df.current==null){
      setStatusMarkup(flVal, `<span style="color:var(--text-dim)">&#x2014;</span>`);
      updateScanCountdown('s-floor-next',df,{detail:df.last_error||('Floor not known yet; '+profiles)});
    } else {
      const color = df.stale ? 'var(--yellow)' : 'var(--green)';
      setStatusMarkup(flVal, `<span style="color:${color}">${df.current}${df.stale?'?':''}</span>`);
      updateScanCountdown('s-floor-next',df,{detail:(df.stale?'Stale: the mine no longer matches this floor. ':'')+how+'; '+profiles+(df.last_match?'; '+df.last_match:'')});
    }
    flVal.className = 'stat-value';
  }

  /* Lootbug tile */
  const lb = d.lootbug||{};
  const lbVal = document.getElementById('s-lootbug-val');
  const lbNext = document.getElementById('s-lootbug-next');
  if(lbVal && lbNext){
    const clicks = lb.clicked||0;
    if(!lb.enabled){
      setStatusMarkup(lbVal, `<span style="color:var(--red)">Off</span>`);
      lbVal.className = 'stat-value';
      updateScanCountdown('s-lootbug-next',lb);
    } else {
      setStatusMarkup(lbVal, `<span style="color:var(--green)">Active</span> <span style="font-size:.7em;color:var(--text-dim)">(${clicks}x)</span>`);
      lbVal.className = 'stat-value';
      updateScanCountdown('s-lootbug-next',lb);
    }
  }

  /* Star catcher tile: a watcher, so it shows its schedule and last catch, no countdown */
  const st = d.star_catcher||{};
  const stVal = document.getElementById('s-stars-val');
  const stNext = document.getElementById('s-stars-next');
  if(stVal && stNext){
    setStatusMarkup(stVal, st.enabled
      ? `<span style="color:var(--green)">Active</span> <span style="font-size:.7em;color:var(--text-dim)">(${Number(st.taps)||0}x)</span>`
      : `<span style="color:var(--red)">Off</span>`);
    const lastTap = Number(st.last_tap_ts)||0;
    const caught = lastTap ? 'last catch '+fmtSec(Date.now()/1000-lastTap)+' ago' : 'no catch yet';
    stNext.textContent = st.enabled ? `every ${Number(st.interval_s)||0} s \u00B7 ${caught}` : '';
    const tile = document.getElementById('s-stars');
    if(tile) tile.title = (st.status ? 'Last check: '+st.status : 'No check yet')
      + `\nTaps: ${Number(st.taps)||0} \u00B7 skipped (other input): ${Number(st.skipped)||0}`
      + watcherLines(st.watchers);
  }

  /* Independent Founders tile */
  const founders = d.founders||{};
  const foundersVal = document.getElementById('s-founders-val');
  const foundersNext = document.getElementById('s-founders-next');
  if(foundersVal && foundersNext){
    setStatusMarkup(foundersVal, founders.enabled
      ? `<span style="color:var(--green)">Active</span> <span style="font-size:.7em;color:var(--text-dim)">(${founders.clicked||0}x)</span>`
      : `<span style="color:var(--red)">Off</span>`);
    updateScanCountdown('s-founders-next',founders);
  }

  /* Smart Craft tile: verified crafted bars; last cycle result as tooltip */
  const sc = d.smart_craft||{};
  const scVal = document.getElementById('s-smart-craft-val');
  if(scVal && document.getElementById('s-smart-craft-next')){
    setStatusMarkup(scVal, sc.enabled
      ? `<span style="color:var(--green)">Active</span> <span style="font-size:.7em;color:var(--text-dim)">(${Number(sc.crafted)||0} bars, ${Number(sc.bought)||0} buys)</span>`
      : `<span style="color:var(--red)">Off</span>`);
    const tile = document.getElementById('s-smart-craft');
    const trip = sc.trip ? ' · floor trip '+sc.trip.origin+' → '+sc.trip.floor : '';
    if(tile) tile.title = (sc.status ? 'Last cycle: '+sc.status : 'No cycle yet')+trip;
    updateScanCountdown('s-smart-craft-next',sc);
  }

  /* Emulator restart tile: uptime / private memory against the limits */
  const emu = d.emulator||{};
  const emuVal = document.getElementById('s-emulator-val');
  if(emuVal && document.getElementById('s-emulator-next')){
    const usage = `${Number(emu.uptime_h)||0} h · ${Number(emu.private_gb)||0} GB`;
    setStatusMarkup(emuVal, emu.restarting
      ? `<span style="color:var(--yellow)">Restarting\u2026</span>`
      : emu.enabled
        ? `<span style="color:var(--green)">${usage}</span> <span style="font-size:.7em;color:var(--text-dim)">(${Number(emu.restarts)||0}x)</span>`
        : `<span style="color:var(--red)">Off</span>`);
    const tile = document.getElementById('s-emulator');
    if(tile) tile.title = `Restart at ${Number(emu.limit_h)||0} h or ${Number(emu.limit_gb)||0} GB private memory`
      + (emu.status ? '\nLast check: '+emu.status : '')
      + (emu.last_result ? '\nLast restart: '+emu.last_result : '\nNo restart yet');
    updateScanCountdown('s-emulator-next',emu);
  }
}


function updateButtons(d) {
  setBtn('btn-auto',d.workflows_master_enabled,'\u26D3\uFE0F Workflows');
  const fb=d.freebies||{};
  setBtn('btn-freebies',fb.enabled,'\uD83C\uDF81 Freebies');
  const lb=d.lootbug||{};
  setBtn('btn-lootbug',lb.enabled,'\uD83D\uDC1B Lootbug');
  setBtn('btn-stars',(d.star_catcher||{}).enabled,'\u2B50 Stars');
  setBtn('btn-founders',(d.founders||{}).enabled,'\uD83D\uDCE6 FOUNDERS BUNDLE');
  setBtn('btn-smart-craft',(d.smart_craft||{}).enabled,'\u2692\uFE0F Smart Craft');
  setBtn('btn-pause',!!d.automation_paused,pauseLabel(d));
}

/* Floor priority drop-down (owner 2026-12-06): GET/POST /api/floor_priority. */
const FLOOR_PRIORITY_LABELS={contracts:'Contracts (star floor only with the buff)',stars:'Stars (follow star floors)',
  leveling:'Leveling (floor Auto climbs)',progression:'Progression (climb, then stars)',
  veinmorph:'Veinmorpher (stars in excess, else delve)'};
function loadFloorPriority(){
  const sel=document.getElementById('floor-priority');
  if(!sel) return;
  fetch('/api/floor_priority').then(r=>r.json()).then(d=>{
    if(!d||!Array.isArray(d.choices)) return;
    sel.textContent='';
    for(const c of d.choices){
      const o=document.createElement('option');
      o.value=c; o.textContent=FLOOR_PRIORITY_LABELS[c]||c;
      sel.appendChild(o);
    }
    sel.value=d.mode;
    if(d.hint) document.getElementById('floor-priority-box').title=d.hint;
  }).catch(()=>{});
}
function setFloorPriority(mode){
  fetch('/api/floor_priority',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mode})})
    .then(r=>r.json()).then(r=>{ if(!r.ok) alert('Floor priority not changed: '+(r.error||'error')); loadFloorPriority(); })
    .catch(()=>loadFloorPriority());
}
if(typeof document!=='undefined'&&document.addEventListener) document.addEventListener('DOMContentLoaded',loadFloorPriority);

/* "Pause after current": running -> pausing (an action still holds the lock) -> paused. */
function pauseLabel(d){
  if(!d.automation_paused) return '\u23F8\uFE0F Pause after current';
  return (d.action_lock||{}).locked ? '\u23F3 Pausing\u2026 (finishing current)' : '\u25B6\uFE0F Paused \u2013 Resume';
}

function setBtn(id,isOn,label){const el=document.getElementById(id);if(!el)return;el.textContent=label;el.classList.toggle('on',!!isOn);el.classList.toggle('off',!isOn)}

/* Trigger queue (stage 1): "on trigger: <source>" in place of the interval,
   with the last wait for the lock and the last outcome. Null when the
   workflow was never triggered since the bot started. */
function triggerInfo(wf){
  const p=wf.trigger_pending;
  if(!wf.trigger_source && !p) return null;
  const source=(p&&p.source)||wf.trigger_source;
  const parts=['on trigger: '+source];
  if(p) parts.push(`waiting ${fmtSec(Math.round(Number(p.age_s)||0))}`+(p.attempts?` (${p.attempts}x ${p.last||'tried'})`:''));
  else if(wf.trigger_last_wait_s!=null) parts.push('waited '+fmtSec(Math.round(Number(wf.trigger_last_wait_s)||0)));
  const ts=Number(wf.trigger_last_ts)||0;
  const last=wf.trigger_last_outcome ? `Last: ${wf.trigger_last_outcome}`+(ts?' '+fmtSec(Math.round(Date.now()/1000-ts))+' ago':'') : 'No triggered run finished yet';
  return {sub:parts.join(' \u00B7 '), title:last+(p?`\nPending: ${p.priority}, queued by ${p.source}`:'')};
}

/* ============ WATCHERS (stage 2) ============
   Check-first workflows ("display": "watch") run on the scheduler as before,
   but show a schedule instead of a countdown: "watching every 60 s · last
   hit 12 min ago · 3 hits today". */
function updateWatchers(list, masterOn){
  const container = document.getElementById('watch-rows');
  const card = document.getElementById('card-watch');
  if(!container)return;
  const rows = masterOn ? list.filter(wf=>wf.display==='watch' && !wf.inactive) : [];
  if(card) card.style.display = rows.length ? '' : 'none';
  let html='';
  for(const wf of rows){
    const on=!!wf.enabled;
    const lastHit=Number(wf.last_hit_ts)||0;
    const hit=lastHit ? 'last hit '+fmtSec(Math.round(Date.now()/1000-lastHit))+' ago' : 'no hit yet';
    const sub=on ? `watching every ${Math.round(Number(wf.interval_s)||0)} s \u00B7 ${hit} \u00B7 ${Number(wf.hits_today)||0} today` : 'off';
    const title=(wf.last_hit?'Last hit: '+wf.last_hit:'No hit recorded')
      +(wf.last_status?'\nLast check: '+wf.last_status:'')+`\nChecks: ${Number(wf.run_count)||0}`
      +(wf.last_late_s!=null?`\nStarted ${Math.round(Number(wf.last_late_s)||0)} s late (max today ${Math.round(Number(wf.late_max_today_s)||0)} s)`:'');
    let rowCls='wf-row';
    if(wf.running)rowCls+=' src-pilot';
    else if(on)rowCls+=' src-manual';
    else rowCls+=' inactive';
    html+=`<div class="${rowCls}">
      <div class="wf-info"><div class="wf-name">${esc(wf.name)}</div>${wf.description?`<div class="wf-desc">${esc(wf.description)}</div>`:''}</div>
      <div class="wf-eta-box" title="${esc(title)}"><div class="wf-eta-sub">${esc(sub)}</div></div>
      <button class="btn warn" style="padding:4px 10px;font-size:.68rem" onclick="cmd(${jsArg('wf_run:'+wf.slug)})" title="Check now">&#x25B6;</button>
      <button class="btn ${on?'on':'off'}" style="padding:4px 8px;font-size:.62rem;min-width:38px" onclick="cmd(${jsArg('wf_auto:'+wf.slug)})">Auto</button>
    </div>`;
  }
  container.innerHTML = html;
}

/* ============ WORKFLOWS (dynamic) ============ */
function updateWorkflows(d) {
  const container = document.getElementById('wf-rows');
  if(!container)return;
  const list = d.workflows||[];
  const masterOn = !!d.workflows_master_enabled;
  updateWatchers(list, masterOn);
  const card = document.getElementById('card-wf');
  if(card) card.style.display = masterOn ? '' : 'none';
  if(!masterOn){ container.innerHTML = ''; return; }

  if(list.length===0){
    container.innerHTML = `<div style="font-size:.65rem;color:var(--text-dim);padding:6px 4px">No workflows defined. Add one in the Configuration &rarr; Workflows tab.</div>`;
    return;
  }
  let html='';
  for(const wf of list){
    if(wf.display==='watch' && !wf.inactive)continue;   /* shown in the Watchers section */
    /* Helpers stay hidden unless something triggers them (trigger queue) */
    if(wf.inactive && !wf.trigger_source && !wf.trigger_pending)continue;
    const on=wf.enabled, active=on&&masterOn&&!wf.inactive;
    const trig=triggerInfo(wf);
    const eta=wf.trigger_pending?'queued':(active?(wf.next_remaining>0?fmtSec(wf.next_remaining):'now'):(trig?'on trigger':'--'));
    let rowCls='wf-row';
    if(wf.running)rowCls+=' src-pilot';
    else if(active||wf.trigger_pending)rowCls+=' src-manual';
    else rowCls+=' inactive';
    const dis = masterOn ? '' : 'disabled';
    const sub = trig ? trig.sub : `${wf.step_count} step(s) \u00B7 ${Math.round(wf.interval_s)}s`;
    const auto = wf.inactive ? '' : `<button class="btn ${on?'on':'off'}" style="padding:4px 8px;font-size:.62rem;min-width:38px" onclick="cmd(${jsArg('wf_auto:'+wf.slug)})" ${dis}>Auto</button>`;
    html+=`<div class="${rowCls}">
      <div class="wf-info"><div class="wf-name">${esc(wf.name)}</div>${wf.description?`<div class="wf-desc">${esc(wf.description)}</div>`:''}</div>
      <div class="wf-eta-box"${trig?` title="${esc(trig.title)}"`:''}><div class="wf-eta">${eta}</div><div class="wf-eta-sub">${esc(sub)}</div></div>
      <button class="btn warn" style="padding:4px 10px;font-size:.68rem" onclick="cmd(${jsArg('wf_run:'+wf.slug)})" ${dis} title="Run once">&#x25B6;</button>
      ${auto}
    </div>`;
  }
  if(!html){
    html = `<div style="font-size:.65rem;color:var(--text-dim);padding:6px 4px">All workflows are marked inactive.</div>`;
  }
  container.innerHTML = html;
}

