// Run with: node --test tests/test_dashboard_tags.cjs
// The ordered tag list (registry kind "tags", STAR_PRIORITY): what an edit makes of the list,
// what the widget shows, and that the Settings tab and the Run settings card send the list.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const read = name => readFileSync(join(__dirname, '../web/static/js', name), 'utf8');
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const jsArg = value => esc(JSON.stringify(String(value)));

const FIELD = {key: 'STAR_PRIORITY', kind: 'tags', section: 'stars', label: 'Star priority', hint: 'h',
  restart_required: false, groups: [{label: 'Meta', tags: ['cheapest', 'deepest']},
    {label: 'Worlds', tags: ['w1', 'w2']}, {label: 'Stars', tags: ['orion']}]};

function page(extra) {
  const nodes = {};
  const node = id => nodes[id] || (nodes[id] = {id, innerHTML: '', value: '', dataset: {}, hidden: false,
    classList: {toggle(){}}, setAttribute(){}});
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc, jsArg, console, setTimeout: () => 0, clearTimeout(){}, setInterval(){},
    document: {activeElement: null, hidden: false, getElementById: node, querySelectorAll: () => [],
      addEventListener(){}, body: {classList: {toggle(){}}}}, ...extra});
  vm.runInContext(read('dashboard-tags.js'), context);
  return {context, node, run: code => vm.runInContext(code, context)};
}

test('add appends, remove deletes, earlier moves one place; a repeat or an unknown action changes nothing', () => {
  const {context} = page();
  const apply = (value, act, tag) => Array.from(context.tagListApply(value, act, tag));
  assert.deepEqual(apply(['w1'], 'add', 'orion'), ['w1', 'orion']);
  assert.deepEqual(apply(['w1'], 'add', 'w1'), ['w1']);
  assert.deepEqual(apply(['w1'], 'add', ''), ['w1']);
  assert.deepEqual(apply(['w1', 'w2', 'orion'], 'del', 'w2'), ['w1', 'orion']);
  assert.deepEqual(apply(['w1', 'w2', 'orion'], 'up', 'orion'), ['w1', 'orion', 'w2']);
  assert.deepEqual(apply(['w1', 'w2'], 'up', 'w1'), ['w1', 'w2']);
  assert.deepEqual(apply(['w1'], 'del', 'orion'), ['w1']);
  const value = ['w1', 'w2'];
  context.tagListApply(value, 'del', 'w1');
  assert.deepEqual(value, ['w1', 'w2']);                 // the input is not changed
});

test('the widget numbers the chips, groups the choices, disables chosen ones and names the implicit last entry', () => {
  const {context} = page();
  const html = context.tagListHtml('t', FIELD, ['w1', 'orion'], 'Star priority', null);
  assert.match(html, /<span class="tag-n">1<\/span>w1/);
  assert.match(html, /<span class="tag-n">2<\/span>orion/);
  assert.match(html, /aria-label="Move w1 earlier" disabled/);
  assert.doesNotMatch(html, /aria-label="Move orion earlier" disabled/);
  assert.match(html, /<optgroup label="Meta">.*<optgroup label="Worlds">.*<optgroup label="Stars">/);
  assert.match(html, /<option value="w1" disabled>/);
  assert.match(html, /<option value="w2">/);
  assert.match(html, /tag-tail[^>]*>then deepest</);
  assert.match(context.tagListHtml('e', FIELD, [], 'Star priority', null), /tag-tail[^>]*>deepest</);
  assert.doesNotMatch(context.tagListHtml('d', FIELD, ['deepest'], 'Star priority', null), /tag-tail/);
  assert.doesNotMatch(context.tagListHtml('o', {...FIELD, key: 'OTHER'}, [], 'Other', null), /tag-tail/);
});

test('an edit redraws the widget and reports the new list; setting a value reports nothing', () => {
  const {context, node, run} = page();
  const seen = [];
  context.seen = seen;
  node('t').innerHTML = context.tagListHtml('t', FIELD, ['w1'], 'Star priority', list => seen.push(Array.from(list)));
  run("tagListAct('t','add','orion')");
  run("tagListAct('t','add','orion')");                 // already there: no report
  run("tagListAct('t','up','orion')");
  run("tagListAct('t','del','w1')");
  assert.deepEqual(seen, [['w1', 'orion'], ['orion', 'w1'], ['orion']]);
  assert.match(node('t').innerHTML, /<span class="tag-n">1<\/span>orion/);
  run("tagListSet('t',['w2','w1'])");
  assert.equal(seen.length, 3);
  assert.match(node('t').innerHTML, /<span class="tag-n">1<\/span>w2.*<span class="tag-n">2<\/span>w1/);
  run("tagListAct('missing','add','w1')");              // an unknown widget is ignored
});

