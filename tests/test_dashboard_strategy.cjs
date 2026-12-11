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

function harness(confirmAnswer) {
  const els = {'strat-top': {innerHTML: ''}, 'strat-rows': {innerHTML: ''}};
  const calls = [], prompts = [], toasts = [];
  const ctx = {
    document: {getElementById: id => els[id] ?? null, activeElement: null},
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
  vm.createContext(ctx);
  vm.runInContext(read('web/static/js/dashboard-strategy.js'), ctx);
  vm.runInContext(`stratRender(${JSON.stringify(payload())})`, ctx);
  return {ctx, calls, prompts, toasts};
}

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
    h.ctx.document.activeElement = {tagName: 'INPUT', closest: sel => (sel === '#body-strat' ? {} : null)};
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
