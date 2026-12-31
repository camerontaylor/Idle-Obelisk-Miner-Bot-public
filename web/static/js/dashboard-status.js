/* ============================================================
   dashboard-status.js — Run state, pause button, status tiles, watchers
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
function _statusFocusKey(el){
  if(!el || typeof el.getAttribute!=='function') return '';
  for(const name of ['data-command','data-focus-key','onclick','id']){
    const value=el.getAttribute(name);
    if(value) return name+':'+value;
  }
  return '';
}
function _restoreStatusFocus(root, saved){
  if(!saved || !root || typeof root.querySelectorAll!=='function') return;
  const nodes=root.querySelectorAll('button,a[href],input,select,textarea,[tabindex],[data-command],[data-focus-key],[onclick]');
  for(const el of nodes){
    if(_statusFocusKey(el)!==saved.key) continue;
    try{el.focus({preventScroll:true});}catch(e){try{el.focus();}catch(_e){}}
    break;
  }
}
function setStatusMarkup(element, html){
  if(statusMarkup.get(element)===html)return;
  let focus=null;
  const active=typeof document!=='undefined'?document.activeElement:null;
  if(active && active!==element && element.contains && element.contains(active)){
    const key=_statusFocusKey(active);
    if(key) focus={key};
  }
  element.innerHTML=html;
  statusMarkup.set(element,html);
  if(focus) _restoreStatusFocus(element,focus);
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

  /* Action lock indicator under Game tile (small, dim) */
  const al = d.action_lock||{};
  const alEl = document.getElementById('s-action-lock');
  if(alEl){
    setStatusMarkup(alEl, al.locked
      ? `<span style="color:var(--warn)">action: busy</span>`
      : `<span style="color:var(--dim)">action: idle</span>`);
  }

  /* Level tile: a watcher (every 5 s), so no countdown; show the reading and age */
  const dl = d.detect_level||{};
  const lvlVal = document.getElementById('s-level-val');
  const lvlNext = document.getElementById('s-level-next');
  if(lvlVal && lvlNext){
    let sub = '', detail = '';
    lvlVal.className = 'stat-value';
    if(!dl.enabled){
      setStatusMarkup(lvlVal, `<span style="color:var(--dim)">disabled</span>`);
      detail = 'Level scanning disabled';
    } else if(!dl.armed){
      setStatusMarkup(lvlVal, `<span style="color:var(--bad)">&#x2014;</span>`);
      sub = 'Setup';
      detail = 'Place digit_*_tpl.png into images/level/';
    } else if(dl.current==null){
      setStatusMarkup(lvlVal, `<span style="color:var(--dim)">&#x2014;</span>`);
      sub = dl.last_error || 'Level not detected yet';
      detail = sub;
    } else {
      const age = (typeof dl.last_age === 'number') ? dl.last_age : null;
      const color = (age!=null && age > 120) ? 'var(--warn)' : 'var(--on)';
      setStatusMarkup(lvlVal, `<span style="color:${color}">${dl.current}</span>`);
      sub = age!=null ? 'last detection '+fmtSec(age)+' ago' : '';
      detail = [age!=null ? 'Last detection: '+fmtSec(age)+' ago' : '', dl.last_error]
        .filter(Boolean).join(' \u00b7 ');
    }
    if(lvlNext.textContent!==sub) lvlNext.textContent = sub;
    if(lvlNext.title!==detail){
      lvlNext.title = detail;
      lvlNext.setAttribute('aria-label', detail);
    }
  }

  /* Floor tile (features/detect_floor.py) */
  const df = d.detect_floor||{};
  const topLevel = document.getElementById('top-level'), topFloor = document.getElementById('top-floor');
  if(topLevel) topLevel.textContent = dl.enabled && dl.current!=null ? dl.current : '\u2014';
  if(topFloor) topFloor.textContent = df.enabled && df.current!=null ? df.current+(df.stale?'?':'') : '\u2014';
  /* Capture/input fallback (owner 2026-12-22): shown once core/screen_cache warned. */
  const topBackend = document.getElementById('top-backend');
  if(topBackend){
    const info = backendInfo(d);
    topBackend.hidden = !info.show;
    if(info.show){
      topBackend.textContent = info.text;
      topBackend.title = info.title;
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
      setStatusMarkup(flVal, `<span style="color:var(--dim)">disabled</span>`);
      updateScanCountdown('s-floor-next',df);
    } else if(df.current==null){
      setStatusMarkup(flVal, `<span style="color:var(--dim)">&#x2014;</span>`);
      const detail = [df.last_error, recheck].filter(Boolean).join('; ') || ('Floor not known yet; '+profiles);
      updateScanCountdown('s-floor-next',df,{detail});
    } else {
      const color = df.stale ? 'var(--warn)' : 'var(--on)';
      setStatusMarkup(flVal, `<span style="color:${color}">${df.current}${df.stale?'?':''}</span>`);
      updateScanCountdown('s-floor-next',df,{detail:(df.stale?'Stale: the mine no longer matches this floor. ':'')+how+'; '+profiles+(df.last_match?'; '+df.last_match:'')+(recheck?'; '+recheck:'')});
    }
    flVal.className = 'stat-value';
  }


  /* Emulator restart tile: uptime / private memory against the limits */
  const emu = d.emulator||{};
  const emuVal = document.getElementById('s-emulator-val');
  if(emuVal && document.getElementById('s-emulator-next')){
    const usage = `${Number(emu.uptime_h)||0} h · ${Number(emu.private_gb)||0} GB`;
    setStatusMarkup(emuVal, emu.restarting
      ? `<span style="color:var(--warn)">Restarting\u2026</span>`
      : emu.enabled
        ? `<span style="color:var(--on)">${usage}</span> <span class="t1 dim">(${Number(emu.restarts)||0}x)</span>`
        : `<span style="color:var(--dim)">Off</span>`);
    const tile = document.getElementById('s-emulator');
    if(tile) tile.title = `Restart at ${Number(emu.limit_h)||0} h or ${Number(emu.limit_gb)||0} GB private memory`
      + (emu.status ? '\nLast check: '+emu.status : '')
      + (emu.last_result ? '\nLast restart: '+emu.last_result : '\nNo restart yet');
    updateScanCountdown('s-emulator-next',emu);
  }
  updateHomeRuntime(d);
}


