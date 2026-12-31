/* ============================================================
   dashboard-targets-store.js — the build targets, without markup
   The list (/api/targets, docs/BUILD_TARGETS.md), the open sheet and its draft.
   - Changes go out one after the other. The list takes an answer only once the
     last one is back and no finger is on it (`hold`): rows never move then.
   - A sheet edits a draft of its own, so a poll cannot undo typing. Save sends
     the fields that differ in one PATCH; null puts a field back to its default.
   dashboard-targets-view.js draws it.
   ============================================================ */
const TGT_MODES = [
  ['collect_and_buy','Collect and buy','Farms what is missing, then buys. While only gems are short, the next target farms.'],
  ['collect_only','Collect only','Farms what is missing but never buys. Its gems stay free for the other targets.'],
  ['buy_only','Buy only','Farms nothing and holds nothing: buys as soon as everything happens to be there.'],
];
/* Text fields of a sheet: how a typed value is read, and the lowest a stepper goes. */
const TGT_FIELDS = {
  level:['int',1], level_this_prestige:['int',1], take_turns:['int',1], current_level:['int',0],
  bombs_to_start:['int',0], start_at_floor:['int',1], farm_floor:['int',1], when_done:['json'], note:['text'], ore:['text'],
};

/* A field as its input shows it. These four are empty while they have their default. */
function tgtShown(row,field){
  const value=row[field];
  if(field==='when_done') return Object.keys(value).length?JSON.stringify(value):'';
  if(['bombs_to_start','start_at_floor','farm_floor','note'].includes(field)&&value===row.defaults[field]) return '';
  return value==null?'':String(value);
}

/* A typed value, null when empty. Throws with a message for the owner. */
function tgtParse(field,raw){
  const kind=(TGT_FIELDS[field]||[])[0];
  if(!kind) return raw;                             /* a switch or a choice */
  const text=String(raw).trim();
  if(!text) return null;
  if(kind==='text') return text;
  if(kind==='int'){
    if(!/^\d+$/.test(text)) throw new Error(`"${text}" is not a whole number`);
    return Number(text);
  }
  let value;
  try{value=JSON.parse(text);}catch(e){}
  if(!value||typeof value!=='object'||Array.isArray(value)) throw new Error('Settings when done: expected {"section": {"KEY": value}}');
  return value;
}

/* The fields of a draft that differ from the row, as they are sent. */
function tgtChanges(row,draft){
  const out={}, text=value=>JSON.stringify(value??null);
  for(const [field,raw] of Object.entries(draft)){
    const value=tgtParse(field,raw);
    if(value===null&&field==='current_level') continue;      /* it has no default */
    if(text(value===null?row.defaults[field]:value)!==text(row[field])) out[field]=value;
  }
  return out;
}

