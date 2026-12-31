// Run with: node --test tests/test_dashboard_targets.cjs
// The store of the Targets page: what a change sends, the order it saves, drafts, and when rows may change.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const source = readFileSync(join(__dirname, '../web/static/js/dashboard-targets-store.js'), 'utf8');
const tick = () => new Promise(resolve => setTimeout(resolve));
const plain = value => JSON.parse(JSON.stringify(value));

const row = (upgrade, over) => ({upgrade, label: upgrade.toUpperCase(), enabled: true, level: 5, mode: 'collect_and_buy',
  every_prestige: true, level_this_prestige: null, take_turns: null, bombs_to_start: 1700, start_at_floor: null,
  farm_floor: null, skip_if_floor_locked: false, when_done: {}, ore: null, note: '', per_prestige: true, cap: 13,
  current_level: 2, status: 'queued', status_text: '', costs: [], wanted_level: 13, ...over,
  defaults: {level: 13, mode: 'collect_and_buy', bombs_to_start: 1700, level_this_prestige: null, take_turns: null,
    start_at_floor: null, farm_floor: null, when_done: {}, note: '', enabled: true, every_prestige: true, skip_if_floor_locked: false}});

/* `reply(method, url, body)` returns the answer's data, or a promise of it; without one every change works. */
async function open(rows, reply) {
  const h = {rows, reply, sent: [], said: [], asked: [], answer: true, draws: 0};
  const context = vm.createContext({console, fetch: async (url, options) => {
    if (!options.method) return {json: async () => (h.poll ? h.poll() : {ok: true, targets: h.rows, catalog: h.catalog || []})};
    const body = JSON.parse(options.body);
    h.sent.push([options.method, url, body]);
    const data = h.reply ? await h.reply(options.method, url, body) : {ok: true, targets: h.rows};
    return {json: async () => data};
  }});
  vm.runInContext(source, context);
  context.hooks = {ask: text => { h.asked.push(text); return h.answer; }, say: (text, bad) => h.said.push([text, !!bad])};
  h.store = vm.runInContext('createTargetsStore(hooks)', context);
  h.store.subscribe(() => h.draws++);
  h.names = () => h.store.get().rows.map(r => r.upgrade);
  h.sheet = () => h.store.get().sheet;
  await h.store.load();
  return h;
}

test('Save sends one PATCH with only the fields that differ; null for a default; the counted level goes on its own', async () => {
  const h = await open([row('a')]);
  const save = async draft => {
    h.store.openTarget('a');
    for (const [field, value] of Object.entries(draft)) h.store.edit(field, value);
    await h.store.save();
    assert.equal(h.sheet(), null);
  };
  await save({level: '7'});
  await save({level: '5'});                                       // the saved value
  await save({bombs_to_start: ''});                               // already the default
  await save({level: ''});
  await save({current_level: '4'});
  await save({current_level: ''});                                // it has no default
  await save({level: '9', mode: 'buy_only', enabled: false, note: ' x ', farm_floor: ''});
  assert.deepEqual(h.sent, [['PATCH', '/api/targets/a', {level: 7}], ['PATCH', '/api/targets/a', {level: null}],
    ['PUT', '/api/targets/a/progress', {level: 4}],
    ['PATCH', '/api/targets/a', {level: 9, mode: 'buy_only', enabled: false, note: 'x'}]]);
});

test('typed values are checked before they are sent, and the sheet says what is wrong', async () => {
  const h = await open([row('a')]);
  h.store.openTarget('a');
  for (const [field, value, message] of [['level', '2.5', /whole number/], ['when_done', '{oops', /expected/], ['when_done', '[1]', /expected/]]) {
    h.store.edit(field, value);
    await h.store.save();
    assert.match(h.sheet().error, message);
    assert.equal(h.sheet().draft[field], value);
    h.store.edit(field, '');
    assert.equal(h.sheet().error, '');
  }
  assert.equal(h.sent.length, 0);
  h.store.change({draft: {}});
  h.store.edit('farm_floor', ' 70 ');
  h.store.edit('when_done', '{"stars":{"STAR_PRIORITY":["deepest"]}}');
  await h.store.save();
  assert.deepEqual(h.sent.map(s => s[2]), [{farm_floor: 70, when_done: {stars: {STAR_PRIORITY: ['deepest']}}}]);
});

test('a draft survives polls; untouched fields follow the bot', async () => {
  const h = await open([row('a')]);
  h.store.openTarget('a');
  h.store.edit('level', '7');
  h.rows = [row('a', {level: 6, current_level: 3})];
  await h.store.load();
  assert.equal(h.sheet().draft.level, '7');
  assert.equal(h.sheet().row.current_level, 3);
  await h.store.save();
  assert.deepEqual(h.sent, [['PATCH', '/api/targets/a', {level: 7}]]);
});

