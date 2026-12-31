const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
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
  const context=vm.createContext({icon:name=>`<i-${name}></i-${name}>`,fmtSec,esc,jsArg:v=>esc(JSON.stringify(String(v))),
    document:{getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id);}}});
  for(const file of ['format','status']) vm.runInContext(readFileSync(join(__dirname,`../web/static/js/dashboard-${file}.js`),'utf8'),context);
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
  const context=vm.createContext({icon:name=>`<i-${name}></i-${name}>`,offline:false,socket:{connected:true},botState:{},cmd:c=>sent.push(c),showToast:(m,e)=>toasts.push([m,!!e]),
    document:{title:'IOM:Bot - WebUI',body:{dataset:{}},getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id);}}});
  for(const file of ['format','status']) vm.runInContext(readFileSync(join(__dirname,`../web/static/js/dashboard-${file}.js`),'utf8'),context);
  const btn=id=>elements.get(id||'btn-pause');
  const label=id=>btn(id).querySelector('.pause-label').textContent;
  const state=d=>{context.botState=d;context.updateRunState(d);};
  return {context,elements,sent,toasts,btn,label,state};
}

test('run state and pause button: running, pausing while an action runs, paused, game stopped, offline',()=>{
  const h=pauseHarness(),base={started:true,game_running:true,workflows:[{slug:'craft',name:'Craft All',running:true}]};
  h.state({...base,automation_paused:false,action_lock:{locked:true}});
  assert.equal(h.btn().dataset.state,'running');assert.equal(h.label(),'Pause');
  assert.equal(h.elements.get('run-state-text').textContent,'Running');
  assert.match(h.elements.get('home-runtime').textContent,/^Now: Craft All · /);
  assert.match(h.context.document.title,/WebUI \u{1F7E2}/u);
  h.state({...base,automation_paused:true,action_lock:{locked:true}});
  assert.equal(h.btn().dataset.state,'pausing');assert.match(h.label(),/Pausing/);
  assert.match(h.elements.get('home-runtime').textContent,/^Now: Paused \(finishing Craft All\) · runs continue after resume · /);
  h.state({...base,workflows:[],automation_paused:true,action_lock:{locked:false}});
  assert.equal(h.btn().dataset.state,'paused');assert.equal(h.label(),'Resume');
  h.state({...base,workflows:[],automation_paused:true,action_lock:{locked:false},pause:{auto_resume_in_s:740}});
  assert.match(h.elements.get('home-runtime').textContent,/^Now: Paused \u00B7 resumes by itself in 12 min/);
  assert.equal(h.context.document.body.dataset.run,'paused');
  assert.equal(h.elements.get('run-state').dataset.state,'paused');
  assert.match(h.context.document.title,/WebUI \u{1F7E1}/u);
  h.state({...base,workflows:[],game_running:false,automation_paused:false,action_lock:{locked:false}});
  assert.equal(h.elements.get('run-state-text').textContent,'Game not running');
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

test('the second tap of a double tap does not resume when the bot confirmed in between',()=>{
  const h=pauseHarness(),running={started:true,game_running:true,automation_paused:false,action_lock:{locked:false}};
  let now=50000;h.context.Date=class extends Date{static now(){return now;}};
  h.state(running);
  h.context.pausePress();h.state({...running,automation_paused:true});
  now+=150;h.context.pausePress();
  assert.deepEqual(h.sent,['automation_pause']);assert.equal(h.label(),'Resume');
  now+=700;h.context.pausePress();
  assert.deepEqual(h.sent,['automation_pause','automation_resume']);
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

test('Home runtime line shows what runs now, the next scheduled run and warnings',()=>{
  const h=harness(),now=Date.now()/1000;
  h.status({started:true,game_running:true,action_lock:{locked:false},frame_age_s:0.4,
    workflows:[{slug:'craft',name:'Craft All',running:false,enabled:true,
      triggers:[{every_s:60}],next_remaining:120,next_due_ts:now+120}],
  });
  let el=h.elements.get('home-runtime');
  assert.equal(el.textContent,'Now: idle · Next: Craft All in 2m00s');
  assert.equal(el.classList.contains('has-warning'),false);
  h.status({started:true,game_running:true,action_lock:{locked:false},frame_age_s:12,
    workflows:[{slug:'craft',name:'Craft All',running:false,enabled:true,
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
    workflows:[{slug:'craft',name:'Craft All',running:false,enabled:true,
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

test('Home runtime shows a queued helper before the enabled guard',()=>{
  const h=harness(),now=Date.now()/1000;
  h.status({started:true,game_running:true,action_lock:{locked:false},frame_age_s:0.4,
    workflows:[
      {slug:'helper',name:'Called Helper',running:false,enabled:false,
        triggers:[],trigger_pending:{source:'dashboard',age_s:3}},
      {slug:'later',name:'Later',running:false,enabled:true,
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
  const context=vm.createContext({icon:name=>`<i-${name}></i-${name}>`,fmtSec,esc,jsArg:v=>esc(JSON.stringify(String(v))),
    document:{get activeElement(){return active;},getElementById(){return null;}}});
  for(const file of ['format','status']) vm.runInContext(readFileSync(join(__dirname,`../web/static/js/dashboard-${file}.js`),'utf8'),context);
  context.setStatusMarkup(root,'<button data-command="wf_auto:freebies">Freebies</button>');
  assert.equal(controls.length,1);
  assert.equal(active.key,'wf_auto:freebies');
  assert.notEqual(active,old);
  assert.equal(focused.at(-1).key,'wf_auto:freebies');
  assert.equal(focused.at(-1).options.preventScroll,true);
  assert.equal(root.querySelectorAll().length,1);
});

test('the watchers list shows last hit, age, cost and errors',()=>{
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

test('watcher text is escaped before it reaches HTML',()=>{
  const h=harness(),now=Date.now()/1000,evil='<img src=x onerror=alert(1)>';
  h.watchers({star_catcher:{watchers:[{name:'w'+evil,every_s:0,says:'s'+evil,
    last_hit_ts:now-5,last_hit:'h'+evil,hits_per_hour:1,errors:1,last_error:'e'+evil,
    last_error_ts:now-3,last_cost_ms:0.2,max_cost_ms:1.4,runs:2,hits:1}]}});
  const html=h.elements.get('watcher-rows').lastHtml;
  assert.ok(!html.includes('<img'));
  for(const letter of 'wshe') assert.ok(html.includes(letter+'&lt;img src=x onerror=alert(1)&gt;'),letter);
});
