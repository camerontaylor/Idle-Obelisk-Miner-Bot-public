// Run with: node --test tests/test_dashboard_strategy.cjs
// The Run page: the strategy, the activities in their order, what the bot does beside
// them, and the settings. The Prestige switch keeps its confirm step, a change is sent once, and
// text that is being typed is never replaced.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const vm = require('node:vm');
const {page, flush, read, esc} = require('./helpers/dashboard_page.cjs');

const field = (key, label, value, extra) => ({key, label, kind: 'int', value, preset_value: value, changed: false,
  min: 0, max: 1000, group: 'Buying', hint: 'what it does', editable: true, ...extra});
const bool = (key, label, value, extra) => ({...field(key, label, value), kind: 'bool', min: undefined, max: undefined, ...extra});
const control = (key, label, kind, value, extra) => ({key, label, hint: 'what it does', kind, control: true, value, preset_value: value, changed: false, ...extra});
const ORDER = ['activities.star_park', 'activities.target_farm', 'activities.hold'];
const payload = extra => ({
  active: 'deep', prestige: {rule: 'never', at_level: 0, source: ''}, changed: false,
  presets: [{name: 'deep', label: 'Deep run', note: 'No prestige.'}, {name: 'happybot', label: 'Happy-Bot', note: ''}],
  fields: [bool('activities.target_farm', 'Build targets', true, {hint: 'Farm what the next target costs, then buy it.'}),
    field('activities.order', 'Order of the activities', ORDER, {kind: 'order', tag_names: {'activities.star_park': 'Follow stars', 'activities.target_farm': 'Build targets', 'activities.hold': 'Hold a floor'}}),
    bool('activities.star_park', 'Follow stars', true), bool('activities.star_park.super_star', 'Super star buff', true, {of: 'Follow stars'}),
    bool('activities.star_park.spawn_rate', 'Star spawn rate buff', true, {of: 'Follow stars'}), bool('activities.star_follow', 'Always', false, {of: 'Follow stars'}),
    bool('activities.star_follow.after_climb', 'Climb first, then stars', false),
    bool('buy.contracts_on', 'Contract buys', false),
    field('buy.contracts', 'Contract plan', 'deep', {kind: 'choice', choices: ['prestige', 'deep', 'fight']}),
    bool('activities.hold', 'Hold a floor', false), field('activities.hold.floor', 'Hold floor', 0),
    bool('buy.upgrades', 'Buy upgrades', true), field('buy.buy_all_passes', 'Buy All passes (0 = no limit)', 0),
    bool('buy.every_pass', 'Buy All every pass', true), field('prestige.at_level', 'At level', 0, {max: 999}), bool('drones.switching', 'Drone swapping', true)],
  controls: {'prestige.on': control('prestige.on', 'Prestige', 'bool', false),
    'sell.mode': control('sell.mode', 'Sell surplus ore', 'choice', 'off', {choices: ['off', 'surplus', 'targets']}),
    'chain.mode': control('chain.mode', 'Chain', 'chain', 'running', {choices: ['running', 'paused', 'from_floor'], floor: 0, min: 1, max: 1000})},
  layout: [{key: 'activities.star_park', group: 'activities', settings: ['activities.star_park.super_star', 'activities.star_park.spawn_rate', 'activities.star_follow', 'activities.star_follow.after_climb'], place: 'stars'},
    {key: 'activities.target_farm', group: 'activities', settings: [], place: null},
    {key: 'activities.hold', group: 'activities', settings: ['activities.hold.floor'], place: null},
    {key: 'buy.contracts_on', group: 'routines', settings: ['buy.contracts'], place: null},
    {key: 'prestige.on', group: 'routines', settings: ['prestige.at_level'], place: 'prestige'},
    {key: 'buy.upgrades', group: 'routines', settings: ['buy.buy_all_passes', 'buy.every_pass'], place: 'buying'},
    {key: 'sell.mode', group: 'routines', settings: [], place: null}, {key: 'chain.mode', group: 'settings', settings: [], place: null}],
  choice_names: {'sell.mode': {off: 'Off', surplus: 'Sell all of it', targets: 'Keep bar targets'},
    'chain.mode': {running: 'Always', paused: 'Never', from_floor: 'From a floor'}, 'buy.contracts': {deep: 'Deep runs'}},
  ...extra});
/* The payload with some fields or controls changed. */
const having = (values, extra) => {
  const data = payload(extra);
  for (const item of [...data.fields, ...Object.values(data.controls)]) {
    if (item.key in values) Object.assign(item, typeof values[item.key] === 'object' ? values[item.key] : {value: values[item.key]});
  }
  return data;
};
const LIVE = [
  {key: 'STAR_PRIORITY', kind: 'tags', section: 'stars', label: 'Which star floor first', text: 't', place: 'stars', value: ['roman'],
    tag_names: {roman: 'Roman', cheapest: 'Cheapest star'}, orders: ['cheapest'], tail: 'deepest', groups: []},
  {key: 'STAR_CHASE_MAXED', kind: 'bool', section: 'stars', label: 'Also stars at their highest level', text: 'plain words', hint: 'developer words', place: 'stars', value: false},
  {key: 'EXP_GAIN_TARGET', kind: 'int', section: 'buy', label: 'Exp Gain target', text: 't', place: 'buying', value: 0, min: 0, max: 100},
  {key: 'STEP', kind: 'float', section: 'x', label: 'Step', text: 't', place: 'run', value: 1.5, min: 0, max: 9},
  {key: 'MINE_HOLDS', kind: 'choice', section: 'mine_holds', label: 'Hold the mine', text: 't', place: 'run', value: 'off', choices: ['off', 'on']}];

