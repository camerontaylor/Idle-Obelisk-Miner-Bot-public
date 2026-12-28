# features/beliefs.py - typed, read-only view of what the bot believes
"""Belief store for the arbiter experiment (features/arbiter.py, shadow mode).

The contested resources (the floor, the auto-fire slot, the drone pause mode,
the Chain toggle) are decided today from module memory in features/floors.py
(`_applied`, `_parked_floor`, `_max_floor`, the last bomb counts) and from
loose `state` flags (star_floor_active, target_floor, target_hold,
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
import copy
import time
from dataclasses import dataclass

import config.app_state as state
import config.settings as s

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
    parked = floors._parked_floor
    out["parked_floor"] = r.memory("parked_floor", parked, "floors.move")
    # Phase 4a: the star floors of the last floor-panel look, so the star
    # activities can claim a floor without reading the panel themselves.
    out["star_floors"] = r.memory("star_floors", tuple(floors._sign_floors or ()),
                                  "star floor panel (memory)", exact=False)
    out["max_floor"] = Belief(floors._max_floor, "floor panel (memory)",
                              (floors._floor_checked or None) if floors._max_floor is not None else None)
    out["world1_done"] = r.memory("world1_done", bool(floors._world1_done), "floors")
    out["parked_final"] = r.memory("parked_final", bool(floors._parked_final), "floors")
    out["delve_live"] = r.memory("delve_live", bool(floors._delve_live), "floors._delve_live")
    trace = dict(floors.last_trace)
    slot, slot_ts = trace.get("slot"), trace.get("slot_ts") or 0.0
    if r.slot_from_screen and slot is not None and now - slot_ts <= SLOT_FRESH_S:
        out["applied"] = Belief(slot, "auto-fire slot (screen)", slot_ts, True)
        # What legacy's hysteresis started from in that check (None after a restart).
        out["applied_memory"] = Belief(trace.get("applied_before"), "floors._applied before the check",
                                       slot_ts, False)
    else:
        out["applied"] = r.memory("applied", floors._applied, "floors._applied", exact=False)
        out["applied_memory"] = Belief(floors._applied, "floors._applied", None, False)
    if cur is not None and not stale:
        guess = Belief(cur, out["floor"].source, ts, True)
    elif _get("star_floor_active", False) and parked:
        guess = Belief(parked, "parked star floor (guess)", out["parked_floor"].ts, False)
    else:
        guess = Belief(floors._max_floor, "deepest floor reached (guess)", out["max_floor"].ts, False)
    out["floor_guess"] = guess
    # One floor belief (design section 5): `floor` also carries the guess and the
    # run's deepest floor. `floor_guess`/`max_floor` stay readable for the
    # consumers written before that merge.
    out["floor"] = Belief(out["floor"].value, out["floor"].source, out["floor"].ts,
                          out["floor"].exact, estimate=guess.value,
                          deepest=floors._max_floor)
    counts = {"exp": floors._last_exp_count}
    counts.update({k: floors._last_early.get(k) for k in ("plenty", "transmuter")})
    counts.update({k: floors._last_destruct.get(k) for k in ("mega", "infinity")})
    counts["veinmorph"] = floors._last_vein
    # The transmute hold already runs when the previous decision carried its
    # hand (owner 2026-12-13): its bombs then spend down to 0; to begin, each
    # needs stocks.start (hold_bands.stocked).
    out["hold_running"] = Belief(hold_running(now), "the previous auto-fire decision", None, True)
    # the bomb transmute+pulse pulses by hand (the suit rows count it as in use)
    out["hold_pulse"] = Belief(hold_pulse(now), "the previous auto-fire decision's hand", None, True)
    read = floors._panel_read_ts or None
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


def hold_pulse(now=None):
    """floors.hold_pulse(): the bomb the running transmute+pulse hold pulses, or None."""
    try:
        from features import floors
        return floors.hold_pulse(now)
    except Exception:
        return None


def flag_beliefs(r):
    out = {}
    for name in ("star_floor_active", "target_hold", "target_floor", "target_veins", "target_saves_gems", "target_ore",
                 "smart_craft_trip", "automation_paused"):
        value = _get(name)
        if name == "smart_craft_trip":
            value = bool(value)
        out[name] = r.memory(name, value, f"state.{name}")
    until = float(_get("floor_hold_until", 0.0) or 0.0)
    out["floor_hold_until"] = Belief(until, "state.floor_hold_until", until or None)
    out["exp_buff"] = exp_buff_belief(r.now)
    out["star_buff"] = star_buff_belief(r.now)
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
    within floors.BUFF_SEEN_S (star stream frames, the floor manager's frame).
    Not exact while no mine frame was looked at recently."""
    try:
        from features import floors
        active = floors.exp_buff_active(now)
        fresh = floors.buff_frame_fresh(now)
    except Exception:
        return Belief(False, "floors unavailable", None, False)
    seen = float(_get("exp_buff_seen_ts", 0.0) or 0.0)
    return Belief(bool(active), "buff column (state.exp_buff_seen_ts)", seen or None, bool(fresh))


