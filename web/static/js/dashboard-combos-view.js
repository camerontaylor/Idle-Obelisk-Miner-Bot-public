/* ============================================================
   dashboard-combos-view.js — the Bombs page, drawn with Preact
   Four rows to read, one per situation; each opens a sheet with a draft and one
   Save. The store has the state (dashboard-combos-store.js), the rules say what a
   row means (dashboard-combos-rules.js).
   For other pages: `ComboNowRow` (the row in use; opens its sheet over any page),
   `useCombos` and `combosStore.openRow(id)`. An element that shows one
   of them needs data-needs="combos": it is refreshed while it is seen.
   ============================================================ */
const COMBO_REFRESH_MS=5000;
const combosStore=createCombosStore({ask:text=>confirm(text),say:(text,bad)=>showToast(text,bad)});
const useCombos=()=>useStore(combosStore);

/* ---------- to read ---------- */
function Drones({drones,data,off}){
  const list=Array.isArray(drones)?drones:[];
  return html`<span class=${'combo-drones'+(off?' off':'')}>${list.length?list.map(id=>html`
    <span key=${id}><${GameIcon} name=${comboSuitIcon(id,data)} />${comboSuitName(id,data)}</span>`):comboDronesText('leave')}</span>`;
}
/* One situation. `onOpen` makes it a button. */
function ComboRow({row,data,dirty,onOpen}){
  const now=data.now&&data.now.row===row.id?comboNowText(data):null, lines=comboLines(row.value,data);
  const body=html`<${GameIcon} name=${comboBombIcon(row.value.auto,data)} size=32 />
    <span class="row-main">
      <span class="row-name">${row.label}${now?html` <span class="chip on">In use</span>`:null}${dirty?html` <span class="chip warn">Not saved</span>`:null}</span>
      <span class="combo-line">${lines.base}</span>
      <${Drones} drones=${row.value.drones} data=${data} off=${!data.switching} />
      ${lines.steps.map(step=>html`<span class="combo-line" key=${step.from}><b class="num">From floor ${step.from}:</b> ${step.text}</span>`)}
      ${now&&now.text?html`<span class="row-sub combo-now">${now.text}</span>`:null}
      ${now&&now.backup?html`<span class="row-sub combo-backup">Backup bomb: ${now.backup}</span>`:null}
    </span>`;
  return onOpen?html`<button type="button" class="row combo-row" data-combo=${row.id} onClick=${()=>onOpen(row.id)}>${body}
      <span class="row-end"><${Icon} href="#i-chevron-right" /></span></button>`
    :html`<div class="row combo-row">${body}</div>`;
}
/* What is in force in one line, for the Now page, the drones as icons. A tap opens the sheet of its row.
   A forced bomb (prestige) has no row and a paused bot no bomb: then the reason says it all. */
function ComboNowRow(){
  const {data}=useCombos(), now=data&&data.now, row=now&&data.rows.find(item=>item.id===now.row);
  if(!data) return null;
  if(!now||!(now.auto||now.why)) return html`<p class="now-why">No decision yet.</p>`;
  const full=row&&now.auto, drones=full&&data.switching&&Array.isArray(now.drones)?now.drones:[], backup=full&&comboNowText(data).backup;
  const body=html`<${GameIcon} name=${now.auto?comboBombIcon(now.auto,data):''} size=${34} />
      <span class="row-main">${row?html`<span class="row-name">${row.label} <span class="chip on">In use</span>${combosStore.dirty(row.id)?html` <span class="chip warn">Not saved</span>`:null}</span>`:null}
        <span class="row-sub">${full?comboForceText(now,data):now.why||comboBombName(now.auto,data)}</span></span>
      <span class="now-suits">${drones.map(id=>{const name=comboSuitName(id,data), icon=comboSuitIcon(id,data);
        return icon?html`<${GameIcon} key=${id} name=${icon} size=${26} label=${name} />`:html`<span key=${id} class="chip">${name}</span>`;})}</span>`;
  return html`${row?html`<button type="button" class="row now-combo" data-combo=${row.id} onClick=${()=>combosStore.openRow(row.id)}>${body}</button>`
      :html`<div class="row now-combo">${body}</div>`}
    ${backup?html`<p class="now-warn">Backup bomb: ${backup}</p>`:null}`;
}

