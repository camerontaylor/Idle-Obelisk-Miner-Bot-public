// Run with: node --test tests/test_dashboard_targets.cjs
// The Targets view: what a change sends, the order it saves, and that rows stay put while in use.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const source = readFileSync(join(__dirname, '../web/static/js/dashboard-targets.js'), 'utf8');
const format = readFileSync(join(__dirname, '../web/static/js/dashboard-format.js'), 'utf8');
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

const row = (upgrade, over) => ({upgrade, label: upgrade, enabled: true, level: 5, mode: 'collect_and_buy',
  every_prestige: true, level_this_prestige: null, take_turns: null, bombs_to_start: 1700, start_at_floor: null,
  farm_floor: null, skip_if_floor_locked: false, when_done: {}, ore: null, note: '', per_prestige: true, cap: 13,
  current_level: 2, status: 'queued', status_text: '', costs: [], wanted_level: 13, ...over,
  defaults: {level: 13, mode: 'collect_and_buy', bombs_to_start: 1700, level_this_prestige: null, take_turns: null}});

function view(rows, fetchReply) {
  const sent = [], toasts = [];
  const context = vm.createContext({esc, fmtAgo: s => Math.round(s/3600)+' h', setTimeout, clearTimeout, console, confirm: () => true,
    showToast: (text, bad) => toasts.push([text, !!bad]),
    document: {activeElement: null, getElementById: () => null, querySelectorAll: () => []},
    fetch: (url, options) => { sent.push([options.method, url, JSON.parse(options.body)]);
      return fetchReply ? fetchReply() : Promise.resolve({json: () => ({ok: true, targets: rows})}); }});
  vm.runInContext(format, context);
  vm.runInContext(source, context);
  const drawn = context.drawn = [];
  vm.runInContext("tgtRender=()=>{drawn.push('render');};tgtShow=data=>{drawn.push(data.mark||'show');};", context);
  context.rows = rows;
  vm.runInContext('tgtRows=rows', context);
  return {sent, toasts, drawn, context, run: code => vm.runInContext(code, context)};
}

test('a change sends only its field; an unchanged or default value sends nothing', async () => {
  const v = view([row('a')]);
  await v.run("tgtSave('a','level',7)");
  await v.run("tgtSave('a','level',5)");
  await v.run("tgtSave('a','bombs_to_start',null)");
  await v.run("tgtSave('a','level',null)");
  await v.run("tgtSave('a','current_level',4)");
  assert.deepEqual(v.sent, [['PATCH','/api/targets/a',{level:7}], ['PATCH','/api/targets/a',{level:null}],
                            ['PUT','/api/targets/a/progress',{level:4}]]);
});

test('typed values are checked before they are sent', async () => {
  const v = view([row('a')]);
  const input = (field, kind, value) => {
    v.context.input = {value, dataset: {upgrade: 'a', field, kind}};
    return v.run('tgtInput(input)');
  };
  await input('level', 'int', '2.5');
  await input('when_done', 'json', '{oops');
  assert.equal(v.sent.length, 0);
  assert.equal(v.toasts.filter(t => t[1]).length, 2);
  await input('farm_floor', 'int', ' 70 ');
  await input('when_done', 'json', '{"stars":{"STAR_PRIORITY":["deepest"]}}');
  assert.deepEqual(v.sent.map(s => s[2]), [{farm_floor: 70}, {when_done: {stars: {STAR_PRIORITY: ['deepest']}}}]);
});

test('reordering the open targets leaves the done ones in their places', async () => {
  const v = view([row('a'), row('done1', {status: 'done'}), row('b'), row('c'), row('done2', {status: 'done'})]);
  await v.run("tgtMove('c',-99)");
  await v.run("tgtMove('c',-1)");                                 // already first: nothing to save
  assert.deepEqual(v.sent, [['POST','/api/targets/order',{order: ['c','done1','a','b','done2']}]]);
});

test('no redraw while a finger is down, a field is edited or a save runs; a failed save ends the wait', async () => {
  const v = view([row('a')], () => Promise.reject(new TypeError('offline')));
  assert.equal(v.run('tgtBusy()'), false);
  assert.equal(v.run('tgtPointerDown=true;tgtBusy()'), true);
  v.run('tgtPointerDown=false');
  v.context.document.activeElement = {tagName: 'INPUT', closest: () => ({})};
  assert.equal(v.run('tgtBusy()'), true);
  v.context.document.activeElement = null;
  const saving = v.run("tgtSave('a','level',7)");
  assert.equal(v.run('tgtBusy()'), true);
  await saving;
  assert.equal(v.run('tgtBusy()'), false);
  assert.deepEqual(v.toasts, [['Not changed: offline', true]]);
});

test('an answer that comes while the rows are in use is drawn once they are free', async () => {
  const input = {tagName: 'INPUT', closest: () => ({})};
  const holds = [v => { v.run('tgtPointerDown=true'); return () => v.run('tgtPointerDown=false'); },
                 v => { v.context.document.activeElement = input; return () => { v.context.document.activeElement = null; }; }];
  for (const hold of holds) for (const ok of [true, false]) {
    let answer;
    const v = view([row('a')], () => new Promise(resolve => { answer = resolve; }));
    const free = hold(v), saving = v.run("tgtSave('a','level',7)");
    await new Promise(resolve => setTimeout(resolve));
    answer({json: () => ok ? {ok, mark: 'latest', targets: []} : {ok, error: 'refused'}});
    await saving;
    await new Promise(resolve => setTimeout(resolve, 150));
    assert.deepEqual([...v.drawn], []);
    free();
    await new Promise(resolve => setTimeout(resolve, 150));
    assert.deepEqual([...v.drawn], [ok ? 'latest' : 'render']);
  }
});

