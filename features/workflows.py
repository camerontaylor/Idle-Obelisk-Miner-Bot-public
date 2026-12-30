# features/workflows.py - Workflow scheduler
"""
Central scheduler for user-defined workflows.

A workflow is a sequence of steps (taps, swipes, template clicks, waits).
Definitions live in config.config_workflows.WORKFLOWS; users edit them via
the WebUI workflow editor (saved to config/user_workflows.json).

Scheduling rules:
    - A workflow's `triggers` list names watchers and at most one timer
      (`every_s`, +/- `variance_pct`); an empty list means only on demand.
    - Each workflow's Auto switch controls its triggers. Turning a running
      workflow off cancels it; a direct feature queue_run / Run click still
      starts it.
    - Multiple WFs due at the same time run sequentially (FIFO by next_due).
    - A scheduled WF runs its checks WITHOUT `state.ingame_action_lock` and
      takes it at its first input (owner 2026-12-13: "change the workflow
      engine to lock at first tap"; core.tapper's lock hook). From then on
      it holds the lock for the rest of the run - other workflows
      wait until the WF is fully done, including between
      steps and across nested call_workflow. A run that sends no input never
      takes the lock. If the lock is busy at that first input, or already
      when the WF wants to start, the WF retries after
      WORKFLOWS_BUSY_RETRY_S seconds; if another input went out since the
      run started (its checks may have seen an old screen), the run starts
      over under the lock it now holds. Manual runs and ignore_action_lock
      keep their old behaviour (held from the start / never taken). The lock
      reserved for a workflow went with Grainbow (PR 1 of
      docs/COMBO_ROWS_PLAN.md).
    - Manual trigger ("Run" button) is queued like a triggered run when
      another workflow runs or a feature holds the lock, and is retried
      until MANUAL_EXPIRES_S of unpaused time; it keeps manual semantics
      (takes the action lock at its start and runs whatever the Auto toggle
      says). Only an unknown slug rejects it (toast).
"""
import contextlib
import math
import os
import random
import re
import threading
import time
from dataclasses import dataclass
from functools import wraps
from pathlib import Path

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
import config.config_workflows as cfg_wf

from core.file_logger import bot_log
from core.screen_cache import get_screen
from core.vision import find_template
from core.rotation_cache import find_template_rotating
from core.tapper import tap
from core import stuck_guard
from core.scroll import scroll
from core.poll import poll_frames
from core.game_state import is_game_running

from features import prestige_gate


_thread = None
_thread_started = False
_stop_evt = threading.Event()
_wake_evt = threading.Event()
_cancel_evt = threading.Event()       # set when the running top-level workflow is switched off

# Trigger queue (docs/WATCHERS_PROPOSAL.md, stage 1): runs queued by features
# (queue_run) or by a trigger_workflow step, and manual "Run" clicks (manual
# entries, 2026-12-21). A queued run stays queued until it runs: it is retried
# after WORKFLOWS_BUSY_RETRY_S while the action lock is busy and after
# TRIGGER_NO_GAME_RETRY_S while the game is not running, and it expires after
# `expires_s` of unpaused time (2026-12-03: eight of nine Founders ->
# bomb_spend_cherry follow-ups were dropped because Founders still held the
# lock when it queued them). A manual click used to be rejected while any
# workflow ran and lost when a feature held the lock; it now enters the same
# queue with `manual`: it keeps manual semantics (takes the lock at its start,
# runs regardless of the workflow's Auto switch) and expires after
# MANUAL_EXPIRES_S. At most one pending run per target.
_triggers = {}                         # slug -> entry, see _new_trigger
TRIGGER_EXPIRES_S = 600.0
MANUAL_EXPIRES_S = 600.0               # dashboard click: 10 min of unpaused time
MANUAL_SOURCE = "dashboard"
TRIGGER_NO_GAME_RETRY_S = 30.0
_trigger_times = {}                    # slug -> queue times of the last hour (runaway check)
_pause_clock = {"since": None, "total": 0.0}   # "Pause after current" time, stops trigger expiry
_urgent_listed = set()                 # urgent triggers currently listed in workflows_waiting
_manual_listed = set()                 # queued manual clicks currently listed in workflows_waiting
_busy_listed = set()                   # normal triggers listed in workflows_waiting after a busy attempt
_manual_lock = threading.Lock()
_reload_evt = threading.Event()
_call_stack = []                      # active call_workflow chain (recursion guard)
_run_top = [None]                     # slug of the running top-level workflow (its call chain is _call_stack)
_queue_executing = [None]             # queue slug currently inside _run_workflow (not merely reserved)
_defer_until = 0.0                    # set by a 'defer' step; applied to the top-level WF's next run
_numbers = {}                         # read_number values of the current top-level run (key -> int)
_run_hits = []                        # what the check steps of the current top-level run found to do
_run_decided_hit = [False]            # a step in the run recorded its own hit decision
_run_input = threading.local()        # active: a queue run on this thread; sent: it sent an input
_step_runs = {}                       # id(step) -> executions in the current top-level run (max_times)
_run_yield = [None]                   # yield_urgent: the urgent trigger(s) the top-level run gave way to
_run_abort = [False]                  # stuck guard / fail_wf: end the top-level run even through
                                      # steps with on_error "continue" (also across call_workflow)
_last_click_template_missed = False   # per-step flag: True when click_template
                                      # didn't find its template (even if optional
                                      # saved the step from failing). Consumed by
                                      # the 'if' last_step_ok evaluator.


# ============================================================
#  Logging helpers (per-WF override falls back to global)
# ============================================================


def _with_state_lock(function):
    @wraps(function)
    def locked(*args, **kwargs):
        with state.workflows_lock:
            return function(*args, **kwargs)
    return locked

def _wf_level(wf: dict, key: str, fallback_attr: str) -> str:
    val = wf.get(key) if isinstance(wf, dict) else None
    if val:
        return val
    return getattr(s, fallback_attr, "FULL")


def _log(msg: str, wf: dict = None):
    bot_log(msg, _wf_level(wf or {}, "log_level", "WORKFLOWS_LOG_LEVEL"))


def _log_step(msg: str, wf: dict = None):
    bot_log(msg, _wf_level(wf or {}, "log_level_step", "WORKFLOWS_LOG_LEVEL"))


def _log_busy(msg: str, wf: dict = None):
    bot_log(msg, _wf_level(wf or {}, "log_level_busy", "WORKFLOWS_LOG_LEVEL"))


# ============================================================
#  Toast helper (lazy import to avoid circular deps)
# ============================================================

def _push_toast(msg: str, error: bool = False):
    try:
        from web.app import push_toast
        push_toast(msg, error=error)
    except Exception:
        pass


# ============================================================
#  Step executors
# ============================================================

def _wf_count(step: dict) -> tuple:
    """Return (count, interval_s) for dumb-repeat steps (tap_roi/tap_xy/swipe)."""
    _cnt = step.get("count")
    count = max(1, int(_cnt) if _cnt not in (None, "") else 1)
    _ci = step.get("count_interval_s")
    interval = max(0.0, float(_ci) if _ci not in (None, "") else 0.2)
    return count, interval


def _step_tap(i, x, y, **kwargs) -> bool:
    """Tap number `i` of a step's declared count/clicks. Only the first one
    counts for the stuck guard: the repeats are the step's design (scope
    "step_repeat", core/stuck_guard.EXCLUDED_SCOPES)."""
    if i == 0:
        return tap(x, y, **kwargs)
    with stuck_guard.scope("step_repeat"):
        return tap(x, y, **kwargs)


def _step_tap_roi(step: dict, wf: dict) -> bool:
    roi = step.get("roi") or [0, 0, 0, 0]
    x1, y1, x2, y2 = int(roi[0]), int(roi[1]), int(roi[2]), int(roi[3])
    if x2 <= x1 or y2 <= y1:
        _log_step(f"[WF] tap_roi invalid ROI {roi}", wf)
        return False
    j = int(step.get("jitter", getattr(s, "WORKFLOWS_TAP_JITTER_PX", 4)))
    count, interval = _wf_count(step)
    cnote = f" count={count} interval={interval}s" if count > 1 else ""
    for i in range(count):
        if i > 0:
            _interruptible_sleep(interval)
            if _cancel_evt.is_set() or _stop_evt.is_set():
                return False
        cx = random.randint(x1, x2)
        cy = random.randint(y1, y2)
        _log_step(f"[WF] tap_roi roi=({x1},{y1},{x2},{y2}) -> ({cx},{cy}) jitter=+/-{j}px{cnote if i == 0 else ''}", wf)
        if not _step_tap(i, cx, cy, jitter=j, name=f"tap_roi({x1},{y1},{x2},{y2})"):
            _log_step("[WF] tap_roi tap failed", wf)
            return False
    _settle_after(step, wf)
    return True


def _step_tap_while_lit(step: dict, wf: dict) -> bool:
    """Tap a Buy button at (x, y) only while a fresh frame shows it lit (bright
    red, features.targets.buy_lit), at most `count` taps; stops at the first
    dark (unaffordable) look. Owner 2026-12-12: the Upgrade Pickaxe Buy that
    replaces Buy All "only needs to click if the button is active (and only
    until unavailable)". Never fails (an unlit button is the normal end)."""
    from features import targets
    x, y = int(step.get("x", 0)), int(step.get("y", 0))
    j = int(step.get("jitter", getattr(s, "WORKFLOWS_TAP_JITTER_PX", 4)))
    count = max(1, int(step.get("count") or 20))
    interval = float(step.get("count_interval_s") or 0.3)
    taps = 0
    while taps < count and not _cancelled():
        # BGR: a gray frame made buy_lit raise (live 2026-12-14, every run since d266701)
        img = _wf_screen(force=True, color=True)
        if img is None or img.ndim != 3 or not targets.buy_lit(img, x, y):
            break
        if not _step_tap(taps, x, y, jitter=j, hold_ms=None, name=f"tap_while_lit({x},{y})"):
            return False
        taps += 1
        _interruptible_sleep(interval)
    _log_step(f"[WF] tap_while_lit ({x},{y}): {taps} tap(s)"
              + (" (still lit at the limit)" if taps >= count else ""), wf)
    return True


def _step_tap_xy(step: dict, wf: dict) -> bool:
    x = int(step.get("x", 0))
    y = int(step.get("y", 0))
    j = int(step.get("jitter", getattr(s, "WORKFLOWS_TAP_JITTER_PX", 4)))
    _hm = step.get("hold_ms")
    hold_ms = int(_hm) if _hm not in (None, "") else None  # None => tapper default
    hold_note = f" hold={hold_ms}ms" if hold_ms and hold_ms > 0 else ""
    count, interval = _wf_count(step)
    cnote = f" count={count} interval={interval}s" if count > 1 else ""
    _log_step(f"[WF] tap_xy ({x},{y}) jitter=+/-{j}px{hold_note}{cnote}", wf)
    spec = _expect_spec(step)
    baseline = _expect_baseline(spec, None)
    label = f"tap_xy({x},{y})"
    attempt = 0
    while True:
        if not _tap_sequence(label, x, y, count, interval, j, hold_ms):
            if not _cancelled():
                _log_step("[WF] tap_xy tap failed", wf)
            return False
        if spec is None or _expect_wait(spec, baseline, wf):
            _settle_after(step, wf)
            return True
        if _cancelled():
            return False
        if attempt >= spec["retries"]:
            return _expect_failed(spec, label, attempt + 1, False, wf)
        if _expect_check(spec, baseline, wf):       # taken just after the timeout: a re-tap could undo it
            _log_step(f"[WF] {label}: expectation met late, no retry", wf)
            _settle_after(step, wf)
            return True
        attempt += 1
        _log_step(f"[WF] tap not taken: retry {attempt}/{spec['retries']} {label} "
                  f"(expect {_describe_expect(spec)})", wf)


def _step_swipe(step: dict, wf: dict) -> bool:
    """Drag-scroll inside an area — delegates to core/scroll.py.
    Speed presets (slow/mid/fast) come from settings.py SCROLL_* values.
    `duration_ms` and `distance_px` (optional) override the preset — the
    game's inertial scroll keys off drag distance, so longer duration /
    bigger distance = faster post-release scroll."""
    direction = str(step.get("direction", "up")).lower()
    if direction not in ("up", "down"):
        _log_step(f"[WF] swipe invalid direction '{direction}'", wf)
        return False
    area = step.get("area")
    area_t = None
    if area:
        try:
            vals = [int(v) for v in area]
        except (TypeError, ValueError):
            vals = []
        if len(vals) == 4:
            area_t = tuple(vals)
        else:
            _log_step(f"[WF] swipe invalid area {area!r} (need 4 ints) -> using default", wf)
    speed = str(step.get("speed", "mid")).lower()

    def _opt_int(key):
        v = step.get(key)
        if v in (None, ""):
            return None
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    duration_ms = _opt_int("duration_ms")
    distance_px = _opt_int("distance_px")

    extras = []
    if duration_ms is not None: extras.append(f"dur={duration_ms}ms")
    if distance_px is not None: extras.append(f"dist={distance_px}px")
    extra_s = (" " + " ".join(extras)) if extras else ""
    count, interval = _wf_count(step)
    cnote = f" count={count} interval={interval}s" if count > 1 else ""
    _log_step(f"[WF] swipe {direction} speed={speed} area={area_t}{extra_s}{cnote}", wf)
    ok = True
    for i in range(count):
        if i > 0:
            _interruptible_sleep(interval)
            if _cancel_evt.is_set() or _stop_evt.is_set():
                return False
        ok = scroll(direction, area=area_t, speed=speed,
                    duration_ms=duration_ms, distance=distance_px) and ok
    if ok:
        _settle_after(step, wf)
    return ok


def _wf_screen(force: bool = False, color: bool = False):
    """The workflow's own frame, gray unless `color` (a step that reads
    colours, such as tap_while_lit, needs BGR)."""
    slot = getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr")
    age = float(getattr(s, "WORKFLOWS_SCREEN_REUSE_AGE_S", 2.0))
    img, _, _ = get_screen(slot, max_age=(0.0 if force else age), force=force, color=color)
    return img


# ------------------------------------------------------------
#  Verified taps: optional `expect` on click_template / tap_xy
# ------------------------------------------------------------
# A tap the game drops (screen unchanged a second later) used to send the
# next step to the wrong screen (incident 2026-12-05 01:04, contracts_delve).
# With `expect` the step checks after its taps that they were taken:
#   "expect": {condition}   any registered condition kind or combinator,
#                           e.g. {"kind":"template_visible","template":...,"roi":...}
#   "expect": "changed"     the 18x32 screen signature (core/stuck_guard) of
#                           `expect_roi` (blank = full screen) differs from the
#                           frame before the tap by >= STUCK_GUARD_SAME_DIFF
# Fresh frames (workflow slot) are polled every EXPECT_POLL_S up to
# `expect_timeout_s` (default 2 s). Unmet: the step taps again (click_template
# re-locates its template on a fresh frame) up to `expect_retries` times
# (default 1), logging "[WF] tap not taken: retry". Still unmet: the step
# fails (click_template `optional` turns that into a functional miss, i.e.
# last_step_failed; `on_error` applies as for any failure) and an automatic
# flight-recorder incident is requested (rate limited by the recorder).
EXPECT_TIMEOUT_S = 2.0
EXPECT_RETRIES = 1
EXPECT_POLL_S = 0.3

# `settle` (2026-12-14): a READ-ONLY wait after a step's own taps, for the page
# or panel the tap opens. Unlike `expect` it never taps again and never fails:
# it polls a condition on fresh frames up to `settle_timeout_s` (default 1.0)
# and continues either way, so `settle_timeout_s` equal to the old sleep_after
# makes the step no slower in the worst case and much faster in the usual one.
# Use it on navigation taps; a colour, an animation or a server answer with no
# template still needs a fixed wait.
SETTLE_POLL_S = 0.1
SETTLE_TIMEOUT_S = 1.0

# The bomb selection re-check after a bomb-slot tap (features/bomb_select.py):
# the gold frame appears within a frame or two, so 0.4 s (the old four 0.1 s
# polls) is the deadline and the count is capped as well (review 2026-12-14).
BOMB_VERIFY_TIMEOUT_S = 0.4
BOMB_VERIFY_POLLS = 4


def _expect_spec(step: dict):
    """The step's expectation settings, or None without `expect`."""
    expect = step.get("expect")
    if expect in (None, "", {}):
        return None

    def num(key, default, cast):
        value = step.get(key)
        try:
            return cast(value) if value not in (None, "") else default
        except (TypeError, ValueError):
            return default
    roi = step.get("expect_roi")
    return {"expect": expect, "roi": tuple(int(v) for v in roi) if roi else None,
            "timeout": max(0.0, num("expect_timeout_s", EXPECT_TIMEOUT_S, float)),
            "retries": max(0, num("expect_retries", EXPECT_RETRIES, int))}


def _describe_expect(spec) -> str:
    if spec["expect"] == "changed":
        return "screen changed" + (f" in {list(spec['roi'])}" if spec["roi"] else "")
    return _describe_condition(spec["expect"])


def _expect_baseline(spec, img):
    """Signature of the frame before the tap, for expect "changed" only
    (`img`, or a fresh capture when the step has no frame of its own)."""
    if spec is None or spec["expect"] != "changed":
        return None
    if img is None:
        img = _wf_screen(force=True)
    return stuck_guard.signature(img, spec["roi"])


def _expect_check(spec, baseline, wf) -> bool:
    """One check of the expectation (conditions take their own fresh frames)."""
    if spec["expect"] == "changed":
        sig = stuck_guard.signature(_wf_screen(force=True), spec["roi"])
        if sig is None or baseline is None:
            return False                   # nothing to compare: never assume the tap was taken
        diff = stuck_guard.signature_diff(baseline, sig)
        return diff >= float(getattr(s, "STUCK_GUARD_SAME_DIFF", 12.0))
    result, _abort = _eval_condition(spec["expect"], wf, True, "false")
    return bool(result)


def _expect_wait(spec, baseline, wf) -> bool:
    """Poll until the expectation holds (True) or `timeout` passed (False).
    The number of polls is capped as well (timeout / EXPECT_POLL_S), so a
    replay (tools/replay.py, virtual time.time only) ends on schedule too."""
    start = time.monotonic()
    max_polls = max(1, int(math.ceil(spec["timeout"] / EXPECT_POLL_S)))
    for _ in range(max_polls):
        _interruptible_sleep(EXPECT_POLL_S)
        if _cancelled():
            return False
        if _expect_check(spec, baseline, wf):
            return True
        if time.monotonic() - start >= spec["timeout"]:
            return False
    return False


def _settle_spec(step: dict):
    """The step's post-action settle condition, or None."""
    cond = step.get("settle")
    if cond in (None, "", {}):
        return None
    try:
        timeout = float(step.get("settle_timeout_s") if step.get("settle_timeout_s") not in (None, "")
                        else SETTLE_TIMEOUT_S)
    except (TypeError, ValueError):
        timeout = SETTLE_TIMEOUT_S
    return {"cond": cond, "timeout": max(0.0, timeout)}


def _settle_wait(spec, wf) -> bool:
    """Poll `spec["cond"]` on fresh frames until it holds or the timeout passes.
    Read only (never taps, never fails the step); the number of polls is capped
    as in _expect_wait so a virtual clock ends on schedule, and a deadline ends
    it as well so a slow capture cannot stretch the wait (review). A settle
    timeout of 0 therefore never waits.

    A condition that reads the screen is judged on a freshly captured frame, and
    a failed capture counts as "not met" (review: `not(...)` around a template
    condition turned a missing frame into a pass). A condition without a
    template (`floor_eq`, `all[last_step_ok, ...]`) is not pre-captured."""
    start = time.monotonic()
    deadline = start + spec["timeout"]
    max_polls = max(1, int(math.ceil(spec["timeout"] / SETTLE_POLL_S)))
    wants_frame = _cond_uses_template(spec["cond"])
    for _ in range(max_polls):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break                      # the old wait is spent
        _interruptible_sleep(SETTLE_POLL_S if SETTLE_POLL_S < remaining else remaining)
        if _cancelled():
            return False
        if wants_frame and _wf_screen(force=True) is None:
            continue                   # no fresh frame: nothing to judge
        result, _abort = _eval_condition(spec["cond"], wf, True, "false")
        if result:
            _log_step(f"[WF] settle: {_describe_condition(spec['cond'])} after "
                      f"{time.monotonic() - start:.2f}s", wf)
            return True
    _log_step(f"[WF] settle: {_describe_condition(spec['cond'])} not seen within {spec['timeout']:.1f}s "
              f"(continuing)", wf)
    return False


def _settle_after(step: dict, wf):
    """Run the step's `settle` condition, if it has one (read only)."""
    spec = _settle_spec(step)
    if spec is not None and not _cancelled():
        _settle_wait(spec, wf)


def _tap_incident(detail: str):
    """Automatic flight-recorder bundle for a tap that was not taken (the
    recorder's rate limits apply; never raises)."""
    slug = getattr(state, "workflows_running", None) or "workflow"
    try:
        from core import flight_recorder
        path = flight_recorder.dump_incident(f"wf_{slug}_tap_not_taken", detail, auto=True)
        if path:
            _log(f"[WF:{slug}] incident bundle -> {path}", None)
    except Exception:
        pass


def _expect_failed(spec, label, attempts, optional, wf) -> bool:
    global _last_click_template_missed
    msg = (f"[WF] {label}: tap not taken after {attempts} attempt(s) "
           f"(expect {_describe_expect(spec)} within {spec['timeout']:.1f}s)")
    _log_step(msg + (" [optional]" if optional else " [FAIL]"), wf)
    _tap_incident(msg)
    if optional:
        _last_click_template_missed = True     # last_step_failed, as for a template miss
        return True
    return False


def _tap_sequence(name, x, y, count, interval, jitter, hold_ms) -> bool:
    """A step's taps: `count` taps `interval` s apart (repeats do not count
    for the stuck guard); False when a tap failed or the run was cancelled."""
    for i in range(count):
        if i > 0:
            _interruptible_sleep(interval)
            if _cancelled():
                return False
        if not _step_tap(i, x, y, jitter=jitter, hold_ms=hold_ms, name=name):
            return False
    return True


