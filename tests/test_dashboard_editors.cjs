// Run with: node --test tests/test_dashboard_editors.cjs
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

test('Lootbug and Founders settings render and save', () => {
  const container = {innerHTML:''};
  const inputs = [
    ['lootbug','LOOTBUG_BUY_MAX_ATTEMPTS','4'],
    ['lootbug','LOOTBUG_CLOSE_POPUP','true'],
    ['founders','FOUNDERS_MAX_CLAIMS_PER_CYCLE','2'],
  ].map(([section,key,value])=>({dataset:{section,key},value}));
  let saved;
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,
    document:{getElementById(){return container;},querySelectorAll(){return inputs;}},
    fetch(url,options){saved=JSON.parse(options.body);return Promise.resolve({json:()=>({ok:true})});},
    showToast(){},
  });
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/, ''),context);
  vm.runInContext(`settingsData={lootbug:{LOOTBUG_BUY_MAX_ATTEMPTS:5,LOOTBUG_CLOSE_POPUP:false},
    founders:{FOUNDERS_MAX_CLAIMS_PER_CYCLE:3}};renderSettings(settingsData);saveSettings();`,context);
  for (const field of inputs) {
    assert.ok(container.innerHTML.includes(`cfg-${field.dataset.section}-${field.dataset.key}`));
  }
  assert.deepEqual(saved,{lootbug:{LOOTBUG_BUY_MAX_ATTEMPTS:4,LOOTBUG_CLOSE_POPUP:true},
    founders:{FOUNDERS_MAX_CLAIMS_PER_CYCLE:2}});
});

test('Freebies settings render and save numbers', () => {
  const container = {innerHTML:''};
  const inputs = [
    ['FREEBIES_GAUGE_TRIGGER','0.8'], ['FREEBIES_DIAMONDS_PER_CLAIM','12'],
  ].map(([key,value])=>({dataset:{section:'freebies',key},value}));
  let saved;
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,
    document:{getElementById(){return container;},querySelectorAll(){return inputs;}},
    fetch(url,options){saved=JSON.parse(options.body);return Promise.resolve({json:()=>({ok:true})});},
    showToast(){},
  });
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/, ''),context);
  vm.runInContext(`settingsData={freebies:{FREEBIES_GAUGE_TRIGGER:0.75,
    FREEBIES_DIAMONDS_PER_CLAIM:10}};renderSettings(settingsData);saveSettings();`,context);
  assert.match(container.innerHTML,/cfg-freebies-FREEBIES_GAUGE_TRIGGER/);
  assert.match(container.innerHTML,/cfg-freebies-FREEBIES_DIAMONDS_PER_CLAIM/);
  assert.deepEqual(saved.freebies,{FREEBIES_GAUGE_TRIGGER:0.8,FREEBIES_DIAMONDS_PER_CLAIM:12});
});

test('Notices settings render and save as numbers', () => {
  const container = {innerHTML:''};
  const inputs = [
    ['MAX_PER_CYCLE','7'], ['POST_CLICK_DELAY_S','0.5'],
  ].map(([key,value])=>({dataset:{section:'notices',key:'NOTICES_'+key},value}));
  let saved;
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,
    document:{getElementById(){return container;},querySelectorAll(){return inputs;}},
    fetch(url,options){saved=JSON.parse(options.body);return Promise.resolve({json:()=>({ok:true})});},
    showToast(){},
  });
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/, ''),context);
  vm.runInContext(`settingsData={notices:{NOTICES_MAX_PER_CYCLE:10,
    NOTICES_POST_CLICK_DELAY_S:0.35}};renderSettings(settingsData);saveSettings();`,context);
  assert.match(container.innerHTML,/cfg-notices-NOTICES_MAX_PER_CYCLE/);
  assert.match(container.innerHTML,/cfg-notices-NOTICES_POST_CLICK_DELAY_S/);
  assert.deepEqual(saved.notices,{NOTICES_MAX_PER_CYCLE:7,NOTICES_POST_CLICK_DELAY_S:0.5});
});

test('humanized tap controls render and save typed settings', () => {
  const container = {innerHTML:''};
  const inputs = [
    ['TAP_HUMANIZE_ENABLED','false'], ['TAP_HOLD_MS','120'],
    ['TAP_HOLD_VARIANCE_PCT','25,5'], ['TAP_JITTER_PX','6'],
  ].map(([key,value])=>({dataset:{section:'tapping',key},value}));
  let saved;
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,
    document:{getElementById(){return container;},querySelectorAll(){return inputs;}},
    fetch(url,options){saved=JSON.parse(options.body);return Promise.resolve({json:()=>({ok:true})});},
    showToast(){},
  });
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/, ''),context);
  vm.runInContext(`settingsData={tapping:{TAP_HUMANIZE_ENABLED:true,TAP_HOLD_MS:100,
    TAP_HOLD_VARIANCE_PCT:30,TAP_JITTER_PX:4}};renderSettings(settingsData);saveSettings();`,context);
  assert.match(container.innerHTML,/cfg-tapping-TAP_HUMANIZE_ENABLED/);
  assert.match(container.innerHTML,/cfg-tapping-TAP_HOLD_VARIANCE_PCT/);
  assert.deepEqual(saved.tapping,{TAP_HUMANIZE_ENABLED:false,TAP_HOLD_MS:120,
    TAP_HOLD_VARIANCE_PCT:25.5,TAP_JITTER_PX:6});
});

test('settings preserve strings and arrays, accept decimal commas and do not truncate invalid numbers', () => {
  const inputs = [
    ['adb', 'DEVICE', '12345'],
    ['adb', 'ADB_CONNECT_TIMEOUT', '1,25'],
    ['adb', 'ADB_AUTO_CONNECT', 'false'],
    ['adb', 'ADB_SCAN_PORTS', '21503, 7555', 'array'],
    ['screenshot_viewer', 'SCREENSHOT_VIEWER_FILES', '123.png, game_scr.png', 'array'],
    ['freebies', 'FREEBIES_SCROLL_ATTEMPTS', '3oops'],
  ].map(([section, key, value, ftype]) => ({dataset:{section,key,ftype},value}));
  let saved;
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,
    document:{querySelectorAll(){return inputs;}},
    fetch(url, options){saved=JSON.parse(options.body);return Promise.resolve({json:()=>({ok:true})});},
    showToast(){},
  });
  const source=readFileSync(join(__dirname, '../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/, ''), context);
  vm.runInContext(`settingsData={
    adb:{DEVICE:'old',ADB_CONNECT_TIMEOUT:1,ADB_AUTO_CONNECT:true,ADB_SCAN_PORTS:[1]},
    screenshot_viewer:{SCREENSHOT_VIEWER_FILES:['game_scr.png']},
    freebies:{FREEBIES_SCROLL_ATTEMPTS:4}
  }; saveSettings();`, context);
  assert.equal(saved.adb.DEVICE, '12345');
  assert.equal(saved.adb.ADB_CONNECT_TIMEOUT, 1.25);
  assert.equal(saved.adb.ADB_AUTO_CONNECT, false);
  assert.deepEqual(saved.adb.ADB_SCAN_PORTS, [21503,7555]);
  assert.deepEqual(saved.screenshot_viewer.SCREENSHOT_VIEWER_FILES, ['123.png','game_scr.png']);
  assert.equal(saved.freebies.FREEBIES_SCROLL_ATTEMPTS, null); // server rejects, never silently becomes 3
});

