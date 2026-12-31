// Run with: node --test tests/test_dashboard_strategy.cjs
// The strategy on the dashboard (docs/SIMPLIFY_PLAN.md section 3): one stored
// value per switch, drawn wherever a mount names it; the Prestige switch keeps
// its confirm step; the stored Buy All limit and the derived "every pass" flag
// (pets/happybot) read as two different things.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const read = path => readFileSync(join(__dirname, '..', path), 'utf8');
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

/* A page with the given mounts: {id: {stratSection}|{stratRows}}; summaries by section. */
const MOUNT_SELECTOR = '[data-strat-section],[data-strat-rows]';
function page(mounts = {'strat-rows': {stratSection: 'Buying'}}, summaries = []) {
  const els = {'strat-top': {innerHTML: ''}};
  for (const [id, dataset] of Object.entries(mounts)) els[id] = {id, dataset, innerHTML: ''};
  const marks = summaries.map(section => ({dataset: {stratSummary: section}, textContent: ''}));
  const document = {
    getElementById: id => els[id] ?? null, activeElement: null,
    querySelectorAll: selector => selector === MOUNT_SELECTOR
      ? Object.keys(mounts).map(id => els[id])
      : selector === '[data-strat-summary]' ? marks : [],
  };
  return {els, document, marks};
}
const typing = {tagName: 'INPUT', closest: sel => (sel === MOUNT_SELECTOR ? {} : null)};

function renderParts(payload) {
  const {els, document} = page();
  const ctx = {document,
               esc, jsArg: JSON.stringify, showToast() {}, fetch() {}, confirm: () => true};
  ctx.icon = name => `<i-${name}></i-${name}>`;
  vm.createContext(ctx);
  vm.runInContext(read('web/static/js/dashboard-strategy.js'), ctx);
  vm.runInContext(`stratRender(${JSON.stringify(payload)})`, ctx);
  return {top: els['strat-top'].innerHTML, rows: els['strat-rows'].innerHTML};
}

function render(payload) {
  return renderParts(payload).rows;
}

const field = (key, label, value) => ({key, label, kind: 'int', value, preset_value: value,
                                      changed: false, min: 0, max: 1000, group: 'Buying',
                                      hint: 'hint', editable: true});
const payload = (extra) => ({
  active: 'deep', presets: [], prestige: {rule: 'never', at_level: 0, source: ''},
  fields: [field('buy.upgrades', 'Buy upgrades', 1),
           field('buy.buy_all_passes', 'Buy All passes (0 = no limit)', 0),
           field('buy.sell_surplus', 'Sell surplus ore', 0)],
  controls: {},
  layout: [{section: 'Buying', rows: ['buy.upgrades', 'buy.buy_all_passes', 'buy.sell_surplus']}],
  changed: false, ...extra});

test('Buy All every pass is a stored switch beside the stored limit, not a derived line', () => {
  /* Until store version 9 "every pass" was derived from the pets and Happy-Bot
     floor modes and shown read-only. It is the field buy.every_pass now. */
  const every = {key: 'buy.every_pass', label: 'Buy All every pass', kind: 'bool', value: true,
                 preset_value: true, changed: false, group: 'Buying', hint: 'Use Buy All on every pass.',
                 editable: true};
  const data = payload();
  data.fields.splice(2, 0, every);
  data.layout = [{section: 'Buying', rows: ['buy.upgrades', 'buy.buy_all_passes', 'buy.every_pass', 'buy.sell_surplus']}];
  const rows = render(data);
  assert.match(rows, /Buy All passes \(0 = no limit\)/);
  assert.ok(rows.indexOf('Buy All passes (0 = no limit)') < rows.indexOf('data-strat-row="buy.every_pass"'));
  assert.match(rows, /id="strat-strat-rows-buy\.every_pass" type="button" role="switch" aria-checked="true"/);
  assert.doesNotMatch(rows, /derived from the floor mode|pets\/happybot|strat-value|buy-all-unlimited/);
});

