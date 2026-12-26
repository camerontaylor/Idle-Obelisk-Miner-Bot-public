# features/econ.py - per-run gold economy state (owner 2026-12-09)
"""Exp Gain first, then sell the surplus ore.

Owner 2026-12-09: the World 2 upgrade "Experience Gain" (Sandcasium bars +
gold, floors 49-50) multiplies all XP by (1 + 0.15 L), so
  - with settings EXP_GAIN_TARGET > 0, Craft + Buy buys only the pickaxe and
    Exp Gain from the first World 2 floor until Exp Gain reaches the target
    (then Buy All again), and the Exp Bomb never goes on auto-fire before
    that (features/floors.py, overriding the floor tiers and excess rules);
  - with SELL_SURPLUS on, each Craft + Buy pass first sells the World 2 ores
    of the floors the previous pass had reached: that pass's Craft All
    crafted them once (their rows got their bars; gold, not bars, limits the
    World 2 rows). Sandcasium is kept while Exp Gain is below the target.
    World 1 ores stay locked (contract bars). With settings SELL_MODE
    "targets" (owner 2026-12-18) those ores are filtered once more by
    SELL_BAR_TARGETS: a listed ore is kept until its bars (Currencies panel)
    reach the target (apply_bar_targets, features/policy/sell_targets.py);
  - with BUY_ALL_PASSES > 0, Buy All runs that many Craft + Buy passes on
    World 2 floors (after the Exp Gain gate); later passes buy only the
    pickaxe and Exp Gain (owner 2026-12-09 21:15: "Set the buy all to 2
    passes"). The last pass waits for the climb (hold) floor (owner
    2026-12-10), so the later ores' rows get bought too. The workflow reads the HUD gold around each Buy All
    (metrics gold_spent_buy_all).

State is per run: a prestige clears it; it is kept in temp/econ_state.json
with the run's start time, so a bot restart within the run restores it.
"""
import threading
from pathlib import Path

import config.settings as s
from config.json_store import atomic_write_json, read_json
from features import ore_map

from game.zones import EXP_GAIN_FIRST_FLOOR, WORLD2_FIRST as WORLD2_FIRST_FLOOR
EXP_GAIN_ORE = "Sandcasium"
EXP_GAIN_GIVE_UP = 3        # passes without finding the row before releasing the gate

_lock = threading.RLock()
_exp_gain_level = None      # last level read this run (None: not read yet)
_exp_gain_misses = 0
_released = False           # row not found EXP_GAIN_GIVE_UP times: gate released
_prev_pass_floor = 0        # deepest floor at the previous sell pass (a Craft All followed it)
_run_deepest = 0            # deepest exact floor seen this run (state.current_floor)
_buy_all_passes = 0         # Buy All passes on World 2 floors this run
_w2_row_scans = 0           # upgrade-row scans on World 2 floors this run
_loaded = False             # temp/econ_state.json checked in this process
_PATH = None                # tests set a scratch path


def _path():
    return Path(_PATH) if _PATH is not None else Path(s.TEMP_DIR) / "econ_state.json"


def _run_start():
    try:
        from features import run_tracker
        return run_tracker.run_start_ts()
    except Exception:
        return 0.0


def _ensure_loaded():
    """2026-12-09: the bot restarts often (deploys); restore this run's
    state from temp/econ_state.json when it belongs to the current run."""
    global _loaded, _exp_gain_level, _exp_gain_misses, _released, _prev_pass_floor, _run_deepest
    global _buy_all_passes, _w2_row_scans
    if _loaded:
        return
    _loaded = True
    try:
        data = read_json(_path()) or {}
        start = _run_start()
        if not start or float(data.get("run_start_ts") or 0) != start:
            return
        with _lock:
            lvl = data.get("exp_gain_level")
            _exp_gain_level = None if lvl is None else int(lvl)
            _exp_gain_misses = int(data.get("exp_gain_misses") or 0)
            _released = bool(data.get("released"))
            _prev_pass_floor = int(data.get("prev_pass_floor") or 0)
            _run_deepest = max(_run_deepest, int(data.get("run_deepest") or 0))
            _buy_all_passes = int(data.get("buy_all_passes") or 0)
            _w2_row_scans = int(data.get("w2_row_scans") or 0)
    except Exception:
        pass


def _save():
    try:
        atomic_write_json(_path(), {"run_start_ts": _run_start(), "exp_gain_level": _exp_gain_level,
                                    "exp_gain_misses": _exp_gain_misses, "released": _released,
                                    "prev_pass_floor": _prev_pass_floor, "run_deepest": _run_deepest,
                                    "buy_all_passes": _buy_all_passes,
                                    "w2_row_scans": _w2_row_scans})
    except Exception:
        pass