test('workflow editor saves blank areas as empty arrays and preserves valid coordinates', () => {
  const area = {dataset:{path:'0.area',ftype:'roi'},value:'',tagName:'INPUT'};
  const body = {dataset:{wfkey:'wf'},querySelectorAll(selector){
    return selector.startsWith('input[data-path]') ? [area] : [];
  }};
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,
    localStorage:{getItem(){return null;}},
    document:{querySelectorAll(){return [body];}},
  });
  const source=readFileSync(join(__dirname, '../web/static/js/dashboard-workflow-editor-core.js'),'utf8');
  vm.runInContext(source,context);
  vm.runInContext("wfeData={wf:{steps:[{type:'swipe',area:null}]}}",context);
  const collect=()=>JSON.parse(vm.runInContext('JSON.stringify(collectWorkflows())',context));
  assert.deepEqual(collect().wf.steps[0].area, []);
  area.value='0, 102, 900, 1457';
  assert.deepEqual(collect().wf.steps[0].area, [0,102,900,1457]);
  area.value='0, invalid, 900, 1457';
  assert.deepEqual(collect().wf.steps[0].area, [0,null,900,1457]);
});

test('settings form posts only changed fields to the patch route and reports live and restart keys', async () => {
  const container = {innerHTML:''};
  const inputs = [
    ['floors','PRESTIGE_TARGET_LEVEL','165'], ['floors','FLOOR_PRIORITY','stars'],
    ['floors','CRAFT_BUY_UPGRADES','true'], ['notices','NOTICES_SCREEN_REUSE_AGE_S','12'],
    ['adb','ADB_SCAN_PORTS','5555, 5557','array'], ['adb','DEVICE','emulator-5554'],
  ].map(([section,key,value,ftype])=>({dataset:{section,key,ftype},value}));
  const posts=[], toasts=[];
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,
    document:{getElementById(){return container;},querySelectorAll(){return inputs;}},
    fetch(url,options){
      if(options&&options.method==='POST'){posts.push({url,body:JSON.parse(options.body)});
        return Promise.resolve({json:()=>({ok:true,apply:'mixed',live:[{key:'PRESTIGE_TARGET_LEVEL',old:162,new:165}],restart:['NOTICES_SCREEN_REUSE_AGE_S']})});}
      return Promise.resolve({json:()=>({restart:[]})});
    },
    showToast(msg,isErr){toasts.push([msg,!!isErr]);},
  });
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/, ''),context);
  vm.runInContext(`settingsData={floors:{PRESTIGE_TARGET_LEVEL:162,FLOOR_PRIORITY:'stars',CRAFT_BUY_UPGRADES:true},
    notices:{NOTICES_SCREEN_REUSE_AGE_S:5},adb:{ADB_SCAN_PORTS:[5555,5557],DEVICE:'emulator-5554'}};saveSettings();`,context);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(posts.length,1);
  assert.equal(posts[0].url,'/api/config/settings/patch');
  assert.deepEqual(posts[0].body,{floors:{PRESTIGE_TARGET_LEVEL:165},notices:{NOTICES_SCREEN_REUSE_AGE_S:12}});
  assert.match(toasts[0][0],/Applied now: PRESTIGE_TARGET_LEVEL/);
  assert.match(toasts[0][0],/restart to apply: NOTICES_SCREEN_REUSE_AGE_S/);
  // The saved values are the new baseline: saving again posts nothing.
  vm.runInContext('saveSettings()',context);
  assert.equal(posts.length,1);
  assert.match(toasts[1][0],/No changes/);
  // A value applied elsewhere (Home > Run settings) updates the baseline too.
  vm.runInContext("settingsApplied({floors:{FLOOR_PRIORITY:'contracts'}})",context);
  assert.equal(vm.runInContext('settingsData.floors.FLOOR_PRIORITY',context),'contracts');
});

test('only what needs a restart is marked, once per section when nothing in it is live; sections with live fields come first in registry order', () => {
  const container = {innerHTML:''};
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,document:{getElementById(){return container;},querySelectorAll(){return [];}},showToast(){}});
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/, ''),context);
  context.schema={floors:{label:'Floor priority',note:'',fields:[
    {key:'FLOOR_PRIORITY',kind:'choice',choices:['stars','contracts'],hint:'who decides',restart_required:false},
    {key:'BUY_ALL_PASSES',kind:'int',min:0,max:1000,hint:'passes',restart_required:true}]},
    star_catcher:{label:'Stars',note:'',fields:[{key:'STAR_CATCHER_ENABLED',kind:'bool',hint:'startup',restart_required:true}]}};
  vm.runInContext(`settingsSchema=schema;renderSettings({adb:{DEVICE:'x'},star_catcher:{STAR_CATCHER_ENABLED:true},
    floors:{BUY_ALL_PASSES:2,FLOOR_PRIORITY:'stars'}})`,context);
  const html=container.innerHTML;
  assert.ok(html.indexOf('Floor priority')<html.indexOf('<span>adb'));
  assert.ok(html.indexOf('cfg-floors-FLOOR_PRIORITY')<html.indexOf('cfg-floors-BUY_ALL_PASSES'));
  const badge='<span class="cfg-badge">needs a restart</span>';
  assert.ok(html.includes(`<span class="cfg-key">BUY_ALL_PASSES ${badge}</span>`));      // the one of its section
  assert.ok(html.includes('<span class="cfg-key">FLOOR_PRIORITY</span>'));              // live: not marked
  assert.ok(html.includes(`<span>Stars ${badge}</span>`));                              // all of it: said in the title only
  assert.ok(html.includes('<span class="cfg-key">STAR_CATCHER_ENABLED</span>'));
  assert.ok(html.includes(`<span>adb ${badge}</span>`));
  assert.match(html,/id="cfg-floors-BUY_ALL_PASSES"/);
});

test('the strategy store (nested objects) is not drawn as settings fields', () => {
  const container={innerHTML:''};
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,document:{getElementById:id=>id==='cfg-container'?container:null}});
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/, ''),context);
  vm.runInContext(`renderSettings({adb:{DEVICE:'x'},strategy:{active:'deep',version:4,
    rows:{deep:{star:{auto:'plenty'}}},overrides:{deep:{floor_mode:'stars'}},
    saved_combos:[{name:'chain',value:{}}]}})`,context);
  assert.match(container.innerHTML,/cfg-adb-DEVICE/);
  assert.doesNotMatch(container.innerHTML,/\[object Object\]|cfg-strategy-/);
});