test('no row names a floor mode', () => {
  const rows = render(payload({floor_mode: 'veinmorph', buy_all_unlimited: true}));   // an old payload's keys
  assert.doesNotMatch(rows, /[Ff]loor mode|veinmorph/);
  assert.doesNotMatch(renderParts(payload({floor_mode: 'veinmorph'})).top, /[Ff]loor mode|veinmorph/);
});

function harness(confirmAnswer, mounts, first) {
  const {els, document, marks} = page(mounts, ['Prestige', 'Stars', 'Contracts', 'Buying', 'Chain and drones']);
  const calls = [], prompts = [], toasts = [];
  const ctx = {
    document,
    esc, jsArg: JSON.stringify,
    confirm: message => { prompts.push(message); return confirmAnswer; },
    showToast: (message, isError) => toasts.push({message, isError}),
    loadRunSettings: () => {},
    fetch: (url, options) => {
      calls.push({url, body: options && options.body ? JSON.parse(options.body) : undefined});
      if (ctx.onFetch) ctx.onFetch(calls.length);
      const reply = ctx.replies.shift();
      return Promise.resolve({status: reply.status, json: async () => reply.data});
    },
    onFetch: null,
    replies: [],
  };
  ctx.icon = name => `<i-${name}></i-${name}>`;
  vm.createContext(ctx);
  vm.runInContext(read('web/static/js/dashboard-strategy.js'), ctx);
  vm.runInContext(`stratRender(${JSON.stringify(first || payload())})`, ctx);
  return {ctx, calls, prompts, toasts, els, marks};
}

test('the card says when the bot runs on the fallback record', () => {
  /* review follow-up 4, CR F8: same record, plus the note. */
  assert.match(renderParts(payload({store_unavailable: true})).top, /strategy store unavailable/);
  assert.match(renderParts(payload({store_unavailable: true})).top, /no prestige, no activities/);
  assert.doesNotMatch(renderParts(payload()).top, /strategy store unavailable/);
});

const okReply = () => ({status: 200, data: {ok: true, ...payload()}});
const needsConfirm = (preset, rule, at_level) => ({status: 409, data: {
  ok: false, needs_confirm: true, preset, rule, at_level, error: `${preset} would start prestiging`}});

test('a field save sends confirm only after the owner clicked OK', async () => {
  const h = harness(true);
  h.ctx.replies.push(needsConfirm('deep', 'xp', 0), okReply());
  await vm.runInContext(`stratSet('buy.buy_all_passes','3')`, h.ctx);
  assert.equal(h.calls.length, 2);
  assert.equal(h.calls[0].url, '/api/strategy/field');
  assert.equal(h.calls[0].body.confirm, undefined);            // never before the OK
  assert.equal(h.calls[0].body.preset, 'deep');               // the preset the card showed
  assert.equal(h.calls[1].body.confirm, true);
  assert.equal(h.prompts.length, 1);
  assert.match(h.prompts[0], /prestiges by the XP bar/);       // the server's rule, not a base one
});

test('cancelling the prompt sends nothing more and keeps the store as it was', async () => {
  const h = harness(false);
  h.ctx.replies.push(needsConfirm('deep', 'xp', 0));
  await vm.runInContext(`stratSet('buy.buy_all_passes','3')`, h.ctx);
  assert.equal(h.calls.length, 1);
  assert.equal(h.calls[0].body.confirm, undefined);
  assert.equal(h.toasts.filter(t => t.isError).length, 0);
});

test('a preset switch uses the server effective rule for the prompt', async () => {
  const h = harness(true);
  h.ctx.replies.push(needsConfirm('happybot', 'level', 135),
                     {status: 200, data: {ok: true, ...payload({active: 'happybot'})}});
  await vm.runInContext(`stratSelect('happybot')`, h.ctx);
  assert.equal(h.calls[0].body.preset, 'happybot');
  assert.equal(h.calls[0].body.confirm, undefined);
  assert.equal(h.calls[1].body.confirm, true);
  assert.match(h.prompts[0], /happybot prestiges at level 135/);
});

