/* ============================================================
   dashboard-combos.js - Home card "Bombs & drones"
   One combo per situation (star floor, target ore, target veins, everything
   else): the auto-fire bomb, the Transmuter pulse, clicks and the drone suits
   (docs/COMBO_ROWS_PLAN.md, GET /api/combos). Every row is edited as a draft
   with Save and Cancel; Save sends only that row with PUT. Rows are not drawn
   again while a finger is down, a field is focused or a change is on its way;
   a changed refresh keeps the focused control and an input's selection, and
   an unchanged answer draws nothing. A typed saved-combo name stays in its
   row until the combo is saved or the row is closed. Pure helpers (summary,
   inherited values, warnings, draft to payload) are small functions so
   tests/test_dashboard_combos.cjs can call them.
   ============================================================ */
const COMBO_REFRESH_MS = 5000;
const COMBO_PART_LIST = ['auto', 'pulse', 'extra', 'drones'];
const COMBO_PART_LABELS = {auto: 'Bomb', pulse: 'Transmuter pulse', extra: 'Clicks', drones: 'Drones'};

let comboData = null;
const cboOpen = new Set();          /* rows whose details are shown */
const cboDrafts = {};               /* row id -> draft value (steps carry an internal _id) */
const cboDraftPresets = {};         /* row id -> the preset the draft was made on */
const cboErrors = {};               /* row id -> error text shown beside the row */
const cboSavedNames = {};           /* row id -> typed saved-combo name */
let cboSavedError = '';
let cboLoadError = '';
let cboPresetNotice = '', cboDropping = false;
let cboSaving = 0, cboSwitchBusy = false, cboPointerDown = false;
let cboListbox = null, cboIdSeq = 0;
let cboLast = Promise.resolve();    /* changes are sent one after the other */

/* ---------- small helpers ---------- */
function comboClone(value){ return JSON.parse(JSON.stringify(value)); }
function comboHas(obj, key){ return !!obj && Object.prototype.hasOwnProperty.call(obj, key); }
function comboBombs(data){
  const list = (data || comboData || {}).bombs;
  return Array.isArray(list) ? list : [];
}
function comboSuits(data){
  const list = (data || comboData || {}).suits;
  return Array.isArray(list) ? list : [];
}
function comboBombById(id, data){
  return comboBombs(data).find(bomb => bomb.id === id) || null;
}
function comboBombShortLabel(label){
  return String(label || '')
    .replace(/^Bomb of\s+/i, '')
    .replace(/\s+Bomb$/i, '')
    .replace(/^Megabomb$/i, 'Mega');
}
function comboBombName(id, data){
  const bomb = comboBombById(id, data);
  return bomb && bomb.label ? comboBombShortLabel(bomb.label) : String(id || '');
}
function comboSuitName(id, data){
  const suit = comboSuits(data).find(item => item.id === id);
  return (suit && suit.label) || String(id || '');
}
function comboBombIcon(id, data){
  const bomb = comboBombById(id, data);
  return bomb && bomb.icon ? bomb.icon : '';
}

/* ---------- plain-English text ---------- */
function comboDronesText(drones, data){
  if (!Array.isArray(drones) || !drones.length) return 'drones left as they are';
  return drones.map(id => comboSuitName(id, data)).join(', ');
}
function comboPartValueText(part, value, data){
  if (part === 'auto') return comboBombName(value, data);
  if (part === 'pulse') return value === 'transmuter' ? 'on' : 'off';
  if (part === 'extra'){
    const n = value && Number.isInteger(value.clicks) ? value.clicks : 0;
    return `${n} click${n === 1 ? '' : 's'}`;
  }
  if (part === 'drones'){
    return (!Array.isArray(value) || !value.length) ? 'leave as they are'
      : value.map(id => comboSuitName(id, data)).join(', ');
  }
  return '';
}

/* Collapsed summary: "Plenty + Transmuter pulse, from 43 +4 clicks / Elixir, Bomb Bear, Void" */
function comboSummary(value, data){
  const row = value || {};
  let text = comboBombName(row.auto, data);
  text += row.pulse === 'transmuter' ? ' + Transmuter pulse' : ', pulse off';
  const clicks = row.extra && Number.isInteger(row.extra.clicks) ? row.extra.clicks : 0;
  if (clicks > 0) text += `, ${clicks} click${clicks === 1 ? '' : 's'}`;
  for (const step of comboStepsSorted(row)){
    if (!step || !Number.isInteger(step.from)) continue;
    const bits = [];
    if (comboHas(step, 'auto')) bits.push(comboBombName(step.auto, data));
    if (comboHas(step, 'pulse')) bits.push(step.pulse === 'transmuter' ? 'Transmuter pulse' : 'no pulse');
    if (comboHas(step, 'extra')){
      const n = step.extra && Number.isInteger(step.extra.clicks) ? step.extra.clicks : 0;
      bits.push(`+${n} click${n === 1 ? '' : 's'}`);
    }
    if (comboHas(step, 'drones')){
      bits.push(comboDronesText(step.drones, data));
    }
    if (bits.length) text += `, from ${step.from} ${bits.join(', ')}`;
  }
  return `${text} / ${comboDronesText(row.drones, data)}`;
}

/* ---------- floor steps and inherited values ---------- */
function comboStepsSorted(row){
  const steps = Array.isArray(row && row.steps) ? row.steps : [];
  return steps.map((step, index) => ({step, index}))
    .sort((a, b) => {
      const fa = Number.isInteger(a.step && a.step.from) ? a.step.from : 0;
      const fb = Number.isInteger(b.step && b.step.from) ? b.step.from : 0;
      return fa - fb || a.index - b.index;
    })
    .map(item => item.step);
}
function comboPartValues(source){
  const src = source || {};
  return {
    auto: src.auto,
    pulse: src.pulse,
    extra: src.extra && Number.isInteger(src.extra.clicks) ? {clicks: src.extra.clicks} : {clicks: 0},
    drones: Array.isArray(src.drones) ? src.drones.slice() : src.drones,
  };
}
function comboResolve(row, floor){
  const out = comboPartValues(row);
  for (const step of comboStepsSorted(row)){
    if (!step || !Number.isInteger(step.from) || step.from > floor) continue;
    for (const part of COMBO_PART_LIST){
      if (comboHas(step, part)) out[part] = comboClone(step[part]);
    }
  }
  return out;
}
/* Parts a step inherits from the base and the steps before it. The step is
   named by {id: step._id}; a bare number used to mean a sorted index, which
   collided with numeric step ids. */
function comboInherited(row, ref){
  const id = ref && typeof ref === 'object'
    ? (comboHas(ref, 'id') ? ref.id : (comboHas(ref, '_id') ? ref._id : null)) : null;
  if (id === null || id === undefined) throw new Error('comboInherited: pass {id}');
  const steps = comboStepsSorted(row);
  const out = comboPartValues(row);
  for (const step of steps){
    if (!step) continue;
    if (step._id != null && String(step._id) === String(id)) break;
    for (const part of COMBO_PART_LIST){
      if (comboHas(step, part)) out[part] = comboClone(step[part]);
    }
  }
  return out;
}

/* The pause applies to every row, so the card shows it once under the switch. */
function comboWarnings(value, opts){
  const out = [];
  if (!value) return out;
  const options = opts || {};
  const steps = comboStepsSorted(value);
  const rowId = options.rowId || options.row || '';
  const last = options.vein_last_floor;
  /* Veins run out after the last vein floor (floors with a higher number). */
  if (rowId !== 'target_veins' && Number.isInteger(last) && last > 0){
    const candidates = [last + 1];
    for (const step of steps){
      if (step && Number.isInteger(step.from) && step.from > last) candidates.push(step.from);
    }
    const floors = [...new Set(candidates)].sort((a, b) => a - b);
    let autoAt = null, droneAt = null;
    for (const floor of floors){
      const parts = comboResolve(value, floor);
      if (autoAt == null && parts.auto === 'veinmorph') autoAt = floor;
      if (droneAt == null && Array.isArray(parts.drones) && parts.drones.includes('veinseeker')) droneAt = floor;
      if (autoAt != null && droneAt != null) break;
    }
    if (autoAt != null) out.push(`Veinmorpher only works up to floor ${last}: this row uses it from floor ${autoAt}.`);
    if (droneAt != null) out.push(`Veinseeker only works up to floor ${last}: this row wears it from floor ${droneAt}.`);
  }
  return out;
}

