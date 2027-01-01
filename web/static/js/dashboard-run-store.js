/* ============================================================
   dashboard-run-store.js — the strategy and the live settings, without markup
   GET /api/strategy: the preset, its fields, the three controls (Prestige,
   Sell, Chain) and the order of the Run page. GET /api/config/live: the settings
   the bot takes over at once (config/registry.py QUICK).
   A change is sent at once. Until it is answered, and while a number is typed,
   `drafts` holds what the control shows. A refused change goes away again.
   Changes go out one after the other, and a second change of the same key waits
   for the first (the latest only), so the bot ends on the last value asked for.
   dashboard-run-view.js draws it.
   ============================================================ */
const RUN_STEP_DELAY_MS=700;          /* stepper taps are sent once they stop */
const RUN_SAVED_MS=1800;              /* how long a row says that it was saved */
const RUN_CHAIN_FLOOR=60;             /* the first floor for "Chain from a floor" */

/* A value as text, for messages: the names the dashboard uses, not the stored words. */
function runText(field,value,names={}){
  if(typeof value==='boolean') return value?'on':'off';
  if(Array.isArray(value)) return value.map(tag=>(field.tag_names||{})[tag]||tag).join(', ')||'(none)';
  return String((names[field.key]||{})[value]??value);
}
/* What a field is called away from its row: "Always" alone says nothing. */
const runName=field=>field.of?`${field.of}: ${field.label}`:field.label;
const runSame=(a,b)=>JSON.stringify(a)===JSON.stringify(b);

/* `ask(text)`: confirm; `say(text, bad)`: a short message; `changed(patch)`:
   something was saved, `patch` = {section: {KEY: value}} for a live setting. */
