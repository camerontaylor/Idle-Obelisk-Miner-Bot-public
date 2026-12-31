// Run with: node --test tests/test_dashboard_combos.cjs
// The Bombs page: what a row means, floor changes, warnings, the draft of a sheet,
// saving and undo, and what the rows and sheets show.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const {page, flush, read} = require('./helpers/dashboard_page.cjs');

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
    ok: true, preset: 'deep', bombs: BOMBS, suits: SUITS,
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

/* A page whose combos are loaded, with the sheet of `open` on it. */
function shown({data = payload(), open, ...options} = {}) {
  const h = page(options);
  h.store = h.run('combosStore');
  h.set = next => { h.replies.unshift({data: next}); return h.store.load(); };
  h.draft = () => h.json(`combosStore.get().drafts[${JSON.stringify(open || 'other')}]`);
  h.bombs = () => h.draw('html`<${BombsPage} />`');
  h.sheet = () => h.draw('html`<${ComboSheets} />`');
  h.edit = auto => h.store.setPart(null, 'auto', auto);
  h.ready = h.set(data).then(() => { h.sent.length = 0; if (open) h.store.openRow(open); });
  return h;
}
const opened = async (options = {}) => { const h = shown({open: 'other', ...options}); await h.ready; return h; };
const context = () => page().context;
const value = (ctx, code) => require('node:vm').runInContext(code, ctx);

const rowNoExtra = (over = {}) => {
  const value = row(over);
  delete value.extra;
  return value;
};

/* ---------- the rules ---------- */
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

test('at the floor limit a setting can still change at a floor already in use', () => {
  const ctx = context();
  ctx.draft = {steps: Array.from({length: 8}, (_, i) => ({from: (i + 1) * 10, auto: 'exp', _id: i}))};
  assert.equal(value(ctx, "comboAddFloor(draft, 'drones', 30, 8)"), 30);
  assert.equal(value(ctx, "comboAddFloor(draft, 'drones', 71, 8)"), 10);
  assert.equal(value(ctx, "comboAddFloor(draft, 'auto', 71, 8)"), null);
  ctx.draft.steps.pop();
  assert.equal(value(ctx, "comboAddFloor(draft, 'auto', 71, 8)"), 71);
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
  const source = read('js/dashboard-combos-rules.js') + read('js/dashboard-combos-view.js');
  for (const name of ['COMBO_DEFAULT_BOMBS', 'COMBO_DEFAULT_SUITS', 'COMBO_SUIT_NAMES', 'COMBO_BOMB_SHORT']) {
    assert.equal(source.includes(name), false, name);
  }
});