const SETTINGS_JS=join(__dirname,'../web/static/js/dashboard-settings.js');
function settingsContext(container){
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,document:{getElementById(){return container;},querySelectorAll(){return [];}},showToast(){}});
  vm.runInContext(readFileSync(SETTINGS_JS,'utf8').replace(/\nloadSettings\(\);\s*$/, ''),context);
  context.schema={
    account:{label:'Account',tier:'Account',note:'',fields:[{key:'veins_unlocked_to',kind:'int',hint:'',restart_required:false}]},
    stars:{label:'Star chasing',tier:'Strategy',note:'',fields:[{key:'STAR_MAX',kind:'int',hint:'',restart_required:false}]},
    stocks:{label:'Stock levels',tier:'Tuning',note:'',fields:[
      {key:'stocks.excess',kind:'int',hint:'count',restart_required:false},
      {key:'stocks.band',kind:'int',hint:'',restart_required:false}]},
    operation:{label:'Operation',tier:'System',note:'',fields:[{key:'FLOOR_PANEL_READ',kind:'bool',hint:'',restart_required:false}]}};
  context.values={adb:{DEVICE:'x'},tapping:{TAP_HOLD_MS:40,TAP_JITTER_PX:4},account:{veins_unlocked_to:60},
    stars:{STAR_MAX:60},stocks:{'stocks.excess':1050,'stocks.band':100},operation:{FLOOR_PANEL_READ:true},
    strategy:{active:'deep'}};
  return context;
}
const controls=html=>[...html.matchAll(/ id="(cfg-[^"]+)"/g)].map(m=>m[1]);

test('settings default view is Account, Strategy and the Tuning list; the rest is under a closed Advanced fold', () => {
  const container = {innerHTML:''};
  const context = settingsContext(container);
  vm.runInContext(`settingsSchema=schema;
    settingsLayout={default_tiers:['Account','Strategy'],tuning:[
      {section:'stocks',key:'stocks.excess'},{section:'tapping',key:'TAP_HOLD_MS'},{section:'gone',key:'NOT_THERE'}],
      names:{'stocks.excess':'Bomb excess count',TAP_HOLD_MS:'Tap press time',NOT_THERE:'A key this build does not have'},
      sections:{adb:{label:'Device connection',note:'How the bot reaches the game.'}}};
    renderSettings(values)`,context);
  const html=container.innerHTML;
  const fold=html.indexOf('<div class="cfg-advanced">');
  assert.ok(fold>0);
  const visible=html.slice(0,fold), advanced=html.slice(fold);
  assert.match(visible,/<div class="cfg-tier"><h2 class="cfg-tier-title">Strategy<\/h2>/);
  assert.match(visible,/<div class="cfg-tier"><h2 class="cfg-tier-title">Tuning<\/h2><div class="cfg-section cfg-short">/);
  assert.ok(visible.indexOf('>Account<')<visible.indexOf('cfg-tier-title">Strategy'));
  assert.ok(visible.indexOf('cfg-tier-title">Strategy')<visible.indexOf('cfg-tier-title">Tuning'));
  // The one Account section is open; a Strategy section opens on a tap.
  assert.match(visible,/cfg-section-title open" aria-expanded="true" onclick="toggleCfgSection\(this\)"><span>Account/);
  assert.match(visible,/cfg-section-title" aria-expanded="false" onclick="toggleCfgSection\(this\)"><span>Star chasing/);
  // A row shows the name; the hint and the key are in its detail, where the search finds them too.
  assert.match(visible,/<span class="cfg-key">Bomb excess count<\/span><span class="cfg-hint">Count<\/span><code class="cfg-id">stocks\.excess<\/code>/);
  assert.match(visible,/<span class="cfg-key">Tap press time <span class="cfg-badge">needs a restart<\/span><\/span>.*?<code class="cfg-id">TAP_HOLD_MS<\/code>/);
  assert.doesNotMatch(html,/NOT_THERE|A key this build does not have/);
  assert.deepEqual(controls(visible),['cfg-account-veins_unlocked_to','cfg-stars-STAR_MAX','cfg-stocks-stocks.excess','cfg-tapping-TAP_HOLD_MS']);
  // The fold is closed, counts its settings and holds the Tuning and System tiers
  // (a hand-written section has no schema tier and reads as System).
  assert.match(advanced,/<button type="button" class="cfg-advanced-title" aria-expanded="false" onclick="toggleAdvanced\(\)">Advanced<span class="cfg-count">4 settings<\/span><\/button><div class="cfg-advanced-body" hidden>/);
  assert.ok(advanced.indexOf('cfg-tier-title">Tuning')<advanced.indexOf('cfg-tier-title">System'));
  assert.ok(advanced.indexOf('<span>Device connection ')>advanced.indexOf('cfg-tier-title">System'));
  assert.deepEqual(controls(advanced).sort(),['cfg-adb-DEVICE','cfg-operation-FLOOR_PANEL_READ','cfg-stocks-stocks.band','cfg-tapping-TAP_JITTER_PX']);
});

test('settings fold: every setting keeps exactly one control, with or without a layout', () => {
  const expected=['cfg-account-veins_unlocked_to','cfg-adb-DEVICE','cfg-operation-FLOOR_PANEL_READ','cfg-stars-STAR_MAX',
    'cfg-stocks-stocks.band','cfg-stocks-stocks.excess','cfg-tapping-TAP_HOLD_MS','cfg-tapping-TAP_JITTER_PX'];
  for (const layout of [
    "{default_tiers:['Account','Strategy'],tuning:[{section:'stocks',key:'stocks.excess'},{section:'stocks',key:'stocks.band'}],names:{},sections:{}}",
    "{default_tiers:['Account','Strategy'],tuning:[],names:{},sections:{}}",
    "{default_tiers:[],tuning:[{section:'tapping',key:'TAP_HOLD_MS'}],names:{},sections:{}}",
  ]) {
    const container = {innerHTML:''};
    const context = settingsContext(container);
    vm.runInContext(`settingsSchema=schema;settingsLayout=${layout};renderSettings(values)`,context);
    assert.deepEqual(controls(container.innerHTML).sort(),expected,layout);
    assert.doesNotMatch(container.innerHTML,/cfg-strategy-/);
  }
  // A section whose keys are all on the Tuning list is not drawn empty in the fold.
  const container = {innerHTML:''};
  const context = settingsContext(container);
  vm.runInContext(`settingsSchema=schema;settingsLayout={default_tiers:['Account','Strategy'],tuning:[
    {section:'stocks',key:'stocks.excess'},{section:'stocks',key:'stocks.band'}],names:{},sections:{}};renderSettings(values)`,context);
  assert.doesNotMatch(container.innerHTML,/Stock levels/);
  assert.match(container.innerHTML,/<span class="cfg-count">4 settings<\/span>/);
});

test('settings fold stays open across a re-render once the owner opened it', () => {
  const container = {innerHTML:''};
  const context = settingsContext(container);
  vm.runInContext('settingsSchema=schema;advancedOpen=true;renderSettings(values)',context);
  assert.match(container.innerHTML,/<div class="cfg-advanced open"><button type="button" class="cfg-advanced-title" aria-expanded="true"/);
  assert.match(container.innerHTML,/<div class="cfg-advanced-body"><div class="cfg-note">/);
});

test('workflow editor offers the build targets step and no longer the old target steps', () => {
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc, localStorage:{getItem(){return null;}},
    document:{getElementById(){return {innerHTML:''};},querySelectorAll(){return [];}}});
  vm.runInContext(readFileSync(join(__dirname, '../web/static/js/dashboard-workflow-editor-core.js'), 'utf8'), context);
  assert.ok(vm.runInContext("STEP_FIELDS.build_targets", context));
  assert.equal(vm.runInContext("STEP_FIELDS.target_upgrade", context), undefined);
});

