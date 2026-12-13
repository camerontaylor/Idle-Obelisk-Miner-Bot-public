# gRPC Mode (Brief, Not Built)

Status: proposal, 2026-12-13; reviewed the same day against the emulator
(second measurement pass, section "Verified Emulator Facts"). Nothing here is
implemented. adb stays the default and the fallback; gRPC is an opt-in backend
for the Android Studio emulator only.

## Why

Measured on saturn on 2026-12-13 (throwaway AVD `grpcbench`, same Android 14
Play image, 900 x 1600, `-grpc 8580`; script `~/tmp/grpc-bench/bench.py`):

| Operation | adb (today) | Emulator gRPC |
|---|---|---|
| Screenshot | `exec-out screencap -p` 205 ms on the live 4-core AVD, plus ~17 ms PNG decode | `getScreenshot` RGB888 7 ms, no decode (raw pixels) |
| Press call | `input swipe x y x y 100` blocks ~216 ms | `sendTouch` 0.2 ms per call (down, then up) |
| Press to first changed frame | 262 ms | 63 ms |

- gRPC capture runs in the emulator host process, so its cost does not depend
  on the guest's CPU. Raw RGB888 beats PNG: gRPC PNG takes 65 ms.
- Raw screencap over adb is slower (587 ms): the adb transport moves about
  10 MB/s.
- A bare `adb shell true` costs 82 ms, which is part of every adb capture and
  every tap.
- The 7 ms is the RPC alone. The bot still needs a PNG of every frame (slot
  file, flight recorder, dashboard), so a gRPC capture costs about 22 to 36 ms
  end to end (section "Capture"), against about 222 ms today.

Not verified:

