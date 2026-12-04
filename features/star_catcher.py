# features/star_catcher.py - tap moving zodiac stars on the mine
"""
Background worker that catches falling zodiac stars (gold, about 75 px/s,
on screen about 11 s; detection in features/catcher.py).

Every STAR_CATCHER_INTERVAL_S it takes one frame; only when the mine HUD is
visible (floor arrows) it takes two more about 0.25 s apart and aims at gold
blobs that move steadily, a little ahead of them.

It never takes the action lock: a visible star is never behind a button, so
tapping it does not change the UI. That lets it run while workflows run (for
example while the bomb rotation has the bomb panel open). The taps go through
core.tapper.passive_tap, which drops a tap when any other input was sent
since STAR_CATCHER_SETTLE_S before the first frame (the frames may no longer
show the screen) and never overlaps another touch. catcher.STAR_EXCLUDE keeps
the aim away from the HUD buttons that reach into the mine field.

Stops checking while "Pause after current" is set or the emulator restarts.
"""
import threading
import time

import cv2

import config.app_state as state
import config.settings as s
from core.file_logger import bot_log
from core.screen_cache import get_screen
from core.tapper import passive_tap
from features import catcher, drone_pause, floors

_SLOT = "star_scr"
_thread = None
_thread_started = False
_stop_evt = threading.Event()
_wake_evt = threading.Event()


def _log(msg: str, level: str = "TXT"):
    bot_log(msg, level)


def _blocked() -> str:
    if not getattr(state, "star_catcher_enabled", False):
        return "off"
    if getattr(state, "automation_paused", False):
        return "paused"
    if getattr(state, "emulator_restarting", False):
        return "emulator restarting"
    if not getattr(state, "game_running", False):
        return "game not running"
    return ""


def _frame():
    """(colour frame or None, time just before the capture started)."""
    before = time.time()
    img, _w, _h = get_screen(_SLOT, max_age=0.0, force=True, color=True)
    return img, before


GRAINBOW_EVERY_S = 30.0
GRAINBOW_RAINBOW_S = 4.0   # a rainbow this long on a hunting floor = paused
GRAINBOW_STUCK_S = 20.0    # ... this long with a pause mode set = paused, hunting or not
_grainbow_ts = 0.0
_frozen_checks = 0      # consecutive checks with a paused (frozen) rainbow floor


def _grainbow(reason):
    """Queue the Grainbow workflow (one Transmuter + one Plenty) at most
    every GRAINBOW_EVERY_S; the workflow waits for the action lock."""
    global _grainbow_ts
    if time.time() - _grainbow_ts < GRAINBOW_EVERY_S:
        return
    _grainbow_ts = time.time()
    from features import workflows
    queued = workflows.queue_run("grainbow_fire", priority="urgent", expires_s=60, source=f"stars worker: {reason}")
    _log(f"[GRAINBOW] {reason} -> fire Transmuter + Plenty ({'queued' if queued else 'not queued'})")


def grainbow_check() -> bool:
    """Grainbow hunting (features/floors.grainbow_hunting): a frozen rainbow
    floor is a drone-paused (Golden) Rainbow floor ->
    queue the Grainbow workflow. True while the floor looks paused (the star
    taps then wait: any tap on the mine ends the pause before the marks)."""
    global _frozen_checks
    try:
        if not floors.grainbow_hunting():
            # Safety net: a pause mode is set and a rainbow has stayed for
            # GRAINBOW_STUCK_S -> handle it whatever the floor gate says
            # (never leave a pause unhandled; 21:37 floor 30 stayed paused).
            lasting = catcher.rainbow_lasting()
            if drone_pause._last_mode not in (None, "off") and lasting >= GRAINBOW_STUCK_S:
                _grainbow(f"rainbow for {lasting:.0f}s with pause mode {drone_pause._last_mode} (not hunting)")
                return True
            _frozen_checks = 0
            return False
        frozen, motion = catcher.paused_rainbow(frozen_px=int(getattr(s, "BOMB_GRAINBOW_FROZEN_PX", 150)))
        lasting = catcher.rainbow_lasting()
    except Exception as exc:
        _log(f"[GRAINBOW] check error: {type(exc).__name__}: {exc}", "FULL")
        return False
    # Frozen = paused at once. Snow, a lootbug or falling stars keep a paused
    # floor moving (2026-12-04 20:49, floor 59), so a rainbow that simply
    # stays counts too: cheap floors clear in about 1 s while the drones run.
    persistent = lasting >= GRAINBOW_RAINBOW_S
    _frozen_checks = _frozen_checks + 1 if frozen or persistent else 0
    if _frozen_checks >= 1:   # the workflow re-checks on fresh frames, so one look is enough
        why = f"frozen (motion {motion} px)" if frozen else f"rainbow for {lasting:.0f}s (motion {motion} px)"
        _grainbow(f"rainbow floor {why}")
    return motion is not None   # a rainbow on screen: the star taps wait


