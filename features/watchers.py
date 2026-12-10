# features/watchers.py - one host loop for passive screen checks (experiment)
"""Watchers: detection separated from action (docs/WATCHERS_PROPOSAL.md).

A Watcher is a named detector that runs on a shared frame. The host (today
the Stars worker, features/star_catcher.py, every STAR_CATCHER_INTERVAL_S)
calls tick() once per check with the frame it already took; tick() works out
which watchers are due, computes `on_mine` once if any due watcher needs it,
and runs their detect() in registration order. A watcher never holds the
action lock.

detect(frame, gray, now) returns a hit (anything truthy) or None/False. A
hit is a hint, never a fact. What happens next:
  observe_only  log and count the hit, nothing else (every new watcher
                starts here: live checks on saturn are limited to logs);
  act           a lock-free callable, act(hit) - for example a passive tap
                through core.tapper.passive_tap, or a logger;
  trigger       workflows.queue_run(trigger, priority, expires_s) at most
                once per cooldown_s; the triggered workflow re-checks the
                screen under the action lock before acting.

A detector that raises is logged (error_log text, level FULL), its error is
kept for the dashboard, and the other watchers of the tick still run.

Status for the dashboard: state.watcher_status (list of dicts, see status()).
"""
import collections
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import config.app_state as state
from core.file_logger import bot_log

HOUR_S = 3600.0


@dataclass
class Watcher:
    name: str
    detect: Callable[[Any, Any, float], Any]
    every_s: float = 0.0              # 0: every host tick
    needs_mine: bool = True           # skip unless the mine HUD is visible
    act: Optional[Callable[[Any], Any]] = None
    trigger: Optional[str] = None     # workflow slug for workflows.queue_run
    priority: str = "normal"
    expires_s: Optional[float] = None
    cooldown_s: float = 0.0           # minimum time between two acts/triggers
    observe_only: bool = False
    fast: bool = False                # also runs on the star stream's in-between frames (tick fast_only)
    error_log: str = ""               # log text before ": <error>"; default "[WATCH] <name> error"
    # runtime
    last_run_ts: float = 0.0
    last_hit_ts: float = 0.0
    last_fire_ts: float = 0.0
    last_hit: str = ""
    last_error: str = ""
    last_error_ts: float = 0.0
    runs: int = 0
    hit_count: int = 0
    fired: int = 0
    hit_times: collections.deque = field(default_factory=collections.deque)

    def due(self, now: float) -> bool:
        return self.every_s <= 0 or now - self.last_run_ts >= self.every_s

    def hits_per_hour(self, now: float) -> int:
        while self.hit_times and now - self.hit_times[0] > HOUR_S:
            self.hit_times.popleft()
        return len(self.hit_times)


_lock = threading.Lock()
_registry: "collections.OrderedDict[str, Watcher]" = collections.OrderedDict()


def register(watcher: Watcher) -> Watcher:
    """Add a watcher (or replace the one with the same name, keeping its place)."""
    with _lock:
        _registry[watcher.name] = watcher
    return watcher


def unregister(name: str) -> None:
    with _lock:
        _registry.pop(name, None)


def registered() -> list:
    with _lock:
        return list(_registry.values())


def get(name: str) -> Optional[Watcher]:
    with _lock:
        return _registry.get(name)


def _short(hit) -> str:
    text = hit if isinstance(hit, str) else repr(hit)
    return text if len(text) <= 120 else text[:117] + "..."


def _fire(w: Watcher, hit, now: float) -> None:
    if w.observe_only:
        bot_log(f"[WATCH] {w.name}: hit (observe only): {_short(hit)}", "TXT")
        return
    if w.act is None and not w.trigger:
        return
    if w.cooldown_s > 0 and now - w.last_fire_ts < w.cooldown_s:
        return
    w.last_fire_ts = now
    w.fired += 1
    if w.act is not None:
        w.act(hit)
    if w.trigger:
        from features import workflows
        queued = workflows.queue_run(w.trigger, priority=w.priority, expires_s=w.expires_s,
                                     source=f"watcher {w.name}")
        bot_log(f"[WATCH] {w.name}: hit ({_short(hit)}) -> {w.trigger} "
                f"{'queued' if queued else 'not queued'}", "TXT")


def tick(frame, gray, now: Optional[float] = None, on_mine: Optional[Any] = None,
         fast_only: bool = False) -> dict:
    """Run every due watcher on one shared frame. `on_mine` may be a bool
    (already known to the host), a callable (evaluated at most once, only if
    a due watcher needs it) or None (computed from `gray` through
    floors.on_mine). `fast_only` runs only the watchers flagged `fast` (the
    star stream calls it on every frame between the regular ticks). Returns {name: hit} for the watchers that hit."""
    now = time.time() if now is None else now
    hits = {}
    mine_known = isinstance(on_mine, bool)
    mine = on_mine if mine_known else None
    for w in registered():
        if fast_only and not w.fast:
            continue
        if not w.due(now):
            continue
        if w.needs_mine:
            if not mine_known:
                try:
                    if callable(on_mine):
                        mine = bool(on_mine())
                    else:
                        from features import floors
                        mine = bool(gray is not None and floors.on_mine(gray))
                except Exception as exc:
                    bot_log(f"[WATCH] on_mine check error: {type(exc).__name__}: {exc}", "FULL")
                    mine = False
                mine_known = True
            if not mine:
                continue
        w.last_run_ts = now
        w.runs += 1
        try:
            hit = w.detect(frame, gray, now)
            if hit:
                hits[w.name] = hit
                w.last_hit_ts = now
                w.last_hit = _short(hit)
                w.hit_count += 1
                w.hit_times.append(w.last_hit_ts)
                _fire(w, hit, w.last_hit_ts)
        except Exception as exc:
            w.last_error = f"{type(exc).__name__}: {exc}"
            w.last_error_ts = now
            bot_log(f"{w.error_log or f'[WATCH] {w.name} error'}: {w.last_error}", "FULL")
    if not fast_only:
        publish(now)
    return hits


def status(now: Optional[float] = None) -> list:
    now = time.time() if now is None else now
    return [{"name": w.name, "every_s": w.every_s, "needs_mine": w.needs_mine,
             "observe_only": w.observe_only, "trigger": w.trigger or "",
             "runs": w.runs, "hits": w.hit_count, "hits_per_hour": w.hits_per_hour(now),
             "fired": w.fired, "last_run_ts": w.last_run_ts, "last_hit_ts": w.last_hit_ts,
             "last_hit": w.last_hit, "last_error": w.last_error, "last_error_ts": w.last_error_ts}
            for w in registered()]


def publish(now: Optional[float] = None) -> None:
    """Copy the status into app state for web/state_builder.py."""
    state.watcher_status = status(now)
