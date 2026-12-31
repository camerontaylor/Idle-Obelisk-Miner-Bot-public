### The Transmuter pulse taps on every auto-fire tick (`runtime`)

**Problem.** Below floor 73 (timing `phase`) the pulse led only every second
auto bomb. The tap time was calculated from `GAME_SPEED` and the floor, but how
often it tapped came from `TRANSMUTE_HOLD_TAP_EVERY_MS`, a fixed 607 ms from the
time the game ran at 2.06x, rounded to whole ticks. At 3.39x a tick on a World 1
floor is 369 ms, and 607 / 369 rounds to 2. Seen on floor 41: one tap every
0.77 s. `react` (floors 73+) never read the setting.

**Change (owner 2026-12-31: "delete that setting entirely").**
`TRANSMUTE_HOLD_TAP_EVERY_MS` is gone. `phase` taps once per tick; `interval`,
also the fallback for an unreadable timer bar, taps once per calculated
auto-fire period. A saved value is dropped on load (`RETIRED`).
Below floor 73 this uses up to twice as many Transmuter charges.

**Verified.** Simulated: one tap per tick at periods of 600, 528, 369 and
300 ms; the interval follows the game speed and the floor.

**Unverified.** Whether each tap marks its set at 369 ms in the game.
