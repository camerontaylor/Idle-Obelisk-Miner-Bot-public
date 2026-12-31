/* ============================================================
   dashboard-now-view.js — the Now page and "What it did", drawn with Preact
   Components only draw nowStore and targetsStore and call them. The page is
   empty while another view is open: a target drawn twice would confuse the
   sheet's way back to its row.
   ============================================================ */
const NOW_XP_MS=15000;
const NOW_EVENTS=6;

function useNow(){
  const [state,setState]=useState(nowStore.get());
  useLayoutEffect(()=>nowStore.subscribe(()=>setState(nowStore.get())),[]);
  return state;
}
const GameIcon=({name,size})=>name?html`<img class="now-px" src=${`/static/images/game/${encodeURIComponent(name)}.png`} width=${size} height=${size} alt="" />`:null;

/* A card with a link to the view that has all of it. */
function NowCard({title,href,link,wide,phone,children}){
  return html`<div class=${'card'+(wide?' wide':'')+(phone?' phone-only':'')}>
    <div class="card-hdr static"><h2 class="card-title">${title}</h2>${href?html`<a class="more-link" href=${href}>${link}</a>`:null}</div>
    ${children}</div>`;
}

function NowHero({bot,combos,xp,current,loaded}){
  const floor=nowFloor(bot,combos);
  return html`<div class="card wide">
    <div class="now-floor">${floor.title}</div>
    ${floor.why?html`<p class="now-why">${floor.why}</p>`:null}
    ${current?html`<button type="button" class="now-target" data-target=${current.upgrade} onClick=${()=>targetsStore.openTarget(current.upgrade)}>
        <span class="row-main"><span class="row-name">${current.label}</span><span class="tgt-status" data-status="active">${tgtStatus(current)}</span></span>
        ${current.ore==null?html`<span class="num">${current.current_level??'?'} / ${current.level_this_prestige||current.level}</span>`:null}
      </button><${CostBars} costs=${current.costs} />`
      :loaded?html`<p class="now-why">No target is being worked on.</p>`:null}
    <div class="now-foot">
      <span>${xp&&xp.fraction!=null&&bot?.detect_level?.current!=null?`${Math.floor(xp.fraction*100)}% through level ${bot.detect_level.current}`:''}</span>
      <span>${floor.age==null?'':`Floor read ${fmtAgo(floor.age)} ago`}</span></div>
  </div>`;
}

function NowStrategy({strategy}){
  if(!strategy) return null;
  const preset=strategy.presets.find(p=>p.name===strategy.active)||{};
  return html`<div class="card"><div class="card-hdr static"><h2 class="card-title">Strategy</h2>
      <select class="field" aria-label="Active strategy" value=${strategy.active} onChange=${event=>stratSelect(event.target.value)}>
        ${strategy.presets.map(p=>html`<option key=${p.name} value=${p.name}>${p.label}</option>`)}</select></div>
    ${strategy.store_unavailable?html`<p class="strat-warn" role="alert">The saved strategy cannot be read. The bot runs on the safe fallback: no prestige, no activities.</p>`:null}
    <p class="now-why">${preset.note||''}</p><p class="t1 dim">Now: ${stratPrestigeText(strategy.prestige)}</p></div>`;
}

function NowCombo({combos}){
  const combo=nowCombo(combos);
  return html`<${NowCard} title="Bombs and drones" href="#bombs" link="All rows">
    ${combo?html`<div class="now-combo"><${GameIcon} name=${combo.icon} size=${34} />
        <div class="row-main"><span class="row-name">${combo.label} <span class="chip on">In use</span></span><span class="row-sub">${combo.text}</span></div>
        <span class="now-suits">${combo.suits.map(suit=>suit.icon?html`<img key=${suit.id} class="now-px" src=${`/static/images/game/${encodeURIComponent(suit.icon)}.png`} height="22" alt=${suit.name} title=${suit.name} />`
          :html`<span key=${suit.id} class="chip">${suit.name}</span>`)}</span></div>
      ${combo.backup?html`<p class="now-warn">Backup bomb: ${combo.backup}</p>`:null}`
    :html`<p class="now-why">No decision yet.</p>`}<//>`;
}

function NowEvents({limit}){
  const {bot,combos}=useNow(), events=nowEvents(bot,combos,limit), now=Date.now()/1000;
  return events.length?html`<ul class="now-events">${events.map(event=>html`<li key=${event.slug}>
      <span>${event.text}</span><span class="t1 dim">${fmtAgo(now-event.ts)} ago${event.today>1?`, ${event.today} today`:''}</span></li>`)}</ul>`
    :html`<p class="now-why">Nothing recorded yet.</p>`;
}

function NowPage(){
  const {view,bot,strategy,combos,xp}=useNow(), {rows,loaded}=useTargets();
  if(view!=='now') return null;
  const {current,next,open}=nowTargets(rows);
  return html`<div class="now">
    <${NowHero} bot=${bot} combos=${combos} xp=${xp} current=${current} loaded=${loaded} />
    <${NowStrategy} strategy=${strategy} />
    <${NowCombo} combos=${combos} />
    <${NowCard} title="Next targets" href="#targets" link=${`All ${open}`} wide>
      ${next.map(row=>html`<${TargetRow} key=${row.upgrade} row=${row} onOpen=${targetsStore.openTarget} />`)}
      ${loaded&&!next.length?html`<p class="now-why">Nothing is waiting. Add targets in Plan.</p>`:null}<//>
    <${NowCard} title="What it did" href="#log" link="Log" wide phone><${NowEvents} limit=${NOW_EVENTS} /><//>
  </div>`;
}

/* ---------- start ---------- */
if(typeof document!=='undefined'&&document.addEventListener){
  document.addEventListener('DOMContentLoaded',()=>{
    render(html`<${NowPage} />`,document.getElementById('now-page'));
    render(html`<${NowEvents} limit=${NOW_EVENTS} />`,document.getElementById('side-events'));
    const xp=()=>{if(!document.hidden&&currentView()==='now') nowStore.loadXp();};
    onViewChange(view=>{nowStore.set({view});xp();});
    nowStore.set({view:currentView()});
    xp();
    setInterval(xp,NOW_XP_MS);
  });
}
