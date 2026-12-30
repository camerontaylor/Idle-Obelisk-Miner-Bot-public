# Reactive Transmuter pulse: plan

Status: **built and live since 2026-12-29 15:47** on floors 73 and up
(`TRANSMUTE_HOLD_PULSE_TIMING` react, prediction off, taps; results in "Live results").
To go back: set it to `phase`, live, no restart. Agreed with Fable after three rounds
of review; the owner ordered the build on 2026-12-29. Phase 0a is done. Where the "Build contract" at the end is more exact than
the text above it, the contract wins.
Owner authorised a version that uses the emulator's pushed frames (gRPC
`streamScreenshot`) as the detector.

## Goal

Every rock set gets both marks, the Transmuter's (ours) and Plenty's (auto-fire),
and then dies at once. Driven by what the frames show.

Owner's rules (2026-12-29): fire when an ore is lit, has no Transmuter tag and we
have not fired within a small throttle; click or hold as fast as possible until all
is dark; optimise for speed, with no waits or double checks before a tap; use it on
the floors that need it, or everywhere with the clicks off where they are not needed.

One change to these rules: clicks belong to Plenty's landing ("Correction from live
data" below).

## What the data says

Speeds: auto-fire period P = 1.25 s / speed; a new set stands R = 1.02 s / speed - 18 ms after
the last one died (0.819 P - 18.5 ms; [TRANSMUTE_STATS.md](TRANSMUTE_STATS.md), "Period and refill"). Data: trials of 2026-12-28/29 ([TRANSMUTE_STATS.md](TRANSMUTE_STATS.md)).

- **The clock settings of 2026-12-28 cannot do it on floors 84-90** (three settings
  changed together can: "Phase 0a result"). With a 100 ms Fire press
  and clicks 40 ms after the landing, a set dies ~150 ms after our own tap, so the next
  one stands 0-36 ms after the next tap, whatever the offset.
- **A set lives only so long.** Without clicks it dies ~183 ms after it appears on
  floors 84 and 87 and ~233 ms on 89 and 90 (about 0.42 s / speed), with or without a
  Plenty hit. What kills it is not known. A tougher floor (96) behaves differently.
- **Clicks decide when it dies, and so whether Plenty hits the next one:**

| Floor | Clicks | Plenty hit live rocks | Transmuter tag | Both | Neither |
|---|---|---|---|---|---|
| 84 | on / off | 90 / 34 % | 3 / 31 % | 3 / 25 % | 10 / 60 % |
| 87 | on / off | 81 / 36 % | 0 / 31 % | 0 / 21 % | 19 / 55 % |

  Today's clicks keep the sets in step with Plenty. Without them the sets run on
  their own beat (~600 ms against ~540) and drift.
- **Clicking at the tag would drift too.** The step comes from timing the kill by
  Plenty, not from clicking as such. Simulated with `tools/pulse_sim.py`, which gives
  98 sets a minute and Plenty on 34 % for clicks off, as measured. Shares are upper
  bounds, with 2 % of sets disturbed:

| Clicks start | First tap | Touch delay | 84, 87: both marks | 89-92: both marks |
|---|---|---|---|---|
| at the tag | on sight | 40 ms | 18 % | 14 % |
| after both marks | on sight | 40 ms | 96 % | 94 % |
| after both marks | on sight | 45 ms | 82 % | 94 % |
| after both marks | on sight | 50 ms | **15 %** | 93 % |
| after both marks | on sight | 65 ms | 23 % | 14 % |
| after both marks | predicted | 55 ms | 99 % | 98 % |
| after both marks | predicted | 65 ms | 91 % | 98 % |
| after both marks | predicted | 80 ms | 20 % | 98 % |

  This is a cliff: a cycle either fits into the 111 ms that floors 84 and 87 leave
  between refill and landing, or it slips. The touch delay (DOWN to effect on screen,
  33-47 ms for a bomb selection) decides it and has **not been measured** for a
  Fire tap or a click. So measure first, then choose between "on sight" and
  "predicted".
- In Worlds 1 and 2 only a predicted tap with a touch delay near 35 ms keeps step (at
  45 ms: 47 %). The clock stays there; it marked 35 of 39 taps on floor 39.

## Correction from live data (2026-12-29)

The owner-ordered spec first had a wait budget (0.3 s / speed), then "click anyway", or
let the set die where its natural life was known. Live on floor 81 that kept only 20 % of
the sets in step (react-predict 54 %, the clock 94 %), and it took 13-33 sets to come back:

- A click off the beat kills the set off the beat, and with it every following one: a
  cycle is then only ~40 ms longer than the period.