test("a row without clicks of its own takes the default, and says so", () => {
  const ctx = context();
  ctx.data = payload();
  ctx.value = rowNoExtra();
  assert.equal(value(ctx, 'comboNamesExtra(value)'), false);
  assert.equal(value(ctx, 'comboSummary(value, data)'),
    'Plenty \u00b7 pulse \u00b7 4 clicks from floor 43 (default)');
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

/* ---------- what the page shows ---------- */
test('a bomb that belongs to no row is said above the rows, and no row is in use', async () => {
  const data = payload();
  data.now = {...data.now, row: null, why: 'Prestige: Bomb of Plenty (forced)'};
  const h = shown({data});
  await h.ready;
  assert.match(h.bombs().text, /Now: Prestige: Bomb of Plenty \(forced\)/);
  assert.doesNotMatch(h.bombs().text, /In use/);
});

test('a row can be read at a glance: base, drones, one line per floor change, and which one is in use', async () => {
  const h = shown();
  await h.ready;
  const drawn = h.bombs(), rows = drawn.elements.filter(e => e.type === 'button' && e.props['data-combo']).map(e => e.text);
  assert.match(rows[0], /^Star floor Plenty · pulse Elixir Bomb Bear Starburst$/);
  assert.match(rows[3], /^Everything else In use Plenty · pulse Elixir Bomb Bear Void From floor 43: 4 clicks Floor 71: Plenty · pulse · 4 clicks$/);
  assert.equal(rows.filter(text => /In use/.test(text)).length, 1);
  assert.deepEqual(drawn.icons.slice(0, 4), ['bomb_plenty', 'suit_elixir', 'suit_bombbear', 'suit_starburst']);
  assert.match(drawn.text, /The row in use picks the drones\. All drones pause before floor 55\./);
  assert.match(drawn.text, /Defaults 4 clicks from floor 43\. Past floor 78, Plenty instead of the Veinmorpher\./);
  assert.match(drawn.text, /Saved combos and reset 1 saved/);

  await h.set(payload({now: {...payload().now, backup: true, why: 'the Bomb of Plenty is empty'}, switching: false, drone_pause_below: 0}));
  assert.match(h.bombs().text, /Backup bomb: the Bomb of Plenty is empty/);
  assert.match(h.bombs().text, /Off: the drones above are not put on\./);
  assert.doesNotMatch(h.bombs().text, /drones pause/);
  assert.equal(h.bombs().all('off').length, 4);
});

test('the lines of a row join what changes at one floor and count the default clicks in', () => {
  const ctx = context();
  ctx.data = payload();
  const lines = candidate => { ctx.value = candidate; return JSON.parse(value(ctx, 'JSON.stringify(comboLines(value, data))')); };
  assert.deepEqual(lines(row({extra: {clicks: 2}, steps: [{from: 90, drones: 'leave'}, {from: 60, auto: 'exp', drones: ['midas', 'void']}]})),
    {base: 'Plenty · pulse · 2 clicks', steps: [{from: 60, text: 'Exp · Midas, Void'}, {from: 90, text: 'drones left as they are'}]});
  assert.deepEqual(lines(rowNoExtra()), {base: 'Plenty · pulse', steps: [{from: 43, text: '4 clicks'}]});
  assert.deepEqual(lines(rowNoExtra({pulse: 'off'})), {base: 'Plenty · no pulse', steps: []});       // clicks that never go out
});

test('the row in use fits one line on another page, opens its sheet, and says what is in force instead of a row', async () => {
  const h = shown(), now = () => h.draw('html`<${ComboNowRow} />`');
  assert.equal(now().text, '');                                                  // not loaded yet
  await h.ready;
  let drawn = now();
  assert.equal(drawn.elements[0].text, 'Everything else In use Plenty · pulse · 4 clicks');
  assert.deepEqual(drawn.elements.filter(e => e.type === 'img').map(e => e.props.alt), ['', 'Elixir', 'Bomb Bear', 'Void']);
  drawn.elements[0].props.onClick();
  assert.equal(h.store.get().sheet.id, 'other');
  h.store.discard();
  await h.set(payload({now: {...payload().now, backup: true, why: 'no charges', drones: ['angler']}}));
  assert.match(now().text, /Angler Backup bomb: no charges$/);                   // a drone without an icon by its name
  await h.set(payload({switching: false}));
  assert.equal(now().elements.filter(e => e.type === 'img').length, 1);
  await h.set(payload({now: {row: null, auto: 'plenty', why: 'Prestige: Bomb of Plenty (forced)'}}));
  assert.equal(now().text, 'Prestige: Bomb of Plenty (forced)');
  assert.deepEqual([now().elements[0].type, now().icons[0]], ['div', 'bomb_plenty']);        // no row to open
  await h.set(payload({now: {row: 'star', auto: null, why: 'Paused: keeping what is applied'}}));
  drawn = now();
  assert.equal(drawn.text, 'Star floor In use Paused: keeping what is applied');
  assert.deepEqual([drawn.elements[0].type, drawn.icons.length], ['button', 0]);
  await h.set(payload({now: null}));
  assert.equal(now().text, 'No decision yet.');
});

test('the sheet shows every part with its own floor changes, and Save only with a change', async () => {
  const h = await opened();
  const drawn = h.sheet(), parts = drawn.all('combo-part');
  assert.deepEqual(parts.map(part => part.props['data-part']), ['auto', 'pulse', 'extra', 'drones']);
  assert.equal(drawn.all('combo-step').length, 1);
  assert.match(parts[2].text, /From floor/);                                     // the 4 clicks from floor 43 are under Clicks
  assert.equal(drawn.labelled('Clicks: from floor').props.value, '43');
  assert.equal(drawn.elements.filter(e => e.text === 'Change from a floor' && e.type === 'button').length, 4);
  assert.equal(drawn.button('Save').props.disabled, true);
  h.edit('exp');
  assert.equal(h.sheet().button('Save').props.disabled, false);
  assert.match(h.bombs().text, /Everything else In use Not saved/);
  h.edit('plenty');
  assert.equal(h.sheet().button('Save').props.disabled, true);
  assert.match(h.sheet().text, /Preset deep: Elixir, Bomb Bear, Void · Plenty · pulse/);
  assert.match(h.sheet().text, /Reset this row to the preset/);
});

test('bombs are a radio group in the order of the API with icons; drones stop at the limit', async () => {
  const h = await opened();
  const bombs = h.draw('html`<${BombChoice} value="mega" data=${data} onPick=${()=>{}} />`', {data: payload()});
  assert.equal(bombs.elements[0].props.role, 'radiogroup');
  assert.deepEqual(bombs.elements.filter(e => e.props.role === 'radio').map(e => e.text), ['Plenty', 'Exp', 'Mega', 'Infinity', 'Transmuter', 'Veinmorpher']);
  assert.deepEqual(bombs.icons, BOMBS.map(bomb => bomb.icon));
  assert.deepEqual(bombs.elements.filter(e => e.props['aria-checked'] === 'true').map(e => e.text), ['Mega']);
  const drones = list => {
    const drawn = h.draw('html`<${DroneChoice} value=${list} data=${data} onToggle=${()=>{}} />`', {list, data: payload()});
    const names = test => drawn.elements.filter(e => e.type === 'button' && test(e.props)).map(e => e.text);
    return {...drawn, on: names(p => p['aria-pressed'] === 'true'), off: names(p => p.disabled)};
  };
  const full = drones(['elixir', 'void', 'chain']);
  assert.deepEqual(full.on, ['Chain Bomber', 'Elixir', 'Void']);
  assert.equal(full.off.length, SUITS.length - 3);
  assert.match(full.text, /3 of 3 picked\. Tap one to take it off\./);
  assert.equal(full.icons.length, 8);                                            // a name for all, an icon where the API has one
  for (const name of ['Angler', 'Prism', 'Minotaur']) assert.ok(full.off.includes(name));
  assert.equal(drones(['elixir']).off.length, 0);
  assert.match(drones('leave').text, /None picked: the drones stay as they are\./);
});

test('a row that uses the Veinmorpher says which bomb replaces it', async () => {
  const data = payload();
  data.rows[3].value = row({auto: 'veinmorph'});
  const h = await opened({data});
  assert.match(h.sheet().text, /Veinmorpher only works up to floor 78: from floor 79 this row fires Plenty instead\./);
  h.store.discard();
  h.store.openRow('target_veins');
  assert.doesNotMatch(h.sheet().text, /Veinmorpher only works/);                 // it keeps the Veinmorpher at every floor
});

/* ---------- editing ---------- */
test('a new step starts at the current floor or just above the highest step, with the value that holds there', async () => {
  const ctx = context();
  assert.equal(value(ctx, 'comboNewStepFloor([], 71)'), 71);
  assert.equal(value(ctx, 'comboNewStepFloor([{from: 43}], 71)'), 71);
  assert.equal(value(ctx, 'comboNewStepFloor([{from: 71}], 71)'), 72);
  assert.equal(value(ctx, 'comboNewStepFloor([{from: 71}, {from: 80}], 71)'), 81);
  assert.equal(value(ctx, 'comboNewStepFloor([{from: 43}], null)'), 44);
  const h = await opened();
  h.store.addStep('extra');
  h.store.addStep('auto');
  assert.deepEqual(h.draft().value.steps.map(({_id, ...step}) => step),
    [{from: 43, extra: {clicks: 4}}, {from: 71, extra: {clicks: 4}}, {from: 71, auto: 'plenty'}]);
  h.store.removeStep(h.draft().value.steps[1]._id);
  assert.equal(h.draft().value.steps.length, 2);
});

test('a number can be typed step by step; steppers stay in range and Save says what is wrong', async () => {
  const h = await opened(), step = h.draft().value.steps[0]._id;
  h.store.setClicks(step, '');
  assert.equal(h.draft().value.steps[0].extra.clicks, '');                       // not a number yet, and not put right under the finger
  h.store.setClicks(step, '7');
  assert.equal(h.draft().value.steps[0].extra.clicks, 7);
  h.store.stepClicks(step, 1, '12');
  assert.equal(h.draft().value.steps[0].extra.clicks, 12);
  h.store.stepClicks(null, -1, '0');
  assert.equal(h.draft().value.extra.clicks, 0);
  h.store.setClicks(step, '99');
  assert.equal(await h.store.save(), false);
  assert.match(h.draft().error, /whole number from 0 to 12/);
  h.store.setClicks(step, '7');
  assert.equal(h.draft().error, '');
  for (const floor of ['0', '', '1.5', '1000']) {
    h.store.setFloor(step, floor);
    assert.equal(await h.store.save(), false);
    assert.match(h.draft().error, /whole floor from 1 to 999/, floor);
  }
  h.store.stepFloor(step, 1, 999);
  assert.equal(h.draft().value.steps[0].from, 999);
  assert.equal(h.sent.length, 0);
});

test('a wrong number in place of 0 clicks counts as a change, so Save can say what is wrong', async () => {
  const h = await opened();
  h.store.setClicks(null, '1.5');
  assert.equal(h.sheet().button('Save').props.disabled, false);
  await h.store.save();
  assert.match(h.draft().error, /whole number from 0 to 12/);
});

test('a row with clicks only from a floor on has none before it', async () => {
  const data = payload();
  data.rows[3].value = rowNoExtra({steps: [{from: 43, extra: {clicks: 4}}]});
  const h = await opened({data});
  assert.deepEqual(h.sheet().elements.filter(e => e.type === 'input' && e.props['aria-label'] === 'Clicks').map(e => e.props.value), ['0', '4']);
  assert.equal(h.store.dirty('other'), false);
});

test('copying a row fills the draft; its own floor changes go', async () => {
  const h = await opened();
  h.store.copyFrom('row:target_veins');
  assert.equal(h.draft().value.auto, 'veinmorph');
  assert.deepEqual(h.draft().value.steps, []);
  assert.equal(h.sheet().labelled('Copy from').props.value, '');
  h.store.toggleDrone(null, 'void');
  assert.deepEqual(h.draft().value.drones, ['veinseeker', 'elixir']);
});

test('a row takes the clicks over and hands them back', async () => {
  const data = payload();
  data.rows[3].value = rowNoExtra();
  const h = await opened({data});
  assert.match(h.sheet().text, /Clicks Default for all rows: 4 clicks from floor 43 Set for this row/);
  assert.equal(h.store.dirty('other'), false);
  h.store.ownClicks();                                                           // starts from what the default does today
  assert.deepEqual(h.draft().value.extra, {clicks: 0});
  assert.deepEqual(h.draft().value.steps.map(step => [step.from, step.extra]), [[43, {clicks: 4}]]);
  assert.equal(h.store.dirty('other'), true);
  h.store.defaultClicks();
  assert.equal('extra' in h.draft().value, false);
  assert.equal(h.store.dirty('other'), false);
});

/* ---------- saving ---------- */
test('Save sends only that row, closes the sheet and shows the answer', async () => {
  const next = payload();
  next.rows[3].value.auto = 'exp';
  const h = await opened({replies: [{data: next}]});
  h.edit('exp');
  assert.equal(await h.store.save(), true);
  assert.deepEqual(h.sent, [{url: '/api/combos/other', method: 'PUT',
    body: {preset: 'deep', value: row({auto: 'exp', steps: [{from: 43, extra: {clicks: 4}}]})}}]);
  assert.equal(h.store.get().sheet, null);
  assert.equal(h.draft(), undefined);
  assert.deepEqual(h.toasts, [['Everything else: saved', false]]);
});

test('a refused save keeps the sheet and the draft and shows the text of the server', async () => {
  const h = await opened({replies: [{status: 400, data: {ok: false, error: 'Floor 43 changes nothing: pick at least one part.'}}]});
  h.edit('exp');
  assert.equal(await h.store.save(), false);
  assert.equal(h.draft().value.auto, 'exp');
  assert.equal(h.sheet().elements.find(e => e.props.role === 'alert').text, 'Floor 43 changes nothing: pick at least one part.');
  assert.equal(await h.store.save(), false);                                     // no connection
  assert.match(h.sheet().text, /no reply queued/);
});

test('a stale 409 says the strategy changed, reloads and keeps no drafts', async () => {
  const h = await opened({replies: [{status: 409, data: {ok: false, stale: true, error: "the active preset is 'farm'"}}, {data: payload({preset: 'farm'})}]});
  h.edit('exp');
  h.store.hold('finger');                                                        // the finger that tapped Save
  assert.equal(await h.store.save(), false);
  assert.deepEqual(h.sent.map(item => `${item.method} ${item.url}`), ['PUT /api/combos/other', 'GET /api/combos']);
  assert.deepEqual(h.toasts, [['The strategy changed on the server; reloaded.', true]]);
  assert.equal(h.store.get().data.preset, 'farm');
  assert.deepEqual(h.json('combosStore.get().drafts'), {});
  assert.match(h.bombs().text, /The strategy preset changed to farm; unsaved edits were dropped\./);
});

test('a preset change drops drafts, errors and typed names, closes the sheet and says so', async () => {
  const fresh = payload({preset: 'leveling'});
  for (const [label, act] of [
    ['save row', h => h.store.save()], ['reset row', h => h.store.reset()], ['reset all', h => h.store.resetAll()],
    ['delete saved', h => h.store.deleteSaved('Saved one')], ['save combo', h => h.store.saveCombo()], ['refresh', h => h.store.load()]]) {
    const h = await opened({replies: [{data: fresh}]});
    h.edit('exp');
    h.store.setName('Typed name');
    await act(h);
    assert.equal(h.store.get().data.preset, 'leveling', label);
    assert.deepEqual(h.json('combosStore.get().drafts'), {}, label);
    assert.equal(h.store.get().sheet, null, label);
    assert.equal(h.bombs().button('Undo'), undefined, label);
    assert.match(h.bombs().text, /The strategy preset changed to leveling; unsaved edits were dropped\./, label);
  }
});

test('a preset change with nothing unsaved drops nothing and says so only over an open sheet', async () => {
  const h = shown();
  await h.ready;
  await h.set(payload({preset: 'leveling'}));
  assert.equal(h.store.get().notice, '');
  h.store.openRow('other');
  await h.set(payload());
  assert.equal(h.store.get().notice, 'The strategy preset changed to deep.');
  h.store.openRow('other');
  assert.equal(h.store.get().notice, '');                                        // read by now
});

test('a refresh keeps a draft with changes, its error and typed name, and a clean draft follows the server', async () => {
  const h = await opened();
  h.store.setName('Typed name');
  await h.set(payload({now: {...payload().now, floor: 88}}));
  assert.equal(h.draft().name, 'Typed name');
  h.edit('exp');
  h.store.setName('x'.repeat(41));
  await h.store.saveCombo();
  await h.set(payload({now: {...payload().now, floor: 90}}));
  assert.deepEqual([h.draft().value.auto, h.draft().name.length], ['exp', 41]);
  assert.match(h.draft().error, /at most 40/);
  assert.equal(h.store.get().notice, '');
  h.store.discard();
  h.store.openRow('other');
  const other = payload();
  other.rows[3].value.auto = 'infinity';
  await h.set(other);
  assert.equal(h.draft().value.auto, 'infinity');
  assert.equal(h.store.dirty('other'), false);
});

test('a row changed elsewhere while it is edited keeps the edit and says so', async () => {
  const h = await opened();
  h.edit('exp');
  assert.doesNotMatch(h.sheet().text, /changed somewhere else/);
  const other = payload();
  other.rows[3].value.auto = 'infinity';
  await h.set(other);
  assert.equal(h.draft().value.auto, 'exp');
  assert.match(h.sheet().text, /This row was changed somewhere else meanwhile\. Save replaces that change\./);
});

test('a value this page does not know is shown by its key and never sent changed', async () => {
  const data = payload();
  data.rows[3].value = row({auto: 'newbomb', drones: ['newsuit'], extra: {clicks: 1, press: 5}});
  const h = await opened({data});
  assert.match(h.bombs().text, /Everything else In use newbomb · pulse · 1 click newsuit/);
  assert.equal(h.store.dirty('other'), false);
  assert.equal(await h.store.save(), false);
  assert.match(h.draft().error, /Bomb: choose a bomb from the list/);
  assert.equal(h.sent.length, 0);
});

test('Save sends the preset the draft was made on, not a newer one', async () => {
  const h = await opened({replies: [{data: payload()}]});
  h.edit('exp');
  h.run("combosStore.get().data.preset='leveling'");
  await h.store.save();
  assert.equal(h.sent[0].body.preset, 'deep');
});

test('while a request is on its way nothing can be edited or sent, and a refresh waits', async () => {
  for (const [act, method] of [['save', 'PUT'], ['reset', 'DELETE'], ['resetAll', 'DELETE'], ['saveCombo', 'PUT']]) {
    const h = await opened();
    h.edit('exp');
    h.store.setName('First');
    h.slow = true;
    const running = h.store[act]();
    await flush();
    assert.equal(h.sent[0].method, method, act);
    h.edit('infinity');
    h.store.setName('Second');
    h.store.discard();
    assert.deepEqual([h.draft().value.auto, h.draft().name], ['exp', 'First'], act);
    assert.equal(h.sheet().elements.find(e => e.type === 'fieldset').props.disabled, true, act);
    assert.equal(await h.store.save(), false);
    assert.equal(await h.store.load(), false);
    assert.equal(h.sent.length, 1, act);
    h.waiting[0]({status: 400, data: {ok: false, error: 'That name is taken.'}});
    assert.equal(await running, false, act);
    assert.deepEqual([h.draft().value.auto, h.store.get().saving], ['exp', false], act);
    assert.match(act === 'resetAll' ? h.toasts.concat([[h.store.get().sheet.error]]).join() : h.sheet().text, /That name is taken\./, act);
  }
});

test('an answer to a refresh that began before a save is dropped', async () => {
  const h = await opened();
  h.edit('exp');
  h.slow = true;
  const refresh = h.store.load(), saving = h.store.save();
  await flush();
  const saved = payload();
  saved.rows[3].value.auto = 'exp';
  h.waiting[1]({data: saved});
  await saving;
  h.waiting[0]({data: payload()});
  assert.equal(await refresh, false);
  assert.equal(h.store.row('other').value.auto, 'exp');
});

test('of two refreshes only the one begun last is shown', async () => {
  const h = await opened();
  h.slow = true;
  const older = h.store.load(), newer = h.store.load();
  await flush();
  const now = payload();
  now.rows[3].value.auto = 'exp';
  h.waiting[1]({data: now});
  assert.equal(await newer, true);
  h.waiting[0]({data: payload()});
  assert.equal(await older, false);
  assert.equal(h.store.row('other').value.auto, 'exp');
});

test('an invalid draft is not sent; Cancel brings the saved values back', async () => {
  const h = await opened();
  h.store.addStep('extra');
  h.store.setFloor(h.draft().value.steps[1]._id, '43');
  assert.equal(await h.store.save(), false);
  assert.equal(h.sent.length, 0);
  assert.match(h.sheet().text, /Clicks: floor 43 is set twice/);
  h.store.discard();
  assert.equal(h.store.get().sheet, null);
  h.store.openRow('other');
  assert.equal(h.store.dirty('other'), false);
  assert.equal(h.draft().value.steps.length, 1);
});

test('closing the sheet another way keeps a change, drops a clean draft and a typed name', async () => {
  const h = await opened();
  h.store.close();
  assert.equal(h.draft(), undefined);
  h.store.openRow('other');
  h.edit('exp');
  h.store.setName('My hold');
  h.store.close();
  assert.deepEqual([h.draft().value.auto, h.draft().name], ['exp', '']);
  assert.match(h.bombs().text, /Everything else In use Not saved/);
  h.store.openRow('other');
  assert.equal(h.draft().value.auto, 'exp');
});

/* ---------- loading ---------- */
test('a refresh waits for a finger, but not for a change, and follows when the finger is gone', async () => {
  const h = await opened();
  h.edit('exp');
  h.store.hold('finger');
  assert.equal(await h.set(payload({switching: false})), false);
  assert.equal(h.sent.length, 0);
  h.store.release('finger');
  await flush();
  assert.equal(h.store.get().data.switching, false);
  assert.equal(h.draft().value.auto, 'exp');
});

test('a refresh with the same answer draws nothing', async () => {
  const h = await opened();
  let draws = 0;
  h.store.subscribe(() => { draws++; });
  await h.set(payload());
  assert.equal(draws, 0);
  await h.set(payload({now: {...payload().now, floor: 72}}));
  assert.equal(draws, 1);
});

test('a failed load shows a plain error and the next refresh recovers', async () => {
  const h = page({replies: [{status: 500, data: {ok: false, error: 'Could not read the combo rows from the saved strategy. Retrying.'}}, {data: payload()}, {status: 502}, {data: payload()}]});
  const text = () => h.draw('html`<${BombsPage} />`'), load = () => h.run('combosStore.load()');
  assert.equal(await load(), false);
  assert.match(text().elements.find(e => e.props.role === 'alert').text, /Could not read the combo rows from the saved strategy/);
  assert.equal(await load(), true);
  assert.match(text().text, /Star floor/);
  assert.equal(await load(), false);                                             // not JSON
  assert.match(text().text, /Could not load the bombs and drones\. Retrying\..*Star floor/);
  assert.equal(await load(), true);                                              // the same data as before
  assert.doesNotMatch(text().text, /Could not load/);
});

/* ---------- saved combos, reset, undo ---------- */
test('a saved combo is deleted only after the prompt; its values are readable', async () => {
  const h = shown({replies: [{data: payload({saved: []})}]});
  await h.ready;
  h.store.openSaved();
  assert.match(h.sheet().text, /Saved one Elixir, Bomb Bear, Void · Plenty · pulse Delete/);
  h.agree = false;
  await h.store.deleteSaved('Saved one');
  assert.equal(h.sent.length, 0);
  h.agree = true;
  await h.store.deleteSaved('Saved one');
  assert.match(h.prompts[1], /Saved one/);
  assert.deepEqual(h.sent, [{url: '/api/combos/saved/Saved%20one', method: 'DELETE', body: null}]);
  assert.deepEqual(h.toasts, [['Saved combo deleted: Saved one', false]]);
  assert.match(h.sheet().text, /None yet\./);
});

test('a saved combo name is trimmed, capped at 40 and URL-encoded with a slash', async () => {
  const next = payload();
  next.saved.push({name: 'My / combo', value: row()});
  const h = await opened({replies: [{data: next}]});
  h.store.setName('  My / combo  ');
  assert.equal(await h.store.saveCombo(), true);
  assert.equal(h.sent[0].url, '/api/combos/saved/My%20%2F%20combo');
  assert.deepEqual(Object.keys(h.sent[0].body), ['value']);
  assert.equal(h.draft().name, '');                                              // the sheet stays open
  for (const [name, pattern] of [['   ', /Enter a name/], ['x'.repeat(41), /at most 40/], ['/lead', /start or end/], ['trail/', /start or end/], ['/', /start or end/]]) {
    h.store.setName(name);
    assert.equal(await h.store.saveCombo(), false);
    assert.match(h.draft().error, pattern);
  }
  assert.equal(h.sent.length, 1);
});

test('Reset all asks first, sends the preset once and clears the drafts', async () => {
  const next = payload({rows: payload().rows.map(item => ({...item, value: clone(item.preset_value), changed: false}))});
  const h = await opened({replies: [{data: next}], agree: false});
  h.edit('exp');
  h.store.close();
  h.store.openSaved();
  await h.store.resetAll();
  assert.equal(h.sent.length, 0);
  h.agree = true;
  assert.equal(await h.store.resetAll(), true);
  assert.match(h.prompts[1], /Reset all four rows/);
  assert.deepEqual(h.sent, [{url: '/api/combos', method: 'DELETE', body: {preset: 'deep'}}]);
  assert.deepEqual(h.json('combosStore.get().drafts'), {});
  assert.match(h.bombs().text, /All four rows were reset\. Undo/);
  h.store.openSaved();
  assert.equal(h.sheet().button('Reset all four rows to preset deep').props.disabled, true);
});

test('a row goes back to the preset, also with a change that was not saved', async () => {
  const next = payload();
  next.rows[3] = {...next.rows[3], value: clone(next.rows[3].preset_value), changed: false};
  const h = await opened({replies: [{data: next}]});
  h.edit('exp');
  assert.equal(await h.store.reset(), true);
  assert.deepEqual(h.sent, [{url: '/api/combos/other', method: 'DELETE', body: {preset: 'deep'}}]);
  assert.equal(h.draft(), undefined);
  assert.match(h.bombs().text, /Everything else is back to the preset\. Undo/);
});

const saved = (auto, previous) => {
  const data = payload();
  data.rows[3].value.auto = auto;
  data.rows[3].previous = {...clone(payload().rows[3].value), auto: previous};     // as the server answers
  return {data};
};
test('Undo puts a saved row back, and is gone once the row was changed elsewhere', async () => {
  const h = await opened({replies: [saved('exp', 'plenty'), {data: payload()}]});
  h.edit('exp');
  await h.store.save();
  assert.match(h.bombs().text, /Everything else saved\. Undo/);
  assert.equal(await h.store.undo(), true);
  assert.deepEqual(h.sent[1], {url: '/api/combos/other', method: 'PUT', body: {preset: 'deep', value: payload().rows[3].value}});
  assert.equal(h.bombs().button('Undo'), undefined);

  const other = await opened({replies: [saved('exp', 'plenty')]});
  other.edit('exp');
  await other.store.save();
  await other.set(saved('mega', 'exp').data);
  assert.equal(other.bombs().button('Undo'), undefined);
  assert.equal(await other.store.undo(), false);
  assert.equal(other.sent.filter(item => item.method === 'PUT').length, 1);
});

test('Undo after two saves goes back to the first one, not past it', async () => {
  const h = await opened({replies: [saved('exp', 'plenty'), saved('mega', 'exp')]});
  h.edit('exp');
  await h.store.save();
  h.store.openRow('other');
  h.edit('mega');
  await h.store.save();
  assert.equal(h.store.get().undo.items[0].before.auto, 'exp');
});

const resetCase = () => {
  const before = payload();
  before.rows[0].value.auto = 'mega';
  const reset = payload({rows: before.rows.map(item => ({...item, value: clone(item.preset_value), changed: false, previous: clone(item.value)}))});
  return {before, reset};
};
test('Undo of several rows stops at a row saved elsewhere, and a double tap runs it once', async () => {
  const {before, reset} = resetCase(), elsewhere = clone(reset);
  elsewhere.rows[0].value = clone(before.rows[0].value);
  elsewhere.rows[3].value.auto = 'infinity';
  const h = shown({data: before, replies: [{data: reset}, {data: elsewhere}]});
  await h.ready;
  await h.store.resetAll();
  assert.deepEqual(await Promise.all([h.store.undo(), h.store.undo()]), [false, false]);
  assert.deepEqual(h.sent.map(item => `${item.method} ${item.url}`), ['DELETE /api/combos', 'PUT /api/combos/star']);
  assert.match(h.toasts.at(-1)[0], /Undo stopped: a row was changed elsewhere/);
  assert.equal(h.store.row('other').value.auto, 'infinity');
});

test('Undo after Reset all restores every changed row and keeps what is left after a failure', async () => {
  const {before, reset} = resetCase(), half = clone(reset);
  half.rows[0].value = clone(before.rows[0].value);
  const h = shown({data: before, replies: [{data: reset}, {data: half}, {status: 500, data: {ok: false, error: 'disk full'}}, {data: before}]});
  await h.ready;
  await h.store.resetAll();
  assert.equal(await h.store.undo(), false);
  assert.match(h.toasts.at(-1)[0], /Not undone: disk full/);
  assert.ok(h.bombs().button('Undo'));
  assert.equal(await h.store.undo(), true);
  assert.deepEqual(h.sent.map(item => `${item.method} ${item.url}`),
    ['DELETE /api/combos', 'PUT /api/combos/star', 'PUT /api/combos/other', 'PUT /api/combos/other']);
});

/* ---------- the defaults for all rows (owner 2026-12-28) ---------- */
test('the defaults are a draft of their own and are saved whole', async () => {
  const next = payload();
  next.defaults = {clicks: 6, clicks_from: 50, vein_swap: 'mega'};
  const h = shown({replies: [{data: next}]});
  await h.ready;
  h.store.openDefaults();
  let drawn = h.sheet();
  assert.deepEqual([drawn.labelled('Clicks').props.value, drawn.labelled('Clicks from floor').props.value], ['4', '43']);
  assert.match(drawn.text, /Past floor 78 there are no veins\./);
  assert.deepEqual(drawn.elements.filter(e => e.type === 'option').map(e => e.text), ['Plenty', 'Exp', 'Mega', 'Infinity', 'Transmuter']);
  assert.equal(drawn.button('Save').props.disabled, true);
  for (const [field, text] of [['clicks', '6'], ['clicks_from', '50'], ['vein_swap', 'mega']]) h.store.editDefaults(field, text);
  assert.equal(h.sheet().button('Save').props.disabled, false);
  assert.equal(await h.store.saveDefaults(), true);
  assert.deepEqual(h.sent, [{url: '/api/combos/defaults', method: 'PUT', body: {preset: 'deep', value: next.defaults}}]);
  assert.match(h.toasts[0][0], /6 clicks from floor 50\. Past the last vein floor: Mega/);
  assert.equal(h.store.get().sheet, null);
});

test('defaults that are no numbers are refused before anything is sent', async () => {
  const h = shown();
  await h.ready;
  h.store.openDefaults();
  h.store.editDefaults('clicks', '99');
  await h.store.saveDefaults();
  assert.match(h.sheet().text, /Clicks must be a whole number from 0 to 12/);
  h.store.editDefaults('clicks', '7');
  assert.equal(h.store.get().sheet.error, '');
  for (const floor of ['0', '']) {
    h.store.editDefaults('clicks_from', floor);
    await h.store.saveDefaults();
    assert.match(h.sheet().text, /whole floor from 1 to 999/);
  }
  assert.equal(h.sent.length, 0);
});

test('the page loads its scripts in order and the switch for Drone swapping is the one of the strategy', () => {
  const html = read('../templates/index.html'), at = name => html.indexOf(`js/dashboard-${name}.js`);
  const order = ['icons', 'sheet', 'core', 'ui', 'tags', 'run-store', 'run-view', 'combos-rules', 'combos-store', 'combos-view'].map(at);
  assert.ok(order.every((place, i) => place > (order[i - 1] ?? 0)));
  assert.match(html, /id="bombs-page" data-needs="run combos"/);
  assert.match(read('js/dashboard-combos-view.js'), /<\$\{StrategySwitch\} id="drones\.switching" \/>/);
});
