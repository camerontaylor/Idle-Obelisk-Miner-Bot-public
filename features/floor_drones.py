# features/floor_drones.py - the drone pause mode and the right drone toggle around the mine
"""Moved out of features/floors.py as they were (docs/SIMPLIFY_PLAN.md S7): the
drone pause mode the floor check keeps (`_manage_drone_mode`), what the right
toggle was last seen as (`drones_paused`, `note_drones_look`), and switching
the drones back on before a tap leaves the mine (`resume_drones_for_leaving`,
registered as the tapper's leave hook when this module is imported).
"""
import time
import cv2
import config.app_state as state
from core.file_logger import bot_log
from features.policy import strategy as policy
from features.floor_base import BOMB_CLOSED, BOMB_OPENED, BOMB_ROI, BOMB_TOGGLE_ROI, EXP_BOMB, S, _found, on_mine


class _Unset:
    """The "no table answer" sentinel. Copy-safe: a test harness that copies
    module globals (tests/test_transmute_hold.py restores floors' state with
    copy.copy) must not create a second sentinel, or `want is _UNSET` would
    stop matching the function default."""

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


_UNSET = _Unset()


def _manage_drone_mode(screen, tap, sleep, img, log, want=_UNSET, why=None):
    """Keep the pause mode off (owner 2026-12-04: never leave a pause mode on
    unless the bot handles it; the hunting workflow that did went with PR 1 of
    docs/COMBO_ROWS_PLAN.md). Phase 4c: `want` is the drone table's answer
    (features/policy/drones); without one the legacy rule stands, "off",
    recorded for the shadow."""
    from features import drone_pause
    if want is _UNSET:
        want = "off"
    S.last_trace.update(drone=want, drone_because=why)
    if want is None:
        return   # the floor is a guess: leave the pause mode as it is
    mode, _dist = drone_pause.classify(img)
    if mode is None or mode == want:
        return
    S.last_trace["drone_set_ts"] = time.time()   # record only: the shadow arbiter lets the switch settle
    ok = drone_pause.set_mode(screen, tap, sleep, want, log)
    log(f"[DRONE] drone pause mode {mode} -> {want} ({why or 'kept off'})"
        + ("" if ok else " NOT confirmed"))


S.add(_drones_paused=False)   # the right drone toggle was last seen paused (DRONE_PAUSE_BELOW_FLOOR)


def drones_paused():
    """True when the right drone toggle was last seen paused (set by the
    auto-fire step's pause-below-floor row, cleared when the leave-mine hook
    switches it back on)."""
    return bool(S._drones_paused)


def note_drones_look(look):
    """Record the right drone toggle's look after an unverified tap
    (drone_pause TOGGLES "verify": False); the next frame that shows the
    toggle (`_note_drones`) corrects it if the tap did not land."""
    S._drones_paused = look == "paused"


def _note_drones(img):
    if img is None:
        return
    try:
        from features import drone_pause
        look = drone_pause.right_state(img)
    except Exception:
        return
    if look in ("paused", "running"):
        S._drones_paused = look == "paused"


def resume_drones_for_leaving(log=None, screen=None, tap=None, sleep=time.sleep, why="leaving the mine"):
    """Owner 2026-12-12: "We must turn on drones when any workflow needs to
    move away from the mine screen. Otherwise it does nothing but waste
    transmute while away." Runs before a tap that leaves the mine
    (core.tapper leave hook) while the drones were paused by the
    pause-below-floor row: on a fresh mine frame, opens the bomb panel if
    needed, switches the right toggle to running (verified), and closes the
    panel again if it opened it. Never while the owner's pause is on.
    The auto-fire check's drone row takes over again on the mine. Returns
    True when it switched the toggle and verified it (False also when there
    was nothing to do)."""
    if not S._drones_paused:
        return False
    if getattr(state, "automation_paused", False):
        return False
    log = log or bot_log
    if screen is None:
        from core.screen_cache import get_screen
        screen = lambda: get_screen("drones_scr", max_age=0.0, force=True, color=True)[0]  # noqa: E731
    if tap is None:
        from core import tapper
        tap = lambda x, y: tapper.tap(x, y, name="drones on (leaving the mine)")  # noqa: E731
    from features import drone_pause
    img = screen()
    if img is None:
        return False
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if not on_mine(gray):
        return False                     # already away (or unknown): no blind taps
    # The drone table's top row is the authority ("leaving the mine: running",
    # owner 2026-12-12); this hook is only the mechanism that acts on it.
    try:
        from features.policy import drones as drone_policy, facts as policy_facts
        leave_want, leave_why = drone_policy.right_toggle(policy_facts.live(
            floor=None, exact=False, away=True, strategy=policy.current(),
            paused=bool(getattr(state, "automation_paused", False))))
    except Exception as exc:
        leave_want, leave_why = "running", f"leaving the mine: row error {type(exc).__name__}"
    S.last_trace.update(right_leave=leave_want, right_leave_because=leave_why)
    if leave_want != "running":
        return False
    opened = False
    if not _found(gray, EXP_BOMB, BOMB_ROI, 0.85)["found"]:
        closed = _found(gray, BOMB_CLOSED, BOMB_TOGGLE_ROI, 0.85)
        if not closed["found"]:
            return False
        tap(closed["cx"], closed["cy"])
        sleep(1.0)
        img = screen()
        if img is None:
            return False
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        if not _found(gray, EXP_BOMB, BOMB_ROI, 0.85)["found"]:
            log("[FLOORS] leaving the mine: bomb panel did not open -> drones left paused")
            return False
        opened = True
    look = drone_pause.right_state(img)
    ok = look == "running" or (look == "paused" and drone_pause.fix_toggle(
        "right", screen, tap, sleep, img, log, want="running"))
    if ok:
        S._drones_paused = False
        log(f"[FLOORS] {why} -> drones on (the pause-below-floor row resumes on the mine)")
    if opened:
        img = screen()
        if img is not None:
            button = _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), BOMB_OPENED, BOMB_TOGGLE_ROI, 0.85)
            if button["found"]:
                tap(button["cx"], button["cy"])
                sleep(0.5)
    return ok


def _leave_mine_hook(_x, _y):
    resumed = resume_drones_for_leaving()
    try:
        from features import leave_stats
        leave_stats.note_leave(bool(resumed))
    except Exception:
        pass


try:
    from core import tapper as _tapper
    _tapper.set_leave_mine_hook(_leave_mine_hook)
except Exception:
    pass
