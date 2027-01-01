# features/beliefs.py - typed, read-only view of what the bot believes
"""Belief store for the arbiter experiment (features/arbiter.py, shadow mode).

The contested resources (the floor, the auto-fire slot, the drone pause mode,
the Chain toggle) are decided today from module memory in features/floors.py
(`_applied`, `_max_floor`, the last bomb counts), from the applied floor claim
(features/floor_view.py) and from
loose `state` flags (target_floor, target_hold,
floor_hold_until, ...). snapshot() reads all of them
into one dict of Belief(value, source, ts, exact) without changing anything:
these are adapters, nothing is rewired.

`exact` is False for a value that is a guess: a stale or restored floor from
features/detect_floor.py, the parked star floor or the deepest floor reached
standing in for the current floor, bomb counts read more than COUNT_STALE_S
ago, the applied bomb when the slot was not seen on screen recently. The
arbiter may only fall back to safer actions on a guess (owner rule).

`ts` is when the source last confirmed the value. Module memory without a
timestamp gets "unchanged since" (the first snapshot that saw the value),
`source` ends in "(memory)". Only the shadow check updates that memory;
snapshot(remember=False) (the dashboard) is read-only.
"""
import time
from dataclasses import dataclass

import config.app_state as state
import config.settings as s
from config import registry

DELVE_WORKFLOW = "contracts_delve"
WATCHED_WORKFLOWS = (DELVE_WORKFLOW, "auto_prestige", "target_upgrade")
BOMBS = ("exp", "plenty", "transmuter", "mega", "infinity", "veinmorph")
COUNT_STALE_S = 600.0     # bomb counts older than this are a guess
SLOT_FRESH_S = 120.0      # the auto-fire slot seen on screen this recently counts as read
MEMORY_KEYS = ("delve_live",)   # hysteresis memory a post-check snapshot takes from the pre-check one


@dataclass(frozen=True)
class Belief:
    value: object
    source: str
    ts: float = None     # last confirmation (None: never seen)
    exact: bool = True   # False: a guess, only safer actions may follow from it
    estimate: object = None   # the best guess when this is not exact (one floor belief)
    deepest: object = None    # the deepest floor of this run (persisted with the run)

    def age(self, now=None):
        if self.ts is None:
            return None
        return max(0.0, (time.time() if now is None else now) - self.ts)

    def to_json(self, now=None):
        age = self.age(now)
        return {"value": self.value, "source": self.source, "exact": self.exact,
                "age_s": None if age is None else round(age, 1),
                **({} if self.estimate is None else {"estimate": self.estimate}),
                **({} if self.deepest is None else {"deepest": self.deepest})}


_seen = {}   # key -> (value, first ts) for memory beliefs without their own timestamp


class _Reader:
    def __init__(self, now, remember):
        self.now, self.remember = now, remember
        self.slot_from_screen = False

    def memory(self, key, value, source, exact=True):
        """A belief from module memory: ts = when this value was first seen."""
        prev = _seen.get(key)
        if prev is None or prev[0] != value:
            prev = (value, self.now)
            if self.remember:
                _seen[key] = prev
        return Belief(value, f"{source} (memory)", prev[1] if value is not None else None, exact)


def _get(name, default=None):
    return getattr(state, name, default)


