/* ============================================================
   dashboard-format.js — amounts written the way the game writes them:
   engineering notation, the exponent a multiple of 3, three digits.
   Used by the Resources and the Targets view.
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
