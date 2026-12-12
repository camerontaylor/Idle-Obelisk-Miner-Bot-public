# Inverted transmute hold (built, off by default)

Owner 2026-12-12: "Have an agent design a new mechanism like the auto plus
intermittent click. But inverted. Auto fire transmute and manual fire either
BoP or veinmorpher. We can experiment with timing between manual fires to see
what produces the most (trying to have trans apply and the clear close to
auto speed.) Experimenting can wait until we are finished the jungle vein
upgrade."

Status: **built on `feat/inverted-hold`** (branched from
`arch/p3c-bomb-cutover`), **off by default**: `TRANSMUTE_HOLD` keeps its
value and `TRANSMUTE_HOLD_BANDS` is empty, so the live behaviour (long from
floor 60) is unchanged. No live experiment and no enabling until the owner
says the Jungle vein upgrade is done. Owner 2026-12-12 (later, scope change):
the Veinmorpher may be the hand bomb, `TRANSMUTE_HOLD_HAND_BOMB` auto |
plenty | veinmorph (section 11 lists what was built and the deviations).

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
- **Hand fire:** Plenty (ores), selected in the bomb panel and fired with
  the Fire button every `TRANSMUTE_HOLD_HAND_EVERY_MS`, one charge per
  press. (The Veinmorpher as hand bomb is out of the first build, owner
  2026-12-12; the field shape keeps room for it.)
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
| `TRANSMUTE_HOLD_HAND_BOMB` | plenty | plenty | first build: Plenty only (owner 2026-12-12, question A: no Veinmorpher hand fire for now); the field stays so `veinmorph` / `auto` can return after testing |
| `TRANSMUTE_HOLD_HAND_TIMING` | mark, interval, phase | mark | mark: press when the press frame shows the set Transmuter-marked, else after the fallback; interval: a fixed gap (section 10). The mark detector is calibrated for the Stone zone (floors 1-8) only; on any other zone or an unknown floor mark timing runs as interval (`@interval(uncalibrated)`), see section 10 |
| `TRANSMUTE_HOLD_HAND_EVERY_MS` | 300-60000 | 1200 | mark: the fallback timeout since the last press; interval: the fixed gap (section 10); phase: the fallback while the timer bar is unreadable |
| `TRANSMUTE_HOLD_PHASE_OFFSET_MS` | 0-1500 | 60 | phase timing: when the hand bomb should land after the auto-fire Transmuter (section 12) |
| `TRANSMUTE_HOLD_PHASE_LATENCY_MS` | 0-2000 | 235 | phase timing: frame arrival / tap call -> landing (live 226 / 239 ms, section 12) |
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
- **Veinmorpher picks** (owner 2026-12-12, question A: no): the mode
  reshapes only resource picks (early, Plenty, Transmuter); a Veinmorpher
  pick from the value rows stays a Veinmorpher on auto-fire, and the hand
  bomb is Plenty. Revisit after testing if the mechanism is seamless;
  converting Veinmorpher picks would then be a strategy bomb-order row
  (coordinator), not a hold option.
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
  case, and the worker presses as on floor 65. **Coordinator decision
  2026-12-12 (PR #11): this non-strict gate is deliberate.** It is an
  explicit exception to the premise of section 2 that the hand bomb is the
  only clear: on floors >= `DRONE_PAUSE_BELOW_FLOOR` (55), or with that
  setting 0, the drones clear too, so those floors serve only as comparison
  runs (trial run 5 on floor 65). Every such press is tagged in the status
  and the resource panel as `...:pressing:drones-running`, so their data is
  never mixed with the hand-clears-only floors;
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
- **a clear is guaranteed** (CodeRabbit F1 / F3, PR #11): drones and the
  Chain bomb are paused for the inverted hold only while the worker presses
  or is ready to press (`transmute_hold.pressing_recently`: a step that
  passed every frame gate, or a press, within max(2 x `HAND_EVERY_MS`, 5 s)).
  A blocked worker (owner pause, rainbow, stale decision, no charges, no
  hand) stops refreshing it, and the next auto-fire check returns to the
  normal rules (drones on under the no-damage Transmuter). **Restore on
  stop** (coordinator 2026-12-12): on the edge from pressing to stopped the
  worker clears its readiness at once and puts back what the hold paused,
  each verified on a fresh frame: drones running, and a Chain it paused
  itself (`floors._chain_held`, set only when its setup tapped a running
  Chain to paused) running again: select the Chain (232,1231), read its
  toggle, resume it, verify, then select back the auto-fire slot's bomb. It
  uses the leave-the-mine routine (`floors.resume_drones_for_leaving`),
  under the action lock taken without waiting. Seams: (1) **at lock
  acquisition** (owner: "unpause prior to another workflow getting the
  lock"): `state.ingame_action_lock` is a `config.app_state.ActionLock`
  (the `threading.Lock` API) whose acquire hook (`floors._acquire_hook`)
  runs in the thread that just took the lock, before its own body: while the
  hold presses, or a Chain it paused is held, it stops the worker (readiness
  cleared) and puts back drones and the held Chain (only the Chain when the
  hold is not pressing: paused drones then belong to the normal rule),
  verified, selecting back the slot's bomb. Nothing held: one flag check, no
  capture; it never raises; the worker's own lock takes
  (`action_lock_hook_suppressed`) and the hook's own work do not re-enter
  it. The auto-fire check workflow (`floor_manager`, `floors.HOLD_DECIDERS`)
  is exempt: it makes the hold's own drone / Chain decision, and the worker
  stays ready while it holds the lock (otherwise every check would undo the
  pause and the hold could never press). Its floor moves still restore
  first: every bot floor move opens Floor Select through
  `floors._open_panel` (star parks, the hold and climb floors, Floor Select
  reads; also `targets` and the `floor_confirm` step), which runs the same
  restore (`floors.restore_for_hold`) before tapping `PANEL_BUTTON`
  (840,660), a tap outside the leave-the-mine boxes. Contract floor jumps
  and Smart Craft's floor trips run in other workflows, which the acquire
  hook covers. A game-side floor Auto step cannot happen during the hold: a
  press needs floor Auto off on its own frame (`read()["floor_auto"]`,
  unknown refuses). The leave-the-mine hook
  (`core.tapper`, 1a492fc) also resumes a held Chain; (2) the owner's "Pause after
  current": the restore is the worker finishing its current action, so it
  runs then (`owner_pause_ok`) and nothing after it; the leave hook still
  never taps under the owner pause; (3) a rainbow: no restore while one
  shows (the catcher's floor). Whatever is not put back (lock busy,
  rainbow, toggle not verified) stays flagged: the next auto-fire check
  resumes a held Chain (`manage_autofire` -> `restore_held_chain`) and the
  drones follow the normal rules; the worker queues that check at once (one
  urgent `floor_manager` run through `workflows.queue_run`, the buff
  watchers' path, once per edge, at most every 30 s), and only when it
  could not restore itself. Start-up: the
  worker marks itself ready before its drone gate, the auto-fire check then
  pauses the drones and the next step presses (no deadlock). No press until
  the Chain is confirmed paused: its toggle shows only with the Chain bomb
  selected, so the inverted setup selects the Chain, reads and records the
  toggle (`floors.note_chain_look`; the auto-fire check records it too when
  it is visible), pauses it where the floor wants it paused, then selects the
  hand bomb. A Chain the worker paused stays paused after the worker stops
  until a frame with the Chain selected lets the normal rule act; the drones
  resume, so something still clears;
- **long hold stop** (review PR #11, tap safety): while Fire is held in
  `long`, the stop predicate re-reads the floor, its band and the current
  decision on every poll (`_long_hold_stop`): a band edge, a floor move or a
  settings change away from `long`, or a decision hand other than
  {transmuter, hold} (or a slot other than Plenty) lifts the finger at once,
  so the hold never outlives the band into an inverted floor. The press,
  pulse and alternate inputs are single fixed-length taps, each checked on
  its own fresh frame;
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
Veinmorpher runs are out (question A: no, for now).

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

A. No Veinmorpher hand fire for now; revisit after testing if the mechanism
   is seamless (section 5).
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

### Findings: fixed gap vs press on mark (2026-12-12)

Floor 2, Craft All before each run, the mark detector
(`features/transmute_marks.py`, then `tools/mark_detector.py`) on every press
frame; "marked at clear" is the share of presses whose frame showed the set
Transmuter-marked.

| Timing | Hand bomb | Marked at clear | Gap | Clears/s |
|---|---|---|---|---|
| fixed 0.54 s | Plenty | 3 % (1/33) | 0.54 s | |
| fixed 0.74 s | Plenty | 16 % (5/32) | 0.74 s | 1.34 (the refill ceiling) |
| fixed 1.05 s | Plenty | 62 % (8/13) | 1.05 s | |
| fixed 1.10 s | Plenty | 79 % (15/19) | 1.10 s | |
| press on mark | Plenty | 100 % (35/35) | 1.15 s mean (0.87-1.43) | 0.87 |
| press on mark | Veinmorpher | 100 % (31/31) | 1.15 s | 0.87; ~0.6 Veinmorpher charges per clear net of recharge |

Trade-off: pressing on the mark gives every set its Transmuter mark (its
bars) at about 35 % fewer clears than the refill ceiling. A fixed gap under
about 1 s clears most sets before the Transmuter has marked them.

**Zone limit of the mark detector.** It is calibrated for the Stone zone
(floors 1-8; frames from floor 2). On Jungle (floor 66) the automator saw
every frame counted unmarked although marks were visible (2026-12-12): there
press on mark would never see a mark and fall back to the
`TRANSMUTE_HOLD_HAND_EVERY_MS` timeout (1200 ms; tested: an all-unmarked
stream presses only on the fallback cadence). In zones with saturated-blue
rock art (e.g. Deepsea / ice) it may count false marks and press early,
which loses bars (not unsafe: every press keeps the selection, slow-mode and
slot gates). So the detector is **zone-aware** (coordinator 2026-12-12):
`transmute_marks.mark_state(img, floor)` answers "unknown" outside
`CALIBRATED_ZONES` (Stone only, zones from `features/ore_map.VEIN_ZONES`)
and on an unknown floor, and the worker then runs mark timing as interval
timing (`HAND_EVERY_MS` as the fixed gap), tagged
`inverted:<bomb>@interval(uncalibrated)`. This also guards a planned "tap
when unmarked" variant, which would otherwise tap on every frame there.
Calibrating more zones needs capture sessions on those floors (frames,
thresholds and tests per zone): later work.

Default (coordinator 2026-12-12): `TRANSMUTE_HOLD_HAND_TIMING` **mark** with
a **1200 ms** fallback (`TRANSMUTE_HOLD_HAND_EVERY_MS`: press without a mark
once that long has passed since the last press, so a missed mark cannot
stall the clears). `interval` keeps the fixed gap for comparison runs.

## 11. Build (feat/inverted-hold, 2026-12-12)

What the code does, with the places it lives:

- **Bands** (`features/policy/hold_bands.py`, pure): `parse`, `effective`,
  `hold_mode_for(floor, exact, cfg)`, the one resolver for the bomb table,
  the legacy chain (`floors.transmute_hold_mode` / `transmute_hold_here`),
  the drone and Chain rows and the worker. Empty bands = legacy
  `TRANSMUTE_HOLD` from `TRANSMUTE_HOLD_MIN_FLOOR` (0 = from floor 1); the live
  values (long, 60) resolve to exactly `60:long` (test). A guessed floor gets
  a mode only where the bands give one mode on every floor, and then only
  while the slot shows that mode's bomb (Plenty for long, the Transmuter for
  inverted); otherwise the rule that picked keeps its bomb. A malformed band
  text (validation refuses it) fails closed to off.
- **Settings** (registry `floors`, all `LIVE_KEYS`): `TRANSMUTE_HOLD` gains
  `inverted`; `TRANSMUTE_HOLD_BANDS` (new registry kind `text`, validated by
  the band parser, a plain text field in the dashboard form);
  `TRANSMUTE_HOLD_HAND_BOMB` auto | plenty | veinmorph (default plenty);
  `TRANSMUTE_HOLD_HAND_TIMING` mark | interval (mark);
  `TRANSMUTE_HOLD_HAND_EVERY_MS` 300-60000 (1200); `_HAND_PRESS_MS` 50-3000
  (100). `TRANSMUTE_HOLD_MIN_FLOOR` is marked deprecated in its hint.
- **Table** (`features/policy/autofire.py` `_transmute_hold`, `hand`): per
  band mode; inverted: resource picks -> slot Transmuter, hand Plenty (the
  Veinmorpher with HAND_BOMB veinmorph); a Veinmorpher pick -> slot
  Transmuter, hand Veinmorpher with HAND_BOMB veinmorph or auto, else it
  stays on auto-fire. The Transmuter and the hand bomb both need charges
  (`hold_bands.inverted_hand`). Same exceptions as long: Grainbow hunting,
  guessed floors, the 3x Exp buff row and the prestige's forced bomb after
  it (no hand while the prestige forces the Transmuter), guards last.
- **Legacy chain** (`bomb_policy.transmute_hold_pick(mode=, vein=,
  hand_bomb=)`, `legacy_autofire.Obs.hold_mode` / `hold_hand`): the same
  answer through the same helper.
- **Worker** (`features/transmute_hold.py`): hand `{plenty|veinmorph,
  press}`; per press a fresh frame showing the hand bomb's gold frame, the
  slow icon as the only mode icon (`fire_mode`: slow / rapid / fireall /
  unknown; only slow presses) and the Transmuter on auto-fire with Stop; a
  passive press of `HAND_PRESS_MS` on Fire. Timing `mark` (default): the
  same fresh frame must also show the set marked
  (`transmute_marks.count_marks` >= `MARKED_MIN` 10; calibration: fresh set
  ~1, marked once ~20, twice ~32) or `HAND_EVERY_MS` (1200) must have passed
  since the last press (fallback; its clock starts when pressing may start);
  the 5-minute summary counts on-mark and fallback presses. Timing
  `interval`: one press per `HAND_EVERY_MS` from the step start. Mark timing
  applies only on the detector's calibrated zones (Stone, floors 1-8);
  elsewhere, and on an unknown floor, it runs as interval
  (`worker.effective_timing`, tag `@interval(uncalibrated)`). Drone gate (`_drone_gate`): wanted "paused" needs the toggle
  seen paused; wanted "running" (floor >= `DRONE_PAUSE_BELOW_FLOOR`, or the
  setting 0) presses as on floor 65 (section 6, kept non-strict by the
  coordinator) and the status tag says so: `inverted:plenty@mark:pressing`,
  `inverted:plenty@mark:pressing:drones-running` (`@1200` with timing
  interval); no read floor: no press.
  The worker's variant is the floor's band mode; a hand whose style does not
  fit the band waits.
- **Drones and Chain**: `floors.inverted_hold_here(floor)` (band inverted,
  Transmuter and a pressable hand bomb stocked) skips the Transmuter rule in
  `drones_wanted` and pauses the Chain bomb in `floors.chain_wanted` (the
  legacy Chain row actuated by `manage_autofire`; the phase 4c Chain table is
  not on this branch). The arbiter's shadow Chain row pauses it while the
  decision carries a pressed hand. Precedence (coordinator 2026-12-12):
  Grainbow hunting wins (no inverted hand while hunting, drones and Chain
  run); the inverted pause beats the no-upgrades challenge's "Chain always
  running" (that preset is deferred); while the prestige's forced bomb
  decides, the inverted band does not apply to drones or Chain (normal
  rules), so something always clears.
- **Replay**: `tools/strategy_replay.py` skips records whose bands name a
  trial mode; the journal settings carry `TRANSMUTE_HOLD_BANDS`.

## 12. Phase timing from the auto-fire timer bar (feat/hold-phase-calibration, 2026-12-12)

Owner 2026-12-12: timing the hand bomb by hand worked at the auto period
(slightly slower); reacting to a detected mark is too slow, but a detection
can calibrate the next press; the auto-fire button's timer bar shows where
the auto cycle is. Built as `TRANSMUTE_HOLD_HAND_TIMING=phase` (default
stays `mark`), module `features/hold_phase.py`, measurements in
DEVELOPMENT_NOTES "Auto-fire timer bar and bomb landing".

**Measured (floor 2, screen recordings v1 / v2):** the bar
(`BAR_ROI` (92,1042,148,1048)) fills linearly, 0.514 s x fill + 0.019 s
after the reset, holds full ~0.053 s, resets; the auto bomb lands on the
reset frame (within one frame); period 0.582 s (sd 0.018 per tick); the field
refills 0.450 s after a clear. So for one clear per auto tick the hand bomb
must land 0-0.133 s after the Transmuter; the default offset is 60 ms.

**The model.** Each fresh frame gives the time since the last auto landing
from the fill (`phase_of`, in periods, so a game-speed change scales it);
`PhaseClock` keeps that landing as its anchor. The period follows the
game speed (CodeRabbit F2; Sonnet review, PR #12): 0.582 s is only the
start value. Every frame gets a continuous cycle count (cycle index +
phase) and the period is the least-squares slope of capture time over that
count across the last 6 s of frames (at most 64; at one frame per tick
about 10). The cycle index between two frames: under 0.5 periods apart, by
the fill alone (rose: same cycle, dropped: the next; valid while the game
is less than 2x faster than the estimate, and no wrong estimate can lock
itself in); 0.5-2.5 periods apart (the phase worker captures about once per
tick), by rounding the gap against the estimate, and a count more than 0.4
cycles off a whole number restarts the window (a glitch, or a speed change
beyond ~+-30 % between two frames); longer gaps restart it. Full-bar frames
carry the count but stay out of the fit; a fit with an rms residual over
50 ms is not used. There is no threshold, so there is no dead zone.
Simulated, 30 runs each, 0.2 s capture cadence:

| Case | Result |
|---|---|
| steady 0.582 s, capture jitter +-0 / 20 / 40 / 60 ms | worst deviation 0.1 / 0.6 / 1.2 / 1.8 %, none over 5 % (the earlier slope rule: 6/30 and 25-26/30 false re-seeds at +-40 / 60 ms) |
| 0.582 -> 0.68 / 0.70 s (+17 / +20 %), -> 0.49 / 0.47 s (-16 / -19 %) | final error <= 0.4 % (the earlier rule settled ~7 % off at 0.68-0.70 s) |
| 0.582 -> 0.40 / 0.80 / 0.291 s | final error <= 0.35 % |
| time to within 3 % after a change | 5.1-5.8 s mean, 6.0 s worst (one window) |
| one frame per tick at 0.600 s (the phase worker) | fits 0.600 (test) |
| real clips v1 / v2 at 0.2 s cadence | 0.586 / 0.582 s |

Limits of the period fit (Sonnet review, PR #12):
- a true period shorter than the capture interval aliases (any sampler):
  at one frame per tick a ~2x faster game looks the same on every frame, so
  the clock keeps the old period and the presses stay aligned with every
  other auto landing (half rate) until frames come closer together;
- at about one frame per auto tick (the phase worker) a change is followed
  only between ~0.75x and ~1.5x the old period (simulated from 0.600 s: 0.45
  and 0.90 s followed, 1.0 s (1.67x) only sometimes, 1.2 s (2x slower) and
  0.40 / 0.30 s not). Outside that range the rounding count is inconsistent,
  the window restarts, and the clock keeps the old period rather than
  locking onto a wrong one. A slowdown of 1.5x or more may therefore not be
  followed until frames come closer together (e.g. after an interruption).
Assumed: the bar's shape scales with the period (confirmed at 0.600 s,
live trial: ramp 0.885 of the period against 0.883 at 0.582 s); the refill
does not quite (0.481 s at 0.600 against 0.450 at 0.582: 0.80 against
0.77 of the period), which the refill gate's 30 ms margin covers. `plan(now, offset, set_ready)`
picks the first auto landing T that the tap can still reach (tap at
T + offset - latency >= now) and that comes no earlier than `set_ready`, the
predicted refill after the last hand clear: the Transmuter must find the set
there, or the hand bomb would clear an unmarked set. With the measured
numbers and a 60 ms offset that is every tick (1.72 clears/s, twice press
on mark's 0.87); with an offset past ~0.10 s it becomes every other tick.
This is the owner's "same period, slightly slower" made explicit: the hand
press keeps the auto period and sits a fixed small delay behind each auto
landing, re-read from the bar every press instead of left to drift.

**Presence resync (detection calibrates, never triggers).** After a phase
press the worker keeps capturing at <= 0.15 s. A frame showing the set
fresh (the press frame or a later one) and then the first frame showing it
cleared (`field_state`: the dark share of the field, mining indication on)
bracket the hand landing; `observe_clear` moves the latency estimate into
that bracket (half the distance, aiming a quarter inside), and the refill
of that clear sets `set_ready` for the next press. A cleared frame before
any fresh one is the previous clear (at one press per tick the refill
comes only 0.07 s before the auto landing) and is ignored. The latency is
measured on the frame-timestamp clock, so a constant screenshot age cancels
out. Only on the Stone zone (as the mark detector); elsewhere the latency
stays at `TRANSMUTE_HOLD_PHASE_LATENCY_MS` (the bar itself reads the same on
every zone, so `effective_timing` is `phase` everywhere).

**The worker** (`transmute_hold._phase_press`, after every existing gate of
section 6 has passed on this step's own fresh frame: on the mine, no
rainbow, hand bomb stocked, floor Auto off, the decision's slot on auto-fire,
hand bomb selected, slow icon only, Chain confirmed paused, drone gate):

- read the bar; unreadable -> press only on the `HAND_EVERY_MS` fallback
  since the last press (counted as fallback; it sets the refill gate and
  starts the clear observation like a timed press, CodeRabbit F4);
- plan the tap from this frame's bar; if it is due within
  `PHASE_TAP_TOL_S` (40 ms, early or late), press at once on this frame
  (its `ts` is the passive tap's `since`: dropped if any input went out
  since);
- otherwise return a wait timed so the next step's capture and gates end at
  the planned tap (`phase_step_s`, the measured step time). That step runs
  the whole gate chain above on its own fresh frame and re-plans from its
  own bar read. **No sleep sits between a frame and its tap** (review PR
  #12): a floor move, a band or slot change, a rainbow, floor Auto, the fire
  mode or selection, an expired hand, the owner's pause, drones or Chain
  changing while a tap is scheduled are all caught by that step's gates
  (tests: `PhaseTimingTest.test_a_change_during_the_wait_prevents_the_tap`).
  The authorising frame is as old at tap time as in mark timing (one
  capture plus the gates, ~0.2 s on saturn); a step that misses the
  tolerance moves the press to the next usable tick;
- the restore-on-stop, acquire hook, owner-pause and rainbow rules of
  section 6 are unchanged (the phase press is one more press kind).

**Expected landing error.** Against the target (auto landing + offset):
the bar's fill -> phase fit residual sd 10 ms; the tick-to-tick period
jitter sd 18 ms (one frame predicts the next landing to 18 ms p95 in the
clips); the tap tolerance +-40 ms (uniform, so sd ~23 ms); and the tap ->
landing latency, whose mean and jitter are unknown until v3 (`adb shell
input swipe` start-up). Without the latency term that is roughly sd
~30 ms, which fits the 0-133 ms every-tick window around the 60 ms offset
with ~2 sd of margin; a latency jitter above ~30 ms, or a mean the resync
cannot correct (outside Stone), does not, and the offset should then move to
every other tick (any 0.15-0.7 s). A tap later than the window costs only
rate (the refill gate skips the next tick); earlier than the Transmuter it
clears an unmarked set.

**Settings and dashboard.** `TRANSMUTE_HOLD_HAND_TIMING` (mark | interval |
phase), `TRANSMUTE_HOLD_PHASE_OFFSET_MS` (0-1500, 60) and
`TRANSMUTE_HOLD_PHASE_LATENCY_MS` (0-2000, 235) are registry rows in the
`floors` section, so the dashboard's Settings -> Floors form shows them
with their hint, unit and range (generated from `/api/config/schema`), the
settings API validates them, and they are live (`LIVE_KEYS`: a change
applies at the next press, no restart; a new latency value restarts the
estimate). No migration: the default `mark` is unchanged. Test:
`tests/test_inverted_hold.py` `test_phase_timing_fields_reach_the_dashboard_form`.

Tag `inverted:plenty@phase+60:pressing`; the 5-minute summary adds
"N on phase, M clear(s) seen; latency X ms, period Y ms".

**Open (needs a live test):** phase timing has not run live. The latency
is measured on 5 presses (below); its jitter (sd ~42 ms) decides whether
the 0.133 s every-tick window is reliably reachable or the offset should
move to every other tick (any offset 0.15-0.7 s works there). Also open:
the refill gate assumes 0.450 s from the clear; a late landing (latency
underestimated outside Stone, where no clear resync runs) makes the next
press clear an unmarked set.

**The press (control run, 2026-12-12 evening, transmute-hold session).**
On floor 2 in Fire Slow a 100 ms `adb` swipe on Fire fires the hand bomb
(the set goes dark ~0.4 s after the swipe starts, 3/3); `input tap` does
not (0/7); the hero alone never cleared a set within 2 s (0/8). The
worker's press is `tapper.passive_tap(..., hold_ms=TRANSMUTE_HOLD_HAND_PRESS_MS)`,
a zero-distance swipe of that length (100 ms default), i.e. the kind that
fires; the earlier hand presses fired too. The press length stays a live
setting read per press, and a change restarts the phase latency estimate
(the latency runs from the tap call and includes the press if the game
fires on release). **Latency (measured, v3 2026-12-12).** The phase clock stamps each frame
at its arrival (`clock()` right after the capture returns; the passive
tap's `since` stays the time before the capture), so the latency it needs
is: (hand landing - press-frame capture, both in video time) - (tap_start -
frame arrival, both host time). This needs no host/video clock alignment
and folds the screenshot age in. `tools/phase_calibrate.py presses` on v3
(5 presses, 100 ms swipes, Fire Slow, floor 2): each press frame matched
into the video by field signature and bar fill (the bar-only match agrees
on every press), the hand clear the next dark-share jump:

| Press | capture -> landing (video) | tap_start - arrival (host) | latency |
|---|---|---|---|
| 0 | 0.263 s | 0.006 s | 0.257 s (+-0.018) |
| 1 | 0.246 | 0.006 | 0.240 (+-0.014) |
| 2 | 0.367 | 0.012 | 0.355 (+-0.032) |
| 3 | 0.250 | 0.007 | 0.244 (+-0.017) |
| 4 | 0.283 | 0.006 | 0.276 (+-0.031) |

Median 0.257 s, mean 0.274, sd 0.042 (n 5; +- is the video frame gap).
(Superseded as the default by the live trial below: median 226 ms with the
worker's own capture path; default 230.)
Press 2's frame took ~80 ms longer to capture (its host-aligned offset is
0.43 s against 0.34-0.36 s for the others), which is part of the jitter.
Default `TRANSMUTE_HOLD_PHASE_LATENCY_MS` 260. The control run agrees
(first frame after a 100 ms swipe arrives 0.36-0.41 s after its start and
already shows the clear). With this jitter the expected landing error is
about sd 50-55 ms (fit 10, tick 18, tolerance ~23, latency ~42), so at the
60 ms offset roughly one press in eight lands before the Transmuter; an
offset of ~80 ms trades early clears (~7 %) for some late ones (~16 %, a
lost tick each). Not changed here; to be decided with live data.
Caveats for the live trial (Sonnet review, PR #12): the latency rests on
5 presses, so its mean and spread are rough until the trial adds more; and
it now includes the screenshot age (frames stamped at arrival), which
varies with the capture time - on Stone floors the in-run clear resync
absorbs a shift of either, elsewhere it stays at the setting.

**Live trial 1 (2026-12-12 evening, 2d68ad1, floor 2, offset 60 ms,
~145 s; data triton `~/obelisk-video/2026-12-12/phase-trial/`, transmute-hold
session).** 102 presses, but only every other tick or worse (gaps: one tick
46, two 16, three 17, four or more 22); 0.66 clears/s against 0.87 with mark
timing. Taps +20 ms late against plan (sd 21). Period 0.600 s in the video
(the clock stayed at 0.582). Latency on the arrival clock: video median
226 ms (70 prompt clears 221 +- 22; 12 presses cleared only later), worker
resync ended at 280 ms. Hand - auto landing (n 81): median +24 ms, 70 % in
0-133 ms, 25 % early (within -50 ms), 4 late; 65 % of sets marked just
before the hand clear; refill 0.481 s. Causes and fixes (simulated by
driving the real `step()` with the trial's timings: 0.226 s capture, a
0.216 s blocking tap, period 0.600, refill 0.481 - the old code reproduces
the every-other-tick pattern, 0.8 presses/s):

- **Every other tick:** after a press the worker captured at once; the
  frame arrived ~0.45 s after the tap, ~0.16 s before the next tap - too
  early to press (tolerance 40 ms), too late for one more 0.23 s capture -
  so the press slipped a tick. Not the refill gate (it allowed the next
  tick). Now the press step plans the next tap at once and times the next
  capture to end there (`_phase_nap`), and the observation cadence cap is
  gone. Test `test_every_tick_with_the_live_capture_and_tap_times` (fails on
  the old code: 12 presses in 20 s).
- **Taps late:** an EWMA of each press's lateness against its plan starts
  the next capture that much earlier (bounded +-0.1 s).
- **Period stuck at 0.582:** at about one frame per tick the window
  restarted on every gap (> 0.8 periods); rounding counts those gaps now (the
  fit above), with a 6 s window so one-per-tick frames reach the minimum.
- **Latency 280 vs 226 ms:** the resync pulled the estimate to the middle of
  each bracket, and brackets are wide (a capture each side) and lopsided; it
  also took brackets from presses that cleared nothing at once, whose fresh
  frames pushed it up. The middle pull is gone (only an estimate outside a
  bracket moves) and an observation with no clear 0.45 s after the tap is
  dropped. At one press per tick no bracket forms (the authorising frames
  still show the last clear), so the latency then stays at the setting:
  default 260 -> **230 ms** (live median 226).
- A test-harness bug hid the first point: `clock["t"] += th.step(...)` read
  the clock before the step, so simulated captures and taps took no time.

Expected with the fixes at the trial's timings (simulation, 5 x 150 s): 1.57
presses/s (every tick would be 1.67; one-tick gaps 94 %), hand - auto landing
median 60 ms, 99.9 % in 0-133 ms, 0.1 % early, every set marked; with a true
latency of 257 ms (v3) instead: median 91 ms, 98 % in the window, 89 % of
sets marked (late landings make the next refill miss its auto tick). The
simulation has no rainbows, interruptions or presses that fail to clear.

**Live trial 2 (2026-12-12 ~21:37, 0bada28, floor 2, offset 60 ms, 150 s;
data triton `~/obelisk-video/2026-12-12/phase-trial-2/`; Void drone fuel
active).** Accuracy fixed: 0 % early, 132/132 sets marked, 123/132 in 0-133
ms; worker period / latency 601 / 230 ms against 600 / 239 in the video.
Still every other tick: 0.90 presses/s (gaps one tick 61, two 50, three
13), 0.86 clears/s; landings median +91 ms (taps +26 ms late against plan,
latency 9 ms under). Mark timing pressed every tick in a 16 s sample.

- **Not the refill gate.** Recomputed from the logged plans (press call time
  + latency + refill + margin against the next auto landing), it blocked
  none of the 134 next ticks; the gate already uses a predicted refill, not a
  seen one.
- **Cause: the press timing came late.** Pressed decisions were a median
  +12 ms after their planned tap, up to the 40 ms tolerance; a step later
  than that moves the press to the next tick. A constant delay between steps
  that the step time does not see (the loop and sleep overhead, here the
  harness's) makes every timed capture late. Reproduced by driving the real
  `step()` with the trial's capture and tap-call times, 14 ms harness checks
  before the swipe, a 50 ms delay between steps and refill 0.468: 0.90
  presses/s, gaps 48 / 31 / 13 % (live 46 / 37 / 10 %).
- **Why the lateness EWMA did not cancel it:** it measured the lateness of
  decisions already started `phase_late` early, so it settled at about a
  third of the delay (18 of 50 ms), and it learned only from presses: with
  every timed capture late and no press, it learned nothing (with a steady
  capture time the worker then never pressed).
- **Fix:** integral control (`_note_late` accumulates, bounded +-0.1 s), so
  the mean lateness goes to zero; every timed capture (not one that had to
  start at once) is a sample against the tap it was timed for, pressed or
  not (`host.phase_target`). With the timing on plan the press lands on the
  +60 ms target up to the latency estimate. Tests:
  `test_every_tick_despite_a_delay_outside_the_step` (fails on the trial's
  code: no press at all), `test_lateness_closed_loop_cancels_a_constant_delay`.
- **Latency:** measured from the swipe call, 226 (trial 1) and 239 ms
  (trial 2): default 230 -> **235**. Anything between the worker's press call
  and the swipe adds to it; the trial harness's checks add ~14 ms, so a
  harness run should set ~250 to hold the +60 ms target.
- A wider late tolerance (70 ms) gained 1 % rate for 4 % fewer landings in
  the window: not taken.

Expected live rate (the reproduced simulation, 3 x 150 s, offset 60, the
trial's delays): 1.49 presses/s (latency setting 230) / 1.43 (250), one-tick
gaps 88-91 % (every tick would be 1.67), 0 % early, 93-99 % in 0-133 ms;
with no extra delay 1.58; with 80 ms 1.33 (trial code: 0.11). Rainbow stops
and presses that do not clear come on top (not simulated).

**Live trial 3 (2026-12-12 ~22:31, 4f0dcae, harness latency 250, Void fuel
off; data triton `~/obelisk-video/2026-12-12/phase-trial-3/`).** 1.04
presses/s, 1.00 clears/s (mark in the same hold 0.83), landing median +64 ms
(target 60, sd 44), 88 % in 0-133 ms. Where the 93 missed ticks (of 248)
went: the refill gate 0 (recomputed from every press's plan; margin median
45 ms), the rainbow stop 5, refusal gates none seen, the other 88 timing - the
authorising frame arrived outside +-40 ms of its planned tap. Pressed
decisions were now centred (mean +2 ms, sd 23: the lateness integral works);
what is left is spread: capture time (sd 26 ms, unbiased from the mark
frames) and loop / sleep jitter, ~+-35 ms per step. With no wait a frame 50
ms early can neither press (it would land early) nor fit another 0.23 s
capture. (The earlier simulation drew capture times from the logged press
frames, which lack the slow tail: slow captures missed and logged nothing.)
Reproduced: capture times from the mark frames, 30 ms + U(0, 80 ms) between
steps: 1.03 presses/s (live 1.04).

**The wait window (coordinator 2026-12-12, trial 3).** `PHASE_WAIT_MAX_S`
(W) = 100 ms, a constant: captures are timed to arrive W / 2 = 50 ms before
the planned tap (`_aim_early`; the lateness integral measures against that
aim). When a frame has passed the whole gate chain and its tap is due within
W of its **arrival**, the step waits out the rest and presses on that frame:
the authorising frame is at most its capture time + W old at the tap. The
wait (`_phase_wait`) is interruptible: it ends at once on the worker's stop
event or on `stop_pressing()` (the action-lock acquire hook), and the worker
holds no lock while waiting, so the hook never waits behind it. After the
wait, without a capture (`_phase_wait_and_recheck`): `blocked()` (the
TRANSMUTE_HOLD master switch, emulator / game, the hand fresh and fitting
the band, the read floor and its band, the owner's pause, the action lock,
a waiting workflow, a rainbow), the same hand bomb, the same read floor, the
readiness the acquire hook clears, the Chain confirmed paused and the drone
gate; the passive tap still refuses if any input went out since the frame's
pre-capture time. Any failure: no tap, re-plan. Not re-checked inside W
(it needs a frame): what the screen shows (fire mode, selection, slot) -
that is the bound above. W = 0 is the policy before (test).

Simulated with the trial-3 timings (3 x 150 s, offset 60):

| Delay between steps | W = 0 (4f0dcae) | W = 100 ms |
|---|---|---|
| 30 ms + U(0, 80 ms) (reproduces live) | 1.03 presses/s | 1.42 (one-tick gaps 84 %, 98 % in 0-133 ms, 0 % early) |
| 30 ms + U(0, 100 ms) | 0.94 | 1.30 |
| 50 ms steady | 1.23 | 1.55 |
| none (latency 235) | - | 1.57 |

**Per-step debug trace.** With the environment variable
`OBELISK_PHASE_TRACE=<file>` the worker appends one JSON line per decision:
`refused` (reason, including the silent yields), `nap` (planned tap, wait,
nap), `wait-dropped` (reason), `press`, `press-skipped`, `fallback`,
`bar-unreadable`, with the frame's arrival, capture time, bar fill, planned
tap, wait, the lateness control and the step time. Off (one environment
lookup) without it.

**Follow-up: a faster frame source.** The authorising frame is a 0.23 s
screencap whose capture time varies; most remaining missed ticks come from
that spread. If the star stream's frames (continuous, known capture time)
could authorise a press - with the same gates and "no input since" rule -
the tap could go out on a frame at most one stream frame old and the wait
window would hardly be needed. Not built.

**Pulse (follow-up, not wired).** Plenty on auto, the Transmuter by hand:
the same `PhaseClock` with the hand landing 0.45-0.58 s after the Plenty
(between the refill and the next Plenty), i.e. an offset of ~0.51 s. It does
not fit the current `pulse` variant cleanly (a timed Transmuter tap with
the hold-family gates and its own `TRANSMUTE_HOLD_TAP_EVERY_MS`), so it is
a separate change: a `pulse` timing key and the offset per variant.
