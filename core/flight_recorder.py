"""Flight recorder: bounded in-memory rings of frames, inputs and log lines.

Experiment (docs/DEVELOPMENT_NOTES.md, "Flight recorder & replay"). With
FLIGHT_RECORDER_ENABLED off every hook returns after one attribute read.

- note_frame: core/screen_cache.capture_screen hands over the raw PNG bytes
  of each validated capture (no decoding or re-encoding here).
- note_input: core/tapper (send_input, path, passive_tap) records every
  input with the calling feature/workflow.
- note_log: core/file_logger.bot_log records each log line.

dump_incident(reason) writes temp/incidents/<ts>_<reason>/ with frames/,
inputs.jsonl, log.jsonl, state.json and manifest.json. The rings are copied
under a short lock; files are written by a background thread unless
`wait=True`. This module imports no other bot module at import time
(file_logger imports it).
"""
import collections
import json
import os
import re
import shutil
import sys
import threading
import time

import config.settings as s

_lock = threading.Lock()
_frames = collections.deque()          # (ts, slot, thread, w, h, png bytes)
_frame_bytes = 0
_inputs = collections.deque(maxlen=4000)
_logs = collections.deque(maxlen=6000)
_last_auto_dump = 0.0
_last_auto_by_reason = {}              # reason -> time of its last automatic bundle
_last_writer = None                    # the newest bundle writer thread (see wait_for_bundle)
# Called before an incident bundle copies the frames: core/screen_cache
# registers its flush, so gRPC frames still queued for their PNG (deferred
# publication) are in the bundle. Bounded there; never raises here.
_before_dump = None


def set_before_dump(hook) -> None:
    global _before_dump
    _before_dump = hook
AUTO_DUMP_GAP_S = 30.0                 # at most one automatic bundle per this many seconds
AUTO_DUMP_REASON_GAP_S = 600.0         # ... and per reason (workflow + step) per this many
_AUTO_TAG = "auto_"                    # automatic bundles: <ts>_auto_<reason>, own quota
_coverage_logged = False
_REASON_RE = re.compile(r"[^A-Za-z0-9_-]+")
_HERE = os.path.dirname(os.path.abspath(__file__))


def enabled() -> bool:
    return bool(getattr(s, "FLIGHT_RECORDER_ENABLED", False))


def _window_s() -> float:
    return float(getattr(s, "FLIGHT_RECORDER_SECONDS", 90.0))


_WRAPPERS = frozenset(("<lambda>", "_log", "_log_step", "log", "log_line"))
_short_paths = {}       # code file -> "dir/file.py", or None for core/ files


def _short_path(path):
    try:
        return _short_paths[path]
    except KeyError:
        full = os.path.abspath(path)
        short = None if os.path.dirname(full) == _HERE else \
            f"{os.path.basename(os.path.dirname(full))}/{os.path.basename(full)}"
        _short_paths[path] = short
        return short


def _context() -> dict:
    """Thread, running workflow and the first caller outside core/."""
    ctx = {"thread": threading.current_thread().name}
    try:
        import config.app_state as state
        wf = getattr(state, "workflows_running", None)
        if wf:
            ctx["workflow"] = wf
    except Exception:
        pass
    try:
        frame = sys._getframe(2)
        for _ in range(12):
            if frame is None:
                break
            code = frame.f_code
            # Skip core/ and the small log wrappers features use around bot_log.
            if code.co_name not in _WRAPPERS:
                where = _short_path(code.co_filename)
                if where is not None:
                    ctx["caller"] = f"{where}:{code.co_name}:{frame.f_lineno}"
                    break
            frame = frame.f_back
    except Exception:
        pass
    return ctx


def _trim(now: float):
    """Drop frames beyond the age, count and byte limits. Caller holds _lock.
    Returns the limit that dropped a frame (None when nothing was dropped)."""
    global _frame_bytes
    oldest = now - _window_s()
    max_frames = max(1, int(getattr(s, "FLIGHT_RECORDER_MAX_FRAMES", 120)))
    max_bytes = float(getattr(s, "FLIGHT_RECORDER_MAX_MB", 24.0)) * 1024 * 1024
    limit = None
    while _frames:
        if _frames[0][0] < oldest:
            limit = limit or "seconds"
        elif len(_frames) > max_frames:
            limit = limit or "frames"
        elif _frame_bytes > max_bytes and len(_frames) > 1:
            limit = limit or "MB"
        else:
            break
        _frame_bytes -= len(_frames.popleft()[5])
    return limit


