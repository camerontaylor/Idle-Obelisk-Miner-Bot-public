/* ============================================================
   dashboard-status.js — Run state, pause button, status, switches, Workflows
   ============================================================ */

/* ============ TAB TITLE SYNC (status -> after "WebUI") ============ */
let _ttbBaseTitle = null;
let _ttbLastTitleDot = null;

function _ttb_syncTabTitleAfterWebUI(state){
  if(typeof document==='undefined'||typeof document.title!=='string') return;
  if(_ttbBaseTitle === null) _ttbBaseTitle = document.title || '';

  // green: running, yellow: pausing or paused, red: game not running
  const dot = state==='running' ? '\uD83D\uDFE2' : (state==='paused'||state==='pausing') ? '\uD83D\uDFE1' : '\uD83D\uDD34';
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
  if(d.game_running){gameEl.textContent='ACTIVE';gameEl.className='stat-value green'}
  else{gameEl.textContent='STOPPED';gameEl.className='stat-value red'}

  /* Workflows row: the running workflow, or the scheduler state */
  const wfVal = document.getElementById('s-wf-val');
  if(wfVal){
    const running = runningWorkflowName(d);
    setStatusMarkup(wfVal, running ? `<span style="color:var(--orange)">${escText(running)}</span>`
      : `<span style="color:var(--green)">Active</span>`);
  }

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
  const topLevel = document.getElementById('top-level'), topFloor = document.getElementById('top-floor');
  if(topLevel) topLevel.textContent = dl.enabled && dl.current!=null ? dl.current : '\u2014';
  if(topFloor) topFloor.textContent = df.enabled && df.current!=null ? df.current+(df.stale?'?':'') : '\u2014';
  /* Capture/input fallback (owner 2026-12-22): shown once core/screen_cache warned. */
  const be = d.backend||{}, topBackend = document.getElementById('top-backend');
  if(topBackend){
    const off = [];
    if(be.capture_configured && be.capture_actual && be.capture_configured!==be.capture_actual) off.push('capture '+be.capture_actual);
    if(be.input_configured && be.input_actual && be.input_configured!==be.input_actual) off.push('input '+be.input_actual);
    const show = !!be.warn && off.length>0;
    topBackend.hidden = !show;
    if(show){
      topBackend.textContent = 'Fallback: '+off.join(', ')+(typeof be.degraded_s==='number'?' ('+fmtSec(be.degraded_s)+')':'');
      topBackend.title = 'Configured capture '+be.capture_configured+', input '+be.input_configured
        +(be.reason?'. Reason: '+be.reason:'')+(be.grpc_retry_in_s?'. Next gRPC try in '+be.grpc_retry_in_s+' s':'');
    }
  }
  const flVal = document.getElementById('s-floor-val');
  if(flVal && document.getElementById('s-floor-next')){
    const age = (typeof df.last_age === 'number') ? df.last_age : null;
    const how = df.source ? `${df.source}${age!=null?', '+fmtSec(age)+' ago':''}` : '';
    const ck = df.checks||{};
    const exact = (ck.agree||0)+(ck.wrong||0);
    const profiles = `${df.profiles||0} floor profile(s)`+(exact?`; panel checks ${ck.agree||0}/${exact} right`:'');
    const recheck = df.recheck_warning ? 'Warning: '+df.recheck_warning : '';
    if(!df.enabled){
      setStatusMarkup(flVal, `<span style="color:var(--text-dim)">disabled</span>`);
      updateScanCountdown('s-floor-next',df);
    } else if(df.current==null){
      setStatusMarkup(flVal, `<span style="color:var(--text-dim)">&#x2014;</span>`);
      const detail = [df.last_error, recheck].filter(Boolean).join('; ') || ('Floor not known yet; '+profiles);
      updateScanCountdown('s-floor-next',df,{detail});
    } else {
      const color = df.stale ? 'var(--yellow)' : 'var(--green)';
      setStatusMarkup(flVal, `<span style="color:${color}">${df.current}${df.stale?'?':''}</span>`);
      updateScanCountdown('s-floor-next',df,{detail:(df.stale?'Stale: the mine no longer matches this floor. ':'')+how+'; '+profiles+(df.last_match?'; '+df.last_match:'')+(recheck?'; '+recheck:'')});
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
      setStatusMarkup(lbVal, `<span style="color:var(--text-dim)">Off</span>`);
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
      : `<span style="color:var(--text-dim)">Off</span>`);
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
      : `<span style="color:var(--text-dim)">Off</span>`);
    updateScanCountdown('s-founders-next',founders);
  }

  /* Smart Craft tile: verified crafted bars; last cycle result as tooltip */
  const sc = d.smart_craft||{};
  const scVal = document.getElementById('s-smart-craft-val');
  if(scVal && document.getElementById('s-smart-craft-next')){
    setStatusMarkup(scVal, sc.enabled
      ? `<span style="color:var(--green)">Active</span> <span style="font-size:.7em;color:var(--text-dim)">(${Number(sc.crafted)||0} bars, ${Number(sc.bought)||0} buys)</span>`
      : `<span style="color:var(--text-dim)">Off</span>`);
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
        : `<span style="color:var(--text-dim)">Off</span>`);
    const tile = document.getElementById('s-emulator');
    if(tile) tile.title = `Restart at ${Number(emu.limit_h)||0} h or ${Number(emu.limit_gb)||0} GB private memory`
      + (emu.status ? '\nLast check: '+emu.status : '')
      + (emu.last_result ? '\nLast restart: '+emu.last_result : '\nNo restart yet');
    updateScanCountdown('s-emulator-next',emu);
  }
}