def floor_beliefs(r):
    """floor: the miner's floor from detect_floor (exact unless stale);
    floor_guess: what legacy code falls back to when it is not exact."""
    now = r.now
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
    from features import floor_view
    parked = floor_view.parked_floor()
    out["parked_floor"] = r.memory("parked_floor", parked, "floors.move")
    # Phase 4a: the star floors of the last floor-panel look, so the star
    # activities can claim a floor without reading the panel themselves.
    out["star_floors"] = r.memory("star_floors", tuple(floors.S._sign_floors or ()),
                                  "star floor panel (memory)", exact=False)
    out["max_floor"] = Belief(floors.S._max_floor, "floor panel (memory)",
                              (floors.S._floor_checked or None) if floors.S._max_floor is not None else None)
    out["world1_done"] = r.memory("world1_done", bool(floors.S._world1_done), "floors")
    out["parked_final"] = r.memory("parked_final", floor_view.parked_final(), "floor_view")
    out["delve_live"] = r.memory("delve_live", bool(floors.S._delve_live), "floors.S._delve_live")
    trace = dict(floors.S.last_trace)
    slot, slot_ts = trace.get("slot"), trace.get("slot_ts") or 0.0
    if r.slot_from_screen and slot is not None and now - slot_ts <= SLOT_FRESH_S:
        out["applied"] = Belief(slot, "auto-fire slot (screen)", slot_ts, True)
        # What legacy's hysteresis started from in that check (None after a restart).
        out["applied_memory"] = Belief(trace.get("applied_before"), "floors.S._applied before the check",
                                       slot_ts, False)
    else:
        out["applied"] = r.memory("applied", floors.S._applied, "floors.S._applied", exact=False)
        out["applied_memory"] = Belief(floors.S._applied, "floors.S._applied", None, False)
    if cur is not None and not stale:
        guess = Belief(cur, out["floor"].source, ts, True)
    elif floor_view.star_active() and parked:
        guess = Belief(parked, "parked star floor (guess)", out["parked_floor"].ts, False)
    else:
        guess = Belief(floors.S._max_floor, "deepest floor reached (guess)", out["max_floor"].ts, False)
    out["floor_guess"] = guess
    # One floor belief (design section 5): `floor` also carries the guess and the
    # run's deepest floor. `floor_guess`/`max_floor` stay readable for the
    # consumers written before that merge.
    out["floor"] = Belief(out["floor"].value, out["floor"].source, out["floor"].ts,
                          out["floor"].exact, estimate=guess.value,
                          deepest=floors.S._max_floor)
    counts = {"exp": floors.S._last_exp_count}
    counts.update({k: floors.S._last_early.get(k) for k in ("plenty", "transmuter")})
    counts.update({k: floors.S._last_destruct.get(k) for k in ("mega", "infinity")})
    counts["veinmorph"] = floors.S._last_vein
    # The Transmuter pulse already runs when the previous decision carried its
    # hand (owner 2026-12-13): the stock is then spent down to 0; to begin it
    # needs stocks.start (combos.pulse_stocked).
    out["hold_running"] = Belief(hold_running(now), "the previous auto-fire decision", None, True)
    read = floors.S._panel_read_ts or None
    fresh = read is not None and now - read <= COUNT_STALE_S
    for name in BOMBS:
        value = counts[name]
        out[f"bombs.{name}"] = Belief(value, "bomb panel" + ("" if fresh else " (old read)"),
                                      read if value is not None else None, fresh and value is not None)
    return out


def hold_running(now=None):
    """floors.hold_running(): the last published decision carried a hold
    hand, recently (a skipped check does not clear it)."""
    try:
        from features import floors
        return floors.hold_running(now)
    except Exception:
        return False


def claim_auto_floor():
    """Owner 2026-12-20: the floor claim the actuator last published delves, or
    puts floor Auto on (the climb): the drones run on any floor then. False
    until a claim was published since the start."""
    if not _get("floor_claim_published", False):
        return False
    activity = str(_get("floor_claim_activity", "") or "")
    return activity == "delve" or (bool(_get("floor_claim", None))
                                   and not _get("floor_claim_hold", True))


def flag_beliefs(r):
    out = {}
    from features import floor_view
    # the applied floor claim is a star activity or the hold (features/floor_view.py)
    out["star_floor_active"] = r.memory("star_floor_active", floor_view.star_active(),
                                        "floor_view.star_active()")
    for name in ("target_hold", "target_floor", "target_veins", "target_saves_gems", "target_ore",
                 "automation_paused"):
        value = _get(name)
        out[name] = r.memory(name, value, f"state.{name}")
    until = float(_get("floor_hold_until", 0.0) or 0.0)
    out["floor_hold_until"] = Belief(until, "state.floor_hold_until", until or None)
    out["auto_floor"] = Belief(claim_auto_floor(), "state.floor_claim (published)", None, True)
    out["exp_buff"] = exp_buff_belief(r.now)
    out["star_buff"] = star_buff_belief(r.now)
    out["star_buffs"] = star_buffs_belief(r.now)
    # Phase 4a: the prestige sequence owns the miner only while its workflow
    # runs (this phase never starts it).
    # Only once a workflow holds the action lock: the run's lock-free checks
    # before its first input do not own the miner yet (review P3, PR #39).
    # workflows_running is the innermost run, so a prestige nested in
    # auto_prestige (call_workflow, the outer run holds the lock) counts too
    # (CodeRabbit).
    out["prestige_running"] = r.memory("prestige_running",
                                       _get("workflows_running") == "prestige"
                                       and _get("workflow_lock_holder") is not None,
                                       "state.workflows_running")
    # The target's prestige hold: armed and unfinished, independent of the
    # floor claim (coordinator 2026-12-12; targets.armed_name()).
    try:
        from features import targets
        armed = targets.armed_name()
    except Exception:
        armed = ""
    out["target_armed"] = r.memory("target_armed", armed, "targets.armed_name()")
    return out


