"""Full-device captures with isolated Android paths and atomic local caches.

get_screen may capture; get_cached_screen/get_latest_cached_screen never do.
Readers and publishers share a per-target lock, including legacy captures.
No screenshot operation acquires the ingame action lock.
"""
import collections
import contextlib
import math
import os
import posixpath
import re
import struct
import threading
import time
import uuid
import zlib

import cv2
import numpy as np

import config.settings as s
from core import emu_grpc, flight_recorder, stuck_guard
from core.adb_helper import adb, get_active_device
from core.file_logger import bot_log

TEMP_DIR = os.path.join(str(s.BASE_DIR), "temp")
_locks = {}
_locks_guard = threading.Lock()
_SLOT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Windows file timestamps and Python's wall clock can differ slightly in
# precision/rounding. Do not treat a newly published frame as future-dated.
_FUTURE_MTIME_TOLERANCE_S = 0.05


# Replay seam (core/replay.py): while set, captures and cache reads return
# frames from this source and never touch ADB or temp/.
_frame_source = None


def set_frame_source(source):
    global _frame_source
    _frame_source = source


def _replay_frame(color, advance=True):
    img = _frame_source.next(color) if advance else _frame_source.current(color)
    h, w = img.shape[:2]
    return img, w, h


# Slots whose successful captures are not logged: the star stream's ~2.4
# frames/s flooded bot.log (automator, 2026-12-05). Their failures still log,
# and the flight recorder still keeps the frames with their capture times.
QUIET_SLOTS = {"star_stream_scr", "mine_holds_scr", "transmute_hold_scr", "overlay_scr"}


def _log(message):
    bot_log(f"[SCREENSHOT] {message}", getattr(s, "SCREENSHOT_LOG_LEVEL", "TXT"))


def _validate_slot(slot):
    if not isinstance(slot, str) or not _SLOT_RE.fullmatch(slot):
        raise ValueError(f"Invalid screenshot slot: {slot!r}")
    reserved = {"CON", "PRN", "AUX", "NUL"}
    reserved.update(f"{prefix}{i}" for prefix in ("COM", "LPT") for i in range(1, 10))
    if slot.upper() in reserved:
        raise ValueError(f"Reserved screenshot slot: {slot!r}")
    return slot


def _path_lock(path):
    key = os.path.normcase(os.path.abspath(path))
    with _locks_guard:
        return _locks.setdefault(key, threading.RLock())


def screen_path(slot: str) -> str:
    """Validated slot path, without filesystem or ADB side effects."""
    return os.path.join(TEMP_DIR, f"{_validate_slot(slot)}.png")


def _decode(data, color=False):
    if not data.startswith(_PNG_SIGNATURE):
        raise ValueError("missing PNG signature")
    # OpenCV may accept some truncated PNGs. Require the final IEND chunk too.
    if not data.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82"):
        raise ValueError("incomplete PNG (missing IEND)")
    img = cv2.imdecode(np.frombuffer(data, dtype=np.uint8),
                       cv2.IMREAD_COLOR if color else cv2.IMREAD_GRAYSCALE)
    if img is None or img.size == 0 or min(img.shape[:2]) <= 0:
        raise ValueError("PNG could not be decoded")
    return img


def _frame_age(st, max_age):
    """(fresh, age) of a slot file from its stat. A timestamp more than
    _FUTURE_MTIME_TOLERANCE_S ahead is not fresh (age returned unclamped);
    otherwise age is clamped at 0 and fresh means age < max_age."""
    age = time.time() - st.st_mtime
    if age < -_FUTURE_MTIME_TOLERANCE_S:
        return False, age
    age = max(0.0, age)
    return age < max_age, age


def _cached_data(path, max_age):
    """Read an immutable PNG snapshot. Caller holds the path lock."""
    with open(path, "rb") as stream:
        fresh, age = _frame_age(os.fstat(stream.fileno()), max_age)
        return (stream.read() if fresh else None), age