def star_buff_belief(now):
    """A star buff (telescope 2x or 3x Super Star) was seen in the buff column
    within floors.BUFF_SEEN_S. The star park activity reads this."""
    try:
        from features import floors
        active = floors.star_buff_active(now)
        fresh = floors.buff_frame_fresh(now)
    except Exception:
        return Belief(False, "floors unavailable", None, False)
    seen = float(_get("star_buff_seen_ts", 0.0) or 0.0)
    return Belief(bool(active), "buff column (state.star_buff_seen_ts)", seen or None, bool(fresh))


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


def config_belief(step=None):
    """Settings and the exp_autofire step parameters the policy reads."""
    from features import floors
    step = dict(step or {})
    cfg = {
        "tiers": step.get("tiers"),
        "resource_bombs": step.get("resource_bombs", True),
        "resource_min": step.get("resource_min"),
        "excess": int(getattr(s, "BOMB_EXCESS", 1050)),
        "excess_range": int(getattr(s, "BOMB_EXCESS_RANGE", 100)),
        "stocks_start": int(getattr(s, "BOMB_EXCESS_START",
                                       getattr(s, "BOMB_EXCESS_RANGE", 100)) or 0),
        "stocks_overrides": str(getattr(s, "BOMB_EXCESS_OVERRIDES", "") or ""),
        # through floors.destruct_floor(), not the setting: BOMB_DESTRUCT_ON can
        # turn the depth rule off, and the beliefs must carry the number the
        # decision actually used. `deep_floor` is the floor itself, which the
        # switch does not move, for the rules that mean "where deep begins"
        # rather than "where Mega replaces Plenty" (owner 2026-12-27).
        "destruct_floor": floors.destruct_floor(),
        "deep_floor": floors.deep_floor(),
        "destruct_min": int(getattr(s, "BOMB_DESTRUCT_MIN", 50)),
        "mine_holds": str(getattr(s, "MINE_HOLDS", "off")).strip().lower() == "on",
        "mine_holds_min_floor": int(getattr(s, "MINE_HOLDS_MIN_FLOOR", 0) or 0),
        "mine_holds_bomb_min": int(getattr(s, "MINE_HOLDS_BOMB_MIN", 300)),
        "star_exp_min_floor": int(getattr(s, "STAR_EXP_MIN_FLOOR", 25)),
        "veinmorph_min_floor": int(getattr(s, "VEINMORPH_MIN_FLOOR", 0) or 0),
        # owner 2026-12-11: the Exp Bomb on auto-fire while the 3x Experience buff is on
        "exp_buff_autofire": bool(getattr(s, "EXP_BUFF_AUTOFIRE", True)),
        # owner 2026-12-12 (adopted TRANSMUTE_HOLD=long): the hold's pick is
        # Plenty; TRANSMUTE_HOLD_FORCE=hold_floor applies it on the hold floor
        "transmute_hold": str(getattr(s, "TRANSMUTE_HOLD", "off")).strip().lower(),
        "transmute_hold_force": str(getattr(s, "TRANSMUTE_HOLD_FORCE", "off")).strip().lower(),
        # owner 2026-12-12: the hold's worker holds only from this floor, so the
        # table's Plenty swap belongs to those floors too (floors.transmute_hold_here)
        "transmute_hold_min_floor": int(getattr(s, "TRANSMUTE_HOLD_MIN_FLOOR", 0) or 0),
        # coordinator 2026-12-12 (docs/INVERTED_HOLD.md 4): the floor picks the
        # hold mode ("" = the legacy pair above); inverted presses this bomb
        "transmute_hold_bands": str(getattr(s, "TRANSMUTE_HOLD_BANDS", "") or ""),
        "transmute_hold_hand_bomb": str(getattr(s, "TRANSMUTE_HOLD_HAND_BOMB", "plenty") or "plenty"),
        # owner 2026-12-12 (live 68ce27a): no Exp Bomb below EXP_MIN_FLOOR
        # owner 2026-12-12 (live 5bd9c50): the deep run's resource bombs and their rank
        "deep_resource_bombs": str(getattr(s, "DEEP_RESOURCE_BOMBS", "transmuter+plenty")),
        # owner 2026-12-13: Plenty before the Veinmorpher (deep runs)
        "plenty_first": str(getattr(s, "PLENTY_FIRST", "off")).strip().lower() == "on",
        "exp_min_floor": int(getattr(s, "EXP_MIN_FLOOR", 0) or 0),
    }
    try:   # Veinmorpher (owner 2026-12-06): vein floors and the star tracking preference
        from features import floors
        cfg["star_max_floor"] = floors.star_max_floor()
        cfg["star_chase_maxed"] = floors.chase_maxed()
        cfg["star_prefer"] = floors.vein_prefer()
        # Phase 4a: the star zone (STAR_PREFER_ZONE, with auto's target-vein
        # fallback then the deepest floor) and the excess-Veinmorpher latch
        # read without moving it (phase 3a review follow-up 2).
        cfg["star_zone"] = floors.star_prefer(floors.STAR_PREFER_DEFAULT)[0]
        cfg["vein_excess"] = bool(floors.vein_excess_peek())
    except Exception:
        cfg["star_max_floor"], cfg["star_prefer"] = None, None
        cfg["star_zone"], cfg["vein_excess"] = None, None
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
    # `floor_hold_until` and its landed-jump tolerance (audit B8). Phase 4b
    # removed the click_template `hold_floor_s` side effect, so the workflow
    # option no longer sets this; `activities` owns the default.
    from features.policy.activities import DEFAULT_DELVE_HOLD_S
    cfg["delve_hold_s"] = DEFAULT_DELVE_HOLD_S
    try:   # owner 2026-12-09: the Exp Bomb waits for this run's Exp Gain
        # econ.exp_gain_ready() lazily loads the per-run metrics file once
        # (`_loaded`); that is an idempotent load of this process's own state
        # from disk, not a decision or a screen read (review follow-up 2).
        from features import econ
        cfg["exp_gain_ready"] = bool(econ.exp_gain_ready())
        # the Exp Bomb's gate compares these with the strategy's
        # after_exp_gain (policy/autofire._exp_gate, owner 2026-12-15)
        cfg["exp_gain_level"] = econ.exp_gain_level()
        cfg["exp_gain_released"] = bool(econ.released())
    except Exception:
        cfg["exp_gain_ready"] = None    # unknown: the table does not block Exp
        cfg["exp_gain_level"], cfg["exp_gain_released"] = None, None
    try:   # the hold floors the table's activity claims know: DEEP_HOLD_FLOOR
        # (owner turned the floor 65 hold off 2026-12-12, df09028: 0 means
        # off) and the prestige run's climb floor. climb_floor() only reads a
        # setting; the once-per-run "floor reached" log is in note_floor().
        from features import floors
        cfg["deep_hold_floor"] = int(floors.deep_hold_floor() or 0)
        cfg["climb_floor"] = int(floors.climb_floor())
    except Exception:
        cfg["deep_hold_floor"], cfg["climb_floor"] = 0, 0
    try:   # owner 2026-12-12: in delve_stars a target yields its farm floor
        # while the Veinmorpher is in excess (features/targets.release), so the
        # claims must not keep target farming first on that tick. `peek=True`
        # (review follow-up 2): the shadow path must not move the live
        # `floors._vein_stars` latch or write the `[FLOORS]` transition log.
        from features import floors
        cfg["vein_yield"] = bool(floors.vein_yield(peek=True))
    except Exception:
        cfg["vein_yield"] = False
    return Belief(cfg, "settings + exp_autofire step", None)


