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
import sys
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
    with _publish_cond:
        _pending.clear()


def _read_cached(slot, max_age, color=False):
    """(img, w, h, age, captured): `captured` is the frame's capture time as
    sampled with it (the pending frame's time or the file's mtime), so
    frames read at different moments compare exactly."""
    path = screen_path(slot)
    with _path_lock(path):
        try:
            handled, img, age, captured = _pending_frame(path, max_age, color)
            if handled:
                if img is None:
                    return None, 0, 0, age, None
                if getattr(s, "SCREENSHOT_LOG_CACHE_HITS", False):
                    _log(f"slot={slot} cache_hit age={age:.3f}s color={color} pending=1")
                h, w = img.shape[:2]
                return img, w, h, age, captured
            with open(path, "rb") as stream:
                st = os.fstat(stream.fileno())
                fresh, age = _frame_age(st, max_age)
                captured = st.st_mtime
                if not fresh:
                    return None, 0, 0, age, None
                identity = _file_identity(st)
                img = _decoded_get(path, color, identity)
                if img is None:
                    img = _decode(stream.read(), color)
                    _decoded_put(path, color, identity, img)
        except FileNotFoundError:
            return None, 0, 0, None, None
        except (OSError, ValueError, cv2.error) as exc:
            _log(f"slot={slot} phase=cache_read failed: {type(exc).__name__}: {exc}")
            return None, 0, 0, None, None
    if getattr(s, "SCREENSHOT_LOG_CACHE_HITS", False):
        _log(f"slot={slot} cache_hit age={age:.3f}s color={color}")
    h, w = img.shape[:2]
    return img, w, h, age, captured


def get_cached_screen(slot: str, max_age: float = 5.0, color: bool = False):
    """Only read a fresh, valid local frame. Never capture or return stale data."""
    if _frame_source is not None:
        return _replay_frame(color, advance=False)
    img, w, h, _, _ = _read_cached(slot, max_age, color)
    return img, w, h


def _newest_slots(slots, pending=True):
    """Slots newest first; pending=False orders by the published files only."""
    return [slot for _, slot in _ranked_slots(slots, pending)]


def _ranked_slots(slots, pending=True):
    """[(capture time, slot)] newest first."""
    candidates = []
    for slot in dict.fromkeys(slots):
        try:
            path = screen_path(slot)
            wall = _pending_wall(path) if pending else None
            candidates.append((wall if wall is not None else os.path.getmtime(path), slot))
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as exc:
            _log(f"slot={slot!r} phase=cache_stat failed: {type(exc).__name__}: {exc}")
    return sorted(candidates, reverse=True)


def get_latest_cached_screen(slots, max_age: float, color: bool = False):
    """Return (image, width, height, slot, age), skipping broken/stale slots."""
    if _frame_source is not None:
        img, w, h = _replay_frame(color, advance=False)
        return img, w, h, "replay", 0.0
    # A slot is ranked by its pending frame; if that frame was dropped before
    # the read (backlog, failed write), the read returns the older file, so
    # a slot ranked lower may hold the newest frame after all.
    best = None                                 # (capture time, img, w, h, age, slot)
    for ranked_at, slot in _ranked_slots(slots):
        if best is not None and ranked_at <= best[0]:
            break                               # nothing left can be newer than best
        img, w, h, age, captured = _read_cached(slot, max_age, color)
        if img is None:
            continue
        if best is None or captured > best[0]:
            best = (captured, img, w, h, age, slot)
    if best is None:
        return None, 0, 0, None, None
    _, img, w, h, age, slot = best
    return img, w, h, slot, age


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
    for slot in _newest_slots(slots, pending=False):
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


_exec_out_disabled = False  # set after an exec-out failure: use pull until its retry
_grpc_capture_disabled = False  # set after a gRPC capture failure: adb until gRPC recovers
# Owner 2026-12-22: both fallbacks are retried instead of lasting until a
# restart. exec_out: after EXEC_OUT_RETRY_BASE_S, doubling per failure up to
# EXEC_OUT_RETRY_MAX_S (back to the base once it held EXEC_OUT_RETRY_RESET_S).
# gRPC: emu_grpc.try_recover (its own back-off), then an adb audit; only that
# audit confirms it (emu_grpc.confirm), and input follows the confirmation.
EXEC_OUT_RETRY_BASE_S = 120.0
EXEC_OUT_RETRY_MAX_S = 1800.0
EXEC_OUT_RETRY_RESET_S = 1800.0
_exec_out_retry_at = 0.0
_exec_out_wait = EXEC_OUT_RETRY_BASE_S
_exec_out_back_at = None        # monotonic time exec_out was last retried
_grpc_confirm_pending = {}      # device -> monotonic time of its recovery, until an audit
                                # started after it passes (an older audit must not confirm)
