# features/run_tracker.py - Prestige run tracking and prestige timing
"""
Tracks the current prestige run from level-detection readings and decides
when a prestige pays off.

Why level is enough: the game's Prestige Points gain depends only on the
level reached in the run (wiki, Prestige page, read 2026-12-02):

    PP = 12 * 1.084 ** (level - 10) * PP gain multiplier      (level < 200)

So each level adds about 8.1 % (ln 1.084 = 0.0807) to the gain. PP per hour
of play is maximised by prestiging once the marginal gain rate drops below
the run's average rate:

    d(PP)/dt < PP / T   <=>   time per level > ln(1.084) * T

where T is the run time so far. The time since the last level-up is a lower
bound for the current level's duration, so a prestige is due once

    stall >= max(min_stall_s, ratio * T)         (ratio defaults to 0.08)

or once the stall exceeds max_stall_s (level cap or a stuck run).

Readings are median-filtered over three scans so that a single misread
neither looks like a level-up nor like a prestige. A prestige is noticed
either explicitly (`mark_prestige`, called by the prestige workflow after
its Confirm tap) or from a confirmed level drop (manual prestiges).

State persists in temp/run_tracker.json so a bot restart keeps the run.
"""
import math
import threading
import time

import config.app_state as state
import config.settings as s
from config.json_store import atomic_write_json, read_json
from core.file_logger import bot_log

_LOCK = threading.Lock()
_DROP_LEVELS = 5            # filtered level this far below the run's best = new run
LEVEL_STALE_AFTER_S = 120.0  # no good level reading this long -> state.current_level None
_PP_GROWTH = 1.084          # PP growth per level (wiki)

_run = {
    "run_start_ts": 0.0,     # start of the current run (0 = unknown)
    "best_level": 0,         # highest filtered level of this run
    "last_levelup_ts": 0.0,  # when best_level was first seen
    "levelups": [],          # [[ts, level], ...] of this run (for tuning and logs)
    "predict_first": None,   # [ts, level, remaining_min] when the XP predictor first said due (shadow)
    "prestiged_at": 0.0,     # last confirmed prestige (workflow or level drop); 0 = none seen
}
_readings = []               # last raw readings (level) for the median filter
_reading_ts = []             # their timestamps (a level-up dates from its first reading)
_xp = []                     # recent (ts, level, xp, xp_needed, bomb) HUD readings (in memory)
_live_xp = None              # the newest (ts, level, xp, xp_needed), once a second; not part of the rate
XP_GROWTH = 1.2              # xp_needed per level: x1.200 at every level 34-173 (HUD, 2026-12-07)
XP_RATE_WINDOW_S = 300.0     # the XP rate uses readings this recent ...
XP_RATE_MIN_SPAN_S = 50.0    # ... spanning at least this long, all under the same auto-fire bomb
_loaded = False


def _path():
    return s.TEMP_DIR / "run_tracker.json"


def _log(msg):
    bot_log(msg, getattr(s, "RUN_TRACKER_LOG_LEVEL", "FULL"))


def _load():
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        data = read_json(_path())
    except Exception:
        data = None
    if isinstance(data, dict):
        for key in _run:
            if key in data:
                _run[key] = data[key]


def _save():
    try:
        s.TEMP_DIR.mkdir(parents=True, exist_ok=True)
        atomic_write_json(_path(), _run)
    except Exception as exc:
        _log(f"[RUN] could not save run state: {type(exc).__name__}: {exc}")


def _base_pp_per_hour(level, seconds):
    """PP per hour without the account's multiplier (only for comparing runs)."""
    if seconds <= 0 or level < 20:
        return 0.0
    return 12 * _PP_GROWTH ** (level - 10) / (seconds / 3600.0)


def hindsight(levelups, start, end):
    """Best prestige point of a finished run in hindsight: (level, minutes,
    share) where share = this run's PP/h over the best PP/h it could have had
    by prestiging at an earlier level-up. None without data."""
    if not start or end <= start or not levelups:
        return None
    best_level = max(int(lv) for _t, lv in levelups)
    actual = _base_pp_per_hour(best_level, end - start)
    best = max(((_base_pp_per_hour(int(lv), float(t) - start), int(lv), float(t))
                for t, lv in levelups if float(t) - start >= 300), default=None)
    if not best or not actual or best[0] <= 0:
        return None
    rate, level, ts = max(best, (actual, best_level, end))
    return level, (ts - start) / 60.0, actual / rate


