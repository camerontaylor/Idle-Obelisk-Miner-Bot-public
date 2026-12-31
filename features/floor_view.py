# features/floor_view.py - what the applied floor claim means for everyone else
"""The floor claim the actuator last APPLIED, and the questions the rest of
the bot asks about it.

`features/actuators/floor.py` publishes the claim it is about to act on
(`state.floor_claim`, for the floor Auto guard) and, only once the action
succeeded, notes it here. A failed move therefore never reads as "the miner
is parked on the claimed floor".

Until phase S5c of docs/SIMPLIFY_PLAN.md these answers were four flags that
the actuator kept in step by hand (`state.star_floor_active`,
`floors._buff_parked`, `floors._parked_final`, `floors._parked_floor`) and
that other code also wrote. Now there is one record and the answers are
derived from it:

    star_active()    the applied claim is a star activity or the hold
                     (star_park, star_follow, hold)
    buff_park()      ... a star park that is a real buff park, on a held floor
    parked_final()   ... a follow, a hold, or a star_park that only labels the
                     priority (stars / platinize), on a held floor
    parked_floor()   the last star floor an applied star claim named; it stays
                     after the claim ends, until a prestige (the star
                     activities return to it, the floor guess falls back to it)

The record lives in `config.app_state` (`floor_applied`, `floor_star_floor`),
so a restart starts without one: nothing is parked until the first claim is
applied. This module imports nothing but the state, so every feature can ask
it without an import cycle.
"""
import config.app_state as state

STAR_ACTIVITIES = ("star_park", "star_follow", "hold")


def record(activity, auto=False, buff_park=None):
    """The record of one applied claim (see `note_applied`)."""
    activity = str(activity or "")
    if buff_park is None:
        buff_park = activity == "star_park"
    return {"activity": activity, "auto": bool(auto), "buff_park": bool(buff_park)}


def note_applied(activity, auto=False, buff_park=None, floor=None):
    """The actuator applied this claim. `auto`: its action was floor Auto on
    (a free floor, nothing is held). `buff_park`: the claim's own flag (None
    on a claim without one reads as "a star_park is a buff park"). `floor`:
    the star floor the claim holds, when it is known."""
    activity = str(activity or "")
    state.floor_applied = record(activity, auto, buff_park)
    if activity in STAR_ACTIVITIES and not auto and floor is not None:
        state.floor_star_floor = int(floor)


def note_none():
    """The actuator applied "no claim": nothing is parked. The last star
    floor is kept."""
    state.floor_applied = None


def reset():
    """A prestige: the old run's park and its star floor are gone."""
    state.floor_applied = None
    state.floor_star_floor = None


def _applied():
    record = getattr(state, "floor_applied", None)
    return record if isinstance(record, dict) else None


def star_active():
    record = _applied()
    return bool(record) and record.get("activity") in STAR_ACTIVITIES


def _held_star():
    record = _applied()
    if not record or record.get("activity") not in STAR_ACTIVITIES or record.get("auto"):
        return None
    return record


def buff_park():
    record = _held_star()
    return bool(record) and record["activity"] == "star_park" and bool(record.get("buff_park"))


def parked_final():
    record = _held_star()
    if not record:
        return False
    return record["activity"] in ("star_follow", "hold") or not record.get("buff_park")


def parked_floor():
    floor = getattr(state, "floor_star_floor", None)
    return int(floor) if isinstance(floor, int) and not isinstance(floor, bool) else None


def buff_parked():
    """Parked on a star floor only because of the star buff (a buff park, or
    any applied star claim that is not the final follow)."""
    return buff_park() or (star_active() and not parked_final())


def release_buff_park():
    """The star buff ended while parked for it: the park is over now, before
    the next floor check applies a new claim. True when there was one."""
    if not buff_parked():
        return False
    state.floor_applied = None
    return True