# Decoded-frame cache: a cached read of an unchanged slot file returns the
# image decoded before instead of decoding the PNG again (~16 ms at
# 900 x 1600 on saturn, 2026-12-13). Keyed by (path, color); valid while the
# file's identity (inode, mtime in ns, size) is unchanged; publication
# replaces the file (new inode, fresh mtime), so a new capture always misses.
# Callers get their own copy (some draw on their frame). Bounded LRU.
# Invariant: every write of a slot file goes through capture_screen's staging
# file and os.replace (the legacy core/screenshot.py helper too; nothing else
# writes temp/<slot>.png, checked 2026-12-13). An in-place rewrite that kept
# inode, size and mtime_ns would be served the old decode, so any new writer
# must publish the same way.
DECODED_CACHE_MAX = 12
_decoded = collections.OrderedDict()   # (path, color) -> (identity, image)
_decoded_guard = threading.Lock()


def _file_identity(st):
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _decoded_get(path, color, identity):
    key = (os.path.normcase(os.path.abspath(path)), bool(color))
    with _decoded_guard:
        hit = _decoded.get(key)
        if hit is None or hit[0] != identity:
            return None
        _decoded.move_to_end(key)
        return hit[1].copy()


def _decoded_put(path, color, identity, img):
    key = (os.path.normcase(os.path.abspath(path)), bool(color))
    with _decoded_guard:
        _decoded[key] = (identity, img.copy())
        _decoded.move_to_end(key)
        while len(_decoded) > DECODED_CACHE_MAX:
            _decoded.popitem(last=False)


def clear_decoded_cache():
    with _decoded_guard:
        _decoded.clear()


def _read_cached(slot, max_age, color=False):
    path = screen_path(slot)
    with _path_lock(path):
        try:
            with open(path, "rb") as stream:
                st = os.fstat(stream.fileno())
                fresh, age = _frame_age(st, max_age)
                if not fresh:
                    return None, 0, 0, age
                identity = _file_identity(st)
                img = _decoded_get(path, color, identity)
                if img is None:
                    img = _decode(stream.read(), color)
                    _decoded_put(path, color, identity, img)
        except FileNotFoundError:
            return None, 0, 0, None
        except (OSError, ValueError, cv2.error) as exc:
            _log(f"slot={slot} phase=cache_read failed: {type(exc).__name__}: {exc}")
            return None, 0, 0, None
    if getattr(s, "SCREENSHOT_LOG_CACHE_HITS", False):
        _log(f"slot={slot} cache_hit age={age:.3f}s color={color}")
    h, w = img.shape[:2]
    return img, w, h, age


def get_cached_screen(slot: str, max_age: float = 5.0, color: bool = False):
    """Only read a fresh, valid local frame. Never capture or return stale data."""
    if _frame_source is not None:
        return _replay_frame(color, advance=False)
    img, w, h, _ = _read_cached(slot, max_age, color)
    return img, w, h


def _newest_slots(slots):
    candidates = []
    for slot in dict.fromkeys(slots):
        try:
            path = screen_path(slot)
            candidates.append((os.path.getmtime(path), slot))
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as exc:
            _log(f"slot={slot!r} phase=cache_stat failed: {type(exc).__name__}: {exc}")
    return [slot for _, slot in sorted(candidates, reverse=True)]


def get_latest_cached_screen(slots, max_age: float, color: bool = False):
    """Return (image, width, height, slot, age), skipping broken/stale slots."""
    if _frame_source is not None:
        img, w, h = _replay_frame(color, advance=False)
        return img, w, h, "replay", 0.0
    for slot in _newest_slots(slots):
        img, w, h, age = _read_cached(slot, max_age, color)
        if img is not None:
            return img, w, h, slot, age
    return None, 0, 0, None, None


def latest_cached_png(filenames):
    """Dashboard: (PNG bytes, filename), without capturing or open file handles.

    Only plain slot filenames are accepted, never paths or staging files.
    """
    slots = []
    for filename in filenames:
        if not isinstance(filename, str) or not filename.endswith(".png"):
            continue
        try:
            slots.append(_validate_slot(filename[:-4]))
        except ValueError:
            continue
    for slot in _newest_slots(slots):
        with _path_lock(screen_path(slot)):
            try:
                data, _ = _cached_data(screen_path(slot), float("inf"))
                if data is None:
                    continue
                _decode(data)
                return data, f"{slot}.png"
            except FileNotFoundError:
                continue
            except (OSError, ValueError, cv2.error) as exc:
                _log(f"slot={slot} phase=viewer_read failed: {type(exc).__name__}: {exc}")
    return None, None


