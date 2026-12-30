/* ============================================================
   dashboard-strategy.js — the strategy on the dashboard
   (docs/SIMPLIFY_PLAN.md section 3)

   One stored value per switch, drawn wherever a mount names it: the
   Activities card on Home, the section that holds the feature's own
   settings (Stars, Contracts, Prestige, Buying, Chain and drones) and the
   top of the Targets tab. Every copy of a row is drawn from the same
   payload and re-drawn after every change, so two copies cannot disagree.

   A mount is an element with an id and either
     data-strat-section="Stars"            the rows of that layout section, or
     data-strat-rows="key, key"            those rows.
   GET /api/strategy returns the preset, the fields, the three controls
   (Prestige on/off, Sell, Chain) and the layout; POST /api/strategy/field
   saves one field or control, POST /api/strategy/active switches the preset.
   ============================================================ */
const STRAT_REFRESH_MS = 30000;
let stratData = null;
let stratGen = 0;          // bumps on every completed mutation (CR F13)
let stratDeferred = null;  // payload accepted while the owner was editing (CR F12)

/* A row is a stored field or one of the controls over stored fields. */
function stratField(key){
  if(!stratData) return undefined;
  return (stratData.controls&&stratData.controls[key])||stratData.fields.find(f=>f.key===key);
}
function stratMounts(){
  if(typeof document==='undefined'||!document.querySelectorAll) return [];
  return Array.from(document.querySelectorAll('[data-strat-section],[data-strat-rows]'));
}
function stratBusy(){
  const active=typeof document!=='undefined'&&document.activeElement;
  return !!(active&&active.tagName==='INPUT'&&active.closest
            &&active.closest('[data-strat-section],[data-strat-rows]'));
}

const STRAT_CHOICE_TEXT={'chain.mode':{running:'running',paused:'paused',from_floor:'running from floor'}};
function stratChoiceText(key,choice){
  return (STRAT_CHOICE_TEXT[key]&&STRAT_CHOICE_TEXT[key][choice])||choice;
}

/* The control of one row. `place` is the mount's id: a row drawn twice needs two element ids. */
function stratControl(f,place){
  const id=`strat-${place}-${f.key}`, key=jsArg(f.key);
  if(f.kind==='bool'){
    return `<button class="switch ${f.value?'on':'off'}" id="${esc(id)}" type="button" role="switch" aria-checked="${f.value?'true':'false'}" aria-label="${esc(f.label)}" onclick="stratToggle(${key})">${f.value?'On':'Off'}</button>`;
  }
  if(f.kind==='choice'||f.kind==='chain'){
    const options=f.choices.map(c=>`<option value="${esc(c)}"${c===f.value?' selected':''}>${esc(stratChoiceText(f.key,c))}</option>`).join('');
    const select=`<select id="${esc(id)}" aria-label="${esc(f.label)}" onchange="stratChoose(${key},this.value)">${options}</select>`;
    if(f.kind!=='chain'||f.value!=='from_floor') return select;
    /* Chain running from a floor: the floor beside the choice. */
    return select+`<input id="${esc(id)}-floor" type="number" inputmode="numeric" step="1" min="${esc(f.min)}" max="${esc(f.max)}" value="${esc(f.floor)}" aria-label="Chain from floor" onchange="stratChainFloor(this.value)">`;
  }
  const limits=(f.min!=null?` min="${esc(f.min)}"`:'')+(f.max!=null?` max="${esc(f.max)}"`:'');
  /* "At level" 0 is the XP rule, not "no level": say so beside the number. */
  const note=f.key==='prestige.at_level'&&f.value===0?'<span class="strat-tag">by XP</span>':'';
  return note+`<input id="${esc(id)}" type="number" inputmode="numeric" step="1"${limits} value="${esc(f.value)}" aria-label="${esc(f.label)}" onchange="stratSet(${key},this.value)">`;
}

function stratResetButton(f){
  if(!f.changed||f.control) return '';
  return `<button class="strat-reset" type="button" title="Back to the preset's value (${esc(f.preset_value)})" aria-label="Reset ${esc(f.label)}" onclick="stratReset(${jsArg(f.key)})">reset</button>`;
}

