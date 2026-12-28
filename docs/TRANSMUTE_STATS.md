# Transmute stats: do the Transmuter pulses mark the rocks?

Owner 2026-12-28: "Create a reusable mechanism that can be turned on and collect
stats." The pulse (`TRANSMUTE_HOLD` pulse, [PULSE_CLICKS.md](PULSE_CLICKS.md))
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

**Speed.** The next set comes 1.0 s / speed after the last death and the auto bomb
lands every 1.25 s / speed. A set killed on the landing therefore leaves this
window before the next one: 76 ms at 3.30x, 108 ms at 2.31x, 144 ms at 1.73x.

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

## No offset works with clicks on: the refill follows our tap (2026-12-28, 21:08-21:19)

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
  94-99 % at 60 ms, 83-98 % at 100 ms.

So the tap has to be timed from the refill, not from the landing. Not built.
Only floor 84 was measured; yield was not compared.
