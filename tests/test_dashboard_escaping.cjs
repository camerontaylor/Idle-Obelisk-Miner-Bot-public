const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

function context() {
  const container = {innerHTML:''};
  const ctx = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,container, localStorage:{getItem:()=>null},
    document:{getElementById:()=>container, querySelectorAll:()=>[]}});
  const core = readFileSync(join(__dirname,'../web/static/js/dashboard-core.js'),'utf8');
  vm.runInContext(core.split('\n').filter(line=>/^function (esc|jsArg)\(/.test(line)).join('\n'),ctx);
  return ctx;
}
function load(ctx,name) {
  vm.runInContext(readFileSync(join(__dirname,'../web/static/js/'+name),'utf8'),ctx);
}
function decode(value) {
  return value.replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/&lt;/g,'<')
    .replace(/&gt;/g,'>').replace(/&amp;/g,'&');
}

test('workflow names and comments preserve quotes and literal entities in attributes',()=>{
  const ctx=context();
  load(ctx,'dashboard-workflow-editor-core.js');
  load(ctx,'dashboard-workflow-editor-render.js');
  ctx.value='Use "Bomb" & \'Close\' <now> &quot;';
  const html=vm.runInContext("renderField({k:'name',label:'Name',type:'text'},value,'wf','name',false,true)",ctx);
  assert.equal(decode(html.match(/ value="([^"]*)"/)[1]),ctx.value);
  const note=vm.runInContext("_renderStepNote({note:value},'0')",ctx);
  assert.equal(decode(note.match(/ value="([^"]*)"/)[1]),ctx.value);
});

test('HTML-decoded inline handlers pass arbitrary slugs as one inert argument',()=>{
  const ctx=context();
  load(ctx,'dashboard-workflow-editor-core.js');
  load(ctx,'dashboard-workflow-editor-render.js');
  const slug=`wf');globalThis.injected=true;//"`;
  ctx.payload={[slug]:{name:'Example',steps:[]}};
  vm.runInContext('wfeData=payload;renderWorkflowEditor({})',ctx);
  let deleted;
  ctx.delWorkflow=value=>{deleted=value;};
  const handler=ctx.container.innerHTML.match(/onclick="(delWorkflow\([^\n]*?)"/)[1];
  vm.runInContext(decode(handler),ctx);
  assert.equal(deleted,slug);
  assert.equal(ctx.injected,undefined);
});

test('settings strings cannot introduce attributes and roundtrip literal quotes',()=>{
  const ctx=context();
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/,''),ctx);
  ctx.value='device" autofocus onfocus="injected()';
  vm.runInContext('renderSettings({adb:{DEVICE:value}})',ctx);
  const html=ctx.container.innerHTML;
  assert.equal(decode(html.match(/ value="([^"]*)"/)[1]),ctx.value);
  assert.doesNotMatch(html,/" autofocus/);
});

test('registry sections render from the schema: select, unit, hint and note',()=>{
  const ctx=context();
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-settings.js'),'utf8');
  vm.runInContext(source.replace(/\nloadSettings\(\);\s*$/,''),ctx);
  ctx.schema={bombs:{label:'Bomb Stock',note:'<b>note</b>',fields:[
    {key:'BOMB_EXCESS',kind:'int',min:1,max:100000,hint:'charge "count"',unit:'ch'},
    {key:'BOMB_FLAG',kind:'bool',hint:'flag'},
    {key:'BOMB_MODE',kind:'choice',choices:['a','b'],hint:'mode'},
    {key:'BOMB_BANDS',kind:'text',hint:'from:mode'}]}};
  vm.runInContext('settingsSchema=schema;renderSettings({bombs:{BOMB_EXCESS:5,BOMB_FLAG:false,BOMB_MODE:"b",BOMB_BANDS:"60:long,1:inverted"}})',ctx);
  const html=ctx.container.innerHTML;
  assert.match(html,/Bomb Stock/);
  assert.match(html,/<b>note<\/b>/);
  assert.match(html,/<select class="cfg-val" id="cfg-bombs-BOMB_MODE"[^>]*data-key="BOMB_MODE"[^>]*><option value="a">a<\/option><option value="b" selected>b<\/option>/);
  assert.match(html,/\. 1 to 100000<\/span>/);
  assert.match(html,/Charge &quot;count&quot;/);
  assert.match(html,/<span class="cfg-unit">ch<\/span>/);
  // text kind: a wide plain text input, no numeric keypad or range
  const bands=html.match(/<input[^>]*id="cfg-bombs-BOMB_BANDS"[^>]*>/)[0];
  assert.match(bands,/value="60:long,1:inverted"/);
  assert.doesNotMatch(bands,/inputmode/);
});

test('inspector summary describes found, below-threshold and failed runs',()=>{
  const ctx=context();
  ctx.document.getElementById=()=>null;
  const source=readFileSync(join(__dirname,'../web/static/js/dashboard-inspector.js'),'utf8');
  vm.runInContext(source,ctx);
  const detail={found:true,score:0.91234,threshold:0.8,roi:[0,0,9,9],
    best:{x:1,y:2,w:3,h:4,cx:2,cy:4},second:{score:0.5,x:7,y:8}};
  ctx.body={source:'game_scr.png',detail};
  const text=vm.runInContext('inspectorSummary(body)',ctx);
  assert.match(text,/FOUND - score 0\.9123/);
  assert.match(text,/centre 2,4/);
  assert.match(text,/2nd 0\.5000 at 7,8/);
  ctx.body={source:'x',detail:{reason:'roi_too_small'}};
  assert.match(vm.runInContext('inspectorSummary(body)',ctx),/roi too small/);
  ctx.body={source:'x',detail:{...detail,found:false}};
  assert.match(vm.runInContext('inspectorSummary(body)',ctx),/below threshold/);
});

// The Archaeology tab shows text the bot read off the game screen (upgrade row
// names come out of OCR) and a note anybody may have hand-written into
// config/arch_builds.json. Both are built into innerHTML.
function archContext() {
  const boxes = {};
  const ctx = context();
  ctx.document = {
    getElementById: id => (boxes[id] = boxes[id] || {innerHTML:'', textContent:'', dataset:{}, classList:{toggle(){}}, hidden:false}),
    addEventListener: undefined,
  };
  ctx.botState = {workflows: []};
  ctx.fmtAgo = () => 'a while';
  ctx.confirm = () => false;
  ctx.boxes = boxes;
  load(ctx, 'dashboard-arch.js');
  return {ctx, boxes};
}

test('archaeology builds escape a hostile name and note', () => {
  const {ctx, boxes} = archContext();
  vm.runInContext(`renderArchBuilds({
    plan: {enabled: true, split: null, remainder: '<img src=x onerror=alert(1)>'},
    build_names: ['farming'],
    builds: {farming: {split: {Str:1,Agi:0,Per:0,Int:0,Luck:0},
                       updated_at: '"><script>alert(1)</script>'}}})`, ctx);
  // An escaped attribute still reads "onerror=" as text; what must not
  // survive is a tag opener the browser would act on.
  for (const id of ['arch-builds', 'arch-plan-state']) {
    assert.ok(!boxes[id].innerHTML.includes('<script'), id);
    assert.ok(!boxes[id].innerHTML.includes('<img'), id);
  }
});

test('archaeology rows escape text read off the game screen', () => {
  const {ctx, boxes} = archContext();
  vm.runInContext(`renderArchRead({arch_level: 1, ts: 1, cards: {},
    fragments: {common: 1}, failed: ['<script>alert(1)</script>'],
    rows: [{row: 3, text: '<img src=x onerror=alert(1)>', box: '1/2'}]})`, ctx);
  assert.ok(!boxes['arch-rows'].innerHTML.includes('<img'));
  // The failed list is a message, not markup: it goes in as text.
  assert.ok(boxes['arch-read-error'].textContent.includes('<script>'));
  assert.equal(boxes['arch-read-error'].innerHTML, '');
});

test('archaeology search state escapes the optimizer error', () => {
  const {ctx, boxes} = archContext();
  vm.runInContext(`renderArchSearch({state: 'failed', error: '<script>alert(1)</script>',
                                     read_problem: '<img src=x onerror=alert(1)>', log: []})`, ctx);
  assert.ok(!boxes['arch-search-state'].innerHTML.includes('<script'));
  assert.ok(!boxes['arch-search-state'].innerHTML.includes('<img'));
});