test('a tag is escaped in the markup and in its handlers', () => {
  const {context} = page();
  const field = {...FIELD, groups: [{label: 'A&B', tags: ['a"<b']}]};
  const html = context.tagListHtml('t', field, ['a"<b'], 'L', null);
  assert.doesNotMatch(html, /a"<b/);
  assert.match(html, /A&amp;B/);
});

test('the Run settings card posts the whole list and shows the saved one', async () => {
  const sent = [], toasts = [];
  const {context, node, run} = page({showToast: text => toasts.push(text),
    fetch: (url, options) => { sent.push([url, JSON.parse(options.body)]);
      return Promise.resolve({json: () => ({ok: true})}); }});
  vm.runInContext(read('dashboard-run.js'), context);
  run('renderRunSettings')([{...FIELD, value: ['w1']}]);
  assert.match(node('run-rows').innerHTML, /run-row run-wide/);
  assert.match(node('run-rows').innerHTML, /id="run-STAR_PRIORITY"/);
  run("tagListAct('run-STAR_PRIORITY','add','cheapest')");
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(sent, [['/api/config/settings/patch', {stars: {STAR_PRIORITY: ['w1', 'cheapest']}}]]);
  assert.deepEqual(toasts, ['Star priority: w1 → w1, cheapest (applied)']);
  assert.deepEqual(Array.from(run('runFields[0].value')), ['w1', 'cheapest']);
  run("runSet('STAR_PRIORITY',['w1','cheapest'])");      // the same list: nothing sent
  assert.equal(sent.length, 1);
  assert.equal(run('runSame(["a"],["a"])'), true);
  assert.equal(run('runSame(["a","b"],["b","a"])'), false);
  assert.equal(run('runText([])'), '(none)');
});

test('a failed save puts the Run settings card back', async () => {
  const toasts = [];
  const {context, node, run} = page({showToast: (text, bad) => toasts.push([text, !!bad]),
    fetch: () => Promise.resolve({json: () => ({ok: false, error: 'nope'})})});
  vm.runInContext(read('dashboard-run.js'), context);
  run('renderRunSettings')([{...FIELD, value: ['w1']}]);
  node('run-STAR_PRIORITY');
  run("tagListAct('run-STAR_PRIORITY','del','w1')");
  await new Promise(resolve => setImmediate(resolve));
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(toasts, [['Star priority not changed: nope', true]]);
  assert.deepEqual(Array.from(run("tagLists['run-STAR_PRIORITY'].value")), ['w1']);
});

test('the Settings tab row edits a hidden array field, so Save sends the list', () => {
  const {context, node, run} = page({showToast(){}, fetch: () => Promise.resolve({json: () => ({})})});
  vm.runInContext(read('dashboard-settings.js'), context);
  run('settingsSchema')['stars'] = {label: 'Star chasing', fields: [FIELD]};
  vm.runInContext("settingsSchema={stars:{label:'Star chasing',fields:[" + JSON.stringify(FIELD) + "]}};"
    + "settingsData={stars:{STAR_PRIORITY:['w1']}};", context);
  const html = run("settingRow('stars','STAR_PRIORITY',['w1','w2'])");
  assert.match(html, /<input class="cfg-val" id="cfg-stars-STAR_PRIORITY" type="hidden" value="w1, w2"[^>]*data-ftype="array"/);
  assert.match(html, /class="tags" id="tags-cfg-stars-STAR_PRIORITY"/);
  run("tagListAct('tags-cfg-stars-STAR_PRIORITY','up','w2')");
  assert.equal(node('cfg-stars-STAR_PRIORITY').value, 'w2, w1');
  /* Discard / a save elsewhere: the chips follow the value */
  const input = node('cfg-stars-STAR_PRIORITY');
  input.dataset.key = 'STAR_PRIORITY';
  run("settingsApplied({stars:{STAR_PRIORITY:['orion']}})");
  assert.equal(input.value, 'orion');
  assert.deepEqual(Array.from(run("tagLists['tags-cfg-stars-STAR_PRIORITY'].value")), ['orion']);
});

test('an edit made while a save is on its way is sent after it, the latest only, and the chips keep it', async () => {
  const sent = [], replies = [];
  const {context, node, run} = page({showToast(){},
    fetch: (url, options) => { sent.push(JSON.parse(options.body).stars.STAR_PRIORITY);
      return new Promise(resolve => replies.push(() => resolve({json: () => ({ok: true})}))); }});
  vm.runInContext(read('dashboard-run.js'), context);
  const tick = () => new Promise(resolve => setImmediate(resolve));
  run('renderRunSettings')([{...FIELD, value: ['w1']}]);
  node('run-STAR_PRIORITY');
  run("tagListAct('run-STAR_PRIORITY','add','w2')");
  run("tagListAct('run-STAR_PRIORITY','add','orion')");          // waits
  run("tagListAct('run-STAR_PRIORITY','del','w2')");             // replaces the waiting one
  assert.deepEqual(sent, [['w1', 'w2']]);
  assert.equal(run('runBusy()'), true);
  replies.shift()(); await tick(); await tick(); await tick();
  assert.deepEqual(sent, [['w1', 'w2'], ['w1', 'orion']]);
  assert.deepEqual(Array.from(run("tagLists['run-STAR_PRIORITY'].value")), ['w1', 'orion']);   // not put back to the first save
  replies.shift()(); await tick(); await tick(); await tick();
  assert.deepEqual(Array.from(run('runFields[0].value')), ['w1', 'orion']);
  assert.equal(run('runBusy()'), false);
  /* undoing an edit while it is being saved ends on the old list, not on the saved one */
  run("tagListAct('run-STAR_PRIORITY','del','orion')");
  run("tagListAct('run-STAR_PRIORITY','add','orion')");
  replies.shift()(); await tick(); await tick(); await tick();
  assert.deepEqual(sent.slice(2), [['w1'], ['w1', 'orion']]);
});

test('a redraw gives the focus back to the control that was used, or to Add', () => {
  const {context, node, run} = page();
  const host = node('t');
  const made = [];
  const button = (act, tag, disabled) => { const el = {dataset: {act, tag}, disabled: !!disabled,
    focus(){ made.push(act + ':' + tag); }}; return el; };
  const add = {focus(){ made.push('add'); }};
  host.contains = el => el === 'inside';
  host.querySelectorAll = () => Array.from(run('tagLists.t.value'))
    .flatMap((tag, i) => [button('up', tag, i === 0), button('del', tag)]);
  host.querySelector = () => add;
  host.innerHTML = context.tagListHtml('t', FIELD, ['w1', 'w2', 'orion'], 'Star priority', null);
  context.document.activeElement = 'inside';
  run("tagListAct('t','up','orion')");        // still movable: its own button
  run("tagListAct('t','up','orion')");        // now first, so disabled: Add
  run("tagListAct('t','del','w2')");          // gone: Add
  assert.deepEqual(made, ['up:orion', 'add', 'add']);
  context.document.activeElement = null;      // focus elsewhere: left alone
  run("tagListAct('t','add','cheapest')");
  assert.equal(made.length, 3);
});

test('showing the list already shown keeps the widget and the focus; a new list restores it', () => {
  const {context, node, run} = page();
  const host = node('t');
  const made = [];
  const button = (act, tag) => ({dataset: {act, tag}, disabled: false, focus(){ made.push(act + ':' + tag); }});
  const add = {focus(){ made.push('add'); }};
  host.contains = el => el && el !== 'outside';
  host.querySelectorAll = () => Array.from(run('tagLists.t.value'))
    .flatMap(tag => [button('up', tag), button('del', tag)]);
  host.querySelector = () => add;
  host.innerHTML = context.tagListHtml('t', FIELD, ['w1', 'orion'], 'Star priority', null);
  const focused = button('del', 'orion');
  context.document.activeElement = focused;
  host.innerHTML = 'drawn';                      // a redraw replaces the markup
  run("tagListSet('t',['w1','orion'])");          // the save round trip: same list, no redraw
  assert.equal(host.innerHTML, 'drawn');
  assert.deepEqual(made, []);
  run("tagListSet('t',['w2','orion'])");          // a different list redraws and restores the focus
  assert.match(host.innerHTML, /<span class="tag-n">1<\/span>w2/);
  assert.deepEqual(made, ['del:orion']);
  context.document.activeElement = null;          // focus elsewhere: left alone
  run("tagListSet('t',['w1'])");
  assert.equal(made.length, 1);
});