- Clicking on the *seen* landing leaves no margin: landing to click effect 51 ms, plus R,
  is a refill 57 ms before the next landing, and the tag takes 50.

So the clicks are now planned from the landing, as in the decision table below. The budget, the
let-it-die rule, the table of natural lives and "click at the tag" are gone.

## Simulated game (`tools/pulse_sim.py`)

It replaces the first, abstract model, whose tables above are kept as they were. The bot's own worker step plays against
rock sets in 1/60 s frames. Touch 42 +- 4 ms, 5 % of sets disturbed and 5 % of Fire taps
without effect are fitted to the live trial. Sets with both marks:

| Floor 81 | fast | react-off | react-predict | react |
|---|---|---|---|---|
| live, old rule | 94 % | 91 % | 54 % | 20 % |
| game, old rule | 92 % | 91 % | 57 % | 21 % |
| game, new rule | 92 % | 91 % | 92 % | 91 % |

On sight, by click aim (5 / 15 / 25 ms after the landing), with the late-set rule below:

| Floor model | Touch 42 ms | Touch 50 ms | Predicted, aim 15, touch 42 / 50 |
|---|---|---|---|
| 81: P 531, R 417 | 91 / 92 / 90 % | 86 / 87 / 84 % | 94 / 93 % |
| 84, 87: P 531, R 417, life 183 | 88 / 88 / 88 % | 66 / 66 / 66 % | 96 / 95 % |
| 90: P 709, R 566, life 233 | 93 / 96 / 97 % | 79 / 95 / 97 % | 96 / 96 % |

- A tough set (4 landings): 99 %.
- **The weak spot is on sight on 84 and 87:** the click waits for the tag to show, so it goes out late
  and takes the next set's margin. Prediction closes it. So would a click that does not
  wait for the tag to be seen (it takes effect after the Fire tap anyway): 92 % at 42 ms and 85 %
  at 50, but up to 7 points fewer on floor 90 (measured before the late-set rule). Not built.
- `GAME_SPEED` 2 % too high costs floor 90 15 points (clicks 14 ms early); 2 % too low costs 2 at most.

**Late sets.** Live, an interruption (menu, stream gap) was followed by up to 8 sets with the
tag but without Plenty. A set that comes back just after a landing dies by itself before the next one,
and the following one comes only 70-100 ms later in the cycle. Killed on sight, it
comes 60-90 ms earlier instead. The game with a menu of 1-4 s about every 50 sets, and
the sets that pass before one has both marks (mean / 90th percentile):

| Floor model | fast | react before / with the rule | react-predict before / with |
|---|---|---|---|
| 81 | 1.3 / 3 | 0.0 / 0, 0.1 / 1 | 0.2 / 1, 0.1 / 1 |
| 84, 87 | 3.2 / 5 | 1.8 / 4, 1.3 / 3 | 1.8 / 4, 1.6 / 3 |
| 90 | 3.7 / 5 | 3.7 / 6, 2.5 / 4 | 3.5 / 6, 2.2 / 3 |

- Without interruptions, both marks: 84/87 on sight 77-81 -> 88-89 %, predicted 91-92 -> 95-96 %;
  90 and tough sets the same within a point.
- **The cost: on sight, late sets die untagged.** On 84/87 the tag falls from 99 to 88 % of the sets
  while both marks rise. A predicted tap tags them first: 100 % either way.
- **It costs up to 2 points on 81 on sight** (94 -> 92 %; predicted 0-1). Sets there do not die by
  themselves, so a late one would have got both marks at the next landing.
- P / 3 is as good on 90 but slower with prediction on 84/87 (2.2 sets against 1.8); P / 2 is
  worse (3.7). Clicking also the sets that come back too close before a landing is worse.
- The rule also holds for a set that a predicted tap has tagged already.
- **The model is not exact here:** live, `fast` was back after 1-2 sets, the game says about 3
  on 84-90. The cause is not known, so the comparison with `fast` after an interruption
  is not to be trusted.
- **Live on floor 90** (180 sets an arm): both marks react 96 % (82 % before the rule), `fast`
  91 %, react-predict 90 %.

**How well the landing is known.** Last seen reset plus one period: error 0 +- 6 ms on 14
live runs of floor 81 (2nd to 98th percentile -16 to +5), sd 7-9 ms and at most 19 ms on
the clips. Most of it is the frame grid. The live period there is 531.4 ms, which is what
`GAME_SPEED` 3.36 gives (541 belongs to the earlier 3.30).

## Detection facts