function updateButtons(d) {
  const fb=d.freebies||{};
  setBtn('btn-freebies',fb.enabled,'Freebies');
  const lb=d.lootbug||{};
  setBtn('btn-lootbug',lb.enabled,'Lootbug');
  setBtn('btn-stars',(d.star_catcher||{}).enabled,'Stars');
  setBtn('btn-founders',(d.founders||{}).enabled,'Founders Bundle');
  setBtn('btn-smart-craft',(d.smart_craft||{}).enabled,'Smart Craft');
}

/* Feature switches: the label is the accessible name (the stylesheet draws the switch). */
function setBtn(id,isOn,label){
  const el=document.getElementById(id);if(!el)return;
  el.textContent=label;el.classList.toggle('on',!!isOn);el.classList.toggle('off',!isOn);
  if(el.setAttribute)el.setAttribute('aria-checked',isOn?'true':'false');
}

function escText(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function runningWorkflowName(d){
  const wf=(d.workflows||[]).find(w=>w.running);
  return wf ? (wf.name||wf.slug) : (d.workflows_running||'');
}

/* ============ RUN STATE + PAUSE ============
   "Pause after current": running -> pausing (an action still holds the lock) -> paused.
   runState and pauseView are pure; updateRunState writes them to the top bar,
   the Home headline and both pause buttons (dock on phones, top bar on wide screens). */
function runState(d,isConnected){
  if(!isConnected) return {state:'offline',title:'Offline',sub:'No connection to the bot'};
  if(!d||!d.started) return {state:'offline',title:'Starting\u2026',sub:(d&&d.error)||'Waiting for the bot'};
  const busy=!!(d.action_lock||{}).locked, wf=runningWorkflowName(d);
  if(d.automation_paused){
    return busy ? {state:'pausing',title:'Pausing\u2026',sub:'Finishing '+(wf||'the current action')}
                : {state:'paused',title:'Paused',sub:'Nothing new starts until you resume'};
  }
  if(!d.game_running) return {state:'stopped',title:'Game not running',sub:'The game was not seen on the screen'};
  return {state:'running',title:'Running',sub:wf?'Now: '+wf:(busy?'An action is running':'Idle until the next check')};
}
function pauseView(run){
  if(run.state==='offline') return {state:'offline',label:run.title,sub:'Pause is not available'};
  if(run.state==='pausing') return {state:'pausing',label:'Pausing\u2026',sub:'Finishing the current action \u00B7 tap to resume'};
  if(run.state==='paused') return {state:'paused',label:'Resume',sub:'Automation is paused'};
  return {state:'running',label:'Pause',sub:'after the current action'};
}

let pausePending=null;   /* {want, until}: a tap the bot has not confirmed yet */
function updateRunState(d){
  const run=runState(d,typeof connected==='undefined'?true:connected);
  if(pausePending && (!!(d&&d.automation_paused)===pausePending.want || Date.now()>pausePending.until)){
    if(!!(d&&d.automation_paused)!==pausePending.want && run.state!=='offline') showToast('The bot did not confirm the '+(pausePending.want?'pause':'resume')+' yet',true);
    pausePending=null;
  }
  const badge=document.getElementById('run-state'), text=document.getElementById('run-state-text');
  if(badge&&badge.dataset) badge.dataset.state=run.state;
  if(text&&text.textContent!==run.title) text.textContent=run.title;
  const title=document.getElementById('hero-title'), sub=document.getElementById('hero-sub');
  if(title&&title.textContent!==run.title) title.textContent=run.title;
  if(sub&&sub.textContent!==run.sub) sub.textContent=run.sub;
  if(document.body&&document.body.dataset) document.body.dataset.run=run.state;
  let view=pauseView(run);
  if(pausePending) view={state:view.state,label:pausePending.want?'Pausing\u2026':'Resuming\u2026',sub:'Sent to the bot'};
  for(const id of ['btn-pause','btn-pause-top']){
    const btn=document.getElementById(id);
    if(!btn) continue;
    if(btn.dataset){btn.dataset.state=view.state;if(pausePending)btn.dataset.pending='1';else delete btn.dataset.pending;}
    const label=btn.querySelector&&btn.querySelector('.pause-label'), small=btn.querySelector&&btn.querySelector('.pause-sub');
    if(label&&label.textContent!==view.label) label.textContent=view.label;
    if(small&&small.textContent!==view.sub) small.textContent=view.sub;
    if(btn.setAttribute) btn.setAttribute('aria-label',view.label+(view.sub?': '+view.sub:''));
  }
  if(d&&d.started) _ttb_syncTabTitleAfterWebUI(run.state);
}

/* Sends the explicit command for the state the button shows, never a toggle: a
   double tap or a second browser cannot undo it. Ignored while a tap is pending. */
function pauseTap(){
  if(!connected||!botState||!botState.started){showToast('Offline: the bot cannot be reached',true);return;}
  if(pausePending) return;
  const want=!botState.automation_paused;
  pausePending={want,until:Date.now()+6000};
  cmd(want?'automation_pause':'automation_resume');
  if(typeof navigator!=='undefined'&&navigator.vibrate) navigator.vibrate(12);
  updateRunState(botState);
}

/* Trigger queue (stage 1): "on trigger: <source>" in place of the interval,
   with the last wait for the lock and the last outcome. A manual Run click
   lives on the same queue and reads "manual run". Null when the workflow
   was never triggered or run from the dashboard since the bot started. */
function triggerInfo(wf){
  const p=wf.trigger_pending;
  if(!wf.trigger_source && !p) return null;
  const manual=p ? !!p.manual : wf.trigger_source==='dashboard';
  const source=(p&&p.source)||wf.trigger_source;
  const parts=[manual ? 'manual run' : 'on trigger: '+source];
  if(p) parts.push(`waiting ${fmtSec(Math.round(Number(p.age_s)||0))}`+(p.attempts?` (${p.attempts}x ${p.last||'tried'})`:''));
  else if(wf.trigger_last_wait_s!=null) parts.push('waited '+fmtSec(Math.round(Number(wf.trigger_last_wait_s)||0)));
  const ts=Number(wf.trigger_last_ts)||0;
  const last=wf.trigger_last_outcome ? `Last: ${wf.trigger_last_outcome}`+(ts?' '+fmtSec(Math.round(Date.now()/1000-ts))+' ago':'')
    : (manual ? 'No manual run finished yet' : 'No triggered run finished yet');
  return {sub:parts.join(' \u00B7 '), title:last+(p?(manual?'\nPending: manual click':`\nPending: ${p.priority}, queued by ${p.source}`):''), manual};
}

/* ============ WATCHERS (stage 2) ============
   Workflows with a watcher trigger show a schedule instead of a countdown:
   "watching every 60 s · last hit 12 min ago · 3 hits today". */
function _wfWatcherTrigger(wf){
  return Array.isArray(wf.triggers) && wf.triggers.some(t=>t && t.watcher);
}
function _wfTimerTrigger(wf){
  return Array.isArray(wf.triggers) && wf.triggers.some(t=>t && t.every_s != null);
}
function updateWatchers(list){
  const container = document.getElementById('watch-rows');
  const card = document.getElementById('card-watch');
  if(!container)return;
  const rows = list.filter(wf=>_wfWatcherTrigger(wf) && !wf.inactive);
  if(card) card.style.display = rows.length ? '' : 'none';
  let html='';
  for(const wf of rows){
    const on=!!wf.enabled;
    const lastHit=Number(wf.last_hit_ts)||0;
    const hit=lastHit ? 'last hit '+fmtSec(Math.round(Date.now()/1000-lastHit))+' ago' : 'no hit yet';
    const interval=Math.round(Number(wf.interval_s)||0);
    const sub=on ? `watching${interval?` every ${interval} s`:''} \u00B7 ${hit} \u00B7 ${Number(wf.hits_today)||0} today` : 'off';
    const title=(wf.last_hit?'Last hit: '+wf.last_hit:'No hit recorded')
      +(wf.last_status?'\nLast check: '+wf.last_status:'')+`\nChecks: ${Number(wf.run_count)||0}`
      +(wf.last_late_s!=null?`\nStarted ${Math.round(Number(wf.last_late_s)||0)} s late (max today ${Math.round(Number(wf.late_max_today_s)||0)} s)`:'');
    let rowCls='wf-row';
    if(wf.running)rowCls+=' src-pilot';
    else if(on)rowCls+=' src-manual';
    else rowCls+=' inactive';
    html+=`<div class="${rowCls}">
      <div class="wf-info"${wf.description?` data-tip title="${esc(wf.description)}"`:''}><div class="wf-name">${esc(wf.name)}</div>${wf.description?`<div class="wf-desc">${esc(wf.description)}</div>`:''}</div>
      <div class="wf-eta-box" data-tip title="${esc(title)}"><div class="wf-eta-sub">${esc(sub)}</div></div>
      <button class="btn warn wf-run" onclick="cmd(${jsArg('wf_run:'+wf.slug)})" title="Check now" aria-label="Check now">&#x25B6;&#xFE0E;</button>
      <button class="btn wf-auto ${on?'on':'off'}" onclick="cmd(${jsArg('wf_auto:'+wf.slug)})" aria-pressed="${on?'true':'false'}">Auto</button>
    </div>`;
  }
  container.innerHTML = html;
}

/* ============ WORKFLOWS (dynamic) ============ */
function updateWorkflows(d) {
  const container = document.getElementById('wf-rows');
  if(!container)return;
  const list = d.workflows||[];
  updateWatchers(list);

  if(list.length===0){
    container.innerHTML = `<div class="wf-empty">No workflows defined. Add one under Settings &rarr; Workflow editor.</div>`;
    return;
  }
  let html='';
  for(const wf of list){
    if(_wfWatcherTrigger(wf) && !wf.inactive)continue;   /* shown in the Watchers section */
    /* Helpers stay hidden unless something triggers them (trigger queue) */
    if(wf.inactive && !wf.trigger_source && !wf.trigger_pending)continue;
    const on=wf.enabled, active=on&&!wf.inactive&&!wf.manual_only;
    const trig=triggerInfo(wf);
    const hasTimer=_wfTimerTrigger(wf), hasTriggers=Array.isArray(wf.triggers)&&wf.triggers.length>0;
    const eta=wf.trigger_pending?'queued':(active
      ? (hasTimer ? (wf.next_remaining>0?fmtSec(wf.next_remaining):'now') : (hasTriggers?'on trigger':'on demand'))
      : (trig&&!trig.manual?'on trigger':(hasTimer?'--':'on demand')));
    let rowCls='wf-row';
    if(wf.running)rowCls+=' src-pilot';
    else if(active||wf.trigger_pending)rowCls+=' src-manual';
    else rowCls+=' inactive';
    const sub = trig ? trig.sub : (hasTimer
      ? `${wf.step_count} step(s) \u00B7 ${Math.round(wf.interval_s)}s`
      : (hasTriggers ? `${wf.step_count} step(s) \u00B7 on trigger` : (wf.manual_only ? `${wf.step_count} step(s) \u00B7 Run button only` : `${wf.step_count} step(s) \u00B7 on demand`)));
    const auto = (wf.inactive || wf.manual_only) ? '' : `<button class="btn wf-auto ${on?'on':'off'}" onclick="cmd(${jsArg('wf_auto:'+wf.slug)})" aria-pressed="${on?'true':'false'}">Auto</button>`;
    html+=`<div class="${rowCls}">
      <div class="wf-info"${wf.description?` data-tip title="${esc(wf.description)}"`:''}><div class="wf-name">${esc(wf.name)}</div>${wf.description?`<div class="wf-desc">${esc(wf.description)}</div>`:''}</div>
      <div class="wf-eta-box"${trig?` data-tip title="${esc(trig.title)}"`:''}><div class="wf-eta">${eta}</div><div class="wf-eta-sub">${esc(sub)}</div></div>
      <button class="btn warn wf-run" onclick="cmd(${jsArg('wf_run:'+wf.slug)})" title="Run once" aria-label="Run once">&#x25B6;&#xFE0E;</button>
      ${auto}
    </div>`;
  }
  if(!html){
    html = `<div class="wf-empty">All workflows are marked inactive.</div>`;
  }
  container.innerHTML = html;
}