/* A page with the strategy and the live settings loaded. `replies` answers what comes after. */
async function shown({data = payload(), live = LIVE, ...options} = {}) {
  const h = page(options), timers = [], replies = h.replies.splice(0);
  Object.assign(h.context, {setTimeout: (work, ms) => timers.push({work, ms}), clearTimeout: id => { if (id) timers[id - 1].work = () => {}; }});
  h.tick = ms => timers.filter(timer => timer.ms === ms).forEach(timer => { const {work} = timer; timer.work = () => {}; work(); });
  h.store = h.run('runStore');
  h.run('combosStore').load = () => { h.combos = (h.combos || 0) + 1; };
  h.replies.push({data}, {data: {fields: live}});
  await h.store.load();
  h.sent.length = 0;
  h.replies.push(...replies);
  /* What was sent as a change, without the refresh of the live settings after each one. */
  h.posts = () => h.sent.filter(item => item.method === 'POST');
  h.page = () => h.draw('html`<${RunPage} />`');
  h.value = key => h.store.field(key).value;
  h.errors = () => h.toasts.filter(([, bad]) => bad).map(([text]) => text);
  return h;
}
const liveAnswer = {data: {fields: LIVE}};
const saved = data => [{data: {ok: true, ...(data || payload())}}, liveAnswer];
const needsConfirm = (preset, rule, at_level) => ({status: 409, data: {ok: false, needs_confirm: true, preset, rule, at_level, error: `${preset} would start prestiging`}});

/* ---------- the page ---------- */
test('one row per activity in the order of the server: its switch, and its settings only once it is opened', async () => {
  const h = await shown();
  let drawn = h.page();
  const rows = drawn.all('run-activity');
  assert.deepEqual(rows.map(row => row.props['data-run']), payload().layout.map(row => row.key));
  assert.match(rows[1].text, /^2 Build targets Farm what the next target costs, then buy it\.$/);
  assert.doesNotMatch(drawn.text, /Climb first|activities\./);                   // closed; no key is printed
  const open = drawn.elements.find(e => e.props['aria-controls'] === 'run-settings-activities.star_park');
  assert.equal(open.props['aria-expanded'], 'false');
  open.props.onClick();                                                          // opening is not switching
  assert.equal(h.sent.length, 0);
  drawn = h.page();
  assert.match(drawn.all('run-settings')[0].text, /^Super star buff .*Star spawn rate buff .*Always .*Climb first, then stars .*Which star floor first .*Also stars at their highest level plain words$/);
  assert.doesNotMatch(drawn.text, /developer words/);
  assert.equal(drawn.labelled('Follow stars').props['aria-checked'], 'true');
  assert.equal(drawn.labelled('Follow stars: Always').props['aria-checked'], 'false');
  h.store.toggle('buy.upgrades');                                                // one is open at a time
  drawn = h.page();
  assert.match(drawn.all('run-settings')[0].text, /^Buy All passes \(0 = no limit\) .*Buy All every pass .*Exp Gain target/);
  assert.equal(drawn.labelled('Buy All every pass').props['aria-checked'], 'true');      // a stored switch beside the stored limit
  assert.equal(drawn.all('run-settings').length, 1);
  assert.match(drawn.text, /Activities One at a time.*Hold a floor .*Routines .*Contract buys .*Sell surplus ore .*Settings Chain .*Step t Hold the mine t$/);
  assert.equal(drawn.labelled('Hold the mine').props.role, 'switch');
  assert.doesNotMatch(drawn.text, /[Ff]loor mode|veinmorph/);
});

test('every control of the page is there once', async () => {
  const h = await shown(), names = [];
  for (const {key} of payload().layout) {
    h.store.open(key);
    names.push(...h.page().elements.filter(e => ['switch', undefined].includes(e.props.role) && ['button', 'select', 'input'].includes(e.type)).map(e => e.props['aria-label']).filter(Boolean));
  }
  for (const label of ['Climb first, then stars', 'Contract plan', 'At level', 'Buy All every pass', 'Exp Gain target']) assert.equal(names.filter(name => name === label).length, 1, label);
});

test('the page says when the bot runs on the fallback record', async () => {
  assert.match((await shown({data: payload({store_unavailable: true})})).page().text, /saved strategy cannot be read.*no prestige, no activities/);
  assert.doesNotMatch((await shown()).page().text, /cannot be read/);
});

