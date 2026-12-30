/* ============================================================
   dashboard-strategy.js — Home card "Strategy" (phase 2)
   The active preset and its fields (config/strategies.py). The strategy
   store in config/user_settings.json is the source the bot reads;
   GET /api/strategy returns the preset, the effective prestige and the
   fields, POST /api/strategy/field saves one override, POST
   /api/strategy/active switches the preset.
   ============================================================ */
const STRAT_REFRESH_MS = 30000;
let stratData = null;
let stratGen = 0;          // bumps on every completed mutation (CR F13)
let stratDeferred = null;  // payload accepted while the owner was editing (CR F12)

function stratField(key){return stratData && stratData.fields.find(f=>f.key===key);}
function stratBusy(){
  const active=typeof document!=='undefined'&&document.activeElement;
  return !!(active&&active.tagName==='INPUT'&&active.closest&&active.closest('#body-strat'));
}

function stratControl(f){
  const id='strat-'+f.key;
  if(f.kind==='bool'){
    return `<button class="switch ${f.value?'on':'off'}" id="${esc(id)}" type="button" role="switch" aria-checked="${f.value?'true':'false'}" onclick="stratToggle(${jsArg(f.key)})">${f.value?'On':'Off'}</button>`;
  }
  if(f.kind==='choice'){
    const options=f.choices.map(c=>`<option value="${esc(c)}"${c===f.value?' selected':''}>${esc(c)}</option>`).join('');
    return `<select id="${esc(id)}" aria-label="${esc(f.label)}" onchange="stratSet(${jsArg(f.key)},this.value)">${options}</select>`;
  }
  const limits=(f.min!=null?` min="${esc(f.min)}"`:'')+(f.max!=null?` max="${esc(f.max)}"`:'');
  return `<input id="${esc(id)}" type="number" inputmode="numeric" step="1"${limits} value="${esc(f.value)}" aria-label="${esc(f.label)}" onchange="stratSet(${jsArg(f.key)},this.value)">`;
}

function stratResetButton(f){
  if(!f.changed) return '';
  return `<button class="strat-reset" type="button" title="Back to the preset's value (${esc(f.preset_value)})" aria-label="Reset ${esc(f.label)}" onclick="stratReset(${jsArg(f.key)})">reset</button>`;
}

