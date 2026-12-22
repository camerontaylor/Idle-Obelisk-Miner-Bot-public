# features/watchers.py - run one watch list on each Frame
"""Watchers: detection separated from action (docs/WATCHERS_PROPOSAL.md).

`features/watch_list.py` is the one table, in run order. Every pass the frame
loop hands one Frame to `run(watchers, frame)`: the due watchers are called in
list order with `check(frame)`. A watcher either records a fact or returns a
hit; a hit calls `workflows.on_watcher_hit(name, hit)`, which applies the
switch, pause and cooldown rules and queues the workflows that name it.

A watcher never holds the action lock. One that raises is counted, and the
other watchers still run. Its error line is logged at most once a minute per
watcher, whatever the text, with the latest error and how many were not logged
since the last line. A check longer than SLOW_S is logged with its name, at
most once a minute per watcher. A frame of None (no capture) calls each
watcher's optional `on_gap`. While the game is not running only the
`game_running` check runs (so it can turn tracking back on); the other
watchers get their `on_gap` hooks, and the star watcher uses that to reset
at once and release a rainbow hold.
"""
import collections
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import config.app_state as state
from core.file_logger import bot_log

HOUR_S = 3600.0
SLOW_S = 0.150           # a check slower than this is logged (with its name)
SLOW_LOG_EVERY_S = 60.0


@dataclass
class Watcher:
    name: str
    check: Callable[[Any], Any]       # Frame -> a hit (truthy, ideally text) or None
    every_s: float = 0.0              # 0: every frame
    needs_mine: bool = True           # skip frames off the mine
    says: str = ""                    # dashboard text: what a hit means
    on_gap: Optional[Callable[[], Any]] = None   # no frame / game not running
    # runtime
    last_run_ts: float = 0.0
    last_hit_ts: float = 0.0
    last_hit: str = ""
    last_error: str = ""
    last_error_ts: float = 0.0
    runs: int = 0
    hit_count: int = 0
    errors: int = 0
    slow_count: int = 0
    last_cost_ms: float = 0.0
    max_cost_ms: float = 0.0
    hit_times: collections.deque = field(default_factory=collections.deque)
    _slow_log_ts: float = 0.0
    _error_log_ts: float = 0.0
    _error_suppressed: int = 0

    def due(self, now: float) -> bool:
        return self.every_s <= 0 or now - self.last_run_ts >= self.every_s

    def hits_per_hour(self, now: float) -> int:
        while self.hit_times and now - self.hit_times[0] > HOUR_S:
            self.hit_times.popleft()
        return len(self.hit_times)


def _short(hit) -> str:
    text = hit if isinstance(hit, str) else repr(hit)
    return text if len(text) <= 120 else text[:117] + "..."


def _error(w: Watcher, exc: Exception, now: float) -> None:
    w.errors += 1
    w.last_error = f"{type(exc).__name__}: {exc}"
    w.last_error_ts = now
    # A failing check can run every frame (~8000 lines/hour). Log at most
    # once a minute per watcher, whatever the text; the line names the latest
    # error and how many errors were skipped since the last line.
    if not w._error_log_ts or now - w._error_log_ts >= SLOW_LOG_EVERY_S:
        suppressed = w._error_suppressed
        w._error_log_ts = now
        w._error_suppressed = 0
        bot_log(f"[WATCH] {w.name} error: {w.last_error} "
                f"({suppressed} not logged since last line)", "FULL")
    else:
        w._error_suppressed += 1


def _gap(watchers, now: float) -> dict:
    """No frame: call the optional on_gap hooks."""
    for w in watchers:
        _gap_hook(w, now)
    publish(watchers, now)
    return {}


def _gap_hook(w, now: float) -> None:
    if w.on_gap is None:
        return
    try:
        w.on_gap()
    except Exception as exc:
        _error(w, exc, now)


def run(watchers, frame, now: Optional[float] = None) -> dict:
    """Run the due watchers of `watchers` on one Frame in list order.

    Returns {name: hit} for the watchers that hit. Frame None calls only
    on_gap hooks. While the game is not running only game_running runs; the
    other watchers get on_gap (star state still resets, handles release).
    """
    now = time.time() if now is None else now
    if frame is None:
        return _gap(watchers, now)
    was_running = bool(getattr(state, "game_running", False))
    hits = {}
    for w in watchers:
        if not was_running and w.name != "game_running":
            _gap_hook(w, now)
            continue
        if not w.due(now):
            continue
        if w.needs_mine and not frame.on_mine:
            continue
        w.last_run_ts = now
        w.runs += 1
        started = time.perf_counter()
        try:
            hit = w.check(frame)
            if hit:
                hits[w.name] = hit
                w.last_hit_ts = now
                w.last_hit = _short(hit)
                w.hit_count += 1
                w.hit_times.append(now)
                from features import workflows
                workflows.on_watcher_hit(w.name, hit)
        except Exception as exc:
            _error(w, exc, now)
        finally:
            cost = time.perf_counter() - started
            w.last_cost_ms = cost * 1000.0
            if w.last_cost_ms > w.max_cost_ms:
                w.max_cost_ms = w.last_cost_ms
            if cost > SLOW_S:
                w.slow_count += 1
                if not w._slow_log_ts or now - w._slow_log_ts >= SLOW_LOG_EVERY_S:
                    w._slow_log_ts = now
                    bot_log(f"[WATCH] {w.name} took {w.last_cost_ms:.0f} ms (slow check)", "FULL")
    publish(watchers, now)
    return hits


def status(watchers=None, now: Optional[float] = None) -> list:
    if watchers is None:
        from features import watch_list
        watchers = watch_list.watchers()
    now = time.time() if now is None else now
    return [{"name": w.name, "every_s": w.every_s, "needs_mine": w.needs_mine,
             "says": w.says, "runs": w.runs, "hits": w.hit_count,
             "hits_per_hour": w.hits_per_hour(now), "errors": w.errors,
             "slow": w.slow_count,
             "last_run_ts": w.last_run_ts, "last_hit_ts": w.last_hit_ts,
             "last_hit": w.last_hit, "last_error": w.last_error,
             "last_error_ts": w.last_error_ts,
             "last_cost_ms": w.last_cost_ms, "max_cost_ms": w.max_cost_ms}
            for w in watchers]


def publish(watchers=None, now: Optional[float] = None) -> None:
    """Copy the status into app state for web/state_builder.py."""
    state.watcher_status = status(watchers, now)
