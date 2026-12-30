# Phase 3b: the bomb table against real journal data

> **Archived 2026-12-31** ([README.md](README.md)): Difference review of phase 3b (the bomb table against journal data). The bomb table was deleted on 2026-12-30. This file is history and is no longer kept current.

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
`docs/archive/ARCHITECTURE_IMPLEMENTATION_PLAN.md` phase 4a.

### D: comparison artifact, 1 check

2026-12-12 08:39:42, floor 72 guessed, all counts unknown: the arbiter's
`decision.autofire` is the category `early`, not a bomb, while the table
answers Plenty (guard 1, applied). The slot stayed Plenty, so the behaviour
agrees; a category cannot be compared with a bomb. No action.

## 6. Coverage of the table by this journal

955 replayed checks. Row counts are the table's final row (the hold can take
over a row's pick).

Design row numbers from `docs/archive/ARCHITECTURE_PROPOSAL.md` 7.1; the hold is an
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
3. **C2, the below-excess Veinmorpher against a bomb in excess**: DECIDED
   2026-12-12 - the resource bomb in excess wins (today's actuated behaviour).
   Built as row 6's own guard (`autofire._star_vein_row`: stand aside when the
   value order has an excess entry) in 3c, section 11.3.
4. **The coverage gaps** in section 6: the prestige row, the hunting row and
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
`BOMB_EXCESS_RANGE` 100, `STAR_MAX_FLOOR` 60, star preference 1-8 and 55-60
(`STAR_PREFER_ZONE`).

### 11.1 The first answer was wrong in its conclusion

At `8063e72` the table matched the **actuated** bomb on all 71 floor-57 ticks
by taking the value order's excess entries whenever the Veinmorpher was below
1900 charges, and the legacy chain's veinmorph was written off as the
arbiter's own excess-first divergence ("no C item"). Coordinator follow-up
(2026-12-12): live does fire the Veinmorpher below excess on preferred star
floors (owner 2026-12-06, live `f302dcb` / `VEINMORPH_MIN_FLOOR`), and an
excess-only vein row would stop it after the cutover.

### 11.2 What the copy says per tick

149 records have the legacy chain answering veinmorph with fewer than 1900
charges (floors 5-60, every one inside a star preference range). At
`8063e72` the table answered veinmorph on **73** of them and exp (33),
transmuter (32) or plenty (11) on the rest.

The coordinator's 77 `actuated=veinmorph` records with
`bombs.veinmorph < 1900` are mostly a different rule: 74 of them sit in a
target-farm window (the arbiter's own line reads "target farms Valley veins on
floor 60: Veinmorpher"), which the table's row 2 already reproduced. One
(09:18:48, floor 46, 1867 charges) is a saving window: live's own decision was
plenty and the slot kept what it showed, so nothing chose the Veinmorpher
there.

### 11.3 The row, and the precedence 3c-C2

`autofire._star_vein_row`, row 6 in the module's order: the Veinmorpher's own
answer, `_vein_eligible(f, None)`, which is the live picker (`floors.vein_prefer`
-> `bp.veinmorph`) reading the same `cfg["star_prefer"]`, `star_max_floor` and
`veinmorph_min_floor` the live code reads. It runs after the contract row,
before the star floor's park order and the value rows, and stands aside on a
prestige run whose Exp can fire (owner 2026-12-10, `bp.exp_over_vein`).

**3c-C2, DECIDED 2026-12-12: the resource bomb in excess wins.** On a
preferred star floor with the Veinmorpher below its excess and Plenty or the
Transmuter in excess, the resource bomb in excess is the pick - today's
actuated behaviour, the pre-3c arbiter's choice, and the 24 floor-57 ticks
where the owner's 2026-12-06 star-floor rule alone would have kept the
Veinmorpher. Row 6 therefore stands aside whenever the value order has an
excess entry to take (`_excess_pick`). Exp below `EXP_MIN_FLOOR` stays guard
7's business. Pinned by
`test_row_6_c2_a_resource_bomb_in_excess_wins`: floor 57, 1944 Veinmorpher
charges, 2023 Transmuter in excess -> transmuter; the same counts with the
veins off (nothing in excess) -> veinmorph. The firing hysteresis is untouched
(an applied Veinmorpher at 1944 stays, at 1200 the rule switches away).

### 11.4 What the decided rule does to the replay

Row 6 is live on only 3 of the copy's 1099 checks under the decided rule (all
with the floor unread: the picker keeps an applied Veinmorpher there, and live
actuated veinmorph too). Everything else keeps the pre-row answer:

- the 149 below-excess-vein checks: table veinmorph on 73, exp 33, transmuter
  32, plenty 11 - identical to the row-3 answer, and 128 of the 149 match the
  actuated bomb;
- star floor 57, 71 ticks: the table equals the **actuated** bomb on all 71
  (36 veinmorph, 25 transmuter, 5 plenty, 2 exp, 3 exp->plenty) and the legacy
  chain on 36. The 24 ticks where the legacy chain and the arbiter disagree
  are C2, decided for the arbiter's side;
- whole copy: 1029 of 1099 records equal the actuated bomb, 533 of the 575
  star-park records do, and 487 of 1085 equal the legacy chain.

No C item left: C2 is decided, the row encodes the owner's star-floor rule
with the decided precedence, and the guards already handle Exp below 60. Not
verified in game: the row is unit- and journal-level only.

## 12. DEEP_RESOURCE_BOMBS: the setting mirrored, no replay needed

