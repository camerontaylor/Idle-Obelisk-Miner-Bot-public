const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
function harness(){
  const elements=new Map();
  function element(){return {textContent:'',style:{},dataset:{},title:'',writes:0,
    classList:{add(){}},setAttribute(k,v){this[k]=v;},
    querySelector(s){return this.nodes?.[s]||null;},
    set innerHTML(v){this.writes++;this.lastHtml=v;this.nodes={'.scan-time':element(),'.scan-fill':element()};}};}
  const context=vm.createContext({fmtSec:s=>s+'s',document:{getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id);}}});
  vm.runInContext(readFileSync(join(__dirname,'../web/static/js/dashboard-status.js'),'utf8'),context);
  return {elements,status:data=>context.updateStatus(data),update:(data,options)=>context.updateScanCountdown('timer',data,options)};
}
test('countdown preserves DOM nodes while time and progress change',()=>{
  const h=harness();
  h.update({enabled:true,next_check_ts:500,next_check_remaining:120});
  const host=h.elements.get('timer'), time=host.querySelector('.scan-time'),fill=host.querySelector('.scan-fill');
  assert.equal(time.textContent,'2:00');
  h.update({enabled:true,next_check_ts:500,next_check_remaining:60});
  assert.equal(time.textContent,'1:00');
  assert.equal(fill.style.transform,'scaleX(0.5000)');
  assert.equal(host.writes,1);
  assert.equal(host.querySelector('.scan-time'),time);
  h.update({enabled:true,next_check_ts:500,next_check_remaining:0});
  assert.equal(time.textContent,'Ready');assert.equal(host.dataset.mode,'ready');
});
test('new deadlines and reactivation reset progress; disabled scans hide the footer',()=>{
  const h=harness();
  h.update({enabled:true,next_check_ts:500,next_check_remaining:120});
  h.update({enabled:true,next_check_ts:500,next_check_remaining:60});
  h.update({enabled:true,next_check_ts:600,next_check_remaining:15});
  const host=h.elements.get('timer'),fill=host.querySelector('.scan-fill');
  assert.equal(fill.style.transform,'scaleX(0.0000)');
  h.update({enabled:false,next_check_remaining:10});
  assert.equal(host.hidden,true);
  assert.equal(host.querySelector('.scan-time').textContent,'Off');assert.equal(host.dataset.mode,'off');
  h.update({enabled:true,next_check_ts:600,next_check_remaining:5});
  assert.equal(host.hidden,false);
  assert.equal(fill.style.transform,'scaleX(0.0000)');assert.equal(host.writes,1);
});
test('long countdowns stay compact and error details remain accessible as plain text',()=>{
  const h=harness();
  h.update({enabled:true,next_check_remaining:3661},{detail:'Last scan: 42s ago; <capture failed>'});
  const host=h.elements.get('timer');
  assert.equal(host.querySelector('.scan-time').textContent,'1:01:01');
  assert.match(host.title,/Last scan: 42s ago; <capture failed>/);
  assert.equal(host['aria-label'],host.title);
  h.update({enabled:true},{blocked:'Setup'});
  assert.equal(host.querySelector('.scan-time').textContent,'Setup');
  assert.equal(host.querySelector('.scan-fill').style.transform,'scaleX(0.0000)');
});

test('status updates retain unchanged value markup and countdown nodes across all scan tiles',()=>{
  const h=harness(),scan={enabled:true,next_check_ts:500,next_check_remaining:60};
  const state={game_running:true,freebies:{...scan,claimed:3,diamonds:84},
    lootbug:{...scan,clicked:12},founders:{...scan,clicked:2},
    detect_level:{...scan,armed:true,current:226,last_age:8}};
  h.status(state);
  const value=h.elements.get('s-gem-val'),countdown=h.elements.get('s-gem-next');
  assert.equal(value.writes,1);assert.equal(countdown.writes,1);
  state.freebies.next_check_remaining=30;h.status(state);
  assert.equal(value.writes,1);assert.equal(countdown.writes,1);
  assert.equal(countdown.querySelector('.scan-time').textContent,'0:30');
  state.detect_level.armed=false;h.status(state);
  assert.equal(h.elements.get('s-level-next').querySelector('.scan-time').textContent,'Setup');
});

test('pause button shows pause, pausing while an action runs, then paused/resume',()=>{
  const elements=new Map();
  const context=vm.createContext({document:{getElementById(id){
    if(!elements.has(id)){const classes=new Set();elements.set(id,{textContent:'',
      classList:{toggle(n,on){on?classes.add(n):classes.delete(n);},contains:n=>classes.has(n)}});}
    return elements.get(id);}}});
  vm.runInContext(readFileSync(join(__dirname,'../web/static/js/dashboard-status.js'),'utf8'),context);
  const btn=()=>elements.get('btn-pause');
  context.updateButtons({automation_paused:false,action_lock:{locked:true}});
  assert.match(btn().textContent,/Pause after current/);assert.equal(btn().classList.contains('on'),false);
  context.updateButtons({automation_paused:true,action_lock:{locked:true}});
  assert.match(btn().textContent,/Pausing/);assert.equal(btn().classList.contains('on'),true);
  context.updateButtons({automation_paused:true,action_lock:{locked:false}});
  assert.match(btn().textContent,/Paused .* Resume/);
});

