// Run with: node --test tests/test_dashboard_shell.cjs
// The dashboard shell: views, the docked pause button, Home "Run settings".
const assert = require('node:assert/strict');
const {readFileSync, existsSync} = require('node:fs');
const {createHash} = require('node:crypto');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const read = path => readFileSync(join(__dirname, '..', path), 'utf8');
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const flush = () => new Promise(resolve => setImmediate(resolve));

const PLACES = {now: ['now'], plan: ['run', 'targets', 'bombs', 'arch'], activity: ['workflows', 'log', 'report'],
                more: ['more', 'resources', 'settings', 'editor']};

test('template: balanced markup, every view in its place, one pause button and every script on disk', () => {
  const html = read('web/templates/index.html'), css = read('web/static/css/dashboard.css');
  for (const tag of ['div', 'section', 'nav', 'aside', 'main']) {
    assert.equal((html.match(new RegExp(`<${tag}\\b`, 'g'))||[]).length, (html.match(new RegExp(`</${tag}>`, 'g'))||[]).length, tag);
  }
  const nav = html.slice(html.indexOf('<nav class="nav" id="nav" aria-label="Main">'), html.indexOf('<main'));
  assert.deepEqual([...nav.matchAll(/<a class="go" href="#(\w+)" data-place="(\w+)"/g)].map(m => [m[2], m[1]]),
    Object.entries(PLACES).map(([place, views]) => [place, views[0]]));
  assert.match(nav, /<button class="pause-btn" id="btn-pause" type="button"[^>]*onclick="pausePress\(\)"/);
  assert.ok(nav.indexOf('data-place="more"') < nav.indexOf('id="btn-pause"'));   // the rail's order is the focus order
  for (const [place, views] of Object.entries(PLACES)) {
    for (const view of views) {
      if (view !== 'editor') assert.match(html, new RegExp(`<section class="view view-${view}" data-view="${view}"`), view);
      assert.ok(css.includes(`body[data-view="${view}"] .view-${view === 'editor' ? 'settings' : view}`), view);
      if (place === 'plan' || place === 'activity') assert.match(html, new RegExp(`<nav class="seg" data-seg="${place}"[^\n]*<a href="#${view}" data-view="${view}">`), view);
      else assert.match(html, new RegExp(`href="#${view}"`), view);              // nothing is out of reach
    }
  }
  assert.match(html, /viewport-fit=cover/);
  const ids = [...html.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]);
  assert.deepEqual(ids.filter((id, i) => ids.indexOf(id) !== i), []);          // no duplicate ids
  assert.ok(!ids.some(id => Object.values(PLACES).flat().includes(id) || id === 'home'));   // the browser would scroll to it
  const scripts = [...html.matchAll(/<script src="\/static\/([^"?]+)\?v=\{\{ v \}\}"/g)].map(m => m[1]);
  assert.ok(scripts.length >= 19);                                              // every module, each with the asset version
  for (const src of scripts) assert.ok(existsSync(join(__dirname, '../web/static', src)), src);
  assert.match(html, /href="\/static\/css\/dashboard\.css\?v=\{\{ v \}\}"/);
  const section = view => html.slice(html.indexOf(`<section class="view view-${view}"`)).split('</section>')[0];
  for (const [view, cards] of Object.entries({targets: ['targets'], report: ['report', 'gem-stats'], more: ['notices', 'status', 'screenshot', 'why', 'watchers', 'incidents', 'inspector', 'process']})) {
    for (const card of cards) assert.ok(section(view).includes(`id="card-${card}"`), `${view}: ${card}`);
  }
  for (const view of ['run', 'bombs']) assert.ok(section(view).includes(`<div id="${view}-page" data-needs="run`), view);
  // The seldom-used Why? card sits under More, collapsed, after the notices.
  assert.match(section('more'), /id="card-notices"[\s\S]*id="card-why"[\s\S]*class="card-body collapsed" id="body-why"/);
  assert.match(section('workflows'), /id="wf-rows"[\s\S]*<details class="wf-demand" id="wf-demand"/);
  assert.match(section('workflows'), /<summary><span id="wf-demand-count">On demand<\/span><span class="card-toggle" id="tog-wf-demand"><svg class="i" aria-hidden="true"><use href="#i-chevron-down"\/><\/svg><\/span><\/summary>/);
  assert.match(html, /<aside class="side"[\s\S]*id="side-events"[\s\S]*view-log[\s\S]*<\/aside>/);
});

test('scripts share one global scope: no name is declared at the top of two files', () => {
  const html = read('web/templates/index.html'), owner = new Map();
  for (const [, src] of html.matchAll(/<script src="\/static\/(js\/[^"?]+)/g)) {
    const names = [];
    for (const line of read('web/static/' + src).split('\n')) {
      const list = /^(?:const|let|var) \{([^}]+)\}/.exec(line), one = /^(?:async function|function|const|let|var|class) (\w+)/.exec(line);
      if (list) names.push(...list[1].split(',').map(name => name.trim())); else if (one) names.push(one[1]);
    }
    for (const name of names) {
      assert.ok(!owner.has(name) || owner.get(name) === src, `${name}: ${owner.get(name)} and ${src}`);
      owner.set(name, src);
    }
  }
  assert.ok(owner.size > 300);
});

