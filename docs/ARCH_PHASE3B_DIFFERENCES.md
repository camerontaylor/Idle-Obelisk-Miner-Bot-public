# Phase 3b: the bomb table against real journal data

The difference review of phase 3b
([implementation plan](ARCHITECTURE_IMPLEMENTATION_PLAN.md), section 6): the
phase 3a table replayed on a copy of saturn's arbiter journal, every
difference classified as expected, a table bug, or a legacy behaviour nobody
decided. Coordinator and owner work from this document; the owner's sign-off
list is section 7.

## 1. The data and the method

Journal: `/home/ctaylor/obelisk-journal/2026-12-12/decisions.jsonl` and the
two rotated files, copied read-only from saturn. It covers **2026-12-11
21:44:45 to 2026-12-12 09:09:07** (12.4 h) with 2186 records: 1094
`star_floor` checks and 1092 `exp_autofire` checks. The exp checks are the
3b scope; the star stage does not decide a bomb.

Command (on a dev host, read-only, no bot, no ADB):

```text
python tools/strategy_replay.py \
  ~/obelisk-journal/2026-12-12/decisions.jsonl \
  ~/obelisk-journal/2026-12-12/decisions.jsonl.1 \
  ~/obelisk-journal/2026-12-12/decisions.jsonl.2 --examples 25 --json
```

For every exp record the replay rebuilds the beliefs the shadow check saw
(including the belief ages), rebuilds the strategy, runs
`features.policy.autofire.table` and compares its answer with:

- `actuated`, the bomb the slot showed at the end of the check, and
- `arbiter`, `decision.autofire` from `features.arbiter.decide()`.

`actuated` is the end of the live pipeline; `arbiter` is its decision before
the actuation steps. With `ARBITER_AUTOFIRE` on (the journal says `mode:
"arbiter"` for 1086 of 1092 checks) the actuated bomb is the arbiter's own
choice plus the transmute hold and the slot switch, so table against
`actuated` compares two implementations of one decision, not an independent
one. Table against `arbiter` is the row-level view, but it misses the hold,
which the table models and `decision.autofire` does not.

## 2. What the replay had to fix first (journal shape)

The live build that wrote this journal predates phase 3a, so the records do
not carry everything the table reads. Four replay fixes keep the comparison
honest; none of them changes the table:

| # | Gap | Fix in `tools/strategy_replay.py` |
|---|-----|-----------------------------------|
| R1 | `strategy.bombs` has only the Exp rule fields: no `order`, no `park`, no Exp floors | Fill the missing fields from the active preset (`config.strategies.bomb_data(name)`); the live store used the same preset data |
| R2 | `cfg` has no `exp_gain_ready`, no `climb_floor`, no `transmute_hold` | `exp_gate_open` from the record becomes the gate answer, `STAR_CHASE_FROM_FLOOR` the climb floor; a `legacy.transmute_hold` trace line means the hold was on, and the adopted mode `long` is assumed |
| R3 | A FORCE trial cannot be recognised (`settings.TRANSMUTE_HOLD_FORCE` absent) | The trace line "forced on the hold floor" marks the trial and is skipped |
| R4 | Group "first" was the first in file order, i.e. the *latest* timestamp for a rotated journal | Records are sorted by `ts` before replay |

Without R1 the replay rebuilt a deep strategy with an empty order and
answered "nothing applies: off" wherever the live chain fired; 599 of the
857 initial differences came from that alone.

## 3. The result

| Run | Replayed | Table == actuated | Table == arbiter | Difference groups |
|-----|----------|-------------------|------------------|-------------------|
| Raw (no replay fixes) | 967 | 110 | 301 | 7 (599 off artifacts, 197 farm-hold, 46 buff, 12 off, 3 small) |
| After R1 | 967 | 466 | 741 | 4 |
| After R2 (gate, climb floor) | 967 | 468 | 960 | 2 |
| After R2 (hold mode) | 955 | 757 | 647 | 2 (the farm row missed the hold) |
| **Final, after table fixes B1 to B3** | **955** | **954 (99.9%)** | 450 | **3** |

955 replayed checks, 0 table errors, 125 checks skipped for a missing
strategy belief (2026-12-11 21:44:45 to 22:56:12, the strategy store was not
loaded yet), 12 checks skipped as the forced hold-floor trial (2026-12-12
00:01:43 to 01:37:48).

The 504 records where the table differs from `arbiter` but agrees with
`actuated` are the hold and the contract row: the table returns Plenty (it
applies the adopted hold, or keeps the applied resource bomb on a contract
floor), `decision.autofire` recorded the pre-hold Transmuter, the slot fired
Plenty. That is agreement at the end of the pipeline, not a disagreement.

## 4. Table bugs found and fixed (B)

All three reproduce a live behaviour the table had lost, each with a test.

### B1: an excess resource bomb above the destruct floor