test('yield_urgent hint says queued feature and manual runs restart from step 1', () => {
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc, localStorage:{getItem(){return null;}},
    document:{getElementById(){return {innerHTML:''};},querySelectorAll(){return [];}}});
  const source = readFileSync(join(__dirname, '../web/static/js/dashboard-workflow-editor-core.js'), 'utf8');
  vm.runInContext(source, context);
  const field = vm.runInContext("WF_META_FIELDS.find(f => f.k === 'yield_urgent')", context);
  assert.match(field.hint, /queued feature or manual run starts again from step 1/);
  assert.match(field.hint, /must not be repeated/);
});

test('a bool field shows its declared default when the key is absent (arch_read cards)', () => {
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc, localStorage:{getItem(){return null;}},
    document:{getElementById(){return {innerHTML:''};},querySelectorAll(){return [];}}});
  for (const file of ['dashboard-workflow-editor-core.js', 'dashboard-workflow-editor-render.js']) {
    vm.runInContext(readFileSync(join(__dirname, '../web/static/js', file), 'utf8'), context);
  }
  const cards = vm.runInContext("STEP_FIELDS.arch_read.find(f => f.k === 'cards')", context);
  const optional = vm.runInContext("STEP_FIELDS.arch_read.find(f => f.k === 'optional')", context);
  context.cards = cards; context.optional = optional;
  const yes = /<option value="true" selected>Yes<\/option>/;
  assert.match(vm.runInContext("renderField(cards, undefined, 'arch_read', 'steps.1.cards', false, false)", context), yes);
  assert.doesNotMatch(vm.runInContext("renderField(cards, false, 'arch_read', 'steps.1.cards', false, false)", context), yes);
  assert.doesNotMatch(vm.runInContext("renderField(optional, undefined, 'arch_read', 'steps.1.optional', false, false)", context), yes);
});

const {spawnSync} = require('node:child_process');

function pythonRunner(){
  const root = join(__dirname, '..');
  const candidates = process.env.PYTHON ? [[process.env.PYTHON]]
    : (process.platform === 'win32'
      ? [[join(root, '.venv', 'Scripts', 'python.exe')], ['python'], ['py', '-3']]
      : [[join(root, '.venv', 'bin', 'python')], ['python3'], ['python']]);
  const env = {...process.env, OBELISK_NO_DEVICE: '1'};
  let last = '';
  for (const cmd of candidates) {
    const r = spawnSync(cmd[0], [...cmd.slice(1), '-c',
      'import config.config_workflows as c; print(len(c._DEFAULT_WORKFLOWS))'],
      {cwd: root, encoding: 'utf8', env});
    if (r.status === 0) return {cmd, env};
    last = `${cmd.join(' ')}: ${r.error ? r.error.message : r.stderr}`;
  }
  throw new Error('No Python with the project dependencies for the editor test:\n' + last);
}

function runPython(py, source, input){
  const r = spawnSync(py.cmd[0], [...py.cmd.slice(1), '-c', source],
    {cwd: join(__dirname, '..'), input, encoding: 'utf8', env: py.env, maxBuffer: 32 * 1024 * 1024});
  assert.equal(r.status, 0, r.stderr || r.error);
  return r.stdout;
}

/* Minimal HTML tree for the editor's generated markup: enough for the selectors
   collectWorkflows() uses (attributes, select/option values, textareas). */
