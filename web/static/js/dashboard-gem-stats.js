/* ============================================================
   dashboard-gem-stats.js — Freebie gems on the Report page
   Label | On | Total | Per hour, for the session, 24 h, 7 days and all time.
   ============================================================ */

/* -- Average mode: 'wallclock' (default) or 'uptime' -- */
var _gsAvgMode = 'wallclock';

function toggleGsAvgMode() {
  _gsAvgMode = (_gsAvgMode === 'wallclock') ? 'uptime' : 'wallclock';
  /* Force re-render with last known data */
  _gsLastFingerprint = '';
  if (_gsLastData) updateGemStatsCard(_gsLastData);
}

/* Cache last bot_state data so we can re-render on mode toggle */
var _gsLastData = null;

function _gsFmt(n) {
  return n == null ? '\u2013' : fmtCount(Number(n));
}

/* ---- Remaining-time tooltip for hourglass icons ---- */
function _gsRemaining(sec) {
  if (!sec || sec <= 0) return null;
  sec = Math.ceil(sec);
  var d = Math.floor(sec / 86400);
  var h = Math.floor((sec % 86400) / 3600);
  var m = Math.floor((sec % 3600) / 60);
  if (d > 0) return '~' + d + 'd ' + h + 'h';
  if (h > 0) return '~' + h + 'h ' + m + 'm';
  return '~' + Math.max(1, m) + 'm';
}

function _gsVal(val, tooltip) {
  if (val == null || val === undefined) {
    var tip = tooltip ? ' title="' + tooltip + '"' : '';
    return '<span class="gs-nodata"' + tip + '>&#x23F3;</span>';
  }
  return _gsFmt(val);
}

/* ---- Uptime formatting ---- */
function _gsUptimeShort(sec) {
  /* < 24h: "H:MM", 1-99d: "Xd Yh", 100d+: "Xd" */
  if (sec == null || sec === undefined) return null;
  sec = Math.max(0, Math.floor(sec));
  var d = Math.floor(sec / 86400);
  var h = Math.floor((sec % 86400) / 3600);
  var m = Math.floor((sec % 3600) / 60);
  if (d >= 100) return d + 'd';
  if (d >= 1) return d + 'd ' + h + 'h';
  return h + ':' + ('0' + m).slice(-2);
}

function _gsUptimeFull(sec) {
  /* Always full: "Xd Yh Zm" */
  if (sec == null || sec === undefined) return '';
  sec = Math.max(0, Math.floor(sec));
  var d = Math.floor(sec / 86400);
  var h = Math.floor((sec % 86400) / 3600);
  var m = Math.floor((sec % 3600) / 60);
  var parts = [];
  if (d > 0) parts.push(d + 'd');
  if (h > 0 || d > 0) parts.push(h + 'h');
  parts.push(m + 'm');
  return parts.join(' ');
}

function _gsUptimeCell(sec, tooltip, suffix) {
  if (sec == null || sec === undefined) {
    var tip = tooltip ? ' title="' + tooltip + '"' : '';
    return '<span class="gs-nodata"' + tip + '>&#x23F3;</span>';
  }
  var short = _gsUptimeShort(sec);
  var sfx = suffix ? '<span class="gs-up-suffix">' + suffix + '</span>' : '';
  if (sec >= 86400) {
    return '<span title="' + _gsUptimeFull(sec) + '">' + short + '</span>' + sfx;
  }
  return short + sfx;
}

function _gsDate(ts) {
  if (!ts || ts <= 0) return null;
  var d = new Date(ts * 1000);
  var y = d.getFullYear();
  var m = ('0' + (d.getMonth() + 1)).slice(-2);
  var day = ('0' + d.getDate()).slice(-2);
  return y + '-' + m + '-' + day;
}

function resetGemStats() {
  if (!confirm('Reset all statistics?\n\nThis clears everything: all-time totals, 24h/7d history, uptime tracking, and session counters.\nThis cannot be undone.')) return;
  fetch('/api/gem_stats/reset', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode: 'alltime' })
  })
    .then(function(r) { return r.json(); })
    .then(function(r) {
      if (r.ok) showToast('Gem statistics reset');
      else showToast('Reset failed: ' + (r.error || '?'), true);
    })
    .catch(function(e) { showToast('Reset error: ' + e, true); });
}

function manualAddGem() {
  if (!_gsLastData || !_gsLastData.gem_statistics || !_gsLastData.gem_statistics.active) return;
  var label = 'Freebie gem';
  if (!confirm('Count one freebie claim you made yourself?')) return;
  fetch('/api/gem_stats/manual_add', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ type: 'gem' })
  })
    .then(function(r) { return r.json(); })
    .then(function(r) {
      if (r.ok) showToast(label + ' claim added: ' + r.amount + ' gems');
      else showToast('Add failed: ' + (r.error || '?'), true);
    })
    .catch(function(e) { showToast('Add error: ' + e, true); });
}

