/* ============================================================
   Archaeology tab (web/arch_api.py, docs/ARCH_PLAN.md).

   Four cards, polled only while the tab is visible:
     Stat build   the plan's split, and the two builds it can be set to
     Archaeology  the account as the last read saw it, and "Read now"
     Crosshairs   run either crosshair workflow once
     Recalculate  run the optimizer, which fills the two builds in

   GET /api/arch/plan carries the plan, the builds and the optimizer's state in
   one answer, so the tab needs one poll rather than three. The read itself is
   bigger and changes only when the read workflow runs, so it has its own
   endpoint and is fetched once per visit.

   A build button writes the plan; it does not tap anything itself. The bot
   enacts the plan in its own queue and under its own action lock.
   ============================================================ */
const ARCH_POLL_MS=5000;
const ARCH_POLL_RUNNING_MS=2000;   /* a search is worth watching more closely */
const ARCH_STATS=['Str','Agi','Per','Int','Luck'];
const ARCH_TIERS=['common','rare','epic','legendary','mythic'];
const ARCH_BUILD_LABEL={farming:'Farming',depth:'Deep delve'};
const ARCH_BUILD_WHY={
  farming:'most of the fragment tier still being spent',
  depth:'most likely to pass the highest stage reached'};
const ARCH_XHAIRS=[
  {slug:'arch_crosshairs_fast',name:'Fast',auto:true,
   why:'taps between two frames of the shared loop and finishes when the banked seconds are spent; with Auto on it runs while you have the Digsite open'},
  {slug:'arch_crosshairs',name:'Slice',
   why:'holds the action lock for its whole slice'}];
let _archTimer=null, _archBusy=false, _archRead=null, _archReadAt=0;

function _archSplit(split){
  return split ? ARCH_STATS.map(k=>split[k]==null?'?':split[k]).join('/') : null;
}
function _archSame(a,b){
  return !!a && !!b && ARCH_STATS.every(k=>a[k]===b[k]);
}
function _archErr(id,text){
  const box=document.getElementById(id);
  if(!box) return;
  box.textContent=text||'';
  box.hidden=!text;
}
/* A number the game would write with 2 decimals; rates are per minute. */
function _archRate(value){
  return (typeof value==='number'&&isFinite(value))?value.toFixed(4):'—';
}

/* ---------- the build card ---------- */

function renderArchBuilds(data){
  const plan=data.plan||{}, builds=data.builds||{}, live=plan.split;
  /* The plan's two switches (docs/SIMPLIFY_PLAN.md S3c): they were fields of
     config/arch_plan.json with no control anywhere. */
  const switches=document.getElementById('arch-plan-switches');
  if(switches){
    const row=(field,name,desc,on)=>`<div class="run-row strat-row" data-arch-plan="${field}">
        <div class="run-label"><span class="run-name">${name}</span><span class="run-desc">${desc}</span></div>
        <div class="run-ctl"><button class="switch ${on?'on':'off'}" id="arch-plan-${field}" type="button" role="switch" aria-checked="${on?'true':'false'}" aria-label="${name}" onclick="archPlanSet(${jsArg(field)},${on?'false':'true'})">${on?'On':'Off'}</button></div>
      </div>`;
    switches.innerHTML=row('enabled','Archaeology plan','Set the stat split and buy the upgrade rows the plan names.',!!plan.enabled)
      +row('dry_run','Dry run','Decide and log what the plan would do; tap nothing.',!!plan.dry_run);
  }
  const state=document.getElementById('arch-plan-state');
  if(state){
    const due=data.due?`due: ${esc(data.due_reason||'yes')}`:`waiting: ${esc(data.due_reason||'')}`;
    state.innerHTML=`<span>Split in the plan <b>${esc(_archSplit(live)||'not set')}</b></span>`
      +`<span>Spare points to <b>${esc(plan.remainder||'nowhere')}</b></span>`
      +`<span>${due}</span>`;
  }
  const host=document.getElementById('arch-builds');
  if(!host) return;
  const names=Array.isArray(data.build_names)?data.build_names:Object.keys(builds);
  host.innerHTML=names.map(name=>{
    const build=builds[name]||{}, split=build.split, text=_archSplit(split);
    const isLive=_archSame(split,live);
    const sub=[];
    if(build.points!=null) sub.push(`worked out for ${esc(build.points)} points`);
    if(build.updated_at) sub.push(esc(String(build.updated_at).replace('T',' ')));
    const rates=build.rates||{};
    if(rates.mythic!=null) sub.push(`myth ${_archRate(rates.mythic)}/min`);
    if(rates.legendary!=null) sub.push(`leg ${_archRate(rates.legendary)}/min`);
    if(rates.floor!=null) sub.push(`stage ${Number(rates.floor).toFixed(2)}`);
    if(rates.reach!=null) sub.push(`past the top ${(Number(rates.reach)*100).toFixed(2)}%`);
    return `<div class="arch-build" data-live="${isLive?1:0}">
      <div class="arch-build-main">
        <div class="arch-build-name">${esc(ARCH_BUILD_LABEL[name]||name)}${isLive?' <span class="arch-live">in the plan</span>':''}</div>
        <div class="arch-build-split">${esc(text||'not worked out yet')}</div>
        <div class="arch-build-sub">${esc(ARCH_BUILD_WHY[name]||'')}${sub.length?' — '+sub.join(', '):''}</div>
      </div>
      <button class="btn${isLive?'':' primary'}" type="button"${split?'':' disabled'}
        onclick="archSetBuild(${jsArg(name)})"
        title="${!split?'No split for this build yet'
                :isLive?'Already the plan\u2019s split: run it again, in case the stats were changed by hand'
                :'Set the plan\u2019s split to this build and run it now'}">${isLive?'Re-apply':'Set'}</button>
    </div>`;
  }).join('')||'<div class="scr-placeholder">No builds</div>';
  _archErr('arch-error',data.error||data.builds_error||'');
}

