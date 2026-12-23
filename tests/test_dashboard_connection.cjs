// Run with: node --test tests/test_dashboard_connection.cjs
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

const source = readFileSync(join(__dirname, '../web/static/js/dashboard-core.js'), 'utf8');

function dashboard() {
  const handlers = {};
  const listeners = {};
  const elements = new Map();
  const timers = new Map(), toasts = [], sent = [], calls = [], windowListeners = {};
  let now = 1000000, nextTimer = 1;
  const socket = {
    connectCalls: 0, connected: false, active: true,
    emit(name, payload) { if (name === 'command') sent.push(payload.cmd); },
    disconnect() { calls.push('disconnect'); this.connected = false; },
    on(event, handler) { handlers[event] = handler; },
    connect() { this.connectCalls++; calls.push('connect'); if (this.onConnect) this.onConnect(); },
  };
  let options;
  const context = vm.createContext({
    io(config) { options = config; return socket; },
    document: {
      addEventListener(event, handler) { listeners[event] = handler; },
      querySelector() { return null; },
      getElementById(id) {
        if (!elements.has(id)) {
          const classes = new Set();
          elements.set(id, {
            textContent: id === 'conn-text' ? 'connecting…' : '',
            style: {},
            classList: {
              toggle(name, enabled) { enabled ? classes.add(name) : classes.delete(name); },
              contains(name) { return classes.has(name); },
            },
          });
        }
        return elements.get(id);
      },
    },
    localStorage: {getItem() { return null; }},
    window: {addEventListener(event, handler) { windowListeners[event] = handler; }},
    Date: {now: () => now},
    setTimeout(fn, ms) { const id = nextTimer++; timers.set(id, {fn, at: now + ms}); return id; },
    clearTimeout(id) { timers.delete(id); },
  });
  vm.runInContext(source, context);
  context.showToast = message => toasts.push(message);
  function badge(expected) {
    assert.equal(elements.get('conn-text').textContent, expected);
    assert.equal(elements.get('conn-dot').classList.contains('on'), expected === 'connected');
    assert.equal(vm.runInContext('offline', context), expected === 'disconnected');
  }
  function advance(ms) {
    now += ms;
    for (const [id, t] of [...timers]) if (t.at <= now) { timers.delete(id); t.fn(); }
  }
  function up() { socket.connected = true; handlers.connect(); }
  function down() { socket.connected = false; handlers.disconnect(); }
  function setHidden(hidden) { context.document.hidden = hidden; listeners.visibilitychange(); }
  return {socket, handlers, listeners, windowListeners, elements, context, badge, options,
    advance, up, down, setHidden, toasts, sent, calls};
}

// Renderers come from scripts loaded after dashboard-core.js.
const ready = d => {
  for (const name of ['updateStatus', 'updateWorkflows', 'updateWatcherList', 'updateGemStatsCard']) {
    d.context[name] = () => {};
  }
  d.context.confirm = () => { d.confirms = (d.confirms || 0) + 1; return true; };
  return d;
};

test('waits for dashboard modules before connecting, including early server state', () => {
  const d = dashboard();
  assert.equal(d.options.autoConnect, false);
  assert.equal(d.options.reconnection, true);
  assert.equal(d.socket.connectCalls, 0);
  const updates = [];
  // These renderers are supplied by scripts loaded after dashboard-core.js.
  for (const name of ['updateStatus', 'updateWorkflows', 'updateWatcherList', 'updateGemStatsCard']) {
    d.context[name] = () => updates.push(name);
  }
  d.socket.onConnect = () => {
    // Flask's connect handler sends state before the Socket.IO connect event.
    d.handlers.bot_state({started: true});
    d.handlers.connect();
  };
  d.listeners.DOMContentLoaded();
  assert.equal(d.socket.connectCalls, 1);
  assert.equal(updates.length, 4);
  d.badge('connected');
});

test('live state repairs stale connection badge even before the bot starts', () => {
  const d = dashboard();
  d.handlers.bot_state({started: false});
  d.badge('connected');
  d.down();
  d.badge('reconnecting…');
  d.handlers.bot_state({started: false});
  d.badge('connected');
});