def _summary(now):
    start = float(_run["run_start_ts"] or 0)
    if not start or not _run["best_level"]:
        return "previous run unknown"
    dur = now - start
    text = (f"previous run: best level {_run['best_level']} after {dur / 60:.1f} min "
            f"(base PP/h {_base_pp_per_hour(_run['best_level'], dur):.3g})")
    hs = hindsight(_run.get("levelups") or [], start, now)
    if hs:
        text += f"; hindsight best: level {hs[0]} at {hs[1]:.1f} min, this run {hs[2]:.0%} of it"
    pf = _run.get("predict_first")
    if pf:
        text += (f"; XP predictor first due at level {int(pf[1])} after "
                 f"{(float(pf[0]) - start) / 60:.1f} min (next level {float(pf[2]):.1f} min away)")
    elif start:
        text += "; XP predictor never due"
    try:  # last readings before the prestige (pickaxe, contracts, bombs, gems)
        from features import metrics
        extra = metrics.summary(_SUMMARY_METRICS, since=start, now=now)
        if extra:
            text += "; at prestige: " + extra
    except Exception:
        pass
    return text


_SUMMARY_METRICS = ("pickaxe_level", "contract.exp_gain", "contract.prestige_point_gain",
                    "contract.base_game_speed", "contract.vein_income", "contract.golden_vein_chance",
                    "contracts_completed", "bombs.exp", "gems")


def _start_run(ts, reason, level=0, prestige=False):
    now = time.time()
    _log(f"[RUN] new run ({reason}); {_summary(now)}")
    _run["run_start_ts"] = ts
    if prestige:
        # Owner 2026-12-19: data read before this time (panel balances, HUD gold
        # and gems, the stats export, stored cost amounts) counts as missing
        # (features/game_data.py). A first reading with an unknown start is no
        # prestige and leaves it alone.
        _run["prestiged_at"] = ts
    _run["best_level"] = int(level)
    _run["last_levelup_ts"] = ts
    _run["levelups"] = [[ts, int(level)]] if level else []
    _run["predict_first"] = None
    _save()


def note_level(level, ts=None):
    """Feed one level-detection reading (called by features/detect_level.py)."""
    if level is None:
        return
    ts = float(ts or time.time())
    with _LOCK:
        _load()
        _readings.append(int(level))
        _reading_ts.append(ts)
        del _readings[:-3]
        del _reading_ts[:-3]
        if len(_readings) < 3:
            if not _run["run_start_ts"]:
                # First ever reading: the run start is unknown; count from now.
                _start_run(ts, "first reading, start unknown", level)
            return
        filtered = sorted(_readings)[1]
        best = int(_run["best_level"] or 0)
        dropped = False
        if not _run["run_start_ts"]:
            _start_run(ts, "first reading, start unknown", filtered)
        elif (best and len(_readings) == 3
              and all(lv < best - _DROP_LEVELS for lv in _readings)):
            # A drop needs three readings below best - 5: two misreads can
            # share a median with one old reading (125,125,25,25 started a
            # new run before); three scans still notice a real prestige.
            _start_run(ts, f"level dropped {best} -> {filtered}", filtered, prestige=True)
            state.current_level = None       # the old run's level is no longer current
            state.current_level_ts = 0.0
            dropped = True
        elif filtered > best:
            # 2026-12-08: the median needs a second reading of the new level,
            # so `ts` is about one scan late; the first reading at or above
            # it dates the level-up (12:09: HUD 125 at :03, stall counted to :55).
            first = min((t for lv, t in zip(_readings, _reading_ts) if lv >= filtered), default=ts)
            _run["best_level"] = filtered
            _run["last_levelup_ts"] = first
            _run["levelups"].append([first, filtered])
            del _run["levelups"][:-400]
            _save()
    if dropped:
        reset_features("manual prestige (level drop)")


def level_in_run(level):
    """Whether a level reading can belong to the run this tracker is timing.
    False for a level more than _DROP_LEVELS below the run's best: that is
    what the first readings after a prestige nobody told the tracker about
    look like, during the three readings `note_level` takes to confirm the
    drop and start the new run. Until then the run age, the stall and every
    other per-run number still describe the old run. Read-only."""
    try:
        level = int(level)
    except (TypeError, ValueError):
        return False
    with _LOCK:
        _load()
        if not _run["run_start_ts"]:
            return False
        return level >= int(_run["best_level"] or 0) - _DROP_LEVELS


def drop_pending(level):
    """True when a run is tracked and this level reading is too far below its
    best to belong to it: the unconfirmed-prestige window of `level_in_run`.
    False without a tracked run or a reading (nothing contradicts anything
    then). Read-only."""
    try:
        level = int(level)
    except (TypeError, ValueError):
        return False
    with _LOCK:
        _load()
        best = int(_run["best_level"] or 0)
        return bool(_run["run_start_ts"]) and best > 0 and level < best - _DROP_LEVELS


