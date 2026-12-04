# features/beliefs.py - typed, read-only view of what the bot believes
"""Belief store for the arbiter experiment (features/arbiter.py, shadow mode).

The contested resources (the floor, the auto-fire slot, the drone pause mode,
the Chain toggle) are decided today from module memory in features/floors.py
(`_applied`, `_parked_floor`, `_max_floor`, the last bomb counts) and from
loose `state` flags (star_floor_active, target_floor, target_hold,
floor_hold_until, grainbow_release_until, ...). snapshot() reads all of them
into one dict of Belief(value, source, ts, exact) without changing anything:
these are adapters, nothing is rewired.

`exact` is False for a value that is a guess: a stale or restored floor from
features/detect_floor.py, the parked star floor or the deepest floor reached
standing in for the current floor. The arbiter may only fall back to safer
actions on a guess (owner rule).

`ts` is when the source last confirmed the value. Module memory carries no
timestamp; for it `ts` is when snapshot() first saw the current value
("unchanged since"), `source` ends in "(memory)".
"""
import time
from dataclasses import dataclass

import config.app_state as state
import config.settings as s

GRAINBOW_WORKFLOW = "grainbow_fire"
DELVE_WORKFLOW = "contracts_delve"
WATCHED_WORKFLOWS = (GRAINBOW_WORKFLOW, DELVE_WORKFLOW, "auto_prestige", "target_upgrade")
BOMBS = ("exp", "plenty", "transmuter", "mega", "infinity")


@dataclass(frozen=True)
class Belief:
    value: object
    source: str
    ts: float = None     # last confirmation (None: never seen)
    exact: bool = True   # False: a guess, only safer actions may follow from it

    def age(self, now=None):
        if self.ts is None:
            return None
        return max(0.0, (time.time() if now is None else now) - self.ts)

    def to_json(self, now=None):
        age = self.age(now)
        return {"value": self.value, "source": self.source, "exact": self.exact,
                "age_s": None if age is None else round(age, 1)}


_seen = {}   # key -> (value, first ts) for memory beliefs without their own timestamp


def _memory(key, value, source, now, exact=True):
    """A belief from module memory: ts = when this value was first seen."""
    prev = _seen.get(key)
    if prev is None or prev[0] != value:
        prev = (value, now)
        _seen[key] = prev
    return Belief(value, f"{source} (memory)", prev[1] if value is not None else None, exact)


def _get(name, default=None):
    return getattr(state, name, default)


def floor_beliefs(now):
    """floor: the miner's floor from detect_floor (exact unless stale);
    floor_guess: what legacy code falls back to when it is not exact."""
    out = {}
    cur = _get("current_floor")
    stale = bool(_get("current_floor_stale", True))
    src = _get("current_floor_source", "") or "none"
    ts = _get("current_floor_ts", 0.0) or None
    out["floor"] = Belief(cur, f"detect_floor:{src}" + (" stale" if stale and cur is not None else ""),
                          ts, exact=cur is not None and not stale)
    try:
        from features import floors
    except Exception:
        return out
    parked = floors._parked_floor
    out["parked_floor"] = _memory("parked_floor", parked, "floors.move", now)
    out["max_floor"] = Belief(floors._max_floor, "floor panel (memory)",
                              floors._floor_checked or None if floors._max_floor is not None else None)
    out["world1_done"] = _memory("world1_done", bool(floors._world1_done), "floors", now)
    out["parked_final"] = _memory("parked_final", bool(floors._parked_final), "floors", now)
    out["applied"] = _memory("applied", floors._applied, "floors._applied", now)
    out["delve_live"] = _memory("delve_live", bool(floors._delve_live), "floors._delve_live", now)
    # The legacy fallback chain of floors.current_floor(), marked as a guess.
    if cur is not None and not stale:
        guess = Belief(cur, out["floor"].source, ts, True)
    elif _get("star_floor_active", False) and parked:
        guess = Belief(parked, "parked star floor (guess)", out["parked_floor"].ts, False)
    else:
        guess = Belief(floors._max_floor, "deepest floor reached (guess)", out["max_floor"].ts, False)
    out["floor_guess"] = guess
    counts = {"exp": floors._last_exp_count}
    counts.update({k: floors._last_early.get(k) for k in ("plenty", "transmuter")})
    counts.update({k: floors._last_destruct.get(k) for k in ("mega", "infinity")})
    for name in BOMBS:
        out[f"bombs.{name}"] = _memory(f"bombs.{name}", counts[name], "bomb panel", now)
    return out