test('costs show what is known: both amounts, the balance alone, an old reading, or the name', () => {
  const v = view([]), text = html => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
  const cost = (resource, over) => ({resource, have: null, need: null, met: null, last: null, age_s: null, ...over});
  const draw = (...costs) => { v.context.r = row('a', {costs}); return v.run('tgtCosts(r)'); };
  assert.equal(text(draw(cost('Tin', {have: 5e12, need: 1e13, met: false}))), 'Tin 5.00e12 / 10.0e12');
  assert.equal(text(draw(cost('Tin', {have: 5e12}), cost('Ransomite'))), 'Tin 5.00e12 Ransomite');
  assert.ok(!draw(cost('Tin', {have: 5e12})).includes('tgt-bar'));                 // no cost, nothing to fill
  const old = draw(cost('Lapis', {last: 3.6e16, age_s: 7200}), cost('Quartz', {need: 1e13, last: 3.6e16, age_s: 7200}));
  assert.equal(text(old), 'Quartz 36.0e15, 2 h ago / 10.0e12 Lapis 36.0e15, 2 h ago');
  assert.equal((old.match(/tgt-old/g) || []).length, 2);
  assert.ok(old.includes('width:0%') && !old.includes('met'));                     // an old reading never counts as met
  assert.equal(text(draw(cost('Tin', {need: 1e13}))), 'Tin ? / 10.0e12');
});

test('adding a target sends a current level only when one was typed', async () => {
  for (const [typed, level] of [['', undefined], ['0', 0], ['4', 4]]) {
    const v = view([]);
    const fields = {'tgt-add-upgrade': 'a', 'tgt-add-level': '9', 'tgt-add-current': typed, 'tgt-add-where': 'end'};
    v.context.document.getElementById = id => ({value: fields[id]});
    v.run("tgtCatalog=[{upgrade:'a',label:'A',cap:9,needs_ore:false,level_from_game:false}]");
    await v.run('addTarget()');
    assert.equal(v.sent.length, 1);                             // one request: never listed at a wrong level
    assert.equal(v.sent[0][2].current_level, level);
  }
});

test('an edit back to the shown value during a save is sent too, after the first', async () => {
  const answers = [], v = view([row('a')], () => new Promise(resolve => answers.push(resolve)));
  const tick = () => new Promise(resolve => setTimeout(resolve)), ok = {json: () => ({ok: true, targets: []})};
  const saves = [v.run("tgtSave('a','level',7)"), v.run("tgtSave('a','level',7)"), v.run("tgtSave('a','level',5)")];
  await tick();
  assert.deepEqual(v.sent.map(s => s[2]), [{level: 7}]);
  answers[0](ok);
  await tick();
  assert.deepEqual(v.sent.map(s => s[2]), [{level: 7}, {level: 5}]);
  answers[1](ok);
  await Promise.all(saves);
  assert.equal(v.run('tgtSent.size'), 0);
});

test('mark as done sends the whole target; a done row is not offered it', async () => {
  const v = view([row('a', {wanted_level: 28})]);
  v.context.r = v.context.rows[0];
  assert.ok(v.run('tgtOptions(r)').includes('Mark as done'));
  await v.run("tgtClick({target: {closest: () => ({dataset: {act: 'done', upgrade: 'a'}})}})");
  assert.deepEqual(v.sent, [['PUT', '/api/targets/a/progress', {done: true}]]);
  v.run("tgtRows[0].level=9");                                  // a goal still held by a stepper
  v.context.input = {value: '11', dataset: {upgrade: 'a', field: 'level'}, parentElement: null};
  v.run("tgtTimers['a/level']={input,timer:setTimeout(()=>{},9e4)}");
  await v.run("tgtClick({target: {closest: () => ({dataset: {act: 'done', upgrade: 'a'}})}})");
  await new Promise(resolve => setTimeout(resolve, 20));        // the two writes go one after the other
  assert.deepEqual(v.sent.slice(1), [['PATCH', '/api/targets/a', {level: 11}],   // the goal first
                                     ['PUT', '/api/targets/a/progress', {done: true}]]);
  assert.equal(v.run('Object.keys(tgtTimers).length'), 0);
  v.context.r = row('a', {status: 'done'});
  assert.ok(!v.run('tgtOptions(r)').includes('Mark as done'));
});

test('a row shows its level, chips and escaped text; per-prestige options only where they apply', () => {
  const v = view([]);
  v.context.r = row('a', {label: '<b>', status_text: "farming floor 70 for ['Volcano veins']", take_turns: 5,
    costs: [{resource: 'Tin', have: 5e12, need: 1e13, met: false}]});
  const html = v.run('tgtRowHtml(r,1)');
  assert.ok(html.includes('&lt;b&gt;') && !html.includes('<b><b>'));
  assert.ok(html.includes('farming floor 70 for Volcano veins'));
  assert.ok(html.includes('5 at a time') && html.includes('every prestige') && html.includes('5.00e12 / 10.0e12'));
  assert.ok(v.run('tgtOptions(r)').includes('Level for this run only'));
  v.context.r = row('p', {per_prestige: false});
  assert.ok(!v.run('tgtOptions(r)').includes('Level for this run only'));
  v.context.r = row('c', {ore: 'Tin', per_prestige: false});
  assert.ok(!v.run('tgtOptions(r)').includes('Collect only'));
});
