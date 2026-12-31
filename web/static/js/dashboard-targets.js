/* ============================================================
   dashboard-targets.js — the Targets view
   The build targets (config/build_targets.json, docs/BUILD_TARGETS.md) in
   priority order. Every change goes to /api/targets at once and only carries
   the field that changed; null puts a field back to its default. The rows are
   never drawn again while a finger is down, a field is being edited or a
   change is on its way: a tap must not land on another row.
   ============================================================ */
const TGT_REFRESH_MS = 5000;
const TGT_STEP_DELAY_MS = 700;      /* stepper taps are sent once they stop */
const TGT_MODES = [
  ['collect_and_buy','Collect + buy','Farms what is missing, then buys. While only gems are short, the next target farms.'],
  ['collect_only','Collect only','Farms what is missing but never taps Buy. Its gems stay free for the other targets.'],
  ['buy_only','Buy only','Farms nothing and holds nothing: buys as soon as everything happens to be there.'],
];
const TGT_STATUS = {active:'Working on it',waiting:'Waiting',queued:'Queued',collected:'Collected',done:'Done',off:'Off'};
let tgtRows = [], tgtCatalog = [];
const tgtOpen = new Set();          /* upgrades whose options are shown */
const tgtTimers = {};               /* "upgrade/field" -> {input, timer} a stepper still holds */
let tgtSaving = 0, tgtPointerDown = false, tgtDrag = null;
let tgtNext = null, tgtDrawTimer = 0;   /* an answer that waits until the rows are free */

const tgtRow = upgrade => tgtRows.find(row=>row.upgrade===upgrade);

const tgtAmount = value => value==null ? '?' : fmtGame(value);   /* dashboard-format.js */
/* The balance; else the last reading the bot no longer relies on, dimmed with its age; else nothing. */
function tgtHave(cost){
  if(cost.have!=null) return tgtAmount(cost.have);
  if(cost.last==null) return '';
  return `<span class="tgt-old" title="Last reading. The bot reads it again before it relies on it.">${tgtAmount(cost.last)}, ${fmtAgo(cost.age_s)} ago</span>`;
}
/* "farming floor 70 for ['Volcano veins']" -> "farming floor 70 for Volcano veins" */
const tgtText = text => String(text||'').replace(/\[?'([^']*)'\]?/g,'$1');

/* ---------- drawing ---------- */
function tgtChips(row){
  const chips=[];
  if(row.per_prestige) chips.push(row.every_prestige?'every prestige':'this prestige only');
  if(row.level_this_prestige) chips.push(`this run: ${row.level_this_prestige}`);
  if(row.mode!=='collect_and_buy') chips.push(TGT_MODES.find(m=>m[0]===row.mode)[1].toLowerCase());
  if(row.take_turns) chips.push(`${row.take_turns} at a time`);
  return chips.map(chip=>`<span class="tgt-chip">${esc(chip)}</span>`).join('');
}

function tgtCosts(row){
  if(row.status==='done') return '';
  /* A bar needs the cost, which is read when the target comes up. The rest share one line. */
  const bars=row.costs.filter(cost=>cost.need!=null), rest=row.costs.filter(cost=>cost.need==null);
  return bars.map(cost=>{
    const part=cost.have!=null&&cost.need?Math.min(1,cost.have/cost.need):(cost.met?1:0);
    return `<div class="tgt-cost${cost.met?' met':''}"><span>${esc(cost.resource)}</span>
      <span class="tgt-bar"><i style="width:${Math.round(part*100)}%"></i></span>
      <span class="tgt-num">${tgtHave(cost)||'?'} / ${tgtAmount(cost.need)}</span></div>`;
  }).join('')+(rest.length?`<div class="tgt-cost-names">${rest.map(cost=>
    `<span>${esc(cost.resource)} <b>${tgtHave(cost)}</b></span>`).join('')}</div>`:'');
}

