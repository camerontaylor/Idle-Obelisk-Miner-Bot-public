/* ============================================================
   dashboard-core.js — Socket, state, views, helpers, tabs
   ============================================================ */

// Connect only after all dashboard modules have registered their handlers.
// The server can send bot_state before the client's connect event.
const socket = io({autoConnect:false,reconnection:true,reconnectionDelay:500,reconnectionDelayMax:2000,timeout:4000});
let botState = {};

/* ============ CONNECTION ============
   A lost connection is normal: phones freeze a tab as soon as it is left. The
   dashboard therefore keeps its normal look and stays usable while it
   reconnects, and shows Offline only after OFFLINE_AFTER_MS without success.
   Commands given meanwhile wait in queuedCommands. They are sent on connect or,
   once offline, dropped with a message; they never run at some later time. */
const OFFLINE_AFTER_MS=8000;
const STATE_STALE_MS=5000;       // the bot pushes its state every second
let offline=false;
let offlineTimer=null, lastStateAt=0, lastReopenAt=0;
let queuedCommands=[];           // {command, at, want}

/* A switch command flips what the bot has, rather than setting a value: a
   queued "turn Auto Prestige off" replayed against a state that already changed
   would turn it on, without the confirmation that an on-tap asks for. So a tap
   is refused while the bot's state is unknown, and a queued one is dropped once
   the bot already agrees with it. */
function isSwitchCommand(command){
  return command==='star_catcher_toggle' || command.startsWith('wf_auto:');
}
/* The switch's current value, or undefined for anything that is not a switch
   (those are explicit and always replayed). */
function switchValue(command,state){
  const d=state||{};
  if(command==='star_catcher_toggle') return !!(d.star_catcher||{}).enabled;
  if(command.startsWith('wf_auto:')){
    const slug=command.slice('wf_auto:'.length);
    const wf=(Array.isArray(d.workflows)?d.workflows:[]).find(row=>row && String(row.slug)===slug);
    return wf?!!wf.enabled:undefined;          // an unknown slug is replayed as given
  }
  return undefined;
}
function showConnection(text,isConnected){
  document.getElementById('conn-dot').classList.toggle('on',isConnected);
  document.getElementById('conn-text').textContent=text;
}
/* Age is wall-clock time: timers stand still while the page is hidden or asleep. */
function dropQueuedCommands(all){
  const now=Date.now(), dropped=[], kept=[];
  for(const q of queuedCommands) (all||now-q.at>OFFLINE_AFTER_MS?dropped:kept).push(q);
  if(!dropped.length) return;
  queuedCommands=kept;
  showToast('Could not reach the bot: your last action was not sent',true);
  if(dropped.some(q=>/^automation_/.test(q.command)) && typeof pauseCommandDropped==='function') pauseCommandDropped();
}
function connectionUp(){
  clearTimeout(offlineTimer);
  offlineTimer=null;
  offline=false;
  showConnection('connected',true);
  dropQueuedCommands();
  if(!socket.connected || !queuedCommands.length) return;
  const waiting=queuedCommands;
  const known=!!(botState&&botState.started);     // {started:false} is a fallback, not state
  const sent=[], kept=[];
  for(const q of waiting){
    if(q.want===undefined) sent.push(q);          // an explicit command needs no comparison
    else if(!known) kept.push(q);                 // nothing to compare with yet: decide on the next state
    else if(switchValue(q.command,botState)!==q.want) sent.push(q);
  }
  queuedCommands=kept;                            // still subject to the 8 s expiry
  sent.forEach(q=>socket.emit('command',{cmd:q.command}));
  if(!sent.length) return;
  // Only a pause or resume that was waiting starts its confirmation window now;
  // one already sent keeps the deadline it got then.
  if(sent.some(q=>/^automation_/.test(q.command)) && typeof pauseCommandSent==='function') pauseCommandSent();
}
/* Repeated failures keep the first deadline. A hidden page has none: its timers
   are frozen and would report offline at the moment the page is opened again. */
