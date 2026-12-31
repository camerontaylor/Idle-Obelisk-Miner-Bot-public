/* ============================================================
   dashboard-now-view.js — the Now page and "What it did", drawn with Preact
   Components only draw the stores and call them. The page is
   empty while another view is open: a target drawn twice would confuse the
   sheet's way back to its row.
   ============================================================ */
const NOW_XP_MS=15000;
const NOW_EVENTS=6;

const useNow=()=>useStore(nowStore);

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

function NowStrategy(){
  const {strategy}=useRun();
  if(!strategy) return null;
  return html`<div class="card"><div class="card-hdr static"><h2 class="card-title">Strategy</h2><${StrategySelect} /></div>
    <${StrategyWarning} strategy=${strategy} />
    <p class="now-why">${strategyPreset(strategy).note||''}</p><p class="t1 dim">${strategyPrestige(strategy)}</p></div>`;
}

function NowEvents({limit}){
  const {bot}=useNow(), events=nowEvents(bot,useCombos().data,limit), now=Date.now()/1000;
  return events.length?html`<ul class="now-events">${events.map(event=>html`<li key=${event.slug}>
      <span>${event.text}</span><span class="t1 dim">${fmtAgo(now-event.ts)} ago${event.today>1?`, ${event.today} today`:''}</span></li>`)}</ul>`
    :html`<p class="now-why">Nothing recorded yet.</p>`;
}

/* Beside the other views on a wide screen; on the Log view all of it. */
const SideEvents=()=>html`<${NowEvents} limit=${useNow().view==='log'?Infinity:NOW_EVENTS} />`;

function NowPage(){
  const {view,bot,xp}=useNow(), {data:combos}=useCombos(), {rows,loaded}=useTargets();
  if(view!=='now') return null;
  const {current,next,open}=nowTargets(rows);
  return html`<div class="now">
    <${NowHero} bot=${bot} combos=${combos} xp=${xp} current=${current} loaded=${loaded} />
    <${NowStrategy} />
    <${NowCard} title="Bombs and drones" href="#bombs" link="All rows"><${ComboNowRow} /><//>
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
    render(html`<${SideEvents} />`,document.getElementById('side-events'));
    const xp=()=>{if(!document.hidden&&currentView()==='now') nowStore.loadXp();};
    onViewChange(view=>{nowStore.set({view});xp();});
    nowStore.set({view:currentView()});
    xp();
    setInterval(xp,NOW_XP_MS);
  });
}
