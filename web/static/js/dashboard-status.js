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
      ? `<span style="color:var(--yellow)">action: busy</span>`
      : `<span style="color:var(--text-dim)">action: idle</span>`);
  }

  /* Level tile: a watcher (every 5 s), so no countdown; show the reading and age */
  const dl = d.detect_level||{};
  const lvlVal = document.getElementById('s-level-val');
  const lvlNext = document.getElementById('s-level-next');
  if(lvlVal && lvlNext){
    let sub = '', detail = '';
    lvlVal.className = 'stat-value';
    if(!dl.enabled){
      setStatusMarkup(lvlVal, `<span style="color:var(--text-dim)">disabled</span>`);
      detail = 'Level scanning disabled';
    } else if(!dl.armed){
      setStatusMarkup(lvlVal, `<span style="color:var(--red)">&#x2014;</span>`);
      sub = 'Setup';
      detail = 'Place digit_*_tpl.png into images/level/';
    } else if(dl.current==null){
      setStatusMarkup(lvlVal, `<span style="color:var(--text-dim)">&#x2014;</span>`);
      sub = dl.last_error || 'Level not detected yet';
      detail = sub;
    } else {
      const age = (typeof dl.last_age === 'number') ? dl.last_age : null;
      const color = (age!=null && age > 120) ? 'var(--yellow)' : 'var(--green)';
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
  updateHomeRuntime(d);
}


function runningWorkflowName(d){
  const wf=(d.workflows||[]).find(w=>w.running);
  return wf ? (wf.name||wf.slug) : (d.workflows_running||'');
}

/* ============ BACKEND FALLBACK (top chip + Home line) ============ */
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
    if(wf.inactive || !wf.enabled) continue;
    const hasTimer=Array.isArray(wf.triggers)&&wf.triggers.some(t=>t && t.every_s!=null);
    if(!hasTimer) continue;
    const rem=Math.max(0,Number(wf.next_remaining)||0);
    if(!next || rem<next.rem) next={name:wf.name||wf.slug||'workflow',rem,queued:false};
  }
  const sc=d.smart_craft||{};
  if(sc.enabled){
    const rem=Math.max(0,Number(sc.next_check_remaining)||0);
    if(!next || rem<next.rem) next={name:'Smart Craft',rem,queued:false};
  }
  return next;
}