test('offline is shown only after reconnecting has failed for 8 s', () => {
  const d = dashboard();
  for (let i = 0; i < 3; i++) {
    d.up();
    d.badge('connected');
    d.down();
    d.advance(4000);
    d.handlers.connect_error(new Error('server unavailable'));   // does not extend the deadline
    d.advance(3999);
    d.badge('reconnecting…');
    d.advance(1);
    d.badge('disconnected');
    d.handlers.connect_error(new Error('server unavailable'));
    d.badge('disconnected');                                     // no flicker between attempts
  }
  d.up();
  d.down();
  d.advance(7000);
  d.up();
  d.advance(60000);
  d.badge('connected');                                          // a success cancels the deadline
});

test('a hidden page never starts the offline deadline', () => {
  const d = dashboard();
  d.up();
  d.setHidden(true);
  d.down();
  d.advance(8000);                                               // the deadline would fire here
  d.badge('reconnecting…');
  d.setHidden(false);
  d.advance(8000);
  d.badge('disconnected');                                       // it starts when the page returns
});

test('a connection the server refuses is offline at once', () => {
  const d = dashboard();
  d.socket.active = false;
  d.handlers.connect_error(new Error('refused'));
  d.badge('disconnected');
});

test('opening the page again reconnects at once and never starts offline', () => {
  const d = dashboard();
  d.up();
  d.handlers.bot_state({started: false});
  d.setHidden(true);
  d.advance(1000);
  d.setHidden(false);
  assert.deepEqual(d.calls, []);                                 // short switch, live socket
  d.setHidden(true);
  d.down();
  d.advance(600000);
  d.badge('reconnecting…');                                      // no deadline while hidden
  d.setHidden(false);
  d.windowListeners.online();
  d.windowListeners.pageshow({persisted: true});
  assert.deepEqual(d.calls, ['disconnect', 'connect']);          // skips the back-off, once
  d.advance(8000);
  d.badge('disconnected');
  d.setHidden(true);
  d.setHidden(false);
  d.badge('reconnecting…');                                      // a new visit is optimistic again
  assert.equal(d.elements.get('conn-text').textContent, 'reconnecting…');
});

test('a frozen page with a dead socket that still reports connected is reopened', () => {
  const d = dashboard();
  d.up();
  d.handlers.bot_state({started: false});
  d.setHidden(true);
  d.advance(60000);
  d.setHidden(false);
  assert.deepEqual(d.calls, ['disconnect', 'connect']);
  d.setHidden(true);
  d.setHidden(false);                                            // within the 1 s reopen guard
  d.advance(8000);
  d.badge('disconnected');                                       // the deadline was armed again
});

test('waking from sleep with the page visible retries instead of reporting offline', () => {
  const d = dashboard();
  d.up();
  d.down();
  d.advance(3600000);
  d.badge('reconnecting…');
  assert.deepEqual(d.calls, ['disconnect', 'connect']);
});

test('commands wait for the connection, once each, and are dropped with a message when offline', () => {
  const d = dashboard();
  d.up();
  d.down();
  d.context.cmd('automation_pause');
  d.context.cmd('wf_auto:lootbugs');
  d.context.cmd('wf_auto:lootbugs');
  assert.deepEqual(d.sent, []);
  d.up();
  assert.deepEqual(d.sent, ['automation_pause', 'wf_auto:lootbugs']);
  d.down();
  d.context.cmd('automation_resume');
  d.advance(8000);
  assert.match(d.toasts[0], /not sent/);
  assert.equal(d.context.cmd('automation_pause'), false);
  assert.match(d.toasts[1], /Offline/);
  d.up();
  assert.equal(d.sent.length, 2);                                // nothing runs late
});

test('a waiting command expires by the clock while the page is hidden or asleep', () => {
  for (const hide of [true, false]) {
    const d = dashboard();
    let cleared = 0;
    d.context.pauseCommandDropped = () => cleared++;
    d.up();
    d.down();
    d.context.cmd('automation_pause');
    if (hide) d.setHidden(true);
    d.advance(300000);
    if (hide) d.setHidden(false);
    assert.equal(cleared, 1);
    assert.match(d.toasts[0], /not sent/);
    d.context.cmd('automation_resume');                          // a new tap is still delivered
    d.up();
    assert.deepEqual(d.sent, ['automation_resume']);
  }
  const d = dashboard();                                         // connects while still hidden
  d.up();
  d.down();
  d.context.cmd('automation_pause');
  d.setHidden(true);
  d.advance(300000);
  d.up();
  assert.deepEqual(d.sent, []);
});

