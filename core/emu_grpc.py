"""Android Studio emulator gRPC client: screenshots, touches and the clipboard
without adb (the clipboard: features/stats_export.py).

Opt-in backend (docs/GRPC_MODE.md). Used only when SCREENSHOT_CAPTURE_METHOD
is "grpc" or INPUT_METHOD is "grpc"; otherwise nothing here is imported or
called, so Windows and real-device setups need no new package.

- One optional package: `grpcio`, imported lazily. The few messages the bot
  sends and reads (ImageFormat, Image, TouchEvent, EmulatorStatus) are
  encoded and parsed here with a small protobuf wire codec, so neither
  `protobuf` nor generated stubs are needed (generated code refuses to load
  on an older protobuf or grpcio runtime than the one that generated it).
  Field numbers are from `emulator_controller.proto` of emulator 37.3.10.
- Endpoint and token come from the emulator's discovery file
  (`pid_<pid>.ini`, keys `port.serial`, `grpc.port`, `grpc.token`,
  `avd.name`), matched to the pinned device serial `emulator-<port>`. That is
  the device binding. Setting EMULATOR_GRPC_DISCOVERY_FILE names a copy kept
  by the launcher (macOS can remove the original while the emulator runs).
- Loopback only: the address is always 127.0.0.1 (the token travels
  unencrypted; the emulator binds loopback when started with
  `-grpc-use-token`). The token is never logged or shown.
- OBELISK_NO_DEVICE=1 blocks every call before a channel is created, exactly
  like core.adb_helper.adb().
"""
import glob
import os
import re
import stat
import sys
import threading
import time

import config.settings as s

SERVICE = "/android.emulation.control.EmulatorController/"
FRAME_DEADLINE_S = 2.0
CALL_DEADLINE_S = 1.0
CLIPBOARD_DEADLINE_S = 3.0          # the stats export is ~11.5 KB of text
MAX_RECEIVE_BYTES = 16 << 20        # a 900 x 1600 RGB888 frame is 4.3 MB; grpcio's default is 4 MB
EXPECTED_FRAME_SIZE = (900, 1600)   # the bot's coordinates, ROIs and templates
TOUCH_PRESSURE = 1                  # any non-zero pressure is a touch; 0 lifts (verified 2026-12-13)

_IMG_RGB888 = 2                     # ImageFormat.ImgFormat.RGB888
_ROTATION_PORTRAIT = 0              # Rotation.SkinRotation.PORTRAIT


class GrpcUnavailable(RuntimeError):
    """gRPC cannot be used in this process (setup, discovery or health)."""


class GrpcCallError(RuntimeError):
    """One gRPC call failed (a press may still have landed)."""


def _blocked():
    return str(os.environ.get("OBELISK_NO_DEVICE", "")).strip() == "1"


# ---------------------------------------------------------------- wire codec

def _varint(value: int) -> bytes:
    value = int(value)
    if value < 0:
        value &= (1 << 64) - 1      # int32/int64 negatives: ten-byte two's complement
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _field_varint(number: int, value: int) -> bytes:
    """A varint field; proto3 omits zero values, and so does this."""
    return _varint(number << 3) + _varint(value) if value else b""


def _field_bytes(number: int, data: bytes) -> bytes:
    return _varint((number << 3) | 2) + _varint(len(data)) + data


def _read_varint(buf, pos):
    result = shift = 0
    while True:
        if pos >= len(buf):
            raise ValueError("truncated varint")
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            raise ValueError("varint too long")


def parse_fields(buf, wires=None) -> dict:
    """{field number: [values]}: varints as int, length-delimited as bytes,
    fixed32/fixed64 as raw bytes. Groups (wire types 3, 4) are rejected.
    A `wires` dict collects {field number: set of wire types seen}."""
    buf = bytes(buf)
    fields, pos = {}, 0
    while pos < len(buf):
        key, pos = _read_varint(buf, pos)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, pos = _read_varint(buf, pos)
        elif wire == 2:
            size, pos = _read_varint(buf, pos)
            if pos + size > len(buf):
                raise ValueError("truncated field")
            value = buf[pos:pos + size]
            pos += size
        elif wire in (1, 5):
            size = 8 if wire == 1 else 4
            if pos + size > len(buf):
                raise ValueError("truncated field")
            value = buf[pos:pos + size]
            pos += size
        else:
            raise ValueError(f"unsupported wire type {wire}")
        fields.setdefault(number, []).append(value)
        if wires is not None:
            wires.setdefault(number, set()).add(wire)
    return fields