function parseMarkup(html, root){
  const unescape = s => String(s).replace(/&(#x[0-9a-f]+|#\d+|amp|lt|gt|quot|#39);/gi, (m, e) => {
    const k = e.toLowerCase();
    if (k === 'amp') return '&';
    if (k === 'lt') return '<';
    if (k === 'gt') return '>';
    if (k === 'quot') return '"';
    if (k === '#39') return "'";
    if (k.startsWith('#x')) return String.fromCodePoint(parseInt(k.slice(2), 16));
    return String.fromCodePoint(parseInt(k.slice(1), 10));
  });
  const voidTags = new Set(['input','img','br','hr','meta','link']);
  const make = (tag, attrs, parent) => {
    const el = {
      tagName: tag.toUpperCase(), attrs, parent, children: [], _text: '',
      get id(){ return attrs.id || ''; },
      get value(){
        if (this.tagName === 'SELECT') {
          const options = descendants(this).filter(n => n.tagName === 'OPTION');
          const chosen = options.find(o => 'selected' in o.attrs) || options[0];
          return chosen ? (chosen.attrs.value != null ? chosen.attrs.value : chosen._text) : '';
        }
        if (this.tagName === 'TEXTAREA') return this._text;
        return attrs.value != null ? attrs.value : '';
      },
      querySelectorAll(sel){ return queryAll(this, sel); },
      querySelector(sel){ return queryAll(this, sel)[0] || null; },
      get innerHTML(){ return ''; },
      set innerHTML(v){
        for (const child of this.children) child.parent = null;
        this.children = [];
        parseMarkup(String(v), this);
      },
    };
    el.dataset = {};
    for (const [name, value] of Object.entries(attrs)) {
      if (name.startsWith('data-')) {
        const key = name.slice(5).replace(/-([a-z])/g, (m, c) => c.toUpperCase());
        el.dataset[key] = value;
      }
    }
    return el;
  };
  const stack = [root];
  const tagRe = /<(\/?)([a-zA-Z][a-zA-Z0-9-]*)((?:[^>"']|"[^"]*"|'[^']*')*)>/g;
  let last = 0, match;
  while ((match = tagRe.exec(html))) {
    const text = html.slice(last, match.index);
    const top = stack[stack.length - 1];
    if (top && top.tagName === 'TEXTAREA') top._text += unescape(text);
    last = tagRe.lastIndex;
    if (match[1]) {
      if (stack.length > 1) stack.pop();
      continue;
    }
    const tag = match[2].toLowerCase();
    const attrs = {};
    const attrText = match[3];
    const attrRe = /([^\s=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?/g;
    let am;
    while ((am = attrRe.exec(attrText))) {
      const name = am[1].toLowerCase();
      attrs[name] = unescape(am[2] != null ? am[2] : (am[3] != null ? am[3] : (am[4] != null ? am[4] : '')));
    }
    const parent = stack[stack.length - 1];
    const el = make(tag, attrs, parent);
    parent.children.push(el);
    if (!voidTags.has(tag) && !/\/\s*$/.test(attrText)) stack.push(el);
  }
}
function descendants(node){
  const out = [];
  for (const child of node.children || []) { out.push(child); out.push(...descendants(child)); }
  return out;
}
function matchesSimple(el, sel){
  let rest = sel.trim();
  const tag = rest.match(/^[a-zA-Z][a-zA-Z0-9-]*/);
  if (tag) {
    if (el.tagName !== tag[0].toUpperCase()) return false;
    rest = rest.slice(tag[0].length);
  }
  const classRe = /\.([a-zA-Z0-9_-]+)/g;
  let cm;
  while ((cm = classRe.exec(rest))) {
    const classes = (el.attrs.class || '').split(/\s+/);
    if (!classes.includes(cm[1])) return false;
  }
  const attrRe = /\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]/g;
  let am;
  while ((am = attrRe.exec(rest))) {
    if (!(am[1] in el.attrs)) return false;
    if (am[2] !== undefined && el.attrs[am[1]] !== am[2]) return false;
  }
  return true;
}
function queryAll(root, selector){
  const out = [];
  for (let part of selector.split(',')) {
    part = part.trim();
    let direct = false;
    if (part.startsWith(':scope >')) { direct = true; part = part.slice(':scope >'.length).trim(); }
    const tokens = part.split(/\s+/).filter(Boolean);
    if (!tokens.length) continue;
    let nodes = direct
      ? root.children.filter(n => matchesSimple(n, tokens[0]))
      : descendants(root).filter(n => matchesSimple(n, tokens[0]));
    for (const token of tokens.slice(1)) {
      nodes = nodes.flatMap(n => descendants(n)).filter(n => matchesSimple(n, token));
    }
    for (const n of nodes) if (!out.includes(n)) out.push(n);
  }
  return out;
}

test('all shipped workflows render in the editor and save back unchanged, triggers included, and validate', () => {
  const py = pythonRunner();
  const defs = JSON.parse(runPython(py,
    'import json; from config.config_workflows import _DEFAULT_WORKFLOWS as W; print(json.dumps(W))'));
  assert.ok(Object.keys(defs).length >= 25);
  const root = {
    tagName: '#DOCUMENT', attrs: {}, parent: null, children: [],
    querySelectorAll(sel){ return queryAll(this, sel); },
    querySelector(sel){ return queryAll(this, sel)[0] || null; },
  };
  const container = {
    tagName: 'DIV', attrs: {id: 'wfe-container'}, parent: root, children: [], _text: '',
    querySelectorAll(sel){ return queryAll(this, sel); },
    querySelector(sel){ return queryAll(this, sel)[0] || null; },
    get innerHTML(){ return ''; },
    set innerHTML(v){
      for (const child of this.children) child.parent = null;
      this.children = [];
      parseMarkup(String(v), this);
    },
  };
  root.children.push(container);
  const document = {
    head: {appendChild(){}},
    body: root,
    getElementById(id){
      return descendants(root).find(n => n.attrs.id === id) || null;
    },
    querySelectorAll(sel){ return queryAll(root, sel); },
    querySelector(sel){ return queryAll(root, sel)[0] || null; },
    createElement(){ return {id: '', textContent: '', appendChild(){}}; },
  };
  const store = {};
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc, jsArg:v=>JSON.stringify(v), document,
    localStorage:{getItem:k=>store[k]??null, setItem(k,v){store[k]=String(v);}},
    showToast(){}, fetch(){ throw new Error('unexpected fetch'); },
    setTimeout(){ return 1; }, clearTimeout(){},
  });
  for (const file of ['dashboard-workflow-editor-core.js','dashboard-workflow-editor-render.js',
                      'dashboard-workflow-editor-if.js','dashboard-workflow-editor-tpl.js']) {
    vm.runInContext(readFileSync(join(__dirname, '../web/static/js', file), 'utf8'), context);
  }
  const saved = JSON.parse(vm.runInContext(
    `wfeData = ${JSON.stringify(defs)}; wfeTpls = []; wfeWatchers = []; renderWorkflowEditor();
     JSON.stringify(collectWorkflows())`, context));
  assert.deepEqual(saved, defs);
  for (const [slug, wf] of Object.entries(defs)) assert.deepEqual(saved[slug].triggers, wf.triggers, slug);
  runPython(py, 'import json, sys; from config.validation import validate_workflows; validate_workflows(json.load(sys.stdin))',
    JSON.stringify(saved));
});

test('editor bool and select defaults match the workflow engine defaults', () => {
  const py = pythonRunner();
  const defaults = JSON.parse(runPython(py, `
import ast, json
tree = ast.parse(open('features/workflows.py').read())
funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
executors = {}
for node in tree.body:
    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == '_STEP_EXECUTORS' for t in node.targets):
        for key, value in zip(node.value.keys, node.value.values):
            if isinstance(key, ast.Constant) and isinstance(value, ast.Name):
                executors[key.value] = value.id
def literal(node):
    try:
        return ast.literal_eval(node)
    except Exception:
        return None
out = {}
for step_type, fn_name in executors.items():
    node = funcs.get(fn_name)
    if not node:
        continue
    found = {}
    for call in ast.walk(node):
        key = value = None
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == 'get' and len(call.args) >= 2:
            key, value = call.args[0], call.args[1]
        elif isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == '_opt' and len(call.args) >= 2:
            key, value = call.args[0], call.args[1]
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            v = literal(value)
            if isinstance(v, (str, bool, int, float)) or v is None:
                found.setdefault(key.value, set()).add(v)
    out[step_type] = {k: next(iter(v)) for k, v in found.items() if len(v) == 1}
print(json.dumps(out))`));
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,
    document:{addEventListener(){},querySelectorAll(){return [];}},
    localStorage:{getItem(){return null;}}});
  for (const file of ['dashboard-workflow-editor-core.js', 'dashboard-workflow-editor-render.js']) {
    vm.runInContext(readFileSync(join(__dirname, '../web/static/js', file), 'utf8'), context);
  }
  const fields = JSON.parse(vm.runInContext(`JSON.stringify(Object.fromEntries(
    Object.entries(STEP_FIELDS).map(([type, fs]) => [type, fs.filter(f => f.type === 'bool' || f.type === 'select')
      .map(f => ({k: f.k, type: f.type, default: f.default, options: f.options,
        html: renderField(f, undefined, 'wf', '0.' + f.k, false, false)}))])))`, context));
  const checked = [];
  const plain = s => String(s).replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'");
  for (const [type, list] of Object.entries(fields)) {
    const engine = defaults[type] || {};
    for (const f of list) {
      if (!(f.k in engine)) continue;
      checked.push(`${type}.${f.k}`);
      const expected = f.type === 'bool'
        ? (f.default === true ? 'true' : 'false')
        : String(f.default !== undefined ? f.default : ((f.options || [])[0] ?? ''));
      assert.equal(String(engine[f.k]), expected, `${type}.${f.k} declared default`);
      const m = f.html.match(/<option value="([^"]*)" selected>/);
      assert.ok(m, `${type}.${f.k} renders a selected option`);
      assert.equal(plain(m[1]), String(engine[f.k]), `${type}.${f.k} rendered default`);
    }
  }
  for (const key of ['swipe.speed', 'event_collect.mode', 'event_collect.snowflakes']) {
    assert.ok(checked.includes(key), `engine default was checked for ${key}`);
  }
});