/* ---------- draft validation and payload ---------- */
function comboBuildPayload(draft, opts){
  const options = opts || {};
  const bombIds = (Array.isArray(options.bombs) ? options.bombs : [])
    .map(item => typeof item === 'string' ? item : item.id);
  const suitIds = (Array.isArray(options.suits) ? options.suits : [])
    .map(item => typeof item === 'string' ? item : item.id);
  const pulses = Array.isArray(options.pulses) && options.pulses.length ? options.pulses : ['transmuter', 'off'];
  const maxClicks = Number.isInteger(options.clicks_max) ? options.clicks_max : 12;
  const maxSuits = Number.isInteger(options.max_suits) ? options.max_suits : 3;
  const maxSteps = Number.isInteger(options.max_steps) ? options.max_steps : 8;
  const source = draft || {};

  const checkAuto = (value, where) => {
    if (!bombIds.includes(value)) return `${where}: choose a bomb from the list.`;
    return null;
  };
  const checkPulse = (value, where) => {
    if (!pulses.includes(value)) return `${where}: the pulse must be on or off.`;
    return null;
  };
  const checkExtra = (value, where) => {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return `${where}: clicks are missing.`;
    const keys = Object.keys(value);
    if (keys.some(key => key !== 'clicks')) return `${where}: unknown click setting.`;
    if (!Number.isInteger(value.clicks) || value.clicks < 0 || value.clicks > maxClicks){
      return `${where}: clicks must be a whole number from 0 to ${maxClicks}.`;
    }
    return null;
  };
  const checkDrones = (value, where) => {
    if (value === 'leave') return null;
    if (!Array.isArray(value) || !value.length || value.length > maxSuits){
      return `${where}: choose 1 to ${maxSuits} drones, or leave them as they are.`;
    }
    if (new Set(value).size !== value.length) return `${where}: each drone can be chosen once.`;
    if (value.some(id => !suitIds.includes(id))) return `${where}: choose drones from the list.`;
    return null;
  };

  for (const [part, check] of [['auto', checkAuto], ['pulse', checkPulse], ['extra', checkExtra], ['drones', checkDrones]]){
    const error = check(source[part], COMBO_PART_LABELS[part]);
    if (error) return {ok: false, error};
  }
  const base = {
    auto: source.auto,
    pulse: source.pulse,
    extra: {clicks: source.extra.clicks},
    drones: Array.isArray(source.drones) ? source.drones.slice() : source.drones,
  };
  const rawSteps = Array.isArray(source.steps) ? source.steps : [];
  if (rawSteps.length > maxSteps) return {ok: false, error: `At most ${maxSteps} floor steps are allowed.`};
  const steps = [], seen = new Set();
  for (const step of rawSteps){
    if (!step || typeof step !== 'object' || Array.isArray(step)) return {ok: false, error: 'A floor step is not valid.'};
    if (!Number.isInteger(step.from) || step.from < 1 || step.from > 999){
      return {ok: false, error: 'Every floor step needs a whole floor from 1 to 999.'};
    }
    if (seen.has(step.from)) return {ok: false, error: `Floor ${step.from} is used by two steps.`};
    seen.add(step.from);
    const out = {from: step.from};
    for (const part of COMBO_PART_LIST){
      if (!comboHas(step, part)) continue;
      const error = part === 'auto' ? checkAuto(step[part], `Floor ${step.from} bomb`)
        : part === 'pulse' ? checkPulse(step[part], `Floor ${step.from} pulse`)
        : part === 'extra' ? checkExtra(step[part], `Floor ${step.from} clicks`)
        : checkDrones(step[part], `Floor ${step.from} drones`);
      if (error) return {ok: false, error};
      out[part] = part === 'extra' ? {clicks: step.extra.clicks}
        : part === 'drones' && Array.isArray(step.drones) ? step.drones.slice() : step[part];
    }
    if (!COMBO_PART_LIST.some(part => comboHas(out, part))){
      return {ok: false, error: `Floor ${step.from} changes nothing: pick at least one part.`};
    }
    steps.push(out);
  }
  steps.sort((a, b) => a.from - b.from);
  return {ok: true, value: {...base, steps}};
}
function comboNewStepFloor(steps, nowFloor){
  const used = new Set((Array.isArray(steps) ? steps : [])
    .map(step => step && step.from).filter(from => Number.isInteger(from)));
  if (Number.isInteger(nowFloor) && nowFloor >= 1 && nowFloor <= 999 && !used.has(nowFloor)) return nowFloor;
  let max = 0;
  used.forEach(from => { if (from > max) max = from; });
  if (max && max < 999) return max + 1;
  for (let floor = 1; floor <= 999; floor++) if (!used.has(floor)) return floor;
  return 1;
}
function comboSetDrone(drones, index, suitId, maxSuits){
  const limit = Number.isInteger(maxSuits) && maxSuits > 0 ? maxSuits : 3;
  const arr = Array.isArray(drones) ? drones.slice() : [];
  if (index < 0 || index >= limit) return arr.length ? arr : 'leave';
  if (!suitId){
    if (index === 0) return 'leave';
    arr.splice(index, 1);
    return arr.length ? arr : 'leave';
  }
  if (index < arr.length){
    if (arr[index] === suitId) return arr;
    const other = arr.indexOf(suitId);
    if (other >= 0) arr[other] = arr[index];
    arr[index] = suitId;
    return arr;
  }
  if (arr.length >= limit || arr.includes(suitId)) return arr;
  arr.push(suitId);
  return arr;
}
function comboCopySources(data, rowId){
  const out = [];
  if (!data) return out;
  for (const row of (Array.isArray(data.rows) ? data.rows : [])){
    if (row.id === rowId) continue;
    out.push({key: 'row:' + row.id, label: row.label, value: comboClone(row.value)});
  }
  for (const saved of (Array.isArray(data.saved) ? data.saved : [])){
    out.push({key: 'saved:' + saved.name, label: 'Saved: ' + saved.name, value: comboClone(saved.value)});
  }
  const mine = (Array.isArray(data.rows) ? data.rows : []).find(row => row.id === rowId);
  if (mine && mine.previous){
    out.push({key: 'previous', label: 'Before the last change', value: comboClone(mine.previous)});
  }
  return out;
}
/* Keyboard movement in the bomb listbox (pure, so the test can call it). */
function comboListboxNext(index, key, count){
  if (!count) return {index: 0, select: false, close: false};
  const at = Math.max(0, Math.min(count - 1, index));
  if (key === 'ArrowDown') return {index: (at + 1) % count, select: false, close: false};
  if (key === 'ArrowUp') return {index: (at - 1 + count) % count, select: false, close: false};
  if (key === 'Home') return {index: 0, select: false, close: false};
  if (key === 'End') return {index: count - 1, select: false, close: false};
  if (key === 'Enter' || key === ' ') return {index: at, select: true, close: false};
  if (key === 'Escape') return {index: at, select: false, close: true};
  return {index: at, select: false, close: false};
}

/* ---------- drafts ---------- */
function comboComparable(value){
  const row = value || {};
  const out = {
    auto: row.auto,
    pulse: row.pulse,
    extra: {clicks: row.extra && Number.isInteger(row.extra.clicks) ? row.extra.clicks : 0},
    drones: Array.isArray(row.drones) ? row.drones.slice() : row.drones,
    steps: [],
  };
  for (const step of comboStepsSorted(row)){
    if (!step) continue;
    const copy = {from: step.from};
    for (const part of COMBO_PART_LIST){
      if (comboHas(step, part)) copy[part] = comboClone(step[part]);
    }
    out.steps.push(copy);
  }
  return out;
}
function comboSame(a, b){ return JSON.stringify(a) === JSON.stringify(b); }
function comboSortDraft(draft){
  if (!draft || !Array.isArray(draft.steps)) return draft;
  draft.steps.sort((a, b) => {
    const fa = Number.isInteger(a && a.from) ? a.from : 1e9;
    const fb = Number.isInteger(b && b.from) ? b.from : 1e9;
    return fa - fb || ((a && a._id) || 0) - ((b && b._id) || 0);
  });
  return draft;
}
function comboDraftFrom(value){
  const draft = comboClone(value || {});
  draft.extra = draft.extra && Number.isInteger(draft.extra.clicks) ? {clicks: draft.extra.clicks} : {clicks: 0};
  draft.steps = (Array.isArray(draft.steps) ? draft.steps : []).map(step => {
    const out = comboClone(step);
    out._id = ++cboIdSeq;
    return out;
  });
  return comboSortDraft(draft);
}
function cboClicksMax(){
  return comboData && Number.isInteger(comboData.clicks_max) ? comboData.clicks_max : 12;
}
function cboMaxSuits(){
  return comboData && Number.isInteger(comboData.max_suits) ? comboData.max_suits : 3;
}
function cboMaxSteps(){
  return comboData && Number.isInteger(comboData.max_steps) ? comboData.max_steps : 8;
}
function comboLimits(){
  const data = comboData || {};
  return {
    clicks_max: cboClicksMax(), max_suits: cboMaxSuits(), max_steps: cboMaxSteps(),
    bombs: comboBombs(data).map(bomb => bomb.id),
    suits: comboSuits(data).map(suit => suit.id),
    pulses: Array.isArray(data.pulses) && data.pulses.length ? data.pulses : ['transmuter', 'off'],
  };
}
function cboRow(id){
  return comboData && Array.isArray(comboData.rows) ? comboData.rows.find(row => row.id === id) || null : null;
}
function comboDraft(id){
  const row = cboRow(id);
  if (!row) return null;
  if (!cboDrafts[id]){
    cboDrafts[id] = comboDraftFrom(row.value);
    cboDraftPresets[id] = comboData ? comboData.preset : null;
  }
  return cboDrafts[id];
}
function cboDraftPresetFor(id){
  return cboDraftPresets[id] || (comboData ? comboData.preset : null);
}
function cboFindStep(draft, stepKey){
  if (!draft || !Array.isArray(draft.steps)) return null;
  return draft.steps.find(step => String(step._id) === String(stepKey)) || null;
}
function comboDirty(id){
  const row = cboRow(id), draft = cboDrafts[id];
  if (!row || !draft) return false;
  return !comboSame(comboComparable(draft), comboComparable(row.value));
}