function stratRender(data){
  stratData = data;
  const top=document.getElementById('strat-top'), rows=document.getElementById('strat-rows');
  if(!top||!rows) return;
  const preset=data.presets.find(p=>p.name===data.active)||{};
  const options=data.presets.map(p=>`<option value="${esc(p.name)}"${p.name===data.active?' selected':''}>${esc(p.label)}</option>`).join('');
  /* The two limits (plan S2) only count while the rule prestiges; 0 is off. */
  const limits=(data.prestige.after_minutes>0?`, or after ${data.prestige.after_minutes} min`:'')
    +(data.prestige.at_floor>0?`, or at floor ${data.prestige.at_floor}`:'');
  const prestige=data.prestige.rule==='never'?'never prestiges'
    :`prestiges ${data.prestige.rule==='level'?'at level '+data.prestige.at_level:'by the XP bar'}${limits}`;
  const count=data.fields.filter(f=>f.changed).length;
  const source=data.prestige.rule==='never'?'':` Prestige level from ${esc(data.prestige.source)}.`;
  /* The bot runs on the conservative fallback and this card shows that same
     record (prestige never, no activities), not the deep preset's defaults
     (review follow-up 4, CR F8). */
  const unavailable=data.store_unavailable
    ? '<div class="strat-warn" role="alert">strategy store unavailable: the bot runs on the conservative fallback (no prestige, no activities). Fix config/user_settings.json; a change here writes a new store.</div>'
    : '';
  top.innerHTML=unavailable+`<div class="run-row">
      <div class="run-label"><span class="run-name">Strategy</span><span class="run-key">${esc(prestige)}</span></div>
      <div class="run-ctl"><select id="strat-preset" aria-label="Active strategy" onchange="stratSelect(this.value)">${options}</select></div>
      <div class="strat-note">${esc(preset.note||'')} <span class="strat-eff">Floor mode: ${esc(data.floor_mode)}.${source}</span></div>
    </div>`
    +(count?`<div class="strat-bar"><span>${count} field${count===1?'':'s'} ${count===1?'differs':'differ'} from the preset (saved)</span><button class="strat-reset" type="button" onclick="stratResetAll()">Reset all</button></div>`:'');
  let html='', group='';
  for(const f of data.fields){
    if(f.group!==group){
      group=f.group;
      html+=`<div class="strat-grp">${esc(group)}</div>`;
    }
    const changed=f.changed?`<span class="strat-changed">not preset</span>`:'';
    html+=`<div class="run-row" id="strat-row-${esc(f.key)}">
        <div class="run-label" onclick="stratHint(${jsArg(f.key)})" title="${esc(f.hint)}"><span class="run-name">${esc(f.label)}${changed}</span><span class="run-key">${esc(f.key)}${f.changed?' · preset '+esc(String(f.preset_value)):''}</span></div>
        <div class="run-ctl">${stratControl(f)}${stratResetButton(f)}</div>
        <div class="run-hint" id="strat-hint-${esc(f.key)}" hidden>${esc(f.hint)}</div>
      </div>`;
    // Read-only companion to the stored Buy All limit: the pets and Happy-Bot
    // floor modes derive "every pass" instead (features/policy/strategy.Buy).
    if(f.key==='buy.buy_all_passes'){
      html+=`<div class="run-row strat-ro" id="strat-row-buy-all-unlimited">
          <div class="run-label"><span class="run-name">Buy All every pass (pets/happybot)</span><span class="run-key">derived from the floor mode</span></div>
          <div class="run-ctl"><span class="strat-value">${data.buy_all_unlimited?'On':'Off'}</span></div>
        </div>`;
    }
  }
  rows.innerHTML=html;
}

function stratHint(key){
  const hint=document.getElementById('strat-hint-'+key);
  if(hint) hint.hidden=!hint.hidden;
}

function stratMark(key,state){
  const row=document.getElementById('strat-row-'+key);
  if(!row) return;
  row.dataset.state=state;
  if(state==='saved') setTimeout(()=>{if(row.dataset.state==='saved') delete row.dataset.state;},1800);
}

function stratApply(payload,message){
  if(payload&&payload.active){
    /* Do not replace a control the owner is typing into: keep the accepted
       payload and render it once editing ends (review follow-up 4, CR F12). */
    if(stratBusy()) stratDeferred=payload;
    else stratRender(payload);
  }
  if(message) showToast(message);
}

function stratFlush(){
  if(stratDeferred&&!stratBusy()){
    const payload=stratDeferred;
    stratDeferred=null;
    stratRender(payload);
  }
}

function stratSet(key,raw){
  const f=stratField(key);
  if(!f) return;
  let value=raw;
  if(f.kind==='int'){
    value=Number(raw);
    if(String(raw).trim()===''||!Number.isInteger(value)||(f.min!=null&&value<f.min)||(f.max!=null&&value>f.max)){
      showToast(`${f.label}: enter a whole number from ${f.min} to ${f.max}`,true);
      const el=document.getElementById('strat-'+key);
      if(el) el.value=f.value;
      return;
    }
  }
  if(value===f.value) return;
  const previous=f.value;
  stratMark(key,'saving');
  return stratSend('/api/strategy/field',{key,value},()=>`${f.label}: ${previous} → ${value}`)
    .catch(error=>{
      stratMark(key,'error');
      const el=document.getElementById('strat-'+key);
      if(el){if(f.kind==='bool'){el.classList.toggle('on',!!previous);el.classList.toggle('off',!previous);}else el.value=previous;}
      showToast(`${f.label} not changed: ${error.message||error}`,true);
    });
}

function stratToggle(key){
  const f=stratField(key);
  if(f) stratSet(key,!f.value);
}