test('a failed Save keeps the sheet and its draft, shows why, and the next Save works', async () => {
  const h = await open([row('a')], async () => { throw new TypeError('offline'); });
  h.store.openTarget('a');
  h.store.edit('level', '7');
  await h.store.save();
  assert.deepEqual([h.sheet().error, h.sheet().saving, h.sheet().draft.level], ['offline', false, '7']);
  h.reply = () => ({ok: false, error: 'refused'});
  await h.store.save();
  assert.equal(h.sheet().error, 'refused');
  h.reply = null;
  await h.store.save();
  assert.equal(h.sheet(), null);
  assert.equal(h.sent.length, 3);
});

test('when only the counted level fails, the next Save sends that alone', async () => {
  const h = await open([row('a')], (method, _url, body) => {
    if (method === 'PUT') return {ok: false, error: 'refused'};
    h.rows = [row('a', body)];
    return {ok: true, targets: h.rows};
  });
  h.store.openTarget('a');
  h.store.edit('level', '7');
  h.store.edit('current_level', '4');
  h.store.hold('finger');                                         // the tap on Save
  await h.store.save();
  assert.equal(h.sheet().error, 'refused');
  h.store.release('finger');
  await h.store.save();
  assert.deepEqual(h.sent.map(s => s[0]), ['PATCH', 'PUT', 'PUT']);
});

test('while a Save runs, edits and a second Save are refused; one closed meanwhile reports as a message', async () => {
  let answer;
  const h = await open([row('a'), row('b')], () => new Promise(resolve => { answer = resolve; }));
  h.store.openTarget('a');
  h.store.edit('level', '7');
  const saving = h.store.save();
  h.store.edit('level', '8');
  h.store.save();
  await tick();
  assert.equal(h.sent.length, 1);
  assert.equal(h.sheet().draft.level, '7');
  h.store.close();
  h.store.openTarget('b');
  answer({ok: false, error: 'refused'});
  await saving;
  assert.deepEqual([h.sheet().upgrade, h.sheet().error], ['b', '']);        // the other sheet is left alone
  assert.deepEqual(h.said, [['Not changed: refused', true]]);
});

test('a target another client removed while its sheet is open: the sheet stays, says so and sends nothing', async () => {
  const h = await open([row('a'), row('b')]);
  h.store.openTarget('a');
  h.store.edit('level', '7');
  h.rows = [row('b')];
  await h.store.load();
  assert.deepEqual([h.sheet().gone, h.sheet().row.label, h.sheet().draft.level], [true, 'A', '7']);
  await h.store.save();
  assert.equal(h.sent.length, 0);
  h.rows = [row('a'), row('b')];                                  // put back
  await h.store.load();
  assert.equal(h.sheet().gone, false);
});

test('moving a target leaves the done and the off ones in their places', async () => {
  const h = await open([row('a'), row('done1', {status: 'done'}), row('b'), row('off1', {status: 'off'}), row('c'), row('done2', {status: 'done'})]);
  const moved = h.store.moveTo('c', 0);
  assert.deepEqual(h.names(), ['c', 'done1', 'a', 'off1', 'b', 'done2']);        // shown at once
  h.rows = plain(h.store.get().rows);
  await moved;
  await h.store.moveBy('c', -1);                                  // already first: nothing to save
  await h.store.moveBy('off1', 1);                                // not in the order
  assert.deepEqual(h.sent, [['POST', '/api/targets/order', {order: ['c', 'done1', 'a', 'off1', 'b', 'done2']}]]);
});

test('Move to top goes past the off targets and saves the draft first', async () => {
  const h = await open([row('off1', {status: 'off'}), row('done1', {status: 'done'}), row('a'), row('b')]);
  h.store.openTarget('b');
  h.store.edit('level', '7');
  h.store.edit('current_level', '3');
  await h.store.moveToTop();
  assert.deepEqual(h.sent, [['PATCH', '/api/targets/b', {level: 7}], ['PUT', '/api/targets/b/progress', {level: 3}],
    ['POST', '/api/targets/order', {order: ['b', 'done1', 'off1', 'a']}]]);
  assert.equal(h.sheet(), null);
});

test('an order that is not saved goes back and says so', async () => {
  const h = await open([row('a'), row('b')], () => ({ok: false, error: 'refused'}));
  const moving = h.store.moveTo('b', 0);
  assert.deepEqual(h.names(), ['b', 'a']);
  await moving;
  assert.deepEqual(h.names(), ['a', 'b']);
  assert.deepEqual(h.said, [['Order not saved: refused', true]]);
});

test('a move back during a save is sent too, after the first', async () => {
  const answers = [], h = await open([row('a'), row('b')], () => new Promise(resolve => answers.push(resolve)));
  const moves = [h.store.moveBy('b', -1), h.store.moveBy('b', -1), h.store.moveBy('b', 1)];
  await tick();
  assert.deepEqual(h.sent.map(s => s[2].order), [['b', 'a']]);
  answers[0]({ok: true, targets: [row('b'), row('a')]});
  await tick();
  assert.deepEqual(h.sent.map(s => s[2].order), [['b', 'a'], ['a', 'b']]);
  assert.deepEqual(h.names(), ['a', 'b']);                        // the first answer does not flash
  answers[1]({ok: true, targets: [row('a'), row('b')]});
  await Promise.all(moves);
  assert.deepEqual(h.names(), ['a', 'b']);
});