test('the strategy says when it prestiges, and names a limit only when it is set', async () => {
  const text = async prestige => (await shown({data: payload({prestige})})).page().text;
  const level = {rule: 'level', at_level: 160};
  assert.match(await text({...level, after_minutes: 0, at_floor: 0}), /Strategy Prestiges at level 160 /);
  assert.doesNotMatch(await text(level), /or after|or at floor/);                // an older payload
  assert.match(await text({...level, after_minutes: 240, at_floor: 96}), /Prestiges at level 160, or after 240 min, or at floor 96/);
  assert.match(await text({rule: 'xp', at_level: 0, at_floor: 96}), /Prestiges by the XP bar, or at floor 96/);
  const never = await text({rule: 'never', at_level: 0, after_minutes: 240, at_floor: 96});
  assert.match(never, /Never prestiges/);
  assert.doesNotMatch(never, /or after|or at floor/);
});

test('a closed row says what its activity is set to while it is on', async () => {
  const lines = async data => (await shown({data})).page().all('run-now').map(e => e.text);
  assert.deepEqual(await lines(payload()), ['Super star buff or Star spawn rate buff. First: Roman']);
  assert.deepEqual(await lines(having({'activities.star_follow': true})), ['Always. First: Roman']);
  assert.deepEqual(await lines(having({'activities.star_park.super_star': false, 'activities.star_park.spawn_rate': false})), ['No rule is on, so it does nothing']);
  assert.deepEqual(await lines(having({'activities.star_park': false, 'buy.contracts_on': true, 'activities.hold': true, 'activities.hold.floor': 71, 'prestige.on': true},
    {prestige: {rule: 'level', at_level: 190, after_minutes: 240, at_floor: 0}})), ['Floor 71', 'Deep runs', 'At level 190, or after 240 min']);
});

test('"At level" 0 reads "by XP" beside the number, and a level does not', async () => {
  const chips = async value => { const h = await shown({data: having({'prestige.at_level': value})}); h.store.open('prestige.on'); return h.page().all('chip').map(e => e.text); };
  assert.deepEqual(await chips(0), ['by XP']);
  assert.deepEqual(await chips(190), []);
});

test('what differs from the strategy is listed with a reset each and one for all', async () => {
  const h = await shown({data: having({'buy.contracts': {value: 'prestige', preset_value: 'deep', changed: true}, 'activities.hold': {value: true, preset_value: false, changed: true}}),
    replies: [...saved(), ...saved()]});
  const drawn = h.page();
  assert.match(drawn.text, /2 changes to Deep run Contract plan prestige, strategy: Deep runs Reset Hold a floor on, strategy: off Reset Reset all/);
  await drawn.button('Reset Contract plan').props.onClick();
  assert.deepEqual(h.posts()[0], {url: '/api/strategy/reset', method: 'POST', body: {preset: 'deep', key: 'buy.contracts'}});
  assert.match(h.toasts[0][0], /Contract plan: back to the preset \(Deep runs\)/);
  assert.doesNotMatch(h.page().text, /changes? to/);
  h.agree = false;
  await h.store.resetAll();
  assert.equal(h.posts().length, 1);
  h.agree = true;
  await h.store.resetAll();
  assert.deepEqual(h.posts()[1].body, {preset: 'deep', all: true});
});

test('an activity moves by its number: the whole new order is sent, and shown before the answer', async () => {
  const next = ['activities.target_farm', 'activities.hold', 'activities.star_park'];
  const h = await shown({replies: saved(having({'activities.order': {value: next, changed: true}}))});
  const places = () => h.page().all('tgt-grip').map(grip => grip.props['aria-label'].split('.')[0]);
  const grip = name => h.page().all('tgt-grip').find(each => each.props['aria-label'].startsWith(name));
  assert.deepEqual(places(), ['Follow stars, position 1', 'Build targets, position 2', 'Hold a floor, position 3']);
  grip('Follow stars').props.onKeyDown({key: 'ArrowUp'});                        // first already
  assert.equal(h.posts().length, 0);
  grip('Follow stars').props.onDrop(2);
  assert.deepEqual(places(), ['Build targets, position 1', 'Hold a floor, position 2', 'Follow stars, position 3']);
  await flush();
  assert.deepEqual(h.posts().map(item => item.body), [{preset: 'deep', key: 'activities.order', value: next}]);
  assert.deepEqual(h.toasts, [['Order of the activities: Follow stars, Build targets, Hold a floor → Build targets, Hold a floor, Follow stars', false]]);
  assert.match(h.page().text, /1 change to Deep run Order of the activities Build targets, Hold a floor, Follow stars, strategy: Follow stars, Build targets, Hold a floor Reset/);
});

test('a rule of Follow stars is named with its switch where it stands alone', async () => {
  const h = await shown({replies: saved(having({'activities.star_follow': {value: true, changed: true}}))});
  await h.store.save('activities.star_follow', true);
  assert.deepEqual(h.toasts, [['Follow stars: Always: off → on', false]]);
  assert.match(h.page().text, /1 change to Deep run Follow stars: Always on, strategy: off Reset/);
});

/* ---------- changing ---------- */
test('a switch sends its field once and every place that shows it follows the one stored value', async () => {
  const h = await shown({replies: saved(having({'activities.target_farm': {value: false, changed: true}}))});
  const copy = () => h.draw('html`<${StrategySwitch} id="activities.target_farm" />`').elements[0].props['aria-checked'];
  assert.equal(copy(), 'true');
  await h.page().labelled('Build targets').props.onClick();
  await flush();
  assert.deepEqual(h.posts(), [{url: '/api/strategy/field', method: 'POST', body: {preset: 'deep', key: 'activities.target_farm', value: false}}]);
  assert.equal(h.page().labelled('Build targets').props['aria-checked'], 'false');
  assert.equal(copy(), 'false');
  assert.deepEqual(h.toasts, [['Build targets: on → off', false]]);
  assert.match(h.page().text, /Build targets saved/);
  h.tick(1800);
  assert.doesNotMatch(h.page().text, /Build targets saved/);
  assert.equal(h.combos, 1);                                                     // the Bombs page is read again
});