function stratReset(key){
  const f=stratField(key);
  if(!f) return;
  return stratSend('/api/strategy/reset',{key},()=>`${f.label}: back to the preset (${f.preset_value})`)
    .catch(error=>showToast(`${f.label} not reset: ${error.message||error}`,true));
}

function stratResetAll(){
  if(!confirm('Reset every change on this preset?')) return;
  return stratSend('/api/strategy/reset',{all:true},()=> 'Every change reset')
    .catch(error=>showToast(`Not reset: ${error.message||error}`,true));
}

/* One POST path for every store change. `confirm` is sent only after the
   owner clicked OK in the browser confirm, and the prompt text comes from the
   server's 409 (the target preset's effective rule, overrides included), not
   from a base preset. The server refuses without it (plan section 5 task 6;
   review follow-up 2, CR F5). */
function stratSend(url,body,okText){
  /* The preset the card showed, captured once: a refresh between the first
     POST and the confirm retry must not send the new preset with the old
     edit (the server would land it on a preset the owner did not pick). */
  const preset=stratData&&stratData.active;
  const post=extra=>fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(Object.assign({preset},body,extra))})
    .then(r=>r.json().then(data=>({status:r.status,data})));
  return post({}).then(reply=>{
    if(reply.status===409&&reply.data&&reply.data.needs_confirm){
      const need=reply.data;
      if(!stratAsk(need)){if(stratData) stratRender(stratData); return null;}
      /* The confirmation is bound to what the owner was shown: the server
         compares this candidate and asks again if it changed meanwhile
         (review follow-up 4, CR F4). */
      return post({confirm:true,expect:{preset:need.preset,rule:need.rule,at_level:need.at_level}});
    }
    return reply;
  }).then(reply=>{
    if(!reply) return null;
    if(reply.status===409&&reply.data&&reply.data.needs_confirm){
      /* The change would now arm something else: nothing was written. */
      loadStrategy();
      showToast(reply.data.error||'the change would now arm something else; try again',true);
      return null;
    }
    if(reply.status===409&&reply.data&&reply.data.stale){
      /* The active preset changed in another tab or by an earlier click:
         reload the card with the server's preset and ask again. */
      loadStrategy();
      showToast(reply.data.error||'the preset changed; repeat the change',true);
      return null;
    }
    if(!reply.data||!reply.data.ok) throw new Error((reply.data&&reply.data.error)||'not saved');
    stratGen++;                            // a GET started before this is stale
    stratApply(reply.data,okText?okText(reply.data):null);
    if(typeof loadRunSettings==='function') loadRunSettings();
    return reply.data;
  });
}

function stratAsk(need){
  const what=need.rule==='level'?`prestiges at level ${need.at_level}`
    :need.rule==='xp'?'prestiges by the XP bar':'would start prestiging';
  return confirm(`${need.preset||'This strategy'} ${what}. Continue?`);
}

function stratSelect(name){
  return stratSend('/api/strategy/active',{preset:name},()=>`Strategy: ${name}`)
    .catch(error=>{
      showToast(`Strategy not changed: ${error.message||error}`,true);
      if(stratData) stratRender(stratData);
    });
}

function loadStrategy(){
  if(stratBusy()) return;
  const gen=stratGen;
  fetch('/api/strategy',{cache:'no-store'}).then(r=>r.json()).then(data=>{
    if(!data||!Array.isArray(data.fields)) return;
    /* The owner may have started editing while this was in flight, or a
       mutation may have completed after it began: keep what is on screen
       (review follow-up 3, CR F3; follow-up 4, CR F13). */
    if(stratBusy()||gen!==stratGen) return;
    stratRender(data);
  }).catch(()=>{});
}

if(typeof document!=='undefined'&&document.addEventListener){
  document.addEventListener('DOMContentLoaded',()=>{
    loadStrategy();
    setInterval(()=>{if(!document.hidden) loadStrategy();},STRAT_REFRESH_MS);
    if(typeof onViewChange==='function') onViewChange(view=>{if(view==='home') loadStrategy();});
    document.addEventListener('focusout',()=>setTimeout(stratFlush,0),true);
  });
}
