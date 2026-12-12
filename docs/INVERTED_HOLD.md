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
  `TRANSMUTE_HOLD_HAND_EVERY_MS`, one charge per press (owner 2026-12-12:
  "allow veinmorpher to be used in place of BoP in the combination with
  transmuter, now that we have established functionality").
- **No other clears** (owner 2026-12-12): the game option "Make Transmuter
  Bomb Do No Damage" is on (owner: always) and the drones are paused on low
  floors (`DRONE_PAUSE_BELOW_FLOOR` 55), so the Transmuter only marks and
  **the hand Plenty is the only thing that clears a rock set**: Plenty marks
  every ore it hits, which is all of them, and kills them at once. Floors
  that clear "instantly" are therefore not a waste for this mode.
- **Aim:** every rock set gets a Transmuter mark (bars) before the hand
  Plenty clears it (ores), at a clear pace close to the auto tick (1.25 s).
  The interval is the clear pace: one press, one rock set.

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

Owner 2026-12-12: one quick click fires one charge (the same short tap the
bot uses for other UI), it lands at once, and only a hold then fires per
tick. `TRANSMUTE_HOLD_HAND_PRESS_MS` stays a setting but defaults to a normal
UI tap (`TAP_HOLD_MS`, 100 ms).

Discrepancy to settle at the start of the trial: in the 2026-12-11/12 trial
(`pulse`, Plenty on auto) 100 ms taps in slow mode moved the Transmuter count
little (92 taps in 5 min, count at its cap) and gave 15-40 % of the bars of
`long`. Refills near the cap may hide the spending; the first trial step
presses N times with the stock below the cap and compares the count drop
with N.

## 3. Game answers (owner observation 2026-12-12)

1. One quick click on Fire in slow mode fires exactly one charge (see
   "Press length" for the trial discrepancy).
2. A hand-fired bomb lands at once; held, it then fires per tick.
3. A hand fire does not disturb the Transmuter's auto tick; only the order
   between the two is unpredictable.
4. Both marks apply on the same rock set; all marks are independent. The
   Transmuter itself applies a Plenty mark 25 % of the time.
5. Instant floors are no waste here: with the Transmuter doing no damage
   and the drones off, the hand Plenty is the only clear (section 2).
6. Plenty marks every ore it hits (all of them) and kills them at once.

What stays open is timing: the order of the Transmuter tick and the press
is unpredictable (3), so a press may clear a new rock set before the
Transmuter has marked it, which loses that set's bars. The interval sweep
measures how often; a later refinement could press only after a Transmuter
mark is seen on the new set.

## 4. Settings: one switch with modes

The owner's mode switch stays `TRANSMUTE_HOLD`; the inverted variant is a
new choice, not a second switch (coordinator, 2026-12-12):

| Setting | Values | Default | Meaning |
|---|---|---|---|
| `TRANSMUTE_HOLD` | off, long, pulse, alternate, **inverted** | long (live) | `inverted`: Transmuter on auto, Plenty by hand |
| `TRANSMUTE_HOLD_HAND_BOMB` | plenty, veinmorph, auto | plenty | `auto`: the Veinmorpher where its table row qualifies, else Plenty (owner 2026-12-12, question A: yes) |
| `TRANSMUTE_HOLD_HAND_EVERY_MS` | 300-60000 | 750 | time between hand presses = the clear pace (measured 2026-12-12, section 10) |
| `TRANSMUTE_HOLD_HAND_PRESS_MS` | 50-3000 | 100 | length of one press: a normal UI tap (owner: one quick click fires one charge) |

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
- Legacy path: since da87107 the Plenty swap in `bp.transmute_hold_pick`
  applies only where `floors.transmute_hold_here(exact)` is true (hold on,
  read floor >= `TRANSMUTE_HOLD_MIN_FLOOR`). Before, it swapped on every
  floor while the worker held only from 60, so below 60 Plenty went on
  auto-fire with no Transmuter. With the bands, `transmute_hold_here`
  returns the band's mode for the read floor, so the slot rule and the
  worker follow the same band.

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
- **Veinmorpher picks** (owner 2026-12-12, question A: yes): where the
  value rows pick the Veinmorpher and `TRANSMUTE_HOLD_HAND_BOMB` is
  `veinmorph` or `auto`, the inverted mode answers slot `transmuter` + hand
  `{veinmorph, press}` (both stocked). Resource picks take hand Plenty (or
  the Veinmorpher with `veinmorph`). Same press safety: a fresh frame with
  the Veinmorpher selected (591,1131) and slow mode. A hand Veinmorpher
  clears like hand Plenty, so the drone and Chain pause on inverted floors
  apply the same way.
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

- **drones** (owner rule 2026-12-12, all modes): drones must be on whenever
  a workflow takes the game away from the mine screen, or the no-damage
  Transmuter only wastes charges while away (the automator builds the hook
  at the common "leave the mine" point; live since 1a492fc). On return the
  worker checks the drone state before every press, without a capture:
  `floors.drones_wanted(floor, exact)` ("paused" / "running" / None on a
  guessed floor) and `floors.drones_paused()` (the toggle as last seen,
  read after each auto-fire check and after the hook). Wanted "paused" and
  paused: press. Wanted "paused" but not paused: the leave hook resumed
  them and the re-pause is pending, so no press. Wanted "running": drones
  run on purpose (floor >= 55); the mode then is not the hand-clears-only
  case, and the worker presses as on floor 65;
- **exception needed in `drones_wanted`** (automator, da87107): it now
  returns "running" whenever the Transmuter is the applied auto bomb (owner:
  the Transmuter does no damage, so paused drones would clear nothing).
  Under the inverted band that is wrong: the hand Plenty does the clearing
  and drones must stay paused. So `drones_wanted` takes the hold mode for
  the floor (`transmute_hold_here`), and the Transmuter rule is skipped
  while the band is `inverted`. Test: floor 2, applied transmuter, band
  inverted -> "paused"; band off -> "running";
- **Chain bomb paused** on inverted floors (fast tests 2026-12-12): the Chain
  bomb runs below `CHAIN_RUN_FLOOR` and clears rock sets on its own, so the
  hand Plenty is no longer the only clear. The phase 4c Chain table needs an
  inverted-floor exception like the drones (Chain paused while the floor's
  band is `inverted`). Its toggle (525,1332) shows only with the Chain bomb
  selected, so the worker checks it at setup, not per press;
- re-pause on the mine edge: **planned (automator)**, before the trial.
  Today the re-pause waits for the floor_manager auto-fire step (~30 s in
  practice plus queue delays), so after every menu visit the drones clear
  rock sets for up to that long and the worker waits. The plan: a
  return-to-mine edge that queues floor_manager urgently (as
  star_buff_start does), plus a direct toggle when drones_wanted says
  paused and the toggle is running;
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
- **no frame reuse** (coordinator 2026-12-12; live worker 0a84289): every
  press gets its own fresh frame, captured for that press, showing the hand
  bomb selected and the slow icon. The bomb rotation (Fire All every 10 min)
  and other workflows can change the mode or the selection, so a reused
  frame could fire in Fire All (the whole stock) or the wrong bomb. Test:
  every press has a fresh frame (as `test_every_fire_tap_has_a_fresh_frame`);
- presses are passive input (`hold_until` with a fixed length): dropped if
  any active input went out after that frame;
- the cycle runs from the start of the step, capture included (about 0.2 s
  of each cycle), so 1250 ms stays reachable.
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
| 0 | inverted | plenty | press count check (N presses, stock below cap) | 2 | paused |
| 1-4 | inverted | plenty | 1250, 1500, 1875, 2500 | 2 | paused |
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
Veinmorpher runs (question A: yes): a star floor with veins, reached safely
(panel-verified), hand Veinmorpher at the best Plenty interval and "press on
mark"; the mark detector shows per set whether the Transmuter marked it, and
the frames show whether a Veinmorpher mark and a Transmuter mark both apply.

The measured auto period is 0.71 s and the field cycle ~0.75 s (section 10),
so the sweep is centred there, not on the wiki's 1.25 s.
Floor 65 has drones running, so its clears do not come from the hand Plenty
alone; it is a comparison point only.

Drones: with `DRONE_PAUSE_BELOW_FLOOR` 55 (live since 2026-12-12) the drones
are paused on floor 2 and run on 65. Drones interfere with the auto bomber,
so compare floor 2 runs only with each other and floor 65 runs only with
each other.

Clear pace: on floor 2 the hand Plenty is the only clear (section 2), so
rock sets cleared per minute should follow the interval. Measure it per run
to confirm, and count rock sets cleared before a Transmuter mark (lost
bars). The panel's bursts/min is the proxy available now; if it is too
coarse, a small watcher counting full-field changes on the star stream
frames comes first (read only, no lock).

Compare bars and ores rise/min and bursts/min (clears) per run, and the
charges spent from the summary. A point wins if it keeps Transmuter-level
bars and Plenty-level ores at a clear pace close to the auto tick, for the
fewest charges.

## 9. Owner answers (2026-12-12)

A. Yes (2026-12-12): the Veinmorpher may replace Plenty as the hand bomb
   (section 5).
B. Floor 2 first, then a short comparison on 65.
Game questions 1-6: section 3.

## 10. Fast test results (2026-12-12, owner-authorised)

Floor 2, Transmuter on auto (no-damage option on), hand Plenty in slow mode,
drones, Chain bomb and floor Auto off, only the 2x game-speed item active.
Driver: `~/scratch/th-trial/fast/fast_test.py` (scratch, not committed);
recorder: `tools/tick_recorder.py`. Gates: an exact floor-panel reading at
setup and after every interval; on every press frame floor Auto off, no
floor-change banner, Plenty selected, slow mode; the bot's pause on.

- **Auto period 0.71 s** from Transmuter charge counts with the recharge
  (0.26/s) measured with auto-fire off: 0.70 / 0.74 / 0.714 s (40 / 30 /
  90 s windows). The wiki's 1.25 s at 2x would be 0.625 s; the game gives
  about 1.75x.
- **Nothing else clears**: 0 ore ticks in 90 s without presses (once the
  Chain bomb was paused). Each hand Plenty clears one rock set.
- **Field cycle ~0.75 s**: 700 ms presses gave 0.99 clears per press and
  1.34 clears/s; 400 ms gave the same 1.34 clears/s with 42 % of the presses
  on an empty field.
- **An empty-field press apparently spends no Plenty**: at 400 ms Plenty
  fell 31 in 44.9 s; with the below-cap recharge from the first session
  (+0.70/s) that is ~62 spent for 60 clears and 103 presses.
- **Not measured**: per-set Transmuter misses. Bar stocks on floor 2 are
  ~1e10 at 3 significant digits, and bar-row presence (65-72 %) does not
  separate the intervals. The 500-1000 ms tick counts are not usable: the
  ore stockpile grew to ~3.8e7 during the session, which hides one clear's
  ore; a rerun needs Craft All before every interval.
- The look-based floor check (`detect_floor.judge`) misreads floor 2 during
  fast clears and while marked rocks wait; it is logged only, not a gate.

Recommended interval: **750 ms**, one press per field cycle, matching the
0.71 s Transmuter period. Faster gives no more clears; slower loses clears
linearly. Whether each set gets its Transmuter mark before the press is the
open question for the on-rock mark detector (read only, to be built).

