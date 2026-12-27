// Run with: node --test tests/test_dashboard_combos.cjs
// The Home "Bombs & drones" card: plain-English summaries, inherited step
// values, warnings, draft validation, the listbox markup and the save flow.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const source = readFileSync(join(__dirname, '../web/static/js/dashboard-combos.js'), 'utf8');
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

const BOMBS = [
  {id: 'plenty', label: 'Bomb of Plenty', icon: 'bomb_plenty'},
  {id: 'exp', label: 'Exp Bomb', icon: 'bomb_exp'},
  {id: 'mega', label: 'Megabomb', icon: 'bomb_mega'},
  {id: 'infinity', label: 'Infinity Bomb', icon: 'bomb_infinity'},
  {id: 'transmuter', label: 'Transmuter Bomb', icon: 'bomb_transmuter'},
  {id: 'veinmorph', label: 'Veinmorpher Bomb', icon: 'bomb_veinmorph'},
];
const SUITS = [
  {id: 'bombbear', label: 'Bomb Bear'}, {id: 'chain', label: 'Chain Bomber'},
  {id: 'midas', label: 'Midas'}, {id: 'frogger', label: 'Frogger'},
  {id: 'veinseeker', label: 'Veinseeker'}, {id: 'starburst', label: 'Starburst'},
  {id: 'elixir', label: 'Elixir'}, {id: 'void', label: 'Void'},
  {id: 'angler', label: 'Angler'}, {id: 'prism', label: 'Prism'},
  {id: 'minotaur', label: 'Minotaur'},
];
const row = (over = {}) => ({
  auto: 'plenty', pulse: 'transmuter', extra: {clicks: 0},
  drones: ['elixir', 'bombbear', 'void'], steps: [], ...over,
});
const clone = value => JSON.parse(JSON.stringify(value));
function payload(over = {}) {
  const otherBase = row();
  const otherValue = row({steps: [{from: 43, extra: {clicks: 4}}]});
  const veins = row({auto: 'veinmorph', drones: ['veinseeker', 'void', 'elixir']});
  const data = {
    ok: true, actuate: true, preset: 'deep', bombs: BOMBS, suits: SUITS,
    pulses: ['transmuter', 'off'], clicks_max: 12, max_suits: 3, max_steps: 8,
    rows: [
      {id: 'star', label: 'Star floor', value: row({drones: ['elixir', 'bombbear', 'starburst']}),
        preset_value: row({drones: ['elixir', 'bombbear', 'starburst']}), changed: false, previous: null},
      {id: 'target_ore', label: 'Target ore', value: row(), preset_value: row(), changed: false, previous: null},
      {id: 'target_veins', label: 'Target veins', value: veins, preset_value: clone(veins), changed: false, previous: null},
      {id: 'other', label: 'Everything else', value: otherValue, preset_value: otherBase, changed: true, previous: otherBase},
    ],
    saved: [{name: 'Saved one', value: row()}],
    now: {row: 'other', floor: 71, exact: true, auto: 'plenty', pulse: true, clicks: 4,
      backup: false, drones: ['elixir', 'bombbear', 'void'], suit_status: 'Elixir + Bomb Bear + Void',
      why: 'other row at floor 71'},
    vein_last_floor: 78, drone_pause_below: 55, switching: true,
  };
  return {...data, ...over};
}

function context(extra = {}) {
  const els = {'combo-top': {innerHTML: ''}, 'combo-rows': {innerHTML: ''}, 'combo-saved': {innerHTML: ''}};
  const ctx = {
    esc, console, setTimeout, clearTimeout,
    showToast() {}, confirm: () => true,
    document: {activeElement: null, getElementById: id => els[id] ?? null, querySelectorAll: () => []},
    fetch: () => Promise.reject(new Error('unexpected fetch')),
    ...extra,
  };
  vm.createContext(ctx);
  vm.runInContext(source, ctx);
  ctx.els = els;
  return ctx;
}
const value = (ctx, code) => vm.runInContext(code, ctx);

test('the collapsed summary is plain English, with the bomb icon name and the drones', () => {
  const ctx = context();
  const data = payload();
  ctx.data = data;
  ctx.value = row({steps: [{from: 43, extra: {clicks: 4}}]});
  assert.equal(value(ctx, 'comboSummary(value, data)'),
    'Plenty + Transmuter pulse, from 43 +4 clicks / Elixir, Bomb Bear, Void');
  ctx.value = row({drones: 'leave'});
  assert.match(value(ctx, 'comboSummary(value, data)'), /drones left as they are$/);
  ctx.value = row({auto: 'veinmorph', pulse: 'off', extra: {clicks: 5}, drones: ['veinseeker'],
    steps: [{from: 60, auto: 'exp', pulse: 'transmuter', drones: ['midas']}]});
  const text = value(ctx, 'comboSummary(value, data)');
  assert.match(text, /^Veinmorpher, pulse off, 5 clicks/);
  assert.match(text, /from 60 Exp, Transmuter pulse, Midas/);
  assert.match(text, /\/ Veinseeker$/);
  assert.equal(text.includes('veinmorph'), false);
  assert.doesNotMatch(text, /\bauto\b/);
});

test('a floor step resolves against the base and earlier steps', () => {
  const ctx = context();
  ctx.row = row({steps: [{from: 43, extra: {clicks: 4}, _id: 1}, {from: 60, auto: 'veinmorph', pulse: 'off', _id: 2}]});
  assert.equal(value(ctx, 'comboResolve(row, 42).extra.clicks'), 0);
  assert.equal(value(ctx, 'comboResolve(row, 43).extra.clicks'), 4);
  assert.equal(value(ctx, 'comboResolve(row, 60).auto'), 'veinmorph');
  assert.equal(value(ctx, 'comboResolve(row, 60).pulse'), 'off');
  assert.equal(value(ctx, 'comboResolve(row, 60).extra.clicks'), 4);
  const inherited = JSON.parse(value(ctx, 'JSON.stringify(comboInherited(row, {id: 2}))'));
  assert.deepEqual(inherited, {
    auto: 'plenty', pulse: 'transmuter', extra: {clicks: 4}, drones: ['elixir', 'bombbear', 'void'],
  });
  const first = JSON.parse(value(ctx, 'JSON.stringify(comboInherited(row, {id: 1}))'));
  assert.equal(first.auto, 'plenty');
  assert.equal(first.extra.clicks, 0);
  // Numeric ids that equal sorted indexes must not be mistaken for an index.
  ctx.row = row({steps: [{from: 43, auto: 'exp', _id: 1}, {from: 60, auto: 'mega', _id: 0}]});
  assert.equal(value(ctx, "comboInherited(row, {id: 1}).auto"), 'plenty');
  assert.equal(value(ctx, "comboInherited(row, {id: 0}).auto"), 'exp');
  assert.throws(() => value(ctx, 'comboInherited(row, 1)'), /pass \{id\}/);
});