function runningWorkflowName(d){
  const wf=(d.workflows||[]).find(w=>w.running);
  return wf ? (wf.name||wf.slug) : (d.workflows_running||'');
}

/* ============ BACKEND FALLBACK (top chip + header line) ============ */
function backendInfo(d){
  const be=d.backend||{};
  const off=[];
  if(be.capture_configured && be.capture_actual && be.capture_configured!==be.capture_actual) off.push('capture '+be.capture_actual);
  if(be.input_configured && be.input_actual && be.input_configured!==be.input_actual) off.push('input '+be.input_actual);
  const show=!!be.warn && off.length>0;
  const text='Fallback: '+off.join(', ')+(typeof be.degraded_s==='number'?' ('+fmtSec(be.degraded_s)+')':'');
  const title='Configured capture '+be.capture_configured+', input '+be.input_configured
    +(be.reason?'. Reason: '+be.reason:'')+(be.grpc_retry_in_s?'. Next gRPC try in '+be.grpc_retry_in_s+' s':'');
  return {show,off,text,title};
}

const FRAME_STALE_S=5;
function fmtAgo(seconds){
  let s=Math.max(0,Math.round(Number(seconds)||0));
  if(s<60) return s+' s';
  if(s<3600) return Math.floor(s/60)+' min';
  if(s<86400){
    const h=Math.floor(s/3600), m=Math.floor((s%3600)/60);
    return m?h+' h '+m+' min':h+' h';
  }
  const d=Math.floor(s/86400), h=Math.floor((s%86400)/3600);
  return h?d+' d '+h+' h':d+' d';
}
function fmtInterval(seconds){
  const s=Number(seconds)||0;
  if(s>=3600 && s%3600===0) return (s/3600)+' h';
  if(s>=60 && s%60===0) return (s/60)+' min';
  return (Math.round(s*10)/10)+' s';
}

function nextScheduled(d){
  let next=null;
  for(const wf of d.workflows||[]){
    if(!wf || wf.running) continue;
    if(wf.trigger_pending) return {name:wf.name||wf.slug||'workflow',queued:true};
    if(!wf.enabled) continue;
    const hasTimer=Array.isArray(wf.triggers)&&wf.triggers.some(t=>t && t.every_s!=null);
    if(!hasTimer) continue;
    const rem=Math.max(0,Number(wf.next_remaining)||0);
    if(!next || rem<next.rem) next={name:wf.name||wf.slug||'workflow',rem,queued:false};
  }
  return next;
}

