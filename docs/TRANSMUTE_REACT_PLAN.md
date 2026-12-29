# Reactive Transmuter pulse: plan

Status: plan, draft 2 (2026-12-29), after a first review by Fable. Nothing built.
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

- **The clock cannot do it.** With clicks a set dies ~150 ms after our own tap, so
  the next one stands 0-36 ms after the next tap, whatever the offset.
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
- **Clicking at the tag would drift too.** Simulated (`tools/pulse_sim.py`: measured
  P, R and lifetime; assumed 52 ms refill to tag and 62 ms click to kill). It gives
  98 sets a minute and Plenty on 34 % for clicks off, as measured.

| Floor | Clicks start | First tap | Sets a minute | Both marks |
|---|---|---|---|---|
| 84, 87 | off | on sight | 98 | 34 % |
| 84, 87 | at the tag | on sight | 108 | 23 % |
| 84, 87 | after both marks | on sight | 107 | 18 % |
| 84, 87 | **after both marks** | **predicted** | **111** | **96 %** |
| 89, 90 | after both marks | on sight or predicted | 83 | 100 % |
| Worlds 1, 2 | any | any | 139-152 | 18-33 % |

  On floors 84 and 87 a cycle must fit in ~541 ms, of which 430 are the refill. The
  touch delay alone breaks that, so the first tap must be sent **before** the rocks
  appear. In Worlds 1 and 2 this method cannot keep step; the clock stays there
  (35 of 39 taps marked on floor 39).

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
  reach us, 8-11 ms to send in the crosshair mode (p95 22-28), then 33-47 ms until
  the game shows it. Refill to tag is therefore ~45-60 ms: an estimate to measure.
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
| Last set died at D | plan a Fire tap to land at D + R + 20 ms |
| Refill seen, no Fire tap sent for this set | Fire at once |
| No tag 100 ms after our Fire DOWN, set still standing | one more Fire; at most 2 a set |
| Tag seen, and Plenty has landed on this set | click |
| Tag seen, Plenty's next landing falls after the set's own death | click |
| Still no tag 100 ms after the second Fire | click anyway |
| No icon left after a tagged set | stop; the set is dead at D; run the gate |
| Mine just came back, or frames were missed | Fire once if no icon shows, then as above |

- R is learned from the last sets (median of D to refill), starting at 1.0 s / speed.
- A set that dies before it was tagged gives D from its own rise in dark share.
- Every wait ends by time as well as by sight, so a detector miss costs one set.
- No refill and no icon for 5 s while armed: use `phase` on this floor, log it, and
  try again after 60 s.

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
armed, sets, tag / Plenty / both, Fire taps, second taps, blind clicks, refill-to-tag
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
| 0 | Clips of 84, 87, 90, 96, a World 1/2 floor, a dark zone, menus and events; panel icons labelled | hand labels exist |
| 1 | Detector, `replay`, `watch` | every labelled refill found, none invented, no `on_mine` on any menu frame |
| 2 | Loop, Fire taps only, no clicks | live on a held floor: >= 85 % of sets tagged; real delays known; simulation rerun with them |
| 3 | Clicks after both marks, with prediction | >= 80 % of sets carry both marks on 87 and 90 |
| 4 | Clicks against hold on a tough floor (96); easy floors | click style and `TRANSMUTE_REACT_FROM` chosen from data |

**Main trial** (floors 87 and 90, >= 200 sets an arm, 3 rounds, ~12 minutes a floor):
today's clicks, clicks off, react without clicks, react with clicks.

- Primary: sets with both marks a minute (today 0-3, clicks off ~20-25).
- The chosen arm must hold: median time from refill to refill at most 5 % above the
  clicks-on arm; ore and bar income not below the better of the two present arms; no
  tap outside the mine; star taps no later.

## Risks and open questions

| Point | Handling |
|---|---|
| The two assumed delays decide whether floors 84 and 87 can keep step | phase 2 measures them before any click is built |
| Thread delays (crosshair mode: p95 22-28 ms) | prediction hides most of it; p95 is in the record |
| Predicted tap lands early | marks nothing; the reactive rule catches it; the aim point is tuned from the recorded error |
| Unknown floors | time limits and the fallback to `phase` |
| Does the game take a second Fire tap 100 ms after the first? The button shows pressed for ~160 ms | phase 1 probe on a held floor |
| Does a hold strike repeatedly? | phase 4 |
| ~25 % of a core while the stream is open | open only while this mode pulses |
