# Simplification plan (2026-12-30)

Status: accepted by the owner on 2026-12-30, with the decisions in section 2.
**S0 is built** (section 4). S1 to S7 are not.

This plan replaces [ARCHITECTURE_REMAINING_PLAN.md](archive/ARCHITECTURE_REMAINING_PLAN.md)
(2026-12-13). That plan was written before the frame loop
([WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md), live 2026-12-23) and the combo
rows ([COMBO_ROWS_PLAN.md](COMBO_ROWS_PLAN.md), cut over live 2026-12-28), and
several of its phases reshape code the combo rows plan deletes. Section 5 maps
each old phase to its new home. The rules of its section 0 (prestige safety,
shadow before control, the cold-start review, tests that pin behaviour) still
apply to every phase here; since 2026-12-31 they are in
[STANDING_RULES.md](STANDING_RULES.md).

Basis: a survey of the code at `028b2b51` and of the live bot's saved settings
on 2026-12-30.

## 1. What the survey found

Where the old plan stands:

- No phase R2 to R13 is fully done. R9's change 2 shipped differently (PR #32).
- The combo rows decide bomb, pulse, clicks and suits on the live bot
  (`COMBO_ROWS_ACTUATE` on). The old rules still run on every bomb check, as a
  shadow (`floors.legacy_bomb`) and as the fallback when a row fails
  (`arbiter.decide`).
- R13 waited for an owner-chosen prestige run. Prestiges ran on 2026-12-26; no
  record shows the shadow journals were reviewed.

Dashboard:

- Settings shows 259 keys: 85 from the registry, 174 hand-written ones that all
  need a restart (ROIs, match thresholds, template paths, 18 log levels).
- Five workflow switches are strategy fields under another name (Build Targets,
  Deep Delve, Contract buys, Exp Gain rush, Auto-Prestige). Four have a second
  switch on the Strategy card.
- Some features need two or three switches: the Archaeology plan (workflow,
  plan `enabled`, not `dry_run`; the last two have no dashboard control), the
  Chaos Totem (`BUFF_ZONE_MODE` act and workflow `buff_totem`), Exp Gain rush
  (its switch and `EXP_GAIN_TARGET` above 0; it is 0 live).
- `floor_mode` is a ten-option selector that supplies defaults for four
  activity switches. Live, preset `prestige` carries `floor_mode: pets` and
  `deep` carries `contracts`.
- The Stars and Smart Craft switches reset on a restart; every other row of the
  same list is saved.
- 19 of the 31 live workflows were off. The editor offers 19 conditions and 5
  step types no shipped workflow uses.

Not on the watch list yet:

- `items` (60 s thread, own lock) and Smart Craft (own thread, lock and yield
  protocol) are workers of the old kind.
- `mine_holds` and `transmute_hold` capture their own frames and compute
  `on_mine` and the rainbow test again.
- Three gRPC streams can be open at once (`pulse_record`, `transmute_stats`,
  `arch_crosshairs_fast`).
- Bomb counts, the auto-fire slot and the Chain and drone toggles are read by
  `transmute_hold.read` and by `floors._manage_autofire`; no watcher publishes
  them.
- `star_levels` opens Currencies for balances the `resource_panel` watcher
  partly reads on the mine (`resource_panel.latest()` has no caller).

Duplicates:

- Two activity derivations with different orders: `facts._claims` (target
  before star park) and `activities.claims`.
- Menu-open and close-menu checks in six modules with differing ROIs; the
  close-button region is written in four files.
- Atomic JSON writes by hand in five modules beside `config/json_store.py`;
  polling loops in five beside `core/poll.py`; log rotation in three.

Superseded:

- The old bomb rules and their shadows, about 2,900 runtime lines:
  `policy/autofire.py`, `legacy_autofire.py`, `combos_legacy.py`,
  `combo_diffs.py`, `hold_bands.py`, `guards.py`, about 175 lines of
  `bomb_policy.py`, the `alternate` and `transmute+pulse` hold modes, the
  interim suit switcher, and about 20 settings that only they read.
- `features/floors.py` has 3,073 lines and 37 names reassigned through
  `global`; 27 test files read its private names.

## 2. Owner decisions (2026-12-30)

1. **Smart Craft is retired.**
2. **`level_up_early_game` and `rainbow_floor_bombs` are removed.**
3. **Settings: an Advanced fold is enough.** A setting that is not needed is
   retired or merged with another.
4. **Prestige: keep the most current mechanism**, with settings that give
   flexibility in practice: time, level, floor. The unused shadow table is not
   cut over.