test('an answer that comes while a finger is down is shown once it lifts, also after a failure', async () => {
  for (const ok of [true, false]) {
    let answer;
    const h = await open([row('a'), row('b')], () => new Promise(resolve => { answer = resolve; }));
    const moving = h.store.moveTo('b', 0);
    await tick();
    h.store.hold('finger');
    h.store.hold('drag');
    const shown = h.store.get().rows;
    answer(ok ? {ok, targets: [row('new')]} : {ok, error: 'refused'});
    await moving;
    await h.store.load();                                         // no poll either
    assert.equal(h.store.get().rows, shown);
    h.store.release('drag');
    assert.equal(h.store.get().rows, shown);
    h.store.release('finger');
    assert.deepEqual(h.names(), ok ? ['new'] : ['a', 'b']);
  }
});

test('a poll asked before a change does not bring the old list back', async () => {
  const h = await open([row('a')]);
  let polled;
  h.poll = () => new Promise(resolve => { polled = resolve; });
  const polling = h.store.load();
  await tick();
  h.rows = [row('a', {level: 7})];
  h.store.openTarget('a');
  h.store.edit('level', '7');
  await h.store.save();
  polled({ok: true, targets: [row('a')], catalog: []});
  await polling;
  assert.equal(h.store.get().rows[0].level, 7);
});

test('an unreadable list keeps the last rows and shows the error', async () => {
  const h = await open([row('a')]);
  h.poll = () => ({ok: false, targets: [], error: 'line 3'});
  await h.store.load();
  assert.deepEqual([h.names(), h.store.get().error], [['a'], 'line 3']);
});

test('steppers start at the shown or the empty value and stop at the lowest', async () => {
  const h = await open([row('a')]);
  h.store.openTarget('a');
  const step = (...args) => { h.store.step(...args); return h.sheet().draft[args[0]]; };
  assert.equal(step('level', 1, '5', 13), '6');
  assert.equal(step('level', -1, '1', 13), '1');
  assert.equal(step('level_this_prestige', 1, '', 5), '6');
  assert.equal(step('farm_floor', 1, '', 'auto'), '1');
  assert.equal(step('current_level', -1, '0', '?'), '0');
});

test('Mark as done asks, sends a goal still in the draft first, and not the counted level', async () => {
  const h = await open([row('a', {wanted_level: 28})]);
  h.store.openTarget('a');
  h.answer = false;
  await h.store.markDone();
  assert.equal(h.sent.length, 0);
  h.answer = true;
  await h.store.markDone();
  assert.deepEqual(h.sent, [['PUT', '/api/targets/a/progress', {done: true}]]);
  h.store.openTarget('a');
  h.store.edit('level', '11');
  h.store.edit('current_level', '3');
  await h.store.markDone();
  assert.deepEqual(h.sent.slice(1), [['PATCH', '/api/targets/a', {level: 11}], ['PUT', '/api/targets/a/progress', {done: true}]]);
  h.reply = () => ({ok: false, error: 'refused'});
  h.store.openTarget('a');
  h.store.edit('level', '12');
  await h.store.markDone();
  assert.equal(h.sent.length, 4);                                 // the goal was refused: not marked as done
  assert.equal(h.sheet().error, 'refused');
});

test('Remove asks first', async () => {
  const h = await open([row('a')]);
  h.store.openTarget('a');
  h.answer = false;
  await h.store.remove();
  assert.equal(h.sent.length, 0);
  h.answer = true;
  h.rows = [];
  await h.store.remove();
  assert.deepEqual([h.sent, h.sheet(), h.names()], [[['DELETE', '/api/targets/a', {}]], null, []]);
});

test('adding a target sends a current level only when one was typed', async () => {
  const item = {upgrade: 'a', label: 'A', cap: 9, needs_ore: false, level_from_game: false, costs: []};
  const h = await open([]);
  const add = async (pick, draft) => {
    h.sent.length = 0;
    h.store.openAdd();
    h.store.change({pick});
    for (const [field, value] of Object.entries(draft)) h.store.edit(field, value);
    await h.store.add();
    assert.equal(h.sent.length, 1);                               // one request: never listed at a wrong level
    return h.sent[0][2];
  };
  assert.deepEqual(await add(item, {}), {upgrade: 'a', level: 9});
  assert.deepEqual(await add(item, {current_level: '0', first: true}), {upgrade: 'a', level: 9, current_level: 0, position: 0});
  assert.deepEqual(await add(item, {current_level: '4', level: '6'}), {upgrade: 'a', level: 6, current_level: 4});
  assert.deepEqual(await add({...item, cap: 1}, {}), {upgrade: 'a'});
  assert.deepEqual(await add({...item, needs_ore: true}, {ore: 'Tin'}), {upgrade: 'a', ore: 'Tin'});
  h.reply = () => ({ok: false, error: 'no such ore'});
  await add({...item, needs_ore: true}, {ore: 'Tun'});
  assert.deepEqual([h.sheet().error, h.sheet().draft.ore], ['no such ore', 'Tun']);
});