_exec_out_disabled = False  # set after an exec-out failure: use pull for this process
_grpc_capture_disabled = False  # set after a gRPC capture failure: use exec_out for this process
# gRPC returns the host's last frame even when the guest is frozen (screencap
# fails then, because it asks the guest for a new composition), and the
# emulator's status heartbeat does not tick on this image (6 -> 8 in ~4 min,
# saturn 2026-12-13). So every GRPC_AUDIT_S one capture goes over adb: a
# failed audit switches gRPC capture off for the process, and later captures
# fail loudly over adb as before. Between audits a frozen guest goes unseen:
# for up to GRPC_AUDIT_S its last frame can still be published as fresh
# (stuck_guard is the second line there). Audits are per device.
GRPC_AUDIT_S = 30.0
_grpc_last_audit = {}           # device -> monotonic time of its last successful audit
_grpc_audit_pending = set()     # devices whose audit capture is running
_grpc_audit_lock = threading.Lock()
_grpc_publish_lock = threading.Lock()   # gRPC off-check + publication vs. the switch to adb

# gRPC frames (docs/GRPC_MODE.md) are published as PNG like every other frame:
# the slot file is the cache, the flight recorder keeps PNG bytes and the
# dashboard serves them. Level 1: encode ~25 ms, ~200 KB (the default level is
# ~11 ms but ~530 KB, a third of the recorder's frames; saturn 2026-12-13).
GRPC_PNG_COMPRESSION = 1
# One gray definition for every frame: gray is the IMREAD_GRAYSCALE decode of
# the published PNG. screencap PNGs carry an sRGB chunk, so libpng converts
# them to gray in linear light (cvtColor differs on most pixels, by up to ~48
# levels). The same chunk in OpenCV's PNG makes the decode of a gRPC frame
# identical to today's gray (127 recorded frames, 100 % of pixels, 2026-12-13).
_SRGB_CHUNK = (struct.pack(">I", 1) + b"sRGB\x00"
               + struct.pack(">I", zlib.crc32(b"sRGB\x00") & 0xFFFFFFFF))
_IHDR_END = 33   # 8-byte signature + IHDR (4 length + 4 type + 13 data + 4 CRC)


def encode_png_srgb(img) -> bytes:
    """PNG bytes of a BGR frame with an sRGB chunk right after IHDR."""
    ok, encoded = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, GRPC_PNG_COMPRESSION])
    data = encoded.tobytes() if ok else b""
    if not data.startswith(_PNG_SIGNATURE) or data[8:16] != b"\x00\x00\x00\x0dIHDR":
        raise ValueError("PNG encode failed")
    return data[:_IHDR_END] + _SRGB_CHUNK + data[_IHDR_END:]


def _grpc_adb_route(device) -> tuple:
    """(use_adb, is_audit) for a gRPC capture on `device`. An audit is due on
    the first gRPC capture and GRPC_AUDIT_S after the last successful one;
    one caller runs it, and while it runs every other capture of that device
    goes over adb too (a frame of a frozen guest must not slip through)."""
    now = time.monotonic()
    with _grpc_audit_lock:
        if device in _grpc_audit_pending:
            return True, False
        last = _grpc_last_audit.get(device)
        if last is not None and now - last < GRPC_AUDIT_S:
            return False, False
        _grpc_audit_pending.add(device)
        return True, True


def _grpc_audit_finish(device, ok, started):
    """End a device's audit; a success counts from `started` (the attempt's
    start), so slow cleanup does not stretch the interval."""
    with _grpc_audit_lock:
        _grpc_audit_pending.discard(device)
        if ok:
            _grpc_last_audit[device] = started


def _capture_method() -> str:
    method = str(getattr(s, "SCREENSHOT_CAPTURE_METHOD", "exec_out"))
    if method == "grpc":
        if not _grpc_capture_disabled:
            return "grpc"
        method = "exec_out"
    if method == "exec_out" and _exec_out_disabled:
        return "pull"
    return method if method in ("exec_out", "pull") else "exec_out"


