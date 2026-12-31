/* ============================================================
   dashboard-run.js — the live settings in Plan, Run
   The values that change between runs (config/registry.py QUICK). Each has a
   place: the section that holds its feature's switches (Stars, Prestige,
   Buying) or the "Run settings" card. A host is an element with
   data-run-place="stars". GET /api/config/live lists the fields with the
   value in use; a change is posted to /api/config/settings/patch, which
   saves it to user_settings.json and applies it at once (no restart).
   ============================================================ */
const RUN_REFRESH_MS = 30000;
const RUN_STEP_DELAY_MS = 700;     /* stepper taps are sent once they stop */
let runFields = [];
const runTimers = {};
/* One save per field at a time: a change made while one is on its way is kept (the
   latest only) and sent when the reply is in, so the bot ends on the last value asked for. */
const runSaving = {}, runQueued = {};

function runField(key){return runFields.find(f=>f.key===key);}
function runBusy(){
  const active=typeof document!=='undefined'&&document.activeElement;
  /* a number being typed (a select or switch keeps the focus after its change was sent) */
  return Object.keys(runTimers).length>0 || Object.keys(runSaving).length>0 || !!(active&&active.tagName==='INPUT'&&active.closest&&active.closest('[data-run-place]'));
}

function runControl(field){
  const key=esc(field.key), id=`run-${key}`;
  if(field.kind==='bool'){
    return `<button class="switch ${field.value?'on':'off'}" id="${id}" type="button" role="switch" aria-checked="${field.value?'true':'false'}" onclick="runToggle(${jsArg(field.key)})">${esc(field.label)}</button>`;
  }
  if(field.kind==='choice'){
    const options=field.choices.map(c=>`<option value="${esc(c)}"${c===field.value?' selected':''}>${esc(c)}</option>`).join('');
    return `<select id="${id}" aria-label="${esc(field.label)}" onchange="runSet(${jsArg(field.key)},this.value)">${options}</select>`;
  }
  if(field.kind==='tags'){
    return tagListHtml(id,field,field.value,field.label,list=>runSet(field.key,list));
  }
  const limits=(field.min!=null?` min="${esc(field.min)}"`:'')+(field.max!=null?` max="${esc(field.max)}"`:'');
  return `<button class="run-step" type="button" aria-label="Decrease ${esc(field.label)}" onclick="runStep(${jsArg(field.key)},-1)">${icon('minus')}</button>`
    +`<input id="${id}" type="number" inputmode="${field.kind==='int'?'numeric':'decimal'}" step="${field.kind==='int'?1:'any'}"${limits} value="${esc(field.value)}" aria-label="${esc(field.label)}" onchange="runSet(${jsArg(field.key)},this.value)">`
    +`<button class="run-step" type="button" aria-label="Increase ${esc(field.label)}" onclick="runStep(${jsArg(field.key)},1)">${icon('plus')}</button>`;
}

/* A row shows its name and unit; the setting's key is not printed (tap the
   name for the description). */
function runRowHtml(field){
  const under=esc(field.unit||'');
  return `<div class="run-row${field.kind==='tags'?' run-wide':''}" id="run-row-${esc(field.key)}">
      <div class="run-label" onclick="runHint(${jsArg(field.key)})" title="${esc(field.hint)}"><span class="run-name">${esc(field.label)}</span>${under?`<span class="run-key">${under}</span>`:''}</div>
      <div class="run-ctl">${runControl(field)}</div>
      <div class="run-hint" id="run-hint-${esc(field.key)}" hidden>${esc(field.hint)}${field.kind==='int'||field.kind==='float'?` Range ${esc(field.min)} to ${esc(field.max)}.`:''}</div>
    </div>`;
}

/* Each field is drawn once, in the host of its place; a field whose host is
   not on the page falls back to the Run settings card, never out of sight. */
function renderRunSettings(fields){
  runFields=fields;
  const card=document.getElementById('run-rows');
  const hosts=document.querySelectorAll?Array.from(document.querySelectorAll('[data-run-place]')):[];
  const places=new Set(hosts.map(host=>host.dataset.runPlace));
  const placeOf=field=>places.has(field.place)?field.place:'run';
  for(const host of hosts){
    if(host===card) continue;
    host.innerHTML=fields.filter(field=>placeOf(field)===host.dataset.runPlace).map(runRowHtml).join('');
  }
  if(!card) return;
  card.innerHTML=fields.filter(field=>placeOf(field)==='run').map(runRowHtml).join('')
    || '<div class="scr-placeholder">No run settings</div>';
}

function runHint(key){
  const hint=document.getElementById('run-hint-'+key);
  if(hint) hint.hidden=!hint.hidden;
}