test('a reset goes through the same confirmation flow', async () => {
  const h = harness(true);
  h.ctx.replies.push(needsConfirm('pets', 'level', 160), okReply());
  await vm.runInContext(`stratReset('buy.buy_all_passes')`, h.ctx);
  assert.equal(h.calls[0].url, '/api/strategy/reset');
  assert.equal(h.calls[0].body.confirm, undefined);
  assert.equal(h.calls[1].body.confirm, true);
});

test('a stale edit is refused, asks for no confirmation and reloads the card', async () => {
  const h = harness(true);
  h.ctx.replies.push({status: 409, data: {ok: false, stale: true,
                        error: "the active preset is 'farm', not 'deep'; reload the card"}},
                     {status: 200, data: payload()});
  await vm.runInContext(`stratSet('buy.buy_all_passes','3')`, h.ctx);
  assert.equal(h.calls[0].url, '/api/strategy/field');
  assert.equal(h.prompts.length, 0);                          // nothing to confirm
  assert.equal(h.calls[1].url, '/api/strategy');               // reloaded instead
  assert.equal(h.toasts.filter(t => t.isError).length, 1);
});

test('a confirmation retry names the candidate the owner was shown', async () => {
  const h = harness(true);
  h.ctx.replies.push(needsConfirm('happybot', 'level', 135), okReply());
  await vm.runInContext(`stratSelect('happybot')`, h.ctx);
  assert.deepEqual(h.calls[1].body.expect,
                   {preset: 'happybot', rule: 'level', at_level: 135});
});

test('a change that would now arm something else asks again and writes nothing', async () => {
  const h = harness(true);
  h.ctx.replies.push(needsConfirm('pets', 'level', 160),
                     needsConfirm('pets', 'level', 172),   // the store moved meanwhile
                     {status: 200, data: payload()});      // the reload
  await vm.runInContext(`stratSelect('pets')`, h.ctx);
  assert.equal(h.calls.length, 3);
  assert.equal(h.calls[1].body.expect.at_level, 160);
  assert.equal(h.calls[2].url, '/api/strategy');           // the card is re-read
  const errors = h.toasts.filter(t => t.isError);
  assert.equal(errors.length, 1);
  assert.equal(errors[0].message, 'pets would start prestiging');   // the server's own text
});

test('a mutation response does not replace a control the owner is typing into', async () => {
  const h = harness(true);
  h.ctx.replies.push({status: 200, data: {ok: true, ...payload(farmLevel)}});
  h.ctx.document.activeElement = typing;
  const top = h.ctx.document.getElementById('strat-top');
  const before = top.innerHTML;
  await vm.runInContext(`stratSet('buy.buy_all_passes','3')`, h.ctx);
  assert.equal(top.innerHTML, before);              // accepted, not rendered yet
  assert.equal(vm.runInContext('stratData.active', h.ctx), 'deep');
  h.ctx.document.activeElement = null;
  vm.runInContext('stratFlush()', h.ctx);           // editing ended
  assert.notEqual(top.innerHTML, before);
  assert.equal(vm.runInContext('stratData.active', h.ctx), 'farm');
});

test('a GET that began before a completed change is discarded', async () => {
  const h = harness(true);
  h.ctx.replies.push({status: 200, data: payload(farmLevel)});
  const top = h.ctx.document.getElementById('strat-top');
  const before = top.innerHTML;
  vm.runInContext('loadStrategy()', h.ctx);
  vm.runInContext('stratGen++', h.ctx);              // a change completed after it began
  await flush();
  assert.equal(top.innerHTML, before);
  assert.equal(vm.runInContext('stratData.active', h.ctx), 'deep');
});

const flush = () => new Promise(resolve => setTimeout(resolve, 5));

