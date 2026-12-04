/* ============================================================
   dashboard-inspector.js — Recognition inspector card
   Matches a template against the cached screenshot or an uploaded PNG.
   Never captures a frame (see web/inspector_api.py).
   ============================================================ */

let inspectorTemplatesLoaded=false;

function inspectorSummary(body){
  const d=body.detail||{};
  if(d.reason)return 'No match possible: '+d.reason.replace(/_/g,' ');
  const b=d.best, s=d.second;
  let text=(d.found?'FOUND':'below threshold')+' - score '+d.score.toFixed(4)+' (threshold '+d.threshold.toFixed(2)+')';
  if(b)text+=' | box x='+b.x+' y='+b.y+' w='+b.w+' h='+b.h+' centre '+b.cx+','+b.cy;
  if(s)text+=' | 2nd '+s.score.toFixed(4)+' at '+s.x+','+s.y;
  if(d.roi)text+=' | ROI '+d.roi.join(',');
  text+=' | source '+body.source;
  return text;
}

function inspectorForm(){
  const form=new FormData();
  form.append('template',document.getElementById('insp-template').value.trim());
  form.append('roi',document.getElementById('insp-roi').value.trim());
  form.append('threshold',document.getElementById('insp-threshold').value);
  const source=document.getElementById('insp-source').value;
  form.append('source',source);
  if(source==='upload'){
    const file=document.getElementById('insp-file').files[0];
    if(file)form.append('file',file);
  }
  return form;
}

async function runInspector(){
  const out=document.getElementById('insp-result');
  const img=document.getElementById('insp-image');
  out.textContent='Running...';
  try{
    const r=await fetch('/api/inspector/run',{method:'POST',body:inspectorForm()});
    const body=await r.json();
    if(!r.ok||!body.ok){out.textContent='Error: '+(body.error||r.status);img.style.display='none';return}
    out.textContent=inspectorSummary(body);
    img.src=body.image;img.style.display='';
  }catch(e){out.textContent='Error: '+e;img.style.display='none'}
}

async function loadInspectorTemplates(){
  if(inspectorTemplatesLoaded)return;
  try{
    const r=await fetch('/api/inspector/templates');
    const names=await r.json();
    const list=document.getElementById('insp-template-list');
    list.textContent='';
    for(const n of names){const o=document.createElement('option');o.value=n;list.appendChild(o)}
    inspectorTemplatesLoaded=true;
  }catch(e){}
}

function initInspector(){
  const run=document.getElementById('insp-run');
  if(!run)return;
  run.addEventListener('click',runInspector);
  document.getElementById('insp-source').addEventListener('change',e=>{
    document.getElementById('insp-file').style.display=e.target.value==='upload'?'':'none';
  });
  document.getElementById('insp-template').addEventListener('focus',loadInspectorTemplates);
}

initInspector();
