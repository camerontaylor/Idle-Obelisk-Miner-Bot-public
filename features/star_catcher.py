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
show the screen) and never overlaps another touch; when all taps of a check
were dropped that way, it looks once more with fresh frames after one settle
period (_retry_after_skip). catcher.STAR_EXCLUDE keeps
the aim away from the HUD buttons that reach into the mine field.

Stops checking while "Pause after current" is set or the emulator restarts.

STAR_STREAM_MODE (experiment, features/star_stream.py): "shadow" runs the
rolling tracker beside this worker and journals this worker's detections for
comparison; "on" replaces this worker's bursts with the stream.
"""
import threading
import time

import cv2

import config.app_state as state
import config.settings as s
from core.file_logger import bot_log
from core.screen_cache import get_screen
from core.tapper import passive_tap
from features import catcher, drone_pause, floors, watchers

_SLOT = "star_scr"
_thread = None
_thread_started = False
_stop_evt = threading.Event()
_wake_evt = threading.Event()


def _log(msg: str, level: str = "TXT"):
    bot_log(msg, level)


def _stream_mode() -> str:
    return str(getattr(s, "STAR_STREAM_MODE", "off"))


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


def _grainbow(reason, force=False):
    """Queue the Grainbow workflow (one Transmuter + one Plenty) at most
    every GRAINBOW_EVERY_S (`force`: the star stream, once per confirmed
    rainbow, skips that limit); the workflow waits for the action lock.
    Returns True when the run is queued (or already pending)."""
    global _grainbow_ts
    if not force and time.time() - _grainbow_ts < GRAINBOW_EVERY_S:
        return False
    _grainbow_ts = time.time()
    from features import workflows
    queued = workflows.queue_run("grainbow_fire", priority="urgent", expires_s=60, source=f"stars worker: {reason}")
    _log(f"[GRAINBOW] {reason} -> fire Transmuter + Plenty ({'queued' if queued else 'not queued'})")
    return bool(queued)


def grainbow_detect(_img=None, _gray=None, _now=None):
    """Owner 2026-12-04: react to the pause, not to the floor. While a drone
    pause mode is set, a check whose frames are all rainbow is a hit (the
    reason text); None otherwise. Detection only: the watcher's act queues
    the Grainbow run (destroying the ores of a paused floor is never
    unwanted; the run re-checks on fresh frames). Raises on a read error."""
    global _frozen_checks
    if _stream_mode() == "on":   # the star stream confirms rainbows itself (and holds the lock)
        return None
    if drone_pause._last_mode in (None, "off"):
        _frozen_checks = 0
        return None
    frozen, motion = catcher.paused_rainbow(frozen_px=int(getattr(s, "BOMB_GRAINBOW_FROZEN_PX", 150)))
    lasting = catcher.rainbow_lasting()
    if motion is None:   # no rainbow in the last frames
        _frozen_checks = 0
        return None
    # Owner 2026-12-04 22:25: with a pause mode set, a rainbow in every frame
    # of a check is reason enough - act at once (was: frozen, or 4 s).
    _frozen_checks += 1
    why = f"frozen (motion {motion} px)" if frozen else f"rainbow, motion {motion} px, {lasting:.0f}s"
    return f"rainbow floor {why}, pause mode {drone_pause._last_mode}"


def grainbow_check() -> bool:
    """grainbow_detect plus the Grainbow queue in one call. True while such a
    rainbow shows (the star taps then wait: any tap on the mine ends the
    pause before the marks)."""
    try:
        reason = grainbow_detect()
    except Exception as exc:
        _log(f"[GRAINBOW] check error: {type(exc).__name__}: {exc}", "FULL")
        return False
    if reason is None:
        return False
    _grainbow(reason)
    return True


def _drone_pause_detect(img, gray, _now):
    """drone_pause.watch on the tick frame; a hit is a mode change."""
    before = drone_pause._last_mode
    mode = drone_pause.watch(img, lambda: floors._found(gray, floors.EXP_BOMB, floors.BOMB_ROI, 0.85)["found"])
    return f"mode {mode}" if mode is not None and mode != before else None


# The checks that used to be piggybacked on check_once, now watchers on the
# same frame and in the same order: the three super-star/rainbow/drone-pause
# loggers (one error text, as before), then the Grainbow check.
_LOGGER_ERROR = "[STARS] super-star logger error"
_watchers_registered = False


def register_watchers():
    """Register this worker's watchers (idempotent)."""
    global _watchers_registered
    if _watchers_registered:
        return
    _watchers_registered = True
    W = watchers.Watcher
    watchers.register(W("super_star_log", lambda _i, _g, _n: catcher.log_super_candidates(exclude=catcher.STAR_EXCLUDE),
                        error_log=_LOGGER_ERROR))
    watchers.register(W("rainbow_burst_log", lambda _i, _g, _n: catcher.log_rainbow_burst(),
                        error_log=_LOGGER_ERROR))
    watchers.register(W("drone_pause", _drone_pause_detect, error_log=_LOGGER_ERROR))
    # Act: _grainbow rate-limits to GRAINBOW_EVERY_S and logs the queue result.
    watchers.register(W("grainbow", grainbow_detect, act=lambda reason: _grainbow(reason),
                        error_log="[GRAINBOW] check error"))
    # Owner 2026-12-10: leave the star floor as soon as the star buff ends
    # (the floor manager alone noticed it 1-2 min late).
    watchers.register(W("star_buff_end", floors.star_buff_end_detect,
                        trigger="floor_manager", priority="urgent", expires_s=60.0, cooldown_s=30.0,
                        fast=True, error_log="[FLOORS] star buff watcher error"))
    # Owner 2026-12-09: yellow dot on the menu button = challenge ready -> claim it.
    from features import challenges
    challenges.register_watcher()
    from features import buff_zone
    buff_zone.register_watchers()
    from features import detect_level
    detect_level.register_watcher()
    # Resource income log (owner 2026-12-11): the collected-resources panel, read only.
    from features import resource_panel
    resource_panel.register_watcher()