function archSetBuild(name){
  const label=ARCH_BUILD_LABEL[name]||name;
  if(!confirm(`Set the Archaeology stats to the ${label} build?\n\nThe bot will re-tap the stat screen at its next turn.`)) return;
  _archErr('arch-error','');
  fetch(`/api/arch/build/${encodeURIComponent(name)}`,
        {method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})
    .then(r=>r.json()).then(r=>{
      if(!r.ok) throw new Error(r.error||'not set');
      showToast(`${label} build set`);
      renderArchBuilds(r);
    }).catch(error=>showToast(`${label} build not set: ${error.message||error}`,true));
}

/* One of the plan's switches, with the explicit value the button showed. */
function archPlanSet(field,value){
  return fetch('/api/arch/plan',{method:'PATCH',headers:{'Content-Type':'application/json'},
                                body:JSON.stringify({[field]:!!value})})
    .then(r=>r.json()).then(r=>{
      if(!r.ok&&r.error) throw new Error(r.error);
      showToast(field==='enabled'?`Archaeology plan ${value?'on':'off'}`:`Dry run ${value?'on':'off'}`);
      renderArchBuilds(r);
    }).catch(error=>showToast(`Not changed: ${error.message||error}`,true));
}

function archRunApply(){
  if(cmd('wf_run:arch_apply')) showToast('Archaeology plan queued');
}

/* ---------- the stats card ---------- */

