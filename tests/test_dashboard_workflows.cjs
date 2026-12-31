// Run with: node --test tests/test_dashboard_workflows.cjs
// The Workflows page: what a row says, the three lists, and what moves when.
const assert = require('node:assert/strict');
const {spawnSync} = require('node:child_process');
const {existsSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {page, read} = require('./helpers/dashboard_page.cjs');

const timer = (slug, more = {}) => ({slug, name: slug, triggers: [{every_s: 60}], trigger_text: 'every 1 min', enabled: true, ...more});
const demand = (slug, more = {}) => ({slug, name: slug, triggers: [], enabled: false, ...more});
function workflows(options) {
  const commands = [], h = page({extra: {cmd: command => { commands.push(command); return !h.refuse; }}, ...options});
  h.commands = commands;
  h.store = h.run('workflowsStore');
  h.take = (list, stars = {enabled: false}) => h.store.take({workflows: list, star_catcher: stars});
  h.lists = () => h.json('workflowsStore.get().lists');
  h.pageView = () => h.draw('html`<${WorkflowsPage} />`');
  h.sheet = () => h.draw('html`<${WorkflowSheets} />`');
  return h;
}

test('a row says when, what is next and the last result in the words of "What it did"', () => {
  const h = workflows(), now = Date.now() / 1000;
  h.take([timer('freebies', {name: 'Freebies', trigger_text: 'when the freebie gauge is nearly full, or every 3 h', next_remaining: 7200,
    last_hit_ts: now - 720, last_hit: 'claimed 3', hits_today: 6, run_count: 20}),
  timer('due', {next_remaining: 0, run_count: 3}), timer('new'), timer('going', {running: true}),
  timer('waits', {trigger_pending: {manual: true, age_s: 7}})]);
  const {text} = h.pageView();
  assert.match(text, /Freebies When the freebie gauge is nearly full, or every 3 h, next in 2 h Claimed 3[^,]*, 12 min ago, 6 today/);
  assert.match(text, /due Every 1 min, next: now Nothing to do so far/);
  assert.match(text, /new Every 1 min, next: now Not used yet/);
  assert.match(text, /going Running Every/);
  assert.match(text, /waits Waiting its turn Every/);
});

test('three lists: on, off and on demand; Stars is one of the rows', () => {
  const h = workflows();
  h.take([timer('b_off', {enabled: false}), timer('a_on'), demand('helper', {summary: 'Helps.'})], {enabled: true, hits_today: 2, last_hit_ts: Date.now() / 1000 - 40, last_hit: ''});
  assert.deepEqual(h.lists(), {on: ['a_on', 'stars'], off: ['b_off'], demand: ['helper']});
  const view = h.pageView();
  assert.match(view.text, /On demand \(1\) helper Not used yet/);
  assert.match(view.text, /Stars On every look at the mine .*40 s ago, 2 today/);
  assert.ok(!view.labelled('helper'));                                            // nothing to switch without a trigger
  assert.ok(view.labelled('Run helper now'));
  assert.ok(!view.labelled('Run Stars now'));
  view.labelled('Run helper now').props.onClick();
  assert.deepEqual(h.commands, ['wf_run:helper']);
  assert.deepEqual(h.toasts, [['helper: asked to run', false]]);
});

test('a switch sends one command and rests; a refused one does not', () => {
  const h = workflows();
  h.take([timer('lootbug')], {enabled: true});
  h.pageView().elements.find(e => e.props.role === 'switch' && e.props['aria-label'] === 'lootbug').props.onClick();
  assert.deepEqual(h.commands, ['wf_auto:lootbug']);
  assert.equal(h.store.toggle('lootbug'), false);                                 // a double tap would undo it
  assert.deepEqual(h.commands, ['wf_auto:lootbug']);
  h.refuse = true;
  assert.equal(h.store.toggle('stars'), false);
  assert.deepEqual(h.commands, ['wf_auto:lootbug', 'star_catcher_toggle']);
  assert.deepEqual(h.json('workflowsStore.get().resting'), {lootbug: true});
  assert.equal(h.store.run('lootbug'), false);
  assert.deepEqual(h.toasts, []);
});

test('a row stays where it is when it is switched, until the page opens again or a workflow comes', () => {
  const h = workflows(), list = (a, b) => [timer('alpha', {enabled: a}), timer('beta', {enabled: b})];
  h.take(list(true, false));
  h.take(list(false, true));
  assert.deepEqual([h.lists().on, h.lists().off], [['alpha'], ['beta', 'stars']]);
  h.store.arrange({workflows: list(false, true), star_catcher: {}});
  assert.deepEqual([h.lists().on, h.lists().off], [['beta'], ['alpha', 'stars']]);
  h.take([...list(true, true), timer('gamma')]);
  assert.deepEqual(h.lists().on, ['alpha', 'beta', 'gamma']);
});

test('while a finger is down new states wait; a lift that was never seen does not freeze the page', () => {
  const h = workflows();
  h.context.at = 1e12;
  h.run('st=createWorkflowsStore({send:()=>true,say(){},clock:()=>at})');
  const store = h.run('st'), running = () => store.row('alpha').state;
  const state = on => ({workflows: [timer('alpha', {running: on})]});
  store.take(state(false));
  store.hold();
  store.take(state(true));
  assert.equal(running(), '');
  store.release();
  assert.equal(running(), 'running');                                             // the newest state, at once
  store.hold();
  store.take(state(false));
  assert.equal(running(), 'running');
  h.context.at += 10001;
  store.take(state(false));
  assert.equal(running(), '');
});

test('a tap opens the sheet with the rest: about, last run, run now', () => {
  const h = workflows(), now = Date.now() / 1000;
  h.take([timer('craft', {name: 'Craft All', summary: 'Crafts every bar.', last_run_ts: now - 60, last_status: 'busy', run_count: 1234, next_remaining: 120, last_late_s: 30})]);
  assert.equal(h.sheet().text, '');
  h.pageView().all('row-open')[0].props.onClick();
  const sheet = h.sheet();
  assert.match(sheet.text, /Crafts every bar\. Runs Every 1 min Next In 2 min .*Last run 1 min ago\. The game was busy Since the start 1,234 runs Started late by 30 s, last time/);
  sheet.button('Run now').props.onClick();
  assert.deepEqual(h.commands, ['wf_run:craft']);
  assert.equal(h.sheet().text, '');
});

test('a workflow that an activity switches leads to that one switch', () => {
  const h = workflows(), slugs = ['target_upgrade', 'contracts_delve', 'contracts_buy', 'auto_prestige', 'exp_gain_rush'];
  h.run('went=[];runGoto=slug=>went.push(slug)');
  h.take([...slugs.map(slug => timer(slug)), timer('lootbug')]);
  const links = h.pageView().all('wf-policy');
  assert.equal(links.length, slugs.length);                                       // any other keeps its own switch
  for (const link of links) { assert.equal(link.props['data-on'], 'true'); link.props.onClick(); }
  assert.deepEqual(h.json('went').sort(), [...slugs].sort());
  assert.deepEqual(h.commands, []);
  assert.match(links.map(link => link.props['aria-label']).join('\n'), /auto_prestige: on\. Switched with Prestige in Plan, Run/);
  assert.match(links.map(link => link.props['aria-label']).join('\n'), /exp_gain_rush: on\. Switched by the Exp Gain target.* in Plan, Run/);
  assert.doesNotMatch(read('../../config/strategies.py'), /Field\("buy\.exp_gain_rush"/);
});

test('text of a workflow never becomes markup', () => {
  assert.doesNotMatch(read('js/dashboard-workflows-view.js'), /innerHTML|dangerously/);
});

test('every shipped workflow is in one list, with a sentence of what it does', () => {
  const root = join(__dirname, '..'), env = {...process.env, OBELISK_NO_DEVICE: '1'};
  const python = process.env.PYTHON || [join(root, '.venv/bin/python'), join(root, '.venv/Scripts/python.exe')].find(existsSync) || (process.platform === 'win32' ? 'python' : 'python3');
  const source = `import json
from config.config_workflows import _DEFAULT_WORKFLOWS as W
from config.workflow_summaries import SUMMARIES
from web import state_builder as sb
says = sb._watcher_says()
print(json.dumps([{"slug": slug, "name": wf.get("name", slug), "triggers": wf.get("triggers") or [], "summary": SUMMARIES.get(slug, ""),
  "trigger_text": sb._trigger_text(wf.get("triggers") or [], says), "enabled": bool(wf.get("enabled_default"))} for slug, wf in W.items()]))`;
  const r = spawnSync(python, ['-c', source], {cwd: root, encoding: 'utf8', env, maxBuffer: 32 * 1024 * 1024});
  assert.equal(r.status, 0, r.stderr || String(r.error));
  const rows = JSON.parse(r.stdout), h = workflows();
  assert.ok(rows.length >= 25);
  h.take(rows);
  const {on, off, demand: asked} = h.lists();
  assert.deepEqual([...on, ...off, ...asked].sort(), [...rows.map(row => row.slug), 'stars'].sort());
  assert.deepEqual([...asked].sort(), rows.filter(row => !row.triggers.length).map(row => row.slug).sort());
  for (const row of rows) assert.ok(row.summary, row.slug);
});
