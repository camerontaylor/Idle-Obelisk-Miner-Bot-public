# Inverted transmute hold (design, not built)

Owner 2026-12-12: "Have an agent design a new mechanism like the auto plus
intermittent click. But inverted. Auto fire transmute and manual fire either
BoP or veinmorpher. We can experiment with timing between manual fires to see
what produces the most (trying to have trans apply and the clear close to
auto speed.) Experimenting can wait until we are finished the jungle vein
upgrade."

Status: design only. No code, no live experiment and no enabling until the
owner says the Jungle vein upgrade is done. Placement checked against the
bomb table of phase 3a (`arch/p3a-bomb-table-shadow`,
`features/policy/autofire.py`); to be checked again against phase 3c
(`arch/p3c-bomb-cutover`) by the coordinator.

## 1. What exists today (the "long" hold)

`TRANSMUTE_HOLD=long` (adopted 2026-12-12, `TRANSMUTE_HOLD_MIN_FLOOR` 60):
Bomb of Plenty on the game's auto-fire, the Transmuter selected in the bomb
panel's slow fire mode and **Fire held** by `features/transmute_hold.py`
(`core.tapper.hold_until`). Trial result (floor 65, 2026-12-11/12, details in
DEVELOPMENT_NOTES "Transmute hold"): Transmuter-level bars plus 40-65 % more
ore than Plenty alone, so both marks apply. 100 ms Fire taps in slow mode
(`pulse`, `alternate`) fired the Transmuter only now and then.

## 2. The inverted mechanism

- **Auto-fire slot:** the Transmuter (bars; 25 % chance to apply a Plenty
  stack).
- **Hand fire:** Plenty (ores) or the Veinmorpher (veins), selected in the
  bomb panel and fired with the Fire button every
  `TRANSMUTE_HOLD_HAND_EVERY_MS`, one charge per press.
- **Aim:** every rock set gets a Transmuter mark (bars), the hand bomb is
  spent at a sweepable rate rather than at the auto rate, and floors clear
  close to the auto pace (tick 1.25 s; bombs and drones take about 1.25x as
  long as clicks, so the hand fire must not add destructive clicks).

How a hand fire works while another bomb is on auto-fire, from the docs and
code (AUTOPLAY "bomb panel"; `floors.manage_autofire`):

- Selecting a bomb slot (gold frame, `bomb_select.selected_at`) does **not**
  change the auto-fire slot. The auto-fire slot follows the selection only
  while auto-fire is off, and the bot changes it only through
  `manage_autofire` (Stop, select, Auto).
- The fire-mode button (658,1328) cycles Fire All / rapid / slow. Owner: one
  click fires one charge; held in slow mode, Fire fires one per 1.25 s (the
  auto rate); held in rapid mode, hundreds per second. Fire All: the first
  tap arms, the second fires every charge.
- So a hand fire is: the hand bomb selected + slow mode verified on a frame
  newer than the last active input (the transmute-hold rule), then one
  press on Fire (658,1413). Slots: Plenty (320,1231), Veinmorpher
  (591,1131), Transmuter (681,1231).

### Press length

The trial showed 100 ms taps in slow mode fire rarely. The press therefore
gets its own setting, `TRANSMUTE_HOLD_HAND_PRESS_MS`, default 1300 (one slow
tick plus margin, so a press yields exactly one charge if slow mode fires on
the tick). Open question 1 below decides the final default; if one quick
click fires one charge by hand, a short press is enough.

## 3. Open game questions (check by hand, bot paused)

1. With the Transmuter on auto-fire and Plenty selected in slow mode: does
   **one quick click** on Fire drop Plenty by exactly one? If not, what is
   the shortest press that does (try 300 ms, 700 ms, 1300 ms)?
2. Does a hand-fired bomb land at once, or on the next slow tick?
3. Does a hand fire delay or reset the auto-fire tick of the Transmuter?
4. Same rock set: do a Transmuter mark and a hand Plenty mark **both** apply
   (the long trial says yes for the reverse roles), whichever lands first?
   Same question for the Veinmorpher.
5. Is a hand fire on a floor that clears within one tick (the "instant"
   floors, owner note: may depend on debuffs) wasted?
6. With the Transmuter's own 25 % Plenty proc, how much does hand Plenty add
   (the trial below measures it)?

## 4. Settings: one switch with modes

The owner's mode switch stays `TRANSMUTE_HOLD`; the inverted variant is a
new choice, not a second switch (coordinator, 2026-12-12):

| Setting | Values | Default | Meaning |
|---|---|---|---|
| `TRANSMUTE_HOLD` | off, long, pulse, alternate, **inverted** | long (live) | `inverted`: Transmuter on auto, Plenty / Veinmorpher by hand |
| `TRANSMUTE_HOLD_HAND_BOMB` | auto, plenty, veinmorph | auto | `auto`: the Veinmorpher where its row qualifies (`bp.veinmorph`: in excess, or a floor inside the star preference, at most `STAR_MAX_FLOOR`, at least `VEINMORPH_MIN_FLOOR`), else Plenty |
| `TRANSMUTE_HOLD_HAND_EVERY_MS` | 300-60000 | 2500 | time between hand fires (the sweep variable) |
| `TRANSMUTE_HOLD_HAND_PRESS_MS` | 100-3000 | 1300 | length of one hand press (see 2, open question 1) |

