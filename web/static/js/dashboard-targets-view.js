/* ============================================================
   dashboard-targets-view.js — the Targets page, drawn with Preact
   Components only draw the store's state and call it (dashboard-targets-store.js).
   For other pages: `TargetRow`, `CostBars`, `CostAmounts`, `useTargets` and
   `targetsStore.openTarget(upgrade)`; the sheet opens over any page.
   ============================================================ */
const {html,render,useState,useEffect,useLayoutEffect,useRef}=htmPreact;
const TGT_REFRESH_MS=5000;
const TGT_TAP_MS=300;                 /* a click comes this soon after the finger lifts */
const TGT_STATUS={active:'Working on it',waiting:'Waiting',queued:'Queued',collected:'Collected',done:'Done',off:'Off'};
const targetsStore=createTargetsStore({ask:text=>confirm(text),say:(text,bad)=>showToast(text,bad)});

/* "farming floor 70 for ['Volcano veins']" -> "farming floor 70 for Volcano veins" */
const tgtStatus=row=>row.status_text?row.status_text.replace(/\[?'([^']*)'\]?/g,'$1'):TGT_STATUS[row.status];

/* The icons of dashboard-icons.js: <${Icon} href="#i-plus" /> */
const Icon=({href})=>html`<svg class="i" aria-hidden="true"><use href=${href} /></svg>`;

function useTargets(){
  const [state,setState]=useState(targetsStore.get());
  useLayoutEffect(()=>targetsStore.subscribe(()=>setState(targetsStore.get())),[]);
  return state;
}

/* ---------- costs ---------- */
function CostIcon({cost}){
  return cost.icon?html`<img class="tgt-icon" src=${`/static/images/game/${encodeURIComponent(cost.icon)}.png`} alt="" />`:null;
}

/* The balance; else the last reading the bot no longer relies on, dimmed with its age; else nothing. */
function CostHave({cost}){
  if(cost.have!=null) return html`<b>${fmtGame(cost.have)}</b>`;
  if(cost.last==null) return null;
  return html`<span class="tgt-old" title="Last reading. The bot reads it again before it relies on it.">${fmtGame(cost.last)}, ${fmtAgo(cost.age_s)} ago</span>`;
}

/* Small icons with amounts, for a row. The name stands in where there is no amount or no icon. */
function CostAmounts({costs}){
  return html`<span class="tgt-amounts">${costs.map(cost=>html`
    <span key=${cost.resource} class=${cost.met?'met':''} title=${cost.resource}>
      <${CostIcon} cost=${cost} />${cost.icon&&(cost.have!=null||cost.last!=null)?null:cost.resource}
      <${CostHave} cost=${cost} />${cost.need==null?null:` / ${fmtGame(cost.need)}`}
    </span>`)}</span>`;
}

/* One line with a bar per cost whose amount is known; the other costs below them. */
function CostBars({costs}){
  const known=costs.filter(cost=>cost.need!=null), rest=costs.filter(cost=>cost.need==null);
  return html`${known.map(cost=>{
    const part=cost.met?1:cost.have!=null&&cost.need?Math.min(1,cost.have/cost.need):0;
    return html`<div key=${cost.resource} class=${'tgt-cost'+(cost.met?' met':'')}>
      <${CostIcon} cost=${cost} /><span>${cost.resource}</span>
      <span>${cost.have==null&&cost.last==null?'?':html`<${CostHave} cost=${cost} />`} / ${fmtGame(cost.need)}</span>
      <span class="bar"><i style=${{width:`${Math.round(part*100)}%`}}></i></span></div>`;
  })}${rest.length?html`<div class="tgt-amounts">${rest.map(cost=>html`<span key=${cost.resource}>
      <${CostIcon} cost=${cost} />${cost.resource} <${CostHave} cost=${cost} /></span>`)}</div>
    <p class="tgt-hint">The cost of the next level is read when this target comes up.</p>`:null}`;
}

