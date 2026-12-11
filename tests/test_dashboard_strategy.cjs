// Run with: node --test tests/test_dashboard_strategy.cjs
// The Home "Strategy" card: the stored Buy All limit and the derived
// "every pass" flag (pets/happybot) must read as two different things.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const read = path => readFileSync(join(__dirname, '..', path), 'utf8');
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

function render(payload) {
  const els = {'strat-top': {innerHTML: ''}, 'strat-rows': {innerHTML: ''}};
  const ctx = {document: {getElementById: id => els[id] ?? null, activeElement: null},
               esc, jsArg: JSON.stringify, showToast() {}, fetch() {}, confirm: () => true};
  vm.createContext(ctx);
  vm.runInContext(read('web/static/js/dashboard-strategy.js'), ctx);
  vm.runInContext(`stratRender(${JSON.stringify(payload)})`, ctx);
  return els['strat-rows'].innerHTML;
}

const field = (key, label, value) => ({key, label, kind: 'int', value, preset_value: value,
                                      changed: false, min: 0, max: 1000, group: 'Buying',
                                      hint: 'hint', editable: true});
const payload = (extra) => ({
  active: 'deep', presets: [], prestige: {rule: 'never', at_level: 0, source: ''},
  floor_mode: 'veinmorph', buy_all_unlimited: false,
  fields: [field('buy.upgrades', 'Buy upgrades', 1),
           field('buy.buy_all_passes', 'Buy All passes (0 = no limit)', 0),
           field('buy.sell_surplus', 'Sell surplus ore', 0)],
  changed: false, ...extra});

test('the stored limit and the derived every-pass row sit together, off by default', () => {
  const rows = render(payload());
  assert.match(rows, /Buy All passes \(0 = no limit\)/);
  assert.match(rows, /Buy All every pass \(pets\/happybot\)/);
  assert.match(rows, /derived from the floor mode/);
  assert.ok(rows.indexOf('Buy All passes (0 = no limit)') < rows.indexOf('Buy All every pass (pets/happybot)'));
  assert.match(rows, /id="strat-row-buy-all-unlimited"[\s\S]*<span class="strat-value">Off<\/span>/);
});

test('the derived row reads On on a pets or happybot preset', () => {
  const rows = render(payload({buy_all_unlimited: true}));
  assert.match(rows, /<span class="strat-value">On<\/span>/);
});

test('no derived row when the stored field is not on the card', () => {
  const rows = render(payload({fields: [field('buy.upgrades', 'Buy upgrades', 1)]}));
  assert.doesNotMatch(rows, /Buy All every pass/);
});