# The configured method vs the one in use (owner 2026-12-22: "warn on such
# regression"): a mismatch lasting BACKEND_WARN_S logs a warning once and
# shows on the dashboard (backend_status) until it recovers.
BACKEND_WARN_S = 120.0
_backend_since = None
_backend_warned = False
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


def _build_gray_lut():
    """libpng's own sRGB gray for every 24-bit color: one 4096 x 4096 frame
    holding each color once, encoded with the sRGB chunk and decoded as gray.
    Exact by construction (libpng converts each pixel on its own); ~0.4 s and
    16 MB once per process (saturn, 2026-12-13)."""
    idx = np.arange(1 << 24, dtype=np.uint32)
    bgr = np.empty((1 << 24, 3), dtype=np.uint8)
    bgr[:, 0] = idx & 0xFF
    bgr[:, 1] = (idx >> 8) & 0xFF
    bgr[:, 2] = idx >> 16
    del idx
    lut = _decode(encode_png_srgb(bgr.reshape(4096, 4096, 3)), False).reshape(-1)
    if lut.size != 1 << 24:
        raise ValueError(f"gray table has {lut.size} entries")
    return lut


_gray_lut = None        # None: not built yet; False: the build failed (PNG path)
_gray_lut_lock = threading.Lock()


def _srgb_gray_lut():
    global _gray_lut
    with _gray_lut_lock:
        if _gray_lut is None:
            try:
                _gray_lut = _build_gray_lut()
            except Exception as exc:
                _gray_lut = False
                _log(f"gRPC gray table build failed: {type(exc).__name__}: {exc} "
                     "-> gRPC frames are published before they are returned")
        return _gray_lut if _gray_lut is not False else None


def srgb_gray(bgr):
    """The gray a published gRPC PNG decodes to, without the PNG: the same
    values as _decode(encode_png_srgb(bgr), False), in ~4 ms at 900 x 1600."""
    lut = _srgb_gray_lut()
    if lut is None:
        raise RuntimeError("gray table unavailable")
    if sys.byteorder == "little":
        # B, G, R, A bytes read as one uint32 = A<<24 | R<<16 | G<<8 | B.
        key = cv2.cvtColor(bgr, cv2.COLOR_BGR2BGRA).view(np.uint32)[..., 0]
        key &= 0x00FFFFFF
    else:
        key = ((bgr[..., 2].astype(np.uint32) << 16) | (bgr[..., 1].astype(np.uint32) << 8)
               | bgr[..., 0])
    return np.take(lut, key)


# Deferred publication (gRPC frames): capture_screen returns a gRPC frame as
# soon as it has the gray (or color) image; the PNG encode (~25 ms), the slot
# file and the flight recorder follow on a background thread. Until the file
# lands the frame is the slot's "pending" frame: cache reads serve it, with
# its capture time as age, and it is newer than the file. Every publication
# of a slot takes the next sequence number; a deferred write lands only if no
# later capture of that slot published or queued, so an older frame never
# replaces a newer file. The flight recorder keeps every frame regardless.
PUBLISH_BUSY_RETRY_S = 0.005   # a lone frame whose slot is busy: wait this long before the retry
PUBLISH_BACKLOG_MAX = 8         # queued gRPC frames (~5.7 MB each); the oldest is dropped
_publish_cond = threading.Condition()
_publish_seq = {}               # key -> sequence number of the slot's latest publication
_pending = {}                   # key -> _Pending (newest queued frame of the slot)
_publish_queue = collections.deque()
_publisher = None               # the running publisher thread, or None
_publish_busy = False


class _Pending:
    __slots__ = ("path", "slot", "seq", "wall", "color", "gray", "thread", "context", "data")

    def __init__(self, path, slot, seq, wall, color, gray, thread, context):
        self.path, self.slot, self.seq, self.wall = path, slot, seq, wall
        self.color, self.gray, self.thread, self.context = color, gray, thread, context
        self.data = None                    # the PNG, once encoded (kept across a busy-slot retry)