def reset_after_prestige():
    global _exp_gain_level, _exp_gain_misses, _released, _prev_pass_floor, _run_deepest, _loaded
    global _buy_all_passes, _w2_row_scans
    with _lock:
        _buy_all_passes = 0
        _w2_row_scans = 0
        _exp_gain_level = None
        _exp_gain_misses = 0
        _released = False
        _prev_pass_floor = 0
        _run_deepest = 0
        _loaded = True
    _save()


def target():
    try:
        return max(0, int(getattr(s, "EXP_GAIN_TARGET", 0) or 0))
    except (TypeError, ValueError):
        return 0


def note_exp_gain(level):
    """A level read on the Upgrades page (None: row not found)."""
    global _exp_gain_level, _exp_gain_misses, _released
    _ensure_loaded()
    with _lock:
        if level is None:
            _exp_gain_misses += 1
            if _exp_gain_misses >= EXP_GAIN_GIVE_UP:
                _released = True
        else:
            _exp_gain_misses = 0
            # a run's Exp Gain only rises: a low misread must not hold the Exp
            # Bomb back again (review P3, PR #79); reset_after_prestige clears it
            lvl = int(level)
            _exp_gain_level = lvl if _exp_gain_level is None else max(_exp_gain_level, lvl)
    _save()


def exp_gain_level():
    _ensure_loaded()
    return _exp_gain_level


def released():
    _ensure_loaded()
    return _released


def exp_gain_ready():
    """True when the buying gate is open: no EXP_GAIN_TARGET, the target
    reached this run, or the row could not be found EXP_GAIN_GIVE_UP times."""
    return exp_gain_at_least(target())


def exp_gain_at_least(level):
    """True when this run's Exp Gain reached `level` (0 or less: no gate), or
    the gate was released. The Exp Bomb's gate names its own level, the
    strategy's bombs.exp.after_exp_gain, so it no longer follows the buying
    target EXP_GAIN_TARGET (owner 2026-12-15: hold the Exp Bomb until Exp Gain
    is bought, so a resource bomb fires first, while Buy All runs every pass)."""
    try:
        n = int(level or 0)
    except (TypeError, ValueError):
        n = 0
    _ensure_loaded()
    if n <= 0 or _released:
        return True
    return _exp_gain_level is not None and _exp_gain_level >= n


def exp_bomb_gate_unmet():
    """World 2 reached and this run's Exp Gain not yet known to be at the
    strategy's bombs.exp.after_exp_gain: Craft + Buy then reads the upgrade
    rows after buying, the only reading that opens the Exp Bomb's gate while
    EXP_GAIN_TARGET is 0. World 1 is excluded: the row is often not listed
    there, and EXP_GAIN_GIVE_UP such scans would release the gate."""
    from features.policy import strategy
    return in_world2() and not exp_gain_at_least(strategy.current().bombs.exp.after_exp_gain)


def note_floor(floor):
    """An exact floor reading (the level scan, about once a minute)."""
    global _run_deepest
    try:
        f = int(floor)
    except (TypeError, ValueError):
        return
    _ensure_loaded()
    with _lock:
        changed = f > _run_deepest
        _run_deepest = max(_run_deepest, f)
    if changed:
        _save()


def deepest_floor():
    """Deepest floor of this run: the floor panel's deepest floor (read
    until World 1 is cleared) or the deepest exact floor seen since."""
    import config.app_state as state
    from features import floors
    _ensure_loaded()
    if getattr(state, "current_floor", None) is not None and not getattr(state, "current_floor_stale", False):
        note_floor(state.current_floor)
    if getattr(floors, "_max_floor", None):
        note_floor(floors._max_floor)     # saved with the run (the panel read is memory only)
    return _run_deepest


def run_deepest():
    """The deepest floor recorded for this run so far, read-only (the
    decisions journal needs it without noting a new floor)."""
    _ensure_loaded()
    return _run_deepest


def in_world2():
    """2026-12-26: an unknown deepest floor reads as World 1, rather than
    raising. `note_row_scan` asks this from inside `read_upgrade_rows`, a step
    documented never to fail, and a floor read can be absent there."""
    floor = deepest_floor()
    return floor is not None and floor >= WORLD2_FIRST_FLOOR


def exp_gain_pending():
    """Craft + Buy should buy only the pickaxe and Exp Gain."""
    return target() > 0 and in_world2() and not exp_gain_ready()




def exp_gain_rush():
    """Owner 2026-12-09 21:45: Exp Gain drives the run's speed, so from the
    first Sandcasium floor until the target, Craft + Buy runs every couple
    of minutes (workflow exp_gain_rush)."""
    return exp_gain_pending() and deepest_floor() >= EXP_GAIN_FIRST_FLOOR