/* ---------- drawing ---------- */
function cboBombControl(rowId, stepKey, auto, readonly, focusKey){
  const icon = comboBombIcon(auto);
  const name = comboBombName(auto);
  const dis = readonly ? ' disabled' : '';
  return `<div class="cbo-lb-wrap">
    <button class="cbo-lb-btn" type="button" data-act="open-lb" data-row="${esc(rowId)}" data-step="${esc(stepKey)}" data-focus="${esc(focusKey)}"
      aria-haspopup="listbox" aria-expanded="false" aria-label="Bomb: ${esc(name)}"${dis}>
      <img class="cbo-bomb-icon" src="/static/images/game/${encodeURIComponent(icon)}.png" alt="">
      <span class="cbo-lb-label">${esc(name)}</span>
      <span class="cbo-lb-caret" aria-hidden="true">&#x25BE;</span>
    </button>
  </div>`;
}
function cboPulseControl(rowId, stepKey, pulse, readonly, focusKey){
  const on = pulse === 'transmuter';
  const dis = readonly ? ' disabled' : '';
  return `<span class="cbo-toggle">
    <button class="switch ${on ? 'on' : 'off'}" type="button" role="switch" aria-checked="${on ? 'true' : 'false'}"
      aria-label="Transmuter pulse" data-act="pulse" data-row="${esc(rowId)}" data-step="${esc(stepKey)}" data-focus="${esc(focusKey)}"${dis}></button>
    <span class="cbo-state" aria-hidden="true">${on ? 'On' : 'Off'}</span>
  </span>`;
}
function cboClicksControl(rowId, stepKey, clicks, enabled, readonly, focusKey){
  const dis = readonly || !enabled ? ' disabled' : '';
  const value = Number.isInteger(clicks) ? clicks : 0;
  return `<span class="cbo-stepper">
    <button class="run-step" type="button" data-act="clicks-minus" data-row="${esc(rowId)}" data-step="${esc(stepKey)}"
      data-focus="${esc(focusKey + '-minus')}" aria-label="Fewer clicks"${dis}>&#x2212;</button>
    <input type="number" inputmode="numeric" min="0" max="${cboClicksMax()}" step="1" value="${esc(value)}"
      data-act="clicks-input" data-row="${esc(rowId)}" data-step="${esc(stepKey)}" data-focus="${esc(focusKey)}"
      aria-label="Clicks"${dis}>
    <button class="run-step" type="button" data-act="clicks-plus" data-row="${esc(rowId)}" data-step="${esc(stepKey)}"
      data-focus="${esc(focusKey + '-plus')}" aria-label="More clicks"${dis}>+</button>
  </span>`;
}
function cboDronesControl(rowId, stepKey, drones, readonly, focusKey){
  const leave = !Array.isArray(drones) || !drones.length;
  const list = leave ? [] : drones;
  const dis = readonly ? ' disabled' : '';
  const limit = cboMaxSuits();
  let html = `<div class="cbo-drones">
    <div class="cbo-leave-row">
      <span>Leave as they are</span>
      <span class="cbo-toggle">
        <button class="switch ${leave ? 'on' : 'off'}" type="button" role="switch" aria-checked="${leave ? 'true' : 'false'}"
          aria-label="Leave drones as they are" data-act="leave-drones" data-row="${esc(rowId)}" data-step="${esc(stepKey)}"
          data-focus="${esc(focusKey + '-leave')}"${dis}></button>
        <span class="cbo-state" aria-hidden="true">${leave ? 'On' : 'Off'}</span>
      </span>
    </div>`;
  if (!leave){
    html += '<div class="cbo-slots">';
    for (let i = 0; i < limit; i++){
      const selected = list[i] || '';
      const ord = i === 0 ? '1st' : i === 1 ? '2nd' : i === 2 ? '3rd' : `${i + 1}th`;
      const options = (i === 0 ? '' : '<option value="">None</option>') + comboSuits().map(suit =>
        `<option value="${esc(suit.id)}"${suit.id === selected ? ' selected' : ''}>${esc(suit.label || comboSuitName(suit.id))}</option>`).join('');
      html += `<label class="cbo-slot"><span>${ord} drone</span>
        <select data-act="drone-slot" data-row="${esc(rowId)}" data-step="${esc(stepKey)}" data-index="${i}"
          data-focus="${esc(focusKey + '-slot-' + i)}"${dis}>${options}</select></label>`;
    }
    html += '</div>';
  }
  return html + '</div>';
}
function cboStepHtml(row, draft, step, readonly){
  const rowId = row.id, stepKey = String(step._id);
  const inherited = comboInherited(draft, {id: step._id});
  const floor = Number.isInteger(step.from) ? step.from : '';
  const dis = readonly ? ' disabled' : '';
  const parts = COMBO_PART_LIST.map(part => {
    const changed = comboHas(step, part);
    const label = COMBO_PART_LABELS[part];
    const same = changed ? '' : ` <span class="cbo-step-same">- same: ${esc(comboPartValueText(part, inherited[part]))}</span>`;
    const pick = `<label class="cbo-step-pick"><input type="checkbox" data-act="step-part" data-row="${esc(rowId)}"
      data-step="${esc(stepKey)}" data-part="${part}" data-focus="${esc('step-part-' + rowId + '-' + stepKey + '-' + part)}"
      ${changed ? 'checked' : ''}${dis}><span class="cbo-step-pick-text">${esc(label)}${same}</span></label>`;
    let control = '';
    if (changed){
      if (part === 'auto'){
        control = cboBombControl(rowId, stepKey, step.auto, readonly, 'step-auto-' + rowId + '-' + stepKey);
      } else if (part === 'pulse'){
        control = cboPulseControl(rowId, stepKey, step.pulse, readonly, 'step-pulse-' + rowId + '-' + stepKey);
      } else if (part === 'extra'){
        const pulse = comboHas(step, 'pulse') ? step.pulse : inherited.pulse;
        const enabled = pulse === 'transmuter';
        const clicks = step.extra && Number.isInteger(step.extra.clicks) ? step.extra.clicks : 0;
        control = cboClicksControl(rowId, stepKey, clicks, enabled, readonly, 'step-clicks-' + rowId + '-' + stepKey)
          + (enabled ? '' : '<span class="cbo-reason">Turn the Transmuter pulse on to set clicks.</span>');
      } else if (part === 'drones'){
        control = cboDronesControl(rowId, stepKey, step.drones, readonly, 'step-drones-' + rowId + '-' + stepKey);
      }
    }
    return `<div class="cbo-step-part">${pick}${changed ? `<div class="cbo-step-ctl">${control}</div>` : ''}</div>`;
  }).join('');
  return `<div class="cbo-step" data-step="${esc(stepKey)}">
    <div class="cbo-step-head">
      <label class="cbo-floor"><span>From floor</span>
        <input type="number" inputmode="numeric" min="1" max="999" step="1" value="${esc(floor)}"
          data-act="floor" data-row="${esc(rowId)}" data-step="${esc(stepKey)}" data-focus="${esc('floor-' + rowId + '-' + stepKey)}"
          aria-label="Floor for this change"${dis}></label>
      <button class="btn danger cbo-mini" type="button" data-act="remove-step" data-row="${esc(rowId)}" data-step="${esc(stepKey)}"
        data-focus="${esc('remove-step-' + rowId + '-' + stepKey)}"${dis}>Remove step</button>
    </div>
    ${parts}
  </div>`;
}
function cboStepsHtml(row, draft, readonly){
  const steps = comboStepsSorted(draft);
  const dis = readonly || steps.length >= cboMaxSteps() ? ' disabled' : '';
  return `<div class="cbo-steps">
    <div class="cbo-steps-head"><span>Floor changes</span>
      <button class="btn" type="button" data-act="add-step" data-row="${esc(row.id)}" data-focus="${esc('add-step-' + row.id)}"${dis}>Change at a floor</button>
    </div>
    ${steps.length ? steps.map(step => cboStepHtml(row, draft, step, readonly)).join('')
      : '<p class="cbo-hint">The combo above applies on every floor.</p>'}
  </div>`;
}
function cboBodyHtml(row, draft, readonly){
  const rowId = row.id;
  const dirty = comboDirty(rowId);
  const dis = readonly ? ' disabled' : '';
  const warnings = comboWarnings(draft, {
    rowId, vein_last_floor: comboData.vein_last_floor, drone_pause_below: comboData.drone_pause_below,
  });
  const pulseOn = draft.pulse === 'transmuter';
  const sources = comboCopySources(comboData, rowId);
  const copyOptions = sources.length
    ? `<select data-act="copy" data-row="${esc(rowId)}" data-focus="copy-${esc(rowId)}" aria-label="Copy from"${dis}>
        <option value="">Copy from&#x2026;</option>${sources.map(src => `<option value="${esc(src.key)}">${esc(src.label)}</option>`).join('')}
      </select>`
    : '<span class="cbo-hint">Nothing to copy from yet.</span>';
  return `<div class="cbo-body" id="cbo-body-${esc(rowId)}">
    <div class="cbo-copy-row"><label class="cbo-field"><span>Copy from</span>${copyOptions}</label></div>
    ${warnings.length ? `<ul class="cbo-warnings">${warnings.map(text => `<li>${esc(text)}</li>`).join('')}</ul>` : ''}
    <div class="cbo-part"><div class="cbo-part-label">Bomb</div>${cboBombControl(rowId, 'base', draft.auto, readonly, 'auto-' + rowId)}</div>
    <div class="cbo-part cbo-part-line"><div class="cbo-part-label">Transmuter pulse</div>
      <div class="cbo-part-ctl">${cboPulseControl(rowId, 'base', draft.pulse, readonly, 'pulse-' + rowId)}</div></div>
    <div class="cbo-part cbo-part-line"><div class="cbo-part-label">Clicks</div>
      <div class="cbo-part-ctl">${cboClicksControl(rowId, 'base', draft.extra.clicks, pulseOn, readonly, 'clicks-' + rowId)}</div>
      ${pulseOn ? '' : '<span class="cbo-reason cbo-part-note">Turn the Transmuter pulse on to set clicks.</span>'}</div>
    <div class="cbo-part"><div class="cbo-part-label">Drones</div>${cboDronesControl(rowId, 'base', draft.drones, readonly, 'drones-' + rowId)}</div>
    ${cboStepsHtml(row, draft, readonly)}
    <div class="cbo-actions${dirty ? ' cbo-actions-dirty' : ''}">
      <button class="btn primary" type="button" data-act="save" data-row="${esc(rowId)}" data-focus="save-${esc(rowId)}"${readonly || !dirty ? ' disabled' : ''}>Save</button>
      <button class="btn" type="button" data-act="cancel" data-row="${esc(rowId)}" data-focus="cancel-${esc(rowId)}"${readonly || !dirty ? ' disabled' : ''}>Cancel</button>
      <button class="btn danger" type="button" data-act="reset" data-row="${esc(rowId)}" data-focus="reset-${esc(rowId)}"${readonly || !row.changed ? ' disabled' : ''}>Reset</button>
    </div>
    <div class="cbo-save-combo">
      <label class="cbo-field"><span>Save as a combo</span>
        <input type="text" maxlength="40" value="${esc(cboSavedNames[rowId] || '')}" placeholder="Name" data-act="combo-name" data-row="${esc(rowId)}"
          data-focus="combo-name-${esc(rowId)}" aria-label="Name for the saved combo"${dis}>
      </label>
      <button class="btn" type="button" data-act="save-combo" data-row="${esc(rowId)}" data-focus="save-combo-${esc(rowId)}"${dis}>Save as a combo</button>
    </div>
  </div>`;
}
function cboRowHtml(row){
  const id = row.id, open = cboOpen.has(id), readonly = !comboData.actuate;
  const now = comboData.now && comboData.now.row === id;
  const icon = comboBombIcon(row.value.auto);
  const summary = comboSummary(row.value, comboData);
  const floor = now && Number.isInteger(comboData.now.floor) ? ` on floor ${comboData.now.floor}` : '';
  return `<div class="cbo-row${now ? ' cbo-now-row' : ''}" data-row="${esc(id)}" data-dirty="${open && comboDirty(id) ? '1' : '0'}">
    <button class="cbo-head" type="button" data-act="toggle" data-row="${esc(id)}" data-focus="head-${esc(id)}"
      aria-expanded="${open}" aria-controls="cbo-body-${esc(id)}">
      <img class="cbo-bomb-icon" src="/static/images/game/${encodeURIComponent(icon)}.png" alt="">
      <span class="cbo-headtext">
        <span class="cbo-name"><b>${esc(row.label)}</b>
          ${now ? `<span class="cbo-badge-now" title="In use now${esc(floor)}">NOW</span>` : ''}
          ${row.changed ? '<span class="cbo-changed">changed</span>' : ''}
        </span>
        <span class="cbo-summary">${esc(summary)}</span>
      </span>
      <span class="cbo-chev" aria-hidden="true">${open ? '\u2212' : '+'}</span>
    </button>
    ${cboErrors[id] ? `<div class="cbo-error" role="alert">${esc(cboErrors[id])}</div>` : ''}
    ${open ? cboBodyHtml(row, comboDraft(id), readonly) : ''}
  </div>`;
}
function cboTopHtml(){
  const data = comboData, readonly = !data.actuate;
  const changed = Array.isArray(data.rows) ? data.rows.filter(row => row.changed).length : 0;
  return (cboPresetNotice ? `<div class="cbo-preset-notice" role="status">${esc(cboPresetNotice)}</div>` : '')
    + (readonly ? '<div class="cbo-old" role="status">Old rules in use. The rows below are read-only until the new bomb and drone rules are switched on.</div>' : '')
    + `<div class="cbo-switch-row">
      <div class="cbo-switch-text"><b>Drone swapping</b><span>${data.switching
        ? 'On: the suits are swapped to match the row in use.' : 'Off: the suits are left as they are.'}</span></div>
      <button class="switch ${data.switching ? 'on' : 'off'}" type="button" role="switch" aria-checked="${data.switching ? 'true' : 'false'}"
        aria-label="Drone swapping" data-act="switching" data-focus="switching"${readonly || cboSwitchBusy ? ' disabled aria-disabled="true"' : ''}></button>
    </div>`
    + (Number.isInteger(data.drone_pause_below) && data.drone_pause_below > 1
      ? `<div class="cbo-pause-note">All drones are paused below floor ${data.drone_pause_below}.</div>` : '')
    + (changed ? `<div class="cbo-bar"><span>${changed} row${changed === 1 ? '' : 's'} changed from the preset</span>
      <button class="btn" type="button" data-act="reset-all" data-focus="reset-all"${readonly ? ' disabled' : ''}>Reset all</button></div>` : '');
}
function cboSavedHtml(){
  const saved = Array.isArray(comboData.saved) ? comboData.saved : [];
  if (!saved.length && !cboSavedError) return '';
  const readonly = !comboData.actuate;
  return `<div class="cbo-saved-block">
    <div class="cbo-saved-head">Saved combos (${saved.length} of 20)</div>
    ${cboSavedError ? `<div class="cbo-error" role="alert">${esc(cboSavedError)}</div>` : ''}
    <div class="cbo-saved-list">${saved.map(item => `<div class="cbo-saved-row">
      <span class="cbo-saved-name">${esc(item.name)}</span>
      <button class="btn danger cbo-mini" type="button" data-act="delete-saved" data-name="${esc(item.name)}"${readonly ? ' disabled' : ''}>Delete</button>
    </div>`).join('')}</div>
  </div>`;
}
function cboRender(focusKey){
  const top = document.getElementById('combo-top'), rows = document.getElementById('combo-rows'), saved = document.getElementById('combo-saved');
  if (!comboData){
    if (top) top.innerHTML = cboLoadError
      ? `<div class="cbo-error" role="alert">${esc(cboLoadError)}</div>`
      : '<div class="scr-placeholder">Loading\u2026</div>';
    return;
  }
  const active = typeof document !== 'undefined' ? document.activeElement : null;
  const key = focusKey || (active && active.dataset && active.dataset.focus);
  let selection = null;
  if (active && active.tagName === 'INPUT' && typeof active.selectionStart === 'number'){
    selection = [active.selectionStart, active.selectionEnd];
  }
  const banner = cboLoadError ? `<div class="cbo-error" role="alert">${esc(cboLoadError)}</div>` : '';
  if (top) top.innerHTML = banner + cboTopHtml();
  if (rows) rows.innerHTML = (comboData.rows || []).map(cboRowHtml).join('');
  if (saved) saved.innerHTML = cboSavedHtml();
  cboUpdateSticky();
  if (!key || typeof document === 'undefined' || !document.querySelectorAll) return;
  const nodes = [...document.querySelectorAll('#card-combos [data-focus]')];
  const next = nodes.find(el => el.dataset && el.dataset.focus === key);
  if (!next || typeof next.focus !== 'function') return;
  try {
    next.focus({preventScroll: true});   /* a refresh must not pull the page back here */
    if (selection && typeof next.setSelectionRange === 'function' && next.type === 'text'){
      next.setSelectionRange(selection[0], selection[1]);
    }
  } catch (error) { /* focus can be refused while the page is hidden */ }
}
/* Save and Cancel are sticky above the Pause bar only when that band covers no control. */
function comboStickyFree(barRect, fieldRects, stickyBottom){
  if (!barRect || !Array.isArray(fieldRects) || !barRect.height) return false;
  if (barRect.bottom <= stickyBottom + 0.5) return false;
  const pad = 4;
  const band = {left: barRect.left, right: barRect.right, top: stickyBottom - barRect.height - pad, bottom: stickyBottom + pad};
  return !fieldRects.some(rect => rect && rect.height > 0 && rect.right > band.left && rect.left < band.right
    && rect.bottom > band.top && rect.top < band.bottom);
}
function cboStickyBottom(bar){
  let inset = 0;
  if (typeof getComputedStyle === 'function'){
    const value = parseFloat(getComputedStyle(bar).bottom);
    if (Number.isFinite(value)) inset = value;
  }
  const height = typeof window !== 'undefined' && window.innerHeight ? window.innerHeight : 0;
  return height - inset;
}
function cboUpdateSticky(){
  if (typeof document === 'undefined' || !document.querySelectorAll) return;
  const bars = [...document.querySelectorAll('#combo-rows .cbo-actions-dirty')];
  for (const bar of bars){
    const body = bar.closest && bar.closest('.cbo-body');
    if (!body || typeof bar.getBoundingClientRect !== 'function') continue;
    const fields = [...body.querySelectorAll('label, input, select, button')]
      .filter(el => !(el.closest && el.closest('.cbo-actions')))
      .map(el => el.getBoundingClientRect());
    const stickyBottom = cboStickyBottom(bar);
    const wasStuck = bar.classList.contains('cbo-actions-stuck');
    if (wasStuck) bar.classList.remove('cbo-actions-stuck');
    const free = comboStickyFree(bar.getBoundingClientRect(), fields, stickyBottom);
    if (free) bar.classList.add('cbo-actions-stuck');
  }
}
let cboStickyFrame = 0;
function cboQueueSticky(){
  if (typeof requestAnimationFrame !== 'function'){ cboUpdateSticky(); return; }
  if (cboStickyFrame) return;
  cboStickyFrame = requestAnimationFrame(() => {
    cboStickyFrame = 0;
    cboUpdateSticky();
  });
}
function cboRedraw(focusKey){ cboRender(focusKey); }

