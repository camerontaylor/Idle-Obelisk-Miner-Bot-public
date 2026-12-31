/* ============================================================
   dashboard-format.js — numbers and times.
   fmtGame: amounts of the game, the way it writes them: engineering notation,
   the exponent a multiple of 3, three digits. fmtCount: what the bot counted.
   ============================================================ */
/* 15366 -> "15366", 137000 -> "137e3", 1.09e12 -> "1.09e12", 1.36e13 -> "13.6e12" */
function fmtGame(value){
  if(typeof value!=='number' || !isFinite(value)) return '—';
  if(Math.abs(value)<1e5) return String(Math.round(value));
  let exp=Math.floor(Math.log10(Math.abs(value))/3)*3;
  let digits=(value/10**exp).toPrecision(3);
  if(Math.abs(Number(digits))>=1000){exp+=3;digits=(value/10**exp).toPrecision(3);}
  return digits+'e'+exp;
}
/* 1920 -> "1,920", 7.1 -> "7.1": the page is in English, whatever the browser's language is. */
function fmtCount(value){
  return typeof value==='number'&&isFinite(value)?value.toLocaleString('en-US',{maximumFractionDigits:1}):'—';
}
/* 3700 -> "1 h 1 min" */
function fmtAgo(seconds){
  let s=Math.max(0,Math.round(Number(seconds)||0));
  if(s<60) return s+' s';
  if(s<3600) return Math.floor(s/60)+' min';
  if(s<86400){
    const h=Math.floor(s/3600), m=Math.floor((s%3600)/60);
    return m?h+' h '+m+' min':h+' h';
  }
  const d=Math.floor(s/86400), h=Math.floor((s%86400)/3600);
  return h?d+' d '+h+' h':d+' d';
}
