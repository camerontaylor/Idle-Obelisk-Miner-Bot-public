# Remaining Architecture Work: Implementation Plan (2026-12-13; R0 and R1 done)

> **Archived 2026-12-31** ([README.md](README.md)): The work left after the audit (R0-R13); superseded 2026-12-30 by [SIMPLIFY_PLAN.md](../SIMPLIFY_PLAN.md), whose section 5 maps each phase. Its section 0 rules are in [STANDING_RULES.md](../STANDING_RULES.md) section 2. This file is history and is no longer kept current.

**Superseded on 2026-12-30 by [SIMPLIFY_PLAN.md](../SIMPLIFY_PLAN.md).** Its section 5
says where each phase below went. R2 to R13 were not built as written here; the
rules of section 0 still apply.

A proposal for the work left after the phase 0-6 build and PR #22. It follows the style of docs/archive/ARCHITECTURE_IMPLEMENTATION_PLAN.md: one PR per phase, a behaviour statement, ordered by risk and dependency, shadow before control wherever behaviour could change, and a cold-start/transition check on every cutover. Nothing here is built. Draft for the owner's decisions (section on owner decisions); phases are dispatched only when the owner says so.

**Basis.**
- The audit [docs/archive/ARCHITECTURE_AUDIT_2026-12-13.md](ARCHITECTURE_AUDIT_2026-12-13.md) (findings A1-A9, B6, D4-D11, I1-I8, and N1-N4 from the PR #22 review), on `saturn-autoplay` `fa1fe92` plus PR #22 head `5201801`.
- docs/archive/ARCHITECTURE_PROPOSAL.md (accepted 2026-12-11) and the plan's sections 1, 2 and 11.

---

## 0. Rules every phase keeps

These are unchanged from plan sections 1 and 2.

- **Prestige safety (plan 2.2/2.4).**
  - `tests/test_prestige_safety.py` passes with no case removed.
  - No new caller of `prestige`, `mark_prestige` or the prestige templates.
  - Every "does this run prestige?" defaults to never.
  - `OBELISK_NO_DEVICE=1` on every test command.
  - Deploy only while the live strategy never prestiges, or with the owner's explicit acceptance.
- **Shadow before control.** A phase that can change what the bot taps first ships its new path as a journaled shadow beside the live one (`temp/decisions.jsonl`). It cuts over in a second, small PR after the coordinator has reviewed the differences, and the owner has agreed any difference that is a behaviour change.
- **Cold-start and transition review (plan 11.7, made mandatory).** Each cutover PR states what a fresh process, the old state file, a workflow in the middle of a run, and a restart during the boot wait each see. It has at least one test that builds the post-restart state, with `floor_auto._started_ts` set (N2 was missed because the harness left it at None). PR #8 and PR #22 both lost a cold-start path.
- **Tests pin behaviour, not module variables.** New tests assert on the Decision, the claim, the journal record or the taps sent. They do not assert on `floors._*` globals (I3); phase R11 migrates the old ones.
- **Implementer and reviewer.** The implementer works on triton or dysnomia with named test files under `systemd-run --user --scope -p MemoryMax=3G`. One independent review of the exact head: no new Opus reviewers (owner policy 2026-11-10). The coordinator merges and the automator deploys, with the same backups and pause checks as before.

---

## 1. Ordering at a glance

**Status (2026-12-13, local time, saturn).** R0 done: PR #22 merged `452b341` (attested auditor PASS after four rounds), live 16:19:19; the N2 restore was not exercised (no target armed). R1 done: PR #23 merged `fb5f7ef` (attested Sonnet PASS), live 16:52:17 together with #27; cold-start checks clean, `arbiter_journal --ready` 233 bomb checks with 0 table/legacy differences. Since then the live branch is `main` (saturn-autoplay retired) and the inverted hold is being renamed "transmute+pulse" (PR #28). R2-R13 wait for the owner to dispatch them.

| Phase | Scope (audit ids) | Behaviour | Depends on | Waits for |
|---|---|---|---|---|
| R0 | finish PR #22: N1, N2, N3 | N3: none (restores the owner's guard-7 substitute); N1/N2: bug fixes | - | owner: confirm N3 reading |
| R1 | cleanup: B6, D5, D6, shadow end conditions | none (journal fields removed) | R0 merged | - |
| R2 | one Decision, one fact builder: A5, D10, I5, part of A6 | none intended; shadow first | R1 | deep-run journal window |
| R3 | one activity: A1, part of A3, I7 | yes: the bomb, Chain and drone tables follow the floor claim | R2 | difference review with the owner |
| R4 | flags become views: A3 | none intended | R3 | cold-start trial |
| R5 | one floor and Auto owner: A4, I8, N2 follow-up | timing of the Auto guard | R4 | shadow window |
| R6 | dissolve `floor_mode`: A2, D1, D2 | none intended; dashboard change | R3 (R4 preferred) | owner: the dashboard fields |
| R7 | the table's shape: A6, I1 (Exp floor) | none intended (replay must be identical) | R2, R0 | - |
| R8 | workflows stop deciding: A9, D8 | none intended; shadow of the removed gate | R3, R6 | shadow window |
| R9 | hooks and threads: A7, I4 | yes: when drones resume before leaving the mine | R2 | owner OK; inverted-hold trial |
| R10 | one suit actuator: A8 | none (removes the interim) | R2 | owner: suits resumed (fuel), protocol live N days |
| R11 | split `floors.py`: D4, I2, I3, I6 | none (mechanical) | R2-R8 | - |
| R12 | settings phase 6b: D9 | none | - (any time) | owner accepts the phase 6 release |
| R13 | prestige-gated deletions and phase 5b | 5b: the prestige table decides | R1 | **one owner-chosen prestige run** (never induced) |

The work runs in parallel lanes:

- **Lane 1:** R0 -> R1 -> R2 -> R3 -> R4 -> R5. This is the core and must be serial.
- **R6 and R8** follow R3.
- **R7** can run beside R3 once R2 is in.
- **R9 and R10** are owner-gated and independent of the core after R2.
- **R11** comes last.
- **R12** is independent.
- **R13** waits on data.

---

## 2. Phases

### R0. Finish PR #22 (N1, N2, N3)

**Behaviour.**
- N1 and N2 are bug fixes: no phantom contract hold after a paused tick, and the saved target is restored before the first floor claim after a restart.
- N3 restores the owner's guard-7 rule: below the Exp floor, the Veinmorpher if it qualifies, else the resource bomb if the resource rule fires one, else off. It is computed *before* the hold rows, so the inverted hold still reshapes it.

**Changes.**
1. Delete `claims_policy.remember` in `arbiter.shadow_check` (`arbiter.py:661`). The floor actuator is the only writer of the claim memory.
2. One-time target restore at the start of `workflows._step_star_floor`, before `beliefs.snapshot()`. A trip or the owner's pause defers it (no latch while deferred). Drop `_restore_target_once` from `floor_auto` or keep it only as a no-op guard.
3. `autofire._below_the_exp_floor` uses guard 7's substitute (`guards._exp_floor_pick` and `_unread_stock`), and `hand` re-asks with the same substitute.

**Tests.**
- `shadow_check` in cutover and shadow mode remembers nothing.
- A fresh-process test with `floor_auto._started_ts = now - 5` and a saved armed target: the first star step's claim is `target_farm`.
- The `probe3.py` grid (prestige preset, floor 50, resources available / in excess / star park) gives the base answers, and the inverted case still presses.
- `test_prestige_safety`.

**Owner sees.** Nothing new. A restart with an armed target no longer climbs for a moment.

**Prestige data.** Not needed.

### R1. Cleanup and shadow end conditions (B6, D5, D6) - the `chore/audit-cleanup` PR

**Behaviour.** None. Journal fields that compared retired rules are removed.

**Changes.**
1. Delete the phase 4c reverse shadows:
   - `floors.drones_wanted` (reads the retired `DRONE_PAUSE_BELOW_FLOOR`) and `chain_wanted`;
   - `legacy_chain`, `legacy_drone` and `legacy_right` in `manage_autofire` and `last_trace`;
   - `Decision.legacy_*` and the `chain`/`drone` branches of `arbiter.compare`.
2. Delete the arbiter's legacy floor-owner model:
   - `intents_from`, `Intent`, `priority()`, `PRIORITY`, `CONTRACT_HOLD_BEATS_STAR`, `GUARD_SUSPENDERS`, `STAR_BLOCKERS`;
   - `Decision.floor_owner/desired_floor/floor_guard/star_move`;
   - `compare_star`, `STAR_HELD`, `legacy_owner`, `_CLAIM_OWNER`.

   `shadow_star` journals the claim and the actuator result only. `features/report.py` star counts read the claim activity.
3. Delete the dead legacy star step: `floors.manage_star_floor`, `_star_buff_park`, `_hold_floor`, `_move_to_deepest_sign`, `pets_mode`, `happybot_mode`, `deep_run`, `chain_kept_running`, `_resource_rest`. Also delete `config_belief["chain_kept_running"]` and `arbiter._strategy_modes`' `wf.*` fallback. Port any owner-rule test in `test_autoplay`, `test_targets` or `test_star_parity` that drives `manage_star_floor` to the activity and actuator tests. List every deleted test in the PR.
4. `tools/arbiter_journal.py` and `tools/strategy_replay.py` tolerate both old and new record shapes.
5. **Plan amendment (docs only):** every remaining reverse shadow gets an explicit end condition in the plan's section 11. Shadows needing a prestige run are split into a prestige-only remnant. Every shadow gets a calendar backstop (proposal: 2027-01-15 review whether or not a prestige happened):

| Shadow | End condition |
|---|---|
| `legacy_autofire` (`legacy_bomb`) | Non-prestige rows: delete after a deep-run journal review (R2 window). Prestige rows (row 1 forced bomb, `exp_first`, Exp Gain gate, `before_prestige`): keep as a ~60-line pure function until R13 |
| `buy.legacy_buy` | Delete the non-prestige comparison after a deep-run window; keep `before_prestige` / pets buys until R13 |
| prestige table shadow | R13 (phase 5b) |
| `floor_mode` | R6 |
| old settings keys | R12 |

**Tests.** The whole policy, arbiter, floor and target suites. `test_strategy_replay` on a recorded journal of both shapes. `test_prestige_safety`.

**Owner sees.** Nothing. `[ARBITER] decision differs` lines become rare and meaningful.

**Prestige data.** Not needed.

### R2. One Decision per tick, one fact builder (A5, D10, I5, part of A6)

**Behaviour.** None intended. Chain, drone pause mode, fixed toggles, right toggle, mine holds and suits are actuated from `arbiter.decide`'s Decision instead of re-decided in `manage_autofire`.

**Changes.**
1. `facts.build` gains the inputs `facts.live` has and `build` lacks: `hold_mode` (from `floors.hold_fact`, passed in by the caller as an observation), `away`, `golden_clear`. `facts.live` becomes a thin wrapper that builds a minimal beliefs dict and calls `build`, kept for the leave-mine and Grainbow call sites until R9.
2. The inverted-hold Chain pause moves fully into `chain.decide` row 3 (it already exists there). Delete the patch in `arbiter.decide` (`arbiter.py` "Chain paused (inverted transmute hold ...)").
3. `manage_autofire` keeps its panel read, slot read and taps. It calls `arbiter.decide` once (as `_decide_bomb` does), then actuates `decision.chain`, `.toggles`, `.right_toggle`, `.drone_mode`, `.suit` and `.mine_holds`.
4. `arbiter.decide` runs **once per step**. `_step_star_floor` stops calling it twice; `shadow_star` journals the step's own decision instead of recomputing.
5. Table errors are counted (`state.policy_errors[stage]`), shown on the dashboard's arbiter card and logged once per new error (I5).

**Shadow first (PR R2a).** `manage_autofire` computes the Decision path's answers next to the current `facts.live` answers and journals `decision_vs_live` differences per control. Nothing changes what is tapped. Review one deep-run day plus one inverted-hold window (if the owner runs one) and one Grainbow window if enabled.

**Cutover (PR R2b).** Actuate the Decision.

**Cold start.** The first floor check after a restart, with an empty `_applied` and an unread slot: the Decision's guard 6 and guard 1 answers must equal today's.

**Tests.**
- One test per control: Decision field -> tap.
- `build`/`live` parity grid over every field the tables read.
- Chain row 3 with `hold_mode` "inverted" from `build`.
- `test_policy_chain_drones`, `test_inverted_hold`, `test_drone_suits`, `test_arbiter_cutover`.

**Owner sees.** Nothing; the dashboard's decision card now shows what was actually actuated.

### R3. One activity (A1, part of A3, I7)

**Behaviour: yes.** The auto-fire, Chain and drone tables take their activity from the floor claim (`activities.claims`) instead of from flags. Expected differences:
- star buff over target farming (the claim order, owner 2026-12-12);
- the hold floor coinciding with a star floor;
- the one-tick lag after every claim change disappearing.

Each difference is listed for the owner before the cutover.

**Changes.**
1. `arbiter.decide` computes `activities.claims(beliefs, params_from(...))` once, with the claim memory, *before* the tables. It passes `activity = claims[0].activity` and `claims = tuple(...)` into `facts.build`.
2. Delete `facts._claims`, `facts.ACTIVITY_ORDER` and `_hold_floor`/`_switch_on`/`_delve` (I7: a missing `activities` no longer enables `vein_spend`). `activities.ACTIVITY_ORDER` is the one order.
3. `vein_excess`, `vein_yield`, `delve_live` are read once into `Params` and shared with the facts.

**Shadow first (R3a).** The facts gain `activity_flags` (the old derivation), journaled next to `activity` (the claim), with the bomb each would have produced (`table_flags` vs `table`). Review the coverage `arbiter_journal --ready` asks for: star park, contract jump, vein spend, target farm, 3x buff, deep hold. Then **owner review of the difference list.**

**Cutover (R3b).** Delete the flag derivation.

**Cold start.** First tick after a restart: no claim memory, the old flags empty. The claim must be computed before the bomb table on that tick (no "climb" bomb for one tick while the claim says `target_farm`).

**Tests.**
- The `probe1.py` P2 case as a regression: facts and claim agree.
- Per-activity bomb rows driven from the claim.
- `test_policy_autofire`, `test_policy_activities`, `test_policy_facts`, `test_strategy_replay`.

**Owner sees.** `[DECIDE]` and the dashboard's activity always match the floor claim.

**Prestige data.** The `prestige` activity's bomb row is unchanged (forced bomb). Nothing waits.

### R4. The legacy flags become views (A3)

**Behaviour.** None intended.

**Changes.**
1. `activities._star_active`/`_on_park` read the previous applied claim (claim memory `last_applied`: activity and floor), not `state.star_floor_active`/`parked_floor`.
2. `star_floor_active`, `_parked_final`, `_buff_parked`, `_parked_floor`, `target_floor` (as a policy input) and `floor_hold_until` (as a policy input) become read-only properties derived from `state.floor_claim` (one helper in `actuators/floor.py`). `_sync_legacy` is deleted.
3. Remaining readers move to the claim: `floor_auto.check_once`, `manage_autofire` (`FLOOR_PANEL_READ` gate, `parked`), `floors.star_exp`/`buff_parked`/`exp_gate_open`, and the workflow condition `star_floor_active` (kept as a condition name, reading the claim).
4. `floors.release_buff_park` (star stream watcher thread) stops writing flags and only requests the urgent `floor_manager` run it already triggers.
5. `legacy_autofire.Obs` (prestige remnant from R1) gets its `parked`/`parked_final`/`held` from the same derived view.

**Cold start.** Fresh process: there are no flags to restore; the views derive from `floor_claim` (None means free) and the R0 target restore.

**Transition.** A restart in the middle of a star park: the first claim re-derives the park from `star_buff` and the panel's star floors (the #14 fix path).

**Tests.**
- Every former flag reader with claim fixtures.
- A watcher thread test: `star_buff_end` writes no state besides its trigger.
- `test_star_parity`, `test_targets`, `test_floor_auto`.

**Owner sees.** Nothing.

### R5. One owner of the floor and the floor Auto toggle (A4, I8)

**Behaviour.** The floor Auto guard stops tapping. When it sees Auto off against a free claim, it asks for an urgent `floor_manager` run, and the floor actuator taps. The reaction time moves from "next guard check" to "next urgent run" (usually seconds; the lock is the same).

**Changes.**
1. `floor_auto` becomes a detector: it reads the cached frame (no lock), and on Auto off while `floor_claim` is free it calls `queue_run("floor_manager", priority="urgent")` with a cooldown. Delete its tap path and the `BOOT_CLAIM_WAIT_S` workaround: the actuator owns the first decision.
2. `targets.publish_claim`/`clear_claim` become `request_floor_tick()`. `restore_after_restart` is the R0 one-time restore in the actuator's step. `floors.reset_after_prestige` clears the claim memory through `activities` instead of writing `state.floor_claim*`.
3. The prestige workflow's `floor_auto` step stays (the `prestige` activity's own tap script, proposal 8) but is documented as such.

