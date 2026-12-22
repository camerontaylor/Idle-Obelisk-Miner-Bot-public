# features/prestige_hold.py - postpone a due prestige while it still pays to stay
"""Owner 2026-12-11: "Holding back a prestige can also apply to the star
chasing buffs" and "Also hold back a prestige if the exp bar is more than half
way to the next level". The auto_prestige workflow's prestige_check step
(features/workflows.py) asks check() once it has found the prestige due; while
a reason below holds, the check reports "not due" and the workflow runs again
at its next interval (or the prestige_level watcher's next hit).

Reasons, in this order:
- the Elixir "3x Experience" buff shows (floors.exp_buff_active);
- a star buff shows: telescope 2x or 3x Super Star (floors.star_buff_active);
- the XP bar is past PRESTIGE_HOLD_XP_FRACTION (0.5) of the current level
  (run_tracker.latest_xp, at most XP_FRESH_S old, the same level the HUD shows
  now; unknown or stale: no hold from this rule).

The buffs come from the latest star stream frame when it is fresh
(floors.buff_frame_fresh), else from one new screenshot in the workflow slot;
a failed capture (or a frame off the mine) is "unknown" and never falls back
to an older image: the buff rules then do not hold.

Cap: PRESTIGE_HOLD_MAX_MIN (live, default 8, 0 = no holds at all) minutes
of holding per run in total (Elixir buffs roll about every 146 s and can
chain), counted from check to check while holding. Past it the prestige goes
ahead and that is logged. The clock belongs to the run: it restarts when
run_tracker.run_start_ts() changes (a prestige by the workflow, a manual one
seen as a level drop) and on reset(). A bot restart also restarts it
(memory only).

Not held: a prestige due because the run reached PRESTIGE_MAX_LEVEL (the hard
cap; the caller passes hard=True).
"""
import time

import config.app_state as state
import config.settings as s
from core.file_logger import bot_log

XP_FRESH_S = 150.0        # HUD XP readings come about once a minute (_record_xp_sometimes)
LEVEL_FRESH_S = 60.0      # a fresher HUD level than the XP reading's means a level-up landed
GAP_S = 300.0             # checks further apart than this do not add their gap to the clock

_hold = {"run": None, "held_s": 0.0, "last_ts": 0.0, "holding": False, "reason": "", "since": 0.0,
         "capped": False}

# The reasons the most recent `check` used, so the phase 5 shadow (which runs
# right after it in the same step) can answer with the live check's own view
# instead of guessing without a screen.
_last = {"ts": None, "reasons": (), "source": ""}


def reset():
    """Forget the hold clock (a new run, tests)."""
    _hold.update(run=None, held_s=0.0, last_ts=0.0, holding=False, reason="", since=0.0, capped=False)
    _last.update(ts=None, reasons=(), source="")


def _remember(now, reasons, source):
    _last.update(ts=now, reasons=tuple(reasons), source=source)


def last_reasons(now=None, max_age_s=5.0):
    """(reasons, source) the last `check` used, or None when there is no
    recent one. A shadow runs immediately after its live check, so an answer
    older than a few seconds belongs to another moment and must not be
    reused."""
    now = time.time() if now is None else now
    ts = _last["ts"]
    if ts is None or now - ts > max_age_s:
        return None
    return tuple(_last["reasons"]), _last["source"]


def _log(text):
    bot_log(f"[PRESTIGE] {text}", "TXT")


def cap_s():
    try:
        return max(0.0, float(getattr(s, "PRESTIGE_HOLD_MAX_MIN", 8) or 0)) * 60.0
    except (TypeError, ValueError):
        return 0.0


def xp_threshold():
    try:
        return max(0.0, float(getattr(s, "PRESTIGE_HOLD_XP_FRACTION", 0.5) or 0))
    except (TypeError, ValueError):
        return 0.0


def xp_reason(now, reading=None, level=None, level_ts=0.0, threshold=None):
    """'XP bar 62% to level 166' when the latest fresh reading is past the
    threshold, else "" (also when unknown, stale or a level-up landed since)."""
    threshold = xp_threshold() if threshold is None else threshold
    if threshold <= 0:
        return ""
    if reading is None:
        from features import run_tracker
        reading = run_tracker.latest_xp()
    if not reading:
        return ""
    ts, lvl, xp, need = reading
    if now - ts > XP_FRESH_S:
        return ""
    if level is not None and now - (level_ts or 0.0) <= LEVEL_FRESH_S and int(level) > int(lvl):
        return ""                                   # the level-up landed after the reading
    from features import run_tracker
    frac = run_tracker.level_fraction(xp, need)
    if frac is None or frac <= threshold:
        return ""
    return f"XP bar {frac:.0%} to level {int(lvl) + 1}"


NO_CAPTURE = "unknown (no capture in shadow)"


def buff_reasons(now, screen=None, capture=True):
    """(reasons, source): the valuable buffs showing now. `screen` returns a
    fresh colour frame or None (tests inject it); by default one capture in
    the workflow slot, taken only when no fresh star stream frame exists.
    `capture=False` (the phase 5 shadow) never reads the screen: without a
    fresh star stream frame the buffs are unknown, not captured."""
    from features import floors
    if not floors.buff_frame_fresh(now):
        if not capture and screen is None:
            return [], NO_CAPTURE
        if screen is None:
            from core.screen_cache import get_screen

            def screen():
                img, _w, _h = get_screen(getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr"), max_age=0.0,
                                         force=True, color=True)
                return img
        img = screen()
        if img is None:
            return [], "no fresh frame (capture failed): buffs unknown"
        import cv2
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        if not floors.on_mine(gray):
            return [], "screenshot off the mine: buffs unknown"
        floors.note_buffs(gray, now)
        source = "screenshot"
    else:
        source = "star stream frame"
    out = []
    if floors.exp_buff_active(now):
        out.append("3x Experience buff")
    if floors.star_buff_active(now):
        out.append("star buff")
    return out, source


