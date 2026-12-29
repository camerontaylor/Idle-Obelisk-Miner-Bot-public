# Reactive Transmuter pulse: plan

Status: plan, draft 1 (2026-12-29). Nothing built. Owner authorised a version that
uses the emulator's pushed frames (gRPC `streamScreenshot`) as the detector.

## Goal

Mark every rock set with the Transmuter as soon as it stands, then click it dead,
then wait for the next one. Driven by what the frame shows, not by a clock.

Owner's rules (2026-12-29):

- Fire when an ore is lit, carries no Transmuter tag, and we have not fired within
  a small throttle.
- Click (or hold) as fast as possible until all rocks are dark.
- Optimise for speed. No extra waits or double checks before a tap: every changed
  frame is checked already, and taps stop when the mine page goes.
- Use it only on floors that need it, or everywhere with the clicks off where they
  are not needed. The data decides.

## Why a clock cannot do it

The set dies ~150 ms after our own tap (our clicks), and the next one comes
1.0 s / speed later. That lands 14-36 ms after the next tap on floors 84, 87 and
89, whatever the offset ([TRANSMUTE_STATS.md](TRANSMUTE_STATS.md)).

| Live, sets a minute | All | Marked |
|---|---|---|
| Floor 84, clicks on / off | 108 / 93 | 3 / 29 |
| Floor 87, clicks on / off | 109 / 91 | 0 / 28 |

## Measured facts the design rests on

Detection (saturn, 60 recorded frames in memory, 3 passes):

| Step | Median | p95 |
|---|---|---|
| Dark share, every 12th pixel of the raw RGB frame | 0.03 ms | 0.05 |
| Icon key colour over the whole field, raw RGB | 0.36 ms | 0.55 |
| Whole frame RGB to BGR (what `stream.next` does) | 0.20 ms | 0.28 |
| `transmute_hold.read`, the pulse's full gate | 11.0 ms | 13.1 |

- **Refill:** all rocks come back in one frame. The dark share then drops by
  0.033-0.096; the largest other one-frame drop in a 7 s clip was 0.005 (a click
  lights the whole field for a frame). The 12-pixel grid found the same 27 refills
  as the full detector on two floor-84 clips. Other floors: not checked.
- **Path of one tap:** frame reaches us ~4 ms after it was drawn; the crosshair
  mode, which works this way, sends its tap a median 8-11 ms after the frame (p95
  22-28); the game shows a touch 33-47 ms after its DOWN (bomb selection). So a
  mark should show about 45-60 ms after the refill. **To be measured** (phase 1).
- **Time available:** share of recorded sets still alive after the refill:

| Floor | 45 ms | 60 ms | 75 ms | 90 ms |
|---|---|---|---|---|
| 84, 87, 89 (live) | 96-98 % | 94-98 % | 94-98 % | 94-98 % |
| 90 (every 2nd tick) | 88 % | 79 % | 67 % | 62 % |

  Those sets were clicked on a clock. With clicks held back until the mark, only
  the auto bomb can end a set early.
- **Easy floors are different.** Where Plenty kills in one hit, the set stands for
  0.25 s / speed: 76 ms at 3.3x (Worlds 1 and 2), 108 ms at 2.3x. A reaction of
  45-60 ms fits 76 ms only just; the clock hits that window well.
- **Order counts.** A rock that dies before a bomb marks it loses that bomb's
  effect; clicks after the marks keep it (owner, 2026-12-20).

So our own computing is under 1 ms. The rest is the game's frame and touch
handling, thread scheduling, and any wait we add. The design removes the waits.

## Design

### 1. Detector: `features/rock_frame.py` (pure)

`Detector.feed(ts, rgb) -> Rocks(on_mine, refill, lit, tagged, armed)`

- Reads the raw RGB buffer. `ScreenshotStream.next(raw=True)` returns the view
  without the colour conversion. Only small crops are touched.