test('a queued switch is replayed only while the bot disagrees with the tap', () => {
  const auto = on => ({started: true, workflows: [{slug: 'auto_prestige', enabled: on}]});
  for (const [arrived, expected] of [[false, []], [true, ['wf_auto:auto_prestige']]]) {
    const d = ready(dashboard());
    d.handlers.bot_state(auto(true));                   // on when tapped: the tap means "off"
    d.down();
    d.context.cmd('wf_auto:auto_prestige');
    d.socket.connected = true;
    d.handlers.bot_state(auto(arrived));                // what the bot says on reconnect
    assert.deepEqual(d.sent, expected);                 // never a flip back on
  }
  const d = ready(dashboard());                         // a tap that turns it on was confirmed
  d.handlers.bot_state(auto(false));
  d.down();
  d.context.cmd('wf_auto:auto_prestige');
  d.socket.connected = true;
  d.handlers.bot_state(auto(false));
  assert.deepEqual(d.sent, ['wf_auto:auto_prestige']);
  assert.equal(d.confirms, 1);                          // the on-tap asked before it was queued
  const e = ready(dashboard());                         // commands that are not switches always replay
  e.handlers.bot_state({started: true});
  e.down();
  e.context.cmd('wf_run:lootbugs');
  e.up();
  assert.deepEqual(e.sent, ['wf_run:lootbugs']);
});

test('a switch tapped while the bot state is unknown is refused, not guessed', () => {
  const d = ready(dashboard());
  d.handlers.bot_state({started: false});               // the bot could not build its state
  d.down();
  for (const command of ['wf_auto:auto_prestige', 'star_catcher_toggle', 'smart_craft_toggle']) {
    assert.equal(d.context.cmd(command), false);
  }
  assert.equal(d.context.cmd('wf_run:lootbugs'), true); // an explicit command is still allowed
  d.up();
  assert.deepEqual(d.sent, ['wf_run:lootbugs']);
  assert.match(d.toasts[0], /has not started/);
});

test('a queued switch waits for real state, never deciding on a started:false fallback', () => {
  const auto = on => ({started: true, workflows: [{slug: 'auto_prestige', enabled: on}]});
  const d = ready(dashboard());
  d.handlers.bot_state(auto(true));                     // on when tapped: the tap means "off"
  d.down();
  d.context.cmd('wf_auto:auto_prestige');
  d.context.cmd('wf_run:lootbugs');
  d.socket.connected = true;
  d.handlers.bot_state({started: false});               // the bot could not build its state
  assert.deepEqual(d.sent, ['wf_run:lootbugs']);        // explicit commands still go
  d.handlers.bot_state(auto(false));                    // the bot had already turned it off
  assert.deepEqual(d.sent, ['wf_run:lootbugs']);        // so the queued tap is dropped, not flipped
  const e = ready(dashboard());
  e.handlers.bot_state(auto(true));
  e.down();
  e.context.cmd('wf_auto:auto_prestige');
  e.socket.connected = true;
  e.handlers.bot_state({started: false});
  e.advance(9000);
  e.handlers.bot_state(auto(true));                     // a waiting switch expires at the next state
  assert.match(e.toasts[0], /not sent/);
  assert.deepEqual(e.sent, []);
});

test('flushing the queue starts the confirmation window only for a waiting pause', () => {
  for (const [queued, expected] of [['wf_auto:lootbugs', 0], ['automation_resume', 1]]) {
    const d = dashboard();
    let started = 0;
    d.context.pauseCommandSent = () => started++;
    d.up();
    d.down();
    d.context.cmd(queued);
    d.up();
    assert.deepEqual(d.sent, [queued]);
    assert.equal(started, expected);      // an already-sent pause keeps its own deadline
  }
});