/* ---------- data updates and refresh ---------- */
function cboUnsaved(){
  return Object.keys(cboDrafts).some(id => comboDirty(id))
    || Object.values(cboSavedNames).some(name => String(name || '').trim());
}
function cboSetData(data, clear){
  const oldPreset = comboData && comboData.preset;
  const newPreset = data && data.preset;
  const presetChanged = !!oldPreset && !!newPreset && oldPreset !== newPreset;
  if (presetChanged){
    const dropped = cboDropping || cboUnsaved();
    cboCloseListbox(false);
    for (const id of Object.keys(cboDrafts)) delete cboDrafts[id];
    for (const id of Object.keys(cboDraftPresets)) delete cboDraftPresets[id];
    for (const id of Object.keys(cboErrors)) delete cboErrors[id];
    for (const id of Object.keys(cboSavedNames)) delete cboSavedNames[id];
    cboSavedError = '';
    cboPresetNotice = dropped
      ? `The strategy preset changed to ${newPreset}; unsaved edits were dropped.` : '';
    comboData = data;
    return;
  }
  const wasDirty = {};
  if (comboData){
    for (const id of Object.keys(cboDrafts)) if (comboDirty(id)) wasDirty[id] = true;
  }
  comboData = data;
  for (const id of Object.keys(cboDrafts)){
    const clearIt = clear === 'all' || (Array.isArray(clear) && clear.includes(id));
    if (clearIt || !wasDirty[id]){
      const row = cboRow(id);
      if (row && !clearIt){
        cboDrafts[id] = comboDraftFrom(row.value);
        cboDraftPresets[id] = newPreset;
      } else {
        delete cboDrafts[id];
        delete cboDraftPresets[id];
      }
    } else if (!cboDraftPresets[id]){
      cboDraftPresets[id] = newPreset;
    }
  }
  if (clear === 'all'){
    for (const id of Object.keys(cboErrors)) delete cboErrors[id];
    cboSavedError = '';
  } else if (Array.isArray(clear)){
    for (const id of clear) delete cboErrors[id];
  }
}
function comboFieldOpen(){
  const active = typeof document !== 'undefined' ? document.activeElement : null;
  if (!active || !active.tagName || !['INPUT', 'SELECT', 'TEXTAREA'].includes(active.tagName)) return false;
  if (active.tagName === 'INPUT' && ['checkbox', 'radio', 'button', 'submit'].includes(active.type)) return false;
  try { return !!(active.closest && active.closest('#card-combos')); } catch (error) { return false; }
}
function cboBusy(){
  if (cboPointerDown || cboSaving > 0 || cboSwitchBusy || cboListbox) return true;
  if (comboFieldOpen()) return true;
  if (comboData && Object.keys(cboDrafts).some(id => comboDirty(id))) return true;
  return false;
}
function loadCombos(){
  if (cboBusy()) return Promise.resolve(false);
  return fetch('/api/combos', {cache: 'no-store'})
    .then(reply => Promise.resolve(reply.json()).catch(() => null)
      .then(data => ({status: reply.status || 0, data})))
    .then(reply => {
      if (cboBusy()) return false;
      const data = reply.data;
      if (!data || data.ok === false || !Array.isArray(data.rows)){
        const message = data && typeof data.error === 'string' ? data.error.trim() : '';
        cboLoadError = message || 'Could not load the Bombs & drones card. Retrying.';
        cboRender();
        return false;
      }
      const hadError = !!cboLoadError;
      const same = !!comboData && JSON.stringify(data) === JSON.stringify(comboData);
      cboLoadError = '';
      if (!same || hadError){
        if (!same) cboSetData(data);
        cboRender();
      }
      return true;
    })
    .catch(() => {
      cboLoadError = 'Could not load the Bombs & drones card. Retrying.';
      if (!cboBusy()) cboRender();
      return false;
    });
}
function cboReloadFresh(){
  cboDropping = cboUnsaved();           /* the drafts are gone before the answer comes */
  cboCloseListbox(false);
  for (const id of Object.keys(cboDrafts)) delete cboDrafts[id];
  for (const id of Object.keys(cboDraftPresets)) delete cboDraftPresets[id];
  for (const id of Object.keys(cboErrors)) delete cboErrors[id];
  for (const id of Object.keys(cboSavedNames)) delete cboSavedNames[id];
  cboSavedError = '';
  cboLoadError = '';
  cboPresetNotice = '';
  return fetch('/api/combos', {cache: 'no-store'})
    .then(reply => Promise.resolve(reply.json()).catch(() => null)
      .then(data => ({data})))
    .then(reply => {
      const data = reply.data;
      if (data && data.ok !== false && Array.isArray(data.rows)){
        cboLoadError = '';
        cboSetData(data, 'all');
        cboDropping = false;
      } else { cboLoadError = (data && typeof data.error === 'string' && data.error.trim())
        || 'Could not load the Bombs & drones card. Retrying.'; }
      cboRender();
    })
    .catch(() => {
      cboLoadError = 'Could not load the Bombs & drones card. Retrying.';
      cboRender();
    });
}

