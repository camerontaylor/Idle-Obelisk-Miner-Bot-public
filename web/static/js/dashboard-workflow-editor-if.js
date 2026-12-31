/* ============================================================
   dashboard-workflow-editor-if.js — If / ElseIf / Else blocks
   ============================================================
   Rendering + mutations for the `if` block-step, condition editor,
   and the collapse/expand UI (state persisted in localStorage).
*/

/* ---- Collapse state ---- */
let _ifCollapsedSet = null;
function _loadIfCollapsed(){
  if(_ifCollapsedSet) return _ifCollapsedSet;
  try { _ifCollapsedSet = new Set(JSON.parse(localStorage.getItem(WFE_IF_COLLAPSED_KEY)||'[]')); }
  catch(e){ _ifCollapsedSet = new Set(); }
  return _ifCollapsedSet;
}
function _saveIfCollapsed(){
  try { localStorage.setItem(WFE_IF_COLLAPSED_KEY, JSON.stringify(Array.from(_ifCollapsedSet||[]))); } catch(e){}
}
function _isIfCollapsed(slug, path){ return _loadIfCollapsed().has(slug+':'+path); }

function toggleIfCollapse(slug, path, btn, ev){
  if(ev){ ev.stopPropagation(); ev.preventDefault(); }
  const set = _loadIfCollapsed();
  const key = slug+':'+path;
  const block = btn.closest('.wfe-if-block');
  if(!block) return;
  if(set.has(key)){
    set.delete(key);
    block.classList.remove('wfe-collapsed');
    btn.textContent = '\u25BE';
    btn.title = 'Collapse block';
  } else {
    set.add(key);
    block.classList.add('wfe-collapsed');
    btn.textContent = '\u25B8';
    btn.title = 'Expand block';
  }
  _saveIfCollapsed();
}

function _ensureIfStyles(){
  if(document.getElementById('wfe-if-collapse-styles')) return;
  const s = document.createElement('style');
  s.id = 'wfe-if-collapse-styles';
  s.textContent = `
    .wfe-if-block.wfe-collapsed > .wfe-if-body { display:none; }
    .wfe-if-collapse-btn {
      cursor:pointer; background:none; border:1px solid transparent;
      color:var(--text-dim,#888); font-size:.7rem; padding:0 4px;
      margin-right:4px; border-radius:3px; line-height:1;
    }
    .wfe-if-collapse-btn:hover { color:var(--accent,#4a9); border-color:var(--border,#333); }
  `;
  document.head.appendChild(s);
}

