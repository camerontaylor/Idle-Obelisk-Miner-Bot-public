/* ============================================================
   dashboard-ui.js — what the Preact pages share
   html, the hooks, and small components for the classes of dashboard.css.
   No data and no requests: a page's store has those.
   ============================================================ */
const {html,render,useState,useEffect,useLayoutEffect,useRef}=htmPreact;
const UI_TAP_MS=300;                  /* a click comes this soon after the finger lifts */

/* The icons of dashboard-icons.js: <${Icon} href="#i-plus" /> */
const Icon=({href})=>html`<svg class="i" aria-hidden="true"><use href=${href} /></svg>`;
const Chevron=()=>html`<span class="card-toggle"><${Icon} href="#i-chevron-down" /></span>`;
/* Pixel art of the game, or nothing without a name. `label` where its name does not stand beside it. */
const GameIcon=({name,size=20,label=''})=>name?html`<img class="px" src=${`/static/images/game/${encodeURIComponent(name)}.png`} width=${size} height=${size} alt=${label} title=${label||null} />`:null;

/* Redraw with every change of a store (`get`, `subscribe`). */
function useStore(store){
  const [state,setState]=useState(store.get());
  useLayoutEffect(()=>store.subscribe(()=>setState(store.get())),[]);
  return state;
}

function Line({title,hint,children}){
  return html`<div class="row"><div class="row-main"><span class="row-name">${title}</span>${hint?html`<span class="row-sub">${hint}</span>`:null}</div>${children}</div>`;
}
const Switch=({label,on,onToggle,disabled})=>html`<button type="button" class="switch" role="switch" aria-checked=${String(!!on)}
  aria-label=${label} disabled=${disabled} onClick=${()=>onToggle(!on)}></button>`;
/* Text fields, not number fields: those report "2." as empty. */
function Stepper({label,value,empty,onInput,onStep,...rest}){
  return html`<span class="step">
    <button type="button" aria-label=${`Decrease: ${label}`} onClick=${()=>onStep(-1)}><${Icon} href="#i-minus" /></button>
    <input type="text" inputmode="numeric" autocomplete="off" value=${value} placeholder=${empty??''} aria-label=${label}
      onInput=${event=>onInput(event.target.value)} ...${rest} />
    <button type="button" aria-label=${`Increase: ${label}`} onClick=${()=>onStep(1)}><${Icon} href="#i-plus" /></button></span>`;
}
/* `names`: {value: what it is called}. */
const Select=({label,value,choices,names={},onPick,...rest})=>html`<select class="field" aria-label=${label} value=${value}
  onChange=${event=>onPick(event.target.value)} ...${rest}>${choices.map(choice=>html`
    <option key=${choice} value=${choice} selected=${choice===value}>${names[choice]||choice}</option>`)}</select>`;

/* ---------- rows in an order of their own ---------- */
/* The number of a row, which is also what it is dragged by. */
const Grip=({name,place,grip})=>html`<button type="button" class="tgt-grip" ...${grip}
  aria-label=${`${name}, position ${place}. Drag, or use the arrow keys, to move it.`}>${place}</button>`;
/* Drag the rows of a list by their grips. `drop(from,to)`: a row was dropped; `step(i,by)`: an
   arrow key; `tap(i)`: pressed without moving. `list` is the ref of the element that holds
   the rows, `grip(i)` the handlers of a row's grip, `shift(i)` where it is drawn meanwhile.
   While one is dragged the rows only shift on screen: moving their elements
   would end the pointer's hold. The order changes when it is dropped. */