def _is_prestige_tap_template(tpl_name: str) -> bool:
    """A tap that arms or confirms a prestige (config/config_workflows.py)."""
    name = str(tpl_name or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    if name.endswith((".png", ".jpg", ".bmp")):
        name = name.rsplit(".", 1)[0]
    return name in ("prestige_btn_tpl", "prestige_confirm_tpl")


def _prestige_tap_allowed(tpl_name: str, wf: dict) -> bool:
    """The last-resort interlock before a prestige tap: a user-edited copy of
    a workflow cannot get past it. Fail closed; logs the refusal."""
    if not _is_prestige_tap_template(tpl_name):
        return True
    allowed, why = prestige_gate.prestige_allowed()
    if not allowed:
        _log_step(f"[PRESTIGE] refused: {why} (template '{tpl_name}')", wf)
    return allowed


def _step_click_template(step: dict, wf: dict) -> bool:
    tpl_name = step.get("template", "")
    if not tpl_name:
        _log_step("[WF] click_template missing template name", wf)
        return False
    # All workflow templates live under images/workflows/
    tpl_path = f"workflows/{tpl_name}" if not tpl_name.startswith("workflows/") else tpl_name
    if not tpl_path.lower().endswith((".png", ".jpg", ".bmp")):
        tpl_path += ".png"

    use_prev = bool(step.get("use_prev_screenshot", False))
    img = _wf_screen(force=not use_prev)
    if img is None:
        _log_step("[WF] click_template no screenshot", wf)
        return False

    roi = step.get("roi")
    roi_t = tuple(int(v) for v in roi) if roi else None
    thr = float(step.get("threshold", 0.8))
    m = find_template(img, tpl_path, roi=roi_t, threshold=thr)
    optional = bool(step.get("optional", False))

    if not m["found"]:
        global _last_click_template_missed
        _last_click_template_missed = True
        msg = f"[WF] click_template '{tpl_name}' NOT found (score={m['score']:.3f} thr={thr})"
        _log_step(msg + (" [optional]" if optional else " [FAIL]"), wf)
        return optional  # optional => treat as success-skip

    if not _prestige_tap_allowed(tpl_name, wf):
        return False

    ox = int(step.get("offset_x", 0))
    oy = int(step.get("offset_y", 0))
    cx = m["cx"] + ox
    cy = m["cy"] + oy
    j = int(step.get("jitter", getattr(s, "WORKFLOWS_TAP_JITTER_PX", 4)))
    _cl = step.get("clicks")
    clicks = max(1, int(_cl) if _cl not in (None, "") else 1)
    _ci = step.get("click_interval_s")
    click_interval = max(0.0, float(_ci) if _ci not in (None, "") else 0.5)
    _hm = step.get("hold_ms")
    hold_ms = int(_hm) if _hm not in (None, "") else None
    hold_note = f" hold={hold_ms}ms" if hold_ms and hold_ms > 0 else ""
    _log_step(
        f"[WF] click_template '{tpl_name}' hit (score={m['score']:.3f}) "
        f"-> tap ({cx},{cy}) offset=({ox},{oy}) jitter=+/-{j}px "
        f"clicks={clicks} interval={click_interval}s{hold_note}",
        wf,
    )
    spec = _expect_spec(step)
    baseline = _expect_baseline(spec, img)
    label = f"click_template '{tpl_name}'"
    attempt = 0
    while True:
        if not _prestige_tap_allowed(tpl_name, wf):
            return False
        if not _tap_sequence(tpl_name, cx, cy, clicks, click_interval, j, hold_ms):
            if not _cancelled():
                _log_step(f"[WF] click_template '{tpl_name}' tap failed", wf)
            return False
        if spec is None or _expect_wait(spec, baseline, wf):
            break
        if _cancelled():
            return False
        if attempt >= spec["retries"]:
            return _expect_failed(spec, label, attempt + 1, optional, wf)
        attempt += 1
        # Re-locate on a fresh frame (the button may have moved), then check
        # the expectation once more right before the re-tap: a menu that
        # opened just after the timeout must not be toggled closed again.
        img = _wf_screen(force=True)
        m = find_template(img, tpl_path, roi=roi_t, threshold=thr) if img is not None else {"found": False}
        if _expect_check(spec, baseline, wf):
            _log_step(f"[WF] {label}: expectation met late, no retry", wf)
            break
        if not m.get("found"):
            _log_step(f"[WF] {label}: template gone before retry {attempt}", wf)
            return _expect_failed(spec, label, attempt, optional, wf)
        cx, cy = m["cx"] + ox, m["cy"] + oy
        _log_step(f"[WF] tap not taken: retry {attempt}/{spec['retries']} {label} -> tap ({cx},{cy}) "
                  f"(expect {_describe_expect(spec)})", wf)
    if step.get("verify_selected"):
        return _verify_bomb_selected(tpl_name, cx, cy, j, wf)
    if "contract_floor_btn" in tpl_name:
        # The button shows the target floor; the Contracts page hides the
        # floor-change banner, so tell the floor tracker here.
        try:
            from features import detect_floor
            floor = detect_floor.note_contract(img, m["cx"], m["cy"])
            _log_step(f"[WF] contract floor button: floor {floor if floor is not None else 'unread'}", wf)
        except Exception as exc:
            _log_step(f"[WF] contract floor read failed: {exc}", wf)
    # Phase 4b: the contract floor hold is the delve claim's expiry (set by the
    # floor actuator). A template step must not set floor state itself.
    _settle_after(step, wf)
    return True


def _verify_bomb_selected(tpl_name, cx, cy, jitter, wf) -> bool:
    """Bomb panel: the tapped slot must carry the gold selection frame
    (features/bomb_select.py), else a following Fire All would fire the
    previous selection. One more tap, then fail (never optional)."""
    from features import bomb_select
    detail = ""
    for attempt in range(2):
        ok = False
        # 2026-12-14: poll the gold frame (0.4 s in all before) - the gold
        # appears within a frame or two over gRPC; timeout unchanged, but
        # bounded by a deadline as well as the poll cap, so a slow capture does
        # not stretch the wait (review).
        deadline = time.monotonic() + BOMB_VERIFY_TIMEOUT_S
        for _ in range(BOMB_VERIFY_POLLS):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            _interruptible_sleep(0.1 if 0.1 < remaining else remaining)
            img, _w, _h = get_screen(getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr"), max_age=0.0,
                                     force=True, color=True)
            ok, detail = bomb_select.selected_at(img, cx, cy)
            if ok:
                break
        if ok:
            return True
        if attempt == 0:
            _log_step(f"[WF] click_template '{tpl_name}' not selected yet ({detail}) -> tap again", wf)
            if not tap(cx, cy, jitter=jitter):
                break
    _log_step(f"[WF] click_template '{tpl_name}' NOT selected ({detail}) [FAIL: no Fire All]", wf)
    return False


def _step_click_rotating(step: dict, wf: dict) -> bool:
    """Like click_template, but the template is matched against N rotated
    copies (cached in RAM via core/rotation_cache). Used for in-game
    elements that spin around their own axis (e.g. star-sign templates
    under images/workflows/stargazing/).

    Click point = bbox center of the best-scoring rotation, in screen
    coords; offsets are NOT rotated with the template.

    log_mode (per-step): 'both' | 'hit_only' | 'miss_only' | 'none'
    Gates whether the hit/miss line is emitted at all. The workflow's
    log_level_step still controls FULL/TXT/UI routing as usual.
    """
    tpl_name = step.get("template", "")
    if not tpl_name:
        _log_step("[WF] click_rotating missing template name", wf)
        return False
    tpl_path = f"workflows/{tpl_name}" if not tpl_name.startswith("workflows/") else tpl_name
    if not tpl_path.lower().endswith((".png", ".jpg", ".bmp")):
        tpl_path += ".png"

    use_prev = bool(step.get("use_prev_screenshot", False))
    img = _wf_screen(force=not use_prev)
    if img is None:
        _log_step("[WF] click_rotating no screenshot", wf)
        return False

    roi = step.get("roi")
    roi_t = tuple(int(v) for v in roi) if roi else None
    thr = float(step.get("threshold", 0.8))
    _rot = step.get("rotations")
    rotations = max(1, int(_rot) if _rot not in (None, "") else 24)
    mask_mode = str(step.get("mask", "circle")).lower()
    _ds = step.get("downscale")
    downscale = max(1, int(_ds) if _ds not in (None, "") else 2)

    log_mode = str(step.get("log_mode", "both")).lower()
    log_hit = log_mode in ("both", "hit_only")
    log_miss = log_mode in ("both", "miss_only")

    m = find_template_rotating(img, tpl_path, roi=roi_t,
                                threshold=thr, rotations=rotations,
                                early_exit=True, mask_mode=mask_mode,
                                downscale=downscale)

    if not m["found"]:
        global _last_click_template_missed
        _last_click_template_missed = True
        optional = bool(step.get("optional", False))
        if log_miss:
            reason = m.get("reason") or ""
            reason_s = f" reason={reason}" if reason else ""
            _log_step(
                f"[WF] click_rotating '{tpl_name}' NOT found "
                f"(best_score={m['score']:.3f} thr={thr} "
                f"best_angle={m['angle']:.1f}° rotations={rotations}){reason_s}"
                + (" [optional]" if optional else " [FAIL]"),
                wf,
            )
        return optional

    ox = int(step.get("offset_x", 0))
    oy = int(step.get("offset_y", 0))
    cx = m["cx"] + ox
    cy = m["cy"] + oy
    j = int(step.get("jitter", getattr(s, "WORKFLOWS_TAP_JITTER_PX", 4)))
    _cl = step.get("clicks")
    clicks = max(1, int(_cl) if _cl not in (None, "") else 1)
    _ci = step.get("click_interval_s")
    click_interval = max(0.0, float(_ci) if _ci not in (None, "") else 0.5)
    _hm = step.get("hold_ms")
    hold_ms = int(_hm) if _hm not in (None, "") else None
    hold_note = f" hold={hold_ms}ms" if hold_ms and hold_ms > 0 else ""
    if log_hit:
        _log_step(
            f"[WF] click_rotating '{tpl_name}' hit @angle={m['angle']:.1f}° "
            f"(score={m['score']:.3f} tried={m['rotations_tried']}/{rotations}) "
            f"-> tap ({cx},{cy}) offset=({ox},{oy}) jitter=+/-{j}px "
            f"clicks={clicks} interval={click_interval}s{hold_note}",
            wf,
        )
    for i in range(clicks):
        if i > 0:
            _interruptible_sleep(click_interval)
            if _cancel_evt.is_set() or _stop_evt.is_set():
                return False
        if not _step_tap(i, cx, cy, jitter=j, hold_ms=hold_ms, name=tpl_name):
            _log_step(f"[WF] click_rotating '{tpl_name}' tap failed", wf)
            return False
    _settle_after(step, wf)
    return True


def _step_defer(step: dict, wf: dict) -> bool:
    """Postpone the next automatic run of the top-level workflow (also when
    reached inside a call_workflow) to at least `seconds` from now. The current
    run continues; the scheduler applies the later of this and the interval."""
    global _defer_until
    secs = max(0.0, float(step.get("seconds", 0.0)))
    _defer_until = max(_defer_until, time.time() + secs)
    _log_step(f"[WF] defer: next automatic run not before "
              f"{time.strftime('%H:%M:%S', time.localtime(_defer_until))} (+{secs:.0f}s)", wf)
    return True


def _read_number_in(img_gray, roi):
    """Digits in roi via the Smart Craft glyph reader (same pixel font), or None."""
    from features import smart_craft  # lazy: heavy module, glyphs loaded at its start()
    if not smart_craft._glyphs:
        smart_craft.load_templates()
    text = smart_craft.read_text(img_gray, roi)
    return smart_craft.parse_int(text) if text else None


def _step_read_number(step: dict, wf: dict) -> bool:
    """Read a number inside `roi` and remember it as `key` for this run.
    expect: "store" (default) | "increased" | "changed" - compare with the value
    stored earlier in the same run. A failed read or expectation fails the step;
    with `optional` it is skipped instead (last_step_failed is then true)."""
    global _last_click_template_missed
    key = str(step.get("key", "")).strip() or "value"
    expect = str(step.get("expect", "store"))
    optional = bool(step.get("optional", False))
    roi = tuple(int(v) for v in step.get("roi", ()))
    img = _wf_screen(force=not bool(step.get("use_prev_screenshot", False)))
    value = None
    if img is not None and len(roi) == 4:
        gray = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        value = _read_number_in(gray, roi)
    before = _numbers.get(key)
    if value is None:
        ok, why = False, "unreadable"
    elif expect == "store":
        ok, why = True, "stored"
    elif before is None:
        ok, why = False, "nothing stored to compare with"
    elif expect == "increased":
        ok, why = value > before, f"{'increased' if value > before else 'did not increase'} from {before}"
    else:
        ok, why = value != before, f"{'changed' if value != before else 'unchanged'} from {before}"
    if value is not None and expect == "store":
        _numbers[key] = value
    _log_step(f"[WF] read_number {key}={value} ({why})" + ("" if ok else (" [optional]" if optional else " [FAIL]")), wf)
    if ok:
        return True
    if optional:
        _last_click_template_missed = True
        return True
    return False


def _step_use_items(step: dict, wf: dict) -> bool:
    """Use items from the item bag (features/items.py) while the workflow holds
    the action lock: each listed item that is held above `reserve` and whose
    buff is not running. Does nothing while ITEMS_ENABLED is off or the
    `cooldown_key` is blocked; the step flag `ignore_items_enabled` overrides
    the master switch and `ignore_throttle` the per-item check wait. Never fails the workflow; when no item was used,
    last_step_failed is true."""
    global _last_click_template_missed
    from features import items  # lazy: cv2 templates are loaded on first use
    keys = items.item_keys(step.get("items", ""))
    used = []
    if not getattr(s, "ITEMS_ENABLED", False) and not step.get("ignore_items_enabled"):
        _log_step("[WF] use_items: ITEMS_ENABLED is off -> skipped", wf)
    elif keys:
        used = items.use_items(keys, int(step.get("reserve") or 0), reason=f"workflow {wf.get('name', '?')}",
                               cooldown_key=str(step.get("cooldown_key") or "") or None,
                               ignore_throttle=bool(step.get("ignore_throttle")))
        _log_step(f"[WF] use_items {', '.join(keys)}: used {', '.join(used) or 'none'}", wf)
    if not used:
        _last_click_template_missed = True
    return True


def _step_claim_founders(step: dict, wf: dict) -> bool:
    """Claim the Founders Bundle crates visible on fresh frames (features/founders.py)."""
    from features import founders
    claimed = founders.claim(cancelled=_cancelled, log=lambda m: _log_step(m, wf))
    msg = f"claimed {claimed} Founders bundle(s)" if claimed else "no Founders bundle"
    if claimed:
        _note_hit(msg)
    _log_step(f"[WF] claim_founders: {msg}", wf)
    return True


def _step_buy_lootbug(step: dict, wf: dict) -> bool:
    """Buy a visible Lootbug or resume an open Buy dialog on fresh frames."""
    from features import lootbug
    result = lootbug.buy(cancelled=_cancelled, log=lambda m: _log_step(m, wf))
    if result in ("bought", "banked"):
        _note_hit(f"lootbug {result}")
    _log_step(f"[WF] buy_lootbug: {result}", wf)
    return result in ("bought", "banked", "no_lootbug", "cancelled")


def _step_claim_freebies(step: dict, wf: dict) -> bool:
    """Visit the Store and claim the Freebie Pack on fresh frames."""
    from features import freebies
    outcome = freebies.claim(cancelled=_cancelled, log=lambda m: _log_step(m, wf))
    if outcome in ("claimed", "claimed_not_closed"):
        _note_hit(f"freebies {outcome}")
    _log_step(f"[WF] claim_freebies: {outcome}", wf)
    return outcome in ("claimed", "claimed_not_closed", "visited", "full_not_claimed")


def _current_run_origin(slug: str, fallback: str = "feature") -> str:
    """Origin of the running top-level trigger entry for `slug`, or `fallback`
    when the run did not come from the trigger queue (a timer or direct call)."""
    with _manual_lock:
        entry = _triggers.get(slug)
        if (entry is not None and entry.get("state") == "running"
                and _queue_executing[0] == slug):
            if entry.get("manual") or entry.get("origin") == "manual":
                return "manual"
            return entry.get("origin") or "feature"
    return fallback


def _step_dismiss_notices(step: dict, wf: dict) -> bool:
    """Save and dismiss visible notices on fresh workflow frames."""
    from features import notices
    before = getattr(state, "notices_clicked_count", 0)
    outcome = "failed"
    try:
        outcome = notices.dismiss(cancelled=_cancelled, log=lambda m: _log_step(m, wf))
    finally:
        clicked = getattr(state, "notices_clicked_count", 0) - before
        if clicked:
            _note_hit(f"notices {outcome} ({clicked} dismissed)")
    if outcome == "more":
        queue_run("notices", priority="normal", expires_s=60.0,
                  source="notices pending", origin=_current_run_origin("notices"))
    msg = f"notices {outcome} ({clicked} dismissed)"
    _log_step(f"[WF] dismiss_notices: {msg}", wf)
    return outcome in ("dismissed", "none", "more", "unchanged")


def _step_item_cooldown(step: dict, wf: dict) -> bool:
    """Block `use_items` steps with this cooldown_key for `seconds`, when such a
    step used an item in the last few minutes (the attempt really happened)."""
    from features import items
    blocked = items.block(str(step.get("key", "")), float(step.get("seconds", 0.0)))
    _log_step(f"[WF] item_cooldown {step.get('key')}: "
              + (f"{float(step.get('seconds', 0.0)):.0f}s" if blocked else "no recent use, not blocked"), wf)
    return True


def _step_wait(step: dict, wf: dict) -> bool:
    secs = float(step.get("seconds", 0.0))
    _log_step(f"[WF] wait {secs}s", wf)
    _interruptible_sleep(secs)
    return True


def _frame_diff(prev, img, roi):
    """Mean absolute grey difference of `roi` between two frames; None when
    the frames cannot be compared (different size, empty ROI)."""
    if prev is None or img is None or prev.shape != img.shape:
        return None
    h, w = img.shape[:2]
    x1, y1, x2, y2 = roi if roi else (0, 0, w, h)
    x1, x2 = max(0, int(x1)), min(w, int(x2))
    y1, y2 = max(0, int(y1)), min(h, int(y2))
    if x1 >= x2 or y1 >= y2:
        return None
    a = prev[y1:y2, x1:x2].astype(np.int16)
    b = img[y1:y2, x1:x2].astype(np.int16)
    return float(np.abs(a - b).mean())


def _step_wait_stable(step: dict, wf: dict) -> bool:
    """Wait until the screen (or `roi`) stops changing: consecutive fresh
    frames differ by less than `threshold` (mean absolute grey level, 0-255)
    for `stable_s` seconds (MaaFramework's pre/post_wait_freezes).

    Fields: roi (blank = full screen), threshold (default 2.0), stable_s
    (default 0.5), timeout_s (default 5), interval_s (default 0.2),
    required (default false).
    Every frame is a fresh capture in the workflow's own slot; a failed
    capture restarts the stable window and is never replaced by an old frame.
    A timeout fails the step only when `required` is true; otherwise the
    workflow continues as after a fixed wait."""
    roi = step.get("roi") or None
    threshold = float(step.get("threshold") if step.get("threshold") not in (None, "") else 2.0)
    stable_s = float(step.get("stable_s") if step.get("stable_s") not in (None, "") else 0.5)
    timeout_s = float(step.get("timeout_s") if step.get("timeout_s") not in (None, "") else 5.0)
    interval_s = float(step.get("interval_s") if step.get("interval_s") not in (None, "") else 0.2)
    required = bool(step.get("required", False))
    start = time.monotonic()
    prev, prev_ts, stable_since, frames, last_diff = None, None, None, 0, None
    while True:
        img = _wf_screen(force=True)
        now = time.monotonic()
        frames += 1
        diff = _frame_diff(prev, img, roi)
        if diff is not None:
            last_diff = diff
        if diff is not None and diff < threshold:
            if stable_since is None:
                stable_since = prev_ts        # unchanged since the previous frame
            if now - stable_since >= stable_s:
                _log_step(f"[WF] wait_stable: stable after {now - start:.2f}s "
                          f"({frames} frames, diff {diff:.2f} < {threshold})", wf)
                return True
        else:
            stable_since = None
        prev, prev_ts = img, now
        if now - start >= timeout_s:
            shown = "n/a" if last_diff is None else f"{last_diff:.2f}"
            _log_step(f"[WF] wait_stable: not stable within {timeout_s:.1f}s ({frames} frames, last diff {shown})"
                      f"{' -> fail (required)' if required else ' -> continue'}", wf)
            return not required
        if _cancelled():
            return True               # the step loop reports the cancellation
        _interruptible_sleep(interval_s)


def _step_rainbow_check(step: dict, wf: dict) -> bool:
    """Detect Rainbow Floor via HSV saturation + hue diversity.

    Required fields:
        roi                     [x1,y1,x2,y2]
    Optional:
        sat_min                 S threshold (0..255, default 180)
        val_min                 V threshold (0..255, default 150)
        min_sat_pixels          min. saturated pixel count (default 40000)
        min_hue_buckets         min. active hue buckets (default 5)
        min_pixels_per_bucket   pixels for bucket to count (default 200)
        hue_buckets             number of buckets over 0..180 (default 12)
        optional                True => miss treated as "ok" (default False: miss => fail => WF aborts)
        use_prev_screenshot     reuse cached color PNG instead of fresh pull
    """
    roi = step.get("roi")
    if not roi or len(roi) != 4:
        _log_step("[WF] rainbow_check missing roi", wf)
        return False

    # Get color from the same validated snapshot; never re-read a stale file
    # after a failed capture.
    slot = getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr")
    age = float(getattr(s, "WORKFLOWS_SCREEN_REUSE_AGE_S", 2.0))
    use_prev = bool(step.get("use_prev_screenshot", False))
    img, _, _ = get_screen(slot, max_age=(0.0 if not use_prev else age),
                           force=not use_prev, color=True)
    if img is None:
        _log_step("[WF] rainbow_check no screenshot", wf)
        return False

    x1, y1, x2, y2 = [int(v) for v in roi]
    h_img, w_img = img.shape[:2]
    x1 = max(0, min(x1, w_img)); x2 = max(x1, min(x2, w_img))
    y1 = max(0, min(y1, h_img)); y2 = max(y1, min(y2, h_img))
    if x2 <= x1 or y2 <= y1:
        _log_step(f"[WF] rainbow_check invalid ROI {roi}", wf)
        return False

    crop = img[y1:y2, x1:x2]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)

    def _num(key, default, caster=float):
        v = step.get(key)
        if v is None or v == "":
            return caster(default)
        try:
            return caster(v)
        except (TypeError, ValueError):
            return caster(default)

    sat_min = _num("sat_min", 180, int)
    val_min = _num("val_min", 150, int)
    min_sat_pixels = _num("min_sat_pixels", 40000, int)
    min_hue_buckets = _num("min_hue_buckets", 5, int)
    min_per_bucket = _num("min_pixels_per_bucket", 200, int)
    n_buckets = _num("hue_buckets", 12, int)
    min_hue_entropy = _num("min_hue_entropy", 1.5, float)

    mask = (hsv[..., 1] >= sat_min) & (hsv[..., 2] >= val_min)
    sat_count = int(mask.sum())
    hues = hsv[..., 0][mask]
    edges = np.linspace(0, 180, n_buckets + 1)
    counts, _ = np.histogram(hues, bins=edges)
    active = int((counts >= min_per_bucket).sum())

    # Shannon entropy over the hue histogram: rainbows spread across all
    # buckets (high entropy); colorful-but-concentrated scenes (flowers,
    # single-color objects) stay low even when total sat_px is high.
    probs = counts.astype(np.float64)
    if probs.sum() > 0:
        probs /= probs.sum()
        nz = probs[probs > 0]
        entropy = float(-(nz * np.log2(nz)).sum())
    else:
        entropy = 0.0

    found = (
        sat_count >= min_sat_pixels
        and active >= min_hue_buckets
        and entropy >= min_hue_entropy
    )
    _log_step(
        f"[WF] rainbow_check sat_px={sat_count} (thr={min_sat_pixels}) "
        f"buckets={active} (thr={min_hue_buckets}) "
        f"entropy={entropy:.3f} (thr={min_hue_entropy:.2f}) "
        f"-> {'RAINBOW' if found else 'no rainbow'}",
        wf,
    )
    if found:
        return True
    optional = bool(step.get("optional", False))
    return optional  # miss: optional => skip ok, else => fail => abort WF


def _step_call_workflow(step: dict, wf: dict) -> bool:
    """Run another workflow inline.

    Fields:
        target     slug of the target workflow
    Target failure propagates (aborts caller).
    """
    target = str(step.get("target", "")).strip()
    if not target:
        _log_step("[WF] call_workflow missing target", wf)
        return False
    if target == prestige_gate.PRESTIGE:
        allowed, why = prestige_gate.prestige_allowed()
        if not allowed:
            _log_step(f"[PRESTIGE] refused: {why}", wf)
            return False
    tgt_wf = cfg_wf.WORKFLOWS.get(target)
    if not tgt_wf:
        _log_step(f"[WF] call_workflow unknown target '{target}'", wf)
        return False

    max_depth = int(getattr(s, "WORKFLOWS_MAX_CALL_DEPTH", 5))
    if len(_call_stack) >= max_depth:
        _log_step(f"[WF] call_workflow max depth {max_depth} reached -> abort", wf)
        return False
    if target in _call_stack:
        _log_step(f"[WF] call_workflow recursion detected ({'->'.join(_call_stack + [target])}) -> abort", wf)
        return False

    _log_step(f"[WF] call_workflow -> '{target}' (depth={len(_call_stack) + 1})", wf)
    _call_stack.append(target)
    try:
        # The outer WF holds the action lock for its entire duration; the
        # nested call runs under that same lock (see _run_workflow).
        result = _run_workflow(target, tgt_wf, manual=False)
    finally:
        _call_stack.pop()

    if result in ("ok", "yielded"):
        return True     # "yielded": the caller's step loop sees _run_yield and ends too
    _log_step(f"[WF] call_workflow '{target}' ended with '{result}' -> caller aborts", wf)
    return False


def _step_trigger_workflow(step: dict, wf: dict) -> bool:
    """Queue another workflow on the trigger queue (the asynchronous
    counterpart of call_workflow): it runs after this run, retried while the
    lock is busy or the game is down, until `expires_s`. No payload: the
    target must check the screen itself.

    Fields:
        target     slug of the target workflow
        priority   "normal" (default) or "urgent" (Smart Craft yields for it)
        expires_s  drop the run when it could not start within this many
                   unpaused seconds (default TRIGGER_EXPIRES_S)
    Fails for a missing or unknown target, and refuses a prestige target
    while the prestige interlock refuses.
    """
    target = str(step.get("target", "")).strip()
    if not target or target not in cfg_wf.WORKFLOWS:
        _log_step(f"[WF] trigger_workflow unknown or missing target '{target}'", wf)
        return False
    if target in (prestige_gate.PRESTIGE, prestige_gate.AUTO_PRESTIGE):
        allowed, why = prestige_gate.prestige_allowed()
        if not allowed:
            _log_step(f"[PRESTIGE] refused: {why}", wf)
            return False
    source = f"workflow '{state.workflows_running or '?'}'"
    if not queue_run(target, priority=step.get("priority") or "normal",
                     expires_s=step.get("expires_s"), source=source):
        _log_step(f"[WF] trigger_workflow '{target}' refused", wf)
    return True


def _step_hold_and_wiggle(step: dict, wf: dict) -> bool:
    """Chain many short swipes inside ROI to approximate a held-finger wiggle.

    We cannot truly keep the finger down across `adb input swipe` calls, so we
    chain swipes back-to-back: the endpoint of swipe N becomes the start of
    swipe N+1, with no gap. Most games treat rapid re-touch as a continuous
    drag.

    Fields:
        roi             [x1,y1,x2,y2]
        duration_s      total wiggle duration (default 5.0)
        step_ms         per-swipe duration (default 200)
        max_step_px     max random step size (default 120)
    """
    roi = step.get("roi")
    if not roi or len(roi) != 4:
        _log_step("[WF] hold_and_wiggle missing roi", wf)
        return False
    x1, y1, x2, y2 = [int(v) for v in roi]
    if x2 <= x1 or y2 <= y1:
        _log_step(f"[WF] hold_and_wiggle invalid ROI {roi}", wf)
        return False

    def _n(k, d, cast):
        v = step.get(k)
        if v is None or v == "":
            return cast(d)
        try:
            return cast(v)
        except (TypeError, ValueError):
            return cast(d)
    total = max(0.1, _n("duration_s", 5.0, float))
    step_ms = max(30, _n("step_ms", 200, int))
    max_step = max(10, _n("max_step_px", 120, int))

    # Start near center of ROI
    cx = (x1 + x2) // 2 + random.randint(-20, 20)
    cy = (y1 + y2) // 2 + random.randint(-20, 20)
    cx = max(x1, min(x2, cx))
    cy = max(y1, min(y2, cy))

    _log_step(
        f"[WF] hold_and_wiggle roi=({x1},{y1},{x2},{y2}) duration={total}s "
        f"step_ms={step_ms} max_step={max_step}px",
        wf,
    )

    # Per iteration: pick a uniformly-random target point anywhere in the ROI,
    # then step toward it at most `max_step_px` — ensures full-ROI coverage
    # (pure delta-walks bias toward the center because reflecting boundaries).
    end_ts = time.monotonic() + total
    swipes = 0
    tgt_x = random.randint(x1, x2)
    tgt_y = random.randint(y1, y2)
    while time.monotonic() < end_ts:
        if _cancel_evt.is_set() or _stop_evt.is_set():
            break
        # Re-pick target if we're close to the current one
        dx = tgt_x - cx
        dy = tgt_y - cy
        dist = (dx * dx + dy * dy) ** 0.5
        if dist < max_step * 0.5:
            tgt_x = random.randint(x1, x2)
            tgt_y = random.randint(y1, y2)
            dx = tgt_x - cx
            dy = tgt_y - cy
            dist = (dx * dx + dy * dy) ** 0.5 or 1.0
        # Cap step length to max_step_px
        if dist > max_step:
            scale = max_step / dist
            nx = int(cx + dx * scale)
            ny = int(cy + dy * scale)
        else:
            nx = tgt_x
            ny = tgt_y
        nx = max(x1, min(x2, nx))
        ny = max(y1, min(y2, ny))
        try:
            from core.tapper import send_input  # shared input gate
            send_input("swipe", cx, cy, nx, ny, step_ms)
        except Exception as e:
            _log_step(f"[WF] hold_and_wiggle adb error: {e}", wf)
            return False
        cx, cy = nx, ny
        swipes += 1
    _log_step(f"[WF] hold_and_wiggle done ({swipes} swipes)", wf)
    return True


def _cancelled() -> bool:
    return _cancel_evt.is_set() or _stop_evt.is_set()


# The event_collect workflow that owns the `event_collect` step, and how many
# missed visits in a row may ask for one extra run. 2026-12-25: a close that
# did not settle left a menu over the mine, the Event button scored 0.228 and
# the visit collected nothing; the next visit was 202 s later and found 19 of
# 20 slots occupied. Waiting a whole interval after a wasted visit is what
# costs the ores, so one more run is queued instead. The counter resets on a
# visit that reached the page, so an event that has ended asks for one extra
# run and then stops rather than polling for a button that will not come back.
_EVENT_SLUG = "event_collect"
_EVENT_MISS_RETRIES = 1
_event_missed_visits = 0


def _step_event_collect(step: dict, wf: dict) -> bool:
    """Tap the ores on the event's Fight page (features/event_collect.py).
    Fails when the Fight page is not visible; with `optional` it is skipped
    instead (last_step_failed is then true). A visit that never reached the
    page queues one more run (see _EVENT_MISS_RETRIES) rather than leaving the
    field to fill for a whole interval."""
    global _last_click_template_missed, _event_missed_visits
    from features import event_collect

    def _opt(key, default):
        v = step.get(key)
        return default if v in (None, "") else v

    timer = _timer_trigger(wf) or {}
    ok, held = event_collect.collect(
        hold_ms=int(_opt("hold_ms", 500)), max_passes=int(_opt("max_passes", 6)),
        max_seconds=float(_opt("max_seconds", 45.0)), threshold=float(_opt("threshold", 0.3)),
        cancelled=_cancelled, log=lambda m: _log_step(f"[WF] {m}", wf),
        mode=str(_opt("mode", "hold")), dwell_ms=int(_opt("dwell_ms", 260)),
        max_holds=int(_opt("max_holds", 6)), max_hold_ms=int(_opt("max_hold_ms", 2000)),
        snowflakes=bool(_opt("snowflakes", True)), arrive_s=float(_opt("arrive_s", 0.0)),
        field_cap=int(_opt("field_cap", event_collect.FIELD_CAP)),
        expected_gap_s=float(timer.get("every_s", 0.0) or 0.0))
    if ok:
        _event_missed_visits = 0
        return True
    _event_missed_visits += 1
    if _event_missed_visits <= _EVENT_MISS_RETRIES and bool(_opt("retry_on_miss", True)):
        # queue_run coalesces, waits its turn behind the lock and respects a
        # pause, so this cannot outrun the queue or tap into whatever is open.
        if queue_run(_EVENT_SLUG, expires_s=60.0,
                     source="event_collect (the Fight page was not reached)"):
            _log_step(f"[WF] [EVENT] the visit reached nothing ({_event_missed_visits} in a row) "
                      f"-> one more run queued instead of waiting the interval", wf)
    if bool(step.get("optional", False)):
        _last_click_template_missed = True
        return True
    return False


def _step_stats_export(step: dict, wf: dict) -> bool:
    """Main menu -> Stats -> "Export Stats To JSON", read over the emulator's
    gRPC clipboard and saved to temp/stats_export/ (features/stats_export.py).
    Starts and ends on the mine. Fails when the export was not read; with
    `optional` it is skipped instead (last_step_failed is then true)."""
    global _last_click_template_missed
    from features import stats_export
    screen, tap_, sleep = _game_io()
    max_age = step.get("max_age_s")
    if max_age not in (None, ""):
        # Owner 2026-12-19: a workflow that needs the export runs this step with
        # max_age_s; a usable export (taken after the last prestige) that young
        # is shared instead of exporting again (features/game_data.py).
        from features import game_data
        age = game_data.export_age_s()
        if age is not None and age <= float(max_age):
            _log_step(f"[STATS] export is {int(age)} s old (within {int(float(max_age))} s); shared, not exported again", wf)
            return True

    def swipe(area, distance, duration_ms):
        if not scroll("up", area=area, distance=distance, duration_ms=duration_ms):
            raise stats_export.ExportError("scroll failed")

    result = stats_export.export(screen, tap_, swipe, sleep, lambda m: _log_step(m, wf), cancelled=_cancelled)
    if result.get("ended_on") not in (None, "mine"):
        _log_step(f"[STATS] ended on {result['ended_on']}, not the mine", wf)
    if result["ok"]:
        summary = result["summary"]
        _log_step("[STATS] exported " + ", ".join(f"{k}={v}" for k, v in summary.items() if v is not None)
                  + f" -> {result['path']}", wf)
        try:    # owner 2026-12-17: GAME_SPEED from the period measured on the mine (both logged)
            measured = (None, "not on the mine") if result.get("ended_on") != "mine" else \
                stats_export.measure_period(screen, cancelled=_cancelled)
            from features import detect_floor
            stats_export.sync_game_speed(summary, measured, lambda m: _log_step(m, wf),
                                         floor=detect_floor.known_floor())
        except Exception as exc:
            _log_step(f"[STATS] GAME_SPEED not updated: {type(exc).__name__}: {exc}", wf)
        return True
    _log_step(f"[STATS] export failed: {result['error']}", wf)
    if bool(step.get("optional", False)):
        _last_click_template_missed = True
        return True
    return False


def _step_arch_read(step: dict, wf: dict) -> bool:
    """Read the Archaeology screens (stats popup, stat split, upgrade rows,
    fragment balances) and the Archaeology cards, saved to
    temp/archaeology/latest.json (features/archaeology.py; owner 2026-12-20:
    on demand only). Starts and ends on the mine. Fails when nothing was
    saved; a partial read is saved with its failures listed. With `optional`
    a failure is skipped instead (last_step_failed is then true)."""
    global _last_click_template_missed
    from features import archaeology
    screen, tap_, sleep = _game_io()

    def swipe(direction, area, distance, duration_ms):
        if not scroll(direction, area=area, distance=distance, duration_ms=duration_ms):
            raise archaeology.ReadError("scroll failed")

    result = archaeology.read_all(screen, tap_, swipe, sleep, lambda m: _log_step(m, wf),
                                  cancelled=_cancelled, cards=step.get("cards", True) is not False)
    if result.get("ended_on") not in (None, "mine"):
        _log_step(f"[ARCH] ended on {result['ended_on']}, not the mine", wf)
    data = result["data"]
    if result["ok"]:
        state_txt = "complete" if data.get("complete") else f"partial ({len(data.get('failed', []))} failure(s))"
        _log_step(f"[ARCH] read {state_txt}: level {data.get('arch_level')}, stage {data.get('highest_stage')}, "
                  f"split {data.get('split')}, {len(data.get('rows', []))} rows, cards {data.get('cards')} "
                  f"-> {result['path']}", wf)
        for failure in data.get("failed", [])[:12]:
            _log_step(f"[ARCH]   not read: {failure}", wf)
        return True
    _log_step(f"[ARCH] read failed: {result['error']}", wf)
    if bool(step.get("optional", False)):
        _last_click_template_missed = True
        return True
    return False


def _step_arch_apply(step: dict, wf: dict) -> bool:
    """Enact the Archaeology plan (config/arch_plan.json, docs/ARCH_PLAN.md):
    set the stat split and buy the planned upgrade rows
    (features/arch_actions.py). Starts and ends on the mine; nothing is
    tapped while the plan is switched off. With `accrual` the run is skipped
    unless the last run's estimate says the next buy can be afforded by now
    (a manual Run always goes ahead, and so does a changed plan). Fails when
    the run was cut short; with `optional` a failure is skipped instead."""
    global _last_click_template_missed
    from features import arch_actions
    if bool(step.get("accrual", False)):
        slug = _run_top[0] or "arch_apply"
        if _current_run_origin(slug, "timer") != "manual":
            ok, why = arch_actions.due()
            if not ok:
                _log_busy(f"[ARCHPLAN] not due: {why}", wf)
                return True
            _log_step(f"[ARCHPLAN] due: {why}", wf)
    screen, tap_, sleep = _game_io()

    def swipe(direction, area, distance, duration_ms):
        if not scroll(direction, area=area, distance=distance, duration_ms=duration_ms):
            raise arch_actions.ApplyError("scroll failed")

    def tap_buy(x, y, hold_ms=None, name=None):
        """The plan's taps: the longer press its retry asks for, and the
        button's name for the stuck guard instead of a bare coordinate."""
        return tap(int(x), int(y), jitter=3, hold_ms=hold_ms, name=name)

    out = arch_actions.apply_plan(screen, tap_buy, swipe, sleep, lambda m: _log_step(m, wf),
                                  cancelled=_cancelled)
    if out.get("ended_on") not in (None, "mine"):
        _log_step(f"[ARCHPLAN] ended on {out['ended_on']}, not the mine", wf)
    result = out["result"]
    if out["ok"]:
        bought = sum(b["bought"] for b in result.get("buys", []))
        split = result.get("split") or {}
        if bought or split.get("changed"):
            _note_hit(f"archaeology plan: {bought} level(s)"
                      + (f", stats {split.get('after')}" if split.get("changed") else ""))
        _log_step(f"[ARCHPLAN] done: {bought} level(s) bought, stats "
                  f"{'changed' if split.get('changed') else 'unchanged'}, "
                  f"balances {result.get('balances')} -> {out['path']}", wf)
        for failure in result.get("failed", [])[:12]:
            _log_step(f"[ARCHPLAN]   {failure}", wf)
        return True
    _log_step(f"[ARCHPLAN] failed: {out['error']}", wf)
    if bool(step.get("optional", False)):
        _last_click_template_missed = True
        return True
    return False