test('a confirm retry sends the preset the card showed at the first POST', async () => {
  const h = harness(true);
  h.ctx.replies.push(needsConfirm('deep', 'xp', 0), okReply());
  /* The card re-renders to another preset while the first POST is in flight. */
  h.ctx.onFetch = n => {
    if (n === 1) vm.runInContext(`stratRender(${JSON.stringify(payload({active: 'farm'}))})`, h.ctx);
  };
  await vm.runInContext(`stratSet('buy.buy_all_passes','3')`, h.ctx);
  assert.equal(h.calls.length, 2);
  assert.equal(h.calls[0].body.preset, 'deep');
  assert.equal(h.calls[1].body.preset, 'deep');     // not the new 'farm'
  assert.equal(h.calls[1].body.key, 'buy.buy_all_passes');
  assert.equal(h.calls[1].body.confirm, true);
});

const farmLevel = {active: 'farm',
                   prestige: {rule: 'level', at_level: 160, source: 'PRESTIGE_TARGET_LEVEL'}};

test('a GET response does not replace the card while the owner is editing', async () => {
  const h = harness(true);
  h.ctx.replies.push({status: 200, data: payload(farmLevel)});
  /* The owner focuses a field while the GET is in flight. */
  h.ctx.onFetch = () => {
    h.ctx.document.activeElement = typing;
  };
  const top = h.ctx.document.getElementById('strat-top');
  const before = top.innerHTML;
  vm.runInContext('loadStrategy()', h.ctx);
  await flush();
  assert.equal(top.innerHTML, before);              // kept the input and values
  assert.equal(vm.runInContext('stratData.active', h.ctx), 'deep');
  /* Once the edit ended, the next GET applies. */
  h.ctx.onFetch = null;
  h.ctx.document.activeElement = null;
  h.ctx.replies.push({status: 200, data: payload(farmLevel)});
  vm.runInContext('loadStrategy()', h.ctx);
  await flush();
  assert.notEqual(top.innerHTML, before);
  assert.equal(vm.runInContext('stratData.active', h.ctx), 'farm');
});

test('the summary names a prestige limit only when it is set and the rule prestiges', () => {
  const top = extra => {
    const h = harness(true);
    vm.runInContext(`stratRender(${JSON.stringify(payload(extra))})`, h.ctx);
    return h.ctx.document.getElementById('strat-top').innerHTML;
  };
  const level = {rule: 'level', at_level: 160, source: 'PRESTIGE_TARGET_LEVEL'};
  assert.doesNotMatch(top({prestige: {...level, after_minutes: 0, at_floor: 0}}), /or after|or at floor/);
  assert.doesNotMatch(top({prestige: level}), /or after|or at floor/);       // an older payload
  assert.match(top({prestige: {...level, after_minutes: 240, at_floor: 96}}),
               /prestiges at level 160, or after 240 min, or at floor 96/);
  assert.match(top({prestige: {rule: 'xp', at_level: 0, source: '', at_floor: 96}}),
               /prestiges by the XP bar, or at floor 96/);
  const never = top({prestige: {rule: 'never', at_level: 0, source: '', after_minutes: 240, at_floor: 96}});
  assert.match(never, /never prestiges/);
  assert.doesNotMatch(never, /or after|or at floor/);
});

/* ---------- one stored value per switch, shown in two places (plan section 3) ---------- */

const bool = (key, label, value, hint) => ({key, label, kind: 'bool', value, preset_value: value,
                                            changed: false, group: 'Activities', hint: hint || 'what it does', editable: true});
const control = (key, kind, value, extra) => ({key, label: {'prestige.on': 'Prestige', 'sell.mode': 'Sell surplus ore',
                                                           'chain.mode': 'Chain'}[key], hint: 'what it does',
                                               kind, control: true, value, preset_value: value, changed: false, ...extra});
const ACTIVITY_MOUNTS = {'strat-act': {stratSection: 'Activities'}, 'strat-prestige': {stratSection: 'Prestige'},
                         'strat-chain': {stratSection: 'Chain and drones'}, 'strat-targets': {stratRows: 'activities.target_farm'}};
