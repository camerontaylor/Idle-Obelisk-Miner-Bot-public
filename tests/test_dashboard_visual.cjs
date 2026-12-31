'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync, readdirSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

const read = path => readFileSync(join(__dirname, '..', path), 'utf8');
const css = read('web/static/css/dashboard.css').replace(/\/\*[\s\S]*?\*\//g, '');
const scripts = readdirSync(join(__dirname, '../web/static/js')).filter(name => /^(dashboard|incident)-.*\.js$/.test(name));
const sources = [['dashboard.css', css], ['index.html', read('web/templates/index.html')],
                 ...scripts.map(name => [name, read('web/static/js/' + name)])];

/* Declarations as they appear in CSS, in a style attribute and in element.style. */
const values = (text, css, js) => [
  ...[...text.matchAll(new RegExp(`(?<![\\w-])${css}\\s*:\\s*([^;}"'\`]+)`, 'g'))].map(m => m[1].trim()),
  ...[...text.matchAll(new RegExp(`\\.style\\.${js}\\s*=\\s*['"\`]([^'"\`]*)`, 'g'))].map(m => m[1].trim()),
].map(value => value.replace(/\s*!important$/, ''));

test('font sizes and corner radii come from the tokens, in the stylesheet, the template and the scripts', () => {
  const size = /^(var\(--t[1-5]\)|inherit)$/, radius = /^((var\(--r[123]\)|0)( (var\(--r[123]\)|0))*|inherit)$/;
  let seen = 0;
  for (const [name, text] of sources) {
    for (const value of values(text, 'font-size', 'fontSize')) { seen++; assert.match(value, size, `${name}: font-size:${value}`); }
    for (const value of values(text, 'border(?:-(?:top|bottom)-(?:left|right))?-radius', 'border\\w*Radius')) {
      seen++; assert.match(value, radius, `${name}: border-radius:${value}`);
    }
    for (const value of values(text, 'font', 'font')) assert.match(value, /^(inherit|400 var\(--t2\)\/)/, `${name}: font:${value}`);
  }
  assert.ok(seen > 200);                                                      // the patterns still find something
});

test('the tokens have the values of the plan', () => {
  const token = name => css.match(new RegExp(`--${name}:([^;]+);`))[1];
  assert.deepEqual(['t1', 't2', 't3', 't4', 't5'].map(token), ['12px', '14px', '16px', '20px', '30px']);
  assert.deepEqual(['r1', 'r2', 'r3'].map(token), ['8px', '14px', '999px']);
  assert.equal(token('tap'), '44px');
});

test('every CSS variable in use is defined, and the monospace font stays in the raw logs', () => {
  const defined = new Set([...css.matchAll(/(--[a-z0-9-]+)\s*:/g)].map(m => m[1]));
  for (const [name, text] of sources) {
    for (const [, used] of text.matchAll(/var\((--[a-z0-9-]+)/g)) assert.ok(defined.has(used), `${name}: ${used}`);
    assert.doesNotMatch(text, /font-family:\s*(ui-)?monospace/, name);
  }
  const mono = [...css.matchAll(/([^{}]+)\{[^{}]*font-family:var\(--mono\)/g)].map(m => m[1].trim());
  assert.deepEqual(mono.sort(), ['#inc-log', '#log-panel', '.arch-log']);
});

function icons() {
  const added = [];
  const context = vm.createContext({document: {body: {insertAdjacentHTML(where, html) { added.push(html); }}}});
  vm.runInContext(read('web/static/js/dashboard-icons.js') + '\nthis.ICONS = ICONS;', context);
  return {context, sprite: added.join('')};
}

test('icons: every one in use is in the sprite, no unused ones, hidden from screen readers', () => {
  const {context, sprite} = icons(), names = Object.keys(context.ICONS), used = new Set();
  for (const [name, text] of sources) {
    if (name === 'dashboard-icons.js') continue;
    for (const m of text.matchAll(/icon\(\\?'([a-z0-9-]+)\\?'\)|href="#i-([a-z0-9-]+)"/g)) used.add(m[1] || m[2]);
  }
  assert.deepEqual([...used].sort(), names.sort());
  for (const name of names) assert.ok(sprite.includes(`<symbol id="i-${name}" viewBox="0 0 24 24"><`), name);
  assert.equal(context.icon('x'), '<svg class="i" aria-hidden="true"><use href="#i-x"/></svg>');
  const source = read('web/static/js/dashboard-icons.js');
  assert.match(source, /ISC License/);
  assert.match(source, /The MIT License/);                                      // the icons Lucide took from Feather
});

test('a button that holds only an icon has an aria-label', () => {
  const only = /<button\b((?:[^>`]|=>|`[^`]*`)*)>(?:\$\{icon\('[a-z0-9-]+'\)\}|<svg class="i"[^>]*><use [^>]*><\/svg>)<\/button>/g;
  let seen = 0;
  for (const [name, text] of sources) {
    for (const [, attrs] of text.matchAll(only)) { seen++; assert.match(attrs, /aria-label=/, `${name}: ${attrs}`); }
  }
  assert.ok(seen >= 15);
});

test('sheet: a press beside it closes it; one in its padding, or a drag that ends outside, does not', () => {
  const context = vm.createContext({});
  vm.runInContext(read('web/static/js/dashboard-sheet.js'), context);
  const handlers = {}, box = {left: 0, right: 390, top: 400, bottom: 844};
  const dialog = {open: false, shown: 0, showModal() { this.open = true; this.shown++; }, close() { this.open = false; },
    addEventListener(type, fn) { assert.ok(!handlers[type], 'one listener per event'); handlers[type] = fn; },
    getBoundingClientRect: () => box, closest: () => null};
  const inside = {closest: () => null}, cancel = {closest: selector => selector === '[data-sheet-close]' ? cancel : null};
  const press = (target, from, to = from) => {
    handlers.pointerdown({target, clientX: from[0], clientY: from[1]});
    handlers.click({target: from === to ? target : dialog, clientX: to[0], clientY: to[1]});
  };
  context.openSheet(dialog); context.openSheet(dialog);
  assert.equal(dialog.shown, 1);                                                // showModal throws on an open dialog
  press(dialog, [8, 405]); assert.equal(dialog.open, true);                     // padding
  press(inside, [100, 500], [100, 100]); assert.equal(dialog.open, true);       // text selection that ends outside
  press(inside, [100, 500]); assert.equal(dialog.open, true);
  press(dialog, [100, 100]); assert.equal(dialog.open, false);                  // backdrop
  context.openSheet(dialog);
  press(cancel, [100, 800]); assert.equal(dialog.open, false);
  context.closeSheet(dialog);                                                   // closing twice is harmless
});