| Step | Median | p95 |
|---|---|---|
| Dark share, every 12th pixel of the raw frame | 0.03 ms | 0.05 |
| Timer bar | 0.03 ms | 0.05 |
| Icon key colour over the whole field | 0.36 ms | 0.55 |
| Frame conversion RGB to BGR | 0.20 ms | 0.28 |
| `transmute_hold.read`, the full gate | 11.0 ms | 13.1 |

- All rocks come back in one frame. Over 27 refills (floor 84) the smallest drop in
  dark share was 0.029, on dark ground (floor 20) 0.015; the largest other drop on the mine was 0.009 (a click lights
  the field). A closing menu gives 0.61, so non-mine frames must reset the detector.
- **Only the edge is usable, not the level.** Dead fields stood at 0.087-0.142
  within one clip, a live set only 0.03-0.09 below. Rock positions differ per set.
- Dead rocks lose their icon. No icon stood before any of the 36 checked refills.
- Our computing is under 1 ms a frame. What counts is the path of a tap: ~4 ms to
  reach us, 8-11 ms to send in the crosshair mode (p95 22-28), then the touch delay.
- The refill comes at R after the last death within one frame in 79-93 % of sets.

## Design

### Detector: `features/rock_frame.py` (pure)

`feed(ts, rgb) -> (on_mine, refill, icons, landing)`

- `on_mine`: exact colours at several HUD points that menus cover. No mean colours:
  `fire_pressed` accepts 95 of 101 frames of an open craft menu.
- `refill`: one-frame drop of dark share >= 0.012, with at least 24 of the 64 grid rows losing
  dark pixels, between two consecutive mine frames.
  Any other frame, or a gap over 50 ms, forgets the last value.
- `icons`: Transmuter icons, read only between a refill and the last death.
- `landing`: the auto-fire bar reset.

### Decision: `features/pulse_react.py` (pure `decide`, thin loop)

| Event | Action |
|---|---|
| Refill seen up to P / 4 after a landing (a late set), clicks on | one click at once, before any Fire tap; if the set stands 100 ms later, the rows below |
| Refill seen, and no Fire tap has counted for this set | Fire at once |
| A frame shows the press of our Fire tap (the button goes dark) and the next one still has no icon, no death seen | one more Fire at once |
| No frame has shown the press by the touch delay's p95 + 2 frames (100 ms at most) | one more Fire |
| Tag seen | click so that the first one takes effect `TRANSMUTE_REACT_CLICK_AIM_MS` after the next landing on this set (DOWN one touch delay earlier; with an unmeasured delay on the seen landing), then until dead |
| The second Fire missed by the same signs, or rocks died meanwhile | the same, without the tag |
| A Fire tap may still show its effect, no tag yet | no click, also past a landing: the tag first |
| No landing readable for 2.2 periods | click on sight, so that a tough set does not live forever |
| No icon on two frames in a row after a tagged set | dead since the first of them (D); stop; run the gate |
| Mine just came back, or frames were missed | wait up to R for a refill, else Fire once if no icon shows |

- **Never off the beat**, but for the late set above: a set that Plenty has not hit waits
  for the next landing or dies by itself. The next landing is the last seen bar reset plus whole periods of the pulse's
  clock (`GAME_SPEED` and the floor).
- **At most 2 Fire taps a set**, not counting a predicted tap that came too early.
- **Prediction, only if the measured delay needs it** (less than ~15 ms to spare on
  sight): after a death at D, send a Fire tap for D + R plus a small aim. It counts for
  the set only if the Fire button darkens after the refill frame; on it or before, the tap
  marked nothing and the first row applies at once. The aim comes from the measured delay and its spread.
- **R** is the 80th percentile of the last 15 tagged sets' D to refill, without values more than
  2.5 frames off their median; the model (`hold_phase.refill_s`) until 5 are known.
- **D of an untagged set** is its latest rise in dark share, but for a portal's flicker ("Second build"); rocks die in steps, so
  each rise plans again. It is not exact enough: R is not learned from it and nothing is
  predicted from it, the next set is taken on sight.
- **Back to the clock** (`phase`, logged, tried again after 60 s): no refill and no icon
  for 5 s while armed, or 10 sets in a row without a tag.

### Loop

`TRANSMUTE_HOLD_PULSE_TIMING` gets a third value, `react`. `_pulse_react` sits where
`_step` calls `_pulse_phase`, handles one set and returns 0. The stream stays open on
the worker between steps and closes when the pulse stops.