function tgtStepper(upgrade,field,value,label,placeholder){
  const at=`data-upgrade="${esc(upgrade)}" data-field="${esc(field)}"`;
  return `<span class="tgt-step"><button class="run-step" type="button" data-act="step" data-by="-1" ${at} aria-label="Decrease ${esc(label)}">&#x2212;</button>
    <input type="number" inputmode="numeric" min="0" ${at} data-kind="int" value="${value==null?'':esc(value)}" placeholder="${esc(placeholder??'')}" aria-label="${esc(label)}">
    <button class="run-step" type="button" data-act="step" data-by="1" ${at} aria-label="Increase ${esc(label)}">+</button></span>`;
}

function tgtOption(title,hint,control){
  return `<div class="tgt-opt"><div class="tgt-opt-text"><b>${esc(title)}</b><span>${esc(hint)}</span></div>${control}</div>`;
}

function tgtSwitch(row,field,label){
  const on=!!row[field];
  return `<button class="switch ${on?'on':'off'}" type="button" role="switch" aria-checked="${on}" data-act="toggle" data-upgrade="${esc(row.upgrade)}" data-field="${field}">${esc(label)}</button>`;
}

function tgtOptions(row){
  const u=row.upgrade, out=[], challenge=row.ore!=null;
  if(!challenge){
    out.push(`<div class="tgt-modes" role="radiogroup" aria-label="What to do">${TGT_MODES.map(([mode,label])=>
      `<button type="button" role="radio" aria-checked="${row.mode===mode}" data-act="mode" data-upgrade="${esc(u)}" data-mode="${mode}">${label}</button>`).join('')}</div>
      <p class="tgt-hint">${esc(TGT_MODES.find(m=>m[0]===row.mode)[2])}</p>`);
  }
  if(row.per_prestige){
    out.push(tgtOption('Every prestige','Off: this run only, then the target switches itself off.',tgtSwitch(row,'every_prestige','Every prestige')));
    out.push(tgtOption('Level for this run only','Replaces the level until the next prestige. Empty: the usual level.',
      tgtStepper(u,'level_this_prestige',row.level_this_prestige,'Level for this run only',row.level)));
  }
  if(!challenge){
    out.push(tgtOption('Take turns','Buy this many levels, then neighbours that also take turns go first. Empty: all levels in one go.',
      tgtStepper(u,'take_turns',row.take_turns,'Levels per turn','all')));
  }
  out.push(tgtOption('Current level','What the bot counts. Correct it when it is wrong.'+(challenge?' 0 starts the challenge again.':''),
    tgtStepper(u,'current_level',row.current_level,'Current level','?')));
  const field=(name,title,hint)=>tgtOption(title,hint,
    tgtStepper(u,name,row[name]===row.defaults[name]?null:row[name],title,row.defaults[name]??'auto'));
  const more=[field('bombs_to_start','Bombs to start',challenge?'Plenty charges to have before it starts.':'Plenty + Transmuter charges to have before farming starts.')];
  if(!challenge){
    more.push(field('start_at_floor','Start at floor','Only start once this floor was reached in this run.'));
    more.push(field('farm_floor','Farm on floor','Empty: the best floor for the missing bar.'));
    more.push(tgtOption('Skip while the farm floor is locked','Off: keeps climbing and holds the prestige. On: the next target goes first.',
      tgtSwitch(row,'skip_if_floor_locked','Skip while the farm floor is locked')));
    more.push(tgtOption('When done, change settings','{"section": {"KEY": value}}, live settings only.',
      `<input class="tgt-wide" type="text" data-upgrade="${esc(u)}" data-field="when_done" data-kind="json" value="${esc(Object.keys(row.when_done).length?JSON.stringify(row.when_done):'')}" aria-label="Settings to change when done">`));
  }
  more.push(tgtOption('Note','',`<input class="tgt-wide" type="text" data-upgrade="${esc(u)}" data-field="note" data-kind="text" value="${esc(row.note)}" aria-label="Note">`));
  out.push(`<details class="tgt-more"${tgtOpen.has(u+'/more')?' open':''} data-upgrade="${esc(u)}"><summary>More options</summary>${more.join('')}</details>`);
  const done=row.status==='done'?'':`<button class="btn" type="button" data-act="done" data-upgrade="${esc(u)}">Mark as done</button>`;
  out.push(`<div class="btn-row">${done}<button class="btn" type="button" data-act="top" data-upgrade="${esc(u)}">Move to top</button>
    <button class="btn danger" type="button" data-act="remove" data-upgrade="${esc(u)}">Remove</button></div>`);
  return out.join('');
}