- Evidence: 217 checks (2026-12-11 22:57:16 to 2026-12-12 04:56:19), floor
  65, deep run, Transmuter 2387 (excess): the table said Exp (or off), the
  arbiter and the slot fired Transmuter. Example 22:57:16, "deep run:
  transmuter 2387 in excess (>= 2000), most valuable".
- Cause: `_resource_eligible` applied the destruct-floor gate to the deep
  order's "in excess" rows. The design puts the excess rows before the
  destructive row and does not floor-bound them (owner h); the live deep
  pick fires an excess Plenty/Transmuter on any floor.
- Fix: `need == facts.EXCESS` returns eligible before the destruct-floor
  gate; the "available" rows keep it.
- Test: `test_value_rows_excess_resource_bombs_fire_above_the_destruct_floor`.

### B2: the 3x buff on a guessed floor

- Evidence: 2 checks (2026-12-12 00:01:42 and 02:58:23), guessed floor 65,
  Exp 2732 (excess), buff on: the table chose Exp and guard 1 reverted it to
  the applied Plenty; the live buff rule switched to Exp. The second record
  is after the owner's 5e5218c rule and shows the live order: keep the
  applied bomb for an "off", then let the buff row override.
- Cause: guard 1 ran after the buff row and cancelled a floor-independent
  switch. The buff row does not read the floor (it fires while it has
  charges), which is why the live chain lets it through a guessed floor.
- Fix: guard 1 exempts an Exp that the buff row produced (`exp_buff` on,
  `exp_buff_autofire` on, not a prestige run). The exemption list in
  `guards.py` says so.
- Tests: `test_the_buff_fires_on_a_guessed_floor`,
  `test_guard_1_the_buff_row_is_floor_independent`.

### B3: the transmute hold on a target farm

- Evidence: 197 checks (2026-12-12 05:03:08 to 08:24:19), a farm target with
  both stocks, the table said "target farming: transmuter on auto-fire", the
  slot fired Plenty. Example 06:47:09, target floor 62, Plenty 618,
  Transmuter 2789.
- Cause: `table()` took the `target_farm` branch and returned the farm bomb
  without the hold; the live chain applies `bp.transmute_hold_pick` to a farm
  pick as well (it only exempts hunting).
- Fix: the farm branch runs `_transmute_hold` after `_farm_row`.
- Test: `test_the_hold_applies_to_a_target_farm`.

No other table change was needed: after B1 to B3 the table matches the
actuated bomb on 954 of 955 comparable checks.

## 5. Residual differences and their classification

### A: expected (owner decision), 1 check

| Time | Floor | Field | Table | Live | Why |
|------|-------|-------|-------|------|-----|
| 2026-12-12 00:07:19 | 65 (guess) | arbiter off, slot off | plenty | off | The record predates the owner's 5e5218c rule ("a guessed floor keeps the applied bomb, off included"). The first record showing that rule in the because list is 02:58:04. |

### C: decided (owner 2026-12-12), 5 checks

Contract hold on a deep run, floor 59 (four checks) and floor 37 (one),
Plenty applied and available, Transmuter in excess:

| Time | Floor | Table (until 3c) | Arbiter | Slot |
|------|-------|------------------|---------|------|
| 05:44:56, 05:54:29, 06:46:32, 06:55:16 | 59 | plenty (row 4: the resource bomb kept the floor) | transmuter (deep pick: most valuable excess) | plenty |
| 06:55:25 | 37 | plenty | transmuter | plenty |

The table kept the applied resource bomb during the contract hold; the
legacy deep pick switched to the most valuable excess resource bomb. The
hold masked the difference in every tick (both answers ended as Plenty).

**Owner decision 2026-12-12 (group C1):** the contract floor switches to the
most valuable resource bomb in excess - the legacy deep pick - not the
applied one. Built as the table's own rule in 3c
(`autofire._contract_row`: the strategy order's first resource entry in
excess, else the available pick; owner rule i), with
`test_policy_autofire.test_row_5_contract_floor_takes_the_resource_bomb_in_excess`
and `test_arbiter_cutover`. The adopted transmute hold still turns the pick
into Plenty on auto-fire with the Transmuter held, as before.

**Owner note, phase 4a (not 3c):** a Veinmorpher in excess is supposed to
pre-empt contracts from taking the hold in the first place, i.e. the activity
order must resolve the `vein_spend` claim above the `delve` hold claim. Today
owner decision c handles the bomb inside the hold, not the hold itself; see
`docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md` phase 4a.

### D: comparison artifact, 1 check

2026-12-12 08:39:42, floor 72 guessed, all counts unknown: the arbiter's
`decision.autofire` is the category `early`, not a bomb, while the table
answers Plenty (guard 1, applied). The slot stayed Plenty, so the behaviour
agrees; a category cannot be compared with a bomb. No action.