def check_once() -> str:
    """One check; returns the status shown on the dashboard."""
    reason = _blocked()
    if reason:
        return reason
    img, before = _frame()
    if img is None:
        return "no screenshot"
    if not floors.on_mine(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)):
        return "not on the mine"
    targets, since = catcher.observe(lambda: _frame()[0], _stop_evt.wait, catcher.STAR,
                                     exclude=catcher.STAR_EXCLUDE, first=(img, before))
    try:
        catcher.log_super_candidates(exclude=catcher.STAR_EXCLUDE)
        catcher.log_rainbow_burst()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        drone_pause.watch(img, lambda: floors._found(gray, floors.EXP_BOMB, floors.BOMB_ROI, 0.85)["found"])
    except Exception as exc:  # a logger must never stop the gold catcher
        _log(f"[STARS] super-star logger error: {type(exc).__name__}: {exc}", "FULL")
    if grainbow_check():
        return "paused rainbow floor: no star taps (a tap ends the pause)"
    if not targets:
        return "watching"
    if _blocked():  # paused or switched off while the frames were taken
        return _blocked()
    settle = float(getattr(s, "STAR_CATCHER_SETTLE_S", 0.6))
    results = [passive_tap(x, y, since, settle_s=settle, jitter=3) for x, y in targets]
    tapped, skipped = results.count("tapped"), results.count("skipped")
    if tapped:
        state.star_catcher_taps = getattr(state, "star_catcher_taps", 0) + tapped
        state.star_catcher_last_tap_ts = time.time()
    if skipped:
        state.star_catcher_skipped = getattr(state, "star_catcher_skipped", 0) + skipped
    _log(f"[CATCH] stars: {tapped} tap(s), {skipped} skipped (other input), "
         f"{len(results) - tapped - skipped} failed at {targets}")
    if tapped:
        return "caught"
    return "skipped (other input)" if skipped else "tap failed"


def _worker():
    _log("[STARS] worker thread started")
    _stop_evt.wait(5.0)
    while not _stop_evt.is_set():
        interval = float(getattr(s, "STAR_CATCHER_INTERVAL_S", 2.0))
        started = time.time()
        try:
            status = check_once()
        except Exception as exc:
            status = f"error: {type(exc).__name__}"
            _log(f"[STARS] check error: {type(exc).__name__}: {exc}", "FULL")
        state.star_catcher_status = status
        state.star_catcher_last_check_ts = time.time()
        # Interval between check starts; an idle (off) worker wakes on toggle.
        wait = max(0.2, interval - (time.time() - started))
        if status == "off":
            wait = 3600.0
        _wake_evt.wait(wait)
        _wake_evt.clear()


def start():
    """Start the background worker (idempotent)."""
    global _thread, _thread_started
    if _thread_started:
        return
    _thread_started = True
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="star-catcher-worker")
    _thread.start()


def toggle() -> bool:
    state.star_catcher_enabled = not getattr(state, "star_catcher_enabled", False)
    _log(f"[STARS] star catcher {'ON' if state.star_catcher_enabled else 'OFF'}")
    _wake_evt.set()
    return state.star_catcher_enabled