def _last(fields, number, default=0):
    values = fields.get(number)
    return values[-1] if values else default


def encode_image_format_rgb888() -> bytes:
    """ImageFormat{format: RGB888} (display 0, the frame's own size)."""
    return _field_varint(1, _IMG_RGB888)


def encode_touch(x: int, y: int, pressure: int, identifier: int = 0) -> bytes:
    """TouchEvent{touches: [Touch{x, y, identifier, pressure}]} on display 0."""
    touch = (_field_varint(1, x) + _field_varint(2, y)
             + _field_varint(3, identifier) + _field_varint(4, pressure))
    return _field_bytes(1, touch)


def encode_clip_text(text: str) -> bytes:
    """ClipData { string text = 1; }"""
    return _field_bytes(1, str(text).encode("utf-8"))


def decode_clip_text(data: bytes) -> str:
    fields = parse_fields(data)
    raw = _last(fields, 1, b"")
    if not isinstance(raw, (bytes, bytearray)):
        raise ValueError("ClipData.text is not length-delimited")
    return bytes(raw).decode("utf-8", errors="replace")


def _fields(data, expected, what) -> dict:
    """parse_fields, with each known field required on its wire type
    (`expected`: {field: 0 varint | 2 length-delimited}); unknown fields pass."""
    wires = {}
    fields = parse_fields(data, wires)
    for number, wire in expected.items():
        if wires.get(number, {wire}) != {wire}:
            raise ValueError(f"{what} field {number} has the wrong wire type")
    return fields


def decode_image(data: bytes) -> dict:
    """Image -> {width, height, rotation, format, pixels, timestamp_us}.
    Size and rotation come from Image.format (Image.width/height are
    deprecated and 0 on 37.3.10)."""
    image = _fields(data, {1: 2, 4: 2, 6: 0}, "Image")
    fmt = _fields(_last(image, 1, b""), {1: 0, 2: 2, 3: 0, 4: 0}, "ImageFormat")
    rotation = _fields(_last(fmt, 2, b""), {1: 0}, "Rotation")
    return {"format": _last(fmt, 1), "width": _last(fmt, 3), "height": _last(fmt, 4),
            "rotation": _last(rotation, 1), "pixels": _last(image, 4, b""),
            "timestamp_us": _last(image, 6)}


def _entry(data) -> tuple:
    kv = _fields(data, {1: 2, 2: 2}, "EmulatorStatus entry")
    return (_last(kv, 1, b"").decode("utf-8", "replace"),
            _last(kv, 2, b"").decode("utf-8", "replace"))


def decode_status(data: bytes) -> dict:
    """EmulatorStatus -> {version, booted, heartbeat, hardware: {key: value}}.
    `hardware` merges the deprecated hardwareConfig (field 5, an EntryList;
    the only one filled on 37.3.10) and platformConfig (field 8, a map, whose
    entries have the same key/value layout), platformConfig winning."""
    status = _fields(data, {1: 2, 3: 0, 5: 2, 6: 0, 8: 2}, "EmulatorStatus")
    hardware = dict(_entry(e) for e in _fields(_last(status, 5, b""), {1: 2}, "EntryList").get(1, []))
    hardware.update(_entry(e) for e in status.get(8, []))
    return {"version": _last(status, 1, b"").decode("utf-8", "replace"),
            "booted": bool(_last(status, 3)), "heartbeat": _last(status, 6),
            "hardware": hardware}


# ---------------------------------------------------------------- discovery

def discovery_dirs() -> list:
    """Where the emulator writes pid_<pid>.ini. Only the macOS path was
    verified (2026-12-13); `emulator -help-grpc-use-token` prints it."""
    home = os.path.expanduser("~")
    if sys.platform == "darwin":
        return [os.path.join(home, "Library", "Caches", "TemporaryItems", "avd", "running")]
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
        return [os.path.join(base, "Temp", "avd", "running")]
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    return [os.path.join(runtime, "avd", "running")] if runtime else []


