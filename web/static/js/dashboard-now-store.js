/* ============================================================
   dashboard-now-store.js — what the Now page shows, without markup
   The store keeps the bot's state, pushed every second (dashboard-core.js), and
   the XP. The functions below turn the data into what is drawn; targets, strategy
   and combo rows have stores of their own. dashboard-now-view.js draws it.
   ============================================================ */
function createNowStore(){
  let state={bot:null,xp:null};
  const listeners=new Set();
  return {
    get:()=>state,
    set(change){state={...state,...change};listeners.forEach(listener=>listener());},
    subscribe(listener){listeners.add(listener);return ()=>listeners.delete(listener);},
    /* How far the level is: only the resources know it. */
    async loadXp(){
      try{
        const data=await (await fetch('/api/resources',{cache:'no-store'})).json();
        this.set({xp:(data.account||[]).find(row=>row.slug==='xp')||null});
      }catch(e){}                                   /* the header says when the bot is away */
    },
  };
}
const nowStore=createNowStore();

/* ---------- the floor and why ---------- */
const NOW_ROW_WHY={star:'On a star floor',target_ore:'Farming ore for a target',target_veins:'Farming veins for a target',other:'No star floor or target ore here'};
function nowFloor(bot,combos){
  const floor=(bot&&bot.detect_floor)||{}, known=floor.enabled&&floor.current!=null;
  return {
    title:known?`Floor ${floor.current}${floor.stale?'?':''}`:'Floor not known yet',
    /* The decision is read on its own, so it can be about the floor before this one. */
    why:known&&combos&&combos.now&&combos.now.floor===floor.current?NOW_ROW_WHY[combos.now.row]||'':'',
    age:known&&typeof floor.last_age==='number'?floor.last_age:null,
  };
}

/* The target being worked on, and the ones after it in their order. */
function nowTargets(rows){
  const open=rows.filter(row=>row.status!=='done'&&row.status!=='off');
  const current=open.find(row=>row.status==='active')||null;
  return {current,next:open.filter(row=>row!==current).slice(0,3),open:open.length};
}

/* ---------- what it did ---------- */
/* A workflow's recorded hit as a sentence; the first pattern that fits. `ran` hits
   and unknown ones keep the workflow's name in front. */
const NOW_HITS=[
  [/^lootbug bought$/,()=>'Bought from a Lootbug'],
  [/^claimed (\d+) Founders bundle/,n=>`Claimed ${nowCount(n,'Founders bundle')}`],
  [/^freebies claimed$/,()=>'Claimed the freebies'],
  [/^notices \w+ \((\d+) dismissed\)$/,n=>`Dismissed ${nowCount(n,'game notice')}`],
  [/^auto-fire switched to (\w+)/,(bomb,combos)=>`Auto-fire bomb: ${comboBombName(bomb,combos)}`],
  [/^floor claim: moved to floor (\d+)/,n=>`Moved to floor ${n}`],
  [/^bought (.+) (\d+)$/,(name,combos,level)=>`Bought ${name}, level ${level}`],
  [/^armed (.+)$/,name=>`Started on ${name}`],
  [/^star levels: (.+)$/,list=>`Star level: ${list.replace(/\b[a-z]/g,c=>c.toUpperCase()).replace(/->/g,'to')}`],
  [/^archaeology plan: (\d+) level\(s\)(.*)$/,(n,combos,rest)=>`Archaeology: bought ${nowCount(n,'level')}${rest}`],
  [/^(\d+) crosshair tap\(s\) in (\d+)s$/,(n,combos,s)=>`Archaeology: ${nowCount(n,'crosshair tap')} in ${fmtAgo(s)}`],
  [/^((?:battery|gem|cherry|d20) \d+(?:, )?)+$/,(last,combos,rest,all)=>`Bomb rotation: ${all.split(', ').map(part=>part.replace(/^(\w+) (\d+)$/,(whole,bomb,n)=>`${bomb.replace(/^./,first=>first.toUpperCase())} at ${fmtCount(Number(n))}`)).join(', ')}`],
  [/^items: ok: used (?!nothing)([^;]+)/,names=>`Used ${names}`],
  [/^items: /,()=>'Looked after the items'],
  [/^prestige due$/,()=>'A prestige was due'],
];
function nowCount(n,word){return `${fmtCount(Number(n))} ${word}${Number(n)===1?'':'s'}`;}
function nowHitText(name,hit,combos){
  for(const [pattern,say] of NOW_HITS){
    const found=pattern.exec(hit);
    if(found) return say(found[1],combos,found[2],hit);
  }
  /* A matched condition is for the log ("if template_visible(...)", kept from before PR #340). */
  if(!hit||hit==='ran'||/^if\b/.test(hit)) return `${name} ran`;
  return `${name}: ${hit.replace(/\(s\)/g,'s')}`;
}

/* The last recorded hit of every workflow and of Stars, newest first. */
function nowEvents(bot,combos,limit){
  if(!bot) return [];
  const list=(bot.workflows||[]).map(wf=>({slug:wf.slug,name:wf.name||wf.slug,ts:Number(wf.last_hit_ts)||0,hit:wf.last_hit||'',today:Number(wf.hits_today)||0}));
  const stars=bot.star_catcher||{};
  list.push({slug:'stars',name:'Stars',ts:Number(stars.last_hit_ts)||0,hit:stars.last_hit||'tapped a star',today:Number(stars.hits_today)||0});
  return list.filter(item=>item.ts>0).sort((a,b)=>b.ts-a.ts).slice(0,limit)
    .map(item=>({slug:item.slug,ts:item.ts,today:item.today,text:nowHitText(item.name,item.hit,combos)}));
}
