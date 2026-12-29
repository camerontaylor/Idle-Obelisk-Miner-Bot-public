/* ============================================================
   dashboard-combos.js - Home card "Bombs & drones"
   One combo per situation (star floor, target ore, target veins, everything
   else): the auto-fire bomb, the Transmuter pulse, clicks and the drone suits
   (docs/COMBO_ROWS_PLAN.md, GET /api/combos). A closed row shows the drones,
   the rest in one line and, on the row in use, what is in force on this floor.
   The clicks and the bomb that replaces the Veinmorpher past the last vein
   floor belong to the whole card, not to a row (owner 2026-12-28): they sit
   at the top, and a row shows the clicks default until it overrides it.
   An open row is edited as a draft: bombs and drones are tapped on and off,
   and every part lists its own floor changes. The API keeps floor steps with
   several parts; a draft holds one part per step (comboDraftFrom splits them,
   comboMergeSteps joins them again).
   Save sends only that row with PUT; Undo puts the row back. Closing a row
   keeps an unsaved draft. Rows are not drawn again while a finger is down, a
   field is focused or a change is on its way, and leaving a number field never
   redraws: the tap that leaves it is often the one on Save, and a redraw would
   take that button away under the finger. Pure helpers are small functions so
   tests/test_dashboard_combos.cjs can call them.
   ============================================================ */
const COMBO_REFRESH_MS = 5000;
const COMBO_PART_LIST = ['auto', 'pulse', 'extra', 'drones'];
const COMBO_PART_LABELS = {auto: 'Bomb', pulse: 'Transmuter pulse', extra: 'Clicks', drones: 'Drones'};
const COMBO_FLOOR_ERROR = 'Every floor change needs a whole floor from 1 to 999.';

let comboData = null;
const cboOpen = new Set();          /* rows whose details are shown */
const cboMore = new Set();          /* open "more" folds: a row id, or 'card' */
const cboDrafts = {};               /* row id -> draft value (steps carry an internal _id) */
const cboDraftPresets = {};         /* row id -> the preset the draft was made on */
const cboErrors = {};               /* row id -> error text shown beside the row */
const cboSavedNames = {};           /* row id -> typed saved-combo name */
let cboUndo = null;                 /* {at, text, preset, items: [{id, before, after}]} */
let cboSavedError = '';
let cboLoadError = '';
let cboPresetNotice = '', cboDropping = false;
let cboSaving = 0, cboSwitchBusy = false, cboPointerDown = false;
let cboIdSeq = 0, cboUndoBusy = false;
let cboDefDraft = null;             /* the card's clicks default being edited */
let cboDefError = '', cboDefBusy = false;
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
/* The suit's icon as an <img>, or '' for a suit without one (the API names an
   icon only when the file exists). The name is always written beside it. */
function comboSuitIconHtml(id, data){
  const suit = comboSuits(data).find(item => item.id === id);
  return suit && suit.icon
    ? `<img class="cbo-suit-icon" src="/static/images/game/${encodeURIComponent(suit.icon)}.png" alt="">` : '';
}
function comboBombIcon(id, data){
  const bomb = comboBombById(id, data);
  return bomb && bomb.icon ? bomb.icon : '';
}

/* ---------- the card's own settings (not a row's) ---------- */
function comboDefaults(data){
  const d = (data || comboData || {}).defaults || {};
  return {
    clicks: Number.isInteger(d.clicks) ? d.clicks : 0,
    clicks_from: Number.isInteger(d.clicks_from) ? d.clicks_from : 1,
    vein_swap: typeof d.vein_swap === 'string' && d.vein_swap ? d.vein_swap : 'plenty',
  };
}
/* True when the row decides its own clicks, in the base or at a floor. */
function comboNamesExtra(row){
  if (!row) return false;
  if (comboHas(row, 'extra')) return true;
  return (Array.isArray(row.steps) ? row.steps : []).some(step => comboHas(step, 'extra'));
}
/* The row as the bot sees it: the card's clicks default written in where the
   row names none (the same rule as combos.with_defaults). */
function comboWithDefaults(row, defaults){
  const out = comboClone(row || {});
  out.steps = Array.isArray(out.steps) ? out.steps : [];
  if (comboNamesExtra(row)) return out;
  const d = defaults || comboDefaults();
  if (d.clicks_from <= 1 || !d.clicks){
    out.extra = {clicks: d.clicks};
    return out;
  }
  out.extra = {clicks: 0};
  let step = out.steps.find(item => item && item.from === d.clicks_from);
  if (!step){
    step = {from: d.clicks_from};
    out.steps.push(step);
    out.steps.sort((a, b) => (a && a.from || 0) - (b && b.from || 0));
  }
  step.extra = {clicks: d.clicks};
  return out;
}
function comboDefaultsText(defaults){
  const d = defaults || comboDefaults();
  const clicks = `${d.clicks || 'no'} click${d.clicks === 1 ? '' : 's'}`;
  return d.clicks && d.clicks_from > 1 ? `${clicks} from floor ${d.clicks_from}` : clicks;
}

/* ---------- plain-English text ---------- */
function comboDronesText(drones, data){
  if (!Array.isArray(drones) || !drones.length) return 'drones left as they are';
  return drones.map(id => comboSuitName(id, data)).join(', ');
}
function comboPartText(part, value, data){
  if (part === 'auto') return comboBombName(value, data);
  if (part === 'pulse') return value === 'transmuter' ? 'pulse' : 'no pulse';
  if (part === 'extra'){
    const n = value && Number.isInteger(value.clicks) ? value.clicks : 0;
    return `${n || 'no'} click${n === 1 ? '' : 's'}`;
  }
  return comboDronesText(value, data);
}
/* The line under a row's name: "Plenty \u00b7 pulse \u00b7 4 clicks from floor 43".
   The drones of the base have their own line; no clicks and clicks that never
   go out (no pulse on any floor) are left out. */
