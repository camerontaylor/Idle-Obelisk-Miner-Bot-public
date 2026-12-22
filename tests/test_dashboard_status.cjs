const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const {spawnSync}=require('node:child_process');
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtSec = s => {
  s=Math.max(0,Math.round(s));
  const two=n=>String(n).padStart(2,'0');
  if(s>=86400)return `${Math.floor(s/86400)}d${two(Math.floor(s/3600)%24)}h`;
  if(s>=3600)return `${Math.floor(s/3600)}h${two(Math.floor(s/60)%60)}m`;
  return `${Math.floor(s/60)}m${two(s%60)}s`;
};
function harness(){
  const elements=new Map();
  function element(){const classes=new Set();
    return {textContent:'',style:{},dataset:{},title:'',writes:0,
    classList:{add(n){classes.add(n);},toggle(n,on){on===undefined?(classes.has(n)?classes.delete(n):classes.add(n)):(on?classes.add(n):classes.delete(n));},contains(n){return classes.has(n);}},setAttribute(k,v){this[k]=v;},
    querySelector(s){return this.nodes?.[s]||null;},
    set innerHTML(v){this.writes++;this.lastHtml=v;this.nodes={'.scan-time':element(),'.scan-fill':element()};}};}
  const context=vm.createContext({fmtSec,esc,jsArg:v=>esc(JSON.stringify(String(v))),
    document:{getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id);}}});
  vm.runInContext(readFileSync(join(__dirname,'../web/static/js/dashboard-status.js'),'utf8'),context);
  return {elements,context,status:data=>context.updateStatus(data),
    watchers:data=>context.updateWatcherList(data),
    update:(data,options)=>context.updateScanCountdown('timer',data,options)};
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
  assert.equal(level.textContent,'last detection '+fmtSec(8)+' ago');  // no countdown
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
  assert.match(chip.textContent,/Fallback: capture pull, input adb \(5m00s\)/);
  assert.match(chip.title,/Reason: gRPC capture gave up \(decode\)/);
  h.status({backend:{...be,capture_actual:'grpc',input_actual:'grpc',warn:false,degraded_s:null}});
  assert.equal(chip.hidden,true);
});

