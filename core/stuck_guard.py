# core/stuck_guard.py - click-loop and stuck detection (experiment)
"""Stuck guard, adapted from AzurLaneAutoScript's module/device/device.py
(click_record + GameTooManyClickError, stuck_record + GameStuckError).

Inputs (all cheap, no ADB):
- note_tap: core/tapper.tap reports each sent tap with a name. The name is
  the caller's `name=` argument, a pending name_next() label, a registered
  button coordinate (register_points), or "<scope>@x,y" on a 60 px grid.
  The scope is the innermost `with scope(...)` on this thread (workflows set
  the step type), else the thread name.
- note_frame: core/screen_cache.capture_screen hands every decoded capture;
  only an 18x32 grey signature is kept.
- note_step / note_step_end: features/workflows reports each regular step.
- check_progress: the monitor thread (start()) classifies the newest frame
  from core.frames with features/ui_nav.where every CHECK_S seconds. It also
  logs once per stall when no new frame arrived for 60 s (not during an
  emulator restart), so a hung frame loop is not silent.

Detectors (reason prefix):
- same_target: one name tapped >= STUCK_GUARD_REPEAT_TAPS times within
  STUCK_GUARD_REPEAT_WINDOW_S while the screen did not change: every frame
  after the first tap differs from the last frame before it by less than
  STUCK_GUARD_SAME_DIFF in every signature cell. Without such frames the
  rule does not fire (counted as "unverified").
- click_loop: ALAS's rule on the last 15 counted taps within
  STUCK_GUARD_LOOP_WINDOW_S: one name >= STUCK_GUARD_LOOP_TAPS times, or two
  names >= half of it each.
- step_loop: one workflow step entered >= STUCK_GUARD_STEP_REPEATS times in
  STEP_REPEAT_WINDOW_S; step_abort_loop: one step aborted its workflow
  >= STUCK_GUARD_STEP_FAILS times in STUCK_GUARD_STEP_WINDOW_S.
- no_progress: automation active and neither the mine HUD nor (while a
  feature holds the action lock) a known menu was seen for
  STUCK_GUARD_NO_PROGRESS_MIN minutes.

Taps in EXCLUDED_SCOPES are recorded but never counted: their repeats are
the design (star catcher, Grainbow holds, event collection, farm pulses...).

Response, once per reason per REASON_GAP_S: a "[STUCK]" log line and a
flight recorder incident bundle. STUCK_GUARD_MODE "act" additionally asks the
running workflow to abort at its next step boundary and return to the mine
with ui_nav.back_to_mine (never blind taps); a no_progress without a running
workflow is recovered by the monitor under the action lock.
"""
import collections
import contextlib
import threading
import time

import config.settings as s

REASON_GAP_S = 600.0            # one response per reason per this many seconds
CHECK_S = 15.0                  # monitor period
STEP_REPEAT_WINDOW_S = 60.0     # window of the step_loop rule
LOOP_HISTORY = 15               # ALAS click_record length
FRAME_LEAD_S = 5.0              # a "before" frame may be this much older than the first tap
ABORT_TTL_S = 120.0             # an unconsumed act-mode abort request expires
GRID_PX = 60                    # unnamed taps are keyed on this grid
SIG_W, SIG_H = 18, 32           # frame signature (cells of 50x50 px at 900x1600)

# Scopes whose repeated taps are legitimate. Workflow steps use their step
# type as scope; worker threads without a scope use their thread name.
EXCLUDED_SCOPES = frozenset({
    "star-catcher-worker",      # passive star taps
    "grainbow",                 # workflow step: Golden Rainbow holds and auto-fire toggles
    "event_collect",            # workflow step: holds and path gestures on event slots
    "farm_pulse",               # floors.farm_pulse (also inside exp_autofire / target_upgrade)
    "hold_and_wiggle",          # workflow step: deliberate repeated holds
    "step_repeat",              # taps 2..n of a workflow step's own count/clicks (e.g. tap_xy count=20)
    "buy_rows",                 # workflow step: buying a row up to max_taps_per_row (owner 2026-12-26)
    "arch_crosshairs",          # features/arch_crosshairs.session: one tap per crosshair on
                                # the dig grid, many per minute by design. A cell that keeps
                                # its crosshair is counted and dropped after MAX_CELL_MISSES,
                                # so a press that changes nothing cannot repeat.
    "arch_split",               # features/arch_actions.apply_split: one tap per stat point,
                                # so a 14-point move is 14 taps on one button by design
    "stuck_guard",              # our own recovery taps
})
MODES = ("off", "observe", "act")
# Pages features/ui_nav names and closes; the currencies and stat pages panels
# are pages of their own since 2026-12-18 (they close with their own X).
KNOWN_MENUS = frozenset({"floor_panel", "main_menu", "menu_page", "currency_panel", "stat_pages"})

