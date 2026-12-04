/* ============================================================
   dashboard-incidents.js - Incident viewer card (experiment)
   Needs incident-timeline.js (pure logic) and esc() from core.
   ============================================================ */
(function(){
  const T=window.IncidentTimeline;
  const $=id=>document.getElementById(id);
  const sel=$('inc-select'), slotSel=$('inc-slot'), slider=$('inc-slider'), img=$('inc-image'),
        canvas=$('inc-canvas'), logPane=$('inc-log'), info=$('inc-info'), playBtn=$('inc-play'),
        err=$('inc-error'), dl=$('inc-download'), stage=$('inc-stage');
  let data=null, frames=[], inputs=[], log=[], clockT=0, playing=false, lastNow=0, raf=0, loadedIdx=-1, lastRange=[0,0], rows=[];

  function fmtBytes(n){return n>=1048576?(n/1048576).toFixed(1)+' MB':Math.max(1,Math.round(n/1024))+' kB';}
  function fmtTime(ts){return new Date(ts*1000).toLocaleTimeString([],{hour12:false})+'.'+String(Math.floor(ts*1000)%1000).padStart(3,'0');}
  function report(m){err.textContent=m||'';err.hidden=!m;}
  async function getJson(url){
    const r=await fetch(url);let d={};
    try{d=await r.json();}catch(e){}
    if(!r.ok)throw new Error(d.error||('HTTP '+r.status));
    return d;
  }

  async function loadList(){
    try{
      const d=await getJson('/api/incidents');
      sel.textContent='';
      const first=document.createElement('option');first.value='';first.textContent=d.bundles.length?'Pick a bundle...':'No incident bundles';sel.append(first);
      for(const b of d.bundles){
        const o=document.createElement('option');o.value=b.name;
        o.textContent=`${b.time}  ${b.auto?'[auto] ':''}${b.reason}  (${b.frames} frames, ${fmtBytes(b.bytes)})`;
        sel.append(o);
      }
      report('');
    }catch(e){report(e.message);}
  }

  async function openBundle(name){
    stop();data=null;frames=[];inputs=[];log=[];rows=[];loadedIdx=-1;
    img.removeAttribute('src');drawMarkers();logPane.textContent='';info.textContent='';
    dl.hidden=!name;
    if(!name){stage.hidden=true;return;}
    dl.href='/api/incidents/'+encodeURIComponent(name)+'/zip';
    try{
      data=await getJson('/api/incidents/'+encodeURIComponent(name));
      inputs=data.inputs.filter(e=>typeof e.ts==='number');
      log=data.log;rows=T.sortedLog(log);
      const slots=T.slotsOf(data.manifest.frames);
      slotSel.textContent='';
      for(const s of ['all',...slots]){const o=document.createElement('option');o.value=s;o.textContent=s==='all'?'All slots':s;slotSel.append(o);}
      renderLog();applySlot();stage.hidden=false;report('');
    }catch(e){report(e.message);stage.hidden=true;}
  }

  function applySlot(){
    frames=T.filterFrames(data.manifest.frames,slotSel.value);
    slider.max=Math.max(0,frames.length-1);slider.value=0;
    clockT=frames.length?frames[0].ts:0;loadedIdx=-1;
    if(!data.frames_visible)info.textContent='Screenshots are hidden (dashboard setting); markers and log only.';
    show(true);
  }

  function renderLog(){
    logPane.textContent='';
    const frag=document.createDocumentFragment();
    log.forEach((r,i)=>{
      const d=document.createElement('div');d.className='inc-line';
      d.textContent=(typeof r.ts==='number'?fmtTime(r.ts)+' ':'')+(r.msg||'');
      r._el=d;frag.append(d);
    });
    logPane.append(frag);lastRange=[0,0];
  }

  function highlightLog(t){
    const [a,b]=T.logRange(rows,t);
    if(a===lastRange[0]&&b===lastRange[1])return;
    for(let i=lastRange[0];i<lastRange[1];i++)rows[i]._el.classList.remove('inc-hot');
    for(let i=a;i<b;i++)rows[i]._el.classList.add('inc-hot');
    lastRange=[a,b];
    if(b>a){const el=rows[a]._el;logPane.scrollTop=el.offsetTop-logPane.clientHeight/3;}
  }

  function drawMarkers(){
    const w=img.naturalWidth||0,h=img.naturalHeight||0;
    const fw=(frames[loadedIdx]&&frames[loadedIdx].w)||w, fh=(frames[loadedIdx]&&frames[loadedIdx].h)||h;
    if(!w||!h||!fw||!fh){canvas.width=canvas.height=1;return;}
    canvas.width=w;canvas.height=h;
    const ctx=canvas.getContext('2d');ctx.clearRect(0,0,w,h);
    const sx=w/fw, sy=h/fh, r=Math.max(6,w*0.025);
    for(const a of T.activeInputs(inputs,clockT)){
      ctx.globalAlpha=a.alpha;ctx.lineWidth=Math.max(2,w*0.005);
      ctx.strokeStyle='#ff3b30';ctx.fillStyle='rgba(255,59,48,0.35)';
      const p=a.points;
      if(p.length>1){ctx.beginPath();ctx.moveTo(p[0].x*sx,p[0].y*sy);for(const q of p.slice(1))ctx.lineTo(q.x*sx,q.y*sy);ctx.stroke();}
      for(const q of p){ctx.beginPath();ctx.arc(q.x*sx,q.y*sy,q.end?r*0.6:r,0,Math.PI*2);ctx.fill();ctx.stroke();}
    }
    ctx.globalAlpha=1;
  }

  // Show the frame at clockT (the newest frame at or before it) with markers and log sync.
  function show(force){
    if(!data)return;
    const idx=T.frameIndexAt(frames,clockT);
    if(idx<0){info.textContent=info.textContent||'No frames for this slot.';drawMarkers();highlightLog(clockT);return;}
    slider.value=idx;
    if((idx!==loadedIdx||force)&&data.frames_visible){
      loadedIdx=idx;
      img.src='/api/incidents/'+encodeURIComponent(data.name)+'/frames/'+encodeURIComponent(frames[idx].name);
    }else loadedIdx=idx;
    info.textContent=data.frames_visible?`#${idx+1}/${frames.length}  ${fmtTime(clockT)}  slot ${frames[idx].slot}`:info.textContent;
    drawMarkers();highlightLog(clockT);
  }

  function tick(now){
    if(!playing)return;
    const t1=frames.length?frames[frames.length-1].ts:clockT;
    clockT=T.advance(clockT,(now-lastNow)/1000,frames[0].ts,t1);lastNow=now;
    show(false);
    if(clockT>=t1){stop();return;}
    raf=requestAnimationFrame(tick);
  }
  function play(){
    if(!frames.length)return;
    if(clockT>=frames[frames.length-1].ts)clockT=frames[0].ts;
    playing=true;lastNow=performance.now();playBtn.textContent='Pause';raf=requestAnimationFrame(tick);
  }
  function stop(){playing=false;cancelAnimationFrame(raf);playBtn.textContent='Play';}

  sel.addEventListener('change',()=>openBundle(sel.value));
  slotSel.addEventListener('change',()=>{stop();if(data)applySlot();});
  slider.addEventListener('input',()=>{stop();const f=frames[+slider.value];if(f){clockT=f.ts;show(false);}});
  playBtn.addEventListener('click',()=>playing?stop():play());
  img.addEventListener('load',drawMarkers);
  $('inc-refresh').addEventListener('click',loadList);
  loadList();
})();