def flag_beliefs(now):
    out = {}
    for name in ("star_floor_active", "target_hold", "target_floor", "target_saves_gems",
                 "smart_craft_trip", "automation_paused"):
        value = _get(name)
        if name == "smart_craft_trip":
            value = bool(value)
        out[name] = _memory(name, value, f"state.{name}", now)
    for name in ("floor_hold_until", "grainbow_release_until"):
        until = float(_get(name, 0.0) or 0.0)
        out[name] = Belief(until, f"state.{name}", until or None)
    return out


def drone_beliefs(now):
    out = {}
    try:
        from features import drone_pause
        out["drone_mode"] = _memory("drone_mode", drone_pause._last_mode, "drone_pause._last_mode", now)
    except Exception:
        out["drone_mode"] = Belief(None, "drone_pause unavailable", None, False)
    try:
        from features import catcher
        lasting = catcher.rainbow_lasting()
        out["rainbow_lasting_s"] = Belief(round(lasting, 1), "catcher (star worker frames)",
                                          now - lasting if lasting else None)
    except Exception:
        out["rainbow_lasting_s"] = Belief(0.0, "catcher unavailable", None, False)
    return out


def workflow_beliefs(now):
    wfs = _get("workflows", None) or {}
    out = {}
    for name in WATCHED_WORKFLOWS:
        rt = wfs.get(name) or {}
        # auto_prestige defaults to on in floors.deep_run(); the others to off
        enabled = bool(rt.get("enabled", name == "auto_prestige"))
        out[f"wf.{name}"] = _memory(f"wf.{name}", enabled, "state.workflows", now)
    return out


def config_belief(step=None):
    """Settings and the exp_autofire step parameters the policy reads."""
    step = dict(step or {})
    cfg = {
        "tiers": step.get("tiers"),
        "resource_bombs": step.get("resource_bombs", True),
        "resource_min": step.get("resource_min"),
        "excess": int(getattr(s, "BOMB_EXCESS", 1050)),
        "excess_range": int(getattr(s, "BOMB_EXCESS_RANGE", 100)),
        "destruct_floor": int(getattr(s, "BOMB_DESTRUCT_FLOOR", 60)),
        "destruct_min": int(getattr(s, "BOMB_DESTRUCT_MIN", 50)),
        "grainbow_max_floor": int(getattr(s, "BOMB_GRAINBOW_MAX_FLOOR", 30)),
        "grainbow_pause_mode": str(getattr(s, "BOMB_GRAINBOW_PAUSE_MODE", "grainbow")),
        "farm_pulse": bool(getattr(s, "BOMB_FARM_PULSE", False)),
    }
    return Belief(cfg, "settings + exp_autofire step", None)


def saving_belief(now, resource_min):
    """targets.saving() (only consulted by legacy when resource_min is set)."""
    if resource_min is None:
        return Belief("", "not consulted (resource_min unset)", None)
    try:
        from features import targets
        value = targets.saving()
    except Exception as exc:
        return Belief("", f"targets.saving failed: {type(exc).__name__}", None, False)
    return _memory("saving", value, "targets.saving()", now)


def snapshot(now=None, step=None, memory_from=None):
    """All beliefs as {key: Belief}. `step`: the exp_autofire step parameters
    (tiers, resource_bombs, resource_min). `memory_from`: an earlier snapshot
    whose hysteresis memory (applied bomb, delve state) is used instead, so a
    snapshot taken after a legacy check can be judged on what that check saw."""
    now = time.time() if now is None else now
    out = {}
    out.update(floor_beliefs(now))
    out.update(flag_beliefs(now))
    out.update(drone_beliefs(now))
    out.update(workflow_beliefs(now))
    out["cfg"] = config_belief(step)
    out["saving"] = saving_belief(now, out["cfg"].value["resource_min"])
    if memory_from:
        for key in MEMORY_KEYS:
            if key in memory_from:
                out[key] = memory_from[key]
    return out


MEMORY_KEYS = ("applied", "delve_live")


def to_json(beliefs, now=None):
    now = time.time() if now is None else now
    return {k: b.to_json(now) for k, b in sorted(beliefs.items())}
