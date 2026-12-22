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
  const state={game_running:true,
    detect_level:{enabled:true,armed:true,current:226,last_age:8},
    detect_floor:{...scan,current:60,last_age:3,source:'move',profiles:2}};
  h.status(state);
  const value=h.elements.get('s-level-val'),countdown=h.elements.get('s-floor-next');
  assert.equal(value.writes,1);assert.equal(countdown.writes,1);
  const floorTime=countdown.querySelector('.scan-time');
  state.detect_floor.next_check_remaining=30;h.status(state);
  assert.equal(value.writes,1);assert.equal(countdown.writes,1);
  assert.equal(floorTime.textContent,'0:30');
  const level=h.elements.get('s-level-next');
  assert.equal(level.textContent,'last detection 8s ago');             // no countdown
  assert.equal(level.querySelector('.scan-time'),null);
  state.detect_level.armed=false;h.status(state);
  assert.equal(level.textContent,'Setup');
  assert.equal(level.querySelector('.scan-time'),null);
});

test('the floor tile keeps its countdown',()=>{
  const h=harness(),scan={enabled:true,next_check_ts:500,next_check_remaining:60};
  h.status({detect_level:{enabled:true,armed:true,current:226,last_age:8},
    detect_floor:{...scan,current:42,stale:false,source:'preview',profiles:2,checks:{}}});
  const floor=h.elements.get('s-floor-next');
  assert.equal(floor.querySelector('.scan-time').textContent,'1:00');
  assert.equal(floor.querySelector('.scan-fill').style.transform,'scaleX(0.0000)');
  assert.equal(h.elements.get('s-level-next').querySelector('.scan-time'),null);
});

test('a stuck post-resume floor read appears in the floor tile tooltip',()=>{
  const h=harness(),warning='floor re-read after a pause failed 5 times (floor panel did not open); floor moves and holds wait for the panel';
  h.status({detect_floor:{enabled:true,current:60,stale:true,source:'move',last_age:3,profiles:2,
    recheck_failures:5,recheck_warning:warning}});
  assert.ok(h.elements.get('s-floor-next').title.includes('Warning: '+warning));
  h.status({detect_floor:{enabled:true,current:null,last_error:'panel did not open',recheck_warning:warning}});
  const title=h.elements.get('s-floor-next').title;
  assert.match(title,/panel did not open/);
  assert.match(title,/Warning: floor re-read after a pause failed 5 times/);
});

test('a lasting capture/input fallback shows a top-bar chip until it recovers',()=>{
  // owner 2026-12-22: "Watcher should warn on such regression too"
  const h=harness();
  const be={capture_configured:'grpc',capture_actual:'pull',input_configured:'grpc',input_actual:'adb',
    degraded_s:300,warn:false,reason:'gRPC capture gave up (decode)',grpc_retry_in_s:60};
  h.status({backend:be});
  const chip=h.elements.get('top-backend');
  assert.equal(chip.hidden,true);                                   // not yet warned
  h.status({backend:{...be,warn:true}});
  assert.equal(chip.hidden,false);
  assert.match(chip.textContent,/Fallback: capture pull, input adb \(300s\)/);
  assert.match(chip.title,/Reason: gRPC capture gave up \(decode\)/);
  h.status({backend:{...be,capture_actual:'grpc',input_actual:'grpc',warn:false,degraded_s:null}});
  assert.equal(chip.hidden,true);
});

function pauseHarness(){
  const elements=new Map(),sent=[],toasts=[];
  function element(){const classes=new Set(),parts={'.pause-label':{textContent:''},'.pause-sub':{textContent:''}};
    return {textContent:'',dataset:{},setAttribute(k,v){this[k]=v;},querySelector:s=>parts[s]||null,
      classList:{toggle(n,on){on?classes.add(n):classes.delete(n);},contains:n=>classes.has(n)}};}
  const context=vm.createContext({connected:true,botState:{},cmd:c=>sent.push(c),showToast:(m,e)=>toasts.push([m,!!e]),
    document:{title:'IOM:Bot - WebUI',body:{dataset:{}},getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id);}}});
  vm.runInContext(readFileSync(join(__dirname,'../web/static/js/dashboard-status.js'),'utf8'),context);
  const btn=id=>elements.get(id||'btn-pause');
  const label=id=>btn(id).querySelector('.pause-label').textContent;
  const state=d=>{context.botState=d;context.updateRunState(d);};
  return {context,elements,sent,toasts,btn,label,state};
}