def buy_all_limit(record=None):
    """strategy buy.buy_all_passes (was BUY_ALL_PASSES). `record` is a strategy
    record the caller already read, so one log line or decision cannot mix two
    presets (review follow-up 5, CR F4)."""
    from features.policy import strategy
    try:
        return max(0, int((record or strategy.current()).buy.buy_all_passes or 0))
    except (TypeError, ValueError):
        return 0


def note_buy_all():
    """A Buy All pass ran; only World 2 passes count toward BUY_ALL_PASSES."""
    global _buy_all_passes
    if not in_world2():
        return
    with _lock:
        _buy_all_passes += 1
    _save()


def buy_all_passes():
    _ensure_loaded()
    return _buy_all_passes


def note_row_scan():
    """An upgrade-row scan ran; only World 2 scans count, because a World 1
    scan does not list the World 2 rows."""
    global _w2_row_scans
    if not in_world2():
        return
    with _lock:
        _w2_row_scans += 1
    _save()


def w2_rows_unread():
    """World 2 reached and no upgrade-row scan has run yet this run.

    The World 2 total is only correct when a row the game hides at its cap
    was seen earlier in the same run: `upgrade_rows` counts a row that one
    scan showed and a later complete scan does not as maxed, and a row never
    seen at all counts 0. With a single scan per run there is no "earlier",
    so the nine rows that max out early (106 levels on 2026-12-26) vanish
    from the total. Measured 2026-12-26: the runs after the Exp Gain gate
    went off reported 153 and 155 World 2 levels against a 251-262 baseline,
    and the whole gap was that block - the scan had been reached only
    through `exp_bomb_gate_unmet`, so switching the gate off switched the
    measurement off with it."""
    _ensure_loaded()
    return in_world2() and _w2_row_scans == 0


def buy_all_spent():
    """Craft + Buy should buy only the pickaxe and Exp Gain: the strategy's
    buy.buy_all_passes World 2 Buy All passes already ran this run, or all but
    the last and the climb (hold) floor is not reached yet. Owner 2026-12-10
    ("I think we skip the later ones"): both passes ran on floors 49-53, so
    the rows of the later ores (54-60) never got bought; the last pass now
    waits for the hold floor (floors.climb_floor(), STAR_CHASE_FROM_FLOOR),
    where every World 2 row up to it has its bars.

    Phase 5: the rule lives in features/policy/buy.py (`buy_all_spent`), with
    the floor mode as the strategy's `buy.buy_all_unlimited` (pets/Happy-Bot:
    every World 2 row bought feeds the Dwarf quest). This stays for the public
    `buy_all_spent` workflow condition; the table's reverse shadow keeps the
    old expression."""
    from features.policy import buy, strategy
    record = strategy.current()      # one record for the limit and the flag (CR F9)
    return buy.buy_all_spent(buy.gather(), record.buy)[0]


def _hold_floor():
    from features import floors
    return floors.climb_floor()


def world2_ores_up_to(floor):
    """World 2 ores that drop on floors 43..floor (features/ore_map.PAIRS)."""
    out = []
    for first, pair in sorted(ore_map.PAIRS.items()):
        if WORLD2_FIRST_FLOOR <= first <= (floor or 0):
            for ore in pair:
                if ore not in out:
                    out.append(ore)
    return out


def surplus_for_pass():
    """Ores to sell in this Craft + Buy pass, in World 2 order: the World 2
    ores of the floors reached by the previous pass (that pass's Craft All
    crafted them once), without Sandcasium while Exp Gain is below target.
    Remembers the current deepest floor for the next pass."""
    global _prev_pass_floor
    deepest = deepest_floor()          # outside the lock: it updates _run_deepest
    with _lock:
        prev, _prev_pass_floor = _prev_pass_floor, deepest
    _save()
    keep = set() if exp_gain_ready() else {EXP_GAIN_ORE}
    return [o for o in world2_ores_up_to(prev) if o not in keep]


# The pass reads the panel a few seconds before the sale; Craft + Buy runs every
# 2-5 min, so 120 s never reaches back to the previous pass's read (CodeRabbit,
# PR #118: a failed read must not let an older count sell a targeted ore).
BAR_COUNTS_MAX_AGE_S = 120


def sell_mode():
    """settings SELL_MODE: "pass" (default) or "targets"."""
    mode = str(getattr(s, "SELL_MODE", "pass") or "pass").strip().lower()
    return mode if mode in ("pass", "targets") else "pass"


def bar_targets():
    """settings SELL_BAR_TARGETS parsed ({slug: bars}); a value the validation
    would reject reads as None (the caller keeps every candidate)."""
    from features.policy import sell_targets
    try:
        return sell_targets.parse(getattr(s, "SELL_BAR_TARGETS", "") or "")
    except ValueError:
        return None


