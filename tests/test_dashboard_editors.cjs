// Run with: node --test tests/test_dashboard_editors.cjs
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

test('Lootbug bounded Buy, close popup and Founders claims render and save', () => {
  const container = {innerHTML:''};
  const inputs = [
    ['lootbug','LOOTBUG_BUY_MAX_ATTEMPTS','4'],
    ['lootbug','LOOTBUG_CLOSE_POPUP','true'],
    ['founders','FOUNDERS_MAX_CLAIMS_PER_CYCLE','2'],
  ].map(([section,key,value])=>({dataset:{section,key},value}));
  let saved;
  const context = vm.createContext({esc,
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
  assert.match(container.innerHTML,/bounded Buy search up to <b>BUY_MAX_ATTEMPTS<\/b> attempts/);
  assert.match(container.innerHTML,/close the popup only with <b>CLOSE_POPUP<\/b>/);
  assert.match(container.innerHTML,/queues the urgent bomb rotation after each claim/);
  assert.match(container.innerHTML,/fresh workflow frames/);
  assert.deepEqual(saved,{lootbug:{LOOTBUG_BUY_MAX_ATTEMPTS:4,LOOTBUG_CLOSE_POPUP:true},
    founders:{FOUNDERS_MAX_CLAIMS_PER_CYCLE:2}});
});

test('Freebies controls explain the watcher and safety timer and save numbers', () => {
  const container = {innerHTML:''};
  const inputs = [
    ['FREEBIES_GAUGE_TRIGGER','0.8'], ['FREEBIES_DIAMONDS_PER_CLAIM','12'],
  ].map(([key,value])=>({dataset:{section:'freebies',key},value}));
  let saved;
  const context = vm.createContext({esc,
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
  assert.match(container.innerHTML,/freebie_gauge<\/code> watcher reads the green gauge/);
  assert.match(container.innerHTML,/5 minute cooldown while it stays high/);
  assert.match(container.innerHTML,/3 hour safety timer/);
  assert.match(container.innerHTML,/claims every banked pack/);
  assert.deepEqual(saved.freebies,{FREEBIES_GAUGE_TRIGGER:0.8,FREEBIES_DIAMONDS_PER_CLAIM:12});
});

test('Notices watcher and action controls render with descriptions and save as numbers', () => {
  const container = {innerHTML:''};
  const inputs = [
    ['MAX_PER_CYCLE','7'], ['POST_CLICK_DELAY_S','0.5'],
  ].map(([key,value])=>({dataset:{section:'notices',key:'NOTICES_'+key},value}));
  let saved;
  const context = vm.createContext({esc,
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
  assert.match(container.innerHTML,/notice_visible<\/code> watcher checks a shared frame every 30 seconds/);
  assert.match(container.innerHTML,/saves each notice image before its single dismiss tap/);
  assert.match(container.innerHTML,/takes the action lock before saving an attempt/);
  assert.deepEqual(saved.notices,{NOTICES_MAX_PER_CYCLE:7,NOTICES_POST_CLICK_DELAY_S:0.5});
});

test('humanized tap controls render and save typed settings', () => {
  const container = {innerHTML:''};
  const inputs = [
    ['TAP_HUMANIZE_ENABLED','false'], ['TAP_HOLD_MS','120'],
    ['TAP_HOLD_VARIANCE_PCT','25,5'], ['TAP_JITTER_PX','6'],
  ].map(([key,value])=>({dataset:{section:'tapping',key},value}));
  let saved;
  const context = vm.createContext({esc,
    document:{getElementById(){return container;},querySelectorAll(){return inputs;}},
    fetch(url,options){saved=JSON.parse(options.body);return Promise.resolve({json:()=>({ok:true})});},
    showToast(){},
  });
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/, ''),context);
  vm.runInContext(`settingsData={tapping:{TAP_HUMANIZE_ENABLED:true,TAP_HOLD_MS:100,
    TAP_HOLD_VARIANCE_PCT:30,TAP_JITTER_PX:4}};renderSettings(settingsData);saveSettings();`,context);
  assert.match(container.innerHTML,/Humanized Taps/);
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
  const context = vm.createContext({esc,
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
  const context = vm.createContext({esc,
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
  const context = vm.createContext({esc,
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

test('live registry fields carry a live badge; sections with live fields come first in registry order', () => {
  const container = {innerHTML:''};
  const context = vm.createContext({esc,document:{getElementById(){return container;},querySelectorAll(){return [];}},showToast(){}});
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/, ''),context);
  context.schema={floors:{label:'Floor priority',note:'',fields:[
    {key:'FLOOR_PRIORITY',kind:'choice',choices:['stars','contracts'],hint:'who decides',restart_required:false},
    {key:'BUY_ALL_PASSES',kind:'int',min:0,max:1000,hint:'passes',restart_required:false}]},
    star_catcher:{label:'Stars',note:'',fields:[{key:'STAR_CATCHER_ENABLED',kind:'bool',hint:'startup',restart_required:true}]}};
  vm.runInContext(`settingsSchema=schema;renderSettings({adb:{DEVICE:'x'},star_catcher:{STAR_CATCHER_ENABLED:true},
    floors:{BUY_ALL_PASSES:2,FLOOR_PRIORITY:'stars'}})`,context);
  const html=container.innerHTML;
  assert.ok(html.indexOf('Floor priority')<html.indexOf('>adb<'));
  assert.ok(html.indexOf('cfg-floors-FLOOR_PRIORITY')<html.indexOf('cfg-floors-BUY_ALL_PASSES'));
  assert.match(html,/FLOOR_PRIORITY<\/span><span class="cfg-badge live"/);
  assert.doesNotMatch(html,/STAR_CATCHER_ENABLED<\/span><span class="cfg-badge live"/);
  assert.match(html,/id="cfg-floors-BUY_ALL_PASSES"/);
});

test('phase 6 settings group under Account, Strategy, Tuning and System; legacy sections read as System', () => {
  const container = {innerHTML:''};
  const context = vm.createContext({esc,document:{getElementById(){return container;},querySelectorAll(){return [];}},showToast(){}});
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/, ''),context);
  context.schema={
    account:{label:'Account',tier:'Account',note:'',fields:[{key:'veins_unlocked_to',kind:'int',hint:'',restart_required:false}]},
    stars:{label:'Star chasing',tier:'Strategy',note:'',fields:[{key:'STAR_MAX',kind:'int',hint:'',restart_required:false}]},
    stocks:{label:'Stock levels',tier:'Tuning',note:'',fields:[{key:'stocks.excess',kind:'int',hint:'',restart_required:false}]},
    operation:{label:'Operation',tier:'System',note:'',fields:[{key:'FLOOR_PANEL_READ',kind:'bool',hint:'',restart_required:false}]}};
  vm.runInContext(`settingsSchema=schema;renderSettings({adb:{DEVICE:'x'},account:{veins_unlocked_to:60},
    stars:{STAR_MAX:60},stocks:{'stocks.excess':1050},operation:{FLOOR_PANEL_READ:true}})`,context);
  const html=container.innerHTML;
  assert.match(html,/<div class="cfg-tier"><div class="cfg-tier-title">Account<\/div>/);
  assert.match(html,/<div class="cfg-tier"><div class="cfg-tier-title">Strategy<\/div>/);
  assert.match(html,/<div class="cfg-tier"><div class="cfg-tier-title">Tuning<\/div>/);
  assert.match(html,/<div class="cfg-tier"><div class="cfg-tier-title">System<\/div>/);
  assert.ok(html.indexOf('cfg-tier-title">Account')<html.indexOf('cfg-tier-title">Strategy'));
  assert.ok(html.indexOf('cfg-tier-title">Strategy')<html.indexOf('cfg-tier-title">Tuning'));
  assert.ok(html.indexOf('cfg-tier-title">Tuning')<html.indexOf('cfg-tier-title">System'));
  // A legacy hand-written section has no schema tier and lands under System.
  assert.ok(html.indexOf('>adb<')>html.indexOf('cfg-tier-title">System'));
});

test('workflow editor accepts the upgrades page target fields', () => {
  const context = vm.createContext({esc, localStorage:{getItem(){return null;}},
    document:{getElementById(){return {innerHTML:''};},querySelectorAll(){return [];}}});
  const source = readFileSync(join(__dirname, '../web/static/js/dashboard-workflow-editor-core.js'), 'utf8');
  vm.runInContext(source, context);
  const fields = vm.runInContext("STEP_FIELDS.target_upgrade", context);
  const page = fields.find(f => f.k === 'page');
  assert.ok(page.options.includes('upgrades'));
  for (const key of ['row', 'level', 'arm_floor', 'farm_floor']) {
    assert.ok(fields.some(f => f.k === key), key);
  }
});

test('a bool field shows its declared default when the key is absent (arch_read cards)', () => {
  const context = vm.createContext({esc, localStorage:{getItem(){return null;}},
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
  assert.ok(Object.keys(defs).length >= 30);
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
  const context = vm.createContext({esc, jsArg:v=>JSON.stringify(v), document,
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