test('the state in the page is rendered before the socket connects', () => {
  const d = dashboard();
  const rendered = [];
  d.context.updateRunState = state => rendered.push(state);
  d.context.document.getElementById('conn-text').textContent = 'unset';
  d.context.document.getElementById('initial-state').textContent = '{"started":false,"error":"x"}';
  d.socket.onConnect = () => assert.equal(rendered.length, 1);
  d.listeners.DOMContentLoaded();
  assert.equal(rendered[0].error, 'x');
  assert.equal(d.socket.connectCalls, 1);
  d.badge('connecting…');                                        // a first load has nothing to re-try
});

function cardHarness(saved) {
  const elements = new Map(), listeners = {}, store = {};
  if (saved) store.obeliskbot_card_states_v2 = JSON.stringify(saved);
  const context = vm.createContext({
    io() { return {on() {}, connect() {}, emit() {}}; },
    document: {
      addEventListener(event, handler) { listeners[event] = handler; },
      querySelector() { return null; },
      getElementById(id) {
        if (!elements.has(id)) {
          const handlers = {};
          elements.set(id, {
            id, open: false, hidden: id === 'wf-demand',
            textContent: id === 'tog-wf-demand' ? '+' : '',
            style: {}, dataset: {},
            addEventListener(event, handler) { handlers[event] = handler; },
            dispatch(event) { if (handlers[event]) handlers[event](); },
            classList: {toggle() {}, contains: () => false},
          });
        }
        return elements.get(id);
      },
    },
    localStorage: {
      getItem(key) { return store[key] ?? null; },
      setItem(key, value) { store[key] = String(value); },
    },
    setTimeout() { return 1; },
    clearTimeout() {},
  });
  vm.runInContext(source, context);
  context.document.getElementById('wf-demand');
  context.document.getElementById('tog-wf-demand');
  return {context, elements, listeners, store};
}

test('On demand uses the shared + / - marker and remembers its fold across reloads', () => {
  let h = cardHarness({run: true});
  h.listeners.DOMContentLoaded();
  let demand = h.elements.get('wf-demand'), tog = h.elements.get('tog-wf-demand');
  assert.equal(demand.open, false);                                   // closed by default
  assert.equal(tog.textContent, '+');
  demand.open = true;
  demand.dispatch('toggle');
  assert.equal(tog.textContent, '\u2212');
  assert.deepEqual(JSON.parse(h.store.obeliskbot_card_states_v2), {run: true, 'wf-demand': false});
  h = cardHarness(JSON.parse(h.store.obeliskbot_card_states_v2));
  h.listeners.DOMContentLoaded();
  demand = h.elements.get('wf-demand'); tog = h.elements.get('tog-wf-demand');
  assert.equal(demand.open, true);
  assert.equal(tog.textContent, '\u2212');
  demand.open = false;
  demand.dispatch('toggle');
  assert.equal(tog.textContent, '+');
  assert.deepEqual(JSON.parse(h.store.obeliskbot_card_states_v2), {run: true, 'wf-demand': true});
  h = cardHarness(JSON.parse(h.store.obeliskbot_card_states_v2));
  h.listeners.DOMContentLoaded();
  assert.equal(h.elements.get('wf-demand').open, false);
  assert.equal(h.elements.get('tog-wf-demand').textContent, '+');
});