- **The full gate runs in the dark time** (11 ms of ~290-570), on the stream's frame.
  That is `_step`'s existing chain: selection, slow mode, slot, counts, Cherry charges.
- **The gate expires by event:** another active input, a non-mine frame, a stream gap,
  the action lock seen held, or 1 s. Its frame time goes to `passive_tap` as `since`.
  Star taps are passive and do not expire it.
- **Removed on this path:** a capture before each tap, `_pulse_wait`, click delay,
  window and reserve, the 2 s idle after a menu.
- **Kept, at no cost:** pause flag, action lock, the input gate; star taps keep their turn.
- Fire press 25 ms (100 today), click press 22 and gap 25 ms.

### Settings

- `TRANSMUTE_HOLD_PULSE_TIMING`: add `react`.
- `TRANSMUTE_REACT_FROM`: with `react`, from this floor; the clock below it.
- `TRANSMUTE_REACT_PREDICT` (`off`): the predicted Fire tap.
- `TRANSMUTE_REACT_AIM_MS` (15): the predicted tap's effect after the expected refill.
- `TRANSMUTE_REACT_CLICK_AIM_MS` (15): the first click's effect after the landing.
- Clicks on or off stay with the combo rows; taps or hold with
  `TRANSMUTE_HOLD_CLICKS_STYLE`. No new switches for them.

## Testing

One tool for the first tests and for later diagnosis: `tools/transmute_stats.py`,
extended. The simulated game is `tools/pulse_sim.py`.

| Command | Touches the game? | Use |
|---|---|---|
| `record FLOOR SECONDS` | no | lossless field and HUD crops with times: a clip for the corpus |
| `replay CLIP...` | no | detector and decisions over clips |
| `watch SECONDS` | no | shadow run: what the loop would do beside what the bot did |
| `trial --arms A,B` | settings only | rotating arms, restore file written first, `--restore` after a crash |
| `report --by floor\|mode\|hour` | no | marks, delays and reasons from the always-on log |

**Always-on record.** One line a minute in `temp/pulse_react.jsonl`: share of mine time
armed, sets, tag / Plenty / both, tag before Plenty, sets needed to get back into step, Fire taps, second taps, blind clicks, refill-to-tag
and frame-to-tap delays (median, p95), prediction error, the floor's period and R against the
model's, second taps by their gap, and why each set missed a mark
(died too soon, tap early, tap late, not armed, lock, stream gap, tap without tag). One
log warning when fewer than half the sets carry both marks for 3 minutes. It changes
nothing.

**Truth.** The present `Tracker` uses the same refill rule, so it cannot prove the
detector. Refills on the fixture clips are labelled by hand from contact sheets. In
trials the second witness is income: ore and bar rows of the resource panel. Their
icons on floors 87-90 are unlabelled, so compare by icon id.

| Phase | Work | Done when |
|---|---|---|
| 0a | Present pulse with a 25 ms Fire press, clicks at the landing, offset about -15 | **done**, see below |
| 0b | Clips of 84, 87, 90, 96, a World 1/2 floor, a dark zone, menus and events; (panel icon labels dropped) | hand labels exist |
| 1 | Detector, `replay`, `watch` | every labelled refill found, none invented, no `on_mine` on any menu frame |
| 2 | Loop, Fire taps on sight, no clicks | live on a held floor: >= 85 % of sets tagged; touch delay measured; simulation rerun with it |
| 3 | Clicks from Plenty's landing on, late sets on sight; prediction if phase 2 shows the need | >= 80 % of sets carry both marks on 87 and 90 |
| 4 | Clicks against hold on a tough floor (96); easy floors | click style and `TRANSMUTE_REACT_FROM` chosen from data |
| 5 | Prediction again: retry by feedback, later aim, timing record | built, live; trial says prediction off, floor 90 open ("Second build") |

**Main trial** (floors 87 and 90, >= 200 sets an arm, 3 rounds, ~12 minutes a floor):
today's clicks, clicks off, the best clock settings of phase 0a, react without clicks,
react with clicks.

- Primary: sets with both marks a minute, against the phase 0a clock settings (98-112 on
  85 and 87, ~71 on 90), not only against the old settings (4 and 23).
- The chosen arm must hold: median time from refill to refill at most 5 % above the
  clicks-on arm; ore and bar income not below the better present arm; no
  tap outside the mine; star taps no later.

## Phase 0a result (2026-12-29): the clock can nearly do it

Fire press 25 ms, clicks at the landing (delay 0), offset -15, together. Share of sets
with both marks, and such sets a minute:

| Floor | Old clicks (100 ms, +40, -40) | Clicks off | 25 ms, 0, -15 | Sets, new arm |
|---|---|---|---|---|
| 78 | 87 %, 102 | 81 %, 95 | 77 %, 86 | 52 |
| 85 | - | 39 %, 41 | **98 %, 112** | 80 |
| 87 | 3 %, 4 | 27 %, 27 (15 sets) | **80-88 %, 88-98** | 49 + 73 |
| 90 | 27 %, 23 | 21-24 %, 16-18 | **72-89 %, 71-74** | 71 + 156 |

- Each setting alone does nothing: inputs are serial, so clicks cannot start before the
  Fire press lifts, and a short press gains nothing while the clicks wait 40 ms.
- Offset -5 on floor 85: 87 % (218 sets). Offset -30 on floor 87: 68 %.
- Most sets missed on 87 and 90 had **no Fire tap at all**; why is open (B14 records it).
- So `react` has to beat this, and `phase` with these settings is the fallback.

## Build contract

Each item is checked one by one against the code.

**Scope and safety**

- B1. With `TRANSMUTE_HOLD_PULSE_TIMING` at `phase` or `interval` nothing changes: same
  taps, same timing, same status tags. The default stays as it is.
- B2. `react` runs only with `INPUT_METHOD` grpc, an open stream, fire mode `pulse`, and
  a floor known and >= `TRANSMUTE_REACT_FROM`; otherwise `_pulse_phase` runs.
- B3. `_step`'s chain (blocked, hand, `read`, slot, counts, Cherry, setup) runs unchanged
  before the first tap and whenever the gate has expired. `_pulse_react` is called where
  `_pulse_phase` is called now, and returns to `_step` for a new gate. It copies none of
  the chain's rules. `_step` takes its frame from the open stream when there is one.
- B4. Before every tap, from memory only (no capture, no wait): stop event, pause flag,
  `busy()`, `input_wanted()`, `blocked()` for the current row and floor, gate not expired.
  Any refusal ends the set's inputs and is recorded with its reason.
- B5. Taps go through the existing passive paths (`ptap` for Fire at `FIRE`, `cptap` for
  clicks at `mine_holds.HOLDS[0]`), never a new input path, never the action lock.
- B6. A frame that is not `on_mine` stops taps at once. No tap before a newer frame is
  `on_mine` again and the gate has run.

**Behaviour**

- B7. Every row of the decision table is one tested branch of the pure `decide`. It takes
  a state and an event or time and returns the actions; no clock, device or settings
  access inside.
- B8. Times: frame `ts` is wall-clock (when the emulator produced it). One helper converts
  between that and the monotonic clock; all of `decide` uses one time base.
- B9. Clicks are on when `_clicks_on(floor, row)`. In `react` the click **count** is not a
  limit: clicks go on until the set is dead. Press and gap come from the existing
  `_clicks_press_ms()` and `_clicks_gap_ms()`, the Fire press from
  `TRANSMUTE_HOLD_HAND_PRESS_MS`, the style (`taps` or `hold`) from
  `TRANSMUTE_HOLD_CLICKS_STYLE`. Clicks off means Fire taps only.
- B10. Tough floors: a set may outlive several landings. Clicks go on; when the gate
  expires during a live set it runs between two clicks. If clicks light the field or hide
  icons, that must not read as a death (two frames in a row, and tested on a clip).
- B11. A hold ends within one frame of the death, a gate expiry or any B4 refusal.
- B12. Prediction is built, behind the live setting `TRANSMUTE_REACT_PREDICT` (`off` by
  default, `on`), with the aim in `TRANSMUTE_REACT_AIM_MS`: effect wanted this long after
  the predicted refill, using the measured touch delay. An unmeasured delay means no
  prediction.
- B13. The touch delay is measured all the time: DOWN sent to the first frame with the
  Fire button dark, median and p95 of the last 50; the same for frame produced to DOWN.
  Clicks get DOWN to the first change it causes where that can be told; else say so.
- B14. The always-on record of "Testing" is written for `phase` too, whenever the stats
  collector or the react loop has the stream open, including "no Fire tap sent" with the
  reason (`_trace` reasons: late, frame expired, input busy, blocked).
- B15. Fallback: the two conditions of the table's last bullet, plus a stream that failed or sent no
  frame for 5 s. Then
  `phase` for 60 s, one log line each way. Never a floor where neither fires.
- B16. The four `TRANSMUTE_REACT_*` settings and `react` are in `config/registry.py`, validated, in the
  dashboard, and in `LIVE_KEYS`.

**Tool and tests**