test('Drone swapping writes drones.switching, asks when the server does, and stays on after Cancel', async () => {
  const h = await shown({agree: false, replies: [needsConfirm('deep', 'level', 10), needsConfirm('deep', 'level', 10), ...saved(having({'drones.switching': false}))]});
  const flip = async () => { await h.draw('html`<${StrategySwitch} id="drones.switching" />`').elements[0].props.onClick(); await flush(); };
  await flip();
  assert.deepEqual(h.posts().map(item => item.body), [{preset: 'deep', key: 'drones.switching', value: false}]);
  assert.equal(h.value('drones.switching'), true);
  assert.equal(h.store.shown('drones.switching'), true);
  h.agree = true;
  await flip();
  assert.deepEqual(h.posts()[2].body, {preset: 'deep', key: 'drones.switching', value: false, confirm: true, expect: {preset: 'deep', rule: 'level', at_level: 10}});
  assert.equal(h.value('drones.switching'), false);
});

test('a save sends confirm only after the owner agreed, with the rule of the server', async () => {
  const h = await shown({replies: [needsConfirm('deep', 'xp', 0), ...saved()]});
  await h.store.save('buy.buy_all_passes', 3);
  const [first, second] = h.posts();
  assert.equal(first.url, '/api/strategy/field');
  assert.deepEqual(first.body, {preset: 'deep', key: 'buy.buy_all_passes', value: 3});       // never before the OK
  assert.equal(second.body.confirm, true);
  assert.equal(h.prompts.length, 1);
  assert.match(h.prompts[0], /prestiges by the XP bar/);
});

test('switching Prestige on asks first; declining sends nothing more and leaves it off', async () => {
  const h = await shown({agree: false, replies: [needsConfirm('deep', 'xp', 0)]});
  await h.page().labelled('Prestige').props.onClick();
  await flush();
  assert.deepEqual(h.posts().map(item => item.body), [{preset: 'deep', key: 'prestige.on', value: true}]);
  assert.match(h.prompts[0], /prestiges by the XP bar/);
  assert.equal(h.page().labelled('Prestige').props['aria-checked'], 'false');
  assert.deepEqual(h.errors(), []);
});

test('a confirmed Prestige switch is bound to exactly what was shown', async () => {
  const h = await shown({replies: [needsConfirm('deep', 'xp', 0), ...saved(having({'prestige.on': {value: true, changed: true}}, {prestige: {rule: 'xp', at_level: 0}}))]});
  await h.store.save('prestige.on', true);
  assert.equal(h.posts()[1].body.confirm, true);
  assert.deepEqual(h.posts()[1].body.expect, {preset: 'deep', rule: 'xp', at_level: 0});
  assert.equal(h.page().labelled('Prestige').props['aria-checked'], 'true');
  assert.ok(h.page().all('run-now').some(e => e.text === 'By the XP bar'));
});

test('switching Prestige off asks nothing', async () => {
  const h = await shown({data: having({'prestige.on': true}, {prestige: {rule: 'level', at_level: 190}}), replies: saved()});
  await h.store.save('prestige.on', false);
  assert.equal(h.prompts.length, 0);
  assert.deepEqual(h.posts().map(item => [item.body.key, item.body.value]), [['prestige.on', false]]);
});

test('a preset switch asks with the effective rule of the server and names the candidate', async () => {
  const h = await shown({replies: [needsConfirm('happybot', 'level', 135), ...saved(payload({active: 'happybot'}))]});
  const select = h.draw('html`<${StrategySelect} />`');
  assert.deepEqual(select.elements.filter(e => e.type === 'option').map(e => e.text), ['Deep run', 'Happy-Bot']);
  await h.store.select('happybot');
  assert.equal(h.posts()[0].body.preset, 'happybot');
  assert.equal(h.posts()[0].body.confirm, undefined);
  assert.equal(h.posts()[1].body.confirm, true);
  assert.deepEqual(h.posts()[1].body.expect, {preset: 'happybot', rule: 'level', at_level: 135});
  assert.match(h.prompts[0], /happybot prestiges at level 135/);
  assert.equal(h.draw('html`<${StrategySelect} />`').elements[0].props.value, 'happybot');
});

test('a declined preset switch shows the old strategy again', async () => {
  const h = await shown({agree: false, replies: [needsConfirm('happybot', 'level', 135)]});
  await h.store.select('happybot');
  assert.equal(h.draw('html`<${StrategySelect} />`').elements[0].props.value, 'deep');
});

test('a reset goes through the same confirmation', async () => {
  const h = await shown({replies: [needsConfirm('pets', 'level', 160), ...saved()]});
  await h.store.reset('buy.buy_all_passes');
  assert.deepEqual(h.posts().map(item => [item.url, item.body.confirm]), [['/api/strategy/reset', undefined], ['/api/strategy/reset', true]]);
});