_local = threading.local()
_known_points = {}              # (x, y) -> name, registered by feature modules


def mode() -> str:
    m = str(getattr(s, "STUCK_GUARD_MODE", "observe")).lower()
    return m if m in MODES else "observe"


def register_points(mapping: dict) -> None:
    """Name fixed button coordinates: {(x, y): name}. Taps at exactly that
    caller coordinate get the name (floors passes positional taps)."""
    for (x, y), name in mapping.items():
        _known_points[(int(x), int(y))] = str(name)


@contextlib.contextmanager
def scope(name: str):
    stack = getattr(_local, "scopes", None)
    if stack is None:
        stack = _local.scopes = []
    stack.append(str(name))
    try:
        yield
    finally:
        stack.pop()


def current_scope() -> str:
    stack = getattr(_local, "scopes", None)
    return stack[-1] if stack else threading.current_thread().name


def name_next(name: str) -> None:
    """Label the next tap of this thread (for helpers whose tap() calls are
    asserted by exact arguments in tests). Expires after 2 s."""
    _local.pending = (time.time(), str(name))


def _take_pending():
    pending = getattr(_local, "pending", None)
    _local.pending = None
    if pending and time.time() - pending[0] <= 2.0:
        return pending[1]
    return None


def tap_name(x, y, name=None, scope_name=None) -> str:
    if name:
        return str(name)
    key = (int(x), int(y))
    if key in _known_points:
        return _known_points[key]
    return f"{scope_name or current_scope()}@{int(x) // GRID_PX * GRID_PX},{int(y) // GRID_PX * GRID_PX}"


def signature(img, roi=None):
    """18x32 grey int16 signature of a frame (grey or BGR), optionally of
    the `roi` (x1, y1, x2, y2) only; None for no frame or an empty ROI."""
    import cv2
    import numpy as np
    if img is None:
        return None
    if roi:
        h, w = img.shape[:2]
        x1, y1 = max(0, int(roi[0])), max(0, int(roi[1]))
        x2, y2 = min(w, int(roi[2])), min(h, int(roi[3]))
        if x1 >= x2 or y1 >= y2:
            return None
        img = img[y1:y2, x1:x2]
    gray = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (SIG_W, SIG_H), interpolation=cv2.INTER_AREA).astype(np.int16)


def _sig_diff(a, b) -> float:
    if a is None or b is None or a.shape != b.shape:
        return float("inf")
    return float(abs(a - b).max())


def signature_diff(a, b) -> float:
    """Largest cell difference of two signatures (inf when not comparable)."""
    return _sig_diff(a, b)


Tap = collections.namedtuple("Tap", "ts name scope workflow x y counted")


