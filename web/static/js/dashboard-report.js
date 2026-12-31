/* ============================================================
   Morning report card (features/report.py): GET /api/report?hours=N.
   Loaded when its view or the card is opened, or Refresh is pressed; read-only.
   ============================================================ */
function _repPairs(rows) {
  return (rows || []).map(r => `${esc(r[0])} <b>${esc(r[1])}</b>`).join(', ') || 'none';
}

function renderReport(d) {
  const el = document.getElementById('report-panel');
  if (!el) return;
  el.removeAttribute('aria-busy');
  if (!d || d.error) { el.textContent = `error: ${d && d.error ? d.error : 'no data'}`; return; }
  const w = d.window, r = d.runs, f = d.floors, s = d.stars;
  const t = d.targets, b = d.bombs, wf = d.workflows, a = d.arbiter, e = d.errors, rs = d.restarts;
  const sec = (title, html) => `<div class="report-sec">${esc(title)}</div><div class="report-kv">${html}</div>`;
  const kv = (k, v) => `<span>${esc(k)} <b>${esc(v)}</b></span>`;
  const floors = f.samples
    ? kv('min/median/max', `${f.min}/${f.median}/${f.max}`) + kv('last', f.last)
      + kv('star-floor flag', `${f.star_floor_min} of ${f.star_floor_observed_min} min`)
      + `<div class="dim">time by floor (min): ${_repPairs(f.time_by_floor_min)}</div>`
    : 'no floor samples';
  const bought = Object.entries(t.bought_in_window || {}).map(([k, v]) => `${esc(k)} x${esc(v)}`).join(', ') || 'none';
  el.innerHTML =
    `<div class="dim">${esc(w.from)} to ${esc(w.to)}, ${esc(w.log_lines)} log lines</div>`
    + sec('Runs', kv('runs seen', r.runs_seen) + kv('prestiges', r.prestiges) + kv('best level', r.best_level ?? '-')
        + kv('current run (min)', r.current_run.minutes ?? '-'))
    + sec('Floors', floors)
    + sec('Stars', kv('taps', s.taps) + kv('taps/h', s.taps_per_hour) + kv('near misses', s.near_misses)
        + kv('rainbow bursts', s.rainbow_bursts) + kv('star moves', s.star_floor_moves))
    + sec('Targets', kv('bought', bought) + kv('armed', t.armed || '-')
        + `<div class="dim">waiting: ${_repPairs((t.waiting_reasons || []).slice(0, 3))}</div>`)
    + sec('Bombs', `<div>auto-fire switches: ${_repPairs(b.auto_fire_switches)}</div>` + kv('Fire All taps', b.fire_all_taps))
    + sec('Workflows', `<div>aborts: ${_repPairs(wf.aborts)}</div>` + kv('incident bundles', (wf.incident_bundles || []).length))
    + sec('Decisions', kv('checks', a.checks) + kv('with differences', a.with_differences)
        + `<div class="dim">${_repPairs(a.by_kind)}</div>`)
    + sec('Errors and restarts', kv('tracebacks', e.tracebacks) + kv('error lines', (e.error_lines || []).length)
        + kv('restarts', rs.count));
}

function refreshReport() {
  const hours = (document.getElementById('report-hours') || {}).value || 12;
  const el = document.getElementById('report-panel');
  /* The last report stays until the new one is here, so the page keeps its height and the back button its place. */
  if (el && !el.querySelector('.report-sec')) el.textContent = 'loading...';
  if (el) el.setAttribute('aria-busy', 'true');
  fetch(`/api/report?hours=${encodeURIComponent(hours)}`, {cache: 'no-store'})
    .then(r => r.json())
    .then(renderReport)
    .catch(err => renderReport({error: String(err)}));
}

document.addEventListener('DOMContentLoaded', function () {
  const hdr = document.querySelector('#card-report .card-hdr');
  if (hdr) hdr.addEventListener('click', () => setTimeout(() => {
    const body = document.getElementById('body-report');
    if (body && !body.classList.contains('collapsed')) refreshReport();
  }, 0));
  const open = () => {
    const body = document.getElementById('body-report');
    if (currentView() === 'report' && body && !body.classList.contains('collapsed')) refreshReport();
  };
  onViewChange(open);
  open();
  const btn = document.getElementById('report-refresh');
  if (btn) btn.addEventListener('click', refreshReport);
  const sel = document.getElementById('report-hours');
  if (sel) sel.addEventListener('change', refreshReport);
});