/* `ask(text)`: confirm; `say(text, bad)`: a short message outside the sheet. */
function createTargetsStore({ask,say}){
  /* sheet: null, or {kind: 'target', upgrade, row, gone, draft, saving, error}
     or {kind: 'add', query, pick, draft, saving, error} */
  let state={loaded:false,rows:[],catalog:[],error:'',sheet:null};
  let saved=[];                       /* the rows of the last answer; state.rows may already show a new order */
  let waiting=null;                   /* an answer that waits until the list is free */
  let sending=0, sent=0, last=Promise.resolve();
  const holds=new Set(), listeners=new Set();

  function set(change){state={...state,...change};listeners.forEach(listener=>listener());}
  const find=upgrade=>state.rows.find(row=>row.upgrade===upgrade);

  /* ---------- the list ---------- */
  function settle(){
    if(sending||holds.size) return;
    const data=waiting||{};
    waiting=null;
    if(Array.isArray(data.targets)&&(data.targets.length||!data.error)) saved=data.targets;
    const change={rows:saved};
    if(data.targets) Object.assign(change,{loaded:true,error:data.error||''});
    if(data.catalog) change.catalog=data.catalog;
    if(state.sheet&&state.sheet.kind==='target'){
      const row=saved.find(r=>r.upgrade===state.sheet.upgrade);
      change.sheet={...state.sheet,row:row||state.sheet.row,gone:!row};
    }
    set(change);
  }
  function hold(why){holds.add(why);}
  function release(why){if(holds.delete(why)) settle();}

  async function load(){
    if(sending||holds.size) return;
    const before=sent;
    try{
      const data=await (await fetch('/api/targets',{cache:'no-store'})).json();
      if(before!==sent) return;                     /* asked before a change: out of date */
      waiting=data;
      settle();
    }catch(e){}                                     /* the header says when the bot is away */
  }

  /* Send a change after the ones before it. Returns '' or what went wrong. */
  async function send(method,path,body){
    sent++;sending++;
    const answer=last.then(()=>fetch('/api/targets'+path,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}));
    last=answer.catch(()=>{});
    let problem='';
    try{
      const data=await (await answer).json();
      if(data.ok) waiting=data; else problem=data.error||'not saved';
    }catch(error){problem=error.message||String(error);}
    sending--;
    settle();
    return problem;
  }

  /* ---------- order ---------- */
  const running=()=>state.rows.filter(row=>row.status!=='done'&&row.status!=='off').map(row=>row.upgrade);
  /* Put these upgrades into the places they have together; the others keep theirs. */
  async function reorder(part){
    const next=part.slice(), order=state.rows.map(row=>part.includes(row.upgrade)?next.shift():row.upgrade);
    if(order.every((upgrade,i)=>upgrade===state.rows[i].upgrade)) return '';
    set({rows:order.map(find)});
    return send('POST','/order',{order});
  }
  async function moveTo(upgrade,to){
    const part=running(), from=part.indexOf(upgrade);
    if(from<0) return;
    part.splice(Math.max(0,Math.min(part.length-1,to)),0,part.splice(from,1)[0]);
    const problem=await reorder(part);
    if(problem) say(`Order not saved: ${problem}`,true);
  }
  const moveBy=(upgrade,by)=>moveTo(upgrade,Math.max(0,running().indexOf(upgrade)+by));

  /* ---------- sheets ---------- */
  function openTarget(upgrade){
    const row=find(upgrade);
    if(row) set({sheet:{kind:'target',upgrade,row,gone:false,draft:{},saving:false,error:''}});
  }
  function openAdd(){set({sheet:{kind:'add',query:'',pick:null,draft:{},saving:false,error:''}});}
  function close(){if(state.sheet) set({sheet:null});}
  function change(part){if(state.sheet&&!state.sheet.saving) set({sheet:{...state.sheet,...part}});}
  function edit(field,value){if(state.sheet) change({draft:{...state.sheet.draft,[field]:value},error:''});}
  function step(field,by,shown,empty){
    const value=Number(shown===''?empty:shown);
    edit(field,String(Math.max(TGT_FIELDS[field][1],(Number.isFinite(value)?value:0)+by)));
  }

  /* Run `work` (returns '' or a problem) for the open sheet: it closes when that
     worked, else it stays open with its draft and shows the problem. */
  async function submit(work,said){
    const {sheet}=state;
    if(!sheet||sheet.saving||sheet.gone) return;
    set({sheet:{...sheet,saving:true,error:''}});
    const draft=sheet.draft;                        /* edits are refused while saving, so it marks this sheet */
    let problem;
    try{problem=await work(sheet);}catch(error){problem=error.message;}
    const open=state.sheet&&state.sheet.draft===draft;
    if(problem&&open) set({sheet:{...state.sheet,saving:false,error:problem}});
    else if(problem) say(`Not changed: ${problem}`,true);
    else{if(open) close();if(said) say(said);}
  }
  const path=sheet=>'/'+encodeURIComponent(sheet.upgrade);
  function patch(sheet,fields){return Object.keys(fields).length?send('PATCH',path(sheet),fields):'';}
  /* The counted level is progress, not a field of the list, so it has its own request. */
  async function saveDraft(sheet){
    const {current_level:level,...fields}=tgtChanges(sheet.row,sheet.draft);
    return await patch(sheet,fields)||(level===undefined?'':send('PUT',path(sheet)+'/progress',{level}));
  }

  const save=()=>submit(saveDraft);
  /* A goal raised in the draft goes first: sent after "done" it would take the
     target off done again (CodeRabbit, PR #150). */
  function markDone(){
    const {row}=state.sheet;
    if(!ask(`Already bought ${row.label}? The bot counts its target level as reached, stops collecting for it and works on the next target.`)) return;
    return submit(async sheet=>{
      const {current_level:_,...fields}=tgtChanges(sheet.row,sheet.draft);
      return await patch(sheet,fields)||send('PUT',path(sheet)+'/progress',{done:true});
    },`${row.label}: marked as done`);
  }
  function remove(){
    const {row}=state.sheet;
    if(!ask(`Remove ${row.label} from the targets? What was bought stays counted.`)) return;
    return submit(sheet=>send('DELETE',path(sheet),{}),`${row.label} removed`);
  }
  const moveToTop=()=>submit(async sheet=>{
    const problem=await saveDraft(sheet);
    const rest=state.rows.filter(row=>row.status!=='done'&&row.upgrade!==sheet.upgrade).map(row=>row.upgrade);
    return problem||reorder([sheet.upgrade,...rest]);
  });

  function add(){
    const {pick:item}=state.sheet;
    if(!item) return;
    return submit(({draft})=>{
      const target={upgrade:item.upgrade}, value=field=>tgtParse(field,draft[field]??'');
      if(item.needs_ore) target.ore=value('ore')||'';
      else if(item.cap>1){
        target.level=value('level')??item.cap;
        /* Left empty, the level already counted for this upgrade stays. */
        const level=item.level_from_game?null:value('current_level');
        if(level!==null) target.current_level=level;
      }
      if(draft.first) target.position=0;
      return send('POST','',target);
    },`${item.label} added`);
  }

  return {get:()=>state,subscribe(listener){listeners.add(listener);return ()=>listeners.delete(listener);},
    load,hold,release,moveTo,moveBy,openTarget,openAdd,close,change,edit,step,save,markDone,remove,moveToTop,add};
}
