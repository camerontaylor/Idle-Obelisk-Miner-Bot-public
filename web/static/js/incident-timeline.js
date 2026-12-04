/* Pure timeline helpers for the incident viewer (no DOM). Times are epoch seconds. */
(function(root){
  const TAP_FADE_S=1.0, LOG_WINDOW_S=1.0;

  // Frames of one slot ('' or 'all' = every slot), sorted by time.
  function filterFrames(frames,slot){
    const list=(frames||[]).filter(f=>typeof f.ts==='number'&&(!slot||slot==='all'||f.slot===slot));
    return list.sort((a,b)=>a.ts-b.ts);
  }
  function slotsOf(frames){return [...new Set((frames||[]).map(f=>f.slot).filter(Boolean))].sort();}

  // Index of the last frame with ts <= t (0 when t precedes all); -1 for an empty list.
  function frameIndexAt(frames,t){
    if(!frames.length)return -1;
    let lo=0,hi=frames.length-1;
    while(lo<hi){const mid=(lo+hi+1)>>1;if(frames[mid].ts<=t)lo=mid;else hi=mid-1;}
    return lo;
  }

  // Screen points of an input entry: swipe/tap -> start point; path -> each "(x, y, ms)".
  function inputPoints(input){
    const args=(input&&input.args)||[];
    if(input&&input.kind==='path'){
      const pts=[];
      for(const a of args){const m=/^\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)/.exec(String(a));if(m)pts.push({x:+m[1],y:+m[2]});}
      return pts;
    }
    if(args[0]==='swipe'||args[0]==='tap'){
      const x=Number(args[1]),y=Number(args[2]);
      if(Number.isFinite(x)&&Number.isFinite(y)){
        const pts=[{x,y}];
        const x2=Number(args[3]),y2=Number(args[4]);
        if(args[0]==='swipe'&&Number.isFinite(x2)&&Number.isFinite(y2)&&(x2!==x||y2!==y))pts.push({x:x2,y:y2,end:true});
        return pts;
      }
    }
    return [];
  }

  // Inputs visible at time t: fired at most fadeS ago (and not in the future); alpha 1 -> 0.
  function activeInputs(inputs,t,fadeS){
    fadeS=fadeS||TAP_FADE_S;
    const out=[];
    for(const e of inputs||[]){
      if(typeof e.ts!=='number')continue;
      const age=t-e.ts;
      if(age<0||age>=fadeS)continue;
      const points=inputPoints(e);
      if(points.length)out.push({input:e,points,alpha:1-age/fadeS});
    }
    return out;
  }

  // [first,last) index range of log rows within windowS of t; rows must be sorted by ts
  // (rows without ts are ignored by callers via sortedLog).
  function sortedLog(log){return (log||[]).filter(r=>typeof r.ts==='number').sort((a,b)=>a.ts-b.ts);}
  function logRange(rows,t,windowS){
    windowS=windowS==null?LOG_WINDOW_S:windowS;
    const lower=(v)=>{let lo=0,hi=rows.length;while(lo<hi){const m=(lo+hi)>>1;if(rows[m].ts<v)lo=m+1;else hi=m;}return lo;};
    return [lower(t-windowS),lower(t+windowS+1e-9)];
  }

  // Playback clock: the virtual time after elapsedS real seconds, clamped to [t0,t1].
  function advance(t,elapsedS,t0,t1){return Math.min(t1,Math.max(t0,t+elapsedS));}

  const api={TAP_FADE_S,LOG_WINDOW_S,filterFrames,slotsOf,frameIndexAt,inputPoints,activeInputs,sortedLog,logRange,advance};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  root.IncidentTimeline=api;
})(typeof window!=='undefined'?window:globalThis);