XHAIR_RESUME_SOURCE = "the crosshair mode resuming"    # the trigger source of a continuation


def _tap_crosshair(x, y, name=None):
    """A crosshair tap of both modes: the short press and gap. (Navigation taps keep the normal ones.)"""
    from features import arch_crosshairs as xh
    return tap(int(x), int(y), jitter=3, hold_ms=xh.HOLD_MS, name=name, gap_ms=xh.GAP_MS)


def _crosshair_continuation() -> bool:
    """The running queue entry continues the crosshair mode instead of
    starting it. Read from the entry, not from a flag the step consumes: the
    engine takes the action lock at the first tap, so a step that waited for
    it (or came back "busy" or "paused") runs again from the top, and by then
    a consumed flag made the continuation look like a new Run (2026-12-27).
    A Run click on a waiting continuation makes the entry manual: a new Run."""
    with _manual_lock:
        entry = _triggers.get("arch_crosshairs")
        return (entry is not None and entry["state"] == "running"
                and entry["source"] == XHAIR_RESUME_SOURCE)


def _step_arch_crosshairs(step: dict, wf: dict) -> bool:
    """Park on the Archaeology Digsite and tap the crosshairs for `minutes`
    (default 10, at most 15), then back to the mine (features/arch_crosshairs.py).

    **The bot does not mine for the whole of it**: this is a bounded exclusive
    mode, not a background watcher. It ends early on a pause, a cancel or a due
    prestige, and it ends the session rather than skipping a tap whenever a
    frame does not prove the Digsite tab."""
    global _last_click_template_missed
    from features import arch_crosshairs
    screen, _tap, sleep = _game_io()

    def tap_(x, y, name=None):
        return tap(int(x), int(y), jitter=3, name=name)

    def prestige_due():
        """Any queued prestige ends the session, not only an urgent one: a
        Run-now click queues `auto_prestige` at normal priority, so it is in
        workflows_waiting and not in the urgent snapshot (CodeRabbit, PR
        #193). A prestige is never delayed by this mode."""
        waiting = (getattr(state, "workflows_waiting", None) or ())
        urgent = (getattr(state, "workflows_waiting_urgent", None) or ())
        return "auto_prestige" in waiting or "auto_prestige" in urgent

    def yield_when():
        """Another workflow wants the lock, so end this slice and give it back.

        The engine takes the action lock at a run's first tap and holds it for
        the whole run, so without this a ten minute session blocks every other
        workflow for ten minutes. Same signal `transmute_hold.blocked` uses.
        """
        return bool(getattr(state, "workflows_waiting", None)
                    or getattr(state, "workflows_waiting_urgent", None))

    # The MODE's deadline, not this slice's: set once by the Run that starts
    # the mode, then every slice runs for whatever is left of it. The time
    # limit is the only bound the owner kept (2026-12-27), so only a new Run
    # may ever set one - a continuation that arrives late ENDS the mode
    # instead of starting a fresh window (CodeRabbit #240).
    minutes = float(step.get("minutes") or arch_crosshairs.DEFAULT_MINUTES)
    minutes = max(0.0, min(minutes, arch_crosshairs.MAX_MINUTES))
    resuming = _crosshair_continuation()
    until = getattr(state, "arch_crosshairs_until_ts", None)
    now = time.time()
    if resuming and (not until or now >= until):
        # Late continuation: the deadline passed while it waited for the lock,
        # or a pause cleared it. Either way the mode is over.
        state.arch_crosshairs_until_ts = None
        _log_step("[XHAIR] crosshair mode done: "
                  + ("the time was up while the next slice waited for the lock" if until
                     else "a pause ended it while the next slice waited"), wf)
        return True
    if state.automation_paused:
        # "Pause after current" ends the mode outright. A continuation must
        # never come back to life after the unpause.
        state.arch_crosshairs_until_ts = None
        _log_step("[XHAIR] crosshair mode not started: the bot is paused", wf)
        return True
    if not until or now >= until:
        until = now + minutes * 60.0
        state.arch_crosshairs_until_ts = until
        _log_step(f"[XHAIR] crosshair mode for {minutes:.0f} min, in slices: "
                  f"it steps aside for other workflows and resumes", wf)
    left = max(0.0, until - now)

    out = arch_crosshairs.session(
        screen, tap_, sleep, lambda m: _log_step(m, wf),
        minutes=left / 60.0,
        cancelled=_cancelled, prestige_due=prestige_due, yield_when=yield_when,
        hit_tap=_tap_crosshair)
    if out["taps"]:
        _note_hit(f"{out['taps']} crosshair tap(s) in {out['seconds']:.0f}s")
    if out.get("ended_on") not in (None, "mine"):
        # Left in a menu: the run failed, whatever the session managed to tap.
        state.arch_crosshairs_until_ts = None
        _log_step(f"[XHAIR] ended on {out['ended_on']}, not the mine", wf)
        return False

    def _left():
        return (getattr(state, "arch_crosshairs_until_ts", None) or 0) - time.time()

    if out.get("resumable") and _left() > 1.0:
        # Pace a slice that achieved nothing, so a Digsite that will not open
        # cannot spin through the window re-navigating. Not a cap: the
        # deadline is still the only thing that ends the mode.
        if not out["taps"]:
            time.sleep(min(arch_crosshairs.IDLE_BACKOFF_S, max(0.0, _left())))
    # Re-read after the backoff: the sleep can take the deadline with it, and
    # a continuation queued with no time left would be a slice that does
    # nothing but re-navigate (CodeRabbit #240).
    remaining = _left()
    if out.get("resumable") and remaining > 1.0:
        _log_step(f"[XHAIR] slice ended ({out['ended']}); {remaining:.0f}s of the "
                  f"mode left, queueing the next slice", wf)
        queue_run("arch_crosshairs", source=XHAIR_RESUME_SOURCE)
    else:
        state.arch_crosshairs_until_ts = None
        if out.get("resumable"):
            _log_step("[XHAIR] crosshair mode done: the time was up", wf)
    return True


def _step_arch_crosshairs_fast(step: dict, wf: dict) -> bool:
    """Tap the Digsite's crosshairs on the emulator's frame stream, for
    spending banked seconds (features/arch_crosshairs_fast.py).

    Owner 2026-12-28: "No stepping aside for this one. Take lock until done.
    However if the screen navigates away, it can fully abort." So one session
    holds the action lock to its end, a waiting workflow (a prestige too) waits,
    and nothing resumes it. Leaving the Digsite by hand is the off switch;
    a pause and a cancel end it as well.

    Owner 2026-12-29: with Auto on, the `digsite_open` watcher starts it while
    the Digsite shows. Such a run does not open the page and, when the screen
    leaves the Digsite, does not go back to the mine either."""
    from features import arch_crosshairs
    from features import arch_crosshairs_fast as fast
    screen, tap_, sleep = _game_io()

    def log(message):
        _log_step(message, wf)

    why = "the bot is paused" if state.automation_paused else fast.unavailable()
    if why:
        log(f"[XHAIR] instant crosshair mode not started: {why}")
        return False
    navigate = _current_run_origin("arch_crosshairs_fast") != "watcher"
    if not navigate:
        take_lock()        # no navigation tap takes it, and the first crosshair may be minutes away
    out = arch_crosshairs.session(
        screen, tap_, sleep, log, minutes=float(step.get("minutes") or fast.DEFAULT_MINUTES), cancelled=_cancelled,
        watch=lambda record, why_stop: fast.watch(record, why_stop, _tap_crosshair, log), navigate=navigate)
    if out["taps"]:
        _note_hit(f"{out['taps']} crosshair tap(s) in {out['seconds']:.0f}s")
    if out["ended_on"] not in ("mine", arch_crosshairs.LEFT_ALONE):
        log(f"[XHAIR] ended on {out['ended_on']}, not the mine")
        return False
    return True


def _step_star_levels(step: dict, wf: dict) -> bool:
    """Buy the next level of every star that has collected enough of its stars
    (features/star_levels.py). Calculates from the Currencies panel's balances
    and the stats export; opens the Stargazing page only for a purchase and
    the panel at the earliest `min_read_s`, at the latest `max_read_s` after
    the last read. Never fails."""
    from features import star_levels
    screen, tap_, sleep = _game_io()

    def _opt(key, default):
        v = step.get(key)
        return default if v in (None, "") else float(v)

    bought = star_levels.tick(screen, tap_, sleep, lambda m: _log_step(m, wf),
                              min_read_s=_opt("min_read_s", star_levels.MIN_READ_S),
                              max_read_s=_opt("max_read_s", star_levels.MAX_READ_S), cancelled=_cancelled)
    if bought:
        _note_hit("star levels: " + ", ".join(bought))
    return True


def _step_agent_job(step: dict, wf: dict) -> bool:
    """Run the oldest waiting agent job (features/agent_jobs.py,
    docs/AGENT_JOBS.md): an agent's short, read-only visit to a game page.
    One job per run, so other work gets its turn in between. The job takes
    the action lock through `take_lock` before it starts, gives way to an
    urgent trigger between its own steps, and always tries to end on the
    mine. Never fails: a bad job is the agent's problem, and the workflow
    keeps running for the next one."""
    from features import agent_jobs
    screen, tap_, sleep = _game_io()

    def call_workflow(target):
        return _step_call_workflow({"type": "call_workflow", "target": target}, wf)

    io = {"screen": screen, "tap": tap_, "sleep": sleep, "call_workflow": call_workflow,
          "cancelled": _cancelled, "urgent": lambda: bool(_urgent_waiting(wf))}
    return agent_jobs.run_one(io, lambda message: _log_step(message, wf))


def _step_prestige_check(step: dict, wf: dict) -> bool:
    """Decide whether a prestige pays off now (features/run_tracker.py).
    Never fails: last_step_ok is true when a prestige is due."""
    global _last_click_template_missed
    from features import run_tracker

    def _opt(key, default):
        v = step.get(key)
        return default if v in (None, "") else float(v)

    from features import targets
    held = _live_target_hold() or _saved_target_enabled()
    if held:
        _log_step(f"[WF] prestige_check: held - targeted upgrade {held}", wf)
        _prestige_shadow(False, f"held - targeted upgrade {held}", step, wf, held=held)
        _last_click_template_missed = True
        return True
    ratio, min_stall = _opt("ratio", 0.08), _opt("min_stall_s", 120.0)
    if str(step.get("rule") or "stall").strip().lower() == "xp":
        return _prestige_check_xp(step, wf, ratio, min_stall, _opt)
    phase = ""
    if step.get("final_ratio") not in (None, ""):
        from features import floors
        if floors.final_stretch():
            ratio = _opt("final_ratio", ratio)
            min_stall = _opt("final_min_stall_s", min_stall)
            phase = "final stretch, "
    due, why = run_tracker.prestige_due(
        min_level=int(_opt("min_level", 50)), ratio=ratio,
        min_run_s=_opt("min_run_s", 600.0), min_stall_s=min_stall,
        max_stall_s=_opt("max_stall_s", 1800.0))
    due, why = _prestige_hold(due, f"{phase}{why}", wf)
    _log_step(f"[WF] prestige_check: {'DUE' if due else 'not due'} - {why}", wf)
    _prestige_shadow(due, why, step, wf)
    try:  # shadow only (2026-12-07): logged and kept for the run summary, never acts
        _pdue, pwhy = run_tracker.predict_due(ratio=ratio, min_level=int(_opt("min_level", 50)),
                                              min_run_s=_opt("min_run_s", 600.0))
        _log_step(f"[WF] prestige_check (shadow): {pwhy}", wf)
    except Exception as exc:
        _log_step(f"[WF] prestige_check (shadow) failed: {exc}", wf)
    if not due:
        _last_click_template_missed = True
    else:
        _note_hit("prestige due")
    return True


def _prestige_hold(due, why, wf, hard=False):
    """Owner 2026-12-11 (features/prestige_hold.py): a due prestige waits while
    the 3x Experience buff or a star buff shows or the XP bar is past half the
    level, up to PRESTIGE_HOLD_MAX_MIN per run; `hard` (PRESTIGE_MAX_LEVEL
    reached) is never held. Returns (due, why)."""
    from features import prestige_hold
    if not due:
        prestige_hold.not_due()
        return due, why
    try:
        hold, text = prestige_hold.check(hard=hard)   # once-lines go to bot.log ([PRESTIGE])
    except Exception as exc:   # a hold failure never blocks the prestige
        _log_step(f"[WF] prestige_check: hold check failed ({type(exc).__name__}: {exc})", wf)
        return due, why
    if text:
        why = f"{why}; {text}"
    return (False, why) if hold else (due, why)


SHADOW_HEARTBEAT_S = 1800.0
_shadow_state = {"key": None, "journaled": 0.0}


def reset_prestige_shadow_for_tests():
    """Forget the shadow cadence (tests)."""
    _shadow_state.update(key=None, journaled=0.0)


def _prestige_shadow(check_due, check_why, step, wf, held=""):
    """Phase 5: the prestige table (features/policy/prestige.py) decides the
    same check in shadow, logs `[PRESTIGE] shadow: <result> (<why>); check:
    <result>` and journals stage `prestige`. It never changes the step's
    answer and never raises; phase 5b (after the coordinator compares both
    over a prestige and a never run) makes the step return this answer.

    Cadence (review P3): auto_prestige runs every 60 s, so a record per check
    would fill the shared decisions journal and rotate out arbiter records.
    A record and a log line are written only when the answer changes (shadow
    result, reason kind or live result), plus one heartbeat per 30 min. A new
    disagreement changes the answer, so it is logged at once; while it
    persists every check logs a line (the journal stays on the change and
    heartbeat cadence)."""
    try:
        from features import arbiter
        from features import prestige_hold
        from features.policy import prestige as prestige_policy
        from features.policy import strategy

        record = strategy.current()
        # Review P3: the live check in this same step has just read the
        # hold reasons (it captures when it has to). Reuse them instead of
        # answering "unknown" without a screen, or an XP-bar hold would read
        # as a disagreement in the 5b comparison.
        live = prestige_hold.last_reasons()
        beliefs = prestige_policy.gather(
            step, target_hold=held, exp_stock_value=_exp_stock(),
            live_reasons=None if live is None else live[0],
            live_source="" if live is None else live[1])
        result, why = prestige_policy.decide(beliefs, record)
        key = (result, prestige_policy.why_kind(why), bool(check_due))
        changed = key != _shadow_state["key"]
        heartbeat = beliefs.now - _shadow_state["journaled"] >= SHADOW_HEARTBEAT_S
        disagree = (result == prestige_policy.DUE) != bool(check_due)
        if not (changed or heartbeat or disagree):
            return
        try:
            bot_log(f"[PRESTIGE] shadow: {result} ({why}); "
                    f"check: {'due' if check_due else 'not due'}", "TXT")
        except Exception:
            pass
        if changed or heartbeat:
            try:
                entry = prestige_policy.shadow_record(
                    check_due, check_why, result, why, beliefs, record, beliefs.now)
                entry["why_kind"] = key[1]
                entry["heartbeat"] = bool(heartbeat and not changed)
                arbiter.write_journal(entry)
            except Exception:
                pass
            _shadow_state.update(key=key, journaled=beliefs.now)
    except Exception as exc:
        _log_step(f"[WF] prestige_check (shadow) failed: {type(exc).__name__}: {exc}", wf)


PRESTIGE_EXP_OUT = 60        # Exp charges below this count as out (~45 s of auto-fire)


def _exp_stock():
    """Latest Exp Bomb charge count (floor manager reads, at most 5 min old)."""
    from features import metrics
    v = metrics.latest("bombs.exp", max_age_s=300)
    try:
        return None if v is None else int(float(v))
    except (TypeError, ValueError):
        return None


def _prestige_check_xp(step, wf, ratio, min_stall, _opt):
    """Owner 2026-12-08: prestige by the XP bar (run_tracker.predict_due):
    due once the next level is further away than ratio x run time at the
    current XP rate (measured under one auto-fire bomb). No final-stretch
    discount. Without a rate (a bomb switch, a restart) the stall rule with
    the plain ratio decides; max_stall_s stays as a safety net."""
    global _last_click_template_missed
    from features import run_tracker
    from features.policy import strategy
    min_level, min_run = int(_opt("min_level", 50)), _opt("min_run_s", 600.0)
    prestige = strategy.current().prestige
    target, top, source = prestige.at_level, prestige.latest_level, prestige.source
    if target:
        # Owner 2026-12-08: a level picked offline; the run's interruptions
        # (manual play, star watching, bomb toggling) do not move it.
        snap = run_tracker.snapshot()
        best, stall = snap["best_level"], snap["stall_s"]
        due = best >= target and (snap["run_s"] or 0) >= min_run
        why = f"target level {target} ({source}): level {best}"
        if due and top > target:
            # Owner 2026-12-09 21:40: between the target and PRESTIGE_MAX_LEVEL keep
            # levelling while the Exp Bomb has charges (the hold's XP rate drops ~7x
            # without it); the cap splits a stockpile over several runs.
            exp = _exp_stock()
            if best >= top:
                why = f"{why}, max level {top} (PRESTIGE_MAX_LEVEL)"
            elif exp is not None and exp < PRESTIGE_EXP_OUT:
                why = f"{why}, Exp Bomb out ({exp} charges < {PRESTIGE_EXP_OUT})"
            else:
                due = False
                why = (f"{why}, buffer to {top} while the Exp Bomb lasts "
                       f"({'unread' if exp is None else exp} charges)")
        if not due and stall is not None and stall >= _opt("max_stall_s", 1800.0):
            due, why = True, f"{why}; stalled longer than {_opt('max_stall_s', 1800.0) / 60:.0f} min"
        due, why = _prestige_hold(due, why, wf, hard=bool(top > target and best >= top))
        _log_step(f"[WF] prestige_check: {'DUE' if due else 'not due'} - {why}", wf)
        _prestige_shadow(due, why, step, wf)
        if not due:
            _last_click_template_missed = True
        else:
            _note_hit("prestige due")
        return True
    due, why = run_tracker.predict_due(ratio=ratio, min_level=min_level, min_run_s=min_run)
    if due is None:
        due, swhy = run_tracker.prestige_due(min_level=min_level, ratio=ratio, min_run_s=min_run,
                                             min_stall_s=min_stall, max_stall_s=_opt("max_stall_s", 1800.0))
        why = f"{why}; stall rule: {swhy}"
    elif not due:
        snap = run_tracker.snapshot()
        if snap["stall_s"] is not None and snap["stall_s"] >= _opt("max_stall_s", 1800.0):
            due, why = True, f"{why}; stalled longer than {_opt('max_stall_s', 1800.0) / 60:.0f} min"
    due, why = _prestige_hold(due, why, wf)
    _log_step(f"[WF] prestige_check: {'DUE' if due else 'not due'} - {why}", wf)
    _prestige_shadow(due, why, step, wf)
    if not due:
        _last_click_template_missed = True
    else:
        _note_hit("prestige due")
    return True


def _live_target_hold() -> str:
    """The hold this process set (`state.target_hold`), if a workflow that runs
    the list is still switched on.

    `_saved_target_enabled` below has applied that rule since PR #173, but the
    live hold was honoured unconditionally, so switching the workflow off left
    it holding: nothing clears `state.target_hold` except targets.release /
    yield_floor, and a workflow that no longer runs cannot call either. Live
    2026-12-26: the owner switched target_upgrade off at 08:33:55
    ("[WORKFLOWS] 'target_upgrade' Auto off (strategy)") and prestige_check
    still logged "held - targeted upgrade triple_contract_chance" twelve more
    times until a restart wiped the in-process state at 08:42:25, with no
    "[TARGET] released" line anywhere. That made the documented contract -
    "Turning the workflow, the step or the target off frees prestige" - true
    only across a restart.
    """
    from features import target_queue
    name = getattr(state, "target_hold", "") or ""
    # Same rule, same place: an empty list means no workflow runs the list.
    return name if name and target_queue.workflows_running_it() else ""


def _saved_target_enabled() -> str:
    """The target saved as armed in temp/targets.json, if that target is
    switched on and a workflow that runs the list (step `build_targets`) is
    too. Covers the first minutes after a bot
    restart, before the target step has run once and set the hold again
    (2026-12-03 20:35: Auto-Prestige ran 24 s before it and threw away
    10 min of Obsidian). Also a target that gave up its floor to a star buff
    or the Veinmorpher (targets.yield_floor) stays saved and keeps holding.
    Turning the workflow, the step or the target off frees prestige."""
    from features import target_queue, targets
    name = targets._armed_saved()
    # `workflows_running_it` applies the enabled toggle itself (one rule, one
    # place): an empty list means no workflow runs the target list.
    if not name or not target_queue.workflows_running_it():
        return ""
    try:
        return name if target_queue.find(name) else ""
    except Exception:
        return name          # an unreadable list keeps the hold


def _step_mark_prestige(step: dict, wf: dict) -> bool:
    """Tell the run tracker that a prestige just happened (new run)."""
    from features import run_tracker
    run_tracker.mark_prestige()
    try:
        from features import floors
        floors.reset_after_prestige()
        from features import targets
        targets.reset_after_prestige()
        from features import detect_floor
        detect_floor.reset_after_prestige()
        from features import econ
        econ.reset_after_prestige()
        from features import prestige_hold
        prestige_hold.reset()   # the hold clock is per run
    except Exception as exc:
        _log_step(f"[WF] mark_prestige: floors reset failed: {exc}", wf)
    _log_step("[WF] mark_prestige: new run started", wf)
    return True


def _step_floor_auto(step: dict, wf: dict) -> bool:
    """Switch the floor Auto toggle (auto-descend) on. Never fails the
    workflow: a hidden toggle (menu open, not on the mine) is logged and
    skipped. Owner 2026-12-08: first step of the prestige, so floor Auto is
    already on when the new run starts on floor 1 and the early floors clear
    while the Prestige page is still open buying PP upgrades."""
    from features import floor_auto
    img, _, _ = get_screen(getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr"), max_age=0.0, force=True, color=True)
    on, pos = floor_auto._read(img)
    if on is None:
        _log_step("[WF] floor_auto: toggle not visible -> skipped", wf)
        return True
    if on:
        _log_step("[WF] floor_auto: already on", wf)
        return True
    if not tap(int(pos[0]), int(pos[1]), jitter=3):
        _log_step("[WF] floor_auto: tap failed", wf)
        return True
    after = None

    def _switched(img):
        nonlocal after
        if img is None:
            return False
        try:
            after, _pos = floor_auto._read(img)
        except Exception:
            after = None
        return after is True

    # 2026-12-14: poll the toggle read (0.8 s in all before); timeout unchanged.
    # `cancelled` keeps the old `_interruptible_sleep` exit (review).
    poll_frames(lambda: get_screen(getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr"), max_age=0.0,
                                   force=True, color=True)[0],
                _switched, 0.8, sleep=_interruptible_sleep, cancelled=_cancelled)
    _log_step(f"[WF] floor_auto: switched on" if after else f"[WF] floor_auto: still not on after the tap (read: {after})", wf)
    return True


def _game_io():
    """screen / tap / sleep callables for the helpers in features/floors.py
    and features/catcher.py (fresh colour frames in the workflow slot)."""
    slot = getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr")

    def screen():
        img, _, _ = get_screen(slot, max_age=0.0, force=True, color=True)
        return img
    return screen, (lambda x, y: tap(int(x), int(y), jitter=3)), _interruptible_sleep


def _step_exp_autofire(step: dict, wf: dict) -> bool:
    """Auto-fire slot (features/floors.py): the bomb is the strategy table's
    pick (features/policy/autofire.py, phase 3c). `tiers`, `resource_bombs`
    and `resource_min` are the step's parameters for that table; `bomb`
    (exp / plenty / transmuter / veinmorph) forces one bomb; "before_prestige"
    forces the strategy's prestige bomb (buy.prestige_bomb). Never fails."""
    from features import floors
    from features.policy import strategy
    screen, tap_, sleep = _game_io()
    tiers = floors.parse_tiers(step.get("exp_floor_tiers")) if step.get("exp_floor_tiers") else floors.EXP_FLOOR_TIERS
    if strategy.current().bombs.exp.rule == "tiers_happybot":
        tiers = floors.happybot_tiers()   # owner 2026-12-11: the Exp Bomb from a World 1 floor
    resource_bombs = step.get("resource_bombs", True) is not False
    rmin = step.get("resource_min")
    resource_min = None if rmin in (None, "") else floors.EXCESS if str(rmin).strip() == floors.EXCESS else int(rmin)
    try:  # features/arbiter.py: the beliefs the check started from, so the
        from features import beliefs   # journal can tell a stale memory from a screen read
        params = {"tiers": tiers, "resource_bombs": resource_bombs, "resource_min": resource_min}
        pre = beliefs.snapshot(step=params)
    except Exception:
        pre = None
    force = str(step.get("bomb") or "").strip() or None   # e.g. the prestige's Transmuter
    if force == "before_prestige":   # the strategy's prestige bomb (buy.prestige_bomb, owner 2026-12-14)
        force = (strategy.current().buy.before_prestige or (None,))[0]
    result = floors.manage_autofire(screen, tap_, sleep, lambda m: _log_step(m, wf), tiers=tiers,
                                    resource_bombs=resource_bombs, resource_min=resource_min, force=force)
    _log_step(f"[WF] exp_autofire: {result}", wf)
    try:  # phase 4d suits: the interim pair switcher (live, SUIT_SWITCH), and
        # nothing else - see the block below for why the protocol is settled
        # exactly once, by `manage_autofire`.
        # The step runs under the workflow's action lock (this module's header):
        # no re-acquire here, threading.Lock is not reentrant, and the interim's
        # queued floor_manager run waits its turn like any other run.
        from features import drone_suits
        log = lambda m: _log_step(m, wf)
        blocked = ("paused" if getattr(state, "automation_paused", False)
                   else "prestige" if force or floors.prestige_runs() else "")
        # Phase 4d suits: the protocol's ONE decision per step is
        # `manage_autofire`'s, called just above. It holds the floor and the
        # hold fact, so its guard 1 (a guessed floor keeps the suits) cannot be
        # bypassed by a second `settle` with fewer facts - the audit B2 defect:
        # that second call passed no floor, so once SUIT_PROTOCOL_ACTUATE was
        # on it would answer and act on a guessed floor (and two calls could
        # restart the pair's hold clock with different wants).
        if not drone_suits.protocol_actuate_enabled():
            # The interim is the live actuator here: it runs first and the
            # protocol's shadow is journalled by the floor check above, in its
            # own try, so a surprise in the strategy must never skip the live
            # switch for this step (Sonnet on PR #13).
            suits = "off"
            if drone_suits.switch_enabled():
                suits = drone_suits.manage_pair(floors._applied, screen, tap_, sleep, log, blocked=blocked)
                if suits in ("switched", "failed"):
                    _log_step(f"[WF] suits: interim {suits}", wf)
                if suits.startswith(("next try", "failed")):
                    delay = drone_suits.queue_when_due(lambda: queue_run("floor_manager", priority="normal", expires_s=120,
                                                                          source="suit pair due"))
                    if delay is not None:
                        _log_step(f"[WF] suits: interim {suits}; floor manager queued in {delay:.0f} s", wf)
            _log_step(f"[WF] suits: interim {suits}", wf)
    except Exception as exc:
        _log_step(f"[WF] suits: error {exc}", wf)
    if pre is not None:
        try:  # the step never fails because of the shadow check
            from features import arbiter
            arbiter.shadow_check(pre, params, result, lambda m: _log_step(m, wf))
        except Exception:
            pass
    if str(result).startswith("switched"):
        _note_hit(f"auto-fire {result}")
    return True


FLOOR_RECHECK_WARN_AFTER = 5     # consecutive failed reads after a resume


def _floor_recheck_failed(reason: str, wf: dict):
    """Count a failed post-resume read and warn once after the threshold.
    The flag stays set (no timeout): the warning explains the frozen floor
    claims, and a later successful read clears both fields."""
    if not getattr(state, "floor_recheck_now", False):
        return
    count = int(getattr(state, "floor_recheck_failures", 0) or 0) + 1
    state.floor_recheck_failures = count
    if count < FLOOR_RECHECK_WARN_AFTER or getattr(state, "floor_recheck_warning", ""):
        return
    warning = (f"floor re-read after a pause failed {count} times ({reason}); "
               "floor moves and holds wait for the panel")
    state.floor_recheck_warning = warning
    _log(f"[FLOOR] WARNING: {warning}", wf)


def _floor_recheck_succeeded():
    state.floor_recheck_failures = 0
    state.floor_recheck_warning = ""


def _step_floor_confirm(step: dict, wf: dict, at_once: bool = False) -> bool:
    """Floor Select read when the tracked floor (features/detect_floor.py)
    has been unknown or stale for `min_stale_s` (default 60): opens the
    panel, reads the green button (note_panel, also an audit check) and
    closes it. Only on the mine; nothing to do while the floor is known.
    For floors whose picture cannot confirm them (after a restart,
    2026-12-04 21:36). `at_once` skips the wait: the floor actuator has a move
    to make and only the exact floor is missing (`_floor_for_move`). Never
    fails."""
    from features import detect_floor, floors
    wait = float(step.get("min_stale_s") or 60.0)
    stale = detect_floor.stale_for()
    forced = bool(getattr(state, "floor_recheck_now", False))   # resumed after a pause
    if stale < wait and not forced and not (at_once and stale > 0):
        current = getattr(state, "current_floor", None)
        _log_step(f"[WF] floor_confirm: floor known ({current})" if stale <= 0 else
                  f"[WF] floor_confirm: floor {current} unconfirmed for {stale:.0f}s "
                  f"(panel read from {wait:.0f}s)", wf)
        return True
    screen, tap_, sleep = _game_io()
    img = screen()
    if img is None or not floors.on_mine(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)):
        _floor_recheck_failed("mine HUD not visible", wf)
        _log_step("[WF] floor_confirm: skip (mine HUD not visible)", wf)
        return True
    opened = floors._open_panel(screen, tap_, sleep)
    if opened is None:
        _floor_recheck_failed("floor panel did not open", wf)
        _log_step("[WF] floor_confirm: floor panel did not open", wf)
        return True
    floor = detect_floor.note_panel(opened)
    tap_(*floors.PANEL_CLOSE)
    sleep(0.5)
    if floor is None:
        _floor_recheck_failed("floor panel unreadable", wf)
        _log_step("[WF] floor_confirm: panel floor unreadable", wf)
        return True
    state.floor_recheck_now = False
    _floor_recheck_succeeded()
    _log_step(f"[WF] floor_confirm: panel shows floor {floor} (was unknown/stale {stale:.0f}s"
              + (", re-read after a pause)" if forced else ")"), wf)
    return True