def check_once() -> str:
    """One check; returns the status shown on the dashboard."""
    reason = _blocked()
    if reason:
        return reason
    img, before = _frame()
    if img is None:
        return "no screenshot"
    register_watchers()
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if not floors.on_mine(gray):
        watchers.tick(img, gray, on_mine=False)
        return "not on the mine"
    from features import buff_zone
    if buff_zone.skip_stars():
        # Owner 2026-12-18: the Starburst drone buff catches stars itself.
        hits = watchers.tick(img, gray, on_mine=True)
        return "rainbow floor: Grainbow queued" if hits.get("grainbow") else "Starburst buff: stars skipped"
    targets, since = catcher.observe(lambda: _frame()[0], _stop_evt.wait, catcher.STAR,
                                     exclude=catcher.STAR_EXCLUDE, first=(img, before))
    # The watchers read the observed frames (catcher._last) and this first
    # frame. Owner 2026-12-04 22:40: star taps go out on rainbow floors too;
    # they do not disturb the Grainbow run.
    hits = watchers.tick(img, gray, on_mine=True)
    rainbow = bool(hits.get("grainbow"))
    shadow = _stream_mode() == "shadow"
    if shadow and rainbow:
        _shadow("record_burst_grainbow", hits["grainbow"])
    if not targets:
        return "rainbow floor: Grainbow queued" if rainbow else "watching"
    if _blocked():  # paused or switched off while the frames were taken
        return _blocked()
    settle = float(getattr(s, "STAR_CATCHER_SETTLE_S", 0.6))
    if shadow:   # journal this burst before a retry replaces catcher._last
        _shadow("record_burst", "detected")
    tapped, skipped = _tap(targets, since, settle)
    if skipped and not tapped:
        tapped, skipped = _retry_after_skip(settle)
    if tapped:
        return "caught"
    return "skipped (other input)" if skipped else "tap failed"


def _shadow(name, arg):
    """Call a star_stream journal function; a journal error never stops a check."""
    try:
        from features import star_stream
        getattr(star_stream, name)(arg)
    except Exception as exc:
        _log(f"[SHADOW] journal error: {type(exc).__name__}: {exc}", "FULL")


def _tap(targets, since, settle):
    """Passive taps on targets aimed from frames taken since `since`;
    returns (tapped, skipped) and keeps the dashboard counters."""
    results = [passive_tap(x, y, since, settle_s=settle, jitter=3) for x, y in targets]
    tapped, skipped = results.count("tapped"), results.count("skipped")
    if tapped:
        state.star_catcher_taps = getattr(state, "star_catcher_taps", 0) + tapped
        state.star_catcher_last_tap_ts = time.time()
    if skipped:
        state.star_catcher_skipped = getattr(state, "star_catcher_skipped", 0) + skipped
    _log(f"[CATCH] stars: {tapped} tap(s), {skipped} skipped (other input), "
         f"{len(results) - tapped - skipped} failed at {targets}")
    return tapped, skipped


def _retry_after_skip(settle):
    """2026-12-04: about one star tap in six was skipped because a workflow
    sent input during or just before the frames; the star is still on
    screen for seconds. Wait one settle period and look again with three new
    frames (never re-use the stale aim); passive_tap applies the same settle
    rule to them. Returns (tapped, skipped); (0, 1) when it cannot look."""
    if _stop_evt.wait(settle) or _blocked():
        return 0, 1
    img, before = _frame()
    if img is None or not floors.on_mine(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)):
        return 0, 1
    targets, since = catcher.observe(lambda: _frame()[0], _stop_evt.wait, catcher.STAR,
                                     exclude=catcher.STAR_EXCLUDE, first=(img, before))
    if not targets or _blocked():
        return 0, 1
    _log("[CATCH] stars: retry after a skipped tap")
    return _tap(targets, since, settle)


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
    mode = _stream_mode()
    if mode in ("shadow", "on"):
        from features import star_stream
        star_stream.start(live=(mode == "on"))
    if mode == "on":
        _log("[STARS] STAR_STREAM_MODE on: the star stream replaces the burst worker")
        return
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="star-catcher-worker")
    _thread.start()


def toggle() -> bool:
    state.star_catcher_enabled = not getattr(state, "star_catcher_enabled", False)
    _log(f"[STARS] star catcher {'ON' if state.star_catcher_enabled else 'OFF'}")
    _wake_evt.set()
    return state.star_catcher_enabled
