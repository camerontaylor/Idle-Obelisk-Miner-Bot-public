// Run with: node --test tests/test_dashboard_targets_view.cjs
// The components of the Targets page, drawn to text without a browser.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const read = path => readFileSync(join(__dirname, '../web/static', path), 'utf8');

const context = vm.createContext({console, fmtAgo: s => Math.round(s / 3600) + ' h', confirm: () => true, showToast() {}});
for (const file of ['vendor/htm-preact-3.1.1.umd.js', 'js/dashboard-ui.js', 'js/dashboard-format.js', 'js/dashboard-targets-store.js', 'js/dashboard-targets-view.js']) {
  vm.runInContext(read(file), context);
}
/* A sheet's dialog needs a document; the tests look at what is in it. */
vm.runInContext('Sheet=({title,children})=>html`<section title=${title}>${children}</section>`', context);

/* The elements a component draws: text, and every element's type and props. */
function draw(code, values) {
  Object.assign(context, values);
  const elements = [], words = [];
  (function walk(node) {
    if (node == null || typeof node === 'boolean') return;
    if (Array.isArray(node)) return node.forEach(walk);
    if (typeof node !== 'object') return words.push(String(node));
    if (typeof node.type === 'function') return walk(node.type(node.props));
    elements.push(node);
    walk(node.props.children);
  })(vm.runInContext(code, context));
  return {text: words.join(' ').replace(/\s+/g, ' ').trim(), elements,
    has: name => elements.some(e => String(e.props.class || '').split(' ').includes(name)),
    labels: elements.map(e => e.props['aria-label']).filter(Boolean)};
}
const cost = (resource, over) => ({resource, icon: null, have: null, need: null, met: null, last: null, age_s: null, ...over});
const row = over => ({upgrade: 'a', label: 'Target A', enabled: true, level: 5, mode: 'collect_and_buy', every_prestige: true,
  level_this_prestige: null, take_turns: null, bombs_to_start: 1700, start_at_floor: null, farm_floor: null, skip_if_floor_locked: false,
  when_done: {}, ore: null, note: '', per_prestige: true, cap: 13, current_level: 2, status: 'queued', status_text: '', costs: [],
  defaults: {level: 13, bombs_to_start: 1700}, ...over});
const sheet = (over, state) => draw('html`<${TargetSheet} sheet=${sheet} />`', {sheet: {kind: 'target', upgrade: 'a', row: row(over), draft: {}, gone: false, saving: false, error: '', ...state}});

test('costs show what is known: both amounts, the balance alone, an old reading, or the name', () => {
  const bars = (...costs) => draw('html`<${CostBars} costs=${costs} />`', {costs});
  assert.equal(bars(cost('Tin', {have: 5e12, need: 1e13, met: false})).text, 'Tin 5.00e12 / 10.0e12');
  const alone = bars(cost('Tin', {have: 5e12}), cost('Ransomite'));
  assert.match(alone.text, /^Tin 5\.00e12 Ransomite The cost of the next level is read/);
  assert.ok(!alone.has('tgt-bar'));                                // no cost, nothing to fill
  const old = bars(cost('Quartz', {need: 1e13, last: 3.6e16, age_s: 7200}), cost('Lapis', {last: 3.6e16, age_s: 7200}));
  assert.match(old.text, /^Quartz 36\.0e15 , 2 h ago \/ 10\.0e12 Lapis 36\.0e15 , 2 h ago/);
  assert.equal(old.elements.filter(e => e.props.class === 'tgt-old').length, 2);
  assert.ok(old.elements.some(e => e.props.style?.width === '0%') && !old.has('met'));      // an old reading never counts as met
  assert.equal(bars(cost('Tin', {need: 1e13})).text, 'Tin ? / 10.0e12');
  assert.ok(bars(cost('Tin', {have: 2e13, need: 1e13, met: true})).has('met'));
});

test('a row names a resource only where its icon or its amount is missing', () => {
  const amounts = costs => draw('html`<${CostAmounts} costs=${costs} />`', {costs});
  const both = amounts([cost('Tin', {icon: 'tin_bar', have: 5e12})]);
  assert.equal(both.text, '5.00e12');
  assert.equal(both.elements.find(e => e.type === 'img').props.src, '/static/images/game/tin_bar.png');
  assert.equal(amounts([cost('Tin', {icon: 'tin_bar'}), cost('New ore', {have: 7})]).text, 'Tin New ore 7');
});

