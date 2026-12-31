// Run with: node --test tests/test_dashboard_now.cjs
// The Now page: what it makes of the bot's answers, and what it draws.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const read = path => readFileSync(join(__dirname, '../web/static', path), 'utf8');

const context = vm.createContext({console, confirm: () => true, showToast() {}, fmtAgo: s => Math.round(s) + ' s', stratSelect() {}, stratPrestigeText: () => 'never prestiges'});
for (const file of ['vendor/htm-preact-3.1.1.umd.js', 'js/dashboard-format.js', 'js/dashboard-combos.js', 'js/dashboard-targets-store.js',
                    'js/dashboard-targets-view.js', 'js/dashboard-now-store.js', 'js/dashboard-now-view.js']) vm.runInContext(read(file), context);
const plain = value => JSON.parse(JSON.stringify(value));
const run = (code, values) => plain(vm.runInContext(code, Object.assign(context, values)) ?? null);

/* The text and the elements a component draws; hooks need a renderer, so only components without them. */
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
  return {text: words.join(' ').replace(/\s+/g, ' ').trim(), elements};
}

const COMBOS = {switching: true, bombs: [{id: 'veinmorph', label: 'Veinmorpher Bomb', icon: 'bomb_veinmorph'}],
  suits: [{id: 'elixir', label: 'Elixir', icon: 'suit_elixir'}, {id: 'angler', label: 'Angler', icon: ''}],
  rows: [{id: 'star', label: 'Star floor', value: {}}],
  now: {auto: 'veinmorph', pulse: true, clicks: 4, drones: ['elixir', 'angler'], row: 'star', floor: 90, exact: true, backup: false, why: 'Star floor: Veinmorpher Bomb'}};
const target = (upgrade, status, over) => ({upgrade, status, label: upgrade, status_text: '', level: 5, current_level: 2, level_this_prestige: null,
  mode: 'collect_and_buy', per_prestige: false, take_turns: null, ore: null, costs: [], ...over});

test('the floor says why the bot is on it, and when that is not sure', () => {
  const bot = floor => ({detect_floor: {enabled: true, current: 90, stale: false, last_age: 17, ...floor}});
  assert.deepEqual(run('nowFloor(bot, combos)', {bot: bot({}), combos: COMBOS}), {title: 'Floor 90', why: 'On a star floor', age: 17});
  assert.equal(run('nowFloor(bot, combos)', {bot: bot({stale: true}), combos: null}).title, 'Floor 90?');
  for (const floor of [{current: null}, {enabled: false}]) {
    assert.deepEqual(run('nowFloor(bot, combos)', {bot: bot(floor), combos: COMBOS}), {title: 'Floor not known yet', why: '', age: null});
  }
  assert.equal(run('nowFloor(null, null)').why, '');
  assert.equal(run('nowFloor(bot, combos)', {bot: bot({current: 91}), combos: COMBOS}).why, '');   // the decision was about floor 90
});

test('the current target is the active one; done and off targets are not next', () => {
  const rows = [target('a', 'done'), target('b', 'queued'), target('c', 'active'), target('d', 'off'), target('e', 'waiting'), target('f', 'queued'), target('g', 'queued')];
  const got = run('nowTargets(rows)', {rows});
  assert.equal(got.current.upgrade, 'c');
  assert.deepEqual(got.next.map(row => row.upgrade), ['b', 'e', 'f']);
  assert.equal(got.open, 5);
  assert.equal(run('nowTargets(rows)', {rows: rows.slice(0, 2)}).current, null);
});

test('the combo row in use names its bomb, pulse, clicks and drones', () => {
  const got = run('nowCombo(combos)', {combos: COMBOS});
  assert.equal(got.text, 'Veinmorpher \u00b7 pulse \u00b7 4 clicks');
  assert.deepEqual(got.suits.map(suit => [suit.name, suit.icon]), [['Elixir', 'suit_elixir'], ['Angler', '']]);
  assert.equal(run('nowCombo(combos)', {combos: {...COMBOS, now: {...COMBOS.now, backup: true, why: 'no charges'}}}).backup, 'no charges');
  assert.deepEqual(run('nowCombo(combos)', {combos: {...COMBOS, switching: false}}).suits, []);
  assert.equal(run('nowCombo(combos)', {combos: {...COMBOS, now: null}}), null);
  const forced = {...COMBOS, now: {auto: 'veinmorph', row: null, drones: [], why: 'Prestige: Veinmorpher (forced)'}};
  assert.equal(draw('html`<${NowCombo} combos=${combos} />`', {combos: forced}).text, 'Bombs and drones All rows Prestige: Veinmorpher (forced)');
  const paused = {...COMBOS, now: {auto: null, row: 'star', drones: [], why: 'Paused: keeping what is applied'}};
  assert.match(draw('html`<${NowCombo} combos=${combos} />`', {combos: paused}).text, /Star floor In use Paused: keeping what is applied$/);
  const page = draw('html`<${NowCombo} combos=${combos} />`', {combos: COMBOS});
  assert.match(page.text, /Star floor In use Veinmorpher/);
  assert.ok(page.elements.some(e => e.type === 'img' && e.props.alt === 'Elixir'));
});