def note_frame(slot: str, data: bytes, w: int = 0, h: int = 0, at: float = None,
               thread: str = None) -> None:
    """Keep one validated capture (raw PNG bytes, shared, not copied). `at`
    and `thread` name the capture when it is published later (gRPC frames are
    encoded on core/screen_cache's publisher thread)."""
    if not enabled():
        return
    global _frame_bytes
    now = time.time()                       # age eviction runs on the current time
    ts = now if at is None else float(at)   # the frame keeps its capture time
    global _coverage_logged
    with _lock:
        entry = (ts, slot, thread or threading.current_thread().name, int(w), int(h), data)
        # A deferred frame can arrive after newer ones: keep capture-time order
        # so the count limit drops the oldest capture, never a newer frame.
        i = len(_frames)
        while i > 0 and _frames[i - 1][0] > ts:
            i -= 1
        _frames.insert(i, entry)
        _frame_bytes += len(data)
        limit = _trim(now)
        # A late frame older than the window is inserted and trimmed at once,
        # which can leave the ring empty: no coverage to report then.
        first_full = limit is not None and not _coverage_logged and bool(_frames)
        if first_full:
            _coverage_logged = True
            covered = now - _frames[0][0]
            msg = (f"[RECORDER] ring full ({limit} limit): {len(_frames)} frames, "
                   f"{_frame_bytes / 1048576:.1f}/{float(getattr(s, 'FLIGHT_RECORDER_MAX_MB', 24.0)):.0f} MB "
                   f"cover {covered:.0f}s of the {_window_s():.0f}s window")
    if first_full:      # logged outside the lock: bot_log records into this module
        _bot_log(msg)


def _bot_log(msg, level="TXT"):
    try:
        from core.file_logger import bot_log
        bot_log(msg, level)
    except Exception:
        pass


def log_startup() -> None:
    """One startup line with the limits (bot_app); the actual coverage is
    logged once when the ring first drops a frame."""
    if enabled():
        _bot_log(f"[RECORDER] on: keeps {_window_s():.0f}s, at most "
                 f"{int(getattr(s, 'FLIGHT_RECORDER_MAX_FRAMES', 120))} frames / "
                 f"{float(getattr(s, 'FLIGHT_RECORDER_MAX_MB', 24.0)):.0f} MB; auto bundles "
                 f"{'on' if getattr(s, 'FLIGHT_RECORDER_AUTO_DUMP', True) else 'off'}", "FULL")


def note_input(kind: str, args, result: str = "sent") -> None:
    if not enabled():
        return
    entry = {"ts": time.time(), "kind": kind, "args": [str(a) for a in args], "result": result}
    entry.update(_context())
    with _lock:                 # dump_incident copies under the same lock
        _inputs.append(entry)


def note_log(msg: str, level: str = "FULL") -> None:
    if not enabled():
        return
    entry = {"ts": time.time(), "level": level, "msg": str(msg)}
    entry.update(_context())
    with _lock:
        _logs.append(entry)


def stats() -> dict:
    with _lock:
        return {"enabled": enabled(), "frames": len(_frames), "frame_mb": round(_frame_bytes / 1048576, 2),
                "inputs": len(_inputs), "logs": len(_logs)}


def clear() -> None:
    global _frame_bytes
    global _coverage_logged
    with _lock:
        _frames.clear()
        _frame_bytes = 0
        _inputs.clear()
        _logs.clear()
        _last_auto_by_reason.clear()
        _coverage_logged = False


def _state_snapshot() -> dict:
    """Public, JSON-friendly fields of config.app_state (no locks, modules, cfg)."""
    out = {}
    try:
        import config.app_state as state
    except Exception:
        return out
    for name, value in list(vars(state).items()):
        if name.startswith("_") or name == "cfg" or callable(value) or type(value).__name__ == "module":
            continue
        try:
            out[name] = json.loads(json.dumps(value))     # a copy: the bot keeps mutating state
        except Exception:
            try:
                out[name] = json.loads(json.dumps(value, default=repr))
            except Exception:
                out[name] = repr(value)
    return out


def _log_file_tail(lines: int = 400) -> list:
    """Fallback log slice when the recorder was off: the end of bot.log."""
    try:
        from core.file_logger import log_path
        with open(log_path(), "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 256 * 1024))
            text = fh.read().decode("utf-8", "replace")
        return [{"msg": ln} for ln in text.splitlines()[-lines:]]
    except Exception:
        return []


def incidents_dir():
    return os.path.join(str(s.TEMP_DIR), "incidents")


def _is_auto(dirname: str) -> bool:
    parts = dirname.split("_", 3)          # date, time, "auto", reason
    return len(parts) > 2 and parts[2] + "_" == _AUTO_TAG


def _prune(root: str) -> None:
    """Keep FLIGHT_RECORDER_INCIDENTS_KEEP automatic and as many manual
    bundles: recurring automatic ones never evict a manual one."""
    keep = max(1, int(getattr(s, "FLIGHT_RECORDER_INCIDENTS_KEEP", 20)))
    try:
        dirs = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)) and d[:1].isdigit()
                      and not d.endswith(".part"))
    except OSError:
        return
    for auto in (True, False):
        for old in [d for d in dirs if _is_auto(d) == auto][:-keep]:
            shutil.rmtree(os.path.join(root, old), ignore_errors=True)


