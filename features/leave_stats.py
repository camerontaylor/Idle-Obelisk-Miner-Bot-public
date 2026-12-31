# features/leave_stats.py - which workflow runs leave the mine, and with paused drones
"""Shadow for the old plan's R9 (docs/SIMPLIFY_PLAN.md S6): "`leaves_mine` on
workflows that open menus, the engine resumes drones as a pre-step".

Today the drones are switched back on by a hook on the first tap that leaves
the mine (core.tapper leave hook -> floor_drones.resume_drones_for_leaving). The
plan would switch them on once at the start of every workflow marked
`leaves_mine`. Whether that is a gain depends on facts nobody has counted:
which workflows leave the mine at all, how often, how long after their start,
and how often a marked workflow would switch the drones on although its run
then stays on the mine (a needless resume of a pause the owner's row wants).

This module only counts. Per top-level workflow run it notes whether the
drones were paused at the start, whether a tap left the mine, after how many
seconds, and whether the hook switched the drones on. `state.workflow_leaves`
holds the totals per workflow; every ten minutes of runs the table is journaled
(stage `leave_stats` in temp/decisions.jsonl). Nothing reads it to act.
"""
import threading
import time

import config.app_state as state

# The table is in memory: a restart starts it again. Ten minutes, not an hour,
# so a night of deploys (restarts 15 to 40 minutes apart on 2026-12-31) still
# leaves lines. Each line is the whole table since the start.
JOURNAL_EVERY_S = 600.0
NO_WORKFLOW = "(no workflow)"
_FIELDS = ("runs", "paused_at_start", "left", "left_paused", "stayed_paused", "resumed_by_hook")

_lock = threading.Lock()
_run = None
_journaled_ts = 0.0


def _table():
    table = getattr(state, "workflow_leaves", None)
    if not isinstance(table, dict):
        table = state.workflow_leaves = {}
    return table


def _row(slug):
    row = _table().get(slug)
    if row is None:
        row = _table()[slug] = dict.fromkeys(_FIELDS, 0)
        row["leave_after_s"] = 0.0
    return row


def _drones_paused():
    try:
        from features import floors
        return bool(floors.S._drones_paused)
    except Exception:
        return False


def begin(slug, now=None, paused=None):
    """A top-level workflow run starts."""
    global _run
    now = time.time() if now is None else float(now)
    with _lock:
        _run = {"slug": str(slug), "start": now, "left": None,
                "paused": _drones_paused() if paused is None else bool(paused), "resumed": False}


def note_leave(resumed=False, now=None):
    """A tap is about to leave the mine (the tapper's leave hook). `resumed`:
    the hook switched the drones on for it."""
    now = time.time() if now is None else float(now)
    with _lock:
        if _run is None:
            row = _row(NO_WORKFLOW)
            row["left"] += 1
            row["resumed_by_hook"] += int(bool(resumed))
            return
        if _run["left"] is None:
            _run["left"] = now - _run["start"]
        _run["resumed"] = _run["resumed"] or bool(resumed)


def end(now=None, journal=None):
    """The run is over: fold it into the totals. `stayed_paused` is the case
    a `leaves_mine` pre-step would get wrong: drones paused at the start and
    the run never left the mine."""
    global _run, _journaled_ts
    now = time.time() if now is None else float(now)
    with _lock:
        run, _run = _run, None
        if run is None:
            return
        row = _row(run["slug"])
        row["runs"] += 1
        row["paused_at_start"] += int(run["paused"])
        if run["left"] is not None:
            row["left"] += 1
            row["left_paused"] += int(run["paused"])
            row["leave_after_s"] = round(row["leave_after_s"] + run["left"], 2)
        elif run["paused"]:
            row["stayed_paused"] += 1
        row["resumed_by_hook"] += int(run["resumed"])
        if not _journaled_ts:
            _journaled_ts = now
        due = now - _journaled_ts >= JOURNAL_EVERY_S
        if due:
            _journaled_ts = now
            snapshot = {slug: dict(r) for slug, r in _table().items()}
    if due:
        try:
            if journal is None:
                from features import arbiter
                journal = arbiter.write_journal
            journal({"ts": now, "stage": "leave_stats", "workflows": snapshot})
        except Exception:
            pass


def reset():
    global _run, _journaled_ts
    with _lock:
        _run, _journaled_ts = None, 0.0
        state.workflow_leaves = {}