function OpenLine({id,title,hint,onOpen}){
  return html`<button type="button" class="row" data-combo=${id} onClick=${onOpen}><span class="row-main"><span class="row-name">${title}</span>
    <span class="row-sub">${hint}</span></span><span class="row-end"><${Icon} href="#i-chevron-right" /></span></button>`;
}
const comboVeinEnd=data=>data.vein_last_floor>0?`Past floor ${data.vein_last_floor}`:'Past the last vein floor';

function BombsPage(){
  const {data,loadError,notice,undo,saving}=useCombos();
  const problem=loadError?html`<p class="notice bad" role="alert">${loadError}</p>`:null;
  if(!data) return html`<div class="card">${problem||html`<div class="scr-placeholder">Loading…</div>`}</div>`;
  const defaults=comboDefaults(data), pause=data.drone_pause_below>1?` All drones pause before floor ${data.drone_pause_below}.`:'';
  const forced=data.now&&!data.now.row&&data.now.why;           /* a bomb for the prestige belongs to no row */
  return html`<div class="card"><div class="card-hdr static"><h2 class="card-title">Bombs and drones</h2></div>
      ${problem}${notice?html`<p class="notice" role="status">${notice}</p>`:null}
      ${forced?html`<p class="notice" role="status">Now: ${forced}</p>`:null}
      ${undo&&combosStore.undoOpen()?html`<div class="notice combo-undo" role="status"><span>${undo.text}</span>
        <button type="button" class="btn" disabled=${saving} onClick=${combosStore.undo}>Undo</button></div>`:null}
      ${data.rows.map(row=>html`<${ComboRow} key=${row.id} row=${row} data=${data} dirty=${combosStore.dirty(row.id)} onOpen=${combosStore.openRow} />`)}</div>
    <div class="card"><div class="card-hdr static"><h2 class="card-title">For all rows</h2></div>
      <${Line} title="Drone swapping" hint=${(data.switching?'The row in use picks the drones.':'Off: the drones above are not put on.')+pause}><${StrategySwitch} id="drones.switching" /><//>
      <${OpenLine} id="defaults" title="Defaults" onOpen=${combosStore.openDefaults}
        hint=${`${comboDefaultsText(defaults)}. ${comboVeinEnd(data)}, ${comboBombName(defaults.vein_swap,data)} instead of the Veinmorpher.`} />
      <${OpenLine} id="saved" title="Saved combos and reset" onOpen=${combosStore.openSaved} hint=${`${(data.saved||[]).length} saved`} /></div>`;
}

