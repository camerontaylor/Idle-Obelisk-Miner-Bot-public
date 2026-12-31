/* ============================================================
   dashboard-workflows-store.js — the Workflows page, without markup
   Rows for the workflows of /api/state and for Stars, in three lists: On, Off and
   On demand (no trigger). The lists are made when the page opens, or when a workflow
   comes or goes: a row that is switched stays where it is, so nothing moves under a
   finger. While one is down (holdWhileTouched) new states wait.
   ============================================================ */
const WF_SWITCH_MS=1500;              /* a switch rests this long: the state with the change comes about a second later */
const WF_HOLD_MAX_MS=10000;           /* a finger whose lift was never seen does not freeze the page */
const WF_ENDED={ok:'',error:'Failed',aborted:'Stopped early',busy:'The game was busy',cancelled:'Cancelled',yielded:'Gave way to another workflow',off:'Was switched off'};

const wfHasTimer=wf=>(wf.triggers||[]).some(trigger=>trigger&&trigger.every_s!=null);
const wfUpper=text=>text.replace(/^./,first=>first.toUpperCase());
/* The recorded hit in the words of "What it did", without the name in front: the row has it. */
function wfHit(name,hit,combos){
  const text=nowHitText(name,hit,combos);
  if(text===`${name} ran`) return 'Ran';
  return text.startsWith(`${name}: `)?wfUpper(text.slice(name.length+2)):text;
}

/* One workflow, or Stars, as the page shows it. `now` in seconds. */
function wfRow(wf,now,combos){
  const timer=wfHasTimer(wf), demand=!(wf.triggers||[]).length, name=wf.name||wf.slug, hitAt=Number(wf.last_hit_ts)||0;
  const today=Number(wf.hits_today)||0, left=Math.max(0,Number(wf.next_remaining)||0), queued=wf.trigger_pending;
  return {slug:wf.slug,name,demand,on:!!wf.enabled,state:wf.running?'running':queued?'queued':'',
    when:demand?'Only when something asks for it':wfUpper(wf.trigger_text||'on a trigger'),
    next:timer&&wf.enabled?(left>0?`next in ${fmtAgo(left)}`:'next: now'):'',
    last:hitAt?`${wfHit(name,wf.last_hit||'',combos)}, ${fmtAgo(now-hitAt)} ago`:Number(wf.run_count)?'Nothing to do so far':'Not used yet',
    today,about:wf.summary||wf.description||'',
    ended:WF_ENDED[wf.last_status]??(wf.last_status?wfUpper(String(wf.last_status)):''),ranAt:Number(wf.last_run_ts)||0,
    runs:Number(wf.run_count)||0,late:wf.last_late_s,
    queuedFor:queued?`${queued.manual?'You asked for it':'A trigger asked for it'}${queued.age_s==null?'':` ${fmtAgo(queued.age_s)} ago`}`:''};
}
function wfStars(stars,now){
  const hitAt=Number(stars.last_hit_ts)||0;
  return {slug:'stars',stars:true,name:'Stars',demand:false,on:!!stars.enabled,state:'',when:'On every look at the mine',next:'',
    last:hitAt?`${wfHit('Stars',stars.last_hit||'tapped a star')}, ${fmtAgo(now-hitAt)} ago`:'Not used yet',today:Number(stars.hits_today)||0,
    about:'Taps the stars that cross the mine. It also works while a workflow runs.',ended:stars.status||'',ranAt:0,
    runs:0,taps:Number(stars.taps)||0,skipped:Number(stars.skipped)||0,queuedFor:''};
}

/* `send(command)`: false when it was refused. */
function createWorkflowsStore({send,say,clock=Date.now}){
  let state={rows:[],lists:null,open:null,resting:{},loaded:false}, held=0, waiting=null, member='';
  const listeners=new Set();
  function set(change){state={...state,...change};listeners.forEach(listener=>listener());}
  const bySlug=slug=>state.rows.find(row=>row.slug===slug);
  function sort(rows){
    const pick=test=>rows.filter(test).map(row=>row.slug);
    return {on:pick(row=>!row.demand&&row.on),off:pick(row=>!row.demand&&!row.on),demand:pick(row=>row.demand)};
  }
  function show(bot){
    const now=clock()/1000, combos=typeof combosStore==='undefined'?null:combosStore.get().data;
    const rows=[...(bot.workflows||[]).filter(wf=>wf&&wf.slug!=null).map(wf=>wfRow(wf,now,combos)),wfStars(bot.star_catcher||{},now)];
    const members=rows.map(row=>`${row.slug}:${row.demand}`).sort().join('|'), changed=members!==member;
    member=members;
    set({rows,lists:changed||!state.lists?sort(rows):state.lists,loaded:true});
  }
  return {get:()=>state,subscribe(listener){listeners.add(listener);return ()=>listeners.delete(listener);},
    row:bySlug,
    take(bot){
      if(held&&clock()-held<WF_HOLD_MAX_MS){waiting=bot;return;}
      held=0;waiting=null;
      show(bot);
    },
    hold(){held=clock();},
    release(){held=0;if(waiting){const bot=waiting;waiting=null;show(bot);}},
    /* The page was opened: what is on comes first again. */
    arrange(bot){held=0;waiting=null;state={...state,lists:null};if(bot) show(bot);},
    open(slug){set({open:slug});},close(){set({open:null});},
    toggle(slug){
      const row=bySlug(slug);
      if(!row||state.resting[slug]||send(row.stars?'star_catcher_toggle':`wf_auto:${slug}`)===false) return false;
      set({resting:{...state.resting,[slug]:true}});
      setTimeout(()=>{const {[slug]:done,...resting}=state.resting;set({resting});},WF_SWITCH_MS);
      return true;
    },
    run(slug){
      if(send(`wf_run:${slug}`)===false) return false;
      say(`${bySlug(slug)?.name||slug}: asked to run`);
      return true;
    }};
}