- That the game accepts gRPC touches like the zero-distance swipe of at least
  100 ms ([docs/DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md), "How to click
  (settled 2026-12-12)"). That is the first in-game check.
- That detection still works on gRPC frames. They are not pixel-identical to
  screencap frames, and the gray image changes a lot (section "Frame parity").

## Verified Emulator Facts (2026-12-13)

Emulator 37.3.10, saturn, throwaway AVD cloned from the live AVD's config
(`-port 5582 -grpc 8582 -grpc-use-token`), grpcio 1.86.0 with protobuf 7.37.0,
stubs generated from `$ANDROID_SDK/emulator/lib/emulator_controller.proto`.
Scripts and frames: `~/tmp/grpc-review/` on saturn. The game was not installed
on the throwaway AVD, so nothing here says how the game reacts.

### Launch, auth and discovery

| Fact | Evidence |
|---|---|
| The live emulator runs no gRPC server | started 2026-12-02 without `-grpc`; its log has no "Started GRPC server" line (a launch with `-grpc` prints one) |
| `-grpc <port>` alone listens on every interface without auth | log: "Started GRPC server at [::]:8580, security: Insecure, auth: none" |
| `-grpc <port> -grpc-use-token` binds loopback only | log: "Token/JWT auth requested without tls, restricting access to localhost." and "Started GRPC server at 127.0.0.1:8582, security: Local, auth: +token"; `lsof` shows `127.0.0.1:8582` |
| The token is a random 88-character value made at every launch | discovery file key `grpc.token`; it is not `~/.emulator_console_auth_token` (16 characters, different value) |
| Calls need the header `authorization: Bearer <token>` | no token and a wrong token both return `UNAUTHENTICATED` |
| Discovery file: `~/Library/Caches/TemporaryItems/avd/running/pid_<pid>.ini`, mode 0600 | keys `port.serial`, `port.adb`, `avd.name`, `grpc.port`, `grpc.token`, `cmdline`; removed when the emulator exits (the help text names it `pid_%d_info.ini`, the log and the directory say `pid_<pid>.ini`) |
| The discovery file of a long-running emulator can disappear | the live emulator (up since 2026-12-02) has none left; the directory was recreated by the bench run. Inference: macOS clears `TemporaryItems` |
| `getStatus` cannot identify the serial | `hardwareConfig` has `avd.name` and `hw.lcd.*` but no console port; `platformConfig` is empty; `booted` and `heartbeat` (about +1 per second) work |

Other platforms keep the discovery directory elsewhere
(`emulator -help-grpc-use-token` prints the path); only macOS was checked.

### Screenshots

- A 900 x 1600 RGB888 frame is 4,320,000 bytes. grpcio's default receive
  limit is 4 MB, so the call fails with `RESOURCE_EXHAUSTED` unless the
  channel sets `grpc.max_receive_message_length`.
- Size and rotation are in `image.format` (`width`, `height`,
  `rotation = PORTRAIT`). The deprecated `image.width` / `image.height` are 0.
- Rows are top-down. The proto comment says "bottom up"; the measured frame
  matches screencap unflipped.
- `seq` is 0 for single screenshots. `timestampUs` is the time of the call
  (0.5 to 2 ms after the client started it, on a still screen), so it does not
  show when the guest drew the frame.
- Proto: `FAILED_PRECONDITION` when the guest has not posted a frame yet; a
  0 x 0 image when the display is not visible.

### Frame parity

- Color, gRPC frame against `screencap -p` of the same still launcher screen:
  66.6 % of pixels identical, 31.2 % differ by 1 level, 2.2 % by more, 0.07 %
  by 17 or more (sharp edges of the wallpaper), largest difference 62. Game
  screens are not measured.
- Gray is the larger change. Today a gray frame is the screencap PNG decoded
  with `IMREAD_GRAYSCALE`. That PNG is RGBA with an `sRGB` chunk, and libpng
  then converts in linear light. `cvtColor(BGR2GRAY)` on the same pixels
  differs on 80 % of the pixels by up to 32 levels (real mine frame,
  `temp/game_scr.png`; OpenCV 5.1.0).
- A PNG written by OpenCV has no `sRGB` chunk. Its `IMREAD_GRAYSCALE` decode is
  within 1 level of `cvtColor` (51.7 % of pixels differ by 1). So the file of a
  gRPC frame would decode to a third gray variant.
- A linear-light conversion with 8-bit tables (gamma 2.2, weights 0.299 /
  0.587 / 0.114) reproduces today's gray exactly on 98.5 % of the pixels and
  is off by up to 13 on the rest. An exact reproduction was not found.
- The templates are mixed (`images/`, 625 PNG files): 327 are stored gray,
  195 are RGB without gamma information (plain conversion on load), 99 are
  RGBA with an `sRGB` chunk (linear-light on load, like today's frames) and 4
  are RGBA without one.

### Input

- `sendTouch` is marked deprecated in the proto in favor of
  `streamInputEvent`. Both work on 37.3.10.
- Both return `OK` once the event is scheduled on the emulator's main loop,
  not when the guest received it.
- Touches arrive as a hardware multi-touch device with one pool of 10 slots
  shared by every client. `pressure = 0` lifts and frees the slot. A contact
  that is never lifted expires after 120 s, but only when the next touch event
  arrives.
- One `streamInputEvent` stream per press (down, 120 ms, up) took 178 ms, so
  about 58 ms of stream setup. Two unary `sendTouch` calls take 0.6 ms.
- After a gRPC touch-down, `adb shell input motionevent UP` ended the gesture
  on screen (pointer overlay: 1 pointer, then 0). Whether the app sees UP or
  CANCEL was not determined, and the emulator's slot still needs its gRPC lift.
- The live AVD uses gesture navigation (`settings get secure navigation_mode`
  = 2). The proto warns that SystemUI can take over touches that start within
  about 30 dp (60 px here) of the left or right edge or on the bottom bar. The
  bot touches both areas: the Freebies strip scroll at x 5 to 25 and the
  bottom bar from y 1470.

## Scope

1. Capture: a third value `grpc` for the existing setting
   `SCREENSHOT_CAPTURE_METHOD` (`exec_out` | `pull` today).
2. Input: a new setting `INPUT_METHOD` = `adb` (default) | `grpc`. The two
   settings are independent.
3. A shared client module `core/emu_grpc.py`: endpoint discovery, channel,
   stubs, health check and the frame/touch helpers.

Stays on adb: the device connection and its checks (`ensure_connected`,
`get_active_device`), focus checks (`dumpsys window`), starting the game, and
`keyevent` (Back in `features/overlay_guard.py`; one call site, not time
critical).

Out of scope: `streamScreenshot` (push frames), lower-resolution frames (ROIs,
coordinates and templates are 900 x 1600; frames are already cheap), real
devices, scrcpy, and other emulators (`features/emulator_restart.py` starts
BlueStacks, which has no such API).

## Design

### Client (`core/emu_grpc.py`)

- Lazy import. If the packages are missing, the gRPC methods report
  "unavailable" and adb is used. Without the option enabled nothing is
  imported, so Windows and real-device users need no new package.
- Two packages, not one: `grpcio` and `protobuf` (the generated stubs import
  `google.protobuf`).
- Stubs come from `emulator_controller.proto`. Commit the generated
  `*_pb2*.py` under `core/vendor/` so no build step is needed. Record the
  emulator version (37.3.10) and the protobuf version that generated them:
  generated code refuses to load on an older protobuf runtime, so generate
  with the oldest version to be supported.
- Endpoint and token come from the discovery file, not from a setting: take
  the pinned `DEVICE` (`emulator-5554` -> 5554), find the file whose
  `port.serial` matches, and read `grpc.port` and `grpc.token`. This is also
  the device binding. A device that is not an `emulator-<port>` serial has no
  gRPC.
- Because the discovery file can disappear, the launcher keeps a copy
  (section "Emulator launch"). Setting `EMULATOR_GRPC_DISCOVERY_FILE` names
  that copy; empty means "search the emulator's discovery directory". A stale
  copy is harmless: the token of an earlier launch fails with
  `UNAUTHENTICATED`.
- The token never goes into `config/*.json`, the dashboard, logs or flight
  recorder bundles.
- Loopback only: refuse any address other than `127.0.0.1`, because the token
  travels unencrypted.
- Health check before first use and after an error: `getStatus` with the
  token succeeds, `booted` is true and `avd.name` equals the discovery file's.
  A failed check disables gRPC for the process and logs it, like the exec-out
  to pull switch.
- One channel per process (channels are thread-safe) with
  `grpc.max_receive_message_length` of 16 MB and a deadline on every call
  (about 2 s for a frame, 1 s for a touch), so a hung emulator cannot block a
  worker that holds a slot lock or the input gate.
- `OBELISK_NO_DEVICE=1` must block gRPC calls exactly like `adb()` does, before
  a channel is created, so tests can never touch an emulator. The replay seams
  (`set_frame_source`, `set_input_sink`) stay ahead of the backend choice.
- The bot keeps forking `adb` for the calls that stay on adb. grpcio then
  logs "FD from fork parent still in poll list"; the bench saw no other
  effect.

### Capture (`core/screen_cache.capture_screen`)

- `method == "grpc"`: `getScreenshot(ImageFormat(format=RGB888))`, reshape to
  HxWx3 (rows top-down), convert RGB to BGR.
- Validation: `format.width` and `format.height` are non-zero, the byte count
  is width x height x 3, the rotation is PORTRAIT and the size equals the
  size of the bot's coordinates (900 x 1600 on saturn). `FAILED_PRECONDITION`
  and a 0 x 0 image are failed attempts.
- The PNG file stays, and so does its encode cost. The slot file is the
  cache: its mtime is the frame's age and its identity keys the decoded
  cache, and other workers read frames through it. The flight recorder keeps
  PNG bytes (ring of 24 MB and 120 frames; a raw frame is 4.3 MB) and the
  dashboard serves them. This holds for the quiet slots too: `QUIET_SLOTS`
  only suppresses log lines. Measured encode of a mine frame with OpenCV:

  | PNG compression | Encode | Size |
  |---|---|---|
  | OpenCV default | 15 ms | 661 KB |
  | level 1 | 29 ms | 245 KB |
  | level 3 | 29 ms | 224 KB |
  | level 6 | 46 ms | 177 KB |

  Screencap's own PNG is about 170 to 190 KB. At 661 KB the recorder ring
  holds about 36 frames instead of 120, so the level is a trade between
  capture time and recorder coverage. Decide it in step 1.
- One gray definition per process. Under gRPC, gray is one function of the
  color frame, used both at capture and in `_decode`. Otherwise a cached read
  that falls out of the decoded cache (LRU of 12) would decode the file to a
  different gray than the capture returned. Seed both the color and the gray
  image at capture.
- Which gray function is an open decision (rollout step 0): plain
  `cvtColor`, or an imitation of today's linear-light conversion.
- Keep atomic publication, the device check after capture and the
  `flight_recorder` / `stuck_guard` notes.
- Stale frames: `screencap` asks the guest for a new composition, so a frozen
  guest makes it fail. gRPC returns the host's last frame with a current
  timestamp. To keep the rule "no old image after a failed capture", check
  `getStatus().heartbeat` every few seconds while gRPC capture is in use: a
  heartbeat that stops advancing switches the process to `exec_out`, which
  then fails loudly. `stuck_guard` stays the second line.
- Failure: one gRPC error logs, switches this process to `exec_out` (same
  pattern as `_exec_out_disabled`) and retries with a full adb capture. It
  never returns an old frame.

### Input (`core/tapper.py`)

- adb is called in five places, not one: `send_input` (line 98: `swipe` from
  `tap`, `core/scroll.py` and the drag in `features/workflows.py`, and
  `keyevent` from the overlay guard), `path` (199 and 205, one shell script of
  DOWN / MOVE / sleep / UP), `passive_tap` (230, which does not go through
  `send_input`), `hold_until` (262) and `_lift` (296). Put the backend below
  all of them as three primitives (down, move, up) plus "press for n ms", so
  the gate, the waiter count and the callers stay as they are.
- Use unary `sendTouch` behind one helper. It is deprecated but 100 times
  cheaper than a stream per press; a single long-lived `streamInputEvent`
  stream is the later replacement and stays local to that helper.
- Press: touch down, then after `hold_ms` touch up, with `identifier = 0`.
  The bot's timing model (phase timing, `_last_active_input_ts`) expects the
  call to return after the press, so keep it blocking for the hold. A later
  non-blocking variant is a separate decision.
- The lift goes in a `finally`. A finger left down stays down until a lift or
  until the next touch after 120 s. At start-up, and when the process switches
  to adb, send a gRPC lift for identifier 0 and an adb `motionevent UP`.
  `TRANSMUTE_HOLD_MAX_S` is 20 s, so the expiry does not cut a hold short.
- Swipe (scroll, drag, `path`): send interpolated moves over the duration.
  The game scrolls only on a drag (press, move, release at the destination)
  and ignores short flicks, and the presets in `core/scroll.py` were tuned on
  the events `input swipe` produces. Check the distance of every preset.
- `OK` means scheduled. It confirms a press no more than a successful adb
  call does: counters and results keep depending on the screen.
- Failure is not retried. A press whose call failed or timed out may have
  landed, so it reports failure (as an adb error does today) and is never
  sent again over adb: a second press could buy twice. Later presses use adb
  for the rest of the process, and the switch is logged.
- Keep the input gate, `flight_recorder.note_input`, the leave-mine hook and
  `_input_sink` (tests) exactly as they are.

### Emulator launch (infra `obelisk-bot`)

- `start_emulator` adds `-grpc 8554 -grpc-use-token`. Never `-grpc` alone.
- After the start it copies the discovery file to
  `~/.local/state/obelisk-bot/emulator-grpc.ini` (mode 0600) and removes that
  copy in `stop_emulator`. Without the copy the token can be lost while the
  emulator still runs, and only an emulator restart brings a new one.
- This needs one `restart-all`, which has never been run live: coordinate it
  with the automator, and follow the save rule (send the game to the
  background first).
- The scrcpy viewers (`obelisk-screen`, `saturn-scrcpy`) are unaffected.

## Settings

All three are System tier and need a restart (not in `LIVE_KEYS`).

| Key | Default | Notes |
|---|---|---|
| `SCREENSHOT_CAPTURE_METHOD` | `exec_out` | new choice `grpc` |
| `INPUT_METHOD` | `adb` | `adb` or `grpc` |
| `EMULATOR_GRPC_DISCOVERY_FILE` | empty | path of the launcher's copy; empty searches the emulator's discovery directory |

New settings need defaults, validation, the WebUI and persistence together
(AGENTS.md). `SCREENSHOT_CAPTURE_METHOD` is not in `config/registry.py`; its
places are `config/settings.py`, `config/validation.py` (the `choice`),
`config/user_overrides.py`, `web/config_api.py` and the help text in
`web/static/js/dashboard-settings.js`.

## Timing That Assumes adb

Each of these was fitted to adb costs and needs a new value or a check before
its feature runs on gRPC:

| Where | Value today | Affected by |
|---|---|---|
| `TRANSMUTE_HOLD_PHASE_LATENCY_MS` (`features/transmute_hold.py`, `features/hold_phase.py`) | 235 ms from the tap call to the landing | input |
| `features/event_collect.py` `CAPTURE_S` | 0.22 s per capture | capture |
| `features/catcher.py` aim-ahead | screencap ~180 ms, tap ~50 ms | capture and input |
| Loops paced only by the capture time | a capture takes ~0.2 s today | capture: check that each worker has its own interval; otherwise detection runs several times as often on the Mac that also runs the emulator |

## Rollout

0. Offline, before any code and without the emulator: replay recorded frames
   (`tests/data`, flight recorder bundles) through today's gray and through
   `cvtColor` gray, and compare template scores, digit reads and detector
   results. This decides the gray function. If the scores do not hold, the
   choices are the linear-light imitation (98.5 % exact) or new thresholds.
1. Client and capture behind the setting, with tests (mocked stub; a test
   that `OBELISK_NO_DEVICE` blocks the channel). Choose the PNG level.
2. Emulator relaunch with `-grpc 8554 -grpc-use-token` (automator).
   - Parity pair from the real game: one gRPC frame and one `screencap -p` of
     the same still screen (a menu), color and gray, with the differences
     recorded here.
   - Capture-only trial for an hour: compare detection logs and frame ages
     with adb, and watch the bot's CPU share and the recorder's "ring full"
     line.
3. Input backend. In-game checks, each after a fresh screenshot confirms the
   screen: tap, hold (`hold_until`), `path`, scroll distance per preset, the
   Freebies strip scroll at the left edge, and the bottom bar. Then a
   phase-timing trial (`TRANSMUTE_HOLD_HAND_TIMING`): latency and period need
   re-fitting.
4. Rollback at every step: set the methods back to `exec_out` / `adb` and
   restart the bot. The emulator flags are harmless when unused: the port is
   loopback only and needs the token.

## Risks

- Game-side touch acceptance (unverified).
- Detection on gRPC frames: gray changes by up to 32 levels unless it is
  imitated, and color is not bit-identical.
- A frozen guest yields an old frame that looks fresh (heartbeat check above).
- Phase-timing and aim-ahead constants were fitted to adb latency and must be
  re-measured.
- A failed gRPC press cannot be retried safely.
- Losing the token while the emulator runs (launcher copy above).
- New dependencies (`grpcio`, ~10 MB wheel, and `protobuf`) on saturn only.
  They need owner agreement per AGENTS.md ("avoid additional dependencies").
- The emulator gRPC API is versioned with the emulator, and `sendTouch` is
  already deprecated. Pin the version and re-check after emulator updates.

## Open Decisions

- Owner: the two new packages on saturn.
- Owner and automator: when to run the one emulator restart.
- After step 0: the gray function, and with it whether thresholds or
  templates change.
- After step 1: the PNG compression level (capture time against recorder
  coverage).