- Cheapest first, and only what the state needs:
  1. `on_mine`: a few HUD pixels that a menu covers (timer bar frame, Fire button).
     Not proven: no input on this frame.
  2. Dark share on the coarse grid. **Dark -> lit** (a one-frame drop) is a refill.
  3. Icons, only while rocks are lit and the set is not yet known to be tagged.
- `lit` compares with the level this floor showed when its last set was dead, not
  with a fixed number: zones differ in how dark their ground is. Until the first
  dead field has been seen, only the icon rule fires.
- `armed`: Transmuter selected and slow mode, from the last full gate (section 3).

### 2. Decision: `features/pulse_react.py` (pure `decide`, thin loop)

| State on the newest frame | Action |
|---|---|
| Not on the mine, not armed, paused, or action lock taken | nothing |
| All rocks dark | nothing; run the full gate |
| Rocks lit, no Transmuter tag, throttle free | Fire tap |
| Rocks lit, no tag, throttle running | nothing |
| Rocks lit and tagged, clicks on for this floor | mine click, repeat |

- **Throttle:** `REACT_THROTTLE_MS` (start 150) from our last Fire tap. It must
  exceed tap-to-tag (45-110 ms) and stay below the shortest time to the next set
  (~290 ms at 3.4x). A refill frees it at once.
- **At most 2 Fire taps a set.** A rock that can never carry the tag must not drain
  the bomb. Counted and reported.