test('a stale change is refused, asks for no confirmation and reads the strategy again', async () => {
  const h = await shown({replies: [{status: 409, data: {ok: false, stale: true, error: "the active preset is 'farm', not 'deep'"}}, {data: payload({active: 'farm'})}]});
  h.store.hold('finger');                                                        // the finger that made the change
  await h.store.save('buy.buy_all_passes', 3);
  assert.equal(h.prompts.length, 0);
  assert.deepEqual(h.sent.map(item => item.url), ['/api/strategy/field', '/api/strategy']);
  assert.equal(h.store.get().strategy.active, 'farm');
  assert.equal(h.errors().length, 1);
  assert.equal(h.store.shown('buy.buy_all_passes'), 0);
});

test('a change that would now arm something else writes nothing and says so', async () => {
  const h = await shown({replies: [needsConfirm('pets', 'level', 160), needsConfirm('pets', 'level', 172), {data: payload()}]});
  await h.store.select('pets');
  assert.deepEqual(h.sent.map(item => item.url), ['/api/strategy/active', '/api/strategy/active', '/api/strategy']);
  assert.equal(h.sent[1].body.expect.at_level, 160);
  assert.deepEqual(h.errors(), ['pets would start prestiging']);                 // the text of the server
});

test('the confirmed request goes to the preset that was on screen, not to a newer one', async () => {
  const h = await shown({replies: [() => { h.run("runStore.get().strategy.active='farm'"); return needsConfirm('deep', 'xp', 0); }, ...saved()]});
  await h.store.save('buy.buy_all_passes', 3);
  assert.deepEqual(h.posts().map(item => [item.body.preset, item.body.key]), [['deep', 'buy.buy_all_passes'], ['deep', 'buy.buy_all_passes']]);
});

test('typed text survives a saved change and a refresh; what was accepted shows around it', async () => {
  const other = having({}, {active: 'farm', prestige: {rule: 'level', at_level: 160}});
  const h = await shown({replies: [...saved(other), {data: other}, liveAnswer]});
  h.store.open('prestige.on');
  h.store.type('prestige.at_level', '16');
  await h.store.save('activities.hold', true);
  assert.equal(h.page().labelled('At level').props.value, '16');
  assert.match(h.page().text, /Prestiges at level 160/);
  await h.store.load();
  assert.equal(h.page().labelled('At level').props.value, '16');
});

test('a refresh that began before a finished change is dropped, and none starts under a finger', async () => {
  const h = await shown();
  h.slow = true;
  const refresh = h.store.load(), change = h.store.save('activities.hold', true);
  await flush();
  h.waiting[2]({data: {ok: true, ...having({'activities.hold': true})}});
  await flush();
  h.waiting[0]({data: payload()});
  h.waiting[1](liveAnswer);
  h.waiting[3](liveAnswer);
  await Promise.all([refresh, change]);
  assert.equal(h.value('activities.hold'), true);
  h.sent.length = 0;
  h.store.hold('finger');
  await h.store.load();
  assert.equal(h.sent.length, 0);
});

test('a refresh shows what was changed elsewhere, but not over a number that is being changed', async () => {
  const other = LIVE.map(item => (item.key === 'EXP_GAIN_TARGET' ? {...item, value: 24} : item));
  const h = await shown({replies: [{data: having({'activities.hold': true})}, {data: {fields: other}}]});
  h.store.step('EXP_GAIN_TARGET', 1);
  await h.store.load();
  assert.equal(h.store.shown('activities.hold'), true);
  assert.deepEqual([h.value('EXP_GAIN_TARGET'), h.store.shown('EXP_GAIN_TARGET')], [24, '1']);
});

test('a read asked before a save does not bring the old value back', async () => {
  const h = await shown();
  h.slow = true;
  const refresh = h.store.load(), change = h.store.save('STAR_CHASE_MAXED', true);
  await flush();
  h.waiting[2]({data: {ok: true}});
  await change;
  h.waiting[0]({data: payload()});
  h.waiting[1](liveAnswer);
  await refresh;
  assert.equal(h.value('STAR_CHASE_MAXED'), true);
  /* Answered while the save is still on its way: the control keeps what was asked, the save decides. */
  const second = h.store.load(), back = h.store.save('STAR_CHASE_MAXED', false);
  await flush();
  h.waiting[3]({data: payload()});
  h.waiting[4]({data: {fields: LIVE.map(item => (item.key === 'STAR_CHASE_MAXED' ? {...item, value: true} : item))}});
  await second;
  assert.equal(h.store.shown('STAR_CHASE_MAXED'), false);
  h.waiting[5]({data: {ok: true}});
  await back;
  assert.equal(h.value('STAR_CHASE_MAXED'), false);
});

test('a refused change goes back to the stored value and says why', async () => {
  const h = await shown({replies: [{status: 400, data: {ok: false, error: 'nope'}}]});
  await h.store.save('activities.hold', true);
  assert.equal(h.store.shown('activities.hold'), false);
  assert.deepEqual(h.errors(), ['Hold a floor not changed: nope']);
  assert.match(h.page().text, /Hold a floor not saved/);
});