**Shadow first (R5a).** The guard keeps tapping and also journals `would_request` (Auto off and a free claim). Compare with what the actuator did on its next run for one day.

**Cutover (R5b).** The guard stops tapping.

**Cold start.** No guard tap before the first claim (today's boot wait, now structural).

**Tests.**
- The guard never taps.
- Auto off plus a free claim gives one urgent run.
- The target publishes no claim state.
- Restart with an armed target: the first claim is `target_farm` and nothing switches Auto on.

**Owner sees.** The `[FLOOR_AUTO] switching it on` lines become `[FLOOR] floor Auto switched on` lines.

### R6. Dissolve `floor_mode` (A2, D1, D2)

**Behaviour.** None intended. Each mode branch becomes a named strategy parameter with the value today's mode implies.

**Changes.**
1. Inventory and map every branch. Today: activities.py 11, floors.py 7, workflows.py 2, strategy.py 9 literal-mode branches.

   | Branch today | Parameter |
   |---|---|
   | `_buff_only` (progression/pets/happybot/contracts; veinmorph and delve_stars conditional) | `activities.star_park.buff_only` (bool); the conditional cases become the existing `vein_spend` / `delve` precedence |
   | `star_park` climb exception, `star_follow` / `hold` progression gates | `activities.star_follow.after_climb` (bool), `activities.hold.until_prestige` (bool) |
   | `star_follow` off in contracts / leveling | the existing `activities.star_follow` switch (the mode veto goes, as `hold` did on 2026-12-13) |
   | `star_follow` / `delve` delve_stars and veinmorph cases, `active_priority` | the claim order plus `vein_excess`, already in the activities; delete `active_priority` |
   | `delve` "only in contracts/delve_stars/veinmorph" | the `activities.delve` switch |
   | `vein_yield` (delve_stars only) | `activities.target_farm.yield_to_vein_spend` (bool) |
   | `exp_gate_open` / `vein_prefer` / Exp rule happybot branches | `bombs.exp.rule` (exists: `tiers_happybot`) and `veins.zone` (`all` for happybot) |
   | `star_prefer` mode branch, `_star_following_now` | `veins.zone` / `activities.star_follow` |

2. Strategy store version 5: each preset's fields are set from its current `floor_mode`, and a saved `floor_mode` override becomes the matching parameter overrides (the 4a pattern). `floor_mode` stays readable for one release (rollback), then goes with R12.
3. Delete `FLOOR_PRIORITY_MODES`, `floor_priority()`, `active_priority()`, `/api/floor_priority` and the dashboard's floor-priority selector. The Strategy card shows the new fields.

**Parity (in place of a live shadow, because nothing should change).**
- A grid test: every preset times every saved `floor_mode` value times a belief grid (star buff, star floors, vein excess, delve live, climb done, target) gives identical claims and bombs before and after.
- `strategy_replay` over the last week's journal gives zero differences.
- If either shows a difference, ship R6a in shadow (journal `claim_by_mode` vs `claim_by_params`) instead.

**Cold start.** Migration on a copy of the live `user_settings.json` (no values reported, counts only, as phase 6 did); a second start is a no-op.

**Tests.** Store v5 migration, the parity grid, `test_strategy_store`, `test_strategy_api`, dashboard `test_dashboard_strategy.cjs` and a 390x844 shot via `tools/dashboard_preview.py`.

**Owner sees.** The "Floor priority" selector is replaced by labelled switches on the Strategy card. **Owner decision needed on the field names and the card layout.** The process note 11.5 (message the coordinator on a new floor mode) ends: a new floor behaviour is a new parameter.

### R7. The table's shape (A6, I1 for the Exp floor)

**Behaviour.** None intended. `strategy_replay` must report zero differences.

**Changes.**
1. `autofire.judge` becomes an explicit list of row functions `f -> (bomb, why) | None` in design 7.1 order: prestige, target farm, Grainbow hunting, 3x buff (moved from its last-applied position), contract, Veinmorpher's own row, vein spend, park, value rows, off. After the rows come one documented *shaping* step (guard 7's pre-hold substitute from R0, then the transmute hold) and then the guards.
2. One Exp-floor module function (`guards.exp_floor_limit` / `exp_floor_blocks` / `_exp_floor_pick`). `floors.exp_floor_blocked`, `bp.exp_floor_block` and `facts._deep_exp` call it or are deleted.
3. The docstring's row numbering matches design 7.1, with the owner's additions marked.