function connectionLost(first){
  if(offline) return;
  showConnection(first?'connecting\u2026':'reconnecting\u2026',false);
  if(offlineTimer!==null || document.hidden) return;
  const due=Date.now()+OFFLINE_AFTER_MS;
  offlineTimer=setTimeout(()=>{
    offlineTimer=null;
    if(Date.now()-due>2000) resumeConnection();   // the device slept: no real attempt yet
    else connectionFailed();
  },OFFLINE_AFTER_MS);
}
function connectionFailed(){
  clearTimeout(offlineTimer);
  offlineTimer=null;
  offline=true;
  showConnection('disconnected',false);
  dropQueuedCommands(true);
  if(typeof updateRunState==='function') updateRunState(botState);
}
/* The page is in use again: retry now instead of waiting for the back-off. A
   socket without recent state is dead even when it still reports connected.
   connect() alone does nothing during a back-off, so disconnect() comes first. */
function resumeConnection(){
  if(document.hidden) return;
  dropQueuedCommands();
  const now=Date.now();
  if(socket.connected && now-lastStateAt<STATE_STALE_MS) return;
  if(now-lastReopenAt<1000){                      // visible, pageshow and online arrive together
    if(!socket.connected) connectionLost();
    return;
  }
  lastReopenAt=now;
  clearTimeout(offlineTimer);
  offlineTimer=null;
  const wasOffline=offline;
  offline=false;
  socket.disconnect();
  connectionLost();
  if(wasOffline && typeof updateRunState==='function') updateRunState(botState);
  socket.connect();
}
socket.on('connect',connectionUp);
socket.on('disconnect',()=>connectionLost());
// An inactive socket was refused by the server and does not retry.
socket.on('connect_error',()=>{ if(socket.active===false) connectionFailed(); else connectionLost(); });
document.addEventListener('visibilitychange',()=>{
  if(document.hidden){clearTimeout(offlineTimer);offlineTimer=null;}
  else resumeConnection();
});
if(typeof window!=='undefined' && window.addEventListener){
  window.addEventListener('pageshow',event=>{if(event.persisted) resumeConnection();});
  window.addEventListener('online',resumeConnection);
}
socket.on('toast',(d)=>{if(d&&d.msg)showToast(d.msg,!!d.error);});

function cmd(c,toggle){
  const command=String(c||'');
  if(offline){showToast('Offline: the bot cannot be reached',true);return false;}
  // A switch flips what the bot has, so it needs a state to flip. Without one
  // ({started:false} after a failed state build) the tap is refused, not guessed.
  if(isSwitchCommand(command) && botState && botState.started===false){
    showToast('The bot has not started yet',true);
    return false;
  }
  if(command==='wf_run:prestige' || command==='wf_run:auto_prestige'){
    const name=command==='wf_run:prestige'?'Prestige':'Auto Prestige';
    if(!confirm('Run the '+name+' workflow now? It can prestige and reset the run.')) return false;
  }else if(command==='wf_auto:auto_prestige'){
    const wf=(Array.isArray(botState.workflows)?botState.workflows:[])
      .find(row=>row && row.slug==='auto_prestige');
    if(!wf || !wf.enabled){
      if(!confirm('Turn Auto Prestige on? It can prestige automatically and reset the run.')) return false;
    }
  }
  if(socket.connected) socket.emit('command',{cmd:c});
  else if(!queuedCommands.some(q=>q.command===c)){                // a repeated toggle would undo itself
    const now=switchValue(command,botState);
    queuedCommands.push({command:c,at:Date.now(),want:now===undefined?undefined:!now});
  }
  if(toggle) _debounceSwitch(toggle);
  return true;
}

/* ============ VIEWS ============
   Four places (Now, Plan, Activity, More) hold the views; one view at a time, in
   body[data-view] and the URL hash, so a bookmark, a deep link and the back button
   work. From 1100 px the stylesheet shows what the bot did beside some of them.
   The navigation is plain links; showView() is for scripts. */
