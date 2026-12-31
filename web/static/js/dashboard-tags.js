/* ============================================================
   dashboard-tags.js — ordered tag list (registry kind "tags")
   Numbered chips in priority order, each with "earlier" and "remove", and a
   grouped select that appends a tag. Used by the Settings tab and the Home
   card "Run settings" (STAR_PRIORITY, docs/STAR_PRIORITY.md).
   ============================================================ */
const tagLists = {};      /* id -> {groups, value, label, tail, onChange} */

/* What always follows the list without being in it, by setting key. */
const TAG_TAILS = {STAR_PRIORITY: 'deepest'};

/* The list after one action: 'add' appends, 'del' removes, 'up' moves one place earlier. */
function tagListApply(value, act, tag){
  const list = value.slice(), at = list.indexOf(tag);
  if(act === 'add'){ if(tag && at < 0) list.push(tag); }
  else if(at < 0) return list;
  else if(act === 'del') list.splice(at, 1);
  else if(act === 'up' && at > 0){ list.splice(at, 1); list.splice(at - 1, 0, tag); }
  return list;
}

function tagListInner(id){
  const state = tagLists[id];
  if(!state) return '';
  const chips = state.value.map((tag, i) => `<span class="tag">`
    + `<button type="button" class="tag-btn" data-act="up" data-tag="${esc(tag)}" aria-label="Move ${esc(tag)} earlier"${i ? '' : ' disabled'} onclick="tagListAct(${jsArg(id)},'up',${jsArg(tag)})">${icon('chevron-left')}</button>`
    + `<span class="tag-name"><span class="tag-n">${i + 1}</span>${esc(tag)}</span>`
    + `<button type="button" class="tag-btn" data-act="del" data-tag="${esc(tag)}" aria-label="Remove ${esc(tag)}" onclick="tagListAct(${jsArg(id)},'del',${jsArg(tag)})">${icon('x')}</button></span>`).join('');
  const tail = state.tail && !state.value.includes(state.tail)
    ? `<span class="tag tag-tail" title="Always the last entry">${state.value.length ? 'then ' : ''}${esc(state.tail)}</span>` : '';
  const groups = state.groups.map(group => `<optgroup label="${esc(group.label)}">`
    + group.tags.map(tag => `<option value="${esc(tag)}"${state.value.includes(tag) ? ' disabled' : ''}>${esc(tag)}</option>`).join('')
    + '</optgroup>').join('');
  return chips + tail
    + `<select class="tag-add" aria-label="Add to ${esc(state.label)}" onchange="tagListAct(${jsArg(id)},'add',this.value)"><option value="">Add&#x2026;</option>${groups}</select>`;
}

/* The widget's HTML; `onChange(list)` is called after every edit made in it. */
function tagListHtml(id, field, value, label, onChange){
  tagLists[id] = {groups: field.groups || [], value: Array.isArray(value) ? value.slice() : [],
                  label: label || field.key, tail: TAG_TAILS[field.key] || '', onChange};
  return `<div class="tags" id="${esc(id)}" role="group" aria-label="${esc(label || field.key)}">${tagListInner(id)}</div>`;
}

/* Redraw; `focus` = [act, tag] names the control that gets the focus back when it was
   inside the widget (the redraw replaces every control, and a keyboard user would lose
   their place): the tag's own button, or the "Add" select when that button is gone or disabled. */
function tagListDraw(id, focus){
  const host = typeof document !== 'undefined' && document.getElementById ? document.getElementById(id) : null;
  if(!host) return;
  const inside = !!(focus && host.contains && host.contains(document.activeElement));
  host.innerHTML = tagListInner(id);
  if(!inside || !host.querySelectorAll) return;
  const button = Array.from(host.querySelectorAll('.tag-btn'))
    .find(el => el.dataset.act === focus[0] && el.dataset.tag === focus[1] && !el.disabled);
  const target = button || host.querySelector('.tag-add');
  if(target && target.focus) target.focus();
}

/* Show `value` (after a save, a failed save, Discard or a refresh); no onChange.
   The same list is not redrawn, so a keyboard user keeps the focus on the control
   they used (the save round trip returns what the chips already show); a different
   one redraws and gives the focus back to the control it was on. */
function tagListSet(id, value){
  if(!tagLists[id]) return;
  const next = Array.isArray(value) ? value.slice() : [];
  if(JSON.stringify(next) === JSON.stringify(tagLists[id].value)) return;
  const host = typeof document !== 'undefined' && document.getElementById ? document.getElementById(id) : null;
  const active = host && host.contains && host.contains(document.activeElement) ? document.activeElement : null;
  const focus = active ? (active.dataset && active.dataset.act ? [active.dataset.act, active.dataset.tag] : ['add', '']) : null;
  tagLists[id].value = next;
  tagListDraw(id, focus);
}

function tagListAct(id, act, tag){
  const state = tagLists[id];
  if(!state) return;
  const next = tagListApply(state.value, act, tag);
  const changed = JSON.stringify(next) !== JSON.stringify(state.value);
  state.value = next;
  tagListDraw(id, [act, tag]);        /* also puts the select back on "Add" */
  if(changed && state.onChange) state.onChange(next.slice());
}