def _key(path):
    return os.path.normcase(os.path.abspath(path))


def _next_seq(path):
    """A publication of `path` starts: take its sequence number and drop the
    slot's pending frame (this publication is newer). Caller holds the path lock."""
    key = _key(path)
    with _publish_cond:
        seq = _publish_seq.get(key, 0) + 1
        _publish_seq[key] = seq
        _pending.pop(key, None)
        return seq


def _pending_frame(path, max_age, color):
    """(handled, img, age, captured) from the slot's pending frame. handled is
    False when there is none (read the file). Caller holds the path lock."""
    with _publish_cond:
        frame = _pending.get(_key(path))
        if frame is None:
            return False, None, None, None
        age = time.time() - frame.wall
        if age < -_FUTURE_MTIME_TOLERANCE_S:
            return True, None, age, None
        age = max(0.0, age)
        if age >= max_age:
            return True, None, age, None    # the file is older still
        if color:
            return True, frame.color.copy(), age, frame.wall
        gray = frame.gray
    if gray is None:
        gray = srgb_gray(frame.color)
        with _publish_cond:
            frame.gray = gray
    return True, gray.copy(), age, frame.wall


def _defer_publish(path, slot, color_img, gray_img, context, captured):
    """Queue a validated gRPC frame for publication. Caller holds the path
    lock. `captured`: the wall time the frame arrived from the emulator."""
    global _publisher
    key = _key(path)
    with _publish_cond:
        seq = _publish_seq.get(key, 0) + 1
        _publish_seq[key] = seq
        frame = _Pending(path, slot, seq, captured, color_img, gray_img,
                         threading.current_thread().name, context)
        _pending[key] = frame
        _publish_queue.append(frame)
        dropped = None
        if len(_publish_queue) > PUBLISH_BACKLOG_MAX:
            dropped = _publish_queue.popleft()
        if _publisher is None:
            worker = threading.Thread(target=_publish_worker, name="screen-publish", daemon=True)
            try:
                worker.start()
            except BaseException:
                # No publisher: take this frame back (the capture attempt
                # fails and retries); a later capture tries to start one again.
                if _publish_queue and _publish_queue[-1] is frame:
                    _publish_queue.pop()
                if _pending.get(key) is frame:
                    del _pending[key]
                _publish_cond.notify_all()      # a flush waiter sees the queue without it
                raise
            _publisher = worker
        _publish_cond.notify_all()
    if dropped is not None:
        _log(f"slot={dropped.slot} phase=deferred_publish backlog full "
             f"({PUBLISH_BACKLOG_MAX}): frame of {time.time() - dropped.wall:.3f}s ago dropped")
        _drop_pending(dropped)


def _drop_pending(frame):
    with _publish_cond:
        key = _key(frame.path)
        if _pending.get(key) is frame:
            del _pending[key]


def _publish_worker():
    global _publisher, _publish_busy
    stalled = 0                         # busy-slot retries in a row (no frame written)
    while True:
        with _publish_cond:
            if not _publish_queue:
                _publisher = None
                _publish_busy = False
                _publish_cond.notify_all()
                return
            frame = _publish_queue.popleft()
            _publish_busy = True
        done = True
        try:
            done = _publish_deferred(frame)
        except Exception as exc:
            _log(f"{frame.context} phase=deferred_publish failed: {type(exc).__name__}: {exc}")
            _drop_pending(frame)
        dropped = None
        with _publish_cond:
            _publish_busy = False
            if done:
                stalled = 0
            else:
                # Its slot is busy (a capture of it holds the path lock): the
                # other slots go first. A whole pass with every slot busy
                # waits a moment instead of spinning.
                _publish_queue.append(frame)
                if len(_publish_queue) > PUBLISH_BACKLOG_MAX:
                    dropped = _publish_queue.popleft()
                stalled += 1
                if stalled >= len(_publish_queue):
                    stalled = 0
                    _publish_cond.wait(PUBLISH_BUSY_RETRY_S)
            _publish_cond.notify_all()
        if dropped is not None:
            _log(f"slot={dropped.slot} phase=deferred_publish backlog full "
                 f"({PUBLISH_BACKLOG_MAX}): frame of {time.time() - dropped.wall:.3f}s ago dropped")
            _drop_pending(dropped)