const activities = (extra) => payload({
  fields: [bool('activities.target_farm', 'Build targets', true, 'Farm what the next target costs, then buy it.'),
           bool('activities.star_park', 'Park on star buffs', true),
           bool('activities.star_follow', 'Follow star floors', false),
           bool('activities.delve', 'Contract farming', true),
           bool('buy.contracts_on', 'Contract buys', false),
           {...field('buy.contracts', 'Contract plan', 'deep'), kind: 'choice', choices: ['prestige', 'deep', 'fight']},
           bool('buy.upgrades', 'Buy upgrades', true),
           {...field('prestige.at_level', 'At level', 0), max: 999}],
  controls: {'prestige.on': control('prestige.on', 'bool', false),
             'sell.mode': control('sell.mode', 'choice', 'off', {choices: ['off', 'surplus', 'targets']}),
             'chain.mode': control('chain.mode', 'chain', 'running',
                                   {choices: ['running', 'paused', 'from_floor'], floor: 0, min: 1, max: 1000})},
  layout: [{section: 'Activities', rows: ['activities.target_farm', 'activities.star_park', 'prestige.on', 'sell.mode']},
           {section: 'Prestige', rows: ['prestige.on', 'prestige.at_level']},
           {section: 'Chain and drones', rows: ['chain.mode']}],
  ...extra});
const html = (h, id) => h.els[id].innerHTML;

test('a switch is drawn in every mount that names it, with the name and description of the plan', () => {
  const h = harness(true, ACTIVITY_MOUNTS, activities());
  for (const id of ['strat-act', 'strat-targets']) {
    assert.match(html(h, id), /data-strat-row="activities\.target_farm"/, id);
    assert.match(html(h, id), /<span class="run-name">Build targets<\/span><span class="run-desc">Farm what the next target costs, then buy it\.<\/span>/, id);
    assert.match(html(h, id), new RegExp(`id="strat-${id}-activities\\.target_farm" type="button" role="switch" aria-checked="true"`), id);
  }
  // The Targets mount names one row and shows only that one; a section shows its rows in order.
  assert.doesNotMatch(html(h, 'strat-targets'), /star_park|prestige\.on/);
  assert.ok(html(h, 'strat-act').indexOf('activities.target_farm') < html(h, 'strat-act').indexOf('activities.star_park'));
  assert.match(html(h, 'strat-act'), /data-strat-row="prestige\.on"/);
  assert.match(html(h, 'strat-prestige'), /data-strat-row="prestige\.on"/);
  // No internal field key is printed as text.
  assert.doesNotMatch(html(h, 'strat-act'), />activities\.target_farm</);
});

test('a change made in one place redraws every copy from the one stored value', async () => {
  const h = harness(true, ACTIVITY_MOUNTS, activities());
  const off = activities();
  off.fields[0] = {...off.fields[0], value: false, changed: true};
  h.ctx.replies.push({status: 200, data: {ok: true, ...off}});
  await vm.runInContext(`stratToggle('activities.target_farm')`, h.ctx);
  assert.deepEqual(h.calls.map(c => [c.url, c.body.key, c.body.value]),
                   [['/api/strategy/field', 'activities.target_farm', false]]);
  for (const id of ['strat-act', 'strat-targets']) {
    assert.match(html(h, id), new RegExp(`id="strat-${id}-activities\\.target_farm" type="button" role="switch" aria-checked="false"`), id);
    assert.match(html(h, id), /not preset/, id);
  }
});