def capture_screen(local_path: str, slot: str = "manual_scr", color: bool = False):
    """Fresh capture with retries, pinned device and atomic publication.

    Each attempt owns its local staging file (and, with the `pull` method, its
    remote file). `exec_out` streams the PNG in one ADB call; after an
    exec-out failure the process switches to `pull` (a full new capture, never
    an old image). `grpc` reads raw pixels from the emulator and publishes
    them as PNG; after a gRPC failure the process switches to `exec_out` and
    the failed attempt is retried once more over adb. Failed cleanup does not
    invalidate a successful capture. No stale fallback is allowed.
    """
    global _exec_out_disabled, _grpc_capture_disabled
    _validate_slot(slot)
    if _frame_source is not None:
        return _replay_frame(color)
    path = os.path.abspath(local_path)
    attempts = max(1, min(5, int(getattr(s, "SCREENSHOT_CAPTURE_ATTEMPTS", 2))))
    delay = float(getattr(s, "SCREENSHOT_RETRY_DELAY_S", 0.2))
    if not math.isfinite(delay) or not 0 <= delay <= 10:
        raise ValueError("SCREENSHOT_RETRY_DELAY_S must be between 0 and 10")
    request_id = uuid.uuid4().hex
    started = time.monotonic()
    grpc_retry_granted = False
    with _path_lock(path):
        attempt = 0
        while attempt < attempts:
            attempt += 1
            capture_id = uuid.uuid4().hex
            attempt_started = time.monotonic()
            device = get_active_device()
            remote_dir = posixpath.dirname(getattr(s, "REMOTE_SCREEN", "/sdcard/__scr.png"))
            remote = posixpath.join(remote_dir, f"__obelisk_{slot}_{capture_id}.png")
            staging = f"{path}.{capture_id}.part"
            method = _capture_method()
            route_adb = audit = False
            if method == "grpc":
                route_adb, audit = _grpc_adb_route(device)
                if route_adb:
                    method = "pull" if _exec_out_disabled else "exec_out"
            context = (f"slot={slot} request={request_id} capture={capture_id} "
                       f"device={device} attempt={attempt}/{attempts} method={method}"
                       + (" grpc_audit=1" if audit else " grpc_audit=pending" if route_adb else "")
                       + f" thread={threading.current_thread().name}"
                       + (f" remote={remote}" if method == "pull" else ""))
            phase = "prepare"
            img = None
            grpc_color = None

            def adb_log(message):
                _log(f"{context} phase={phase} {message}")

            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                phase = "capture"
                # One log line per successful capture (phase=complete); failures
                # log their phase. A separate "begin" line doubled the log volume.
                if method == "exec_out":
                    data = adb("exec-out", "screencap", "-p", device=device, log_fn=adb_log, binary=True)
                    phase = "stage"
                    with open(staging, "wb") as stream:
                        stream.write(data)
                elif method == "grpc":
                    client = emu_grpc.get_client(device)
                    grpc_color = client.screenshot()
                    phase = "encode"
                    data = encode_png_srgb(grpc_color)
                    phase = "stage"
                    with open(staging, "wb") as stream:
                        stream.write(data)
                else:
                    adb("shell", "screencap", "-p", remote, device=device, log_fn=adb_log)
                    phase = "pull"
                    adb("pull", remote, staging, device=device, log_fn=adb_log)
                    with open(staging, "rb") as stream:
                        data = stream.read()
                phase = "decode"
                # gRPC color is the raw frame (the PNG is lossless); gray is
                # the decode of the published PNG, as on a cache miss.
                img = grpc_color if (color and grpc_color is not None) else _decode(data, color)
                phase = "device_check"
                if get_active_device() != device:
                    raise RuntimeError(f"active device changed to {get_active_device()}")
                phase = "publish"
                # Freshness reflects this capture, not an ADB-preserved mtime.
                os.utime(staging, None)
                # A rename keeps inode and mtime: this identity matches only the
                # file this capture publishes.
                identity = _file_identity(os.stat(staging))
                # The off-check and the rename are atomic against the switch
                # to adb: a frame in flight when an audit failed on another
                # thread is never published (the guest may be frozen); the
                # attempt is retried over adb.
                with _grpc_publish_lock if method == "grpc" else contextlib.nullcontext():
                    if method == "grpc" and _grpc_capture_disabled:
                        phase = "grpc_check"
                        raise RuntimeError("gRPC capture was turned off during this capture")
                    os.replace(staging, path)
                _decoded_put(path, color, identity, img)
                if grpc_color is not None and not color:
                    _decoded_put(path, True, identity, grpc_color)   # seed both variants
                h, w = img.shape[:2]
                flight_recorder.note_frame(slot, data, w, h)
                stuck_guard.note_frame(img)
                if slot not in QUIET_SLOTS or attempt > 1:
                    _log(f"{context} phase=complete size={w}x{h} bytes={len(data)} "
                         f"elapsed={time.monotonic() - started:.3f}s recovered={attempt > 1}")
            except Exception as exc:
                img = None
                _log(f"{context} phase={phase} failed: {type(exc).__name__}: {exc} "
                     f"elapsed={time.monotonic() - started:.3f}s")
                if method == "exec_out" and phase in ("capture", "stage", "decode"):
                    _exec_out_disabled = True
                    _log(f"{context} exec-out capture failed -> using screencap + pull "
                         "for the rest of this process")
                # Any failed audit (whatever its phase, pull included) turns
                # gRPC off; a gRPC capture only for failures of the frame itself.
                # An audit whose device stopped being the active one is
                # cancelled, not failed: the new device gets its own audit.
                # A capture routed to adb while an audit runs is a freshness
                # check too (the audit itself keeps its completion and time).
                # A device switch cancels the audit whatever the phase (an adb
                # reconnect to another emulator fails the capture itself).
                try:
                    switched = get_active_device() != device
                except Exception:
                    switched = False
                audit_failed = (audit or route_adb) and not switched
                if audit and not audit_failed:
                    _log(f"{context} adb audit cancelled: the active device changed")
                if audit_failed or (method == "grpc" and phase in ("capture", "encode", "stage",
                                                                   "decode", "grpc_check")):
                    with _grpc_publish_lock:
                        _grpc_capture_disabled = True
                    _log(f"{context} gRPC capture failed"
                         + (f" (adb {'audit' if audit else 'capture during an audit'} failed at "
                            f"{phase}: the guest may not compose frames)" if audit_failed else "")
                         + f" -> using {_capture_method()} for the rest of this process")
                    if not grpc_retry_granted:
                        grpc_retry_granted = True
                        attempts += 1   # the full adb capture the failed gRPC attempt owes
            finally:
                if method == "pull":
                    phase = "remote_cleanup"
                    try:
                        adb("shell", "rm", "-f", remote, device=device, log_fn=adb_log)
                    except Exception as exc:
                        _log(f"{context} phase=remote_cleanup remote={remote} failed: "
                             f"{type(exc).__name__}: {exc}")
                try:
                    os.remove(staging)
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    _log(f"{context} phase=local_cleanup failed: {type(exc).__name__}: {exc}")
                if audit:
                    _grpc_audit_finish(device, img is not None, attempt_started)
            if img is not None:
                return img, w, h
            if attempt < attempts:
                _log(f"{context} retry_in={delay:.3f}s (new full screenshot)")
                time.sleep(delay)
    _log(f"slot={slot} request={request_id} exhausted attempts={attempts} "
         f"elapsed={time.monotonic() - started:.3f}s; no usable screenshot; stale fallback disabled")
    return None, 0, 0


def get_screen(slot: str, max_age: float = 5.0, force: bool = False, color: bool = False):
    """Return (image, width, height); force requires a successful new capture.

    Failure returns (None, 0, 0), preserving the previous file for diagnostics.
    """
    if _frame_source is not None:
        _validate_slot(slot)
        return _replay_frame(color)
    path = screen_path(slot)
    with _path_lock(path):
        if not force:
            img, w, h = get_cached_screen(slot, max_age, color)
            if img is not None:
                return img, w, h
        return capture_screen(path, slot, color)
