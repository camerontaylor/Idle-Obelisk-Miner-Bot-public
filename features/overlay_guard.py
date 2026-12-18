# features/overlay_guard.py - clear a window left over the game, or say so
"""
Owner 2026-12-12 ("add hardening"), after the 2026-12-11 23:20 stall: a
Freebies scroll opened a Google Play purchase, Play answered with an error
sheet ("Something went wrong on our end ... Got it"), the sheet hid the
running check, and every feature skipped "game not running" for 35 min until
someone cleared it by hand.

While the game has been "not running" (core.game_state) for STALL_S, every
CHECK_S this worker looks at a fresh frame and, holding the action lock (not
waited for):

  foreign window  another app has the focus (`dumpsys window` mCurrentFocus
                is not EMULATOR_GAME_PACKAGE, e.g. com.android.vending's
                billing sheet; automator note 2026-12-12), or, when the focus
                cannot be read, an Android sheet (the bottom of the screen
                mostly near-white: 0.80 on the Play error sheet, <= 0.02 on
                every game frame in tests/data incl. snow floors)
                -> the Android Back key, once per stall (MAX_BACKS). Back only
                ever cancels or dismisses (a purchase sheet is cancelled,
                never confirmed); nothing inside such a window is tapped, and
                Back is never sent while the game itself has the focus.
  game menu     a menu page, the main menu or the floor panel left open
                -> features.ui_nav.back_to_mine (taps known close buttons only)
  anything else no input. After ESCALATE_S of stall: one "[OVERLAY] stalled"
                line and an incident bundle (temp/incidents) for the watcher.

Off with setting OVERLAY_GUARD; idle while paused or the emulator restarts.
"""
import threading
import time

import config.app_state as state
import config.settings as s
from core.file_logger import bot_log

SLOT = "overlay_scr"
CHECK_S = 10.0
STALL_S = 60.0           # "not running" this long before the guard looks
ESCALATE_S = 300.0       # then report it once
MAX_BACKS = 1            # Back key presses per stall (one safe attempt, then report)
MAX_CLOSES = 3           # back_to_mine attempts per stall
SHEET_ROWS = (1100, 1600)
SHEET_WHITE = 235        # min channel of a "near-white" pixel
SHEET_FRAC = 0.5
MENU_PAGES = ("menu_page", "main_menu", "floor_panel", "currency_panel", "stat_pages")

_thread = None
_stop_evt = threading.Event()


class _Host:
    def __init__(self):
        self.reset()

    def reset(self):
        self.since = None         # first check that saw the game not running
        self.backs = 0
        self.closes = 0
        self.escalated = False
        self.last_kind = None


def enabled():
    return str(getattr(s, "OVERLAY_GUARD", "on")).strip().lower() == "on"


def white_fraction(img):
    if img is None or getattr(img, "ndim", 0) != 3 or img.shape[0] < SHEET_ROWS[1]:
        return 0.0
    band = img[SHEET_ROWS[0]:SHEET_ROWS[1]]
    return float((band.min(axis=2) >= SHEET_WHITE).mean())


def focus_package(text):
    """Package of the focused window in `dumpsys window` output, or None."""
    import re
    m = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([\w.]+)/", text or "")
    return m.group(1) if m else None


def classify(img):
    """"system_sheet", a features.ui_nav page name ("mine", "menu_page",
    "main_menu", "floor_panel", "currency_panel", "stat_pages", "unknown") or
    "no screenshot"."""
    if img is None:
        return "no screenshot"
    if white_fraction(img) >= SHEET_FRAC:
        return "system_sheet"
    from features import ui_nav
    return ui_nav.where(img)


def _default_io():
    from core import tapper
    from core.game_state import is_game_running
    from core.screen_cache import get_screen

    def screen():
        img, _w, _h = get_screen(SLOT, max_age=0.0, force=True, color=True)
        return img

    def back():
        tapper.send_input("keyevent", "4")       # KEYCODE_BACK

    def focus():
        try:
            from core.adb_helper import adb
            out = adb("shell", "dumpsys window | grep -E 'mCurrentFocus'")
            return focus_package(out if isinstance(out, str) else out.decode("utf-8", "replace"))
        except Exception:
            return None

    def close_menus(log):
        from features import ui_nav
        return ui_nav.back_to_mine(screen, lambda x, y: tapper.tap(x, y, name="overlay close"),
                                   time.sleep, log, max_steps=3)

    def incident(reason, detail):
        from core import flight_recorder
        flight_recorder.dump_incident(reason, detail, auto=True)

    def save(img, kind):
        try:
            import cv2
            folder = s.TEMP_DIR / "overlay"
            folder.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(folder / f"{time.strftime('%Y%m%d_%H%M%S')}_{kind}.png"), img)
        except Exception:
            pass

    return {"running": lambda: is_game_running(), "screen": screen, "back": back, "focus": focus,
            "close_menus": close_menus, "incident": incident, "save": save, "sleep": _stop_evt.wait}


