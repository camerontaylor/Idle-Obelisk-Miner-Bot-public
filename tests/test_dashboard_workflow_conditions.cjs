// Run with: node --test tests/test_dashboard_workflow_conditions.cjs
// Workflow editor: all/any/not combinators round-trip through the JSON
// fallback editor, nested if limits, and the max_times / on_error fields.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const unesc = s => s.replace(/&(amp|lt|gt|quot|#39);/g, (m, e)=>({amp:'&',lt:'<',gt:'>',quot:'"','#39':"'"}[e]));

function editor(bodies, withMutations){
  const toasts = [], posts = [];
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc, jsArg: v=>JSON.stringify(v),
    localStorage:{getItem(){return null;}, setItem(){}},
    document:{querySelectorAll(){return bodies;}, getElementById(){return null;},
              createElement(){return {};}, head:{appendChild(){}}},
    showToast(msg, err){ toasts.push([msg, !!err]); },
    fetch(url, options){ posts.push([url, options]); return Promise.resolve({json:()=>({ok:true})}); },
  });
  for(const file of ['core', 'render', 'if']){
    const source = readFileSync(join(__dirname, `../web/static/js/dashboard-workflow-editor-${file}.js`), 'utf8');
    vm.runInContext(source, context);
  }
  if(withMutations){
    const source = readFileSync(join(__dirname, '../web/static/js/dashboard-workflow-editor-mutations.js'), 'utf8')
      .replace(/loadWorkflows\(\);\s*$/, '');
    vm.runInContext(source, context);
  }
  return {context, toasts, posts, run: code => vm.runInContext(code, context)};
}

/* A fake workflow body with one condition box holding a kind select and a JSON textarea. */
function condBody(slug, condPath, kind, jsonKey, json){
  const select = {dataset:{condField:'kind'}, value:kind, tagName:'SELECT'};
  const area = {dataset:{condJson:jsonKey}, value:json, tagName:'TEXTAREA'};
  const box = {dataset:{condPath}, querySelectorAll(sel){
    if(sel === '[data-cond-field]') return [select];
    if(sel === '[data-cond-json]') return [area];
    return [];
  }};
  const body = {dataset:{wfkey:slug}, querySelectorAll(sel){ return sel === '.wfe-cond' ? [box] : []; }};
  return {body, select, area};
}

const NESTED = {kind:'all', conditions:[
  {kind:'delve_active'},
  {kind:'not', condition:{kind:'any', conditions:[{kind:'pets_mode'}, {kind:'target_farming'}]}},
  {kind:'floor_gte', value:30},
]};

test('combinator conditions render as JSON and round-trip unchanged through collect', () => {
  const {body, area} = condBody('wf', '0.branches.0.condition', 'all', 'conditions', '');
  const ed = editor([body]);
  ed.run(`wfeData = {wf:{steps:[{type:'if', branches:[{condition:${JSON.stringify(NESTED)}, steps:[]}], else_steps:null}]}}`);
  const html = ed.run(`renderConditionEditor(wfeData.wf.steps[0].branches[0].condition, '0.branches.0.condition')`);
  assert.match(html, /<textarea data-cond-json="conditions"/);
  assert.match(html, /data-prev-kind="all"/);
  assert.match(html, /list stateful kinds \(delve_active\) first/);
  assert.match(html, /<option value="all"\s+selected>/);
  area.value = unesc(html.match(/<textarea[^>]*>([\s\S]*?)<\/textarea>/)[1]);
  const out = JSON.parse(ed.run('JSON.stringify(collectWorkflows())'));
  assert.deepEqual(out.wf.steps[0].branches[0].condition, NESTED);
  assert.equal(ed.run('wfeCondJsonError'), '');
  /* the not combinator edits its single child object */
  const notHtml = ed.run(`renderConditionEditor({kind:'not', condition:{kind:'last_step_ok'}}, 'x')`);
  assert.match(notHtml, /<textarea data-cond-json="condition"/);
});