def reset_features(why):
    """Per-run feature state that a prestige invalidates (as the workflow's
    mark_prestige step does). 2026-12-07 20:47: after the owner's manual
    prestige the floor manager still held the previous run's deepest floor
    (72), took the climb to 48 as done and parked on star floors 13-22 for
    the whole run (best level 108 instead of climbing)."""
    try:
        from features import detect_floor, econ, floors, targets
        floors.reset_after_prestige()
        targets.reset_after_prestige()
        detect_floor.reset_after_prestige()
        econ.reset_after_prestige()   # after detect_floor: floor 1 is the new run's deepest
        from features import prestige_hold
        prestige_hold.reset()         # the prestige hold clock is per run
        _log(f"[RUN] per-run floor/target state reset ({why})")
    except Exception as exc:
        _log(f"[RUN] per-run state reset failed ({why}): {exc}")


def mark_prestige():
    """The bot just pressed Confirm on the Prestige page."""
    state.current_level = None
    state.current_level_ts = 0.0
    with _LOCK:
        _load()
        _readings.clear()
        _reading_ts.clear()
        _start_run(time.time(), "prestige confirmed by workflow", prestige=True)


def prestiged_at():
    """When the game last prestiged (epoch seconds; 0.0 when none was seen);
    persisted across restarts with the run state."""
    with _LOCK:
        _load()
        return float(_run.get("prestiged_at") or 0.0)


def run_start_ts():
    """Start of the current run (0.0 when unknown); persisted across restarts."""
    with _LOCK:
        _load()
        return float(_run["run_start_ts"] or 0.0)


def snapshot():
    with _LOCK:
        _load()
        now = time.time()
        start = float(_run["run_start_ts"] or 0)
        last = float(_run["last_levelup_ts"] or 0)
        return {
            "run_s": (now - start) if start else None,
            "best_level": int(_run["best_level"] or 0),
            "stall_s": (now - last) if last else None,
        }


def note_xp(level, xp, need, bomb, ts=None):
    """One HUD XP reading (features/detect_level.py, about once a minute)."""
    if level is None or xp is None or not need:
        return
    ts = float(ts or time.time())
    with _LOCK:
        if _xp and int(level) < _xp[-1][1] - _DROP_LEVELS:
            _xp.clear()                                   # a new run
        _xp.append((ts, int(level), float(xp), float(need), str(bomb or "")))
        del _xp[:-12]


def note_live_xp(level, xp, need, ts):
    """The HUD XP as of now (features/game_data.py hud_detect, once a second),
    for `latest_xp` only. The XP rate keeps its once-a-minute readings: it
    needs its twelve to span minutes."""
    global _live_xp
    with _LOCK:
        _live_xp = (float(ts), int(level), float(xp), float(need))


def _gain(a, b):
    """XP earned from reading a to reading b. The HUD XP is cumulative within
    the run ("13.0e12 / 14.6e12" at level 136, 2026-12-08 13:05), so this is
    the plain difference; adding level costs per level-up overstated the
    rate ~15x across level-ups."""
    if b[1] < a[1] or b[2] < a[2]:
        return None
    return b[2] - a[2]


def latest_xp():
    """The latest HUD XP reading (ts, level, xp, xp_needed) or None."""
    with _LOCK:
        newest = _xp[-1][:4] if _xp else None
        if _live_xp and (newest is None or _live_xp[0] >= newest[0]):
            newest = _live_xp
        return newest


def level_fraction(xp, need):
    """How far the XP bar is through the current level (0..1), or None for a
    misread. The HUD shows cumulative XP and the cumulative threshold of the
    next level (2026-12-08: "13.0e12 / 14.6e12" at level 136); the level
    started at about need / XP_GROWTH (250 x 1.2^L, the -250 is negligible)."""
    if not need or need <= 0 or xp is None:
        return None
    start = float(need) / XP_GROWTH
    span = float(need) - start
    if xp < start * 0.98 or xp > float(need) * 1.02:
        return None
    return min(1.0, max(0.0, (float(xp) - start) / span))


def xp_rate(now=None):
    """(XP per minute, readings used) from the latest readings that share the
    current auto-fire bomb, or (None, why). A bomb switch (Exp ran out, the
    Veinmorpher took the slot) starts a new window, so the rate is never a
    mix of two bomb regimes."""
    now = float(now or time.time())
    with _LOCK:
        pts = list(_xp)
    if not pts or now - pts[-1][0] > XP_RATE_WINDOW_S:
        return None, "no recent XP reading"
    bomb = pts[-1][4]
    win = []
    for p in reversed(pts):
        if p[4] != bomb or now - p[0] > XP_RATE_WINDOW_S:
            break
        win.append(p)
    win.reverse()
    if len(win) < 2 or win[-1][0] - win[0][0] < XP_RATE_MIN_SPAN_S:
        return None, f"too few readings under {bomb or 'this bomb'}"
    got = _gain(win[0], win[-1])
    if got is None or got <= 0:
        return None, "XP did not grow"
    return got / ((win[-1][0] - win[0][0]) / 60.0), len(win)