def _write_bundle(path, manifest, frames, inputs, logs, state_snap) -> None:
    try:
        tmp = path + ".part"
        os.makedirs(os.path.join(tmp, "frames"), exist_ok=True)
        listed = []
        for i, (ts, slot, thread, w, h, data) in enumerate(frames):
            name = f"{i:04d}_{time.strftime('%H%M%S', time.localtime(ts))}{int(ts * 1000) % 1000:03d}_{slot}.png"
            with open(os.path.join(tmp, "frames", name), "wb") as fh:
                fh.write(data)
            listed.append({"file": f"frames/{name}", "ts": ts, "slot": slot, "thread": thread, "w": w, "h": h})
        manifest["frames"] = listed
        for fname, rows in (("inputs.jsonl", inputs), ("log.jsonl", logs)):
            with open(os.path.join(tmp, fname), "w", encoding="utf-8") as fh:
                for row in rows:
                    fh.write(json.dumps(row, default=repr) + "\n")
        with open(os.path.join(tmp, "state.json"), "w", encoding="utf-8") as fh:
            json.dump(state_snap, fh, indent=1, default=repr, sort_keys=True)
        manifest["written_ts"] = time.time()
        with open(os.path.join(tmp, "manifest.json"), "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=1, default=repr)
        os.replace(tmp, path)
        _prune(os.path.dirname(path))
    except Exception as exc:
        try:
            from core.file_logger import bot_log
            bot_log(f"[INCIDENT] could not write {path}: {type(exc).__name__}: {exc}", "TXT")
        except Exception:
            pass


def dump_incident(reason: str, detail: str = "", auto: bool = False, wait: bool = False):
    """Write an incident bundle; returns its path, or None when skipped.

    `auto` bundles (workflow aborts) need the recorder on and
    FLIGHT_RECORDER_AUTO_DUMP, and come at most every AUTO_DUMP_GAP_S and
    per reason every AUTO_DUMP_REASON_GAP_S; they have their own quota. A
    manual bundle is always written; with the recorder off it holds the
    state snapshot and the end of bot.log only."""
    global _last_auto_dump, _last_writer
    now = time.time()
    if auto:
        if not enabled() or not getattr(s, "FLIGHT_RECORDER_AUTO_DUMP", True):
            return None
        with _lock:
            if (now - _last_auto_dump < AUTO_DUMP_GAP_S
                    or now - _last_auto_by_reason.get(reason, 0.0) < AUTO_DUMP_REASON_GAP_S):
                return None
            _last_auto_dump = now
            _last_auto_by_reason[reason] = now
    if _before_dump is not None:
        try:
            _before_dump()
        except Exception:
            pass
    oldest = now - _window_s()
    with _lock:
        _trim(now)
        frames = list(_frames)
        inputs = [e for e in _inputs if e["ts"] >= oldest]
        logs = [e for e in _logs if e["ts"] >= oldest]
    if not enabled():
        logs = _log_file_tail()
    tag = _REASON_RE.sub("_", str(reason or "manual")).strip("_")[:60] or "manual"
    if auto:
        tag = _AUTO_TAG + tag
    elif tag.startswith(_AUTO_TAG):
        tag = "m" + tag                       # a manual reason never lands in the auto quota
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now)) + f"{int(now * 1000) % 1000:03d}"
    path = os.path.join(incidents_dir(), f"{stamp}_{tag}")
    manifest = {"reason": str(reason), "detail": str(detail), "auto": bool(auto), "ts": now,
                "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
                "recorder_enabled": enabled(), "window_s": _window_s(),
                "inputs": len(inputs), "log_lines": len(logs), "context": _context()}
    snap = _state_snapshot()
    worker = threading.Thread(target=_write_bundle, args=(path, manifest, frames, inputs, logs, snap),
                              name="incident-writer", daemon=True)
    worker.start()
    _last_writer = worker                 # published running: a concurrent wait never joins an unstarted thread
    if wait:
        worker.join()
    return path


def wait_for_bundle(timeout: float = 30.0) -> bool:
    """Join the newest bundle writer; True when it finished inside timeout.

    The bundle is written on a daemon thread, so `dump_incident` returns its
    path before the directory exists. A caller that must see the files (the
    incident endpoint's test, a script) waits here instead of sleeping for a
    guessed time: the thread itself is the signal, so a loaded host cannot
    turn a slow write into a failure. `dump_incident` publishes the thread only
    after starting it, so this never joins one that has not started."""
    worker = _last_writer
    if worker is None:
        return True
    worker.join(timeout)
    return not worker.is_alive()
