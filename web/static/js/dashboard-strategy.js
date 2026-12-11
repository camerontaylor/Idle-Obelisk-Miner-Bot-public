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
  const prestige=data.prestige.rule==='never'?'never prestiges'
    :`prestiges ${data.prestige.rule==='level'?'at level '+data.prestige.at_level:'by the XP bar'}`;
  const count=data.fields.filter(f=>f.changed).length;
  const source=data.prestige.rule==='never'?'':` Prestige level from ${esc(data.prestige.source)}.`;
  top.innerHTML=`<div class="run-row">
      <div class="run-label"><span class="run-name">Strategy</span><span class="run-key">${esc(prestige)}</span></div>
      <div class="run-ctl"><select id="strat-preset" aria-label="Active strategy" onchange="stratSelect(this.value)">${options}</select></div>
      <div class="strat-note">${esc(preset.note||'')} <span class="strat-eff">Floor mode: ${esc(data.floor_mode)}.${source}</span></div>
    </div>`
    +(count?`<div class="strat-bar"><span>${count} field${count===1?'':'s'} changed from the preset</span><button class="strat-reset" type="button" onclick="stratResetAll()">Reset all</button></div>`:'');
  let html='', group='';
  for(const f of data.fields){
    if(f.group!==group){
      group=f.group;
      html+=`<div class="strat-grp">${esc(group)}</div>`;
    }
    const changed=f.changed?`<span class="strat-changed">changed</span>`:'';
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
  if(payload&&payload.active) stratRender(payload);
  if(message) showToast(message);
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
  fetch('/api/strategy/field',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({key,value})})
    .then(r=>r.json()).then(r=>{
      if(!r.ok) throw new Error(r.error||'not saved');
      stratApply(r,`${f.label}: ${previous} → ${value}`);
    }).catch(error=>{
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
  fetch('/api/strategy/reset',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({key})})
    .then(r=>r.json()).then(r=>{
      if(!r.ok) throw new Error(r.error||'not reset');
      stratApply(r,`${f.label}: back to the preset (${f.preset_value})`);
    }).catch(error=>showToast(`${f.label} not reset: ${error.message||error}`,true));
}

function stratResetAll(){
  if(!confirm('Reset every change on this preset?')) return;
  fetch('/api/strategy/reset',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})
    .then(r=>r.json()).then(r=>{
      if(!r.ok) throw new Error(r.error||'not reset');
      stratApply(r,'Every change reset');
    }).catch(error=>showToast(`Not reset: ${error.message||error}`,true));
}

/* A switch to a prestiging preset needs the owner's confirmation; the API
   refuses the same change without `confirm` (plan section 5 task 6). */
function stratSelect(name){
  const target=(stratData&&stratData.presets||[]).find(p=>p.name===name);
  const prestiging=!!(target&&target.prestiges);
  const already=stratData&&stratData.prestige.rule!=='never';
  const level=target?target.at_level:0;
  if(prestiging&&!already&&!confirm(`This strategy prestiges at level ${level}. Switch?`)){
    const select=document.getElementById('strat-preset');
    if(select&&stratData) select.value=stratData.active;
    return;
  }
  fetch('/api/strategy/active',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({preset:name,confirm:true})})
    .then(r=>r.json()).then(r=>{
      if(!r.ok) throw new Error(r.error||'not switched');
      stratApply(r,`Strategy: ${name}`);
      if(typeof loadRunSettings==='function') loadRunSettings();
    }).catch(error=>{
      showToast(`Strategy not changed: ${error.message||error}`,true);
      if(stratData) stratRender(stratData);
    });
}

function loadStrategy(){
  if(stratBusy()) return;
  fetch('/api/strategy',{cache:'no-store'}).then(r=>r.json()).then(data=>{
    if(!data||!Array.isArray(data.fields)) return;
    stratRender(data);
  }).catch(()=>{});
}

if(typeof document!=='undefined'&&document.addEventListener){
  document.addEventListener('DOMContentLoaded',()=>{
    loadStrategy();
    setInterval(()=>{if(!document.hidden) loadStrategy();},STRAT_REFRESH_MS);
    if(typeof onViewChange==='function') onViewChange(view=>{if(view==='home') loadStrategy();});
  });
}
