/* ============================================================
   dashboard-run-view.js — the Run page, drawn with Preact
   The strategy, then three groups of rows with their switch (config/strategies.py
   LAYOUT): the activities, of which the bot does one at a time, in the order
   the owner drags them into; what it does beside them; and settings. A row
   with settings of its own opens them; switching and opening are separate
   buttons. The store does the rest (dashboard-run-store.js).
   For other pages: `StrategySelect`, `StrategyWarning`, `StrategySwitch` and `runStore`. An element
   that shows one of them needs data-needs~="run": it is refreshed while it is seen.
   ============================================================ */
const RUN_REFRESH_MS=30000;
const RUN_VIEW='run';                 /* the view that holds #run-page */
const RUN_ORDER='activities.order';   /* the keys of the activities, first = gets the miner first */
const RUN_STAR_RULES=['activities.star_park.super_star','activities.star_park.spawn_rate','activities.star_follow'];
const runStore=createRunStore({ask:text=>confirm(text),say:(text,bad)=>showToast(text,bad),
  changed:patch=>{if(patch) settingsApplied(patch); else combosStore.load();}});
const useRun=()=>useStore(runStore);

/* ---------- words ---------- */
const plural=(n,word)=>`${n} ${word}${n===1?'':'s'}`;
function runPrestigeText({rule,at_level:level,after_minutes:minutes,at_floor:floor}){
  if(rule==='never') return '';
  return (rule==='level'?`at level ${level}`:'by the XP bar')+(minutes>0?`, or after ${minutes} min`:'')+(floor>0?`, or at floor ${floor}`:'');
}
/* What an activity is set to, on its closed row while it is on. */
function runSummary(key,{strategy}){
  const value=k=>(runStore.field(k)||{}).value;
  if(!value(key)) return '';
  if(key==='prestige.on') return runPrestigeText(strategy.prestige).replace(/^./,first=>first.toUpperCase());
  if(key==='buy.contracts_on') return runText(runStore.field('buy.contracts'),value('buy.contracts'),strategy.choice_names);
  if(key==='activities.hold') return value('activities.hold.floor')>0?`Floor ${value('activities.hold.floor')}`:'';
  if(key==='activities.star_park'){
    const rules=RUN_STAR_RULES.filter(value).map(rule=>runStore.field(rule).label), priority=runStore.field('STAR_PRIORITY');
    if(!rules.length) return 'No rule is on, so it does nothing';
    return (value('activities.star_follow')?'Always':rules.join(' or '))
      +(priority&&priority.value.length?`. First: ${runText(priority,priority.value.slice(0,3))}${priority.value.length>3?', …':''}`:'');
  }
  return '';
}

const strategyPreset=strategy=>strategy.presets.find(p=>p.name===strategy.active)||{};
function strategyPrestige({prestige}){const text=runPrestigeText(prestige);return text?`Prestiges ${text}`:'Never prestiges';}

/* ---------- one field ---------- */
function RunControl({field,state}){
  const {key}=field, label=runName(field), value=runStore.shown(key), save=next=>runStore.save(key,next);
  if(field.kind==='bool') return html`<${Switch} label=${label} on=${value} onToggle=${save} />`;
  if(field.kind==='choice'&&String(field.choices)==='off,on') return html`<${Switch} label=${label} on=${value==='on'} onToggle=${on=>save(on?'on':'off')} />`;
  if(field.kind==='choice'||field.kind==='chain')
    return html`<${Select} label=${label} value=${value} choices=${field.choices} names=${(state.strategy.choice_names||{})[key]} onPick=${save} />`;
  return html`<${Stepper} label=${label} value=${String(value)} inputmode=${field.kind==='int'?'numeric':'decimal'}
    onInput=${text=>runStore.type(key,text)} onChange=${()=>runStore.commit(key)} onStep=${by=>runStore.step(key,by)} />`;
}
const RunMark=({mark})=>mark?html` <span class=${`run-mark ${mark}`} role="status">${{saving:'saving…',saved:'saved',error:'not saved'}[mark]}</span>`:null;