function comboSummary(value, data){
  const row = value || {}, steps = comboStepsSorted(row), bits = [];
  const pulses = row.pulse === 'transmuter' || steps.some(step => step && step.pulse === 'transmuter');
  const fromCard = !comboNamesExtra(row);
  for (const part of COMBO_PART_LIST){
    if (part === 'extra' && !pulses) continue;
    if (part === 'extra' && fromCard){
      /* The clicks come from the card, where they are shown in full. */
      bits.push(`${comboDefaultsText(comboDefaults(data))} (card)`);
      continue;
    }
    const none = part === 'extra' && !(row.extra && row.extra.clicks > 0);
    if (part !== 'drones' && !none) bits.push(comboPartText(part, row[part], data));
    for (const step of steps){
      if (step && Number.isInteger(step.from) && comboHas(step, part)){
        bits.push(`${comboPartText(part, step[part], data)} from floor ${step.from}`);
      }
    }
  }
  return bits.join(' \u00b7 ');
}
/* What the last decision put in force on the row in use, or null. */
function comboNowText(data){
  const now = data && data.now;
  if (!now) return null;
  const where = Number.isInteger(now.floor) ? `Floor ${now.floor}${now.exact ? '' : ' (not sure)'}` : 'Now';
  if (!now.auto) return {text: now.why || '', backup: false};
  const bits = [comboBombName(now.auto, data), now.pulse ? 'pulse' : 'no pulse'];
  if (now.pulse && now.clicks > 0) bits.push(comboPartText('extra', {clicks: now.clicks}, data));
  /* The row's own drones are already on the pills: name them only when others are wanted. */
  const row = (Array.isArray(data.rows) ? data.rows : []).find(item => item.id === now.row);
  const worn = Array.isArray(now.drones) ? now.drones : [];
  if (data.switching && worn.length && !(row && comboSame(row.value.drones, worn))) bits.push(comboDronesText(worn, data));
  return {text: `${where}: ${bits.join(' \u00b7 ')}`, backup: now.backup ? (now.why || 'the bomb of this row is not usable') : false};
}

/* ---------- floor steps ---------- */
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
/* One step per floor again, in floor order, as the API keeps them. A step
   without a valid floor stays on its own. Internal ids are dropped. */
