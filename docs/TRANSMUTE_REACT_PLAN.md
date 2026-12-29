# Reactive Transmuter pulse: plan

Status: plan, agreed with Fable after three rounds of review (2026-12-29). Nothing built.
Owner authorised a version that uses the emulator's pushed frames (gRPC
`streamScreenshot`) as the detector.

## Goal

Every rock set gets both marks, the Transmuter's (ours) and Plenty's (auto-fire),
and then dies at once. Driven by what the frames show.

Owner's rules (2026-12-29): fire when an ore is lit, has no Transmuter tag and we
have not fired within a small throttle; click or hold as fast as possible until all
is dark; optimise for speed, with no waits or double checks before a tap; use it on
the floors that need it, or everywhere with the clicks off where they are not needed.

One change to these rules: clicks also wait for Plenty when it is about to land.
The next section shows why.

## What the data says

Speeds: auto-fire period P = 1.25 s / speed; a new set stands R = 1.0 s / speed after
the last one died. Data: trials of 2026-12-28/29 ([TRANSMUTE_STATS.md](TRANSMUTE_STATS.md)).

- **Today's clock settings cannot do it on floors 84-90.** With a 100 ms Fire press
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

## Detection facts

| Step | Median | p95 |
|---|---|---|
| Dark share, every 12th pixel of the raw frame | 0.03 ms | 0.05 |
| Timer bar | 0.03 ms | 0.05 |
| Icon key colour over the whole field | 0.36 ms | 0.55 |
| Frame conversion RGB to BGR | 0.20 ms | 0.28 |
| `transmute_hold.read`, the full gate | 11.0 ms | 13.1 |

- All rocks come back in one frame. Over 27 refills (floor 84) the smallest drop in
  dark share was 0.029; the largest other drop on the mine was 0.009 (a click lights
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
- `refill`: one-frame drop of dark share >= 0.02 between two consecutive mine frames.
  Any other frame, or a gap over 50 ms, forgets the last value.
- `icons`: Transmuter icons, read only between a refill and the last death.
- `landing`: the auto-fire bar reset.

### Decision: `features/pulse_react.py` (pure `decide`, thin loop)

| Event | Action |
|---|---|
| Refill seen, and no Fire tap has counted for this set | Fire at once |
| No tag 100 ms after our Fire DOWN, no death seen | one more Fire |
| Still no tag 100 ms after the second Fire | click anyway |
| Tag seen, and Plenty has landed on this set | click until dead |
| Tag seen, Plenty due within the wait budget | wait for it, then click |
| Tag seen, Plenty not due within the budget | click; or let the set die by itself if that brings the sets back into step sooner, but only where this floor's natural life is known and shorter than one period |
| No icon on two frames in a row after a tagged set | dead since the first of them (D); stop; run the gate |
| Mine just came back, or frames were missed | wait up to R for a refill, else Fire once if no icon shows |

- **Wait budget:** 0.3 s / speed after the refill. The set's own death cannot be
  seen while we click, so the limit is fixed.
- **At most 2 Fire taps a set**, not counting a predicted tap that came too early.
- **Prediction, only if the measured delay needs it** (less than ~15 ms to spare on
  sight): after a death at D, send a Fire tap for D + R plus a small aim. It counts for
  the set only if the Fire button darkens on or after the refill frame; otherwise the
  first row applies. The aim comes from the measured delay and its spread.
- **R** is the median of the last sets' D to refill, starting at 1.0 s / speed.
- **D of an untagged set** is its latest rise in dark share; rocks die in steps, so
  each rise plans again. Without one there is no prediction, and the first row covers it.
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
- Clicks on or off stay with the combo rows; taps or hold with
  `TRANSMUTE_HOLD_CLICKS_STYLE`. No new switches for them.

## Testing

One tool for the first tests and for later diagnosis: `tools/transmute_stats.py`,
extended. The rule simulation is `tools/pulse_sim.py`.

| Command | Touches the game? | Use |
|---|---|---|
| `record FLOOR SECONDS` | no | lossless field and HUD crops with times: a clip for the corpus |
| `replay CLIP...` | no | detector and decisions over clips |
| `watch SECONDS` | no | shadow run: what the loop would do beside what the bot did |
| `trial --arms A,B` | settings only | rotating arms, restore file written first, `--restore` after a crash |
| `report --by floor\|mode\|hour` | no | marks, delays and reasons from the always-on log |

**Always-on record.** One line a minute in `temp/pulse_react.jsonl`: share of mine time
armed, sets, tag / Plenty / both, tag before Plenty, sets needed to get back into step, Fire taps, second taps, blind clicks, refill-to-tag
and frame-to-tap delays (median, p95), prediction error, and why each set missed a mark
(died too soon, tap early, tap late, not armed, lock, stream gap, tap without tag). One
log warning when fewer than half the sets carry both marks for 3 minutes. It changes
nothing.

**Truth.** The present `Tracker` uses the same refill rule, so it cannot prove the
detector. Refills on the fixture clips are labelled by hand from contact sheets. In
trials the second witness is income: ore and bar rows of the resource panel. Their
icons on floors 87-90 are unlabelled; labelling them is part of phase 0.

| Phase | Work | Done when |
|---|---|---|
| 0a | Present pulse with a 25 ms Fire press, clicks at the landing, offset about -15: may keep step with no new code | trial result in TRANSMUTE_STATS.md |
| 0b | Clips of 84, 87, 90, 96, a World 1/2 floor, a dark zone, menus and events; panel icons labelled | hand labels exist |
| 1 | Detector, `replay`, `watch` | every labelled refill found, none invented, no `on_mine` on any menu frame |
| 2 | Loop, Fire taps on sight, no clicks | live on a held floor: >= 85 % of sets tagged; touch delay measured; simulation rerun with it |
| 3 | Clicks after both marks; prediction if phase 2 shows the need | >= 80 % of sets carry both marks on 87 and 90 |
| 4 | Clicks against hold on a tough floor (96); easy floors | click style and `TRANSMUTE_REACT_FROM` chosen from data |

**Main trial** (floors 87 and 90, >= 200 sets an arm, 3 rounds, ~12 minutes a floor):
today's clicks, clicks off, the best clock settings of phase 0a, react without clicks,
react with clicks.

- Primary: sets with both marks a minute (today 0-3, clicks off ~20-25).
- The chosen arm must hold: median time from refill to refill at most 5 % above the
  clicks-on arm; ore and bar income not below the better present arm; no
  tap outside the mine; star taps no later.

## Risks and open questions

| Point | Handling |
|---|---|
| The touch delay decides whether floors 84 and 87 can keep step | phase 2 measures it before any click is built; above ~65 ms the clock settings of 0a or clicks off stay |
| Thread delays (crosshair mode: p95 22-28 ms) | they hit predicted taps too; median and p95 are in the record |
| Plenty kills weak rocks as it lands, so a later tag misses them | reported as "tag before Plenty" |
| Predicted tap lands early | marks nothing; the reactive rule catches it; the aim point is tuned from the recorded error |
| Unknown floors | time limits and the fallback to `phase` |
| Does the game take a second Fire tap 100 ms after the first? The button shows pressed for ~160 ms | phase 1 probe on a held floor |
| Does a hold strike repeatedly? | phase 4 |
| ~25 % of a core while the stream is open | open only while this mode pulses |