def _step_build_targets(step: dict, wf: dict) -> bool:
    """One pass over the build targets (features/target_queue.py): hold
    prestige, farm the costs of the first unfinished target on their best floor
    and buy it. Never fails.

    Owner 2026-12-27: a move the pass asks for is made now. The pass only
    states the wanted floor; the floor actuator moves the miner, and its
    workflow came by on a 30 s timer. A changed wish (another floor, or the
    floor given up) queues that workflow right behind this run."""
    from features import buff_zone, target_queue, targets
    if _current_run_origin(_run_top[0] or "target_upgrade", "timer") == "manual":
        targets.forget_waits()      # Run now means now, not at the end of a back-off
    screen, tap_, sleep = _game_io()
    before = getattr(state, "target_floor", None)
    target_queue.run(screen, tap_, sleep, lambda m: _log_step(m, wf), cancelled=_cancelled, hit=_note_hit)
    wanted = getattr(state, "target_floor", None)
    if wanted != before:
        # origin "watcher": dropped when the floor workflow's Auto is off.
        queue_run(buff_zone.FLOOR_WORKFLOW, priority="urgent", expires_s=60.0, origin="watcher",
                  source=f"build targets (floor {wanted or 'free'}, was {before or 'free'})")
    return True


def _claim_activity(claim):
    if claim is None:
        return ""
    if isinstance(claim, dict):
        return str(claim.get("activity") or "")
    return str(getattr(claim, "activity", "") or "")


def _claim_floor(claim):
    if claim is None:
        return None
    if isinstance(claim, dict):
        return claim.get("floor")
    return getattr(claim, "floor", None)


def _star_following_now(floors) -> bool:
    """The star step's `following` test before it reads the panel: `always`
    for stars/platinize, `after_world1` only after the climb floor, and the
    resolved veinmorph/delve_stars modes through `active_priority`. A mode
    that never follows stars (leveling, contracts without an excess
    Veinmorpher) must not open the panel on a free floor."""
    try:
        mode = floors.active_priority()
    except Exception:
        return False
    if mode in ("stars", "platinize"):
        return True
    if mode in ("progression", "pets", "happybot"):
        try:
            # owner 2026-12-15: a running star buff chases stars in pets too
            return bool(floors.climb_done() or floors.star_buff_active())
        except Exception:
            return False
    return False


def _star_signs_due(decision, now) -> bool:
    """A star claim is active, or the floor is free (climb / no claim) and the
    remembered list has no star floor worth going to (empty, or since
    2026-12-27 only maxed signs), and the list is old enough to re-read (the
    live `SIGN_RECHECK_S`, 600 s).
    `_sign_floors_ts` is 0 before the first successful panel look, so the
    first need reads once; a read that found no star floor is trusted for the
    same interval instead of opening the panel every step."""
    from features import floors
    from features.policy.activities import FREE
    if not hasattr(floors, "refresh_sign_floors"):
        return False                       # a test/stub floors seam
    claim = getattr(decision, "claim", None)
    claim_activity = _claim_activity(claim)
    star_claim = claim_activity in ("star_park", "star_follow")
    free_claim = claim is None or claim_activity == "climb" or _claim_floor(claim) == FREE
    if not star_claim and not free_claim and claim_activity in ("vein_spend", "target_farm"):
        # A star buff outranks these two (activities table order): a claim that
        # is only there because no star floor is known yet may read the signs.
        try:
            free_claim = _star_following_now(floors) and bool(floors.star_buff_active())
        except Exception:
            free_claim = False
    if not star_claim:
        # A target, delve, contract or prestige claim owns the floor: opening
        # the panel would tap over it (review follow-up 3).
        # `climb` is the free-floor fallback, not an owner: on a cold start
        # (empty list, no star known yet) the first pass must still read the
        # signs, exactly like the old step's first pass on a restart.
        if not free_claim:
            return False
    if not star_claim and getattr(floors, "_sign_floors", ()) \
            and (floors.star_target() is not None or not floors.star_sign_possible()):
        # Owner 2026-12-27: a list of maxed signs only, read early in the run,
        # is no reason to stop looking: it hid Orion (floors 65-75) for good.
        return False
    if not star_claim and not _star_following_now(floors):
        # Live only enters the star path in a mode that follows stars now.
        return False
    try:
        # `_sign_looked` also moves on a failed panel attempt (live set it
        # before opening), so a broken panel is retried on the next interval,
        # not on every step.
        read = float(getattr(floors, "_sign_floors_ts", 0.0) or 0.0)
        looked = float(getattr(floors, "_sign_looked", 0.0) or 0.0)
        last = max(read, looked)
        age = float(now) - last
    except (TypeError, ValueError):
        return True
    if star_claim and age >= SIGN_ROTATION_MIN_S and _sign_rotation_on_park(floors):
        return True        # the parked floor's sign moved: read the panel now
    if star_claim and age >= getattr(floors, "SIGN_RETRY_S", floors.SIGN_RECHECK_S) \
            and hasattr(floors, "signs_outgrown") and floors.signs_outgrown():
        return True        # about to chase a maxed star from an old, shallower list
    if age >= getattr(floors, "SIGN_RETRY_S", floors.SIGN_RECHECK_S) \
            and hasattr(floors, "signs_incomplete") and floors.signs_incomplete():
        return True        # the last read lacked a star that must be there (2026-12-27)
    if looked > read:
        # The last look failed (the panel did not open): retry soon, not
        # after the full re-read interval (2026-12-18).
        return age >= getattr(floors, "SIGN_RETRY_S", floors.SIGN_RECHECK_S)
    return age >= floors.SIGN_RECHECK_S


SIGN_ROTATION_MIN_S = 30.0   # a seen rotation re-reads at most this soon after the last look


def _sign_rotation_on_park(floors):
    """Owner 2026-12-13: re-read the signs right after a rotation. The star
    stream frames feed the parked floor's HUD sign box to the watch list's
    `sign_rotation` watcher (floors.sign_rotation_check); its hit queues
    floor_manager. Here: a rotation was seen and the miner is still on the
    parked floor."""
    if not hasattr(floors, "sign_rotation_seen"):
        return False
    try:
        from features import detect_floor
        parked = getattr(floors, "_parked_floor", None)
        here = detect_floor.known_floor()
        if parked is None or here is None or int(here) != int(parked):
            return False
        if floors.sign_rotation_seen():
            _log("[FLOORS] the parked floor's sign changed (rotation seen on the HUD): reading the signs now")
            return True
    except Exception:
        return False
    return False


def _log_buff_no_park(claim, pre, floors, decision, now, wf):
    """Owner 2026-12-15: a running star buff with no star_park claim must say
    why. One line per 60 s; never raises."""
    try:
        if not floors.star_buff_active() or _claim_activity(claim) in ("star_park", "star_follow"):
            return
        last = getattr(_log_buff_no_park, "ts", 0.0)
        if now - last < 60.0:
            return
        _log_buff_no_park.ts = now
        from features.policy import activities
        signs = tuple(getattr(floors, "_sign_floors", ()) or ())
        max_floor = activities._v(pre, "max_floor")
        _log_step(f"[WF] star buff running but the claim is {_claim_activity(claim) or 'none'}: "
                  f"known star floors {list(signs)}, signs read {now - float(getattr(floors, '_sign_floors_ts', 0.0) or 0.0):.0f}s ago, "
                  f"deepest floor {max_floor}, STAR_MAX_FLOOR {getattr(s, 'STAR_MAX_FLOOR', None)}, "
                  f"signs due {_star_signs_due(decision, now)}, star following {_star_following_now(floors)}", wf)
    except Exception:
        pass


def _floor_for_move(claim, pre, screen, tap_, wf) -> bool:
    """Read the floor panel now when `claim` wants a move and only the exact
    current floor is missing. True when the floor is known afterwards.

    Live 2026-12-27 15:57: the target claimed floor 85, the picture of floor 73
    stopped matching 3 s later, and the actuator held ("guessed floor") for two
    ticks until a look happened to match again: 84 s. `floor_confirm` could not
    help sooner: it waits for 60 s of staleness and runs after the actuator, so
    even its read only served the next tick. The rule that a guess never moves
    the miner stays; this gets the read the rule asks for. A resume after a
    pause keeps its own path (`floor_recheck_now`)."""
    from features.actuators import floor as floor_actuator
    if floor_actuator.plan(claim).kind != floor_actuator.MOVE \
            or floor_actuator._exact_floor(pre) is not None \
            or getattr(state, "automation_paused", False) \
            or getattr(state, "smart_craft_trip", None) \
            or getattr(state, "floor_recheck_now", False) \
            or not (callable(screen) and callable(tap_)):
        return False
    from features import detect_floor
    _step_floor_confirm({}, wf, at_once=True)
    return detect_floor.known_floor() is not None


def _step_star_floor(step: dict, wf: dict) -> bool:
    """Phase 4b: apply the activity claim through the floor actuator.

    The step keeps its old name and parameters so existing workflow JSON
    keeps validating; the claim (not the step mode) decides the floor now.
    Never fails."""
    import time
    from features import arbiter, beliefs, floor_auto, floors
    from features.actuators import floor as floor_actuator
    from features.policy import activities
    screen, tap_, sleep = _game_io()
    # Audit N2: on a fresh process `_blocked()` reads "waiting for the first
    # floor claim after the start" for the whole BOOT_CLAIM_WAIT_S, so
    # `floor_auto.check_once` never reaches its own restore. This step is the
    # first floor decision after a start, so the saved target hold is
    # published here, before the snapshot and before any claim is computed; a
    # trip or the owner's pause defers it (unlatched) as before. Without it
    # the first claim on a restart is `climb`, which switches Auto on and lets
    # the miner climb off a target floor (2026-12-03 21:25).
    floor_auto.restore_target_once()
    # The Deep Delve latch moves here, once per check and before the snapshot
    # that reads it. `active_priority` returns before its own `delve_on()` call
    # with the combo rows on, and `delve_active` asks only once delve owns the
    # floor, so the latch stayed off and delve never claimed (2026-12-28).
    try:
        floors.delve_on()
    except Exception as exc:
        _log_step(f"[WF] Deep Delve state not updated ({type(exc).__name__}: {exc})", wf)
    # Review follow-up 1 (CR F7): a failed snapshot must not leave `pre`
    # unbound when the claim path runs. There is no strategy or cfg without
    # it, so the step leaves the floor exactly as it is and says why.
    try:
        pre = beliefs.snapshot()
    except Exception as exc:
        _log_step(f"[WF] floor claim skipped: beliefs unavailable "
                  f"({type(exc).__name__}: {exc})", wf)
        return True
    shadow = lambda res: arbiter.shadow_star(pre, res, lambda m: _log_step(m, wf))  # noqa: E731
    now = time.time()
    try:
        decision = arbiter.decide(pre, now, claim_memory=activities.memory())
        # Phase 4b parity: the live star step re-read the floor panel every
        # SIGN_RECHECK_S while following. The claim path must do the same, or
        # a deeper star floor is never learned after the last look.
        if _star_signs_due(decision, now) \
                and not getattr(state, "automation_paused", False) \
                and not getattr(state, "smart_craft_trip", None) \
                and callable(screen) and callable(tap_):
            refreshed = floors.refresh_sign_floors(screen, tap_, sleep,
                                                   lambda m: _log_step(m, wf))
            if refreshed is not None:
                pre = beliefs.snapshot()
                now = time.time()
                decision = arbiter.decide(pre, now,
                                          claim_memory=activities.memory())
                _log_step(f"[WF] star floor signs refreshed: {refreshed}", wf)
        if _floor_for_move(decision.claim, pre, screen, tap_, wf):
            # The claim may have been chosen from the guess: decide again.
            pre = beliefs.snapshot()
            now = time.time()
            decision = arbiter.decide(pre, now, claim_memory=activities.memory())
        claim = decision.claim
        _log_buff_no_park(claim, pre, floors, decision, now, wf)
        result = floor_actuator.reconcile(claim, pre, screen, tap_, sleep,
                                          lambda m: _log_step(m, wf), now)
        # The claim memory is written by the actuator, and only for a claim it
        # actually applied (audit B3). Remembering here stored a contract hold
        # for a paused tick, a resume without a read floor or a refused queue,
        # and that phantom hold then outranked the star and target claims for
        # up to 45 s.
        where = (claim or {}).get("activity") if isinstance(claim, dict) else getattr(claim, "activity", "")
        where = where or "none"
        _log_step(f"[WF] floor claim: {where} -> {result}", wf)
    except Exception as exc:
        _log_step(f"[WF] floor claim failed: {type(exc).__name__}: {exc}", wf)
        result = f"error: {type(exc).__name__}"
    shadow(result)
    # Review follow-up 1 (CR F4): only an actual move is a watch hit; an
    # "on floor" confirmation is not a move.
    if str(result).startswith("moved"):
        _note_hit(f"floor claim: {result}")
    return True


def _lit_buttons(img_bgr, roi, min_red):
    """Centres of bright red (affordable) buttons inside roi, top to bottom.
    Lit buy buttons are about BGR (42, 30, 166), unaffordable ones (21, 15, 83)
    (Prestige page and Upgrades list, 2026-12-02)."""
    x1, y1, x2, y2 = (int(v) for v in roi)
    area = img_bgr[y1:y2, x1:x2].astype(int)
    b, g, r = area[..., 0], area[..., 1], area[..., 2]
    mask = ((r >= min_red) & (g < 80) & (b < 90) & (r > g + 80)).astype(np.uint8)
    count, _labels, stats, cents = cv2.connectedComponentsWithStats(mask, 8)
    found = []
    for i in range(1, count):
        x, y, w, h, a = stats[i]
        # Buttons are about 120 x 78 px and solid (fill 0.86); the red Tier 2
        # artifact card around its green Maxed button is 207 x 183, fill 0.59.
        if 60 <= w <= 180 and 35 <= h <= 120 and a >= 1500 and a >= 0.7 * w * h:
            found.append((int(cents[i][0]) + x1, int(cents[i][1]) + y1))
    return sorted(found, key=lambda p: p[1])