/* A setting: name, what it does, control. A list of tags takes a line of its own. */
function RunSetting({id,state}){
  const field=runStore.field(id);
  if(!field) return null;
  const words=html`<div class="row-main"><span class="row-name">${field.label}<${RunMark} mark=${state.marks[id]} /></span>
    <span class="row-sub">${field.text??field.hint}</span></div>`;
  if(field.kind==='tags') return html`<div class="row run-wide">${words}
    <${TagList} field=${field} value=${runStore.shown(id)} label=${field.label} onChange=${next=>runStore.save(id,next)} /></div>`;
  return html`<div class="row" data-run=${id}>${words}
    ${id==='prestige.at_level'&&field.value===0?html`<span class="chip">by XP</span>`:null}
    <${RunControl} field=${field} state=${state} /></div>`;
}

/* ---------- a row ---------- */
/* `place`, `grip` and `shift` are for a row that can be dragged. */
function RunActivity({id,settings,state,place,grip,shift}){
  const field=runStore.field(id);
  if(!field) return null;
  const open=state.open===id, summary=runSummary(id,state), body=`run-settings-${id}`;
  const words=html`<span class="row-main"><span class="row-name">${field.label}<${RunMark} mark=${state.marks[id]} /></span>
    <span class="row-sub">${field.hint}</span>${summary?html`<span class="row-sub run-now">${summary}</span>`:null}</span>`;
  return html`<div class=${'run-activity'+(shift?.held?' held':'')} data-run=${id} style=${{transform:shift?.y?`translateY(${shift.y}px)`:''}}>
    <div class="row">${grip?html`<${Grip} name=${field.label} place=${place} grip=${grip} />`:null}${settings.length?html`<button type="button" class="run-open" aria-expanded=${String(open)} aria-controls=${body}
        onClick=${()=>runStore.toggle(id)}>${words}<${Chevron} /></button>`:words}
      <${RunControl} field=${field} state=${state} /></div>
    ${id==='chain.mode'&&field.value==='from_floor'?html`<div class="run-settings"><${RunSetting} id="chain.floor" state=${state} /></div>`:null}
    ${settings.length&&open?html`<div class="run-settings" id=${body}>${settings.map(key=>html`<${RunSetting} key=${key} id=${key} state=${state} />`)}</div>`:null}</div>`;
}

/* The activities in the order they get the miner. */
function ActivityList({rows,state}){
  const order=runStore.shown(RUN_ORDER);
  const move=(from,to)=>{
    if(to<0||to>=order.length) return;
    const next=order.slice();
    next.splice(to,0,...next.splice(from,1));
    runStore.save(RUN_ORDER,next);
  };
  const {list,grip,shift}=useDragOrder({store:runStore,drop:move,step:(i,by)=>move(i,i+by)});
  return html`<div ref=${list}>${order.map((key,i)=>html`<${RunActivity} key=${key} ...${rows.find(row=>row.id===key)} state=${state}
    place=${i+1} grip=${grip(i)} shift=${shift(i)} />`)}</div>`;
}

/* ---------- the strategy ---------- */
function StrategySelect(){
  const {strategy,drafts}=useRun();
  if(!strategy) return null;
  return html`<${Select} label="Strategy" value=${drafts.preset??strategy.active} choices=${strategy.presets.map(p=>p.name)}
    names=${Object.fromEntries(strategy.presets.map(p=>[p.name,p.label]))} onPick=${runStore.select} />`;
}
/* The switch of one activity, for another page. */
function StrategySwitch({id}){
  useRun();
  const field=runStore.field(id);
  return field?html`<${Switch} label=${field.label} on=${runStore.shown(id)} onToggle=${next=>runStore.save(id,next)} />`:null;
}
/* The bot then runs on a safe record, which is also what the page shows. */
const StrategyWarning=({strategy})=>strategy.store_unavailable?html`<p class="notice bad" role="alert">The saved strategy cannot be read. The bot plays it safe: no prestige, no activities.
  Repair config/user_settings.json; a change here writes a new one.</p>`:null;