def read_ini(path: str) -> dict:
    """key=value lines of a discovery file. Opened non-blocking and only as a
    regular file (a FIFO at that path must not hang the caller)."""
    values = {}
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"{path} is not a regular file")
        stream = os.fdopen(fd, "r", encoding="utf-8", errors="replace")
    except BaseException:
        os.close(fd)
        raise
    with stream:
        for line in stream:
            key, sep, value = line.rstrip("\r\n").partition("=")
            if sep:
                values[key.strip()] = value.strip()
    return values


def serial_console_port(device) -> int:
    match = re.fullmatch(r"emulator-(\d+)", str(device or ""))
    if not match:
        raise GrpcUnavailable(f"device {device!r} is not an emulator-<port> serial")
    return int(match.group(1))


class Endpoint:
    __slots__ = ("device", "port", "token", "avd_name", "source")

    def __init__(self, device, port, token, avd_name, source):
        self.device, self.port, self.token = device, port, token
        self.avd_name, self.source = avd_name, source

    @property
    def address(self) -> str:
        return f"127.0.0.1:{self.port}"

    def __repr__(self):   # never the token
        return f"Endpoint({self.device} -> {self.address}, avd={self.avd_name!r}, from {self.source})"


def find_endpoint(device) -> Endpoint:
    """The gRPC endpoint of the emulator behind `device`, from its discovery
    file (or the launcher's copy named by EMULATOR_GRPC_DISCOVERY_FILE)."""
    console = serial_console_port(device)
    configured = str(getattr(s, "EMULATOR_GRPC_DISCOVERY_FILE", "") or "").strip()
    if configured:
        candidates = [os.path.expanduser(configured)]
    else:
        candidates = []
        for folder in discovery_dirs():
            candidates.extend(sorted(glob.glob(os.path.join(folder, "pid_*.ini"))))
    problems = []    # matching files that failed validation (automatic discovery goes on)
    for path in candidates:
        try:
            info = read_ini(path)
        except OSError:
            continue
        if str(info.get("port.serial", "")).strip() != str(console):
            continue
        token = info.get("grpc.token", "")
        try:
            port = int(info.get("grpc.port", ""))
        except ValueError:
            problem = f"{path}: no grpc.port (emulator started without -grpc?)"
        else:
            if not 0 < port < 65536:
                problem = f"{path}: grpc.port {port} out of range"
            elif not token:
                problem = f"{path}: no grpc.token (emulator started without -grpc-use-token?)"
            else:
                return Endpoint(device, port, token, info.get("avd.name", ""), path)
        if configured:
            raise GrpcUnavailable(problem)
        problems.append(problem)
    if problems:
        raise GrpcUnavailable("; ".join(problems))
    where = configured or ", ".join(discovery_dirs()) or "(no discovery directory)"
    raise GrpcUnavailable(f"no discovery file for {device} in {where}")


# ---------------------------------------------------------------- client

def _rgb_frame(data, what) -> tuple:
    """(RGB uint8 array with rows top-down, a read-only view, Unix time the
    emulator produced it) of one encoded Image; GrpcCallError unless it is a
    whole portrait 900 x 1600 RGB888 frame."""
    import numpy as np
    try:
        image = decode_image(data)
    except ValueError as exc:
        raise GrpcCallError(f"{what}: undecodable response ({exc})") from None
    w, h = image["width"], image["height"]
    if not w or not h:
        raise GrpcCallError("empty frame (display not visible?)")
    if image["format"] != _IMG_RGB888:
        raise GrpcCallError(f"frame format {image['format']} is not RGB888")
    if image["rotation"] != _ROTATION_PORTRAIT:
        raise GrpcCallError(f"frame rotation {image['rotation']} is not PORTRAIT")
    if (w, h) != EXPECTED_FRAME_SIZE:
        raise GrpcCallError(f"frame size {w}x{h} != {EXPECTED_FRAME_SIZE[0]}x{EXPECTED_FRAME_SIZE[1]}")
    pixels = image["pixels"]
    if len(pixels) != w * h * 3:
        raise GrpcCallError(f"frame has {len(pixels)} bytes, expected {w * h * 3}")
    return np.frombuffer(pixels, dtype=np.uint8).reshape(h, w, 3), image["timestamp_us"] / 1e6


