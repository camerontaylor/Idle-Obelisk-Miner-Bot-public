# features/policy/prestige.py - the prestige table (design 7.6)
"""When this run prestiges, phase 5. One pure function for the shadow of the
`prestige_check` step:

    decide(beliefs, strategy) -> (due | wait | never, why)

Rows, in the design's order (docs/ARCHITECTURE_PROPOSAL.md 7.6):

   1 never      - the strategy says never. Missing or unknown values read as
                  never (plan section 2.2 item 4). This is the first row and
                  the answer the shadow must give for every never preset.
   2 target     - a target holds the prestige (armed and unfinished, its floor
                  yielded or not): wait.
   3 level      - rule `level`: the target level reached and the run long
                  enough. Between the target and PRESTIGE_MAX_LEVEL keep
                  levelling while the Exp Bomb still has charges; at the max
                  level the prestige goes ahead (the hard cap).
   4 holds      - a due prestige waits while the 3x Experience buff or a star
                  buff shows or the XP bar is past its fraction, up to
                  PRESTIGE_HOLD_MAX_MIN per run. The rules and the clock are
                  `features/prestige_hold`; `would_hold` answers exactly what
                  `check` would, without committing the clock.
   5 stall      - rule `xp`: `run_tracker.predict_due` decides; without an XP
                  rate the stall rule does; 30 min without a level-up is the
                  safety net. The same stall safety net applies to the level
                  rule.
   6 otherwise  - wait, with the reason.

`decide` never taps and never raises; it only reads `run_tracker` and
`prestige_hold`, which own the timing and the hold rules (the table must not
copy them). The `prestige_check` step keeps deciding in phase 5: it calls
`decide` in shadow, logs `[PRESTIGE] shadow: ...` and journals the record
(stage `prestige` in temp/decisions.jsonl). Phase 5b, after the coordinator
has compared both over a prestige run and a never run, makes the step return
this answer and lets `prestige_allowed()` delegate here.

`gather()` builds the Beliefs from the live modules for the step. It reads
the run tracker, the step parameters and the caller-provided target hold and
Exp stock; a test passes a Beliefs value directly and never touches the game.
"""
from dataclasses import asdict, dataclass
import time

import config.app_state as state

NEVER = "never"
WAIT = "wait"
DUE = "due"
RESULTS = (DUE, WAIT, NEVER)

# The live check's PRESTIGE_EXP_OUT (features/workflows.py): Exp charges below
# these count as out while buffering to PRESTIGE_MAX_LEVEL.
EXP_OUT = 60

_UNSET = object()


@dataclass(frozen=True)
class Beliefs:
    """The prestige inputs for one check. `run_s`, `stall_s` and `exp_stock`
    are None when unknown; unknown never makes a prestige due."""
    target_hold: str = ""
    best_level: int = 0
    run_s: object = None
    stall_s: object = None
    exp_stock: object = None       # latest Exp Bomb charges (None: unread)
    now: float = 0.0
    min_level: int = 50
    ratio: float = 0.08            # the XP rule's ratio x run time
    min_run_s: float = 600.0
    min_stall_s: float = 120.0
    max_stall_s: float = 1800.0
    stall_ratio: float = 0.08      # the stall rule's ratio (final stretch applied)
    live_reasons: object = None    # the live check's hold reasons (None: none to reuse)
    live_source: str = ""          # where the live check read them