- B17. `tools/transmute_stats.py record|replay|watch|trial|report` as in "Testing"; `run`
  and the present `report` output keep working. `trial` never overwrites an existing
  restore file, restores on normal exit, SIGTERM and exception, and drops samples whose
  status tag or floor does not match the arm. It also takes combo-row click changes.
- B18. `watch`, `record` and `replay` send nothing to the game: a test proves no input
  function is reachable from them.
- B19. The detector takes at most 1 ms a frame at the median on saturn (bench in `replay`).
- B20. Tests: detector on small committed clips (labelled refills all found, none
  invented, menus never `on_mine`), each `decide` row, `_pulse_react` with a fake stream
  and fake io (tag at once, second tap, blind click, Plenty first, Plenty late, menu
  mid-set, lock mid-set, gate expiry, stream gap, fallback and return), and B1.
- B21. Committed clips show only the rock field and bomb panel, never account data, and stay under
  3 MB together.

**Not in this build:** panel icon labels for floors 67-90 (income is compared by icon id,
which is enough), extra pulses on floors that do not clear at once, other bombs on auto.

**Who does what.** The builder writes code, tests and docs, and may read the live stream
(`record`, `watch`). Restarts, floor holds, live settings and trials are done by the
coordinating session, after the spec check. Phases 2-4 are therefore live gates on the
finished build, with the clicks switched off first.

**Going live.** `react` becomes the live value only on floors where it beats phase 0a's
settings in the main trial; elsewhere the clock with those settings stays.

## As built (2026-12-29)

| Part | Where |
|---|---|
| Detector, on the stream's reader thread, raw RGB | `features/rock_frame.py` |
| `see`, `decide` (pure), the loop `run`, `Memory` (R) | `features/pulse_react.py` |
| The record, `Watch` (the loop's stream), `Sink` (the stats collector's) | `features/pulse_record.py` |
| Stream, gate frame, checks before a tap, fallback | `features/transmute_hold.py`, "pulse timing react" |
| `record`, `replay`, `watch`, `trial`, `report` | `tools/transmute_stats.py`, `tools/pulse_clip.py` |
| Clips of floors 20, 84, 87, 95, 96 with labelled refills | `tests/data/pulse_react/` |

Changed since: the retry, R and the record ("Second build" below).

Where it differs from the text above, or makes it exact:

- **A refusal ends the inputs until the full gate has passed again, not for the rest of
  the set** (B4 says "the set's inputs"). A star tap that wants the gate would otherwise
  silence a tough set for seconds. After a menu or a gap the set counts as unknown.
- **The hold style uses `tapper.hold_until`**, not `cptap`: only that can lift on the
  frame of the death (B11). It is an existing passive path.
- **The fallback minute closes the stream**, so `phase` runs exactly as set. That minute
  is recorded only while `TRANSMUTE_STATS` is on.
- `click effect` in the record is the first click's DOWN to the first rock death that is
  not on a landing. Rocks that die by themselves just then are in it.
- **A refill is told by its spread, not by a 0.02 drop of the dark share.** On dark ground
  (floor 20) two real refills took only 0.015 and 0.018. A refill now needs 0.012 and 24 of
  the 64 grid rows losing two dark pixels or more. Measured: refills 29 rows or more,
  anything else 18 at most (portals, banners, effects). An event flash reached 28-31 rows,
  0.1 s after a refill: nothing within 0.2 s of a refill counts as another.
- **Banners slide up the field (y 550 to 340) while they fade**, so no fixed rows can be left out. A
  row counts for at most 12 of its 49 pixels, and a banner covers only 2-7 rows.
- **A rise needs 0.012 in one frame and 10 rows.** Real deaths: 0.014 and 13 rows or more;
  portal flicker above 0.012 stays in 6 rows. An event's animation on a dead field can still
  read as one (floor 20, frames 187-198) and then only moves the predicted tap.
- An icon reading of 0 for 40 frames is read again: the refill was missed then.

## Live results (2026-12-29, floors held, arms rotating)

Share of sets with both marks, and such sets a minute. "Clock" is phase 0a's settings
(25 ms, 0, -15). Final rules (clicks with the landing, late sets clicked away):

| Floor | Clock | react (live) | react, prediction | react, hold | Sets an arm |
|---|---|---|---|---|---|
| 87 | 91 %, 99 | 92 %, 99 | 97 %, 111 | - | 180 |
| 90 | 91 %, 77 | **96 %, 83** | 90 %, 75 | - | 180 |
| 96 | 27 %, 26 | **47-49 %, 43-46** | - | 41-47 %, 39-45 | 90; react, hold also 135 |