def _publish_deferred(frame):
    """Write one queued frame. False: its slot's path lock is held (a
    capture of that slot is running); the worker retries it later instead
    of blocking every other slot behind it."""
    if frame.data is None:
        frame.data = encode_png_srgb(frame.color)
        h, w = frame.color.shape[:2]
        flight_recorder.note_frame(frame.slot, frame.data, w, h, at=frame.wall, thread=frame.thread)
    data = frame.data
    key = _key(frame.path)
    with _publish_cond:
        if _publish_seq.get(key) != frame.seq:
            return True                     # a later capture of this slot published or queued
    lock = _path_lock(frame.path)
    if not lock.acquire(blocking=False):
        return False
    try:
        return _write_deferred(frame, data, key)
    finally:
        lock.release()


def _write_deferred(frame, data, key):
    """Stage, recheck the sequence and rename. Caller holds the path lock."""
    staging = f"{frame.path}.{uuid.uuid4().hex}.part"
    try:
        with open(staging, "wb") as stream:
            stream.write(data)
        wall_ns = int(frame.wall * 1e9)
        os.utime(staging, ns=(wall_ns, wall_ns))     # age counts from the capture
        gray = frame.gray if frame.gray is not None else srgb_gray(frame.color)
        with _publish_cond:
            if _publish_seq.get(key) != frame.seq:
                return True
        identity = _file_identity(os.stat(staging))
        os.replace(staging, frame.path)
        _decoded_put(frame.path, True, identity, frame.color)
        _decoded_put(frame.path, False, identity, gray)
        _drop_pending(frame)
        return True
    finally:
        try:
            os.remove(staging)
        except FileNotFoundError:
            pass


def flush_publications(timeout: float = 5.0) -> bool:
    """Wait until every queued gRPC frame is published (tests, shutdown)."""
    deadline = time.monotonic() + timeout
    with _publish_cond:
        while _publish_queue or _publish_busy:
            left = deadline - time.monotonic()
            if left <= 0:
                return False
            _publish_cond.wait(left)
    return True


def _pending_wall(path):
    with _publish_cond:
        frame = _pending.get(_key(path))
        return frame.wall if frame is not None else None


INCIDENT_FLUSH_S = 1.0   # an incident bundle waits at most this long for queued frames


def _flush_for_incident():
    """flight_recorder.dump_incident: put the queued gRPC frames in the ring
    first. Not from the publisher itself (it would wait for itself)."""
    if threading.current_thread() is not _publisher:
        flush_publications(INCIDENT_FLUSH_S)


flight_recorder.set_before_dump(_flush_for_incident)


def slot_time(slot: str) -> float:
    """Capture time (epoch seconds) of the slot's newest frame, pending or
    published; 0.0 when there is none. Never captures."""
    path = screen_path(slot)
    wall = _pending_wall(path)
    if wall is not None:
        return wall
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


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
        recovered = _grpc_confirm_pending.get(device)
        if ok and (recovered is None or started >= recovered):
            # An audit that began before a recovery says nothing about the new
            # client (CodeRabbit, PR #135): the next capture audits again.
            _grpc_last_audit[device] = started


def _capture_method() -> str:
    method = str(getattr(s, "SCREENSHOT_CAPTURE_METHOD", "exec_out"))
    if method == "grpc":
        if not _grpc_capture_disabled:
            return "grpc"
        method = "exec_out"
    if method == "exec_out":
        return _exec_out_or_pull()
    return method if method == "pull" else "exec_out"


def _exec_out_or_pull() -> str:
    """exec_out, or pull while its back-off runs (retried once it passed)."""
    global _exec_out_disabled, _exec_out_back_at
    if _exec_out_disabled:
        if time.monotonic() < _exec_out_retry_at:
            return "pull"
        _exec_out_disabled = False
        _exec_out_back_at = time.monotonic()
        _log("exec-out capture: retrying after its back-off")
    return "exec_out"


def _exec_out_failed():
    """exec_out off until its back-off ends (doubling per failure)."""
    global _exec_out_disabled, _exec_out_retry_at, _exec_out_wait
    now = time.monotonic()
    if _exec_out_back_at is not None and now - _exec_out_back_at >= EXEC_OUT_RETRY_RESET_S:
        _exec_out_wait = EXEC_OUT_RETRY_BASE_S
    _exec_out_disabled = True
    _exec_out_retry_at = now + _exec_out_wait
    wait = _exec_out_wait
    _exec_out_wait = min(EXEC_OUT_RETRY_MAX_S, _exec_out_wait * 2)
    return wait