test('invalid combinator JSON keeps the saved condition and blocks Save', () => {
  const {body, area} = condBody('wf', '0.branches.0.condition', 'all', 'conditions', '[{"kind":');
  const ed = editor([body]);
  ed.run(`wfeData = {wf:{steps:[{type:'if', branches:[{condition:${JSON.stringify(NESTED)}, steps:[]}]}]}}`);
  ed.run('collectWorkflows()');
  assert.deepEqual(JSON.parse(ed.run('JSON.stringify(wfeData.wf.steps[0].branches[0].condition)')), NESTED);
  assert.match(ed.run('wfeCondJsonError'), /wf 0\.branches\.0\.condition: invalid JSON/);
  ed.run('saveWorkflows()');
  assert.equal(ed.posts.length, 0);
  assert.match(ed.toasts[0][0], /Not saved: condition/);
  for(const bad of ['[]', '{"kind":"last_step_ok"}', '[1]']){
    area.value = bad;
    ed.run('collectWorkflows()');
    assert.match(ed.run('wfeCondJsonError'), /nonempty JSON list/);
  }
  area.value = '[{"kind":"last_step_ok"}]';
  ed.run('saveWorkflows()');
  assert.equal(ed.posts.length, 1);
  assert.deepEqual(JSON.parse(ed.posts[0][1].body).wf.steps[0].branches[0].condition,
                   {kind:'all', conditions:[{kind:'last_step_ok'}]});
});

test('changing the kind wraps and unwraps conditions without losing children', () => {
  const ed = editor([]);
  const morph = (cond, prev, kind) => JSON.parse(ed.run(
    `(()=>{const c=${JSON.stringify(cond)}; c.kind=${JSON.stringify(kind)}; _morphCondition(c, ${JSON.stringify(prev)}, ${JSON.stringify(kind)}); return JSON.stringify(c);})()`));
  const leaf = {kind:'floor_gte', value:30};
  assert.deepEqual(morph(leaf, 'floor_gte', 'all'), {kind:'all', conditions:[leaf]});
  assert.deepEqual(morph(leaf, 'floor_gte', 'not'), {kind:'not', condition:leaf});
  assert.deepEqual(morph(NESTED, 'all', 'any'), {...NESTED, kind:'any'});
  assert.deepEqual(morph(NESTED, 'all', 'not'), {kind:'not', condition:NESTED});
  assert.deepEqual(morph({kind:'not', condition:leaf}, 'not', 'all'), {kind:'all', conditions:[leaf]});
  assert.deepEqual(morph(NESTED, 'all', 'last_step_ok'), {kind:'last_step_ok'});
  assert.deepEqual(morph(leaf, 'floor_gte', 'floor_lte'), {kind:'floor_lte', value:30});
});

test('if blocks nest up to the configured depth in the editor', () => {
  const ed = editor([]);
  assert.equal(ed.run(`_pathDepth('2')`), 0);
  assert.equal(ed.run(`_pathDepth('2.branches.0.steps.1')`), 1);
  assert.equal(ed.run(`_pathDepth('2.branches.0.steps.1.else_steps.0.branches.1.steps.0')`), 3);
  const offersIf = depth => /value="if"/.test(ed.run(`renderAddStepRow('wf', 'x', ${depth})`));
  assert.deepEqual([0, 1, 2, 3].map(offersIf), [true, true, true, false]);
  ed.run('wfeMaxIfDepth = 1');
  assert.deepEqual([0, 1].map(offersIf), [true, false]);
  ed.run('wfeMaxIfDepth = 3');
  const twoLevels = {type:'if', branches:[{condition:{kind:'last_step_ok'}, steps:[{type:'if', branches:[], else_steps:[]}]}]};
  assert.equal(ed.run(`_ifHeight(${JSON.stringify(twoLevels)})`), 2);
  assert.equal(ed.run(`_ifTooDeep(${JSON.stringify(twoLevels)}, 1)`), false);
  assert.equal(ed.run(`_ifTooDeep(${JSON.stringify(twoLevels)}, 2)`), true);
  assert.equal(ed.run(`_ifTooDeep({type:'tap_xy'}, 5)`), false);
});

