# features/mine_holds.py - background holds on the mine field (deep floors)
"""
Owner 2026-12-05 (settings MINE_HOLDS): on deep floors the drones are slow
or ineffective, and holding the mine field (the range buff widens a hold)
with a resource bomb on auto-fire clears floors fast and pays for pickaxe
upgrades. So while the miner idles on the mine, this worker holds the field
in the background:

  - only on floors past the Grainbow range (BOMB_GRAINBOW_MAX_FLOOR) and from
    the destruct floor (BOMB_DESTRUCT_FLOOR), where the Megabomb strategy
    applies, or (MINE_HOLDS_MIN_FLOOR > 0, owner 2026-12-10) from that floor,
    the Grainbow range then only while Grainbow hunts; never with an unknown
    floor;
  - never while the action lock is held or a workflow waits for it, while
    "Pause after current" is set, or while any frame shows a rainbow floor
    (a tap would end a drone pause);
  - each hold is a passive input (core.tapper.passive_tap): it goes out only
    if no other input was sent since the frame it was aimed from, and it
    never takes the action lock. A feature that wants the game takes the
    lock at once and its first tap waits at most one hold (MINE_HOLDS_MS).

The bomb side is in features/bomb_policy.deep_early(): with MINE_HOLDS on,
a resource bomb replaces Mega / Infinity on those floors while the stock is
at least MINE_HOLDS_BOMB_MIN. The holds go on when the stock is low.
"""
import threading
import time

import cv2

import config.app_state as state
import config.settings as s
from core.file_logger import bot_log

SLOT = "mine_holds_scr"
# Owner 2026-12-10 (measured on floor 63 with drones, Chain and auto-fire paused,
# rocks Exp-marked so hits show HP labels): a hold works a disc centred 140 px
# ABOVE the finger, radius ~375-385 px. The rocks sit on a 3 x 5 diagonal lattice,
# rock (i, j) ~ (215 + 117.5 i, 295 + 61 i + 305 j); the third row runs under the
# bomb panel. Two holds cover all 15 within 360 px (20 px margin): (420, 590)
# works row 1 and B1-B4, (440, 1025) B2-B5 and row 3 (the finger stays just above
# the panel's top bar). The old (450, 480) / (450, 820) worked y ~340 / ~680:
# the top disc lit the HUD and row 3 was mostly missed.
# Owner 2026-12-11 ~20:30: "Pickup radius appears to be sufficient to clear all
# with a single hold" (a larger range since): one hold between the two, its
# disc centred ~(430, 670), the middle of the visible lattice (rows 1-2 and the
# top of row 3). The loop still takes any number of points.
HOLDS = ((430, 810),)
IDLE_S = 2.0                       # wait while blocked
SETTLE_S = 0.6
SUMMARY_EVERY_S = 300.0

_thread = None
_stop_evt = threading.Event()


class _Host:
    def __init__(self):
        self.reason = None        # last blocked reason (logged on change)
        self.holds = 0            # since the last summary
        self.skipped = 0
        self.yields = 0           # times it gave way to another feature
        self.summary_ts = time.time()


def enabled():
    return str(getattr(s, "MINE_HOLDS", "off")).strip().lower() == "on"


def blocked(floor=None):
    """Why no hold may go out now ("" when it may), before any capture."""
    if not enabled():
        return "off"
    if getattr(state, "automation_paused", False):
        return "paused"
    if getattr(state, "emulator_restarting", False):
        return "emulator restarting"
    if not getattr(state, "game_running", False):
        return "game not running"
    if floor is None:
        from features import detect_floor
        floor = detect_floor.known_floor()
    if floor is None:
        return "floor unknown"
    floor = int(floor)
    grainbow_max = int(getattr(s, "BOMB_GRAINBOW_MAX_FLOOR", 30))
    lowest = int(getattr(s, "MINE_HOLDS_MIN_FLOOR", 0) or 0)
    if lowest > 0:
        # Owner 2026-12-10: holds from this floor on (55: the slow floors up to the
        # floor-60 hold); the Grainbow range only matters while Grainbow hunts.
        if floor < lowest:
            return f"floor {floor} above MINE_HOLDS_MIN_FLOOR {lowest}"
        from features import floors
        if floor <= grainbow_max and floors.grainbow_hunting(floor):
            return f"floor {floor} in the Grainbow range (<= {grainbow_max}) while Grainbow hunts"
        return busy()
    if floor <= grainbow_max:
        return f"floor {floor} in the Grainbow range (<= {grainbow_max})"
    destruct = int(getattr(s, "BOMB_DESTRUCT_FLOOR", 60))
    if floor < destruct:
        return f"floor {floor} above the destruct floor {destruct}"
    return busy()