def saving_belief(r, resource_min):
    """targets.saving() (only consulted by legacy when resource_min is set)."""
    if resource_min is None:
        return Belief("", "not consulted (resource_min unset)", None)
    try:
        from features import targets
        value = targets.saving()
    except Exception as exc:
        return Belief("", f"targets.saving failed: {type(exc).__name__}", None, False)
    return r.memory("saving", value, "targets.saving()")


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


_combo_cache = {}       # (preset, frozen overrides, frozen settings) -> rows
_combo_errors = set()   # distinct error messages already logged


def _freeze(value):
    """A hashable copy of a settings or strategy field value."""
    if isinstance(value, dict):
        return tuple(sorted((key, _freeze(item)) for key, item in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, set):
        return tuple(sorted((_freeze(item) for item in value), key=repr))
    return value


def _combo_error(message):
    if message not in _combo_errors:
        _combo_errors.add(message)
        try:
            from core.file_logger import bot_log
            bot_log(message, "TXT")
        except Exception:
            pass


def combo_actuate():
    """COMBO_ROWS_ACTUATE read once for this snapshot (live)."""
    try:
        from features.policy import strategy
        return bool(strategy.combo_rows_actuate())
    except Exception:
        return bool(getattr(s, "COMBO_ROWS_ACTUATE", False))


def _combo_settings_snapshot(combos_legacy):
    """The old settings the carry-over reads, taken once and frozen for the
    cache key. Missing attributes count as absent, not registry defaults."""
    settings, frozen = {}, []
    for name in combos_legacy.SETTING_NAMES:
        value = getattr(s, name, _MISSING)
        if value is _MISSING:
            frozen.append((name, False, None))
        else:
            settings[name] = value
            frozen.append((name, True, _freeze(value)))
    return settings, tuple(frozen)


def legacy_rows_cached(section, preset):
    """`rows_from_legacy` for one preset through the shared combo cache.

    The cache key is the preset, its stored overrides and a frozen snapshot of
    every old setting, so a settings or override change derives again while
    repeated polls of the card or check reuse one answer. Returns a deep copy
    so callers cannot mutate the cached rows."""
    from config import strategies
    from features.policy import combos_legacy
    if not isinstance(section, dict):
        section = {}
    if preset not in strategies.COMBO_ROWS:
        raise ValueError(f"unknown combo row preset {preset!r}")
    overrides = section.get("overrides")
    overrides = overrides if isinstance(overrides, dict) else {}
    settings, frozen = _combo_settings_snapshot(combos_legacy)
    key = (preset, _freeze(overrides.get(preset)), frozen)
    entry = _combo_cache.get(key)
    if entry is None:
        entry = combos_legacy.rows_from_legacy(settings, section, preset)
        if len(_combo_cache) >= 128:
            _combo_cache.clear()
        _combo_cache[key] = entry
    return copy.deepcopy(entry)


def _rows_with_defaults(rows, section):
    """Every row with the card's clicks default written in where the row names
    no `extra` of its own (docs/COMBO_ROWS_PLAN.md section 4). Done once here,
    so the decision, the journal and the worker all see whole rows."""
    from features.policy import combos, strategy
    defaults = strategy.combo_defaults(section)
    return {name: combos.with_defaults(row, defaults) for name, row in rows.items()}


def combo_rows_belief(actuate=None, migrate=False, record=_MISSING, section=_MISSING,
                      genuine=_MISSING):
    """The combo rows for the active preset and where they came from.

    Stored rows win whenever the store has the `rows` key, even empty
    (docs/COMBO_ROWS_PLAN.md section 11.2). Without it the rows are derived
    from the live legacy settings through the shared cache. `migrate=True`
    (only the floor check's snapshot) writes every preset's rows when the
    switch is on, from a genuinely read store only; a failed carry-over or
    store writes no belief, logs one line per distinct error, falls back to
    the old rules and is retried next call. A missing store or the fallback
    with the switch on yields no rows belief and never writes."""
    if actuate is None:
        actuate = combo_actuate()
    try:
        from config import strategies
        from features.policy import strategy
        if record is _MISSING:
            record = strategy.current()
            section = strategy._store_section()
            if genuine is _MISSING:
                genuine = strategy.store_available()
        elif section is _MISSING:
            section = None
        if genuine is _MISSING:
            genuine = strategy.store_available()
        if not isinstance(section, dict):
            section = {}
        preset = getattr(record, "name", None)
        if preset not in strategies.COMBO_ROWS:
            raise ValueError(f"unknown combo row preset {preset!r}")
        if strategy.rows_stored(section):
            return Belief(_rows_with_defaults(
                strategy.effective_rows(preset, section), section),
                "stored rows", None)
        if actuate and not genuine:
            return None
        rows = legacy_rows_cached(section, preset)
        if actuate and migrate:
            rows_by_preset = {}
            for name in strategies.PRESET_NAMES:
                rows_by_preset[name] = (rows if name == preset else
                                        legacy_rows_cached(section, name))
            try:
                strategy.store_rows(rows_by_preset)
            except Exception as exc:
                message = f"[COMBO] rows not stored: {type(exc).__name__}: {exc}"
                _combo_error(message)
                return None
            _combo_cache.clear()
            return Belief(_rows_with_defaults(rows, section), "stored rows", None)
        return Belief(_rows_with_defaults(rows, section), "legacy settings", None)
    except Exception as exc:
        _combo_error(f"[COMBO] rows unavailable: {type(exc).__name__}: {exc}")
        return None

def snapshot(now=None, step=None, memory_from=None, remember=True, slot_from_screen=False,
             carry_rows=False):
    """All beliefs as {key: Belief}. `step`: the exp_autofire step parameters
    (tiers, resource_bombs, resource_min). `memory_from`: an earlier snapshot
    whose MEMORY_KEYS are used instead, so a snapshot taken after a legacy
    check can be judged on the hysteresis memory that check started from.
    `remember` False: do not update the "unchanged since" memory.
    `slot_from_screen`: take the applied bomb from the slot the last
    manage_autofire saw (floors.last_trace, before it acted) when that is
    recent; otherwise it is floors._applied, a guess.
    `carry_rows`: the floor check's own snapshot passes True so a first check
    with COMBO_ROWS_ACTUATE on writes the rows; every other snapshot defaults
    off (read-only)."""
    r = _Reader(time.time() if now is None else now, remember)
    r.slot_from_screen = slot_from_screen
    out = {}
    out.update(floor_beliefs(r))
    out.update(flag_beliefs(r))
    out.update(drone_beliefs(r))
    out.update(workflow_beliefs(r))
    actuate = combo_actuate()
    out["combo_actuate"] = Belief(actuate, "settings.COMBO_ROWS_ACTUATE", None, True)
    try:
        from features.policy import strategy
        record, section, genuine = strategy.current_snapshot_context()
        out["strategy"] = strategy_belief(record)
    except Exception as exc:
        record, section, genuine = None, None, False
        out["strategy"] = Belief(None, f"strategy unavailable: {type(exc).__name__}", None, False)
    out["cfg"] = config_belief(step)
    out["saving"] = saving_belief(r, out["cfg"].value["resource_min"])
    rows = combo_rows_belief(actuate, migrate=carry_rows, record=record, section=section,
                             genuine=genuine)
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
