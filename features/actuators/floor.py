# features/actuators/floor.py - reconcile the floor claim (phase 4b)
"""The one floor actuator (proposal 7.2, plan phase 4b).

The activity claim is the wanted floor. This module reconciles it:

    free  -> floor Auto on (the game descends)
    hold  -> floor Auto off, no move
    move  -> tap the floor, then keep floor Auto off
    delve -> floor Auto off and queue the Deep Delve jump (the workflow reads
             the contract floor button and taps it)

It is the only caller of `targets.move_to` from the live path: the target and
star steps set their beliefs, this module moves the miner. The legacy flags
(`star_floor_active`, `_parked_final`, `_buff_parked`, `floor_hold_until`,
`target_floor`) stay as views for the dashboard and the legacy auto-fire
chain; `state.floor_claim_hold` is what the floor Auto guard reads.

The caller holds `state.ingame_action_lock` (a workflow step), as with every
other workflow action; the module does not acquire it again.
"""
from dataclasses import dataclass

import config.app_state as state
from features.policy.activities import FREE, HOLD

AUTO = "auto"
MOVE = "move"
HOLD_KIND = "hold"
DELVE = "delve"


def _read(claim, key, default=None):
    """A Claim or the dict `Claim.to_json()` returns (arbiter.Decision.claim)."""
    if claim is None:
        return default
    if isinstance(claim, dict):
        return claim.get(key, default)
    return getattr(claim, key, default)


@dataclass(frozen=True)
class Action:
    kind: str
    floor: object = FREE
    why: str = ""


def plan(claim):
    """The action a claim wants; pure (no state, no I/O)."""
    if claim is None:
        return Action(AUTO, FREE, "no activity claims the floor")
    activity = _read(claim, "activity")
    floor = _read(claim, "floor")
    if activity == "delve":
        # The Deep Delve workflow owns the jump: it reads the contract floor
        # from the button and taps it. The actuator holds Auto off and queues it.
        return Action(DELVE, HOLD, _read(claim, "why") or "Deep Delve")
    if floor == FREE or floor is None:
        return Action(AUTO, FREE, _read(claim, "why") or "floor Auto descends")
    if floor == HOLD:
        return Action(HOLD_KIND, HOLD, _read(claim, "why") or "hold the floor")
    try:
        number = int(floor)
    except (TypeError, ValueError):
        return Action(AUTO, FREE, f"unreadable claim floor {floor!r}")
    if number <= 0:
        return Action(AUTO, FREE, f"unreadable claim floor {floor!r}")
    return Action(MOVE, number, _read(claim, "why") or f"move to floor {number}")


def _remember(claim, action):
    """Publish the claim for the floor Auto guard and the dashboard.

    The legacy views are synced only after the action succeeded (reconcile),
    so a failed move cannot make the auto-fire chain think the miner is on
    the claimed floor."""
    state.floor_claim = (claim if isinstance(claim, dict) else claim.to_json()) if claim is not None else None
    state.floor_claim_activity = _read(claim, "activity", "")
    state.floor_claim_hold = action.kind != AUTO


def _sync_legacy(claim, action, beliefs):
    """Keep the legacy views the bomb chain and the dashboard still read.

    These are views of the claim, not decision inputs: `star_floor_active`
    (and the floors park flags) say whether the claim parks on a star floor,
    `floor_hold_until` is a contract/delve expiry, and `target_floor` is
    cleared while another activity holds the floor (the target stays armed).
    """
    if claim is None:
        # No claim: the stale star/park views must not keep the auto-fire
        # chain thinking the miner is parked.
        state.star_floor_active = False
        try:
            from features import floors
            floors._buff_parked = False
            floors._parked_final = False
        except Exception:
            pass
        return
    activity = _read(claim, "activity")
    star = activity in ("star_park", "star_follow", "hold")
    state.star_floor_active = star
    if activity == "delve":
        try:
            expires = _read(claim, "expires")
            if expires is not None:
                state.floor_hold_until = max(float(getattr(state, "floor_hold_until", 0.0) or 0.0),
                                             float(expires))
        except (TypeError, ValueError):
            pass
    if activity != "target_farm" and getattr(state, "target_hold", ""):
        state.target_floor = None
    try:
        from features import floors
    except Exception:
        return
    if action.kind == AUTO:
        # Free floor: no star park may stay behind (final_stretch and the
        # auto-fire "parked" flag would keep the old floor's behaviour).
        floors._buff_parked = False
        floors._parked_final = False
        return
    floor = action.floor if action.kind == MOVE else None
    if star:
        if floor is None:
            claim_floor = _read(claim, "floor")
            floor = claim_floor if isinstance(claim_floor, int) else _exact_floor(beliefs)
        if floor is not None:
            floors._parked_floor = int(floor)
        floors._buff_parked = activity == "star_park"
        floors._parked_final = activity in ("star_follow", "hold")
    elif activity not in ("star_park", "star_follow", "hold"):
        floors._buff_parked = False
        floors._parked_final = False