function renderArchRead(read){
  const stats=document.getElementById('arch-stats');
  const popup=(read&&read.popup)||{};
  const cells=[
    ['Level',read&&read.arch_level,'stat points'],
    ['Highest stage',read&&read.highest_stage,'rows unlock past it'],
    ['Stamina',popup.max_stamina,'max'],
    ['Unspent',read&&read.stat_points_unspent,'stat points'],
  ];
  if(stats){
    stats.innerHTML=cells.map(([label,value,sub])=>
      `<div class="stat"><div class="stat-label">${esc(label)}</div>`
      +`<div class="stat-value">${value==null?'—':esc(Math.round(value))}</div>`
      +`<div class="stat-sub">${esc(sub)}</div></div>`).join('');
  }
  const frags=document.getElementById('arch-fragments');
  if(frags){
    const have=(read&&read.fragments)||{};
    /* The game leaves the tiers past legendary unnamed on screen, so the
       reader stores them as slot5..slot8; slot5 is mythic. */
    const value=tier=>have[tier]!=null?have[tier]:have[{mythic:'slot5'}[tier]];
    frags.innerHTML=ARCH_TIERS.map(tier=>{
      const v=value(tier);
      return `<div class="res-item"><div><div class="res-name">${esc(tier)}</div>`
        +`<span class="res-val${v?'':' res-zero'}">${v==null?'—':esc(Math.round(v))}</span></div></div>`;
    }).join('');
  }
  const fold=document.getElementById('arch-rows-fold');
  const rows=(read&&read.rows)||[];
  if(fold){
    fold.hidden=!rows.length;
    const count=document.getElementById('arch-rows-count');
    const cards=read&&read.cards?Object.keys(read.cards).length:0;
    if(count) count.textContent=`${rows.length} row(s) still to buy, ${cards} card(s)`;
    const host=document.getElementById('arch-rows');
    if(host){
      host.innerHTML='<table class="arch-rows-tbl"><tbody>'+rows.map(row=>
        `<tr><td>${esc(row.row)}</td><td>${esc(row.text||'')}`
        +`${row.kind==='gem'?' <span class="arch-live">gem</span>':''}</td>`
        +`<td>${esc(row.box||(row.level==null?'—':row.level+(row.max?'/'+row.max:'')))}</td></tr>`).join('')
        +'</tbody></table>';
    }
  }
  const age=document.getElementById('arch-read-age');
  if(age){
    const ts=read&&read.ts;
    age.textContent=ts?`read ${fmtAgo(Math.max(0,Date.now()/1000-ts))} ago`:'never read';
  }
  const failed=(read&&read.failed)||[];
  const cardFailed=(read&&read.card_failed)||[];
  // a card that did not read no longer blocks the stats or the optimizer
  // (owner 2026-12-30): the last good levels stand in, and this says so
  _archErr('arch-read-error',failed.length
    ? `The last read did not see everything: ${failed.join('; ')}. The optimizer will not run on it.`
    : cardFailed.length
      ? `Cards not read: ${cardFailed.join('; ')}. Card levels of ${read.cards_read_at||'an earlier read'} are used for those.`
      : '');
}

function loadArchRead(force){
  if(!force && _archRead && Date.now()-_archReadAt<60000) return;
  fetch('/api/arch/read',{cache:'no-store'}).then(r=>r.json()).then(data=>{
    if(!data||!data.ok) return;
    _archRead=data.read;_archReadAt=Date.now();
    renderArchRead(data.read);
  }).catch(()=>{});
}

function archRead(){
  if(cmd('wf_run:arch_read')){
    showToast('Archaeology read queued; it runs at the bot\u2019s next turn');
    /* The read takes a few minutes in the queue, so ask again for a while. */
    for(const wait of [60000,120000,240000,360000]) setTimeout(()=>loadArchRead(true),wait);
  }
}

/* ---------- crosshairs ---------- */

function renderArchXhairs(){
  const host=document.getElementById('arch-xhair');
  if(!host) return;
  const rows=Array.isArray(botState.workflows)?botState.workflows:[];
  host.innerHTML=ARCH_XHAIRS.map(item=>{
    const wf=rows.find(row=>row&&row.slug===item.slug);
    let sub='not loaded';
    if(wf){
      const bits=[wf.running?'running':(wf.enabled?'on':'off')];
      if(wf.last_status) bits.push(wf.last_status);
      if(wf.last_run_ts) bits.push(`ran ${fmtAgo(Math.max(0,Date.now()/1000-wf.last_run_ts))} ago`);
      sub=bits.join(' — ');
    }
    return `<div class="arch-xhair-row">
      <div class="arch-xhair-main">
        <div class="arch-build-name">${esc(item.name)}</div>
        <div class="arch-build-sub">${esc(item.why)} — ${esc(sub)}</div>
      </div>
      ${item.auto&&wf?_switchHtml(!!wf.enabled,'wf_auto:'+item.slug,'Auto for '+item.name+' crosshairs',
        'Start by itself while the Digsite is open: '+(wf.enabled?'on (tap to switch off)':'off (tap to switch on)')):''}
      <button class="btn warn" type="button" onclick="cmd(${jsArg('wf_run:'+item.slug)})"
        title="Run ${esc(item.name)} crosshairs once">Run</button>
    </div>`;
  }).join('');
}

/* ---------- the optimizer ---------- */

