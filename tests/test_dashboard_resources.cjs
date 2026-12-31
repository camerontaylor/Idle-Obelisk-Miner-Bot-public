// Run with: node --test tests/test_dashboard_resources.cjs
// The Resources tab: game number format, rendering, polling only while visible, "Read all now".
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const read = path => readFileSync(join(__dirname, '..', path), 'utf8');
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const flush = () => new Promise(resolve => setImmediate(resolve));

function harness(reply) {
  const els = {}, commands = [], timers = [];
  let fetches = 0;
  const element = () => ({textContent:'', disabled:false, writes:0, _html:'', set innerHTML(v){this._html=v;this.writes++;},
    get innerHTML(){return this._html;}, classes:new Set(), classList:{toggle(){}, add(){}}});
  const context = vm.createContext({
    esc, fmtAgo:s=>Math.round(s)+' s', currentView:()=>context.view, view:'resources', onViewChange(fn){context.changed=fn;},
    cmd(c){commands.push(c);return context.cmdResult;}, cmdResult:true,
    setTimeout(fn,ms){timers.push({fn,ms});return timers.length;}, clearTimeout(){},
    icon:name=>`<i-${name}></i-${name}>`, window:{innerWidth:390},
    document:{hidden:false, addEventListener(){}, getElementById:id=>els[id]??=element()},
    fetch:async()=>{fetches++;if(context.fail) throw new Error('down');return {json:async()=>reply.data};},
  });
  vm.runInContext(read('web/static/js/dashboard-format.js'), context);
  vm.runInContext(read('web/static/js/dashboard-resources.js'), context);
  return {context, els, commands, timers, get fetches(){return fetches;}};
}
const group = (id, rows, extra) => ({id, title:id, rows, age_s:null, note:null, ...extra});
const sample = age => ({account:[{slug:'gold',name:'Gold',icon:'gold',value:5.07e15,age_s:age}], error:'', groups:[
  group('bombs',[{slug:'exp',name:'Exp Bomb',icon:'bomb_exp',value:14519,age_s:4},{slug:'gem',name:'Gem Bomb',icon:'bomb_gem',value:7,age_s:90}],{capacity:14509}),
  group('chests',[{slug:'row17',name:'Not named yet (<row17>)',icon:null,value:22605}],{age_s:age,read_ts:1000-age}),
  group('ores_w2',[{slug:'lapis',name:'Lapis',icon:'lapis_ore',value:0,bar_icon:'lapis_bar',bars:1.36e13}],{age_s:age,read_ts:1000-age}),
]});

test('numbers are written like the game writes them', () => {
  const {fmtGame} = harness({data:sample(1)}).context;
  for (const [value, text] of [[0,'0'],[7113,'7113'],[15366,'15366'],[137000,'137e3'],[8.11e6,'8.11e6'],[96.6e6,'96.6e6'],
    [1090000000000.0001,'1.09e12'],[999999,'1.00e6'],[5.07e15,'5.07e15'],[1.36e20,'136e18'],[null,'—'],[undefined,'—']])
    assert.equal(fmtGame(value), text);
});

test('renders names, icons and ages; names are escaped; unchanged markup is not replaced', async () => {
  const h = harness({data:sample(12)});
  await h.context.refreshResources();
  assert.match(h.els['res-account'].innerHTML, /images\/game\/gold\.png[\s\S]*Gold[\s\S]*5\.07e15[\s\S]*read 12 s ago/);
  assert.match(h.els['res-body-ores_w2'].innerHTML, /Lapis[\s\S]*lapis_ore\.png[\s\S]*lapis_bar\.png[\s\S]*13\.6e12/);
  assert.match(h.els['res-body-chests'].innerHTML, /&lt;row17&gt;/);
  assert.equal(h.els['res-age-bombs'].textContent, 'capacity 14509, oldest read 1 min ago');
  assert.equal(h.els['res-age-chests'].textContent, 'read 12 s ago');
  await h.context.refreshResources();
  assert.equal(h.els['res-groups'].writes, 1);
  assert.equal(h.els['res-body-ores_w2'].writes, 1);
});

test('on a phone only the newest world of ores is open, on a wide screen every one', () => {
  const {context} = harness({data:sample(1)}), worlds = ['bombs','ores_w1','ores_w2'].map(id => group(id, []));
  const open = () => worlds.map(world => /<details[^>]* open>/.test(context._resCard(world, worlds[2])));
  assert.deepEqual(open(), [false, false, true]);
  context.window.innerWidth = 1440;
  assert.deepEqual(open(), [false, true, true]);
});

test('the XP share names the level it belongs to', () => {
  const {_resItem} = harness({data:sample(1)}).context;
  const html = _resItem({slug:'xp',name:'XP',icon:'xp',value:2.9e22,need:3.23e22,fraction:0.399,level:254});
  assert.match(html, /of 32\.3e21<\/div>/);
  assert.match(html, /39% through level 254/);
  assert.doesNotMatch(_resItem({slug:'xp',name:'XP',icon:'xp',value:1,need:2,fraction:null,level:254}), /through/);
});

test('fetches only while the tab is visible and keeps the values when the bot is away', async () => {
  const h = harness({data:sample(1)});
  h.context.view = 'home';
  await h.context.refreshResources();
  assert.equal(h.fetches, 0);
  h.context.view = 'resources';
  await h.context.changed('resources');
  assert.equal(h.fetches, 1);
  assert.equal(h.timers.length, 1);
  const shown = h.els['res-account'].innerHTML;
  h.context.fail = true;
  await h.context.refreshResources();
  assert.equal(h.els['res-account'].innerHTML, shown);
  assert.match(h.els['res-status'].textContent, /cannot be reached/);
  assert.equal(h.timers.length, 2);                                              // and tries again
  h.context.document.hidden = true;
  await h.context.refreshResources();
  assert.equal(h.fetches, 2);
});

test('Read all now runs the panel workflow once and frees the button when every tab has a newer read', async () => {
  const reply = {data:sample(0.4)}, h = harness(reply), button = () => h.els['res-read'].disabled;
  h.context.readResources();                                                     // nothing loaded yet
  assert.deepEqual(h.commands, []);
  await h.context.refreshResources();
  h.context.readResources();
  h.context.readResources();
  await flush();
  assert.deepEqual(h.commands, ['wf_run:currency_panel']);
  assert.equal(button(), true);                                                  // a read just before the tap does not count
  assert.match(h.els['res-status'].textContent, /Waiting for the bot/);
  reply.data = sample(0.4);
  reply.data.groups[1].read_ts = 1005;
  await h.context.refreshResources();
  assert.equal(button(), true);                                                  // one of two tabs
  reply.data.groups[2].read_ts = 1006;
  await h.context.refreshResources();
  assert.equal(button(), false);
  assert.equal(h.els['res-status'].textContent, '');
  h.context.cmdResult = false;                                                   // offline: refused by cmd()
  h.context.readResources();
  assert.equal(button(), false);
});

test('Read all now frees the button after its time limit when the bot stops answering', async () => {
  const h = harness({data:sample(1)});
  await h.context.refreshResources();
  h.context.fail = true;
  h.context.readResources();
  await flush();
  assert.equal(h.els['res-read'].disabled, true);
  h.timers.find(timer => timer.ms === 60000).fn();
  assert.equal(h.els['res-read'].disabled, false);
});
