# Pulse + clicks: manual mine clicks after each auto landing (design, owner 2026-12-20)

Status: built and merged (PR #127), live since 2026-12-20 with
`TRANSMUTE_HOLD_CLICKS` 4 from floor 77. Trial run the same day on floor 84;
results in "Trial results (2026-12-20, floor 84)". Implementation notes and
deviations are at the end. Measured 2026-12-28: on floor 84 the clicks delay the
refill past the Transmuter pulse, so most pulses mark nothing
([TRANSMUTE_STATS.md](TRANSMUTE_STATS.md)).

With `TRANSMUTE_HOLD_PULSE_TIMING` react (live since 2026-12-29 on floors 73+) the clicks are not
a fixed burst: the first takes effect just after Plenty's landing, and they end with the set. The
delay, window, reserve and gate keys below are then not read. `TRANSMUTE_HOLD_CLICKS` (or the combo
row's clicks) then only switches: 0 means no clicks, any number above 0 means clicks until the set is dead
([TRANSMUTE_REACT_PLAN.md](TRANSMUTE_REACT_PLAN.md)).

## Problem and requirement

On deep floors (World 3, 73+) a rock set no longer dies in one bomb round, so a
floor takes several auto-fire ticks per set and clears slowly.

Owner requirement: keep the marking that pays. The auto-fire bomb (Plenty or
any `autofire.HOLD_SLOTS` substitute) stays on auto. The Transmuter keeps its
phase-timed pulse (`TRANSMUTE_HOLD_PULSE_TIMING=phase`, landing
`TRANSMUTE_HOLD_PULSE_OFFSET_MS` = -40 ms before the auto landing). New: after
each auto landing, send **n rapid manual mine presses** of minimum duration and
minimum gap. They must go out on time and stop before the set respawns.

Owner hypothesis: too many presses are harmless as long as they stop before the
respawn. The trial tests this (arm `C8X` and the phase-shift risk below).

## Known facts this builds on

- The auto bomb lands on the timer bar's reset (`features/hold_phase.py`). The
  period is 1250 ms / `GAME_SPEED`: 516 ms at the live 2.42. One frame
  predicts the next landing to p95 18 ms (DEVELOPMENT_NOTES "Auto-fire timer
  bar").
- The set comes back about 0.45-0.48 s after a clear at a 0.58-0.60 s period
  (about 0.78 of a period). Scaled to 516 ms, that is about 400 ms. Not yet
  measured at 2.42: the trial measures it.
- The Transmuter pulse tap goes out at landing - 40 - latency (70 ms live), so
  the next tap is at about L + 516 - 110 = **L + 406 ms**.
- Over gRPC a press registers 98 % at 20.5 ms and 100 % at 25 ms gaps
  (DEVELOPMENT_NOTES "Touch timing is per frame"). Live `TAP_HOLD_MS` and
  `INPUT_MIN_GAP_MS` are 30 ms each. One press then costs about 60 ms. The
  burst must also leave the next pulse step time to capture and check its
  frame (frame capture + `PULSE_RECAPTURE_S` 150 ms before the next tap), so
  at 516 ms the usable window is about L+40 to L+250: **3-4 presses**. Over adb a press is 100 ms plus a
  ~200 ms call, so **clicks are gRPC-only**.
- One press at the mine point `mine_holds.HOLDS[0]` (430, 810) reaches the
  whole field (the range buff, owner 2026-12-11).
- Owner 2026-12-11: clicks land before bombs, so a click kill **before** the
  marks loses the bomb effects. Unknown, and the main question here: does a
  click kill **after** the marks keep them? (Plenty ore, Transmuter bars.)

## The phase-shift risk (why "too many" may not be harmless)

Today the ideal deep cycle is: the Transmuter marks at L-40, the auto bomb
lands at L, and when the set dies on a landing the refill comes at about
L+400. That is before the next Transmuter (L+476) and the next auto (L+516),
so every new set is marked before it can die.

If clicks kill the set **between** landings, say at L+150, the refill comes at
about L+550. That is after both the next Transmuter and the next auto landing:
both hit an empty field, and the new set stays unmarked until L+992. During
that tick the clicks in the window (L+556..L+876) hit an unmarked set. If they
kill it, its effects are lost and the timing slips again.

So the good regime is clicks that **soften** the set, so that a bomb landing
makes the kill: deaths stay on landings, and the refill stays in phase. A
burst that kills on its own between landings can cost marks and ticks. The
trial must tell these apart: the fraction of clears that fall on a landing,
and marks on the last frame before each clear.

The `marks` gate (below) protects against this: click only while the frame
shows the current set carrying Transmuter marks.

## Protocol

A new option of the `pulse` variant, active only when all of these hold:

- `TRANSMUTE_HOLD_CLICKS` > 0;
- the read floor is >= `TRANSMUTE_HOLD_CLICKS_MIN_FLOOR`;
- the floor band resolves to `pulse` with `TRANSMUTE_HOLD_PULSE_TIMING=phase`;
- `tapper.input_method() == "grpc"`;
- the phase pulse just tapped the Transmuter on its clock (a `pulse` event,
  not a fallback or a skip).

Per pulse tick, after the Transmuter tap returned "tapped" with the planned
landing `L` (`_pulse_phase` in `features/transmute_hold.py`):

1. **Window.** `start = L + CLICKS_DELAY_MS`;
   `end = min(L + CLICKS_WINDOW_MS, next_transmuter_tap - reserve)`, with
   `reserve = max(INPUT_MIN_GAP_MS, frame capture + PULSE_RECAPTURE_S)`: the
   same lead the pulse step's own wait keeps for its next capture (coordinator
   review: clamping only to the input gap left ~45 ms for that capture and
   checks, so a long burst could push the Transmuter to the following tick).
   The next Transmuter tap is `L + ticks*period + offset - latency - pulse_late`,
   the same formula as the step's return value. The clamp keeps the Transmuter
   timing untouched in every arm, including the overrun arm.
2. **Wait** to `start` with `_pulse_wait`. It ends early on the stop event, the
   owner's pause, the action lock or a waiting workflow, and then the burst is
   skipped.
3. **Gate (optional, `CLICKS_GATE=marks`).** Capture one fresh frame (gRPC,
   about 7 ms) and click only if `transmute_marks.count_icons` reads the set
   as marked (`icons_marked`). Otherwise skip the burst. Record the label
   count either way.
4. **Presses.** Repeat while fewer than `CLICKS` presses were sent and
   `now + press <= end`: `io["ptap"](430, 810, ts, press_ms)`, with press_ms
   `CLICKS_PRESS_MS` (0 = `TAP_HOLD_MS`). The tapper's own pacing provides the
   gap (`INPUT_MIN_GAP_MS`). Before each press, stop if `busy()` or
   `tapper.input_wanted()`: star taps interleave and are never suppressed
   (owner 2026-12-15). A `"skipped"` result (an active input went out) ends
   the burst.
5. **Optional early stop (`CLICKS_STOP=cleared`, stage 2).** Between presses,
   capture a frame and stop when `hold_phase.field_state` reads `cleared`.
   `field_state` is calibrated on Stone only, so this stays off until the
   trial's frames calibrate it per zone.
6. **Return** the usual wait for the next pulse step, from the same planned
   next landing (not from the burst's end).

Safety (the "precaution shot" rule): the pulse's verified frame authorises
inputs for `GATE_VALID_S`. Any press that would start later than
`arrived + GATE_VALID_S` is not sent (the window normally ends near L+250, and
the frame arrives about 0.2-0.4 s before L, so a few late presses may drop;
the trace counts them). The presses are passive inputs, never take the action
lock, and never touch a `tapper.LEAVE_MINE_BOXES` point.

Counters and trace: `host.clicks_sent`, `clicks_skipped`, `click_bursts`,
`click_gate_off`. Trace event `clicks` (with `OBELISK_PHASE_TRACE`) carries
`landing`, `start`, `end`, the per-press `[t_down, result]` list, `gate`,
`labels` and `reason` (why it stopped). The 5-minute summary adds
"clicks N in M bursts (avg k/tick, s skipped)".

Status tag: `pulse@phase-40+c{n}d{delay}w{window}{g|x}` (for example
`pulse@phase-40+c5d40w360`), so `tools/resource_rates.py --by strategy` splits
the trial arms without new plumbing.

### Settings

How many clicks go out and from which floor comes from the Bombs & drones
card. The settings `TRANSMUTE_HOLD_CLICKS` and `TRANSMUTE_HOLD_CLICKS_MIN_FLOOR`
that the trials below name were removed on 2026-12-30 (PR 5 of
docs/COMBO_ROWS_PLAN.md): one card setting
(`strategy.combo_defaults`, 4 from floor 43 by default) that a row may override
with its own `extra` (owner 2026-12-28, docs/COMBO_ROWS_PLAN.md sections 3
and 5). The keys below still shape every press.

All live keys (`LIVE_KEYS`, read with `getattr(s, KEY)` at call time), in the
`transmute_hold` group, with WebUI fields through the registry:

| Key | Default | Meaning |
|---|---|---|
| `TRANSMUTE_HOLD_CLICKS` | 0 (off) | presses per auto tick (0-12) |
| `TRANSMUTE_HOLD_CLICKS_MIN_FLOOR` | 73 | lowest floor that clicks |
| `TRANSMUTE_HOLD_CLICKS_DELAY_MS` | 40 | first press start after the predicted auto landing (0-400) |
| `TRANSMUTE_HOLD_CLICKS_WINDOW_MS` | 360 | the last press ends by landing + this (40-1000; clamped to the next Transmuter tap) |
| `TRANSMUTE_HOLD_CLICKS_PRESS_MS` | 0 | press duration (0 = `TAP_HOLD_MS`; tapper minimum applies) |
| `TRANSMUTE_HOLD_CLICKS_GATE` | `off` | `off` or `marks` (click only on a marked set) |
| `TRANSMUTE_HOLD_CLICKS_GAP_MS` | 0 | gap before each click (0 = `INPUT_MIN_GAP_MS`); passed to `tapper.passive_tap(gap_ms=)` for that touch only |
| `TRANSMUTE_HOLD_CLICKS_RESERVE_MS` | 0 | lead left before the next Transmuter tap (0 = frame capture + `PULSE_RECAPTURE_S` 150 ms) |
| `TRANSMUTE_HOLD_CLICKS_STYLE` | `taps` | `taps`, or `hold` (one press held from the first press time to the window end) |

## Trial (testing mechanism)

Questions:

- **Q1 speed:** how much do n presses per tick raise kills and clears per
  minute on a deep floor?
- **Q2 marking:** do click kills keep the marks (bars and ore per kill), and
  how does the per-tick timing of marks against deaths change?
- **Q3 harm:** do overrun presses or a high n shift the clear phase and lose
  marks?

### Arms

Each arm runs 4 minutes on one held floor with the same auto bomb and drone
suit. Sessions stay under 15 minutes (owner: data-collection holds are
pre-authorised through the automator, < 15 min each).

| Arm | CLICKS | DELAY | WINDOW | GATE | Purpose |
|---|---|---|---|---|---|
| B0 | 0 | - | - | - | baseline (pulse only) |
| C2 | 2 | 40 | 360 | off | light softening |
| C5 | 5 | 40 | 360 | off | fill the window (the clamp allows ~3-4 at 516 ms) |
| C5L | 5 | 150 | 360 | off | later start (delayed kills settle first) |
| C5G | 5 | 40 | 360 | marks | gated |
| C8X | 8 | 40 | 1000 | off | no window limit, only the clamp (harm check; the refill at ~L+400 is past the clamp, so a true overrun would need the Transmuter to move) |

- Session S1: B0, C2, C5 (12 min).
- Session S2: B0, C5L, C5G (12 min).
- Session S3: B0, C8X, B0 (12 min).

Run each set on a deep W3 floor (the current farm floor, 76-78). Repeat S1 on
a floor that clears in one tick (W2, for example 59) as a control: there the
clicks should add no speed, and any lost marks show the cost directly. The
tool's `CONTROL` set (B0lo, C2lo, C5lo) is S1 with
`TRANSMUTE_HOLD_CLICKS_MIN_FLOOR` 0, because the default minimum of 73 would
switch the clicks off there. Every arm sets all five click keys, and the run
restores the saved values. Owner 2026-12-20: clicks after the marks keep the
bomb effects (confirmed in game), so Q2 is answered. The trial now measures
speed (Q1) and the phase-shift harm (Q3).

### Data per arm

1. **Resources:** `temp/resource_panel.csv` rise per minute (bars and ore),
   split by the status tag (`resource_rates.py` functions), plus the ratio
   bars/ore. If click kills keep the marks, bars and ore rise together; if
   they lose them, ore rises and bars per kill fall.
2. **Kills:** XP per minute from `temp/metrics.csv` (`xp_rates.py`
   functions; about one reading a minute, so 4 readings per arm) as a kill
   proxy (no Exp bomb in the slot during the trial).
3. **Frames (optional `--grab`, read-only gRPC `getScreenshot`, as in
   `~/scratch/pulse-trial/grab.py`):** per frame, the monotonic stamp, the
   bar fill (`hold_phase.read_fill`), the field dark share and
   `transmute_marks.count_icons`. Half-size field crops are kept only for the
   3 frames before and 2 after each detected clear, plus 1 frame in 50. From
   these:
   - clears per minute and **ticks per set** (from the set's return to its
     clear);
   - **clear phase:** each clear's time against the nearest bar reset
     (landing). The share within 0-40 ms of a landing counts as "bomb kills";
     the rest as "between landings";
   - **marked at death:** labels on the last frame before each clear;
   - **refill delay** at the live game speed (clear to return).
   A clear is a rise of the dark share. Because `field_state` thresholds are
   Stone-only, the tool picks its threshold from each session's dark-share
   histogram (Otsu) and writes grid images (`pergrid.py` style) for a manual
   check.
4. **Trace:** the `pulse` and `clicks` events (`OBELISK_PHASE_TRACE`):
   presses sent per tick, skips and their reasons, how late the Transmuter
   was, and the press times against the landings.

### Tool: `tools/click_trial.py`

- `run --arms S1 --minutes 4 --out DIR [--grab] [--base-url http://127.0.0.1:PORT]`:
  1. Reads the current values of the arm keys and saves them to
     `DIR/restore.json`.
  2. For each arm, patches the keys through `POST /api/config/settings/patch`
     (never the full-replace POST). Writes `DIR/arms.jsonl` (arm, keys,
     wall-clock and monotonic start and end, the floor and auto bomb read at
     start and end).
  3. Optionally runs the frame grabber in a thread.
  4. Restores `restore.json` at the end, on SIGINT and on any exception
     (`try/finally` plus a signal handler).
  5. Refuses to start unless the arm keys exist in the settings response.
  6. Never sends input.
- `analyze DIR [--panel temp/resource_panel.csv] [--metrics temp/metrics.csv] [--trace PATH]`:
  1. Cuts every source by the arm windows, dropping the first 30 s of each
     arm (settling).
  2. Drops samples whose floor or slot bomb differs from the arm's start.
  3. Prints one markdown table per arm: kills/min, ore/min and bars/min per
     resource, bars/ore, clears/min, ticks per set, % clears on a landing,
     % marked at death, presses/tick sent, skips by reason, refill delay.
  4. Writes `DIR/report.md` and the grid images.
- Arm sets are named in the tool (S1, S2, S3, CONTROL); `--arms-file` takes a
  JSON list for new sweeps.

The trial runs on saturn beside the live bot. Coordinate it with the
automator session, which holds the floor, keeps the auto bomb fixed, and turns
`OBELISK_PHASE_TRACE` on for the bot. Not part of the implementation task.

## Trial results (2026-12-20, floor 84)

Setup: floor 84 (World 3, "Damage -85%"), held by the automator
(`DEEP_HOLD_FLOOR` 84, `TRANSMUTE_HOLD_FORCE` hold_floor so Plenty stays on
auto-fire, vein_spend, Exp-buff auto-fire and star_park off). Phase pulse
-40 ms, `GAME_SPEED` 2.42 (period 516 ms), gRPC input with 30 ms presses and
gaps. Each arm ran 4 min; the first 30 s were dropped. Data:
`~/scratch/click-trial/{S1c,S2c,S3c}` on saturn (`report.md`, `frames.jsonl`)
and `trace.jsonl`.

| Arm | Presses per tick sent | Sets/min (refills) | Median set | Refill after landing |
|---|---|---|---|---|
| B0 (4 runs) | 0 | 9.4 / 10.6 / 10.9 / 11.4 (mean 10.6) | 5.7-6.4 s | 356-481 ms |
| C2 | 1.9 | 13.1 | 4.3 s | 442 ms |
| C5 | 2.4 | 13.4 | 4.6 s | 340 ms |
| C5L (delay 150) | 2.9 | 14.6 | 4.2 s | 334 ms |
| C5G (marks gate) | 2.8 (26 % of ticks skipped as unmarked) | 15.1 | 4.1 s | 324 ms |
| C8X (window 1000, only the clamp) | 4.8 | **17.7** | 3.4 s | 339 ms |

- **Speed follows the presses actually sent per tick**, about +1.5 sets/min
  per press per tick. C8X gives about +65 % over no clicks.
- With `n` 5, the 360 ms window and the frame-age limit (`GATE_VALID_S`,
  "frame expired") cap the presses at 2-3 per tick. C8X reaches 4.8 because
  on ticks the pulse skips, the clamp to the next Transmuter tap leaves a
  longer window.
- **No phase-shift harm seen.** With clicks, refills land a median 324-442
  ms after an auto landing, before the next Transmuter (about 476 ms). So a
  new set is marked by the Transmuter and Plenty before the next burst can
  hit it. Without clicks the median is 356-481 ms (some refills land after
  that Transmuter), so clicks move the refill earlier, not later. The refill
  time is the first frame closer to the new state than to the old one.
- **Marks on click kills:** owner 2026-12-20 confirmed that clicks after the
  marks keep the bomb effects. The resource panel's rise/min was too noisy
  over 4-min arms to measure yield per set (rows rotate: the rise is many
  times the net).
- **Deep-floor field facts:** the ores die one by one. The big vein rocks (in
  purple swirls) last longest, and the field refills when the set is gone, so
  the Stone-calibrated dark-share "clear" does not apply here. Each click hit
  flickers the whole field for one frame (frame-to-frame grid diff of about
  8), so refills are detected from the persistent change instead:
  `refill_metrics`, 0.1 s bins, mean of 3 bins after vs 3 before, threshold
  8. Thresholds 6-10 gave the same counts; peaks were checked on crops.
- **Lost sessions:**
  - The first S1 was ruined by a star park (floor 55/59 from 15:24:57 to
    15:30:40).
  - The first S2 had no per-frame grid. Its trace is still valid (presses
    per tick: C5L 0.9, C5G 1.5).
  - The S1/S3 re-runs from a worktree grabbed the wrong device
    (`127.0.0.1:16384`). `run --grab` now checks the device first; pass
    `--device emulator-5554`.

Recommendation (not applied): `TRANSMUTE_HOLD_CLICKS` 8 and
`TRANSMUTE_HOLD_CLICKS_WINDOW_MS` 1000. This is the C8X arm: the clamp to
the next Transmuter tap is the only limit.

## Fast clicks and hold (owner 2026-12-20, after the trial)

Owner: "Why are the clicks that slow? These should be as fast as possible.
A longer window than the bomb phase doesn't seem to help (because we fire
again then). Also compare fast clicks with hold."

Why trial 1 was slow:
- **Per press:** live `TAP_HOLD_MS` 30 plus `INPUT_MIN_GAP_MS` 30 is about
  60 ms per press. gRPC registers 98 % at 20.5 ms presses and 100 % at
  25 ms gaps ("Touch timing is per frame").
- **Window end:** the burst stopped `frame capture + 150 ms` before the next
  Transmuter tap, at about L+250 of a 516 ms tick. The next pulse step
  actually needs a gRPC capture (~7 ms) plus `read()` and the bar read
  (~10 ms, measured on a test frame).
- **Frame age:** presses were dropped once the pulse frame aged past
  `GATE_VALID_S` ("frame expired": 119-182 per arm).

Changes (branch `feat/fast-clicks`):
- **Clicks-only press and gap:** `CLICKS_PRESS_MS` / `CLICKS_GAP_MS`. The
  gap goes through `tapper.passive_tap(gap_ms=)` and `next_free_at(gap_ms)`
  for the click touches only; every other input keeps `INPUT_MIN_GAP_MS`.
- **`CLICKS_RESERVE_MS`:** the lead before the next Transmuter tap is a
  setting (0 keeps capture + 150 ms).
- **Mid-burst frame refresh:** when the next press would end after the pulse
  frame's `GATE_VALID_S`, the burst takes a fresh frame (`_click_refresh`:
  `io["screen"]` plus `read()`, which must show the mine) and goes on from
  it. A frame off the mine stops the burst ("frame expired"). The trace
  `clicks` event carries `refreshes` and `style`; the summary counts fresh
  frames.
- **CodeRabbit round (PR #129):**
  - The reserve is never below `INPUT_MIN_GAP_MS`: the Transmuter tap waits
    that long after the last click lifts.
  - One refresh per press: a fresh frame that still cannot cover the press,
    or one that does not show the mine, ends the burst. No capture loop.
  - A hold takes one fresh frame first when its frame does not cover the
    whole window, and it never runs past `GATE_VALID_S` from its frame.
- **`CLICKS_STYLE=hold`:** one press at (430, 810), held from the first
  press time to the window end. It holds the input gate for its length, so a
  star tap waits up to one window (~350 ms).
- **Status tag:** appends `p{press}q{gap}r{reserve}` when set, and `h` for
  hold.

Trial arms (`tools/click_trial.py`, sets S4 = B0, F, H, C8X and S5 = H, F, B0):

| Arm | Settings |
|---|---|
| F | `CLICKS` 12, window 1000, press 22, gap 25, reserve 60 (taps up to 60 ms before the next Transmuter tap) |
| H | hold, window 1000, reserve 60 |
| C8X | trial-1 reference (press 30, gap 30, reserve capture + 150) |

### Fast clicks vs hold: trial 2 (2026-12-20 23:00-23:28, floor 84)

Same hold setup as trial 1 (the automator also switched target_farm off). But
`GAME_SPEED` had fallen to 1.58 (the stats export: 2.43 -> 1.7 at 20:10, 1.58
at 22:22), so the auto-fire period was 791 ms, and floor 84 had become easy.
Data: `~/scratch/click-trial/{S4,S5}` and `trace.jsonl` on saturn.

| Arm | Presses per tick | Sets/min (S4 / S5) | Median set | Transmuter pulses/min | Missed Transmuter ticks (S4 / S5) |
|---|---|---|---|---|---|
| B0 | 0 | 41.4 / 42.0 | 1.4 s | 67 / 71 | 3.8 / 2.4 % |
| F (press 22, gap 25, reserve 60) | 10.0 / 9.9 | 38.3 / 38.9 | 1.7 s | 60 / 59 | 13.7 / 16.0 % |
| H (hold, reserve 60) | 1 hold | 40.3 / 40.3 | 1.4 s | 37 / 38 | 41.7 / 45.0 % |
| C8X (trial-1 settings) | 6.9 | 40.9 | 1.4 s | 58 | 5.6 % |

Missed Transmuter ticks: from the trace's `pulse` landings, gaps between
consecutive landings in ticks (791 ms). Over gaps of 1-4 ticks it is
sum(gap - 1) / sum(gap). Longer gaps (1-3 per arm: workflows, pauses) are
left out, which is also why pulses/min stays below the ~76 ticks per minute.

- **Floor 84 no longer needs clicks.** With no clicks, sets die in about
  1.4 s (under 2 ticks), against about 6 s (12 ticks) in trial 1 the same
  afternoon. The cause is not established: the run's upgrades bought that
  day (Upgrade Pickaxe and Workshop targets), buffs, and the game speed all
  changed. No click style beats B0 there (F -7 %, H -3 %, C8X -2 %).
- **The fast taps work as built:** about 10 presses per tick at about 47 ms
  each, one fresh frame per burst, and no "frame expired".
- **A 60 ms reserve is too short.** The next pulse step does not get its
  frame and checks done before the Transmuter tap, so the pulse plans the
  following landing:
  - F misses 14-16 % of the Transmuter ticks;
  - H misses 42-45 %: the hold keeps the input gate until 60 ms before the
    tap;
  - C8X, with the default reserve (capture + 150 ms), misses 5.6 %, against
    2.4-3.8 % with no clicks.
  Keep `TRANSMUTE_HOLD_CLICKS_RESERVE_MS` at 0 (the default) unless a faster next-step
  path is built.
- **Hold vs taps is not settled.** On a floor where the bombs kill a set
  within 2 ticks, neither adds speed, and H's lost Transmuter ticks cost
  marks. Whether the game repeat-mines on a hold needs a floor where sets
  take many ticks.
- **Next step, if the owner wants it:** re-run B0 / C8X / F-with-default-reserve
  / H-with-default-reserve on the deepest floor where a set takes 4+ ticks.

## Stage 2 (after the trial)

- If `marks`-gated clicks win, consider a per-tick adaptive n: keep clicking
  while the frame between presses shows the set alive and marked, and stop on
  clear. This needs per-zone `field_state` calibration from the trial frames.
- If clears between landings lose marks, try a "soften" rule: cap n from the
  measured ticks per set, so the last kill falls on a landing.

## Implementation tasks (for the implementing agent)

1. `features/transmute_hold.py`: add `_click_burst(host, io, ts, arrived, landing, clk, next_tap)`,
   called from `_pulse_phase` after a successful phase tap. Add the counters,
   the trace event, the summary line and the status tag described above. Use
   `io["ptap"]` (testable with the existing fake io), `_pulse_wait` and
   `busy()`. Add an io entry `"wanted"` (default `tapper.input_wanted`), and
   use the existing `io["screen"]` for the gate's fresh frame.
2. `config/settings.py` and `config/registry.py`: add the six keys, list them
   in `LIVE_KEYS`, and add validation (ints in range, the gate enum). The
   WebUI field comes from the registry. Check
   `tests/test_settings_patch_api.py`.
3. Tests in `tests/test_transmute_pulse.py` (or a new
   `tests/test_pulse_clicks.py`), on a simulated bar clock like
   `PulsePhaseTest`:
   - off by default: no extra ptap;
   - n presses after the landing + delay, all ending before the window end;
   - clamped to the next Transmuter tap (C8X sends at most what fits, and the
     next pulse tap's time does not change);
   - adb input method: no clicks;
   - below the min floor: no clicks;
   - `busy` or `input_wanted` mid-burst: the burst stops;
   - a `"skipped"` ptap ends the burst;
   - gate `marks` with an unmarked frame: no presses (use a frame from
     `tests/data`, or a stub `count_icons`);
   - the status tag;
   - a fallback or skipped pulse never clicks.
4. `tools/click_trial.py` (run + analyze), as specified, with
   `tests/test_click_trial.py` for analyze on small synthetic csv, jsonl and
   trace inputs (no device, no network: patch the HTTP call).
5. Docs: the "Implementation" status here, a CHANGELOG entry, a DEVELOPMENT_NOTES
   pointer under "Transmute hold", and the AGENTS.md doc list line.
6. Run the named test files with `tools/run_tests.sh` (`OBELISK_NO_DEVICE=1`).
   No live bot, no taps, no settings patches on the live dashboard.

## Implementation status (2026-12-20)

Built on branch `feat/pulse-clicks`, off by default: commits `a7ad3373`
(feature, settings, tests) and `f0796512` (tool, tests); docs in the same
branch. No PR, merge or deploy. Not yet seen live; the trial has not been run.

- Bot (`features/transmute_hold.py`): `_click_burst` is called from
  `_pulse_phase` only after a phase tap returned `"tapped"`. It waits to
  `landing + CLICKS_DELAY_MS` with `_pulse_wait`, re-checks `blocked()`, pulse
  floor/phase timing and gRPC after the wait, optionally captures one frame
  through `io["screen"]` and skips when `transmute_marks.icons_marked` is
  false, then presses `mine_holds.HOLDS[0]` through `io["ptap"]` until the
  count, the window end, `next_tap - reserve` (see Window), `arrived +
  GATE_VALID_S`, `_stop_evt`, `busy()`, `tapper.input_wanted()` or a
  non-`"tapped"` ptap result. `io` gained `pulse_wait` and `wanted` in
  `_default_io`; tests can stub both. `press_ms` 0 resolves to `TAP_HOLD_MS`
  in `_clicks_press_ms` (the tapper's minimum press still applies). Counters,
  summary suffix, trace event `clicks` and the status tag
  (`pulse@phase-40+c5d40w360x` / `...g` for marks) are in. `clicks_skipped`
  counts skipped burst attempts and each non-`"tapped"` press; `click_bursts`
  counts bursts that sent at least one press. Trace `presses` entries are
  `[monotonic t_down, result]`; `reason` is `count`, `window`, `frame
  expired`, `stop`, `input wanted`, a busy reason, a ptap result, `unmarked`,
  `wait interrupted`, or the post-wait refusal reason.
- Settings: declared only in `config/registry.py` (six keys, defaults/ranges as
  above, gate `off|marks`) and listed in `LIVE_KEYS`. `config/settings.py`
  already installs every `transmute_hold` registry default with
  `_registry.install_defaults(globals(), "transmute_hold")`, so no literal
  constants were added there. No `CLICKS_STOP` key: the optional stage-2
  `cleared` early stop is not built.
- Tool (`tools/click_trial.py`): `run` patches only the four arm keys through
  `/api/config/settings/patch`, saves `restore.json` before the first patch,
  records `arms.jsonl` and restores in `finally` (SIGINT sets the stop event
  and raises `KeyboardInterrupt`; main returns 130 after restoring). Live
  floor and auto-fire bomb come from read-only `GET /api/state`
  (`detect_floor.current`) and `GET /api/arbiter` (`decision.bomb`, floor
  fallback `decision.floor`); if a read fails its field is `null` and that
  arm's samples are not filtered on it. `--arms-file` object entries merge
  over `B0` for omitted keys. `analyze` drops the first 30 s of each arm and
  samples whose floor or auto bomb differs from the arm's start: panel rows by
  `stats["rise_per_min"]` per icon (`bars/min`, `ore/min`, `resource/min`) with
  `bars/ore` = summed bar rate / summed ore rate; kills/min = median
  `xp_rates.rates` XP/min / `ore_map.floor_xp(floor)` (it does not check
  `bombs.exp`; the protocol keeps Exp out of the slot); frames by a per-arm
  Otsu threshold of the dark share (landings from a fill drop > 0.5, clears
  from the upward crossing, bomb kill if the clear frame is 0-40 ms after the
  nearest landing midpoint, ticks/set from landings after the last return up
  to the clear with a fallback of 1, marked at death from `icons_marked` on
  the frame before the clear, refill = clear to the next frame below the
  threshold); trace from `pulse` and `clicks` events in the arm window
  (presses/tick sent, skips by reason excluding `count`). Grid images
  `grid_<n>_<arm>.png` are written only for arms with kept crops. The optional
  `--grab` thread is read-only gRPC (`emu_grpc.get_client(device).screenshot()`),
  keeps half-size field crops (1 in 50, 3 before and 2 after a provisional
  dark-share rise above 0.08), and writes `frames.jsonl` on exit; a grab
  startup failure prints and leaves the trial running.
- Verified: `tools/run_tests.sh tests.test_pulse_clicks` (17 tests),
  `tests.test_click_trial` (10 tests), and the named suite (`test_pulse_clicks`,
  `test_click_trial`, `test_transmute_pulse`, `test_transmute_hold`,
  `test_hold_phase`, `test_suits_pulse`, `test_settings_patch_api`,
  `test_registry`, `test_inverted_hold`, `test_mine_holds`: 382 tests OK, no
  device). Live state, live settings patch, `--grab` against the emulator and
  the trial itself are unverified.