- **A tough rock** can keep its old tag while others stand untagged. `tagged` is
  "every lit rock seen has a tag" if rock positions prove stable across sets, else
  "at least 3 tags" (today's rule). Phase 1 decides from clips.
- **Clicks** follow the tag, so they cannot kill an unmarked rock. They stop on the
  first all-dark frame; the field is then idle for ~290-570 ms, so no press of ours
  is in the way when the next set comes.

### 3. Loop

Same shape as `arch_crosshairs_fast.watch`: newest frame only, one decision a
frame, tap from the same thread. It runs inside the transmute-hold worker as a third
value of `TRANSMUTE_HOLD_PULSE_TIMING`: `interval | phase | react`.

- **The slow checks move into the dark time.** `read()` (11 ms: selected bomb, slow
  mode, counts, Cherry charges, auto-fire slot) runs once per dark field, when no
  tap can be due, and at least every 1 s on a tough set. No capture of its own.
- **Kept because they cost nothing:** pause flag, action lock and `passive_tap`'s
  rule that a tap is dropped if another input has just changed the screen.
- **Removed on this path:** the capture before each tap, `_pulse_wait`, the bar
  clock, click delay and window, the reserve, and the 2 s idle after a menu closes.
- Fire press 25 ms instead of 100, click press 22 ms and gap 25 ms (98-100 % of
  touches register at 20-25 ms). `INPUT_MIN_GAP_MS` still applies to other senders.
- Star taps keep their turn: the loop yields when another input waits.
- Cherry charges, setup and combo rows stay with the existing worker.

### 4. Settings (all live, on the Bombs & drones card)

| Key | Start | Meaning |
|---|---|---|
| `TRANSMUTE_HOLD_PULSE_TIMING` | `phase` | add `react` |
| `TRANSMUTE_REACT_FROM` | 0 | with `react`: from this floor; the clock below it |
| `TRANSMUTE_REACT_CLICKS` | `tagged` | `off`, `tagged`, or `both` (wait for Plenty's mark too) |
| `TRANSMUTE_REACT_CLICK_STYLE` | `taps` | `taps` or `hold` |

If the stream fails or gRPC input is off, the worker falls back to `phase` and says
so in the log.

### Later, only if the numbers ask for it

- **Predict the refill.** It comes 1.0 s / speed after the last rock goes dark,
  within one frame in 79-93 % of sets. Sending the tap ~40 ms before that would save
  most of the touch delay. The reactive rule then catches every miss.
- **Second finger.** The emulator takes 10 contacts; whether the game does is
  untested. If so, a held or clicking finger need not lift for the Fire tap.

## Testing

One tool, `tools/pulse_lab.py`, for the first tests and for later diagnosis. It
takes over the scratch scripts of 2026-12-28/29 and `transmute_stats.py`'s commands.

| Command | Taps? | Answers |
|---|---|---|
| `record FLOOR SECONDS` | no | Saves lossless crops of the field and HUD with times: a clip for the corpus |
| `replay CLIP...` | no | Runs detector and decision over clips: missed or false refills, late decisions |
| `watch SECONDS` | no | Shadow run on the live game: what the loop would do beside what the bot did |
| `latency SECONDS` | no | Time from refill to frame seen, decision, DOWN, tag visible, from the trace |
| `trial --arms A,B` | settings | Alternating arms with automatic restore |
| `report --by floor\|mode\|hour` | no | Same numbers from the always-on log |
| `restore` | settings | Puts settings back from the saved file after a crash or bot restart |

**Judge.** `transmute_stats.Tracker` stays separate from the new detector, so a
detector bug cannot hide itself. Both read the same icons, so a second witness is
needed: bar rows in the resource panel. Their icons are unlabelled on floors 87-90;
labelling them is part of phase 1.

**Trial rules learned the hard way:** count by sets, not seconds; rotate the arm
order; keep only samples whose floor and settings tag match; wait out menus; write
the restore file before the first patch; flush records as they come.

**Always-on record.** The loop writes one line a minute to
`temp/transmute_stats.jsonl`: sets, marked sets, Fire taps, second taps, clicks,
latency median and p95, and the reason for each unmarked set (died too soon, late,
not armed, lock, stream gap, tap without tag). The bot log warns when fewer than
half the sets are marked for 3 minutes. Information only; it changes nothing.

### Phases

| Phase | Work | Done when |
|---|---|---|
| 0 | `record` on floors 84, 87, 89, 90, a World 1/2 floor and a dark zone; small fixtures | clips exist; refills labelled by the judge |
| 1 | Detector, `replay`, `watch`, `latency`; bar icons labelled | no missed and no false refill on every clip; shadow run agrees with the judge on >= 98 % of sets |
| 2 | Loop behind `react`, clicks off | tests pass; live on one held floor, >= 80 % of sets marked |
| 3 | Clicks: `tagged`, `both`, `hold`, off | the best arm by bars and marked sets a minute |
| 4 | `react` against `phase` on an easy floor | `TRANSMUTE_REACT_FROM` chosen from data |

**Main trial** (floors 87 and 90, >= 200 sets an arm, 3 rounds, about 12 minutes a
floor): today's settings; clicks off; react without clicks; react with clicks.

- Primary: marked sets a minute. Today 0-3; clicks off gives ~28.
- Must hold: sets a minute at least 95 % of today's (~108); no tap outside the mine;
  star taps no later than today.
- Also reported: bars a minute, Plenty-marked share, Fire taps per marked set,
  refill-to-tag median and p95, CPU of the bot process.

## Risks

| Risk | Handling |
|---|---|
| Other threads delay the loop (crosshair mode: p95 22-28 ms) | measured in phase 1; if it costs marks, move the detector to its own process |
| Zones with dark ground or dark ore | level learned per floor; dark zone in the corpus |
| Effects cover the field (rainbow, star, banners) | a frame without `on_mine` or with a jump both ways gives no refill; the icon rule still fires on the next frame |
| Bomb rotation changes selection or fire mode between gates | the selection is re-read each dark field; exposure is one set |
| Clicking before Plenty lands loses its bonus | arm `both` measures it |
| ~25 % of a core while the stream is open | open only while this mode pulses |

## Open questions

1. Does the game accept Fire taps faster than one a tick?
2. Does holding on the mine strike repeatedly, and faster than ~21 clicks a second?
3. Does every rock take the Transmuter tag, veins included?