class Guard:
    """The detectors, with explicit timestamps (tests and tools/stuck_replay.py
    drive it with synthetic clocks). Methods return the list of
    (reason, detail) pairs that fired after the per-reason rate limit."""

    def __init__(self, settings=None):
        self._s = settings if settings is not None else s
        self.taps = collections.deque(maxlen=600)
        self.frames = collections.deque(maxlen=240)          # (ts, signature)
        self.loop = collections.deque(maxlen=LOOP_HISTORY)   # (ts, name, workflow) of counted taps
        self.steps = collections.deque(maxlen=600)           # (ts, key)
        self.step_fails = collections.deque(maxlen=200)      # (ts, key)
        self.progress_ts = None
        self.last_page = None
        self.last_fired = {}
        self.stats = collections.Counter()                   # raw rule hits, before the rate limit
        self.lock = threading.Lock()

    def _p(self, name, default):
        return getattr(self._s, name, default)

    def _emit(self, reason, detail, now):
        self.stats[reason.split(":", 1)[0]] += 1
        if now - self.last_fired.get(reason, -1e18) < REASON_GAP_S:
            return []
        self.last_fired[reason] = now
        return [(reason, detail)]

    # ---- taps ----
    def note_tap(self, name, scope_name, workflow=None, x=0, y=0, now=None):
        now = time.time() if now is None else now
        counted = scope_name not in EXCLUDED_SCOPES
        with self.lock:
            self.taps.append(Tap(now, name, scope_name, workflow, int(x), int(y), counted))
            if not counted:
                return []
            fired = self._check_loop(name, workflow, now)
            fired += self._check_same_target(name, now)
            return fired

    def _check_loop(self, name, workflow, now):
        self.loop.append((now, name, workflow))
        window = float(self._p("STUCK_GUARD_LOOP_WINDOW_S", 180.0))
        n = int(self._p("STUCK_GUARD_LOOP_TAPS", 12))
        counts = collections.Counter(nm for ts, nm, _ in self.loop if now - ts <= window)
        top = counts.most_common(2)
        if top and top[0][1] >= n:
            self.loop.clear()
            return self._emit(f"click_loop:{top[0][0]}", f"{top[0][1]} of the last {LOOP_HISTORY} taps", now)
        if len(top) == 2 and top[1][1] >= max(1, n // 2):
            self.loop.clear()
            pair = "+".join(sorted((top[0][0], top[1][0])))
            return self._emit(f"click_loop:{pair}",
                              f"{top[0][1]}+{top[1][1]} of the last {LOOP_HISTORY} taps", now)
        return []

    def workflow_done(self, slug):
        """A workflow completed: its taps worked, so they leave the click
        history (ALAS clears click_record once a page is reached). Without
        this, close_menu/main_menu of back-to-back workflows reached 5+5 of
        15 in the 2026-12-04 log."""
        with self.lock:
            kept = [e for e in self.loop if e[2] != slug]
            self.loop.clear()
            self.loop.extend(kept)

    def _check_same_target(self, name, now):
        n = int(self._p("STUCK_GUARD_REPEAT_TAPS", 6))
        window = float(self._p("STUCK_GUARD_REPEAT_WINDOW_S", 60.0))
        hits = [t for t in self.taps if t.counted and t.name == name and now - t.ts <= window]
        if len(hits) < n:
            return []
        first, before_last = hits[0].ts, hits[-2].ts
        frames = [(ts, sig) for ts, sig in self.frames if first - FRAME_LEAD_S <= ts <= now]
        before = [sig for ts, sig in frames if ts < first]
        after = [(ts, sig) for ts, sig in frames if ts > first]
        if not before or len(after) < 2 or after[-1][0] < before_last:
            self.stats["same_target_unverified"] += 1
            return []
        diff = max(_sig_diff(before[-1], sig) for _, sig in after)
        if diff >= float(self._p("STUCK_GUARD_SAME_DIFF", 12.0)):
            return []
        return self._emit(f"same_target:{name}",
                          f"{len(hits)} taps in {now - first:.0f}s, screen unchanged "
                          f"(max cell diff {diff:.0f} over {len(after)} frames)", now)

    # ---- frames ----
    def note_frame(self, sig, now=None):
        if sig is None:
            return
        with self.lock:
            self.frames.append((time.time() if now is None else now, sig))

    # ---- workflow steps ----
    def note_step(self, key, now=None):
        now = time.time() if now is None else now
        n = int(self._p("STUCK_GUARD_STEP_REPEATS", 30))
        with self.lock:
            self.steps.append((now, key))
            count = sum(1 for ts, k in self.steps if k == key and now - ts <= STEP_REPEAT_WINDOW_S)
            if count >= n:
                return self._emit(f"step_loop:{key}", f"entered {count} times in {STEP_REPEAT_WINDOW_S:.0f}s", now)
        return []

    def note_step_end(self, key, ok, now=None):
        if ok:
            return []
        now = time.time() if now is None else now
        n = int(self._p("STUCK_GUARD_STEP_FAILS", 3))
        window = float(self._p("STUCK_GUARD_STEP_WINDOW_S", 900.0))
        with self.lock:
            self.step_fails.append((now, key))
            count = sum(1 for ts, k in self.step_fails if k == key and now - ts <= window)
            if count >= n:
                return self._emit(f"step_abort_loop:{key}", f"aborted its workflow {count} times in "
                                  f"{window / 60:.0f} min", now)
        return []

    # ---- screen progress ----
    def check_progress(self, page, active, lock_held=False, now=None):
        now = time.time() if now is None else now
        with self.lock:
            self.last_page = page
            if not active or self.progress_ts is None:
                self.progress_ts = now
                return []
            if page == "mine" or (page in KNOWN_MENUS and lock_held):
                self.progress_ts = now
                return []
            idle = now - self.progress_ts
            if idle >= float(self._p("STUCK_GUARD_NO_PROGRESS_MIN", 5.0)) * 60.0:
                return self._emit("no_progress", f"no mine HUD for {idle / 60:.1f} min (last page {page})", now)
        return []


# ============================================================
#  Process-wide guard, response and monitor
# ============================================================
_guard = Guard()
_abort = None                   # (ts, reason, workflow slug) in act mode
_abort_lock = threading.Lock()
_thread = None
_stop_evt = threading.Event()
_started = False                # responses (log, bundle, abort) only in a running bot (start())


def guard() -> Guard:
    return _guard


def _log(msg):
    try:
        from core.file_logger import bot_log
        bot_log(msg, "TXT")
    except Exception:
        pass


_run = None                     # top-level workflow slug of the current run (run_started/run_ended)


def current_run():
    """Top-level workflow slug of the run in progress, or None. Nested
    call_workflow runs belong to it: taps, steps and abort requests are all
    keyed on this slug."""
    return _run


def _respond(fired, workflow=None):
    global _abort
    if not _started:
        return
    m = mode()
    for reason, detail in fired:
        _log(f"[STUCK] {reason}: {detail} (mode {m}{f', workflow {workflow}' if workflow else ''})")
        try:
            from core import flight_recorder
            # Always an automatic bundle (own quota, rate limits): never evicts manual bundles.
            path = flight_recorder.dump_incident(f"stuck_{reason}", detail, auto=True)
            if path:
                _log(f"[STUCK] incident bundle -> {path}")
        except Exception:
            pass
        if m == "act":
            if workflow:
                with _abort_lock:
                    _abort = (time.time(), reason, workflow)
            elif not reason.startswith("no_progress"):
                _log(f"[STUCK] act: {reason} came from outside a workflow; observing only")


def note_tap(x, y, name=None):
    """core/tapper.tap after a sent tap. Never raises."""
    if mode() == "off":
        return
    try:
        sc = current_scope()
        nm = tap_name(x, y, name or _take_pending(), sc)
        wf = _run if threading.current_thread().name == "workflows-worker" else None
        fired = _guard.note_tap(nm, sc, wf, x, y)
        if fired:
            _respond(fired, wf)
    except Exception:
        pass


def note_frame(img):
    """core/screen_cache.capture_screen after a validated decode."""
    if mode() == "off":
        return
    try:
        _guard.note_frame(signature(img))
    except Exception:
        pass


def note_step(slug, key, stype):
    if mode() == "off":
        return
    try:
        fired = _guard.note_step(f"{slug}/{key}:{stype}")
        if fired:
            _respond(fired, _run or slug)
    except Exception:
        pass


def note_step_end(slug, key, stype, ok):
    if mode() == "off" or ok:
        return
    try:
        fired = _guard.note_step_end(f"{slug}/{key}:{stype}", ok)
        if fired:
            _respond(fired, _run or slug)
    except Exception:
        pass


def run_started(slug):
    """features/workflows when a top-level run starts (not for nested
    call_workflow runs)."""
    global _run
    _run = slug


def run_ended(slug, result):
    """features/workflows at every end of a top-level run, whatever the
    result: an act-mode abort request for it is dropped (that run is over);
    a run that completed "ok" also takes its taps out of the click history."""
    global _abort, _run
    if result == "ok" and mode() != "off":
        _guard.workflow_done(slug)
    with _abort_lock:
        if _abort is not None and _abort[2] == slug:
            _abort = None
    if _run == slug:
        _run = None


def take_abort(slug=None):
    """Workflows, before each step (nested ones too): the act-mode reason
    to abort the current top-level run (consumed), or None. `slug` defaults
    to current_run()."""
    global _abort
    if _abort is None:
        return None
    slug = _run if slug is None else slug
    with _abort_lock:
        if _abort is None:
            return None
        ts, reason, wf = _abort
        if time.time() - ts > ABORT_TTL_S:
            _abort = None
            return None
        if wf != slug:
            return None
        _abort = None
        return reason


def recover(screen, tap, sleep, log=None):
    """Return to the mine with ui_nav.back_to_mine; our taps are excluded."""
    from features import ui_nav
    with scope("stuck_guard"):
        page = ui_nav.back_to_mine(screen, tap, sleep, log=log)
    _log(f"[STUCK] recovery ended on {page}")
    return page


NO_FRAME_WARN_S = 60.0
_no_frame_warned = False


def _automation_active(state) -> bool:
    return bool(getattr(state, "game_running", False)
                and not getattr(state, "automation_paused", False)
                and not getattr(state, "emulator_restarting", False))


def _monitor_once():
    global _no_frame_warned
    import config.app_state as state
    from core import screen_cache
    from core import frames
    from features import ui_nav
    if getattr(state, "emulator_restarting", False):
        _no_frame_warned = False          # no captures during a restart: expected
    else:
        age = frames.age()
        if age >= NO_FRAME_WARN_S:
            if not _no_frame_warned:
                _log(f"[STUCK] no new frame for {NO_FRAME_WARN_S:.0f} s "
                     f"(newest frame {age:.0f} s old; frame loop hung?)")
                _no_frame_warned = True
        else:
            _no_frame_warned = False
    active = _automation_active(state)
    page = None
    if active:
        frame = frames.latest(max_age=CHECK_S * 2)
        img = frame.img if frame is not None else None
        page = ui_nav.where(img)
    lock = state.ingame_action_lock
    fired = _guard.check_progress(page, active, lock.locked())
    if not fired:
        return
    wf = _run or getattr(state, "workflows_running", None)
    _respond(fired, wf)
    if mode() != "act" or wf or getattr(state, "automation_paused", False):
        return
    if not lock.acquire(blocking=False):
        _log("[STUCK] act: action lock busy, recovery postponed")
        return
    try:
        from core.tapper import tap
        recover(lambda: screen_cache.get_screen("stuck_scr", max_age=0.0, force=True)[0],
                lambda x, y: tap(int(x), int(y), jitter=3, name="stuck_guard:back"), time.sleep)
    finally:
        lock.release()


def _worker():
    while not _stop_evt.wait(CHECK_S):
        if mode() == "off":
            continue
        try:
            _monitor_once()
        except Exception as exc:
            _log(f"[STUCK] monitor error: {type(exc).__name__}: {exc}")


def start():
    global _thread, _started
    if _thread is not None and _thread.is_alive():
        return
    _started = True
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="stuck-guard-worker")
    _thread.start()
    _log(f"[STUCK] guard on (mode {mode()}): same target {getattr(s, 'STUCK_GUARD_REPEAT_TAPS', 6)} taps/"
         f"{getattr(s, 'STUCK_GUARD_REPEAT_WINDOW_S', 60.0):.0f}s, click loop "
         f"{getattr(s, 'STUCK_GUARD_LOOP_TAPS', 12)}/{LOOP_HISTORY}, no progress "
         f"{getattr(s, 'STUCK_GUARD_NO_PROGRESS_MIN', 5.0):.0f} min")
