// Shared by the tests of the Preact pages: the scripts of a page in one context without a
// browser, and `draw`, which turns components into the text and elements they would show.
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const read = path => readFileSync(join(__dirname, '../../web/static', path), 'utf8');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const SCRIPTS = ['vendor/htm-preact-3.1.1.umd.js', ...['format', 'ui', 'tags', 'targets-store', 'targets-view', 'run-store', 'run-view', 'combos-rules', 'combos-store',
  'combos-view', 'now-store', 'now-view', 'workflows-store', 'workflows-view'].map(name => `js/dashboard-${name}.js`)];

/* `replies`: what fetch answers, in order: {status, data}, or a function that returns one.
   `sent`, `toasts` and `prompts` collect what the page did; `agree` answers a confirm. */
function page({replies = [], agree = true, extra = {}} = {}) {
  const h = {replies, agree, sent: [], toasts: [], prompts: [], waiting: []};
  const answer = reply => ({status: reply.status || 200, json: () => reply.data === undefined ? Promise.reject(new SyntaxError('not JSON')) : Promise.resolve(structuredClone(reply.data))});
  const context = vm.createContext({console, esc, queueMicrotask, setTimeout, clearTimeout, structuredClone,
    confirm: text => { h.prompts.push(text); return h.agree; },
    showToast: (text, bad) => h.toasts.push([text, !!bad]), settingsApplied() {},
    fetch: (url, options = {}) => {
      h.sent.push({url, method: options.method || 'GET', body: options.body ? JSON.parse(options.body) : null});
      if (h.slow) return new Promise(resolve => h.waiting.push(reply => resolve(answer(reply))));
      const reply = h.replies.shift();
      return reply ? Promise.resolve(answer(typeof reply === 'function' ? reply() : reply)) : Promise.reject(new Error('no reply queued'));
    }, ...extra});
  for (const file of SCRIPTS) vm.runInContext(read(file), context, {filename: file});
  /* A sheet's dialog, a store's hook and a drag need a browser; the tests look at what is drawn.
     `onDrop(to)` of a grip stands for a finished drag. */
  vm.runInContext('Sheet=({title,children})=>html`<section title=${title}>${children}</section>`;useStore=store=>store.get();TagList=props=>TagChips({...props,onAdd(){}});'
    + 'useDragOrder=({drop,step})=>({list:null,shift:()=>null,grip:i=>({onDrop:to=>drop(i,to),onKeyDown:event=>step(i,event.key==="ArrowUp"?-1:1)})});', context);
  h.context = context;
  h.run = code => vm.runInContext(code, context);
  h.json = code => { const text = h.run(`JSON.stringify(${code})`); return text === undefined ? undefined : JSON.parse(text); };
  h.draw = (code, values) => { Object.assign(context, values); return drawn(h.run(code)); };
  return h;
}

/* The elements a component draws: its text, and the type and props of every element. */
function drawn(tree) {
  const elements = [];
  function walk(node) {
    if (node == null || typeof node === 'boolean') return '';
    /* Neighbouring pieces of text belong together; elements are apart. */
    if (Array.isArray(node)) return node.reduce((text, child, i) => text + (i && typeof child !== 'object' && typeof node[i - 1] !== 'object' ? '' : ' ') + walk(child), '');
    if (typeof node !== 'object') return String(node);
    if (typeof node.type === 'function') return walk(node.type(node.props));
    const element = {type: node.type, props: node.props, text: ''};
    elements.push(element);
    return element.text = walk(node.props.children).replace(/\s+/g, ' ').trim();
  }
  const text = walk(tree).replace(/\s+/g, ' ').trim();
  const labelled = name => elements.find(e => e.props['aria-label'] === name);
  return {text, elements, labelled,
    all: name => elements.filter(e => String(e.props.class || '').split(' ').includes(name)),
    button: name => elements.find(e => e.type === 'button' && (e.text === name || e.props['aria-label'] === name)),
    icons: elements.filter(e => e.type === 'img').map(e => e.props.src.replace(/.*\/|\.png/g, ''))};
}
const flush = async () => { for (let i = 0; i < 4; i++) await new Promise(resolve => setImmediate(resolve)); };

module.exports = {page, flush, read, esc};