function tgtRowHtml(row,place){
  const u=row.upgrade, open=tgtOpen.has(u);
  const goal=row.ore!=null?'':`<div class="tgt-level"><span>Level <b>${row.current_level??'?'}</b> &#x2192;</span>${tgtStepper(u,'level',row.level,row.label+' target level')}
    <span class="tgt-cap">of ${esc(row.cap)}</span></div>`;
  const status=row.status_text?tgtText(row.status_text):TGT_STATUS[row.status];
  return `<div class="tgt-head">
      <button class="tgt-grip" type="button" data-act="grip" data-upgrade="${esc(u)}" aria-label="Move ${esc(row.label)}, position ${place}. Drag, or use the arrow keys.">${place}</button>
      <div class="tgt-title" data-act="open" data-upgrade="${esc(u)}"><b>${esc(row.label)}</b><span class="tgt-status">${esc(status)}</span></div>
      ${tgtSwitch(row,'enabled',row.label)}
    </div>
    <div class="tgt-body">${goal}${tgtCosts(row)}
      <div class="tgt-foot"><button class="tgt-toggle" type="button" data-act="open" data-upgrade="${esc(u)}" aria-expanded="${open}">${open?'Hide options':'Options'}</button>${tgtChips(row)}</div>
      ${open?`<div class="tgt-options">${tgtOptions(row)}</div>`:''}</div>`;
}

function tgtBusy(){
  const active=document.activeElement;
  const editing=!!(active&&active.tagName==='INPUT'&&active.closest&&active.closest('#card-targets'));
  return tgtPointerDown||!!tgtDrag||tgtSaving>0||Object.keys(tgtTimers).length>0||editing;
}

/* Rows are keyed by upgrade: an unchanged row keeps its element. */
function tgtDraw(host,rows,firstPlace){
  const old=new Map([...host.children].map(el=>[el.dataset.upgrade,el]));
  rows.forEach((row,i)=>{
    const html=tgtRowHtml(row,firstPlace?firstPlace+i:'\u2713');
    let el=old.get(row.upgrade);
    old.delete(row.upgrade);
    if(!el){el=document.createElement('div');el.className='tgt-row';el.dataset.upgrade=row.upgrade;}
    el.dataset.status=row.status;
    if(el._html!==html){el.innerHTML=html;el._html=html;}
    if(host.children[i]!==el) host.insertBefore(el,host.children[i]||null);
  });
  old.forEach(el=>el.remove());
}

function tgtRender(){
  const open=tgtRows.filter(row=>row.status!=='done'), done=tgtRows.filter(row=>row.status==='done');
  tgtDraw(document.getElementById('tgt-rows'),open,1);
  tgtDraw(document.getElementById('tgt-done-rows'),done,0);
  document.getElementById('tgt-empty').hidden=open.length>0;
  document.getElementById('tgt-done').hidden=!done.length;
  document.getElementById('tgt-done-count').textContent=`Done (${done.length})`;
  const pick=document.getElementById('tgt-add-upgrade'), listed=new Set(tgtRows.map(row=>row.upgrade));
  const free=tgtCatalog.filter(item=>!listed.has(item.upgrade));
  const group=(label,items)=>items.length?`<optgroup label="${label}">${items.map(item=>
    `<option value="${esc(item.upgrade)}">${esc(item.label)} (${esc(item.costs.join(', ')||'any ore')})</option>`).join('')}</optgroup>`:'';
  const html=group('Lost on prestige',free.filter(i=>i.per_prestige))+group('Permanent',free.filter(i=>!i.per_prestige));
  if(pick._html!==html){pick.innerHTML=html;pick._html=html;tgtAddFields();}
}