function hasEnabledWatcher(d){
  return (d.workflows||[]).some(wf=>wf && !wf.inactive && wf.enabled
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
    parts.push(stateText,'runs continue after resume');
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
   the Home headline and both pause buttons (dock on phones, top bar on wide screens). */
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
  const title=document.getElementById('hero-title');
  if(title&&title.textContent!==run.title) title.textContent=run.title;
  updateHomeRuntime(d,online);
  if(document.body&&document.body.dataset) document.body.dataset.run=run.state;
  let view=pauseView(run);
  if(pausePending) view={state:view.state,label:pausePending.want?'Pausing\u2026':'Resuming\u2026',sub:pausePending.until===Infinity?'Connecting to the bot':'Sent to the bot'};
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
  if(!dashboardOnline()){showToast('Offline: the bot cannot be reached',true);return;}
  if(!botState||!botState.started){showToast('The bot has not started yet',true);return;}
  if(pausePending) return;
  const want=!botState.automation_paused;
  pausePending={want,until:socket.connected?Date.now()+PAUSE_CONFIRM_MS:Infinity};
  cmd(want?'automation_pause':'automation_resume');
  if(typeof navigator!=='undefined'&&navigator.vibrate) navigator.vibrate(12);
  updateRunState(botState);
}

/* ============ WORKFLOWS: one unified list ============
   Rows with triggers, joined by Stars and Smart Craft; rows without triggers
   or inactive workflows fold under On demand. Row order is snapshotted at
   page load, when the Workflows tab is opened, or when the set of rows
   changes: on rows first, then off rows, saved order within each group (On
   demand keeps saved order). Running/queued only change the badge and
   border, never the order. While a pointer is down on the list, and for
   400 ms after it lifts, state updates do not touch the list; the newest
   state is rendered once afterwards, so a command stays on the row where
   the touch started. */
function _wfHasTimer(wf){
  return Array.isArray(wf.triggers) && wf.triggers.some(t=>t && t.every_s!=null);
}
function _wfHasTriggers(wf){
  return Array.isArray(wf.triggers) && wf.triggers.length>0;
}
function _wfTriggerText(wf){
  if(typeof wf.trigger_text==='string' && wf.trigger_text) return wf.trigger_text;
  return _wfHasTriggers(wf)?'on trigger':'on demand';
}
function _wfStatus(wf){
  if(wf.running) return 'running';
  if(wf.trigger_pending) return 'queued';
  return '';
}
const WF_LIST_HOLD_MS=400;
const WF_LIST_POINTER_TIMEOUT_MS=10000;
let wfListOrderReady=false, wfListOrderKey='';
let wfListMainOrder=[], wfListDemandOrder=[];
let wfListLastData=null, wfListPendingData=null;
let wfListPointers=new Set();
let wfListPointerSeenAt=0, wfListPointerWatchdog=null;
let wfListPointerDown=false, wfListPointerUpAt=0, wfListRenderTimer=null;

function _wfIsListTarget(target){
  try{
    return !!(target && target.closest
      && (target.closest('#wf-rows') || target.closest('#wf-demand-rows') || target.closest('#wf-demand')));
  }catch(e){ return false; }
}
function _wfMembershipKey(d){
  const list=Array.isArray(d&&d.workflows)?d.workflows:[];
  const active=[], demand=[];
  for(const wf of list){
    if(!wf || typeof wf!=='object') continue;
    const key='wf:'+String(wf.slug);
    if(_wfHasTriggers(wf) && !wf.inactive) active.push(key); else demand.push(key);
  }
  return active.join('|')+'||'+demand.join('|');
}
function _wfComputeOrder(d){
  const list=Array.isArray(d&&d.workflows)?d.workflows:[];
  const base=new Map();
  let index=0;
  for(const wf of list){
    if(wf && typeof wf==='object') base.set('wf:'+String(wf.slug), index++);
  }
  base.set('stars', index++);
  base.set('smart', index++);
  const active=[], demand=[];
  for(const wf of list){
    if(!wf || typeof wf!=='object') continue;
    const item={key:'wf:'+String(wf.slug), on:!!wf.enabled};
    if(_wfHasTriggers(wf) && !wf.inactive) active.push(item); else demand.push(item);
  }
  active.push({key:'stars', on:!!((d&&d.star_catcher)||{}).enabled});
  active.push({key:'smart', on:!!((d&&d.smart_craft)||{}).enabled});
  wfListMainOrder=active.map((item,order)=>({item,order}))
    .sort((a,b)=>(a.item.on===b.item.on?0:(a.item.on?-1:1))
      || (base.get(a.item.key)-base.get(b.item.key)) || (a.order-b.order))
    .map(entry=>entry.item.key);
  wfListDemandOrder=demand.map(item=>item.key);
  wfListOrderKey=_wfMembershipKey(d);
  wfListOrderReady=true;
}
function _wfSyncOrder(d){
  const key=_wfMembershipKey(d);
  if(!wfListOrderReady || key!==wfListOrderKey) _wfComputeOrder(d);
}
function _wfRenderWorkflows(d){
  const container=document.getElementById('wf-rows');
  if(!container)return;
  const list=Array.isArray(d&&d.workflows)?d.workflows:[];
  const now=Date.now()/1000;
  const activeMap=new Map(), demandMap=new Map();
  for(const wf of list){
    if(!wf || typeof wf!=='object') continue;
    const slug=String(wf.slug);
    if(_wfHasTriggers(wf) && !wf.inactive) activeMap.set(slug,wf); else demandMap.set(slug,wf);
  }
  const activeParts=[];
  if(list.length===0) activeParts.push('<div class="wf-empty">No workflows defined. Add one under Settings &rarr; Workflow editor.</div>');
  const activeSeen=new Set();
  for(const key of wfListMainOrder){
    if(key==='stars') activeParts.push(_starsRowHtml(d,now));
    else if(key==='smart') activeParts.push(_smartCraftRowHtml(d,now));
    else if(key.startsWith('wf:')){
      const slug=key.slice(3), wf=activeMap.get(slug);
      if(wf){ activeParts.push(_workflowRowHtml(wf,{now,toggle:true,run:true,demand:false})); activeSeen.add(slug); }
    }
  }
  // Safety net for a row whose membership arrived with a deferred layout.
  for(const [slug,wf] of activeMap){
    if(!activeSeen.has(slug)) activeParts.push(_workflowRowHtml(wf,{now,toggle:true,run:true,demand:false}));
  }
  setStatusMarkup(container,activeParts.join(''));

  const demand=document.getElementById('wf-demand');
  const demandCount=document.getElementById('wf-demand-count');
  const demandContainer=document.getElementById('wf-demand-rows');
  if(!demand)return;
  demand.hidden=demandMap.size===0;
  if(demandCount) demandCount.textContent='On demand ('+demandMap.size+')';
  if(demandContainer){
    const demandParts=[], demandSeen=new Set();
    for(const key of wfListDemandOrder){
      if(!key.startsWith('wf:')) continue;
      const slug=key.slice(3), wf=demandMap.get(slug);
      if(wf){
        demandParts.push(_workflowRowHtml(wf,{now,toggle:_wfHasTriggers(wf)&&!wf.inactive,run:true,demand:true}));
        demandSeen.add(slug);
      }
    }
    for(const [slug,wf] of demandMap){
      if(!demandSeen.has(slug)) demandParts.push(_workflowRowHtml(wf,{now,toggle:_wfHasTriggers(wf)&&!wf.inactive,run:true,demand:true}));
    }
    setStatusMarkup(demandContainer,demandParts.join(''));
  }
}
function _wfFlushRender(){
  wfListRenderTimer=null;
  if(wfListPointerDown || wfListPendingData===null) return;
  const wait=wfListPointerUpAt+WF_LIST_HOLD_MS-Date.now();
  if(wait>0){ _wfScheduleRender(wait); return; }
  const latest=wfListPendingData;
  wfListPendingData=null;
  _wfRenderWorkflows(latest);
}
function _wfScheduleRender(delay){
  if(wfListRenderTimer) clearTimeout(wfListRenderTimer);
  wfListRenderTimer=setTimeout(_wfFlushRender,Math.max(0,delay));
}
function _wfRequestRender(d){
  wfListPendingData=d;
  if(wfListPointerDown) return;
  const wait=wfListPointerUpAt+WF_LIST_HOLD_MS-Date.now();
  if(wait>0){
    if(!wfListRenderTimer) _wfScheduleRender(wait);
    return;
  }
  if(wfListRenderTimer){ clearTimeout(wfListRenderTimer); wfListRenderTimer=null; }
  const latest=wfListPendingData;
  wfListPendingData=null;
  _wfRenderWorkflows(latest);
}
function _wfPointerId(event){
  return event&&event.pointerId!=null?event.pointerId:0;
}
function _wfListStopWatchdog(){
  if(wfListPointerWatchdog!==null){
    clearTimeout(wfListPointerWatchdog);
    wfListPointerWatchdog=null;
  }
}
function _wfListScheduleWatchdog(){
  if(wfListPointerWatchdog!==null||!wfListPointers.size) return;
  const wait=Math.max(0,WF_LIST_POINTER_TIMEOUT_MS-(Date.now()-wfListPointerSeenAt));
  wfListPointerWatchdog=setTimeout(_wfListWatchdogFire,wait);
}
function _wfListWatchdogFire(){
  wfListPointerWatchdog=null;
  if(!wfListPointers.size) return;
  if(Date.now()-wfListPointerSeenAt<WF_LIST_POINTER_TIMEOUT_MS){
    _wfListScheduleWatchdog();
    return;
  }
  _wfListClearPointers(true);
}
function _wfListNotePointerActivity(){
  wfListPointerSeenAt=Date.now();
  if(wfListPointers.size) _wfListScheduleWatchdog();
}
function _wfListClearPointers(immediate){
  wfListPointers.clear();
  _wfListStopWatchdog();
  if(!wfListPointerDown) return;
  wfListPointerDown=false;
  wfListPointerUpAt=immediate?0:Date.now();
  if(wfListPendingData===null) return;
  if(immediate){
    if(wfListRenderTimer){ clearTimeout(wfListRenderTimer); wfListRenderTimer=null; }
    _wfFlushRender();
  }else{
    _wfScheduleRender(WF_LIST_HOLD_MS);
  }
}
function _wfListPointerActivity(event){
  _wfListNotePointerActivity();
}
function _wfListPointerDown(event){
  _wfListNotePointerActivity();
  if(!_wfIsListTarget(event&&event.target)) return;
  wfListPointers.add(_wfPointerId(event));
  wfListPointerDown=true;
  _wfListScheduleWatchdog();
  if(wfListRenderTimer){ clearTimeout(wfListRenderTimer); wfListRenderTimer=null; }
}
function _wfListPointerUp(event){
  _wfListNotePointerActivity();
  const id=_wfPointerId(event);
  if(!wfListPointers.has(id)) return;
  wfListPointers.delete(id);
  if(wfListPointers.size) return;
  _wfListStopWatchdog();
  if(!wfListPointerDown) return;
  wfListPointerDown=false;
  wfListPointerUpAt=Date.now();
  if(wfListPendingData!==null) _wfScheduleRender(WF_LIST_HOLD_MS);
}
function _wfRecomputeOnView(){
  if(!wfListLastData) return;
  _wfComputeOrder(wfListLastData);
  _wfRequestRender(wfListLastData);
}
function _wfLastText(wf, now){
  const hits=Number(wf.hits_today)||0;
  const ts=Number(wf.last_hit_ts)||0;
  if(ts) return `last: ${wf.last_hit||'hit'}, ${fmtAgo(now-ts)} ago \u00B7 ${hits} today`;
  return `no hit yet \u00B7 ${hits} today`;
}
function _wfTitle(wf){
  const lines=[];
  if(wf.description) lines.push(wf.description);
  if(wf.last_status) lines.push('Last check: '+wf.last_status);
  if(Number(wf.run_count)) lines.push('Runs: '+(Number(wf.run_count)||0));
  const p=wf.trigger_pending;
  if(p){
    const src=p.manual?'manual run':(p.source||'trigger');
    lines.push('Queued: '+src+(p.age_s!=null?' for '+fmtAgo(p.age_s):'')
      +(p.attempts?' ('+p.attempts+'x '+(p.last||'tried')+')':''));
  }
  if(wf.last_late_s!=null) lines.push('Started '+Math.round(Number(wf.last_late_s)||0)+' s late (max today '+Math.round(Number(wf.late_max_today_s)||0)+' s)');
  if(wf.last_hit_ts && wf.last_hit) lines.push('Last hit: '+wf.last_hit);
  return lines.join('\n');
}
function _switchHtml(on, command, label, title){
  return `<button class="switch wf-switch${on?' on':''}" type="button" role="switch" aria-checked="${on?'true':'false'}" data-command="${esc(command)}" aria-label="${esc(label)}" title="${esc(title)}" onclick="cmd(${jsArg(command)},this)"></button>`;
}
function _workflowRowHtml(wf, opts){
  const now=opts.now, on=!!wf.enabled, status=_wfStatus(wf);
  let trigger=_wfTriggerText(wf);
  if(opts.demand && wf.inactive) trigger='inactive \u00B7 '+trigger;
  if(!opts.demand && on && _wfHasTimer(wf)){
    const rem=Math.max(0,Number(wf.next_remaining)||0);
    trigger+=' \u00B7 next in '+(rem>0?fmtSec(rem):'now');
  }
  const last=_wfLastText(wf,now);
  const title=_wfTitle(wf);
  const classes=['wf-row'];
  if(status) classes.push(status);
  if(!on) classes.push('off');
  if(wf.inactive) classes.push('inactive');
  const name=esc(wf.name||wf.slug||'workflow');
  const controls=[];
  if(opts.toggle) controls.push(_switchHtml(on,'wf_auto:'+wf.slug,'Auto for '+(wf.name||wf.slug),
    'Auto for '+(wf.name||wf.slug)+': '+(on?'on (tap to switch off)':'off (tap to switch on)')));
  if(opts.run) controls.push(`<button class="btn warn wf-run" type="button" onclick="cmd(${jsArg('wf_run:'+wf.slug)})" title="Run once" aria-label="Run ${name} once">&#x25B6;&#xFE0E;</button>`);
  return `<div class="${classes.join(' ')}">
    <div class="wf-info"${title?` data-tip title="${esc(title)}"`:''}>
      <div class="wf-name">${name}${status?` <span class="wf-state ${status}">${status}</span>`:''}</div>
      <div class="wf-trigger">${esc(trigger)}</div>
    </div>
    <div class="wf-actions">${controls.join('')}</div>
    <div class="wf-last">${esc(last)}</div>
  </div>`;
}
function _featureRowHtml(opts){
  const classes='wf-row wf-feature'+(opts.on?'':' off');
  return `<div class="${classes}">
    <div class="wf-info"${opts.description?` data-tip title="${esc(opts.description)}"`:''}>
      <div class="wf-name">${esc(opts.name)}</div>
      <div class="wf-trigger">${esc(opts.trigger)}</div>
    </div>
    <div class="wf-actions">${_switchHtml(!!opts.on,opts.command,opts.name+': '+(opts.on?'on':'off'),
      opts.name+': '+(opts.on?'on (tap to switch off)':'off (tap to switch on)'))}</div>
    <div class="wf-last">${esc(opts.last)}</div>
  </div>`;
}
function _starsRowHtml(d, now){
  const st=d.star_catcher||{}, on=!!st.enabled;
  const ts=Number(st.last_hit_ts)||0;
  const last=(ts?'last tap '+fmtAgo(now-ts)+' ago':'no tap yet')+` \u00B7 ${Number(st.hits_today)||0} today`;
  const desc=(st.status?'Last check: '+st.status+'\n':'')
    +`Taps: ${Number(st.taps)||0} \u00B7 skipped (other input): ${Number(st.skipped)||0}`;
  return _featureRowHtml({name:'Stars',on,command:'star_catcher_toggle',
    trigger:'on every frame',last,description:desc});
}
function _smartCraftRowHtml(d, now){
  const sc=d.smart_craft||{}, on=!!sc.enabled;
  let trigger='every '+fmtInterval(sc.interval_s==null?600:sc.interval_s);
  if(on){
    const rem=Math.max(0,Number(sc.next_check_remaining)||0);
    trigger+=' \u00B7 next in '+(rem>0?fmtSec(rem):'now');
  }
  const ts=Number(sc.last_hit_ts)||0;
  const hits=Number(sc.hits_today)||0;
  const last=ts
    ? `last: ${sc.status||'ran'}, ${fmtAgo(now-ts)} ago \u00B7 ${hits} today`
    : `no cycle yet \u00B7 ${hits} today`;
  const trip=sc.trip?'\nFloor trip '+sc.trip.origin+' \u2192 '+sc.trip.floor:'';
  const desc=(sc.status?'Last cycle: '+sc.status:'No cycle yet')+trip
    +`\nCrafted: ${Number(sc.crafted)||0} bars \u00B7 bought: ${Number(sc.bought)||0} upgrades`;
  return _featureRowHtml({name:'Smart Craft',on,command:'smart_craft_toggle',
    trigger,last,description:desc});
}
function updateWorkflows(d){
  const container=document.getElementById('wf-rows');
  if(!container)return;
  wfListLastData=d;
  _wfSyncOrder(d);
  _wfRequestRender(d);
}

/* ============ WATCHERS (More diagnostics) ============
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


/* Pointer safety for the Workflows list. Only pointers that went down on the
   list hold it; the hold ends 400 ms after the last one lifts or cancels.
   Visibility, blur, tab changes and a 10 s event-free watchdog clear stuck
   pointers so a lost pointerup cannot freeze the list. */
if(typeof document!=='undefined' && document.addEventListener){
  document.addEventListener('pointerdown',_wfListPointerDown,true);
  document.addEventListener('pointermove',_wfListPointerActivity,true);
  document.addEventListener('pointerup',_wfListPointerUp,true);
  document.addEventListener('pointercancel',_wfListPointerUp,true);
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden||document.visibilityState==='hidden') _wfListClearPointers(true);
  });
}
if(typeof window!=='undefined' && window.addEventListener){
  window.addEventListener('blur',()=>_wfListClearPointers(true));
}
if(typeof onViewChange==='function') onViewChange(view=>{
  _wfListClearPointers(true);
  if(view==='workflows') _wfRecomputeOnView();
});