def exp_buff_belief(now):
    """The Elixir 3x Experience buff (owner 2026-12-11): seen in the buff column
    within floor_buffs.BUFF_SEEN_S (star stream frames, the floor manager's frame).
    Not exact while no mine frame was looked at recently."""
    try:
        from features import floor_buffs
        active = floor_buffs.exp_buff_active(now)
        fresh = floor_buffs.buff_frame_fresh(now)
    except Exception:
        return Belief(False, "floors unavailable", None, False)
    seen = float(_get("exp_buff_seen_ts", 0.0) or 0.0)
    return Belief(bool(active), "buff column (state.exp_buff_seen_ts)", seen or None, bool(fresh))


def star_buff_belief(now):
    """A star buff (telescope 2x or 3x Super Star) was seen in the buff column
    within floor_buffs.BUFF_SEEN_S."""
    try:
        from features import floor_buffs
        active = floor_buffs.star_buff_active(now)
        fresh = floor_buffs.buff_frame_fresh(now)
    except Exception:
        return Belief(False, "floors unavailable", None, False)
    seen = float(_get("star_buff_seen_ts", 0.0) or 0.0)
    return Belief(bool(active), "buff column (state.star_buff_seen_ts)", seen or None, bool(fresh))


def star_buffs_belief(now):
    """Which star buffs run ("super", "spawn"). The star park activity reads
    this: the strategy says which of them it goes to the star floors for."""
    try:
        from features import floor_buffs
        active = tuple(name for name in floor_buffs.STAR_BUFFS if floor_buffs.star_buff_active(now, (name,)))
        fresh = floor_buffs.buff_frame_fresh(now)
    except Exception:
        return Belief((), "floors unavailable", None, False)
    seen = [ts for name, ts in _get("star_buffs_seen", {}).items() if name in active]
    return Belief(active, "buff column (state.star_buffs_seen)", max(seen, default=None), bool(fresh))


def drone_beliefs(r):
    out = {}
    try:
        from features import drone_pause
        out["drone_mode"] = r.memory("drone_mode", drone_pause._last_mode, "drone_pause._last_mode")
    except Exception:
        out["drone_mode"] = Belief(None, "drone_pause unavailable", None, False)
    return out


def workflow_beliefs(r):
    wfs = _get("workflows", None) or {}
    out = {}
    for name in WATCHED_WORKFLOWS:
        rt = wfs.get(name) or {}
        # A missing entry or enabled flag reads as off (never prestiges):
        # missing means never (plan 2.2 item 4), like floors.prestige_runs().
        enabled = rt.get("enabled", False) is True
        out[f"wf.{name}"] = r.memory(f"wf.{name}", enabled, "state.workflows")
    return out


def veins_last_floor(setting):
    """The deepest floor whose veins can be mined (suits, owner 2026-12-22):
    the export's research count, else `setting` (veins_unlocked_to, which the
    owner may keep lower to limit star tracking). None: unknown."""
    try:
        from features import game_data
        from game import zones
        last = zones.veins_last_floor(game_data.export_value("vein_researched_array", permanent=True))
    except Exception:
        last = None
    return last if last is not None else setting


def config_belief():
    """The settings the policy reads: the activity table (star floors, the
    hold floors, the Deep Delve hold), the combo rows (the pulse's start
    stock, the destructive bombs' minimum, the last vein floor and the bomb
    that replaces the Veinmorpher past it) and the mine-hold field."""
    from features import floors
    cfg = {
        # stocks.start: a pulse begins from this many Transmuter charges
        "stocks_start": int(registry.read(s, "stocks.start") or 0),
        "destruct_min": int(getattr(s, "BOMB_DESTRUCT_MIN", 50)),
        "mine_holds": str(getattr(s, "MINE_HOLDS", "off")).strip().lower() == "on",
        "mine_holds_min_floor": int(getattr(s, "MINE_HOLDS_MIN_FLOOR", 90) or 0),
    }
    try:   # star floors: the account's vein limit, the chase switch and the zone
        cfg["star_max_floor"] = floors.star_max_floor()
        cfg["star_chase_maxed"] = floors.chase_maxed()
        # the tag list the star floor is picked by (STAR_PRIORITY)
        cfg["star_priority"] = floors.star_priority()
    except Exception:
        cfg["star_max_floor"], cfg["star_priority"] = None, ()
    cfg["veins_last_floor"] = veins_last_floor(cfg["star_max_floor"])
    try:   # owner 2026-12-28: the card's replacement for the Veinmorpher past
        # the last vein floor (combos fixed rule 1); the repo default on any
        # store trouble, which is what the rule did before it was settable.
        from features.policy import strategy as _strategy
        cfg["vein_swap"] = _strategy.combo_defaults()["vein_swap"]
    except Exception:
        from config import strategies as _strategies
        cfg["vein_swap"] = _strategies.COMBO_DEFAULTS["vein_swap"]
    # The Deep Delve hold: one source for the claim's expiry, the actuator's
    # `floor_hold_until` and its landed-jump tolerance (audit B8).
    from features.policy.activities import DEFAULT_DELVE_HOLD_S
    cfg["delve_hold_s"] = DEFAULT_DELVE_HOLD_S
    try:   # the prestige run's climb floor (the hold floor of a run that never
        # prestiges is the strategy's own field, activities.hold.floor). climb_floor() only reads a setting;
        # the once-per-run "floor reached" log is in note_floor().
        cfg["climb_floor"] = int(floors.climb_floor())
    except Exception:
        cfg["climb_floor"] = 0
    return Belief(cfg, "settings", None)


