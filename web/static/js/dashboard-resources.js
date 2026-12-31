/* ============================================================
   dashboard-resources.js — Resources, and the few on top of More
   (web/resources.py): GET /api/resources, polled only while one of the two is
   visible. Numbers are written the way the game writes them (fmtGame).
   ============================================================ */
const RES_POLL_MS=5000;
const RES_READ_MAX_MS=60000;
let _resTimer=null, _resBusy=false;
let _resSeen=null;          // {tab: read time} of the last reply
let _resWait=null;          // {before: _resSeen at the tap, timer} while "Read all now" runs

function _resIcon(icon){
  return icon ? `<img class="res-icon" src="/static/images/game/${encodeURIComponent(icon)}.png" alt="">`
              : '<span class="res-icon none" aria-hidden="true">?</span>';
}
function _resVal(value){
  return `<span class="res-val${value===0?' res-zero':''}">${fmtGame(value)}</span>`;
}
function _resItem(row,showAge){
  let sub='';
  /* XP counts from level 0, so "of" is the total for the next level and the share is of this level only. */
  if(row.need) sub=`<div class="res-sub">of ${fmtGame(row.need)}</div>`
    +(row.fraction==null?'':`<div class="res-sub">${Math.floor(row.fraction*100)}% through level ${esc(row.level)}</div>`);
  else if(row.level!=null) sub=`<div class="res-sub">level ${esc(row.level)}</div>`;
  if(showAge===true && row.age_s!=null) sub+=`<div class="res-sub">read ${fmtAgo(row.age_s)} ago</div>`;
  const icon=row.slug==='level'?'<span class="res-icon none" aria-hidden="true">Lv</span>':_resIcon(row.icon);
  return `<div class="res-item">${icon}<div><div class="res-name">${esc(row.name)}</div>${_resVal(row.value)}${sub}</div></div>`;
}
function _resBody(group){
  if(!group.rows.length) return '<div class="card-note">Not read since the bot started. Use "Read all now".</div>';
  if(!_resOres(group)) return `<div class="res-grid">${group.rows.map(row=>_resItem(_resShort(group,row))).join('')}</div>`;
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
  if(group.live_age_s!=null) parts.push('updated on the mine '+fmtAgo(group.live_age_s)+' ago');
  if(group.note) parts.push(group.note);
  return parts.join(', ');
}
/* A card's title already says "Bomb" or "Veins". */
function _resShort(group,row){
  return {...row,name:group.id==='bombs'?row.name.replace(/ Bomb$|^Bomb of /,''):group.id==='chests'?row.name.replace(/ Veins$/,''):row.name};
}
const RES_ON_MORE=[['account','gold'],['account','gems'],['bombs','exp'],['chests','skill_points']];
function renderMoreResources(data){
  const box=document.getElementById('more-resources');
  if(!box||!data||!data.groups) return;
  const groups=[{id:'account',rows:data.account},...data.groups];
  _resSet(box,RES_ON_MORE.map(([id,slug])=>((groups.find(group=>group.id===id)||{}).rows||[]).find(row=>row.slug===slug)).filter(Boolean).map(row=>_resItem(row)).join(''));
}
const _resOres=group=>group.id.startsWith('ores_');
/* The ore tables are long: on a phone only the newest world is open. */
function _resCard(group,newest){
  const id=esc(group.id), title=`<h2 class="card-title">${esc(group.title)}</h2>`, age=`<span class="res-age" id="res-age-${id}"></span>`, body=`<div class="card-body" id="res-body-${id}"></div>`;
  if(!_resOres(group)) return `<div class="card"><div class="card-hdr static">${title}${age}</div>${body}</div>`;
  const open=group===newest||window.innerWidth>=1100;
  return `<div class="card"><details class="wf-demand"${open?' open':''}><summary>${title}${age}<span class="card-toggle">${icon('chevron-down')}</span></summary>${body}</details></div>`;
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
  if(box) _resSet(box,data.groups.map(group=>_resCard(group,data.groups.filter(_resOres).at(-1))).join(''));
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
function _resVisible(){return ['resources','more'].includes(currentView()) && !document.hidden;}
async function refreshResources(){
  clearTimeout(_resTimer);
  if(!_resVisible() || _resBusy) return;
  _resBusy=true;
  try{
    const reply=await fetch('/api/resources',{cache:'no-store'});
    const data=await reply.json();
    renderResources(data);
    renderMoreResources(data);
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