test('card headers are keyboard focusable and toggle with Enter or Space', () => {
  const headers=[], bodies=new Map();
  const makeHeader=onclick=>{
    const attrs={onclick}, handlers={};
    return {
      dataset:{}, tabIndex:-1, clicks:0,
      getAttribute(name){return Object.prototype.hasOwnProperty.call(attrs,name)?attrs[name]:null;},
      hasAttribute(name){return Object.prototype.hasOwnProperty.call(attrs,name);},
      setAttribute(name,value){attrs[name]=String(value);},
      addEventListener(name,fn){(handlers[name]||(handlers[name]=[])).push(fn);},
      dispatch(name,event){for(const fn of handlers[name]||[])fn(event);},
      click(){this.clicks++;this.dispatch('click',{});},
    };
  };
  const body={classList:{contains(){return false;}}};
  bodies.set('body-more',body);
  const document={
    addEventListener(){}, querySelector(){return null;},
    getElementById(id){return bodies.get(id)||null;},
    querySelectorAll(sel){
      if(sel==='.card-hdr[onclick*="toggleCard("], .card-hdr-toggle[onclick*="toggleCard("]') return headers;
      if(sel==='[data-card-id]') return headers.filter(h=>h.dataset.cardId);
      return [];
    },
  };
  const context=vm.createContext({io(){return {on(){},connect(){},emit(){}};},document,
    localStorage:{getItem(){return null;},setItem(){}},setTimeout(){return 1;},clearTimeout(){}});
  vm.runInContext(source,context);
  const hdr=makeHeader('toggleCard("more")');
  headers.push(hdr);
  context.initCardHeaders();
  assert.equal(hdr.dataset.cardId,'more');
  assert.equal(hdr.tabIndex,0);
  assert.equal(hdr.getAttribute('role'),'button');
  assert.equal(hdr.getAttribute('aria-controls'),'body-more');
  assert.equal(hdr.getAttribute('aria-expanded'),'true');
  let prevented=0;
  hdr.dispatch('keydown',{target:hdr,key:'Enter',preventDefault(){prevented++;}});
  hdr.dispatch('keydown',{target:hdr,key:' ',preventDefault(){prevented++;}});
  assert.equal(prevented,2);
  assert.equal(hdr.clicks,2);
  hdr.dispatch('keydown',{target:{},key:'Enter',preventDefault(){prevented++;}});
  assert.equal(prevented,2);
  assert.equal(hdr.clicks,2);
  context.initCardHeaders();
  hdr.dispatch('keydown',{target:hdr,key:'Enter',preventDefault(){prevented++;}});
  assert.equal(hdr.clicks,3,'initialising twice does not bind the key handler twice');
});

test('a native title button toggles without a duplicate key handler', () => {
  const headers=[], bodies=new Map();
  const makeHeader=onclick=>{
    const attrs={onclick}, handlers={};
    return {
      tagName:'BUTTON', dataset:{}, clicks:0,
      getAttribute(name){return Object.prototype.hasOwnProperty.call(attrs,name)?attrs[name]:null;},
      hasAttribute(name){return Object.prototype.hasOwnProperty.call(attrs,name);},
      setAttribute(name,value){attrs[name]=String(value);},
      addEventListener(name,fn){(handlers[name]||(handlers[name]=[])).push(fn);},
      dispatch(name,event){for(const fn of handlers[name]||[])fn(event);},
      click(){this.clicks++;this.dispatch('click',{});},
    };
  };
  bodies.set('body-gem-stats',{classList:{contains(){return false;}}});
  const document={
    addEventListener(){}, querySelector(){return null;},
    getElementById(id){return bodies.get(id)||null;},
    querySelectorAll(sel){
      if(sel==='.card-hdr[onclick*="toggleCard("], .card-hdr-toggle[onclick*="toggleCard("]') return headers;
      if(sel==='[data-card-id]') return headers.filter(h=>h.dataset.cardId);
      return [];
    },
  };
  const context=vm.createContext({io(){return {on(){},connect(){},emit(){}};},document,
    localStorage:{getItem(){return null;},setItem(){}},setTimeout(){return 1;},clearTimeout(){}});
  vm.runInContext(source,context);
  const title=makeHeader('toggleCard("gem-stats")');
  headers.push(title);
  context.initCardHeaders();
  assert.equal(title.dataset.cardId,'gem-stats');
  assert.equal(title.getAttribute('role'),null,'the button already has button semantics');
  assert.equal(title.hasAttribute('tabindex'),false);
  assert.equal(title.getAttribute('aria-controls'),'body-gem-stats');
  assert.equal(title.getAttribute('aria-expanded'),'true');
  let prevented=0;
  title.dispatch('keydown',{target:title,key:'Enter',preventDefault(){prevented++;}});
  assert.equal(prevented,0,'the browser handles Enter on a button');
  assert.equal(title.clicks,0,'no extra key handler clicks the button again');
  title.click();
  assert.equal(title.clicks,1);
});