function workflowEditorHarness(){
  const elements = new Map(), listeners = new Map();
  let bodies = [];
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc, jsArg: v=>JSON.stringify(v),
    localStorage:{getItem(){return null;}, setItem(){}},
    document:{
      addEventListener(name, fn){ (listeners.get(name) || listeners.set(name, []).get(name)).push(fn); },
      head:{appendChild(){}},
      getElementById(id){ return elements.get(id) || null; },
      querySelectorAll(sel){ return sel === '.wfe-wf-body' ? bodies : []; },
      querySelector(){ return null; },
      createElement(){ return {style:{}, appendChild(){}, remove(){}, classList:{add(){}}}; },
    },
    showToast(){}, confirm(){ return true; },
    fetch(){ return Promise.resolve({json:()=>({})}); },
    setTimeout(){ return 1; }, clearTimeout(){},
  });
  for (const file of ['core', 'render', 'if', 'mutations']) {
    let source = readFileSync(join(__dirname, `../web/static/js/dashboard-workflow-editor-${file}.js`), 'utf8');
    if (file === 'mutations') source = source.replace(/loadWorkflows\(\);\s*$/, '');
    vm.runInContext(source, context);
  }
  elements.set('wfe-container', {innerHTML:''});
  vm.runInContext(`function _renderTplPicker(val, attrs){ return '<input ' + attrs + ' value="' + esc(val||'') + '">'; }`, context);
  return {context, elements,
    run: code => vm.runInContext(code, context),
    setBodies(list){ bodies = list; },
    fire(name, event){ for (const fn of listeners.get(name) || []) fn(event); }};
}

function fakeEditorField(tagName, dataset, value){
  return {tagName, dataset, value: value === undefined ? '' : value};
}

test('workflow editor omits loaded-absent defaults until touched and writes loaded or forced values', () => {
  const h = workflowEditorHarness();
  h.run(`wfeData = {wf: {steps: [
    {type: 'click_template', template: 'a'},
    {type: 'if', branches: [{condition: {kind: 'last_step_ok'}, steps: []}]},
  ]}}`);
  h.run('wfeLoadedData = JSON.parse(JSON.stringify(wfeData))');
  const optional = fakeEditorField('SELECT', {path:'0.optional', wfeDefault:'false'}, 'false');
  const touched = fakeEditorField('SELECT', {path:'0.use_prev_screenshot', wfeDefault:'false'}, 'false');
  h.fire('input', {target: touched});                              // capture listener marks user edits
  assert.equal(touched.dataset.wfeTouched, '1');
  const template = fakeEditorField('INPUT', {path:'0.template'}, 'b');
  const threshold = fakeEditorField('INPUT', {path:'0.threshold', ftype:'num'}, '');
  const condKind = fakeEditorField('SELECT', {condField:'kind'}, 'last_step_ok');
  const condPrev = fakeEditorField('SELECT', {condField:'use_prev_screenshot', wfeDefault:'false'}, 'false');
  const cond = {dataset:{condPath:'1.branches.0.condition'}, querySelectorAll(sel){
    if (sel === '[data-cond-field]') return [condKind, condPrev];
    return [];
  }};
  const body = {dataset:{wfkey:'wf'}, querySelector(sel){
    return sel === '.wfe-triggers' ? null : null;
  }, querySelectorAll(sel){
    if (sel.startsWith('input[data-path]') || sel.includes('textarea[data-path]'))
      return [optional, touched, template, threshold];
    if (sel === '.wfe-cond') return [cond];
    return [];
  }};
  h.setBodies([body]);
  const result = JSON.parse(h.run('JSON.stringify(collectWorkflows())'));
  const step0 = result.wf.steps[0], condOut = result.wf.steps[1].branches[0].condition;
  assert.equal('optional' in step0, false, 'untouched absent default stays omitted');
  assert.equal(step0.use_prev_screenshot, false, 'touched default is written');
  assert.equal(step0.template, 'b', 'loaded value change is written');
  assert.equal('threshold' in step0, false, 'blank absent numeric default stays omitted');
  assert.equal(condOut.kind, 'last_step_ok');
  assert.equal('use_prev_screenshot' in condOut, false);

  h.run(`wfeData.wf.steps[0].clicks = 3; wfeLoadedData.wf.steps[0].clicks = 3`);
  const clicks = fakeEditorField('INPUT', {path:'0.clicks', ftype:'num'}, '4');
  h.setBodies([{...body, querySelectorAll(sel){
    if (sel.startsWith('input[data-path]')) return [clicks];
    return [];
  }}]);
  const changed = JSON.parse(h.run('JSON.stringify(collectWorkflows())'));
  assert.equal(changed.wf.steps[0].clicks, 4);
});