function StrategyCard({strategy}){
  const preset=strategyPreset(strategy), changed=strategy.fields.filter(f=>f.changed);
  const text=(field,value)=>runText(field,value,strategy.choice_names);
  return html`<div class="card">
    <${StrategyWarning} strategy=${strategy} />
    <${Line} title="Strategy" hint=${strategyPrestige(strategy)}><${StrategySelect} /><//>
    ${preset.note?html`<p class="hint">${preset.note}</p>`:null}
    ${changed.length?html`<details class="wf-demand"><summary><span>${plural(changed.length,'change')} to ${preset.label||strategy.active}</span><${Chevron} /></summary>
      ${changed.map(field=>html`<${Line} key=${field.key} title=${runName(field)} hint=${`${text(field,field.value)}, strategy: ${text(field,field.preset_value)}`}>
        <button type="button" class="btn quiet" aria-label=${`Reset ${runName(field)}`} onClick=${()=>runStore.reset(field.key)}>Reset</button><//>`)}
      <button type="button" class="btn quiet" onClick=${runStore.resetAll}>Reset all</button></details>`:null}</div>`;
}

function RunPage(){
  const state=useRun(), {strategy,live}=state;
  if(!strategy) return html`<div class="card"><div class="scr-placeholder">Loading…</div></div>`;
  const placed=place=>live.filter(field=>field.place===place).map(field=>field.key);
  const places=new Set(strategy.layout.map(row=>row.place)), other=live.filter(field=>!places.has(field.place));
  const group=name=>strategy.layout.filter(row=>row.group===name)
    .map(row=>({id:row.key,settings:row.place?[...row.settings,...placed(row.place)]:row.settings}));
  const plain=name=>group(name).map(row=>html`<${RunActivity} key=${row.id} ...${row} state=${state} />`);
  return html`<${StrategyCard} strategy=${strategy} />
    <${RunCard} title="Activities" hint="One at a time: the highest one that applies gets the miner. Drag a number to change the order.">
      <${ActivityList} rows=${group('activities')} state=${state} /><//>
    <${RunCard} title="Routines" hint="Done beside the activity.">${plain('routines')}<//>
    <${RunCard} title="Settings">${plain('settings')}
      ${other.map(field=>html`<${RunSetting} key=${field.key} id=${field.key} state=${state} />`)}<//>`;
}
const RunCard=({title,hint,children})=>html`<div class="card"><div class="card-hdr static"><h2 class="card-title">${title}</h2></div>
  ${hint?html`<p class="hint">${hint}</p>`:null}${children}</div>`;

/* ---------- from the Workflows page ---------- */
/* Workflows that an activity switches: they have no switch of their own there. */
const RUN_WORKFLOWS={
  target_upgrade:{name:'Build targets',row:'activities.target_farm'},
  contracts_delve:{name:'Contract farming',row:'activities.delve'},
  contracts_buy:{name:'Contract buys',row:'buy.contracts_on'},
  auto_prestige:{name:'Prestige',row:'prestige.on'},
  /* It runs while the Exp Gain target is above 0. */
  exp_gain_rush:{name:'Exp Gain rush',row:'buy.upgrades',by:'the Exp Gain target under Buy upgrades '},
};
function runGoto(slug){
  const target=RUN_WORKFLOWS[slug];
  if(!target) return;
  showView(RUN_VIEW);
  runStore.open(target.row);
  requestAnimationFrame(()=>{
    const row=document.querySelector(`[data-run="${target.row}"]`);
    if(row) row.scrollIntoView({block:'center',behavior:'smooth'});
  });
}

/* ---------- start ---------- */
if(typeof document!=='undefined'&&document.addEventListener){
  document.addEventListener('DOMContentLoaded',()=>{
    render(html`<${RunPage} />`,document.getElementById('run-page'));
    render(html`<${StrategySwitch} id="activities.target_farm" />`,document.getElementById('tgt-switch'));
    holdWhileTouched('[data-needs~="run"]',runStore);
    pollWhileSeen('[data-needs~="run"]',RUN_REFRESH_MS,runStore.load);
  });
}