test('switching Prestige on asks first; declining sends nothing more and leaves it off', async () => {
  const h = harness(false, ACTIVITY_MOUNTS, activities());
  h.ctx.replies.push(needsConfirm('deep', 'xp', 0));
  await vm.runInContext(`stratToggle('prestige.on')`, h.ctx);
  assert.equal(h.calls.length, 1);
  assert.deepEqual([h.calls[0].body.key, h.calls[0].body.value, h.calls[0].body.confirm], ['prestige.on', true, undefined]);
  assert.match(h.prompts[0], /prestiges by the XP bar/);
  assert.match(html(h, 'strat-act'), /id="strat-strat-act-prestige\.on" type="button" role="switch" aria-checked="false"/);
  assert.equal(h.toasts.filter(t => t.isError).length, 0);
});

test('a confirmed Prestige switch is bound to the candidate shown, and both copies turn on', async () => {
  const h = harness(true, ACTIVITY_MOUNTS, activities());
  const armed = activities({prestige: {rule: 'xp', at_level: 0, source: ''}});
  armed.controls['prestige.on'] = {...armed.controls['prestige.on'], value: true, changed: true};
  h.ctx.replies.push(needsConfirm('deep', 'xp', 0), {status: 200, data: {ok: true, ...armed}});
  await vm.runInContext(`stratToggle('prestige.on')`, h.ctx);
  assert.equal(h.calls[1].body.confirm, true);
  assert.deepEqual(h.calls[1].body.expect, {preset: 'deep', rule: 'xp', at_level: 0});
  for (const id of ['strat-act', 'strat-prestige']) {
    assert.match(html(h, id), new RegExp(`id="strat-${id}-prestige\\.on" type="button" role="switch" aria-checked="true"`), id);
  }
  assert.equal(h.marks.find(m => m.dataset.stratSummary === 'Prestige').textContent, 'by XP');
});

test('switching Prestige off asks nothing', async () => {
  const on = activities({prestige: {rule: 'level', at_level: 190, source: ''}});
  on.controls['prestige.on'] = {...on.controls['prestige.on'], value: true};
  const h = harness(true, ACTIVITY_MOUNTS, on);
  h.ctx.replies.push({status: 200, data: {ok: true, ...activities()}});
  await vm.runInContext(`stratToggle('prestige.on')`, h.ctx);
  assert.equal(h.prompts.length, 0);
  assert.deepEqual([h.calls[0].body.key, h.calls[0].body.value], ['prestige.on', false]);
});

test('"At level" 0 reads "by XP" beside the number, and a level does not', () => {
  const h = harness(true, ACTIVITY_MOUNTS, activities());
  assert.match(html(h, 'strat-prestige'), /<span class="strat-tag">by XP<\/span><input id="strat-strat-prestige-prestige\.at_level"/);
  const level = activities();
  level.fields[7] = {...level.fields[7], value: 190};
  vm.runInContext(`stratRender(${JSON.stringify(level)})`, h.ctx);
  assert.doesNotMatch(html(h, 'strat-prestige'), /by XP/);
});