/* ---------- requests ---------- */
function cboRequest(method, url, body){
  cboSaving++;
  const config = {method};
  if (body !== undefined){
    config.headers = {'Content-Type': 'application/json'};
    config.body = JSON.stringify(body);
  }
  const run = cboLast.then(() => fetch(url, config));
  cboLast = run.catch(() => {});
  return run
    .then(reply => Promise.resolve(reply.json()).then(data => ({status: reply.status || 200, data})))
    .finally(() => { cboSaving--; });
}
function cboStale(reply){
  return reply && reply.status === 409 && reply.data && reply.data.stale;
}
function cboClearError(id){
  delete cboErrors[id];
  if (typeof document === 'undefined' || !document.querySelectorAll) return;
  const rows = [...document.querySelectorAll('#card-combos .cbo-row')];
  const rowEl = rows.find(el => el.dataset && el.dataset.row === id);
  if (!rowEl || !rowEl.querySelector) return;
  const error = rowEl.querySelector('.cbo-error');
  if (error) error.remove();
}
function cboRefreshActions(id){
  if (typeof document === 'undefined' || !document.querySelectorAll) return;
  const dirty = comboDirty(id), readonly = !comboData || !comboData.actuate;
  const rows = [...document.querySelectorAll('#card-combos .cbo-row')];
  const rowEl = rows.find(el => el.dataset && el.dataset.row === id);
  if (!rowEl) return;
  if (rowEl.dataset) rowEl.dataset.dirty = dirty ? '1' : '0';
  const buttons = rowEl.querySelectorAll ? [...rowEl.querySelectorAll('[data-act]')] : [];
  for (const button of buttons){
    if (button.dataset.act === 'save' || button.dataset.act === 'cancel'){
      button.disabled = dirty ? readonly : true;
    }
  }
  const actions = rowEl.querySelector ? rowEl.querySelector('.cbo-actions') : null;
  if (actions && actions.classList){
    actions.classList.toggle('cbo-actions-dirty', dirty);
    if (!dirty) actions.classList.remove('cbo-actions-stuck');
  }
  if (dirty) cboUpdateSticky();
}
function cboSaveRow(rowId){
  if (!comboData || !comboData.actuate) return Promise.resolve(false);
  const row = cboRow(rowId);
  if (!row) return Promise.resolve(false);
  const draft = cboDrafts[rowId] || comboDraftFrom(row.value);
  const sentPreset = cboDraftPresetFor(rowId);
  const built = comboBuildPayload(draft, comboLimits());
  if (!built.ok){
    cboErrors[rowId] = built.error;
    cboRedraw();
    return Promise.resolve(false);
  }
  delete cboErrors[rowId];
  return cboRequest('PUT', '/api/combos/' + encodeURIComponent(rowId), {preset: sentPreset, value: built.value})
    .then(reply => {
      if (cboStale(reply)){
        showToast('The strategy changed on the server; reloaded.', true);
        return cboReloadFresh().then(() => false);
      }
      const data = reply.data;
      if (reply.status === 400 || reply.status === 404 || reply.status === 409 || !data || data.ok === false || !Array.isArray(data.rows)){
        cboErrors[rowId] = (data && data.error) || 'Not saved';
        cboRedraw();
        return false;
      }
      const presetChanged = !!(comboData && data && comboData.preset != null &&
        data.preset != null && comboData.preset !== data.preset);
      const current = cboDrafts[rowId];
      const kept = !!current && !comboSame(comboComparable(current), comboComparable(built.value));
      if (presetChanged){
        cboSetData(data);
      } else if (kept){
        cboSetData(data);
        cboDrafts[rowId] = current;
        cboDraftPresets[rowId] = sentPreset;
      } else {
        delete cboDrafts[rowId];
        delete cboDraftPresets[rowId];
        delete cboErrors[rowId];
        cboSetData(data);
      }
      cboRedraw();
      showToast(`${row.label}: saved`);
      return true;
    })
    .catch(error => {
      showToast(`Not saved: ${error && error.message || error}`, true);
      return false;
    });
}
function cboDeleteRow(rowId){
  if (!comboData || !comboData.actuate) return Promise.resolve(false);
  const row = cboRow(rowId);
  if (!row) return Promise.resolve(false);
  const before = cboDrafts[rowId];
  const beforeComparable = before ? comboComparable(before) : null;
  return cboRequest('DELETE', '/api/combos/' + encodeURIComponent(rowId), {preset: comboData.preset})
    .then(reply => {
      if (cboStale(reply)){
        showToast('The strategy changed on the server; reloaded.', true);
        return cboReloadFresh().then(() => false);
      }
      const data = reply.data;
      if (reply.status === 400 || reply.status === 404 || reply.status === 409 || !data || data.ok === false || !Array.isArray(data.rows)){
        cboErrors[rowId] = (data && data.error) || 'Not reset';
        cboRedraw();
        return false;
      }
      const presetChanged = !!(comboData && data && comboData.preset != null &&
        data.preset != null && comboData.preset !== data.preset);
      const current = cboDrafts[rowId];
      const edited = !!current && (beforeComparable === null ||
        !comboSame(comboComparable(current), beforeComparable));
      if (presetChanged){
        cboSetData(data, [rowId]);
      } else if (edited){
        cboSetData(data);
        cboDrafts[rowId] = current;
        cboDraftPresets[rowId] = comboData.preset;
      } else {
        delete cboDrafts[rowId];
        delete cboDraftPresets[rowId];
        delete cboErrors[rowId];
        cboSetData(data, [rowId]);
      }
      cboRedraw();
      showToast(`${row.label}: back to the preset`);
      return true;
    })
    .catch(error => {
      showToast(`Not reset: ${error && error.message || error}`, true);
      return false;
    });
}
function cboDeleteAll(){
  if (!comboData || !comboData.actuate) return Promise.resolve(false);
  if (!confirm('Reset all four rows to the preset\'s values?')) return Promise.resolve(false);
  const beforeDrafts = {};
  for (const id of Object.keys(cboDrafts)){
    beforeDrafts[id] = comboComparable(cboDrafts[id]);
  }
  return cboRequest('DELETE', '/api/combos', {preset: comboData.preset})
    .then(reply => {
      if (cboStale(reply)){
        showToast('The strategy changed on the server; reloaded.', true);
        return cboReloadFresh().then(() => false);
      }
      const data = reply.data;
      if (reply.status === 400 || reply.status === 409 || !data || data.ok === false || !Array.isArray(data.rows)){
        showToast(`Not reset: ${(data && data.error) || 'not saved'}`, true);
        return false;
      }
      const presetChanged = !!(comboData && data && comboData.preset != null &&
        data.preset != null && comboData.preset !== data.preset);
      const edited = {};
      for (const id of Object.keys(cboDrafts)){
        const current = cboDrafts[id];
        if (presetChanged) continue;
        if (!comboHas(beforeDrafts, id) || !comboSame(comboComparable(current), beforeDrafts[id])){
          edited[id] = current;
        }
      }
      const oldPreset = comboData.preset;
      cboSetData(data, 'all');
      for (const id of Object.keys(edited)){
        cboDrafts[id] = edited[id];
        cboDraftPresets[id] = oldPreset;
      }
      cboRedraw();
      showToast('All rows reset to the preset');
      return true;
    })
    .catch(error => {
      showToast(`Not reset: ${error && error.message || error}`, true);
      return false;
    });
}
function cboFieldByAttr(attrs){
  if (typeof document === 'undefined' || !document.querySelectorAll) return null;
  const nodes = [...document.querySelectorAll('#card-combos [data-act]')];
  return nodes.find(el => {
    if (!el.dataset) return false;
    return Object.keys(attrs).every(key => el.dataset[key] === String(attrs[key]));
  }) || null;
}
function cboSaveCombo(rowId){
  if (!comboData || !comboData.actuate) return Promise.resolve(false);
  const row = cboRow(rowId);
  if (!row) return Promise.resolve(false);
  const input = cboFieldByAttr({act: 'combo-name', row: rowId});
  const typed = input && typeof input.value === 'string' ? input.value : (cboSavedNames[rowId] || '');
  cboSavedNames[rowId] = typed;
  const draft = cboDrafts[rowId] || comboDraftFrom(row.value);
  const built = comboBuildPayload(draft, comboLimits());
  if (!built.ok){
    cboErrors[rowId] = built.error;
    cboRedraw();
    return Promise.resolve(false);
  }
  const name = typed.trim();
  if (!name){
    cboErrors[rowId] = 'Enter a name for the saved combo.';
    cboRedraw();
    return Promise.resolve(false);
  }
  if (name.length > 40){
    cboErrors[rowId] = 'A combo name can have at most 40 characters.';
    cboRedraw();
    return Promise.resolve(false);
  }
  if (name.startsWith('/') || name.endsWith('/')){
    cboErrors[rowId] = "A combo name can't start or end with /.";
    cboRedraw();
    return Promise.resolve(false);
  }
  delete cboErrors[rowId];
  return cboRequest('PUT', '/api/combos/saved/' + encodeURIComponent(name), {value: built.value})
    .then(reply => {
      if (cboStale(reply)){
        showToast('The strategy changed on the server; reloaded.', true);
        return cboReloadFresh().then(() => false);
      }
      const data = reply.data;
      if (reply.status === 400 || reply.status === 404 || reply.status === 409 || !data || data.ok === false || !Array.isArray(data.rows)){
        cboErrors[rowId] = (data && data.error) || 'Not saved';
        cboRedraw();
        return false;
      }
      const presetChanged = !!(comboData && data && comboData.preset != null &&
        data.preset != null && comboData.preset !== data.preset);
      const freshBefore = cboFieldByAttr({act: 'combo-name', row: rowId});
      const typedNow = freshBefore && typeof freshBefore.value === 'string'
        ? freshBefore.value : (cboSavedNames[rowId] || '');
      const newerName = typedNow !== typed;
      if (presetChanged){
        cboSetData(data);
      } else {
        if (newerName) cboSavedNames[rowId] = typedNow;
        else delete cboSavedNames[rowId];
        cboSetData(data);
        cboSavedError = '';
      }
      cboRedraw();
      if (!presetChanged && !newerName){
        const freshInput = cboFieldByAttr({act: 'combo-name', row: rowId});
        if (freshInput) freshInput.value = '';
      }
      showToast(`Saved combo: ${name}`);
      return true;
    })
    .catch(error => {
      showToast(`Not saved: ${error && error.message || error}`, true);
      return false;
    });
}
function cboDeleteSaved(name){
  if (!comboData || !comboData.actuate || !name) return Promise.resolve(false);
  if (!confirm(`Delete the saved combo "${name}"?`)) return Promise.resolve(false);
  cboSavedError = '';
  return cboRequest('DELETE', '/api/combos/saved/' + encodeURIComponent(name))
    .then(reply => {
      if (cboStale(reply)){
        showToast('The strategy changed on the server; reloaded.', true);
        return cboReloadFresh().then(() => false);
      }
      const data = reply.data;
      if (reply.status === 400 || reply.status === 404 || reply.status === 409 || !data || data.ok === false || !Array.isArray(data.rows)){
        cboSavedError = (data && data.error) || 'Not deleted';
        cboRedraw();
        return false;
      }
      cboSetData(data);
      cboRedraw();
      showToast(`Saved combo deleted: ${name}`);
      return true;
    })
    .catch(error => {
      cboSavedError = `Not deleted: ${error && error.message || error}`;
      cboRedraw();
      return false;
    });
}
function cboToggleSwitching(){
  if (!comboData || !comboData.actuate || cboSwitchBusy) return Promise.resolve(false);
  const value = !comboData.switching;
  const preset = comboData.preset;
  cboSwitchBusy = true;
  cboRedraw();
  const send = extra => cboRequest('POST', '/api/strategy/field',
    Object.assign({preset, key: 'drones.switching', value}, extra));
  const finish = ok => {
    cboSwitchBusy = false;
    if (ok){
      comboData.switching = value;
      cboRedraw();
      if (typeof loadStrategy === 'function'){ try { loadStrategy(); } catch (error) {} }
      showToast(`Drone swapping: ${value ? 'On' : 'Off'}`);
    } else cboRedraw();
    return ok;
  };
  return send({})
    .then(reply => {
      const data = reply.data;
      if (reply.status === 409 && data && data.needs_confirm){
        if (!confirm(data.error || 'Continue?')) return finish(false);
        return send({confirm: true, expect: {preset: data.preset || preset, rule: data.rule, at_level: data.at_level}});
      }
      return reply;
    })
    .then(reply => {
      if (!reply) return false;
      const data = reply.data;
      if (reply.status === 409 && data && data.needs_confirm){
        showToast(data.error || 'the change would now arm something else; try again', true);
        return finish(false);
      }
      if (cboStale(reply)){
        cboSwitchBusy = false;
        showToast('The strategy changed on the server; reloaded.', true);
        return cboReloadFresh().then(() => {
          if (typeof loadStrategy === 'function'){ try { loadStrategy(); } catch (error) {} }
          return false;
        });
      }
      if (reply.status >= 400 || !data || data.ok === false){
        showToast(`Drone swapping not changed: ${(data && data.error) || 'not saved'}`, true);
        return finish(false);
      }
      return finish(true);
    })
    .catch(error => {
      cboSwitchBusy = false;
      cboRedraw();
      showToast(`Drone swapping not changed: ${error && error.message || error}`, true);
      return false;
    });
}