/* ---------- rows ---------- */
function tgtChips(row){
  const chips=[];
  if(row.per_prestige) chips.push(row.every_prestige?'every prestige':'this prestige only');
  if(row.level_this_prestige) chips.push(`this run: ${row.level_this_prestige}`);
  if(row.mode!=='collect_and_buy') chips.push(TGT_MODES.find(([mode])=>mode===row.mode)[1].toLowerCase());
  if(row.take_turns) chips.push(`${row.take_turns} at a time`);
  return chips;
}

/* One target. `onOpen` makes it a button; `place` is its number; `grip` holds
   the drag handlers of the Targets page. Read-only without them. */
function TargetRow({row,place,onOpen,grip,shift}){
  const body=html`<span class="row-main">
      <span class="row-name">${row.label}</span>
      <span class="row-sub tgt-status">${[tgtStatus(row),...tgtChips(row)].join(' · ')}</span>
      ${row.status==='done'?null:html`<${CostAmounts} costs=${row.costs} />`}
    </span>${row.ore==null?html`<span class="row-end num">${row.current_level??'?'} / ${row.level_this_prestige||row.level}</span>`:null}`;
  const number=place==null?null:grip
    ?html`<button type="button" class="tgt-grip" ...${grip} aria-label=${`${row.label}, position ${place}. Drag, or use the arrow keys, to move it.`}>${place}</button>`
    :html`<span class="tgt-grip">${place}</span>`;
  return html`<div class=${'row tgt-row'+(shift?.held?' held':'')} data-status=${row.status}
      style=${{transform:shift?.y?`translateY(${shift.y}px)`:''}}>${number}
    ${onOpen?html`<button type="button" class="tgt-open" data-target=${row.upgrade} onClick=${()=>onOpen(row.upgrade)}>${body}</button>`
      :html`<div class="tgt-open">${body}</div>`}</div>`;
}

/* While a number is dragged the rows only shift on screen: moving their elements
   would end the pointer's hold. The order changes when it is dropped. */