test('Chain is one choice, with the floor below it only when it runs from a floor', async () => {
  const from = having({'chain.mode': {value: 'from_floor', floor: 60}});
  const h = await shown({replies: [...saved(from), ...saved(from)]});
  assert.equal(h.page().labelled('Chain from floor'), undefined);
  assert.deepEqual(h.page().labelled('Chain').text, 'Always Never From a floor');
  await h.store.save('chain.mode', 'from_floor');
  /* The floor goes with it: the store never holds the mode without one. */
  assert.deepEqual(h.posts()[0].body, {preset: 'deep', key: 'chain.mode', value: 'from_floor', floor: 60});
  assert.equal(h.page().labelled('Chain from floor').props.value, '60');
  h.store.type('chain.floor', '73');
  await h.store.commit('chain.floor');
  assert.deepEqual(h.posts()[1].body, {preset: 'deep', key: 'chain.mode', value: 'from_floor', floor: 73});
  h.store.type('chain.floor', '0');
  await h.store.commit('chain.floor');
  assert.equal(h.posts().length, 2);
  assert.deepEqual(h.errors(), ['Chain from floor: enter a whole number from 1 to 1000']);
  assert.equal(h.page().labelled('Chain from floor').props.value, '60');
});

test('Sell sends one of off, surplus or targets', async () => {
  const h = await shown({replies: saved(having({'sell.mode': 'targets'}))});
  h.page().labelled('Sell surplus ore').props.onChange({target: {value: 'targets'}});
  await flush();
  assert.deepEqual(h.posts()[0].body, {preset: 'deep', key: 'sell.mode', value: 'targets'});
  assert.deepEqual(h.toasts, [['Sell surplus ore: Off → Keep bar targets', false]]);
});

/* ---------- live settings ---------- */
test('a live setting is patched in its section and applied at once', async () => {
  const applied = [], h = await shown({replies: [{data: {ok: true}}], extra: {settingsApplied: patch => applied.push(structuredClone(patch))}});
  await h.store.save('STAR_CHASE_MAXED', true);
  assert.deepEqual(h.sent, [{url: '/api/config/settings/patch', method: 'POST', body: {stars: {STAR_CHASE_MAXED: true}}}]);
  assert.equal(h.value('STAR_CHASE_MAXED'), true);
  assert.deepEqual(applied, [{stars: {STAR_CHASE_MAXED: true}}]);                 // the Settings tab follows
  assert.deepEqual(h.toasts, [['Also stars at their highest level: off → on (applied)', false]]);
});

test('steppers show each tap, stay in range and send the last number once', async () => {
  const h = await shown({replies: [{data: {ok: true}}]});
  for (let i = 0; i < 3; i++) h.store.step('EXP_GAIN_TARGET', 1);
  h.store.step('EXP_GAIN_TARGET', -1);
  h.store.open('buy.upgrades');
  assert.equal(h.page().labelled('Exp Gain target').props.value, '2');
  assert.equal(h.sent.length, 0);
  h.tick(700);
  await flush();
  assert.deepEqual(h.sent.map(item => item.body), [{buy: {EXP_GAIN_TARGET: 2}}]);
  for (let i = 0; i < 4; i++) h.store.step('EXP_GAIN_TARGET', -1);
  assert.equal(h.store.shown('EXP_GAIN_TARGET'), '0');
});

test('a typed number is sent when the field is left; a wrong one is refused here', async () => {
  const h = await shown({replies: [{data: {ok: true}}]});
  h.store.type('STEP', '2,5');
  await h.store.commit('STEP');
  assert.deepEqual(h.sent[0].body, {x: {STEP: 2.5}});
  for (const [key, text] of [['STEP', 'x'], ['STEP', '10'], ['EXP_GAIN_TARGET', '1.5'], ['EXP_GAIN_TARGET', '']]) {
    h.store.type(key, text);
    await h.store.commit(key);
  }
  assert.equal(h.sent.length, 1);
  assert.equal(h.errors().length, 4);
  assert.deepEqual([h.store.shown('STEP'), h.store.shown('EXP_GAIN_TARGET')], [2.5, 0]);
  await h.store.commit('STEP');                                                  // left without a change
  assert.equal(h.sent.length, 1);
});

test('a list is sent whole, shown at once, and put back when it is refused', async () => {
  const h = await shown({replies: [{data: {ok: true}}, {data: {ok: false, error: 'nope'}}]});
  await h.store.save('STAR_PRIORITY', ['roman', 'cheapest']);
  assert.deepEqual(h.sent[0].body, {stars: {STAR_PRIORITY: ['roman', 'cheapest']}});
  assert.deepEqual(h.toasts, [['Which star floor first: Roman → Roman, Cheapest star (applied)', false]]);
  await h.store.save('STAR_PRIORITY', ['roman', 'cheapest']);                    // the same list
  assert.equal(h.sent.length, 1);
  await h.store.save('STAR_PRIORITY', []);
  assert.deepEqual(h.errors(), ['Which star floor first not changed: nope']);
  assert.deepEqual(h.json("runStore.shown('STAR_PRIORITY')"), ['roman', 'cheapest']);
  assert.equal(h.run("runText({key:'x'},[])"), '(none)');
});