**Tests.** The `test_policy_autofire` row tests unchanged; a replay of a recorded journal with zero differences; a property test that the 3x buff row's answer is the same in its new position.

**Owner sees.** Nothing.

### R8. Workflows stop deciding (A9, D8)

**Behaviour.** None intended. One gate is removed (the workflow's own `floor_waiter` re-check) because the claim already applies it.

**Changes.**
1. The `delve_active` condition only checks that this run holds the claim token (`state.delve_claim_run`). Delete `floors.floor_waiter`; `activities._higher_claim_waiting` is the rule.
2. Mutating predicates read the peek: `floors._vein_excess()` is called only by the latch owner (the floor check). Everyone else uses `vein_excess_peek()`.
3. `_star_signs_due` asks the claim and the R6 parameters, not `active_priority`.
4. `bomb_count_gt` reads `facts.Stocks.from_cfg(...).excess_for(bomb)` (D8). Its "excess clearing" switch is unchanged.

**Shadow first (R8a).** Keep the old gate but only log `[WF] delve_active: old gate would refuse (<waiter>)` when it disagrees with the token. Review a deep-run day.

**Cutover (R8b).** Remove it.

**Transition.** A `contracts_delve` run queued before a waiter appears: the claim's next tick drops the token. The test covers a token issued, then a star buff appearing before the run starts.

**Tests.** `test_workflow_engine` conditions, `test_policy_activities` waiters, `test_floor_actuator` token tests.

**Status 2026-12-13 (automator).** Related, not R8 itself: PR #31 skips a target_upgrade run before it takes the action lock when every target step would do nothing (`workflows._targets_idle`, `targets.idle_reason`). R8's changes 1-4 are untouched.

**Owner sees.** Nothing.

### R9. Hooks and threads (A7, I4)

**Behaviour: yes, owner-visible timing.** "Drones running before leaving the mine" (owner 2026-12-12) moves from a tap hook to an engine pre-step. The drones are switched on once before a workflow that leaves the mine starts, instead of before the first tap in a bottom-bar box.

**Changes.**
1. Workflow metadata `leaves_mine: true` on the workflows that open menus (pins, shop, bag, contracts, prestige). The engine runs `resume_drones_for_leaving` as a pre-step under the workflow's lock. The `core.tapper` leave hook stays as a **logging-only net** for one release: it logs a tap that left the mine with paused drones, which means a missing `leaves_mine`.
2. The action-lock acquire hook only *stops* the inverted hold worker (no taps). The worker, or the next floor tick under the lock, puts back drones and Chain. The release hook keeps waking the worker.
3. `_drones_paused`, `_chain_held` and `_repause_pending` move into one `HoldState` object with a lock; the delve token fields into one `DelveClaimState` (I4).

**Shadow first (R9a).** The pre-step runs and the hook still taps. Journal which of the two switched the drones; review the inverted-hold and normal windows.

**Cutover (R9b).** The hook only logs.

**Cold start.** Restart with drones paused by the hold: the first floor tick restores by the table (today's path).

**Tests.**
- The engine pre-step runs once per leaving workflow.
- The hook taps nothing.
- Acquiring the lock taps nothing.
- `HoldState` thread test.
- `test_inverted_hold`, `test_transmute_hold`, `test_drone_pause`.

**Owner sees.** Drones switch on at the start of a menu workflow rather than at its first menu tap. **Needs the owner's OK, and an inverted-hold live window to confirm the press time is not lost.**

**Status 2026-12-13 (automator).**
- **Change 2 is done differently, in PR #32 (live 673c262).** The acquire hook only stops the presses and marks the restore due (`floors._restore_due`). The restore runs before the lock holder's first active input (`core.tapper.set_input_hook` -> `floors._before_input`), once, ahead of the leave-mine hook. A holder that sends no input changes nothing: the release hook drops the due restore and wakes the worker. transmute+pulse presses ignore workflows that are only waiting for the lock.
- **Changes 1 and 3 are not done.** They are the `leaves_mine` pre-step, and `HoldState` / `DelveClaimState`.
- **The owner rule behind this** (2026-12-13): take the action lock only to act, and check without it. The follow-up PR does this for founders and notices. Workflows that hold the lock through a check with no tap (floor_manager mostly, target_upgrade partly) need an engine change (lock at first input). That change is not built; agree it with the owner first.

### R10. One suit actuator (A8)

**Waits for** the owner resuming suits (no fuel today, 2026-12-13), then `SUIT_PROTOCOL_ACTUATE` on for a few days of live switching.

**Behaviour.** None (the interim is already inert while the protocol actuates).

**Changes.** Delete `drone_suits.manage_pair`, `PAIRS`, `queue_when_due`, `pair_status`/`reset_pairs` and `SUIT_SWITCH` (retired by the migration). Then retire `SUIT_PROTOCOL_ACTUATE` itself: the protocol is the actuator, and `drones.switching` is the owner's on/off.

**Tests.** `test_drone_suits`, settings migration of the retired keys, `test_autoplay` suit tests.

**Owner sees.** One suit switch (strategy `drones.switching`) instead of three.

### R11. Split `floors.py` (D4, I2, I3, I6)

**Behaviour.** None. A mechanical move, in two or three PRs.

**Changes.**
1. `features/actuators/autofire_slot.py` (panel open/close, slot read, switch and confirm), `features/actuators/toggles.py` (Chain, Cherry, right toggle, pause mode) and `features/reads/floor_panel.py` (sign reads, panel max floor). `floors.py` keeps re-exports for one release.
2. Module state moves into a `FloorsState` object with `reset()`. Tests migrate from `floors._max_floor`/`_applied`/... to fixtures (17 files today).
3. Renames: `Facts.mining` to `exp_floor_estimate_ok`; `transmute_hold.floor_mode` to `band_mode`.
4. Module docstrings brought up to date (D11).

**Tests.** The whole named-file set that imports `floors` (run per PR on saturn or pluto, not triton), and CI on the exact head.

**Owner sees.** Nothing.

### R12. Settings phase 6b (D9)

**Waits for** the owner accepting the phase 6 release (a rollback is no longer wanted).

**Behaviour.** None.

**Changes.** Readers use the new names (`stocks.excess` etc. through one accessor). `settings_migration` drops the `MOVED`/`RETIRED` keys from the file (with a backup). The old attribute names (`BOMB_EXCESS`, `BOMB_EXCESS_RANGE`, `BOMB_EXCESS_START`, `BOMB_EXCESS_OVERRIDES`, `STAR_MAX_FLOOR`) and `floor_mode` (after R6) leave `config/settings.py`.

**Tests.** `test_settings_migration` (file drop, backup, idempotence, the rollback note), `test_registry`, `test_settings_patch_api`.

**Owner sees.** Nothing; the release notes say rollback past this point needs the backup.

### R13. Prestige-gated work (unchanged rule: never induce a prestige)

**Waits for** the owner's first chosen prestige run and its journal.

**Changes.**
- Delete the prestige remnant of `legacy_autofire` (R1) and the `before_prestige`/pets part of `legacy_buy`.
- Phase 5b: the `prestige_check` step returns `policy/prestige.decide`; the `prestige` activity claims while the sequence runs; `prestige_allowed()` delegates to the policy.
- Safety cases 17 and 18 stay; add 19: 5b's `decide` against the recorded run, `due` only where the live check prestiged.

**Backstop.** If no prestige has happened by the R1 review date, the coordinator and the owner decide whether to keep the remnants or accept the 5b cutover on replay evidence only. That is an owner decision; the default is keep.

---

## 3. What the owner sees, and when

| Phase | Owner-visible change |
|---|---|
| R0 | A restart with an armed target holds its floor; prestige presets keep the guard-7 fallback (dormant today) |
| R1 | Fewer, meaningful `[ARBITER] decision differs` lines |
| R2 | The dashboard decision card shows what was actuated |
| R3 | `[DECIDE]` activity always matches the floor claim; the agreed differences (star buff over target in the bomb choice, no one-tick lag) |
| R4 | Nothing |
| R5 | Floor Auto restored by the floor manager's urgent run (log lines change) |
| R6 | The "Floor priority" selector replaced by named strategy switches (**owner decides the names and layout**) |
| R7, R8 | Nothing |
| R9 | Drones switch on when a menu workflow starts (**owner OK**) |
| R10 | One suit switch |
| R11, R12 | Nothing |
| R13 | Prestige reasons from the strategy table (after a prestige run) |

## 4. Decisions needed from the owner

1. **R0/N3:** confirm guard 7's fallback stays "Veinmorpher, else the resource bomb when the resource rule fires, else off" in the prestige presets, rather than re-picking from the order.
2. **R3:** the difference list from the R3a shadow.
3. **R6:** the parameter names and the Strategy card layout that replace the floor-priority selector.
4. **R9:** drones switched on at workflow start instead of at the first leaving tap.
5. **R10/R12/R13 timing:** suits resumed; the phase 6 release accepted; the R1 calendar backstop date for the prestige-gated items.

## 5. Risks

- **R3 and R6 move the most behaviour-relevant code.** Both have parity or replay checks, and R3 has an explicit owner review of the differences. Deploy each only while the live strategy never prestiges.
- **R5 removes an independent safety net (the guard's own tap).** The R5a shadow must show the urgent-run path restores Auto within the same window before R5b.
- **Concurrency changes (R9) are the hardest to test offline.** They need a live inverted-hold window with the automator. The owner's fast-test protocol (plan 11.4) applies.
- **Large mechanical moves (R11) collide with live follow-ups.** Schedule them when the automator has no open hold or timing work, and merge `main` in last (`saturn-autoplay` was merged into `main` on 2026-12-13).