def _bgr_frame(data, what) -> tuple:
    """_rgb_frame as a writable BGR image."""
    import cv2
    rgb, ts = _rgb_frame(data, what)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), ts


class Client:
    """One channel to one emulator (thread-safe, like grpcio channels)."""

    def __init__(self, endpoint: Endpoint, grpc_module):
        self.endpoint = endpoint
        self._grpc = grpc_module
        # Never through an inherited http_proxy: the address is loopback.
        self._channel = grpc_module.insecure_channel(
            endpoint.address, options=[("grpc.max_receive_message_length", MAX_RECEIVE_BYTES),
                                       ("grpc.enable_http_proxy", 0)])
        self._metadata = (("authorization", "Bearer " + endpoint.token),)
        self._methods = {}

    def __repr__(self):
        return f"Client({self.endpoint!r})"

    def close(self):
        try:
            self._channel.close()
        except Exception:
            pass

    def call(self, method: str, request: bytes, timeout: float) -> bytes:
        if _blocked():
            raise RuntimeError("OBELISK_NO_DEVICE is set")
        stub = self._methods.get(method)
        if stub is None:
            # No serializers: the request and the response stay raw bytes.
            stub = self._methods[method] = self._channel.unary_unary(SERVICE + method)
        try:
            return stub(request, timeout=timeout, metadata=self._metadata)
        except self._grpc.RpcError as exc:
            code = exc.code().name if hasattr(exc, "code") and exc.code() is not None else "ERROR"
            details = exc.details() if hasattr(exc, "details") else ""
            raise GrpcCallError(f"{method}: {code} {details}".strip()) from None

    def status(self) -> dict:
        data = self.call("getStatus", b"", CALL_DEADLINE_S)
        try:
            return decode_status(data)
        except ValueError as exc:
            raise GrpcCallError(f"getStatus: undecodable response ({exc})") from None

    def health_check(self) -> dict:
        st = self.status()
        if not st["booted"]:
            raise GrpcUnavailable("emulator reports booted=false")
        name = st["hardware"].get("avd.name", "")
        if self.endpoint.avd_name and name != self.endpoint.avd_name:
            raise GrpcUnavailable(f"avd.name {name!r} != discovery file's {self.endpoint.avd_name!r}")
        return st

    def screenshot(self):
        """A fresh frame as a BGR uint8 array (rows top-down), validated."""
        return _bgr_frame(self.call("getScreenshot", encode_image_format_rgb888(), FRAME_DEADLINE_S),
                          "getScreenshot")[0]

    def screenshot_stream(self, on_frame=None):
        """A ScreenshotStream of this emulator (a context manager)."""
        return ScreenshotStream(self, on_frame)

    def get_clipboard(self) -> str:
        """The guest's primary clipboard text ("" when empty). Android 14
        shows a "Shell pasted from your clipboard" toast on each read."""
        data = self.call("getClipboard", b"", CLIPBOARD_DEADLINE_S)
        try:
            return decode_clip_text(data)
        except ValueError as exc:
            raise GrpcCallError(f"getClipboard: undecodable response ({exc})") from None

    def set_clipboard(self, text: str):
        """Replace the guest's primary clipboard (asynchronous on the emulator)."""
        self.call("setClipboard", encode_clip_text(text), CLIPBOARD_DEADLINE_S)

    def touch(self, x: int, y: int, down: bool, identifier: int = 0):
        """Touch down (or move, while down) / lift at (x, y). OK means the
        event was scheduled on the emulator, not that the guest received it."""
        self.call("sendTouch", encode_touch(int(x), int(y), TOUCH_PRESSURE if down else 0,
                                            identifier), CALL_DEADLINE_S)


# How many screenshot streams are open at once (docs/SIMPLIFY_PLAN.md S6,
# "one shared gRPC stream with subscribers"). Every user opens a stream and a
# connection of its own (the Transmuter pulse, the transmute statistics, the
# fast crosshairs), each carrying every frame. Whether sharing one is worth
# building depends on how often two are open together: this counts it.
_streams_lock = threading.Lock()
_streams = {"open": 0, "opened": 0, "max_open": 0, "overlap_s": 0.0, "overlaps": 0, "since": None}