def _grpc_try_recover(device):
    """Configured for gRPC but on adb: once emu_grpc's back-off passed and a
    fresh client answers its health check, gRPC capture is back on, and the
    next capture is an adb audit (its success confirms gRPC; input follows)."""
    global _grpc_capture_disabled
    if not _grpc_capture_disabled or str(getattr(s, "SCREENSHOT_CAPTURE_METHOD", "")) != "grpc":
        return
    if emu_grpc.disabled_reason() is not None and not emu_grpc.try_recover(device):
        return
    with _grpc_audit_lock:
        _grpc_last_audit.pop(device, None)     # the next capture audits over adb first
        _grpc_confirm_pending[device] = time.monotonic()
    with _grpc_publish_lock:
        _grpc_capture_disabled = False
    _log(f"device={device} gRPC answered its health check again -> an adb audit next, then gRPC capture")


def backend_status() -> dict:
    """Configured vs actual capture and input methods, for the dashboard and
    the watcher. `degraded_s` counts from the first mismatch (None when none)."""
    from core import tapper
    cap_cfg = str(getattr(s, "SCREENSHOT_CAPTURE_METHOD", "exec_out"))
    inp_cfg = str(getattr(s, "INPUT_METHOD", "adb"))
    cap_now = ("grpc" if cap_cfg == "grpc" and not _grpc_capture_disabled
               else "pull" if _exec_out_disabled or cap_cfg == "pull" else "exec_out")
    inp_now = tapper.input_method()
    since = _backend_since
    return {"capture_configured": cap_cfg, "capture_actual": cap_now,
            "input_configured": inp_cfg, "input_actual": inp_now,
            "degraded_s": None if since is None else int(time.monotonic() - since),
            "warn": bool(_backend_warned),
            "reason": emu_grpc.disabled_reason() or "",
            "grpc_retry_in_s": int(emu_grpc.retry_in())}


def _backend_watch():
    """Log a warning once a configured/actual mismatch lasts BACKEND_WARN_S,
    and a line when it clears. Never raises."""
    global _backend_since, _backend_warned
    try:
        st = backend_status()
        off = (st["capture_configured"] != st["capture_actual"]
               or st["input_configured"] != st["input_actual"])
        now = time.monotonic()
        if off and _backend_since is None:
            _backend_since = now
        elif off and not _backend_warned and now - _backend_since >= BACKEND_WARN_S:
            _backend_warned = True
            bot_log(f"[BACKEND] WARNING: capture {st['capture_actual']} (configured "
                    f"{st['capture_configured']}), input {st['input_actual']} (configured "
                    f"{st['input_configured']}) for {int(now - _backend_since)} s; "
                    f"reason: {st['reason'] or '-'}; next gRPC try in {st['grpc_retry_in_s']} s", "TXT")
        elif not off and _backend_since is not None:
            if _backend_warned:
                bot_log(f"[BACKEND] recovered: capture {st['capture_actual']}, input "
                        f"{st['input_actual']} after {int(now - _backend_since)} s", "TXT")
            _backend_since, _backend_warned = None, False
    except Exception:
        pass