/* ---- Render ---- */
function renderIfStep(step, path, slug){
  _ensureIfStyles();
  const isDis = !!step._disabled;
  const depth = _pathDepth(path);
  const branches = Array.isArray(step.branches) ? step.branches : [];
  const elseSteps = Array.isArray(step.else_steps) ? step.else_steps : null;
  const onMissing = step.on_missing_template || 'false';
  const collapsed = _isIfCollapsed(slug, path);

  let h = `<div class="wfe-step wfe-if-block${isDis?' disabled':''}${collapsed?' wfe-collapsed':''}" draggable="true" data-path="${esc(path)}" data-slug="${esc(slug)}" ondragstart="onStepDragStart(event)" ondragend="onStepDragEnd(event)" ondragover="onStepDragOver(event)" ondrop="onStepDrop(event)" ondragleave="onStepDragLeave(event)">`;
  /* Header */
  h += `<div class="wfe-step-hdr">`;
  h += `<span class="wfe-step-drag" title="Drag to reorder">\u2630</span>`;
  h += `<button class="wfe-if-collapse-btn" onclick="toggleIfCollapse(${jsArg(slug)},${jsArg(path)},this,event)" title="${collapsed?'Expand':'Collapse'} block">${collapsed?'\u25B8':'\u25BE'}</button>`;
  h += `<span class="wfe-step-num">${_pathDisplayNum(path)}</span>`;
  h += `<span class="wfe-step-type wfe-if-label">\u2756 If / ElseIf / Else</span>`;
  h += `<div class="wfe-step-controls">`;
  h += `<button class="wfe-step-btn toggle-dis" onclick="toggleStepDisabled(${jsArg(slug)},${jsArg(path)})" title="${isDis?'Enable':'Disable'} block">${isDis?'\u25C9':'\u25CE'}</button>`;
  h += `<button class="wfe-step-btn move" onclick="moveStep(${jsArg(slug)},${jsArg(path)},-1)" title="Move up">\u25B2</button>`;
  h += `<button class="wfe-step-btn move" onclick="moveStep(${jsArg(slug)},${jsArg(path)},1)" title="Move down">\u25BC</button>`;
  h += `<button class="wfe-step-btn copy" onclick="copyStep(${jsArg(slug)},${jsArg(path)})" title="Duplicate block">\u29C9</button>`;
  h += `<button class="wfe-step-btn del" onclick="delStep(${jsArg(slug)},${jsArg(path)})" title="Delete">\u2715</button>`;
  h += `</div></div>`;

  /* Note field (always visible, also when collapsed) */
  h += _renderStepNote(step, path);

  /* Collapsible body */
  h += `<div class="wfe-if-body">`;

  /* Block-level options */
  h += `<div class="wfe-if-options">`;
  h += `<label>On missing template:</label>`;
  h += `<select data-ifopt="on_missing_template" data-step-path="${esc(path)}" data-wfe-default="false">`;
  h += `<option value="false" ${onMissing==='false'?'selected':''}>condition = false (continue)</option>`;
  h += `<option value="fail_wf" ${onMissing==='fail_wf'?'selected':''}>fail workflow (abort)</option>`;
  h += `</select>`;
  h += `<button class="btn wfe-mini" onclick="addElseIf(${jsArg(slug)},${jsArg(path)})" title="Add an ElseIf branch">+ ElseIf</button>`;
  if(elseSteps===null){
    h += `<button class="btn wfe-mini" onclick="addElseBranch(${jsArg(slug)},${jsArg(path)})" title="Add Else branch">+ Else</button>`;
  }
  h += `</div>`;

  /* Ensure at least one branch exists visually */
  const shownBranches = branches.length > 0 ? branches : [{condition:{kind:'template_visible',template:'',roi:[0,0,900,1600],threshold:0.8}, steps:[]}];

  shownBranches.forEach((br, bi)=>{
    const brPath = `${path}.branches.${bi}`;
    const cond = br.condition || {};
    const label = bi === 0 ? 'IF' : `ELSEIF #${bi}`;
    h += `<div class="wfe-if-branch">`;
    h += `<div class="wfe-if-branch-hdr"><span class="wfe-if-branch-label">${label}</span>`;
    if(bi > 0){
      h += `<button class="wfe-step-btn del" style="margin-left:auto" onclick="delBranch(${jsArg(slug)},${jsArg(path)},${bi})" title="Remove this ElseIf">\u2715</button>`;
    } else {
      h += `<div style="flex:1"></div>`;
    }
    h += `</div>`;
    h += renderConditionEditor(cond, `${brPath}.condition`);
    const brStepsPath = `${brPath}.steps`;
    h += `<div class="wfe-branch-steps wfe-steps-list" data-container-path="${esc(brStepsPath)}" data-slug="${esc(slug)}" ondragover="onContainerDragOver(event)" ondrop="onContainerDrop(event)" ondragleave="onContainerDragLeave(event)">`;
    (br.steps||[]).forEach((s, si)=>{
      h += renderStep(s, `${brStepsPath}.${si}`, slug);
    });
    h += `</div>`;
    h += renderAddStepRow(slug, brStepsPath, depth+1);
    h += `</div>`;
  });

  if(elseSteps !== null){
    const elsePath = `${path}.else_steps`;
    h += `<div class="wfe-if-branch wfe-if-else">`;
    h += `<div class="wfe-if-branch-hdr"><span class="wfe-if-branch-label">ELSE</span>`;
    h += `<button class="wfe-step-btn del" style="margin-left:auto" onclick="delElseBranch(${jsArg(slug)},${jsArg(path)})" title="Remove Else">\u2715</button>`;
    h += `</div>`;
    h += `<div class="wfe-branch-steps wfe-steps-list" data-container-path="${esc(elsePath)}" data-slug="${esc(slug)}" ondragover="onContainerDragOver(event)" ondrop="onContainerDrop(event)" ondragleave="onContainerDragLeave(event)">`;
    (elseSteps||[]).forEach((s, si)=>{
      h += renderStep(s, `${elsePath}.${si}`, slug);
    });
    h += `</div>`;
    h += renderAddStepRow(slug, elsePath, depth+1);
    h += `</div>`;
  }

  /* Sleep after block */
  h += `<div class="wfe-fields" style="margin-top:6px">`;
  h += renderField({k:'sleep_after', label:'Sleep After (s)', type:'num', step:0.05}, step.sleep_after, slug, `${path}.sleep_after`, false, false, path);
  h += _renderCommonFields(step, slug, path);
  h += `</div>`;

  h += `</div>`; /* /.wfe-if-body */
  h += `</div>`;
  return h;
}

