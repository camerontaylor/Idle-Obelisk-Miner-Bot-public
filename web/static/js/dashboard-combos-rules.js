/* ============================================================
   dashboard-combos-rules.js — what a combo row means, without state or markup
   A row (GET /api/combos, docs/COMBO_ROWS_PLAN.md) is the auto-fire bomb, the
   Transmuter pulse, its clicks and the drones for one situation, plus the floors
   where one of them changes. The API keeps floor steps with several parts; a
   draft holds one part per step (comboDraftFrom splits them, comboMergeSteps
   joins them again). `data` is always the payload of GET /api/combos.
   ============================================================ */
const COMBO_PART_LIST = ['auto', 'pulse', 'extra', 'drones'];
const COMBO_PART_LABELS = {auto: 'Bomb', pulse: 'Transmuter pulse', extra: 'Clicks', drones: 'Drones'};
const COMBO_FLOOR_ERROR = 'Every floor change needs a whole floor from 1 to 999.';

/* ---------- small helpers ---------- */
function comboClone(value){ return JSON.parse(JSON.stringify(value)); }
function comboHas(obj, key){ return !!obj && Object.prototype.hasOwnProperty.call(obj, key); }
function comboBombs(data){
  const list = (data || {}).bombs;
  return Array.isArray(list) ? list : [];
}
function comboSuits(data){
  const list = (data || {}).suits;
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
/* '' for a suit without an icon: the API names one only when the file exists. */
function comboSuitIcon(id, data){
  const suit = comboSuits(data).find(item => item.id === id);
  return (suit && suit.icon) || '';
}
function comboBombIcon(id, data){
  const bomb = comboBombById(id, data);
  return bomb && bomb.icon ? bomb.icon : '';
}

/* ---------- the defaults for all rows ---------- */
function comboDefaults(data){
  const d = (data || {}).defaults || {};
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
/* The row as the bot sees it: the default clicks written in where the
   row names none (the same rule as combos.with_defaults). */
function comboWithDefaults(row, defaults){
  const out = comboClone(row || {});
  out.steps = Array.isArray(out.steps) ? out.steps : [];
  if (comboNamesExtra(row)) return out;
  const d = defaults;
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
  const d = defaults;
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
/* A row in one line: "Plenty \u00b7 pulse \u00b7 4 clicks from floor 43". The drones
   of the base are shown apart; no clicks and clicks that never go out (no pulse
   on any floor) are left out. */
function comboSummary(value, data){
  const row = value || {}, steps = comboStepsSorted(row), bits = [];
  const pulses = row.pulse === 'transmuter' || steps.some(step => step && step.pulse === 'transmuter');
  const fromCard = !comboNamesExtra(row);
  for (const part of COMBO_PART_LIST){
    if (part === 'extra' && !pulses) continue;
    if (part === 'extra' && fromCard){
      /* The default for all rows, which has a line of its own. */
      bits.push(`${comboDefaultsText(comboDefaults(data))} (default)`);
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
/* The same as a line for the start of the run and one for each floor where
   something changes: {base, steps: [{from, text}]}. */
function comboLines(value, data){
  const row = comboWithDefaults(value || {}, comboDefaults(data)), steps = comboMergeSteps(row.steps);
  const pulses = row.pulse === 'transmuter' || steps.some(step => step.pulse === 'transmuter');
  const text = part => source => comboPartText(part, source[part], data);
  const parts = ['auto', 'pulse', 'extra', 'drones'].filter(part => part !== 'extra' || pulses);
  const base = parts.filter(part => part !== 'drones' && !(part === 'extra' && !(row.extra && row.extra.clicks > 0)));
  return {base: base.map(part => text(part)(row)).join(' \u00b7 '),
    steps: steps.map(step => ({from: step.from, text: parts.filter(part => comboHas(step, part)).map(part => text(part)(step)).join(' \u00b7 ')}))
      .filter(step => step.text)};
}
/* "Plenty \u00b7 pulse \u00b7 4 clicks" of a decision (`data.now`). */
function comboForceText(now, data){
  const bits = [comboBombName(now.auto, data), now.pulse ? 'pulse' : 'no pulse'];
  if (now.pulse && now.clicks > 0) bits.push(comboPartText('extra', {clicks: now.clicks}, data));
  return bits.join(' \u00b7 ');
}
/* What the last decision put in force on the row in use, or null. */
function comboNowText(data){
  const now = data && data.now;
  if (!now) return null;
  const where = Number.isInteger(now.floor) ? `Floor ${now.floor}${now.exact ? '' : ' (not sure)'}` : 'Now';
  if (!now.auto) return {text: now.why || '', backup: false};
  const bits = [comboForceText(now, data)];
  /* The row's own drones are already shown: name them only when others are wanted. */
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

/* The pause applies to every row, so the page says it once under the switch. */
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
    if (part === 'extra' && !comboHas(source, part)) continue;   /* the default for all rows */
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
    /* null: the row names no clicks and takes the default, which is
       a different setting from an own 0 (owner 2026-12-28). */
    extra: comboNamesExtra(row) ? {clicks: row.extra && row.extra.clicks != null ? row.extra.clicks : 0} : null,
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
let comboIdSeq = 0;
/* A draft holds one part per floor step, so every part can list its own. */
function comboDraftFrom(value){
  const draft = comboClone(value || {});
  if (comboNamesExtra(draft)){        /* clicks only from a floor on: none before it */
    draft.extra = Number.isInteger(draft.extra && draft.extra.clicks)
      ? {clicks: draft.extra.clicks} : {clicks: 0};
  } else delete draft.extra;          /* no own clicks: the default */
  const steps = [];
  for (const step of comboStepsSorted(draft)){
    for (const part of COMBO_PART_LIST){
      if (step && comboHas(step, part)) steps.push({from: step.from, [part]: comboClone(step[part]), _id: ++comboIdSeq});
    }
  }
  draft.steps = steps;
  return draft;
}
function comboLimits(data){
  const of = (key, fallback) => Number.isInteger((data || {})[key]) ? data[key] : fallback;
  return {
    clicks_max: of('clicks_max', 12), max_suits: of('max_suits', 3), max_steps: of('max_steps', 8),
    bombs: comboBombs(data).map(bomb => bomb.id), suits: comboSuits(data).map(suit => suit.id),
    pulses: Array.isArray((data || {}).pulses) && data.pulses.length ? data.pulses : ['transmuter', 'off'],
  };
}
/* What is wrong with a name for a saved combo, or ''. */
function comboNameProblem(name){
  if (!name) return 'Enter a name for the saved combo.';
  if (name.length > 40) return 'A combo name can have at most 40 characters.';
  if (name.startsWith('/') || name.endsWith('/')) return "A combo name can't start or end with /.";
  return '';
}
