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
- **again**: the set carried the Transmuter's icon already. Common on floor 90,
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
Not changed: the pulse offset and the clicks are owner settings. Worth
comparing with this tool: a later `TRANSMUTE_HOLD_PULSE_OFFSET_MS` (-15), an
earlier or no click burst on floors where Plenty does not kill in one hit.