test('the draft builds a strict payload in floor order and reports bad steps in plain words', () => {
  const ctx = context();
  ctx.opts = {bombs: BOMBS, suits: SUITS, clicks_max: 12, max_suits: 3, max_steps: 8};
  ctx.draft = row({steps: [{from: 60, extra: {clicks: 2}, _id: 9}, {from: 43, auto: 'exp', _id: 4}]});
  const built = JSON.parse(value(ctx, 'JSON.stringify(comboBuildPayload(draft, opts))'));
  assert.equal(built.ok, true);
  assert.deepEqual(built.value, row({steps: [{from: 43, auto: 'exp'}, {from: 60, extra: {clicks: 2}}]}));
  assert.equal(JSON.stringify(built.value).includes('_id'), false);

  const bad = [
    [row({steps: [{from: 43, _id: 1}]}), /Floor 43 changes nothing/],
    [row({steps: [{from: 43, auto: 'exp', _id: 1}, {from: 43, auto: 'exp', _id: 2}]}), /Floor 43 is used by two steps/],
    [row({extra: {clicks: 13}}), /Clicks: clicks must be a whole number from 0 to 12/],
    [row({drones: ['elixir', 'elixir']}), /each drone can be chosen once/],
    [row({drones: []}), /choose 1 to 3 drones/],
    [row({steps: [{from: 0, extra: {clicks: 1}}]}), /whole floor from 1 to 999/],
    [row({steps: Array.from({length: 9}, (_, i) => ({from: i + 1, auto: 'exp'}))}), /At most 8 floor steps/],
    [row({auto: 'nope'}), /Bomb: choose a bomb/],
    [row({steps: [{from: 43, auto: 'nope'}]}), /Floor 43 bomb: choose a bomb/],
  ];
  for (const [candidate, pattern] of bad) {
    ctx.draft = candidate;
    const reply = JSON.parse(value(ctx, 'JSON.stringify(comboBuildPayload(draft, opts))'));
    assert.equal(reply.ok, false, JSON.stringify(candidate));
    assert.match(reply.error, pattern);
  }
});

test('warnings word the vein floors and the drone pause is left to the card note', () => {
  const ctx = context();
  const warnings = (candidate, opts) => {
    ctx.candidate = candidate;
    ctx.opts = opts;
    return JSON.parse(value(ctx, 'JSON.stringify(comboWarnings(candidate, opts))'));
  };
  const veins = row({auto: 'veinmorph', drones: ['veinseeker', 'void']});
  assert.deepEqual(warnings(veins, {rowId: 'other', vein_last_floor: 78, drone_pause_below: 0}), [
    'Veinmorpher only works up to floor 78: this row uses it from floor 79.',
    'Veinseeker only works up to floor 78: this row wears it from floor 79.',
  ]);
  assert.deepEqual(warnings(row({auto: 'veinmorph', steps: [{from: 79, auto: 'plenty'}]}),
    {rowId: 'other', vein_last_floor: 78, drone_pause_below: 0}), []);
  assert.deepEqual(warnings(veins, {rowId: 'target_veins', vein_last_floor: 78, drone_pause_below: 0}), []);
  assert.deepEqual(warnings(row({auto: 'plenty'}), {rowId: 'other', vein_last_floor: null, drone_pause_below: 0}), []);
  assert.deepEqual(warnings(row(), {rowId: 'other', vein_last_floor: 78, drone_pause_below: 55}), []);
  assert.deepEqual(warnings(row({drones: 'leave', steps: [{from: 10, drones: ['elixir']}]}),
    {rowId: 'other', drone_pause_below: 55}), []);
});

test('copy sources, drone slots and listbox keys follow the contract', () => {
  const ctx = context();
  ctx.data = payload();
  const sources = JSON.parse(value(ctx, "JSON.stringify(comboCopySources(data, 'other'))"));
  assert.deepEqual(sources.map(item => item.key),
    ['row:star', 'row:target_ore', 'row:target_veins', 'saved:Saved one', 'previous']);
  assert.equal(sources.find(item => item.key === 'previous').label, 'Before the last change');
  assert.deepEqual(sources.find(item => item.key === 'row:star').value.drones,
    ['elixir', 'bombbear', 'starburst']);
  assert.deepEqual(JSON.parse(value(ctx, "JSON.stringify(comboSetDrone(['elixir','bombbear'], 0, 'void', 3))")),
    ['void', 'bombbear']);
  assert.deepEqual(JSON.parse(value(ctx, "JSON.stringify(comboSetDrone(['elixir','bombbear'], 1, 'elixir', 3))")),
    ['bombbear', 'elixir']);
  assert.deepEqual(JSON.parse(value(ctx, "JSON.stringify(comboSetDrone(['elixir'], 1, 'void', 3))")),
    ['elixir', 'void']);
  assert.deepEqual(JSON.parse(value(ctx, "JSON.stringify(comboSetDrone(['elixir','void'], 1, '', 3))")), ['elixir']);
  assert.equal(value(ctx, "comboSetDrone([], 0, '', 3)"), 'leave');
  assert.deepEqual(JSON.parse(value(ctx, 'JSON.stringify(comboListboxNext(1, "ArrowDown", 6))')),
    {index: 2, select: false, close: false});
  assert.equal(value(ctx, 'comboListboxNext(0, "ArrowUp", 6).index'), 5);
  assert.equal(value(ctx, 'comboListboxNext(2, "Home", 6).index'), 0);
  assert.equal(value(ctx, 'comboListboxNext(2, "End", 6).index'), 5);
  assert.equal(value(ctx, 'comboListboxNext(2, "Enter", 6).select'), true);
  assert.equal(value(ctx, 'comboListboxNext(2, "Escape", 6).close'), true);
});

