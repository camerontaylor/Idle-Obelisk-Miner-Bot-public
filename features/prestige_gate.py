# features/prestige_gate.py - the one interlock before a prestige
"""Whether a prestige may happen at all (docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md,
section 2.2 item 2).

A prestige is irreversible: it resets floors, upgrades, ore and gold. From
phase 1 the strategy's prestige rule decides: allowed only while
`strategy.current().prestige.rule` is `level` or `xp`; an unknown rule
string is refused like `never`. Phase 0 allowed one only
while the `auto_prestige` runtime entry existed and its `enabled` was exactly
`True`; the adapter keeps that reading, so a missing entry, a missing key or
any non-`True` value still means never.

The gate fails closed: any exception while building the strategy means *not
allowed*. Callers treat a refusal as a hard stop (the workflow ends as
failed, nothing is tapped). `why` is meant for the
`[PRESTIGE] refused: <why>` log line.

The limits (docs/SIMPLIFY_PLAN.md S2, owner 2026-12-30: "settings that allow
flexibility in practice (time, level, floor)"). Besides the level, two
strategy fields can make a prestige due, and `limits_due` is the one place
that reads them:

  prestige.after_minutes  the run is this many minutes old
  prestige.at_floor       the deepest floor reached in this run is this floor

Both are 0 (off) in every preset, so nothing changes until one is set. They
only ever add a reason to prestige while the rule already allows one: with
the rule `never` they are never due, and the `prestige_check` step applies
them after the target hold and before the buff hold (`features/prestige_hold`),
so a limit prestige is never earlier than the hold rule allows.

Missing means never. Both limits compare numbers kept per run (the run's
age, its deepest floor), so both first need proof that the bot is following
that run right now (`run_followed`): a level reading no older than
`LIMIT_LEVEL_MAX_AGE_S` (30 s; the level watcher reads every 5 s on the mine,
and the general 120 s rule would let a reading from before an unseen prestige
vouch for the run for two minutes) that can belong to the tracker's run
(`run_tracker.level_in_run`: not more than 5 levels below the run's best).
A prestige the tracker has not seen yet (the owner's own, while the HUD was
hidden) shows as no reading, or as a low one for the three readings the
tracker takes to confirm the drop; in that window the old run's age and
deepest floor are still stored and are not facts about the new run (review of
PR #300). Then, per limit:

  after_minutes  needs the run's age from the run tracker.
  at_floor       needs the run's deepest floor (`econ.deepest_floor`, saved
                 with the run and cleared by a prestige), an exact current
                 floor (`state.current_floor` set and not stale) and a run at
                 least `min_run_s` old, the check step's own minimum.

`early_check_level` is the level the `prestige_level` watcher asks an earlier
check for. It replaces `prestige.mode_level` (store version 7).
"""
from dataclasses import dataclass

AUTO_PRESTIGE = "auto_prestige"
PRESTIGE = "prestige"
RULES = ("level", "xp")
LIMIT_LEVEL_MAX_AGE_S = 30.0   # the limits' own freshness for the level reading


@dataclass(frozen=True)
class LimitFacts:
    """What the limits compare with. None means unknown, and unknown is never
    due. `run_followed` (a fresh level reading that can belong to the
    tracker's run) and `floor_exact` say whether the bot is following the run
    right now; a remembered number without them is not a fact."""
    run_s: float | None = None
    run_followed: bool = False
    deepest_floor: int | None = None
    floor_exact: bool = False


def limit_facts(now=None):
    """The live facts. Never raises: a part that cannot be read stays unknown."""
    import time
    now = time.time() if now is None else float(now)
    run_s, run_followed, deepest, floor_exact = None, False, None, False
    try:
        from features import run_tracker
        value = run_tracker.snapshot().get("run_s")
        run_s = None if value is None else float(value)
    except Exception:
        run_s = None
    try:
        import config.app_state as state
        from features import detect_level, run_tracker
        level = detect_level.current_level(now)
        age = now - float(getattr(state, "current_level_ts", 0.0) or 0.0)
        run_followed = (level is not None and 0.0 <= age <= LIMIT_LEVEL_MAX_AGE_S
                        and run_tracker.level_in_run(level) is True)
    except Exception:
        run_followed = False
    try:
        import config.app_state as state
        floor_exact = (getattr(state, "current_floor", None) is not None
                       and not getattr(state, "current_floor_stale", True))
        from features import econ
        value = int(econ.deepest_floor() or 0)
        deepest = value if value > 0 else None
    except Exception:
        deepest, floor_exact = None, False
    return LimitFacts(run_s=run_s, run_followed=run_followed,
                      deepest_floor=deepest, floor_exact=floor_exact)