function hasEnabledWatcher(d){
  return (d.workflows||[]).some(wf=>wf && wf.enabled
    && Array.isArray(wf.triggers) && wf.triggers.some(t=>t && t.watcher));
}

function updateHomeRuntime(d, isConnected){
  const el=document.getElementById('home-runtime');
  if(!el) return;
  const online=typeof isConnected==='undefined'
    ? dashboardOnline() : isConnected;
  if(!online || !d || !d.started){
    const text=!online ? 'No connection to the bot' : ((d&&d.error)||'Waiting for the bot');
    if(el.textContent!==text) el.textContent=text;
    if(el.title) el.title='';
    if(el.classList) el.classList.toggle('has-warning',false);
    return;
  }
  const busy=!!(d.action_lock||{}).locked;
  const wf=runningWorkflowName(d);
  const parts=[];
  if(d.automation_paused){
    const stateText=busy
      ? 'Now: Paused (finishing '+(wf||'the current action')+')'
      : 'Now: Paused';
    const left=(d.pause||{}).auto_resume_in_s;
    parts.push(stateText,left==null?'runs continue after resume':'resumes by itself in '+fmtAgo(left));
  }else{
    let nowText;
    if(!d.game_running) nowText='game not running';
    else if(wf) nowText=wf;
    else nowText=busy?'an action':'idle';
    parts.push('Now: '+nowText);
    const next=nextScheduled(d);
    if(next) parts.push('Next: '+next.name+(next.queued?' (queued)':(next.rem>0?' in '+fmtSec(next.rem):' now')));
    else parts.push('Next: '+(hasEnabledWatcher(d)?'waits for a trigger':'nothing scheduled'));
  }
  const warns=[];
  const be=backendInfo(d);
  if(be.show) warns.push('fallback '+be.off.join(', '));
  if(d.frame_age_s==null) warns.push('no new frame yet');
  else if(Number(d.frame_age_s)>FRAME_STALE_S) warns.push('no new frame for '+Math.round(Number(d.frame_age_s))+' s');
  if(warns.length) parts.push('Warning: '+warns.join('; '));
  const text=parts.join(' \u00B7 ');
  if(el.textContent!==text) el.textContent=text;
  const title=warns.length?text+'\n'+be.title:'';
  if(el.title!==title) el.title=title;
  if(el.classList) el.classList.toggle('has-warning',warns.length>0);
}

/* ============ RUN STATE + PAUSE ============
   "Pause after current": running -> pausing (an action still holds the lock) -> paused.
   runState and pauseView are pure; updateRunState writes them to the top bar,
   the header and the pause button. */
/* False only after reconnecting has failed (dashboard-core.js, CONNECTION). */
function dashboardOnline(){return typeof offline==='undefined'||!offline;}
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

const PAUSE_CONFIRM_MS=6000;
let pausePending=null;   /* {want, until}: a tap the bot has not confirmed yet; until is
                            Infinity while the command waits for the connection */
function pauseCommandSent(){
  if(!pausePending) return;
  pausePending.until=Date.now()+PAUSE_CONFIRM_MS;
  updateRunState(botState);
}
function pauseCommandDropped(){
  pausePending=null;
  updateRunState(botState);
}
function updateRunState(d){
  const online=dashboardOnline(), run=runState(d,online);
  const confirmed=!!pausePending && !!(d&&d.automation_paused)===pausePending.want;
  if(pausePending && (confirmed || !online || Date.now()>pausePending.until)){
    const what=pausePending.want?'pause':'resume';
    /* A command that never left the queue is reported by dashboard-core.js. */
    if(!confirmed && !online && pausePending.until!==Infinity) showToast('Connection lost before the bot confirmed the '+what,true);
    else if(!confirmed && run.state!=='offline') showToast('The bot did not confirm the '+what+' yet',true);
    pausePending=null;
  }
  const badge=document.getElementById('run-state'), text=document.getElementById('run-state-text');
  if(badge&&badge.dataset) badge.dataset.state=run.state;
  if(text&&text.textContent!==run.title) text.textContent=run.title;
  updateHomeRuntime(d,online);
  if(document.body&&document.body.dataset) document.body.dataset.run=run.state;
  let view=pauseView(run);
  if(pausePending) view={state:view.state,label:pausePending.want?'Pausing\u2026':'Resuming\u2026',sub:pausePending.until===Infinity?'Connecting to the bot':'Sent to the bot'};
  const btn=document.getElementById('btn-pause');
  if(btn){
    if(btn.dataset){btn.dataset.state=view.state;if(pausePending)btn.dataset.pending='1';else delete btn.dataset.pending;}
    const label=btn.querySelector&&btn.querySelector('.pause-label'), small=btn.querySelector&&btn.querySelector('.pause-sub');
    if(label&&label.textContent!==view.label) label.textContent=view.label;
    if(small&&small.textContent!==view.sub) small.textContent=view.sub;
    if(btn.setAttribute) btn.setAttribute('aria-label',view.label+(view.sub?': '+view.sub:''));
  }
  if(d&&d.started) _ttb_syncTabTitleAfterWebUI(run.state);
}