/**
 * Build stats table for one gem type.
 * 4 columns: Label | Uptime | Total | avg/h
 * Respects _gsAvgMode: 'wallclock' uses wall-clock averages, 'uptime' uses bot-uptime averages.
 */
function _gsSection(s, sinceDate, tips) {
  var isUptime = (_gsAvgMode === 'uptime');
  var avgTooltip = isUptime
    ? 'Average over the time the workflow was on. Tap for the average over the whole time.'
    : 'Average over the whole time, offline included. Tap for the average over the time the workflow was on.';
  var avgLabel = isUptime ? 'Per hour on' : 'Per hour';

  var h = '<table class="gs-table">';
  h += '<thead>';
  h += '<tr class="gs-th-cols">';
  h += '<td></td>';
  h += '<td class="gs-col-up">On</td>';
  h += '<td>Gems</td>';
  h += '<td><button class="gs-avg-toggle" type="button" onclick="toggleGsAvgMode()" aria-label="' + avgLabel + '. ' + avgTooltip + '" title="' + avgTooltip + '">' + avgLabel + '</button></td>';
  h += '</tr></thead><tbody>';

  /* Session -- always uses session uptime as denominator (identical in both modes) */
  h += '<tr>';
  h += '<td class="gs-td-label">Session</td>';
  h += '<td class="gs-td-up gs-col-up">' + _gsUptimeCell(s.up_session, tips.session) + '</td>';
  h += '<td class="gs-td-val">' + _gsFmt(s.session) + '</td>';
  h += '<td class="gs-td-avg">' + _gsVal(s.avg_session, tips.session) + '</td>';
  h += '</tr>';

  /* last 24h */
  var avg24 = isUptime ? s.avg_up_24h : s.avg_24h;
  var sfx24 = (!isUptime && s.up_24h != null) ? '/24h' : null;
  h += '<tr>';
  h += '<td class="gs-td-label">Last 24 h</td>';
  h += '<td class="gs-td-up gs-col-up">' + _gsUptimeCell(s.up_24h, tips.h24, sfx24) + '</td>';
  h += '<td class="gs-td-val">' + _gsVal(s.last_24h, tips.h24) + '</td>';
  h += '<td class="gs-td-avg">' + _gsVal(avg24, tips.h24) + '</td>';
  h += '</tr>';

  /* last 7 days */
  var avg7 = isUptime ? s.avg_up_7d : s.avg_7d;
  var sfx7 = (!isUptime && s.up_7d != null) ? '/7d' : null;
  h += '<tr>';
  h += '<td class="gs-td-label">Last 7 days</td>';
  h += '<td class="gs-td-up gs-col-up">' + _gsUptimeCell(s.up_7d, tips.d7, sfx7) + '</td>';
  h += '<td class="gs-td-val">' + _gsVal(s.last_7d, tips.d7) + '</td>';
  h += '<td class="gs-td-avg">' + _gsVal(avg7, tips.d7) + '</td>';
  h += '</tr>';

  /* All-Time -- show date directly as label */
  var atLabel = sinceDate ? 'Since <span class="nowrap">' + sinceDate + '</span>' : 'All-Time';
  var avgAt = isUptime ? s.avg_up_alltime : s.avg_alltime;
  var atSuffix = null;
  if (!isUptime && s.wallclock_alltime != null && s.wallclock_alltime > 0) {
    atSuffix = '/' + _gsUptimeShort(s.wallclock_alltime);
  }
  h += '<tr>';
  h += '<td class="gs-td-label">' + atLabel + '</td>';
  h += '<td class="gs-td-up gs-col-up">' + (s.legacy ? '<span title="Historical uptime unavailable">&ndash;</span>' : _gsUptimeCell(s.up_alltime, tips.alltime, atSuffix)) + '</td>';
  h += '<td class="gs-td-val">' + _gsFmt(s.alltime) + '</td>';
  h += '<td class="gs-td-avg">' + (s.legacy && isUptime ? '<span title="Historical uptime unavailable">&ndash;</span>' : _gsVal(avgAt, tips.alltime)) + '</td>';
  h += '</tr>';

  h += '</tbody></table>';
  return h;
}

/* -- Fingerprint to skip redundant re-renders -- */
var _gsLastFingerprint = '';