function tgtShow(data){
  if(data.catalog) tgtCatalog=data.catalog;
  const error=document.getElementById('tgt-error');
  error.hidden=!data.error;
  error.textContent=data.error||'';
  if(Array.isArray(data.targets)&&(data.targets.length||!data.error)) tgtRows=data.targets;
  tgtRender();
}

/* Draw an answer (null: the saved values again) once nothing is in use. */
function tgtDrawWhenFree(data){
  if(data) tgtNext=data;
  if(tgtDrawTimer) return;
  if(tgtBusy()){
    tgtDrawTimer=setTimeout(()=>{tgtDrawTimer=0;tgtDrawWhenFree(null);},100);
    return;
  }
  const next=tgtNext;
  tgtNext=null;
  if(next) tgtShow(next); else tgtRender();
}

function loadTargets(){
  if(tgtBusy()||tgtDrawTimer) return;
  fetch('/api/targets',{cache:'no-store'}).then(r=>r.json()).then(data=>{if(!tgtBusy()&&!tgtDrawTimer) tgtShow(data);}).catch(()=>{});
}

/* ---------- changes ---------- */
let tgtLast = Promise.resolve();    /* changes are sent one after the other, so the last one wins */
const tgtSent = new Map();          /* "upgrade/field" -> the value on its way */

function tgtSend(method,path,body,said){
  tgtSaving++;
  const answer=tgtLast.then(()=>fetch('/api/targets'+path,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})}));
  tgtLast=answer.catch(()=>{});
  return answer
    .then(r=>r.json()).finally(()=>{tgtSaving--;}).then(data=>{
      if(!data.ok) throw new Error(data.error||'not saved');
      if(said) showToast(said);
      tgtDrawWhenFree(data);
      return true;
    }).catch(error=>{
      showToast(`Not changed: ${error.message||error}`,true);
      document.querySelectorAll('#card-targets .tgt-row').forEach(el=>{el._html=null;});   /* show the saved values again */
      tgtDrawWhenFree(null);
      return false;
    });
}

function tgtSave(upgrade,field,value){
  const row=tgtRow(upgrade);
  if(!row) return;
  const path='/'+encodeURIComponent(upgrade), key=upgrade+'/'+field, counted=field==='current_level';
  if(counted&&value===null) return;
  const next=value===null?row.defaults[field]:value;
  if(next===(tgtSent.has(key)?tgtSent.get(key):row[field])) return;
  tgtSent.set(key,next);
  const sent=counted?tgtSend('PUT',path+'/progress',{level:value},`${row.label}: current level ${value}`)
    :tgtSend('PATCH',path,{[field]:value},`${row.label}: saved`);
  return sent.finally(()=>{if(tgtSent.get(key)===next) tgtSent.delete(key);});
}

function tgtInput(input){
  const {upgrade,field,kind}=input.dataset, text=input.value.trim();
  if(!text) return tgtSave(upgrade,field,null);
  if(kind==='text') return tgtSave(upgrade,field,text);
  let value;
  try{value=kind==='json'?JSON.parse(text):Number(text);}catch(e){value=NaN;}
  if(kind==='json'?(!value||typeof value!=='object'):!Number.isInteger(value)){
    showToast(kind==='json'?'Expected {"section": {"KEY": value}}':'Enter a whole number',true);
    return;
  }
  return tgtSave(upgrade,field,value);
}