test('run state and pause button: running, pausing while an action runs, paused, game stopped, offline',()=>{
  const h=pauseHarness(),base={started:true,game_running:true,workflows:[{slug:'craft',name:'Craft All',running:true}]};
  h.state({...base,automation_paused:false,action_lock:{locked:true}});
  assert.equal(h.btn().dataset.state,'running');assert.equal(h.label(),'Pause');
  assert.equal(h.label('btn-pause-top'),'Pause');                     // the top-bar button mirrors the dock
  assert.equal(h.elements.get('hero-title').textContent,'Running');
  assert.equal(h.elements.get('hero-sub').textContent,'Now: Craft All');
  assert.match(h.context.document.title,/WebUI \u{1F7E2}/u);
  h.state({...base,automation_paused:true,action_lock:{locked:true}});
  assert.equal(h.btn().dataset.state,'pausing');assert.match(h.label(),/Pausing/);
  assert.equal(h.elements.get('hero-sub').textContent,'Finishing Craft All');
  h.state({...base,workflows:[],automation_paused:true,action_lock:{locked:false}});
  assert.equal(h.btn().dataset.state,'paused');assert.equal(h.label(),'Resume');
  assert.equal(h.context.document.body.dataset.run,'paused');
  assert.equal(h.elements.get('run-state').dataset.state,'paused');
  assert.match(h.context.document.title,/WebUI \u{1F7E1}/u);
  h.state({...base,workflows:[],game_running:false,automation_paused:false,action_lock:{locked:false}});
  assert.equal(h.elements.get('hero-title').textContent,'Game not running');
  assert.equal(h.btn().dataset.state,'running');                       // pausing stays possible
  h.context.connected=false;
  h.state({...base,automation_paused:false});
  assert.equal(h.btn().dataset.state,'offline');assert.equal(h.label(),'Offline');
  h.context.pauseTap();
  assert.deepEqual(h.sent,[]);assert.match(h.toasts[0][0],/Offline/);
});

test('a pause tap sends the explicit command once, shows it as pending and clears on confirmation',()=>{
  const h=pauseHarness(),running={started:true,game_running:true,automation_paused:false,action_lock:{locked:false}};
  h.state(running);
  h.context.pauseTap();h.context.pauseTap();                           // double tap
  assert.deepEqual(h.sent,['automation_pause']);                       // never a toggle, never twice
  assert.equal(h.btn().dataset.pending,'1');assert.match(h.label(),/Pausing/);
  h.state(running);                                                    // a state pushed before the bot handled it
  assert.equal(h.btn().dataset.pending,'1');
  h.state({...running,automation_paused:true});
  assert.equal(h.btn().dataset.pending,undefined);assert.equal(h.label(),'Resume');
  h.context.pauseTap();
  assert.deepEqual(h.sent,['automation_pause','automation_resume']);
  assert.match(h.label(),/Resuming/);
  assert.equal(h.toasts.length,0);
});

