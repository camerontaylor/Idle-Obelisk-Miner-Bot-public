/* ============================================================
   dashboard-combos-store.js — the combo rows and their drafts, without markup
   (/api/combos; the rules are in dashboard-combos-rules.js)
   - One draft per row. It outlives the sheet when that is closed without
     Cancel, and remembers the preset it was made on: Save sends that preset, so
     the server can refuse an edit that was meant for another one.
   - A refresh keeps a draft with changes and tells when its row was changed
     elsewhere (`moved`). A draft without changes follows the server.
   - A new preset, or an edit the server calls stale, drops every draft.
   - One request at a time; nothing can be edited until its answer is in.
   dashboard-combos-view.js draws it.
   ============================================================ */
const COMBO_LOAD_ERROR = 'Could not load the bombs and drones. Retrying.';
const COMBO_STALE = 'The strategy changed on the server; reloaded.';

/* `ask(text)`: confirm; `say(text, bad)`: a short message outside the sheet. */
function createCombosStore({ask, say}){
  /* drafts: row id -> {value, preset, base, name, error}. `base`: the stored row it started from.
     sheet: null, {kind: 'row', id}, {kind: 'defaults', draft, preset, error} or {kind: 'saved', error}. */
  let state = {data: null, loadError: '', notice: '', drafts: {}, sheet: null, saving: false, undo: null};
  let owed = false;                   /* a refresh that a finger on the page held up */
  let sent = 0;                       /* an answer to a load that began before a change is out of date */
  let loads = 0;                      /* only the load begun last may show its answer */
  const holds = new Set(), listeners = new Set();

  function set(change){ state = {...state, ...change}; listeners.forEach(listener => listener()); }
  const rowsOf = data => (data && Array.isArray(data.rows) ? data.rows : []);
  const row = id => rowsOf(state.data).find(item => item.id === id) || null;
  const same = (a, b) => comboSame(comboComparable(a), comboComparable(b));
  const newDraft = (item, preset) => ({value: comboDraftFrom(item.value), preset, base: comboClone(item.value), name: '', error: ''});
  function dirty(id){
    const item = row(id), draft = state.drafts[id];
    return !!(item && draft) && !same(draft.value, item.value);
  }
  const moved = id => dirty(id) && !same(state.drafts[id].base, row(id).value);

  /* ---------- the payload ---------- */
  /* `dropped`: drafts were given up before this answer was asked for. */
  function take(data, dropped){
    const unsaved = Object.keys(state.drafts).some(id => dirty(id) || state.drafts[id].name.trim());
    if (state.data && state.data.preset !== data.preset){
      const notice = dropped || unsaved ? `The strategy preset changed to ${data.preset}; unsaved edits were dropped.`
        : state.sheet ? `The strategy preset changed to ${data.preset}.` : '';
      set({data, loadError: '', notice, drafts: {}, sheet: null, undo: null});
      return;
    }
    const drafts = {};
    for (const [id, draft] of Object.entries(state.drafts)){
      const item = rowsOf(data).find(entry => entry.id === id);
      if (!item) continue;
      drafts[id] = dirty(id) ? draft : {...newDraft(item, data.preset), name: draft.name, error: draft.error};
    }
    const gone = state.sheet && state.sheet.kind === 'row' && !drafts[state.sheet.id];
    set({data, loadError: '', drafts, ...(gone ? {sheet: null} : {})});
  }
  async function read(){
    const reply = await fetch('/api/combos', {cache: 'no-store'});
    const data = await reply.json().catch(() => null);
    if (data && data.ok !== false && Array.isArray(data.rows)) return {data};
    return {problem: (data && typeof data.error === 'string' && data.error.trim()) || COMBO_LOAD_ERROR};
  }
  async function load(dropped, now){
    if (state.saving || (holds.size && !now)){ owed = owed || !!holds.size; return false; }
    const before = sent, turn = ++loads;
    const {data, problem} = await read().catch(() => ({problem: COMBO_LOAD_ERROR}));
    if (holds.size && !now) owed = true;
    if (turn !== loads || before !== sent || (holds.size && !now)) return false;
    if (problem) set({loadError: problem});
    else if (state.loadError || JSON.stringify(data) !== JSON.stringify(state.data)) take(data, dropped);
    return !problem;
  }

  /* ---------- changes ---------- */
  /* Send one change and take its answer. Returns '' when it is saved, a text when
     it was refused, null when it was stale: then all is reloaded and said. */
  async function send(method, path, body){
    sent++;
    set({saving: true});
    const config = {method};
    if (body !== undefined) Object.assign(config, {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    let status = 0, data = null, problem = '';
    try {
      const reply = await fetch('/api/combos' + path, config);
      status = reply.status;
      data = await reply.json();
    } catch (error){ problem = (error && error.message) || String(error); }
    if (status === 409 && data && data.stale){
      const dropped = Object.keys(state.drafts).some(id => dirty(id) || state.drafts[id].name.trim());
      set({saving: false, drafts: {}, sheet: null, notice: ''});
      say(COMBO_STALE, true);
      await load(dropped, true);
      return null;
    }
    if (!problem && (status >= 400 || !data || data.ok === false || !Array.isArray(data.rows))) problem = (data && data.error) || 'not saved';
    set({saving: false});
    if (!problem) take(data);
    return problem;
  }
  function setDraft(id, change){ set({drafts: {...state.drafts, [id]: {...state.drafts[id], ...change}}}); }
  function dropDraft(id){
    const {[id]: _, ...drafts} = state.drafts;
    set({drafts});
  }
  /* Remember what a change replaced. The value to go back to is the server's own
     `previous`: right also after an edit made elsewhere. */
  function keepUndo(text, preset, shown){
    if (!state.data || state.data.preset !== preset) return;
    const items = [];
    for (const old of shown){
      const item = row(old.id);
      if (item && !same(old.value, item.value)) items.push({id: old.id, before: comboClone(item.previous || old.value), after: comboClone(item.value)});
    }
    set({undo: items.length ? {text, preset, items} : null});
  }
  /* Only while the rows still are what the change left behind. */
  function undoOpen(){
    const {undo, data} = state;
    return !!undo && !!data && data.preset === undo.preset && undo.items.every(item => row(item.id) && same(row(item.id).value, item.after));
  }
  async function undo(){
    if (state.saving || !undoOpen()) return false;
    while (state.undo){
      const {items, preset, text} = state.undo;
      const problem = await send('PUT', '/' + encodeURIComponent(items[0].id), {preset, value: items[0].before});
      if (problem === null) return false;
      if (problem){ say(`Not undone: ${problem}`, true); return false; }
      if (!state.undo) return false;                        /* another preset */
      set({undo: items.length > 1 ? {text, preset, items: items.slice(1)} : null});
      if (state.undo && !undoOpen()){                       /* saved elsewhere meanwhile: that edit wins */
        set({undo: null});
        say('Undo stopped: a row was changed elsewhere.', true);
        return false;
      }
    }
    say('Undone');
    return true;
  }

  /* ---------- the sheet of a row ---------- */
  function openRow(id){
    const item = row(id);
    if (!item || state.saving) return;
    set({sheet: {kind: 'row', id}, notice: '', undo: null,
      drafts: state.drafts[id] ? state.drafts : {...state.drafts, [id]: newDraft(item, state.data.preset)}});
  }
  /* Closed without Cancel: changes wait in the row, a typed name does not. */
  function close(){
    const {sheet} = state;
    if (!sheet) return;
    set({sheet: null});
    if (sheet.kind !== 'row' || !state.drafts[sheet.id]) return;
    if (dirty(sheet.id)) setDraft(sheet.id, {name: ''}); else dropDraft(sheet.id);
  }
  function discard(){
    const {sheet} = state;
    if (!sheet || state.saving) return;
    set({sheet: null});
    if (sheet.kind === 'row') dropDraft(sheet.id);
  }
  /* Edit the draft of the open row; `work` changes a copy of it. */
  function change(work){
    const {sheet} = state;
    if (!sheet || sheet.kind !== 'row' || state.saving) return;
    const value = comboClone(state.drafts[sheet.id].value);
    work(value);
    setDraft(sheet.id, {value, error: ''});
  }
  /* `step`: the _id of a floor step, or null for the start of the run. */
  function setPart(step, part, next){
    change(value => {
      const target = step === null ? value : value.steps.find(item => item._id === step);
      if (target) target[part] = next;
    });
  }
  const toggleDrone = (step, suit) => change(value => {
    const target = step === null ? value : value.steps.find(item => item._id === step);
    if (target) target.drones = comboToggleDrone(target.drones, suit, comboLimits(state.data).max_suits);
  });
  /* A typed number stays text until it is one; Save says what is wrong with it. */
  const typed = text => /^\s*\d+\s*$/.test(text) ? Number(text) : text;
  const setClicks = (step, text) => setPart(step, 'extra', {clicks: typed(text)});
  const stepClicks = (step, by, shown) => setPart(step, 'extra',
    {clicks: Math.max(0, Math.min(comboLimits(state.data).clicks_max, (Number(shown) || 0) + by))});
  const setFloor = (step, text) => change(value => { value.steps.find(item => item._id === step).from = typed(text); });
  const stepFloor = (step, by, shown) => setFloor(step, String(Math.max(1, Math.min(999, (Number(shown) || 0) + by))));
  /* A new floor change starts with the value that already holds there. */
  const addStep = part => change(value => {
    const from = comboAddFloor(value, part, state.data.now && state.data.now.floor, comboLimits(state.data).max_steps);
    if (from !== null) value.steps.push({from, [part]: comboResolve(value, from)[part], _id: ++comboIdSeq});
  });
  const removeStep = step => change(value => { value.steps = value.steps.filter(item => item._id !== step); });
  /* Take the default clicks over, starting from what they do today. */
  const ownClicks = () => change(value => {
    const {clicks, clicks_from: from} = comboDefaults(state.data);
    value.extra = {clicks: from <= 1 ? clicks : 0};
    if (from > 1 && clicks) value.steps.push({from, extra: {clicks}, _id: ++comboIdSeq});
  });
  const defaultClicks = () => change(value => {
    delete value.extra;
    value.steps = value.steps.filter(step => !comboHas(step, 'extra'));
  });
  function copyFrom(key){
    const {sheet} = state;
    const source = sheet && comboCopySources(state.data, sheet.id).find(item => item.key === key);
    if (source) change(value => {
      for (const part of Object.keys(value)) delete value[part];
      Object.assign(value, comboDraftFrom(source.value));
    });
  }
  function setName(name){ if (state.sheet && !state.saving) setDraft(state.sheet.id, {name, error: ''}); }

  /* The draft of the open row as the API takes it, or null (the sheet says why). */
  function built(){
    const {sheet} = state;
    if (!sheet || sheet.kind !== 'row' || state.saving) return null;
    const draft = state.drafts[sheet.id], result = comboBuildPayload(draft.value, comboLimits(state.data));
    if (result.ok) return {id: sheet.id, draft, value: result.value, label: row(sheet.id).label};
    setDraft(sheet.id, {error: result.error});
    return null;
  }
  /* Changes are refused while saving, so after a problem the draft is still there. */
  function refused(id, problem, what){
    if (problem === null) return true;
    if (!problem) return false;
    if (state.drafts[id]) setDraft(id, {error: problem});
    if (!state.sheet) say(`${what}: ${problem}`, true);
    return true;
  }
  /* What a change of one row leaves behind: no draft, no sheet, an Undo. */
  function finish(id, shown, preset, text, said){
    if (state.sheet && state.sheet.kind === 'row' && state.sheet.id === id) set({sheet: null});
    dropDraft(id);
    keepUndo(text, preset, shown);
    say(said);
    return true;
  }
  async function save(){
    const edit = built();
    if (!edit) return false;
    const shown = state.data.rows.filter(item => item.id === edit.id), {preset} = state.data;
    const problem = await send('PUT', '/' + encodeURIComponent(edit.id), {preset: edit.draft.preset, value: edit.value});
    if (refused(edit.id, problem, 'Not saved')) return false;
    return finish(edit.id, shown, preset, `${edit.label} saved.`, `${edit.label}: saved`);
  }
  async function reset(){
    const {sheet, data} = state;
    if (!sheet || sheet.kind !== 'row' || state.saving) return false;
    const item = row(sheet.id);
    const problem = await send('DELETE', '/' + encodeURIComponent(item.id), {preset: data.preset});
    if (refused(item.id, problem, 'Not reset')) return false;
    return finish(item.id, [item], data.preset, `${item.label} is back to the preset.`, `${item.label}: back to the preset`);
  }
  async function saveCombo(){
    const edit = built();
    if (!edit) return false;
    const name = edit.draft.name.trim(), wrong = comboNameProblem(name);
    if (wrong){ setDraft(edit.id, {error: wrong}); return false; }
    const problem = await send('PUT', '/saved/' + encodeURIComponent(name), {value: edit.value});
    if (refused(edit.id, problem, 'Not saved')) return false;
    if (state.drafts[edit.id]) setDraft(edit.id, {name: '', error: ''});
    say(`Saved combo: ${name}`);
    return true;
  }

  /* ---------- the defaults for all rows, the saved combos ---------- */
  function openDefaults(){
    if (!state.data || state.saving) return;
    const {clicks, clicks_from, vein_swap} = comboDefaults(state.data);
    set({notice: '', sheet: {kind: 'defaults', preset: state.data.preset, draft: {clicks, clicks_from, vein_swap}, error: ''}});
  }
  function openSaved(){ if (state.data && !state.saving) set({notice: '', sheet: {kind: 'saved', error: ''}}); }
  const setSheet = part => { if (state.sheet) set({sheet: {...state.sheet, ...part}}); };
  function editDefaults(field, value){
    const {sheet} = state;
    if (!sheet || sheet.kind !== 'defaults' || state.saving) return;
    setSheet({draft: {...sheet.draft, [field]: field === 'vein_swap' ? value : typed(String(value))}, error: ''});
  }
  async function saveDefaults(){
    const {sheet, data} = state;
    if (!sheet || sheet.kind !== 'defaults' || state.saving) return false;
    const {draft, preset} = sheet, max = comboLimits(data).clicks_max;
    const wrong = !Number.isInteger(draft.clicks) || draft.clicks < 0 || draft.clicks > max ? `Clicks must be a whole number from 0 to ${max}.`
      : !Number.isInteger(draft.clicks_from) || draft.clicks_from < 1 || draft.clicks_from > 999 ? COMBO_FLOOR_ERROR : '';
    if (wrong){ setSheet({error: wrong}); return false; }
    const problem = await send('PUT', '/defaults', {preset, value: draft});
    if (problem === null) return false;
    if (problem){
      if (state.sheet) setSheet({error: problem}); else say(`Not saved: ${problem}`, true);
      return false;
    }
    set({sheet: null});
    say(`Clicks: ${comboDefaultsText(draft)}. Past the last vein floor: ${comboBombName(draft.vein_swap, state.data)}`);
    return true;
  }
  async function deleteSaved(name){
    if (state.saving || !ask(`Delete the saved combo "${name}"?`)) return false;
    const problem = await send('DELETE', '/saved/' + encodeURIComponent(name));
    if (problem === null) return false;
    if (problem){
      if (state.sheet) setSheet({error: `Not deleted: ${problem}`}); else say(`Not deleted: ${problem}`, true);
      return false;
    }
    say(`Saved combo deleted: ${name}`);
    return true;
  }
  async function resetAll(){
    const {data} = state;
    if (!data || state.saving) return false;
    if (!ask(`Reset all four rows to preset ${data.preset}? Your bombs, drones, clicks and floor changes are replaced.`)) return false;
    const problem = await send('DELETE', '', {preset: data.preset});
    if (problem === null) return false;
    if (problem){
      if (state.sheet) setSheet({error: `Not reset: ${problem}`}); else say(`Not reset: ${problem}`, true);
      return false;
    }
    set({drafts: {}, sheet: null});
    keepUndo('All four rows were reset.', data.preset, data.rows);
    say('All rows reset to the preset');
    return true;
  }

  return {get: () => state, subscribe(listener){ listeners.add(listener); return () => listeners.delete(listener); },
    load: () => load(), hold(why){ holds.add(why); }, release(why){
      holds.delete(why);
      if (owed && !holds.size){ owed = false; load(); }
    },
    row, dirty, moved, undoOpen, undo, openRow, openDefaults, openSaved, close, discard,
    setPart, toggleDrone, setClicks, stepClicks, setFloor, stepFloor, addStep, removeStep, ownClicks, defaultClicks,
    copyFrom, setName, save, reset, saveCombo, editDefaults, saveDefaults, deleteSaved, resetAll};
}