test('the Statistics title is the toggle and its buttons sit beside it', () => {
  const html=readFileSync(join(__dirname,'../web/templates/index.html'),'utf8');
  const card=html.slice(html.indexOf('id="card-gem-stats"'),html.indexOf('id="body-gem-stats"'));
  assert.match(card,/<button class="card-title card-hdr-toggle" type="button" onclick="toggleCard\('gem-stats'\)"/);
  assert.doesNotMatch(card,/class="card-hdr"[^>]*onclick="toggleCard\('gem-stats'\)"/);
  assert.match(card,/<\/button>\s*<div class="card-hdr-controls">[\s\S]*id="gs-vis-gem"[\s\S]*id="gs-vis-actions"/);
  const start=card.indexOf('<button class="card-title card-hdr-toggle"');
  assert.ok(start>=0);
  const title=card.slice(start,card.indexOf('</button>',start));
  assert.doesNotMatch(title,/gs-vis-gem|gs-vis-actions/,'the button controls stay outside the title toggle');
});

function commandHarness(){
  let now=1000000, nextTimer=1, answer=true;
  const timers=new Map(), listeners=new Map(), commands=[], confirms=[], disabledWrites=[];
  const context=vm.createContext({
    io(){return {connected:true,on(){},connect(){},emit(name,payload){if(name==='command')commands.push(payload.cmd);}};},
    document:{
      addEventListener(name,fn){(listeners.get(name)||listeners.set(name,[]).get(name)).push(fn);},
      getElementById(){return null;},querySelector(){return null;},querySelectorAll(){return [];},
    },
    localStorage:{getItem(){return null;},setItem(){}},
    setTimeout(fn,ms){const id=nextTimer++;timers.set(id,{fn,at:now+Number(ms||0)});return id;},
    clearTimeout(id){timers.delete(id);},
    confirm(msg){confirms.push(msg);return answer;},
    showToast(){},
    Date:{now:()=>now},
  });
  vm.runInContext(source,context);
  context.initTips();
  const advance=ms=>{
    now+=ms;
    let ran=true;
    while(ran){ran=false;for(const [id,t] of [...timers])if(t.at<=now){timers.delete(id);t.fn();ran=true;}}
  };
  const toggle=(command,id)=>{
    const attrs={};
    let disabled=false;
    const t={id:id||'',dataset:command?{command}:{},
      getAttribute(name){ return Object.prototype.hasOwnProperty.call(attrs,name)?attrs[name]:(name==='onclick'?'cmd("legacy")':null); },
      setAttribute(name,value){attrs[name]=String(value);},
      closest(sel){return sel==='.switch'?this:null;},
      onclick(){ if(command) context.cmd(command,this); }};
    Object.defineProperty(t,'disabled',{get(){return disabled;},set(value){disabled=!!value;disabledWrites.push(id||command||'');}});
    return t;
  };
  const click=target=>{
    const event={target,prevented:false,stopped:false,
      preventDefault(){this.prevented=true;},stopImmediatePropagation(){this.stopped=true;}};
    for(const fn of listeners.get('click')||[]){fn(event);if(event.stopped)break;}
    if(!event.prevented&&!event.stopped&&typeof target.onclick==='function') target.onclick();
    return event;
  };
  return {context,commands,confirms,disabledWrites,advance,click,toggle,
    answer(value){answer=value;},
    setWorkflows(rows){vm.runInContext('botState='+JSON.stringify({workflows:rows}),context);}};
}

test('switch debounce is per command and suppresses only the same switch within 1.5 s',()=>{
  const h=commandHarness();
  const loot=h.toggle('wf_auto:lootbugs'), stars=h.toggle('star_catcher_toggle');
  assert.equal(h.click(loot).stopped,false);
  assert.equal(loot.getAttribute('aria-disabled'),'true');
  assert.equal(loot.disabled,false,'aria-disabled keeps keyboard focus on the switch');
  h.advance(700);
  const again=h.click(loot);
  assert.equal(again.prevented,true);
  assert.equal(again.stopped,true);
  const other=h.click(stars);
  assert.equal(other.stopped,false, 'another switch is not blocked');
  assert.equal(stars.getAttribute('aria-disabled'),'true');
  h.advance(850);                              // t=1550: lootbugs cooldown ended, stars still held to 2200
  assert.equal(loot.getAttribute('aria-disabled'),'false');
  assert.equal(h.click(loot).stopped,false);
  assert.equal(h.click(stars).stopped,true);
  assert.deepEqual(h.disabledWrites,[],'the native disabled property is never set');
});