test('max_times and on_error render on steps and if blocks and blanks are not saved', () => {
  const maxTimes = {dataset:{path:'0.max_times', ftype:'num'}, value:'', tagName:'INPUT'};
  const onError = {dataset:{path:'0.on_error'}, value:'', tagName:'SELECT'};
  const body = {dataset:{wfkey:'wf'}, querySelectorAll(sel){
    return sel.startsWith('input[data-path]') ? [maxTimes, onError] : [];
  }};
  const ed = editor([body]);
  ed.run(`wfeData = {wf:{steps:[{type:'wait_stable', roi:[], required:false}]}}`);
  const html = ed.run(`renderStep(wfeData.wf.steps[0], '0', 'wf')`);
  assert.match(html, /data-path="0\.max_times"/);
  assert.match(html, /data-path="0\.on_error"/);
  assert.match(html, /guard later fixed-coordinate taps with a template condition/);
  assert.match(html, /data-path="0\.stable_s"/);
  assert.match(html, /Wait Until Stable/);
  let step = JSON.parse(ed.run('JSON.stringify(collectWorkflows().wf.steps[0])'));
  assert.equal('max_times' in step, false);
  assert.equal('on_error' in step, false);
  maxTimes.value = '2'; onError.value = 'continue';
  step = JSON.parse(ed.run('JSON.stringify(collectWorkflows().wf.steps[0])'));
  assert.equal(step.max_times, 2);
  assert.equal(step.on_error, 'continue');
  const ifHtml = ed.run(`renderIfStep({type:'if', branches:[{condition:{kind:'last_step_ok'}, steps:[]}]}, '1', 'wf')`);
  assert.match(ifHtml, /data-path="1\.on_error"/);
});

test('verified tap fields: expect renders as text, round-trips, blanks are not saved, bad JSON blocks Save', () => {
  const TILE = {kind:'template_visible', template:'menu/this_prestige/contracts_tpl', roi:[10,769,890,1400], threshold:0.9};
  const expect = {dataset:{path:'0.expect', ftype:'expect'}, value:'', tagName:'INPUT'};
  const roi = {dataset:{path:'0.expect_roi', ftype:'roi'}, value:'', tagName:'INPUT'};
  const timeout = {dataset:{path:'0.expect_timeout_s', ftype:'num'}, value:'', tagName:'INPUT'};
  const retries = {dataset:{path:'0.expect_retries', ftype:'num'}, value:'', tagName:'INPUT'};
  const body = {dataset:{wfkey:'wf'}, querySelectorAll(sel){
    return sel.startsWith('input[data-path]') ? [expect, roi, timeout, retries] : [];
  }};
  const ed = editor([body]);
  ed.run(`function _renderTplPicker(val, attrs){ return '<input ' + attrs + '>'; }`);   /* editor-tpl.js is not loaded */
  ed.run(`wfeData = {wf:{steps:[{type:'click_template', template:'menu/main_menu_tpl', expect:${JSON.stringify(TILE)}}]}}`);
  const html = ed.run(`renderStep(wfeData.wf.steps[0], '0', 'wf')`);
  for(const k of ['expect', 'expect_roi', 'expect_timeout_s', 'expect_retries'])
    assert.match(html, new RegExp(`data-path="0\\.${k}"`));
  expect.value = unesc(html.match(/data-path="0\.expect" data-ftype="expect" value="([^"]*)"/)[1]);
  let step = JSON.parse(ed.run('JSON.stringify(collectWorkflows().wf.steps[0])'));
  assert.deepEqual(step.expect, TILE);
  for(const k of ['expect_roi', 'expect_timeout_s', 'expect_retries']) assert.equal(k in step, false);
  expect.value = ' changed '; roi.value = '0, 0, 90, 90'; timeout.value = '1.5'; retries.value = '2';
  step = JSON.parse(ed.run('JSON.stringify(collectWorkflows().wf.steps[0])'));
  assert.equal(step.expect, 'changed');
  assert.deepEqual(step.expect_roi, [0, 0, 90, 90]);
  assert.equal(step.expect_timeout_s, 1.5);
  assert.equal(step.expect_retries, 2);
  expect.value = ''; roi.value = ''; timeout.value = ''; retries.value = '';
  step = JSON.parse(ed.run('JSON.stringify(collectWorkflows().wf.steps[0])'));
  assert.equal('expect' in step, false);
  assert.equal('expect_roi' in step, false);
  ed.run(`wfeData.wf.steps[0].expect = 'changed'`);
  for(const bad of ['moved', '{"kind":', '[1]', '{"template":"x"}']){
    expect.value = bad;
    ed.run('collectWorkflows()');
    assert.match(ed.run('wfeCondJsonError'), /wf 0\.expect: expect: changed or a JSON condition object/);
    assert.equal(ed.run('wfeData.wf.steps[0].expect'), 'changed');
  }
  ed.run('saveWorkflows()');
  assert.equal(ed.posts.length, 0);
  const xy = ed.run(`renderStep({type:'tap_xy', x:1, y:2, expect:'changed'}, '1', 'wf')`);
  assert.match(xy, /data-path="1\.expect" data-ftype="expect" value="changed"/);
});