/* ---------- bomb listbox ---------- */
function cboOptionList(){
  return comboBombs().map(bomb => ({
    id: bomb.id,
    label: bomb.label || comboBombName(bomb.id),
    icon: bomb.icon || ('bomb_' + bomb.id),
  }));
}
function cboOpenListbox(button){
  if (!comboData || !comboData.actuate || cboListbox || typeof document === 'undefined') return;
  const rowId = button.dataset.row, stepKey = button.dataset.step || 'base';
  const draft = cboDrafts[rowId];
  if (!draft) return;
  let current;
  if (stepKey === 'base') current = draft.auto;
  else {
    const step = cboFindStep(draft, stepKey);
    if (!step) return;
    current = step.auto;
  }
  const list = cboOptionList();
  const menu = document.createElement('div');
  menu.className = 'cbo-lb-menu';
  menu.id = 'cbo-listbox';
  menu.setAttribute('role', 'listbox');
  menu.setAttribute('aria-label', 'Bomb');
  menu.innerHTML = list.map((bomb, index) => `<div class="cbo-lb-opt" role="option" tabindex="-1"
    id="cbo-opt-${index}" data-bomb="${esc(bomb.id)}" aria-selected="${bomb.id === current ? 'true' : 'false'}">
    <img class="cbo-bomb-icon" src="/static/images/game/${encodeURIComponent(bomb.icon)}.png" alt="">
    <span>${esc(bomb.label)}</span></div>`).join('');
  document.body.appendChild(menu);
  const rect = button.getBoundingClientRect();
  const vw = window.innerWidth || 390, vh = window.innerHeight || 844;
  const width = Math.min(Math.max(rect.width, 220), vw - 8);
  const left = Math.min(Math.max(4, rect.left), Math.max(4, vw - width - 4));
  const maxHeight = Math.min(320, vh - 16);
  menu.style.position = 'fixed';
  menu.style.zIndex = '200';
  menu.style.left = left + 'px';
  menu.style.width = width + 'px';
  menu.style.overflowY = 'auto';
  const below = vh - rect.bottom - 8, above = rect.top - 8;
  const want = Math.min(maxHeight, list.length * 48 + 4);
  let top, height;
  if (below >= want || below >= above){
    top = rect.bottom + 4;
    height = Math.min(maxHeight, Math.max(0, below));
    if (top + height > vh - 4) height = Math.max(0, vh - 4 - top);
    if (height < 44 && above > height){
      height = Math.min(maxHeight, Math.max(0, above));
      top = Math.max(4, rect.top - 4 - height);
    }
  } else {
    height = Math.min(maxHeight, Math.max(0, above));
    top = Math.max(4, rect.top - 4 - height);
    if (top === 4) height = Math.min(height, Math.max(0, rect.top - 8));
  }
  menu.style.top = Math.max(4, top) + 'px';
  menu.style.maxHeight = Math.max(0, height) + 'px';
  button.setAttribute('aria-expanded', 'true');
  const options = [...menu.querySelectorAll('[role="option"]')];
  const focusIndex = Math.max(0, list.findIndex(bomb => bomb.id === current));
  cboListbox = {button, rowId, stepKey, menu, options, index: focusIndex};
  menu.addEventListener('keydown', cboListboxKey);
  menu.addEventListener('click', event => {
    const option = event.target.closest && event.target.closest('[role="option"]');
    if (option) cboListboxChoose(option.dataset.bomb);
  });
  document.addEventListener('pointerdown', cboOutsideTap, true);
  window.addEventListener('resize', cboCloseOnViewport, true);
  window.addEventListener('scroll', cboCloseOnViewport, true);
  if (options[focusIndex]) options[focusIndex].focus();
}
function cboCloseListbox(refocus){
  if (!cboListbox) return;
  const {button, menu} = cboListbox;
  if (typeof document !== 'undefined' && document.removeEventListener){
    document.removeEventListener('pointerdown', cboOutsideTap, true);
  }
  if (typeof window !== 'undefined' && window.removeEventListener){
    window.removeEventListener('resize', cboCloseOnViewport, true);
    window.removeEventListener('scroll', cboCloseOnViewport, true);
  }
  if (menu && menu.parentNode) menu.parentNode.removeChild(menu);
  if (button && button.setAttribute) button.setAttribute('aria-expanded', 'false');
  cboListbox = null;
  if (refocus && button && typeof button.focus === 'function'){
    try { button.focus(); } catch (error) {}
  }
}
function cboListboxKey(event){
  if (!cboListbox) return;
  if (event.key === 'Tab'){ cboCloseListbox(false); return; }
  const action = comboListboxNext(cboListbox.index, event.key, cboListbox.options.length);
  if (action.close){ event.preventDefault(); cboCloseListbox(true); return; }
  if (action.select){
    event.preventDefault();
    const option = cboListbox.options[action.index];
    if (option) cboListboxChoose(option.dataset.bomb);
    return;
  }
  if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)){
    event.preventDefault();
    cboListbox.index = action.index;
    const option = cboListbox.options[action.index];
    if (option){
      cboListbox.options.forEach(item => item.setAttribute('aria-selected', item === option ? 'true' : 'false'));
      option.focus();
    }
  }
}
function cboListboxChoose(bombId){
  if (!cboListbox || !bombId) return;
  const {rowId, stepKey, button} = cboListbox;
  const focusKey = button && button.dataset ? button.dataset.focus : null;
  const draft = cboDrafts[rowId];
  if (draft){
    if (stepKey === 'base') draft.auto = bombId;
    else {
      const step = cboFindStep(draft, stepKey);
      if (step) step.auto = bombId;
    }
    cboClearError(rowId);
  }
  cboCloseListbox(false);
  cboRedraw(focusKey);
}
function cboOutsideTap(event){
  if (!cboListbox) return;
  const {menu, button} = cboListbox;
  const target = event.target;
  if (menu && menu.contains && menu.contains(target)) return;
  if (button && (target === button || (button.contains && button.contains(target)))) return;
  cboCloseListbox(false);
}
function cboCloseOnViewport(event){
  if (!cboListbox) return;
  if (event && event.type === 'scroll' && cboListbox.menu && cboListbox.menu.contains(event.target)) return;
  cboCloseListbox(false);
}

