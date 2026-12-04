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


GRAINBOW_EVERY_S = 5.0    # a rainbow floor can respawn rainbow sets (22:00 floor 27): about one run apart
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
    """Owner 2026-12-04: react to the pause, not to the floor. While a drone
    pause mode is set, a check whose frames are all rainbow queues the
    Grainbow run at once (destroying the ores of a paused floor is never
    unwanted; the run re-checks on fresh frames). True while such a rainbow
    shows (the star taps then wait: any tap on the mine ends the pause
    before the marks)."""
    global _frozen_checks
    try:
        if drone_pause._last_mode in (None, "off"):
            _frozen_checks = 0
            return False
        frozen, motion = catcher.paused_rainbow(frozen_px=int(getattr(s, "BOMB_GRAINBOW_FROZEN_PX", 150)))
        lasting = catcher.rainbow_lasting()
    except Exception as exc:
        _log(f"[GRAINBOW] check error: {type(exc).__name__}: {exc}", "FULL")
        return False
    if motion is None:   # no rainbow in the last frames
        _frozen_checks = 0
        return False
    # Owner 2026-12-04 22:25: with a pause mode set, a rainbow in every frame
    # of a check is reason enough - act at once (was: frozen, or 4 s).
    _frozen_checks += 1
    why = f"frozen (motion {motion} px)" if frozen else f"rainbow, motion {motion} px, {lasting:.0f}s"
    _grainbow(f"rainbow floor {why}, pause mode {drone_pause._last_mode}")
    return True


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
    # Owner 2026-12-04 22:40: star taps go out on rainbow floors too; they
    # do not disturb the Grainbow run.
    rainbow = grainbow_check()
    if not targets:
        return "rainbow floor: Grainbow queued" if rainbow else "watching"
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