function createRunStore({ask,say,changed}){
  let state={strategy:null,live:[],drafts:{},marks:{},open:null};   /* marks: key -> saving, saved or error */
  let done=0, last=Promise.resolve(), choice=0, switching=Promise.resolve();
  const holds=new Set(), listeners=new Set(), timers={}, sending=new Set(), waiting=new Map(), saves=new Set();
  const madeOn={};                      /* key -> the preset a typed number belongs to */

  function set(change){state={...state,...change};listeners.forEach(listener=>listener());}
  const without=(map,key)=>{const {[key]:_,...rest}=map;return rest;};
  function mark(key,value){
    set({marks:value?{...state.marks,[key]:value}:without(state.marks,key)});
    if(value==='saved') setTimeout(()=>{if(state.marks[key]==='saved') mark(key);},RUN_SAVED_MS);
  }

  /* A strategy field, a control over some, or a live setting (it has a section).
     "chain.floor" is the floor that belongs to the Chain control. */
  function field(key){
    const {strategy,live}=state;
    if(strategy){
      const chain=(strategy.controls||{})['chain.mode'];
      if(key==='chain.floor'&&chain) return {key,kind:'int',label:'Chain from floor',text:'',value:chain.floor,min:chain.min,max:chain.max};
      const found=(strategy.controls||{})[key]||strategy.fields.find(f=>f.key===key);
      if(found) return found;
    }
    return live.find(f=>f.key===key);
  }
  /* What its control shows. */
  const shown=key=>key in state.drafts?state.drafts[key]:(field(key)||{}).value;
  const names=()=>(state.strategy||{}).choice_names;

  /* ---------- loading ---------- */
  async function get(url,take,force){
    const before=done;
    try{
      const data=await (await fetch(url,{cache:'no-store'})).json();
      /* Asked before a change was answered, or a finger is on the page: leave it. */
      if(data&&Array.isArray(data.fields)&&before===done&&(force||!holds.size)) take(data);
    }catch(e){}                                     /* the header says when the bot is away */
  }
  const loadStrategy=force=>get('/api/strategy',data=>set({strategy:data}),force);
  const loadLive=force=>get('/api/config/live',data=>set({live:data.fields}),force);
  function load(){return holds.size||sending.size?Promise.resolve():Promise.all([loadStrategy(false),loadLive(false)]);}

  /* ---------- sending ---------- */
  function post(url,body){
    const run=last.then(()=>fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}))
      .then(async reply=>({status:reply.status,data:await reply.json()}));
    last=run.catch(()=>{});
    return run;
  }
  /* One path for every strategy change. True when saved, false when it was
     declined or out of date; throws what went wrong. The server says when a
     change would start prestiging: `confirm` is sent only after the owner agreed,
     with `expect` = exactly what they were shown. */
  async function strategy(url,body){
    /* The preset on screen when the change was made. A refresh before the second
       request must not send the change to another preset. */
    const sent={preset:state.strategy.active,...body};
    let {status,data}=await post(url,sent);
    if(status===409&&data&&data.needs_confirm){
      const {preset,rule,at_level}=data;
      const what=rule==='level'?`prestiges at level ${at_level}`:rule==='xp'?'prestiges by the XP bar':'would start prestiging';
      if(!ask(`${preset||'This strategy'} ${what}. Continue?`)) return false;
      ({status,data}=await post(url,{...sent,confirm:true,expect:{preset,rule,at_level}}));
    }
    if(status===409&&data&&(data.needs_confirm||data.stale)){
      /* It would now start something else, or the preset changed: nothing was written. */
      await loadStrategy(true);
      say(data.error||'The strategy changed meanwhile. Repeat the change.',true);
      return false;
    }
    if(!data||!data.ok) throw new Error((data&&data.error)||'not saved');
    done++;
    if(data.active) set({strategy:data});
    loadLive(true);
    changed();
    return true;
  }
  async function patch(item,value){
    const body={[item.section]:{[item.key]:value}};
    const {data}=await post('/api/config/settings/patch',body);
    if(!data||!data.ok) throw new Error((data&&data.error)||'not saved');
    done++;
    set({live:state.live.map(f=>f.key===item.key?{...f,value}:f)});
    changed(body);
    return true;
  }
  /* Set one field. `value` has its type already (`commit` reads typed text). */
  function save(key,value){
    if(!field(key)) return;
    /* Another choice for Chain: a floor on its way would switch it back to "from a floor". */
    if(key==='chain.mode'&&value!=='from_floor') drop('chain.floor');
    set({drafts:{...state.drafts,[key]:value}});
    if(sending.has(key)){waiting.set(key,value);return;}
    const run=send(key,value).finally(()=>saves.delete(run));      /* with every value that waited for it */
    saves.add(run);
    return run;
  }
  /* Give up an edit that is not sent yet. */
  function drop(key){
    clearTimeout(timers[key]);
    delete timers[key];
    waiting.delete(key);
    set({drafts:without(state.drafts,key)});
  }
  /* The value was answered: the control follows the store again, unless it shows a newer edit. */
  function settle(key,value){if(!(key in timers)&&runSame(state.drafts[key],value)) set({drafts:without(state.drafts,key)});}
  async function send(key,value){
    const item=field(key);
    if(runSame(value,item.value)) return settle(key,value);
    sending.add(key);
    mark(key,'saving');
    try{
      const saved=item.section?await patch(item,value)
        :await strategy('/api/strategy/field',key==='chain.floor'?{key:'chain.mode',value:'from_floor',floor:value}
          :key==='chain.mode'&&value==='from_floor'?{key,value,floor:item.floor>0?item.floor:RUN_CHAIN_FLOOR}:{key,value});
      mark(key,saved?'saved':'');
      if(saved) say(`${runName(item)}: ${runText(item,item.value,names())} → ${runText(item,value,names())}${item.section?' (applied)':''}`);
    }catch(error){
      mark(key,'error');
      say(`${runName(item)} not changed: ${error.message||error}`,true);
    }
    sending.delete(key);
    if(waiting.has(key)){
      const next=waiting.get(key);
      waiting.delete(key);
      return send(key,next);
    }
    settle(key,value);
  }

  /* ---------- typed numbers ---------- */
  function type(key,text){
    if(!(key in state.drafts)) madeOn[key]=(field(key)||{}).section?null:(state.strategy||{}).active;
    set({drafts:{...state.drafts,[key]:text}});
  }
  function commit(key){
    clearTimeout(timers[key]);
    delete timers[key];
    const item=field(key);
    if(!item||!(key in state.drafts)) return;
    if(madeOn[key]&&madeOn[key]!==state.strategy.active){
      drop(key);
      say(`${runName(item)} not changed: the strategy changed meanwhile`,true);
      return;
    }
    const raw=String(state.drafts[key]).trim(), value=Number(raw.replace(',','.')), whole=item.kind==='int';
    if(!raw||!Number.isFinite(value)||(whole&&!Number.isInteger(value))||(item.min!=null&&value<item.min)||(item.max!=null&&value>item.max)){
      set({drafts:without(state.drafts,key)});
      say(`${runName(item)}: enter ${whole?'a whole number':'a number'} from ${item.min} to ${item.max}`,true);
      return;
    }
    return save(key,value);
  }
  function step(key,by){
    const item=field(key);
    if(!item) return;
    let value=(Number(shown(key))||0)+by;
    if(item.min!=null) value=Math.max(item.min,value);
    if(item.max!=null) value=Math.min(item.max,value);
    type(key,String(value));
    clearTimeout(timers[key]);
    timers[key]=setTimeout(()=>commit(key),RUN_STEP_DELAY_MS);
  }

  /* ---------- the preset ---------- */
  async function whole(url,body,said,failed){
    if(!state.strategy) return;
    try{if(await strategy(url,body)) say(said);}
    catch(error){say(`${failed}: ${error.message||error}`,true);}
  }
  function select(name){
    const turn=++choice;
    set({drafts:{...state.drafts,preset:name}});
    return switching=switching.then(()=>change(name,turn));
  }
  /* One switch after the other; of those that waited only the last is sent. */
  async function change(name,turn){
    /* Edits made before belong to the old strategy: they are saved first. */
    while(turn===choice&&(saves.size||Object.keys(timers).length)){Object.keys(timers).forEach(commit);await Promise.all(saves);}
    if(turn!==choice) return;
    await whole('/api/strategy/active',{preset:name},`Strategy: ${name}`,'Strategy not changed');
    if(turn===choice) set({drafts:without(state.drafts,'preset')});
  }
  function reset(key){
    const item=field(key);
    if(item) return whole('/api/strategy/reset',{key},`${runName(item)}: back to the preset (${runText(item,item.preset_value,names())})`,`${runName(item)} not reset`);
  }
  function resetAll(){
    if(ask('Reset every change on this preset?')) return whole('/api/strategy/reset',{all:true},'Every change reset','Not reset');
  }

  return {get:()=>state,subscribe(listener){listeners.add(listener);return ()=>listeners.delete(listener);},
    load,hold(why){holds.add(why);},release(why){holds.delete(why);},
    field,shown,save,type,commit,step,select,reset,resetAll,
    open(key){set({open:key});},toggle(key){set({open:state.open===key?null:key});}};
}