test('a row shows its level, notes and cleaned status; read-only without its handlers', () => {
  const values = {row: row({label: '<b>', status_text: "farming floor 70 for ['Volcano veins']", take_turns: 5}), open: () => {}};
  const shown = draw('html`<${TargetRow} row=${row} place=${1} />`', values);
  assert.equal(shown.text, '1 <b> farming floor 70 for Volcano veins · every prestige · 5 at a time 2 / 5');      // text, never markup
  assert.ok(!shown.elements.some(e => e.type === 'button'));
  assert.equal(draw('html`<${TargetRow} row=${row} onOpen=${open} />`', values).elements.filter(e => e.type === 'button').length, 1);
  const files = read('js/dashboard-targets-view.js') + read('js/dashboard-targets-store.js');
  assert.doesNotMatch(files, /dangerouslySetInnerHTML|innerHTML/);
});

test('the sheet offers every option where it applies', () => {
  const all = sheet({}).text;
  for (const title of ['Stop at level', 'What to do', 'On', 'Every prestige', 'Level for this run only', 'Move to top', 'Mark as done', 'Current level',
    'Take turns', 'Bombs to start', 'Start at floor', 'Farm on floor', 'Skip while the farm floor is locked', 'When done, change settings', 'Note',
    'Remove from the list', 'Cancel', 'Save']) assert.ok(all.includes(title), title);
  assert.ok(!sheet({per_prestige: false}).text.includes('Level for this run only'));
  assert.ok(!sheet({status: 'done'}).text.includes('Mark as done'));
  const challenge = sheet({ore: 'Tin', per_prestige: false}).text;
  for (const title of ['Collect only', 'Stop at level', 'Level for this run only', 'Farm on floor']) assert.ok(!challenge.includes(title), title);
  assert.ok(challenge.includes('0 starts the challenge again'));
});

test('the sheet shows the draft over the saved values, a problem, and a target that is gone', () => {
  const input = (drawn, label) => drawn.elements.find(e => e.type === 'input' && e.props['aria-label'] === label).props;
  assert.equal(input(sheet({}), 'Stop at level').value, '5');
  assert.equal(input(sheet({}, {draft: {level: ''}}), 'Stop at level').value, '');
  assert.deepEqual([input(sheet({}), 'Bombs to start').value, input(sheet({}), 'Bombs to start').placeholder], ['', 1700]);
  assert.ok(sheet({}, {error: 'refused'}).text.includes('refused'));
  const gone = sheet({}, {gone: true});
  assert.ok(gone.text.includes('no longer in the list') && gone.text.includes('Close') && !gone.text.includes('Save'));
  assert.ok(sheet({}, {saving: true}).elements.find(e => e.type === 'fieldset').props.disabled);
});

test('Add searches names and resources and leaves out what is listed', () => {
  const entry = (upgrade, label, costs, over) => ({upgrade, label, costs, cap: 9, per_prestige: false, needs_ore: false, level_from_game: false, ...over});
  const add = (state, rows = []) => draw('html`<${AddSheet} sheet=${sheet} rows=${rows} catalog=${catalog} />`', {rows,
    catalog: [entry('a', 'Bar Output', ['Tin']), entry('b', 'Gild Statues', ['Copper', 'gems']), entry('c', 'Exp Gain', ['Tin'], {per_prestige: true})],
    sheet: {kind: 'add', query: '', pick: null, draft: {}, saving: false, error: '', ...state}});
  assert.match(add({}).text, /Lost on prestige Exp Gain Tin Permanent Bar Output Tin Gild Statues Copper, gems/);
  assert.match(add({query: 'GEMS gild'}).text, /^Permanent Gild Statues/);
  assert.ok(!add({}, [{upgrade: 'b'}]).text.includes('Gild'));
  assert.match(add({query: 'zzz'}).text, /Nothing found/);
  assert.ok(add({pick: entry('b', 'Gild Statues', [])}).labels.includes('Current level'));
  assert.ok(!add({pick: entry('b', 'Gild Statues', [], {level_from_game: true})}).labels.includes('Current level'));
});
