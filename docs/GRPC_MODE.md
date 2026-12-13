# gRPC Mode (Brief, Not Built)

Status: proposal, 2026-12-13. Nothing here is implemented. adb stays the
default and the fallback; gRPC is an opt-in backend for the Android Studio
emulator only.

## Why

Measured on saturn on 2026-12-13 (throwaway AVD `grpcbench`, same Android 14
Play image, 900 x 1600, `-grpc 8580`; script `~/tmp/grpc-bench/bench.py`):

| Operation | adb (today) | Emulator gRPC |
|---|---|---|
| Screenshot | `exec-out screencap -p` 205 ms on the live 4-core AVD, plus ~16 ms PNG decode | `getScreenshot` RGB888 7 ms, no decode (raw pixels) |
| Press call | `input swipe x y x y 100` blocks ~216 ms | `sendTouch` 0.2 ms per call (down, then up) |
| Press to first changed frame | 262 ms | 63 ms |

- gRPC capture runs in the emulator host process, so its cost does not depend
  on the guest's CPU. Raw RGB888 beats PNG: gRPC PNG takes 65 ms.
- Raw screencap over adb is slower (587 ms): the adb transport moves about
  10 MB/s.
- A bare `adb shell true` costs 82 ms, which is part of every adb capture and
  every tap.

Not verified: that the game accepts gRPC touches like the 100 ms zero-distance
swipe of at least 100 ms ([docs/DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md), "How to click (settled 2026-12-12)").
That is the first in-game check.

## Scope

1. Capture: a third value `grpc` for the existing setting
   `SCREENSHOT_CAPTURE_METHOD` (`exec_out` | `pull` today).
2. Input: a new setting `INPUT_METHOD` = `adb` (default) | `grpc`.
3. A shared client module `core/emu_grpc.py`: channel, stubs, health check
   and the frame/touch helpers.

Out of scope: `streamScreenshot` (push frames), lower-resolution frames (ROIs,
coordinates and templates are 900 x 1600; frames are already cheap), real
devices, and scrcpy.

## Design

### Client (`core/emu_grpc.py`)

- Lazy import of `grpcio`. If it is missing, the gRPC methods report
  "unavailable" and adb is used. Without the option enabled, `grpcio` is never
  imported, so Windows and real-device users need no new package.
- Stubs come from `emulator_controller.proto` (shipped in
  `$ANDROID_SDK/emulator/lib/`). Commit the generated `*_pb2*.py` under
  `core/vendor/` so no build step is needed. Pin the emulator version they
  came from (37.3.10).
- Endpoint: setting `EMULATOR_GRPC_ADDR` (default `127.0.0.1:8554`). Auth:
  the console token (`-grpc-use-token`, read from
  `~/.emulator_console_auth_token`) or JWT. Never run an unauthenticated port:
  `-grpc <port>` alone binds every interface with no auth (emulator log:
  "security: Insecure, auth: none").
- Device binding: check that the gRPC endpoint belongs to the pinned
  `DEVICE` (`emulator-5554` -> console port 5554). Use `getStatus` or the
  discovery file `avd/running/pid_*.ini`, which lists `grpc.port` and the
  serial. A mismatch disables gRPC for the process and logs it, like the
  exec-out to pull switch.
- `OBELISK_NO_DEVICE=1` must block gRPC calls exactly like `adb()` does, so
  tests can never touch an emulator.

### Capture (`core/screen_cache.capture_screen`)

- `method == "grpc"`: `getScreenshot(ImageFormat(format=RGB888))`. Reshape to
  HxWx3, convert RGB to BGR (color) or to gray (gray), with no PNG decode.
- Validation: the size must equal the device size and the frame must not be
  empty.
- Keep atomic publication. The `temp/<slot>.png` file is still written,
  because the dashboard viewer, the flight recorder and stuck_guard read PNG
  bytes. The PNG encode (~10 ms) can be skipped for quiet slots
  (`QUIET_SLOTS`) when no file reader needs them. Seed the decoded cache
  (below) with the frame.
- Failure: one gRPC error logs, switches this process to `exec_out` (same
  pattern as `_exec_out_disabled`) and retries with a full adb capture. It
  never returns an old frame.
- Gray parity: `cv2.IMREAD_GRAYSCALE` on a PNG and `cvtColor(BGR2GRAY)` on
  raw pixels may differ by 1 level. Check the template thresholds and digit
  reader on recorded frames (tests/data) before switching.

### Input (`core/tapper.py`)

- Every press goes through `send_input` and the `motionevent` DOWN/UP calls
  (lines ~205-296). Add a backend switch there, so `scroll.py` and all
  features stay unchanged.
- Press: `sendTouch(down)`, then after `hold_ms` `sendTouch(up)`. The bot's
  timing model (phase timing, `_last_active_input_ts`) expects the call to
  return after the press, so keep it blocking for the hold by default. A
  later non-blocking variant is a separate decision.
- Swipe (scroll): send interpolated touch moves over the duration (the same
  path `input swipe` produces).
- Keep the input gate, `flight_recorder.note_input`, the leave-mine hook and
  `_input_sink` (tests) exactly as they are.
- Failure: fall back to adb for the process and log. Never count a failed
  press as sent.

### Emulator launch (infra `obelisk-bot`)

- `start_emulator` adds `-grpc 8554 -grpc-use-token` (or JWT). This needs one
  `restart-all`, which has never been run live: coordinate it with the
  automator, and follow the save rule (send the game to the background
  first).
- The scrcpy viewers (`obelisk-screen`, `saturn-scrcpy`) are unaffected.

## Settings

| Key | Default | Tier | Notes |
|---|---|---|---|
| `SCREENSHOT_CAPTURE_METHOD` | `exec_out` | restart | new choice `grpc` (validation, WebUI select) |
| `INPUT_METHOD` | `adb` | restart | `adb` or `grpc` |
| `EMULATOR_GRPC_ADDR` | `127.0.0.1:8554` | restart | host:port |

New settings need defaults, validation, the WebUI and persistence together
(AGENTS.md). Not live keys.

## Rollout

1. Client and capture behind the setting, with tests (mocked stub). Parity
   test: gRPC frame vs `screencap -p` of the same still screen on a throwaway
   AVD, gray and color.
2. Emulator relaunch with `-grpc` (automator). Capture-only trial: compare
   detection logs and frame ages with adb for an hour.
3. Input backend. In-game check: taps, holds and scrolls register (bag, menus,
   bomb panel). Then a phase-timing trial (`TRANSMUTE_HOLD_HAND_TIMING`):
   latency and period need re-fitting.
4. Rollback at every step: set the methods back to `exec_out` / `adb` and
   restart the bot. The emulator flag is harmless when unused.

## Risks

- Game-side touch acceptance (unverified).
- Phase-timing constants were fitted to adb latency and must be re-measured.
- New dependency (`grpcio`, ~10 MB wheel) on saturn only. It needs owner
  agreement per AGENTS.md ("avoid additional dependencies").
- The emulator gRPC API is versioned with the emulator. Pin it and re-check
  after emulator updates.