/* ---------- events ---------- */
function cboClick(event){
  if (!comboData) return;
  const button = event.target.closest && event.target.closest('[data-act]');
  if (!button) return;
  const act = button.dataset.act, rowId = button.dataset.row;
  if (act === 'toggle'){
    if (cboOpen.has(rowId)){
      cboOpen.delete(rowId);
      delete cboDrafts[rowId];
      delete cboDraftPresets[rowId];
      delete cboErrors[rowId];
      delete cboSavedNames[rowId];
    } else {
      cboOpen.add(rowId);
      cboPresetNotice = '';               /* read by now: the next edit starts */
      comboDraft(rowId);
    }
    cboRedraw();
    return;
  }
  if (act === 'open-lb'){
    if (cboListbox){
      if (cboListbox.button === button){ cboCloseListbox(true); return; }
      cboCloseListbox(false);
    }
    cboOpenListbox(button);
    return;
  }
  if (act === 'switching'){ cboToggleSwitching(); return; }
  if (!comboData.actuate) return;
  const draft = cboDrafts[rowId];
  if (act === 'pulse' && draft){
    const stepKey = button.dataset.step || 'base';
    if (stepKey === 'base') draft.pulse = draft.pulse === 'transmuter' ? 'off' : 'transmuter';
    else {
      const step = cboFindStep(draft, stepKey);
      if (step) step.pulse = step.pulse === 'transmuter' ? 'off' : 'transmuter';
    }
    cboClearError(rowId);
    cboRedraw(button.dataset.focus);
    return;
  }
  if ((act === 'clicks-minus' || act === 'clicks-plus') && draft){
    const stepKey = button.dataset.step || 'base';
    let extra = draft.extra, step = null;
    if (stepKey === 'base'){
      if (draft.pulse !== 'transmuter') return;
    } else {
      step = cboFindStep(draft, stepKey);
      if (!step || !comboHas(step, 'extra')) return;
      const inherited = comboInherited(draft, {id: step._id});
      const pulse = comboHas(step, 'pulse') ? step.pulse : inherited.pulse;
      if (pulse !== 'transmuter') return;
      extra = step.extra;
    }
    const current = extra && Number.isInteger(extra.clicks) ? extra.clicks : 0;
    const next = Math.max(0, Math.min(cboClicksMax(), current + (act === 'clicks-plus' ? 1 : -1)));
    if (stepKey === 'base') draft.extra = {clicks: next};
    else step.extra = {clicks: next};
    cboClearError(rowId);
    cboRedraw(button.dataset.focus);
    return;
  }
  if (act === 'leave-drones' && draft){
    const stepKey = button.dataset.step || 'base';
    const current = stepKey === 'base' ? draft.drones : (cboFindStep(draft, stepKey) || {}).drones;
    const leave = !Array.isArray(current) || !current.length;
    const first = comboSuits()[0] ? comboSuits()[0].id : null;
    const next = leave ? (first ? [first] : 'leave') : 'leave';
    if (stepKey === 'base') draft.drones = next;
    else {
      const step = cboFindStep(draft, stepKey);
      if (step) step.drones = next;
    }
    cboClearError(rowId);
    cboRedraw(button.dataset.focus);
    return;
  }
  if (act === 'add-step' && draft){
    if (draft.steps.length >= cboMaxSteps()) return;
    const step = {from: comboNewStepFloor(draft.steps, comboData.now && comboData.now.floor), _id: ++cboIdSeq};
    draft.steps.push(step);
    comboSortDraft(draft);
    cboClearError(rowId);
    cboRedraw('floor-' + rowId + '-' + step._id);
    return;
  }
  if (act === 'remove-step' && draft){
    draft.steps = draft.steps.filter(step => String(step._id) !== String(button.dataset.step));
    cboClearError(rowId);
    cboRedraw('add-step-' + rowId);
    return;
  }
  if (act === 'save'){ cboSaveRow(rowId); return; }
  if (act === 'cancel'){
    const row = cboRow(rowId);
    if (row){
      cboDrafts[rowId] = comboDraftFrom(row.value);
      cboDraftPresets[rowId] = comboData.preset;
      cboClearError(rowId);
      cboRedraw('head-' + rowId);
    }
    return;
  }
  if (act === 'reset'){ cboDeleteRow(rowId); return; }
  if (act === 'reset-all'){ cboDeleteAll(); return; }
  if (act === 'save-combo'){ cboSaveCombo(rowId); return; }
  if (act === 'delete-saved'){ cboDeleteSaved(button.dataset.name); return; }
}
function cboChange(event){
  if (!comboData) return;
  const field = event.target.closest && event.target.closest('[data-act]');
  if (!field) return;
  const act = field.dataset.act, rowId = field.dataset.row;
  if (!comboData.actuate) return;
  const draft = cboDrafts[rowId];
  if (act === 'drone-slot' && draft){
    const stepKey = field.dataset.step || 'base';
    const index = Number(field.dataset.index);
    const suit = field.value;
    if (stepKey === 'base') draft.drones = comboSetDrone(draft.drones, index, suit, cboMaxSuits());
    else {
      const step = cboFindStep(draft, stepKey);
      if (step) step.drones = comboSetDrone(step.drones, index, suit, cboMaxSuits());
    }
    cboClearError(rowId);
    cboRedraw(field.dataset.focus);
    return;
  }
  if (act === 'copy' && draft){
    const key = field.value;
    if (!key) return;
    const source = comboCopySources(comboData, rowId).find(item => item.key === key);
    if (source){
      const fresh = comboDraftFrom(source.value);
      for (const prop of Object.keys(draft)) delete draft[prop];
      Object.assign(draft, fresh);
      cboDraftPresets[rowId] = comboData.preset;
      cboClearError(rowId);
    }
    cboRedraw('copy-' + rowId);
    return;
  }
  if (act === 'step-part' && draft){
    const step = cboFindStep(draft, field.dataset.step);
    if (!step) return;
    const part = field.dataset.part, on = !!field.checked;
    const inherited = comboInherited(draft, {id: step._id});
    if (on){
      if (part === 'extra') step.extra = {clicks: inherited.extra.clicks};
      else if (part === 'drones') step.drones = Array.isArray(inherited.drones) ? inherited.drones.slice() : inherited.drones;
      else step[part] = inherited[part];
    } else delete step[part];
    cboClearError(rowId);
    cboRedraw(field.dataset.focus);
    return;
  }
  if (act === 'floor' && draft){
    const step = cboFindStep(draft, field.dataset.step);
    if (!step) return;
    const raw = field.value.trim(), n = Number(raw);
    if (raw === '' || !Number.isInteger(n) || n < 1 || n > 999){
      step.from = null;
      cboErrors[rowId] = 'Every floor step needs a whole floor from 1 to 999.';
    } else {
      step.from = n;
      cboClearError(rowId);
    }
    comboSortDraft(draft);
    cboRedraw(field.dataset.focus);
    return;
  }
  if (act === 'clicks-input' && draft){
    const stepKey = field.dataset.step || 'base';
    const max = cboClicksMax();
    let n = Number(field.value.trim());
    if (field.value.trim() === '' || !Number.isFinite(n)) n = 0;
    n = Math.max(0, Math.min(max, Math.round(n)));
    if (stepKey === 'base') draft.extra = {clicks: n};
    else {
      const step = cboFindStep(draft, stepKey);
      if (step && comboHas(step, 'extra')) step.extra = {clicks: n};
    }
    cboClearError(rowId);
    cboRedraw(field.dataset.focus);
  }
}
function cboInput(event){
  if (!comboData || !comboData.actuate) return;
  const field = event.target.closest && event.target.closest('[data-act]');
  if (!field) return;
  const act = field.dataset.act, rowId = field.dataset.row;
  if (act === 'combo-name'){
    cboSavedNames[rowId] = field.value || '';
    return;
  }
  const draft = cboDrafts[rowId];
  if (!draft) return;
  if (act === 'floor'){
    const step = cboFindStep(draft, field.dataset.step);
    if (!step) return;
    const raw = field.value.trim();
    step.from = raw === '' ? null : Number(raw);
    cboClearError(rowId);
    cboRefreshActions(rowId);
    return;
  }
  if (act === 'clicks-input'){
    const stepKey = field.dataset.step || 'base';
    const raw = field.value.trim();
    if (raw === '') return;
    const n = Number(raw);
    if (!Number.isInteger(n) || n < 0 || n > cboClicksMax()) return;
    if (stepKey === 'base') draft.extra = {clicks: n};
    else {
      const step = cboFindStep(draft, stepKey);
      if (step && comboHas(step, 'extra')) step.extra = {clicks: n};
    }
    cboClearError(rowId);
    cboRefreshActions(rowId);
  }
}
function cboKeydown(event){
  const button = event.target.closest && event.target.closest('[data-act="open-lb"]');
  if (!button) return;
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp'){
    event.preventDefault();
    if (cboListbox) cboCloseListbox(false);
    cboOpenListbox(button);
  }
}