def _stream_log(msg):
    try:
        from core.file_logger import bot_log
        bot_log(msg, "TXT")
    except Exception:
        pass


def _stream_opened(now=None):
    now = time.time() if now is None else now
    with _streams_lock:
        _streams["open"] += 1
        _streams["opened"] += 1
        _streams["max_open"] = max(_streams["max_open"], _streams["open"])
        started = _streams["open"] == 2
        if started:
            _streams["since"] = now
            _streams["overlaps"] += 1
    if started:
        _stream_log("[GRPC] a second screenshot stream is open beside the first")


def _stream_closed(now=None):
    now = time.time() if now is None else now
    lasted = None
    with _streams_lock:
        _streams["open"] = max(0, _streams["open"] - 1)
        if _streams["open"] == 1 and _streams["since"] is not None:
            lasted = max(0.0, now - _streams["since"])
            _streams["overlap_s"] += lasted
            _streams["since"] = None
    if lasted is not None:
        _stream_log(f"[GRPC] two screenshot streams were open together for {lasted:.1f} s")


def stream_stats(now=None):
    """{"open", "opened", "max_open", "overlaps", "overlap_s"}: `overlap_s`
    is the time at least two streams were open, a running overlap included."""
    now = time.time() if now is None else now
    with _streams_lock:
        out = {k: _streams[k] for k in ("open", "opened", "max_open", "overlaps")}
        running = now - _streams["since"] if _streams["since"] is not None else 0.0
        out["overlap_s"] = round(_streams["overlap_s"] + max(0.0, running), 2)
    return out


class ScreenshotStream:
    """The emulator's `streamScreenshot` subscription: it pushes a frame each
    time the guest draws one (60 fps, 3.7 ms after the frame; saturn
    2026-12-28), where `screenshot()` has to ask.

    Only the newest frame is kept. A reader that is busy (a press blocks for
    its whole hold) must find the screen as it is now, not a queue of old
    ones, so skipped frames are dropped undecoded. It uses its own connection:
    ~260 MB/s of pixels must not sit in front of the touches' replies.

        with client.screenshot_stream() as stream:
            got = stream.next(after=n, timeout=0.25)    # (n, img or None, ts) or None

    `on_frame(number, rgb, ts)` gets every frame, on the reader thread, as a
    read-only RGB view: it must take far less than a frame (16 ms). An
    exception in it ends the stream (`error`).
    """

    def __init__(self, client: Client, on_frame=None):
        self._on_frame = on_frame
        self._client = client
        self.device = client.endpoint.device
        self._cond = threading.Condition()
        self._newest = None         # (count, encoded Image, receive time)
        self._channel = self._call = self._thread = None
        self._closing = False
        self._counted = False
        self.error = None           # why the stream ended by itself

    def __enter__(self):
        if _blocked():
            raise RuntimeError("OBELISK_NO_DEVICE is set")
        client = self._client
        self._channel = client._grpc.insecure_channel(
            client.endpoint.address, options=[("grpc.max_receive_message_length", MAX_RECEIVE_BYTES),
                                              ("grpc.enable_http_proxy", 0),
                                              ("grpc.use_local_subchannel_pool", 1)])
        try:
            self._call = self._channel.unary_stream(SERVICE + "streamScreenshot")(
                encode_image_format_rgb888(), metadata=client._metadata)
            self._thread = threading.Thread(target=self._read, daemon=True, name="screenshot-stream")
            self._thread.start()
            self._counted = True
            _stream_opened()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *_exc):
        self.close()

    def _read(self):
        count, error = 0, "the emulator ended the stream"
        try:
            for data in self._call:
                count += 1
                with self._cond:
                    self._newest = (count, data, time.time())
                    self._cond.notify_all()
                if self._on_frame is not None:
                    try:
                        rgb, ts = _rgb_frame(data, "streamScreenshot")
                    except GrpcCallError:
                        continue
                    self._on_frame(count, rgb, ts or time.time())
        except Exception as exc:        # also the cancel of close()
            code = exc.code() if hasattr(exc, "code") else None
            error = getattr(code, "name", None) or f"{type(exc).__name__}: {exc}"
        with self._cond:
            if not self._closing:
                self.error = error
            self._cond.notify_all()

    def next(self, after: int = 0, timeout: float = 1.0):
        """The newest frame if its number is above `after`, waiting up to
        `timeout` s for one: (number, BGR image, time produced). The image is
        None for a frame that is empty or not the expected format. None when
        no newer frame came, or the stream ended (see `error`)."""
        def ready():
            return self.error or (self._newest is not None and self._newest[0] > after)
        with self._cond:
            self._cond.wait_for(ready, timeout)
            newest = self._newest
        if newest is None or newest[0] <= after:
            return None
        count, data, received = newest
        try:
            img, ts = _bgr_frame(data, "streamScreenshot")
        except GrpcCallError:
            return count, None, received
        return count, img, ts or received

    def close(self):
        self._closing = True
        if self._counted:
            self._counted = False
            _stream_closed()
        if self._call is not None:
            self._call.cancel()
        if self._thread is not None:
            self._thread.join(1.0)
        if self._channel is not None:
            self._channel.close()