test('switch debounce falls back to an element id or legacy onclick key',()=>{
  const h=commandHarness();
  const byId=h.toggle('', 'custom-switch');
  assert.equal(h.click(byId).stopped,false);
  h.advance(200);
  assert.equal(h.click(byId).stopped,true);
  const legacyAttrs={};
  const legacy={dataset:{},id:'',
    getAttribute(name){return Object.prototype.hasOwnProperty.call(legacyAttrs,name)?legacyAttrs[name]:(name==='onclick'?'cmd("legacy_action")':null);},
    setAttribute(name,value){legacyAttrs[name]=String(value);},
    closest(sel){return sel==='.switch'?this:null;}};
  const fresh=h.toggle('', 'other-switch');
  assert.equal(h.click(legacy).stopped,false);
  assert.equal(h.click(fresh).stopped,false);
  h.advance(100);
  assert.equal(h.click(legacy).stopped,true);
});

test('a cancelled auto_prestige confirmation leaves the switch enabled and does not debounce',()=>{
  const h=commandHarness();
  h.setWorkflows([{slug:'auto_prestige',enabled:false}]);
  const sw=h.toggle('wf_auto:auto_prestige');
  h.answer(false);
  assert.equal(h.click(sw).stopped,false);
  assert.equal(sw.getAttribute('aria-disabled'),null);
  assert.equal(sw.disabled,false);
  assert.equal(h.commands.length,0);
  assert.equal(h.confirms.length,1);
  h.advance(2000);
  h.answer(true);
  assert.equal(h.click(sw).stopped,false);
  assert.equal(sw.getAttribute('aria-disabled'),'true');
  assert.deepEqual(h.commands,['wf_auto:auto_prestige']);
  const blocked=h.click(sw);
  assert.equal(blocked.stopped,true,'the accepted command starts the 1.5 s debounce');
  assert.equal(h.commands.length,1);
  h.advance(1500);
  assert.equal(sw.getAttribute('aria-disabled'),'false');
  assert.deepEqual(h.disabledWrites,[]);
});

test('prestige runs and turning Auto Prestige on ask before sending; other commands do not',()=>{
  const h=commandHarness();
  h.answer(false);
  for(const command of ['wf_run:prestige','wf_run:auto_prestige','wf_auto:auto_prestige']){
    h.context.cmd(command);
  }
  assert.equal(h.commands.length,0);
  assert.equal(h.confirms.length,3);
  assert.match(h.confirms[0],/Run the Prestige workflow now/);
  assert.match(h.confirms[1],/Run the Auto Prestige workflow now/);
  assert.match(h.confirms[2],/Turn Auto Prestige on/);
  h.answer(true);
  h.context.cmd('wf_run:prestige');
  h.context.cmd('wf_run:auto_prestige');
  assert.deepEqual(h.commands,['wf_run:prestige','wf_run:auto_prestige']);
  assert.equal(h.confirms.length,5);
  h.commands.length=0; h.confirms.length=0;
  h.context.cmd('wf_auto:lootbugs');
  h.context.cmd('wf_run:lootbugs');
  h.context.cmd('wf_auto:prestige');
  h.context.cmd('automation_pause');
  assert.equal(h.confirms.length,0);
  assert.deepEqual(h.commands,['wf_auto:lootbugs','wf_run:lootbugs','wf_auto:prestige','automation_pause']);
  h.setWorkflows([{slug:'auto_prestige',enabled:true}]);
  h.context.cmd('wf_auto:auto_prestige');
  assert.equal(h.confirms.length,0, 'turning Auto Prestige off needs no confirmation');
  h.setWorkflows([{slug:'auto_prestige',enabled:false}]);
  h.context.cmd('wf_auto:auto_prestige');
  assert.equal(h.confirms.length,1, 'turning it on confirms again after it was off');
});