if (typeof document !== 'undefined' && document.addEventListener){
  document.addEventListener('DOMContentLoaded', () => {
    const card = document.getElementById('card-combos');
    if (card){
      card.addEventListener('click', cboClick);
      card.addEventListener('change', cboChange);
      card.addEventListener('input', cboInput);
      card.addEventListener('keydown', cboKeydown);
      card.addEventListener('pointerdown', () => { cboPointerDown = true; });
      card.addEventListener('focusout', () => setTimeout(() => {
        if (!document.hidden) loadCombos();
      }, 0));
    }
    if (typeof window !== 'undefined' && window.addEventListener){
      for (const type of ['pointerup', 'pointercancel']){
        window.addEventListener(type, () => setTimeout(() => { cboPointerDown = false; }, 300));
      }
      window.addEventListener('scroll', cboQueueSticky, {passive: true});
      window.addEventListener('resize', cboQueueSticky);
    }
    if (typeof onViewChange === 'function') onViewChange(view => { if (view === 'home') loadCombos(); });
    loadCombos();
    setInterval(() => {
      if (document.hidden) return;
      if (typeof currentView === 'function' && currentView() !== 'home') return;
      loadCombos();
    }, COMBO_REFRESH_MS);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden && cboListbox) cboCloseListbox(false);
    });
  });
}