_lock = threading.Lock()
_clients = {}             # device serial -> Client
_disabled = None          # reason gRPC is unusable until a recovery (try_recover)

# Owner 2026-12-22: a failure falls back to adb at once, but gRPC is retried
# after a cooldown instead of staying off until a restart (2026-12-22 16:57 one
# adb hiccup in the capture audit left the bot on pull for hours). The wait
# doubles on every disable (2 min .. 30 min), so a really broken gRPC (the
# 2026-12-15 fork-handler hang) is tried rarely; it starts over once a
# recovery has held for RETRY_RESET_S.
RETRY_BASE_S = 120.0
RETRY_MAX_S = 1800.0
RETRY_RESET_S = 1800.0
_retry_wait = RETRY_BASE_S
_retry_at = 0.0           # monotonic time of the next recovery attempt
_recovering = False       # one recovery attempt at a time
_confirmed_at = None      # monotonic time gRPC was last confirmed back (confirm())
_generation = 0           # bumped by confirm(): core/tapper follows it back to gRPC
_awaiting = False         # recovered by try_recover, not yet confirmed (input stays on adb)


def disabled_reason():
    return _disabled


def generation():
    """Counts confirmed recoveries (input compares it with the one it left at)."""
    return _generation


def awaiting_confirm():
    """True between a successful try_recover and its confirm() (or the next
    disable): capture runs its adb audit, input must not use gRPC yet."""
    return _awaiting


def retry_in():
    """Seconds until the next recovery attempt (0 when due or not disabled)."""
    return max(0.0, _retry_at - time.monotonic()) if _disabled else 0.0


# gRPC's C core runs fork handlers on every fork() of this process (grpcio
# 1.86 does so by default, although cygrpc.is_fork_support_enabled() reports
# False). The bot forks adb constantly; in the child the handlers' pollers
# abort before exec ("FD from fork parent still in poll list" / "Check
# failed: wakeup_fd_->ConsumeWakeup().ok()" in adb's stderr), and in the
# parent calls stall behind the forks, past their deadlines (live 2026-12-15
# 01:18-04:20: 125 failed adb calls, then a 9 min hang with the action lock
# held). Measured on saturn: 592 of 600 forks broken and 0 calls in 68 s on
# a live channel by default, 0 of 600 and normal calls with the switch off
# (tests/test_emu_grpc_fork.py). The bot needs no gRPC in a child: adb is
# exec'd at once. Must be set before grpc is first imported.
# Nothing else in the bot imports grpc (this module is its only user).
FORK_SUPPORT_ENV = "GRPC_ENABLE_FORK_SUPPORT"


def _import_grpc():
    os.environ.setdefault(FORK_SUPPORT_ENV, "false")
    try:
        import grpc
    except ImportError as exc:
        raise GrpcUnavailable(f"grpcio is not installed ({exc})")
    return grpc


def disable(reason: str):
    """Turn gRPC off until a recovery (try_recover, after a back-off): every later get_client
    raises GrpcUnavailable (core/tapper then moves input to adb, lifting a
    finger it left down). Open clients stay open for such a lift."""
    with _lock:
        _disable_locked(reason)