def _step_tap_lit_buttons(step: dict, wf: dict) -> bool:
    """Tap bright red (affordable) buttons inside `roi`, one per fresh
    screenshot, until none is left or `max_taps` is reached. Without
    `confirm_roi` it also stops when the same button stays lit after three
    taps; with it (a balance display such as the PP counter) it keeps buying
    while that region changes and stops after two taps that changed nothing
    (a button that stays affordable after a purchase, like Summon Artifact,
    is bought again). Never fails; last_step_ok is true when at least one
    button was tapped."""
    global _last_click_template_missed
    roi = [int(v) for v in step.get("roi") or (0, 0, 900, 1600)]
    max_taps = int(step.get("max_taps") or 10)
    min_red = int(step.get("min_red") or 130)
    wait_s = float(step.get("wait_s") if step.get("wait_s") not in (None, "") else 0.7)
    confirm = step.get("confirm_roi")
    confirm = [int(v) for v in confirm] if confirm else None
    taps, same, unchanged, before = 0, {}, 0, None
    while taps < max_taps and not _cancelled():
        img, _, _ = get_screen(getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr"),
                               max_age=0.0, force=True, color=True)
        if img is None:
            break
        if confirm and before is not None:
            # A purchase changes the balance shown in confirm_roi (e.g. PP).
            cx1, cy1, cx2, cy2 = confirm
            now = cv2.cvtColor(img[cy1:cy2, cx1:cx2], cv2.COLOR_BGR2GRAY).astype(float)
            if now.shape == before.shape and float(np.abs(now - before).mean()) < 2.0:
                unchanged += 1
                if unchanged >= 2:
                    _log_step("[WF] tap_lit_buttons: two taps without a change in confirm_roi -> stopping", wf)
                    break
            else:
                unchanged = 0
        lit = _lit_buttons(img, roi, min_red)
        if not lit:
            break
        x, y = lit[0]
        key = (x // 20, y // 20)
        same[key] = same.get(key, 0) + 1
        if not confirm and same[key] > 3:
            _log_step(f"[WF] tap_lit_buttons: button at ({x},{y}) stays lit -> stopping", wf)
            break
        if confirm:
            cx1, cy1, cx2, cy2 = confirm
            before = cv2.cvtColor(img[cy1:cy2, cx1:cx2], cv2.COLOR_BGR2GRAY).astype(float)
        _log_step(f"[WF] tap_lit_buttons: lit button at ({x},{y}) -> tap", wf)
        if not tap(x, y, jitter=4):
            break
        taps += 1
        _interruptible_sleep(wait_s)
    _log_step(f"[WF] tap_lit_buttons: {taps} tap(s) in roi {roi}", wf)
    if not taps:
        _last_click_template_missed = True
    return True


def _row_state(img, gray, cy, bx1, bx2, min_red, locked_path):
    """State of the buy button in the row centred at cy: 'lit' (affordable),
    'locked' ("Need 1 of Previous Upgrade"), 'unaffordable' (dark red,
    about BGR 21, 15, 83) or 'maxed' (green Maxed)."""
    if _lit_buttons(img, (bx1, cy - 60, bx2, cy + 60), min_red):
        return "lit"
    if locked_path and find_template(gray, locked_path, roi=(bx1 - 60, max(0, cy - 55), bx2 + 20, cy + 55),
                                     threshold=0.85)["found"]:
        return "locked"
    band = img[max(0, cy - 60):cy + 60, bx1:bx2].astype(int)
    b, g, r = band[..., 0], band[..., 1], band[..., 2]
    dim = int(((r >= 60) & (r < min_red) & (g < 45) & (b < 55) & (r > g + 40)).sum())
    return "unaffordable" if dim >= 3000 else "maxed"


def _row_level(img, cy):
    """The level ("4" of "4/11") in the level box of the row centred at cy, or None."""
    from core.digit_reader import read_text
    text = read_text(img, (590, cy - 34, 708, cy - 4), "hud")
    if text and text.count("/") == 1 and text.split("/")[0].isdigit():
        return int(text.split("/")[0])
    return None


def _record_row_level(name, img, cy, row_state):
    """Metric `contract.<row>` = its level box ("4/11") or the row state."""
    try:
        from core.digit_reader import read_text
        from features import metrics
        key = "contract." + name.rsplit("/", 1)[-1].replace("_tpl", "")
        level = None if row_state == "locked" else read_text(img, (590, cy - 34, 708, cy - 4), "hud")
        metrics.record(key, level or row_state)
    except Exception as exc:  # metrics must never break buying
        bot_log(f"[METRIC] contract level not recorded: {exc}", "TXT")


# Bomb panel slots (centre of the icon) for the counts read by read_metrics.
_BOMB_SLOTS = {"gem": (139, 1131), "cherry": (231, 1131), "battery": (320, 1131), "d20": (411, 1131),
               "basic": (140, 1231), "chain": (232, 1231), "exp": (412, 1231), "mega": (501, 1231),
               "infinity": (591, 1231)}


# The Contracts page header, "Contract 988": the contract in progress, so 987 are
# completed. Its box shrinks with the number; below three digits the box borders
# fall inside the ROI and read as separate "?" marks. A "?" touching the number
# is an unread digit and rejects the read.
_CONTRACT_HEADER_ROI = (345, 116, 555, 150)
_CONTRACT_HEADER_RE = re.compile(r"(?:\?\s+)?Contract\s+([1-9]\d*)(?:\s+\?)?")


def _contracts_completed(img):
    """Contracts completed this run from the Contracts page header, or None."""
    from core import mono_text
    text, _score = mono_text.read_line(img, _CONTRACT_HEADER_ROI, "large")
    match = _CONTRACT_HEADER_RE.fullmatch((text or "").strip())
    return int(match.group(1)) - 1 if match else None


def _step_read_metrics(step: dict, wf: dict) -> bool:
    """Read numbers from the current page and record them (features/metrics.py).
    kind: "gems" (HUD, any page with the top bar; `label` adds gems_<label>,
    and label "after_bombs" also records gems_from_bombs against the last
    "before_bombs"), "bombs" (bomb panel open: charge counts of the bombs in
    _BOMB_SLOTS; Plenty, Mega and Transmute sit at their cap and their art
    hides the digits), "gold" (HUD gold balance; `label` records
    gold_<label>; label "after_X" also records against the last "before_X"
    gold_from_sell (X sell) or gold_spent_X, and "after_buy_all" counts a
    Buy All pass for BUY_ALL_PASSES), "pickaxe" (Upgrades page scrolled to the top:
    the Upgrade Pickaxe level box), "contracts" (Contracts page: contracts
    completed this run, `contracts_completed`). Never fails; unreadable values are
    skipped."""
    from core.digit_reader import read_fraction, read_gold, read_int
    from features import metrics
    kind = str(step.get("kind") or "gems")
    img, _, _ = get_screen(getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr"), max_age=0.0, force=True, color=True)
    if img is None:
        _log_step("[WF] read_metrics: no screenshot", wf)
        return True
    if kind == "gems":
        gems = read_int(img, (560, 40, 668, 72), "hud")
        if gems is None:
            _log_step("[WF] read_metrics: gems unreadable", wf)
            return True
        metrics.record("gems", gems)
        label = str(step.get("label") or "").strip()
        if label:
            metrics.record(f"gems_{label}", gems, log=False)
            if label == "after_bombs":
                before = metrics.latest("gems_before_bombs")
                if isinstance(before, int):
                    metrics.record("gems_from_bombs", gems - before)
    elif kind == "bombs":
        found = {}
        for name, (cx, cy) in _BOMB_SLOTS.items():
            value = read_int(img, (cx - 38, cy + 22, cx + 42, cy + 46), "cnt")
            if value is not None:
                found[name] = value
                label = str(step.get("label") or "").strip()
                metrics.record(f"bombs_{label}.{name}" if label else f"bombs.{name}", value, log=False)
        _log_step(("[BUFFZONE] " if str(step.get("label") or "").startswith("buffzone") else "[METRIC] ")
                  + "bombs " + (str(step.get("label") or "") + " " if str(step.get("label") or "").startswith("buffzone") else "")
                  + (" ".join(f"{k}={v}" for k, v in found.items()) or "unreadable"), wf)
    elif kind == "gold":
        if str(step.get("label") or "").strip() == "after_buy_all":
            from features import econ
            econ.note_buy_all()          # BUY_ALL_PASSES counts the passes here
            _log_step(f"[ECON] Buy All pass done ({econ.summary()})", wf)
        gold = read_gold(img)
        if gold is None:
            _log_step("[WF] read_metrics: gold unreadable", wf)
            return True
        label = str(step.get("label") or "").strip()
        metrics.record(f"gold_{label}" if label else "gold", gold)
        if label.startswith("after_"):
            # "after_X" against the last "before_X": gold_from_sell for the sale,
            # gold_spent_X for purchases (owner 2026-12-09: Buy All spend vs prestige sale)
            key = label[len("after_"):]
            before = metrics.latest(f"gold_before_{key}", max_age_s=120)
            if isinstance(before, (int, float)):
                if key == "sell":
                    metrics.record("gold_from_sell", gold - before)
                else:
                    metrics.record(f"gold_spent_{key}", before - gold)
    elif kind == "pickaxe":
        level = read_fraction(img, (690, 312, 815, 342), "hud")
        if level is None:
            _log_step("[WF] read_metrics: pickaxe level unreadable", wf)
            return True
        metrics.record("pickaxe_level", f"{level[0]}/{level[1]}")
    elif kind == "contracts":
        completed = _contracts_completed(img)
        if completed is None:
            _log_step("[WF] read_metrics: contract count unreadable", wf)
            return True
        metrics.record("contracts_completed", completed)
    else:
        _log_step(f"[WF] read_metrics: unknown kind '{kind}'", wf)
    return True


def _step_buy_rows(step: dict, wf: dict) -> bool:
    """Buy rows of a scrolling list by their label templates, top to bottom.

    `templates` is comma-separated and must follow the on-screen order. A plain
    entry is bought up: tapped while its button stays lit (Buy 1 mode), at most
    `max_taps_per_row` times; an entry ending in "@5" only up to level 5 (its
    level box, read before each tap). An entry ending in "@unlock" gets one level, and
    only while the row below it shows `locked_template` (the Contracts page
    unlocks each row after one level of the row above; 2026-12-03). With
    `strict_order` the step ends at the first row that cannot be bought yet
    (locked or unaffordable), so rows further down never spend the balance a
    higher row is waiting for. Scroll the list to the top first. Never fails;
    last_step_ok is true when every entry was handled (no strict stop, end of
    list or missing screenshot), so a following `if last_step_ok` can run a
    lower-priority pass.

    `hidden_maxed`: the game can hide maxed rows. A row whose label is not on
    screen while a later entry's label is counts as maxed (rows keep their
    order), and at the end of the list the remaining entries do too.
    Locked rows stay visible, so strict stops still work.

    `stop_below_locked`: rows unlock strictly top to bottom, so a visible
    locked badge means every row below it is locked. When the entry being
    hunted is not on screen it is below the viewport, so the step stops
    instead of scrolling on (owner 2026-12-26: "the first locked message
    should be sufficient").

    A row already seen
    in an earlier frame is never counted as hidden: a scroll that carried it
    under the header (a 350 px drag can move the list almost a screen) is
    undone with a drag back down (2026-12-09: Super Star Spawn 0/7 was
    skipped that way, so Base Game Speed stayed locked behind it). A row
    seen too low for its checks gets a half-length scroll. A row that vanishes
    right after our own tap was bought to its max (2026-12-09 20:09: Exp Gain
    maxed, then 15 drags back down looking for it), and a row gets at most
    two drags back."""
    global _last_click_template_missed

    def tpl(name):
        p = name if name.startswith("workflows/") else f"workflows/{name}"
        return p if p.lower().endswith((".png", ".jpg", ".bmp")) else p + ".png"

    raw = step.get("templates") or ""
    raw = raw.split(",") if isinstance(raw, str) else raw
    entries, caps = [], {}   # caps: entry index -> level to stop at ("@5", owner 2026-12-09)
    for item in (str(t).strip() for t in raw):
        if item:
            name, _, mode = item.partition("@")
            mode = mode.strip().lower()
            caps[len(entries)] = int(mode) if mode.isdigit() else None
            entries.append((name.strip(), mode == "unlock"))
    locked_name = str(step.get("locked_template") or "").strip()
    locked_path = tpl(locked_name) if locked_name else None
    rx1, ry1, rx2, ry2 = (int(v) for v in (step.get("roi") or (0, 500, 900, 1390)))
    bx1, bx2 = int(step.get("button_x1") or 640), int(step.get("button_x2") or 870)
    thr = float(step.get("threshold") or 0.85)
    min_red = int(step.get("min_red") or 130)
    max_scrolls = int(step.get("max_scrolls") or 12)
    max_taps = int(step.get("max_taps_per_row") or 25)
    area = tuple(int(v) for v in (step.get("area") or (850, 420, 900, 1380)))
    distance = int(step.get("distance_px") or 350)
    duration = int(step.get("duration_ms") or 900)
    wait_s = float(step.get("wait_s") if step.get("wait_s") not in (None, "") else 0.7)
    strict = bool(step.get("strict_order", False))
    hidden_maxed = bool(step.get("hidden_maxed", False))
    # Owner 2026-12-26: "prevent the contracts buy process from scrolling down
    # to the bottom needlessly. The first locked message should be sufficient."
    # The Contracts page unlocks strictly top to bottom, so a visible locked
    # badge means every row BELOW it is locked too. When the row we are hunting
    # is not on screen it is below the viewport (the step scrolls to the top
    # first and only ever walks down), so a badge in view puts it behind a
    # locked row and no further scrolling can help. Default off: only the
    # contracts passes set it, so no other workflow changes behaviour.
    stop_below_locked = bool(step.get("stop_below_locked", False))
    # Where the next row's locked label sits, relative to a row centre. The
    # normal row pitch on the Contracts page is 189 px, but a section header
    # ('World 2 Upgrades') between two rows pushes the next label to dy=270,
    # and need_previous_tpl is 61 px tall, so it spans 816..876 below a label
    # at 576 and did not fit a window ending at cy+290. An @unlock row read
    # 'below = False' as 'the next row is open already' and was walked past
    # untapped: that is why 10x Craft Chance, the last World 1 row, stayed at
    # 0/6 with 21k contract points banked (owner 2026-12-26). 340 clears the
    # header gap and still excludes the row after next (dy 378, bottom 408).
    next_row = (60, 340)
    slot = getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr")
    i, taps, row_taps, scrolls, prev, stop, img = 0, 0, 0, 0, None, "", None
    seen = set()        # entries whose label was on screen since the last scroll-free tap
    looked_at = {}      # entry -> the scroll count when we first looked for it
    # The hidden-maxed rule anchors on a LATER entry's label, so it can never
    # fire for the last entry: `entries[i + 1:]` is empty. The end-of-list test
    # below should catch that, but it compares a pixel band over the animated
    # mine, which the list is drawn on top of. Live 2026-12-26, once the ladder
    # unlocked and Base Game Speed reached its cap and vanished, every pass
    # burned all 15 scrolls looking for it and bought nothing. Give the last
    # entry a small budget of its own, then treat it like any other hidden
    # maxed row. Bounded by construction, with no pixel threshold to tune.
    LAST_ENTRY_SCROLLS = 3
    backs = {}          # entry -> drags back down so far (at most 2)
    short = False       # the current entry was seen too low: next scroll is half length
    while i < len(entries) and not _cancelled():
        if img is None:  # a new frame only after a tap or a scroll
            img, _, _ = get_screen(slot, max_age=0.0, force=True, color=True)
            if img is None:
                stop = "no screenshot"
                break
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        name, unlock = entries[i]
        looked_at.setdefault(i, scrolls)
        m = find_template(gray, tpl(name), roi=(rx1, ry1, rx2, ry2), threshold=thr)
        low = ry2 - (next_row[1] if unlock else 20)
        if m["found"]:
            seen.add(i)
        short = bool(m["found"]) and m["cy"] > low
        if m["found"] and m["cy"] <= low:
            cy = m["cy"]
            state_ = _row_state(img, gray, cy, bx1, bx2, min_red, locked_path)
            if unlock and state_ != "locked":
                below = find_template(gray, locked_path, roi=(bx1 - 60, cy + next_row[0], bx2 + 20, cy + next_row[1]),
                                      threshold=0.85)["found"] if locked_path else False
                if not below or row_taps >= 1:
                    i, row_taps = i + 1, 0  # the next row is open already
                    continue
            cap = caps.get(i)
            if cap is not None and state_ == "lit":
                level = _row_level(img, cy)
                if level is not None and level >= cap:
                    _record_row_level(name, img, cy, state_)
                    _log_step(f"[WF] buy_rows: '{name}' at level {level} (>= {cap})", wf)
                    i, row_taps = i + 1, 0
                    continue
            if state_ == "lit" and row_taps < max_taps:
                _log_step(f"[WF] buy_rows: '{name}'{' (unlock)' if unlock else ''} -> tap", wf)
                x, y = _lit_buttons(img, (bx1, cy - 60, bx2, cy + 60), min_red)[0]
                # Owner 2026-12-26: exempt from the stuck-click detector. Buying
                # a row up to max_taps_per_row is 15-25 taps on one button by
                # design, which is what EXCLUDED_SCOPES is for; the step bounds
                # itself, so it cannot hammer a dead button. The taps are still
                # recorded for the flight recorder, just not counted.
                with stuck_guard.scope("buy_rows"):
                    bought = tap(x, y, jitter=4, name=f"buy_rows:{name}")
                if bought:
                    taps += 1
                row_taps += 1
                # 2026-12-09 20:09: a row bought to its max vanishes at once
                # (hidden maxed); gone after our own tap is not "scrolled past"
                seen.discard(i)
                _interruptible_sleep(wait_s)
                img = None
                continue
            if not unlock:
                _record_row_level(name, img, cy, state_)
            if state_ in ("locked", "unaffordable") and strict:
                stop = f"'{name}' {state_}"
                break
            if state_ != "lit":
                _log_step(f"[WF] buy_rows: '{name}' {state_}", wf)
            i, row_taps = i + 1, 0
            continue
        if not m["found"] and i in seen and backs.get(i, 0) < 2 and scrolls < max_scrolls:
            backs[i] = backs.get(i, 0) + 1
            # seen before, now scrolled past (under the header): back down
            _log_step(f"[WF] buy_rows: '{name}' scrolled out of view -> back down", wf)
            if not scroll("down", area=area, distance=distance // 2, duration_ms=duration):
                # A failed drag must never count: `scrolls` feeds both the
                # budget and LAST_ENTRY_SCROLLS below, so counting one would
                # let three broken swipes declare an unbought row maxed.
                stop = f"scroll down failed before '{name}'"
                break
            scrolls += 1
            prev = None
            _interruptible_sleep(0.8)
            img = None
            continue
        spent = scrolls - looked_at.get(i, scrolls)
        last_entry_done = i == len(entries) - 1 and spent >= LAST_ENTRY_SCROLLS
        if hidden_maxed and not m["found"] and (last_entry_done or any(
                find_template(gray, tpl(later), roi=(rx1, ry1, rx2, ry2), threshold=thr)["found"]
                for later, _u in entries[i + 1:])):
            why = f" after {spent} scroll(s), last in the list" if last_entry_done else ""
            _log_step(f"[WF] buy_rows: '{name}' not shown (maxed, hidden){why}", wf)
            i, row_taps = i + 1, 0
            continue
        # The last entry needs its hidden-maxed patience first (2026-12-26):
        # a final row the game hides at its cap looks exactly like a row below
        # a locked badge, because the locked rows sit at the bottom of the list
        # and are in view whenever the end of it is. See the note on the stop.
        last_entry_waiting = i == len(entries) - 1 and hidden_maxed and not last_entry_done
        if stop_below_locked and not last_entry_waiting and not m["found"] and locked_path and find_template(
                gray, locked_path, roi=(rx1, ry1, rx2, ry2), threshold=0.85)["found"]:
            # Rows unlock top to bottom, so nothing below this badge can be
            # bought and scrolling further only costs drags. This sits after
            # the hidden-maxed test so a maxed row is still skipped, and
            # before the scroll so the drag never happens.
            #
            # `not m["found"]` is load-bearing. A row that IS on screen but
            # sits below `low` takes neither branch above and falls through to
            # here; it only needs the half-length scroll at the bottom of the
            # loop to make room for its below-row check. Without this guard the
            # pass stopped on it instead: live 2026-12-26 11:13:24, two levels
            # into a fresh ladder, "'super_crit_chance_tpl' is below a locked
            # row" at 0 scrolls, where that row had just been unlocked by the
            # tap above it. A genuinely locked row is caught accurately by the
            # `state_ == "locked"` strict stop, which reads that row's own box.
            #
            # `last_entry_waiting` is load-bearing for the same reason, at the
            # other end of the list. Base Game Speed is the last entry of the
            # contracts pass 1 and the row that pass exists to max; the game
            # hides it at its cap, and the locked rows (Supernova and below) are
            # in view whenever the bottom of the list is. So from 2026-12-26
            # 11:08 every pass after the max reported "'base_game_speed_tpl' is
            # below a locked row" instead of "not shown (maxed, hidden)". That is
            # a stop, so `last_step_ok` was false and contracts pass 2 - the vein,
            # Super Star Spawn and Rainbow Floor Multi rows - never ran once: zero
            # taps on all four across both log files, 11,131 points unspent with
            # rows costing 63-85 available. It also held the 2-minute cadence (the
            # `defer` to 10 min is in the same branch), so each pass spent 6 drags
            # to buy nothing.
            stop = f"'{name}' is below a locked row"
            break
        band = gray[ry1:ry2, rx1:rx2].astype(float)
        if prev is not None and float(np.abs(band - prev).mean()) < 2.0:
            if hidden_maxed:
                _log_step(f"[WF] buy_rows: '{name}' and later rows not shown (maxed, hidden)", wf)
                break
            stop = f"end of list before '{name}'"
            break
        if scrolls >= max_scrolls:
            stop = f"{max_scrolls} scrolls before '{name}'"
            break
        prev = band
        if not scroll("up", area=area, distance=distance // 2 if short else distance,
                      duration_ms=duration):
            # Same rule as the recovery drag: a drag that never reached the
            # device moved nothing, so it is not evidence about the list.
            stop = f"scroll up failed before '{name}'"
            break
        scrolls += 1
        _interruptible_sleep(0.8)
        img = None
    tail = f"; stopped: {stop}" if stop else ""
    _log_step(f"[WF] buy_rows: {taps} purchase(s), {scrolls} scroll(s){tail}", wf)
    if stop or _cancelled():
        _last_click_template_missed = True
    return True


# ---- Gold economy (owner 2026-12-09, features/econ.py) ----
_SELL_TPL = "workflows/menu/this_prestige/sell/"
_SELL_LIST_ROI = (40, 170, 860, 1380)
_SELL_LOCK_DY = 19          # the row's lock box: x 80, 19 px below its "Sell <ore> for:" line
_SELL_ALL = ("workflows/menu/this_prestige/sell/sell_all_label_tpl.png", (380, 1380, 640, 1480), 170, -19)
# Two variants: the centred label shifts with the "+15% > +30%" text and the
# half-resolution glyphs render differently (0.81 across, <= 0.57 other rows).
_EXP_GAIN_TPLS = ("workflows/menu/this_prestige/upgrades/exp_gain_label_tpl.png",
                  "workflows/menu/this_prestige/upgrades/exp_gain_label_b_tpl.png")
_EXP_GAIN_THR = 0.75
EXP_GAIN_MAX_TAPS = 100
_UPGRADES_LIST_ROI = (40, 170, 860, 1395)
_UPGRADES_SCROLL_AREA = (850, 250, 900, 1350)


def _fresh_gray(slot=None):
    img, _, _ = get_screen(slot or getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr"), max_age=0.0, force=True,
                           color=True)
    return img, (cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None)


def _tap_template(gray, path, roi, thr, name, dx=0, dy=0):
    m = find_template(gray, path, roi=roi, threshold=thr) if gray is not None else {"found": False}
    if not m.get("found"):
        return False
    return bool(tap(m["cx"] + dx, m["cy"] + dy, jitter=3, name=name))


def _step_sell_surplus(step: dict, wf: dict) -> bool:
    """Sell page open (settings SELL_SURPLUS): lock every row, unlock the
    World 2 rows of econ.surplus_for_pass() (one tap on each row's lock box;
    the World 2 quick jump first, one scroll for the lower rows), then Sell
    All (arm + confirm) when a row was unlocked. Locked rows (World 1:
    contract bars; rows still to craft) keep their ore for the Craft All
    that follows. With settings SELL_MODE "targets", an ore listed in
    SELL_BAR_TARGETS stays locked until its bars reach the target
    (econ.apply_bar_targets); entries no unfinished upgrade target needs are
    ignored (owner 2026-12-19). An ore whose bar an unfinished upgrade target
    needs is never unlocked (econ.apply_target_holds, owner 2026-12-18) unless
    its bars reached its SELL_BAR_TARGETS number (the excess), nor
    a row the fresh panel read shows with 0 ore (econ.drop_empty).
    Records gold_from_surplus. Never fails."""
    from core.digit_reader import read_gold
    from features import econ, metrics
    ores = econ.surplus_for_pass()
    ores, held = econ.apply_target_holds(ores)
    if held:
        _log_step("[SELL] kept for targets: " + "; ".join(f"{ore} ({why})" for ore, why in held), wf)
    ores, kept = econ.apply_bar_targets(ores)
    if kept:
        _log_step("[SELL] kept by SELL_BAR_TARGETS: " + "; ".join(f"{ore} ({why})" for ore, why in kept), wf)
    if econ.sell_mode() == "targets":
        stale = econ.active_bar_targets()[1]
        if stale:
            _log_step("[SELL] SELL_BAR_TARGETS entries no unfinished target needs (sold as surplus): "
                      + ", ".join(stale), wf)
    ores, empty = econ.drop_empty(ores)
    if empty:
        _log_step("[SELL] no ore, row left locked: " + ", ".join(empty), wf)
    img, gray = _fresh_gray()
    if gray is None:
        _log_step("[SELL] no screenshot", wf)
        return True
    if not _tap_template(gray, _SELL_TPL + "lock_all_tpl.png", (100, 1380, 330, 1470), 0.85, "sell:lock_all"):
        _log_step("[SELL] Lock All button not found: nothing sold", wf)
        return True
    _interruptible_sleep(0.8)
    if not ores:
        _log_step(f"[SELL] rows locked; nothing to sell yet ({econ.summary()})", wf)
        return True
    img, gray = _fresh_gray()
    if _tap_template(gray, _SELL_TPL + "quick_jump_w2_tpl.png", (420, 95, 600, 175), 0.85, "sell:quick_jump_w2"):
        _interruptible_sleep(1.0)
    todo, unlocked = list(ores), []
    for page in range(3):
        img, gray = _fresh_gray()
        if gray is None:
            break
        for ore in list(todo):
            m = find_template(gray, f"{_SELL_TPL}row_{ore.lower()}_tpl.png", roi=_SELL_LIST_ROI, threshold=0.88)
            if m.get("found") and m["cy"] + _SELL_LOCK_DY < _SELL_LIST_ROI[3] - 10:
                tap(80, m["cy"] + _SELL_LOCK_DY, jitter=3, name=f"sell:unlock_{ore.lower()}")
                todo.remove(ore)
                unlocked.append(ore)
                _interruptible_sleep(0.4)
        if not todo or _cancelled():
            break
        scroll("up", area=(850, 420, 900, 1350), distance=500, duration_ms=600)
        _interruptible_sleep(0.9)
    if not unlocked:
        _log_step(f"[SELL] no surplus row found ({', '.join(ores)})", wf)
        return True
    img, gray = _fresh_gray()
    before = read_gold(img) if img is not None else None
    path, roi, dx, dy = _SELL_ALL
    armed = _tap_template(gray, path, roi, 0.9, "sell:sell_all", dx, dy)
    _interruptible_sleep(0.8)
    img, gray = _fresh_gray()
    sold = armed and _tap_template(gray, path, roi, 0.9, "sell:sell_all", dx, dy)
    _interruptible_sleep(1.2)
    img, _gray = _fresh_gray()
    after = read_gold(img) if img is not None else None
    gain = (after - before) if before is not None and after is not None else None
    if gain is not None:
        metrics.record("gold_from_surplus", gain, log=False)
    _log_step(f"[SELL] unlocked {', '.join(unlocked)}"
              f"{' (not found: ' + ', '.join(todo) + ')' if todo else ''}; Sell All "
              f"{'done' if sold else 'NOT confirmed'}; gold {before} -> {after}", wf)
    return True


def _find_exp_gain(gray):
    """Best match of the Experience Gain label variants (found / cx / cy)."""
    best = {"found": False, "score": 0.0}
    for path in _EXP_GAIN_TPLS:
        m = find_template(gray, path, roi=_UPGRADES_LIST_ROI, threshold=_EXP_GAIN_THR)
        if m.get("found") and m.get("score", 0) > best.get("score", 0):
            best = m
    return best


def _exp_gain_level_at(img, ly):
    """Level of the Exp Gain row whose label is at y=ly: its level box above
    the row ("14/100"); 0 when no box is drawn (a row at level 0 has none);
    None when a box is there but unreadable."""
    from core.digit_reader import read_text
    # 2026-12-09 21:38: the box went unreadable around level 18; a looser
    # glyph score is the fallback (the "/97" cap must still read as a number)
    for min_score in (0.8, 0.6):
        for dy in (64, 61, 67, 58):
            text = read_text(img, (690, ly - dy, 815, ly - dy + 32), "hud", min_score=min_score)
            if text and text.count("/") == 1 and text.split("/")[0].isdigit() \
                    and text.split("/")[1].isdigit():
                return int(text.split("/")[0])
    box = img[max(0, ly - 70):ly - 30, 690:815]
    if box.size and float((box.max(axis=2) < 40).mean()) > 0.95:
        return 0
    return None


def _save_unread_frame(img):
    """Keep the frame of an unreadable Exp Gain box for new digit templates."""
    try:
        path = str(Path(s.TEMP_DIR) / "exp_gain_unread.png")
        cv2.imwrite(path, img)
    except Exception:
        pass


_UPGRADES_TOP_SWIPES = 16
_UPGRADES_TOP_SWIPE_MS = 900   # a slow drag: the list follows it ~1:1


def _same_list_view(img, previous):
    """Two frames of the Upgrades list show the same rows (no scroll between)."""
    from features import upgrades_nav
    return upgrades_nav.same_list_view(img, previous)


def _upgrades_to_top():
    """Swipe the Upgrades list up to the World 2 heading or its top, at most
    _UPGRADES_TOP_SWIPES; a missing frame counts as no view. The game keeps the
    list where the last scan left it, late in a run up to ~11000 px from the top
    in the blank space below the last rows (2026-12-14 21:41).
    The top: the scrollbar thumb at the track's top (upgrade_rows.scroll_thumb),
    or, without a thumb, a frame matching the one before twice in a row (a
    dropped swipe is one still view). Blank frames below the rows look alike,
    so the thumb decides wherever it is seen: a thumb that moved is no still view.
    The swipes are slow drags: the list follows a slow drag about 1:1, a fast
    fling only ~300 px of 1000 (measured 2026-12-14 21:50).
    Stops early once the "World 2 Upgrades" heading is in view: the scan
    reads downwards from it. A drag still settling after the check moves the
    heading down at most to its place at the list top (y ~632 with World 1
    maxed); if the rows above it fill the screen there, the scan's frames
    find it on the way down, as when the swipes end at the top.
    False when cancelled (CodeRabbit: no swipe after a cancel)."""
    from features import upgrades_nav

    def frame():
        img, _gray = _fresh_gray()
        return img

    return upgrades_nav.to_top(frame, scroll, _interruptible_sleep,
                               cancelled=_cancelled, log=lambda m: _log_step(m))


def _step_read_upgrade_rows(step: dict, wf: dict) -> bool:
    """Upgrades page open (owner 2026-12-14, Dwarf quest data): scroll to the
    top of the list, read frames downwards (each ~4 rows lower) until the
    "World 2 Upgrades" heading, then the unlocked World 2 rows below it until
    a frame shows none (the locked rows follow) or the list ends; at most
    `frames` (default 12). Names every full row by its icon and bar icon and
    reads its level box and its two cost lines (features/upgrade_rows.py). One
    record per call in temp/upgrade_rows.jsonl with the level, the floor and
    the costs (owner 2026-12-15), metric w2_upgrade_levels (the named World 2
    rows' summed levels) and a log line that names the rows whose next level
    the costs show short of bars or of gold (the record's gold is the scan
    frame's HUD gold, the screen the cost lines were read from). Read-only
    (scrolls, never taps a Buy); never fails."""
    from core.digit_reader import read_gold
    from features import econ, metrics, upgrade_rows
    frames = max(1, int(step.get("frames") or 12))
    label = str(step.get("label") or "")
    if _cancelled():
        return True
    if not _upgrades_to_top():
        return True
    _interruptible_sleep(0.4)
    library, caps = upgrade_rows.Library(), {}
    seen, images, costs = [], [], {}
    found, complete, previous, swiped, gold = False, False, None, True, None
    for i in range(frames):
        if _cancelled():
            break
        img, _gray = _fresh_gray()
        if img is None:
            break
        images.append(img)
        if previous is not None and _same_list_view(img, previous):
            # the swipe moved nothing: the list ended, or the game dropped the
            # swipe (floor loads drop input). One more swipe tells them apart
            # (review P3).
            if _cancelled():
                break
            retried = scroll("up", area=_UPGRADES_SCROLL_AREA, distance=650, duration_ms=600)
            _interruptible_sleep(0.9)
            if _cancelled() or retried is False or not swiped:
                break               # CodeRabbit: a failed swipe or a cancel is no list end (partial)
            again, _gray = _fresh_gray()
            if again is None:
                break
            if _same_list_view(again, previous):
                complete = found    # the list ended (two submitted swipes moved nothing)
                break
            img = again
            images[-1] = img
        previous = img
        # the frame's own HUD gold (review, CodeRabbit 2026-12-15): the record's
        # `gold` used to be metrics.latest("gold", 600 s), written by the level
        # scan and so possibly from before Buy All; the cost lines are read off
        # this screen, so the balance that judged them is read off it too
        hud = read_gold(img)
        if hud is not None:
            gold = hud
        if not found:
            heading = upgrade_rows.find_heading(img)
            if heading is not None:
                found = True
                rows = upgrade_rows.read_frame(img, library, below=heading, caps=caps, costs=costs)
                seen.append(rows)
                if not rows and heading < 1390 - 2 * upgrade_rows.ROW_MIN_H:
                    complete = True  # room for a row below the heading, none unlocked
                    break
        else:
            rows = upgrade_rows.read_frame(img, library, caps=caps, costs=costs)
            seen.append(rows)
            if not rows:
                complete = True      # past the unlocked rows: the locked ones follow
                break
        if i + 1 < frames:
            if _cancelled():
                break
            swiped = scroll("up", area=_UPGRADES_SCROLL_AREA, distance=650, duration_ms=600) is not False
            _interruptible_sleep(0.9)
    # complete: the heading was found and the unlocked rows below it were all
    # passed (a cancel, a failed frame or running out of frames leaves the
    # scan partial and uncounted)
    if not upgrade_rows.save_scan(images):
        _log_step("[UPGRADES] the scan frames could not be kept (temp/upgrade_rows)", wf)
    rows = upgrade_rows.merge(seen)
    if not rows:
        _log_step("[UPGRADES] no upgrade rows read", wf)
        return True
    # This run has an upgrade-row reading now (econ.w2_rows_unread), so the
    # once-per-run branch in craft_and_buy stops asking for another one. It is
    # the earlier reading that lets a later complete scan count a row the game
    # hides at its cap, which is why one scan per run is not optional.
    econ.note_row_scan()
    if isinstance(rows.get("w2_exp_gain"), int):
        # the Exp Bomb's gate (owner 2026-12-15): with Buy All every pass the
        # exp_gain step no longer runs, so the scan's reading is the source
        econ.note_exp_gain(rows["w2_exp_gain"])
    elif complete and not isinstance(rows.get("w2_exp_gain"), int):
        # review P3 (PR #79): a whole World 2 list without the row (or with it
        # unreadable) counts as a miss, so EXP_GAIN_GIVE_UP such scans release the gate (a row hidden
        # at its cap, an icon the library does not know) instead of holding
        # the Exp Bomb all run
        econ.note_exp_gain(None)
    try:
        from features.policy import strategy as _policy
        gate = int(_policy.current().bombs.exp.after_exp_gain or 0)
    except Exception:
        gate = 0
    if gate > 0:
        _log_step(f"[UPGRADES] Exp Bomb gate: Exp Gain {econ.exp_gain_level()}/{gate} -> "
                  f"{'open' if econ.exp_gain_at_least(gate) else 'held'}"
                  f"{' (released after misses)' if econ.released() else ''}", wf)
    try:
        deepest = econ.deepest_floor()
    except Exception:
        deepest = None
    level = metrics.latest("level", max_age_s=600)
    if gold is None:
        gold = metrics.latest("gold", max_age_s=600)   # every scan frame's HUD gold unread
    maxed = {}
    if complete:   # owner 2026-12-14: rows hidden at their cap still count
        try:
            from features import run_tracker
            maxed = upgrade_rows.maxed_rows(rows, caps, run_tracker.run_start_ts(), player_level=level)
        except Exception:
            maxed = {}
    rec = upgrade_rows.record(rows, label, level=level,
                              floor=metrics.latest("floor", max_age_s=600), deepest=deepest,
                              complete=complete, caps=caps, maxed=maxed,
                              gold=gold, costs=costs)
    if complete:
        metrics.record("w2_upgrade_levels", rec["w2_total"], log=False)
    listed = ", ".join(f"{n} {'?' if v is None else v}{'/' + str(caps[n]) if n in caps else ''}"
                       for n, v in sorted(rows.items()))
    if maxed:
        listed += "; maxed (hidden) " + ", ".join(f"{n} {v}" for n, v in sorted(maxed.items()))
    # owner 2026-12-15 (Dwarf quest data): say, for each read row, whether the
    # frame's own cost lines show the next level short of bars or of gold
    short = upgrade_rows.shortfall(costs, rec["gold"])
    if short:
        listed += "; next level short of " + ", ".join(f"{n} ({v})" for n, v in short.items())
    _log_step(f"[UPGRADES] {label or 'read'}{'' if complete else ' (partial)'}: World 2 levels {rec['w2_total']} at level {rec['level']}, "
              f"floor {rec['floor']} (deepest {deepest}); {listed}", wf)
    return True


def _step_exp_gain(step: dict, wf: dict) -> bool:
    """Upgrades page open (settings EXP_GAIN_TARGET): scroll to the bottom,
    find the Experience Gain row (scrolling back up), read its level and tap
    its Buy while lit (every affordable level, at most EXP_GAIN_MAX_TAPS). The level goes to
    features/econ.py (Exp Bomb gate, Buy All) and metrics exp_gain_level.
    Never fails."""
    from features import econ, metrics
    target = econ.target()
    scroll("up", area=_UPGRADES_SCROLL_AREA, distance=1000, duration_ms=300)
    for _ in range(3):
        _interruptible_sleep(0.3)
        scroll("up", area=_UPGRADES_SCROLL_AREA, distance=1000, duration_ms=300)
    _interruptible_sleep(1.0)
    m, img = {"found": False}, None
    for _ in range(7):
        img, gray = _fresh_gray()
        if gray is None:
            break
        m = _find_exp_gain(gray)
        if m.get("found") and 250 <= m["cy"] <= 1290:
            break
        m = {"found": False}
        if _cancelled():
            break
        scroll("down", area=_UPGRADES_SCROLL_AREA, distance=600, duration_ms=600)
        _interruptible_sleep(0.9)
    if not m.get("found") or img is None:
        econ.note_exp_gain(None)
        _log_step(f"[ECON] Exp Gain row not found ({econ.summary()})", wf)
        return True
    ly = m["cy"]
    level = _exp_gain_level_at(img, ly)
    if level is None:
        _save_unread_frame(img)
        econ.note_exp_gain(None)      # counts like a missing row: the gate opens after EXP_GAIN_GIVE_UP
    taps, estimated = 0, False
    # owner 2026-12-09 20:45 ("Wasn't enough taps!"): EXP_GAIN_TARGET is the gate
    # (Exp Bomb, Buy All); the step buys every affordable level (lit Buy).
    while level is not None and taps < EXP_GAIN_MAX_TAPS and not _cancelled():
        lit = _lit_buttons(img, (640, ly - 30, 870, ly + 75), 130)
        if not lit:
            break
        # one tap per level: name it by the level, or the stuck guard sees a click loop (20:41)
        tap(*lit[0], jitter=4, name=f"exp_gain:buy_level_{level + 1}")
        taps += 1
        _interruptible_sleep(0.5)
        img, gray = _fresh_gray()
        if gray is None:
            break
        m = _find_exp_gain(gray)
        if not m.get("found"):
            break
        ly = m["cy"]
        prev, level = level, _exp_gain_level_at(img, ly)
        if level is None:
            # a lit Buy was tapped: one level more (21:38: unread after 18 taps)
            _save_unread_frame(img)
            level, estimated = prev + 1, True
    if level is not None:
        econ.note_exp_gain(level)
        metrics.record("exp_gain_level", level, log=False)
    _log_step(f"[ECON] Exp Gain level {level if level is not None else 'unread'}"
              f"{' (estimated: box unreadable)' if estimated else ''} after {taps} buy tap(s), "
              f"target {target} ({econ.summary()})", wf)
    return True


# bomb_chain (owner 2026-12-05): one screenshot finds every bomb slot and the
# Fire All button (positions do not change within a run); the only wait is
# the selection check (_verify_bomb_selected), since the next tap after a
# Fire All is a selection that is verified anyway.
_BOMB_TEMPLATES = {"battery": ("Battery_bomb_tpl", 0.85), "gem": ("gem_bomb_tpl", 0.85),
                   "cherry": ("cherry_bomb_tpl", 0.75),   # its timer overlay lowers the score
                   "d20": ("D20_bomb_tpl", 0.85), "basic": ("basic_bomb_tpl", 0.85),
                   "mega": ("mega_bomb_tpl", 0.85), "infinity": ("infinity_bomb_tpl", 0.85),
                   "chain": ("chain_bomb_tpl", 0.85)}
_BOMB_PANEL_ROI = (100, 1080, 740, 1290)
_FIRE_ALL_TPL = ("workflows/bomb_interface/fire_all_bomb_tpl.png", (585, 1349, 733, 1464), 0.85)
_FIRE_ALL_MODE_TPL = ("workflows/bomb_interface/mode/fireall_mode_tpl.png", (590, 1290, 740, 1370), 0.8)


def _step_bomb_chain(step: dict, wf: dict) -> bool:
    """Fire All on each bomb of `bombs` ("battery,gem,cherry,battery,d20") in
    order, bomb panel open. One fresh frame locates the slots, the Fire All
    button and the Fire All mode icon (the step fails when the panel is not
    in Fire All mode: bomb_fire_mode_all sets it). Per bomb: tap the slot,
    verify the gold selection frame (one re-tap, else fail: a Fire All would
    fire the previous selection), arm + fire (`arm_interval_s`, 0.5), then
    `after_fire_s` (0.1). Gives way between bombs like any yield_urgent run."""
    names = [n.strip().lower() for n in str(step.get("bombs", "")).split(",") if n.strip()]
    unknown = [n for n in names if n not in _BOMB_TEMPLATES]
    if not names or unknown:
        _log_step(f"[WF] bomb_chain: bad bombs {unknown or names!r}", wf)
        return False
    img = _wf_screen(force=True)
    if img is None:
        _log_step("[WF] bomb_chain no screenshot", wf)
        return False
    mode = find_template(img, _FIRE_ALL_MODE_TPL[0], roi=_FIRE_ALL_MODE_TPL[1], threshold=_FIRE_ALL_MODE_TPL[2])
    fire = find_template(img, _FIRE_ALL_TPL[0], roi=_FIRE_ALL_TPL[1], threshold=_FIRE_ALL_TPL[2])
    if not mode["found"] or not fire["found"]:
        _log_step(f"[WF] bomb_chain: not in Fire All mode (mode icon {mode['score']:.2f}, "
                  f"Fire All button {fire['score']:.2f}) [FAIL]", wf)
        return False
    slots = {}
    for name in dict.fromkeys(names):
        tpl, thr = _BOMB_TEMPLATES[name]
        m = find_template(img, f"workflows/bomb_interface/{tpl}.png", roi=_BOMB_PANEL_ROI, threshold=thr)
        if not m["found"]:
            _log_step(f"[WF] bomb_chain: {name} not found (score={m['score']:.3f} thr={thr}) [FAIL]", wf)
            return False
        slots[name] = (m["cx"], m["cy"])
    j = int(step.get("jitter", getattr(s, "WORKFLOWS_TAP_JITTER_PX", 4)))
    arm = max(0.0, float(step.get("arm_interval_s") if step.get("arm_interval_s") not in (None, "") else 0.5))
    after = max(0.0, float(step.get("after_fire_s") if step.get("after_fire_s") not in (None, "") else 0.1))
    fx, fy = fire["cx"], fire["cy"]
    fired = []
    for i, name in enumerate(names):
        if _cancelled():
            return False
        urgent = _urgent_waiting(wf) if i else ()
        if urgent:
            _run_yield[0] = urgent
            _log(f"[WF] bomb_chain: urgent workflow(s) waiting {list(urgent)} -> yielding after {fired}", wf)
            return True
        x, y = slots[name]
        if not tap(x, y, jitter=j):
            return False
        if not _verify_bomb_selected(name, x, y, j, wf):
            return False
        if not _tap_sequence("fire_all", fx, fy, 2, arm, j, None):
            return False
        fired.append(name)
        _interruptible_sleep(after)
    _log_step(f"[WF] bomb_chain: Fire All on {', '.join(fired)}", wf)
    return True


def _step_read_currency_panel(step: dict, wf: dict) -> bool:
    """Read the mine HUD's "Currencies" panel (features/currency_panel.py):
    open it with the cart button, tap only the tabs named in `tabs` (a comma
    list of chests, ores_w1, ores_w2, ores_w3, stars; blank = all), read their
    rows and publish them to state.currency_panel (/api/state
    "currency_panel"). Starts and ends on the mine. Fails when the panel could
    not be read or closed again, or a tab name is unknown (the rows read are
    published either way); with `optional` it is skipped instead
    (last_step_failed is then true). `max_age_s`: tabs read within that many
    seconds (by any reader) are not read again (features/game_data.py)."""
    global _last_click_template_missed
    from features import currency_panel
    screen, tap_, sleep = _game_io()
    try:
        tabs = currency_panel.parse_tabs(step.get("tabs"))
    except ValueError as exc:
        _log_step(f"[CURRENCY] {exc}", wf)
        if bool(step.get("optional", False)):
            _last_click_template_missed = True
            return True
        return False
    max_age = step.get("max_age_s")
    if max_age not in (None, ""):
        # Shared reads (features/game_data.py): tabs another workflow read
        # within max_age_s are not read again; only the stale ones are.
        from features import game_data
        stale = game_data.stale_tabs(tabs, float(max_age))
        if not stale:
            ages = ", ".join(f"{tab} {int(game_data.tab_age_s(tab) or 0)}s" for tab in tabs)
            _log_step(f"[CURRENCY] fresh, shared read ({ages} old); not read again", wf)
            return True
        tabs = tuple(stale)
    result = currency_panel.scan(screen, tap_, sleep, lambda m: _log_step(m, wf),
                                 tabs=tabs, cancelled=_cancelled)
    if result["ok"]:
        _log_step("[CURRENCY] read " + ", ".join(
            f"{tab} ({len(result['dataset'].get(tab) or {})} rows)" for tab in result["tabs"]), wf)
        return True
    _log_step(f"[CURRENCY] read failed: {result['error']}", wf)
    if bool(step.get("optional", False)):
        _last_click_template_missed = True
        return True
    return False


_STEP_EXECUTORS = {
    "claim_founders": _step_claim_founders,
    "buy_lootbug": _step_buy_lootbug,
    "claim_freebies": _step_claim_freebies,
    "dismiss_notices": _step_dismiss_notices,
    "buy_rows": _step_buy_rows,
    "sell_surplus": _step_sell_surplus,
    "exp_gain": _step_exp_gain,
    "read_upgrade_rows": _step_read_upgrade_rows,
    "read_currency_panel": _step_read_currency_panel,
    "read_metrics": _step_read_metrics,
    "exp_autofire": _step_exp_autofire,
    "star_floor": _step_star_floor,
    "build_targets": _step_build_targets,
    "floor_confirm": _step_floor_confirm,
    "tap_roi": _step_tap_roi,
    "tap_xy": _step_tap_xy,
    "tap_while_lit": _step_tap_while_lit,
    "swipe": _step_swipe,
    "click_template": _step_click_template,
    "click_rotating": _step_click_rotating,
    "wait": _step_wait,
    "wait_stable": _step_wait_stable,
    "defer": _step_defer,
    "read_number": _step_read_number,
    "use_items": _step_use_items,
    "item_cooldown": _step_item_cooldown,
    "rainbow_check": _step_rainbow_check,
    "call_workflow": _step_call_workflow,
    "trigger_workflow": _step_trigger_workflow,
    "hold_and_wiggle": _step_hold_and_wiggle,
    "event_collect": _step_event_collect,
    "stats_export": _step_stats_export,
    "arch_read": _step_arch_read,
    "arch_apply": _step_arch_apply,
    "arch_crosshairs": _step_arch_crosshairs,
    "arch_crosshairs_fast": _step_arch_crosshairs_fast,
    "star_levels": _step_star_levels,
    "agent_job": _step_agent_job,
    "prestige_check": _step_prestige_check,
    "mark_prestige": _step_mark_prestige,
    "floor_auto": _step_floor_auto,
    "tap_lit_buttons": _step_tap_lit_buttons,
    "bomb_chain": _step_bomb_chain,
}

# Step types that decide for themselves whether the run was a hit (they call
# _note_hit when they acted, and deliberately not when they only visited).
_SELF_HIT_STEPS = frozenset({
    "claim_founders", "buy_lootbug", "claim_freebies", "dismiss_notices",
    "prestige_check", "exp_autofire",
    "build_targets", "star_floor", "star_levels",
})


# ============================================================
#  If / ElseIf / Else — condition evaluator
# ============================================================
#
# "If" steps are block-steps with shape:
#   {
#     "type": "if",
#     "_disabled": False,
#     "on_missing_template": "false" | "fail_wf",
#     "branches": [
#       {"condition": {...}, "steps": [...]},   # if
#       {"condition": {...}, "steps": [...]},   # elseif (0..n)
#     ],
#     "else_steps": [...],                      # optional
#   }
#
# Condition kinds are registered with @condition("kind", ...); each
# evaluator gets (cond, kind, ctx) and returns (result, abort). The leaf
# kinds are listed in config/validation.py CONDITION_LEAF_KINDS
# (tests/test_workflow_engine.py checks both lists are equal).
#
# Combinators (arbitrary nesting, bounded by MAX_CONDITION_DEPTH):
#   {"kind": "all", "conditions": [c, ...]}  true when every child is true;
#                                            stops at the first false child
#   {"kind": "any", "conditions": [c, ...]}  true when a child is true;
#                                            stops at the first true child
#   {"kind": "not", "condition": c}          negation
# Children are evaluated in order, so a stateful kind (delve_on keeps a
# hysteresis) runs only when reached. An abort request from any child
# (template miss with on_missing_template "fail_wf") aborts at once.
#
# Nesting of if steps: up to settings.WORKFLOWS_MAX_IF_DEPTH levels
# (default 3). A deeper if-step is logged and skipped; validation rejects it.
#
# on_missing_template:
#   "false"   (default) — template_* cond with missing template counts as False
#   "fail_wf"           — such a miss aborts the whole workflow with "error"

MAX_CONDITION_DEPTH = 6          # combinator nesting; config/validation.py has the same bound
_CONDITIONS = {}                 # kind -> evaluator(cond, kind, ctx) -> (result, abort)


class _CondCtx:
    __slots__ = ("wf", "last_ok", "on_missing", "depth")

    def __init__(self, wf, last_ok, on_missing, depth=0):
        self.wf, self.last_ok, self.on_missing, self.depth = wf, last_ok, on_missing, depth


def condition(*kinds):
    """Register an evaluator for one or more condition kinds."""
    def register(function):
        for kind in kinds:
            if kind in _CONDITIONS:
                raise ValueError(f"condition kind '{kind}' registered twice")
            _CONDITIONS[kind] = function
        return function
    return register


def _floor_held() -> bool:
    # Phase 4b: one value from the floor actuator, not the legacy flags.
    return bool(getattr(state, "floor_claim_hold", False))


@condition("last_step_ok", "last_step_failed")
def _cond_last_step(cond, kind, ctx):
    return (bool(ctx.last_ok) if kind == "last_step_ok" else not bool(ctx.last_ok)), False


@condition("star_floor_active", "star_floor_inactive")
def _cond_star_floor(cond, kind, ctx):
    active = bool(getattr(state, "star_floor_active", False))
    return (active if kind == "star_floor_active" else not active), False


@condition("target_active", "target_inactive")
def _cond_target(cond, kind, ctx):
    active = bool(getattr(state, "target_hold", ""))
    return (active if kind == "target_active" else not active), False


@condition("target_farming")
def _cond_target_farming(cond, kind, ctx):
    # The miner is held on a target's farm floor; a page `upgrades` target
    # also counts while armed before its farm floor is reached (owner
    # 2026-12-16: pickaxe-only buying on every floor for that page).
    from features import targets
    return bool(getattr(state, "target_floor", None)) or targets.armed_pickaxe_only(), False


@condition("target_collecting")
def _cond_target_collecting(cond, kind, ctx):
    # Owner 2026-12-12 ("Disable auto-buy during active target seeking. Not when
    # they are queued but waiting on gems, when they are actually collecting
    # resources"): a target is armed (holding a farm floor or yielded to a star
    # buff / the Veinmorpher, targets.yield_floor) and not waiting for a
    # veins/gems cost. 2026-12-12 10:04-10:14: Buy All ran while the armed
    # Jungle target had yielded and spent the Cocore it had collected.
    from features import targets
    name = targets.armed_name()
    return bool(name) and not targets.waiting_nonbar(name), False


@condition("target_farming_w2")
def _cond_target_farming_w2(cond, kind, ctx):
    # ... on a World 2+ floor (World 1 keeps Buy All), and for a page
    # `upgrades` target armed on any floor (owner 2026-12-16).
    from features import targets
    return (getattr(state, "target_floor", None) or 0) > 42 or targets.armed_pickaxe_only(), False


@condition("upgrades_buy_on", "upgrades_buy_off")
def _cond_upgrades_buy(cond, kind, ctx):
    # strategy buy.upgrades (was CRAFT_BUY_UPGRADES; owner 2026-12-08): the Buy part of Craft + Buy.
    from features.policy import strategy
    on = bool(strategy.current().buy.upgrades)
    return (on if kind == "upgrades_buy_on" else not on), False


@condition("exp_gain_pending")
def _cond_exp_gain_pending(cond, kind, ctx):
    # settings EXP_GAIN_TARGET (owner 2026-12-09): World 2 reached, Exp Gain below target.
    from features import econ
    return econ.exp_gain_pending(), False


@condition("exp_bomb_gate_unmet")
def _cond_exp_bomb_gate_unmet(cond, kind, ctx):
    # Owner 2026-12-26: the Exp Bomb waits for the strategy's Exp Gain level.
    from features import econ
    return econ.exp_bomb_gate_unmet(), False


@condition("w2_rows_unread")
def _cond_w2_rows_unread(cond, kind, ctx):
    # 2026-12-26: World 2 reached and no upgrade-row scan yet this run, so the
    # World 2 total can still account for the rows the game hides at their cap.
    from features import econ
    return econ.w2_rows_unread(), False


@condition("exp_gain_rush")
def _cond_exp_gain_rush(cond, kind, ctx):
    # Owner 2026-12-09 21:45: Exp Gain pending and Sandcasium floors reached.
    from features import econ
    return econ.exp_gain_rush(), False


@condition("buy_all_spent")
def _cond_buy_all_spent(cond, kind, ctx):
    # settings BUY_ALL_PASSES (owner 2026-12-09 21:15): World 2 Buy All passes used up.
    from features import econ
    return econ.buy_all_spent(), False


@condition("buy_action_none", "buy_action_pickaxe", "buy_action_exp_gain", "buy_action_buy_all")
def _cond_buy_action(cond, kind, ctx):
    """Phase 5: the Upgrades branch of Craft + Buy is the table's answer
    (features/policy/buy.py). A branch names the answer it handles; the
    same pass asks the table at the `none` gate and then at the chosen
    branch, on the same inputs (one journal record per change). A table
    error falls back to the legacy expression, so this can only keep
    today's buying."""
    from features.policy import buy
    return buy.decide().action == kind[len("buy_action_"):], False


@condition("sell_surplus_on")
def _cond_sell_surplus(cond, kind, ctx):
    from features.policy import strategy
    return bool(strategy.current().buy.sell_surplus), False


@condition("sell_targets_on")
def _cond_sell_targets(cond, kind, ctx):
    from features import econ
    return econ.sell_mode() == "targets", False


@condition("contract_follow_on")
def _cond_contract_follow(cond, kind, ctx):
    """Never true. The setting it read, CONTRACT_FLOOR_FOLLOW, is retired
    (docs/SIMPLIFY_PLAN.md S4): no shipped workflow jumps to a contract's
    floor from `contracts_buy` any more. The kind stays registered so a saved
    workflow that names it still loads and runs; its branch is skipped."""
    return False, False


@condition("contract_plan_deep", "contract_plan_fight")
def _cond_contract_plan(cond, kind, ctx):
    # strategy buy.contracts (was CONTRACT_PLAN, owner 2026-12-11): the Contracts buy order;
    # prestige is the else branch. "off" while contract buying is off, as in phase 1.
    from features.policy import strategy
    return strategy.current().buy.contracts == kind[len("contract_plan_"):], False


@condition("prestige_transmuter_on")
def _cond_prestige_transmuter(cond, kind, ctx):
    from features.policy import strategy
    return bool(strategy.current().buy.before_prestige), False


@condition("pets_mode")
def _cond_pets_mode(cond, kind, ctx):
    # settings FLOOR_PRIORITY "pets" (owner 2026-12-10): Buy All once more before the prestige.
    from features.policy import strategy
    return strategy.current().buy.craft_buy_before_prestige, False


@condition("delve_on")
def _cond_delve_on(cond, kind, ctx):
    # Deep Delve on and Plenty/Transmuter past the excess count (hysteresis
    # in features/floors.py), regardless of floor holds.
    from features import floors
    return bool(floors.delve_on()), False


@condition("delve_active")
def _cond_delve_active(cond, kind, ctx):
    # Phase 4b: the delve activity claims the floor. The actuator queues the
    # jump and holds Auto off; this condition only lets the queued run through,
    # and not again during the contract hold. Live `floors.floor_waiter()`
    # (ac3c24c) still blocks any new jump while a target, star park or
    # Veinmorpher spend waits; a running hold is left alone.
    from features import floors
    activity = getattr(state, "floor_claim_activity", "") or ""
    global _delve_waiter
    # Every refusal says why, once per reason: a silent one looked like a
    # workflow that does nothing (owner 2026-12-28).
    if activity != "delve":
        waiter = f"the floor belongs to {activity or 'no activity yet'}"
    elif not floors.delve_on():
        waiter = "Deep Delve is off or the resource bombs are not in excess"
    else:
        waiter = floors.floor_waiter()
    if waiter != _delve_waiter and waiter:
        _log_step(f"[WF] delve_active: no contract jump ({waiter})")
    _delve_waiter = waiter
    if waiter:
        return False, False
    # The floor actuator binds the claim to the trigger entry it queued.
    # `_run_queue` sets `delve_claim_run` for that run only; scheduler or
    # unrelated runs see no token and wait for the hold. The flag stays set
    # for the whole run, so an inner re-check passes too (review follow-up 2).
    if getattr(state, "delve_claim_run", None):
        return True, False
    until = float(getattr(state, "floor_hold_until", 0.0) or 0.0)
    return until <= time.time(), False


_delve_waiter = ""

@condition("floor_free")
def _cond_floor_free(cond, kind, ctx):
    # No star-floor or targeted-upgrade floor hold;
    # same as not(any[star_floor_active, target_farming]).
    return (not _floor_held()), False


@condition("bomb_count_gt")
def _cond_bomb_count_gt(cond, kind, ctx):
    # Charge count of one bomb panel slot (panel open) on a fresh frame;
    # unreadable counts as not above (the next run tries again).
    from core.digit_reader import read_int
    slot = _BOMB_SLOTS.get(str(cond.get("bomb") or "").strip().lower())
    # No value: the excess count, only with BOMB_EXCESS_CLEAR on (the rotation's
    # excess clearing, off by setting, owner 2026-12-04). value "excess": the
    # same count without that switch (owner 2026-12-06: Chain back in the rotation).
    raw = str(cond.get("value") if cond.get("value") is not None else "").strip().lower()
    if raw == "" and not getattr(s, "BOMB_EXCESS_CLEAR", False):
        _log_step(f"[WF] if bomb_count_gt: {cond.get('bomb')} excess clearing off (settings BOMB_EXCESS_CLEAR)")
        return False, False
    try:  # the owner's "we have excess" count (settings.BOMB_EXCESS)
        v = int(getattr(s, "BOMB_EXCESS", 1050)) if raw in ("", "excess") else int(raw)
    except (TypeError, ValueError):
        return False, False
    if slot is None:
        return False, False
    img, _, _ = get_screen(getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr"), max_age=0.0, force=True, color=True)
    if img is None:
        return False, False
    cx, cy = slot
    count = read_int(img, (cx - 38, cy + 22, cx + 42, cy + 46), "cnt")
    _log_step(f"[WF] if bomb_count_gt: {cond.get('bomb')} = {count} (> {v}?)")
    return (count is not None and count > v), False


@condition("floor_eq", "floor_gte", "floor_lte")
def _cond_floor(cond, kind, ctx):
    # features/detect_floor.py: False while the floor is unknown or stale.
    from features import detect_floor
    cur = detect_floor.known_floor()
    try:
        v = int(cond.get("value"))
    except (TypeError, ValueError):
        return False, False
    if cur is None:
        return False, False
    return ({"floor_eq": cur == v, "floor_gte": cur >= v, "floor_lte": cur <= v}[kind]), False


@condition("level_eq", "level_gte", "level_lte")
def _cond_level(cond, kind, ctx):
    # features/detect_level.py: False while the level is unknown or stale.
    from features import detect_level
    cur = detect_level.current_level()
    if cur is None:
        return False, False
    try:
        v = int(cond.get("value"))
    except (TypeError, ValueError):
        return False, False
    return ({"level_eq": int(cur) == v, "level_gte": int(cur) >= v, "level_lte": int(cur) <= v}[kind]), False


@condition("template_visible", "template_not_visible")
def _cond_template(cond, kind, ctx):
    fail_wf = ctx.on_missing == "fail_wf"
    tpl_name = str(cond.get("template", "")).strip()
    if not tpl_name:
        return False, fail_wf
    tpl_path = tpl_name if tpl_name.startswith("workflows/") else f"workflows/{tpl_name}"
    if not tpl_path.lower().endswith((".png", ".jpg", ".bmp")):
        tpl_path += ".png"
    # use_prev_screenshot: reuse the workflow's last frame (<= WORKFLOWS_SCREEN_REUSE_AGE_S)
    # when nothing relevant changed since, e.g. checking several bomb icons in a row.
    img = _wf_screen(force=not bool(cond.get("use_prev_screenshot", False)))
    if img is None:
        return False, fail_wf
    roi = cond.get("roi")
    roi_t = tuple(int(v) for v in roi) if roi else None
    thr = float(cond.get("threshold", 0.8))
    m = find_template(img, tpl_path, roi=roi_t, threshold=thr)
    found = bool(m.get("found"))
    if not found and fail_wf:
        return False, True
    return (found if kind == "template_visible" else not found), False


@condition("all", "any")
def _cond_all_any(cond, kind, ctx):
    children = cond.get("conditions")
    if not isinstance(children, list):
        return False, False
    want = kind == "any"            # any stops at the first true, all at the first false
    for child in children:
        result, abort = _eval_condition_ctx(child, ctx)
        if abort:
            return False, True
        if bool(result) == want:
            return want, False
    return (not want), False


@condition("not")
def _cond_not(cond, kind, ctx):
    result, abort = _eval_condition_ctx(cond.get("condition"), ctx)
    if abort:
        return False, True
    return (not result), False


def _eval_condition_ctx(cond, ctx):
    if not isinstance(cond, dict):
        return False, False
    if ctx.depth >= MAX_CONDITION_DEPTH:
        _log_step(f"[WF] condition nested deeper than {MAX_CONDITION_DEPTH} -> false", ctx.wf)
        return False, False
    kind = str(cond.get("kind", "")).strip()
    evaluator = _CONDITIONS.get(kind)
    if evaluator is None:
        return False, False         # unknown kind -> False, don't abort
    return evaluator(cond, kind, _CondCtx(ctx.wf, ctx.last_ok, ctx.on_missing, ctx.depth + 1))


def _eval_condition(cond: dict, wf: dict, last_ok: bool, on_missing: str):
    """Return (result: bool, abort: bool).
    abort=True requests WF abort (only triggered when on_missing='fail_wf'
    AND a template_* condition references a template that cannot be matched)."""
    return _eval_condition_ctx(cond, _CondCtx(wf, last_ok, on_missing))


def _cond_uses_template(cond) -> bool:
    """True when the condition tree reads a template (so it needs a frame)."""
    if not isinstance(cond, dict):
        return False
    if cond.get("kind") in ("template_visible", "template_not_visible"):
        return True
    children = cond.get("conditions") if isinstance(cond.get("conditions"), list) else ()
    sub = cond.get("condition")
    return any(_cond_uses_template(c) for c in children) or (
        isinstance(sub, dict) and _cond_uses_template(sub))


def _describe_condition(cond: dict) -> str:
    if not isinstance(cond, dict):
        return "<invalid>"
    k = cond.get("kind", "?")
    if k in ("all", "any"):
        children = cond.get("conditions") if isinstance(cond.get("conditions"), list) else []
        return f"{k}[{', '.join(_describe_condition(c) for c in children)}]"
    if k == "not":
        return f"not({_describe_condition(cond.get('condition'))})"
    if k in ("template_visible", "template_not_visible"):
        return f"{k}('{cond.get('template','')}' thr={cond.get('threshold',0.8)})"
    if k in ("level_eq", "level_gte", "level_lte"):
        return f"{k}({cond.get('value')})"
    return str(k)


# ============================================================
#  Workflow execution
# ============================================================

def _incident(slug, idx, stype, detail):
    """Flight recorder bundle for a workflow abort (core/flight_recorder.py;
    only with the recorder and FLIGHT_RECORDER_AUTO_DUMP on, rate limited).
    Never raises and never blocks: the files are written by a thread."""
    try:
        from core import flight_recorder
        path = flight_recorder.dump_incident(f"wf_{slug}_step{idx}_{stype}", detail, auto=True)
        if path:
            _log(f"[WF:{slug}] incident bundle -> {path}", None)
    except Exception:
        pass


def _stuck_abort(slug, wf, idx, reason):
    """Stuck guard act mode (core/stuck_guard.py): abort before step `idx`
    and close what is open until the mine shows (never blind taps)."""
    _log(f"[WF:{slug}] stuck guard: {reason} -> abort before step {idx}, back to the mine", wf)
    _run_abort[0] = True
    try:
        screen, tap_, sleep = _game_io()
        stuck_guard.recover(screen, tap_, sleep, log=lambda m: _log_step(m, wf))
    except Exception as exc:
        _log(f"[WF:{slug}] stuck guard recovery failed: {type(exc).__name__}: {exc}", wf)


def _max_if_depth() -> int:
    """Levels of nested if steps (settings.WORKFLOWS_MAX_IF_DEPTH, 1..6)."""
    try:
        return max(1, min(6, int(getattr(s, "WORKFLOWS_MAX_IF_DEPTH", 3))))
    except (TypeError, ValueError):
        return 3


def _take_step_run(step: dict) -> bool:
    """Count one execution of `step` in the current top-level run; False
    once its `max_times` is used up (the step is then skipped, not failed).
    A step runs more than once per run only via repeated call_workflow of
    the same helper."""
    limit = step.get("max_times")
    if limit in (None, ""):
        return True
    key = id(step)
    used = _step_runs.get(key, 0)
    if used >= int(limit):
        return False
    _step_runs[key] = used + 1
    return True


def _urgent_waiting(wf: dict):
    """Urgent triggers queued (the Founders rotation among them) that a
    workflow with `yield_urgent` gives way to before its next step; ()
    otherwise. The caller's own run never counts (it is not queued while it
    runs)."""
    if not wf.get("yield_urgent"):
        return ()
    urgent = getattr(state, "workflows_waiting_urgent", None) or ()
    # The whole running chain is "self": an urgent trigger stays in the
    # snapshot until the next tick after it starts, and in a call_workflow
    # helper workflows_running names the helper. Without the top-level slug a
    # Founders-queued (urgent) rotation yielded to itself inside
    # bomb_rotation_fire and fired nothing (CodeRabbit, PR #52).
    own = {getattr(state, "workflows_running", None), _run_top[0], *_call_stack}
    current = {slug for slug in own if slug}
    # A feature or manual run queued again after giving way to us must not
    # make us give way back to it: that pair would only burn its retries.
    with _manual_lock:
        return tuple(sorted(
            u for u in urgent
            if u not in own
            and not (set((_triggers.get(u) or {}).get("yield_wait") or ()) & current)))


def _run_step_list(slug: str, wf: dict, steps: list, depth: int, last_ok_ref: list) -> str:
    """Execute a list of steps. Handles the 'if' block-step inline.
    last_ok_ref is a single-element list used as a mutable reference to the
    'last functional step ok' flag — shared across nested branches and the
    outer loop so `last_step_ok` conditions reflect the prior regular step.
    Returns: "ok" | "cancelled" | "error" | "yielded" (yield_urgent)
    """
    for idx, step in enumerate(steps, 1):
        if _cancel_evt.is_set() or _stop_evt.is_set():
            _log(f"[WF:{slug}] cancelled at step {idx}/{len(steps)} (depth={depth})", wf)
            return "cancelled"
        if _run_yield[0]:
            return "yielded"
        urgent = _urgent_waiting(wf)
        if urgent:
            # Owner 2026-12-05: the bomb rotation gives way to an urgent trigger
            # between taps (it waited up to 20 s for the lock); the next run does
            # the rest.
            _run_yield[0] = urgent
            _log(f"[WF:{slug}] urgent workflow(s) waiting {list(urgent)} -> yielding at step {idx}/{len(steps)} "
                 f"(depth={depth}); the next run does the rest", wf)
            return "yielded"
        if not isinstance(step, dict):
            _log_step(f"[WF:{slug}] step {idx} is invalid ({type(step).__name__}) -> skip", wf)
            continue
        if step.get("_disabled"):
            continue

        stype = str(step.get("type", "")).strip()
        if not _take_step_run(step):
            _log_step(f"[WF:{slug}] step {idx} ({stype}) reached max_times={step.get('max_times')} "
                      f"this run -> skip", wf)
            continue
        continue_on_error = step.get("on_error") == "continue"   # checked with _run_abort below

        # ---- If/ElseIf/Else block ----
        if stype == "if":
            max_if = _max_if_depth()
            if depth >= max_if:
                _log_step(f"[WF:{slug}] nested 'if' at depth {depth} not allowed (max depth {max_if}) -> skip", wf)
                continue
            on_missing = str(step.get("on_missing_template", "false")).lower()
            branches = step.get("branches") or []
            matched = None
            for bi, br in enumerate(branches):
                cond = br.get("condition") if isinstance(br, dict) else None
                result, abort = _eval_condition(cond or {}, wf, bool(last_ok_ref[0]), on_missing)
                if abort:
                    _log_step(f"[WF:{slug}] if-step: template missing with on_missing_template='fail_wf' -> abort", wf)
                    _run_abort[0] = True
                    return "error"
                if result:
                    label = "if" if bi == 0 else f"elseif#{bi}"
                    _log_step(f"[WF:{slug}] if-step: branch '{label}' matched [{_describe_condition(cond or {})}]", wf)
                    if depth == 0 and not _call_stack:
                        _note_hit(f"if {_describe_condition(cond or {})}")
                    matched = br
                    break
            if matched is not None:
                sub = matched.get("steps") or []
            else:
                sub = step.get("else_steps") or []
                if sub:
                    _log_step(f"[WF:{slug}] if-step: no branch matched, entering else", wf)
                else:
                    _log_step(f"[WF:{slug}] if-step: no branch matched, no else -> skip", wf)

            if sub:
                sub_result = _run_step_list(slug, wf, sub, depth + 1, last_ok_ref)
                if sub_result == "error" and continue_on_error and not _run_abort[0]:
                    _log_step(f"[WF:{slug}] step {idx} (if) branch failed, on_error=continue -> next step", wf)
                    last_ok_ref[0] = False
                elif sub_result != "ok":
                    return sub_result

            sleep_after = float(step.get("sleep_after", 0.0))
            if sleep_after > 0:
                _interruptible_sleep(sleep_after)
            continue

        # ---- Regular step ----
        executor = _STEP_EXECUTORS.get(stype)
        if executor is None:
            _log_step(f"[WF:{slug}] unknown step type '{stype}' -> skip", wf)
            continue

        stuck_reason = stuck_guard.take_abort()     # keyed on the top-level run, also when nested
        if stuck_reason:
            _stuck_abort(slug, wf, idx, stuck_reason)
            return "error"
        global _last_click_template_missed
        _last_click_template_missed = False
        step_key = f"{depth}.{idx}"
        if stype in _SELF_HIT_STEPS:
            _run_decided_hit[0] = True
        stuck_guard.note_step(slug, step_key, stype)
        try:
            with stuck_guard.scope(stype):
                ok = executor(step, wf)
        except Exception as exc:
            stuck_guard.note_step_end(slug, step_key, stype, False)
            _log_step(f"[WF:{slug}] step {idx} ({stype}) failed: {type(exc).__name__}: {exc}", wf)
            if not continue_on_error or _run_abort[0]:
                _incident(slug, idx, stype, f"exception {type(exc).__name__}: {exc}")
                return "error"
            ok = False
        else:
            stuck_guard.note_step_end(slug, step_key, stype, bool(ok))
        if _cancel_evt.is_set() or _stop_evt.is_set():
            return "cancelled"
        if _run_yield[0]:
            return "yielded"   # a called helper gave way to an urgent trigger

        # functional_ok semantics: click_template with optional+miss returns
        # True (no fail) but is NOT functionally ok.
        functional_ok = bool(ok) and not _last_click_template_missed
        last_ok_ref[0] = functional_ok

        if not ok and continue_on_error and not _run_abort[0]:
            _log_step(f"[WF:{slug}] step {idx} ({stype}) failed, on_error=continue -> next step", wf)
        elif not ok:
            _log_step(f"[WF:{slug}] step {idx} ({stype}) reported failure -> abort", wf)
            _incident(slug, idx, stype, "step reported failure -> abort")
            return "error"

        sleep_after = float(step.get("sleep_after", 0.0))
        if sleep_after > 0:
            _interruptible_sleep(sleep_after)

    return "cancelled" if _cancel_evt.is_set() or _stop_evt.is_set() else "ok"


_idle_logged = {}   # slug -> the last idle summary logged (logged on change only)


class _LockAtInput(BaseException):
    """Raised by the lock hook at a lock-free run's first input; ends the
    run's step list. A BaseException so the steps' and features' own
    `except Exception` handlers (tap() returns False on Exception) let it
    through. `why`: "busy" (another feature has the lock), "rerun" (the lock
    is now held, but another input went out since the run's checks began)
    or "paused" (the dashboard pause came first: the run ends "paused" and is
    retried like a busy run, without being listed as waiting)."""

    def __init__(self, why):
        super().__init__(why)
        self.why = why


_lazy = threading.local()   # .run: the lock-free run of this thread (dict) or None


def _lock_at_input(sent: bool = True):
    """core.tapper lock hook: a no-op except in the thread of a lock-free
    workflow run that has not taken the lock yet. Takes it (named for the
    run's workflow, so the floors acquire hook tells floor_manager apart)
    or raises _LockAtInput. Runs before the floors input hook, so a restore
    the acquire hook marks due still goes out before this first input.
    `sent` is false when take_lock() called this before knowing whether a
    tap follows."""
    run = getattr(_lazy, "run", None)
    if run is not None and not run["held"]:
        if getattr(state, "automation_paused", False):
            raise _LockAtInput("paused")
        lock = run["lock"]
        acquiring = getattr(state, "acquiring_for", None)
        with (acquiring(run["slug"]) if acquiring else contextlib.nullcontext()):
            taken = lock.acquire(blocking=False)
        if not taken:
            raise _LockAtInput("busy")
        run["held"] = True
        state.workflow_lock_holder = run["slug"]
        if _active_inputs() != run["inputs"]:
            raise _LockAtInput("rerun")
    # Only count the input once this pass is allowed to send it: a pause,
    # busy lock or rerun above abandoned the pass without tapping.
    if sent and getattr(_run_input, "active", False):
        _run_input.sent = True


def _active_inputs():
    from core import tapper
    counter = getattr(tapper, "active_inputs", None)
    return counter() if counter else 0


def take_lock():
    """Take the action lock before a step's first tap when it saves
    something first (e.g. marks a notice attempted). Raises the internal
    _LockAtInput to busy/paused/rerun the run exactly like the tap hook."""
    _lock_at_input(False)


def _install_lock_hook():
    from core import tapper
    setter = getattr(tapper, "set_lock_hook", None)   # test stubs of core.tapper have none
    if setter:
        setter(_lock_at_input)


_install_lock_hook()


def _run_workflow(slug: str, wf: dict, manual: bool = False, triggered: bool = False,
                  needs_auto: bool = False, origin: str = None) -> str:
    """Execute all enabled steps of `wf`. Holds the action lock for the
    entire workflow so another workflow or feature action cannot interleave between steps.
    Nested call_workflow runs under the same held lock (no re-acquire).
    Returns: "ok" | "busy" | "no_game" | "cancelled" | "error" | "paused" | "off" |
    "yielded" (a yield_urgent run gave way; the queue retries feature and
    manual runs, while timer and watcher callers treat it as ok)
    ("paused": the dashboard pause came before a lock-free run's first input)
    `triggered`: a queued trigger run (manual=True on the queue); it runs
    lock-free like a scheduled one. Only a dashboard click takes the lock at
    the start. `needs_auto`: a timer or watcher run: the Auto switch is
    checked again once `_run_top` is set, so an off just before the start
    drops the run ("off"). `origin`: the fallback origin for the start log
    when no trigger-queue entry is running ("timer" for scheduler runs); the
    log and continuation origin both come from `_current_run_origin`.
    """
    # Phase 0 interlock (plan 2.2 item 2): no path runs the prestige workflow
    # while prestige_gate refuses, "Run now" included.
    if slug == prestige_gate.PRESTIGE:
        allowed, why = prestige_gate.prestige_allowed()
        if not allowed:
            _log(f"[PRESTIGE] refused: {why}", wf)
            return "error"
    if not is_game_running():
        _log(f"[WF:{slug}] game not running -> skipping", wf)
        return "no_game"

    top_steps = [st for st in wf.get("steps", []) if isinstance(st, dict) and not st.get("_disabled")]
    if not top_steps:
        _log(f"[WF:{slug}] no enabled steps -> skip", wf)
        return "ok"

    if not manual and not _call_stack:
        idle = ""
        if all(st.get("type") == "build_targets" for st in top_steps):
            from features import target_queue
            idle = target_queue.idle()
        if idle:
            # no lock, no "starting": nothing in this run would touch the game
            if _idle_logged.get(slug) != idle:
                _idle_logged[slug] = idle
                _log(f"[WF:{slug}] skipped without the action lock: every target idle ({idle})", wf)
            return "ok"
        _idle_logged.pop(slug, None)

    lock = getattr(state, "ingame_action_lock", None)
    # Nested call_workflow path: the outer WF already holds the lock on this
    # thread, so we must not try to acquire it again (threading.Lock is not
    # reentrant). Detect nesting via _call_stack.
    # `ignore_action_lock` (per-WF override): bypass acquire entirely so this
    # WF can run concurrently with feature daemon threads (Smart Craft, Floor Auto, items).
    # Intended for tiny defensive WFs only — see WF editor tooltip.
    owns_lock = False
    lazy = None
    ignore_lock = bool(wf.get("ignore_action_lock", False))
    if ignore_lock:
        _log(f"[WF:{slug}] override: ignoring action lock", wf)
    elif lock is not None and not _call_stack:
        acquiring = getattr(state, "acquiring_for", None)
        with (acquiring(slug) if acquiring else contextlib.nullcontext()):   # the lock hook tells floor_manager apart (PR #11)
            taken = (((manual and not triggered) or lock.locked())
                     and lock.acquire(blocking=False))
        if taken:
            owns_lock = True
            state.workflow_lock_holder = slug
        elif lock.locked():
            _log_busy(f"[WF:{slug}] postponed — another feature busy", wf)
            return "busy"
        else:
            # Owner 2026-12-13: checks run lock-free; the lock is taken at
            # the first input (_lock_at_input).
            lazy = {"slug": slug, "lock": lock, "held": False, "inputs": _active_inputs()}
            _lazy.run = lazy

    top_level = not _call_stack
    with state.workflows_lock:
        prev_running = getattr(state, "workflows_running", None)
        state.workflows_running = slug
        if top_level:
            _run_top[0] = slug
    if top_level:
        _step_runs.clear()
        _run_abort[0] = False
        _run_yield[0] = None
        stuck_guard.run_started(slug)
    result = "error"

    try:
        if top_level and needs_auto:
            with state.workflows_lock:
                enabled = _wf_auto_enabled(slug, state.workflows.get(slug, {}))
            if not enabled:
                _log(f"[WF:{slug}] Auto is off -> dropped", wf)
                result = "off"
                return result
        origin_label = None
        if not _call_stack:
            origin_label = _current_run_origin(
                slug, origin or ("manual" if manual else "feature"))
        _log(f"[WF:{slug}] starting ({len(top_steps)} step(s)"
             f"{', ' + origin_label if origin_label else ''})", wf)
        last_ok_ref = [False]  # mutable ref shared with _run_step_list + branches
        try:
            result = _run_step_list(slug, wf, top_steps, depth=0, last_ok_ref=last_ok_ref)
        except _LockAtInput as stop:
            if lazy is None:
                raise
            _lazy.run = None
            owns_lock = lazy["held"]
            if stop.why != "rerun":
                if stop.why == "busy":
                    _log_busy(f"[WF:{slug}] postponed at its first input — another feature busy", wf)
                    result = "busy"
                else:
                    _log(f"[WF:{slug}] automation paused before its first input -> stopped", wf)
                    result = "paused"
                return result
            _log(f"[WF:{slug}] another input went out during its checks -> starting over under the lock", wf)
            _step_runs.clear()
            _run_abort[0] = False
            _run_yield[0] = None
            _reset_defer()      # no numbers, hits or defer from the abandoned pass (CodeRabbit)
            last_ok_ref = [False]
            result = _run_step_list(slug, wf, top_steps, depth=0, last_ok_ref=last_ok_ref)
        if result == "yielded" and top_level:
            _log(f"[WF:{slug}] ended early for {list(_run_yield[0] or ())}", wf)
        elif result == "ok":
            _log(f"[WF:{slug}] completed", wf)
        return result
    finally:
        if top_level:
            with state.workflows_lock:
                _run_top[0] = None
            stuck_guard.run_ended(slug, result)
        with state.workflows_lock:
            state.workflows_running = prev_running
        if lazy is not None:
            _lazy.run = None
            owns_lock = owns_lock or lazy["held"]
        if owns_lock:
            state.workflow_lock_holder = None
            lock.release()


# ============================================================
#  Scheduler core
# ============================================================

def _interruptible_sleep(seconds: float):
    """Preserve action timing; only stop/cancel may shorten a wait."""
    if seconds <= 0:
        return
    end = time.monotonic() + seconds
    while True:
        remaining = end - time.monotonic()
        if remaining <= 0:
            return
        if _stop_evt.is_set() or _cancel_evt.is_set():
            return
        # Slice into ≤0.5s chunks so cancel propagates promptly
        _cancel_evt.wait(timeout=min(0.5, remaining))


def _timer_trigger(wf: dict):
    """The workflow's timer trigger, or None when it has none."""
    if not isinstance(wf, dict):
        return None
    for trigger in wf.get("triggers") or []:
        if isinstance(trigger, dict) and "every_s" in trigger:
            return trigger
    return None


def _next_due(wf: dict) -> float:
    timer = _timer_trigger(wf)
    if timer is None:
        return 0.0
    interval = float(timer.get("every_s", 60.0))
    var = timer.get("variance_pct")
    if var in (None, ""):
        var = float(getattr(s, "WF_INTERVAL_VARIANCE_PCT", 0.0))
    var = max(0.0, float(var))
    if var > 0:
        factor = 1.0 + random.uniform(-var, var) / 100.0
        interval = max(1.0, interval * factor)
    return time.time() + interval


@_with_state_lock
def _ensure_runtime_entry(slug: str, wf: dict):
    if slug not in state.workflows:
        state.workflows[slug] = _new_runtime_entry(wf, slug)


def _auto_file():
    temp = getattr(s, "TEMP_DIR", None)
    return Path(temp) / "workflow_auto.json" if temp else None


def saved_auto_raw() -> dict:
    """The raw JSON of temp/workflow_auto.json ({} when missing or unreadable)."""
    path = _auto_file()
    if path is None:
        return {}
    try:
        import json
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _saved_auto() -> dict:
    """Per-workflow Auto toggles set on the dashboard, {slug: bool}; they
    survive a bot restart (2026-12-04: a restart switched auto_prestige back
    on from its default and prestiged the owner's deep run)."""
    return {k: bool(v) for k, v in saved_auto_raw().items()}


_auto_file_lock = threading.Lock()   # temp/workflow_auto.json read-modify-write (bot thread and Flask)


# Converted worker slugs and their old startup_defaults keys live in
# config_workflows so the saved-collection loader restores their missing
# definitions too. Once the old settings are retired, a missing Auto entry in
# workflow_auto.json takes that saved choice once; later starts read Auto.
WORKER_AUTO_SEEDS = cfg_wf.WORKER_AUTO_SEEDS


def _write_auto_data(data: dict):
    path = _auto_file()
    if path is None:
        return
    if os.environ.get("OBELISK_NO_DEVICE") == "1":
        repo_auto = Path(__file__).resolve().parent.parent / "temp" / "workflow_auto.json"
        if Path(path).resolve() == repo_auto:
            raise RuntimeError(
                "OBELISK_NO_DEVICE=1: refusing to write the repository's "
                "temp/workflow_auto.json; point _auto_file at a test directory")
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: bool(v) for k, v in data.items()}, indent=1, sort_keys=True))
    os.replace(tmp, path)


def _save_auto(slug: str, enabled: bool):
    path = _auto_file()
    if path is None:
        return
    try:
        with _auto_file_lock:
            data = _saved_auto()
            data[slug] = bool(enabled)
            _write_auto_data(data)
    except OSError as exc:
        _log(f"[WORKFLOWS] could not save the Auto toggle of {slug}: {exc}")


@dataclass(frozen=True)
class AutoSeedResult:
    """The worker Auto choices read or seeded, and whether the wanted state
    is persisted (`False`: the next start must seed again before the old
    startup settings can be retired)."""
    choices: dict
    persisted: bool


def seed_saved_auto(raw=None):
    """Seed missing converted-worker Auto entries from saved startup choices.

    `raw` is the pre-migration user_settings.json document when the caller has
    it (strategy.ensure_store, before settings_migration.migrate_file). With
    no entry already in temp/workflow_auto.json the startup setting is read
    once; a dashboard switch then survives a restart. Older Founders files may
    carry the switch in `founders.FOUNDERS_ENABLED` or
    `lootbug_founders.LOOTBUG_FOUNDERS_ENABLED` instead of startup_defaults.
    An unreadable or unparsable settings file writes nothing so the next start
    retries; a valid null or list document uses off defaults without writing.

    Returns an AutoSeedResult; `persisted` is False when no Auto file can be
    used or a read or write failed, so the caller keeps the legacy settings
    for a later start."""
    path = _auto_file()
    if path is None:
        return AutoSeedResult({}, False)
    persist = True
    if raw is None:
        import json
        base = getattr(s, "BASE_DIR", None)
        if base is not None:
            settings_path = Path(base) / "config" / "user_settings.json"
            try:
                raw = json.loads(settings_path.read_text())
            except FileNotFoundError:
                raw = {}
            except (OSError, ValueError) as exc:
                _log(f"[WORKFLOWS] could not read saved worker choices; "
                     f"not seeding Auto: {exc}")
                return AutoSeedResult({k: bool(v) for k, v in saved_auto_raw().items()}, False)
            if not isinstance(raw, dict):
                persist = False
        else:
            raw = {}
    elif not isinstance(raw, dict):
        persist = False
    if not isinstance(raw, dict):
        raw = {}
    startup = raw.get("startup_defaults") if isinstance(raw, dict) else None
    if not isinstance(startup, dict):
        startup = {}
    try:
        with _auto_file_lock:
            data = saved_auto_raw()
            changed = False
            for slug, (key, default) in WORKER_AUTO_SEEDS.items():
                if slug in data:
                    continue
                if slug == "founders":
                    if key in startup:
                        value = startup[key]
                    else:
                        value = default
                        for section, legacy_key in (
                            (raw.get("founders"), "FOUNDERS_ENABLED"),
                            (raw.get("lootbug_founders"), "LOOTBUG_FOUNDERS_ENABLED"),
                        ):
                            if isinstance(section, dict) and legacy_key in section:
                                value = section[legacy_key]
                                break
                else:
                    value = startup.get(key, default)
                data[slug] = value if isinstance(value, bool) else bool(default)
                changed = True
            if changed and persist:
                _write_auto_data(data)
            return AutoSeedResult({k: bool(v) for k, v in data.items()}, True)
    except OSError as exc:
        _log(f"[WORKFLOWS] could not seed the worker Auto choices: {exc}")
        return AutoSeedResult({}, False)


def _new_runtime_entry(wf, slug=None):
    enabled = bool(wf.get("enabled_default", False))
    if slug is not None:
        enabled = _saved_auto().get(slug, enabled)
    return {"enabled": enabled, "next_due_ts": 0.0,
            "last_run_ts": 0.0, "run_count": 0, "last_status": ""}


def _wf_auto_enabled(slug, rt):
    """Whether a workflow may auto-run. The strategy owns the six policy
    switches from phase 2 (fail closed); every other workflow reads its
    runtime Auto switch."""
    from features.policy import strategy
    if slug in strategy.POLICY_SWITCHES:
        try:
            return strategy.policy_switch_enabled(slug)
        except Exception:
            return False
    return bool(rt.get("enabled", False))


@_with_state_lock
def _eligible_workflows():
    """Return list of (slug, wf, runtime) for WFs that may auto-run."""
    out = []
    for slug, wf in cfg_wf.WORKFLOWS.items():
        if not isinstance(wf, dict):
            continue
        if _timer_trigger(wf) is None:
            continue
        _ensure_runtime_entry(slug, wf)
        rt = state.workflows[slug]
        if not _wf_auto_enabled(slug, rt):
            continue
        out.append((slug, wf, rt))
    return out


def _reset_defer():
    """Start of a top-level run: no pending defer, no remembered numbers,
    no hits."""
    global _defer_until
    _defer_until = 0.0
    _numbers.clear()
    _run_hits.clear()
    _run_decided_hit[0] = False


# ============================================================
#  Hits of check-first workflows (stage 2)
# ============================================================
# A hit is a run in which a check step found something to do (prestige due,
# moved to a star floor, switched the auto-fire bomb, armed / moved / bought a
# target) or an if-step at the top level of the workflow matched a branch.
# The dashboard workflow list shows the last hit and the hits of today;
# they are kept in temp/watch_hits.json across bot restarts.

def _note_hit(reason: str):
    _run_hits.append(str(reason))


def _only_close_menu_hit() -> bool:
    """True when the run noted only top-level if hits for the close-menu X."""
    return bool(_run_hits) and all("menu/close_menu_tpl" in reason for reason in _run_hits)


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.localtime())


