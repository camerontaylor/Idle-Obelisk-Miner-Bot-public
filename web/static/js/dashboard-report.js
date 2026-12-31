/* ============================================================
   Morning report (features/report.py): GET /api/report?hours=N.
   Loaded when its view is opened, another time span is picked, or Refresh is
   pressed; read-only.
   ============================================================ */
const REPORT_WAIT=/^(?:farming floor \S+|waiting to move to floor .*?) for \['(.+)'\]$/;

/* A line of facts: [name, value] pairs; a missing value leaves its pair out. */
function _repFacts(pairs) {
  return `<dl class="facts">${pairs.filter(([, value]) => value !== null && value !== undefined && value !== '')
    .map(([name, value]) => `<div><dt>${esc(name)}</dt><dd>${esc(typeof value === 'number' ? fmtCount(value) : value)}</dd></div>`).join('')}</dl>`;
}
/* [[text, count], ...] as "text 47, other 22" with the counts of the same text added up. */
function _repCounts(rows, say = text => text) {
  const sums = new Map();
  for (const [text, count] of rows || []) sums.set(say(text), (sums.get(say(text)) || 0) + count);
  return [...sums].map(([text, count]) => `${text}: ${fmtCount(count)}`).join(', ');
}
/* "farming floor N for ['Equinine']" -> "Equinine" */
const _repWait = text => (REPORT_WAIT.exec(text) || [])[1]?.replace(/', '/g, ' and ') || text;
/* "bomb_gem_chain step 1 (bomb_chain)" -> "Bomb-Rotation: gem chain, step 1" */
function _repStep(text) {
  const [, slug, step] = /^(\S+) step (\S+)/.exec(text) || [];
  const workflow = slug && ((typeof botState !== 'undefined' && botState && botState.workflows) || []).find(wf => wf.slug === slug);
  return slug ? `${workflow ? workflow.name : slug}, step ${step}` : text;
}
function _repMinutes(minutes) { return typeof minutes === 'number' ? fmtAgo(minutes * 60) : null; }

function renderReport(d) {
  const el = document.getElementById('report-panel');
  if (!el) return;
  el.removeAttribute('aria-busy');
  if (!d || d.error) { el.textContent = `The report could not be made: ${d && d.error ? d.error : 'no data'}`; return; }
  const w = d.window, r = d.runs, f = d.floors, s = d.stars, t = d.targets, b = d.bombs, wf = d.workflows, a = d.arbiter, e = d.errors, rs = d.restarts;
  const named = id => (t.names || {})[id] || id;
  const section = (title, html) => `<section class="report-sec"><h3>${esc(title)}</h3>${html}</section>`;
  const fold = (title, html) => `<details class="wf-demand"><summary><span>${esc(title)}</span><span class="card-toggle">${icon('chevron-down')}</span></summary>${html}</details>`;
  const bought = Object.entries(t.bought_in_window || {}).map(([id, count]) => `${named(id)}${count > 1 ? ` (${fmtCount(count)} levels)` : ''}`);
  const problems = e.tracebacks + (e.error_lines || []).length;
  el.innerHTML = `<p class="hint">${esc(w.from)} to ${esc(w.to)}</p>`
    + section('Run', _repFacts([['Prestiges', r.prestiges], ['Highest level', r.best_level], ['This run', _repMinutes((r.current_run || {}).minutes)]]))
    + section('Floors', f.samples
      ? _repFacts([['Now', f.last], ['Middle', f.median], ['Lowest and highest', `${f.min} and ${f.max}`],
        ['On star floors', f.star_floor_observed_min ? `${Math.round(100 * f.star_floor_min / f.star_floor_observed_min)}% of the time` : null],
        ['Longest on', (f.time_by_floor_min || []).slice(0, 4).map(([floor, minutes]) => `floor ${floor}: ${_repMinutes(minutes)}`).join(', ')]])
      : '<p class="dim">No floor was read.</p>')
    + section('Stars', _repFacts([['Taps', s.taps], ['Per hour', s.taps_per_hour], ['Near misses', s.near_misses], ['Rainbow bursts', s.rainbow_bursts], ['Moves to a star floor', s.star_floor_moves]]))
    + section('Targets', _repFacts([['Bought', bought.join(', ') || 'Nothing'], ['Working on', t.armed ? named(t.armed) : 'Nothing'],
      ['Checks spent collecting', _repCounts((t.waiting_reasons || []).slice(0, 6), _repWait)]]))
    + section('Bombs', _repFacts([['Auto-fire switched to', _repCounts(b.auto_fire_switches)], ['Fire All taps', b.fire_all_taps]]))
    + section('Trouble', _repFacts([['Restarts', rs.count], ['Errors in the log', problems], ['Workflows stopped early', (wf.aborts || []).reduce((sum, [, count]) => sum + count, 0)],
      ['Incidents saved', (wf.incident_bundles || []).length]])
      + ((wf.aborts || []).length || a.checks || problems ? fold('Details', _repFacts([['Stopped early at', _repCounts(wf.aborts, _repStep)],
        ['Decisions checked', a.checks], ['With differences', a.with_differences], ['Differences', _repCounts(a.by_kind)],
        ['Error lines', _repCounts(e.error_lines)], ['Log lines read', w.log_lines]])) : ''));
}

function refreshReport() {
  const hours = (document.getElementById('report-hours') || {}).value || 12;
  const el = document.getElementById('report-panel');
  /* The last report stays until the new one is here, so the page keeps its height and the back button its place. */
  if (el && !el.querySelector('.report-sec')) el.textContent = 'Loading…';
  if (el) el.setAttribute('aria-busy', 'true');
  fetch(`/api/report?hours=${encodeURIComponent(hours)}`, {cache: 'no-store'})
    .then(r => r.json())
    .then(renderReport)
    .catch(() => renderReport({error: 'the bot cannot be reached'}));
}

document.addEventListener('DOMContentLoaded', function () {
  const open = () => { if (currentView() === 'report') refreshReport(); };
  onViewChange(open);
  open();
  document.getElementById('report-refresh').addEventListener('click', refreshReport);
  document.getElementById('report-hours').addEventListener('change', refreshReport);
});