test('emulator tile shows usage, restarting and off, with limits and last result in the tooltip',()=>{
  const h=harness(),scan={enabled:true,next_check_ts:500,next_check_remaining:60};
  const emu={...scan,restarting:false,restarts:2,uptime_h:3.5,private_gb:12.4,limit_h:6,limit_gb:40,
    status:'PID 1: up 3.5 h, private 12.4 GB',last_result:'ok (uptime 6.0 h >= 6 h): game running after 52s'};
  h.status({emulator:emu});
  const value=h.elements.get('s-emulator-val'),tile=h.elements.get('s-emulator');
  assert.match(value.lastHtml,/3.5 h · 12.4 GB.*2x/);
  assert.match(tile.title,/Restart at 6 h or 40 GB/);
  assert.match(tile.title,/Last restart: ok/);
  h.status({emulator:{...emu,restarting:true}});
  assert.match(value.lastHtml||'',/Restarting/);
  h.status({emulator:{...emu,enabled:false}});
  assert.match(value.lastHtml||'',/Off/);
});

function workflowHarness(){
  const elements=new Map();
  const context=vm.createContext({fmtSec:s=>s+'s',
    esc:s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
    jsArg:v=>JSON.stringify(String(v)),
    document:{getElementById(id){if(!elements.has(id))elements.set(id,{style:{},innerHTML:''});return elements.get(id);}}});
  vm.runInContext(readFileSync(join(__dirname,'../web/static/js/dashboard-status.js'),'utf8'),context);
  return {elements,context};
}

test('a triggered helper shows its source, wait and outcome in place of an interval',()=>{
  const {elements,context}=workflowHarness();
  const base={step_count:3,interval_s:60,next_remaining:0,enabled:false,inactive:true};
  context.updateWorkflows({workflows_master_enabled:true,workflows:[
    {...base,slug:'hidden',name:'Hidden helper'},
    {...base,slug:'bomb_spend_cherry',name:'Spend Cherry',trigger_source:'a feature',
     trigger_last_wait_s:12.4,trigger_last_outcome:'ran (ok)',trigger_last_ts:Date.now()/1000-5},
    {...base,slug:'queued_one',name:'Queued',trigger_pending:{source:"workflow 'a'",priority:'urgent',age_s:7,attempts:2,last:'busy'}},
  ]});
  const html=elements.get('wf-rows').innerHTML;
  assert.ok(!html.includes('Hidden helper'));
  assert.match(html,/on trigger: a feature · waited 12s/);
  assert.match(html,/Last: ran \(ok\)/);
  assert.match(html,/>queued</);
  assert.match(html,/on trigger: workflow &#39;a&#39; · waiting 7s \(2x busy\)/);
  assert.ok(!html.includes('wf_auto:bomb_spend_cherry'));   // no Auto toggle for a helper
});

test('watch workflows show a schedule in the Watchers section, not a countdown',()=>{
  const {elements,context}=workflowHarness();
  const now=Date.now()/1000;
  const list=[
    {slug:'auto_prestige',name:'Auto-Prestige',display:'watch',enabled:true,interval_s:60,next_remaining:42,
     last_hit_ts:now-720,last_hit:'prestige due',hits_today:3,run_count:50,last_status:'ok',step_count:2},
    {slug:'floor_manager',name:'Floors',display:'watch',enabled:false,interval_s:60,step_count:2},
    {slug:'craft_and_buy',name:'Craft and Buy',enabled:true,interval_s:300,next_remaining:42,step_count:9},
  ];
  context.updateWorkflows({workflows_master_enabled:true,workflows:list});
  const watch=elements.get('watch-rows').innerHTML, wf=elements.get('wf-rows').innerHTML;
  assert.equal(elements.get('card-watch').style.display,'');
  assert.match(watch,/watching every 60 s · last hit 72[01]s ago · 3 today/);   // Date.now may tick a second
  assert.match(watch,/Last hit: prestige due/);
  assert.match(watch,/Floors[\s\S]*>off</);
  assert.ok(!watch.includes('wf-eta"'));               // no countdown in the Watchers section
  assert.ok(!wf.includes('Auto-Prestige'));
  assert.match(wf,/Craft and Buy[\s\S]*42s/);
  context.updateWorkflows({workflows_master_enabled:false,workflows:list});
  assert.equal(elements.get('card-watch').style.display,'none');
});

test('stars tile tooltip lists each watcher with last hit, hits per hour and last error',()=>{
  const h=harness(),now=Date.now()/1000;
  h.status({star_catcher:{enabled:true,taps:3,skipped:1,status:'watching',interval_s:2,watchers:[
    {name:'grainbow',last_hit_ts:now-30,hits_per_hour:4,last_error:''},
    {name:'drone_pause',last_hit_ts:0,hits_per_hour:0,last_error:'KeyError: x',last_error_ts:now-5,observe_only:true}]}});
  const title=h.elements.get('s-stars').title;
  assert.match(title,/Watchers:\ngrainbow: last hit 3[01]s ago · 4\/h/);
  assert.match(title,/drone_pause \(observe only\): no hit yet · 0\/h · error [56]s ago: KeyError: x/);
  h.status({star_catcher:{enabled:true,status:'watching'}});
  assert.ok(!h.elements.get('s-stars').title.includes('Watchers'));
});