def _hits_path():
    temp = getattr(s, "TEMP_DIR", None)
    return None if temp is None else temp / "watch_hits.json"


_HIT_KEYS = ("last_hit_ts", "last_hit", "hits_day", "hits_today")
# Reserved hit-record keys that no workflow slug can produce.
_FEATURE_HIT_KEYS = {"star_catcher": "@stars", "smart_craft": "@smart_craft"}
_FEATURE_HITS = frozenset(_FEATURE_HIT_KEYS.values())
STAR_HIT_SAVE_INTERVAL_S = 5.0
_hits_last_save_ts = 0.0
_HITS_SAVE_LOCK = threading.Lock()


def _entry_hit(entry: dict, reason: str, count: int = 1):
    """Add hits to one runtime entry (caller holds workflows_lock)."""
    today = _today()
    if entry.get("hits_day") != today:
        entry["hits_day"], entry["hits_today"] = today, 0
    entry["hits_today"] = int(entry.get("hits_today", 0) or 0) + int(count)
    entry["last_hit_ts"] = time.time()
    entry["last_hit"] = str(reason)


def _hit_snapshot(entry: dict) -> dict:
    return {key: entry[key] for key in _HIT_KEYS if key in entry}


def _hits_snapshot_locked() -> dict:
    snapshot = {}
    for name, entry in state.workflows.items():
        if isinstance(entry, dict) and entry.get("last_hit_ts"):
            snapshot[name] = _hit_snapshot(entry)
    extra = getattr(state, "watch_hits", None)
    if isinstance(extra, dict):
        for name, entry in extra.items():
            if isinstance(entry, dict) and entry.get("last_hit_ts"):
                snapshot[name] = _hit_snapshot(entry)
    return snapshot