test('settle fields: a read-only wait renders as JSON, round-trips, and bad JSON blocks Save', () => {
  const COND = {kind:'template_visible', template:'menu/close_menu_tpl', roi:[405,1471,658,1546], threshold:0.9};
  const settle = {dataset:{path:'0.settle', ftype:'cond'}, value:'', tagName:'INPUT'};
  const timeout = {dataset:{path:'0.settle_timeout_s', ftype:'num'}, value:'', tagName:'INPUT'};
  const body = {dataset:{wfkey:'wf'}, querySelectorAll(sel){
    return sel.startsWith('input[data-path]') ? [settle, timeout] : [];
  }};
  const ed = editor([body]);
  ed.run(`function _renderTplPicker(val, attrs){ return '<input ' + attrs + '>'; }`);   /* editor-tpl.js is not loaded */
  ed.run(`wfeData = {wf:{steps:[{type:'click_template', template:'menu/close_menu_tpl'}]}}`);
  const html = ed.run(`renderStep(wfeData.wf.steps[0], '0', 'wf')`);
  for(const k of ['settle', 'settle_timeout_s']) assert.match(html, new RegExp(`data-path="0\\.${k}"`));
  assert.match(html, /data-path="0\.settle" data-ftype="cond"/);
  assert.match(html, /Settle \(wait for, read only\)/);
  assert.match(html, /polls fresh frames until it holds/);
  settle.value = JSON.stringify(COND); timeout.value = '1.5';
  let step = JSON.parse(ed.run('JSON.stringify(collectWorkflows().wf.steps[0])'));
  assert.deepEqual(step.settle, COND);
  assert.equal(step.settle_timeout_s, 1.5);
  settle.value = ''; timeout.value = '';
  step = JSON.parse(ed.run('JSON.stringify(collectWorkflows().wf.steps[0])'));
  assert.equal('settle' in step, false);
  assert.equal('settle_timeout_s' in step, false);
  ed.run(`wfeData.wf.steps[0].settle = ${JSON.stringify(COND)}`);
  for(const bad of ['changed', '{"kind":', '[]', '{"template":"x"}']){
    settle.value = bad;
    ed.run('collectWorkflows()');
    assert.match(ed.run('wfeCondJsonError'), /wf 0\.settle: settle: a JSON condition object/);
    assert.deepEqual(JSON.parse(ed.run('JSON.stringify(wfeData.wf.steps[0].settle)')), COND);
  }
  ed.run('saveWorkflows()');
  assert.equal(ed.posts.length, 0);
  for(const kind of ['tap_roi', 'tap_xy', 'swipe', 'click_template'])
    assert.ok(ed.run(`STEP_FIELDS[${JSON.stringify(kind)}].some(f=>f.k==='settle')`), kind);
  assert.equal(ed.run(`Object.keys(STEP_FIELDS).filter(k=>STEP_FIELDS[k].some(f=>f.k==='settle')).length`), 4);
});

test('trigger editor renders watcher and timer rows and collects every trigger field', () => {
  const rows = [
    {kind:'timer', every_s:'60', variance_pct:''},
    {kind:'watcher', watcher:'exp_buff', priority:'urgent', expires_s:'60', cooldown_s:''},
    {kind:'watcher', watcher:'star_buff_end', priority:'', expires_s:'', cooldown_s:'30.0'},
  ].map(fields=>({querySelector(sel){
    const m = sel.match(/data-wf-trigger="([^"]+)"/);
    return m && (m[1] in fields) ? {value: fields[m[1]]} : null;
  }}));
  const host = {querySelectorAll(sel){ return sel === '.wfe-trigger' ? rows : []; }};
  const body = {dataset:{wfkey:'wf'},
    querySelector(sel){ return sel === '.wfe-triggers' ? host : null; },
    querySelectorAll(){ return []; }};
  const ed = editor([body]);
  ed.run('wfeWatchers=["exp_buff","star_buff_end","star_buff_start"]');
  ed.run(`wfeData={wf:{steps:[],triggers:[{every_s:60},
    {watcher:'exp_buff',priority:'urgent',expires_s:60},
    {watcher:'star_buff_end',cooldown_s:30}]}}`);
  const html = ed.run("renderTriggers(wfeData.wf.triggers,'wf')");
  assert.match(html, /data-wf-trigger="kind"/);
  assert.match(html, /data-wf-trigger="every_s"/);
  assert.match(html, /data-wf-trigger="watcher"/);
  assert.match(html, /<option value="exp_buff" selected>exp_buff<\/option>/);
  assert.match(html, /disabled title="One timer per workflow"[^>]*>(?:<[^>]*>)*Timer trigger/);
  const collected = JSON.parse(ed.run('JSON.stringify(collectWorkflows().wf.triggers)'));
  assert.deepEqual(collected, [
    {every_s: 60},
    {watcher: 'exp_buff', priority: 'urgent', expires_s: 60},
    {watcher: 'star_buff_end', cooldown_s: 30},
  ]);
});