test('recorded hits read as sentences, newest first, without conditions', () => {
  const say = (hit, name = 'Some workflow') => run('nowHitText(name, hit, combos)', {name, hit, combos: COMBOS});
  assert.deepEqual(['lootbug bought', 'claimed 3 Founders bundle(s)', 'claimed 1 Founders bundle(s)', 'notices dismissed (2 dismissed)',
    'auto-fire switched to veinmorph', 'floor claim: moved to floor 87 (was None)', 'armed Workshop W3 Turns Ores Gold',
    'star levels: aquarius 14 -> 15, draco 1 -> 2', 'archaeology plan: 1 level(s), split set', '3109 crosshair tap(s) in 357s'].map(hit => say(hit)),
  ['Bought from a Lootbug', 'Claimed 3 Founders bundles', 'Claimed 1 Founders bundle', 'Dismissed 2 game notices', 'Auto-fire bomb: Veinmorpher',
    'Moved to floor 87', 'Started on Workshop W3 Turns Ores Gold', 'Star level: Aquarius 14 to 15, Draco 1 to 2',
    'Archaeology: bought 1 level, split set', 'Archaeology: 3109 crosshair taps in 357 s']);
  for (const hit of ['ran', '', "if template_visible('pins/craft_pin_tpl' thr=0.9)"]) assert.equal(say(hit, 'Craft'), 'Craft ran');
  assert.equal(say('gem 7418, cherry 7283', 'Bomb-Rotation'), 'Bomb-Rotation: gem 7418, cherry 7283');
  const bot = {workflows: [{slug: 'a', name: 'A', last_hit: 'ran', last_hit_ts: 100, hits_today: 3}, {slug: 'b', name: 'B', last_hit: '', last_hit_ts: 0},
    {slug: 'c', name: 'C', last_hit: 'ran', last_hit_ts: 300, hits_today: 1}], star_catcher: {last_hit: 'tapped 1 star', last_hit_ts: 200, hits_today: 9}};
  assert.deepEqual(run('nowEvents(bot, null, 2)', {bot}), [{slug: 'c', ts: 300, today: 1, text: 'C ran'}, {slug: 'stars', ts: 200, today: 9, text: 'Stars: tapped 1 star'}]);
  assert.deepEqual(run('nowEvents(null, null, 5)'), []);
});

test('the page draws the target with its bars as a button, and says when there is none', () => {
  const costs = [{resource: 'Tin', icon: null, have: 5e12, need: 1e13, met: false, last: null, age_s: null}];
  const hero = (current, loaded = true) => draw('html`<${NowHero} bot=${bot} combos=${combos} xp=${xp} current=${current} loaded=${loaded} />`',
    {bot: {detect_floor: {enabled: true, current: 90, last_age: 5}, detect_level: {current: 255}}, combos: COMBOS, xp: {level: 254, fraction: 0.299}, current, loaded});
  const shown = hero(target('<b>X</b>', 'active', {costs, status_text: 'farming floor 70'}));
  assert.match(shown.text, /^Floor 90 On a star floor <b>X<\/b> farming floor 70 2 \/ 5 Tin 5\.00e12 \/ 10\.0e12 29% through level 254 Floor read 5 s ago$/);
  assert.equal(shown.elements.find(e => e.type === 'button').props['data-target'], '<b>X</b>');
  assert.match(hero(null).text, /No target is being worked on/);
  assert.doesNotMatch(hero(null, false).text, /No target/);                      // not before the list is there
  const strategy = {active: 'deep', presets: [{name: 'deep', label: 'Deep run', note: 'Follow the stars.'}, {name: 'pets', label: 'Pets', note: ''}], prestige: {}};
  const card = draw('html`<${NowStrategy} strategy=${strategy} />`', {strategy});
  assert.equal(card.elements.find(e => e.type === 'select').props.value, 'deep');
  assert.match(card.text, /Follow the stars\. Now: never prestiges$/);
  assert.match(draw('html`<${NowStrategy} strategy=${strategy} />`', {strategy: {...strategy, store_unavailable: true}}).text, /cannot be read/);
  assert.doesNotMatch(read('js/dashboard-now-view.js') + read('js/dashboard-now-store.js'), /dangerouslySetInnerHTML|innerHTML/);
});