test('the Chain control is one choice, with the floor beside it only when it runs from a floor', async () => {
  const h = harness(true, ACTIVITY_MOUNTS, activities());
  assert.match(html(h, 'strat-chain'), /<option value="from_floor">running from floor<\/option>/);
  assert.doesNotMatch(html(h, 'strat-chain'), /-floor"/);
  const from = activities();
  from.controls['chain.mode'] = {...from.controls['chain.mode'], value: 'from_floor', floor: 60};
  h.ctx.replies.push({status: 200, data: {ok: true, ...from}});
  await vm.runInContext(`stratChoose('chain.mode','from_floor')`, h.ctx);
  // Choosing "from floor" sends a floor at once: the store never holds the mode without one.
  assert.deepEqual([h.calls[0].body.key, h.calls[0].body.value, h.calls[0].body.floor], ['chain.mode', 'from_floor', 60]);
  assert.match(html(h, 'strat-chain'), /id="strat-strat-chain-chain\.mode-floor" type="number"[^>]*value="60"/);
  assert.equal(h.marks.find(m => m.dataset.stratSummary === 'Chain and drones').textContent, 'Chain from floor 60');
  h.ctx.replies.push({status: 200, data: {ok: true, ...from}});
  await vm.runInContext(`stratChainFloor('73')`, h.ctx);
  assert.deepEqual([h.calls[1].body.value, h.calls[1].body.floor], ['from_floor', 73]);
  await vm.runInContext(`stratChainFloor('0')`, h.ctx);            // out of range: refused here
  assert.equal(h.calls.length, 2);
  assert.equal(h.toasts.filter(t => t.isError).length, 1);
});

test('the Sell control posts one of off, surplus or targets', async () => {
  const h = harness(true, ACTIVITY_MOUNTS, activities());
  assert.match(html(h, 'strat-act'), /<option value="off" selected>off<\/option><option value="surplus">surplus<\/option><option value="targets">targets<\/option>/);
  h.ctx.replies.push({status: 200, data: {ok: true, ...activities()}});
  await vm.runInContext(`stratChoose('sell.mode','targets')`, h.ctx);
  assert.deepEqual([h.calls[0].body.key, h.calls[0].body.value, h.calls[0].body.floor], ['sell.mode', 'targets', undefined]);
});

test('section summaries say what each section does while it is closed', () => {
  const h = harness(true, ACTIVITY_MOUNTS, activities());
  const text = section => h.marks.find(m => m.dataset.stratSummary === section).textContent;
  assert.equal(text('Prestige'), 'off');
  assert.equal(text('Stars'), 'park on buffs');
  assert.equal(text('Contracts'), 'farming');
  assert.equal(text('Buying'), 'upgrades');
  assert.equal(text('Chain and drones'), 'Chain running');
  vm.runInContext(`stratRender(${JSON.stringify(activities({prestige: {rule: 'level', at_level: 190, source: '', after_minutes: 240, at_floor: 0}}))})`, h.ctx);
  assert.equal(text('Prestige'), 'at level 190, or after 240 min');
});

test('the page gives every layout section a mount, repeats Build targets on the Targets tab and has no second card', () => {
  const page = read('web/templates/index.html');
  for (const section of ['Activities', 'Stars', 'Contracts', 'Prestige', 'Buying', 'Chain and drones']) {
    assert.match(page, new RegExp(`id="strat-[a-z]+" data-strat-section="${section}"`), section);
  }
  for (const section of ['Stars', 'Contracts', 'Prestige', 'Buying', 'Chain and drones']) {
    assert.match(page, new RegExp(`data-strat-summary="${section}"`), section);
  }
  const targets = page.slice(page.indexOf('<section class="view view-targets"'), page.indexOf('<section class="view view-arch"'));
  assert.match(targets, /id="strat-targets" data-strat-rows="activities\.target_farm"/);
  assert.ok(targets.indexOf('strat-targets') < targets.indexOf('id="tgt-rows"'));
  assert.doesNotMatch(page, /id="card-strat"|id="strat-rows"/);
  // Mount ids are unique: a row drawn twice gets two element ids from them.
  const ids = [...page.matchAll(/id="(strat-[a-z]+)" data-strat-/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  // The live settings of a section sit in that section.
  for (const place of ['stars', 'prestige', 'buying', 'run']) assert.match(page, new RegExp(`data-run-place="${place}"`), place);
});

test('a workflow row whose switch is an activity shows the state and leads to the one control', () => {
  const ctx = {document: {getElementById: () => null}, esc, jsArg: JSON.stringify, localStorage: {getItem: () => null, setItem() {}}};
  ctx.icon = name => `<i-${name}></i-${name}>`;
  vm.createContext(ctx);
  vm.runInContext(read('web/static/js/dashboard-strategy.js'), ctx);
  const status = read('web/static/js/dashboard-status.js');
  const start = status.indexOf('function _switchHtml'), end = status.indexOf('function _featureRowHtml');
  vm.runInContext('function _wfStatus(){return ""}function _wfTriggerText(){return "every 1 min"}function _wfHasTimer(){return false}'
    + 'function _wfLastText(){return "no hit yet"}function _wfTitle(){return ""}function fmtSec(v){return v}'
    + status.slice(start, end), ctx);
  const row = (slug, enabled) => vm.runInContext(`_workflowRowHtml(${JSON.stringify({slug, name: slug, enabled})},{now:0,toggle:true,run:true})`, ctx);
  for (const slug of ['target_upgrade', 'contracts_delve', 'contracts_buy', 'auto_prestige']) {
    const on = row(slug, true), off = row(slug, false);
    assert.doesNotMatch(on, /role="switch"/, slug);                    // no second switch
    assert.match(on, new RegExp(`<button class="wf-policy on" type="button" onclick="stratGoto\\("${slug}"\\)"`), slug);
    assert.match(off, /<button class="wf-policy" type="button"/, slug);
    assert.match(on, /wf-run/, slug);                                  // the row's own run stays
  }
  assert.match(row('auto_prestige', true), /Prestige is switched in Plan, Run, under Prestige/);
  assert.match(row('target_upgrade', true), /Build targets is switched in Plan, Targets/);
  // Any other workflow keeps its Auto switch.
  assert.match(row('lootbug', true), /role="switch"[^>]*data-command="wf_auto:lootbug"/);
});

/* ---------- S3c: the small switches ---------- */

test('the Exp Gain rush row has no switch: it leads to the Exp Gain target', () => {
  const ctx = {document: {getElementById: () => null}, esc, jsArg: JSON.stringify};
  ctx.icon = name => `<i-${name}></i-${name}>`;
  vm.createContext(ctx);
  vm.runInContext(read('web/static/js/dashboard-strategy.js'), ctx);
  const status = read('web/static/js/dashboard-status.js');
  const start = status.indexOf('function _switchHtml'), end = status.indexOf('function _featureRowHtml');
  vm.runInContext('function _wfStatus(){return ""}function _wfTriggerText(){return "every 2 min"}function _wfHasTimer(){return false}'
    + 'function _wfLastText(){return ""}function _wfTitle(){return ""}function fmtSec(v){return v}'
    + status.slice(start, end), ctx);
  const row = enabled => vm.runInContext(`_workflowRowHtml(${JSON.stringify({slug: 'exp_gain_rush', name: 'Exp Gain rush', enabled})},{now:0,toggle:true,run:true})`, ctx);
  assert.doesNotMatch(row(true), /role="switch"/);
  assert.match(row(true), /class="wf-policy on"[^>]*onclick="stratGoto\("exp_gain_rush"\)"/);
  assert.match(row(false), /Exp Gain rush is switched by the Exp Gain target in Plan, Run, under Buying/);
  assert.doesNotMatch(read('config/strategies.py'), /Field\("buy\.exp_gain_rush"/);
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
  vm.runInContext(read('web/static/js/dashboard-arch.js'), ctx);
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
  assert.match(read('web/templates/index.html'), /id="arch-plan-switches"/);
});

test('every button that runs a workflow now uses the workflow row\'s own run', () => {
  /* S3c: no second "run now" command beside wf_run:<slug>. The detect_*_now
     commands the bot still accepts have no button. */
  const sources = ['web/templates/index.html', 'web/static/js/dashboard-arch.js', 'web/static/js/dashboard-resources.js',
                   'web/static/js/dashboard-status.js', 'web/static/js/dashboard-core.js', 'web/static/js/dashboard-targets-store.js',
                   'web/static/js/dashboard-targets-view.js',
                   'web/static/js/dashboard-strategy.js', 'web/static/js/dashboard-run.js'].map(read).join('\n');
  assert.doesNotMatch(sources, /cmd\(\s*['"`][a-z_]+_now['"`]/);
  const runs = [...sources.matchAll(/cmd\(\s*(?:jsArg\()?['"`](wf_run:[a-z_]*)/g)].map(m => m[1]);
  assert.ok(runs.includes('wf_run:arch_apply') && runs.includes('wf_run:arch_read') && runs.includes('wf_run:currency_panel'));
});