/* The button. The bot can confirm between the two taps of a double tap, and the
   second would then undo the first, so a tap right after another does nothing. */
const PAUSE_DOUBLE_TAP_MS=600;
let pauseTappedAt=-Infinity;
function pausePress(){
  const now=Date.now(), again=now-pauseTappedAt<PAUSE_DOUBLE_TAP_MS;
  pauseTappedAt=now;
  if(!again) pauseTap();
}
/* Sends the explicit command for the state the button shows, never a toggle: a
   second browser cannot undo it. Ignored while a tap is pending. */
function pauseTap(){
  if(!dashboardOnline()){showToast('Offline: the bot cannot be reached',true);return;}
  if(!botState||!botState.started){showToast('The bot has not started yet',true);return;}
  if(pausePending) return;
  const want=!botState.automation_paused;
  pausePending={want,until:socket.connected?Date.now()+PAUSE_CONFIRM_MS:Infinity};
  cmd(want?'automation_pause':'automation_resume');
  if(typeof navigator!=='undefined'&&navigator.vibrate) navigator.vibrate(12);
  updateRunState(botState);
}

/* A switch as markup, for pages drawn as text (dashboard-arch.js). */
function _switchHtml(on, command, label, title){
  return `<button class="switch wf-switch${on?' on':''}" type="button" role="switch" aria-checked="${on?'true':'false'}" data-command="${esc(command)}" aria-label="${esc(label)}" title="${esc(title)}" onclick="cmd(${jsArg(command)},this)"></button>`;
}

/* ============ WATCHERS (Diagnostics) ============
   One folded list from features/watch_list.py: last hit, age, cost, errors. */
function updateWatcherList(d){
  const container=document.getElementById('watcher-rows');
  if(!container)return;
  const list=((d.star_catcher||{}).watchers)||[];
  if(!list.length){
    setStatusMarkup(container,'<div class="scr-placeholder">No watcher checks yet</div>');
    return;
  }
  const now=Date.now()/1000;
  let html='';
  for(const w of list){
    if(!w) continue;
    const every=Number(w.every_s)||0;
    const sched=every>0?'every '+fmtInterval(every):'every frame';
    const last=Number(w.last_hit_ts)||0;
    const hit=(last?'last hit '+fmtAgo(now-last)+' ago':'no hit yet')
      +(w.last_hit?' \u00B7 last: '+w.last_hit:'')
      +' \u00B7 '+(Number(w.hits_per_hour)||0)+'/h';
    const lastCost=Number(w.last_cost_ms), maxCost=Number(w.max_cost_ms);
    let cost=(Number.isFinite(lastCost)?lastCost.toFixed(1):'0.0')+' ms';
    if(Number.isFinite(maxCost)&&maxCost>lastCost) cost+=' (max '+maxCost.toFixed(1)+' ms)';
    const errors=Number(w.errors)||0;
    const errTs=Number(w.last_error_ts)||0;
    const lastErr=w.last_error
      ? `<div class="watcher-error">error${errTs?' '+fmtAgo(now-errTs)+' ago':''}: ${esc(w.last_error)}</div>`
      : '';
    html+=`<div class="watcher-row">
      <div class="watcher-hdr"><span class="watcher-name">${esc(w.name)}</span><span class="watcher-sched">${esc(sched)}</span></div>
      ${w.says?`<div class="watcher-says">${esc(w.says)}</div>`:''}
      <div class="watcher-last">${esc(hit)}</div>
      <div class="watcher-meta">cost: ${esc(cost)} \u00B7 errors: ${errors} \u00B7 runs: ${Number(w.runs)||0} \u00B7 hits: ${Number(w.hits)||0}${Number(w.slow)||0?' \u00B7 slow: '+Number(w.slow):''}</div>
      ${lastErr}
    </div>`;
  }
  setStatusMarkup(container,html);
}
