/* ============================================================
   dashboard-workflow-editor-tpl.js — Hierarchical template picker
   ============================================================
   Companion to dashboard-workflow-editor-core.js. Provides the
   folder-tree popup for Click-Template / If-condition template
   selects, plus a few basename helpers used elsewhere.
*/

function _tplBasename(p){
  if(!p) return p;
  const i = Math.max(p.lastIndexOf('/'), p.lastIndexOf('\\'));
  return i>=0 ? p.slice(i+1) : p;
}
let _tplPickerBtn = null;
let _tplPickerPopup = null;
const _TPL_OPEN_KEY = 'wfe.tplOpenFolders';
function _tplLoadOpenFolders(){
  try { return new Set(JSON.parse(localStorage.getItem(_TPL_OPEN_KEY)||'[]')); }
  catch(e) { return new Set(); }
}
function _tplSaveOpenFolders(set){
  try { localStorage.setItem(_TPL_OPEN_KEY, JSON.stringify(Array.from(set))); } catch(e) {}
}

function _renderTplPicker(val, attrs){
  const disp = val ? _tplBasename(val) : '\u2014 select template \u2014';
  const cls = val ? '' : 'placeholder';
  return `<span class="wfe-tpl-picker">`
    + `<button type="button" class="wfe-tpl-btn ${cls}" onclick="_tplOpenPicker(event,this)" title="${esc(val||'')}"><span>${esc(disp)}</span>${icon('chevron-down')}</button>`
    + `<input type="hidden" ${attrs} value="${esc(val||'')}">`
    + `</span>`;
}

function _tplOpenPicker(ev, btn){
  ev.stopPropagation();
  ev.preventDefault();
  if(_tplPickerBtn === btn){ _tplClosePicker(); return; }
  _tplClosePicker();
  _tplPickerBtn = btn;
  const hidden = btn.parentElement.querySelector('input[type="hidden"]');
  const cur = hidden ? hidden.value : '';
  const popup = document.createElement('div');
  popup.className = 'wfe-tpl-popup';
  popup.innerHTML = `<input class="wfe-tpl-search" placeholder="Search templates\u2026" autocomplete="off" spellcheck="false"><div class="wfe-tpl-tree"></div>`;
  document.body.appendChild(popup);
  _tplPickerPopup = popup;
  const rect = btn.getBoundingClientRect();
  /* Inside the screen from the start: focusing the search box would scroll a phone sideways. */
  popup.style.left = Math.max(4, Math.min(rect.left, document.documentElement.clientWidth - popup.offsetWidth - 4)) + window.scrollX + 'px';
  popup.style.top = (rect.bottom + window.scrollY + 2) + 'px';
  requestAnimationFrame(()=>{
    const pr = popup.getBoundingClientRect();
    if(pr.bottom > window.innerHeight - 4){
      const newTop = rect.top + window.scrollY - pr.height - 2;
      if(newTop > window.scrollY + 4) popup.style.top = newTop + 'px';
    }
  });
  const tree = popup.querySelector('.wfe-tpl-tree');
  const search = popup.querySelector('.wfe-tpl-search');
  _tplRenderTreeInto(tree, cur, '');
  search.addEventListener('input', ()=>_tplRenderTreeInto(tree, cur, search.value));
  search.addEventListener('keydown', ev=>{
    if(ev.key === 'Escape'){ _tplClosePicker(); }
    else if(ev.key === 'Enter'){
      const first = tree.querySelector('.wfe-tpl-item');
      if(first) first.click();
    }
  });
  setTimeout(()=>search.focus(), 0);
  setTimeout(()=>document.addEventListener('mousedown', _tplOutsideClick), 0);
}

function _tplOutsideClick(ev){
  if(_tplPickerPopup && !_tplPickerPopup.contains(ev.target) && !_tplPickerBtn.contains(ev.target)){
    _tplClosePicker();
  }
}

function _tplClosePicker(){
  if(_tplPickerPopup){ _tplPickerPopup.remove(); _tplPickerPopup = null; }
  _tplPickerBtn = null;
  document.removeEventListener('mousedown', _tplOutsideClick);
}