test('new, copied and kind-changed editor objects write their visible default values', () => {
  const h = workflowEditorHarness();
  h.run(`wfeData = {src: {name: 'Src', order: 10, steps: [{type: 'swipe', direction: 'down'}]}}`);
  h.run('wfeLoadedData = JSON.parse(JSON.stringify(wfeData))');
  h.elements.set('wfe-new-slug', {value:'New Flow'});
  h.run('addWorkflow()');
  assert.ok(h.run('_wfeIsForced(wfeData.new_flow)'), 'new workflow is forced');
  h.run(`copyStep('src', '0')`);
  assert.equal(h.run('wfeData.src.steps.length'), 2);
  assert.ok(h.run('_wfeIsForced(wfeData.src.steps[1])'), 'copied step is forced');
  assert.equal(h.run('wfeData.src.steps[0] !== wfeData.src.steps[1]'), true);
  h.elements.set('wfe-copy-input-src', {value:'Copied Flow', classList:{add(){}}});
  h.run(`confirmCopyWorkflow('src')`);
  assert.ok(h.run('_wfeIsForced(wfeData.copied_flow)'), 'copied workflow is forced');
  assert.ok(h.run('_wfeIsForced(wfeData.copied_flow.steps[0])'), 'steps inside copied workflow are forced');
  h.elements.set('add-sel', {value:'swipe'});
  h.run(`addStep('src', '', 'add-sel')`);
  assert.equal(h.run('wfeData.src.steps[2].type'), 'swipe');
  assert.ok(h.run('_wfeIsForced(wfeData.src.steps[2])'), 'newly added step is forced');
  const speed = fakeEditorField('SELECT', {path:'2.speed', wfeDefault:'mid'}, 'mid');
  h.setBodies([{dataset:{wfkey:'src'}, querySelector(){return null;},
    querySelectorAll(sel){
      if (sel.startsWith('input[data-path]')) return [speed];
      return [];
    }}]);
  const saved = JSON.parse(h.run('JSON.stringify(collectWorkflows())'));
  assert.equal(saved.src.steps[2].speed, 'mid', 'forced new step writes its visible default');

  h.setBodies([]);
  h.run(`wfeData.ifwf = {order: 20, steps: [{type: 'if', branches: [{condition: {kind: 'last_step_ok'}, steps: []}]}]}`);
  const box = {dataset:{condPath:'0.branches.0.condition'},
    closest(sel){ return sel === '.wfe-wf-body' ? {dataset:{wfkey:'ifwf'}} : null; }};
  const sel = {value:'not', dataset:{prevKind:'last_step_ok'},
    closest(where){ return where === '.wfe-cond' ? box : null; }};
  h.context.__sel = sel;
  h.run('onConditionKindChange(__sel)');
  assert.equal(h.run('wfeData.ifwf.steps[0].branches[0].condition.kind'), 'not');
  assert.ok(h.run('_wfeIsForced(wfeData.ifwf.steps[0].branches[0].condition)'));
  assert.ok(h.run('_wfeIsForced(wfeData.ifwf.steps[0].branches[0].condition.condition)'));
  h.run(`addElseIf('ifwf', '0')`);
  assert.ok(h.run('_wfeIsForced(wfeData.ifwf.steps[0].branches[1])'));
  assert.ok(h.run('_wfeIsForced(wfeData.ifwf.steps[0].branches[1].condition)'));
});

test('condition floor, level and bomb fields show saved values only and preserve unset fields', () => {
  const h = workflowEditorHarness();
  const conditions = [
    {kind:'floor_gte'},
    {kind:'level_lte', value:null},
    {kind:'floor_gte', value:43},
    {kind:'bomb_count_gt', value:3},
    {kind:'bomb_count_gt', bomb:null, value:3},
    {kind:'bomb_count_gt', bomb:'gem', value:'excess'},
  ];
  const branches = conditions.map(condition => ({condition, steps:[]}));
  h.run(`wfeData = {wf: {steps: [{type:'if', branches:${JSON.stringify(branches)}}]}}`);
  h.run('wfeLoadedData = JSON.parse(JSON.stringify(wfeData))');
  const field=(tagName, dataset, value='')=>fakeEditorField(tagName, dataset, value);
  const boxes = conditions.map((condition, i) => {
    const fields=[];
    if (['floor_eq','floor_gte','floor_lte','level_eq','level_gte','level_lte'].includes(condition.kind)) {
      fields.push(field('INPUT', {condField:'value', ftype:'num', wfeDefault:''},
        condition.value != null ? String(condition.value) : ''));
    }
    if (condition.kind === 'bomb_count_gt') {
      fields.push(field('SELECT', {condField:'bomb', wfeDefault:''},
        condition.bomb != null ? String(condition.bomb) : ''));
    }
    return {dataset:{condPath:`0.branches.${i}.condition`}, fields,
      querySelectorAll(sel){ return sel === '[data-cond-field]' ? fields : []; }};
  });
  h.setBodies([{dataset:{wfkey:'wf'}, querySelector(){ return null; },
    querySelectorAll(sel){ return sel === '.wfe-cond' ? boxes : []; }}]);
  const initial = JSON.parse(h.run('JSON.stringify(wfeData)'));
  assert.deepEqual(JSON.parse(h.run('JSON.stringify(collectWorkflows())')), initial);
  const floorHtml = h.run(`renderConditionEditor(${JSON.stringify(conditions[0])}, 'x')`);
  assert.match(floorHtml, /data-cond-field="value"[^>]*data-wfe-default=""[^>]*value=""/);
  const bombHtml = h.run(`renderConditionEditor(${JSON.stringify(conditions[3])}, 'x')`);
  assert.match(bombHtml, /<option value="" selected>\(unset\)<\/option>/);
  assert.doesNotMatch(bombHtml, /data-wfe-default="gem"/);
  const savedBombHtml = h.run(`renderConditionEditor(${JSON.stringify(conditions[5])}, 'x')`);
  assert.match(savedBombHtml, /<option value="gem" selected>gem<\/option>/);

  boxes[0].fields[0].value='42'; boxes[0].fields[0].dataset.wfeTouched='1';
  boxes[1].fields[0].value='5'; boxes[1].fields[0].dataset.wfeTouched='1';
  boxes[3].fields[0].value='gem'; boxes[3].fields[0].dataset.wfeTouched='1';
  const changed = JSON.parse(h.run('JSON.stringify(collectWorkflows())'));
  const saved = changed.wf.steps[0].branches.map(b => b.condition);
  assert.equal(saved[0].value, 42);
  assert.equal(saved[1].value, 5);
  assert.equal(saved[3].bomb, 'gem');
  assert.equal(saved[4].bomb, null);
  assert.equal(saved[5].bomb, 'gem');
});

test('changing a condition kind to bomb_count_gt seeds and shows the Bomb', () => {
  const h = workflowEditorHarness();
  h.run(`wfeData = {wf: {steps: [{type:'if', branches: [{condition: {kind:'last_step_ok'}, steps: []}]}]}}`);
  h.run('wfeLoadedData = JSON.parse(JSON.stringify(wfeData))');
  const box = {dataset:{condPath:'0.branches.0.condition'},
    closest(sel){ return sel === '.wfe-wf-body' ? {dataset:{wfkey:'wf'}} : null; }};
  const sel = {value:'bomb_count_gt', dataset:{prevKind:'last_step_ok'},
    closest(where){ return where === '.wfe-cond' ? box : null; }};
  h.context.__sel = sel;
  h.run('onConditionKindChange(__sel)');
  const cond = h.run('wfeData.wf.steps[0].branches[0].condition');
  assert.equal(cond.kind, 'bomb_count_gt');
  assert.equal(cond.bomb, 'gem');
  assert.ok(h.run('_wfeIsForced(wfeData.wf.steps[0].branches[0].condition)'));
  h.run('renderWorkflowEditor()');
  assert.match(h.elements.get('wfe-container').innerHTML, /<option value="gem" selected>gem<\/option>/);
});

