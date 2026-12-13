/* ============================================================
   Why? panel - the bomb decision (features/arbiter.py).
   Polls /api/arbiter while the card is open: the last decision for the
   floor, the auto-fire slot, Chain and the drone pause, the reasons
   ("because" lines), the observation trace it was compared with, and the
   age and source of every belief it used. Read-only.
   ============================================================ */
const WHY_POLL_MS = 15000;

function _whyAge(s) {
  if (s === null || s === undefined) return '-';
  if (s < 90) return `${Math.round(s)}s`;
  if (s < 5400) return `${Math.round(s / 60)}m`;
  return `${(s / 3600).toFixed(1)}h`;
}

function _whyVal(v) {
  if (v === null || v === undefined || v === '') return '-';
  if (typeof v === 'object') return JSON.stringify(v);
  return String(v);
}

function renderWhy(data) {
  const el = document.getElementById('why-panel');
  if (!el) return;
  if (!data || data.error) {
    el.textContent = data && data.error ? `error: ${data.error}` : 'no decision yet';
    return;
  }
  const d = data.decision || {};
  const claim = d.claim || data.claim || {};
  const head = [
    ['floor', `${_whyVal(d.floor)}${d.floor_exact ? '' : ' (guess)'}`],
    ['activity', claim.activity || d.activity], ['want floor', _whyVal(claim.floor)],
    ['bomb', _whyVal(d.bomb)],
    ['hand', d.hand ? `${_whyVal(d.hand.style)} ${_whyVal(d.hand.bomb)}` : '-'],
    ['Chain', _whyVal(d.chain)], ['drone pause', _whyVal(d.drone_mode)],
  ].map(([k, v]) => `<span>${esc(k)} <b>${esc(v)}</b></span>`).join('');
  const when = `${esc(data.time || '')} · ${esc(data.stage || '')}`
    + (data.age_s !== undefined ? ` · ${esc(_whyAge(data.age_s))} ago` : '');
  const differs = (data.differs || []).length
    ? `<div class="why-differs">shadow differs: ${(data.differs || []).map(esc).join('; ')}</div>` : '';
  const notes = (data.notes || []).length
    ? `<div class="dim">${(data.notes || []).map(esc).join('; ')}</div>` : '';
  /* Active claims (floor holds): activity, what it claims, time left or "no expiry" */
  const nowS = Date.now() / 1000;
  const chips = (d.claims || data.claims || []).filter(i => i.expires === null || i.expires === undefined || i.expires > nowS)
    .map(i => {
      const left = (i.expires === null || i.expires === undefined) ? 'no expiry' : `${_whyAge(i.expires - nowS)} left`;
      const floor = (i.floor === null || i.floor === undefined) ? 'this floor' : (i.floor === 'free' || i.floor === 'hold' ? i.floor : `floor ${i.floor}`);
      const owner = i.activity === claim.activity ? ' why-chip-owner' : '';
      return `<span class="why-chip${owner}" title="${esc(i.why || '')}">${esc(i.activity)} · ${esc(floor)} · ${esc(left)}</span>`;
    }).join('');
  const intents = `<div class="why-chips">${chips || '<span class="dim">no claim: floor Auto is free</span>'}</div>`;
  const because =`<ul class="why-because">${(d.because || []).map(b => `<li>${esc(b)}</li>`).join('')}</ul>`;
  const rows = Object.entries(data.beliefs || {}).map(([k, b]) =>
    `<tr><td>${esc(k)}</td><td class="${b.exact ? '' : 'guess'}">${esc(_whyVal(b.value))}</td>`
    + `<td class="dim">${esc(_whyAge(b.age_s))}</td><td class="dim">${esc(b.source)}</td></tr>`).join('');
  el.innerHTML = `<div class="why-head">${head}</div>${intents}<div class="dim">${when}</div>${differs}${notes}`
    + because + `<table class="why-beliefs"><tbody>${rows}</tbody></table>`;
}

function refreshWhy(force) {
  const body = document.getElementById('body-why');
  /* not while the card is collapsed, its view (More) is hidden, or the tab is in the background */
  if (!force && (!body || body.classList.contains('collapsed') || body.offsetParent === null || document.hidden)) return;
  fetch('/api/arbiter', {cache: 'no-store'})
    .then(r => r.json())
    .then(renderWhy)
    .catch(err => renderWhy({error: String(err)}));
}

document.addEventListener('DOMContentLoaded', function () {
  const hdr = document.querySelector('#card-why .card-hdr');
  if (hdr) hdr.addEventListener('click', () => setTimeout(() => refreshWhy(false), 0));
  refreshWhy(false);
  setInterval(() => refreshWhy(false), WHY_POLL_MS);
});