5. **The switches that replace `floor_mode`** get intuitive names, listed here
   with descriptions (section 3). The main activities are all in one place,
   and each switch is also shown where its own settings are.

## 3. Activities: names, descriptions and where they are shown

One stored value per switch (the strategy store), shown in two places: the
Activities card on Home, and the page that holds the feature's own settings.
Both controls write the same field, so they cannot disagree. A workflow row
whose switch is one of these shows the state and links to it; it has no second
switch.

Changed on 2027-01-01 (owner; [changelog.d/2027-01-01-activity-order.md](changelog.d/2027-01-01-activity-order.md)):
the two star switches are one, "Follow stars", with three rules, and the rows are in three groups
(activities in the owner's order, routines, settings).

| Name on the dashboard | Description shown | Field | Also shown on | Replaces |
|---|---|---|---|---|
| **Build targets** | Farm what the next target costs, then buy it. | `activities.target_farm` | Targets tab, top | workflow switch Build Targets; card field "Target farming" |
| **Park on star buffs** | Stay on a star floor while a star buff runs. | `activities.star_park` | Stars section | card field "Star park"; `floor_mode` default |
| **Follow star floors** | Between buffs, move to the best star floor. | `activities.star_follow` | Stars section | card field "Star floors"; `floor_mode` default |
| **Climb first, then stars** | Ignore stars until the run has reached its climb floor. | `activities.star_follow.after_climb` (new) | Stars section | `floor_mode` progression / pets / happybot branches |
| **Contract farming** | Jump to contract floors and clear them. | `activities.delve` | Contracts section | workflow switch Deep Delve; card field "Deep Delve" |
| **Contract buys** | Complete contracts and buy the plan's rows. | `buy.contracts_on` | Contracts section | workflow switch Contracts; card field "Contract buys" |
| **Hold a floor** | Stay on one floor: the floor given, or the run's climb floor when it is 0. | `activities.hold` and `activities.hold.floor` (takes over `DEEP_HOLD_FLOOR`) | Home only | card field "Hold a floor" plus setting `DEEP_HOLD_FLOOR` |
| **Prestige** | Prestige by itself when the rule below is met. | `prestige.rule` (never when off) | Prestige section | workflow switch Auto-Prestige; the read-only card field |
| **Buy upgrades** | Buy on the Upgrades page during Craft + Buy. Off: craft only. | `buy.upgrades` | Buying section | unchanged |
| **Sell surplus ore** | Sell ore the run has no further use for. | `buy.sell_surplus` | Buying section | also `SELL_MODE` (one control: off / surplus / targets) |
| **Drone swapping** | Change drone suits as the rows on the card say. | `drones.switching` | Bombs & drones card | card field "Drone swapping" (the duplicate on the Strategy card goes) |

Sections, in the order of the page:

- **Stars section** (new, on Home under Activities): the two star switches, the
  climb switch, the zone and the sign (`STAR_PREFER_ZONE`, `STAR_SIGN`),
  `STAR_CHASE_FROM_FLOOR` and `STAR_CHASE_MAXED`. `STAR_PREFER_ZONE` is split
  into a ranking (auto, deepest, most left, least level) and a zone filter; its
  one-off pairs (`virtual+cloud`, `valley+stone`) become two ticked zones.
- **Contracts section**: Contract farming, Contract buys and the plan
  (`prestige` / `deep`; `fight` goes unless the owner wants it kept).
- **Prestige section** (decision 4): the switch, the limits and the buff wait.
  "At the latest, level", "After minutes" and "At floor" are off at 0. "At
  level" is the one exception: at 0 it means the XP rule the store already
  resolves it to (`prestige.rule: "level"` with `at_level` 0 is `xp`), not
  "no level limit". Only the switch turns prestige off. The bot prestiges when
  the first limit that is set is reached, never earlier than the hold rule
  allows.

  | Setting | Meaning | Today |
  |---|---|---|
  | At level | prestige at this level | `prestige.at_level` |
  | At the latest, level | upper bound while the Exp Bomb still has charges | `prestige.latest_level` |
  | After minutes | prestige when the run is this old | new |
  | At floor | prestige when the deepest floor reached is this one | new |
  | Wait for buffs, at most (min) | hold a due prestige while a buff runs | `PRESTIGE_HOLD_MAX_MIN` |

  `prestige.mode_level` ("Floor mode prestige level") merges into "At level".
  The XP rule stays as the meaning of "At level 0" while a preset uses it;
  the control shows "by XP" for 0 so the two readings cannot be confused.

Removed from the card by this: `floor_mode`, `prestige.rule` as a read-only
line, `prestige.mode_level`, `activities.vein_spend` (combo rows plan, section
7), and `chain.default` / `chain.always_running` / `chain.run_floor`, which
become one control "Chain: running / paused / running from floor N".

## 4. Roadmap

| Phase | Content | Behaviour | Needs |
|---|---|---|---|
| **S0** | Sweep: dead code, a dead setting, superseded workflows and route, the Smart Craft pause gap, doc statuses | none, except the pause fix | built |
| **S1** | Combo rows PR 5: delete the old rules, the other hold modes, the interim suit switcher and their settings | none while the rows are on | the two items below |
| **S2** | Prestige: one mechanism, with the limits of section 3 | new limits only when set | built |
| **S3** | One switch per feature: section 3, `floor_mode` dissolved | dashboard; parity grid for the floor | S1 |
| **S4** | Settings: Advanced fold, retire and merge, drop migrated keys | dashboard | - |
| **S5** | One claim, one decision | small; shadow first | S1 |
| **S6** | Watcher fold-ins; Smart Craft retired | timing of the drone resume | S5 for the facts |
| **S7** | Structure: split `floors.py`, shared helpers, editor, docs | none | last |

S0, S1, S2 and S4 are independent. S3 and S5 are much smaller after S1.

### S0. Sweep (built 2026-12-30)

- Workflows removed from the shipped table: `world2_craft_buy`,
  `example_use_item`, `change_drone_one`, `change_drone_two`,
  `buy_drone_points`, `rainbow_floor_bombs`, `level_up_early_game` (937 lines
  of `config/config_workflows.py`). A saved `config/user_workflows.json` keeps
  its own copies; the live bot has no such file. Their entries in
  `temp/workflow_auto.json` are inert.
- Setting `TRANSMUTE_HOLD_MAX_S` retired (nothing read it since the "long"
  hold mode went); the settings migration drops a saved value.
- Route `/api/floor_priority` removed; `POST /api/strategy/field` with key
  `floor_mode` does the same.
- Ten functions with no reference removed: `arch_plan.row_kind`,
  `settings_migration.has_legacy`, `arbiter._same_slot`,
  `drone_suits.protocol_due_at`, `floors._early_count`,
  `floors.mode_prestige_level`, `game_data.export_mtime`, `ore_map.floor_hp`,
  `strategy._str_setting`, `strategy._fresh_section`.
- Fix: `smart_craft._return_with_lock` took the action lock during the owner's
  pause; it now postpones.
- Documentation statuses corrected.

Left for a later phase, with the reason:

- `POST /api/config/settings` (full replace): four test files use it as their
  way in. It goes with S4, when those tests move to `/patch`.
- `CONTRACT_FLOOR_FOLLOW` and condition `contract_follow_on`: no shipped
  workflow uses the condition, but a saved workflow may. S4.
- Step type `rainbow_check`: its only shipped user is gone. S7, with the other
  unused step types and conditions.
- Functions only tests call (`floors.veinmorph_wanted`, `panel_deepest` and
  others): S1 and S7 delete them with their tests.

### S1. Combo rows PR 5

As [COMBO_ROWS_PLAN.md](COMBO_ROWS_PLAN.md) section 6 describes, plus:

1. **A fallback that is not the old rules.** When a row fails today,
   `arbiter.decide` recomputes with the old tables. New: keep the applied
   bomb, leave suits alone, pulse off, log and count the error.
2. **The delve latch.** A note of 2026-12-28 says `contracts_delve` cannot
   start while the rows are on, because only `floors.delve_on()` advances its
   latch. Verify in a test first; fix before the deletion, since PR 5 removes
   the path that advances it.

Also deleted here: `legacy_autofire.py` and `floors.legacy_bomb`, the
`buy.legacy_*` comparison (the table error then answers "buy nothing"),
`tools/strategy_replay.py --combos` and the legacy sections of
`tools/arbiter_journal.py`, ten test files that only cover the old rules.
`COMBO_ROWS_ACTUATE`, `SUIT_SWITCH` and `SUIT_PROTOCOL_ACTUATE` go; the
settings migration drops the keys.

Covers old R7 (obsolete: the table it reshapes is deleted), R10, the bomb and
buy halves of R13, change 2 of R8 and most of R12's readers.

### S2. Prestige (decision 4) (built 2026-12-30)

- Keep `prestige_check`, `prestige_gate` and `prestige_hold`.
  Delete `policy/prestige.py` as a shadow table and the journal comparison in
  `workflows.py`; keep safety cases 17 and 18.
- Add "After minutes" and "At floor" (section 3) as strategy fields read by
  `prestige_gate`. Both default to 0 (off), so nothing changes until set.
- Merge `prestige.mode_level` into `prestige.at_level` (store migration).
- `test_prestige_safety` passes with no case removed; every new limit defaults
  to never.

As built:

- Fields `prestige.after_minutes` (0 to 10080) and `prestige.at_floor` (0 to
  999), store version 8. `prestige_gate.limits_due` is the one reader; the
  `prestige_check` step asks it on all three of its paths (level, XP, stall)
  after the target hold and before the buff hold. A limit only ever turns
  "not due" into "due", and only while the rule is `level` or `xp`.
- What "fresh" means. Both limits first need a level reading no older than
  30 s that can belong to the tracker's run (`run_tracker.level_in_run`: not
  more than 5 levels below the run's best), because after a prestige the
  tracker has not confirmed yet the old run's age and deepest floor are still
  stored (PR #300 review). Then, after minutes: the run tracker's run age. At
  floor: `econ.deepest_floor()` above 0, an exact current floor
  (`state.current_floor` set and not stale) and a run at least as old as the
  step's `min_run_s`. Anything else is not due.
- `prestige.mode_level`: the check always prestiged at `at_level`, so the
  migration keeps every saved `at_level` as it is and drops the second number
  (the live store had pets at 180 beside a `mode_level` of 163). **One
  behaviour change comes with it:** the `prestige_level` watcher, which only
  asks for an earlier check, used to read `mode_level` and so was silent
  outside the pets and Happy-Bot floor modes. It now reads
  `prestige_gate.early_check_level`: the level rule's `at_level`, or its
  `latest_level` when that is higher, in every preset. In the `prestige`
  preset the check at the "at the latest" level therefore comes up to 60 s
  sooner.
- One guard was added to the kept mechanism, from the review of PR #300:
  while a fresh level reading is more than 5 levels below the tracked run's
  best (a prestige by hand, not yet confirmed by the tracker's three
  readings), `prestige_check` is not due and the watcher is silent. It only
  postpones, by about 10 s.
- Safety case 18 asked the deleted table; it now asks the live path the same
  question on the same grid (interlock refuses, watcher silent, no limit due,
  the real `auto_prestige` steps tap nothing), also with both limits set.
  Cases 19 to 24 are the limits. `tests/test_policy_prestige.py` went with
  the table.
- Left for S3: the Prestige section's layout and the "by XP" wording for
  "At level" 0. The two limits are ordinary rows of the Strategy card's
  Prestige group until then, and the card's summary line names a set limit.

### S3. One switch per feature

Status: built 2026-12-31 in three PRs: S3a (#311), S3b (#318) and S3c. Since
2027-01-01 (DASHBOARD_REDESIGN.md PR 5) the sections are gone: the Run page shows
each control once, with the settings of an activity under its row.

- Section 3's table, built: the Activities card, the sections, and the
  switches repeated on their pages through one shared control. **Built in
  S3a:** `config/strategies.LAYOUT` says where each row is shown; the page
  has one mount per section and `dashboard-strategy.js` draws every copy of
  a row from one payload. The names and descriptions are the table's. Three
  rows are controls over stored fields: Prestige on/off (the confirm step is
  the store's own, bound to the candidate shown), Sell off / surplus /
  targets, Chain running / paused / running from floor N. The four workflow
  rows that are activities show their state and lead to the control. Not yet,
  because they belong to S3b: "Climb first, then stars", the floor number of
  "Hold a floor", the star zone split and the removal of `floor_mode`, which
  is still a row of the Activities card. The contract plan `fight` is kept
  (no owner word to remove it).
- `floor_mode` dissolved as old R6 describes (parity grid over every preset,
  saved mode and belief; store migration; `FLOOR_PRIORITY_MODES`,
  `floor_priority()` and `active_priority()` deleted). **Built in S3b**, store
  version 9. As built:
  - Five stored parameters replace every mode branch:
    `activities.star_follow.after_climb` ("Climb first, then stars"),
    `activities.star_park.follow` ("Keep moving during a buff": the second
    branch of old R6, `buff_only`, which section 3's table did not list),
    `stars.lowest_stone` (the Platinize preset), `activities.hold.floor` (the
    setting `DEEP_HOLD_FLOOR`, now retired) and `buy.every_pass` (the pets and
    Happy-Bot "Buy All every pass", which was a derived line on the card).
    The modes' vetoes (star following in contracts and leveling, Deep Delve
    outside three modes) are written into the switches themselves.
  - Parity: `tests/test_floor_mode_parity.py`, 3,432 store cells (preset,
    saved mode, prestige switch, activity overrides, hold floor) times 96
    belief cells, against golden answers written by the mode-based code at
    commit 3231b838. Every cell has the same floor owner. One combination had
    two answers in the old code (the `leveling` mode with Star park switched
    on by hand: the claim followed, the panel helpers parked); the claim is
    kept and the two helper views follow it. No preset or known store has it.
  - "Hold a floor" differs from the table's wording on purpose: the floor
    given applies in a run that never prestiges; a run that prestiges holds
    its climb floor, as before. Making 0 mean "the climb floor" in a run
    that never prestiges would have moved the miner in existing stores.
  - The star zone split of section 3 is not built: `STAR_PRIORITY` (#306)
    replaced `STAR_PREFER_ZONE` and `STAR_SIGN` with one tag list, which the
    Stars section shows.
- The Stars switch is saved like a workflow switch. **Built in S3a**
  (`temp/workflow_auto.json`, key `stars`).
- Archaeology plan `enabled` and `dry_run` get controls on the Arch tab.
  **Built in S3c:** two switches at the top of the Stat build card
  (`PATCH /api/arch/plan`). The workflow row "Archaeology: enact the plan"
  keeps its own Auto switch: the plan can be on while nothing is scheduled.
- The Chaos Totem needs one switch: workflow `buff_totem` on means act.
  **Built in S3c:** the Bomb Recharge detector no longer asks
  `BUFF_ZONE_MODE`; the workflow's switch is the only one.
- Exp Gain rush: the switch goes; a target above 0 is the switch. **Built in
  S3c:** the field `buy.exp_gain_rush` is retired; the workflow is on exactly
  while `EXP_GAIN_TARGET` is above 0, and its row leads to the target.
- "Run now" buttons that repeat a workflow row use the row's own run.
  **Already the case** when S3c looked: the Arch tab's two buttons and the
  Resources read send `wf_run:<slug>`; no button sends another "now" command.
  A test pins it.

### S4. Settings

Status: built 2026-12-30 in two PRs (#299 the default view and the Advanced
fold, #301 the retirements, the file drop and the route removal) and a third
for the reader rename of old R12, after S1.

- Default view: Account, Strategy and a short Tuning list. Everything else
  under an **Advanced** fold, closed, searchable. **Built:** the list is
  `registry.TUNING` (ten settings, chosen from the local-configuration tables
  of the changelog and the names of the live bot's saved keys), served by
  `/api/config/layout`; 38 controls are in the default view and the rest under
  the fold (221 of 259 at the first PR, 212 of 250 after the retirements).
- Retire: keys with no reader; the `*_LOG_LEVEL*` family becomes one level per
  component; `CONTRACT_FLOOR_FOLLOW`. **Built (2026-12-30, second PR):** nine
  keys retired. A search of every settings name against the code found one
  key nothing read (`LOOTBUG_LOG_LEVEL_BUSY`); the other seven per-event log
  levels were merged into their component's level (`LOOTBUG_LOG_LEVEL_DETECT`,
  `_CLICK`, `_BONUS`, `FOUNDERS_LOG_LEVEL_CLICK`, `FREEBIES_LOG_LEVEL_CLAIMED`,
  `WORKFLOWS_LOG_LEVEL_STEP`, `_BUSY`), eleven levels are left, one per
  component. `CONTRACT_FLOOR_FOLLOW` is gone under both its old sections; the
  condition `contract_follow_on` still loads and is never true.
- Old R12: readers use the new names, the migration drops moved and retired
  keys from the file with a backup. **Built:** the file drop, once the
  strategy store is saved (#301), and, after S1 had deleted most of the
  readers, the rename (third PR): the settings module holds each setting
  under its key, the old attribute names (`BOMB_EXCESS`, `BOMB_EXCESS_START`,
  `BOMB_EXCESS_RANGE`, `STAR_MAX_FLOOR`) and the registry's `attr=` alias are
  gone, and the five remaining readers use `registry.read(s, key)`.
- `POST /api/config/settings` removed. **Built:** the route answers 405; five
  test files moved to the patch route.

### S5. One claim, one decision

**Complete 2026-12-31**: S5a, S5b and S5c are built and live; S5d is decided (shadow and trial setting, see its row).

Old R2 to R5, on what is left after S1 (Chain, drone pause, mine holds):

- `arbiter.decide` computes the claim before the tables and runs once per
  step; `facts._claims` and its order go.
- `_manage_autofire` actuates the Decision; table errors are counted and shown.
- The legacy flags become views of `state.floor_claim`; `_sync_legacy` goes.
- The Floor Auto guard asks for an urgent `floor_manager` run instead of
  tapping.

Shadow first where a tap could change, as the old plan says.

**Status.**

| PR | What | State |
| --- | --- | --- |
| S5a | The claim before the tables; the star step journals the decision it acted on (no second `decide`); `auto_floor` is a belief, so `facts.build` and `facts.live` answer alike; table, claim and row errors counted in `state.policy_errors` and shown on the Why? card; the floor check compares its own Chain, pause mode, toggles, right toggle and mine-hold answers with the Decision and journals differences as `decision_vs_live` | built 2026-12-30, **comparing only** |
| S5b | `_manage_autofire` actuates the Decision for those controls; its own `facts.live` call goes | **done 2026-12-31.** Evidence: 253 live checks with the comparison only, test window A (35 checks over `climb`, `target_farm`, `delve`, `star_park`), then 507 checks overnight with the trial setting on, 490 of them switched from the Decision: no difference, no table or decision error. Clean-up: the check's own `facts.live` call, `decision_vs_live`, the trace key `controls_from` and the setting `FLOOR_CHECK_USES_DECISION` (retired by the settings migration) are deleted. The check reads, decides once, then switches toggles, pause mode and bomb. The Decision's controls are used also when no row names a bomb; without a usable Decision the old fallback applies (`_table_fallback`): the strategy's run-floor rule keeps the Chain, the pause mode is off, Cherry stays paused, the right toggle is left as it is, and the mine holds are denied (`mine_holds_allowed` is cleared) |
| S5c | The legacy flags as views; `_sync_legacy` goes. Built as views of the claim the actuator last **applied** (`features/floor_view.py`: `state.floor_applied`, `state.floor_star_floor`), not of `state.floor_claim`: that one is published before the action and would call a failed move a park. `state.star_floor_active`, `floors._buff_parked`, `_parked_final` and `_parked_floor` are deleted. Not done on purpose: `release_buff_park` still ends the park itself (the old plan's "only request the run" would change when the drones unpause), and the actuator still clears `target_floor` | built 2026-12-30, same answers as the flags |
| S5d | The Floor Auto guard requests an urgent `floor_manager` run instead of tapping | **decided 2026-12-31: stays a shadow with an off-by-default trial.** Built: once per "Auto is off" episode the guard journals `would_request` (stage `floor_auto`) and, when Auto is on again, after how long and by which path; it keeps tapping. `FLOOR_AUTO_GUARD_REQUEST` (default off) makes it request the run, with a tap when `floor_manager` is off, the queue refuses or Auto is still off after 20 s. Not made the default: no live data exists. On the live preset a floor is always held, so the guard is blocked and wrote no record in a night and in test window A. Revisit when a preset leaves the floor free and the game switches Auto off there: compare `after_s` by tap and by request |

Why S5a only compares: a parity grid (`tests/test_one_decision.py`, about 4,000
combinations of floor, slot, strategy, mine-hold setting, pause and floor
claim) shows the two paths give the same answers from the same inputs. The
inputs are not always the same on the live bot: the floor check's tables see
the slot from memory (`floors._applied` as the last check left it) and the
Decision sees the slot read on this check's frame. They differ on the first
check after a restart and after a slot change the bot did not make, and then
the right toggle's "Transmuter on auto" row can answer differently. That is a
tap that could change, so it is journaled first. Expected after the cut-over:
the Decision's answer is the better one (the screen is the truth), and the
difference disappears with the second path.

### S6. Watcher fold-ins

**Complete 2026-12-31**: every piece below is built, built as a trial setting, or decided against with the reason in the status table.

- `items` becomes a workflow with an `every_s` trigger.
- Smart Craft retired: move the helpers other modules import
  (`workflows`, `skill_tree`, `floor_auto`, `freebies`) to their own module,
  then delete the worker, its 33 settings and its row.
- `mine_holds` and `transmute_hold` take frames from `core.frames`.
- One shared gRPC stream with subscribers.
- Watchers that record the auto-fire slot, bomb counts and the Chain and drone
  toggles; `transmute_hold.read` and `_manage_autofire` read the record.
- `star_levels` uses `resource_panel.latest()` when it is fresh.
- Old R9: `leaves_mine` on workflows that open menus, the engine resumes
  drones as a pre-step; `HoldState` and `DelveClaimState`.

**Status.**

| Piece | State |
| --- | --- |
| Smart Craft retired | built 2026-12-30 (PR #302) |
| `star_levels` and the resource panel | built 2026-12-31 as a hint, not a balance: the panel's totals are rounded to three digits, so a fresh total that covers a cost makes the exact Currencies read due now (no earlier than `min_read_s` after the last read) and the exact read still decides. Later that day the totals became recorded balances (`game_data.note_totals`), so a star total can open the page without that read |
| `items` as a workflow | built 2026-12-31: workflow `items` (`every_s` 60, step `items_cycle`); the thread and `ITEMS_CHECK_INTERVAL_S` are gone. `ITEMS_ENABLED` stays the master switch because it also gates every `use_items` step |
| `mine_holds` on `core.frames` | shadow and trial setting built 2026-12-31: `MINE_HOLDS_FRAMES` `own` (default, a capture per round as before; the five-minute summary says how often a fresh shared frame was there and agreed) or `shared` (the frame loop's newest frame, no capture; the holds follow each other more closely). To finish: read the summary lines of a deployed day, try `shared`, then make it the only way and delete the setting and `_frame` |
| `transmute_hold` on `core.frames` | **decided against 2026-12-31**: the pulse worker's rule is that no frame is reused and every Fire input follows a capture that just showed the Transmuter selected and the slow mode (review follow-up 1, B2; the bomb rotation changes both with no input of ours). `core.frames` holds a frame up to 0.43 s old, so reading it there would break that rule. In react mode the worker already reads the emulator's 60 fps stream, otherwise a capture per step |
| One shared gRPC stream | **not needed** (decided 2026-12-31). `core/emu_grpc.py` counts the screenshot streams open at once (`stream_stats()`, a `[GRPC]` log line when a second one opens and when the overlap ends). Live 04:35 to 08:02 on 2026-12-31: no two streams were ever open together, so one shared stream would have saved nothing, and it would put a dispatcher into the pulse's frame-to-press path. The counter stays; revisit only if the log shows overlaps (the fast crosshairs or the transmute statistics running during a pulse) |
| Recorder watchers (auto-fire slot, bomb counts, Chain, drone toggles) | shadow built 2026-12-31: watcher `hud_record` (`features/hud_record.py`, every 2 s on a mine frame) records the slot, five bomb counts and the drone toggles; the floor check compares its own slot and counts with the record and journals differences (stage `hud_record`, counters `state.hud_record_shadow`). Nothing reads the record to act yet. Not built: the Chain toggle in the record, `transmute_hold.read` and `_manage_autofire` reading the record instead of the screen (after a deployed day of comparisons) |
| Old R9 (`leaves_mine`, drone resume pre-step, `HoldState`, `DelveClaimState`) | **pre-step not built** (decided 2026-12-31). `features/leave_stats.py` counts per workflow the runs that leave the mine, after how long, and the runs that start with paused drones (`state.workflow_leaves`, journaled every ten minutes as stage `leave_stats`; a restart resets the table). Live 04:35 to 07:36 on 2026-12-31, about 1,650 runs on preset `deep`: `paused_at_start` 0 and `resumed_by_hook` 0 for every workflow, so the leave hook never had anything to do and a pre-step would have done nothing. Who leaves the mine: `craft_and_buy` 167 of 170 runs, `event_collect` 102 of 107, `floor_manager` 14 of 352, `target_upgrade` 3 of 174, `star_levels` 1 of 175; `contracts_delve`, `items` and `lootbug` never. Revisit when a preset pauses the drones (the pause-below-floor row; today the right toggle runs from floor 62): then `stayed_paused` says how often a pre-step on a marked workflow would end the pause for nothing. The counting stays. `HoldState` / `DelveClaimState`: folded into S7's state object |

### S7. Structure

**Complete 2026-12-31** (the state object, the split, the shared helpers, the editor, the docs archive and the changelog split).

**Status.**

| Piece | State |
| --- | --- |
| `floors.py` state in one object | built 2026-12-31 (step A): `floors.S`, by `tools/floors_state_rewrite.py`; re-run the tool on any branch from before it |
| `floors.py` split | built 2026-12-31 by `tools/floors_split.py`, `floors.py` 2,157 -> 1,472 lines: `features/floor_base.py` (the state object, the template finder, the mine HUD and bomb panel constants, `on_mine`; imported back into `floors.py`), `floor_buffs.py` (buff reads, star-buff park end), `floor_drones.py` (drone pause mode, the leave hook), `floor_panel.py` (the pure Floor Select readers), `floor_slot.py` (the auto-fire slot and charge readers). Callers and test patches name the new module. What stays in `floors.py` on purpose: the floor check `_manage_autofire` with the slot switch inside it (the switch shares the check's trace and its settle bookkeeping; pulling it out would rewrite the bot's most sensitive tap sequence for readability alone), the panel visits that open Floor Select and keep what was read, and `settled_sign_frame` (it waits and logs). **A branch from before this:** merge main, run `tools/floors_state_rewrite.py`, then `tools/floors_split.py` (both repeatable); a branch's own test that patches a shared helper such as `floors._found` to steer a moved function must be pointed at the new module by hand |
| Shared helpers: atomic JSON, rotation, frame poll, close-button region | built 2026-12-31 |
| Shared helpers: menu-open and close-menu | **constants only, decided 2026-12-31.** The close template and both close regions are defined once in `config/screens.py` (`CLOSE_TPL`, `CLOSE_ROI`, `PANEL_CLOSE_TPL`, `PANEL_CLOSE_ROI`); `ui_nav`, `targets`, `items` and `freebies` reference them. The three close functions are not merged: they are different contracts, not copies. `ui_nav.back_to_mine` / `close_and_confirm` is the verified generic close; `freebies._close_menu` uses a settings-driven template and region with a fallback added after a live incident and a post-claim delay; `items._close_menu` is fire-and-forget inside the items abort protocol, and Items has never run on the live bot. Folding them together would change taps and timing in a tuned live flow and in one that cannot be checked in the game. New code uses `ui_nav` |

- Old R11: `floors.py` split into the auto-fire slot actuator, the toggles and
  the floor panel reads; module state in one object with `reset()`.
- One home each for menu-open and close-menu (`ui_nav`), the close-button
  region (`config/screens.py`), atomic JSON, polling and log rotation.
- Editor: unused conditions and step types removed after a check of saved
  workflows; saving writes only the workflows that differ from the shipped
  ones, so shipped changes keep reaching an install.
  **Built 2026-12-31.** Check: the live install has no
  `config/user_workflows.json`. Removed step types: `rainbow_check`,
  `item_cooldown`, `click_rotating` (with `core/rotation_cache.py`),
  `hold_and_wiggle`, `read_number`. Kept although no shipped workflow uses
  them: `tap_xy`, `tap_roi`, `wait_stable` (what a hand-written workflow is
  made of) and `trigger_workflow` (a prestige-safety case covers it). Removed
  condition kinds: the fifteen of `config/validation.RETIRED_CONDITION_KINDS`;
  kept unused: `template_not_visible`, `level_*`, `floor_*`,
  `last_step_failed`. A saved workflow keeps loading: a step of a removed type
  is dropped with a warning, a removed condition kind is never true. The file
  holds `format` 2 (`config_workflows.saved_form` / `full_collection`).
- Docs: finished plans move to `docs/archive/`; the changelog is split by
  month; the list in `AGENTS.md` names only current documents.
  **Changelog split done 2026-12-31**, once: the entries moved to
  `docs/changelog/2026-11.md` and `2026-12.md`; `docs/CHANGELOG.md` keeps the
  introduction, the index and the local configuration table. No split tool is
  kept, because #330 closed that file and new notes are files in
  `docs/changelog.d/`.
  **Archive built 2026-12-31**: nine
  documents moved ([archive/README.md](archive/README.md) lists them), the
  rules that still bind moved to [STANDING_RULES.md](STANDING_RULES.md).
  Not moved although built, because each is still the description of live
  code that `AGENTS.md` sends a session to before a change:
  `COMBO_ROWS_PLAN.md` (its section 11 is the interface contract),
  `WATCHERS_PROPOSAL.md`, `TRANSMUTE_REACT_PLAN.md`, and
  `DRONE_SUIT_PROTOCOL.md` (the suit actuator).

## 5. Old phases and where they went

| Old | New | Note |
|---|---|---|
| R2, R3, R4, R5 | S5 | after S1, on fewer tables |
| R6 | S3 | names and layout decided (section 3) |
| R7 | - | obsolete: S1 deletes the table |
| R8 | S1 (change 2), S3 (change 3), S5 (changes 1, 4) | |
| R9 | S6 | change 2 done in PR #32 |
| R10 | S1 | |
| R11 | S7 | |
| R12 | S1, S4 | |
| R13 | S1 (bomb, buy), S2 (prestige) | no cutover to the shadow table (decision 4) |