test('template has every element the status, run-state and settings scripts look up', () => {
  const html = read('web/templates/index.html');
  for (const file of ['dashboard-status.js','dashboard-core.js','dashboard-run-view.js','dashboard-combos-view.js','dashboard-targets-view.js','dashboard-settings.js','dashboard-notices.js',
                      'dashboard-screenshot.js','dashboard-report.js','dashboard-resources.js','dashboard-why.js','dashboard-inspector.js']) {
    for (const [, id] of read('web/static/js/'+file).matchAll(/getElementById\('([a-z0-9-]+)'\)/g)) {
      if (['log-filter-input','log-filter-input-wrap','log-filter-btn','log-filter-tags','cfg-empty'].includes(id)) continue;  // built by scripts
      assert.ok(html.includes(`id="${id}"`), `${file}: #${id}`);
    }
  }
});

test('stylesheet: a bottom bar with the safe area, a rail from 1100 px, Pause 116 x 52 in its middle', () => {
  const css = read('web/static/css/dashboard.css');
  assert.match(css, /\.nav\{position:fixed;[^}]*bottom:0;[^}]*grid-template-columns:1fr 1fr 116px 1fr 1fr;[^}]*env\(safe-area-inset-bottom\)/);
  assert.match(css, /\.pause-btn\{[^}]*width:116px;height:52px/);
  assert.match(css, /@media\(min-width:1100px\)\{[\s\S]*\.nav\{[^}]*flex-direction:column[\s\S]*\.nav \.pause-btn\{[^}]*margin-top:auto/);
  assert.match(css, /\.cfg-val:not\(\.bool\)\{font-size:var\(--t3\)\}/);         // no focus zoom on iOS
  assert.match(css, /\.wf-demand summary\{[^}]*justify-content:space-between/);
  assert.match(css, /\.wf-demand summary::-webkit-details-marker\{display:none\}/);
  assert.match(css, /\.top-chips\{[^}]*flex-wrap:wrap[^}]*max-width:100%/);
  assert.match(css, /\.chip-warn\{[^}]*white-space:normal[^}]*overflow-wrap:anywhere/);
  assert.doesNotMatch(css, /[äöüß]/i);                                          // language policy
});

function coreHarness(hash) {
  const link = data => ({dataset: data, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; }});
  const places = ['now', 'plan', 'activity', 'more'].map(place => link({place}));
  const views = ['run', 'targets', 'bombs', 'arch', 'workflows', 'log', 'report'].map(view => link({view}));
  const store = {}, listeners = {}, panel = {scrollTop: 0, scrollHeight: 500}, trail = [];
  const stack = [{hash: hash || '', state: null}];                              // the browser's history, by entry
  let at = 0;
  const load = () => { context.location.hash = stack[at].hash; context.history.state = stack[at].state; };
  const go = how => (state, b, url) => { if (how === 'push') stack.splice(++at, Infinity, {}); stack[at] = {hash: url, state}; load(); trail.push([how, url]); };
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,
    io(){return {on(){}, connect(){}, emit(){}};},
    location:{hash:hash||''}, history:{state:null, scrollRestoration:'auto', replaceState:go('replace'), pushState:go('push')},
    localStorage:{getItem:k=>store[k]??null, setItem(k, v){store[k]=v;}},
    window:{scrollY:0, scrollTo(x, y){this.scrollY=y;}, addEventListener(e, fn){listeners[e]=fn;}},
    document:{body:{dataset:{view:'now'}}, addEventListener(e, fn){listeners['doc:'+e]=fn;},
      querySelectorAll:sel=>sel==='#nav .go'?places:sel==='.seg a'?views:[], querySelector:()=>null,
      getElementById:id=>id==='log-panel'?panel:{textContent:'', style:{}, classList:{toggle(){}, contains:()=>false}}},
    setTimeout(){return 1;}, clearTimeout(){},
  });
  vm.runInContext(read('web/static/js/dashboard-core.js'), context);
  const view = () => context.document.body.dataset.view;
  const tap = to => {
    let followed = true;
    listeners['doc:click']({target:{closest:()=>({getAttribute:()=>'#'+to})}, preventDefault(){followed = false;}});
    if (!followed) return;
    stack.splice(++at, Infinity, {hash: '#' + to, state: null}); load(); listeners.hashchange();
  };
  const back = () => { at--; load(); listeners.hashchange(); };
  return {context, places, views, store, listeners, panel, trail, view, tap, back};
}