test('a rejected second timer keeps the watcher edits and restores its selector', () => {
  const ed = editor([], true);
  ed.run(`wfeData={wf:{steps:[],triggers:[
    {every_s:60},
    {watcher:'exp_buff',priority:'urgent',expires_s:60,cooldown_s:30}]}}`);
  const sel = {value:'timer'};
  ed.context.sel = sel;
  let collected = 0;
  const original = ed.context.collectWorkflows;
  ed.context.collectWorkflows = function(){ collected++; return original.apply(this, arguments); };
  ed.run('onTriggerKindChange("wf", 1, "timer", sel)');
  assert.equal(collected, 0);
  assert.equal(sel.value, 'watcher');
  assert.match(ed.toasts[0][0], /Only one timer/);
  assert.deepEqual(JSON.parse(ed.run('JSON.stringify(wfeData.wf.triggers)')), [
    {every_s: 60},
    {watcher: 'exp_buff', priority: 'urgent', expires_s: 60, cooldown_s: 30},
  ]);
});

test('an empty every_s still identifies a timer row', () => {
  const ed = editor([], true);
  ed.run('wfeWatchers=["exp_buff"]');
  ed.run('wfeData={wf:{steps:[],triggers:[{every_s:null}]}}');
  const html = ed.run("renderTriggers(wfeData.wf.triggers,'wf')");
  assert.match(html, /<option value="timer" selected>Timer<\/option>/);
  assert.match(html, /data-wf-trigger="every_s"/);
  assert.match(html, /data-wf-trigger="variance_pct"/);
  assert.match(html, /disabled title="One timer per workflow"[^>]*>(?:<[^>]*>)*Timer trigger/);
  ed.run("addTrigger('wf','timer')");
  assert.match(ed.toasts.at(-1)[0], /Only one timer/);
  assert.equal(ed.run('wfeData.wf.triggers.length'), 1);
  ed.run('wfeData={wf:{steps:[],triggers:[{every_s:null},{watcher:"exp_buff"}]}}');
  const sel = {value:'timer'};
  ed.context.sel = sel;
  let collected = 0;
  const original = ed.context.collectWorkflows;
  ed.context.collectWorkflows = function(){ collected++; return original.apply(this, arguments); };
  ed.run('onTriggerKindChange("wf", 1, "timer", sel)');
  assert.equal(collected, 0);
  assert.equal(sel.value, 'watcher');
  assert.deepEqual(JSON.parse(ed.run('JSON.stringify(wfeData.wf.triggers)')), [
    {every_s: null},
    {watcher: 'exp_buff'},
  ]);
  ed.run('wfeData={wf:{steps:[],triggers:[{every_s:null},{every_s:60}]}}');
  sel.value = 'watcher';
  ed.run('onTriggerKindChange("wf", 0, "timer", sel)');
  assert.equal(sel.value, 'timer');
});

test('a removed condition kind of a saved workflow is shown, not offered and not changed', () => {
  const ed = editor([]);
  const html = ed.run(`renderConditionEditor({kind:'floor_free'}, 'x')`);
  assert.match(html, /<option value="floor_free" selected>\(removed, never true\) floor_free<\/option>/);
  const fresh = ed.run(`renderConditionEditor({kind:'last_step_ok'}, 'x')`);
  assert.doesNotMatch(fresh, /floor_free|removed, never true/);
  for(const gone of ['delve_on', 'star_floor_active', 'contract_follow_on', 'upgrades_buy_on'])
    assert.equal(ed.run(`wfeKnownConditionKind('${gone}')`), false, gone);
  for(const gone of ['rainbow_check', 'item_cooldown', 'click_rotating', 'hold_and_wiggle', 'read_number'])
    assert.equal(ed.run(`STEP_TYPES.some(t=>t.value === '${gone}') || '${gone}' in STEP_FIELDS`), false, gone);
});