def _auto(on, screen, tap, sleep, log):
    """Switch the floor Auto toggle when it is not already in `on`."""
    img = screen()
    if img is None:
        return "no screenshot"
    try:
        from features import floor_auto
        current, pos = floor_auto._read(img)
    except Exception as exc:
        return f"floor Auto unreadable ({type(exc).__name__}: {exc})"
    if current is on:
        return "floor Auto on" if on else "floor Auto off"
    if current is None or pos is None:
        return "floor Auto toggle not visible"
    tap(int(pos[0]), int(pos[1]))
    sleep(0.8)
    img = screen()
    after = None
    if img is not None:
        try:
            after, _ = floor_auto._read(img)
        except Exception:
            after = None
    want = "on" if on else "off"
    if after is on:
        log(f"[FLOOR] floor Auto switched {want}")
        return f"floor Auto {want}"
    log(f"[FLOOR] floor Auto still not {want} after the tap (read: {after})")
    return f"floor Auto still not {want}"


def _exact_floor(beliefs):
    try:
        floor = beliefs["floor"]
    except Exception:
        return None
    return floor.value if floor.exact and floor.value is not None else None


def _queue_delve(now, log, prior_hold=0.0):
    """The claim is delve: hold Auto off and ask for the jump once per claim.
    `prior_hold` is the hold before this tick (the claim itself carries the
    expiry the hold will have after the jump)."""
    from features import workflows
    until = float(prior_hold or 0.0)
    if until > now:
        return f"contract floor hold, {until - now:.0f}s left"
    if not float(getattr(state, "floor_hold_until", 0.0) or 0.0) > now:
        state.floor_hold_until = now + 45.0
    try:
        queued = workflows.queue_run("contracts_delve", priority="urgent",
                                     source="floor claim (delve)")
    except Exception as exc:
        log(f"[FLOOR] Deep Delve queue failed: {type(exc).__name__}: {exc}")
        return "Deep Delve queue failed"
    if queued:
        log("[FLOOR] Deep Delve jump requested by the delve claim")
        return "Deep Delve jump requested"
    return "Deep Delve trigger refused"


def reconcile(claim, beliefs, screen, tap, sleep, log, now=None):
    """Apply one claim. Returns a short result; never raises on a failed tap."""
    import time as _time
    now = _time.time() if now is None else float(now)
    prior_hold = float(getattr(state, "floor_hold_until", 0.0) or 0.0)
    action = plan(claim)
    _remember(claim, action)
    if getattr(state, "automation_paused", False):
        return "paused after current"
    if action.kind == AUTO:
        result = _auto(True, screen, tap, sleep, log)
        _sync_legacy(claim, action, beliefs)
        return result
    if action.kind == DELVE:
        _auto(False, screen, tap, sleep, log)
        _sync_legacy(claim, action, beliefs)
        return _queue_delve(now, log, prior_hold)
    if action.kind == HOLD_KIND:
        result = _auto(False, screen, tap, sleep, log)
        _sync_legacy(claim, action, beliefs)
        return result
    # A move: `targets.move_to` reads the panel and checks the green current
    # button itself, so an unknown tracked floor is safe (the panel is the
    # authority). The old target step moved the same way every check.
    from features import targets
    result = targets.move_to(screen, tap, sleep, action.floor)
    if result.startswith(("moved", "on floor")):
        if _read(claim, "activity") == "target_farm":
            targets.note_farmed(action.floor)
        _auto(False, screen, tap, sleep, log)
        _sync_legacy(claim, action, beliefs)
    return result