def _record_hits(slug: str, wf: dict, rt: dict, reasons=None):
    """After a top-level run (caller holds workflows_lock): count a hit of a
    workflow (every workflow records hits). Returns a snapshot to persist, or
    None."""
    hits = list(_run_hits if reasons is None else reasons)
    if not hits or not isinstance(wf, dict):
        return None
    _entry_hit(rt, hits[0], 1)
    _log(f"[WATCH] {slug}: hit ({'; '.join(hits)}); {rt['hits_today']} today", wf)
    return _hits_snapshot_locked()


def record_watch_hit(name: str, count: int = 1, reason: str = "", min_interval_s: float = 0.0) -> bool:
    """Record a hit for a non-workflow row (Stars, Smart Craft) in the same
    persistent record as workflow hits. Returns True when the file was written."""
    n = int(count)
    if n <= 0:
        return False
    key = _FEATURE_HIT_KEYS.get(name, name)
    with state.workflows_lock:
        extra = getattr(state, "watch_hits", None)
        if not isinstance(extra, dict):
            extra = {}
            state.watch_hits = extra
        entry = extra.setdefault(key, {})
        _entry_hit(entry, reason or f"{name} x{n}", n)
        snapshot = _hits_snapshot_locked()
    return _save_hits(snapshot, min_interval_s=min_interval_s)


WATCH_LATE_LOG_S = 30.0


def _note_lateness(slug: str, wf: dict, rt: dict, due_ts: float, started_ts: float, result: str):
    """How late a timer run started behind its due time (other work on
    the scheduler thread, or busy retries for the lock, counted from the
    first due time): the evidence stage 3 (a watcher thread) is gated on.
    Logged only when late by WATCH_LATE_LOG_S or more."""
    if not isinstance(wf, dict) or due_ts <= 0.0:
        return
    with state.workflows_lock:
        if result in ("busy", "no_game"):
            rt.setdefault("late_origin_ts", due_ts)      # not started: keep the first due time
            return
        origin = float(rt.pop("late_origin_ts", due_ts) or due_ts)
    late = max(0.0, started_ts - origin)
    today = _today()
    with state.workflows_lock:
        if rt.get("late_day") != today:
            rt["late_day"], rt["late_max_today_s"] = today, 0.0
        rt["last_late_s"] = round(late, 1)
        rt["late_max_today_s"] = round(max(float(rt.get("late_max_today_s", 0.0)), late), 1)
    if late >= WATCH_LATE_LOG_S:
        _log(f"[WATCH] {slug}: started {late:.0f}s late", wf)


def _save_hits(snapshot, min_interval_s: float = 0.0):
    global _hits_last_save_ts
    path = _hits_path()
    if snapshot is None or path is None:
        return False
    with _HITS_SAVE_LOCK:
        with state.workflows_lock:
            snapshot = _hits_snapshot_locked()
        now = time.monotonic()
        if min_interval_s and _hits_last_save_ts and now - _hits_last_save_ts < float(min_interval_s):
            return False
        try:
            from config.json_store import atomic_write_json
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(path, snapshot)
            _hits_last_save_ts = now
            return True
        except Exception as exc:
            _log(f"[WATCH] could not save {path.name}: {type(exc).__name__}: {exc}")
            return False


def _load_hits():
    """Bot start: restore last hit and today's count into the runtime entries."""
    path = _hits_path()
    if path is None or not path.exists():
        return
    try:
        from config.json_store import read_json
        data = read_json(path)
    except Exception as exc:
        _log(f"[WATCH] could not read {path.name}: {type(exc).__name__}: {exc}")
        return
    with state.workflows_lock:
        extra = getattr(state, "watch_hits", None)
        if not isinstance(extra, dict):
            extra = {}
            state.watch_hits = extra
        for name, saved in (data or {}).items():
            if not isinstance(saved, dict):
                continue
            if name in _FEATURE_HITS:
                entry = extra.setdefault(name, {})
                entry.update({key: saved[key] for key in _HIT_KEYS if key in saved})
                continue
            rt = state.workflows.get(name)
            if rt is not None:
                rt.update({key: saved[key] for key in _HIT_KEYS if key in saved})


def _apply_defer(rt):
    """A 'defer' step ran: the next run is not before its time (caller holds
    workflows_lock)."""
    if _defer_until > 0.0:
        rt["next_due_ts"] = max(float(rt.get("next_due_ts", 0.0) or 0.0), _defer_until)
        _reset_defer()


def _automation_paused() -> bool:
    return bool(getattr(state, "automation_paused", False))


# ============================================================
#  Trigger queue (docs/WATCHERS_PROPOSAL.md, stage 1)
# ============================================================

def _paused_total(now: float) -> float:
    """Seconds spent in "Pause after current" since start (caller holds _manual_lock)."""
    total = _pause_clock["total"]
    if _pause_clock["since"] is not None:
        total += max(0.0, now - _pause_clock["since"])
    return total


def _track_pause(now: float):
    """Scheduler tick: stop the trigger expiry clock while paused."""
    paused = _automation_paused()
    with _manual_lock:
        if paused and _pause_clock["since"] is None:
            _pause_clock["since"] = now
        elif not paused and _pause_clock["since"] is not None:
            _pause_clock["total"] += max(0.0, now - _pause_clock["since"])
            _pause_clock["since"] = None


def note_pause_change(now: float = None):
    """Record a "Pause after current" toggle at once (bot_app command), so
    time paused while a long workflow runs stops the queue expiry clock before
    the next scheduler tick. `_track_pause` keeps running at every tick.

    A pause also ENDS the Archaeology crosshair mode. Clearing the deadline
    alone is not enough: the queued continuation would survive the pause and
    run after the unpause, so drop that too (CodeRabbit #240), also when it is
    already taken off the queue but another run is still ahead of it. A slice
    that is running stops by itself - `arch_crosshairs.why_stop` sees the
    pause - and one that still waits for the action lock ends when it gets it:
    a continuation without a deadline (`_crosshair_continuation`)."""
    _track_pause(time.time() if now is None else now)
    if state.automation_paused:
        state.arch_crosshairs_until_ts = None
        with _manual_lock:
            entry = _triggers.get("arch_crosshairs")
            dropped = bool(entry) and (entry["state"] == "queued"
                                       or (entry["source"] == XHAIR_RESUME_SOURCE
                                           and _queue_executing[0] != "arch_crosshairs"))
            if dropped:
                _triggers.pop("arch_crosshairs", None)
        if dropped:
            _log("[WORKFLOWS] trigger 'arch_crosshairs' dropped "
                 "(the bot was paused, so the crosshair mode is over)")
            _sync_waiting()


def _trigger_age(entry: dict, now: float) -> float:
    """Unpaused seconds since the trigger was queued (caller holds _manual_lock)."""
    return (now - entry["since"]) - (_paused_total(now) - entry["pause_mark"])


def _new_trigger(source: str, priority: str, expires_s, now: float, manual: bool = False,
                 origin: str = None, watcher_hit: str = None) -> dict:
    try:
        expires = float(expires_s) if expires_s not in (None, "") else TRIGGER_EXPIRES_S
    except (TypeError, ValueError):
        expires = TRIGGER_EXPIRES_S
    return {"since": now, "pause_mark": _paused_total(now), "retry_at": 0.0,
            "state": "queued",          # "queued" | "running" (taken off the queue for a run)
            "source": source, "priority": priority, "expires_s": max(1.0, expires),
            "attempts": 0, "last": "", "again": None, "manual": bool(manual),
            "origin": origin or ("manual" if manual else "feature"),
            "watcher_hit": watcher_hit or "", "yield_retries": 0, "yield_wait": (),
            "yield_hits": []}


def _mark_manual(entry: dict, now: float):
    """Give a pending trigger entry manual intent and the manual lifetime from
    this first click (caller holds _manual_lock). Priority, retry time and
    claim ownership stay; a repeated click finds manual=True and changes
    nothing, so the clock is not restarted."""
    entry["manual"] = True
    entry["origin"] = "manual"
    entry["source"] = MANUAL_SOURCE
    entry["since"] = now
    entry["pause_mark"] = _paused_total(now)
    entry["expires_s"] = max(float(entry.get("expires_s", 0.0)), MANUAL_EXPIRES_S)


def _trigger_desc(slug: str, entry: dict) -> str:
    """Log wording of a queue entry: a manual click is "manual '<slug>'", a
    triggered run keeps the trigger wording with its source and priority."""
    if entry.get("manual"):
        return f"manual '{slug}'"
    return f"trigger '{slug}' (queued by {entry['source']}, {entry['priority']})"


def _is_yielded_retry(entry: dict) -> bool:
    """A requeued yielded run that has not run its next pass yet. Not judged by
    `last`: a busy attempt after the first pass overwrites it."""
    return int(entry.get("yield_retries", 0) or 0) > 0


def _finish_yielded_retry(slug: str, entry: dict, now: float):
    """An expired yielded retry finishes as a normal ok run: count the first
    pass once and record the hits it carried."""
    wf = cfg_wf.WORKFLOWS.get(slug)
    if not isinstance(wf, dict):
        return
    with state.workflows_lock:
        _ensure_runtime_entry(slug, wf)
        rt = state.workflows[slug]
        rt["last_status"] = "ok"
        rt["run_count"] = int(rt.get("run_count", 0) or 0) + 1
        rt["last_run_ts"] = now
        hits = _record_hits(slug, wf, rt, entry.get("yield_hits") or ())
    _save_hits(hits)


def _pop_expired_entry(slug: str, entry: dict) -> bool:
    """Keep a newer coalesced request of an expired yielded retry queued.
    Caller holds _manual_lock and has already popped the expired entry;
    returns whether one more run was kept."""
    if not _is_yielded_retry(entry):
        return False
    again = entry.get("again")
    if again is None:
        return False
    again["state"] = "queued"
    again["retry_at"] = 0.0
    _triggers[slug] = again
    return True


def _expire_entry(slug: str, entry: dict, age: float, now: float, kept_again: bool = False):
    """Log and record a queue entry that expired (already removed)."""
    yielded_retry = _is_yielded_retry(entry)
    if yielded_retry:
        _finish_yielded_retry(slug, entry, now)
    end = "finished as ok" if yielded_retry else "dropped"
    if kept_again:
        end += "; one more run queued"
    _log(f"[WORKFLOWS] {_trigger_desc(slug, entry)} expired "
         f"after {age:.0f}s ({entry['attempts']} attempt(s), last: {entry['last'] or 'none'}) -> {end}")
    _note_trigger(slug, trigger_last_outcome="expired", trigger_last_ts=now)


def _note_trigger(slug: str, **fields):
    """Remember trigger facts in the runtime entry (dashboard: on trigger)."""
    wf = cfg_wf.WORKFLOWS.get(slug)
    if not isinstance(wf, dict):
        return
    with state.workflows_lock:
        _ensure_runtime_entry(slug, wf)
        state.workflows[slug].update(fields)


def _sync_waiting():
    """List urgent triggers, queued manual clicks and normal triggers that
    wait in workflows_waiting after a busy attempt or a yielded pass waiting
    to retry (refreshed every tick, Smart Craft ignores entries older than
    30 s), and remove the entries of every listed run that is no longer
    waiting: ran, expired, dropped, reload. A normal trigger is not listed
    before an attempt came back busy or yielded. Busy
    auto runs are listed by the scheduler tick itself. A watcher entry whose
    workflow Auto is off is not listed, nor in workflows_waiting_urgent."""
    global _urgent_listed, _manual_listed, _busy_listed
    now = time.time()
    with state.workflows_lock:
        auto_on = {slug: _wf_auto_enabled(slug, rt)
                   for slug, rt in (getattr(state, "workflows", {}) or {}).items()
                   if isinstance(rt, dict)}
    with _manual_lock:
        def listed(slug, entry):
            return entry.get("origin") != "watcher" or auto_on.get(slug, False)
        urgent = {slug: e["since"] for slug, e in _triggers.items()
                  if e["state"] == "queued" and e["priority"] == "urgent"
                  and listed(slug, e)}
        clicks = {slug: e["since"] for slug, e in _triggers.items()
                  if e["state"] == "queued" and e.get("manual") and slug not in urgent
                  and listed(slug, e)}
        busy = {slug: e["since"] for slug, e in _triggers.items()
                if e["state"] == "queued" and e.get("last") in ("busy", "yielded")
                and slug not in urgent and slug not in clicks and listed(slug, e)}
    current = set(urgent) | set(clicks) | set(busy)
    with state.workflows_lock:
        waiting = getattr(state, "workflows_waiting", None)
        since = getattr(state, "workflows_waiting_since", None)
        for slug in (_urgent_listed | _manual_listed | _busy_listed) - current:
            if waiting is not None:
                waiting.pop(slug, None)
            if since is not None:
                since.pop(slug, None)
        for slug, queued in {**clicks, **urgent, **busy}.items():
            if waiting is not None:
                waiting[slug] = now
            if since is not None:
                since.setdefault(slug, queued)
        _urgent_listed = set(urgent)
        _manual_listed = set(clicks)
        _busy_listed = set(busy)
        state.workflows_waiting_urgent = frozenset(urgent)


def _count_trigger(slug: str, now: float) -> int:
    """Queue times of the last hour, so a runaway trigger shows in the log."""
    times = [t for t in _trigger_times.get(slug, []) if now - t < 3600.0]
    times.append(now)
    _trigger_times[slug] = times
    return len(times)


def _queue_ready() -> bool:
    """Is a dashboard click or a triggered run ready to start?"""
    now = time.time()
    with _manual_lock:
        return any(
            e["state"] == "queued" and e["retry_at"] <= now for e in _triggers.values())


def _queue_rank(entry: dict) -> int:
    """Run order on the queue: urgent triggers (0), urgent runs queued again
    after giving way (1, so the urgent workflow they yielded to goes first),
    dashboard clicks (2), then normal triggers (3)."""
    if entry["priority"] == "urgent":
        return 1 if int(entry.get("yield_retries", 0) or 0) else 0
    return 2 if entry.get("manual") else 3