def reasons_now(now, screen=None, capture=True):
    """(reasons, source): every hold reason that applies now, in the order the
    log names them. Read-only; `check` and `would_hold` share it."""
    reasons, source = buff_reasons(now, screen, capture=capture)
    from features import detect_level
    level = detect_level.current_level(now)
    xp = xp_reason(now, level=level,
                   level_ts=(getattr(state, "current_level_ts", 0.0)
                             if level is not None else 0.0))
    if xp:
        reasons.append(xp)
    return reasons, source


def held_s_at(now):
    """The hold time this moment would count, without changing the clock. A
    clock from an earlier run reads as 0 (what `check` resets to)."""
    try:
        from features import run_tracker
        if _hold["run"] != run_tracker.run_start_ts():
            return 0.0
    except Exception:
        pass
    held = _hold["held_s"]
    if _hold["holding"] and now - _hold["last_ts"] <= GAP_S:
        held += now - _hold["last_ts"]
    return held


def would_hold(now=None, hard=False, screen=None, capture=True, reasons=None, source=None):
    """The answer `check` would give for this moment, without changing the
    hold clock or logging. Phase 5's prestige shadow reads this so the table
    can decide on the same hold rules as the live check while only the check
    commits the clock. `capture=False` never reads the screen; without a
    fresh star stream frame the answer is `NO_CAPTURE` (no hold) unless the
    caller hands over the reasons the live check just used (`reasons`), in
    which case those decide and no screen is read at all."""
    now = time.time() if now is None else now
    cap = cap_s()
    if hard or cap <= 0:
        return False, ("no hold at PRESTIGE_MAX_LEVEL" if hard else "")
    if reasons is None:
        reasons, source = reasons_now(now, screen, capture=capture)
        if source == NO_CAPTURE:
            return False, NO_CAPTURE
    else:
        reasons = list(reasons)
        if source is None:
            source = "from the live check"
    if not reasons:
        return False, f"nothing to wait for ({source})"
    reason = ", ".join(reasons)
    held = held_s_at(now)
    if held >= cap:
        return False, f"hold cap {cap / 60:.0f} min used ({reason})"
    return True, f"held: {reason} ({held / 60:.1f}/{cap / 60:.0f} min this run)"


def check(now=None, hard=False, screen=None, log=_log):
    """Called with a due prestige. Returns (hold, text): hold True postpones
    it; text explains either way ("" when nothing applied)."""
    now = time.time() if now is None else now
    from features import run_tracker
    run = run_tracker.run_start_ts()
    if _hold["run"] != run:
        reset()
        _hold["run"] = run
    cap = cap_s()
    if hard or cap <= 0:
        _remember(now, (), "no hold")
        return release(now, log, "" if cap <= 0 else "max level", hard)
    reasons, source = reasons_now(now, screen)
    _remember(now, reasons, source)
    if not reasons:
        return release(now, log, f"nothing to wait for ({source})")
    _hold["held_s"] = held_s_at(now)
    _hold["last_ts"] = now
    reason = ", ".join(reasons)
    if _hold["held_s"] >= cap:
        if not _hold["capped"]:
            _hold["capped"] = True
            log(f"prestige hold cap reached ({_hold['held_s'] / 60:.1f} of {cap / 60:.0f} min this run, "
                f"PRESTIGE_HOLD_MAX_MIN) -> prestige now despite {reason}")
        _hold["holding"] = False
        return False, f"hold cap {cap / 60:.0f} min used ({reason})"
    if not _hold["holding"] or reason != _hold["reason"]:
        log(f"prestige held: {reason} ({source}; {_hold['held_s'] / 60:.1f} of {cap / 60:.0f} min "
            f"used this run)")
        if not _hold["holding"]:
            _hold["since"] = now
    _hold["holding"], _hold["reason"] = True, reason
    return True, f"held: {reason} ({_hold['held_s'] / 60:.1f}/{cap / 60:.0f} min this run)"


def release(now, log=_log, why="", hard=False):
    """No hold now (also called when the prestige is not due): end a running
    hold, logging how long it lasted."""
    if _hold["holding"]:
        if now - _hold["last_ts"] <= GAP_S:
            _hold["held_s"] += now - _hold["last_ts"]
        _hold["last_ts"] = now
        log(f"prestige hold over after {(now - _hold['since']) / 60:.1f} min ({_hold['reason']} -> "
            f"{why or 'released'}; {_hold['held_s'] / 60:.1f} min used this run)")
    _hold["holding"], _hold["reason"] = False, ""
    if hard:
        return False, "no hold at PRESTIGE_MAX_LEVEL"
    return False, ""


def not_due(now=None):
    """The prestige is not due (any more): a running hold ends silently."""
    if _hold["holding"]:
        now = time.time() if now is None else now
        if now - _hold["last_ts"] <= GAP_S:
            _hold["held_s"] += now - _hold["last_ts"]
    _hold["holding"], _hold["reason"], _hold["last_ts"] = False, "", time.time() if now is None else now