function runMark(key,state){
  const row=document.getElementById('run-row-'+key);
  if(!row) return;
  row.dataset.state=state;
  if(state==='saved') setTimeout(()=>{if(row.dataset.state==='saved') delete row.dataset.state;},1800);
}

/* Show `value` in the row's control (after a save, a failed save or a refresh). */
function runShow(field,value){
  field.value=value;
  const el=document.getElementById('run-'+field.key);
  if(!el) return;
  if(field.kind==='bool'){
    el.classList.toggle('on',!!value);el.classList.toggle('off',!value);
    el.setAttribute('aria-checked',value?'true':'false');
  }else if(field.kind==='tags'){
    /* a newer edit is waiting to be sent: the chips already show it, and the next edit builds on it */
    if(!(field.key in runQueued)) tagListSet('run-'+field.key,value);
  }
  else el.value=value;
}

function runSame(a,b){
  return Array.isArray(a)||Array.isArray(b)?JSON.stringify(a)===JSON.stringify(b):a===b;
}
function runText(value){return Array.isArray(value)?(value.join(', ')||'(none)'):value;}

function runSet(key,raw){
  const field=runField(key);
  if(!field) return;
  let value=raw;
  if(field.kind==='int'||field.kind==='float'){
    value=Number(String(raw).replace(',','.'));
    if(String(raw).trim()===''||!Number.isFinite(value)||(field.kind==='int'&&!Number.isInteger(value))
       ||(field.min!=null&&value<field.min)||(field.max!=null&&value>field.max)){
      showToast(`${field.label}: enter ${field.kind==='int'?'a whole number':'a number'} from ${field.min} to ${field.max}`,true);
      runShow(field,field.value);
      return;
    }
  }
  if(runSaving[key]){runQueued[key]=value;return;}
  if(runSame(value,field.value)) return;
  const previous=field.value;
  runSaving[key]=true;
  runSaves++;
  runMark(key,'saving');
  fetch('/api/config/settings/patch',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({[field.section]:{[key]:value}})})
    .then(r=>r.json()).then(r=>{
      if(!r.ok) throw new Error(r.error||'not saved');
      runShow(field,value);
      runMark(key,'saved');
      showToast(`${field.label}: ${runText(previous)} → ${runText(value)} (applied)`);
      if(typeof settingsApplied==='function') settingsApplied({[field.section]:{[key]:value}});
    }).catch(error=>{
      runShow(field,previous);
      runMark(key,'error');
      showToast(`${field.label} not changed: ${error.message||error}`,true);
    }).then(()=>{
      delete runSaving[key];
      if(!(key in runQueued)) return;
      const next=runQueued[key];
      delete runQueued[key];
      if(runSame(next,field.value)) runShow(field,field.value);   /* e.g. a failed save put the control back */
      else runSet(key,next);
    });
}

function runToggle(key){
  const field=runField(key);
  if(field) runSet(key,!field.value);
}

/* Steppers change the shown number at once and send it when the taps stop. */
function runStep(key,delta){
  const field=runField(key), el=document.getElementById('run-'+key);
  if(!field||!el) return;
  let value=(Number(el.value)||0)+delta;
  if(field.min!=null) value=Math.max(field.min,value);
  if(field.max!=null) value=Math.min(field.max,value);
  el.value=value;
  clearTimeout(runTimers[key]);
  runTimers[key]=setTimeout(()=>{delete runTimers[key];runSet(key,el.value);},RUN_STEP_DELAY_MS);
}

/* Refresh from the bot: first load renders, later loads only update values (another
   browser or a hand edit may have changed them), never while the card is being edited. */
let runSaves=0;                    /* a read asked before a save may still hold the old value */
function loadRunSettings(){
  if(runBusy()) return;
  const saves=runSaves;
  fetch('/api/config/live',{cache:'no-store'}).then(r=>r.json()).then(data=>{
    if(!data||!Array.isArray(data.fields)||runBusy()||saves!==runSaves) return;
    const same=runFields.length===data.fields.length&&data.fields.every((f,i)=>runFields[i].key===f.key);
    if(!same){renderRunSettings(data.fields);return;}
    for(const fresh of data.fields){
      const field=runField(fresh.key);
      if(!runSame(field.value,fresh.value)) runShow(field,fresh.value);
    }
  }).catch(()=>{});
}

if(typeof document!=='undefined'&&document.addEventListener){
  document.addEventListener('DOMContentLoaded',()=>{
    loadRunSettings();
    setInterval(()=>{if(!document.hidden) loadRunSettings();},RUN_REFRESH_MS);
    if(typeof onViewChange==='function') onViewChange(view=>{if(view==='run') loadRunSettings();});
  });
}