/* One row: name, description (the plan's wording, always readable on a phone), control. */
function stratRowHtml(f,place){
  const changed=f.changed?'<span class="strat-changed">not preset</span>':'';
  let html=`<div class="run-row strat-row" data-strat-row="${esc(f.key)}">
      <div class="run-label"><span class="run-name">${esc(f.label)}${changed}</span><span class="run-desc">${esc(f.hint)}</span></div>
      <div class="run-ctl">${stratControl(f,place)}${stratResetButton(f)}</div>
    </div>`;
  // Read-only companion to the stored Buy All limit: the pets and Happy-Bot
  // floor modes derive "every pass" instead (features/policy/strategy.Buy).
  if(f.key==='buy.buy_all_passes'){
    html+=`<div class="run-row strat-ro" data-strat-row="buy-all-unlimited">
        <div class="run-label"><span class="run-name">Buy All every pass (pets/happybot)</span><span class="run-desc">derived from the floor mode</span></div>
        <div class="run-ctl"><span class="strat-value">${stratData.buy_all_unlimited?'On':'Off'}</span></div>
      </div>`;
  }
  return html;
}

function stratSectionRows(section){
  const entry=(stratData.layout||[]).find(s=>s.section===section);
  return entry?entry.rows:[];
}

/* What a section is doing, for its card header while it is closed. */
function stratSummary(section){
  const value=key=>{const f=stratField(key);return f?f.value:undefined;};
  const p=stratData.prestige||{};
  if(section==='Prestige'){
    if(p.rule==='never') return 'off';
    return (p.rule==='level'?'at level '+p.at_level:'by XP')
      +(p.after_minutes>0?`, or after ${p.after_minutes} min`:'')
      +(p.at_floor>0?`, or at floor ${p.at_floor}`:'');
  }
  if(section==='Stars'){
    const parts=[value('activities.star_park')?'park on buffs':'',value('activities.star_follow')?'follow floors':''].filter(Boolean);
    return parts.join(', ')||'off';
  }
  if(section==='Contracts'){
    const parts=[value('activities.delve')?'farming':'',value('buy.contracts_on')?'buys ('+value('buy.contracts')+')':''].filter(Boolean);
    return parts.join(', ')||'off';
  }
  if(section==='Buying'){
    const sell=value('sell.mode');
    const parts=[value('buy.upgrades')?'upgrades':'craft only',sell&&sell!=='off'?'sell '+sell:''].filter(Boolean);
    return parts.join(', ');
  }
  if(section==='Chain and drones'){
    const chain=stratField('chain.mode')||{};
    return 'Chain '+(chain.value==='from_floor'?'from floor '+chain.floor:chain.value||'');
  }
  return '';
}

function stratRender(data){
  stratData = data;
  if(typeof document==='undefined') return;
  for(const mount of stratMounts()){
    const keys=mount.dataset.stratSection?stratSectionRows(mount.dataset.stratSection)
      :String(mount.dataset.stratRows||'').split(',').map(k=>k.trim()).filter(Boolean);
    mount.innerHTML=keys.map(stratField).filter(Boolean).map(f=>stratRowHtml(f,mount.id)).join('');
  }
  if(document.querySelectorAll){
    document.querySelectorAll('[data-strat-summary]').forEach(el=>{el.textContent=stratSummary(el.dataset.stratSummary);});
  }
  const top=document.getElementById('strat-top');
  if(!top) return;
  const preset=data.presets.find(p=>p.name===data.active)||{};
  const options=data.presets.map(p=>`<option value="${esc(p.name)}"${p.name===data.active?' selected':''}>${esc(p.label)}</option>`).join('');
  /* The two limits (plan S2) only count while the rule prestiges; 0 is off. */
  const limits=(data.prestige.after_minutes>0?`, or after ${data.prestige.after_minutes} min`:'')
    +(data.prestige.at_floor>0?`, or at floor ${data.prestige.at_floor}`:'');
  const prestige=data.prestige.rule==='never'?'never prestiges'
    :`prestiges ${data.prestige.rule==='level'?'at level '+data.prestige.at_level:'by the XP bar'}${limits}`;
  const count=data.fields.filter(f=>f.changed).length;
  /* The bot runs on the conservative fallback and this card shows that same
     record (prestige never, no activities), not the deep preset's defaults
     (review follow-up 4, CR F8). */
  const unavailable=data.store_unavailable
    ? '<div class="strat-warn" role="alert">strategy store unavailable: the bot runs on the conservative fallback (no prestige, no activities). Fix config/user_settings.json; a change here writes a new store.</div>'
    : '';
  top.innerHTML=unavailable+`<div class="run-row">
      <div class="run-label"><span class="run-name">Strategy</span><span class="run-desc">${esc(prestige)}</span></div>
      <div class="run-ctl"><select id="strat-preset" aria-label="Active strategy" onchange="stratSelect(this.value)">${options}</select></div>
      <div class="strat-note">${esc(preset.note||'')}</div>
    </div>`
    +(count?`<div class="strat-bar"><span>${count} setting${count===1?'':'s'} ${count===1?'differs':'differ'} from the preset (saved)</span><button class="strat-reset" type="button" onclick="stratResetAll()">Reset all</button></div>`:'');
}

