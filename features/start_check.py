# features/start_check.py - the first floor decision after a bot start
"""Two rows of the watch list (owner 2027-01-02: "check immediately, ensuring the
correct ordering"). Until the first `floor_manager` run there is no floor claim and
no bomb decision, so the Transmuter pulse stands still. That run came with its
30 s timer, 33 s after every start. It is queued here as soon as what it decides
from is known, in this order:

1. Buffs. The rows stand after `exp_buff` in the list, which records the buff
   column of the same frame. "No star buff" needs the looks that end one
   (buff_zone.FALL_MISSES over FALL_MIN_S), a buff that shows needs RISE_FRAMES.
   A frame with the column covered or the stats panel collapsed is no look.
2. Build targets (`start_targets`). A target that gave its floor to a star buff is
   armed but has no floor to restore. At 2027-01-02 19:18 the floor went to
   `climb` (floor Auto on) and then to the Deep Delve before the target asked for
   it. Not needed while a wanted star buff runs (the star park has the floor) or
   when a saved target floor is restored by the floor step itself.
3. Floor and bomb (`start_floor`), then the pulse follows by itself.

Nothing is sent here and nothing is decided. Each row hits once per start; the
timers of both workflows stay the fallback (BUFF_ZONE_MODE off, a busy lock for
over a minute, a target pass that does not end).
"""
import config.app_state as state

FLOOR, TARGETS = "floor_manager", "target_upgrade"
NOT_RUN = ("", "busy", "paused", "no_game", "yielded")     # last_status: the pass is still to come

_looks = {"n": 0, "first": 0.0, "last": 0.0}
_asked = set()


def reset():
    """As after a start (tests)."""
    _looks.update(n=0, first=0.0, last=0.0)
    _asked.clear()


def _waiting():
    """The first floor decision is still to come and may be asked for."""
    return not (getattr(state, "floor_claim_published", False) or FLOOR in _asked
                or getattr(state, "automation_paused", False))


def _look(frame):
    """Count this frame when its buff column was really looked at."""
    from features import buff_zone, floor_buffs
    if (getattr(state, "buff_frame_ts", 0.0) != frame.ts
            or buff_zone.panel_closed_score(frame.img)[0] >= buff_zone.PANEL_THRESHOLD):
        return
    if frame.ts - _looks["last"] > floor_buffs.BUFF_SEEN_S:
        _looks.update(n=0, first=frame.ts)       # a menu in between: look again
    _looks.update(n=_looks["n"] + 1, last=frame.ts)


def _buffs_known(now):
    from features import buff_zone, floor_buffs
    if not _looks["n"] or now - _looks["last"] > floor_buffs.BUFF_SEEN_S:
        return False
    if floor_buffs.star_buff_wanted(now):
        return _looks["n"] >= buff_zone.RISE_FRAMES
    return _looks["n"] >= buff_zone.FALL_MISSES and _looks["last"] - _looks["first"] >= buff_zone.FALL_MIN_S


def _targets_first(now):
    """The build targets have to say first whether they want the floor."""
    from features import floor_buffs, target_queue, targets
    if floor_buffs.star_buff_wanted(now) or targets.saved_floor() or not target_queue.workflows_running_it():
        return False
    run = (getattr(state, "workflows", None) or {}).get(TARGETS) or {}
    return (run.get("last_status") or "") in NOT_RUN


def targets_detect(frame):
    """Watcher detect: the buffs are known and the targets come before the floor."""
    if not _waiting():
        return None
    _look(frame)
    if TARGETS in _asked or not _buffs_known(frame.ts) or not _targets_first(frame.ts):
        return None
    _asked.add(TARGETS)
    return "first pass after the start, before the floor"


def floor_detect(frame):
    """Watcher detect: buffs and targets are known, no floor claim yet."""
    if (not _waiting() or getattr(state, "workflows_running", None) == FLOOR
            or not _buffs_known(frame.ts) or _targets_first(frame.ts)):
        return None
    _asked.add(FLOOR)
    return "first floor check after the start"