/* ---------- to edit ---------- */
function BombChoice({value,data,onPick}){
  return html`<div class="tiles" role="radiogroup" aria-label="Bomb">${comboBombs(data).map(bomb=>html`
    <button key=${bomb.id} type="button" role="radio" aria-checked=${String(bomb.id===value)} onClick=${()=>onPick(bomb.id)}>
      <${GameIcon} name=${bomb.icon} size=28 /><span>${comboBombName(bomb.id,data)}</span></button>`)}</div>`;
}
function DroneChoice({value,data,onToggle}){
  const list=Array.isArray(value)?value:[], max=comboLimits(data).max_suits, full=list.length>=max;
  return html`<div class="tiles" role="group" aria-label="Drones">${comboSuits(data).map(suit=>{const on=list.includes(suit.id);return html`
      <button key=${suit.id} type="button" aria-pressed=${String(on)} disabled=${full&&!on} onClick=${()=>onToggle(suit.id)}>
        <${GameIcon} name=${suit.icon} size=28 /><span>${suit.label||suit.id}</span></button>`;})}</div>
    <p class="hint">${!list.length?'None picked: the drones stay as they are.':full?`${list.length} of ${max} picked. Tap one to take it off.`:`${list.length} of ${max} picked.`}</p>`;
}
/* The control of one part, at the start of the run (step null) or from a floor on. */
function PartControl({part,step,source,data}){
  const value=source[part], set=next=>combosStore.setPart(step,part,next);
  if(part==='auto') return html`<${BombChoice} value=${value} data=${data} onPick=${set} />`;
  if(part==='drones') return html`<${DroneChoice} value=${value} data=${data} onToggle=${suit=>combosStore.toggleDrone(step,suit)} />`;
  if(part==='pulse') return html`<${Switch} label="Transmuter pulse" on=${value==='transmuter'} onToggle=${on=>set(on?'transmuter':'off')} />`;
  const clicks=String(value.clicks);
  return html`<${Stepper} label="Clicks" value=${clicks} onInput=${text=>combosStore.setClicks(step,text)} onStep=${by=>combosStore.stepClicks(step,by,clicks)} />`;
}
/* One part: its value, then the floors where it changes. */
function ComboPart({part,value,data}){
  const label=COMBO_PART_LABELS[part], small=part==='pulse'||part==='extra', byDefault=part==='extra'&&!comboNamesExtra(value);
  const steps=value.steps.filter(step=>comboHas(step,part)), full=comboAddFloor(value,part,null,comboLimits(data).max_steps)===null;
  const control=byDefault?null:html`<${PartControl} part=${part} step=${null} source=${value} data=${data} />`;
  return html`<section class="combo-part" data-part=${part}>
    <${Line} title=${label} hint=${byDefault?`Default for all rows: ${comboDefaultsText(comboDefaults(data))}`:''}>${small?control:null}<//>
    ${small?null:control}
    ${steps.map(step=>html`<div class="combo-step" key=${step._id}>
      <div class="combo-floor"><span>From floor</span>
        <${Stepper} label=${`${label}: from floor`} value=${String(step.from)} onInput=${text=>combosStore.setFloor(step._id,text)}
          onStep=${by=>combosStore.stepFloor(step._id,by,step.from)} />
        <button type="button" class="icon-btn" aria-label=${`Remove this change: ${label}`} onClick=${()=>combosStore.removeStep(step._id)}><${Icon} href="#i-x" /></button></div>
      ${small?html`<${Line} title=${label}><${PartControl} part=${part} step=${step._id} source=${step} data=${data} /><//>`
        :html`<${PartControl} part=${part} step=${step._id} source=${step} data=${data} />`}</div>`)}
    <div class="btn-row">${byDefault?html`<button type="button" class="btn quiet" onClick=${combosStore.ownClicks}>Set for this row</button>`
      :html`<button type="button" class="btn quiet" disabled=${full} onClick=${()=>combosStore.addStep(part)}>Change from a floor</button>`}
      ${part==='extra'&&!byDefault?html`<button type="button" class="btn quiet" onClick=${combosStore.defaultClicks}>Use the default</button>`:null}</div></section>`;
}

function RowSheet({id,state}){
  const {data,saving}=state, row=combosStore.row(id), draft=state.drafts[id], {value}=draft;
  const oneLine=item=>`${comboDronesText(item.drones,data)} · ${comboSummary(item,data)}`;
  /* Judged as the bot sees the row: with the default clicks. */
  const warnings=comboWarnings(comboWithDefaults(value,comboDefaults(data)),{rowId:id,vein_last_floor:data.vein_last_floor,
    vein_swap:id==='target_veins'?'':comboBombName(comboDefaults(data).vein_swap,data)});
  if(combosStore.moved(id)) warnings.unshift('This row was changed somewhere else meanwhile. Save replaces that change.');
  return html`<${Sheet} title=${row.label} opener=${`[data-combo="${id}"]`} onClose=${combosStore.close}>
    <fieldset class="sheet-body" disabled=${saving}>
      <${Select} label="Copy from" value="" choices=${['',...comboCopySources(data,id).map(source=>source.key)]} onPick=${combosStore.copyFrom}
        names=${{'':'Copy from…',...Object.fromEntries(comboCopySources(data,id).map(source=>[source.key,`${source.label}: ${comboBombName(source.value.auto,data)}, ${comboDronesText(source.value.drones,data)}`]))}} />
      ${warnings.length?html`<div>${warnings.map(text=>html`<p class="notice" key=${text}>${text}</p>`)}</div>`:null}
      ${COMBO_PART_LIST.map(part=>html`<${ComboPart} key=${part} part=${part} value=${value} data=${data} />`)}
      <details class="wf-demand"><summary><span>Save as a combo, reset</span><${Chevron} /></summary>
        <div class="combo-name"><input type="text" class="field" maxlength="40" autocomplete="off" placeholder="Name for this combo" aria-label="Name for the saved combo"
          value=${draft.name} onInput=${event=>combosStore.setName(event.target.value)} />
          <button type="button" class="btn" onClick=${combosStore.saveCombo}>Save combo</button></div>
        <p class="hint">Preset ${data.preset}: ${oneLine(row.preset_value)}</p>
        <button type="button" class="btn" disabled=${!row.changed} onClick=${combosStore.reset}>${row.changed?'Reset this row to the preset':'Same as the preset'}</button></details>
    </fieldset>
    <${SheetFoot} sheet=${{saving,error:draft.error}} action=${combosStore.save} label="Save" disabled=${!combosStore.dirty(id)} onCancel=${combosStore.discard} /><//>`;
}

