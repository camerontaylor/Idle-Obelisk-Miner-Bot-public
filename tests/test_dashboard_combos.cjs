// Run with: node --test tests/test_dashboard_combos.cjs
// The Home "Bombs & drones" card: row summaries, what is in force now, floor
// changes per setting, warnings, draft validation and the save and undo flow.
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
/* As the API sends them: an icon only for a suit whose file exists. */
const SUITS = [
  {id: 'bombbear', label: 'Bomb Bear', icon: 'suit_bombbear'}, {id: 'chain', label: 'Chain Bomber', icon: 'suit_chain'},
  {id: 'midas', label: 'Midas', icon: 'suit_midas'}, {id: 'frogger', label: 'Frogger', icon: 'suit_frogger'},
  {id: 'veinseeker', label: 'Veinseeker', icon: 'suit_veinseeker'}, {id: 'starburst', label: 'Starburst', icon: 'suit_starburst'},
  {id: 'elixir', label: 'Elixir', icon: 'suit_elixir'}, {id: 'void', label: 'Void', icon: 'suit_void'},
  {id: 'angler', label: 'Angler', icon: ''}, {id: 'prism', label: 'Prism', icon: ''},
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
    defaults: {clicks: 4, clicks_from: 43, vein_swap: 'plenty'},
    defaults_repo: {clicks: 4, clicks_from: 43, vein_swap: 'plenty'},
    vein_swaps: ['plenty', 'exp', 'mega', 'infinity', 'transmuter'],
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

test('the row summary is one short line, without the drones and without clicks that never go out', () => {
  const ctx = context();
  ctx.data = payload();
  const summary = candidate => { ctx.value = candidate; return value(ctx, 'comboSummary(value, data)'); };
  assert.equal(summary(row({steps: [{from: 43, extra: {clicks: 4}}]})), 'Plenty \u00b7 pulse \u00b7 4 clicks from floor 43');
  assert.equal(summary(row({extra: {clicks: 1}})), 'Plenty \u00b7 pulse \u00b7 1 click');
  assert.equal(summary(row({auto: 'veinmorph', pulse: 'off', extra: {clicks: 5}})), 'Veinmorpher \u00b7 no pulse');
  assert.equal(summary(row({steps: [{from: 60, auto: 'exp', drones: ['midas', 'void']}, {from: 80, drones: 'leave'}]})),
    'Plenty \u00b7 Exp from floor 60 \u00b7 pulse \u00b7 Midas, Void from floor 60 \u00b7 drones left as they are from floor 80');
});

test('the row in use says what is in force, names other drones and shows a backup bomb', () => {
  const ctx = context();
  const now = over => {
    ctx.data = payload();
    ctx.data.now = over === null ? null : {...ctx.data.now, ...over};
    return JSON.parse(value(ctx, 'JSON.stringify(comboNowText(data))'));
  };
  assert.deepEqual(now({}), {text: 'Floor 71: Plenty \u00b7 pulse \u00b7 4 clicks', backup: false});
  assert.match(now({drones: ['chain']}).text, /4 clicks \u00b7 Chain Bomber$/);
  assert.match(now({exact: false}).text, /^Floor 71 \(not sure\): /);
  assert.deepEqual(now({auto: 'exp', pulse: false, clicks: 4, backup: true, why: 'the Bomb of Plenty is empty'}),
    {text: 'Floor 71: Exp \u00b7 no pulse', backup: 'the Bomb of Plenty is empty'});
  assert.equal(now({auto: null, why: 'Paused: keeping what is applied'}).text, 'Paused: keeping what is applied');
  assert.equal(now(null), null);

  const data = payload();
  data.now = {...data.now, row: null, why: 'Prestige: Bomb of Plenty (forced)'};
  value(ctx, `comboData=${JSON.stringify(data)}; cboRender();`);
  assert.match(ctx.els['combo-top'].innerHTML, /Now: Prestige: Bomb of Plenty \(forced\)/);
  assert.doesNotMatch(ctx.els['combo-rows'].innerHTML, /cbo-badge-now/);
});

test('each part resolves to its highest floor step not above the floor', () => {
  const ctx = context();
  ctx.row = row({steps: [{from: 43, extra: {clicks: 4}, _id: 1}, {from: 60, auto: 'veinmorph', pulse: 'off', _id: 2}]});
  assert.equal(value(ctx, 'comboResolve(row, 42).extra.clicks'), 0);
  assert.equal(value(ctx, 'comboResolve(row, 43).extra.clicks'), 4);
  assert.equal(value(ctx, 'comboResolve(row, 60).auto'), 'veinmorph');
  assert.equal(value(ctx, 'comboResolve(row, 60).pulse'), 'off');
  assert.equal(value(ctx, 'comboResolve(row, 60).extra.clicks'), 4);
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
    [row({steps: [{from: 43, auto: 'exp', _id: 1}, {from: 43, auto: 'mega', _id: 2}]}), /Bomb: floor 43 is set twice/],
    [row({extra: {clicks: 13}}), /Clicks: clicks must be a whole number from 0 to 12/],
    [row({drones: ['elixir', 'elixir']}), /each drone can be chosen once/],
    [row({drones: []}), /choose 1 to 3 drones/],
    [row({steps: [{from: 0, extra: {clicks: 1}}]}), /whole floor from 1 to 999/],
    [row({steps: Array.from({length: 9}, (_, i) => ({from: i + 1, auto: 'exp'}))}), /no more than 8 different floors/],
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

test('a draft lists one part per floor step and saves them as one step per floor again', () => {
  const ctx = context();
  ctx.opts = {bombs: BOMBS, suits: SUITS, clicks_max: 12, max_suits: 3, max_steps: 8};
  ctx.stored = row({steps: [{from: 43, auto: 'exp', extra: {clicks: 4}}, {from: 90, auto: 'mega', drones: ['void']}]});
  const draft = JSON.parse(value(ctx, 'JSON.stringify(comboDraftFrom(stored))'));
  assert.deepEqual(draft.steps.map(({_id, ...step}) => step),
    [{from: 43, auto: 'exp'}, {from: 43, extra: {clicks: 4}}, {from: 90, auto: 'mega'}, {from: 90, drones: ['void']}]);
  assert.equal(new Set(draft.steps.map(step => step._id)).size, 4);
  const built = JSON.parse(value(ctx, 'JSON.stringify(comboBuildPayload(comboDraftFrom(stored), opts))'));
  assert.deepEqual(built.value, ctx.stored);
  // Eight floors with every part each are still eight steps.
  ctx.stored = row({steps: Array.from({length: 8}, (_, i) => ({from: i + 1, auto: 'exp', pulse: 'off', extra: {clicks: 1}, drones: 'leave'}))});
  assert.equal(value(ctx, 'comboBuildPayload(comboDraftFrom(stored), opts).ok'), true);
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
  // Settings the bot's fixed rules switch off.
  assert.deepEqual(warnings(row({steps: [{from: 60, auto: 'transmuter'}]}), {rowId: 'other'}),
    ['No pulse from floor 60: it stops while the Transmuter is the auto-fire bomb.']);
  assert.deepEqual(warnings(row({pulse: 'off', extra: {clicks: 4}}), {rowId: 'other'}),
    ['No clicks: they only go out while the pulse is on.']);
});

test('copy sources come in order and a tap puts a drone on or takes it off', () => {
  const ctx = context();
  ctx.data = payload();
  const sources = JSON.parse(value(ctx, "JSON.stringify(comboCopySources(data, 'other'))"));
  assert.deepEqual(sources.map(item => item.key),
    ['row:star', 'row:target_ore', 'row:target_veins', 'saved:Saved one', 'previous']);
  assert.equal(sources.find(item => item.key === 'previous').label, 'Before the last change');
  assert.deepEqual(sources.find(item => item.key === 'row:star').value.drones,
    ['elixir', 'bombbear', 'starburst']);
  const toggle = (drones, suit) => {
    ctx.drones = drones;
    return JSON.parse(value(ctx, `JSON.stringify(comboToggleDrone(drones, '${suit}', 3))`));
  };
  assert.deepEqual(toggle(['elixir', 'void'], 'chain'), ['elixir', 'void', 'chain']);
  assert.deepEqual(toggle(['elixir', 'void', 'chain'], 'void'), ['elixir', 'chain']);
  assert.deepEqual(toggle(['elixir', 'void', 'chain'], 'midas'), ['elixir', 'void', 'chain']);
  assert.equal(toggle(['elixir'], 'elixir'), 'leave');
  assert.deepEqual(toggle('leave', 'elixir'), ['elixir']);
});

test('the card renders four rows, what is in use, and every setting with its own floor changes', () => {
  const ctx = context();
  value(ctx, `comboData=${JSON.stringify(payload())}; cboRender();`);
  const top = () => ctx.els['combo-top'].innerHTML, rows = () => ctx.els['combo-rows'].innerHTML;
  const saved = () => ctx.els['combo-saved'].innerHTML;
  assert.match(top(), /role="switch"[^>]*aria-checked="true"[^>]*data-act="switching"/);
  assert.match(top(), /All drones pause below floor 55\./);
  assert.doesNotMatch(top(), /Reset all|Old rules in use/);
  const names = ['Star floor', 'Target ore', 'Target veins', 'Everything else'].map(name => rows().indexOf(name));
  assert.deepEqual(names, [...names].sort((a, b) => a - b));
  assert.ok(names[0] >= 0);
  assert.equal((rows().match(/class="cbo-badge-now"/g) || []).length, 1);
  assert.ok(names[3] < rows().indexOf('cbo-badge-now'));
  assert.match(rows(), /class="cbo-pill"><img class="cbo-suit-icon" src="\/static\/images\/game\/suit_starburst\.png" alt="">Starburst<\/span>/);
  assert.match(rows(), /class="cbo-now">Floor 71: /);
  assert.match(rows(), /<img class="cbo-bomb-icon" src="\/static\/images\/game\/bomb_plenty\.png" alt="">/);
  // Saved combos and the reset are folded away until asked for.
  assert.match(saved(), /Saved combos \(1\), reset all/);
  assert.doesNotMatch(saved(), /data-act="reset-all"|data-act="delete-saved"/);
  value(ctx, "cboMore.add('card'); cboRender();");
  assert.match(saved(), /Saved one[\s\S]*Elixir, Bomb Bear, Void[\s\S]*data-act="delete-saved"[\s\S]*data-act="reset-all"/);

  value(ctx, "cboOpen.add('other'); cboRender();");
  const parts = ['auto', 'pulse', 'extra', 'drones'].map(part => rows().indexOf(`" data-part="${part}">`));
  assert.ok(parts[0] > 0);
  assert.deepEqual(parts, [...parts].sort((a, b) => a - b));
  // The 4 clicks from floor 43 stand under Clicks, before Drones.
  const change = rows().indexOf('class="cbo-floor-change');
  assert.ok(change > parts[2] && change < parts[3]);
  assert.equal(rows().split('class="cbo-floor-change').length, 2);
  assert.match(rows().slice(change), /value="43"[\s\S]*?min="0" max="12"[^>]*value="4"/);
  assert.equal((rows().match(/data-act="add-step"/g) || []).length, 4);
  // Nothing to save: no Save, no Discard.
  assert.doesNotMatch(rows(), /data-act="save"|data-act="cancel"/);
  value(ctx, "cboDrafts.other.auto = 'exp'; cboRender();");
  assert.match(rows(), /data-act="cancel"[\s\S]*data-act="save"/);
  assert.match(rows(), /data-row="other" data-dirty="1"/);
  value(ctx, "cboDrafts.other.auto = 'plenty'; cboRender();");

  value(ctx, 'comboData.now = null; comboData.drone_pause_below = 0; comboData.switching = false; cboRender();');
  assert.doesNotMatch(rows(), /cbo-badge-now/);
  assert.doesNotMatch(top(), /All drones pause/);
  assert.match(top(), /Off: the drones below are not put on\./);
  value(ctx, 'comboData.actuate = false; cboRender();');
  assert.match(top(), /Old rules in use/);
  for (const act of ['bomb', 'drone', 'pulse', 'clicks-plus', 'floor', 'add-step', 'copy']) {
    assert.doesNotMatch(rows(), new RegExp(`data-act="${act}"(?![^>]*disabled)`), act);
  }
  assert.match(saved(), /data-act="delete-saved"[^>]*disabled/);
  assert.match(saved(), /data-act="reset-all"[^>]*disabled/);
});

test('bombs are radio tiles in the API order with icons; drones are checkboxes that stop at the limit', () => {
  const ctx = context();
  value(ctx, `comboData=${JSON.stringify(payload())};`);
  const bombs = value(ctx, "cboBombControl('other', 'base', 'mega', false, 'auto-other-base')");
  assert.match(bombs, /role="radiogroup" aria-label="Bomb"/);
  assert.deepEqual([...bombs.matchAll(/value="(\w+)"/g)].map(match => match[1]),
    ['plenty', 'exp', 'mega', 'infinity', 'transmuter', 'veinmorph']);
  assert.deepEqual([...bombs.matchAll(/game\/(\w+)\.png/g)].map(match => match[1]), BOMBS.map(bomb => bomb.icon));
  assert.deepEqual([...bombs.matchAll(/value="(\w+)"[^>]* checked/g)].map(match => match[1]), ['mega']);
  const drones = list => {
    ctx.list = list;
    const html = value(ctx, "cboDronesControl('other', 'base', list, false, 'drones-other-base')");
    const pick = flag => [...html.matchAll(new RegExp(`value="(\\w+)"[^>]* ${flag}`, 'g'))].map(match => match[1]);
    return {html, checked: pick('checked'), disabled: pick('disabled')};
  };
  const full = drones(['elixir', 'void', 'chain']);
  assert.deepEqual(full.checked, ['chain', 'elixir', 'void']);
  assert.equal(full.disabled.length, SUITS.length - 3);
  assert.equal(full.disabled.includes('void'), false);
  assert.match(full.html, /3 of 3 picked\. Tap one to take it off\./);
  assert.equal(drones(['elixir']).disabled.length, 0);
  assert.match(drones('leave').html, /None picked: the suits stay as they are\./);
  // Every chip keeps its name; the icon is drawn only where the API names one.
  assert.match(full.html, /<img class="cbo-suit-icon" src="\/static\/images\/game\/suit_void\.png" alt="">\s*<span>Void<\/span>/);
  assert.equal((full.html.match(/class="cbo-suit-icon"/g) || []).length, 8);
  for (const name of ['Angler', 'Prism', 'Minotaur']) assert.match(full.html, new RegExp(`disabled>\\s*<span>${name}</span>`));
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
    cboOpen.add('other'); cboMore.add('other');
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

test('a preset change drops drafts, errors, typed names and says so', async () => {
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
      cboSavedNames.other='Typed name';`, h.ctx);
    await run(h);
    assert.equal(vm.runInContext('comboData.preset', h.ctx), 'leveling', label);
    assert.equal(vm.runInContext("Object.keys(cboDrafts).filter(id => comboDirty(id)).length", h.ctx), 0, label);
    assert.equal(vm.runInContext('Object.keys(cboErrors).length', h.ctx), 0, label);
    assert.equal(vm.runInContext('Object.keys(cboSavedNames).length', h.ctx), 0, label);
    assert.doesNotMatch(h.els['combo-rows'].innerHTML, /data-act="undo"/, label);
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
    cboOpen.add('other'); cboMore.add('other');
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
  vm.runInContext("cboDrafts.other.steps.push({from: 43, extra: {clicks: 2}, _id: 99});", h.ctx);
  const ok = await vm.runInContext("cboSaveRow('other')", h.ctx);
  assert.equal(ok, false);
  assert.equal(h.sent.length, 0);
  assert.match(h.els['combo-rows'].innerHTML, /Clicks: floor 43 is set twice/);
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

test('a refresh waits for a focused field and a finger, but not for an unsaved draft', () => {
  const h = actionHarness([]);
  h.ctx.document.activeElement = {tagName: 'INPUT', closest: () => ({})};
  assert.equal(vm.runInContext('cboBusy()', h.ctx), true);
  h.ctx.document.activeElement = null;
  assert.equal(vm.runInContext('cboBusy()', h.ctx), false);
  vm.runInContext("cboDrafts.other.auto = 'exp';", h.ctx);
  assert.equal(vm.runInContext('cboBusy()', h.ctx), false);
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
  vm.runInContext(`comboData=${JSON.stringify(payload())}; cboOpen.add('other'); cboMore.add('other');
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
  assert.match(h.els['combo-saved'].innerHTML, /All four rows were reset\.[\s\S]*data-act="undo"/);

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
  vm.runInContext("cboClick({target:{closest:()=>({dataset:{act:'add-step',row:'other',part:'extra'}})}})", h.ctx);
  vm.runInContext("cboClick({target:{closest:()=>({dataset:{act:'add-step',row:'other',part:'auto'}})}})", h.ctx);
  // A new floor change starts with the value that already holds there.
  assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify(cboDrafts.other.steps.map(({_id, ...s}) => s))', h.ctx)),
    [{from: 43, extra: {clicks: 4}}, {from: 71, extra: {clicks: 4}}, {from: 71, auto: 'plenty'}]);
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

test('Undo after two quick saves goes back to the first one, not past it', async () => {
  const h = pendingHarness();
  const answer = (auto, previous) => {
    const data = payload();
    data.rows[3].value.auto = auto;
    data.rows[3].previous = {...clone(payload().rows[3].value), auto: previous};
    return {status: 200, data};
  };
  vm.runInContext("cboDrafts.other.auto='exp';", h.ctx);
  const first = vm.runInContext("cboSaveRow('other')", h.ctx);
  vm.runInContext("cboDrafts.other.auto='mega';", h.ctx);
  const second = vm.runInContext("cboSaveRow('other')", h.ctx);
  await flush();
  h.resolve(answer('exp', 'plenty'), 0);
  await first;
  await flush();
  h.resolve(answer('mega', 'exp'), 1);
  await second;
  assert.equal(vm.runInContext('cboUndo.items[0].before.auto', h.ctx), 'exp');
});

test('Undo of several rows stops at a row saved elsewhere, and a double tap runs it once', async () => {
  const before = payload();
  before.rows[0].value.auto = 'mega';
  const reset = payload({rows: before.rows.map(item => ({...item, value: clone(item.preset_value), changed: false,
    previous: clone(item.value)}))});
  const elsewhere = clone(reset);
  elsewhere.rows[0].value = clone(before.rows[0].value);
  elsewhere.rows[3].value.auto = 'infinity';
  const h = actionHarness([{status: 200, data: reset}, {status: 200, data: elsewhere}]);
  vm.runInContext(`cboSetData(${JSON.stringify(before)});`, h.ctx);
  await vm.runInContext('cboDeleteAll()', h.ctx);
  const runs = await Promise.all([vm.runInContext('cboUndoRun()', h.ctx), vm.runInContext('cboUndoRun()', h.ctx)]);
  assert.deepEqual(runs, [false, false]);
  assert.deepEqual(h.sent.map(item => `${item.method} ${item.url}`), ['DELETE /api/combos', 'PUT /api/combos/star']);
  assert.match(h.toasts.at(-1)[0], /Undo stopped: a row was changed elsewhere/);
  assert.equal(vm.runInContext("cboRow('other').value.auto", h.ctx), 'infinity');
  assert.equal(vm.runInContext('cboUndoBusy', h.ctx), false);
});

test('at the floor limit a setting can still change at a floor already in use', () => {
  const ctx = context();
  ctx.draft = {steps: Array.from({length: 8}, (_, i) => ({from: (i + 1) * 10, auto: 'exp', _id: i}))};
  assert.equal(value(ctx, "comboAddFloor(draft, 'drones', 30, 8)"), 30);
  assert.equal(value(ctx, "comboAddFloor(draft, 'drones', 71, 8)"), 10);
  assert.equal(value(ctx, "comboAddFloor(draft, 'auto', 71, 8)"), null);
  ctx.draft.steps.pop();
  assert.equal(value(ctx, "comboAddFloor(draft, 'auto', 71, 8)"), 71);
});

test('leaving a number field does not redraw, so a tap on Save right after typing lands', () => {
  const h = actionHarness([]);
  vm.runInContext('cboRender = () => { throw new Error("redrawn"); };', h.ctx);
  const bar = {innerHTML: ''}, warnings = {innerHTML: ''};
  const rowEl = {dataset: {row: 'other'}, querySelector: sel => sel === '.cbo-actions' ? bar : warnings};
  h.ctx.document.querySelectorAll = sel => sel === '#card-combos .cbo-row' ? [rowEl] : [];
  const step = vm.runInContext('cboDrafts.other.steps[0]._id', h.ctx);
  const field = (act, typed) => ({dataset: {act, row: 'other', step: String(step)}, value: typed});
  const send = (handler, el) => { h.ctx.event = {target: {closest: () => el}}; vm.runInContext(`${handler}(event)`, h.ctx); };

  const clicks = field('clicks-input', '7');
  send('cboInput', clicks);
  assert.match(bar.innerHTML, /data-act="save"/);
  assert.equal(rowEl.dataset.dirty, '1');
  // The change event of the same value leaves the drawn button in place.
  let writes = 0;
  const drawn = bar.innerHTML;
  Object.defineProperty(bar, 'innerHTML', {get: () => drawn, set: () => { writes += 1; }});
  send('cboChange', clicks);
  assert.equal(writes, 0);
  assert.equal(vm.runInContext('cboDrafts.other.steps[0].extra.clicks', h.ctx), 7);
  const high = field('clicks-input', '99');
  send('cboChange', high);
  assert.equal(high.value, '12');
  send('cboChange', field('floor', '0'));
  assert.match(vm.runInContext('cboErrors.other', h.ctx), /whole floor from 1 to 999/);
  send('cboChange', field('floor', '50'));
  assert.equal(vm.runInContext('cboErrors.other', h.ctx), undefined);
  assert.equal(vm.runInContext('cboDrafts.other.steps[0].from', h.ctx), 50);
});

test('closing a row keeps an unsaved edit and drops a clean draft', () => {
  const h = actionHarness([]);
  const tap = () => vm.runInContext("cboClick({target:{closest:()=>({dataset:{act:'toggle',row:'other'}})}})", h.ctx);
  tap();
  assert.equal(vm.runInContext('cboDrafts.other', h.ctx), undefined);
  tap();
  vm.runInContext("cboDrafts.other.auto='exp';", h.ctx);
  tap();
  assert.equal(vm.runInContext("cboOpen.has('other')", h.ctx), false);
  assert.match(h.els['combo-rows'].innerHTML, /data-row="other" data-dirty="1"/);
  tap();
  assert.equal(vm.runInContext('cboDrafts.other.auto', h.ctx), 'exp');
  assert.match(h.els['combo-rows'].innerHTML, /data-act="save"/);
});

test('Undo puts a saved row back, and is gone once the row was changed elsewhere', async () => {
  const before = payload(), after = payload();
  after.rows[3].value.auto = 'exp';
  after.rows[3].previous = clone(before.rows[3].value);     // as the server answers
  const h = actionHarness([{status: 200, data: after}, {status: 200, data: before}]);
  vm.runInContext("cboDrafts.other.auto='exp';", h.ctx);
  await vm.runInContext("cboSaveRow('other')", h.ctx);
  assert.match(h.els['combo-rows'].innerHTML, /Saved\.[\s\S]*data-act="undo"/);
  assert.equal(await vm.runInContext('cboUndoRun()', h.ctx), true);
  assert.deepEqual(h.sent[1], {url: '/api/combos/other', method: 'PUT', body: {preset: 'deep', value: before.rows[3].value}});
  assert.doesNotMatch(h.els['combo-rows'].innerHTML, /data-act="undo"/);

  const other = actionHarness([{status: 200, data: after}]);
  vm.runInContext("cboDrafts.other.auto='exp';", other.ctx);
  await vm.runInContext("cboSaveRow('other')", other.ctx);
  const elsewhere = payload();
  elsewhere.rows[3].value.auto = 'mega';
  vm.runInContext(`cboSetData(${JSON.stringify(elsewhere)}); cboRender();`, other.ctx);
  assert.doesNotMatch(other.els['combo-rows'].innerHTML, /data-act="undo"/);
  assert.equal(await vm.runInContext('cboUndoRun()', other.ctx), false);
  assert.equal(other.sent.length, 1);
});

test('Undo after Reset all restores every changed row and keeps what is left after a failure', async () => {
  const before = payload();
  before.rows[0].value.auto = 'mega';
  const reset = payload({rows: before.rows.map(item => ({...item, value: clone(item.preset_value), changed: false,
    previous: clone(item.value)}))});
  const half = clone(reset);
  half.rows[0].value = clone(before.rows[0].value);
  const h = actionHarness([{status: 200, data: reset}, {status: 200, data: half},
    {status: 500, data: {ok: false, error: 'disk full'}}, {status: 200, data: before}]);
  vm.runInContext(`cboSetData(${JSON.stringify(before)});`, h.ctx);
  await vm.runInContext('cboDeleteAll()', h.ctx);
  assert.equal(await vm.runInContext('cboUndoRun()', h.ctx), false);
  assert.match(h.toasts.at(-1)[0], /Not undone: disk full/);
  assert.match(h.els['combo-saved'].innerHTML, /data-act="undo"/);
  assert.equal(await vm.runInContext('cboUndoRun()', h.ctx), true);
  assert.deepEqual(h.sent.map(item => `${item.method} ${item.url}`), ['DELETE /api/combos',
    'PUT /api/combos/star', 'PUT /api/combos/other', 'PUT /api/combos/other']);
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
  assert.ok(html.indexOf('id="card-status"') < html.indexOf('id="card-combos"'));
  assert.ok(html.indexOf('id="card-combos"') < html.indexOf('id="card-strat"'));
  assert.match(css, /\.cbo-tile,\.cbo-chip\{[^}]*min-height:44px/);
  assert.match(css, /#card-combos \.switch\{[^}]*height:44px/);
  assert.match(css, /#card-combos \.btn\{min-height:44px\}/);
  assert.match(css, /\.cbo-head\{[^}]*min-height:58px/);
  assert.match(css, /\.cbo-add\{[^}]*min-height:44px/);
  assert.match(css, /\.cbo-actions\{position:sticky;bottom:calc\(var\(--dock-h\)/);
  assert.doesNotMatch(css, /[äöüß]/i);
});

/* ---------- the card's own settings (owner 2026-12-28) ---------- */
const rowNoExtra = (over = {}) => {
  const value = row(over);
  delete value.extra;
  return value;
};

test("a row without clicks of its own takes the card's default, and says so", () => {
  const ctx = context();
  ctx.data = payload();
  ctx.value = rowNoExtra();
  assert.equal(value(ctx, 'comboNamesExtra(value)'), false);
  assert.equal(value(ctx, 'comboSummary(value, data)'),
    'Plenty \u00b7 pulse \u00b7 4 clicks from floor 43 (card)');
  /* What the bot sees: clicks 0 up to 42 and 4 from 43. */
  const filled = JSON.parse(value(ctx, 'JSON.stringify(comboWithDefaults(value, comboDefaults(data)))'));
  assert.deepEqual(filled.extra, {clicks: 0});
  assert.deepEqual(filled.steps, [{from: 43, extra: {clicks: 4}}]);
  /* A row that names its own is left alone. */
  ctx.value = row({extra: {clicks: 2}});
  assert.equal(value(ctx, 'comboNamesExtra(value)'), true);
  assert.deepEqual(JSON.parse(value(ctx, 'JSON.stringify(comboWithDefaults(value, comboDefaults(data)))')).extra,
    {clicks: 2});
});

test("the card's clicks default and the Veinmorpher replacement are drawn once at the top", () => {
  const h = actionHarness([]);
  vm.runInContext('cboRender()', h.ctx);
  const top = h.els['combo-top'].innerHTML;
  assert.match(top, /value="4"[\s\S]*?data-act="def-clicks-input"/);
  assert.match(top, /value="43"[\s\S]*?data-act="def-floor"/);
  assert.match(top, /Past floor 78 the Veinmorpher fires/);
  assert.match(top, /data-act="def-swap"[\s\S]*?<option value="plenty" selected>Plenty<\/option>/);
  assert.doesNotMatch(top, /option value="veinmorph"/);
  /* Clean: no Save button yet. */
  assert.doesNotMatch(top, /data-act="def-save"/);
  vm.runInContext('cboDefDraft = {clicks: 6, clicks_from: 50}; cboRender();', h.ctx);
  assert.match(h.els['combo-top'].innerHTML, /data-act="def-save"/);
});

test("the card's clicks default is saved whole, with the server's own replacement bomb", async () => {
  const next = payload();
  next.defaults = {clicks: 6, clicks_from: 50, vein_swap: 'plenty'};
  const h = actionHarness([{status: 200, data: next}]);
  vm.runInContext('cboDefDraft = {clicks: 6, clicks_from: 50};', h.ctx);
  assert.equal(vm.runInContext('cboDefDirty()', h.ctx), true);
  const ok = await vm.runInContext("cboSaveDefaults({...comboDefaults(), clicks: 6, clicks_from: 50}, 'Clicks: 6 clicks from floor 50')", h.ctx);
  assert.equal(ok, true);
  assert.equal(h.sent[0].method, 'PUT');
  assert.equal(h.sent[0].url, '/api/combos/defaults');
  assert.deepEqual(h.sent[0].body, {preset: 'deep', value: {clicks: 6, clicks_from: 50, vein_swap: 'plenty'}});
  assert.equal(vm.runInContext('cboDefDraft', h.ctx), null);
  assert.match(h.toasts[0][0], /6 clicks from floor 50/);
});

test('the replacement bomb is saved at once and keeps an unsaved clicks draft out of it', async () => {
  const next = payload();
  next.defaults = {clicks: 4, clicks_from: 43, vein_swap: 'mega'};
  const h = actionHarness([{status: 200, data: next}]);
  vm.runInContext('cboDefDraft = {clicks: 9, clicks_from: 43};', h.ctx);
  await vm.runInContext("cboSaveDefaults({...comboDefaults(), vein_swap: 'mega'}, 'past floor 78: Mega')", h.ctx);
  assert.deepEqual(h.sent[0].body.value, {clicks: 4, clicks_from: 43, vein_swap: 'mega'});
});

test('a row takes the clicks over and hands them back', () => {
  const data = payload();
  data.rows[3].value = rowNoExtra();
  data.rows[3].changed = false;
  const h = actionHarness([]);
  vm.runInContext(`comboData=${JSON.stringify(data)};
    cboDrafts['other']=comboDraftFrom(comboData.rows.find(r => r.id === 'other').value);
    cboRender();`, h.ctx);
  const body = h.els['combo-rows'].innerHTML;
  assert.match(body, /Card default: 4 clicks from floor 43/);
  assert.match(body, /data-act="extra-own"/);
  assert.equal(vm.runInContext('comboDirty("other")', h.ctx), false);
  /* Taking over starts from what the card does today, and counts as an edit. */
  vm.runInContext(`cboClick({target: {closest: () => ({dataset: {act: 'extra-own', row: 'other', step: 'base', focus: 'x'}})}});`, h.ctx);
  assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify(cboDrafts.other.extra)', h.ctx)), {clicks: 0});
  assert.deepEqual(JSON.parse(vm.runInContext("JSON.stringify(cboDrafts.other.steps.map(s => [s.from, s.extra]))", h.ctx)),
    [[43, {clicks: 4}]]);
  assert.equal(vm.runInContext('comboDirty("other")', h.ctx), true);
  const built = JSON.parse(vm.runInContext('JSON.stringify(comboBuildPayload(cboDrafts.other, comboLimits()))', h.ctx));
  assert.deepEqual(built.value.extra, {clicks: 0});
  /* And handing them back leaves no extra in the payload at all. */
  vm.runInContext(`cboClick({target: {closest: () => ({dataset: {act: 'extra-default', row: 'other', step: 'base', focus: 'x'}})}});`, h.ctx);
  const back = JSON.parse(vm.runInContext('JSON.stringify(comboBuildPayload(cboDrafts.other, comboLimits()))', h.ctx));
  assert.equal(Object.prototype.hasOwnProperty.call(back.value, 'extra'), false);
  assert.equal(vm.runInContext('comboDirty("other")', h.ctx), false);
});

test('a row that uses the Veinmorpher shows the replacement beside its bomb, and the warning names it', () => {
  const data = payload();
  data.rows[3].value = row({auto: 'veinmorph'});
  const h = actionHarness([]);
  vm.runInContext(`comboData=${JSON.stringify(data)};
    cboDrafts['other']=comboDraftFrom(comboData.rows.find(r => r.id === 'other').value);
    cboRender();`, h.ctx);
  const body = h.els['combo-rows'].innerHTML;
  assert.match(body, /Past floor 78 it fires[\s\S]*?data-act="def-swap"/);
  assert.match(body, /Veinmorpher only works up to floor 78: from floor 79 this row fires Plenty instead\./);
  /* Target veins keeps the Veinmorpher at every floor: no replacement there. */
  const veins = vm.runInContext("cboSwapInRowHtml('target_veins', cboDrafts.other, false)", h.ctx);
  assert.equal(veins, '');
});

test("typing in the card's clicks default brings Save without redrawing it away", () => {
  const h = actionHarness([]);
  vm.runInContext('cboRender = () => { throw new Error("redrawn"); };', h.ctx);
  const bar = {innerHTML: ''};
  h.ctx.document.querySelector = sel => sel === '#card-combos .cbo-def-actions' ? bar : null;
  const field = (act, typed) => ({dataset: {act}, value: typed});
  const send = (handler, el) => { h.ctx.event = {target: {closest: () => el}}; vm.runInContext(`${handler}(event)`, h.ctx); };

  const clicks = field('def-clicks-input', '7');
  send('cboInput', clicks);
  assert.match(bar.innerHTML, /data-act="def-save"/);
  assert.equal(vm.runInContext('cboDefDraft.clicks', h.ctx), 7);
  /* Leaving the field writes the same buttons, so the tap on Save still lands. */
  let writes = 0;
  const drawn = bar.innerHTML;
  Object.defineProperty(bar, 'innerHTML', {get: () => drawn, set: () => { writes += 1; }});
  send('cboChange', clicks);
  assert.equal(writes, 0);
  send('cboChange', field('def-clicks-input', '99'));
  assert.equal(vm.runInContext('cboDefDraft.clicks', h.ctx), 12);
  send('cboChange', field('def-floor', '0'));
  assert.match(vm.runInContext('cboDefError', h.ctx), /whole floor from 1 to 999/);
  send('cboChange', field('def-floor', '60'));
  assert.equal(vm.runInContext('cboDefError', h.ctx), '');
  assert.equal(vm.runInContext('cboDefDraft.clicks_from', h.ctx), 60);
  /* An invalid floor is refused before anything is sent. */
  send('cboChange', field('def-floor', ''));
  vm.runInContext('cboRender = () => {};', h.ctx);
  vm.runInContext("cboClick({target:{closest:()=>({dataset:{act:'def-save'}})}})", h.ctx);
  assert.equal(h.sent.length, 0);
  assert.match(vm.runInContext('cboDefError', h.ctx), /whole floor from 1 to 999/);
});