/* Every copy of a row carries the save state. */
function stratMark(key,state){
  if(typeof document==='undefined'||!document.querySelectorAll) return;
  document.querySelectorAll('[data-strat-row]').forEach(row=>{
    if(row.dataset.stratRow!==key) return;
    row.dataset.state=state;
    if(state==='saved') setTimeout(()=>{if(row.dataset.state==='saved') delete row.dataset.state;},1800);
  });
}

/* Workflows whose switch is an activity: where its one control is. */
const STRAT_WORKFLOW_ROWS={
  target_upgrade:{name:'Build targets',where:'on the Targets tab',view:'targets',mount:'strat-targets'},
  contracts_delve:{name:'Contract farming',where:'on Home, under Contracts',view:'home',card:'contracts'},
  contracts_buy:{name:'Contract buys',where:'on Home, under Contracts',view:'home',card:'contracts'},
  auto_prestige:{name:'Prestige',where:'on Home, under Prestige',view:'home',card:'prestige'},
};
function stratGoto(slug){
  const target=STRAT_WORKFLOW_ROWS[slug];
  if(!target||typeof document==='undefined') return;
  if(typeof showView==='function') showView(target.view);
  let el=target.mount?document.getElementById(target.mount):null;
  if(target.card){
    const body=document.getElementById('body-'+target.card);
    if(body&&body.classList.contains('collapsed')&&typeof toggleCard==='function') toggleCard(target.card);
    el=document.getElementById('card-'+target.card);
  }
  if(el&&el.scrollIntoView) el.scrollIntoView({block:'start',behavior:'smooth'});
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

function stratSet(key,raw,extra){
  const f=stratField(key);
  if(!f) return;
  let value=raw;
  if(f.kind==='int'){
    value=Number(raw);
    if(String(raw).trim()===''||!Number.isInteger(value)||(f.min!=null&&value<f.min)||(f.max!=null&&value>f.max)){
      showToast(`${f.label}: enter a whole number from ${f.min} to ${f.max}`,true);
      if(stratData) stratRender(stratData);
      return;
    }
  }
  if(value===f.value&&!extra) return;
  const previous=f.value;
  stratMark(key,'saving');
  const shown=v=>typeof v==='boolean'?(v?'on':'off'):stratChoiceText(key,v);
  return stratSend('/api/strategy/field',Object.assign({key,value},extra||{}),
                   ()=>`${f.label}: ${shown(previous)} → ${shown(value)}${extra&&extra.floor?' '+extra.floor:''}`)
    .then(reply=>{if(reply) stratMark(key,'saved');return reply;})
    .catch(error=>{
      /* Put every copy of the row back to what is stored. */
      if(stratData) stratRender(stratData);
      stratMark(key,'error');
      showToast(`${f.label} not changed: ${error.message||error}`,true);
    });
}

function stratToggle(key){
  const f=stratField(key);
  if(f) return stratSet(key,!f.value);
}

/* A select: the Chain control needs a floor when "running from floor" is chosen. */
function stratChoose(key,value){
  const f=stratField(key);
  if(!f) return;
  if(f.kind==='chain'&&value==='from_floor'){
    return stratSet(key,value,{floor:f.floor>0?f.floor:60});
  }
  return stratSet(key,value);
}

function stratChainFloor(raw){
  const f=stratField('chain.mode'), floor=Number(raw);
  if(!f) return;
  if(String(raw).trim()===''||!Number.isInteger(floor)||floor<f.min||floor>f.max){
    showToast(`Chain from floor: enter a whole number from ${f.min} to ${f.max}`,true);
    if(stratData) stratRender(stratData);
    return;
  }
  if(floor===f.floor) return;
  return stratSet('chain.mode','from_floor',{floor});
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