test('text typed after a queued value is not replaced when that value is sent', async () => {
  const h = await shown();
  h.slow = true;
  h.store.save('EXP_GAIN_TARGET', 1);
  h.store.save('EXP_GAIN_TARGET', 2);
  h.store.type('EXP_GAIN_TARGET', '3');
  await flush();
  h.waiting.shift()({data: {ok: true}});
  await flush();
  assert.deepEqual(h.sent.map(item => item.body.buy.EXP_GAIN_TARGET), [1, 2]);
  assert.equal(h.store.shown('EXP_GAIN_TARGET'), '3');
  h.waiting.shift()({data: {ok: true}});
  await flush();
  assert.deepEqual([h.value('EXP_GAIN_TARGET'), h.store.shown('EXP_GAIN_TARGET')], [2, '3']);
});

test('another choice for Chain gives up a floor that was not sent yet', async () => {
  const from = having({'chain.mode': {value: 'from_floor', floor: 60}});
  const h = await shown({data: from, replies: saved(having({'chain.mode': 'paused'}))});
  h.store.step('chain.floor', 1);
  await h.store.save('chain.mode', 'paused');
  h.tick(700);
  await flush();
  assert.deepEqual(h.posts().map(item => item.body.value), ['paused']);
  assert.equal(h.value('chain.mode'), 'paused');
});

test('a typed number belongs to the strategy it was typed on', async () => {
  const h = await shown({replies: [{data: payload({active: 'farm'})}, liveAnswer]});
  h.store.type('buy.buy_all_passes', '3');
  await h.store.load();                                                          // switched by someone else
  await h.store.commit('buy.buy_all_passes');
  assert.equal(h.posts().length, 0);
  assert.match(h.errors()[0], /the strategy changed meanwhile/);
});

test('a strategy switch waits for every edit made before it', async () => {
  const h = await shown();
  h.slow = true;
  h.store.save('buy.buy_all_passes', 1);
  h.store.save('buy.buy_all_passes', 2);                                         // waits for the first
  const switched = h.store.select('happybot');
  const posts = () => h.posts().map(item => [item.body.preset, item.body.value]);
  for (let i = 0; i < 12 && h.posts().length < 3; i++) {
    await flush();
    while (h.waiting.length) h.waiting.shift()({data: {ok: true, ...payload()}});
  }
  assert.deepEqual(posts(), [['deep', 1], ['deep', 2], ['happybot', undefined]]);
  while (h.waiting.length) h.waiting.shift()({data: {ok: true, ...payload({active: 'happybot'})}});
  await switched;
});

test('of two strategies chosen while a save is on its way only the last is sent', async () => {
  const h = await shown();
  h.slow = true;
  h.store.step('activities.hold.floor', 1);
  const first = h.store.select('happybot'), second = h.store.select('pets');
  for (let i = 0; i < 12 && h.posts().length < 2; i++) {
    await flush();
    while (h.waiting.length) h.waiting.shift()({data: {ok: true, ...payload()}});
  }
  assert.deepEqual(h.posts().map(item => [item.url, item.body.preset]), [['/api/strategy/field', 'deep'], ['/api/strategy/active', 'pets']]);
  while (h.waiting.length) h.waiting.shift()({data: {ok: true, ...payload({active: 'pets'})}});
  await Promise.all([first, second]);
  assert.equal(h.posts().length, 2);
});

test('stepper taps stay with the strategy they were made on', async () => {
  const h = await shown({replies: [...saved(), ...saved(payload({active: 'happybot'})), {data: payload({active: 'farm'})}, liveAnswer]});
  h.store.step('activities.hold.floor', 1);
  await h.store.select('happybot');                                              // sent first, to the old strategy
  h.tick(700);
  await flush();
  assert.deepEqual(h.posts().map(item => [item.url, item.body.preset]), [['/api/strategy/field', 'deep'], ['/api/strategy/active', 'happybot']]);
  h.store.step('activities.hold.floor', 1);
  await h.store.load();                                                          // switched by someone else
  h.tick(700);
  await flush();
  assert.equal(h.posts().length, 2);
  assert.match(h.errors()[0], /Hold floor not changed: the strategy changed meanwhile/);
  assert.equal(h.store.shown('activities.hold.floor'), 0);
});

test('an edit made while a save is on its way is sent after it, the latest only, and stays on screen', async () => {
  const h = await shown();
  h.slow = true;
  const list = () => h.json("runStore.shown('STAR_PRIORITY')"), sent = () => h.sent.map(item => item.body.stars.STAR_PRIORITY);
  h.store.save('STAR_PRIORITY', ['w1', 'w2']);
  h.store.save('STAR_PRIORITY', ['w1', 'w2', 'orion']);                          // waits
  h.store.save('STAR_PRIORITY', ['w1', 'orion']);                                // replaces the waiting one
  await flush();
  assert.deepEqual(sent(), [['w1', 'w2']]);
  h.waiting.shift()({data: {ok: true}});
  await flush();
  assert.deepEqual(sent(), [['w1', 'w2'], ['w1', 'orion']]);
  assert.deepEqual(list(), ['w1', 'orion']);                                     // not put back to the first save
  h.waiting.shift()({data: {ok: true}});
  await flush();
  assert.deepEqual(h.json("runStore.field('STAR_PRIORITY').value"), ['w1', 'orion']);
  /* Undoing an edit while it is being saved ends on the old list, not on the saved one. */
  h.store.save('STAR_PRIORITY', ['w1']);
  h.store.save('STAR_PRIORITY', ['w1', 'orion']);
  await flush();
  h.waiting.shift()({data: {ok: true}});
  await flush();
  assert.deepEqual(sent().slice(2), [['w1'], ['w1', 'orion']]);
});