function _gsFingerprint(gs) {
  return [
    Math.floor((gs.uptime_session_s || 0) / 60),
    gs.uptime_24h_s, gs.uptime_7d_s,
    Math.floor((gs.uptime_alltime_s || 0) / 60),
    Math.floor((gs.wallclock_alltime_s || 0) / 60),
    gs.gem_since_startup, gs.gem_last_24h, gs.gem_last_7d, gs.gem_alltime,
    gs.gem_avg_per_hour_session, gs.gem_avg_per_hour_24h, gs.gem_avg_per_hour_7d, gs.gem_avg_per_hour_alltime,
    gs.gem_avg_per_hour_uptime_24h, gs.gem_avg_per_hour_uptime_7d, gs.gem_avg_per_hour_uptime_alltime,
    gs.stats_start_ts, gs.last_reset_ts, gs.active, gs.alltime_uptime_complete,
    Math.ceil((gs.wallclock_remaining_24h_s || 0) / 60), Math.ceil((gs.wallclock_remaining_7d_s || 0) / 60)
  ].join('|');
}

function updateGemStatsCard(d) {
  var gs = d.gem_statistics;
  if (!gs) return;

  _gsLastData = d;

  var paused = gs.active !== true;
  var card = document.getElementById('card-gem-stats');
  if (card) card.classList.toggle('gs-paused', paused);
  var inactive = document.getElementById('gs-inactive');
  if (inactive) inactive.hidden = !paused;
  var add = document.getElementById('gs-add');
  if (add) add.disabled = paused;
  var legacy = document.getElementById('gs-legacy');
  if (legacy) legacy.hidden = gs.alltime_uptime_complete !== false;

  /* Skip re-render if nothing visible changed */
  var fp = _gsFingerprint(gs);
  if (fp === _gsLastFingerprint) return;
  _gsLastFingerprint = fp;

  var container = document.getElementById('gs-content');
  if (!container) return;

  var sinceTs = gs.stats_start_ts;
  var sinceDate = _gsDate(sinceTs);

  /* Remaining-time tooltips */
  var uptime = gs.uptime_session_s || 0;
  var up24h = gs.uptime_24h_s;
  var up7d = gs.uptime_7d_s;
  var upAll = gs.uptime_alltime_s || 0;
  var wc24h = gs.wallclock_remaining_24h_s;
  var wc7d = gs.wallclock_remaining_7d_s;
  var firstTs = gs.stats_start_ts || 0;
  var tips = { session: null, h24: null, d7: null, alltime: null };

  if (uptime < 3600)
    tips.session = 'available after 1h session uptime (' + _gsRemaining(3600 - uptime) + ' remaining)';
  if (firstTs <= 0)
    tips.h24 = 'available 24h after the Freebie claimer is first activated';
  else if (up24h == null)
    tips.h24 = 'available after 24h since statistics started (' + _gsRemaining(wc24h) + ' remaining)';
  if (firstTs <= 0)
    tips.d7 = 'available 7 days after the Freebie claimer is first activated';
  else if (up7d == null)
    tips.d7 = 'available after 7 days since statistics started (' + _gsRemaining(wc7d) + ' remaining)';
  var alltimeReference = _gsAvgMode === 'uptime' ? upAll : (gs.wallclock_alltime_s || 0);
  if (alltimeReference < 3600)
    tips.alltime = 'available after 1h ' + (_gsAvgMode === 'uptime' ? 'active uptime' : 'wall-clock time') + ' (' + _gsRemaining(3600 - alltimeReference) + ' remaining)';
  if (gs.alltime_uptime_complete === false && _gsAvgMode === 'uptime')
    tips.alltime = 'Historical All-Time uptime is unavailable';

  var wcAlltime = gs.wallclock_alltime_s || 0;

  container.innerHTML = _gsSection({
    legacy: gs.alltime_uptime_complete === false,
    session:     gs.gem_since_startup,
    last_24h:    gs.gem_last_24h,
    last_7d:     gs.gem_last_7d,
    alltime:     gs.gem_alltime,
    avg_session: gs.gem_avg_per_hour_session,
    avg_24h:     gs.gem_avg_per_hour_24h,
    avg_7d:      gs.gem_avg_per_hour_7d,
    avg_alltime: gs.gem_avg_per_hour_alltime,
    avg_up_24h:      gs.gem_avg_per_hour_uptime_24h,
    avg_up_7d:       gs.gem_avg_per_hour_uptime_7d,
    avg_up_alltime:  gs.gem_avg_per_hour_uptime_alltime,
    up_session:  gs.uptime_session_s,
    up_24h:      gs.uptime_24h_s,
    up_7d:       gs.uptime_7d_s,
    up_alltime:  gs.uptime_alltime_s,
    wallclock_alltime: wcAlltime
  }, sinceDate, tips);
}
