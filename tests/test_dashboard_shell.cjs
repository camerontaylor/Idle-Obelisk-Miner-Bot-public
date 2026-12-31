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

test('template: balanced markup, seven views with tabs, both pause buttons and every script on disk', () => {
  const html = read('web/templates/index.html');
  assert.equal((html.match(/<div\b/g)||[]).length, (html.match(/<\/div>/g)||[]).length);
  assert.equal((html.match(/<section\b/g)||[]).length, (html.match(/<\/section>/g)||[]).length);
  for (const view of ['home','targets','workflows','log','resources','settings','more']) {
    assert.match(html, new RegExp(`<section class="view view-${view}" data-view="${view}">`));
    assert.match(html, new RegExp(`class="tab"[^>]*data-view="${view}"[^>]*onclick="showView\\('${view}'\\)"`));
  }
  for (const id of ['btn-pause','btn-pause-top']) {
    assert.match(html, new RegExp(`id="${id}"[^>]*onclick="pauseTap\\(\\)"`));
  }
  assert.match(html, /<div class="dock">\s*<button class="pause-btn" id="btn-pause"/);
  assert.match(html, /viewport-fit=cover/);
  const ids = [...html.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]);
  assert.deepEqual(ids.filter((id, i) => ids.indexOf(id) !== i), []);          // no duplicate ids
  const scripts = [...html.matchAll(/<script src="\/static\/([^"?]+)\?v=\{\{ v \}\}"/g)].map(m => m[1]);
  assert.ok(scripts.length >= 19);                                              // every module, each with the asset version
  for (const src of scripts) assert.ok(existsSync(join(__dirname, '../web/static', src)), src);
  assert.doesNotMatch(html, /(src|href)="https?:/);                             // loads without internet access
  for (const [file, hash] of [['socket.io-4.7.5.min.js', '2huaZvOR9iDzHqslqwpR87isEmrfxqyWOF7hr7BY6KG0+hVKLoEXMPUJw3ynWuhO'],
    ['htm-preact-3.1.1.umd.js', 'w94Y7k7ToXbmIx5Vi/LxHtprASwddoLhbR/0ZhekgNn8pP9VNRRHzmp2tqrALfKY']]) {    // the published files, unchanged
    assert.equal(createHash('sha384').update(readFileSync(join(__dirname, '../web/static/vendor', file))).digest('base64'), hash, file);
  }
  assert.match(html, /href="\/static\/css\/dashboard\.css\?v=\{\{ v \}\}"/);
  // The seldom-used Why? card sits under More, collapsed, after the notices and statistics.
  const more = html.slice(html.indexOf('data-view="more"'));
  assert.match(more, /id="card-why"[\s\S]*class="card-body collapsed" id="body-why"/);
  assert.ok(more.indexOf('id="card-notices"') < more.indexOf('id="card-why"'));
  const home = html.slice(html.indexOf('<section class="view view-home"'), html.indexOf('<section class="view view-workflows"'));
  assert.match(home, /id="home-runtime"/);
  assert.ok(!home.includes('id="card-features"'));                // features moved to the Workflows list
  const workflows = html.slice(html.indexOf('<section class="view view-workflows"'), html.indexOf('<section class="view view-log"'));
  assert.match(workflows, /id="wf-rows"[\s\S]*<details class="wf-demand" id="wf-demand"/);
  assert.match(workflows, /<summary><span id="wf-demand-count">On demand<\/span><span class="card-toggle" id="tog-wf-demand"><svg class="i" aria-hidden="true"><use href="#i-chevron-down"\/><\/svg><\/span><\/summary>/);
  assert.ok(!workflows.includes('id="card-watch"'));
  assert.match(more, /id="card-watchers"[\s\S]*id="watcher-rows"/);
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

test('stylesheet: phone dock with safe-area inset, wide layout shows Home, Workflows and Log together', () => {
  const css = read('web/static/css/dashboard.css');
  assert.match(css, /\.dock\{position:fixed;[^}]*bottom:0;[^}]*env\(safe-area-inset-bottom\)/);
  assert.match(css, /\.pause-btn\{[^}]*min-height:5\dpx/);
  assert.match(css, /@media\(min-width:1100px\)\{[\s\S]*\.dock\{display:none\}[\s\S]*\.pause-top\{[^}]*display:flex/);
  assert.match(css, /body\[data-view="home"\] \.view-workflows,body\[data-view="home"\] \.view-log/);
  assert.match(css, /\.cfg-val:not\(\.bool\)\{font-size:var\(--t3\)\}/);         // no focus zoom on iOS
  assert.match(css, /\.wf-demand summary\{[^}]*justify-content:space-between/);
  assert.match(css, /\.wf-demand summary::-webkit-details-marker\{display:none\}/);
  assert.match(css, /\.top-chips\{[^}]*flex-wrap:wrap[^}]*max-width:100%/);
  assert.match(css, /\.chip-warn\{[^}]*white-space:normal[^}]*overflow-wrap:anywhere/);
  assert.doesNotMatch(css, /[äöüß]/i);                                          // language policy
});

function coreHarness(hash) {
  const tabs = ['home','targets','workflows','log','resources','settings','more'].map(view => ({dataset:{view}, attrs:{}, setAttribute(k, v){this.attrs[k]=v;}}));
  const store = {}, listeners = {}, panel = {scrollTop:0, scrollHeight:500};
  const context = vm.createContext({icon:name=>`<i-${name}></i-${name}>`,
    io(){return {on(){}, connect(){}, emit(){}};},
    location:{hash:hash||''}, history:{replaceState(a, b, url){context.location.hash=url;}},
    localStorage:{getItem:k=>store[k]??null, setItem(k, v){store[k]=v;}},
    window:{scrollTo(){context.scrolled=(context.scrolled||0)+1;}, addEventListener(e, fn){listeners[e]=fn;}},
    document:{body:{dataset:{view:'home'}}, addEventListener(e, fn){listeners['doc:'+e]=fn;},
      querySelectorAll:()=>tabs, querySelector:()=>null,
      getElementById:id=>id==='log-panel'?panel:{textContent:'', style:{}, classList:{toggle(){}, contains:()=>false}}},
    setTimeout(){return 1;}, clearTimeout(){},
  });
  vm.runInContext(read('web/static/js/dashboard-core.js'), context);
  return {context, tabs, store, listeners, panel};
}

test('views: hash wins over the stored view, unknown names fall back to Home, tabs and listeners follow', () => {
  let h = coreHarness('#log');
  h.store.obeliskbot_view = 'settings';
  h.context.initViews();
  assert.equal(h.context.document.body.dataset.view, 'log');
  assert.equal(h.panel.scrollTop, 500);                                         // the log opens at its end
  h = coreHarness('');
  h.store.obeliskbot_view = 'settings';
  h.context.initViews();
  assert.equal(h.context.document.body.dataset.view, 'settings');
  const seen = [];
  h.context.onViewChange(view => seen.push(view));
  h.context.showView('more');
  assert.equal(h.tabs.find(t => t.dataset.view === 'more').attrs['aria-selected'], 'true');
  assert.equal(h.tabs.find(t => t.dataset.view === 'home').attrs['aria-selected'], 'false');
  assert.equal(h.store.obeliskbot_view, 'more');
  assert.equal(h.context.location.hash, '#more');
  h.context.showView('nonsense');
  assert.equal(h.context.document.body.dataset.view, 'home');
  assert.deepEqual(seen, ['more', 'home']);
  h.context.location.hash = '#workflows';
  h.listeners.hashchange();
  assert.equal(h.context.document.body.dataset.view, 'workflows');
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