## 6. Coverage of the table by this journal

955 replayed checks. Row counts are the table's final row (the hold can take
over a row's pick).

Design row numbers from `docs/ARCHITECTURE_PROPOSAL.md` 7.1; the hold is an
override after the row, not a numbered row.

| Row | Checks | Notes |
|-----|--------|-------|
| 1 prestige in progress | 0 | **INCOMPLETE**: no prestige run (owner decision 2026-12-12: prestige stays off until the upgrade tasks are done) |
| 2 target farming | 29 | floors 46, 51, 59, 62 |
| 3 Grainbow hunting | 0 | **INCOMPLETE**: the rainbow preset is not in use |
| 4 3x Experience buff | 63 | including 2 on a guessed floor (B2) |
| 5 contract floor | 5 | all five went on into the hold |
| 6 star floor (park order) | 0 | the deep preset's park order is empty; 95 star-park activities fall through to the value rows |
| 7+ value rows | 360 | 266 Veinmorpher excess, 77 vein spend, 12 Exp excess, 1 Plenty excess, 4 kept by guard 1 |
| last nothing applies (off) | 0 | the off row never fired in this data |
| (override) transmute hold | 498 | 301 star/vein activities, 197 farm |

Guards: guard 1 fired 4 times, guards 2, 3 and 6 never. Guard 4 (the slot
hysteresis) is in `facts`, not in `guards.apply`, so it has no reason line;
the captured `applied` belief is its input. 937 checks had an exact floor and
18 a guessed one.

Activities: star follow 536, star park 95, target farm 226, vein spend 79,
hold 11 (climb-floor hold), delve 5, climb 3. Floors: 46 (128), 51 (75), 59
(147), 60 (116), 62 (214), 65 (241), 72 (13), plus 21 checks on seven other
floors (19, 21, 30, 37, 57, 61, 63).

The preset under test is `deep` for all 955 checks (floor mode `veinmorph`
until 05:02:20, `delve_stars` after). Nothing in this journal exercises the
prestige, happybot or rainbow presets.

## 7. Owner sign-off list

1. **C1, contract hold bomb choice**: DECIDED 2026-12-12 - switch to the
   most valuable excess resource bomb (the legacy deep pick). Built as the
   table's rule in 3c (see section 5). The owner also noted that an excess
   Veinmorpher should pre-empt contracts from taking the hold at all; that is
   the phase 4a activity order, not this PR.
2. **The three B fixes** (section 4): confirm they describe the intended
   rules, in particular B1 (an excess resource bomb fires above the destruct
   floor) and B3 (the hold applies to a farm pick).
3. **The coverage gaps** in section 6: the prestige row, the hunting row and
   the non-empty park orders stay unverified until the owner's next prestige
   run and a rainbow workflow exist. The plan forbids inducing a prestige for
   this.

## 8. Confounded windows in the journal

The live bot changed during these 12.4 hours. Differences inside a window
were judged against the behaviour of that moment, not against today's code.

| Window (2026-12-11/12) | Live state |
|------------------------|------------|
| 21:44:45 to 22:56:12 | Strategy belief unavailable; 125 checks skipped |
| 22:31:26 to ~02:00 | Transmute hold trial (`pulse`/`alternate` not recorded in the journal, so indistinguishable from the adopted mode except the 12 forced-trial checks) |
| 00:01:43 to 01:37:48 | `TRANSMUTE_HOLD_FORCE=hold_floor` trial, 12 checks skipped by the trace |
| 00:07:19 | Last check before the 5e5218c rule was visible (first visible effect 02:58:04) |
| 05:02:20 | Floor mode switches to `delve_stars`; first "star preference" line |
| ~05:00 | `DEEP_HOLD_FLOOR` 65 to 0 (owner config change, not journalled; the replay's `cfg` never had the key, so a pre-05:00 hold on 65 was replayed as a star claim. The deep preset's order answers the same bomb either way, so no B1 to B3 evidence depends on it) |
| 23:20:22 and 08:39 to 09:02 | Six checks in `mode: "shadow"` (ARBITER_AUTOFIRE briefly off); the actuated bomb is then the legacy chain's |

Not covered by this journal: `saturn-autoplay` 2d21469 (star buff outranks
target farming in every floor mode; the target yields its floor during the
buff) and 878cf90 (`targets.yield_floor()`: a yielded target stays armed, so
prestige stays held and `targets.saving()` keeps banking Plenty and
Transmuter). Both were deployed after the journal's last record (09:09) and
must be merged into 3c before its PR. The table already keys its banking on
`saving` (armed), not on `target_floor` (the floor it holds), so a yielded
target keeps its charges and the buff row can fire; the row test
`test_a_yielded_but_armed_target_keeps_banking_its_charges` pins that.

## 9. What 3b changed in the code