def _disable_locked(reason):
    """disable() with _lock held: the first reason stays; schedules the retry."""
    global _disabled, _retry_at, _retry_wait, _confirmed_at, _awaiting
    if _disabled:
        return
    _disabled = str(reason)
    _awaiting = False
    now = time.monotonic()
    if _confirmed_at is not None and now - _confirmed_at >= RETRY_RESET_S:
        _retry_wait = RETRY_BASE_S      # the last recovery held: start over
    # Used once (CodeRabbit, PR #135): later unconfirmed failures keep doubling.
    _confirmed_at = None
    _retry_at = now + _retry_wait
    _retry_wait = min(RETRY_MAX_S, _retry_wait * 2)


def try_recover(device):
    """When gRPC is disabled and its back-off has passed: a fresh client for
    `device` (the cached one may belong to an emulator that restarted) that
    passes health_check() replaces the cache and clears the disable. Returns
    True then; the caller (core/screen_cache) confirms it with an adb audit
    before input follows (confirm()). False when not due, busy or failed
    (a failure waits the next, longer, back-off). Old clients are dropped,
    not closed: a lift of a finger left down may still need one."""
    global _disabled, _recovering, _retry_at, _retry_wait, _awaiting
    if _blocked():
        return False
    with _lock:
        if not _disabled or _recovering or time.monotonic() < _retry_at:
            return False
        _recovering = True
    try:
        try:
            grpc_module = _import_grpc()
            candidate = Client(find_endpoint(device), grpc_module)
            try:
                candidate.health_check()
            except Exception:
                candidate.close()
                raise
        except Exception:
            with _lock:
                _retry_at = time.monotonic() + _retry_wait
                _retry_wait = min(RETRY_MAX_S, _retry_wait * 2)
            return False
        with _lock:
            _clients.clear()
            _clients[device] = candidate
            _disabled = None
            _awaiting = True
        return True
    finally:
        _recovering = False


def confirm():
    """gRPC is back for good (a capture audit passed after try_recover)."""
    global _generation, _confirmed_at, _awaiting
    with _lock:
        _generation += 1
        _confirmed_at = time.monotonic()
        _awaiting = False


def get_client(device) -> Client:
    """The health-checked client for `device`. Raises GrpcUnavailable when
    gRPC cannot be used; a failed setup disables gRPC for this process,
    unless a concurrent setup already published a healthy client (returned)."""
    global _disabled
    if _blocked():
        raise GrpcUnavailable("OBELISK_NO_DEVICE is set")
    with _lock:
        if _disabled:
            raise GrpcUnavailable(_disabled)
        client = _clients.get(device)
        if client is not None:
            return client
    # Setup and the health check run without the lock (they wait on the
    # network); a concurrent first use may build a second candidate, which is
    # closed again when another one was published first.
    try:
        grpc_module = _import_grpc()
        endpoint = find_endpoint(device)
        candidate = Client(endpoint, grpc_module)
        try:
            candidate.health_check()
        except Exception:
            candidate.close()
            raise
    except (GrpcUnavailable, GrpcCallError) as exc:
        with _lock:
            client = _clients.get(device)
            if client is not None and not _disabled:
                return client               # a concurrent setup succeeded: keep gRPC on
            _disable_locked(str(exc))
            raise GrpcUnavailable(_disabled) from None
    with _lock:
        if _disabled:
            candidate.close()
            raise GrpcUnavailable(_disabled)
        client = _clients.get(device)
        if client is None:
            _clients[device] = candidate
            return candidate
    candidate.close()
    return client


def reset(device=None):
    """Drop cached clients. Tests only: the bot never calls it (a client of
    a restarted emulator fails its next call, which switches the process to
    adb), so it does not coordinate with a get_client setup in flight."""
    global _disabled, _retry_at, _retry_wait, _confirmed_at
    with _lock:
        for key in list(_clients) if device is None else [device]:
            client = _clients.pop(key, None)
            if client is not None:
                client.close()
        if device is None:
            _disabled = None
            _retry_at, _retry_wait, _confirmed_at = 0.0, RETRY_BASE_S, None
            globals()["_awaiting"] = False