def project(level, left_min, need, rate, run_min, ratio, max_levels=40):
    """At a fixed XP rate: (level, minutes from now) where the next level
    would first take longer than ratio x run time, i.e. the prestige level
    the predictor will reach. None without a rate."""
    if not rate or rate <= 0:
        return None
    # `need` is the HUD's cumulative threshold of the current level; the next
    # level costs threshold x (1.2 - 1), then x1.2 per level.
    t, lv, step = 0.0, int(level), left_min
    cost = float(need) * (XP_GROWTH - 1)
    for _ in range(max_levels):
        if step >= float(ratio) * (run_min + t):
            return lv, t
        t += step
        lv += 1
        step = cost / rate
        cost *= XP_GROWTH
    return lv, t


def predict_due(ratio=0.08, min_level=50, min_run_s=600.0, now=None):
    """Shadow prestige rule from the XP bar (owner 2026-12-07): finishing the
    current level pays (PP x1.084 for the remaining time r) only while
    r < ratio * T (exact discrete rule: 1.084 T > T + r  <=>  r < 0.084 T).
    Unlike the stall rule it knows a slow level at its start instead of after
    waiting ratio * T. Returns (due or None, info)."""
    now = float(now or time.time())
    rate, used = xp_rate(now)
    if rate is None:
        return None, f"XP predictor: {used}"
    with _LOCK:
        _load()
        start = float(_run["run_start_ts"] or 0)
        best = int(_run["best_level"] or 0)
        last = _xp[-1] if _xp else None
    if not start or last is None:
        return None, "XP predictor: run not tracked yet"
    run_s = now - start
    # the last reading is up to a scan old: take off what was mined since
    left_min = max(0.0, (last[3] - last[2]) / rate - (now - last[0]) / 60.0)
    need_min = float(ratio) * run_s / 60.0
    due = best >= int(min_level) and run_s >= float(min_run_s) and left_min >= need_min
    proj = project(last[1], left_min, last[3], rate, run_s / 60.0, ratio)
    info = (f"XP predictor: {rate:.3g} XP/min under {last[4] or '?'} ({used} readings), next level in "
            f"{left_min:.1f} min (threshold {need_min:.1f} min) -> {'DUE' if due else 'not due'}"
            + (f"; at this rate prestige at level {proj[0]} in {proj[1]:.1f} min" if proj and not due else ""))
    if due:
        with _LOCK:
            if not _run.get("predict_first"):
                _run["predict_first"] = [now, best, round(left_min, 2)]
                _save()
    return due, info


def prestige_due(min_level=50, ratio=0.08, min_run_s=600.0, min_stall_s=120.0,
                 max_stall_s=1800.0, now=None):
    """Return (due: bool, reason: str)."""
    from features import detect_level
    with _LOCK:
        _load()
        now = float(now or time.time())
        start = float(_run["run_start_ts"] or 0)
        best = int(_run["best_level"] or 0)
        last = float(_run["last_levelup_ts"] or 0)
        if not start or not last:
            return False, "run not tracked yet"
        reading_age = now - float(getattr(state, "current_level_ts", 0.0) or 0.0)
        if detect_level.current_level(now) is None:
            return False, f"no recent level reading ({reading_age:.0f}s old)"
        run_s, stall = now - start, now - last
        need = max(float(min_stall_s), float(ratio) * run_s)
        info = (f"level {best}, run {run_s / 60:.1f} min, no level-up for {stall / 60:.1f} min "
                f"(threshold {need / 60:.1f} min)")
        if best < int(min_level):
            return False, f"{info}; below min level {min_level}"
        if run_s < float(min_run_s):
            return False, f"{info}; run shorter than {float(min_run_s) / 60:.0f} min"
        if stall >= need:
            return True, f"{info}; marginal PP rate below the run average"
        if stall >= float(max_stall_s):
            return True, f"{info}; stalled longer than {float(max_stall_s) / 60:.0f} min"
        return False, info


def reset_for_tests():
    global _loaded, _live_xp
    with _LOCK:
        _loaded = True
        _live_xp = None
        _readings.clear()
        _reading_ts.clear()
        _xp.clear()
        _run.update({"run_start_ts": 0.0, "best_level": 0, "last_levelup_ts": 0.0, "levelups": [],
                     "predict_first": None, "prestiged_at": 0.0})


PP_GROWTH_LOG = math.log(_PP_GROWTH)