- Main bar income of react against the clock: about +32 % on 87, +10 % on 90, double on 96
  (3, 3 and 2 rounds; each round of react at least level with the clock's).
- Floor 78 needs no clicks (vein farm row): react marked 93 of the first 96 sets live.
- Rules on the way, react on 90: 81-84 % before the late-set rule. On 81: 20 % with the
  first rules, which clicked off the beat.
- In step nearly every set gets both marks; misses follow interruptions (menus, star taps).
- Floor 96: a set needs about three clicks and lives ~183 ms with them, so its cycle (~600 ms)
  is longer than the period (533) and it cannot stay in step.
- Taps against hold on 96: level (47 and 41 %, same income), so taps stay.
- Prediction is better on 87 and worse on 90: off. The 2026-12-29 trial ("Second build") kept it off: on 87 and 60
  prediction is equal or worse, and aim 15 is the worst value of the three. It is still the first thing to try if the
  touch delay ever rises towards 50 ms (`touch_ms` in `temp/pulse_react.jsonl`), with aim 25.
- Touch delay: 41-43 ms median, 45-50 p95. Frame to DOWN: 8-10 ms.
- Not tested live: floors 97 and up, Worlds 1 and 2, a real stream failure.

## Second build (2026-12-29): retry by feedback, later aim, timing record

Owner: no fixed 100 ms before a second tap, a larger aim, and a record of measured against
expected times. Built, simulated and live since 18:29; prediction stays off by default.

- **Why floor 90 lost marks with prediction.** R is 33 or 34 frames there. The median of nine
  often said 33, so the tap's press showed on the refill frame when the set took 34. Such a press
  marks nothing, but it counted as this set's tap, and the next came 100 ms later.
- **Retry** as in the decision table. On the refill frame there is no wait for another frame:
  no icon there means a miss. The second tap's own press is hidden (the button is still dark), so for it
  only the time counts. At most two taps a set, not counting a predicted one that came too early.
- **Estimate of R.** Replay over the recorded sets in order (aim 15 ms, 4.5 ms jitter), taps too early / taps
  three frames late or more:

  | Floor (sets) | Median of 9 | 75th of 15 | **80th of 15** | 90th of 15 | Largest of 15 |
  |---|---|---|---|---|---|
  | 87 (915) | 19 / 0 % | 17 / 1 % | **15 / 1 %** | 12 / 10 % | 8 / 24 % |
  | 90 (1292) | 21 / 1 % | 5 / 1 % | **5 / 1 %** | 5 / 2 % | 4 / 3 % |

- **Untagged deaths** were told too late by small extra rises on floor 90: a dead vein portal's flicker
  (11 rows, dark share 0.015) and a last rise 3 frames after the rocks. (A third case, R of "30 frames", was a
  clip with four dropped frames; by time it was 34.) Now a rise of 0.0185 or more always counts, a smaller one only
  58-190 ms after the last that counted. No size alone separates them: on floor 96 the last rock
  dies with 0.016-0.03, so "24 rows or more" was right on 8 of 20 sets there. Deaths right, with the icons hidden:

  | Clip (sets) | Latest rise (before) | 24 rows or more | **Built** |
  |---|---|---|---|
  | 90 (21) | 12, 9 late | 21 | **18, 3 late** |
  | 96 (20) | 15, 5 early | 8, 12 early | **15, 5 early** |
  | 20 (23), 84 (16), 87 (2) | 39, 2 late | 38, 2 late, 1 early | **39, 2 late** |

  Limits: a flicker that goes on at 67-190 ms steps still moves the death later (one of the 3), and a last small rock more
  than 190 ms after the others would be missed. That did not happen in 101 sets (longest 167 ms, floor 96); it would
  cost one Fire tap on a dark field.

  A late death costs nothing (the refill is seen first), an early one would waste a predicted tap, so the
  successor of an untagged set is still taken on sight. The detector hands over the size it had computed anyway.

**Simulated** (`tools/pulse_sim.py`, corrected: R in measured frames with its split, no mark from a press on the
refill frame, the button dark for as long as measured). Sets with both marks, 4000 s of game a value:

| Floor model | Prediction | Before | Now | Now, if the game ignores a second tap within 100 ms |
|---|---|---|---|---|
| 84, 87 | off | 96 % | 97 % | 91 % |
| 84, 87 | on | 86 % | 96 % | 80 % (aim 25: 87 %) |
| 90 | off | 95 % | 95 % | 91 % |
| 90 | on | 94 % | 94 % | 88 % (aim 25: 91 %) |

At a touch delay of 50 ms on 84/87: off 87 %, on 81 -> 96 %. These replace the tables under
"Simulated game", which used 26 frames for R on 84/87. **The game is not exact:** before this build it gives
prediction 86 % on 87 and 94 % on 90, live was 97 and 85-90 %. So it shows that the rules work, not
the share to expect.

**Live, first numbers** (2026-12-29 evening, floor 73, star park): both marks react 93 of 95 sets, with prediction
149 of 154. 40-60 ms after the first tap, 7 of 8 second taps tagged. Period 531.2 against
the model's 531.5 ms, R 416.9 against 416.8.

### Live trial (2026-12-29 20:02-20:13): prediction loses on both floors measured

Partial: one round on floor 87, then another actor set `activities.star_park` and `target_farm` back to `True`
through the dashboard at 20:05:27 and 20:05:32 (`[STRATEGY] owner: ... (dashboard)`). The bot left the held floor
for 60 and **floor 90 never ran**; a second attempt for 90 alone gave up after 30 minutes of unbroken star buff
(`STAR_CHASE_MAXED` holds star floors often). `hold.py` left the two keys someone else had changed alone, and the
settings, preset and combo rows were back at the baseline afterwards.

Sets with both marks. Floor 60 is an accident worth keeping: the arms set `TRANSMUTE_REACT_FROM` to 0, so react
ran there too, with the clicks of a row the trial does not write (0) instead of 4.

| Arm | Floor 87 (trial, clicks 4) | Floor 60 (bot record, clicks 0) |
|---|---|---|
| `react`, prediction off | 42 sets, **100 %** | 269 sets, **96 %** |
| `react-predict`, aim 15 | 80 sets, 95 % | 315 sets, 89 % |
| `react-predict25`, aim 25 | 82 sets, 99 % | 298 sets, 94 % |

Both floors order the arms the same way, and the reason is systematic, not noise: `tap without tag` is the
dominant loss and scales with the aim (floor 60: 20 at aim 15, 12 at aim 25, 9 with prediction off). A predicted
tap that lands before the set refills marks nothing and the set is one tap down. On floor 87 two of the aim-15
taps came back `empty`, none of the aim-25 ones.

**Recommendation: prediction off; if it is ever switched on, aim 25, not 15.** This does not cover floor 90, the
split-R floor the build was aimed at, which the trial never reached. That is the one open question.

**The model held out of sample.** Floor 60 is not one of the floors `hold_phase.refill_s` was fitted on
(39/41, 78-87, 90), and nothing was flagged:

| Floor | Period, model / measured | R, model / measured |
|---|---|---|
| 87 | 532 / 531 ms (n=239) | 417 / 417 ms (n=225) |
| 60 | 372 / 372 ms (n=918) | 286 / 284 ms (n=802) |

**The measured wait is live:** `used["repeat"]` was 75-84 ms on every record line, the touch delay's p95 plus two
frames, always under 100 ms.

**A quick second tap: not settled.** Over 42 second taps on floor 60, 9 tagged (40-60 ms: 0 of 1; 60-80 ms: 8 of
40; 80-100 ms: 1 of 1). This does **not** overturn the 7-of-8 above. Those 60-80 ms taps are mostly the blind
repeat (no press seen, so fire after `repeat`), and a blind repeat can hit a set the first tap had already
tagged, which is counted here as "did not tag" although nothing was lost; the 7 of 8 were the feedback path at a
shorter gap. With one sample in the 40-60 ms bucket this run cannot decide it. To decide it, a run needs second
taps whose first tap's press was seen.

Still open: floor 90 with prediction, R above floor 96, and whether the game takes a second tap inside 100 ms.

## Risks and open questions

| Point | Handling |
|---|---|
| The touch delay decides whether floors 84 and 87 can keep step | phase 2 measures it before any click is built; above ~65 ms the clock settings of 0a or clicks off stay |
| Thread delays (crosshair mode: p95 22-28 ms) | they hit predicted taps too; median and p95 are in the record |
| Plenty kills weak rocks as it lands, so a later tag misses them | reported as "tag before Plenty" |
| Predicted tap lands early | marks nothing; the reactive rule catches it; the aim point is tuned from the recorded error |
| Unknown floors | time limits and the fallback to `phase` |
| Does the game take a second Fire tap soon after the first? | yes: 40-60 ms after it 7 of 8 tagged (floor 73), at 100 ms 24 of 24 (floor 90) |
| Does a hold strike repeatedly? | phase 4 |
| ~25 % of a core while the stream is open | open only while this mode pulses |