_MISSING = object()


def strategy_belief(record=_MISSING):
    """The strategy record as plain data (features/policy/strategy.py). The
    arbiter decides from this; the wf.* beliefs stay for the dashboard."""
    try:
        from features.policy import strategy
        if record is _MISSING:
            record = strategy.current()
        return Belief(record.as_dict(), "features.policy.strategy.current()", None)
    except Exception as exc:
        return Belief(None, f"strategy unavailable: {type(exc).__name__}", None, False)


_combo_errors = set()   # distinct error messages already logged


def _combo_error(message):
    if message not in _combo_errors:
        _combo_errors.add(message)
        try:
            from core.file_logger import bot_log
            bot_log(message, "TXT")
        except Exception:
            pass


def _rows_with_defaults(rows, section):
    """Every row with the card's clicks default written in where the row names
    no `extra` of its own (docs/COMBO_ROWS_PLAN.md section 4). Done once here,
    so the decision, the journal and the worker all see whole rows."""
    from features.policy import combos, strategy
    defaults = strategy.combo_defaults(section)
    return {name: combos.with_defaults(row, defaults) for name, row in rows.items()}


def combo_rows_belief(record=_MISSING, section=_MISSING, genuine=_MISSING):
    """The combo rows for the active preset: the stored row where one exists,
    else the preset's default (docs/COMBO_ROWS_PLAN.md section 11.2), each
    with the card's clicks default written in.

    None when they cannot be read: an unknown preset, a row that does not
    validate, or a strategy store that could not be read (the conservative
    fallback record is not the owner's, so its rows are not used either). The
    check then has no rows and keeps what is applied; one log line per
    distinct error."""
    try:
        from config import strategies
        from features.policy import strategy
        if record is _MISSING:
            record = strategy.current()
            section = strategy._store_section()
        elif section is _MISSING:
            section = None
        if genuine is _MISSING:
            genuine = strategy.store_available()
        if not genuine:
            return None
        if not isinstance(section, dict):
            section = {}
        preset = getattr(record, "name", None)
        if preset not in strategies.COMBO_ROWS:
            raise ValueError(f"unknown combo row preset {preset!r}")
        return Belief(_rows_with_defaults(
            strategy.effective_rows(preset, section), section), "stored rows", None)
    except Exception as exc:
        _combo_error(f"[COMBO] rows unavailable: {type(exc).__name__}: {exc}")
        return None


def snapshot(now=None, memory_from=None, remember=True, slot_from_screen=False):
    """All beliefs as {key: Belief}. `memory_from`: an earlier snapshot
    whose MEMORY_KEYS are used instead, so a snapshot taken after a legacy
    check can be judged on the hysteresis memory that check started from.
    `remember` False: do not update the "unchanged since" memory.
    `slot_from_screen`: take the applied bomb from the slot the last
    manage_autofire saw (floors.S.last_trace, before it acted) when that is
    recent; otherwise it is floors.S._applied, a guess."""
    r = _Reader(time.time() if now is None else now, remember)
    r.slot_from_screen = slot_from_screen
    out = {}
    out.update(floor_beliefs(r))
    out.update(flag_beliefs(r))
    out.update(drone_beliefs(r))
    out.update(workflow_beliefs(r))
    try:
        from features.policy import strategy
        record, section, genuine = strategy.current_snapshot_context()
        out["strategy"] = strategy_belief(record)
    except Exception as exc:
        record, section, genuine = None, None, False
        out["strategy"] = Belief(None, f"strategy unavailable: {type(exc).__name__}", None, False)
    out["cfg"] = config_belief()
    rows = combo_rows_belief(record=record, section=section, genuine=genuine)
    if rows is not None:
        out["combo_rows"] = rows
    if memory_from:
        for key in MEMORY_KEYS:
            if key in memory_from:
                out[key] = memory_from[key]
    return out


def to_json(beliefs, now=None):
    now = time.time() if now is None else now
    return {k: b.to_json(now) for k, b in sorted(beliefs.items())}
