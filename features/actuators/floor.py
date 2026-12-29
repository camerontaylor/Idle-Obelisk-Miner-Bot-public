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
`target_floor`) stay as views for the dashboard and the legacy auto-fire chain;
some are still read as inputs by the floor manager and the legacy chain (audit
A3). `state.floor_claim_hold` is what the floor Auto guard reads.

The caller holds `state.ingame_action_lock` (a workflow step), as with every
other workflow action; the module does not acquire it again.
"""
from dataclasses import dataclass

import config.app_state as state
from core.poll import poll_frames
from features.policy.activities import FREE, HOLD, remember as remember_claim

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
    state.floor_claim_published = True


def _sync_legacy(claim, action, beliefs):
    """Keep the legacy views the auto-fire facts and the dashboard still read.

    These are views of the claim, not decision inputs: `star_floor_active`
    (and the floors park flags) say whether the claim parks on a star floor,
    `floor_hold_until` is a contract/delve expiry, and `target_floor` is
    cleared while another activity holds the floor (the target stays armed).
    """
    if claim is None:
        # No claim: the stale star/park views must not keep the auto-fire
        # facts thinking the miner is parked.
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
    # `floor_hold_until` is set by `_queue_delve` only after the jump is
    # queued: publishing the claim's expiry here would block the very run it
    # queued (review follow-up 1, Muse B1).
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
        # `star_park` is the priority label in `stars`/`platinize`, where the
        # step follows rather than parks on a buff. `buff_park` (None on old
        # journal records) says whether this claim is a real buff park.
        buff_park = _read(claim, "buff_park", None)
        if buff_park is None:
            buff_park = activity == "star_park"
        floors._buff_parked = bool(activity == "star_park" and buff_park)
        floors._parked_final = activity in ("star_follow", "hold") \
            or (activity == "star_park" and not buff_park)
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
    after = None

    def _switched(frame):
        nonlocal after
        if frame is None:
            return False
        try:
            after, _ = floor_auto._read(frame)
        except Exception:
            after = None
        return after is on

    # 2026-12-14: poll the toggle read (0.8 s in all before); timeout unchanged.
    poll_frames(screen, _switched, 0.8, sleep=sleep)
    want = "on" if on else "off"
    if after is on:
        log(f"[FLOOR] floor Auto switched {want}")
        return f"floor Auto {want}"
    log(f"[FLOOR] floor Auto still not {want} after the tap (read: {after})")
    return f"floor Auto still not {want}"


# Floor -> when Floor Select last showed the miner on it (a claim for that
# floor skips the panel while the tracked floor is exact and this is recent).
KNOWN_FLOOR_RECHECK_S = 300.0
_panel_confirmed = {}


def _exact_floor(beliefs):
    try:
        floor = beliefs["floor"]
    except Exception:
        return None
    return floor.value if floor.exact and floor.value is not None else None


def _queue_delve(now, log, prior_hold=0.0, hold_s=None):
    """The claim is delve: ask for the jump and hold Auto off after it.

    `prior_hold` is the hold before this tick. A live hold returns early
    unless no jump landed for it and no claim-owned run is still pending: a
    duplicate-dropped queue must not leave the hold with nothing to retry.
    The queue token is bound to the trigger entry (workflows.queue_run), so
    only the run this claim owns passes the `delve_active` gate.

    `hold_s` is the hold the claim asked for (`Claim.hold_s`, from the plan's
    `delve_hold_s`); the 45 s default was written here a second time (audit
    B8). The landed-jump tolerance scales with it, so a longer hold still
    accepts a jump that landed early in it."""
    from features import workflows
    from features.policy.activities import DEFAULT_DELVE_HOLD_S
    hold = float(hold_s) if hold_s else DEFAULT_DELVE_HOLD_S
    until = float(prior_hold or 0.0)
    if until > now:
        token = getattr(state, "delve_claim_token", None)
        if token and workflows.claim_token_pending("contracts_delve", token):
            return f"contract floor hold, {until - now:.0f}s left"
        landed = float(getattr(state, "delve_claim_landed", 0.0) or 0.0)
        if landed >= until - hold:
            return f"contract floor hold, {until - now:.0f}s left"
        # The hold is live but this claim never landed a jump (queue dropped,
        # expired, or reloaded). Queue again instead of waiting out the hold.
    import uuid
    token = uuid.uuid4().hex
    try:
        queued = workflows.queue_run("contracts_delve", priority="urgent",
                                     source="floor claim (delve)", claim_token=token)
    except Exception as exc:
        log(f"[FLOOR] Deep Delve queue failed: {type(exc).__name__}: {exc}")
        return "Deep Delve queue failed"
    if not queued:
        return "Deep Delve trigger refused"
    state.delve_claim_token = token
    state.floor_hold_until = now + hold
    log("[FLOOR] Deep Delve jump requested by the delve claim")
    return "Deep Delve jump requested"


def reconcile(claim, beliefs, screen, tap, sleep, log, now=None):
    """Apply one claim. Returns a short result; never raises on a failed tap."""
    import time as _time
    now = _time.time() if now is None else float(now)
    prior_hold = float(getattr(state, "floor_hold_until", 0.0) or 0.0)
    action = plan(claim)
    if getattr(state, "automation_paused", False):
        # Review follow-up 1 (Muse M1): publish nothing for a paused tick; the
        # old claim and guard stay as they were until the pause lifts.
        return "paused after current"
    if getattr(state, "floor_recheck_now", False) and not _exact_floor(beliefs):
        # A resume marks the floor stale (`detect_floor.recheck_after_pause`):
        # the miner may have been moved by hand while paused. Do not move, hold
        # or switch Auto from that old belief; `floor_confirm` reads the panel
        # at once and the next step decides on the read floor.
        return "pause resume: floor not read yet, no floor action"
    if action.kind == MOVE:
        if getattr(state, "smart_craft_trip", None):
            # Review follow-up 1 (Muse B4): never move while Smart Craft is
            # using the screen. Hold the floor instead of tapping through it.
            action = Action(HOLD_KIND, HOLD,
                            f"Smart Craft trip: holding instead of moving to {action.floor}")
        elif not _exact_floor(beliefs):
            # Guard 1: an uncertain current floor cannot justify a move. The
            # panel would check the current button, but the claim itself may
            # have been chosen from a guessed floor, so hold until it is read.
            action = Action(HOLD_KIND, HOLD,
                            f"guessed floor: holding instead of moving to {action.floor}")
    if action.kind == DELVE:
        # Review follow-up 2 (M5): queue first and leave the floor Auto as it
        # was when the queue is refused; do not publish a hold that cannot be
        # acted on. Only an accepted queue owns the claim and turns Auto off.
        result = _queue_delve(now, log, prior_hold, _read(claim, "hold_s", None))
        if result in ("Deep Delve trigger refused", "Deep Delve queue failed"):
            return result
        _remember(claim, action)
        # The contract hold outlives its trigger in the claim memory. Write it
        # only now, where the claim was actually applied (audit B3): a paused
        # tick, a resume without a read floor and a refused queue return
        # above and remember nothing, so a phantom 45 s hold cannot outrank
        # the star and target claims afterwards.
        remember_claim(claim, now)
        _auto(False, screen, tap, sleep, log)
        _sync_legacy(claim, action, beliefs)
        return result
    if action.kind == MOVE and (_read(claim, "activity") == "star_park"
                                or _read(claim, "needs_buff", False)):
        from features import floors as _floors   # deferred: features.floors imports this module
        if not _floors.star_buff_seen_recently(now):
            # Owner 2026-12-27, option 1: "only move to a star while the star
            # buff is still running". The claim checks the buff, but the move
            # lands later -- a sign read or a slow panel open fits inside that
            # gap -- so it is checked again here (2026-12-27 15:17:15: the buff
            # ended after 9 s, then star_park moved to floor 59 while the run
            # was on 72). A timestamp comparison, so it costs no capture.
            #
            # Before `_remember`, for the reason the DELVE branch gives above:
            # do not publish a hold that cannot be acted on. Publishing it set
            # `state.floor_claim_hold`, which keeps the floor Auto guard
            # reporting "holding the floor for star_park" (features/floor_auto.py)
            # and makes a target's provisional claim stand down
            # (features/targets.py), both for a move that never happened
            # (review of PR #245).
            if _floors.star_buff_active(now):   # a menu hides the buff column
                return f"star buff not visible: no move to floor {action.floor} yet"
            return f"star buff ended before the move to floor {action.floor}"
    _remember(claim, action)
    if action.kind == AUTO:
        result = _auto(True, screen, tap, sleep, log)
        _sync_legacy(claim, action, beliefs)
        return result
    if action.kind == HOLD_KIND:
        result = _auto(False, screen, tap, sleep, log)
        _sync_legacy(claim, action, beliefs)
        if action.why.startswith(("Smart Craft trip", "guessed floor")):
            return action.why
        return result
    exact = _exact_floor(beliefs)
    if exact == action.floor and now - _panel_confirmed.get(action.floor, 0.0) < KNOWN_FLOOR_RECHECK_S:
        # 2026-12-20: a target claim on its farm floor opened Floor Select every
        # ~31 s only to read "on floor 73"; the opens failed in bursts ("floor
        # panel did not open" x11 09:18-09:25) and a failed page/panel open
        # released the target. The exact tracked floor is enough between
        # panel confirmations (one every KNOWN_FLOOR_RECHECK_S).
        if _read(claim, "activity") == "target_farm":
            from features import targets
            targets.note_farmed(action.floor)
        _auto(False, screen, tap, sleep, log)
        _sync_legacy(claim, action, beliefs)
        return f"on floor {action.floor} (tracked)"
    # A move: `targets.move_to` reads the panel and checks the green current
    # button itself. A failed move is retried on the next tick: the target's
    # `_farm_floor` mark and the legacy views are updated only after a
    # successful result, so a failed move cannot look like success.
    from features import targets
    result = targets.move_to(screen, tap, sleep, action.floor)
    if result.startswith("on floor"):
        _panel_confirmed.clear()
        _panel_confirmed[action.floor] = now
    elif result.startswith("moved"):
        _panel_confirmed.clear()
    if result.startswith(("moved", "on floor")):
        if _read(claim, "activity") == "target_farm":
            targets.note_farmed(action.floor)
        _auto(False, screen, tap, sleep, log)
        _sync_legacy(claim, action, beliefs)
    return result