test('feature switches carry on/off classes, the label as accessible name and aria-checked',()=>{
  const h=pauseHarness();
  h.context.updateButtons({star_catcher:{enabled:false},smart_craft:{enabled:true}});
  assert.equal(h.elements.get('btn-stars').classList.contains('off'),true);
  assert.equal(h.elements.get('btn-stars')['aria-checked'],'false');
  assert.equal(h.elements.get('btn-smart-craft').textContent,'Smart Craft');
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
  context.updateWorkflows({workflows:[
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

test('a manual Run click on the queue reads "manual run" and keeps the row queued',()=>{
  const {elements,context}=workflowHarness();
  const base={step_count:3,interval_s:60,next_remaining:0,enabled:false,inactive:true};
  context.updateWorkflows({workflows:[
    {...base,slug:'arch_read',name:'Archaeology: read stats',
     trigger_source:'dashboard',
     trigger_pending:{source:'dashboard',priority:'normal',manual:true,age_s:5,attempts:1,last:'busy'}},
    {...base,slug:'bomb_spend_cherry',name:'Spend Cherry',trigger_source:'dashboard',
     trigger_last_wait_s:2.4,trigger_last_outcome:'ran (ok)',trigger_last_ts:Date.now()/1000-5},
  ]});
  const html=elements.get('wf-rows').innerHTML;
  assert.match(html,/manual run · waiting 5s \(1x busy\)/);
  assert.match(html,/Pending: manual click/);
  assert.match(html,/>queued</);
  assert.match(html,/manual run · waited 2s/);
  assert.ok(!html.includes('on trigger: dashboard'));
});

test('watch workflows show a schedule in the Watchers section, not a countdown',()=>{
  const {elements,context}=workflowHarness();
  const now=Date.now()/1000;
  const list=[
    {slug:'auto_prestige',name:'Auto-Prestige',triggers:[{every_s:60},{watcher:'prestige_level'}],enabled:true,interval_s:60,next_remaining:42,
     last_hit_ts:now-720,last_hit:'prestige due',hits_today:3,run_count:50,last_status:'ok',step_count:2},
    {slug:'floor_manager',name:'Floors',triggers:[{watcher:'exp_buff'}],enabled:false,interval_s:0,step_count:2},
    {slug:'craft_and_buy',name:'Craft and Buy',triggers:[{every_s:300}],enabled:true,interval_s:300,next_remaining:42,step_count:9},
    {slug:'arch_read',name:'Archaeology',triggers:[],enabled:true,inactive:true,interval_s:0,step_count:3},
    {slug:'helper',name:'Helper on demand',triggers:[],enabled:true,interval_s:0,step_count:2},
  ];
  context.updateWorkflows({workflows:list});
  const watch=elements.get('watch-rows').innerHTML, wf=elements.get('wf-rows').innerHTML;
  assert.equal(elements.get('card-watch').style.display,'');
  assert.match(watch,/watching every 60 s · last hit 72[01]s ago · 3 today/);   // Date.now may tick a second
  assert.match(watch,/Last hit: prestige due/);
  assert.match(watch,/Floors[\s\S]*>off</);
  assert.ok(!watch.includes('wf-eta"'));               // no countdown in the Watchers section
  assert.ok(!wf.includes('Auto-Prestige'));
  assert.ok(!wf.includes('Archaeology'));
  assert.match(wf,/Helper on demand[\s\S]*on demand/);
  assert.match(wf,/Craft and Buy[\s\S]*42s/);
  context.updateWorkflows({workflows:list.map(w=>w.slug==='auto_prestige'||w.slug==='floor_manager'?{...w,inactive:true}:w)});
  assert.equal(elements.get('card-watch').style.display,'none');
  assert.ok(!elements.get('wf-rows').innerHTML.includes('Auto-Prestige'));
  assert.match(elements.get('wf-rows').innerHTML,/on demand/);
});

test('stars tile tooltip lists each watcher with last hit, hits per hour and last error',()=>{
  const h=harness(),now=Date.now()/1000;
  h.status({star_catcher:{enabled:true,taps:3,skipped:1,status:'watching',interval_s:0.43,watchers:[
    {name:'grainbow',last_hit_ts:now-30,hits_per_hour:4,last_error:''},
    {name:'drone_pause',last_hit_ts:0,hits_per_hour:0,last_error:'KeyError: x',last_error_ts:now-5}]}});
  const title=h.elements.get('s-stars').title;
  assert.match(title,/Watchers:\ngrainbow: last hit 3[01]s ago · 4\/h/);
  assert.match(title,/drone_pause: no hit yet · 0\/h · error [56]s ago: KeyError: x/);
  h.status({star_catcher:{enabled:true,status:'watching'}});
  assert.ok(!h.elements.get('s-stars').title.includes('Watchers'));
});