/* ---------- other pages ---------- */
test('the page has a place for Run, and the Targets page has the Build targets switch in its header', () => {
  const html = read('../templates/index.html');
  assert.match(html, /id="run-page" data-needs="run"/);
  const targets = html.slice(html.indexOf('<section class="view view-targets"'), html.indexOf('<section class="view view-arch"'));
  assert.match(targets, /id="tgt-switch" data-needs="run"/);
  assert.ok(targets.indexOf('tgt-switch') < targets.indexOf('id="tgt-rows"'));
  assert.equal(targets.match(/Build targets/g).length, 1);
  assert.match(read('js/dashboard-run-view.js'), /<\$\{StrategySwitch\} id="activities\.target_farm" \/>/);
});

test('going to a switch shows the Run page with its row open', () => {
  const seen = [], h = page({extra: {showView: view => seen.push(view), requestAnimationFrame: work => work(),
    document: {querySelector: selector => { seen.push(selector); return {scrollIntoView() { seen.push('scrolled'); }}; }}}});
  h.run("runGoto('exp_gain_rush');runGoto('lootbug')");
  assert.deepEqual(seen, [h.run('RUN_VIEW'), '[data-run="buy.upgrades"]', 'scrolled']);
  assert.equal(h.run('runStore.get().open'), 'buy.upgrades');
});

test('the Arch tab has the plan switches, and a tap sends the explicit value', async () => {
  const els = {'arch-plan-switches': {innerHTML: ''}, 'arch-plan-state': {innerHTML: ''}, 'arch-builds': {innerHTML: ''}};
  const calls = [], toasts = [];
  const ctx = {document: {getElementById: id => els[id] ?? null, addEventListener() {}}, esc, jsArg: JSON.stringify,
               showToast: (message, isError) => toasts.push({message, isError}), cmd: () => true,
               fetch: (url, options) => { calls.push({url, method: options.method, body: JSON.parse(options.body)});
                 return Promise.resolve({json: async () => ({ok: true, plan: {enabled: false, dry_run: true}, builds: {}, build_names: []})}); }};
  ctx.icon = name => `<i-${name}></i-${name}>`;
  vm.createContext(ctx);
  vm.runInContext(read('js/dashboard-arch.js'), ctx);
  vm.runInContext(`renderArchBuilds(${JSON.stringify({plan: {enabled: true, dry_run: false}, builds: {}, build_names: []})})`, ctx);
  const html = els['arch-plan-switches'].innerHTML;
  assert.match(html, /<span class="run-name">Archaeology plan<\/span><span class="run-desc">Set the stat split and buy the upgrade rows the plan names\.<\/span>/);
  assert.match(html, /id="arch-plan-enabled" type="button" role="switch" aria-checked="true"[^>]*onclick="archPlanSet\("enabled",false\)"/);
  assert.match(html, /id="arch-plan-dry_run" type="button" role="switch" aria-checked="false"[^>]*onclick="archPlanSet\("dry_run",true\)"/);
  assert.doesNotMatch(els['arch-plan-state'].innerHTML, /Plan <b>/);          // said by the switch now
  await vm.runInContext(`archPlanSet('enabled',false)`, ctx);
  assert.deepEqual(calls, [{url: '/api/arch/plan', method: 'PATCH', body: {enabled: false}}]);
  assert.match(els['arch-plan-switches'].innerHTML, /id="arch-plan-enabled"[^>]*aria-checked="false"/);
  assert.match(els['arch-plan-switches'].innerHTML, /id="arch-plan-dry_run"[^>]*aria-checked="true"/);
  assert.match(read('../templates/index.html'), /id="arch-plan-switches"/);
});

test('every button that runs a workflow now uses the workflow row\'s own run', () => {
  /* S3c: no second "run now" command beside wf_run:<slug>. The detect_*_now
     commands the bot still accepts have no button. */
  const sources = ['../templates/index.html', 'js/dashboard-arch.js', 'js/dashboard-resources.js',
                   'js/dashboard-status.js', 'js/dashboard-core.js', 'js/dashboard-targets-store.js',
                   'js/dashboard-targets-view.js',
                   'js/dashboard-run-store.js', 'js/dashboard-run-view.js',
                   'js/dashboard-combos-store.js', 'js/dashboard-combos-view.js'].map(read).join('\n');
  assert.doesNotMatch(sources, /cmd\(\s*['"`][a-z_]+_now['"`]/);
  const runs = [...sources.matchAll(/cmd\(\s*(?:jsArg\()?['"`](wf_run:[a-z_]*)/g)].map(m => m[1]);
  assert.ok(runs.includes('wf_run:arch_apply') && runs.includes('wf_run:arch_read') && runs.includes('wf_run:currency_panel'));
});