Live `5bd9c50` (2026-12-12 19:57) added the setting `DEEP_RESOURCE_BOMBS`
(`transmuter+plenty` default, `plenty+transmuter`, `plenty`) and took the Exp
Bomb out of the deep order below `EXP_MIN_FLOOR`. Both sides were mirrored on
`arch/p3c-bomb-cutover` (merge `770f33b`, build `f9c05e2`):

- the table: the value rows' order is the strategy's `bombs.order` with the
  chosen rank and without Exp entries below the floor
  (`bomb_policy.deep_order` + `facts.value_order`); guard 7's substitute is
  `bp.resource_fallback` (Plenty alone under `plenty`);
- the reverse shadow: `Obs.deep_choice`, `_deep_value(obs, floor)` for the
  parked pick and the deep pick, `resource_fallback` in `exp_floor_block`.

No journal replay is quoted for this one: the setting changes which resource
bomb a row takes, not a rule, and every rule it touches already has a replayed
owner decision. What pins it instead is a whole-check comparison,
`test_arbiter_cutover.DeepResourceBombsCutoverTest`, which runs
`manage_autofire` and asserts the actuated table and the journaled shadow
agree for each of the three values below and above `EXP_MIN_FLOOR`, in the Exp
limit's fallback, and with an excess Veinmorpher against Plenty.

Two live/look-alike notes for the next comparison:

- live applies the choice in its own copy of the deep order (`bp.deep_value`)
  on every deep pick; the table applies it to the strategy's order, so a
  preset whose order lists `resource` (the generic entry, e.g. `leveling`)
  keeps that entry and only the named Plenty / Transmuter rows are ranked;
- live's parked pick passes the *parked* floor to `deep_value`, the table uses
  the current floor. The deep preset has no park order, so the difference
  cannot show today; a preset with a park order that lists Exp would show it
  below `EXP_MIN_FLOOR`.

## 13. The phase 3c review sweep: two groups explained (2026-12-13)

A review of PR #7 swept 8,640 observation combinations through both sides
(`legacy_autofire.decide` and the table, `autofire.judge`) and found two
groups of differences. Both are explained, neither is a defect; only the
first is a behaviour change and it is now listed in the PR.

### Group A (528): the destruct floor with the stock unread

Shape: an exact floor at or past `BOMB_DESTRUCT_FLOOR` (60), the
Mega/Infinity charges unread, so the legacy chain's
`bomb_policy.pick_destruct` answers `mega` (its all-unknown fallback), while
the table's destructive row names nothing and the floor falls to the next
value row (Exp or a resource bomb if one is worth firing) or `off`.

Reproduced through the real `manage_autofire` call
(`tests/test_arbiter_cutover._Check`): floor 60, Exp 200 available,
Plenty/Transmuter 0, Mega/Infinity unread -> table `exp` ("value order: exp
available"), legacy `mega`; the same frame with the counts read -> `mega` on
both sides. So the unread stock is the whole cause, not the row order.

Which answer is right: the table's. Design guard 3 (section 7.8, item 3;
accepted 2026-12-11): an unknown stock never starts a bomb and may only keep
what is applied. Only Founders is exempt (`facts.UNTRACKED`), because its charges
cannot be counted from the screen at all; Mega and Infinity are counted every
check. The blind Mega is the failure mode the guard removes, and the phase
safety rule ("missing means never") points the same way.

How narrow it is live: the counts are read in the same call that decides
(`floors._bomb_count` for both destruct bombs into `_last_destruct`), so the
stock is unknown only while that memory is empty (a fresh process) and this
check's panel read failed while a later frame of the same call shows the
panel. In every other case the actuation stops at "bomb panel not visible"
and nothing moves. Evidence from the three 2026-12-12 journal copies: 3,519
auto-fire checks, 537 at floor 60, `bombs.mega` read in every one; the panel
read itself was missing in 10 checks (4 at floor 60 or deeper), each with the
remembered count present. The reverse-shadow differences of this group
therefore have to be read against guard 3, not as regressions.

### Group B (48): Exp in excess below its start floor, `EXP_MIN_FLOOR` 0

Shape: a floor below the destruct floor with Exp charges in excess and
`EXP_MIN_FLOOR` 0. The legacy deep pick ranks Exp in excess by stock alone
(`bomb_policy.deep_category`), while the table's Exp rows also require the
strategy's Exp gate open and the floor at or past the Exp start floor
(`autofire._exp_eligible`; 38 in excess, 44 available in the deep preset), so
an available Transmuter or Plenty row wins.

It is not one of the four owner decisions in the PR; it is the accepted Exp
eligibility (design 7.1) meeting the legacy stock-only ranking. It cannot
occur with the live setting: `EXP_MIN_FLOOR` 1000 blocks Exp below the floor
on both sides (`facts.value_order` / `_deep_exp` drop the Exp entries for the
table, `bp.exp_floor_block` for the shadow). Verified at floor 12 with Exp
2000 in excess and Plenty/Transmuter 300: limit 1000 -> `transmuter` on both
sides; limit 0 -> table `transmuter`, legacy `exp`.

A third, unrelated difference showed up in the same check while testing group
B and is not new: with `EXP_MIN_FLOOR` set and both resource stocks at 0, the
legacy resource rule answers "early" (no `resource_min` set -> `early`,
resolved to Plenty) while the table's available rows do not fire and the
answer is `off`. That is the stock-level rule of the table (0 is `empty`, an
unknown stock never starts a bomb), already covered by the stock-level tests
and not reachable in a run whose resource stocks are actually available.