function tgtStep(button){
  const {upgrade,field}=button.dataset, input=button.parentElement.querySelector('input');
  const start=input.value===''?Number(input.placeholder)||0:Number(input.value);
  input.value=Math.max(field==='current_level'||field==='bombs_to_start'?0:1,start+Number(button.dataset.by));
  const key=upgrade+'/'+field;
  if(tgtTimers[key]) clearTimeout(tgtTimers[key].timer);
  tgtTimers[key]={input,timer:setTimeout(()=>{delete tgtTimers[key];tgtInput(input);},TGT_STEP_DELAY_MS)};
}

/* Send at once what this target's steppers are still holding, so a late write
   cannot overtake what is sent next (CodeRabbit, PR #150: a level typed just
   before "Mark as done" landed after it and took the target off done). */
function tgtFlush(upgrade){
  for(const key of Object.keys(tgtTimers)){
    if(!key.startsWith(upgrade+'/')) continue;
    const {input,timer}=tgtTimers[key];
    clearTimeout(timer);
    delete tgtTimers[key];
    tgtInput(input);
  }
}

/* The open targets in their new order, put into the places the open targets
   have in the whole list (done ones keep theirs). */
function tgtFullOrder(openOrder){
  const next=openOrder.slice();
  return tgtRows.map(row=>row.status==='done'?row.upgrade:next.shift());
}

function tgtReorder(openOrder){
  const order=tgtFullOrder(openOrder);
  if(order.every((u,i)=>u===tgtRows[i].upgrade)) return;
  tgtRows=order.map(tgtRow);
  tgtRender();
  return tgtSend('POST','/order',{order},'Priority saved');
}

const tgtOpenOrder = () => tgtRows.filter(row=>row.status!=='done').map(row=>row.upgrade);

function tgtMove(upgrade,by){
  const order=tgtOpenOrder(), from=order.indexOf(upgrade), to=Math.max(0,Math.min(order.length-1,from+by));
  if(from<0||from===to) return;
  order.splice(to,0,order.splice(from,1)[0]);
  return tgtReorder(order);
}

function tgtClick(event){
  const button=event.target.closest('[data-act]');
  if(!button) return;
  const {act,upgrade,field}=button.dataset, row=tgtRow(upgrade);
  if(!row) return;
  if(act==='open'){
    if(tgtOpen.has(upgrade)) tgtOpen.delete(upgrade); else tgtOpen.add(upgrade);
    tgtRender();
  }else if(act==='step') tgtStep(button);
  else if(act==='toggle') tgtSave(upgrade,field,!row[field]);
  else if(act==='mode') tgtSave(upgrade,'mode',button.dataset.mode);
  else if(act==='top') tgtMove(upgrade,-tgtRows.length);
  else if(act==='done'&&(tgtFlush(upgrade)||true)&&confirm(`Already bought ${row.label}? The bot counts its target level as reached, stops collecting for it and works on the next target.`)){
    /* The level is not named here: a stepper flushed above may still be raising
       the goal, and the row shows the level the answer brings (CodeRabbit F2). */
    tgtSend('PUT','/'+encodeURIComponent(upgrade)+'/progress',{done:true},`${row.label}: marked as done`);
  }
  else if(act==='remove'&&confirm(`Remove ${row.label} from the targets? What was bought stays counted.`)){
    tgtSend('DELETE','/'+encodeURIComponent(upgrade),{},`${row.label} removed`);
  }
}

