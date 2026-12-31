/* ============================================================
   dashboard-tags.js — an ordered list of tags (registry kind "tags")
   Numbered chips in priority order, each with "earlier" and "remove". "Add" opens
   a sheet where several tags are picked in order and saved once. The names, the
   icons, the orders and the tag that always comes last are in the field
   (config/registry.py TAG_DETAILS; STAR_PRIORITY, docs/STAR_PRIORITY.md).
   The Run page draws `TagList`; the Settings page is made of text and uses
   `tagListHtml`, which gives it a place that is filled with the same component.
   ============================================================ */

/* The list after one action: 'add' appends, 'del' removes, 'up' moves one place earlier. */
function tagListApply(value, act, tag){
  const list = value.slice(), at = list.indexOf(tag);
  if(act === 'add'){ if(tag && at < 0) list.push(tag); }
  else if(at < 0) return list;
  else if(act === 'del') list.splice(at, 1);
  else if(act === 'up' && at > 0){ list.splice(at, 1); list.splice(at - 1, 0, tag); }
  return list;
}
const tagName = (field, tag) => (field.tag_names || {})[tag] || tag;
/* An order ranks every floor, so little is left for the tags after it to decide. */
function tagHint(field, value){
  const order = value.find((tag, i) => (field.orders || []).includes(tag) && i < value.length - 1);
  return order ? `${tagName(field, order)} nearly always decides. What follows only breaks ties.` : '';
}
/* A used button may have moved, or be gone or disabled: keep the focus on it, else on "Add". */
function tagRefocus(button){
  const add = button.closest('.tags').querySelector('.tag-add');
  requestAnimationFrame(() => (button.isConnected && !button.disabled ? button : add).focus({preventScroll: true}));
}

function TagChips({field, value, label, onChange, onAdd}){
  const act = (what, tag) => event => { tagRefocus(event.currentTarget); onChange(tagListApply(value, what, tag)); };
  const hint = tagHint(field, value);
  return html`<div class="tags" role="group" aria-label=${label}>
    ${value.map((tag, i) => html`<span class="tag" key=${tag}>
      <span class="tag-n">${i + 1}</span><${GameIcon} name=${(field.tag_icons || {})[tag]} /><span class="tag-name">${tagName(field, tag)}</span>
      <button type="button" class="icon-btn" aria-label=${`Move ${tagName(field, tag)} earlier`} disabled=${!i} onClick=${act('up', tag)}><${Icon} href="#i-chevron-left" /></button>
      <button type="button" class="icon-btn" aria-label=${`Remove ${tagName(field, tag)}`} onClick=${act('del', tag)}><${Icon} href="#i-x" /></button></span>`)}
    ${field.tail && !value.includes(field.tail) ? html`<span class="tag tag-tail" key=" tail">${value.length ? 'then ' : ''}${tagName(field, field.tail)}</span>` : null}
    <button type="button" class="btn tag-add" key=" add" onClick=${onAdd}><${Icon} href="#i-plus" /> Add</button>
    ${hint ? html`<p class="hint" key=" hint">${hint}</p>` : null}</div>`;
}

/* `picks`: the tags chosen so far, in order; their numbers go on from the list. */
function TagPicker({field, value, picks, onPick}){
  const free = (field.groups || []).map(group => ({...group, tags: group.tags.filter(tag => !value.includes(tag))})).filter(group => group.tags.length);
  return html`<div class="sheet-body">${free.map(group => html`<div key=${group.label}><span class="t1 dim">${group.label}</span>
    <div class="choice">${group.tags.map(tag => { const at = picks.indexOf(tag); return html`
      <button key=${tag} type="button" aria-pressed=${String(at >= 0)} onClick=${() => onPick(at < 0 ? [...picks, tag] : picks.filter(pick => pick !== tag))}>
        ${at < 0 ? null : html`<b class="tag-n">${value.length + at + 1}</b>`}<${GameIcon} name=${(field.tag_icons || {})[tag]} />${tagName(field, tag)}</button>`; })}</div></div>`)}
    ${free.length ? null : html`<p class="hint">Everything is in the list already.</p>`}</div>`;
}

let tagListCount = 0;
function TagList({field, value, label, onChange}){
  const [picks, setPicks] = useState(null), [id] = useState(() => `tag-list-${++tagListCount}`);
  const close = () => setPicks(null);
  return html`<div id=${id}><${TagChips} field=${field} value=${value} label=${label} onChange=${onChange} onAdd=${() => setPicks([])} />
    ${picks ? html`<${Sheet} title=${`Add to: ${label}`} opener=${`#${id} .tag-add`} onClose=${close}>
      <${TagPicker} field=${field} value=${value} picks=${picks} onPick=${setPicks} />
      <${SheetFoot} sheet=${{}} label=${picks.length > 1 ? `Add ${picks.length}` : 'Add'} disabled=${!picks.length}
        action=${() => { close(); onChange(picks.reduce((list, tag) => tagListApply(list, 'add', tag), value)); }} /><//>` : null}</div>`;
}

/* ---------- for a page made of text (the Settings page) ---------- */
const tagLists = {};      /* id -> {field, value, label, onChange} */

function tagListDraw(id){
  const host = document.getElementById(id), {field, value, label} = tagLists[id];
  if(host) render(html`<${TagList} field=${field} value=${value} label=${label} onChange=${next => tagListEdit(id, next)} />`, host);
}
/* `onChange(list)` is called after every edit made in the widget. */
function tagListHtml(id, field, value, label, onChange){
  tagLists[id] = {field, value: Array.isArray(value) ? value.slice() : [], label: label || field.key, onChange};
  queueMicrotask(() => tagListDraw(id));          /* once the caller has put the text on the page */
  return `<div class="tag-host" id="${esc(id)}"></div>`;
}
function tagListEdit(id, next){
  const state = tagLists[id];
  if(JSON.stringify(next) === JSON.stringify(state.value)) return;
  state.value = next;
  tagListDraw(id);
  if(state.onChange) state.onChange(next.slice());
}
/* Show `value` (after a save, Discard or a refresh); no onChange. */
function tagListSet(id, value){
  const state = tagLists[id], next = Array.isArray(value) ? value.slice() : [];
  if(!state || JSON.stringify(next) === JSON.stringify(state.value)) return;
  state.value = next;
  tagListDraw(id);
}