def capture_screen(local_path: str, slot: str = "manual_scr", color: bool = False):
    """Fresh capture with retries, pinned device and atomic publication.

    Each attempt owns its local staging file (and, with the `pull` method, its
    remote file). `exec_out` streams the PNG in one ADB call; after an
    exec-out failure the process switches to `pull` (a full new capture, never
    an old image). `grpc` reads raw pixels from the emulator, returns them
    at once and publishes them as PNG afterwards (deferred publication, see
    _defer_publish); after a gRPC failure the process switches to `exec_out` and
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
    _backend_watch()
    with _path_lock(path):
        attempt = 0
        while attempt < attempts:
            attempt += 1
            capture_id = uuid.uuid4().hex
            device = get_active_device()
            _grpc_try_recover(device)
            attempt_started = time.monotonic()      # after a recovery: its own audit counts
            remote_dir = posixpath.dirname(getattr(s, "REMOTE_SCREEN", "/sdcard/__scr.png"))
            remote = posixpath.join(remote_dir, f"__obelisk_{slot}_{capture_id}.png")
            staging = f"{path}.{capture_id}.part"
            method = _capture_method()
            route_adb = audit = False
            if method == "grpc":
                route_adb, audit = _grpc_adb_route(device)
                if route_adb:
                    method = _exec_out_or_pull()
            context = (f"slot={slot} request={request_id} capture={capture_id} "
                       f"device={device} attempt={attempt}/{attempts} method={method}"
                       + (" grpc_audit=1" if audit else " grpc_audit=pending" if route_adb else "")
                       + f" thread={threading.current_thread().name}"
                       + (f" remote={remote}" if method == "pull" else ""))
            phase = "prepare"
            img = None
            grpc_color = None
            deferred = False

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
                    grpc_wall = time.time()     # the frame's capture time (deferred publication)
                    # With the gray table the PNG is made after the return
                    # (deferred publication); without it, before, as on adb.
                    deferred = _srgb_gray_lut() is not None
                    if not deferred:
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
                # what the published PNG decodes to (srgb_gray computes it
                # without the PNG), as on a cache miss.
                if deferred:
                    img = grpc_color if color else srgb_gray(grpc_color)
                else:
                    img = grpc_color if (color and grpc_color is not None) else _decode(data, color)
                phase = "device_check"
                if get_active_device() != device:
                    raise RuntimeError(f"active device changed to {get_active_device()}")
                phase = "publish"
                if deferred:
                    with _grpc_publish_lock:    # the off-check and the queueing, atomic
                        if _grpc_capture_disabled:
                            phase = "grpc_check"
                            raise RuntimeError("gRPC capture was turned off during this capture")
                        _defer_publish(path, slot, grpc_color, None if color else img, context, grpc_wall)
                    img = img.copy()        # the pending frame keeps the original
                    h, w = img.shape[:2]
                    stuck_guard.note_frame(img)
                    if slot not in QUIET_SLOTS or attempt > 1:
                        _log(f"{context} phase=complete size={w}x{h} bytes=deferred "
                             f"elapsed={time.monotonic() - started:.3f}s recovered={attempt > 1}")
                    return img, w, h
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
                    _next_seq(path)         # newer than any queued gRPC frame of this slot
                                            # (after the rename: a failed one keeps the pending
                                            # frame; the path lock keeps the publisher out between)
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
                    wait = _exec_out_failed()
                    _log(f"{context} exec-out capture failed -> using screencap + pull "
                         f"(exec-out again in {int(wait)} s)")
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
                    with _grpc_audit_lock:
                        _grpc_confirm_pending.pop(device, None)
                    # Input follows (automator 2026-12-15): whatever broke the
                    # capture (2026-12-15: gRPC's fork handlers) may break
                    # touches too, where a hung call holds the action lock.
                    # core/tapper moves to adb at its next input.
                    emu_grpc.disable(f"gRPC capture gave up ({phase})")
                    _log(f"{context} gRPC capture failed"
                         + (f" (adb {'audit' if audit else 'capture during an audit'} failed at "
                            f"{phase}: the guest may not compose frames)" if audit_failed else "")
                         + f" -> using {_capture_method()} until gRPC passes a health check "
                         f"(next try in {int(emu_grpc.retry_in())} s)")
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
                        with _grpc_audit_lock:
                            recovered = _grpc_confirm_pending.get(device)
                            moved = (recovered is None and bool(_grpc_confirm_pending)
                                     and attempt_started >= min(_grpc_confirm_pending.values()))
                            confirmed = recovered is not None and attempt_started >= recovered
                            if confirmed or moved:
                                _grpc_confirm_pending.clear()
                        if moved:
                            # The device changed while a recovery waited (crq, PR #135):
                            # this device's audit passed; its own client must pass the
                            # health check too (get_client builds and checks it).
                            try:
                                emu_grpc.get_client(device)
                                confirmed = True
                            except Exception as exc:
                                _log(f"{context} gRPC recovery moved to this device but its "
                                     f"health check failed: {type(exc).__name__}: {exc}")
                        if confirmed:
                            emu_grpc.confirm()
                            _log(f"{context} gRPC confirmed back by the adb audit -> gRPC capture; "
                                 "input follows at its next gesture")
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