def step(host, io=None, log=None, now=None):
    """One check. Returns seconds to wait."""
    log = log or (lambda m: bot_log(m, "FULL"))
    io = io or _default_io()
    now = time.time() if now is None else now
    if not enabled() or getattr(state, "automation_paused", False) \
            or getattr(state, "emulator_restarting", False):
        host.reset()
        return CHECK_S
    if io["running"]():
        if host.since is not None and host.last_kind is not None:
            log(f"[OVERLAY] game visible again after {(now - host.since) / 60:.1f} min")
        host.reset()
        return CHECK_S
    if host.since is None:
        host.since = now
    stalled = now - host.since
    if stalled < STALL_S:
        return CHECK_S
    img = io["screen"]()
    kind, pkg = _kind(img, io)
    if kind != host.last_kind:
        log(f"[OVERLAY] game not running for {stalled:.0f}s; screen: {kind}"
            + (f", focus {pkg}" if pkg else ", focus unknown")
            + (f" (white sheet {white_fraction(img):.0%})" if white_fraction(img) >= SHEET_FRAC else ""))
        if img is not None:
            io["save"](img, kind)
    host.last_kind = kind
    acted = False
    if kind == "foreign_window" and host.backs < MAX_BACKS:
        acted = _with_lock(lambda: _back(host, io, log))
    elif kind in MENU_PAGES and host.closes < MAX_CLOSES:
        acted = _with_lock(lambda: _close(host, io, log))
    if acted:
        return 2.0
    if stalled >= ESCALATE_S and not host.escalated:
        host.escalated = True
        detail = (f"game not running for {stalled / 60:.0f} min on screen '{kind}' "
                  f"({host.backs} Back key(s), {host.closes} close attempt(s)); not touching it")
        log(f"[OVERLAY] stalled: {detail}")
        try:
            io["incident"]("overlay_stall", detail)
        except Exception:
            pass
    return CHECK_S


def _game_package():
    return str(getattr(s, "EMULATOR_GAME_PACKAGE", "com.checkbox.minershminer"))


def _kind(img, io):
    """(kind, focused package). The focused window decides whether Back may
    be sent: never while the game has the focus; the white sheet only stands
    in when the focus cannot be read."""
    pkg = io.get("focus", lambda: None)()
    frame = classify(img)
    if pkg and pkg != _game_package():
        return "foreign_window", pkg
    if pkg is None and frame == "system_sheet":
        return "foreign_window", pkg
    if frame == "system_sheet":         # white, but the game has the focus: no Back
        return "unknown", pkg
    return frame, pkg


def _with_lock(fn):
    lock = state.ingame_action_lock
    if lock.locked() or getattr(state, "workflows_waiting", None) or not lock.acquire(blocking=False):
        return False
    try:
        fn()
        return True
    finally:
        lock.release()


def _back(host, io, log):
    host.backs += 1
    log(f"[OVERLAY] another window over the game -> Back key ({host.backs}/{MAX_BACKS}; never a tap inside it)")
    io["back"]()
    io["sleep"](2.0)
    after, _pkg = _kind(io["screen"](), io)
    if after in MENU_PAGES:            # e.g. the Store under the Play sheet
        _close(host, io, log)
    else:
        log(f"[OVERLAY] after Back: {after}")


def _close(host, io, log):
    host.closes += 1
    page = io["close_menus"](log)
    log(f"[OVERLAY] closed menus -> {page}")


def _worker():
    bot_log("[OVERLAY] guard started", "TXT")
    host = _Host()
    _stop_evt.wait(15.0)
    while not _stop_evt.is_set():
        try:
            wait = step(host)
        except Exception as exc:
            bot_log(f"[OVERLAY] error: {type(exc).__name__}: {exc}", "FULL")
            wait = CHECK_S
        _stop_evt.wait(wait)


def start():
    """Start the worker (idempotent); it idles while OVERLAY_GUARD is off."""
    global _thread
    if _thread is not None:
        return
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="overlay-guard-worker")
    _thread.start()