function renderArchSearch(search){
  const box=document.getElementById('arch-search-state');
  const btn=document.getElementById('arch-search-btn');
  const log=document.getElementById('arch-search-log');
  const state=(search&&search.state)||'none';
  if(box){
    box.dataset.state=state;
    const lines=[];
    if(state==='running'){
      lines.push(`Running — ${fmtAgo(search.elapsed_s||0)} so far, ${esc(search.jobs)} job(s), `
        +`targets ${esc((search.targets||[]).join(', '))}`);
    }else if(state==='done'){
      const result=search.result||{};
      lines.push(`Last run ${esc(String(result.at||'').replace('T',' '))}: `
        +`${esc(result.points)} points, ${esc(result.final_runs)} runs per finalist, `
        +`${fmtAgo(result.seconds||0)} of CPU`);
    }else if(state==='failed'){
      lines.push(`The last run did not finish: ${esc(search.error||'')}`);
    }else if(state==='error'){
      lines.push(esc(search.error||'the optimizer cannot be reached'));
    }else{
      lines.push('Never run from here.');
    }
    if(search&&search.read_problem) lines.push(`Not ready: ${esc(search.read_problem)}`);
    box.innerHTML=lines.join('<br>');
  }
  if(btn){
    /* Running turns the button into Stop rather than greying it out: a search
       nobody can stop is a search that owns the CPU until it decides not to. */
    btn.textContent=state==='running'?'Stop':'Calculate';
    btn.classList.toggle('primary',state!=='running');
    btn.classList.toggle('warn',state==='running');
    btn.onclick=state==='running'?archSearchStop:archSearch;
  }
  if(log){
    const lines=(search&&search.log)||[];
    log.hidden=!lines.length||(state!=='running'&&state!=='failed');
    log.textContent=lines.join('\n');
  }
}

function archSearch(){
  const field=document.getElementById('arch-search-jobs');
  const jobs=Math.max(1,Math.min(8,Number(field&&field.value)||4));
  if(!confirm(`Run the stat optimizer with ${jobs} CPU job(s)?\n\nIt takes about 40 minutes of CPU on the same Mac as the emulator, and overwrites both builds when it finishes.`)) return;
  _archErr('arch-search-error','');
  fetch('/api/arch/search',{method:'POST',headers:{'Content-Type':'application/json'},
                            body:JSON.stringify({jobs})})
    .then(r=>r.json()).then(r=>{
      if(!r.ok) throw new Error(r.error||'not started');
      showToast('Optimizer started');
      renderArchAll(r);
    }).catch(error=>{
      _archErr('arch-search-error',`Not started: ${error.message||error}`);
      showToast(`Optimizer not started: ${error.message||error}`,true);
    });
}

function archSearchStop(){
  if(!confirm('Stop the optimizer? Its work so far is lost.')) return;
  fetch('/api/arch/search',{method:'DELETE',headers:{'Content-Type':'application/json'},body:'{}'})
    .then(r=>r.json()).then(r=>{
      if(!r.ok) throw new Error(r.error||'not stopped');
      showToast('Optimizer stopped');
      renderArchAll(r);
    }).catch(error=>showToast(`Not stopped: ${error.message||error}`,true));
}

/* ---------- the poll ---------- */

function renderArchAll(data){
  renderArchBuilds(data);
  renderArchSearch(data.search);
  renderArchXhairs();
}

function loadArch(){
  if(_archBusy) return;
  _archBusy=true;
  fetch('/api/arch/plan',{cache:'no-store'}).then(r=>r.json()).then(data=>{
    if(!data) return;
    if(!data.ok){_archErr('arch-error',data.error||'the plan cannot be read');return;}
    renderArchAll(data);
    _archPace(data.search&&data.search.state==='running');
  }).catch(()=>{}).finally(()=>{_archBusy=false;});
}

/* The poll runs only while the tab is on screen, and faster while a search is
   running: a finished search is collected by the GET that notices it. */
function _archPace(fast){
  const want=fast?ARCH_POLL_RUNNING_MS:ARCH_POLL_MS;
  if(_archTimer&&_archTimer.want===want) return;
  archStopPoll();
  const id=setInterval(()=>{if(!document.hidden&&currentView()==='arch') loadArch();},want);
  _archTimer={id,want};
}

function archStopPoll(){
  if(_archTimer) clearInterval(_archTimer.id);
  _archTimer=null;
}

if(typeof document!=='undefined'&&document.addEventListener){
  document.addEventListener('DOMContentLoaded',()=>{
    if(typeof onViewChange==='function') onViewChange(view=>{
      if(view!=='arch'){archStopPoll();return;}
      loadArch();loadArchRead(false);_archPace(false);
    });
    if(typeof currentView==='function'&&currentView()==='arch'){
      loadArch();loadArchRead(false);_archPace(false);
    }
  });
}