test('views: every old and new hash opens its view, and an address without one the last view', () => {
  const opens = {home: 'now', targets: 'targets', arch: 'arch', workflows: 'workflows', log: 'log', resources: 'resources', settings: 'settings',
    more: 'more', now: 'now', run: 'run', bombs: 'bombs', report: 'report', editor: 'editor', plan: 'run', activity: 'workflows'};
  for (const [hash, view] of Object.entries(opens)) {
    const h = coreHarness('#' + hash);
    h.store.obeliskbot_view = 'settings';
    h.context.initViews();
    assert.equal(h.view(), view, hash);
    assert.equal(h.context.location.hash, '#' + view);                          // corrected in place: back still leaves
    assert.ok(h.trail.every(([how]) => how === 'replace'));
  }
  for (const [stored, view] of [['settings', 'settings'], ['home', 'now'], ['gone', 'now'], [undefined, 'now']]) {
    const h = coreHarness('');
    h.store.obeliskbot_view = stored;
    h.context.initViews();
    assert.equal(h.view(), view);
  }
});

test('views: the place and the view are marked, a place opens its last view, listeners follow', () => {
  const h = coreHarness('#targets'), seen = [];
  h.context.onViewChange(view => seen.push(view));
  h.context.initViews();
  const current = links => links.filter(l => l.attrs['aria-current'] === 'page').map(l => l.dataset.place || l.dataset.view);
  assert.deepEqual([current(h.places), current(h.views)], [['plan'], ['targets']]);
  assert.equal(h.context.document.body.dataset.place, 'plan');
  h.tap('log');
  assert.deepEqual([current(h.places), current(h.views)], [['activity'], ['log']]);
  assert.equal(h.panel.scrollTop, 500);                                         // the log opens at its end
  assert.equal(h.places[1].attrs.href, '#targets');                             // Plan leads back to Targets
  h.context.showView('settings');                                               // a script's jump: back returns
  assert.deepEqual(h.trail.filter(([how]) => how === 'push'), [['push', '#settings']]);
  assert.equal(h.places[3].attrs.href, '#more');                                // More always opens its list
  h.context.showView('constructor');                                            // no such view, and no such place
  assert.equal(h.view(), 'now');
  assert.deepEqual(seen, ['targets', 'log', 'settings', 'now']);
});

test('views: a tapped link starts at the top, back returns to where the view was left', () => {
  const h = coreHarness('#targets'), page = h.context.window;
  h.context.initViews();
  page.scrollY = 700;
  h.tap('bombs');
  assert.equal(page.scrollY, 0);
  h.back();
  assert.equal(page.scrollY, 700);
  h.tap('bombs'); h.tap('targets');
  assert.equal(page.scrollY, 0);
  h.back(); h.back();
  assert.deepEqual([h.view(), page.scrollY], ['targets', 700]);                 // the first visit, not the second
});

test('durations stay short: minutes, then hours, then days', () => {
  const {context} = coreHarness('');
  assert.equal(context.fmtSec(125), '2m05s');
  assert.equal(context.fmtSec(3599), '59m59s');
  assert.equal(context.fmtSec(79825), '22h10m');
  assert.equal(context.fmtSec(200000), '2d07h');
  assert.equal(context.fmtSec(-5), '0m00s');
});

function whyHarness() {
  const panel = {innerHTML:'', textContent:''};
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,esc,
    document:{getElementById: id => (id === 'why-panel' ? panel : null), addEventListener(){}},
  });
  vm.runInContext(read('web/static/js/dashboard-why.js'), context);
  return {context, panel};
}

test('why panel: the winning claim shows its floor and time left, the other claims by name', () => {
  const h = whyHarness();
  const now = Math.floor(Date.now() / 1000);
  h.context.renderWhy({time:'2026-12-13 12:00:00', stage:'cutover', age_s:12, differs:[], notes:[],
    decision:{floor:42, floor_exact:true, bomb:5, because:[],
      claim:{activity:'star_park', floor:46, expires:now + 125, why:'star buff', buff_park:true},
      claims:['star_park','hold']},
    beliefs:{}});
  assert.match(h.panel.innerHTML, /<span>activity <b>star_park<\/b><\/span>/);
  assert.match(h.panel.innerHTML, /<span>want floor <b>46<\/b><\/span>/);
  // the winner carries the reason, its floor and the time left; the rest are names only
  assert.match(h.panel.innerHTML,
    /class="why-chip why-chip-owner" title="star buff">star_park · floor 46 · 2m left</);
  assert.match(h.panel.innerHTML, /<span class="why-chip">hold<\/span>/);
  assert.doesNotMatch(h.panel.innerHTML, /undefined|intents/);
});

test('why panel: a free claim, an open-ended claim and no claim at all read plainly', () => {
  const h = whyHarness();
  h.context.renderWhy({decision:{floor:null, floor_exact:false, because:[],
    claim:{activity:'climb', floor:'free', expires:null, why:''}, claims:['climb']}, beliefs:{}});
  assert.match(h.panel.innerHTML, /<span>floor <b>- \(guess\)<\/b><\/span>/);
  assert.match(h.panel.innerHTML, /why-chip-owner" title="">climb · free · no expiry</);
  h.context.renderWhy({decision:{floor:19, floor_exact:true, claim:null, claims:[], because:[]}, beliefs:{}});
  assert.match(h.panel.innerHTML, /no claim: floor Auto is free/);
});