/* Drag by the numbered grip; the page does not scroll while it is held. */
function tgtDragStart(event){
  const grip=event.target.closest('#tgt-rows .tgt-grip');
  if(!grip||tgtSaving) return;
  event.preventDefault();
  tgtDrag={el:grip.closest('.tgt-row'),id:event.pointerId};
  tgtDrag.el.classList.add('dragging');
  try{grip.setPointerCapture(event.pointerId);}catch(e){}
}
function tgtDragMove(event){
  if(!tgtDrag||event.pointerId!==tgtDrag.id) return;
  const el=tgtDrag.el, up=el.previousElementSibling, down=el.nextElementSibling;
  const middle=node=>{const box=node.getBoundingClientRect();return box.top+box.height/2;};
  if(up&&event.clientY<middle(up)) el.parentElement.insertBefore(el,up);
  else if(down&&event.clientY>middle(down)) el.parentElement.insertBefore(down,el);
}
function tgtDragEnd(event){
  if(!tgtDrag||event.pointerId!==tgtDrag.id) return;
  const host=tgtDrag.el.parentElement;
  tgtDrag.el.classList.remove('dragging');
  tgtDrag=null;
  if(event.type==='pointercancel'){tgtRender();return;}
  tgtReorder([...host.children].map(el=>el.dataset.upgrade));
}

/* ---------- adding ---------- */
function tgtAddFields(){
  const item=tgtCatalog.find(i=>i.upgrade===document.getElementById('tgt-add-upgrade').value);
  const show=(id,on)=>{document.getElementById(id).hidden=!on;};
  show('tgt-add-level-row',!!item&&!item.needs_ore&&item.cap>1);
  show('tgt-add-ore-row',!!item&&item.needs_ore);
  show('tgt-add-current-row',!!item&&!item.needs_ore&&item.cap>1&&!item.level_from_game);
  document.getElementById('tgt-add-level').value=item?item.cap:'';
  document.getElementById('tgt-add-current').value='';
}

function addTarget(){
  const value=id=>document.getElementById(id).value.trim(), upgrade=value('tgt-add-upgrade');
  const item=tgtCatalog.find(i=>i.upgrade===upgrade);
  if(!item) return;
  const target={upgrade}, current=value('tgt-add-current');
  if(item.needs_ore) target.ore=value('tgt-add-ore');
  else if(item.cap>1) target.level=Number(value('tgt-add-level'));
  if(value('tgt-add-where')==='top') target.position=0;
  /* Left empty, the level already counted for this upgrade stays. */
  if(!item.needs_ore&&item.cap>1&&!item.level_from_game&&current!=='') target.current_level=Number(current);
  return tgtSend('POST','',target,`${item.label} added`);
}

if(typeof document!=='undefined'&&document.addEventListener){
  document.addEventListener('DOMContentLoaded',()=>{
    const card=document.getElementById('card-targets');
    card.addEventListener('click',tgtClick);
    card.addEventListener('change',event=>{
      if(event.target.dataset.field) tgtInput(event.target);
      if(event.target.id==='tgt-add-upgrade') tgtAddFields();
    });
    card.addEventListener('toggle',event=>{
      const more=event.target;
      if(!more.classList.contains('tgt-more')) return;
      if(more.open) tgtOpen.add(more.dataset.upgrade+'/more'); else tgtOpen.delete(more.dataset.upgrade+'/more');
    },true);
    card.addEventListener('keydown',event=>{
      const grip=event.target.closest('.tgt-grip');
      if(!grip||!['ArrowUp','ArrowDown'].includes(event.key)) return;
      event.preventDefault();
      const upgrade=grip.dataset.upgrade;
      tgtMove(upgrade,event.key==='ArrowUp'?-1:1);
      const moved=document.querySelector(`#tgt-rows .tgt-row[data-upgrade="${upgrade}"] .tgt-grip`);
      if(moved) moved.focus();
    });
    card.addEventListener('pointerdown',event=>{tgtPointerDown=true;tgtDragStart(event);});
    card.addEventListener('pointermove',tgtDragMove);
    for(const type of ['pointerup','pointercancel']) window.addEventListener(type,event=>{
      tgtDragEnd(event);
      setTimeout(()=>{tgtPointerDown=false;},300);     /* the click comes after pointerup */
    });
    onViewChange(view=>{if(view==='targets') loadTargets();});
    if(currentView()==='targets') loadTargets();
    setInterval(()=>{if(!document.hidden&&currentView()==='targets') loadTargets();},TGT_REFRESH_MS);
  });
}