function useDragOrder({store,drop,step,tap=()=>{}}){
  const [drag,setDrag]=useState(null);      /* {id, from, to, y, startY, boxes} */
  const list=useRef(), moved=useRef(false);
  function down(event,from){
    if(event.button||drag) return;
    moved.current=false;
    event.currentTarget.setPointerCapture(event.pointerId);
    store.hold('drag');
    const boxes=[...list.current.children].map(el=>{const box=el.getBoundingClientRect();return {top:box.top,height:box.height};});
    setDrag({id:event.pointerId,from,to:from,y:0,startY:event.clientY,boxes});
  }
  function move(event){
    if(!drag||event.pointerId!==drag.id) return;
    const y=event.clientY-drag.startY, {from,boxes}=drag;
    if(Math.abs(y)>4) moved.current=true;
    const top=boxes[from].top+y, bottom=top+boxes[from].height, middle=box=>box.top+box.height/2;
    let to=from;
    while(to<boxes.length-1&&bottom>middle(boxes[to+1])) to++;
    while(to>0&&top<middle(boxes[to-1])) to--;
    setDrag({...drag,y,to});
  }
  function up(event){
    if(!drag||event.pointerId!==drag.id) return;
    setDrag(null);
    if(event.type==='pointerup'&&drag.to!==drag.from) drop(drag.from,drag.to);
    store.release('drag');
  }
  function key(event,i){
    if(!['ArrowUp','ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    const grip=event.currentTarget;
    step(i,event.key==='ArrowUp'?-1:1);
    requestAnimationFrame(()=>grip.focus());        /* a moved element loses the focus */
  }
  function shift(i){
    if(!drag) return null;
    const {from,to,y,boxes}=drag;
    if(i===from) return {held:true,y};
    if(i>from&&i<=to) return {y:-boxes[from].height};
    if(i<from&&i>=to) return {y:boxes[from].height};
    return null;
  }
  const grip=i=>({onPointerDown:event=>down(event,i),onPointerMove:move,onPointerUp:up,onPointerCancel:up,
    onKeyDown:event=>key(event,i),onClick:()=>{if(!moved.current) tap(i);}});
  return {list,grip,shift};
}

/* A sheet that is open while it is drawn (dashboard-sheet.js). `opener` gets the
   focus back: the browser only returns it to what had it, and Safari gives none to a tapped button. */
function Sheet({title,opener,onClose,children}){
  const dialog=useRef();
  useLayoutEffect(()=>{
    openSheet(dialog.current);
    return ()=>{
      closeSheet(dialog.current);
      const back=[...document.querySelectorAll(opener)].find(el=>el.offsetParent);   /* a row can be on two pages */
      if(back) back.focus({preventScroll:true});
    };
  },[]);
  /* "close" comes later: once this sheet is gone it must not close the next one. */
  return html`<dialog class="sheet" ref=${dialog} aria-labelledby="sheet-title" onClose=${()=>{if(dialog.current) onClose();}}>
    <h2 id="sheet-title">${title}</h2>${children}</dialog>`;
}
/* `sheet`: {error, saving, gone}. `onCancel` is for a sheet that keeps its draft when it is closed another way. */
function SheetFoot({sheet,action,label,disabled,onCancel}){
  return html`<div class="sheet-foot">
    ${sheet.error?html`<p class="problem" role="alert">${sheet.error}</p>`:null}
    <button type="button" class="btn quiet" data-sheet-close onClick=${onCancel}>${sheet.gone?'Close':'Cancel'}</button>
    ${sheet.gone?null:html`<button type="button" class="btn primary" disabled=${sheet.saving||disabled} onClick=${action}>${sheet.saving?'Saving…':label}</button>`}</div>`;
}

/* Draw a component outside the views, so that its sheets open over any of them. */
function mountSheets(id,component){
  const host=document.createElement('div');
  host.id=id;
  document.body.appendChild(host);
  render(html`<${component} />`,host);
}
/* Nothing of a page moves under a finger, nor between its lift and the click:
   the store takes no new data between hold('finger') and release('finger'). */
function holdWhileTouched(selector,store){
  let lifted=0;
  document.addEventListener('pointerdown',event=>{
    if(!event.target.closest(selector)) return;
    clearTimeout(lifted);
    store.hold('finger');
  });
  for(const type of ['pointerup','pointercancel']) window.addEventListener(type,()=>{
    clearTimeout(lifted);
    lifted=setTimeout(()=>store.release('finger'),UI_TAP_MS);
  });
}
/* Load now and every `ms` while an element of `selector` can be seen; `also()` counts as seen too. */
function pollWhileSeen(selector,ms,load,also=()=>false){
  const refresh=()=>{
    if(document.hidden) return;
    if(also()||[...document.querySelectorAll(selector)].some(el=>el.offsetParent!==null)) load();
  };
  onViewChange(()=>setTimeout(refresh));          /* once the view is shown */
  document.addEventListener('visibilitychange',refresh);
  refresh();
  setInterval(refresh,ms);
}
