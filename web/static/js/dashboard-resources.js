/* ============================================================
   Resources tab (web/resources.py): GET /api/resources, polled only while the
   tab is visible. Numbers are written the way the game writes them.
   ============================================================ */
const RES_POLL_MS=5000;
const RES_READ_MAX_MS=60000;
let _resTimer=null, _resBusy=false;
let _resSeen=null;          // {tab: read time} of the last reply
let _resWait=null;          // {before: _resSeen at the tap, timer} while "Read all now" runs

/* 15366 -> "15366", 137000 -> "137e3", 1.09e12 -> "1.09e12" */
function fmtGame(value){
  if(typeof value!=='number' || !isFinite(value)) return '—';
  if(Math.abs(value)<1e5) return String(Math.round(value));
  let exp=Math.floor(Math.log10(Math.abs(value))/3)*3;
  let digits=(value/10**exp).toPrecision(3);
  if(Math.abs(Number(digits))>=1000){exp+=3;digits=(value/10**exp).toPrecision(3);}
  return digits+'e'+exp;
}
function _resIcon(icon){
  return icon ? `<img class="res-icon" src="/static/images/game/${encodeURIComponent(icon)}.png" alt="">`
              : '<span class="res-icon none" aria-hidden="true">?</span>';
}
function _resVal(value){
  return `<span class="res-val${value===0?' res-zero':''}">${fmtGame(value)}</span>`;
}
function _resItem(row,showAge){
  let sub='';
  if(row.need) sub=`<div class="res-sub">of ${fmtGame(row.need)}${row.fraction==null?'':` (${Math.floor(row.fraction*100)}%)`}</div>`;
  else if(row.level!=null) sub=`<div class="res-sub">level ${esc(row.level)}</div>`;
  if(showAge===true && row.age_s!=null) sub+=`<div class="res-sub">read ${fmtAgo(row.age_s)} ago</div>`;
  const icon=row.slug==='level'?'<span class="res-icon none" aria-hidden="true">Lv</span>':_resIcon(row.icon);
  return `<div class="res-item">${icon}<div><div class="res-name">${esc(row.name)}</div>${_resVal(row.value)}${sub}</div></div>`;
}
function _resBody(group){
  if(!group.rows.length) return '<div class="card-note">Not read since the bot started. Use "Read all now".</div>';
  if(!group.id.startsWith('ores_')) return `<div class="res-grid">${group.rows.map(row=>_resItem(row)).join('')}</div>`;
  return '<table class="res-table"><thead><tr><th></th><th>Ore</th><th>Bars</th></tr></thead><tbody>'
    +group.rows.map(row=>`<tr><td class="res-name">${esc(row.name)}</td><td>${_resIcon(row.icon)}${_resVal(row.value)}</td>`
      +`<td>${_resIcon(row.bar_icon)}${_resVal(row.bars)}</td></tr>`).join('')+'</tbody></table>';
}
/* The bombs are read by different workflows, so their card shows the oldest read. */
function _resAge(group){
  const ages=group.rows.map(row=>row.age_s).filter(age=>age!=null);
  const age=group.age_s!=null?group.age_s:(ages.length?Math.max(...ages):null);
  const parts=[];
  if(group.capacity) parts.push('capacity '+fmtGame(group.capacity));
  if(age!=null) parts.push((group.age_s==null?'oldest read ':'read ')+fmtAgo(age)+' ago');
  if(group.note) parts.push(group.note);
  return parts.join(', ');
}
/* Only markup that changed is replaced, so icons do not reload and a text
   selection survives the polling. */
function _resSet(el,html){
  if(el && el._resHtml!==html){el._resHtml=html;el.innerHTML=html;}
}
function renderResources(data){
  const status=document.getElementById('res-status');
  if(!data || data.error && !data.groups){
    if(status){status.textContent='Could not load: '+((data&&data.error)||'no data');status.classList.add('error');}
    return;
  }
  _resSet(document.getElementById('res-account'),data.account.map(row=>_resItem(row,true)).join(''));
  const box=document.getElementById('res-groups');
  if(box) _resSet(box,data.groups.map(group=>`<div class="card"><div class="card-hdr static"><div class="card-title">${esc(group.title)}</div>`
    +`<span class="res-age" id="res-age-${esc(group.id)}"></span></div><div class="card-body" id="res-body-${esc(group.id)}"></div></div>`).join(''));
  for(const group of data.groups){
    const age=document.getElementById('res-age-'+group.id);
    if(age) age.textContent=_resAge(group);
    _resSet(document.getElementById('res-body-'+group.id),_resBody(group));
  }
  _resSeen=Object.fromEntries(data.groups.filter(group=>group.id!=='bombs').map(group=>[group.id,group.read_ts]));
  // "Read all now" is done when every panel tab has a newer read than at the tap.
  if(!_resWait || Object.keys(_resSeen).every(tab=>_resSeen[tab]!==_resWait.before[tab])) _resReadDone();
  if(status){
    const reading=!!_resWait;
    status.textContent=reading?'Waiting for the bot to read the panel…':(data.error?'Last panel read failed: '+data.error:'');
    status.classList.toggle('error',!reading && !!data.error);
  }
}
function _resReadDone(){
  if(_resWait) clearTimeout(_resWait.timer);
  _resWait=null;
  const button=document.getElementById('res-read');
  if(button) button.disabled=false;
}
function readResources(){
  if(_resWait || !_resSeen || cmd('wf_run:currency_panel')===false) return;
  // The timer frees the button also when the bot stops answering.
  _resWait={before:_resSeen,timer:setTimeout(_resReadDone,RES_READ_MAX_MS)};
  const button=document.getElementById('res-read');
  if(button) button.disabled=true;
  refreshResources();
}
function _resVisible(){return currentView()==='resources' && !document.hidden;}
async function refreshResources(){
  clearTimeout(_resTimer);
  if(!_resVisible() || _resBusy) return;
  _resBusy=true;
  try{
    const reply=await fetch('/api/resources',{cache:'no-store'});
    renderResources(await reply.json());
  }catch(err){
    renderResources({error:'the bot cannot be reached'});
  }finally{
    _resBusy=false;
  }
  if(_resVisible()) _resTimer=setTimeout(refreshResources,RES_POLL_MS);
}
onViewChange(refreshResources);
document.addEventListener('visibilitychange',refreshResources);
document.addEventListener('DOMContentLoaded',refreshResources);