def _yield_retry_at(entry: dict, now: float) -> float:
    """When a yielded retry may run: the latest retry_at of the urgent
    entries it gave way to that are still in the queue. Entries that have
    gone (ran, expired, cancelled, dropped by a reload) no longer hold it
    back, and it never waits past its own expiry. The caller holds
    _manual_lock."""
    waiting = [other.get("retry_at", 0.0)
               for slug in (entry.get("yield_wait") or ())
               for other in (_triggers.get(slug),)
               if other is not None and other is not entry
               and other.get("state") in ("queued", "running")]
    if not waiting:
        return 0.0
    expires_at = now + max(0.0, float(entry["expires_s"]) - _trigger_age(entry, now))
    return min(max(waiting), expires_at)


def _drain_manual_queue():
    """Take everything that may run now off the queue: urgent triggers first,
    then dashboard clicks, then normal triggers. Expired entries are dropped
    and logged."""
    now = time.time()
    expired = []
    with _manual_lock:
        ready = []
        for slug, entry in list(_triggers.items()):
            if entry["state"] != "queued":
                continue
            age = _trigger_age(entry, now)
            if age >= entry["expires_s"]:
                popped = _triggers.pop(slug)
                kept = _pop_expired_entry(slug, popped)
                expired.append((slug, popped, age, kept))
                continue
            if entry.get("yield_wait"):
                entry["retry_at"] = _yield_retry_at(entry, now)
            if entry["retry_at"] <= now:
                entry["state"] = "running"
                ready.append((_queue_rank(entry), entry["since"], slug))
        ready.sort()
        items = [slug for _, _, slug in ready]
    for slug, entry, age, kept_again in expired:
        _expire_entry(slug, entry, age, now, kept_again)
    if expired:
        _sync_waiting()
    return items


def _requeue(slugs):
    """Put runs taken off the queue back (pause, reload or cancel before
    they ran)."""
    with _manual_lock:
        for slug in slugs:
            entry = _triggers.get(slug)
            if entry is not None and entry["state"] == "running":
                entry["state"] = "queued"
    _sync_waiting()


def _trigger_result(slug, result, started_ts=None, yielded_for=(), yielded_hits=()):
    """After a queue run: retry a run (trigger or manual click) that could not
    start (lock busy, game not running, paused); otherwise it is done. A run
    that arrived while it ran becomes the next pending entry. A feature or
    manual run that yielded to an urgent workflow stays queued to restart
    from step 1 after it, at most twice more and never past its expiry. Its
    retry waits for the urgent entries' retry_at while they remain queued;
    when it expires instead, the first pass finishes as ok and any newer
    coalesced request stays queued. A watcher run (or a run at its retry
    limit) finishes as ok. Returns the effective result ("yielded" while it
    is queued again)."""
    now = time.time()
    started_ts = now if started_ts is None else started_ts
    with _manual_lock:
        entry = _triggers.get(slug)
        if entry is None or entry["state"] != "running":
            return result                # not a queue run (entry already dropped)
        entry["attempts"] += 1
        requeued = False
        if result == "yielded":
            origin = entry.get("origin") or ("manual" if entry.get("manual") else "feature")
            retries = int(entry.get("yield_retries", 0) or 0)
            if (origin in ("feature", "manual") and retries < 2
                    and _trigger_age(entry, now) < entry["expires_s"]):
                entry["last"] = "yielded"
                entry["yield_retries"] = retries + 1
                entry["yield_wait"] = tuple(yielded_for or ())
                entry["state"] = "queued"
                entry["retry_at"] = _yield_retry_at(entry, now)
                hits = list(entry.get("yield_hits") or [])
                for reason in yielded_hits or ():
                    if reason not in hits:
                        hits.append(reason)
                entry["yield_hits"] = hits
                requeued = True
            else:
                result = "ok"            # only now is a yielded run done
                entry["last"] = result
                entry["yield_wait"] = ()
        if requeued:
            ran = False
        elif result == "off":
            entry["last"] = result
            entry["yield_hits"] = []
            again = entry.get("again")
            if again is not None and (again.get("manual") or again.get("origin") != "watcher"):
                again["state"] = "queued"
                again["retry_at"] = 0.0
                _triggers[slug] = again
            else:
                _triggers.pop(slug, None)
            ran = False
        elif result in ("busy", "no_game", "paused"):
            entry["last"] = result
            entry["yield_wait"] = ()
            again = entry.get("again")
            if again is not None:        # coalesce: still one pending run
                if again["priority"] == "urgent":
                    entry["priority"] = "urgent"
                if again.get("origin") == "watcher" and entry.get("origin") == "watcher" \
                        and again.get("watcher_hit"):
                    entry["watcher_hit"] = again["watcher_hit"]
                if again.get("manual") and not entry.get("manual"):
                    entry["manual"] = True
                    entry["origin"] = again.get("origin", "manual")
                    entry["source"] = again["source"]
                    entry["since"] = again["since"]
                    entry["pause_mark"] = again["pause_mark"]
                    entry["expires_s"] = max(entry["expires_s"], again["expires_s"])
                elif again.get("origin") == "feature" and entry.get("origin") == "watcher":
                    entry["origin"] = "feature"
                if again.get("claim_token"):
                    entry["claim_token"] = again["claim_token"]
                entry["again"] = None
            entry["state"] = "queued"
            delay = float(getattr(s, "WORKFLOWS_BUSY_RETRY_S", 10.0)) if result in ("busy", "paused") \
                else TRIGGER_NO_GAME_RETRY_S
            entry["retry_at"] = now + delay
            ran = False
        else:
            entry["last"] = result
            entry["yield_wait"] = ()
            entry["yield_hits"] = []
            waited = _trigger_age(entry, started_ts)
            again = entry.get("again")
            if again is not None:
                _triggers[slug] = again
            else:
                _triggers.pop(slug, None)
            ran = True
    if requeued:
        _log(f"[WORKFLOWS] {_trigger_desc(slug, entry)} yielded to "
             f"{list(entry['yield_wait']) or 'an urgent workflow'}; queued again "
             f"(retry {entry['yield_retries']}/2, {entry['attempts']} attempt(s))")
    elif ran:
        _log(f"[WORKFLOWS] {_trigger_desc(slug, entry)} "
             f"ran after {waited:.0f}s wait ({entry['attempts']} attempt(s)) -> {result}"
             + ("; one more run queued" if again is not None else ""))
        _note_trigger(slug, trigger_last_outcome=f"ran ({result})", trigger_last_wait_s=round(waited, 1),
                      trigger_last_ts=now)
    _sync_waiting()
    return "yielded" if requeued else result


def _drop_triggers(reason: str, keep=None):
    """Forget pending triggers (reload: unknown targets; shutdown: all)."""
    with _manual_lock:
        dropped = [(slug, _triggers.pop(slug)) for slug in list(_triggers)
                   if keep is None or slug not in keep]
    for slug, entry in dropped:
        label = f"manual '{slug}'" if entry.get("manual") else f"trigger '{slug}'"
        _log(f"[WORKFLOWS] {label} dropped ({reason})")
    _sync_waiting()
    return [slug for slug, _ in dropped]


def trigger_snapshot() -> dict:
    """Pending triggers for the dashboard: slug -> {source, priority, age_s, attempts}."""
    now = time.time()
    with _manual_lock:
        return {slug: {"source": e["source"], "priority": e["priority"], "state": e["state"],
                       "age_s": round(_trigger_age(e, now), 1), "attempts": e["attempts"],
                       "last": e["last"], "manual": bool(e.get("manual", False))}
                for slug, e in _triggers.items()}


def _run_queue() -> bool:
    """Run what is on the queue now (dashboard clicks and triggered runs).
    Returns True when the tick must end (pause, reload)."""
    items = _drain_manual_queue()
    for index, slug in enumerate(items):
        if _automation_paused():
            _requeue(items[index:])
            return True
        now = time.time()
        expired = None
        with _manual_lock:
            entry = _triggers.get(slug)
            if entry is None:
                continue
            if entry.get("state") == "running":
                age = _trigger_age(entry, now)
                if age >= entry["expires_s"]:
                    popped = _triggers.pop(slug, None)
                    kept = _pop_expired_entry(slug, popped) if popped is not None else False
                    expired = (entry, age, kept)
        if expired is not None:
            # An earlier run in this drain outlived this entry's limit.
            _expire_entry(slug, expired[0], expired[1], now, expired[2])
            _sync_waiting()
            continue
        wf = cfg_wf.WORKFLOWS.get(slug)
        if not wf:
            _drop_triggers("target no longer exists", keep=set(cfg_wf.WORKFLOWS))
            continue
        with state.workflows_lock:
            _ensure_runtime_entry(slug, wf)
            rt = state.workflows[slug]
        _reset_defer()
        started = time.time()
        with _manual_lock:
            entry = _triggers.get(slug)
            claim_token = entry.get("claim_token") if entry and entry.get("state") == "running" else None
            triggered_run = (entry is not None and entry.get("state") == "running"
                             and not entry.get("manual"))
            needs_auto = triggered_run and entry.get("origin") == "watcher"
            watcher_hit = entry.get("watcher_hit") if entry and entry.get("origin") == "watcher" else ""
            if entry is not None and entry.get("yield_hits"):
                _run_hits[:] = list(entry["yield_hits"])
            if entry is not None:
                entry["yield_wait"] = ()
            _queue_executing[0] = slug
        state.delve_claim_run = claim_token
        if claim_token:
            # Keep the actuator's state token on the claim this run owns, so
            # a retried claim cannot leave a stale token behind.
            state.delve_claim_token = claim_token
        try:
            inputs_sent = False
            try:
                run_kwargs = dict(manual=True, triggered=triggered_run)
                if needs_auto:
                    run_kwargs["needs_auto"] = True
                _run_input.sent = False
                _run_input.active = True
                try:
                    result = _run_workflow(slug, wf, **run_kwargs)
                finally:
                    _run_input.active = False
                    inputs_sent = bool(getattr(_run_input, "sent", False))
            finally:
                state.delve_claim_run = None
            yielded_for = tuple(_run_yield[0] or ()) if result == "yielded" else ()
            yielded_hits = tuple(_run_hits) if result == "yielded" else ()
            result = _trigger_result(slug, result, started, yielded_for, yielded_hits)
            if claim_token and result == "ok":
                state.delve_claim_landed = time.time()
                if getattr(state, "delve_claim_token", None) == claim_token:
                    state.delve_claim_token = None
        finally:
            with _manual_lock:
                if _queue_executing[0] == slug:
                    _queue_executing[0] = None
        with state.workflows_lock:
            rt["last_status"] = result
            rt["last_run_ts"] = time.time()
            if result == "ok":
                rt["run_count"] = rt.get("run_count", 0) + 1
                # A watcher run's own note ("stats panel open") is the hit
                # when the workflow only sent inputs without noting one, or
                # only cleared the close-menu X its checks found. A step
                # that records its own result (including a visited Freebies
                # with no claim) keeps that decision.
                if (watcher_hit and inputs_sent and not _run_decided_hit[0]
                        and (not _run_hits or _only_close_menu_hit())):
                    _run_hits[:] = [watcher_hit]
            if result == "off":
                rt["next_due_ts"] = 0.0
            elif (_timer_trigger(wf) is not None
                  and result not in ("busy", "no_game", "paused", "yielded")):
                rt["next_due_ts"] = _next_due(wf)
            if result == "yielded":
                hits = None         # retried from the start; count only the final pass
            else:
                _apply_defer(rt)
                hits = None if result == "off" else _record_hits(slug, wf, rt)
        _save_hits(hits)
        if result != "yielded":
            with _manual_lock:
                entry = _triggers.get(slug)
                if entry is not None and entry.get("yield_hits"):
                    entry["yield_hits"] = []
        if _cancel_evt.is_set():
            _requeue(items[index + 1:])
            return True
        if _reload_evt.is_set():
            _requeue(items[index + 1:])
            return True
    return False


def _scheduler_tick():
    # This boundary belongs exclusively to the worker; nested calls and all
    # result accounting from the previous tick have finished before reload.
    _cancel_evt.clear()
    _apply_pending_reload()
    _track_pause(time.time())
    _sync_waiting()                       # keep urgent triggers fresh for Smart Craft
    try:
        from features import agent_jobs    # a waiting job needs a queue entry of its own
        agent_jobs.pump()
    except Exception as exc:
        _log(f"[WORKFLOWS] agent jobs pump failed: {type(exc).__name__}: {exc}")
    if _reload_evt.is_set():
        return  # another reload arrived while the candidate was being loaded
    if _automation_paused():
        return  # "pause after current": queued runs stay queued until resume
    # 1) Dashboard clicks and triggered runs first (validated when enqueued).
    if _run_queue():
        return

    # 2) Auto runs: collect due, FIFO by next_due_ts
    now = time.time()
    due = []
    with state.workflows_lock:
        for slug, wf, rt in _eligible_workflows():
            nxt = rt.get("next_due_ts", 0.0)
            if nxt <= 0.0:
                # First seen since enable -> schedule
                rt["next_due_ts"] = _next_due(wf)
                continue
            if nxt <= now:
                due.append((nxt, slug, wf, rt))
    due.sort(key=lambda t: t[0])

    for nxt, slug, wf, rt in due:
        if _cancel_evt.is_set() or _automation_paused():
            return
        # A triggered run goes before any further due workflow.
        if _queue_ready() and _run_queue():
            return
        if _cancel_evt.is_set() or _automation_paused():
            return
        with state.workflows_lock:
            # Same predicate as _eligible_workflows: a policy workflow is judged
            # by the strategy, not by the mirrored runtime flag, so a mirror
            # that is a moment behind (or stale after a hand-edited store)
            # cannot skip a workflow the strategy enables (review follow-up 3,
            # CR F2). For every other workflow this is rt["enabled"].
            if not _wf_auto_enabled(slug, rt):
                continue
        _reset_defer()
        started = time.time()
        result = _run_workflow(slug, wf, manual=False, needs_auto=True, origin="timer")
        if result == "yielded":
            result = "ok"               # timer runs keep their next-run-does-the-rest
        if result == "off":
            with state.workflows_lock:
                rt["last_status"] = result
                rt["next_due_ts"] = 0.0
                if slug not in _urgent_listed and slug not in _manual_listed:
                    state.workflows_waiting.pop(slug, None)
                    since = getattr(state, "workflows_waiting_since", None)
                    if since is not None:
                        since.pop(slug, None)
            continue
        _note_lateness(slug, wf, rt, nxt, started, result)
        with state.workflows_lock:
            rt["last_status"] = result
            rt["last_run_ts"] = time.time()
            if result == "ok":
                rt["run_count"] = rt.get("run_count", 0) + 1
            since = getattr(state, "workflows_waiting_since", None)
            if result == "busy":
                state.workflows_waiting[slug] = time.time()
                if since is not None:
                    since.setdefault(slug, time.time())
            elif slug not in _urgent_listed and slug not in _manual_listed:
                state.workflows_waiting.pop(slug, None)
                if since is not None:
                    since.pop(slug, None)
            if result in ("busy", "paused"):
                rt["next_due_ts"] = time.time() + float(getattr(s, "WORKFLOWS_BUSY_RETRY_S", 10.0))
            elif result == "no_game":
                rt["next_due_ts"] = time.time() + 30.0
            else:
                rt["next_due_ts"] = _next_due(wf)
            _apply_defer(rt)
            hits = _record_hits(slug, wf, rt)
        _save_hits(hits)
        if _reload_evt.is_set():
            return


def _worker():
    _log("[WORKFLOWS] worker thread started")
    _interruptible_sleep(3.0)
    while not _stop_evt.is_set():
        try:
            _scheduler_tick()
        except Exception as e:
            _log(f"[WORKFLOWS] scheduler error: {type(e).__name__}: {e}")
        # Tick every 1s (cheap; no ADB calls here)
        _wake_evt.wait(timeout=1.0)
        if _wake_evt.is_set():
            _wake_evt.clear()


# ============================================================
#  Public API
# ============================================================

def start():
    """Start the scheduler thread (idempotent)."""
    global _thread, _thread_started
    if _thread_started:
        return
    _thread_started = True
    seed_saved_auto()
    _stop_evt.clear()
    _cancel_evt.clear()
    for slug, wf in cfg_wf.WORKFLOWS.items():
        if isinstance(wf, dict):
            _ensure_runtime_entry(slug, wf)
    sync_freebies_statistics()
    _load_hits()
    _thread = threading.Thread(target=_worker, daemon=True, name="workflows-worker")
    _thread.start()


def wake():
    """Let the scheduler run its next tick now (e.g. after a resume)."""
    _wake_evt.set()


def _cancel_if_running(slug: str):
    """A switch turned off: cancel only the running top-level workflow."""
    with state.workflows_lock:
        if _run_top[0] == slug:
            _cancel_evt.set()


def on_watcher_hit(name: str, hit=None):
    """A watcher hit: start the workflows whose triggers name `name`.

    Applies the workflow switch, the pause rule and the trigger cooldown
    (default 15 s). While paused, nothing starts and no cooldown is set."""
    if _automation_paused():
        return
    now = time.time()
    known = cfg_wf.WORKFLOWS
    for slug, wf in list(known.items()):
        if not isinstance(wf, dict):
            continue
        matching = [t for t in (wf.get("triggers") or [])
                    if isinstance(t, dict) and t.get("watcher") == name]
        if not matching:
            continue
        chosen = None
        with state.workflows_lock:
            _ensure_runtime_entry(slug, wf)
            rt = state.workflows[slug]
            if not _wf_auto_enabled(slug, rt):
                continue
            fired_at = rt.setdefault("watcher_fired_ts", {})
            for trigger in matching:
                cooldown = trigger.get("cooldown_s")
                cooldown = 15.0 if cooldown in (None, "") else max(0.0, float(cooldown))
                last = float(fired_at.get(name, 0.0) or 0.0)
                if cooldown > 0 and last and now - last < cooldown:
                    continue
                chosen = trigger
                break
        if chosen is None:
            continue
        message = hit if isinstance(hit, str) else repr(hit)
        if len(message) > 120:
            message = message[:117] + "..."
        queued = queue_run(slug, priority=chosen.get("priority") or "normal",
                           expires_s=chosen.get("expires_s"), source=f"watcher {name}",
                           origin="watcher", watcher_hit=message)
        if queued:
            with state.workflows_lock:
                rt = state.workflows.get(slug)
                if rt is not None:
                    rt.setdefault("watcher_fired_ts", {})[name] = now
        bot_log(f"[WATCH] {name}: hit ({message}) -> {slug} "
                f"{'queued' if queued else 'not queued'}", "TXT")


def retry_waiting_now():
    """Make the auto workflows and queued runs (triggers and manual clicks)
    that wait for the action lock due at once. Called by a long lock holder
    (Smart Craft) right after it paused for them."""
    now = time.time()
    with state.workflows_lock:
        for slug in list(state.workflows_waiting):
            rt = state.workflows.get(slug)
            if rt and _wf_auto_enabled(slug, rt):
                rt["next_due_ts"] = min(rt.get("next_due_ts", now) or now, now)
    with _manual_lock:
        for entry in _triggers.values():
            if entry["state"] == "queued" and entry["last"] == "busy":
                entry["retry_at"] = min(entry["retry_at"], now)
    _wake_evt.set()


def toggle_wf(slug: str) -> bool:
    """Per-WF auto toggle. The six policy workflows are strategy controls from
    phase 2: the strategy writes the field, mirrors it into the runtime entry
    and temp/workflow_auto.json, and returns the new state."""
    from features.policy import strategy
    if slug in strategy.POLICY_SWITCHES:
        was = None
        try:
            was = bool(strategy.policy_switch_enabled(slug))
            enabled = strategy.toggle_policy_switch(slug)
        except Exception as exc:
            _log(f"[WORKFLOWS] '{slug}' Auto switch failed: {type(exc).__name__}: {exc}")
            # The store may be committed already (a mirror failure no longer
            # raises): report the committed state, not a blanket False
            # (review follow-up 4, CR F10).
            try:
                enabled = bool(strategy.policy_switch_state().get(slug))
            except Exception:
                enabled = False
        if was and not enabled:
            _cancel_if_running(slug)
        return enabled
    return _toggle_wf_runtime(slug)


@_with_state_lock
def _toggle_wf_runtime(slug: str) -> bool:
    """The plain Auto toggle of a workflow that serves no strategy goal."""
    wf = cfg_wf.WORKFLOWS.get(slug)
    if not wf:
        return False
    _ensure_runtime_entry(slug, wf)
    rt = state.workflows[slug]
    was = bool(rt.get("enabled", False))
    rt["enabled"] = not was
    if rt["enabled"]:
        rt["next_due_ts"] = _next_due(wf)
        _wake_evt.set()
    else:
        rt["next_due_ts"] = 0.0
        state.workflows_waiting.pop(slug, None)
        getattr(state, "workflows_waiting_since", {}).pop(slug, None)
        if was:
            _cancel_if_running(slug)
    _save_auto(slug, rt["enabled"])
    if slug == "freebies":
        sync_freebies_statistics()
    _log(f"[WORKFLOWS] '{slug}' Auto {'on' if rt['enabled'] else 'off'} (dashboard)")
    return rt["enabled"]


def sync_freebies_statistics():
    """Gem statistics follow the Freebies workflow Auto switch."""
    try:
        from features import freebies
        rt = state.workflows.get("freebies")
        enabled = bool(rt and _wf_auto_enabled("freebies", rt))
        freebies.sync_statistics(enabled)
    except Exception as exc:
        _log(f"[WORKFLOWS] failed to sync Freebies statistics: {type(exc).__name__}: {exc}")


def apply_policy_switch(slug: str, enabled: bool, log: bool = True,
                        persist: bool = True) -> bool:
    """Mirror one strategy-owned Auto switch into the runtime entry and
    temp/workflow_auto.json (features/policy/strategy.py). Idempotent: a start
    or a preset change writes only what differs. The file write stays outside
    the state lock.

    `persist=False` updates the runtime entry only: the no-store fallback must
    not rewrite the saved switches (review follow-up 4, CR F9)."""
    enabled = bool(enabled)
    wf = cfg_wf.WORKFLOWS.get(slug)
    if not wf:
        return enabled
    if persist:
        saved = _saved_auto().get(slug)
        if saved is not enabled:
            _save_auto(slug, enabled)
    with state.workflows_lock:
        _ensure_runtime_entry(slug, wf)
        rt = state.workflows[slug]
        changed = bool(rt.get("enabled", False)) != enabled
        rt["enabled"] = enabled
        if enabled:
            if changed or not rt.get("next_due_ts"):
                rt["next_due_ts"] = _next_due(wf)
            _wake_evt.set()
        else:
            rt["next_due_ts"] = 0.0
            state.workflows_waiting.pop(slug, None)
            getattr(state, "workflows_waiting_since", {}).pop(slug, None)
    if changed and log:
        _log(f"[WORKFLOWS] '{slug}' Auto {'on' if enabled else 'off'} (strategy)")
    return enabled


@_with_state_lock
def manual_trigger(slug: str):
    """Queue a manual run (dashboard "Run"). Only an unknown slug rejects it.
    Otherwise the run enters the trigger queue with `manual`
    set: it keeps manual semantics (takes the action lock at its start, runs
    whatever the workflow's Auto switch says) and waits its turn while another
    workflow runs or a feature holds the lock, retried like a triggered run
    and expiring after MANUAL_EXPIRES_S of unpaused time. A click for a slug
    already queued (or reserved to run next) is not queued twice; a click for
    a queued trigger gives that entry manual semantics and a manual lifetime
    (priority and claim stay); repeated clicks do not restart the clock; one
    for a target that is actually running queues one further run."""
    wf = cfg_wf.WORKFLOWS.get(slug)
    if not wf:
        _push_toast(f"Unknown workflow: {slug}", error=True)
        return False
    name = wf.get("name", slug) if isinstance(wf, dict) else slug
    running = getattr(state, "workflows_running", None)
    now = time.time()
    became_manual = False
    with _manual_lock:
        entry = _triggers.get(slug)
        executing = (entry is not None and entry.get("state") == "running"
                     and _queue_executing[0] == slug)
        if entry is None:
            _triggers[slug] = _new_trigger(MANUAL_SOURCE, "normal", MANUAL_EXPIRES_S, now, manual=True)
            outcome = "queued"
        elif executing and entry.get("again") is None:
            entry["again"] = _new_trigger(MANUAL_SOURCE, "normal", MANUAL_EXPIRES_S, now, manual=True)
            outcome = "queued once more"
        else:
            pending = entry.get("again") or entry
            if not pending.get("manual"):
                _mark_manual(pending, now)
                became_manual = True
            outcome = "dropped as duplicate"
    if outcome in ("queued", "queued once more") or became_manual:
        _note_trigger(slug, trigger_source=MANUAL_SOURCE)
    _sync_waiting()
    _wake_evt.set()
    if outcome == "queued":
        if running and running != slug:
            _log(f"[WORKFLOWS] manual '{slug}' queued - waits for '{running}'")
            _push_toast(f"Workflow '{name}' queued - runs after '{running}'")
        else:
            _log(f"[WORKFLOWS] manual '{slug}' queued")
            _push_toast(f"Workflow '{name}' queued")
    elif outcome == "queued once more":
        _log(f"[WORKFLOWS] manual '{slug}' queued once more (target running)")
        _push_toast(f"Workflow '{name}' is running - one more run queued")
    else:
        _log(f"[WORKFLOWS] manual '{slug}' already queued - not queued twice")
        _push_toast(f"Workflow '{name}' is already queued")
    return True


def claim_token_pending(slug: str, token) -> bool:
    """True while a trigger entry still owns `token` (queued or running)."""
    if not token:
        return False
    with _manual_lock:
        entry = _triggers.get(slug)
        if entry is None:
            return False
        if entry.get("claim_token") == token:
            return True
        again = entry.get("again") or {}
        return again.get("claim_token") == token


def queue_run(slug: str, priority: str = "normal", expires_s=None, source: str = "a feature",
              claim_token=None, origin: str = "feature", watcher_hit: str = None) -> bool:
    """Trigger a run (Founders after a claim, a trigger_workflow step). It
    queues while a workflow is running (the run waits its turn) and survives
    a busy lock or a missing game until `expires_s` (default
    TRIGGER_EXPIRES_S) of unpaused time has passed. A dashboard click uses
    the same queue (manual_trigger) with manual semantics. Coalesced: a
    trigger for a target that is already queued is dropped; one for a target
    that is running queues one further run. `priority` "urgent" makes Smart
    Craft yield for it. Refused for an unknown slug; `auto_prestige` is
    also refused (and logged) unless
    features.prestige_gate.prestige_allowed() - a trigger must not start a
    prestige while Auto-Prestige is off (plan 2.2 item 3). Helper (no triggers)
    workflows are allowed. `origin` is "watcher" for a watcher hit, "manual"
    for a manual run's continuation, or "feature" otherwise; only a watcher
    or timer run re-checks Auto at its start, while a merged click or feature
    entry keeps its explicit origin. `origin="manual"` also sets the manual
    flag, so a manual continuation keeps its lock-at-start semantics."""
    if slug not in cfg_wf.WORKFLOWS:
        return False
    if slug == prestige_gate.AUTO_PRESTIGE:
        allowed, why = prestige_gate.prestige_allowed()
        if not allowed:
            _log(f"[WORKFLOWS] '{slug}' trigger by {source} refused: {why}")
            return False
    priority = "urgent" if str(priority).strip().lower() == "urgent" else "normal"
    manual = origin == "manual"
    now = time.time()
    with _manual_lock:
        entry = _triggers.get(slug)
        if entry is None:
            _triggers[slug] = _new_trigger(source, priority, expires_s, now,
                                           manual=manual, origin=origin, watcher_hit=watcher_hit)
            _triggers[slug]["claim_token"] = claim_token
            outcome = "queued"
        elif entry["state"] == "running" and _queue_executing[0] == slug and entry["again"] is None:
            entry["again"] = _new_trigger(source, priority, expires_s, now,
                                          manual=manual, origin=origin, watcher_hit=watcher_hit)
            entry["again"]["claim_token"] = claim_token
            outcome = "queued once more (target running)"
        else:
            pending = entry["again"] or entry
            if origin == "manual" and not pending.get("manual"):
                _mark_manual(pending, now)
            elif origin == "feature" and pending.get("origin") == "watcher":
                pending["origin"] = "feature"
            if origin == "watcher" and pending.get("origin") == "watcher" and watcher_hit:
                pending["watcher_hit"] = watcher_hit
            if priority == "urgent":
                pending["priority"] = "urgent"
            if claim_token:
                # Review follow-up 2 (B1-cycle): a duplicate is not a lost
                # claim when it has a carrier. Bind the token to the queued or
                # next run instead of leaving it unowned.
                pending["claim_token"] = claim_token
            outcome = "dropped as duplicate"
        per_hour = _count_trigger(slug, now)
    if outcome == "dropped as duplicate":
        _note_trigger(slug, trigger_source=source, trigger_last_outcome="dropped as duplicate",
                      trigger_last_ts=now)
    else:
        _note_trigger(slug, trigger_source=source)
    _sync_waiting()
    _wake_evt.set()
    if outcome == "queued":
        _log(f"[WORKFLOWS] '{slug}' queued by {source} ({priority}; {per_hour} in the last hour)")
    else:
        _log(f"[WORKFLOWS] '{slug}' trigger by {source} {outcome} ({per_hour} in the last hour)")
    return True


def reload_workflows():
    """Request reload; only the workflow worker may publish definitions."""
    with state.workflows_lock:
        _reload_evt.set()
        state.workflows_reload_status = "pending"
        state.workflows_reload_error = ""
    # Do not set _wake_evt: that would shorten a running workflow's waits.
    _log("[WORKFLOWS] reload requested; applying at next idle scheduler boundary")


def _apply_pending_reload():
    """Worker-only; keep the active generation intact on any loading error."""
    with state.workflows_lock:
        if not _reload_evt.is_set():
            return
        _reload_evt.clear()
    try:
        candidate = cfg_wf.load_workflow_definitions()
        with state.workflows_lock:
            # Publish definitions and matching runtime as one metadata update.
            runtime = {slug: state.workflows[slug] if slug in state.workflows else _new_runtime_entry(wf, slug)
                       for slug, wf in candidate.items()}
            _drop_triggers("target removed by a reload", keep=set(candidate))
            state.workflows = runtime
            cfg_wf.WORKFLOWS = candidate
            state.workflows_reload_status = "pending" if _reload_evt.is_set() else "applied"
            state.workflows_reload_error = ""
        _log("[WORKFLOWS] reload completed")
    except Exception as e:
        message = f"{type(e).__name__}: {e}"
        with state.workflows_lock:
            state.workflows_reload_status = "pending" if _reload_evt.is_set() else "error"
            state.workflows_reload_error = message
        _log(f"[WORKFLOWS] reload failed; keeping active definitions: {message}")