def _limit(value):
    """A limit as a positive whole number, else 0 (off)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value if value > 0 else 0


def limits_due(prestige, facts=None, min_run_s=0.0):
    """(due: bool, why: str) for the two limits of one strategy record's
    `prestige`. `why` is empty when no limit is set, else it names every set
    limit and what it was compared with, for the `prestige_check` log line.

    Pure when `facts` is given; reads the live facts otherwise. Never raises:
    anything unexpected is not due.
    """
    try:
        if getattr(prestige, "rule", None) not in RULES:
            return False, ""
        minutes = _limit(getattr(prestige, "after_minutes", 0))
        floor = _limit(getattr(prestige, "at_floor", 0))
        if not minutes and not floor:
            return False, ""
        if facts is None:
            facts = limit_facts()
        run_s = facts.run_s if isinstance(facts.run_s, (int, float)) \
            and not isinstance(facts.run_s, bool) and facts.run_s >= 0 else None
        if facts.run_followed is not True:
            # One answer for both limits: without a level reading of this run
            # no per-run number is trusted.
            return False, "limit not checked: no recent level reading of this run"
        due, parts = False, []
        if minutes:
            if run_s is None:
                parts.append(f"after {minutes} min: run age unknown")
            elif run_s >= minutes * 60.0:
                due = True
                parts.append(f"after {minutes} min: run {run_s / 60:.1f} min, reached")
            else:
                parts.append(f"after {minutes} min: run {run_s / 60:.1f} min")
        if floor:
            deepest = facts.deepest_floor
            if isinstance(deepest, bool) or not isinstance(deepest, int) or deepest <= 0:
                parts.append(f"at floor {floor}: deepest floor unknown")
            elif facts.floor_exact is not True:
                parts.append(f"at floor {floor}: current floor not exact")
            elif run_s is None or run_s < float(min_run_s or 0.0):
                parts.append(f"at floor {floor}: deepest {deepest}, run too short or unknown")
            elif deepest >= floor:
                due = True
                parts.append(f"at floor {floor}: deepest {deepest}, reached")
            else:
                parts.append(f"at floor {floor}: deepest {deepest}")
        return due, "limit " + ", ".join(parts)
    except Exception as exc:  # fail closed
        return False, f"limit error: {type(exc).__name__}: {exc}"


def early_check_level(prestige):
    """The level at which the `prestige_level` watcher asks for an earlier
    `auto_prestige` check, or 0 for none. Only the level rule has one: the
    level itself, or the "at the latest" level when that is higher, because
    between the two the check waits for the Exp Bomb to run out and the
    ordinary 60 s check sees that soon enough. The watcher never prestiges;
    the check it queues decides."""
    try:
        if getattr(prestige, "rule", None) != "level":
            return 0
        return max(_limit(prestige.at_level), _limit(prestige.latest_level)) \
            if _limit(prestige.at_level) else 0
    except Exception:
        return 0


def prestige_allowed():
    """(allowed: bool, why: str) - phase 1: only while the strategy's prestige
    rule is `level` or `xp`.

    Never raises. The strategy module is resolved per call so tests that
    replace `config.app_state` see their replacement (and the gate never keeps
    a stub bound at import time).
    """
    try:
        from features.policy import strategy
        rule = strategy.current().prestige.rule
        if rule in RULES:
            return True, f"strategy prestige rule {rule}"
        return False, f"strategy prestige rule {rule}"
    except Exception as exc:  # fail closed
        return False, f"prestige gate error: {type(exc).__name__}: {exc}"