function comboMergeSteps(steps){
  const out = [], byFloor = new Map();
  for (const step of comboStepsSorted({steps})){
    if (!step) continue;
    let target = Number.isInteger(step.from) ? byFloor.get(step.from) : null;
    if (!target){
      target = {from: Number.isInteger(step.from) ? step.from : null};
      out.push(target);
      if (target.from !== null) byFloor.set(target.from, target);
    }
    for (const part of COMBO_PART_LIST){
      if (comboHas(step, part) && !comboHas(target, part)) target[part] = comboClone(step[part]);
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
    if (autoAt != null){
      const swap = options.vein_swap;
      out.push(swap
        ? `Veinmorpher only works up to floor ${last}: from floor ${autoAt} this row fires ${swap} instead.`
        : `Veinmorpher only works up to floor ${last}: this row uses it from floor ${autoAt}.`);
    }
    if (droneAt != null) out.push(`Veinseeker only works up to floor ${last}: this row wears it from floor ${droneAt}.`);
  }
  /* Settings that do nothing on some floor: the bot's fixed rules 5 and 6. */
  const floors = [1, ...steps.map(step => step && step.from).filter(from => Number.isInteger(from))];
  const at = test => floors.find(floor => test(comboResolve(value, floor)));
  const since = floor => floor > 1 ? ` from floor ${floor}` : '';
  const idle = at(parts => parts.auto === 'transmuter' && parts.pulse === 'transmuter');
  if (idle) out.push(`No pulse${since(idle)}: it stops while the Transmuter is the auto-fire bomb.`);
  const unsent = at(parts => parts.pulse !== 'transmuter' && parts.extra.clicks > 0);
  if (unsent) out.push(`No clicks${since(unsent)}: they only go out while the pulse is on.`);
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
    if (part === 'extra' && !comboHas(source, part)) continue;   /* card default */
    const error = check(source[part], COMBO_PART_LABELS[part]);
    if (error) return {ok: false, error};
  }
  const base = {
    auto: source.auto,
    pulse: source.pulse,
    drones: Array.isArray(source.drones) ? source.drones.slice() : source.drones,
  };
  if (comboHas(source, 'extra')) base.extra = {clicks: source.extra.clicks};
  const rawSteps = Array.isArray(source.steps) ? source.steps : [];
  const seen = new Set();
  for (const step of rawSteps){
    if (!step || typeof step !== 'object' || Array.isArray(step)) return {ok: false, error: 'A floor step is not valid.'};
    if (!Number.isInteger(step.from) || step.from < 1 || step.from > 999){
      return {ok: false, error: COMBO_FLOOR_ERROR};
    }
    if (!COMBO_PART_LIST.some(part => comboHas(step, part))){
      return {ok: false, error: `Floor ${step.from} changes nothing: pick at least one part.`};
    }
    for (const part of COMBO_PART_LIST){
      if (!comboHas(step, part)) continue;
      const error = part === 'auto' ? checkAuto(step[part], `Floor ${step.from} bomb`)
        : part === 'pulse' ? checkPulse(step[part], `Floor ${step.from} pulse`)
        : part === 'extra' ? checkExtra(step[part], `Floor ${step.from} clicks`)
        : checkDrones(step[part], `Floor ${step.from} drones`);
      if (error) return {ok: false, error};
      const key = part + ':' + step.from;
      if (seen.has(key)) return {ok: false, error: `${COMBO_PART_LABELS[part]}: floor ${step.from} is set twice.`};
      seen.add(key);
    }
  }
  const steps = comboMergeSteps(rawSteps);
  if (steps.length > maxSteps) return {ok: false, error: `Changes at no more than ${maxSteps} different floors are allowed.`};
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
/* The floor a new change of `part` starts at, or null when none is left: with
   every step in use, a floor another part already changes at still counts. */
function comboAddFloor(draft, part, nowFloor, maxSteps){
  const merged = comboMergeSteps(draft.steps);
  if (merged.length < maxSteps) return comboNewStepFloor(draft.steps.filter(step => comboHas(step, part)), nowFloor);
  const free = merged.filter(step => step.from !== null && !comboHas(step, part)).map(step => step.from);
  if (!free.length) return null;
  return free.includes(nowFloor) ? nowFloor : free[0];
}
/* One tap on a drone: take it off, or put it on while there is a free slot.
   None picked is the API's "leave": the suits stay as they are. */
function comboToggleDrone(drones, suitId, maxSuits){
  const arr = Array.isArray(drones) ? drones.slice() : [];
  const at = arr.indexOf(suitId);
  if (at >= 0) arr.splice(at, 1);
  else if (arr.length < maxSuits) arr.push(suitId);
  return arr.length ? arr : 'leave';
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
/* ---------- drafts ---------- */
function comboComparable(value){
  const row = value || {};
  const out = {
    auto: row.auto,
    pulse: row.pulse,
    /* null: the row names no clicks and takes the card's default, which is
       a different setting from an own 0 (owner 2026-12-28). */
    extra: comboHas(row, 'extra')
      ? {clicks: Number.isInteger(row.extra && row.extra.clicks) ? row.extra.clicks : 0} : null,
    drones: Array.isArray(row.drones) ? row.drones.slice() : row.drones,
    steps: [],
  };
  /* One entry per part and floor, so a floor set twice still counts as an edit. */
  const steps = comboStepsSorted(row);
  for (const part of COMBO_PART_LIST){
    for (const step of steps){
      if (step && comboHas(step, part)) out.steps.push([part, step.from, step[part]]);
    }
  }
  return out;
}
function comboSame(a, b){ return JSON.stringify(a) === JSON.stringify(b); }
/* A draft holds one part per floor step, so every part can list its own. */
function comboDraftFrom(value){
  const draft = comboClone(value || {});
  if (comboHas(draft, 'extra')){
    draft.extra = Number.isInteger(draft.extra && draft.extra.clicks)
      ? {clicks: draft.extra.clicks} : {clicks: 0};
  } else delete draft.extra;          /* no own clicks: the card's default */
  const steps = [];
  for (const step of comboStepsSorted(draft)){
    for (const part of COMBO_PART_LIST){
      if (step && comboHas(step, part)) steps.push({from: step.from, [part]: comboClone(step[part]), _id: ++cboIdSeq});
    }
  }
  draft.steps = steps;
  return draft;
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
/* data-* attributes every control carries, so one listener serves the card. */
function cboAttrs(act, rowId, stepKey, focusKey){
  return `data-act="${act}" data-row="${esc(rowId)}" data-step="${esc(stepKey)}" data-focus="${esc(focusKey)}"`;
}
function cboBombControl(rowId, stepKey, auto, readonly, focusKey){
  return `<div class="cbo-tiles" role="radiogroup" aria-label="Bomb">${comboBombs().map(bomb => `<label class="cbo-tile">
      <input type="radio" name="${esc(focusKey)}" value="${esc(bomb.id)}" ${cboAttrs('bomb', rowId, stepKey, focusKey + '-' + bomb.id)}${bomb.id === auto ? ' checked' : ''}${readonly ? ' disabled' : ''}>
      <img class="cbo-bomb-icon" src="/static/images/game/${encodeURIComponent(bomb.icon || '')}.png" alt="">
      <span>${esc(comboBombName(bomb.id))}</span></label>`).join('')}</div>`;
}
function cboPulseControl(rowId, stepKey, pulse, readonly, focusKey){
  const on = pulse === 'transmuter';
  return `<button class="switch ${on ? 'on' : 'off'}" type="button" role="switch" aria-checked="${on}"
    aria-label="Transmuter pulse" ${cboAttrs('pulse', rowId, stepKey, focusKey)}${readonly ? ' disabled' : ''}></button>`;
}
function cboClicksControl(rowId, stepKey, extra, readonly, focusKey){
  const dis = readonly ? ' disabled' : '';
  const value = extra && Number.isInteger(extra.clicks) ? extra.clicks : 0;
  return `<span class="cbo-stepper">
    <button class="run-step" type="button" ${cboAttrs('clicks-minus', rowId, stepKey, focusKey + '-minus')} aria-label="Fewer clicks"${dis}>&#x2212;</button>
    <input type="number" inputmode="numeric" min="0" max="${cboClicksMax()}" step="1" value="${esc(value)}"
      ${cboAttrs('clicks-input', rowId, stepKey, focusKey)} aria-label="Clicks"${dis}>
    <button class="run-step" type="button" ${cboAttrs('clicks-plus', rowId, stepKey, focusKey + '-plus')} aria-label="More clicks"${dis}>+</button>
  </span>`;
}
function cboDronesControl(rowId, stepKey, drones, readonly, focusKey){
  const list = Array.isArray(drones) ? drones : [], limit = cboMaxSuits();
  const full = list.length >= limit;
  const note = !list.length ? 'None picked: the suits stay as they are.'
    : full ? `${list.length} of ${limit} picked. Tap one to take it off.` : `${list.length} of ${limit} picked.`;
  return `<div class="cbo-chips" role="group" aria-label="Drones">${comboSuits().map(suit => {
    const at = list.indexOf(suit.id);
    return `<label class="cbo-chip">
      <input type="checkbox" value="${esc(suit.id)}" ${cboAttrs('drone', rowId, stepKey, focusKey + '-' + suit.id)}${at >= 0 ? ' checked' : ''}${readonly || (full && at < 0) ? ' disabled' : ''}>
      ${comboSuitIconHtml(suit.id)}<span>${esc(suit.label || suit.id)}</span></label>`;
  }).join('')}</div><p class="cbo-hint">${esc(note)}</p>`;
}
function cboPartControl(part, rowId, stepKey, value, readonly){
  const focusKey = [part, rowId, stepKey].join('-');
  const draw = {auto: cboBombControl, pulse: cboPulseControl, extra: cboClicksControl, drones: cboDronesControl}[part];
  return draw(rowId, stepKey, value, readonly, focusKey);
}
/* One setting: its value, then the floors where it changes. */
function cboPartHtml(rowId, draft, part, readonly){
  const label = COMBO_PART_LABELS[part], line = part === 'pulse' || part === 'extra';
  if (part === 'extra' && !comboNamesExtra(draft)){
    /* The card decides the clicks until this row takes them over. */
    return `<div class="cbo-part" data-part="extra">
      <div class="cbo-part-label">${esc(label)}</div>
      <button class="cbo-add" type="button" ${cboAttrs('extra-own', rowId, 'base', 'extra-own-' + rowId)}
        aria-label="Set the clicks for this row"${readonly ? ' disabled' : ''}>+ for this row</button>
      <p class="cbo-default-text">Card default: ${esc(comboDefaultsText())}</p>
    </div>`;
  }
  const steps = draft.steps.filter(step => comboHas(step, part));
  const full = comboAddFloor(draft, part, null, cboMaxSteps()) === null;
  const floors = steps.map(step => {
    const key = String(step._id);
    return `<div class="cbo-floor-change${line ? ' cbo-line' : ''}">
      <label class="cbo-floor"><span>From floor</span>
        <input type="number" inputmode="numeric" min="1" max="999" step="1" value="${Number.isInteger(step.from) ? step.from : ''}"
          ${cboAttrs('floor', rowId, key, 'floor-' + rowId + '-' + key)} aria-label="${esc(label)}: from floor"${readonly ? ' disabled' : ''}></label>
      <div class="cbo-floor-ctl">${cboPartControl(part, rowId, key, step[part], readonly)}</div>
      <button class="cbo-x" type="button" ${cboAttrs('remove-step', rowId, key, 'remove-' + rowId + '-' + key)} data-part="${part}"
        aria-label="Remove this ${esc(label)} change"${readonly ? ' disabled' : ''}>&#x2715;</button>
    </div>`;
  }).join('');
  const back = part === 'extra'
    ? `<button class="cbo-add cbo-part-back" type="button" ${cboAttrs('extra-default', rowId, 'base', 'extra-default-' + rowId)}
        aria-label="Use the card's clicks default again"${readonly ? ' disabled' : ''}>use the card default</button>`
    : '';
  const swap = part === 'auto' ? cboSwapInRowHtml(rowId, draft, readonly) : '';
  return `<div class="cbo-part${line ? ' cbo-part-line' : ''}" data-part="${part}">
    <div class="cbo-part-label">${esc(label)}</div>
    <button class="cbo-add" type="button" ${cboAttrs('add-step', rowId, 'base', 'add-' + part + '-' + rowId)} data-part="${part}"
      aria-label="Change ${esc(label)} at a floor"${readonly || full ? ' disabled' : ''}>+ at a floor</button>
    ${back}
    <div class="cbo-part-ctl">${cboPartControl(part, rowId, 'base', draft[part], readonly)}</div>
    ${floors}
    ${swap}
  </div>`;
}
/* The bomb that replaces the Veinmorpher past the last vein floor: one card
   setting, shown at the top and again beside the bomb of a row that uses the
   Veinmorpher (owner 2026-12-28). A change is saved at once. */
function cboSwapControl(where, readonly){
  const chosen = comboDefaults().vein_swap;
  const ids = Array.isArray(comboData.vein_swaps) ? comboData.vein_swaps
    : comboBombs().map(bomb => bomb.id).filter(id => id !== 'veinmorph');
  const options = ids.map(id =>
    `<option value="${esc(id)}"${id === chosen ? ' selected' : ''}>${esc(comboBombName(id))}</option>`).join('');
  return `<select class="cbo-swap" data-act="def-swap" data-focus="def-swap-${esc(where)}"
    aria-label="Bomb past the last vein floor"${readonly || cboDefBusy ? ' disabled' : ''}>${options}</select>`;
}
function cboVeinFloorText(){
  const last = comboData.vein_last_floor;
  return Number.isInteger(last) && last > 0 ? `Past floor ${last}` : 'Past the last vein floor';
}
function cboRowUsesVeinmorph(draft){
  if (!draft) return false;
  if (draft.auto === 'veinmorph') return true;
  return (Array.isArray(draft.steps) ? draft.steps : []).some(step => step && step.auto === 'veinmorph');
}
function cboSwapInRowHtml(rowId, draft, readonly){
  if (rowId === 'target_veins' || !cboRowUsesVeinmorph(draft)) return '';
  return `<div class="cbo-swap-row">
    <span>${esc(cboVeinFloorText())} it fires</span>
    ${cboSwapControl('row-' + rowId, readonly)}
    <span class="cbo-hint">in every row</span>
  </div>`;
}
/* The card's clicks default: edited as a small draft of its own, saved with
   its own button, because typing a number must not save on every keystroke. */
function cboDefDirty(){
  if (!cboDefDraft) return false;
  const now = comboDefaults();
  return cboDefDraft.clicks !== now.clicks || cboDefDraft.clicks_from !== now.clicks_from;
}
function cboDefValues(){
  return cboDefDraft || comboDefaults();
}
function cboDefaultsHtml(){
  const readonly = !comboData.actuate, d = cboDefValues();
  const dis = readonly || cboDefBusy ? ' disabled' : '';
  const rows = (comboData.rows || []).filter(row => !comboNamesExtra(row.value)).length;
  const who = rows === 4 ? 'used by all four rows'
    : rows ? `used by ${rows} of the four rows` : 'no row uses them';
  return `<div class="cbo-defaults">
    <div class="cbo-part-label">Clicks <span class="cbo-hint">${esc(who)}</span></div>
    <div class="cbo-def-line">
      <span class="cbo-stepper">
        <button class="run-step" type="button" data-act="def-clicks-minus" data-focus="def-clicks-minus" aria-label="Fewer clicks"${dis}>&#x2212;</button>
        <input type="number" inputmode="numeric" min="0" max="${cboClicksMax()}" step="1" value="${esc(d.clicks)}"
          data-act="def-clicks-input" data-focus="def-clicks" aria-label="Clicks for every row"${dis}>
        <button class="run-step" type="button" data-act="def-clicks-plus" data-focus="def-clicks-plus" aria-label="More clicks"${dis}>+</button>
      </span>
      <label class="cbo-floor"><span>from floor</span>
        <input type="number" inputmode="numeric" min="1" max="999" step="1" value="${esc(d.clicks_from)}"
          data-act="def-floor" data-focus="def-floor" aria-label="Clicks from floor"${dis}></label>
    </div>
    <div class="cbo-def-line">
      <span>${esc(cboVeinFloorText())} the Veinmorpher fires</span>
      ${cboSwapControl('top', readonly)}
    </div>
    <div class="cbo-actions cbo-def-actions">${cboDefActionsHtml()}</div>
  </div>`;
}
/* Save, Discard and the error: the only part that changes while a number is
   typed, so it is swapped in place (as a row's actions are). */
function cboDefActionsHtml(){
  const dis = !comboData.actuate || cboDefBusy ? ' disabled' : '';
  return (cboDefError ? `<div class="cbo-error" role="alert">${esc(cboDefError)}</div>` : '')
    + (cboDefDirty() ? `<button class="btn" type="button" data-act="def-cancel" data-focus="def-cancel">Discard</button>
      <button class="btn primary" type="button" data-act="def-save" data-focus="def-save"${dis}>Save</button>` : '');
}
function cboWarningsHtml(rowId, draft){
  /* Judged on the row as the bot sees it: the card's clicks default included. */
  const value = comboWithDefaults(draft, comboDefaults());
  const swap = rowId === 'target_veins' ? '' : comboBombName(comboDefaults().vein_swap);
  return comboWarnings(value, {rowId, vein_last_floor: comboData.vein_last_floor,
                               vein_swap: swap})
    .map(text => `<p class="cbo-warn">${esc(text)}</p>`).join('');
}
/* The Undo of a saved change, while the rows still are what it left behind. */
function cboUndoValid(undo){
  return !!comboData && comboData.preset === undo.preset && undo.items.every(item => {
    const row = cboRow(item.id);
    return row && comboSame(comboComparable(row.value), comboComparable(item.after));
  });
}
function cboUndoFor(at){
  return cboUndo && cboUndo.at === at && cboUndo.items.length && cboUndoValid(cboUndo) ? cboUndo : null;
}
function cboUndoHtml(at){
  const undo = comboData.actuate ? cboUndoFor(at) : null;
  return undo ? `<div class="cbo-undo" role="status"><span>${esc(undo.text)}</span>
    <button class="btn" type="button" data-act="undo" data-focus="undo-${esc(at)}">Undo</button></div>` : '';
}
/* Below the settings and always in view: Save and Discard, then Undo. */
function cboActionsHtml(rowId){
  const dirty = comboDirty(rowId), error = cboErrors[rowId] || '';
  if (!dirty && !error) return cboUndoHtml(rowId);
  return `${error ? `<div class="cbo-error" role="alert">${esc(error)}</div>` : ''}
    <button class="btn" type="button" data-act="cancel" data-row="${esc(rowId)}" data-focus="cancel-${esc(rowId)}">Discard</button>
    <button class="btn primary" type="button" data-act="save" data-row="${esc(rowId)}" data-focus="save-${esc(rowId)}"${comboData.actuate ? '' : ' disabled'}>Save</button>`;
}
function cboFold(key, label, html){
  const open = cboMore.has(key);
  return `<div class="cbo-fold"><button class="cbo-fold-btn" type="button" data-act="more" data-row="${esc(key)}" data-focus="more-${esc(key)}"
    aria-expanded="${open}"><span>${esc(label)}</span><span aria-hidden="true">${open ? '\u2212' : '+'}</span></button>
    ${open ? html : ''}</div>`;
}
function cboBodyHtml(row, draft, readonly){
  const rowId = row.id, dis = readonly ? ' disabled' : '';
  const sources = comboCopySources(comboData, rowId);
  const preset = `${comboDronesText(row.preset_value.drones, comboData)} \u00b7 ${comboSummary(row.preset_value, comboData)}`;
  return `<div class="cbo-body" id="cbo-body-${esc(rowId)}">
    <select class="cbo-copy" data-act="copy" data-row="${esc(rowId)}" data-focus="copy-${esc(rowId)}" aria-label="Copy from"${dis}>
      <option value="">Copy from&#x2026;</option>${sources.map(src =>
        `<option value="${esc(src.key)}">${esc(`${src.label}: ${comboBombName(src.value.auto)}, ${comboDronesText(src.value.drones)}`)}</option>`).join('')}
    </select>
    <div class="cbo-warnings">${cboWarningsHtml(rowId, draft)}</div>
    ${COMBO_PART_LIST.map(part => cboPartHtml(rowId, draft, part, readonly)).join('')}
    ${cboFold(rowId, 'Save as a combo, reset', `
      <div class="cbo-save-combo">
        <input type="text" maxlength="40" value="${esc(cboSavedNames[rowId] || '')}" placeholder="Name for this combo" data-act="combo-name" data-row="${esc(rowId)}"
          data-focus="combo-name-${esc(rowId)}" aria-label="Name for the saved combo"${dis}>
        <button class="btn" type="button" data-act="save-combo" data-row="${esc(rowId)}" data-focus="save-combo-${esc(rowId)}"${dis}>Save as a combo</button>
      </div>
      <p class="cbo-hint">Preset ${esc(comboData.preset)}: ${esc(preset)}</p>
      <button class="btn" type="button" data-act="reset" data-row="${esc(rowId)}" data-focus="reset-${esc(rowId)}"${readonly || !row.changed ? ' disabled' : ''}>${
        row.changed ? 'Reset this row to the preset' : 'Same as the preset'}</button>`)}
    <div class="cbo-actions">${cboActionsHtml(rowId)}</div>
  </div>`;
}
function cboRowHtml(row){
  const id = row.id, open = cboOpen.has(id), readonly = !comboData.actuate;
  const now = comboData.now && comboData.now.row === id ? comboNowText(comboData) : null;
  const drones = Array.isArray(row.value.drones) ? row.value.drones : [];
  const pills = drones.length ? drones.map(suit => `<span class="cbo-pill">${comboSuitIconHtml(suit)}${esc(comboSuitName(suit))}</span>`).join('')
    : `<span class="cbo-pill cbo-pill-none">${esc(comboDronesText('leave'))}</span>`;
  return `<div class="cbo-row${now ? ' cbo-now-row' : ''}" data-row="${esc(id)}" data-dirty="${comboDirty(id) ? '1' : '0'}">
    <button class="cbo-head" type="button" data-act="toggle" data-row="${esc(id)}" data-focus="head-${esc(id)}"
      aria-expanded="${open}"${open ? ` aria-controls="cbo-body-${esc(id)}"` : ''}>
      <img class="cbo-bomb-icon" src="/static/images/game/${encodeURIComponent(comboBombIcon(row.value.auto))}.png" alt="">
      <span class="cbo-headtext">
        <span class="cbo-name"><b>${esc(row.label)}</b>
          ${now ? '<span class="cbo-badge-now">NOW</span>' : ''}<span class="cbo-unsaved">not saved</span></span>
        <span class="cbo-pills${comboData.switching ? '' : ' cbo-pills-off'}">${pills}</span>
        <span class="cbo-summary">${esc(comboSummary(row.value, comboData))}</span>
        ${now && now.text ? `<span class="cbo-now">${esc(now.text)}</span>` : ''}
        ${now && now.backup ? `<span class="cbo-backup">Backup bomb: ${esc(now.backup)}</span>` : ''}
      </span>
      <span class="cbo-chev" aria-hidden="true">${open ? '\u2212' : '+'}</span>
    </button>
    ${open ? cboBodyHtml(row, comboDraft(id), readonly)
      : cboErrors[id] ? `<div class="cbo-error" role="alert">${esc(cboErrors[id])}</div>` : ''}
  </div>`;
}
function cboTopHtml(){
  const data = comboData, readonly = !data.actuate;
  const pause = Number.isInteger(data.drone_pause_below) && data.drone_pause_below > 1
    ? ` All drones pause below floor ${data.drone_pause_below}.` : '';
  /* A forced bomb (prestige) belongs to no row. */
  const forced = data.now && !data.now.row && data.now.why ? data.now.why : '';
  return (cboPresetNotice ? `<div class="cbo-preset-notice" role="status">${esc(cboPresetNotice)}</div>` : '')
    + (readonly ? '<div class="cbo-old" role="status">Old rules in use. The rows below are read-only until the new bomb and drone rules are switched on.</div>' : '')
    + (forced ? `<div class="cbo-preset-notice" role="status">Now: ${esc(forced)}</div>` : '')
    + `<div class="cbo-switch-row">
      <div class="cbo-switch-text"><b>Drone swapping</b><span>${data.switching
        ? 'On: the row in use picks the drones.' : 'Off: the drones below are not put on.'}${esc(pause)}</span></div>
      <button class="switch ${data.switching ? 'on' : 'off'}" type="button" role="switch" aria-checked="${data.switching ? 'true' : 'false'}"
        aria-label="Drone swapping" data-act="switching" data-focus="switching"${readonly || cboSwitchBusy ? ' disabled aria-disabled="true"' : ''}></button>
    </div>`
    + cboDefaultsHtml();
}
function cboSavedHtml(){
  const saved = Array.isArray(comboData.saved) ? comboData.saved : [];
  const dis = comboData.actuate ? '' : ' disabled';
  const changed = (comboData.rows || []).some(row => row.changed);
  return cboUndoHtml('all')
    + (cboSavedError ? `<div class="cbo-error" role="alert">${esc(cboSavedError)}</div>` : '')
    + cboFold('card', `Saved combos (${saved.length}), reset all`, `
      ${saved.length ? saved.map(item => `<div class="cbo-saved-row">
        <span class="cbo-saved-name"><b>${esc(item.name)}</b><span>${esc(`${comboDronesText(item.value.drones)} \u00b7 ${comboSummary(item.value)}`)}</span></span>
        <button class="btn" type="button" data-act="delete-saved" data-name="${esc(item.name)}" aria-label="Delete ${esc(item.name)}"${dis}>Delete</button>
      </div>`).join('') : '<p class="cbo-hint">None yet. Open a row to save its settings under a name.</p>'}
      <button class="btn danger cbo-reset-all" type="button" data-act="reset-all" data-focus="reset-all"${changed ? dis : ' disabled'}>Reset all four rows to preset ${esc(comboData.preset)}</button>`);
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
/* An unsaved draft does not hold a refresh up: cboSetData keeps it, and what
   is in force now stays current while a row is edited. */
function cboBusy(){
  return cboPointerDown || cboSaving > 0 || cboSwitchBusy || comboFieldOpen();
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
function cboClearError(id){ delete cboErrors[id]; }
/* After typing: the parts of an open row that depend on the draft, without
   drawing the fields again. Buttons already in place stay the same nodes. */
function cboRefreshActions(id){
  if (typeof document === 'undefined' || !document.querySelectorAll || !cboDrafts[id]) return;
  const rowEl = [...document.querySelectorAll('#card-combos .cbo-row')]
    .find(el => el.dataset && el.dataset.row === id);
  if (!rowEl || !rowEl.querySelector) return;
  rowEl.dataset.dirty = comboDirty(id) ? '1' : '0';
  const actions = rowEl.querySelector('.cbo-actions'), warnings = rowEl.querySelector('.cbo-warnings');
  const html = cboActionsHtml(id);
  if (actions && actions.cboHtml !== html){ actions.innerHTML = html; actions.cboHtml = html; }
  if (warnings) warnings.innerHTML = cboWarningsHtml(id, cboDrafts[id]);
}
/* After typing in the card's own number fields: only its buttons change. */
function cboRefreshDefaults(){
  if (typeof document === 'undefined' || !document.querySelector) return;
  const actions = document.querySelector('#card-combos .cbo-def-actions');
  if (!actions) return;
  const html = cboDefActionsHtml();
  if (actions.cboHtml !== html){ actions.innerHTML = html; actions.cboHtml = html; }
}

/* Remember what an answered change replaced. `shown` are the rows of the card
   just before the answer; the value to go back to is the server's own
   `previous`, which is right also after two quick saves or an edit elsewhere. */
function cboKeepUndo(at, text, preset, shown){
  const items = [];
  for (const old of shown){
    const row = cboRow(old.id);
    if (!row || (at !== 'all' && at !== old.id)) continue;
    if (comboSame(comboComparable(old.value), comboComparable(row.value))) continue;
    items.push({id: old.id, before: comboClone(row.previous || old.value), after: comboClone(row.value)});
  }
  cboUndo = items.length ? {at, text, preset, items} : null;
}
function cboUndoRun(){
  const undo = cboUndo && cboUndoFor(cboUndo.at);
  if (!undo || cboUndoBusy || !comboData.actuate) return Promise.resolve(false);
  cboUndoBusy = true;
  const next = () => {
    const item = undo.items[0];
    if (!item){
      cboUndo = null;
      cboRedraw();
      showToast('Undone');
      return true;
    }
    return cboRequest('PUT', '/api/combos/' + encodeURIComponent(item.id), {preset: undo.preset, value: item.before})
      .then(reply => {
        if (cboStale(reply)){
          showToast('The strategy changed on the server; reloaded.', true);
          return cboReloadFresh().then(() => false);
        }
        const data = reply.data;
        if (reply.status >= 400 || !data || data.ok === false || !Array.isArray(data.rows)){
          throw new Error((data && data.error) || 'not saved');
        }
        undo.items.shift();
        cboSetData(data);
        if (!cboUndoValid(undo)){          /* saved elsewhere meanwhile: that edit wins */
          cboRedraw();
          showToast('Undo stopped: a row was changed elsewhere.', true);
          return false;
        }
        return next();
      });
  };
  return next().catch(error => {
    cboRedraw();
    showToast(`Not undone: ${error && error.message || error}`, true);
    return false;
  }).finally(() => { cboUndoBusy = false; });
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
      const shown = comboData.rows;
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
      cboKeepUndo(rowId, 'Saved.', data.preset, presetChanged ? [] : shown);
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
      const shown = comboData.rows;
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
      cboKeepUndo(rowId, 'Reset to the preset.', data.preset, presetChanged ? [] : shown);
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
  if (!confirm(`Reset all four rows to preset ${comboData.preset}? Your bombs, drones, clicks and floor changes are replaced.`)) return Promise.resolve(false);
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
      const shown = comboData.rows;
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
      cboKeepUndo('all', 'All four rows were reset.', data.preset, presetChanged ? [] : shown);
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
/* The card's own settings, whole. `text` names the change in the toast. */
function cboSaveDefaults(value, text){
  if (!comboData || !comboData.actuate || cboDefBusy) return Promise.resolve(false);
  cboDefBusy = true;
  cboDefError = '';
  return cboRequest('PUT', '/api/combos/defaults', {preset: comboData.preset, value})
    .then(reply => {
      if (cboStale(reply)){
        cboDefBusy = false;
        showToast('The strategy changed on the server; reloaded.', true);
        return cboReloadFresh().then(() => false);
      }
      const data = reply.data;
      if (reply.status >= 400 || !data || data.ok === false || !Array.isArray(data.rows)){
        cboDefError = (data && data.error) || 'Not saved';
        cboDefBusy = false;
        cboRedraw();
        return false;
      }
      cboDefBusy = false;
      cboDefDraft = null;
      cboSetData(data);
      cboRedraw();
      showToast(text || 'Saved');
      return true;
    })
    .catch(error => {
      cboDefBusy = false;
      cboDefError = `Not saved: ${error && error.message || error}`;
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

/* ---------- events ---------- */
/* The draft itself, or the floor step a control belongs to. */
function cboTarget(draft, el){
  const stepKey = el.dataset.step || 'base';
  return stepKey === 'base' ? draft : cboFindStep(draft, stepKey);
}
function cboClick(event){
  if (!comboData) return;
  const button = event.target.closest && event.target.closest('[data-act]');
  if (!button) return;
  const act = button.dataset.act, rowId = button.dataset.row;
  if (act === 'toggle'){
    if (cboOpen.has(rowId)){
      cboOpen.delete(rowId);
      if (!comboDirty(rowId)){             /* unsaved edits wait in the closed row */
        delete cboDrafts[rowId];
        delete cboDraftPresets[rowId];
        delete cboErrors[rowId];
      }
      delete cboSavedNames[rowId];
      if (cboUndo && cboUndo.at === rowId) cboUndo = null;
    } else {
      cboOpen.add(rowId);
      cboPresetNotice = '';               /* read by now: the next edit starts */
      comboDraft(rowId);
    }
    cboRedraw();
    return;
  }
  if (act === 'more'){
    if (!cboMore.delete(rowId)) cboMore.add(rowId);
    cboRedraw(button.dataset.focus);
    return;
  }
  if (act === 'switching'){ cboToggleSwitching(); return; }
  if (!comboData.actuate) return;
  if (act === 'def-clicks-minus' || act === 'def-clicks-plus'){
    const d = {...cboDefValues()};
    d.clicks = Math.max(0, Math.min(cboClicksMax(), d.clicks + (act === 'def-clicks-plus' ? 1 : -1)));
    cboDefDraft = d;
    cboDefError = '';
    cboRedraw(button.dataset.focus);
    return;
  }
  if (act === 'def-cancel'){ cboDefDraft = null; cboDefError = ''; cboRedraw(); return; }
  if (act === 'def-save'){
    const d = cboDefValues();
    if (!Number.isInteger(d.clicks_from) || d.clicks_from < 1 || d.clicks_from > 999){
      cboDefError = COMBO_FLOOR_ERROR;
      cboRedraw();
      return;
    }
    cboSaveDefaults({...comboDefaults(), clicks: d.clicks, clicks_from: d.clicks_from},
      `Clicks: ${comboDefaultsText(d)}`);
    return;
  }
  const draft = cboDrafts[rowId];
  if (act === 'extra-own' && draft){
    /* Take the card's clicks over, starting from what it does today. */
    const d = comboDefaults();
    draft.extra = {clicks: d.clicks_from <= 1 ? d.clicks : 0};
    if (d.clicks_from > 1 && d.clicks){
      draft.steps.push({from: d.clicks_from, extra: {clicks: d.clicks}, _id: ++cboIdSeq});
    }
    cboClearError(rowId);
    cboRedraw('clicks-' + rowId + '-base');
    return;
  }
  if (act === 'extra-default' && draft){
    delete draft.extra;
    draft.steps = draft.steps.filter(step => !comboHas(step, 'extra'));
    cboClearError(rowId);
    cboRedraw('extra-own-' + rowId);
    return;
  }
  if (act === 'pulse' && draft){
    const target = cboTarget(draft, button);
    if (target) target.pulse = target.pulse === 'transmuter' ? 'off' : 'transmuter';
    cboClearError(rowId);
    cboRedraw(button.dataset.focus);
    return;
  }
  if ((act === 'clicks-minus' || act === 'clicks-plus') && draft){
    const target = cboTarget(draft, button);
    if (!target) return;
    const current = target.extra && Number.isInteger(target.extra.clicks) ? target.extra.clicks : 0;
    target.extra = {clicks: Math.max(0, Math.min(cboClicksMax(), current + (act === 'clicks-plus' ? 1 : -1)))};
    cboClearError(rowId);
    cboRedraw(button.dataset.focus);
    return;
  }
  if (act === 'add-step' && draft){
    const part = button.dataset.part;
    if (!COMBO_PART_LIST.includes(part)) return;
    const from = comboAddFloor(draft, part, comboData.now && comboData.now.floor, cboMaxSteps());
    if (from === null) return;
    const step = {from, [part]: comboResolve(draft, from)[part], _id: ++cboIdSeq};
    draft.steps.push(step);
    cboClearError(rowId);
    cboRedraw('floor-' + rowId + '-' + step._id);
    return;
  }
  if (act === 'remove-step' && draft){
    draft.steps = draft.steps.filter(step => String(step._id) !== String(button.dataset.step));
    cboClearError(rowId);
    cboRedraw('add-' + button.dataset.part + '-' + rowId);
    return;
  }
  if (act === 'undo'){ cboUndoRun(); return; }
  if (act === 'save'){ cboSaveRow(rowId); return; }
  if (act === 'cancel'){
    const row = cboRow(rowId);
    if (row){
      cboDrafts[rowId] = comboDraftFrom(row.value);
      cboDraftPresets[rowId] = comboData.preset;
      cboClearError(rowId);
      cboRedraw();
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
  if (act === 'def-swap'){
    const chosen = field.value;
    if (!chosen || chosen === comboDefaults().vein_swap) return;
    cboSaveDefaults({...comboDefaults(), vein_swap: chosen},
      `${cboVeinFloorText()}: ${comboBombName(chosen)}`);
    return;
  }
  if (act === 'def-clicks-input'){
    const n = Number(field.value.trim());
    const clicks = Number.isFinite(n) ? Math.max(0, Math.min(cboClicksMax(), Math.round(n))) : 0;
    cboDefDraft = {...cboDefValues(), clicks};
    field.value = String(clicks);
    cboDefError = '';
    cboRefreshDefaults();
    return;
  }
  if (act === 'def-floor'){
    const raw = field.value.trim(), n = Number(raw);
    const valid = raw !== '' && Number.isInteger(n) && n >= 1 && n <= 999;
    cboDefDraft = {...cboDefValues(), clicks_from: valid ? n : null};
    cboDefError = valid ? '' : COMBO_FLOOR_ERROR;
    cboRefreshDefaults();
    return;
  }
  const draft = cboDrafts[rowId];
  if ((act === 'bomb' || act === 'drone') && draft){
    const target = cboTarget(draft, field);
    if (!target) return;
    if (act === 'bomb') target.auto = field.value;
    else target.drones = comboToggleDrone(target.drones, field.value, cboMaxSuits());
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
  /* Number fields: put the value right in place, never redraw (see the top). */
  if (act === 'floor' && draft){
    const step = cboFindStep(draft, field.dataset.step);
    if (!step) return;
    const raw = field.value.trim(), n = Number(raw);
    const valid = raw !== '' && Number.isInteger(n) && n >= 1 && n <= 999;
    step.from = valid ? n : null;
    if (valid) cboClearError(rowId); else cboErrors[rowId] = COMBO_FLOOR_ERROR;
    cboRefreshActions(rowId);
    return;
  }
  if (act === 'clicks-input' && draft){
    const target = cboTarget(draft, field);
    if (!target) return;
    const n = Number(field.value.trim());
    const clicks = Number.isFinite(n) ? Math.max(0, Math.min(cboClicksMax(), Math.round(n))) : 0;
    target.extra = {clicks};
    field.value = String(clicks);
    cboClearError(rowId);
    cboRefreshActions(rowId);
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
  if (act === 'def-clicks-input'){
    const raw = field.value.trim(), n = Number(raw);
    if (raw === '' || !Number.isInteger(n) || n < 0 || n > cboClicksMax()) return;
    cboDefDraft = {...cboDefValues(), clicks: n};
    cboDefError = '';
    cboRefreshDefaults();
    return;
  }
  if (act === 'def-floor'){
    const raw = field.value.trim(), n = Number(raw);
    cboDefDraft = {...cboDefValues(), clicks_from: raw === '' ? null : n};
    cboDefError = '';
    cboRefreshDefaults();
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
    const raw = field.value.trim(), n = Number(raw), target = cboTarget(draft, field);
    if (raw === '' || !target || !Number.isInteger(n) || n < 0 || n > cboClicksMax()) return;
    target.extra = {clicks: n};
    cboClearError(rowId);
    cboRefreshActions(rowId);
  }
}

if (typeof document !== 'undefined' && document.addEventListener){
  document.addEventListener('DOMContentLoaded', () => {
    const card = document.getElementById('card-combos');
    if (card){
      card.addEventListener('click', cboClick);
      card.addEventListener('change', cboChange);
      card.addEventListener('input', cboInput);
      card.addEventListener('pointerdown', () => { cboPointerDown = true; });
      card.addEventListener('focusout', () => setTimeout(() => {
        if (!document.hidden) loadCombos();
      }, 0));
    }
    if (typeof window !== 'undefined' && window.addEventListener){
      for (const type of ['pointerup', 'pointercancel']){
        window.addEventListener(type, () => setTimeout(() => { cboPointerDown = false; }, 300));
      }
    }
    if (typeof onViewChange === 'function') onViewChange(view => { if (view === 'home') loadCombos(); });
    loadCombos();
    setInterval(() => {
      if (document.hidden) return;
      if (typeof currentView === 'function' && currentView() !== 'home') return;
      loadCombos();
    }, COMBO_REFRESH_MS);
  });
}
