# Transmute stats: do the Transmuter pulses mark the rocks?

Owner 2026-12-28: "Create a reusable mechanism that can be turned on and collect
stats." The pulse (a combo row's Transmuter pulse, [PULSE_CLICKS.md](PULSE_CLICKS.md))
taps Fire so that the Transmuter lands just before the auto-fire Plenty. The
bot's log only counts the taps it sent. This counts what they did.

## Use

- **In the bot:** set `TRANSMUTE_STATS` to `on` (Settings, Resource panel; live,
  default off; needs `INPUT_METHOD=grpc`). While the mine is on screen it
  writes one line a minute, per floor and pulse setting, to
  `temp/transmute_stats.jsonl`, and a `[TRANSMUTE_STATS]` line to the log every
  5 minutes. Read it with
  `python tools/transmute_stats.py report [--by tag|floor|hour] [--since "2026-12-28 18:00"]`.
  The tag names the pulse offset and the clicks, so changing a setting splits
  the report by itself.
- **Without the bot's help:** `python tools/transmute_stats.py run 60` measures
  for a minute. Run it from a checkout with the live bot's venv.

Both only read: no taps, no lock.

**The pulse's own record** (2026-12-29, `features/pulse_record.py`): one line a minute in
`temp/pulse_react.jsonl` while the reactive pulse or `TRANSMUTE_STATS` has the stream
open, for the timings `react` and `phase`. It adds what was sent and why not: marks per
set, delays (median, p95 of the last 50) and the reason a set missed a mark ("no tap:
late", "tap early", "died before Plenty", ...). `report --by mode` compares the timings.
A `[PULSE]` line warns once when fewer than half the sets of 3 minutes got both marks.

**The floor's times** (2026-12-29) are in the same lines, also with prediction off and for
`phase` while `TRANSMUTE_STATS` is on. Times in ms; a mean leaves out what is more than
2.5 frames off the median.

| Field | Holds |
|---|---|
| `period` | gaps between auto landings: mean `ms`, `n`, the `model`'s value, `frames` (histogram) |
| `refill` | last death to the next set, after **tagged** sets only, the same way |
| `life` | refill to death of tagged sets: mean and n |
| `used` | what the reactive loop went by last: its `refill` estimate, `aim`, `repeat`, `predict` |
| `second_taps` | gap to the Fire tap before it (20 ms steps) -> [taps, how many tagged the set] |
| `early` | taps at the refill because the predicted one before them came too early |

`report --by floor` ends with a table of model against measured; `!` marks a difference of
more than a frame (17 ms). That is a sign that the model or `GAME_SPEED` is wrong for the
floor: correct the model, do not rely on the loop's own adjustment.

## Period and refill: the model and the data (2026-12-29)

Means over all trials of 2026-12-28/29 (R: tagged sets, within 2.5 frames of the most
common value):

| Floors | Period, model | Period, measured (n) | R, model | R, measured (n) | R in frames |
|---|---|---|---|---|---|
| 39, 41 (3.36x) | 372 | 371.5 (239) | 286 | 284.3 (95) | 17 |
| 78, 79, 81, 85, 87, 96 (3.36x) | 531.5 | 531.3 (4276) | 417 | 417.8 (2598) | 25, some 26 |
| 84 (3.30x) | 541 | 541.8 (1735) | 425 | 426.2 (152) | 25 or 26 |
| 89, 90 (3.36x) | 708.6 | 708.4 (2440) | 562 | 560.2 (1666) | 33 (39 %) or 34 (61 %) |

- Period: 1.25 s / speed. **R = 0.819 x period - 18.5 ms**, about 1.02 s / speed - 18 ms
  (`hold_phase.refill_s`), a line through these four points, at most 2 ms off. The
  earlier rule, 1.0 s / speed, is 7-13 ms off on the outer floors. Not measured: 0.75x
  floors of World 1 and 2, floors above 96.
- Use means. Every value is a whole number of frames, so a median misleads: floor 41 gives
  a median period of 367 ms, the mean is 372.
- On floor 90 33 and 34 follow each other almost at random (1249 pairs).
- `hold_phase.REFILL` (0.773 periods, floor 2) belongs to the older hold timing and is unchanged.

**When a tap marks** (clips of floors 20, 84, 87, 90, 96): the icon shows on the very frame on which
the Fire button goes dark, 36 of 36. A press that shows on the refill's own frame marks
nothing: 0 of 9 on clips (floor 90 eight, floor 95 one). The trials fit that: of 67 on floors 87 and 90, 49 had no icon
within 100 ms, and the other 18 match the second tap's icon 6 frames later. The button stays dark for 5-6
frames after a 25 ms press, 10-11 after 100 ms, and hides the press of a second tap.

| Command | Does |
|---|---|
| `record FLOOR SECONDS --out X.clip` | lossless clip of the rock field and bomb panel |
| `replay CLIP... [--clicks]` | detector, decisions and ms a frame over clips (also raw `.bin`) |
| `watch SECONDS [--clicks]` | live shadow: what the bot did, what the reactive loop would send |
| `trial --arms old,off,fast,react-off,react --out DIR` | rotates arms by settings and combo rows, restores them; after a crash `trial --restore --out DIR` |

`trial` changes the running bot's settings; the others send nothing.

## What is measured

The emulator pushes every frame the game draws (`streamScreenshot`, 60 a
second, `emu_grpc.ScreenshotStream`). `features/transmute_stats.Tracker` reads:

| Signal | Where | Meaning |
|---|---|---|
| timer bar drops to empty | `hold_phase.read_fill` | the auto bomb lands |
| Fire button darkens (mean red 157 -> 115, ~160 ms) | `FIRE_ROI` | the hand bomb lands, on the same frame as its icons |
| dark share of the field drops by 2 % or more in one frame | `DARK_ROI` | the refill: a new set |
| Transmuter icons on the rocks | `transmute_marks.count_icons` | the marks |

Every Transmuter tap gets one result:

- **marked**: icons came up within 100 ms.
- **empty**: the set was dead. `early_ms` is how much later the next set came.
  Small values mean "slightly too early", the case an offset can fix.
- **again**: the set carried the Transmuter's icon already. Common on floor 96,
  where one tough vein rock outlives its set for many seconds.
- **missed**: live, unmarked rocks, and no icon.

Every set counts as marked, hit by the auto bomb (a landing after its refill and
not after its death), or neither.

The resource panel is the second witness: bars come only from marked rocks, and
their rows fade out when none come in. `panel_with_bars` is the share of reads
(5 a second) that show a bar row. The panel now shows bare four-digit totals
("112.8e12"), so a pickup below the last digit is invisible: use the share and
the rise over minutes, not single pickups. A floor whose icons are not in
`images/resource_panel/` reports "bar rows unknown"; only the Roman Arena icons
and the older ones are labelled.

**Cost** (saturn, 2026-12-28): about 25 % of one core, half of it receiving the
pixels. The shared-memory transport (`ImageFormat.transport` MMAP) receives the
same 59 fps for 3 % instead of 12 %, but the emulator warns of torn frames, and
half a refill would be read as an event. Not used. Its file must lie in a
directory the emulator allows (`/private/tmp` is one).

## Earlier tests and why they misled

- `tools/mark_detector.py track` (2026-12-16) scored 145 of 150 clears marked,
  before the clicks existed.
- Its `count_labels` accepted any white value label with blue and pink pixels
  below it. Plenty's icon has both, so Plenty hits counted as Transmuter marks,
  and the four-digit notation split the labels, so real marks were missed.
  `count_icons` replaces it, also in `mark_detector`, `click_trial` and the
  `TRANSMUTE_HOLD_CLICKS_GATE=marks` gate (off live).
- The click trials (2026-12-20) measured sets per minute. The panel was too
  noisy for yield, so lost marks were not seen.

## First results (2026-12-28, `pulse@phase-40+c4d40w360x`, short samples)

| Floor | Time | Taps | Marked | Sets with neither mark |
|---|---|---|---|---|
| 84 (Roman Arena) | 12 s | 16 | 1 (6 %) | 33 % |
| 78 | 10 s | 18 | 11 (61 %) | 18 % |
| 78 | 35 s of tapping | 54 | 42 (78 %) | 3 % |

Why floor 84 loses them, frame by frame:

- The next set comes a steady 433 ms after the **last rock of the old one dies**,
  not after the auto landing. The period is about 546 ms.
- Killed on the landing, the next set is back ~113 ms before the next landing,
  and a pulse at -40 ms hits it.
- On floor 84 Plenty leaves rocks alive and the clicks finish them ~100 ms later.
  The set is then back only ~13 ms before the landing: the pulse is 16-52 ms too
  early (14 of 15 lost taps), and some sets come back on the landing frame itself
  and miss Plenty too.

This is the "phase-shift risk" of [PULSE_CLICKS.md](PULSE_CLICKS.md).

## Timing trial, floor 84 (2026-12-28, 18:54-19:07)

**Speed.** The next set comes about 1.02 s / speed - 18 ms after the last death
("Period and refill" above) and the auto bomb lands every 1.25 s / speed. A set killed on the landing therefore leaves this
window before the next one: 87 ms at 3.30x, 116 ms at 2.31x, 149 ms at 1.73x.

**Three arms, alternating every minute** (220 s each):

| Arm | Taps | Marked | Taps per landing |
|---|---|---|---|
| offset -40, clicks (live) | 45 | 26 (58 %) | 0.12 |
| offset -15, clicks | 35 | 17 (49 %) | 0.09 |
| offset -40, no clicks | 104 | 71 (68 %) | 0.29 |

Too few taps to rank the arms. The pulse itself was the bottleneck: with the
live settings 25 of 393 sets were marked, mostly because no tap went out. While
the bomb counts are green (free Cherry charges) the pulse waits for a Battery
Fire All, at most one every 30 s (`transmute_hold._cherry_spend`, owner
2026-12-19). With today's bomb recharge they are green nearly all the time: all
64 clean "waiting" frames sampled had nothing else in the way. (Changed the same
day: `transmute_hold._cherry_inline`. Repeat the arms with it.)

**Which lead is safest** (replay on 538 recorded sets, 12 ms of tap jitter): the
share of sets a tap would have found alive before the landing.

| Lead on screen | 5 ms | 10 | 15 | 20 | 25 | 30 | 40 | 50 | 60 |
|---|---|---|---|---|---|---|---|---|---|
| with clicks (53 sets) | 66 % | 78 | 87 | 89 | 91 | 87 | 82 | 75 | 68 |
| all (538 sets) | 66 % | 79 | 87 | 92 | 94 | 94 | 92 | 89 | 84 |

20-30 ms on screen is best. Offset -40 lands 50 ms ahead on screen (median of 94
taps, sd 9 ms), so that is an offset of about -10 to -20. A replay, not a
result, and **wrong with clicks on**: it assumed the refill stays put when the tap
moves. See the next section.

## No offset alone works with clicks on: the refill follows our tap (2026-12-28, 21:08-21:19)

Floor 84, five arms in rotation, up to 60 taps an arm a round, samples up to
21:19:39 (the floor claim changed after that):

| Arm | Taps | Marked | Empty field |
|---|---|---|---|
| offset -40, clicks at 40 ms (live) | 127 | 3 (2 %) | 124 |
| offset 0, clicks at 40 ms | 132 | 2 (2 %) | 119 |
| offset +10, clicks at 40 ms | 181 | 4 (2 %) | 151 |
| offset -15, clicks at 0 ms | 181 | 6 (3 %) | 154 |
| offset -15, no clicks (delay 400) | 180 | 53 (29 %) | 118 |

- With clicks the last rock dies a median 133-150 ms after our own Transmuter
  **tap** in every arm. Inferred cause: the clicks do the killing, and they cannot
  start before that tap is released plus the input gap (so "0 ms" was not earlier).
- The refill comes 417-433 ms after that, which is 17-34 ms after the **next** tap.
  Move the offset and the refill moves with it.
- Without clicks a set lives ~183 ms, a cycle is ~616 ms and drifts against the
  ~543 ms landings, so a tap tied to the landing meets a live set only by chance.
- Share of sets still alive after the refill, all arms: 96-100 % at 40 ms,
  94-99 % at 60 ms, 83-98 % at 100 ms. (Floor 90 is lower: 79 % at 60 ms when
  pulsing every other tick, 2026-12-29.)

So the tap has to be timed from the refill, not from the landing. Not built.
Only floor 84 was measured; yield was not compared.

## Clicks, press length and pulse rate tried (2026-12-29, floors 87, 89, 90)

The owner's report: the top-right panel mostly shows no bar rows, so marks are rare.
Confirmed. On floor 87, 2 of 159 taps marked anything, and both marks appeared
533 ms after their tap, i.e. they came from the next tap.

**The invariant.** Measured per floor, with clicks on: the rocks die `d` ms after
our own Transmuter tap, the next set appears `R` ms later, and the taps repeat at
the auto-fire period `P`. The new set beats the next tap only when `d + R < P`:

| Floor | P | d | R | d + R - P | d must be under |
|---|---|---|---|---|---|
| 84 | 547 | 150 | 433 | +36 ms | 115 ms |
| 87 | 533 | 150 | 417 | +34 ms | 116 ms |
| 89 | 702 | 150 | 566 | +14 ms | 137 ms |

`d` is measured from our tap, so the offset shifts the death and the refill with
it and the sum never changes. That is why no offset helps by itself; a smaller `d`
does (next section).

**Arms tried, share of taps that marked rocks** (45-90 taps an arm, alternating):

| Arm | Floor 87 | Floor 90 |
|---|---|---|
| live (4 clicks at 40 ms, every tick) | 0-3 % | 10 % |
| 2 clicks | 7 % | - |
| 1 click | 2 % | - |
| clicks off (delay 400) | 33 % | - |
| Fire press 30 ms / 20 ms | 1 % / 5 % | - |
| every other tick (1250 ms) | - | 8 % |
| every other tick, clicks at 0 ms | - | 10 % |

- Shortening the Fire press does not move `d`: the clicks are timed from the
  Plenty landing (`CLICKS_DELAY_MS`), not from the tap, and the set needs about
  two clicks, so it dies ~150 ms after the tap whatever the press length.
- Pulsing every other tick does not help either. Sets still cycle at about one a
  tick there (84 a minute against 82). Why is not established.
- Switching the clicks off raises the share, and costs less than first thought:

| Floor | Clicks | Sets a minute | Marked sets a minute |
|---|---|---|---|
| 84 | on (live) | 108 | 3 |
| 84 | off | 93 (-14 %) | 29 |
| 87 | on (live) | 109 | 0 |
| 87 | off | 91 (-17 %) | 28 |

  Floor 87 is one round of ~28 s an arm; floor 84 three rounds. Bars were not
  compared (the panel's bar icons are not labelled on floors 87-90).

Clicks off also costs Plenty: it hit live rocks on 34-36 % of the sets instead of
81-90 % (floors 84 and 87), because the clicks are what keeps the sets in step with it.

## What works: a short Fire press, clicks at the landing and offset -15 together (2026-12-29)

Fire press / click delay / offset: old 100 / 40 / -40, new 25 / 0 / -15. Inputs are
serial: clicks cannot start before the Fire press lifts, and a short press gains nothing
while the clicks wait 40 ms. So each change alone showed nothing, and testing them one at
a time gave the wrong conclusion that no clock setting helps.

Share of sets with both marks, and such sets a minute (up to 80 sets a run, arms rotating;
clicks 4, from floor 90 3):

| Floor | Old | Clicks off | New | Sets, new |
|---|---|---|---|---|
| 78 | 87 %, 102 | 81 %, 95 | 77 %, 86 | 52 |
| 85 | - | 39 %, 41 | 98 %, 112 | 80 |
| 87 | 3 %, 4 | 27 %, 27 (15 sets) | 80 and 88 %, 88-98 | 49 + 73 |
| 90 | 27 %, 23 | 21 and 24 %, 16-18 | 89, 86 and 72 %, 71-74 | 71 + 156 |

- Offset -5 on floor 85: 87 % (218 sets). Offset -30 on 87: 68 % (60 sets).
- Most rows are one or two runs; 78 is a single run an arm. The bot was restarted during
  the first run on 87 (73 sets).
- Most sets missed on 87 and 90 had no Fire tap at all. Why is open.
- Live from 2026-12-29 13:00 to 15:47; since then the reactive pulse runs on floors 73 and up and
  these settings are its fallback ([TRANSMUTE_REACT_PLAN.md](TRANSMUTE_REACT_PLAN.md), "Live results").
