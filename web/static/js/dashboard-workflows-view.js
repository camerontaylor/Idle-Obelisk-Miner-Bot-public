/* ============================================================
   dashboard-workflows-view.js — the Workflows page, drawn with Preact
   A row says what the workflow waits for and what it did last; a tap on it opens a
   sheet with the rest. A workflow that an activity switches (RUN_WORKFLOWS) leads
   to that activity: one switch per activity (docs/DASHBOARD_REDESIGN.md).
   ============================================================ */
const workflowsStore=createWorkflowsStore({send:command=>cmd(command),say:text=>showToast(text)});
const useWorkflows=()=>useStore(workflowsStore);

function WorkflowSwitch({row,resting}){
  const activity=RUN_WORKFLOWS[row.slug];
  if(activity) return html`<button type="button" class="wf-policy" data-on=${String(row.on)} onClick=${()=>{workflowsStore.close();runGoto(row.slug);}}
    aria-label=${`${row.name}: ${row.on?'on':'off'}. Switched ${activity.by?`by ${activity.by}`:`with ${activity.name} `}in Plan, Run`}>${row.on?'On':'Off'}<${Icon} href="#i-chevron-right" /></button>`;
  return html`<${Switch} label=${row.name} on=${row.on} disabled=${!!resting} onToggle=${()=>workflowsStore.toggle(row.slug)} />`;
}

function WorkflowRow({row,resting}){
  return html`<div class=${`row wf-row ${row.state}`} data-wf=${row.slug}>
    <button type="button" class="row-open" onClick=${()=>workflowsStore.open(row.slug)}><span class="row-main">
      <span class="row-name">${row.name}${row.state?html` <span class=${`chip ${row.state==='running'?'on':'warn'}`}>${row.state==='running'?'Running':'Waiting its turn'}</span>`:null}</span>
      ${row.demand?null:html`<span class="row-sub">${row.when}${row.next?`, ${row.next}`:''}</span>`}
      <span class="row-last">${row.last}${row.today>1?`, ${fmtCount(row.today)} today`:''}</span></span></button>
    ${row.stars?null:html`<button type="button" class="icon-btn" aria-label=${`Run ${row.name} now`} onClick=${()=>workflowsStore.run(row.slug)}><${Icon} href="#i-play" /></button>`}
    ${row.demand?null:html`<${WorkflowSwitch} row=${row} resting=${resting} />`}</div>`;
}

const WorkflowFact=({name,children})=>children===''||children==null?null:html`<div><dt>${name}</dt><dd>${children}</dd></div>`;
function WorkflowSheet({row}){
  const now=Date.now()/1000, close=workflowsStore.close;
  return html`<${Sheet} title=${row.name} opener=${`[data-wf="${row.slug}"] .row-open`} onClose=${close}>
    <div class="sheet-body"><p>${row.about}</p>
      <dl class="facts">
        <${WorkflowFact} name="Runs">${row.when}<//>
        <${WorkflowFact} name="Next">${row.queuedFor||row.next.replace(/^next:? (in )?/,(all,later)=>later?'In ':'')}<//>
        <${WorkflowFact} name="Last result">${row.last}<//>
        <${WorkflowFact} name="Today">${row.today?nowCount(row.today,'result'):''}<//>
        <${WorkflowFact} name="Last run">${row.ranAt?`${fmtAgo(now-row.ranAt)} ago${row.ended?`. ${row.ended}`:''}`:row.stars?row.ended:''}<//>
        <${WorkflowFact} name="Since the start">${row.stars?`${nowCount(row.taps,'tap')}, ${fmtCount(row.skipped)} skipped because of other input`:row.runs?nowCount(row.runs,'run'):''}<//>
        <${WorkflowFact} name="Started late">${row.late>=5?`by ${fmtAgo(row.late)}, last time`:''}<//>
      </dl></div>
    <div class="sheet-foot"><button type="button" class="btn quiet" data-sheet-close>Close</button>
      ${row.stars?null:html`<button type="button" class="btn primary" onClick=${()=>{if(workflowsStore.run(row.slug)) close();}}>Run now</button>`}</div>
  <//>`;
}

function WorkflowsPage(){
  const {lists,resting,loaded}=useWorkflows();
  if(!loaded) return html`<div class="card"><p class="dim">Waiting for the bot…</p></div>`;
  const rows=slugs=>slugs.map(slug=>{const row=workflowsStore.row(slug);return row&&html`<${WorkflowRow} key=${slug} row=${row} resting=${resting[slug]} />`;});
  return html`<div class="card"><div class="card-hdr static"><h2 class="card-title">On</h2>
      <button type="button" class="btn quiet" onClick=${()=>cmd('reload_cfg')} title="Use saved workflow edits once the running workflow has finished">Reload</button></div>
      ${rows(lists.on)}${lists.on.length?null:html`<p class="dim">Nothing is on.</p>`}</div>
    ${lists.off.length?html`<div class="card"><div class="card-hdr static"><h2 class="card-title">Off</h2></div>${rows(lists.off)}</div>`:null}
    ${lists.demand.length?html`<div class="card"><details class="wf-demand"><summary><span>On demand (${lists.demand.length})</span><${Chevron} /></summary>
      ${rows(lists.demand)}</details></div>`:null}`;
}
function WorkflowSheets(){
  const row=workflowsStore.row(useWorkflows().open);
  return row?html`<${WorkflowSheet} key=${row.slug} row=${row} />`:null;
}

/* ---------- start ---------- */
if(typeof document!=='undefined'&&document.addEventListener){
  document.addEventListener('DOMContentLoaded',()=>{
    render(html`<${WorkflowsPage} />`,document.getElementById('workflows-page'));
    mountSheets('workflow-sheets',WorkflowSheets);
    holdWhileTouched('#workflows-page',workflowsStore);
    const seen=()=>currentView()==='workflows'||workflowsStore.get().open!=null;
    onViewChange(view=>{if(view==='workflows') workflowsStore.arrange(nowStore.get().bot);});
    nowStore.subscribe(()=>{const {bot}=nowStore.get();if(bot&&seen()) workflowsStore.take(bot);});
  });
}