function pauseHarness(){
  const elements=new Map(),sent=[],toasts=[];
  function element(){const classes=new Set(),parts={'.pause-label':{textContent:''},'.pause-sub':{textContent:''}};
    return {textContent:'',dataset:{},setAttribute(k,v){this[k]=v;},querySelector:s=>parts[s]||null,
      classList:{toggle(n,on){on?classes.add(n):classes.delete(n);},contains:n=>classes.has(n)}};}
  const context=vm.createContext({offline:false,socket:{connected:true},botState:{},cmd:c=>sent.push(c),showToast:(m,e)=>toasts.push([m,!!e]),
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
  assert.match(h.elements.get('home-runtime').textContent,/^Now: Craft All · /);
  assert.match(h.context.document.title,/WebUI \u{1F7E2}/u);
  h.state({...base,automation_paused:true,action_lock:{locked:true}});
  assert.equal(h.btn().dataset.state,'pausing');assert.match(h.label(),/Pausing/);
  assert.match(h.elements.get('home-runtime').textContent,/^Now: Paused \(finishing Craft All\) · runs continue after resume · /);
  h.state({...base,workflows:[],automation_paused:true,action_lock:{locked:false}});
  assert.equal(h.btn().dataset.state,'paused');assert.equal(h.label(),'Resume');
  assert.equal(h.context.document.body.dataset.run,'paused');
  assert.equal(h.elements.get('run-state').dataset.state,'paused');
  assert.match(h.context.document.title,/WebUI \u{1F7E1}/u);
  h.state({...base,workflows:[],game_running:false,automation_paused:false,action_lock:{locked:false}});
  assert.equal(h.elements.get('hero-title').textContent,'Game not running');
  assert.equal(h.btn().dataset.state,'running');                       // pausing stays possible
  h.context.offline=true;
  h.state({...base,automation_paused:false});
  assert.equal(h.btn().dataset.state,'offline');assert.equal(h.label(),'Offline');
  assert.equal(h.elements.get('home-runtime').textContent,'No connection to the bot');
  assert.equal(h.elements.get('home-runtime').classList.contains('has-warning'),false);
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

test('a pause tap works while reconnecting and reports a connection that fails',()=>{
  const running={started:true,game_running:true,automation_paused:false,action_lock:{locked:false}};
  let h=pauseHarness();
  h.context.socket.connected=false;
  h.state(running);
  assert.equal(h.label(),'Pause');                                    // normal look, no Offline
  h.context.pauseTap();
  assert.deepEqual(h.sent,['automation_pause']);
  assert.match(h.btn().querySelector('.pause-sub').textContent,/Connecting/);
  h.context.pauseCommandSent();
  assert.match(h.btn().querySelector('.pause-sub').textContent,/Sent/);
  h.context.offline=true;
  h.state(running);
  assert.match(h.toasts[0][0],/Connection lost before the bot confirmed the pause/);
  assert.equal(h.btn().dataset.pending,undefined);assert.equal(h.label(),'Offline');
  h=pauseHarness();
  h.context.socket.connected=false;
  h.state(running);h.context.pauseTap();
  h.context.offline=true;h.state(running);
  h.context.offline=false;h.state(running);h.context.pauseTap();
  h.context.pauseCommandDropped();
  assert.equal(h.btn().dataset.pending,undefined);assert.equal(h.label(),'Pause');
  assert.equal(h.toasts.length,0);                                    // dashboard-core.js reports it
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
  const context=vm.createContext({fmtSec,
    esc,jsArg:v=>esc(JSON.stringify(String(v))),
    document:{getElementById(id){if(!elements.has(id))elements.set(id,{style:{},innerHTML:''});return elements.get(id);}}});
  vm.runInContext(readFileSync(join(__dirname,'../web/static/js/dashboard-status.js'),'utf8'),context);
  return {elements,context};
}

test('Home runtime line shows what runs now, the next scheduled run and warnings',()=>{
  const h=harness(),now=Date.now()/1000;
  h.status({started:true,game_running:true,action_lock:{locked:false},frame_age_s:0.4,
    workflows:[{slug:'craft',name:'Craft All',running:false,enabled:true,inactive:false,
      triggers:[{every_s:60}],next_remaining:120,next_due_ts:now+120}],
    smart_craft:{enabled:true,next_check_remaining:300}});
  let el=h.elements.get('home-runtime');
  assert.equal(el.textContent,'Now: idle · Next: Craft All in 2m00s');
  assert.equal(el.classList.contains('has-warning'),false);
  h.status({started:true,game_running:true,action_lock:{locked:false},frame_age_s:12,
    workflows:[{slug:'craft',name:'Craft All',running:false,enabled:true,inactive:false,
      triggers:[{every_s:60}],next_remaining:120,next_due_ts:now+120}],
    backend:{capture_configured:'grpc',capture_actual:'pull',input_configured:'grpc',
      input_actual:'adb',degraded_s:300,warn:true,reason:'gRPC capture gave up (decode)'}});
  el=h.elements.get('home-runtime');
  assert.match(el.textContent,/Now: idle · Next: Craft All in 2m00s · Warning: fallback capture pull, input adb; no new frame for 12 s/);
  assert.equal(el.classList.contains('has-warning'),true);
  assert.match(el.title,/Reason: gRPC capture gave up/);
  h.status({started:true,game_running:true,automation_paused:true,action_lock:{locked:true},frame_age_s:null,
    workflows:[{slug:'craft',name:'Craft All',running:true,enabled:true,triggers:[{every_s:60}]}]});
  el=h.elements.get('home-runtime');
  assert.equal(el.textContent,'Now: Paused (finishing Craft All) · runs continue after resume' +
    ' · Warning: no new frame yet');
  assert.ok(!el.textContent.includes('\n'));
  h.status({started:true,game_running:true,automation_paused:true,action_lock:{locked:false},frame_age_s:0.4,
    workflows:[{slug:'craft',name:'Craft All',running:false,enabled:true,inactive:false,
      triggers:[{every_s:60}],next_remaining:120,next_due_ts:now+120}]});
  el=h.elements.get('home-runtime');
  assert.equal(el.textContent,'Now: Paused · runs continue after resume');
  h.context.offline=true;
  h.status({started:true,game_running:true});
  el=h.elements.get('home-runtime');
  assert.equal(el.textContent,'No connection to the bot');
  assert.equal(el.classList.contains('has-warning'),false);
  assert.equal(el.title,'');
  h.context.offline=false;
  h.status({started:false,error:'emulator restarting'});
  assert.equal(el.textContent,'emulator restarting');
  h.status({started:false});
  assert.equal(el.textContent,'Waiting for the bot');
});

test('Home runtime shows a queued inactive helper before its inactive or enabled guard',()=>{
  const h=harness(),now=Date.now()/1000;
  h.status({started:true,game_running:true,action_lock:{locked:false},frame_age_s:0.4,
    workflows:[
      {slug:'helper',name:'Called Helper',running:false,enabled:false,inactive:true,
        triggers:[],trigger_pending:{source:'dashboard',age_s:3}},
      {slug:'later',name:'Later',running:false,enabled:true,inactive:false,
        triggers:[{every_s:60}],next_remaining:300,next_due_ts:now+300},
    ]});
  assert.match(h.elements.get('home-runtime').textContent,/Next: Called Helper \(queued\)/);
});

test('status markup replacement restores focus to the control with the same command key',()=>{
  const focused=[]; let active=null, html='', controls=[];
  const make=key=>{
    const el={key,getAttribute(name){return name==='data-command'?key:null;},
      focus(options){this.options=options;active=this;focused.push({key,options});}};
    return el;
  };
  const old=make('wf_auto:freebies');
  controls=[old]; active=old;
  const root={
    get innerHTML(){return html;},
    set innerHTML(value){
      html=String(value);
      const m=html.match(/data-command="([^"]+)"/);
      controls=[make(m?m[1]:'other')];
    },
    contains(el){return el===old||controls.includes(el);},
    querySelectorAll(){return controls;},
  };
  const context=vm.createContext({fmtSec,esc,jsArg:v=>esc(JSON.stringify(String(v))),
    document:{get activeElement(){return active;},getElementById(){return null;}}});
  vm.runInContext(readFileSync(join(__dirname,'../web/static/js/dashboard-status.js'),'utf8'),context);
  context.setStatusMarkup(root,'<button data-command="wf_auto:freebies">Freebies</button>');
  assert.equal(controls.length,1);
  assert.equal(active.key,'wf_auto:freebies');
  assert.notEqual(active,old);
  assert.equal(focused.at(-1).key,'wf_auto:freebies');
  assert.equal(focused.at(-1).options.preventScroll,true);
  assert.equal(root.querySelectorAll().length,1);
});

test('workflow rows show server trigger_text, next timer, hit result and running/queued state',()=>{
  const {elements,context}=workflowHarness();
  const now=Date.now()/1000;
  context.updateWorkflows({workflows:[
    {slug:'disabled_one',name:'Disabled One',trigger_text:'every 2 min',
     triggers:[{every_s:120}],enabled:false},
    {slug:'freebies',name:'Freebies',trigger_text:'when the freebie gauge is nearly full, or every 3 h',
     triggers:[{watcher:'freebie_gauge'},{every_s:10800}],enabled:true,interval_s:10800,
     next_remaining:132,last_hit_ts:now-720,last_hit:'claimed 3',hits_today:6,run_count:20,last_status:'ok'},
    {slug:'running_one',name:'Running One',trigger_text:'when a crate is visible',
     triggers:[{watcher:'founders_crate'}],enabled:true,running:true,step_count:2},
    {slug:'queued_one',name:'Queued One',trigger_text:'when a notice is visible',
     triggers:[{watcher:'notice_visible'}],enabled:true,
     trigger_pending:{source:'dashboard',priority:'normal',manual:true,age_s:7,attempts:2,last:'busy'}},
  ]});
  const html=elements.get('wf-rows').innerHTML;
  assert.match(html,/Freebies/);
  assert.match(html,/when the freebie gauge is nearly full, or every 3 h · next in 2m12s/);
  assert.match(html,/last: claimed 3, 12 min ago · 6 today/);
  assert.match(html,/Running One[\s\S]*?<span class="wf-state running">running<\/span>/);
  assert.match(html,/Queued One[\s\S]*?<span class="wf-state queued">queued<\/span>/);
  assert.match(html,/Queued: manual run for 7 s \(2x busy\)/);
  assert.ok(html.includes('wf_auto:freebies'));
  assert.ok(html.includes('wf_run:freebies'));
  assert.ok(html.indexOf('Freebies')<html.indexOf('Running One'));
  assert.ok(html.indexOf('Running One')<html.indexOf('Queued One'));
  assert.ok(html.indexOf('Queued One')<html.indexOf('Disabled One'));
});

test('the unified list joins Stars and Smart Craft, sorts active rows first and folds no-trigger or inactive rows under On demand',()=>{
  const {elements,context}=workflowHarness();
  const now=Date.now()/1000;
  const list=[
    {slug:'off_row',name:'Off Row',trigger_text:'every 5 min',triggers:[{every_s:300}],enabled:false},
    {slug:'free',name:'Freebie Worker',trigger_text:'when the gauge is full',triggers:[{watcher:'freebie_gauge'}],enabled:true},
    {slug:'helper_used',name:'Called Helper',trigger_text:'when stars appear',triggers:[{watcher:'exp_buff'}],enabled:true},
    {slug:'queued_row',name:'Queued Row',trigger_text:'when a notice is visible',triggers:[{watcher:'notice_visible'}],enabled:true,
      trigger_pending:{source:'watcher notice_visible',priority:'normal',age_s:2}},
    {slug:'running_row',name:'Running Row',trigger_text:'when a star buff starts',triggers:[{watcher:'star_buff_start'}],enabled:true,running:true},
    {slug:'no_triggers',name:'On Demand Row',trigger_text:'on demand',triggers:[],enabled:false},
    {slug:'off_inactive',name:'Inactive Row',trigger_text:'every 1 min',triggers:[{every_s:60}],inactive:true,enabled:true},
  ];
  context.updateWorkflows({workflows:list,star_catcher:{enabled:true,hits_today:212,last_hit_ts:now-40,taps:500,skipped:1,status:'watching'},
    smart_craft:{enabled:false,interval_s:600,last_hit_ts:now-120,status:'ok: crafted 3',hits_today:4,crafted:10,bought:2}});
  const active=elements.get('wf-rows').innerHTML;
  assert.match(active,/Running Row/);
  assert.match(active,/Queued Row/);
  assert.match(active,/Freebie Worker/);
  assert.match(active,/Called Helper/);                                // a helper with triggers stays in the main list
  assert.ok(!active.includes('On Demand Row'));
  assert.ok(!active.includes('Inactive Row'));
  assert.ok(active.indexOf('Freebie Worker')<active.indexOf('Called Helper'));
  assert.ok(active.indexOf('Called Helper')<active.indexOf('Queued Row'));
  assert.ok(active.indexOf('Queued Row')<active.indexOf('Running Row'));
  assert.ok(active.indexOf('Running Row')<active.indexOf('Stars'));
  assert.ok(active.indexOf('Stars')<active.indexOf('Off Row'));
  assert.ok(active.indexOf('Off Row')<active.indexOf('Smart Craft'));
  assert.match(active,/Stars[\s\S]*on every frame[\s\S]*last tap 40 s ago · 212 today/);
  assert.match(active,/Smart Craft[\s\S]*every 10 min[\s\S]*last: ok: crafted 3, 2 min ago · 4 today/);
  assert.match(active,/star_catcher_toggle/);
  assert.match(active,/smart_craft_toggle/);
  assert.match(active,/aria-checked="true"/);                          // Stars on
  assert.match(active,/aria-checked="false"/);                         // Smart Craft off
  const demand=elements.get('wf-demand');
  assert.equal(demand.hidden,false);
  assert.equal(elements.get('wf-demand-count').textContent,'On demand (2)');
  const folded=elements.get('wf-demand-rows').innerHTML;
  assert.match(folded,/On Demand Row[\s\S]*on demand/);
  assert.match(folded,/Inactive Row[\s\S]*inactive · every 1 min/);
  assert.ok(!folded.includes('wf_auto:no_triggers'));                  // no switch without triggers
  assert.ok(!folded.includes('wf_auto:off_inactive'));                 // no switch on an inactive row
  context.updateWorkflows({workflows:[list[0]],star_catcher:{enabled:false},smart_craft:{enabled:false}});
  assert.equal(elements.get('wf-demand').hidden,true);
});

function workflowPointerHarness(){
  let now=1000000, nextTimer=1;
  const timers=new Map(), elements=new Map(), listeners=new Map(), winListeners=new Map();
  let viewCb=null;
  function element(id){
    let html='';
    return {id,dataset:{},style:{},hidden:false,textContent:'',writes:0,
      get innerHTML(){return html;},
      set innerHTML(v){html=String(v);this.writes++;},
      querySelector(){return null;},
      setAttribute(){},
      classList:{add(){},remove(){},toggle(){},contains(){return false;}}};
  }
  const context=vm.createContext({fmtSec,esc,jsArg:v=>esc(JSON.stringify(String(v))),
    Date:{now:()=>now},
    setTimeout(fn,ms){const id=nextTimer++;timers.set(id,{fn,at:now+Math.max(0,Number(ms)||0)});return id;},
    clearTimeout(id){timers.delete(id);},
    document:{title:'',body:{dataset:{}},hidden:false,visibilityState:'visible',
      getElementById(id){if(!elements.has(id))elements.set(id,element(id));return elements.get(id);},
      addEventListener(name,fn){(listeners.get(name)||listeners.set(name,[]).get(name)).push(fn);}},
    window:{addEventListener(name,fn){(winListeners.get(name)||winListeners.set(name,[]).get(name)).push(fn);}},
    onViewChange(cb){viewCb=cb;}});
  vm.runInContext(readFileSync(join(__dirname,'../web/static/js/dashboard-status.js'),'utf8'),context);
  const fire=(name,event)=>{for(const fn of listeners.get(name)||[])fn(event);};
  const windowFire=(name,event)=>{for(const fn of winListeners.get(name)||[])fn(event);};
  function advance(ms){
    now+=ms;
    let ran=true;
    while(ran){
      ran=false;
      for(const [id,t] of [...timers]) if(t.at<=now){timers.delete(id);t.fn();ran=true;}
    }
  }
  return {elements,context,fire,windowFire,
    setHidden(hidden){context.document.hidden=hidden;context.document.visibilityState=hidden?'hidden':'visible';},
    advance,view:name=>viewCb&&viewCb(name),now:()=>now};
}

test('workflow list holds the touched row while state arrives and renders the newest state after the 400 ms hold',()=>{
  const h=workflowPointerHarness();
  const list=[
    {slug:'auto_prestige',name:'Auto Prestige',trigger_text:'every 5 min',triggers:[{every_s:300}],enabled:false},
    {slug:'lootbugs',name:'Lootbug Auto',trigger_text:'when a Lootbug is visible',
     triggers:[{watcher:'lootbug_visible'}],enabled:false},
  ];
  const features={star_catcher:{enabled:false},smart_craft:{enabled:false}};
  h.context.updateWorkflows({workflows:list,...features});
  const rows=h.elements.get('wf-rows'), first=rows.innerHTML;
  assert.equal(rows.writes,1);
  assert.ok(first.indexOf('Auto Prestige')<first.indexOf('Lootbug Auto'));
  assert.ok(first.includes('wf_auto:lootbugs'));
  const target={closest:sel=>sel==='#wf-rows'?{}:null};
  h.fire('pointerdown',{target,pointerId:1});
  const changed=list.map(wf=>wf.slug==='auto_prestige'?{...wf,running:true}:wf);
  h.context.updateWorkflows({workflows:changed,...features});
  assert.equal(rows.writes,1, 'no DOM replacement while the finger is down');
  assert.equal(rows.innerHTML,first);
  assert.ok(rows.innerHTML.includes('wf_auto:lootbugs'), 'the command under the finger does not move');
  h.fire('pointerup',{target,pointerId:1});
  h.advance(390);
  assert.equal(rows.writes,1, 'Hold keeps the rows still after the finger lifts');
  h.advance(20);
  assert.equal(rows.writes,2, 'The newest state renders once after the hold');
  assert.match(rows.innerHTML,/Auto Prestige[\s\S]*?<span class="wf-state running">running<\/span>/);
  assert.ok(rows.innerHTML.indexOf('Auto Prestige')<rows.innerHTML.indexOf('Lootbug Auto'));
});

test('workflow list hold tracks only list pointers and ends after the last one lifts',()=>{
  const h=workflowPointerHarness();
  const features={star_catcher:{enabled:false},smart_craft:{enabled:false}};
  const list=[
    {slug:'auto_prestige',name:'Auto Prestige',trigger_text:'every 5 min',triggers:[{every_s:300}],enabled:false},
    {slug:'lootbugs',name:'Lootbug Auto',trigger_text:'when a Lootbug is visible',
     triggers:[{watcher:'lootbug_visible'}],enabled:false},
  ];
  h.context.updateWorkflows({workflows:list,...features});
  const rows=h.elements.get('wf-rows'), before=rows.writes;
  const changed=list.map(wf=>wf.slug==='auto_prestige'?{...wf,running:true}:wf);
  const listTarget={closest:sel=>sel==='#wf-rows'?{}:null};
  const otherTarget={closest:()=>null};
  h.fire('pointerdown',{target:listTarget,pointerId:1});
  h.fire('pointerdown',{target:otherTarget,pointerId:2});
  h.context.updateWorkflows({workflows:changed,...features});
  h.fire('pointerup',{target:otherTarget,pointerId:2});
  h.advance(500);
  assert.equal(rows.writes,before,'an unrelated finger does not release the list hold');
  h.fire('pointerdown',{target:listTarget,pointerId:3});
  h.fire('pointerup',{target:listTarget,pointerId:1});
  h.advance(500);
  assert.equal(rows.writes,before,'one list finger lifting leaves the other finger holding');
  h.fire('pointerup',{target:listTarget,pointerId:3});
  h.advance(390);
  assert.equal(rows.writes,before,'the hold lasts 400 ms after the last list pointer lifts');
  h.advance(20);
  assert.equal(rows.writes,before+1,'the newest state renders after the last pointer releases');
});

test('pointercancel from a scrolling finger releases the workflow list hold',()=>{
  const h=workflowPointerHarness();
  const features={star_catcher:{enabled:false},smart_craft:{enabled:false}};
  const list=[{slug:'alpha',name:'Alpha',trigger_text:'every 1 min',triggers:[{every_s:60}],enabled:false}];
  h.context.updateWorkflows({workflows:list,...features});
  const rows=h.elements.get('wf-rows'), before=rows.writes;
  const listTarget={closest:sel=>sel==='#wf-rows'?{}:null};
  h.fire('pointerdown',{target:listTarget,pointerId:1});
  h.context.updateWorkflows({workflows:[{...list[0],running:true}],...features});
  h.fire('pointercancel',{target:{closest:()=>null},pointerId:1});
  h.advance(390);
  assert.equal(rows.writes,before);
  h.advance(20);
  assert.equal(rows.writes,before+1);
});

test('a lost pointerup is cleared by the 10 s event-free watchdog',()=>{
  const h=workflowPointerHarness();
  const features={star_catcher:{enabled:false},smart_craft:{enabled:false}};
  const list=[{slug:'alpha',name:'Alpha',trigger_text:'every 1 min',triggers:[{every_s:60}],enabled:false}];
  h.context.updateWorkflows({workflows:list,...features});
  const rows=h.elements.get('wf-rows'), before=rows.writes;
  const listTarget={closest:sel=>sel==='#wf-rows'?{}:null};
  h.fire('pointerdown',{target:listTarget,pointerId:1});
  h.context.updateWorkflows({workflows:[{...list[0],running:true}],...features});
  h.advance(9000);
  h.fire('pointermove',{pointerId:1});
  h.advance(9000);
  assert.equal(rows.writes,before,'a pointer event restarts the 10 s watchdog');
  h.advance(1000);
  assert.equal(rows.writes,before+1,'10 s without pointer events releases the hold');
  h.fire('pointerup',{target:listTarget,pointerId:1});
  assert.equal(rows.writes,before+1,'the late pointerup is ignored after the watchdog reset');
});

test('page hidden, window blur and tab change clear stuck workflow list pointers',()=>{
  for(const trigger of ['hidden','blur','view']){
    const h=workflowPointerHarness();
    const features={star_catcher:{enabled:false},smart_craft:{enabled:false}};
    const list=[{slug:'alpha',name:'Alpha',trigger_text:'every 1 min',triggers:[{every_s:60}],enabled:false}];
    h.context.updateWorkflows({workflows:list,...features});
    const rows=h.elements.get('wf-rows'), before=rows.writes;
    const listTarget={closest:sel=>sel==='#wf-rows'?{}:null};
    h.fire('pointerdown',{target:listTarget,pointerId:1});
    h.context.updateWorkflows({workflows:[{...list[0],running:true}],...features});
    if(trigger==='hidden'){
      h.setHidden(true);
      h.fire('visibilitychange',{});
    }else if(trigger==='blur'){
      h.windowFire('blur',{});
    }else{
      h.view('home');
    }
    assert.equal(rows.writes,before+1,trigger+' clears the hold and renders immediately');
    h.fire('pointerup',{target:listTarget,pointerId:1});
    assert.equal(rows.writes,before+1);
  }
});

test('workflow list order is snapshotted until the view opens or row membership changes',()=>{
  const h=workflowPointerHarness();
  const features={star_catcher:{enabled:false},smart_craft:{enabled:false}};
  const make=(alpha,beta)=>[
    {slug:'alpha',name:'Alpha',trigger_text:'every 1 min',triggers:[{every_s:60}],enabled:alpha},
    {slug:'beta',name:'Beta',trigger_text:'every 1 min',triggers:[{every_s:60}],enabled:beta},
  ];
  h.context.updateWorkflows({workflows:make(true,false),...features});
  const rows=h.elements.get('wf-rows');
  const moved=rows.innerHTML;
  assert.ok(moved.indexOf('Alpha')<moved.indexOf('Beta'));
  h.context.updateWorkflows({workflows:make(false,true),...features});
  assert.ok(rows.innerHTML.indexOf('Alpha')<rows.innerHTML.indexOf('Beta'),
    'toggling on/off does not reorder the rows');
  h.view('workflows');
  const reopened=rows.innerHTML;
  assert.ok(reopened.indexOf('Beta')<reopened.indexOf('Alpha'), 'opening the view re-snapshots the order');
  const withNew=[...make(false,true),
    {slug:'gamma',name:'Gamma',trigger_text:'every 1 min',triggers:[{every_s:60}],enabled:true}];
  h.context.updateWorkflows({workflows:withNew,...features});
  assert.ok(rows.innerHTML.indexOf('Beta')<rows.innerHTML.indexOf('Gamma'),
    'changing row membership re-snapshots the order');
  assert.ok(rows.innerHTML.indexOf('Gamma')<rows.innerHTML.indexOf('Alpha'));
  const before=rows.writes;
  h.fire('pointerdown',{target:{closest:()=>null}});
  h.context.updateWorkflows({workflows:withNew,...features});
  assert.equal(rows.writes,before, 'unchanged markup is not rewritten');
});

function pythonRunner(){
  const root=join(__dirname,'..');
  const candidates=process.env.PYTHON?[[process.env.PYTHON]]
    :(process.platform==='win32'
      ?[[join(root,'.venv','Scripts','python.exe')],['python'],['py','-3']]
      :[[join(root,'.venv','bin','python')],['python3'],['python']]);
  const env={...process.env,OBELISK_NO_DEVICE:'1'};
  let last='';
  for(const cmd of candidates){
    const r=spawnSync(cmd[0],[...cmd.slice(1),'-c',
      'import config.config_workflows as c; print(len(c._DEFAULT_WORKFLOWS))'],
      {cwd:root,encoding:'utf8',env});
    if(r.status===0) return {cmd,env};
    last=`${cmd.join(' ')}: ${r.error?r.error.message:r.stderr}`;
  }
  throw new Error('No Python with the project dependencies for the dashboard status test:\n'+last);
}
function runPython(py,source){
  const r=spawnSync(py.cmd[0],[...py.cmd.slice(1),'-c',source],
    {cwd:join(__dirname,'..'),encoding:'utf8',env:py.env,maxBuffer:32*1024*1024});
  assert.equal(r.status,0,r.stderr||r.error);
  return r.stdout;
}

test('every shipped active triggered workflow, including craft_and_buy, renders in the main list',()=>{
  const py=pythonRunner();
  const rows=JSON.parse(runPython(py,`import json
from config.config_workflows import _DEFAULT_WORKFLOWS as W
from web import state_builder as sb
says = sb._watcher_says()
rows = []
for slug, wf in W.items():
    triggers = wf.get("triggers") or []
    rows.append({"slug": slug, "name": wf.get("name", slug), "triggers": triggers,
                 "trigger_text": sb._trigger_text(triggers, says),
                 "inactive": bool(wf.get("inactive")),
                 "enabled": bool(wf.get("enabled_default", False))})
print(json.dumps(rows))`));
  assert.ok(rows.length>=30);
  const craft=rows.find(row=>row.slug==='craft_and_buy');
  assert.ok(craft && craft.triggers.length>0 && !craft.inactive);
  const {elements,context}=workflowHarness();
  context.updateWorkflows({workflows:rows,star_catcher:{enabled:false},smart_craft:{enabled:false}});
  const active=elements.get('wf-rows').innerHTML;
  const demand=elements.get('wf-demand-rows').innerHTML;
  const main=rows.filter(row=>!row.inactive && row.triggers.length>0);
  const folded=rows.filter(row=>row.inactive || row.triggers.length===0);
  for(const row of main){
    const command='wf_run:'+row.slug+'&quot;';
    assert.ok(active.includes(command),row.slug);
    assert.ok(!demand.includes(command),row.slug);
  }
  assert.ok(active.includes('wf_run:craft_and_buy&quot;'));
  for(const row of folded){
    const command='wf_run:'+row.slug+'&quot;';
    assert.ok(!active.includes(command),row.slug);
    assert.ok(demand.includes(command),row.slug);
  }
});

test('workflow, feature and watcher text is escaped before reaching HTML',()=>{
  const {elements,context}=workflowHarness(),h=harness(),now=Date.now()/1000;
  const evil='<img src=x onerror=alert(1)>';
  context.updateWorkflows({workflows:[
    {slug:'evil"',name:'Name '+evil,description:'Desc '+evil,
     trigger_text:'when '+evil,triggers:[{watcher:'x'}],enabled:true,
     last_hit_ts:now-5,last_hit:'hit '+evil,hits_today:1},
  ],star_catcher:{enabled:true,hits_today:1,last_hit_ts:now-5,status:evil},
    smart_craft:{enabled:true,interval_s:60,next_check_remaining:30,last_hit_ts:now-50,
      status:evil,hits_today:2,crafted:1,bought:1}});
  for(const html of [elements.get('wf-rows').innerHTML,elements.get('wf-demand-rows').innerHTML]){
    assert.ok(!html.includes('<img'));
    assert.ok(!html.includes('<script'));
    assert.ok(!/<img[^>]*onerror/i.test(html));
  }
  const active=elements.get('wf-rows').innerHTML;
  assert.match(active,/Name &lt;img src=x onerror=alert\(1\)&gt;/);
  assert.match(active,/when &lt;img src=x onerror=alert\(1\)&gt;/);
  assert.match(active,/last: hit &lt;img src=x onerror=alert\(1\)&gt;/);
  assert.match(active,/Desc &lt;img src=x onerror=alert\(1\)&gt;/);
  h.watchers({star_catcher:{watchers:[{name:'w'+evil,every_s:0,says:'s'+evil,
    last_hit_ts:now-5,last_hit:'h'+evil,hits_per_hour:1,errors:1,last_error:'e'+evil,
    last_error_ts:now-3,last_cost_ms:0.2,max_cost_ms:1.4,runs:2,hits:1}]}});
  const watchers=h.elements.get('watcher-rows').lastHtml;
  assert.ok(!watchers.includes('<img'));
  assert.match(watchers,/w&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.match(watchers,/s&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.match(watchers,/e&lt;img src=x onerror=alert\(1\)&gt;/);
});

test('More watchers list shows last hit, age, cost and errors',()=>{
  const h=harness(),now=Date.now()/1000;
  h.watchers({star_catcher:{watchers:[
    {name:'stars',every_s:0,says:'taps moving stars',runs:10,hits:3,hits_per_hour:4,errors:1,
     slow:2,last_hit_ts:now-30,last_hit:'caught star',last_error_ts:now-5,last_error:'KeyError: x',
     last_cost_ms:0.2,max_cost_ms:1.4},
    {name:'notice_visible',every_s:30,says:'a notice is visible',runs:2,hits:0,hits_per_hour:0,
     errors:0,last_cost_ms:12.5,max_cost_ms:12.5},
  ]}});
  const html=h.elements.get('watcher-rows').lastHtml;
  assert.match(html,/stars[\s\S]*every frame/);
  assert.match(html,/last hit 30 s ago · last: caught star · 4\/h/);
  assert.match(html,/cost: 0.2 ms \(max 1.4 ms\) · errors: 1/);
  assert.match(html,/error 5 s ago: KeyError: x/);
  assert.match(html,/notice_visible[\s\S]*every 30 s/);
  assert.match(html,/no hit yet · 0\/h/);
  assert.match(html,/cost: 12.5 ms · errors: 0/);
});