function TargetList({rows}){
  const [drag,setDrag]=useState(null);      /* {id, from, to, y, startY, boxes} */
  const list=useRef(), moved=useRef(false);
  function down(event,from){
    if(event.button||drag) return;
    moved.current=false;
    event.currentTarget.setPointerCapture(event.pointerId);
    targetsStore.hold('drag');
    const boxes=[...list.current.children].map(el=>{const box=el.getBoundingClientRect();return {top:box.top,height:box.height};});
    setDrag({id:event.pointerId,from,to:from,y:0,startY:event.clientY,boxes});
  }
  function move(event){
    if(!drag||event.pointerId!==drag.id) return;
    const y=event.clientY-drag.startY, {from,boxes}=drag;
    if(Math.abs(y)>4) moved.current=true;
    const top=boxes[from].top+y, bottom=top+boxes[from].height, middle=box=>box.top+box.height/2;
    let to=from;
    while(to<boxes.length-1&&bottom>middle(boxes[to+1])) to++;
    while(to>0&&top<middle(boxes[to-1])) to--;
    setDrag({...drag,y,to});
  }
  function up(event){
    if(!drag||event.pointerId!==drag.id) return;
    setDrag(null);
    if(event.type==='pointerup'&&drag.to!==drag.from) targetsStore.moveTo(rows[drag.from].upgrade,drag.to);
    targetsStore.release('drag');
  }
  function key(event,upgrade){
    if(!['ArrowUp','ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    const grip=event.currentTarget;
    targetsStore.moveBy(upgrade,event.key==='ArrowUp'?-1:1);
    requestAnimationFrame(()=>grip.focus());        /* a moved element loses the focus */
  }
  function shift(i){
    if(!drag) return null;
    const {from,to,y,boxes}=drag;
    if(i===from) return {held:true,y};
    if(i>from&&i<=to) return {y:-boxes[from].height};
    if(i<from&&i>=to) return {y:boxes[from].height};
    return null;
  }
  return html`<div class="tgt-list" ref=${list}>${rows.map((row,i)=>html`<${TargetRow} key=${row.upgrade} row=${row}
    place=${i+1} shift=${shift(i)} onOpen=${targetsStore.openTarget} grip=${{
      onPointerDown:event=>down(event,i),onPointerMove:move,onPointerUp:up,onPointerCancel:up,
      onKeyDown:event=>key(event,row.upgrade),
      onClick:()=>{if(!moved.current) targetsStore.openTarget(row.upgrade);}}} />`)}</div>`;
}

const Chevron=()=>html`<span class="card-toggle"><${Icon} href="#i-chevron-down" /></span>`;
function Fold({title,rows}){
  return rows.length?html`<details class="wf-demand"><summary><span>${title} (${rows.length})</span><${Chevron} /></summary>
    ${rows.map(row=>html`<${TargetRow} key=${row.upgrade} row=${row} onOpen=${targetsStore.openTarget} />`)}</details>`:null;
}

function TargetsPage(){
  const {rows,error,loaded}=useTargets(), having=(...status)=>rows.filter(row=>status.includes(row.status));
  const open=rows.filter(row=>row.status!=='done'&&row.status!=='off');
  return html`${error?html`<div class="tgt-error" role="alert">${error}</div>`:null}
    <${TargetList} rows=${open} />
    ${loaded&&!open.length?html`<div class="scr-placeholder">Nothing left to do. Add a target, or raise a level under Done.</div>`:null}
    <${Fold} title="Off" rows=${having('off')} /><${Fold} title="Done" rows=${having('done')} />`;
}

/* ---------- sheets ---------- */
/* A sheet that is open while it is drawn (dashboard-sheet.js). `opener` gets the
   focus back: the browser only returns it to what had it, and Safari gives none to a tapped button. */
function Sheet({title,opener,onClose,children}){
  const dialog=useRef();
  useLayoutEffect(()=>{
    openSheet(dialog.current);
    return ()=>{
      closeSheet(dialog.current);
      const back=document.querySelector(opener);
      if(back) back.focus({preventScroll:true});
    };
  },[]);
  /* "close" comes later: once this sheet is gone it must not close the next one. */
  return html`<dialog class="sheet" ref=${dialog} aria-labelledby="tgt-sheet-title" onClose=${()=>{if(dialog.current) onClose();}}>
    <h2 id="tgt-sheet-title">${title}</h2>${children}</dialog>`;
}

function SheetFoot({sheet,action,label,disabled}){
  return html`<div class="sheet-foot">
    ${sheet.error?html`<p class="tgt-problem" role="alert">${sheet.error}</p>`:null}
    <button type="button" class="btn quiet" data-sheet-close>${sheet.gone?'Close':'Cancel'}</button>
    ${sheet.gone?null:html`<button type="button" class="btn primary" disabled=${sheet.saving||disabled} onClick=${action}>${sheet.saving?'Saving…':label}</button>`}</div>`;
}

function Line({title,hint,children}){
  return html`<div class="row"><div class="row-main"><span class="row-name">${title}</span>${hint?html`<span class="row-sub">${hint}</span>`:null}</div>${children}</div>`;
}
function Switch({title,hint,field,on}){
  return html`<${Line} title=${title} hint=${hint}><button type="button" class="switch" role="switch" aria-checked=${String(!!on)}
    aria-label=${title} onClick=${()=>targetsStore.edit(field,!on)}></button><//>`;
}
/* `value` is what the field shows without a draft, `empty` what an empty field means. */
function DraftInput({field,sheet,value,empty,title,...rest}){
  return html`<input type="text" autocomplete="off" value=${sheet.draft[field]??value} placeholder=${empty??''}
    aria-label=${title} onInput=${event=>targetsStore.edit(field,event.target.value)} ...${rest} />`;
}
function TextLine(props){
  return html`<div class="row"><div class="row-main"><span class="row-name">${props.title}</span>
    ${props.hint?html`<span class="row-sub">${props.hint}</span>`:null}<${DraftInput} ...${props} class="field tgt-wide" /></div></div>`;
}
function Stepper(props){
  const {field,sheet,value,empty,title,hint}=props, by=step=>()=>targetsStore.step(field,step,sheet.draft[field]??value,empty);
  return html`<${Line} title=${title} hint=${hint}><span class="step">
    <button type="button" aria-label=${`Decrease: ${title}`} onClick=${by(-1)}><${Icon} href="#i-minus" /></button>
    <${DraftInput} ...${props} inputmode="numeric" />
    <button type="button" aria-label=${`Increase: ${title}`} onClick=${by(1)}><${Icon} href="#i-plus" /></button></span><//>`;
}

function TargetSheet({sheet}){
  const {row,draft}=sheet, challenge=row.ore!=null, now=field=>draft[field]??row[field], mode=now('mode');
  const number=(field,title,hint,empty)=>html`<${Stepper} field=${field} sheet=${sheet} value=${tgtShown(row,field)} title=${title} hint=${hint}
    empty=${empty??row.defaults[field]??'auto'} />`;
  return html`<${Sheet} title=${row.label} opener=${`[data-target="${row.upgrade}"]`} onClose=${targetsStore.close}>
    <div class="row-sub tgt-status" data-status=${row.status}>${tgtStatus(row)}</div>
    ${sheet.gone?html`<p class="tgt-problem" role="alert">This target is no longer in the list. Someone else removed it.</p>`:null}
    <fieldset class="sheet-body" disabled=${sheet.saving||sheet.gone}>
      ${row.status==='done'?null:html`<div><${CostBars} costs=${row.costs} /></div>`}
      ${challenge?null:number('level','Stop at level',`Now ${row.current_level??'?'}, highest ${row.cap}`)}
      ${challenge?null:html`<div><span class="row-name">What to do</span><div class="choice" role="radiogroup" aria-label="What to do">${TGT_MODES.map(([key,label])=>html`
        <button key=${key} type="button" role="radio" aria-checked=${String(mode===key)} onClick=${()=>targetsStore.edit('mode',key)}>${label}</button>`)}</div>
        <p class="tgt-hint">${TGT_MODES.find(([key])=>key===mode)[2]}</p></div>`}
      <${Switch} title="On" hint="Off: the target stays in the list and does nothing." field="enabled" on=${now('enabled')} />
      ${row.per_prestige?html`<${Switch} title="Every prestige" hint="Off: this run only, then the target switches itself off." field="every_prestige" on=${now('every_prestige')} />
        ${number('level_this_prestige','Level for this run only','Replaces the level until the next prestige. Empty: the usual level.',row.level)}`:null}
      <div class="btn-row">
        <button type="button" class="btn" onClick=${targetsStore.moveToTop}>Move to top</button>
        ${row.status==='done'?null:html`<button type="button" class="btn" onClick=${targetsStore.markDone}>Mark as done</button>`}
      </div>
      <details class="wf-demand"><summary><span>More options</span><${Chevron} /></summary>
        ${number('current_level','Current level','What the bot counts. Correct it when it is wrong.'+(challenge?' 0 starts the challenge again.':''),'?')}
        ${challenge?null:number('take_turns','Take turns','Buy this many levels, then neighbours that also take turns go first. Empty: all levels in one go.','all')}
        ${number('bombs_to_start','Bombs to start',challenge?'Plenty charges to have before it starts.':'Plenty and Transmuter charges to have before farming starts.')}
        ${challenge?null:html`${number('start_at_floor','Start at floor','Only start once this floor was reached in this run.')}
          ${number('farm_floor','Farm on floor','Empty: the best floor for the missing bar.')}
          <${Switch} title="Skip while the farm floor is locked" hint="Off: keeps climbing and holds the prestige. On: the next target goes first." field="skip_if_floor_locked" on=${now('skip_if_floor_locked')} />
          <${TextLine} field="when_done" sheet=${sheet} value=${tgtShown(row,'when_done')} title="When done, change settings" hint=${'{"section": {"KEY": value}}, live settings only.'} />`}
        <${TextLine} field="note" sheet=${sheet} value=${tgtShown(row,'note')} title="Note" />
        <button type="button" class="btn danger" onClick=${targetsStore.remove}>Remove from the list</button>
      </details>
    </fieldset>
    <${SheetFoot} sheet=${sheet} action=${targetsStore.save} label="Save" /><//>`;
}

function AddSheet({sheet,rows,catalog}){
  const item=sheet.pick, words=sheet.query.toLowerCase().split(/\s+/).filter(Boolean), listed=new Set(rows.map(row=>row.upgrade));
  const free=catalog.filter(entry=>{
    const text=`${entry.label} ${entry.costs.join(' ')}`.toLowerCase();
    return !listed.has(entry.upgrade)&&words.every(word=>text.includes(word));
  });
  const group=(title,entries)=>entries.length?html`<div><span class="t1 dim">${title}</span>${entries.map(entry=>html`
    <button key=${entry.upgrade} type="button" class="row" onClick=${()=>targetsStore.change({pick:entry,draft:{}})}>
      <span class="row-main"><span class="row-name">${entry.label}</span><span class="row-sub">${entry.costs.join(', ')||'any ore'}</span></span></button>`)}</div>`:null;
  const levels=item&&!item.needs_ore&&item.cap>1;
  return html`<${Sheet} title=${item?item.label:'Add a target'} opener="#tgt-add" onClose=${targetsStore.close}>
    <fieldset class="sheet-body" disabled=${sheet.saving}>${item?html`
      ${item.needs_ore?html`<${TextLine} field="ore" sheet=${sheet} value="" empty="Macawrock" title="Ore" />`:null}
      ${levels?html`<${Stepper} field="level" sheet=${sheet} value=${String(item.cap)} empty=${item.cap} title="Stop at level" hint=${`Highest ${item.cap}`} />`:null}
      ${levels&&!item.level_from_game?html`<${Stepper} field="current_level" sheet=${sheet} value="" empty="?" title="Current level" hint="Empty: as counted so far." />`:null}
      <${Switch} title="Put it first" hint="Off: it goes last." field="first" on=${sheet.draft.first} />
      <button type="button" class="btn" onClick=${()=>targetsStore.change({pick:null,error:''})}>Choose another</button>`
    :html`<input class="field" type="search" placeholder="Name or resource" aria-label="Search upgrades" value=${sheet.query}
        onInput=${event=>targetsStore.change({query:event.target.value})} />
      ${group('Lost on prestige',free.filter(entry=>entry.per_prestige))}${group('Permanent',free.filter(entry=>!entry.per_prestige))}
      ${free.length?null:html`<p class="tgt-hint">Nothing found that is not in the list already.</p>`}`}</fieldset>
    <${SheetFoot} sheet=${sheet} action=${targetsStore.add} label="Add" disabled=${!item} /><//>`;
}

/* Outside the views, so that a sheet can open over any of them. */
function TargetSheets(){
  const {sheet,rows,catalog}=useTargets();
  if(!sheet) return null;
  return sheet.kind==='add'?html`<${AddSheet} key="add" sheet=${sheet} rows=${rows} catalog=${catalog} />`
    :html`<${TargetSheet} key=${sheet.upgrade} sheet=${sheet} />`;
}

/* ---------- start ---------- */
if(typeof document!=='undefined'&&document.addEventListener){
  document.addEventListener('DOMContentLoaded',()=>{
    render(html`<${TargetsPage} />`,document.getElementById('tgt-rows'));
    render(html`<${TargetSheets} />`,document.getElementById('tgt-sheets'));
    /* Nothing moves under a finger, nor between its lift and the click. */
    let lifted=0;
    document.addEventListener('pointerdown',event=>{
      if(!event.target.closest('#tgt-rows,#tgt-sheets,#now-page')) return;
      clearTimeout(lifted);
      targetsStore.hold('finger');
    });
    for(const type of ['pointerup','pointercancel']) window.addEventListener(type,()=>{
      clearTimeout(lifted);
      lifted=setTimeout(()=>targetsStore.release('finger'),TGT_TAP_MS);
    });
    const refresh=()=>{if(!document.hidden&&(['targets','now'].includes(currentView())||targetsStore.get().sheet)) targetsStore.load();};
    onViewChange(refresh);
    refresh();
    setInterval(refresh,TGT_REFRESH_MS);
  });
}