function renderConditionEditor(cond, condPath){
  cond = cond || {};
  const kind = cond.kind || 'template_visible';
  const lvlEnabled = _detectLevelEnabled();
  let h = `<div class="wfe-cond" data-cond-path="${esc(condPath)}">`;
  h += `<div class="wfe-cond-row">`;
  h += `<label>Condition</label>`;
    h += `<select data-cond-field="kind" data-wfe-default="template_visible" data-prev-kind="${esc(kind)}" onchange="onConditionKindChange(this)">`;
  if(!wfeKnownConditionKind(kind)){
    h += `<option value="${esc(kind)}" selected>(removed, never true) ${esc(kind)}</option>`;
  }
  CONDITION_KINDS.forEach(k=>{
    const disabled = k.needsLevel && !lvlEnabled ? 'disabled' : '';
    const tip = (k.needsLevel && !lvlEnabled) ? ' title="Detect Level feature is disabled — enable it in Settings"' : '';
    const sel = (kind === k.value) ? 'selected' : '';
    h += `<option value="${k.value}" ${disabled} ${sel}${tip}>${esc(k.label)}${k.needsLevel && !lvlEnabled ? ' (disabled)' : ''}</option>`;
  });
  h += `</select></div>`;

  if(CONDITION_COMBINATORS.includes(kind)){
    /* Combinator children are edited as JSON; any depth up to 6 levels. */
    const key = kind === 'not' ? 'condition' : 'conditions';
    const val = cond[key] != null ? cond[key] : (kind === 'not' ? {kind:'last_step_ok'} : []);
    const json = JSON.stringify(val, null, 1);
    const rows = Math.min(14, Math.max(3, json.split('\n').length));
    const what = kind === 'not' ? 'one condition object' : 'a list of condition objects';
    if(kind !== 'not') h += `<div class="wfe-cond-warn">Checked in order, stops early: list stateful kinds (delve_active) first.</div>`;
    h += `<div class="wfe-cond-row" style="align-items:flex-start"><label title="${esc(what)}, e.g. {&quot;kind&quot;:&quot;floor_gte&quot;,&quot;value&quot;:30}; combinators nest. Children are checked in order and stop early (ALL at the first false, ANY at the first true): list stateful kinds such as delve_on FIRST or they skip updates">${kind==='not'?'Condition':'Conditions'} (JSON)</label>`;
    h += `<textarea data-cond-json="${key}" rows="${rows}" spellcheck="false" style="flex:1;font-family:monospace;font-size:.6rem">${esc(json)}</textarea></div>`;
  } else if(kind === 'template_visible' || kind === 'template_not_visible'){
    h += `<div class="wfe-cond-row"><label>Template</label>`;
    h += _renderTplPicker(cond.template, `data-cond-field="template"`);
    h += `</div>`;
    const roiStr = Array.isArray(cond.roi) ? cond.roi.join(', ') : (cond.roi || '');
    h += `<div class="wfe-cond-row"><label>ROI</label><input data-cond-field="roi" data-ftype="roi" value="${esc(roiStr)}" placeholder="x1, y1, x2, y2"></div>`;
    h += `<div class="wfe-cond-row"><label>Threshold</label><input type="number" data-cond-field="threshold" data-ftype="num" data-wfe-default="0.8" step="0.01" value="${cond.threshold!=null?cond.threshold:0.8}"></div>`;
    const prev = !!cond.use_prev_screenshot;
    h += `<div class="wfe-cond-row" title="Reuse the last workflow screenshot (a few seconds old at most) instead of capturing a new one"><label>Use Prev Screenshot</label><select data-cond-field="use_prev_screenshot" data-wfe-default="false"><option value="false"${prev?'':' selected'}>false</option><option value="true"${prev?' selected':''}>true</option></select></div>`;
  } else if(kind === 'bomb_count_gt'){
    const bombs = ['gem','cherry','battery','d20','basic','chain','exp','mega','infinity','founders'];
    const bomb = cond.bomb != null ? String(cond.bomb) : '';
    h += `<div class="wfe-cond-row"><label>Bomb</label><select data-cond-field="bomb" data-wfe-default=""><option value=""${bomb===''?' selected':''}>(unset)</option>${bombs.map(b=>`<option value="${b}"${bomb===b?' selected':''}>${b}</option>`).join('')}</select></div>`;
    h += `<div class="wfe-cond-row"><label>Value</label><input type="text" inputmode="decimal" data-cond-field="value" data-ftype="bombvalue" value="${esc(cond.value!=null?cond.value:'')}" placeholder="excess (Bomb Stock setting)"></div>`;
  } else if(kind === 'floor_eq' || kind === 'floor_gte' || kind === 'floor_lte'){
    h += `<div class="wfe-cond-row"><label>Floor</label><input type="number" data-cond-field="value" data-ftype="num" data-wfe-default="" step="1" value="${cond.value!=null?esc(cond.value):''}"></div>`;
    h += `<div class="wfe-cond-warn">False while the floor is unknown or stale (Floor tile shows "?").</div>`;
  } else if(kind === 'level_eq' || kind === 'level_gte' || kind === 'level_lte'){
    h += `<div class="wfe-cond-row"><label>Value</label><input type="number" data-cond-field="value" data-ftype="num" data-wfe-default="" step="1" value="${cond.value!=null?esc(cond.value):''}"></div>`;
    if(!lvlEnabled){
      h += `<div class="wfe-cond-warn">\u26A0 Detect Level is disabled — this condition will always be false at runtime.</div>`;
    }
  }

  h += `</div>`;
  return h;
}