test('restored worker workflows show a hint and cannot be deleted in the editor', () => {
  const h = workflowEditorHarness();
  const seeds = JSON.parse(runPython(pythonRunner(),
    'import json; from config import config_workflows as c; print(json.dumps(sorted(c.RESTORED_WORKFLOWS)))'));
  assert.deepEqual(JSON.parse(h.run('JSON.stringify([...WFE_RESTORED_WORKFLOWS].sort())')), seeds);
  const defs = Object.fromEntries([...seeds, 'custom'].map((slug, i) =>
    [slug, {name: slug, order: (i + 1) * 10, steps: []}]));
  h.run(`wfeData = ${JSON.stringify(defs)}`);
  h.run('renderWorkflowEditor()');
  const html = h.elements.get('wfe-container').innerHTML;
  assert.equal((html.match(/restored if deleted/g) || []).length, seeds.length);
  assert.match(html, /This shipped workflow is added back whenever user_workflows\.json lacks it/);
  for (const slug of seeds) {
    assert.equal(html.includes(`delWorkflow(${JSON.stringify(slug)})`), false, `${slug} has no delete button`);
  }
  assert.ok(html.includes('delWorkflow("custom")'), 'other workflows keep their delete button');
  h.run('__toasts = []; showToast = (msg, err) => __toasts.push([msg, err])');
  for (const slug of seeds) {
    h.run(`delWorkflow(${JSON.stringify(slug)})`);
    assert.ok(h.run(`Object.prototype.hasOwnProperty.call(wfeData, ${JSON.stringify(slug)})`),
      `${slug} survives a delete attempt`);
  }
  assert.equal(h.run('__toasts.length'), seeds.length);
  assert.match(h.run('__toasts[0][0]'), /restored on load/);
  h.run('delWorkflow("custom")');
  assert.equal(h.run('Object.prototype.hasOwnProperty.call(wfeData, "custom")'), false);
});

test('edited settings are marked as not saved until they are saved or discarded', async () => {
  const classes = () => { const set=new Set(); return {set,toggle(c,on){on?set.add(c):set.delete(c);}}; };
  const input = (key,value) => { const row={classList:classes()};
    return {row,dataset:{section:'lootbug_rewards',key},value,closest:()=>row,setAttribute(){}}; };
  const star=input('STAR_SPAWN','uncheck'), ore=input('ORE_INCOME','ignore'), flag=input('FLAG','false');
  const section={classList:classes(),querySelector:()=>[star,ore,flag].find(i=>i.row.classList.set.has('unsaved'))};
  const fold={classList:classes(),querySelector:section.querySelector};
  const els={'cfg-save':{},'cfg-discard':{},'cfg-save-status':{},'cfg-lootbug_rewards-STAR_SPAWN':star,
    'cfg-lootbug_rewards-ORE_INCOME':ore,'cfg-lootbug_rewards-FLAG':flag};
  const body={classList:classes(),dataset:{}}, on={}, winOn={};
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,showToast(){},
    window:{addEventListener(type,fn){winOn[type]=fn;}},
    document:{body,getElementById:id=>els[id]||null,addEventListener(type,fn){on[type]=fn;},
      querySelectorAll:q=>q.endsWith('.cfg-section')?[section]:q.endsWith('.cfg-advanced')?[fold]:[star,ore,flag]},
    fetch:()=>Promise.resolve({json:()=>({ok:true,live:[{key:'STAR_SPAWN'}],restart:[]})})});
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/, ''),context);
  vm.runInContext("settingsData={lootbug_rewards:{STAR_SPAWN:'uncheck',ORE_INCOME:'ignore',FLAG:false}}",context);
  const edit=(el,value)=>{el.value=value;on.change({target:el});};
  const leaving=()=>{let asked=false;winOn.beforeunload({preventDefault(){asked=true;}});return asked;};

  edit(star,'check');
  assert.ok(star.row.classList.set.has('unsaved'));
  assert.ok(!ore.row.classList.set.has('unsaved'));
  assert.ok(section.classList.set.has('has-unsaved'));
  assert.ok(fold.classList.set.has('has-unsaved'));          // a closed Advanced fold still says so
  assert.ok(body.classList.set.has('settings-unsaved'));
  assert.equal(els['cfg-save'].textContent,'Save 1 change');
  assert.match(els['cfg-save-status'].textContent,/Not saved/);
  assert.equal(els['cfg-discard'].hidden,false);
  assert.ok(leaving());
  edit(star,'uncheck');                     // edited back by hand: nothing to save
  assert.ok(!body.classList.set.has('settings-unsaved'));
  assert.ok(!fold.classList.set.has('has-unsaved'));
  assert.ok(!leaving());

  edit(ore,'check');
  context.flag=flag; vm.runInContext('toggleBool(flag)',context);
  assert.equal(els['cfg-save'].textContent,'Save 2 changes');
  vm.runInContext('discardSettings()',context);
  assert.equal(ore.value,'ignore'); assert.equal(flag.value,'false');
  assert.ok(!body.classList.set.has('settings-unsaved'));
  assert.equal(els['cfg-discard'].hidden,true);

  edit(star,'check');
  vm.runInContext('saveSettings()',context);
  assert.ok(body.classList.set.has('settings-unsaved'));   // still unsaved until the server answers
  assert.equal(els['cfg-discard'].disabled,true);
  vm.runInContext('discardSettings()',context);             // too late to take the value back
  assert.equal(star.value,'check');
  assert.ok(body.classList.set.has('settings-unsaved'));
  await new Promise(resolve=>setImmediate(resolve));
  assert.ok(!star.row.classList.set.has('unsaved'));
  assert.equal(els['cfg-save'].textContent,'Save settings');
  assert.equal(els['cfg-save-status'].textContent,'1 change saved');
  assert.equal(els['cfg-discard'].disabled,false);
});

test('a hint is a sentence that calls other settings by their names, and is not the name again', () => {
  const context = settingsContext({innerHTML:''});
  vm.runInContext("settingsLayout.names={PRESTIGE_LEVEL:'Prestige level',ORE:'Ore income'}",context);
  assert.equal(vm.runInContext("plainHint('only above PRESTIGE_LEVEL, not UNKNOWN_KEY')",context),'Only above "Prestige level", not UNKNOWN_KEY');
  const row=hint=>vm.runInContext(`schemaRow('x',{key:'ORE',kind:'bool',hint:${JSON.stringify(hint)}},true,false)`,context);
  assert.doesNotMatch(row('Ore income'),/cfg-hint/);
  assert.match(row('take it'),/<span class="cfg-hint">Take it<\/span><code class="cfg-id">ORE<\/code>/);
  assert.match(row('take it'),/aria-label="Ore income"[^>]*role="switch"/);
});
