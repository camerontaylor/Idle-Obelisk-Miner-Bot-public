// Run with: node --test tests/test_dashboard_tags.cjs
// The ordered tag list (registry kind "tags", STAR_PRIORITY): what an edit makes of the
// list, what the widget and its sheet show, and that the Settings tab sends the list.
// That the Run page sends it is in test_dashboard_strategy.cjs.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const vm = require('node:vm');
const {page: plain, flush, read} = require('./helpers/dashboard_page.cjs');

const FIELD = {key: 'STAR_PRIORITY', kind: 'tags', section: 'stars', label: 'Star priority', hint: 'h', restart_required: false,
  tag_names: {cheapest: 'Cheapest star', deepest: 'Deepest floor', w1: 'World 1', w2: 'World 2', orion: 'Orion'},
  tag_icons: {orion: 'orion'}, orders: ['cheapest', 'deepest'], tail: 'deepest',
  groups: [{label: 'By rule', tags: ['cheapest', 'deepest']}, {label: 'Worlds', tags: ['w1', 'w2']}, {label: 'Stars', tags: ['orion']}]};

/* With the Settings script and page elements by id; what is drawn into an element is in `drawn`. */
function page() {
  const nodes = {}, drawn = [];
  const node = id => nodes[id] || (nodes[id] = {id, innerHTML: '', value: '', dataset: {}, hidden: false, classList: {toggle() {}}, setAttribute() {}});
  const h = plain({extra: {setInterval() {}, requestAnimationFrame: work => work(), jsArg: JSON.stringify, icon: name => `<i-${name}></i-${name}>`,
    document: {activeElement: null, hidden: false, getElementById: node, querySelectorAll: () => [], addEventListener() {}, body: {classList: {toggle() {}}}}}});
  h.run('tagListDraw=id=>drawn.push([id,tagLists[id].value.slice()])', h.context.drawn = drawn);
  h.chips = (value, field = FIELD) => h.draw('html`<${TagChips} field=${field} value=${value} label="Star priority" onChange=${next=>seen.push([...next])} onAdd=${()=>{}} />`',
    {field, value, seen: h.seen = []});
  return Object.assign(h, {node, drawn});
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

test('the chips are numbered, show names and icons, and name the entry that always comes last', () => {
  const h = page(), drawn = h.chips(['w1', 'orion']);
  assert.deepEqual(drawn.all('tag').map(e => e.text), ['1 World 1', '2 Orion', 'then Deepest floor']);
  assert.deepEqual(drawn.icons, ['orion']);
  assert.equal(drawn.labelled('Move World 1 earlier').props.disabled, true);
  assert.equal(drawn.labelled('Move Orion earlier').props.disabled, false);
  assert.equal(h.chips([]).all('tag-tail')[0].text, 'Deepest floor');
  assert.equal(h.chips(['deepest']).all('tag-tail').length, 0);
  assert.equal(h.chips([], {...FIELD, tail: undefined}).all('tag-tail').length, 0);
  assert.equal(h.chips(['new'], {key: 'OTHER', groups: []}).all('tag')[0].text, '1 new');       // a payload without details
});

test('an order with something after it says that the rest only breaks ties', () => {
  const h = page(), hint = value => h.chips(value).all('hint').map(e => e.text).join();
  assert.equal(hint(['w1', 'cheapest', 'orion']), 'Cheapest star nearly always decides. What follows only breaks ties.');
  assert.equal(hint(['w1', 'cheapest']), '');
  assert.equal(hint(['w1', 'orion']), '');
});

test('earlier and remove report the new list', () => {
  const h = page(), drawn = h.chips(['w1', 'w2', 'orion']);
  const add = {focus() {}}, event = {currentTarget: {isConnected: true, disabled: false, focus() {}, closest: () => ({querySelector: () => add})}};
  drawn.labelled('Move Orion earlier').props.onClick(event);
  drawn.labelled('Remove World 1').props.onClick(event);
  assert.deepEqual(JSON.parse(JSON.stringify(h.seen)), [['w1', 'orion', 'w2'], ['w2', 'orion']]);
});

test('several tags are picked in order, numbered after the list, and tapped again to take them off', () => {
  const h = page(), picked = [];
  const picker = picks => h.draw('html`<${TagPicker} field=${field} value=${["w1"]} picks=${picks} onPick=${next=>picked.push([...next])} />`', {field: FIELD, picks, picked});
  const drawn = picker(['orion', 'cheapest']), buttons = drawn.elements.filter(e => e.type === 'button');
  assert.deepEqual(buttons.map(e => [e.text, e.props['aria-pressed']]),
    [['3 Cheapest star', 'true'], ['Deepest floor', 'false'], ['World 2', 'false'], ['2 Orion', 'true']]);       // World 1 is in the list
  buttons[2].props.onClick();
  buttons[3].props.onClick();
  assert.deepEqual(JSON.parse(JSON.stringify(picked)), [['orion', 'cheapest', 'w2'], ['cheapest']]);
  assert.match(drawn.text, /^By rule .* Worlds .* Stars /);
});

test('a used button keeps the focus; when it is gone or disabled, Add gets it', () => {
  const h = page(), made = [];
  const button = (name, over) => ({isConnected: true, disabled: false, focus() { made.push(name); }, closest: () => ({querySelector: () => ({focus() { made.push('add'); }})}), ...over});
  h.context.tagRefocus(button('up'));
  h.context.tagRefocus(button('up', {disabled: true}));
  h.context.tagRefocus(button('del', {isConnected: false}));
  assert.deepEqual(made, ['up', 'add', 'add']);
});

test('in a page made of text an edit is reported, a value set from outside is only shown, the same one not even drawn', async () => {
  const h = page(), seen = h.context.seen = [];
  h.context.field = FIELD;
  assert.equal(h.run("tagListHtml('t',field,['w1'],'Star priority',list=>seen.push([...list]))"), '<div class="tag-host" id="t"></div>');
  assert.equal(h.drawn.length, 0);                       // the caller has not put it on the page yet
  await flush();
  assert.equal(h.drawn.length, 1);
  h.run("tagListEdit('t',['w1','orion'])");
  h.run("tagListEdit('t',['w1','orion'])");
  h.run("tagListSet('t',['w1','orion'])");
  assert.equal(h.drawn.length, 2);
  h.run("tagListSet('t',['w2'])");
  h.run("tagListSet('missing',['w1'])");                 // an unknown widget is ignored
  assert.deepEqual(JSON.parse(JSON.stringify([seen, h.drawn])), [[['w1', 'orion']], [['t', ['w1']], ['t', ['w1', 'orion']], ['t', ['w2']]]]);
});

test('the Settings tab row edits a hidden array field, so Save sends the list', () => {
  const h = page(), {node, run} = h;
  vm.runInContext(read('js/dashboard-settings.js'), h.context);
  run(`settingsSchema={stars:{label:'Star chasing',fields:[${JSON.stringify(FIELD)}]}};settingsData={stars:{STAR_PRIORITY:['w1']}};`);
  const html = run("settingRow('stars','STAR_PRIORITY',['w1','w2'])");
  assert.match(html, /<input class="cfg-val" id="cfg-stars-STAR_PRIORITY" type="hidden" value="w1, w2"[^>]*data-ftype="array"/);
  assert.match(html, /class="tag-host" id="tags-cfg-stars-STAR_PRIORITY"/);
  run("tagListEdit('tags-cfg-stars-STAR_PRIORITY',['w2','w1'])");
  assert.equal(node('cfg-stars-STAR_PRIORITY').value, 'w2, w1');
  /* Discard or a save elsewhere: the chips follow the value */
  const input = node('cfg-stars-STAR_PRIORITY');
  input.dataset.key = 'STAR_PRIORITY';
  run("settingsApplied({stars:{STAR_PRIORITY:['orion']}})");
  assert.equal(input.value, 'orion');
  assert.deepEqual(h.json("tagLists['tags-cfg-stars-STAR_PRIORITY'].value"), ['orion']);
});