/* ---- Mutations ---- */
function addElseIf(slug, ifPath){
  collectWorkflows();
  const step = _walkStep(wfeData[slug], ifPath);
  if(!step || step.type !== 'if') return;
  if(!Array.isArray(step.branches)) step.branches = [];
  const branch = {condition:{kind:'template_visible', template:'', roi:[0,0,900,1600], threshold:0.8}, steps:[]};
  step.branches.push(_wfeMarkForcedDeep(branch));
  renderWorkflowEditor();
}
function delBranch(slug, ifPath, branchIdx){
  collectWorkflows();
  const step = _walkStep(wfeData[slug], ifPath);
  if(!step || step.type !== 'if') return;
  if(!Array.isArray(step.branches) || branchIdx<=0 || branchIdx>=step.branches.length) return;
  step.branches.splice(branchIdx, 1);
  renderWorkflowEditor();
}
function addElseBranch(slug, ifPath){
  collectWorkflows();
  const step = _walkStep(wfeData[slug], ifPath);
  if(!step || step.type !== 'if') return;
  step.else_steps = [];
  renderWorkflowEditor();
}
function delElseBranch(slug, ifPath){
  collectWorkflows();
  const step = _walkStep(wfeData[slug], ifPath);
  if(!step || step.type !== 'if') return;
  step.else_steps = null;
  renderWorkflowEditor();
}

/* Change a condition's kind in place. Into all/any/not the previous
   condition is wrapped (all <-> any keeps the list, not <-> all/any moves the
   children); leaving a combinator drops its children. */
function _morphCondition(obj, prevKind, kind){
  const prev = JSON.parse(JSON.stringify(obj));
  if(prevKind) prev.kind = prevKind;
  const wasComb = CONDITION_COMBINATORS.includes(prev.kind);
  if(prev.kind === kind) return;
  Object.keys(obj).forEach(k=>delete obj[k]);
  obj.kind = kind;
  if(kind === 'all' || kind === 'any'){
    if(prev.kind === 'all' || prev.kind === 'any') obj.conditions = Array.isArray(prev.conditions) ? prev.conditions : [];
    else if(prev.kind === 'not') obj.conditions = prev.condition ? [prev.condition] : [];
    else obj.conditions = [prev];
  } else if(kind === 'not'){
    obj.condition = prev;
  } else if(!wasComb){
    /* leaf -> leaf: keep the fields the kinds share (template, roi, value, ...) */
    Object.keys(prev).forEach(k=>{ if(k !== 'kind') obj[k] = prev[k]; });
  }
}

function onConditionKindChange(sel){
  /* Collect first so the kind change persists into wfeData, then re-render
     to swap dynamic fields. */
  collectWorkflows();
  const condBox = sel.closest('.wfe-cond');
  if(!condBox) return;
  const condPath = condBox.dataset.condPath;
  const slug = condBox.closest('.wfe-wf-body')?.dataset.wfkey;
  if(!slug || !condPath) return;
  const obj = _resolveFromSteps(wfeData[slug], condPath);
  if(obj && typeof obj === 'object'){
    _morphCondition(obj, sel.dataset.prevKind || '', sel.value);
    _wfeMarkForcedDeep(obj);
    if(obj.kind === 'template_visible' || obj.kind === 'template_not_visible'){
      if(obj.template == null) obj.template = '';
      if(!Array.isArray(obj.roi)) obj.roi = [0,0,900,1600];
      if(obj.threshold == null) obj.threshold = 0.8;
    } else if(['level_eq','level_gte','level_lte','floor_eq','floor_gte','floor_lte'].includes(obj.kind)){
      if(obj.value == null) obj.value = 1;
    } else if(obj.kind === 'bomb_count_gt'){
      if(obj.bomb == null) obj.bomb = 'gem';
    }
  }
  renderWorkflowEditor();
}