def _opt(step, key, default):
    """One prestige_check step parameter (the same reading as the step)."""
    value = step.get(key)
    if value in (None, ""):
        return float(default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def final_stretch_ratio(step):
    """(ratio, min_stall_s) the step's stall rule uses: the final-stretch pair
    while floors.final_stretch() holds, else the plain pair."""
    base, min_stall = _opt(step, "ratio", 0.08), _opt(step, "min_stall_s", 120.0)
    if step.get("final_ratio") in (None, ""):
        return base, min_stall
    try:
        from features import floors
        if floors.final_stretch():
            return _opt(step, "final_ratio", base), _opt(step, "final_min_stall_s", min_stall)
    except Exception:
        pass
    return base, min_stall


def exp_stock():
    """Latest Exp Bomb charge count (metrics; None when unread or stale). The
    live check keeps its own `_exp_stock` for the tests that patch it."""
    try:
        from features import metrics
        value = metrics.latest("bombs.exp", max_age_s=300)
        return None if value is None else int(float(value))
    except Exception:
        return None


def default_target_hold():
    """The target that holds the prestige, read the way the check reads it:
    state.target_hold, or a saved target whose step is still enabled."""
    held = getattr(state, "target_hold", "") or ""
    if held:
        return held
    try:
        from features import workflows
        return workflows._saved_target_enabled() or ""
    except Exception:
        return ""


def gather(step=None, target_hold=None, exp_stock_value=_UNSET, now=None,
           live_reasons=None, live_source=""):
    """Build the Beliefs for one check from the live modules. Read-only."""
    step = dict(step or {})
    now = time.time() if now is None else now
    try:
        from features import run_tracker
        snap = run_tracker.snapshot()
    except Exception:
        snap = {}
    ratio, min_stall = final_stretch_ratio(step)
    return Beliefs(
        target_hold=default_target_hold() if target_hold is None else target_hold,
        best_level=int(snap.get("best_level") or 0),
        run_s=snap.get("run_s"),
        stall_s=snap.get("stall_s"),
        exp_stock=exp_stock() if exp_stock_value is _UNSET else exp_stock_value,
        now=now,
        min_level=int(_opt(step, "min_level", 50)),
        ratio=ratio,
        min_run_s=_opt(step, "min_run_s", 600.0),
        min_stall_s=min_stall,
        max_stall_s=_opt(step, "max_stall_s", 1800.0),
        stall_ratio=ratio,
        live_reasons=live_reasons,
        live_source=live_source,
    )


def _hold(beliefs, due, why, hard=False):
    """Apply features/prestige_hold's read-only answer. A hold failure never
    blocks a due prestige (the live check behaves the same). The shadow never
    captures: it reuses the reasons the live check just used (`live_reasons`,
    the same list for the same moment) and, only when it has none, answers
    `unknown (no capture in shadow)` rather than postponing on a fact it
    cannot see."""
    if not due:
        return False, why
    try:
        from features import prestige_hold
        hold, text = prestige_hold.would_hold(
            beliefs.now, hard=hard, capture=False,
            reasons=beliefs.live_reasons, source=beliefs.live_source or None)
    except Exception as exc:
        return due, f"{why}; hold check failed ({type(exc).__name__}: {exc})"
    if text:
        why = f"{why}; {text}"
    return (not hold), why


def why_kind(why):
    """A stable category for a `decide` reason, so the shadow's journal and
    log cadence can ignore changing numbers ("level 160" -> "level 161") and
    only record a real change of reason. The order puts the operative row
    first: a level reason with an appended hold is a hold answer."""
    text = str(why or "")
    if "table error" in text:
        return "error"
    if text.startswith("strategy prestige rule"):
        return "never"
    if "a target holds" in text:
        return "target"
    if "no capture in shadow" in text:
        return "hold_unknown"
    if "held:" in text:
        return "hold"
    if "buffer to" in text:
        return "buffer"
    if "stalled longer" in text:
        return "stall"
    if text.startswith("target level"):
        return "level"
    if "XP predictor" in text or "stall rule" in text:
        return "xp"
    return "other"


def _level(beliefs, strategy):
    """Row 3: the level rule, exactly the live check's target branch."""
    prestige = strategy.prestige
    target = int(prestige.at_level or 0)
    top = int(prestige.latest_level or 0)
    best = int(beliefs.best_level or 0)
    run_s = beliefs.run_s or 0
    due = bool(target) and best >= target and run_s >= beliefs.min_run_s
    why = f"target level {target} ({prestige.source}): level {best}"
    hard = bool(top > target and best >= top)
    if due and top > target:
        # Owner 2026-12-09 21:40: between the target and PRESTIGE_MAX_LEVEL keep
        # levelling while the Exp Bomb has charges; the cap splits a stockpile
        # over several runs.
        if best >= top:
            why = f"{why}, max level {top} (PRESTIGE_MAX_LEVEL)"
        elif beliefs.exp_stock is not None and beliefs.exp_stock < EXP_OUT:
            why = f"{why}, Exp Bomb out ({beliefs.exp_stock} charges < {EXP_OUT})"
        else:
            due = False
            why = (f"{why}, buffer to {top} while the Exp Bomb lasts "
                   f"({'unread' if beliefs.exp_stock is None else beliefs.exp_stock} charges)")
    if not due and beliefs.stall_s is not None and beliefs.stall_s >= beliefs.max_stall_s:
        due = True
        why = f"{why}; stalled longer than {beliefs.max_stall_s / 60:.0f} min"
    due, why = _hold(beliefs, due, why, hard=hard)
    return (DUE if due else WAIT), why


def _xp(beliefs):
    """Row 5: the XP-bar rule with the stall fallback (the live check's XP
    branch)."""
    from features import run_tracker
    due, why = run_tracker.predict_due(ratio=beliefs.ratio, min_level=beliefs.min_level,
                                       min_run_s=beliefs.min_run_s)
    if due is None:
        due, stall_why = run_tracker.prestige_due(
            min_level=beliefs.min_level, ratio=beliefs.stall_ratio,
            min_run_s=beliefs.min_run_s, min_stall_s=beliefs.min_stall_s,
            max_stall_s=beliefs.max_stall_s)
        why = f"{why}; stall rule: {stall_why}"
    elif not due and beliefs.stall_s is not None and beliefs.stall_s >= beliefs.max_stall_s:
        due, why = True, f"{why}; stalled longer than {beliefs.max_stall_s / 60:.0f} min"
    due, why = _hold(beliefs, due, why)
    return (DUE if due else WAIT), why


def decide(beliefs, strategy):
    """(due | wait | never, why) for this moment. Pure; never raises."""
    rule = getattr(getattr(strategy, "prestige", None), "rule", NEVER)
    if rule == NEVER or rule not in ("level", "xp"):
        return NEVER, f"strategy prestige rule {rule}"
    if beliefs.target_hold:
        return WAIT, f"a target holds the prestige ({beliefs.target_hold})"
    try:
        if rule == "level":
            return _level(beliefs, strategy)
        return _xp(beliefs)
    except Exception as exc:   # a shadow must never break the live step
        return WAIT, f"prestige table error: {type(exc).__name__}: {exc}"


def shadow_record(check_due, check_why, result, why, beliefs, strategy, now=None):
    """The journal record for one shadow check (stage `prestige`)."""
    now = time.time() if now is None else now
    record = {
        "ts": round(now, 1),
        "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
        "stage": "prestige",
        "mode": "shadow",
        "check": "due" if check_due else "not due",
        "check_because": str(check_why or ""),
        "table": result,
        "table_because": str(why or ""),
        "agrees": (result == DUE) == bool(check_due),
        "beliefs": asdict(beliefs),
        "strategy": (strategy.as_dict() if hasattr(strategy, "as_dict") else strategy),
    }
    return record