def world2_bars(slug, now=None):
    """Bars of one World 2 ore (world2_count "bars")."""
    return world2_count(slug, "bars", now)


def world2_count(slug, key, now=None):
    """`key` ("ore" or "bars") of one World 2 ore from the Currencies panel, or None
    when the ores_w2 tab was not read, is older than BAR_COUNTS_MAX_AGE_S, or
    its last read failed (a failed read's rows are not trusted, and an earlier
    good read must not stand in for it). Shared data: features/game_data.py."""
    from features import game_data
    return game_data.panel_value("ores_w2", slug, key, max_age_s=BAR_COUNTS_MAX_AGE_S, now=now)


def drop_empty(ores, now=None):
    """(sell, empty): owner 2026-12-18: a row with 0 ore needs no unlock tap
    (selling it makes no difference), so the pass skips ores the fresh
    Currencies panel read shows at 0. An unread count keeps the ore."""
    from features.policy import sell_targets
    sell, empty = [], []
    for ore in ores:
        (empty if world2_count(sell_targets.slug(ore), "ore", now) == 0 else sell).append(ore)
    return sell, empty


def target_bar_slugs():
    """Slugs of the bars an unfinished upgrade target still needs
    (targets.bars_still_needed), or None when the target list is unreadable."""
    from features import targets
    from features.policy import sell_targets
    needed = targets.bars_still_needed()
    return None if needed is None else {sell_targets.slug(b) for b in needed}


def active_bar_targets(needed=None):
    """SELL_BAR_TARGETS limited to the known targets (owner 2026-12-19: the
    list respects every known target): (active, stale). `active` keeps the
    entries whose bar an unfinished target still needs; `stale` names the
    entries no unfinished target needs (a finished target's bars: sold like
    any other ore). None, [] when the list is unreadable; with an unreadable
    target list every entry stays active (missing means never)."""
    limits = bar_targets()
    if limits is None:
        return None, []
    needed = target_bar_slugs() if needed is None else needed
    if needed is None:
        return dict(limits), []
    active = {k: v for k, v in limits.items() if k in needed}
    return active, [k for k in limits if k not in needed]


def apply_bar_targets(ores, now=None):
    """SELL_MODE "targets": (sell, kept) from the pass's candidate ores. An ore
    without an active target (active_bar_targets: listed and still needed by
    an unfinished upgrade target) is sold; one with a target only once its
    bars reach it; unknown bars or an unreadable SELL_BAR_TARGETS keep the
    ore. In "pass" mode every candidate is sold."""
    from features.policy import sell_targets
    ores = list(ores)
    if sell_mode() != "targets":
        return ores, []
    targets, _stale = active_bar_targets()
    if targets is None:
        return [], [(ore, "SELL_BAR_TARGETS unreadable") for ore in ores]
    return sell_targets.decide(ores, targets, lambda slug: world2_bars(slug, now))


def apply_target_holds(ores, now=None):
    """(sell, kept): an ore whose bar an unfinished upgrade target still needs
    (targets.bars_still_needed) is never sold, in both SELL_MODEs (owner
    2026-12-18), except, in SELL_MODE "targets", the excess: an ore with a
    SELL_BAR_TARGETS number goes on to the sale once its bars reach that
    number (owner 2026-12-19; apply_bar_targets then sells it). An
    unreadable target list keeps every ore."""
    from features.policy import sell_targets
    ores = list(ores)
    held = target_bar_slugs()
    if held is None:
        return [], [(ore, "target list unreadable") for ore in ores]
    limits = {}
    if sell_mode() == "targets":
        limits = active_bar_targets(held)[0] or {}
    sell, kept = [], []
    for ore in ores:
        key = sell_targets.slug(ore)
        if key not in held:
            sell.append(ore)
            continue
        limit = limits.get(key)
        bars = world2_bars(key, now) if limit is not None else None
        if limit is not None and bars is not None and bars >= limit:
            sell.append(ore)                      # only the excess above the target's bars
        elif limit is not None:
            kept.append((ore, "an upgrade target needs its bars ("
                              + (f"{bars:.3g}" if bars is not None else "unknown") + f" < {limit:.3g})"))
        else:
            kept.append((ore, "an upgrade target needs its bars"))
    return sell, kept


def summary(record=None):
    lvl = "unread" if _exp_gain_level is None else _exp_gain_level
    return (f"Exp Gain {lvl}/{target()}{' (released)' if _released else ''}, "
            f"deepest floor {deepest_floor()} (previous sell pass {_prev_pass_floor}), "
            f"World 2 Buy All passes {_buy_all_passes}/{buy_all_limit(record) or 'unlimited'}")