function DefaultsSheet({sheet,data,saving}){
  const {draft}=sheet, rows=data.rows.filter(row=>!comboNamesExtra(row.value)).length, max=comboLimits(data).clicks_max;
  const bombs=Array.isArray(data.vein_swaps)?data.vein_swaps:comboBombs(data).map(bomb=>bomb.id).filter(id=>id!=='veinmorph');
  const number=(field,title,hint,low,high)=>html`<${Line} title=${title} hint=${hint}><${Stepper} label=${title} value=${String(draft[field])}
    onInput=${text=>combosStore.editDefaults(field,text)}
    onStep=${by=>combosStore.editDefaults(field,Math.max(low,Math.min(high,(Number(draft[field])||0)+by)))} /><//>`;
  return html`<${Sheet} title="Defaults for all rows" opener='[data-combo="defaults"]' onClose=${combosStore.close}>
    <fieldset class="sheet-body" disabled=${saving}><div>
      ${number('clicks','Clicks',`On the mine after each pulse. ${rows?`Used by ${rows} of ${data.rows.length} rows; the others set their own.`:'No row uses them: each sets its own.'}`,0,max)}
      ${number('clicks_from','Clicks from floor','No clicks before this floor.',1,999)}
      <${Line} title="Instead of the Veinmorpher" hint=${`${comboVeinEnd(data)} there are no veins. Every row but Target veins fires this bomb there.`}>
        <${Select} label="Bomb past the last vein floor" value=${draft.vein_swap} choices=${bombs}
          names=${Object.fromEntries(bombs.map(id=>[id,comboBombName(id,data)]))} onPick=${id=>combosStore.editDefaults('vein_swap',id)} /><//></div>
    </fieldset>
    <${SheetFoot} sheet=${{saving,error:sheet.error}} action=${combosStore.saveDefaults} label="Save"
      disabled=${comboSame(draft,comboDefaults(data))} onCancel=${combosStore.discard} /><//>`;
}

function SavedSheet({sheet,data,saving}){
  const saved=data.saved||[];
  return html`<${Sheet} title="Saved combos" opener='[data-combo="saved"]' onClose=${combosStore.close}>
    <fieldset class="sheet-body" disabled=${saving}>
      <div>${saved.length?saved.map(item=>html`<${Line} key=${item.name} title=${item.name} hint=${`${comboDronesText(item.value.drones,data)} · ${comboSummary(item.value,data)}`}>
        <button type="button" class="btn quiet" aria-label=${`Delete ${item.name}`} onClick=${()=>combosStore.deleteSaved(item.name)}>Delete</button><//>`)
        :html`<p class="hint">None yet. Open a row to save its settings under a name. "Copy from" in a row brings them back.</p>`}</div>
      <button type="button" class="btn danger" disabled=${!data.rows.some(row=>row.changed)} onClick=${combosStore.resetAll}>Reset all four rows to preset ${data.preset}</button>
    </fieldset>
    <${SheetFoot} sheet=${{gone:true,error:sheet.error}} /><//>`;
}

function ComboSheets(){
  const state=useCombos(), {sheet,data,saving}=state;
  if(!sheet) return null;
  if(sheet.kind==='row') return html`<${RowSheet} key=${sheet.id} id=${sheet.id} state=${state} />`;
  return sheet.kind==='defaults'?html`<${DefaultsSheet} key="defaults" sheet=${sheet} data=${data} saving=${saving} />`
    :html`<${SavedSheet} key="saved" sheet=${sheet} data=${data} saving=${saving} />`;
}

/* ---------- start ---------- */
if(typeof document!=='undefined'&&document.addEventListener){
  document.addEventListener('DOMContentLoaded',()=>{
    render(html`<${BombsPage} />`,document.getElementById('bombs-page'));
    mountSheets('combo-sheets',ComboSheets);
    holdWhileTouched('[data-needs~="combos"],#combo-sheets',combosStore);
    pollWhileSeen('[data-needs~="combos"]',COMBO_REFRESH_MS,combosStore.load,()=>!!combosStore.get().sheet);
  });
}