const PLACES={
  now:['now'],
  plan:['run','targets','bombs','arch'],
  activity:['workflows','log','report'],
  more:['more','resources','settings','editor'],
};
const VIEW_STORAGE_KEY='obeliskbot_view';
const placeView={};                /* the view last open in each place, for its link */
const entryScroll={};              /* history entry -> how far down it was left, for back and forward */
let entry=0, entries=Date.now();   /* the entry shown and the last id given; kept in history.state, so unique across reloads */
const viewListeners=[];
function onViewChange(fn){viewListeners.push(fn);}
function currentView(){return (document.body&&document.body.dataset.view)||'now';}
function placeOf(view){return Object.keys(PLACES).find(place=>PLACES[place].includes(view));}
/* A hash or a stored name as a view: 'home' is the old name of Now, and a place
   opens the view last used in it. '' when it is neither. */
function viewNamed(name){
  if(name==='home') return 'now';
  if(placeOf(name)) return name;
  return Object.keys(PLACES).includes(name)?(placeView[name]||PLACES[name][0]):'';
}
function showView(name,options){
  const view=viewNamed(name)||'now', place=placeOf(view), before=currentView(), changed=before!==view;
  const fromHistory=!!(options&&options.fromHistory);
  entryScroll[entry]=window.scrollY||0;
  placeView[place]=view;
  document.body.dataset.view=view;
  document.body.dataset.place=place;
  document.querySelectorAll('#nav .go').forEach(link=>{
    const mine=link.dataset.place===place;
    if(mine) link.setAttribute('href','#'+(place==='more'?'more':view));
    mark(link,mine);
  });
  document.querySelectorAll('.seg a').forEach(link=>mark(link,link.dataset.view===view));
  try{localStorage.setItem(VIEW_STORAGE_KEY,view);}catch(e){}
  /* A jump from a script is a step back can undo; an alias in the address bar is corrected in
     place. An entry without an id is new and starts at the top. */
  const push=changed&&!fromHistory&&location.hash!=='#'+view, known=push?0:(history.state||{}).entry;
  entry=known||++entries;
  if(!known||location.hash!=='#'+view){
    try{history[push?'pushState':'replaceState']({entry},'','#'+view);}catch(e){}
  }
  if(changed) window.scrollTo(0,entryScroll[entry]||0);
  const panel=document.getElementById('log-panel');
  if(panel&&changed) panel.scrollTop=panel.scrollHeight;
  viewListeners.forEach(fn=>{try{fn(view);}catch(e){}});
}
function mark(link,on){if(on) link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');}
function initViews(){
  if('scrollRestoration' in history) history.scrollRestoration='manual';
  let view=viewNamed((location.hash||'').slice(1));
  if(!view){
    try{view=localStorage.getItem(VIEW_STORAGE_KEY);}catch(e){}
  }
  showView(view,{fromHistory:true});
  /* The link of the open view goes to its top; following it would drop the entry's id. */
  document.addEventListener('click',event=>{
    const link=event.target.closest&&event.target.closest('a[href^="#"]');
    if(!link||link.getAttribute('href')!==location.hash) return;
    event.preventDefault();
    window.scrollTo({top:0,behavior:'smooth'});
  });
  window.addEventListener('hashchange',()=>showView(location.hash.slice(1),{fromHistory:true}));
}

/* ============ COLLAPSE CARDS ============ */
const CARD_STORAGE_KEY = 'obeliskbot_card_states_v2';
const cardStates = {};

function loadCardStates() {
  try {
    const saved = localStorage.getItem(CARD_STORAGE_KEY);
    if (saved) {
      const parsed = JSON.parse(saved);
      Object.assign(cardStates, parsed);
      for (const [id, collapsed] of Object.entries(cardStates)) {
        if (id === 'wf-demand') {
          const details = document.getElementById('wf-demand');
          if (details) details.open = !collapsed;
          continue;
        }
        const body = document.getElementById('body-'+id);
        if (body) body.classList.toggle('collapsed', collapsed);
      }
    }
  } catch(e) { /* localStorage not available or corrupted – ignore */ }
}

function saveCardStates() {
  try { localStorage.setItem(CARD_STORAGE_KEY, JSON.stringify(cardStates)); } catch(e) {}
}

function toggleCard(id) {
  const body = document.getElementById('body-'+id);
  const collapsed = !body.classList.contains('collapsed');
  body.classList.toggle('collapsed', collapsed);
  cardStates[id] = collapsed;
  saveCardStates();
  _syncCardExpanded(id);
}

function _syncCardExpanded(id) {
  const body = document.getElementById('body-'+id);
  if (!body || !document.querySelectorAll) return;
  document.querySelectorAll('[data-card-id]').forEach(hdr => {
    if (hdr.dataset && hdr.dataset.cardId === id) {
      hdr.setAttribute('aria-expanded', body.classList.contains('collapsed') ? 'false' : 'true');
    }
  });
}

function initCardHeaders() {
  if (!document.querySelectorAll) return;
  document.querySelectorAll('.card-hdr[onclick*="toggleCard("], .card-hdr-toggle[onclick*="toggleCard("]').forEach(hdr => {
    if (hdr.dataset && hdr.dataset.cardId) return;
    const match = String(hdr.getAttribute('onclick') || '').match(/toggleCard\(['"]([^'"]+)['"]\)/);
    const id = match && match[1];
    if (!id) return;
    hdr.dataset.cardId = id;
    const body = document.getElementById('body-'+id);
    if (body && !hdr.hasAttribute('aria-controls')) hdr.setAttribute('aria-controls', 'body-'+id);
    _syncCardExpanded(id);
    /* A real button handles Enter and Space itself; adding a key handler would
       activate it twice. Headers that are plain divs still need button semantics. */
    const nativeButton = String(hdr.tagName || '').toUpperCase() === 'BUTTON';
    if (!nativeButton) {
      if (!hdr.hasAttribute('tabindex')) hdr.tabIndex = 0;
      if (!hdr.hasAttribute('role')) hdr.setAttribute('role', 'button');
      hdr.addEventListener('keydown', event => {
        if (event.target !== hdr) return;
        if (event.key === 'Enter' || event.key === ' ' || event.key === 'Spacebar') {
          event.preventDefault();        // Space must not scroll the page
          hdr.click();
        }
      });
    }
    hdr.addEventListener('click', () => _syncCardExpanded(id));
  });
}

/* Touch screens have no hover: tapping a status tile or row shows its tooltip.
   Feature switches send toggle commands and the new state arrives about a second
   later, so a switch ignores further taps for that long (a double tap would undo itself). */
const SWITCH_DEBOUNCE_MS=1500;
const switchCooldown=new Map();
function _switchIsBusy(toggle){
  return !!(toggle&&toggle.getAttribute&&toggle.getAttribute('aria-disabled')==='true');
}
function _setSwitchBusy(toggle,busy){
  if(toggle&&typeof toggle.setAttribute==='function'){
    toggle.setAttribute('aria-disabled',busy?'true':'false');
  }
}
function _switchKey(toggle){
  if(!toggle) return '';
  return (toggle.dataset&&toggle.dataset.command) || toggle.id
    || (toggle.getAttribute?toggle.getAttribute('onclick'):'') || '';
}
function _debounceSwitch(toggle){
  const key=_switchKey(toggle), now=Date.now();
  if(!key) return;
  switchCooldown.set(key,now+SWITCH_DEBOUNCE_MS);
  if(!_switchIsBusy(toggle)){
    _setSwitchBusy(toggle,true);
    setTimeout(()=>{_setSwitchBusy(toggle,false);},SWITCH_DEBOUNCE_MS);
  }
}
function initTips(){
  document.addEventListener('click',event=>{
    const toggle=event.target.closest&&event.target.closest('.switch');
    if(!toggle) return;
    const key=_switchKey(toggle), now=Date.now();
    if(!key) return;
    const until=switchCooldown.get(key)||0;
    if(until>now){
      event.preventDefault();
      event.stopImmediatePropagation();
      if(!_switchIsBusy(toggle)){
        _setSwitchBusy(toggle,true);
        setTimeout(()=>{_setSwitchBusy(toggle,false);},until-now);
      }
      return;
    }
    /* Switches rendered with data-command call cmd(..., this), which starts
       the debounce only after a confirmation accepts and the command sends. */
    if(toggle.dataset&&toggle.dataset.command) return;
    switchCooldown.set(key,now+SWITCH_DEBOUNCE_MS);
  },true);
  document.addEventListener('click',event=>{
    const toggle=event.target.closest&&event.target.closest('.switch');
    if(toggle&&!(toggle.dataset&&toggle.dataset.command)){
      _setSwitchBusy(toggle,true);
      setTimeout(()=>{_setSwitchBusy(toggle,false);},SWITCH_DEBOUNCE_MS);
    }
  });
  document.addEventListener('click',event=>{
    const host=event.target.closest&&event.target.closest('[data-tip]');
    if(!host) return;
    /* its own tooltip and those inside it (value, countdown), else the enclosing row's */
    const texts=[host,...host.querySelectorAll('[title]')].map(el=>el.title).filter(Boolean);
    const outer=host.parentElement&&host.parentElement.closest('[title]');
    if(!texts.length&&outer) texts.push(outer.title);
    else if(outer&&outer.title&&!host.title) texts.unshift(outer.title);
    if(texts.length) showToast([...new Set(texts)].join('\n'),false,{kind:'info',ms:7000});
  });
}

/* Restore card states on page load */
document.addEventListener('DOMContentLoaded', function(){
  loadCardStates();
  const demand = document.getElementById('wf-demand');
  if (demand && demand.addEventListener) {
    demand.addEventListener('toggle', function(){
      const collapsed = !demand.open;
      cardStates['wf-demand'] = collapsed;
      saveCardStates();
    });
  }
  /* Apply initial visibility for gs-info-btn and vis toggles */
  if(cardStates['gem-stats']){
    var ib=document.getElementById('gs-info-btn');if(ib)ib.style.display='none';
    var vt=document.getElementById('gs-vis-toggles');if(vt)vt.style.display='none';
  }
  if(document.body&&typeof window!=='undefined'){initCardHeaders();initViews();initTips();}
  /* The page carries the bot's state, so it is usable before the socket is up. */
  const initial=document.getElementById('initial-state');
  if(initial && initial.textContent){
    try{renderBotState(JSON.parse(initial.textContent));}catch(e){console.error('Initial state:',e);}
  }
  connectionLost(true);            // starts the same deadline as a reconnection
  socket.connect();
});

/* ============ STATE UPDATE ============ */
socket.on('bot_state', (data) => {
  // Live state also repairs a stale badge if a connect notification was missed.
  lastStateAt = Date.now();
  botState = data;          // the queue is replayed against this state, not the last one
  connectionUp();
  renderBotState(data);
});
function renderBotState(data){
  botState = data;
  if(typeof updateRunState==='function') updateRunState(data);
  if (!data.started) return;
  updateStatus(data);
  updateWorkflows(data);
  if(typeof nowStore!=='undefined') nowStore.set({bot:data});
  if(typeof updateWatcherList==='function') updateWatcherList(data);
  if(typeof updateGemStatsCard==='function') updateGemStatsCard(data);
  /* Hide/show cards based on startup_defaults visibility flags */
  var gsCard = document.getElementById('card-gem-stats');
  if(gsCard) gsCard.style.display = data.gem_statistics_enabled === false ? 'none' : '';
  var scrCard = document.getElementById('card-screenshot');
  if(scrCard) scrCard.style.display = data.screenshot_visible === false ? 'none' : '';
  /* Unread notices on More */
  var badge = document.getElementById('tab-notices'), count = document.getElementById('notices-count');
  if(badge && count){
    var unread = parseInt(count.textContent, 10) || 0;
    badge.textContent = unread > 99 ? '99+' : String(unread);
    badge.hidden = unread === 0;
    var link = badge.closest && badge.closest('a');
    if(link) link.setAttribute('aria-label', unread ? 'More, '+unread+' unread notice'+(unread===1?'':'s') : 'More');
  }
}

/* ============ TABS ============ */
function switchTab(tab,btnEl){
  /* ── Mobile scroll-anchor: keep card header pinned ── */
  const cardHdr = document.querySelector('#card-config .card-hdr');
  const hdrTop  = cardHdr ? cardHdr.getBoundingClientRect().top : null;

  document.querySelectorAll('.tab-btn').forEach(b=>b.classList.remove('active'));
  document.querySelectorAll('.tab-content').forEach(c=>c.classList.remove('active'));
  document.getElementById('tab-'+tab).classList.add('active');
  if(btnEl) btnEl.classList.add('active');

  /* ── After DOM reflow: restore scroll so card header stays put ── */
  if(cardHdr && hdrTop !== null){
    requestAnimationFrame(()=>{
      const newTop = cardHdr.getBoundingClientRect().top;
      const drift  = newTop - hdrTop;
      if(Math.abs(drift) > 2) window.scrollBy({top: drift, behavior:'instant'});
    });
  }
}

/* ============ HELPERS ============ */
function fmtSec(s){
  s=Math.max(0,Math.round(s));
  const two=n=>String(n).padStart(2,'0');
  if(s>=86400)return`${Math.floor(s/86400)}d${two(Math.floor(s/3600)%24)}h`;
  if(s>=3600)return`${Math.floor(s/3600)}h${two(Math.floor(s/60)%60)}m`;
  return`${Math.floor(s/60)}m${two(s%60)}s`;
}
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
// HTML encoding alone cannot protect a JavaScript string inside an event attribute.
function jsArg(value){return esc(JSON.stringify(String(value)))}

/* ============ RESTART ============ */
function restartBot(){
  if(!confirm('Are you sure you want to restart the bot?'))return;
  fetch('/api/restart',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}).then(r=>r.json()).then(r=>{
    if(r.ok){
      showToast('Restarting… page will reconnect automatically');
      document.getElementById('conn-text').textContent='restarting…';
      document.getElementById('conn-dot').classList.remove('on');
    }else showToast('Restart failed',true);
  }).catch(e=>showToast('Restart error: '+e,true));
}

/* ============ INCIDENT (flight recorder) ============ */
function saveIncident(){
  fetch('/api/incident',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({reason:'manual'})}).then(r=>r.json()).then(r=>{
    if(r.ok)showToast('Incident saved: '+r.path+(r.recorder&&r.recorder.enabled?' ('+r.recorder.frames+' frames)':' (recorder off: state + log only)'));
    else showToast('Incident failed: '+(r.error||''),true);
  }).catch(e=>showToast('Incident error: '+e,true));
}

/* Toasts stack above the bottom bar; a tap dismisses one. options: {kind:'info', ms} */
function showToast(msg,isErr,options){
  const host=document.getElementById('toasts')||document.body;
  const el=document.createElement('div');
  el.className='toast'+(isErr?' err':(options&&options.kind==='info'?' info':''));
  el.textContent=msg;
  el.addEventListener('click',()=>el.remove());
  while(host.children.length>2&&host.id==='toasts') host.firstChild.remove();
  host.appendChild(el);
  setTimeout(()=>el.remove(),(options&&options.ms)||(isErr?6000:3500));
}