function _tplBuildTree(paths){
  const root = {folders:{}, files:[]};
  for(const p of paths){
    const parts = String(p).split('/');
    let node = root;
    for(let i=0;i<parts.length-1;i++){
      const seg = parts[i];
      if(!node.folders[seg]) node.folders[seg] = {folders:{}, files:[]};
      node = node.folders[seg];
    }
    node.files.push({name: parts[parts.length-1], full: p});
  }
  return root;
}

function _tplRenderTreeInto(container, selectedVal, query){
  const q = (query||'').trim().toLowerCase();
  if(q){
    const matches = wfeTpls.filter(p=>p.toLowerCase().includes(q));
    if(matches.length === 0){
      container.innerHTML = '<div class="wfe-tpl-empty">No templates match.</div>';
      return;
    }
    let h = '';
    for(const p of matches){
      const sel = p === selectedVal ? ' selected' : '';
      const dir = p.includes('/') ? p.slice(0, p.lastIndexOf('/')) : '';
      h += `<div class="wfe-tpl-item${sel}" data-full="${esc(p)}" onclick="_tplPickItem(event)" title="${esc(p)}">`
         + `<span>${esc(_tplBasename(p))}</span>`;
      if(dir) h += `<span class="wfe-tpl-path">${esc(dir)}</span>`;
      h += `</div>`;
    }
    container.innerHTML = h;
    return;
  }
  const tree = _tplBuildTree(wfeTpls);
  const openSet = _tplLoadOpenFolders();
  /* Only auto-expand folders containing the currently selected template.
     An empty selectedVal leaves the tree fully collapsed on open. */
  if(selectedVal){
    const parts = String(selectedVal).split('/');
    for(let i=0;i<parts.length-1;i++) openSet.add(parts.slice(0, i+1).join('/'));
  }
  container.innerHTML = _tplRenderNode(tree, '', selectedVal, openSet);
  const selEl = container.querySelector('.wfe-tpl-item.selected');
  if(selEl) selEl.scrollIntoView({block:'nearest'});
}

function _tplRenderNode(node, prefix, selectedVal, openSet){
  let h = '';
  const folderNames = Object.keys(node.folders).sort();
  for(const fn of folderNames){
    const fp = prefix ? (prefix + '/' + fn) : fn;
    const open = openSet.has(fp);
    h += `<div class="wfe-tpl-folder" data-path="${esc(fp)}" onclick="_tplToggleFolder(event)">`
       + `<span class="wfe-tpl-caret${open?' open':''}">${icon('chevron-right')}</span>${esc(fn)}</div>`;
    h += `<div class="wfe-tpl-folder-body" style="${open?'':'display:none'}">`;
    h += _tplRenderNode(node.folders[fn], fp, selectedVal, openSet);
    h += `</div>`;
  }
  const files = node.files.slice().sort((a,b)=>a.name.localeCompare(b.name));
  for(const f of files){
    const sel = f.full === selectedVal ? ' selected' : '';
    h += `<div class="wfe-tpl-item${sel}" data-full="${esc(f.full)}" onclick="_tplPickItem(event)" title="${esc(f.full)}">`
       + `<span>${esc(f.name)}</span></div>`;
  }
  return h;
}

function _tplToggleFolder(ev){
  ev.stopPropagation();
  const folder = ev.currentTarget;
  const body = folder.nextElementSibling;
  const isOpen = body && body.style.display !== 'none';
  const newOpen = !isOpen;
  if(body) body.style.display = newOpen ? '' : 'none';
  const caret = folder.querySelector('.wfe-tpl-caret');
  if(caret) caret.classList.toggle('open', newOpen);
  const fp = folder.dataset.path;
  if(fp){
    const openSet = _tplLoadOpenFolders();
    if(newOpen) openSet.add(fp); else openSet.delete(fp);
    _tplSaveOpenFolders(openSet);
  }
}

function _tplPickItem(ev){
  ev.stopPropagation();
  const item = ev.currentTarget;
  const full = item.dataset.full || '';
  if(!_tplPickerBtn) return;
  const wrap = _tplPickerBtn.parentElement;
  const hidden = wrap.querySelector('input[type="hidden"]');
  if(hidden){
    hidden.value = full;
    hidden.dispatchEvent(new Event('change', {bubbles:true}));
  }
  _tplPickerBtn.querySelector('span').textContent = full ? _tplBasename(full) : '\u2014 select template \u2014';
  _tplPickerBtn.title = full;
  _tplPickerBtn.classList.toggle('placeholder', !full);
  _tplClosePicker();
}