### Which mode on which floor: bands (coordinator 2026-12-12)

`long` is for deep floors (owner: `TRANSMUTE_HOLD_MIN_FLOOR` 60, few bars
below), `inverted` for low floors (owner: floor 2, "seems like we will be
there a lot for ores"). One shared minimum floor cannot serve both, so the
floor picks the mode from a band list, data rather than a second switch:

| Setting | Values | Default | Meaning |
|---|---|---|---|
| `TRANSMUTE_HOLD_BANDS` | `from:mode,...`, e.g. `60:long,1:inverted` | migrated (below) | per read floor, the band with the highest from-floor <= floor wins; below every band: off |

- `TRANSMUTE_HOLD` stays the master switch: `off` turns every band off.
  Otherwise the band for the read floor gives the mode; with no bands set,
  `TRANSMUTE_HOLD` applies from `TRANSMUTE_HOLD_MIN_FLOOR` (legacy).
- Migration: `TRANSMUTE_HOLD_MIN_FLOOR` becomes a deprecated alias.
  `TRANSMUTE_HOLD=long` + `MIN_FLOOR` 60 (live) == `60:long`, so the owner's
  current behaviour survives unchanged; adding `1:inverted` later enables the
  low floors.
- Validation: modes from the `TRANSMUTE_HOLD` choices (not `off`),
  from-floors 1-999 and unique; registry `floors` section, `LIVE_KEYS`, a
  WebUI text field; later a strategy tuning field.
- The bands are rows of the bomb table's `_transmute_hold`: the table reads
  the band for the exact floor; a guessed floor keeps what is applied
  (guard 1), as everywhere else.

All keys go in the registry (floors section), `LIVE_KEYS` (read at call
time), the WebUI form, and in the strategy record as tuning fields once
phase 2 owns the settings. The modes are exclusive by construction: one
band per floor, one worker.

## 5. Place in the bomb decision

Phase 3a table (`features/policy/autofire.py`), top row wins: prestige,
target farming, Grainbow hunting, 3x Exp buff, contract floor, star floor,
value rows, off; then `_transmute_hold`, then guards.

- **Auto-fire slot.** `_transmute_hold` gets the mode: with `inverted`,
  wherever the pick is a resource bomb ("early", Plenty, Transmuter) and the
  Transmuter and the hand bomb both have charges, the slot answer is
  `transmuter` (with `long` it stays `plenty`). Same exceptions as today:
  not while Grainbow hunts, guessed floors keep what is applied, the 3x
  Exp buff row and the prestige's forced bomb still win, guards last.
- **Veinmorpher picks** (coordinator 2026-12-12): the mode reshapes only
  resource picks (early, Plenty, Transmuter). A Veinmorpher pick from the
  value rows stays a Veinmorpher on auto-fire. The hand bomb may be the
  Veinmorpher only with `TRANSMUTE_HOLD_HAND_BOMB=veinmorph` (or `auto` where
  `bp.veinmorph` qualifies) and only where the rows already chose a resource
  pick. Converting Veinmorpher picks would be a bomb-order row in the
  strategy, not a hold option (owner question A, default until answered).
- **Hand output** (coordinator 2026-12-12): the decision carries *what*, not
  *how*. One field for both holds, journaled:
  `Decision.hand = {"bomb": "transmuter"|"plenty"|"veinmorph",
  "style": "hold"|"press"}` or None. `long` -> slot `plenty`, hand
  `{transmuter, hold}`; `inverted` -> slot `transmuter`, hand
  `{plenty|veinmorph, press}`. Timing (`TRANSMUTE_HOLD_HAND_EVERY_MS`,
  `_HAND_PRESS_MS`, `_MIN_FLOOR`) stays worker-side tuning read at call
  time (`LIVE_KEYS`), later a strategy tuning field. The worker never
  chooses the bomb; it acts on `hand` only. Phase 3c adds `hand` to the
  Decision and expresses the long hold through it.
- **Legacy path until 3c:** if code comes before the cutover, it lives in
  `floors.manage_autofire` next to `transmute_hold_pick` behind the
  off-by-default mode, with the matching row in the shadow table so the
  cutover carries it (coordinator).

## 6. The worker (mode `inverted`)

Same safety rules as `long` (`features/transmute_hold.py`):

- gates: the band for the read floor is `inverted`, not paused,
  action lock free, no workflow waiting, no rainbow, the Transmuter shown on
  auto-fire with Stop, the hand bomb stocked;
- setup (action lock, non-blocking, at most every 20 s): open the panel,
  select the hand bomb, cycle the mode button to slow;
- **hard gate** (coordinator 2026-12-12): never press Fire unless the
  **slow** icon is verified on a fresh frame (newer than the last active
  input) together with the hand bomb's selection frame. In Fire All mode one
  press arms and the next spends every charge; in rapid mode a press fires
  hundreds. Unknown, rapid or Fire All -> no press, setup instead. Tests:
  a press is refused for each of those three mode readings;
- presses are passive input (`hold_until` with a fixed length); frame reuse
  as in pulse/alternate;
- the cycle runs from the start of the step, as fixed for pulse/alternate.
- The bomb rotation (Fire All every 10 min) and other workflows undo the
  selection; the next setup redoes it.

## 7. Measurement

- `transmute_hold.status()` tags the resource panel rows with the mode, the
  hand bomb and the interval, e.g. `inverted:plenty@2500:firing`, so
  `tools/resource_rates.py --by strategy` separates every sweep point; the
  `autofire` column shows `transmuter`.
- The 5-minute summary adds hand fires, presses skipped, the measured
  interval and the stock first -> last of the Transmuter and the hand bomb.
- Clear pace: open. The panel's pickup bursts per minute (`bursts`) are a
  proxy for rock sets cleared; a direct clear counter (frame diff of the
  rock field) would be better and is a separate watcher if needed.

## 8. Trial plan (after the Jungle vein upgrade, owner go)

Main floor: **2** (owner 2026-12-12: "This is intended for low floors. Say
2 (seems like we will be there a lot for ores). Afterwards we can also
briefly trial against 65 to compare to previous."). Baselines and the
interval sweep run on floor 2; a short comparison follows on 65 against the
earlier long / Transmuter results.

Driver: `~/scratch/th-trial/driver.py` pattern (25 engaged min or 38 wall
min per point). The trial floor is held with `DEEP_HOLD_FLOOR` (2, then 65;
0 since 2026-12-12): the driver sets it and the bands (`1:inverted` for the
floor 2 runs) at the start, and at the end restores `DEEP_HOLD_FLOOR` 0,
`FLOOR_PRIORITY` delve_stars, `STAR_PREFER_ZONE` valley+stone and the
`TRANSMUTE_HOLD*` keys to what they were (read them first, restore those
values). Force as in the long trial if the policy rarely picks a resource
bomb there.

| Run | Mode | Hand bomb | Interval (ms) | Floor | Drones |
|---|---|---|---|---|---|
| baseline 1 | off (Transmuter on auto only) | - | - | 2 | paused |
| baseline 2 | off (Plenty on auto only) | - | - | 2 | paused |
| baseline 3 | long | - | - | 2 | paused |
| 1 | inverted | plenty | 1250* (continuous) | 2 | paused |
| 2-4 | inverted | plenty | 2500, 3750, 5000 | 2 | paused |
| 5 | inverted | plenty | best of 1-4 | 65 | running |
| compare | long, Transmuter only | - | - | 65 | earlier results (2026-12-11/12) |

Floor 2 is in the Grainbow range (`BOMB_GRAINBOW_MAX_FLOOR`): Grainbow
hunting must be off for the trial, or the hold stands down (its exception).
If the force (`TRANSMUTE_HOLD_FORCE` hold_floor with `DEEP_HOLD_FLOOR` 2) is
used: it excludes target farming and a real star park (coordinator
2026-12-12), so the `target_upgrade` workflow stays off for the trial, and
the force drops while a star buff parks the miner (targets yield to the buff,
2d21469, but the buff park still wins). Those minutes count as not engaged.
The legacy gate (`floors.transmute_force_here`) and the 3c table rule
(46f93fe, the force survives a Deep Delve contract claim) agree.
Veinmorpher runs (a star floor with veins) are left out until question A is
answered.

\* 1250 ms with the default 1300 ms press means back-to-back presses, so the
hand bomb is in effect held continuously (the mirror image of `long`). That
is on purpose as the upper end; a 1250 ms point with a short press (300 ms)
can be added once open question 1 is answered.

Drones: with `DRONE_PAUSE_BELOW_FLOOR` 55 (live since 2026-12-12) the drones
are paused on floor 2 and run on 65. Drones interfere with the auto bomber,
so compare floor 2 runs only with each other and floor 65 runs only with
each other.

Instant floors (open question 5) are central on floor 2: it probably clears
within one tick, so a hand press may land on rocks that are already gone, and
the clear pace rather than the marks may decide. Measure it per run: rock
sets cleared per minute. The panel's bursts/min is the proxy available now;
if it is too coarse on floor 2, a small watcher counting full-field changes
on the star stream frames comes first (read only, no lock).

Compare bars, ores and veins rise/min and bursts/min per run; the cost in
charges from the summary. A point wins if it keeps Transmuter-level bars
and the ore (or veins) of the long hold while spending less of the hand
bomb, at a clear pace close to plain auto-fire.

## 9. Owner questions

A. Should Veinmorpher picks also become Transmuter auto + hand Veinmorpher?
   Default until answered (coordinator): no; that would be a strategy
   bomb-order row, not a hold option (5).
B. Answered 2026-12-12: floor 2 first, then a short comparison on 65.