test('the card renders four rows, the NOW badge, icons, steps and inherited values', () => {
  const ctx = context();
  value(ctx, `comboData=${JSON.stringify(payload())}; cboOpen.add('other');
    cboDrafts['other']=comboDraftFrom(comboData.rows.find(r => r.id === 'other').value); cboRender();`);
  const top = ctx.els['combo-top'].innerHTML;
  const rows = ctx.els['combo-rows'].innerHTML;
  const saved = ctx.els['combo-saved'].innerHTML;
  assert.match(top, /Drone swapping/);
  assert.match(top, /role="switch"[^>]*aria-checked="true"[^>]*data-act="switching"/);
  assert.match(top, /All drones are paused below floor 55\./);
  assert.match(top, /1 row changed from the preset/);
  assert.match(top, /Reset all/);
  assert.doesNotMatch(top, /Old rules in use/);
  assert.match(rows, /Star floor/);
  assert.match(rows, /Target ore/);
  assert.match(rows, /Target veins/);
  assert.match(rows, /Everything else/);
  assert.equal((rows.match(/class="cbo-badge-now"/g) || []).length, 1);
  assert.ok(rows.indexOf('Everything else') < rows.indexOf('cbo-badge-now'));
  assert.match(rows, /class="cbo-changed">changed/);
  assert.match(rows, /<img class="cbo-bomb-icon" src="\/static\/images\/game\/bomb_plenty\.png" alt="">/);
  assert.match(rows, /Plenty \+ Transmuter pulse, from 43 \+4 clicks \/ Elixir, Bomb Bear, Void/);
  assert.match(rows, /aria-haspopup="listbox" aria-expanded="false"/);
  assert.match(rows, /cbo-part-label">Bomb<\/div>/);
  assert.match(rows, /cbo-part cbo-part-line"><div class="cbo-part-label">Transmuter pulse<\/div>/);
  assert.match(rows, /cbo-part cbo-part-line"><div class="cbo-part-label">Clicks<\/div>/);
  assert.match(rows, /min="0" max="12"[^>]*value="4"/);
  assert.match(rows, /Leave as they are/);
  assert.match(rows, /Bomb <span class="cbo-step-same">- same: Plenty<\/span>/);
  assert.match(rows, /Transmuter pulse <span class="cbo-step-same">- same: on<\/span>/);
  assert.match(rows, /Drones <span class="cbo-step-same">- same: Elixir, Bomb Bear, Void<\/span>/);
  assert.match(rows, /Change at a floor/);
  assert.doesNotMatch(rows, /Inherited:/);
  assert.doesNotMatch(rows, /Drones are paused below/);
  assert.match(saved, /Saved combos \(1 of 20\)/);
  assert.match(saved, /Saved one/);
  assert.match(saved, /data-act="delete-saved"/);
  assert.ok(rows.indexOf('Copy from') < rows.indexOf('cbo-part-label">Bomb'));
  assert.ok(rows.indexOf('cbo-part-label">Drones') < rows.indexOf('cbo-steps'));
  assert.ok(rows.indexOf('cbo-steps') < rows.indexOf('cbo-actions'));
  assert.ok(rows.indexOf('cbo-actions') < rows.indexOf('cbo-save-combo'));
  assert.match(rows, /class="cbo-actions"/);
  assert.doesNotMatch(rows, /cbo-actions-dirty/);
  assert.match(rows, /data-act="save"[^>]*disabled/);
  value(ctx, "cboDrafts.other.auto = 'exp'; cboRender();");
  const dirtyRows = ctx.els['combo-rows'].innerHTML;
  assert.match(dirtyRows, /class="cbo-actions cbo-actions-dirty"/);
  assert.doesNotMatch(dirtyRows, /data-act="save"[^>]*disabled/);
  assert.doesNotMatch(dirtyRows, /data-act="cancel"[^>]*disabled/);
  value(ctx, "cboDrafts.other.auto = 'plenty'; cboRender();");

  value(ctx, 'comboData.now = null; cboRender();');
  assert.doesNotMatch(ctx.els['combo-rows'].innerHTML, /cbo-badge-now/);
  value(ctx, 'comboData.drone_pause_below = 0; cboRender();');
  assert.doesNotMatch(ctx.els['combo-top'].innerHTML, /All drones are paused/);
  value(ctx, 'comboData.actuate = false; cboRender();');
  assert.match(ctx.els['combo-top'].innerHTML, /Old rules in use/);
  const readOnly = ctx.els['combo-rows'].innerHTML;
  assert.match(readOnly, /data-act="save"[^>]*disabled/);
  assert.match(readOnly, /data-act="open-lb"[^>]*disabled/);
  assert.match(ctx.els['combo-saved'].innerHTML, /data-act="delete-saved"[^>]*disabled/);
});

test('the bomb listbox options come in the API order with icons and selected state', () => {
  const ctx = context();
  value(ctx, `comboData=${JSON.stringify(payload())};`);
  const options = JSON.parse(value(ctx, 'JSON.stringify(cboOptionList())'));
  assert.deepEqual(options.map(option => option.id), ['plenty', 'exp', 'mega', 'infinity', 'transmuter', 'veinmorph']);
  assert.deepEqual(options.map(option => option.icon),
    ['bomb_plenty', 'bomb_exp', 'bomb_mega', 'bomb_infinity', 'bomb_transmuter', 'bomb_veinmorph']);
  const html = value(ctx, "cboBombControl('other', 'base', 'plenty', false, 'auto-other')");
  assert.match(html, /aria-haspopup="listbox"/);
  assert.match(html, /aria-expanded="false"/);
  assert.match(html, /aria-label="Bomb: Plenty"/);
  assert.match(html, /src="\/static\/images\/game\/bomb_plenty\.png" alt=""/);
});

function actionHarness(replies, options = {}) {
  const els = {'combo-top': {innerHTML: ''}, 'combo-rows': {innerHTML: ''}, 'combo-saved': {innerHTML: ''}};
  const sent = [], toasts = [], prompts = [];
  const ctx = {
    esc, console, setTimeout, clearTimeout,
    showToast: (message, isError) => toasts.push([message, !!isError]),
    confirm: message => { prompts.push(message); return options.confirm !== false; },
    document: {activeElement: null, getElementById: id => els[id] ?? null, querySelectorAll: () => []},
    fetch: (url, config = {}) => {
      sent.push({url, method: config.method || 'GET', body: config.body ? JSON.parse(config.body) : null});
      const reply = replies.shift();
      if (!reply) return Promise.reject(new Error('no reply queued'));
      return Promise.resolve({status: reply.status, json: () => Promise.resolve(reply.data)});
    },
  };
  vm.createContext(ctx);
  vm.runInContext(source, ctx);
  ctx.els = els;
  vm.runInContext(`comboData=${JSON.stringify(payload())};
    cboOpen.add('other');
    cboDrafts['other']=comboDraftFrom(comboData.rows.find(r => r.id === 'other').value);`, ctx);
  return {ctx, els, sent, toasts, prompts};
}

test('Save sends only that row as a draft value, then clears the draft and shows the answer', async () => {
  const data = payload();
  const next = clone(data);
  next.rows[3].value.auto = 'exp';
  next.rows[3].changed = true;
  const h = actionHarness([{status: 200, data: next}]);
  vm.runInContext("cboDrafts.other.auto = 'exp';", h.ctx);
  const ok = await vm.runInContext("cboSaveRow('other')", h.ctx);
  assert.equal(ok, true);
  assert.equal(h.sent.length, 1);
  assert.equal(h.sent[0].method, 'PUT');
  assert.equal(h.sent[0].url, '/api/combos/other');
  assert.equal(h.sent[0].body.preset, 'deep');
  assert.equal(h.sent[0].body.value.auto, 'exp');
  assert.deepEqual(h.sent[0].body.value.steps, [{from: 43, extra: {clicks: 4}}]);
  assert.equal(JSON.stringify(h.sent[0].body).includes('_id'), false);
  assert.equal(vm.runInContext("comboDirty('other')", h.ctx), false);
  assert.match(h.toasts[0][0], /Everything else: saved/);
});

test('a 400 keeps the draft and shows the server text beside the row', async () => {
  const h = actionHarness([{status: 400, data: {ok: false, error: 'Floor 43 changes nothing: pick at least one part.'}}]);
  vm.runInContext("cboDrafts.other.auto = 'exp';", h.ctx);
  const ok = await vm.runInContext("cboSaveRow('other')", h.ctx);
  assert.equal(ok, false);
  assert.equal(vm.runInContext("comboDirty('other')", h.ctx), true);
  assert.equal(vm.runInContext("cboDrafts.other.auto", h.ctx), 'exp');
  assert.match(h.els['combo-rows'].innerHTML, /Floor 43 changes nothing: pick at least one part\./);
  assert.match(h.els['combo-rows'].innerHTML, /class="cbo-error" role="alert"/);
});

test('a stale 409 says the strategy changed, reloads and keeps no drafts', async () => {
  const fresh = payload({preset: 'farm'});
  const h = actionHarness([
    {status: 409, data: {ok: false, stale: true, error: "the active preset is 'farm', not 'deep'; reload the card"}},
    {status: 200, data: fresh},
  ]);
  vm.runInContext("cboDrafts.other.auto = 'exp';", h.ctx);
  const ok = await vm.runInContext("cboSaveRow('other')", h.ctx);
  assert.equal(ok, false);
  assert.equal(h.sent[0].method, 'PUT');
  assert.equal(h.sent[1].method, 'GET');
  assert.equal(h.sent[1].url, '/api/combos');
  assert.match(h.toasts[0][0], /strategy changed/i);
  assert.equal(h.toasts[0][1], true);
  assert.equal(vm.runInContext('comboData.preset', h.ctx), 'farm');
  assert.equal(vm.runInContext("comboDirty('other')", h.ctx), false);
  assert.equal(vm.runInContext("Object.keys(cboErrors).length", h.ctx), 0);
  assert.match(h.els['combo-top'].innerHTML,
    /The strategy preset changed to farm; unsaved edits were dropped\./);
});

test('a preset change drops drafts, errors, typed names, closes the list and says so', async () => {
  const fresh = payload({preset: 'leveling'});
  const cases = [
    ['save row', h => vm.runInContext("cboSaveRow('other')", h.ctx)],
    ['reset row', h => vm.runInContext("cboDeleteRow('other')", h.ctx)],
    ['reset all', h => vm.runInContext('cboDeleteAll()', h.ctx)],
    ['delete saved', h => vm.runInContext("cboDeleteSaved('Saved one')", h.ctx)],
    ['save combo', h => vm.runInContext("cboSaveCombo('other')", h.ctx)],
    ['refresh', h => vm.runInContext('cboReloadFresh()', h.ctx)],
  ];
  for (const [label, run] of cases) {
    const h = actionHarness([{status: 200, data: fresh}]);
    vm.runInContext(`cboDrafts.other.auto='exp';
      cboErrors.target_ore='old error';
      cboSavedNames.other='Typed name';
      cboListbox={button:{setAttribute(){}}, menu:{parentNode:{removeChild(){}}}};`, h.ctx);
    await run(h);
    assert.equal(vm.runInContext('comboData.preset', h.ctx), 'leveling', label);
    assert.equal(vm.runInContext("Object.keys(cboDrafts).filter(id => comboDirty(id)).length", h.ctx), 0, label);
    assert.equal(vm.runInContext('Object.keys(cboErrors).length', h.ctx), 0, label);
    assert.equal(vm.runInContext('Object.keys(cboSavedNames).length', h.ctx), 0, label);
    assert.equal(vm.runInContext('cboListbox', h.ctx), null, label);
    assert.match(h.els['combo-top'].innerHTML,
      /The strategy preset changed to leveling; unsaved edits were dropped\./, label);
  }
});

test('a preset change with nothing unsaved shows no notice', async () => {
  const h = actionHarness([{status: 200, data: payload({preset: 'leveling'})}]);
  await vm.runInContext('cboReloadFresh()', h.ctx);
  assert.equal(vm.runInContext('comboData.preset', h.ctx), 'leveling');
  assert.doesNotMatch(h.els['combo-top'].innerHTML, /strategy preset changed/);
  vm.runInContext(`cboSetData(${JSON.stringify(payload({preset: 'deep'}))});`, h.ctx);
  assert.equal(vm.runInContext('cboPresetNotice', h.ctx), '');
  vm.runInContext(`comboDraft('other').auto='exp';
    cboSetData(${JSON.stringify(payload({preset: 'leveling'}))});`, h.ctx);
  assert.match(vm.runInContext('cboPresetNotice', h.ctx), /changed to leveling/);
});

test('the same preset keeps drafts, errors and typed names and shows no notice', () => {
  const h = actionHarness([]);
  vm.runInContext(`cboDrafts.other.auto='exp';
    cboErrors.other='bad step';
    cboSavedNames.other='Typed name';`, h.ctx);
  const next = payload();
  next.now = {...next.now, floor: 90};
  vm.runInContext(`cboSetData(${JSON.stringify(next)});`, h.ctx);
  assert.equal(vm.runInContext("cboDrafts.other.auto", h.ctx), 'exp');
  assert.equal(vm.runInContext("cboErrors.other", h.ctx), 'bad step');
  assert.equal(vm.runInContext("cboSavedNames.other", h.ctx), 'Typed name');
  assert.doesNotMatch(h.els['combo-top'].innerHTML, /strategy preset changed/);
});

test('Save sends the preset the draft was made on, not a newer shown preset', async () => {
  const h = actionHarness([{status: 200, data: payload()}]);
  vm.runInContext(`cboDrafts.other.auto='exp';
    cboDraftPresets.other='oldpreset';
    comboData.preset='leveling';`, h.ctx);
  await vm.runInContext("cboSaveRow('other')", h.ctx);
  assert.equal(h.sent[0].body.preset, 'oldpreset');
});

const flush = () => new Promise(resolve => setImmediate(resolve));

function pendingHarness() {
  const els = {'combo-top': {innerHTML: ''}, 'combo-rows': {innerHTML: ''}, 'combo-saved': {innerHTML: ''}};
  const sent = [], toasts = [], pending = [];
  const ctx = {
    esc, console, setTimeout, clearTimeout,
    showToast: (message, isError) => toasts.push([message, !!isError]),
    confirm: () => true,
    document: {activeElement: null, getElementById: id => els[id] ?? null, querySelectorAll: () => []},
    fetch: (url, config = {}) => {
      sent.push({url, method: config.method || 'GET', body: config.body ? JSON.parse(config.body) : null});
      return new Promise(resolve => pending.push(resolve));
    },
  };
  vm.createContext(ctx);
  vm.runInContext(source, ctx);
  ctx.els = els;
  vm.runInContext(`comboData=${JSON.stringify(payload())};
    cboOpen.add('other');
    cboDrafts['other']=comboDraftFrom(comboData.rows.find(r => r.id === 'other').value);`, ctx);
  return {
    ctx, els, sent, toasts, pending,
    resolve(reply, at = 0) {
      const done = pending[at];
      assert.ok(done, `no pending fetch at ${at}`);
      done({status: reply.status, json: () => Promise.resolve(reply.data)});
    },
  };
}

test('a slow save keeps a newer edit and leaves it editable on success and failure', async () => {
  const h = pendingHarness();
  vm.runInContext("cboDrafts.other.auto='exp';", h.ctx);
  const saving = vm.runInContext("cboSaveRow('other')", h.ctx);
  await flush();
  assert.equal(h.sent.length, 1);
  assert.equal(vm.runInContext('cboSaving', h.ctx), 1);
  vm.runInContext("cboDrafts.other.auto='infinity'; cboRender();", h.ctx);
  assert.match(h.els['combo-rows'].innerHTML, /data-act="save"/);
  const data = payload();
  data.rows[3].value.auto = 'exp';
  data.rows[3].changed = true;
  h.resolve({status: 200, data});
  assert.equal(await saving, true);
  assert.equal(vm.runInContext("cboDrafts.other.auto", h.ctx), 'infinity');
  assert.equal(vm.runInContext("comboDirty('other')", h.ctx), true);
  assert.equal(vm.runInContext('cboSaving', h.ctx), 0);
  assert.match(h.els['combo-rows'].innerHTML, /data-act="save"/);

  const failed = pendingHarness();
  vm.runInContext("cboDrafts.other.auto='exp';", failed.ctx);
  const retry = vm.runInContext("cboSaveRow('other')", failed.ctx);
  await flush();
  vm.runInContext("cboDrafts.other.auto='infinity';", failed.ctx);
  failed.resolve({status: 400, data: {ok: false, error: 'Not saved'}});
  assert.equal(await retry, false);
  assert.equal(vm.runInContext("cboDrafts.other.auto", failed.ctx), 'infinity');
  assert.equal(vm.runInContext("comboDirty('other')", failed.ctx), true);
  assert.match(failed.els['combo-rows'].innerHTML, /Not saved/);
  assert.doesNotMatch(failed.els['combo-rows'].innerHTML, /data-act="save"[^>]*disabled/);
});

test('a slow row reset keeps an edit made while it was in flight, and clears without one', async () => {
  const h = pendingHarness();
  vm.runInContext("cboDrafts.other.auto='infinity';", h.ctx);
  const resetting = vm.runInContext("cboDeleteRow('other')", h.ctx);
  await flush();
  assert.equal(h.sent[0].method, 'DELETE');
  vm.runInContext("cboDrafts.other.auto='exp';", h.ctx);
  h.resolve({status: 200, data: payload()});
  assert.equal(await resetting, true);
  assert.equal(vm.runInContext("cboDrafts.other.auto", h.ctx), 'exp');
  assert.equal(vm.runInContext("comboDirty('other')", h.ctx), true);

  const clean = actionHarness([{status: 200, data: payload()}]);
  vm.runInContext("cboDrafts.other.auto='exp';", clean.ctx);
  assert.equal(await vm.runInContext("cboDeleteRow('other')", clean.ctx), true);
  assert.equal(vm.runInContext("comboDirty('other')", clean.ctx), false);
});

test('a slow Reset all keeps a newer edit made while it was in flight', async () => {
  const h = pendingHarness();
  vm.runInContext("cboDrafts.other.auto='infinity';", h.ctx);
  const resetting = vm.runInContext('cboDeleteAll()', h.ctx);
  await flush();
  assert.equal(h.sent[0].method, 'DELETE');
  vm.runInContext("cboDrafts.other.auto='exp';", h.ctx);
  h.resolve({status: 200, data: payload()});
  assert.equal(await resetting, true);
  assert.equal(vm.runInContext("cboDrafts.other.auto", h.ctx), 'exp');
  assert.equal(vm.runInContext("comboDirty('other')", h.ctx), true);
});

test('a slow saved-combo save keeps a newer typed name on success and failure', async () => {
  const h = pendingHarness();
  const input = {dataset: {act: 'combo-name', row: 'other'}, value: 'First'};
  h.ctx.document.querySelectorAll = sel => sel === '#card-combos [data-act]' ? [input] : [];
  const saving = vm.runInContext("cboSaveCombo('other')", h.ctx);
  await flush();
  assert.equal(h.sent[0].method, 'PUT');
  assert.equal(h.sent[0].url, '/api/combos/saved/First');
  input.value = 'Second';
  vm.runInContext("cboInput({target:{closest:()=>({dataset:{act:'combo-name',row:'other'}, value:'Second'})}});", h.ctx);
  const data = payload();
  data.saved.push({name: 'First', value: row()});
  h.resolve({status: 200, data});
  assert.equal(await saving, true);
  assert.equal(vm.runInContext("cboSavedNames.other", h.ctx), 'Second');
  assert.match(h.els['combo-rows'].innerHTML, /value="Second"[^>]*data-act="combo-name" data-row="other"/);

  const failed = pendingHarness();
  const field = {dataset: {act: 'combo-name', row: 'other'}, value: 'First'};
  failed.ctx.document.querySelectorAll = sel => sel === '#card-combos [data-act]' ? [field] : [];
  const retry = vm.runInContext("cboSaveCombo('other')", failed.ctx);
  await flush();
  field.value = 'Second';
  vm.runInContext("cboInput({target:{closest:()=>({dataset:{act:'combo-name',row:'other'}, value:'Second'})}});", failed.ctx);
  failed.resolve({status: 400, data: {ok: false, error: 'That name is taken.'}});
  assert.equal(await retry, false);
  assert.equal(vm.runInContext("cboSavedNames.other", failed.ctx), 'Second');
  assert.match(failed.els['combo-rows'].innerHTML, /value="Second"[^>]*data-act="combo-name" data-row="other"/);
  assert.match(failed.els['combo-rows'].innerHTML, /That name is taken\./);
});

test('a local invalid draft is not sent; Cancel brings the saved values back', async () => {
  const h = actionHarness([]);
  vm.runInContext("cboDrafts.other.steps.push({from: 43, _id: 99});", h.ctx);
  const ok = await vm.runInContext("cboSaveRow('other')", h.ctx);
  assert.equal(ok, false);
  assert.equal(h.sent.length, 0);
  assert.match(h.els['combo-rows'].innerHTML, /Floor 43 is used by two steps/);
  assert.equal(vm.runInContext("comboDirty('other')", h.ctx), true);
  vm.runInContext("cboClick({target:{closest:()=>({dataset:{act:'cancel',row:'other'}})}})", h.ctx);
  assert.equal(vm.runInContext("comboDirty('other')", h.ctx), false);
  assert.equal(vm.runInContext("cboDrafts.other.steps.length", h.ctx), 1);
});

test('Drone swapping writes drones.switching through /api/strategy/field', async () => {
  const h = actionHarness([{status: 200, data: {ok: true, active: 'deep', fields: []}}]);
  const ok = await vm.runInContext('cboToggleSwitching()', h.ctx);
  assert.equal(ok, true);
  assert.equal(h.sent.length, 1);
  assert.equal(h.sent[0].method, 'POST');
  assert.equal(h.sent[0].url, '/api/strategy/field');
  assert.deepEqual(h.sent[0].body, {preset: 'deep', key: 'drones.switching', value: false});
  assert.equal(vm.runInContext('comboData.switching', h.ctx), false);
  assert.match(h.toasts[0][0], /Drone swapping: Off/);
});

test('a saved combo is deleted only after the prompt, and a refresh keeps open rows open', async () => {
  const next = payload();
  next.saved = [];
  const h = actionHarness([{status: 200, data: next}]);
  await vm.runInContext("cboDeleteSaved('Saved one')", h.ctx);
  assert.equal(h.prompts.length, 1);
  assert.match(h.prompts[0], /Saved one/);
  assert.equal(h.sent[0].method, 'DELETE');
  assert.equal(h.sent[0].url, '/api/combos/saved/Saved%20one');
  assert.equal(h.sent[0].body, null);
  assert.match(h.toasts[0][0], /Saved combo deleted: Saved one/);

  const quiet = actionHarness([{status: 200, data: payload()}]);
  vm.runInContext("cboOpen.clear(); cboOpen.add('star'); cboRender();", quiet.ctx);
  assert.match(quiet.els['combo-rows'].innerHTML, /data-act="toggle" data-row="star"[^>]*aria-expanded="true"/);
  await vm.runInContext('loadCombos()', quiet.ctx);
  assert.match(quiet.els['combo-rows'].innerHTML, /data-row="star"[\s\S]*?aria-expanded="true"/);
});

test('a refresh does not draw while a field has focus, a draft is dirty or a finger is down', () => {
  const h = actionHarness([]);
  h.ctx.document.activeElement = {tagName: 'INPUT', closest: () => ({})};
  assert.equal(vm.runInContext('cboBusy()', h.ctx), true);
  h.ctx.document.activeElement = null;
  assert.equal(vm.runInContext('cboBusy()', h.ctx), false);
  vm.runInContext("cboDrafts.other.auto = 'exp';", h.ctx);
  assert.equal(vm.runInContext('cboBusy()', h.ctx), true);
  vm.runInContext("cboDrafts.other.auto = 'plenty'; cboPointerDown = true;", h.ctx);
  assert.equal(vm.runInContext('cboBusy()', h.ctx), true);
  vm.runInContext('cboPointerDown = false;', h.ctx);
  assert.equal(vm.runInContext('cboBusy()', h.ctx), false);
});

test('a changed refresh keeps focus and selection and an unchanged one draws nothing', async () => {
  const els = {'combo-top': {innerHTML: ''}, 'combo-rows': {innerHTML: ''}, 'combo-saved': {innerHTML: ''}};
  let focused = 0, selection = null;
  const active = {tagName: 'INPUT', type: 'text', dataset: {focus: 'combo-name-other'},
    selectionStart: 2, selectionEnd: 5};
  const next = {tagName: 'INPUT', type: 'text', dataset: {focus: 'combo-name-other'},
    focus: options => { focused += 1; assert.equal(options.preventScroll, true); }, setSelectionRange: (a, b) => { selection = [a, b]; }};
  const replies = [payload(), payload({now: {...payload().now, floor: 72}})];
  const ctx = {
    esc, console, setTimeout, clearTimeout, showToast() {}, confirm: () => true,
    document: {activeElement: active, getElementById: id => els[id] ?? null,
      querySelectorAll: sel => sel === '#card-combos [data-focus]' ? [next] : []},
    fetch: () => Promise.resolve({status: 200,
      json: () => Promise.resolve(clone(replies.shift()))}),
  };
  vm.createContext(ctx);
  vm.runInContext(source, ctx);
  vm.runInContext(`comboData=${JSON.stringify(payload())}; cboOpen.add('other');
    cboDrafts.other=comboDraftFrom(comboData.rows.find(r => r.id === 'other').value);`, ctx);
  ctx.__draws = 0;
  vm.runInContext(`const _cboRender = cboRender;
    cboRender = function(...args){ globalThis.__draws += 1; return _cboRender(...args); };`, ctx);
  await vm.runInContext('loadCombos()', ctx);
  assert.equal(ctx.__draws, 0);                 // identical answer: no redraw
  assert.equal(focused, 0);
  await vm.runInContext('loadCombos()', ctx);
  assert.equal(ctx.__draws, 1);                 // changed answer: one redraw
  assert.equal(focused, 1);
  assert.deepEqual(selection, [2, 5]);
  assert.match(els['combo-rows'].innerHTML, /cbo-badge-now/);
});

test('a typed saved-combo name survives refreshes until saved or the row is closed', async () => {
  const changed = payload();
  changed.now = {...changed.now, floor: 88};
  const h = actionHarness([{status: 200, data: changed}]);
  vm.runInContext("cboInput({target:{closest:()=>({dataset:{act:'combo-name',row:'other'}, value:'  My hold  '})}});", h.ctx);
  assert.equal(vm.runInContext('cboSavedNames.other', h.ctx), '  My hold  ');
  await vm.runInContext('loadCombos()', h.ctx);
  assert.match(h.els['combo-rows'].innerHTML, /value="  My hold  "[^>]*data-act="combo-name" data-row="other"/);
  // A local validation failure redraws and keeps the typed text.
  vm.runInContext("cboInput({target:{closest:()=>({dataset:{act:'combo-name',row:'other'}, value:'x'.repeat(41)})}});", h.ctx);
  const invalid = await vm.runInContext("cboSaveCombo('other')", h.ctx);
  assert.equal(invalid, false);
  assert.match(h.els['combo-rows'].innerHTML, new RegExp('value="' + 'x'.repeat(41) + '"'));
  // Closing the row clears the unsaved name.
  vm.runInContext("cboClick({target:{closest:()=>({dataset:{act:'toggle',row:'other'}})}});", h.ctx);
  assert.equal(vm.runInContext('cboSavedNames.other', h.ctx), undefined);
  assert.doesNotMatch(h.els['combo-rows'].innerHTML, /data-act="combo-name"/);
});

test('a failed load shows a plain error and the next refresh recovers', async () => {
  const replies = [
    {status: 500, data: {ok: false, error: 'Could not read the combo rows from the saved strategy. Retrying.'}},
    {status: 200, data: payload()},
  ];
  let fetches = 0;
  const ctx = context({fetch: () => {
    fetches += 1;
    const reply = replies.shift();
    return Promise.resolve({status: reply.status, json: () => Promise.resolve(reply.data)});
  }});
  const first = await vm.runInContext('loadCombos()', ctx);
  assert.equal(first, false);
  assert.match(ctx.els['combo-top'].innerHTML, /role="alert"/);
  assert.match(ctx.els['combo-top'].innerHTML, /Could not read the combo rows from the saved strategy/);
  const second = await vm.runInContext('loadCombos()', ctx);
  assert.equal(second, true);
  assert.equal(fetches, 2);
  assert.doesNotMatch(ctx.els['combo-top'].innerHTML, /role="alert"/);
  assert.match(ctx.els['combo-rows'].innerHTML, /Star floor/);
});

test('a non-JSON load failure shows the fallback and still retries', async () => {
  const ctx = context({fetch: () => Promise.resolve({status: 502,
    json: () => Promise.reject(new SyntaxError('bad gateway'))})});
  const result = await vm.runInContext('loadCombos()', ctx);
  assert.equal(result, false);
  assert.match(ctx.els['combo-top'].innerHTML, /Could not load the Bombs &amp; drones card\. Retrying\./);
});

test('Reset all asks first, sends the preset once and clears the drafts', async () => {
  const data = payload();
  const next = payload({rows: data.rows.map(item => ({...item, value: clone(item.preset_value), changed: false}))});
  const h = actionHarness([{status: 200, data: next}]);
  vm.runInContext("cboDrafts.other.auto = 'exp';", h.ctx);
  await vm.runInContext('cboDeleteAll()', h.ctx);
  assert.equal(h.prompts.length, 1);
  assert.match(h.prompts[0], /Reset all four rows/);
  assert.equal(h.sent.length, 1);
  assert.equal(h.sent[0].method, 'DELETE');
  assert.equal(h.sent[0].url, '/api/combos');
  assert.deepEqual(h.sent[0].body, {preset: 'deep'});
  assert.equal(vm.runInContext("comboDirty('other')", h.ctx), false);
  assert.match(h.els['combo-top'].innerHTML, /Drone swapping/);
  assert.doesNotMatch(h.els['combo-top'].innerHTML, /Reset all/);

  const no = actionHarness([], {confirm: false});
  await vm.runInContext('cboDeleteAll()', no.ctx);
  assert.equal(no.sent.length, 0);
  assert.equal(no.prompts.length, 1);
});

test('Drone swapping sends the server preset in the confirm retry and stops on Cancel', async () => {
  const need = {ok: false, needs_confirm: true, error: 'This would start prestige on floor 43.', preset: 'deep', rule: 'level', at_level: 10};
  const h = actionHarness([
    {status: 409, data: need},
    {status: 200, data: {ok: true, active: 'deep', fields: []}},
  ]);
  const ok = await vm.runInContext('cboToggleSwitching()', h.ctx);
  assert.equal(ok, true);
  assert.equal(h.prompts.length, 1);
  assert.equal(h.sent.length, 2);
  assert.equal(h.sent[1].body.confirm, true);
  assert.equal(h.sent[1].body.preset, 'deep');
  assert.deepEqual(h.sent[1].body.expect, {preset: 'deep', rule: 'level', at_level: 10});
  assert.equal(vm.runInContext('comboData.switching', h.ctx), false);

  const no = actionHarness([{status: 409, data: need}], {confirm: false});
  const stopped = await vm.runInContext('cboToggleSwitching()', no.ctx);
  assert.equal(stopped, false);
  assert.equal(no.sent.length, 1);
  assert.equal(vm.runInContext('comboData.switching', no.ctx), true);
  assert.equal(vm.runInContext('cboSwitchBusy', no.ctx), false);
});

test('a new step starts at the current floor or just above the highest step', () => {
  const ctx = context();
  assert.equal(value(ctx, 'comboNewStepFloor([], 71)'), 71);
  assert.equal(value(ctx, 'comboNewStepFloor([{from: 43}], 71)'), 71);
  assert.equal(value(ctx, 'comboNewStepFloor([{from: 71}], 71)'), 72);
  assert.equal(value(ctx, 'comboNewStepFloor([{from: 71}, {from: 80}], 71)'), 81);
  assert.equal(value(ctx, 'comboNewStepFloor([{from: 43}], null)'), 44);
  const h = actionHarness([]);
  vm.runInContext("cboClick({target:{closest:()=>({dataset:{act:'add-step',row:'other'}})}})", h.ctx);
  assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify(cboDrafts.other.steps.map(s => s.from))', h.ctx)), [43, 71]);
});

test('a saved combo name is trimmed, capped at 40 and URL-encoded with a slash', async () => {
  const data = payload();
  const next = clone(data);
  next.saved.push({name: 'My / combo', value: row()});
  const h = actionHarness([{status: 200, data: next}]);
  const input = {dataset: {act: 'combo-name', row: 'other'}, value: '  My / combo  '};
  h.ctx.document.querySelectorAll = sel => sel === '#card-combos [data-act]' ? [input] : [];
  const ok = await vm.runInContext("cboSaveCombo('other')", h.ctx);
  assert.equal(ok, true);
  assert.equal(h.sent.length, 1);
  assert.equal(h.sent[0].method, 'PUT');
  assert.equal(h.sent[0].url, '/api/combos/saved/My%20%2F%20combo');
  assert.deepEqual(Object.keys(h.sent[0].body), ['value']);
  assert.equal(input.value, '');

  for (const [name, pattern] of [
    ['   ', /Enter a name for the saved combo/],
    ['x'.repeat(41), /at most 40 characters/],
    ['/lead', /start or end with/],
    ['trail/', /start or end with/],
    ['/', /start or end with/],
  ]) {
    const bad = actionHarness([]);
    const field = {dataset: {act: 'combo-name', row: 'other'}, value: name};
    bad.ctx.document.querySelectorAll = sel => sel === '#card-combos [data-act]' ? [field] : [];
    const result = await vm.runInContext("cboSaveCombo('other')", bad.ctx);
    assert.equal(result, false);
    assert.equal(bad.sent.length, 0);
    assert.match(bad.els['combo-rows'].innerHTML, pattern);
  }
});

test('the sticky Save bar only shows when it would cover no control', () => {
  const ctx = context();
  const bar = '{left:0,right:300,top:1200,bottom:1260,height:60}';
  assert.equal(value(ctx, `comboStickyFree(${bar}, [{left:10,right:290,top:700,bottom:750,height:50}], 772)`), false);
  assert.equal(value(ctx, `comboStickyFree(${bar}, [{left:10,right:290,top:600,bottom:640,height:40}], 772)`), true);
  assert.equal(value(ctx, `comboStickyFree(${bar}, [{left:10,right:290,top:800,bottom:840,height:40}], 772)`), true);
  assert.equal(value(ctx, 'comboStickyFree({left:0,right:300,top:700,bottom:760,height:60}, [], 772)'), false);
  assert.equal(value(ctx, 'comboStickyFree(null, [], 772)'), false);
});

test('bomb and suit labels, icons and lists come from the API payload only', () => {
  const ctx = context();
  ctx.data = payload();
  assert.equal(value(ctx, 'comboBombs(data).length'), BOMBS.length);
  assert.equal(value(ctx, 'comboSuits(data).length'), SUITS.length);
  assert.equal(value(ctx, 'comboBombs({}).length'), 0);
  assert.equal(value(ctx, 'comboSuits({}).length'), 0);
  assert.equal(value(ctx, 'comboBombName("plenty", data)'), 'Plenty');
  assert.equal(value(ctx, 'comboSuitName("chain", data)'), 'Chain Bomber');
  assert.equal(value(ctx, 'comboBombIcon("veinmorph", data)'), 'bomb_veinmorph');
  assert.equal(value(ctx, 'comboBombName("plenty", {})'), 'plenty');
  assert.equal(value(ctx, 'comboSuitName("elixir", {})'), 'elixir');
  assert.equal(value(ctx, 'comboBombIcon("plenty", {})'), '');
  for (const name of ['COMBO_DEFAULT_BOMBS', 'COMBO_DEFAULT_SUITS', 'COMBO_SUIT_NAMES', 'COMBO_BOMB_SHORT']) {
    assert.equal(source.includes(name), false, name);
  }
});

test('the template and stylesheet place the card and keep phone touch targets', () => {
  const html = readFileSync(join(__dirname, '../web/templates/index.html'), 'utf8');
  const css = readFileSync(join(__dirname, '../web/static/css/dashboard.css'), 'utf8');
  assert.match(html, /id="card-combos"[\s\S]*Bombs &amp; drones/);
  assert.match(html, /<script src="\/static\/js\/dashboard-combos\.js\?v=\{\{ v \}\}"><\/script>/);
  assert.ok(html.indexOf('id="card-strat"') < html.indexOf('id="card-combos"'));
  assert.ok(html.indexOf('id="card-combos"') < html.indexOf('id="card-run"'));
  assert.match(css, /\.cbo-lb-opt\{[^}]*min-height:44px/);
  assert.match(css, /\.cbo-lb-btn\{[^}]*min-height:44px/);
  assert.match(css, /#card-combos \.switch\{[^}]*height:44px/);
  assert.match(css, /#card-combos \.btn\{min-height:44px\}/);
  assert.match(css, /\.cbo-saved-block \.btn/);
  assert.match(css, /\.cbo-head\{[^}]*min-height:58px/);
  assert.match(css, /\.cbo-field select,\.cbo-field input\{[^}]*min-height:44px/);
  assert.match(css, /\.cbo-actions\.cbo-actions-dirty\.cbo-actions-stuck\{position:sticky;z-index:5/);
  assert.doesNotMatch(css, /[äöüß]/i);
});