def busy():
    """Another feature has or wants the game, or a rainbow is showing."""
    lock = state.ingame_action_lock
    if lock.locked():
        return "action lock busy"
    if getattr(state, "workflows_waiting", None):
        return "a workflow waits for the lock"
    try:
        from features import catcher
        if catcher.rainbow_lasting() > 0:
            return "rainbow floor"
    except Exception:
        pass
    return ""


def _frame():
    from core.screen_cache import get_screen
    before = time.time()
    img, _w, _h = get_screen(SLOT, max_age=0.0, force=True, color=True)
    return img, before


def _on_mine(img):
    """The mine HUD is up and the frame shows no rainbow floor."""
    from features import catcher, floors
    if img is None:
        return False, "no frame"
    if not floors.on_mine(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)):
        return False, "not on the mine"
    if catcher.rainbow_burst(img)[0]:
        return False, "rainbow floor"
    return True, ""


_YIELDS = ("action lock busy", "a workflow waits for the lock")


def _note(host, reason, log):
    """Log the reason only when it changes (start / stop of the holds)."""
    if reason in _YIELDS:        # giving way to another feature: counted, not logged
        if host.reason == "":
            host.yields += 1
        if host.reason in ("", "yield"):
            host.reason = "yield"
        return
    if not reason and host.reason not in ("", "yield"):
        log("[MINE_HOLDS] holding the mine field")
    elif reason and host.reason in ("", "yield"):
        log(f"[MINE_HOLDS] stopped: {reason}")
    host.reason = reason


def step(host, screen=None, hold=None, log=None, now=None):
    """One frame and up to len(HOLDS) holds. Returns seconds to wait.
    Injectable for tests: screen() -> (img, ts), hold(x, y, since, ms) ->
    "tapped" | "skipped" | "failed"."""
    log = log or (lambda m: bot_log(m, "TXT"))
    now = time.time() if now is None else now
    if now - host.summary_ts >= SUMMARY_EVERY_S:
        if host.holds or host.skipped:
            log(f"[MINE_HOLDS] {host.holds} hold(s), {host.skipped} skipped, gave way "
                f"{host.yields} time(s) in the last {(now - host.summary_ts) / 60:.0f} min")
        host.holds = host.skipped = host.yields = 0
        host.summary_ts = now
    reason = blocked()
    if reason:
        _note(host, reason, log)
        return IDLE_S
    img, ts = (screen or _frame)()
    ok, reason = _on_mine(img)
    if not ok:
        _note(host, reason, log)
        return IDLE_S
    _note(host, "", log)
    ms = int(getattr(s, "MINE_HOLDS_MS", 500))
    if hold is None:
        from core import tapper

        def hold(x, y, since, ms):
            return tapper.passive_tap(x, y, since, SETTLE_S, 4, hold_ms=ms)
    for x, y in HOLDS:
        if busy():          # checked again before every hold: others go first
            break
        result = hold(x, y, ts, ms)
        if result == "tapped":
            host.holds += 1
        else:
            host.skipped += 1
            break
    return 0.05


def _worker():
    bot_log("[MINE_HOLDS] worker started", "TXT")
    host = _Host()
    _stop_evt.wait(5.0)
    while not _stop_evt.is_set():
        try:
            wait = step(host)
        except Exception as exc:
            bot_log(f"[MINE_HOLDS] error: {type(exc).__name__}: {exc}", "FULL")
            wait = IDLE_S
        _stop_evt.wait(wait)


def start():
    """Start the worker (idempotent); it idles while MINE_HOLDS is off."""
    global _thread
    if _thread is not None:
        return
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="mine-holds-worker")
    _thread.start()