- `features/policy/autofire.py`: B1, B3.
- `features/policy/guards.py`: B2.
- `tools/strategy_replay.py`: R1 to R4, and the difference groups now carry
  the arbiter's answer next to the actuated bomb, so a group reads "table X
  != actuated Y / arbiter Z".
- Tests: three row/guard tests for B1 to B3, one for the yielded-but-armed
  target, four replay tests for R1 to R3.

Checked: `tests.test_policy_autofire` 48, `tests.test_policy_facts` 21,
`tests.test_policy_journal` 3, `tests.test_arbiter` 15,
`tests.test_arbiter_cutover` 13, `tests.test_prestige_safety` 21,
`tests.test_strategy_replay` 14, full suite as recorded in the PR.

## 10. How to re-run

The journal copy is read-only and stays on the dev host, never in the repo.
Run the command in section 1; the JSON output lists every group with counts,
the first timestamp and one `why` line. Compare with the table in section 3;
a new group is a new difference to classify. The star-stage checks (1094 in
these files) are not part of the replay.

Nothing in this review confirms behaviour in the real game: it replays the
journal's beliefs, not the screen.

## 11. Replay after the cutover: the star-park ticks (journal 2026-12-12c)

Coordinator question (2026-12-12): the pre-3c arbiter keeps journaling
`legacy=veinmorph arbiter=transmuter` on the star floor 57 park; what does the
3c table answer on those ticks, does it match the actuated bomb, and why.

Journal: `~/obelisk-journal/2026-12-12c/` (three files, copied to a scratch
dir; the copy on the dev host was not written). 1099 `exp_autofire` records,
2026-12-12 02:47:21 to 13:47:01, all replayed through the 3c table with no
error and none skipped. The journal's cfg carries `BOMB_EXCESS` 2000,
`BOMB_EXCESS_RANGE` 100, `STAR_MAX_FLOOR` 60, star preference 1-8 and 55-60.

Star floor 57, 71 ticks (05:00:29 to 13:26:35, every floor read exactly):

| Legacy chain (`legacy.legacy_autofire`) | Table | Actuated | Ticks |
|----------------------------------------|-------|----------|-------|
| veinmorph | veinmorph | veinmorph | 36 |
| veinmorph | transmuter | transmuter | 25 |
| veinmorph | plenty | plenty | 5 |
| veinmorph | exp | exp | 2 |
| exp | plenty | plenty | 3 |

The table equals the **actuated** bomb on 71 of 71 ticks. It equals the legacy
chain on 36; the legacy chain says veinmorph on 68 of the 71 while the
actuation took another bomb on 32 of them, which is the line the coordinator
saw. Table reasons on the 71: 35 "value order: veinmorph excess", 18 "value
order: transmuter excess", 7 "contract floor: ..." (6 transmuter, 1 plenty),
4 "value order: plenty excess", 3 "transmute hold: Plenty on auto-fire"
(05:00 window), 2 "3x Experience buff: Exp Bomb", 1 "guard 6 (paused): kept
transmuter", 1 "vein spend: the Veinmorpher is in excess".

**Why the answers differ.** The deep preset's value order lists
`veinmorph excess` first, and `facts.stock_level` calls a stock in excess at
`BOMB_EXCESS` (2000) while the bomb is not firing, or at `BOMB_EXCESS_RANGE`
below it (1900) once it is. So the table takes the Veinmorpher only while its
charges are over that line; below it (1944 at 12:00:59, 1964 at 12:01:42 with
the Transmuter over its own line) the order moves on to the Transmuter, and
the 13:00:38 tick has the Veinmorpher over its line while the Transmuter
(1518) is not. The legacy chain has no such gate: `bp.veinmorph` fires the
Veinmorpher on a star floor inside the preference (55-60) with 100+ charges
(`buffered`), so it answers veinmorph on every tick it has any charges.

That gap is the owner's, not a table bug: the excess gate is owner 2026-12-06
("always while its stock is in excess, otherwise only inside the star
preference") and owner c 2026-12-09 (an excess Veinmorpher pre-empts the
contract hold); the pre-3c arbiter already applied it, and the table
reproduces the actuation. **No C item.**

For the record, the same copy replayed whole: 1029 of 1099 records equal the
actuated bomb, 533 of 575 star-park records do. None of the 70 residuals is a
floor-57 tick, and they fall into families this review already knows: 52 of
them sit in target-farm windows (an armed target in the arbiter's trace forces the
auto-fire slot outside the table, so the slot and the table answer
differently), the transmute hold turns the pick into Plenty on auto-fire, and
5 are the table's `vein_spend` taking an excess Veinmorpher ahead of a
contract floor hold with Deep Delve (owner c; the activity-order half is the
phase 4a note in section 5, floors 30, 37, 39 and 42 here). The star-park
floor 57 answer above is what the cutover actuates there today.
