# Idle Obelisk Miner bot: architecture audit of the redesign (2026-12-13)

> **Archived 2026-12-31** ([README.md](README.md)): Independent audit of the built redesign (bugs B1-B8, issues A1-A9, N1-N4). What was left open went into the remaining plan and then the simplification plan. This file is history and is no longer kept current.

- **Audited SHA:** `732372e62e0b86dc6d791cd578ffb0184e105f55` (fork/saturn-autoplay; `git merge --ff-only` was already up to date). Includes PRs #1-#18, among them #16 (phase 5a) and #17 (phase 6).
- **Auditor:** Claude Opus 5.5, read-only. No code edits, no pushes, no device, no bot.
- **Baseline:** docs/archive/ARCHITECTURE_PROPOSAL.md (accepted), docs/archive/ARCHITECTURE_IMPLEMENTATION_PLAN.md (phases 0-6, section 2 prestige safety, section 11), docs/archive/DECISION_INVENTORY.md.
- **Tests run** (triton, `systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0 nice env OBELISK_NO_DEVICE=1`): `test_prestige_safety test_policy_activities test_policy_autofire test_policy_facts test_floor_actuator test_policy_chain_drones test_arbiter test_arbiter_cutover test_settings_migration test_strategy_store test_legacy_autofire test_policy_prestige test_policy_buy`. All 453 tests passed in 7.1 s.
- **Probes:** two scratch scripts in `~/scratch/obelisk-audit/` (`probe1.py`, `probe2.py`), outside the repo. They build beliefs with the helpers in `tests/test_policy_autofire.py` and call the pure policy functions. They confirmed B1, B4 and A1. Their output is quoted below.

Confidence marks: **[C]** = confirmed by a probe or by unambiguous code; **[H]** = high, read from code but not executed; **[M]** = plausible, depends on runtime conditions or on intent I could not check.

---

## Executive summary

The redesign is well built at the level of individual functions. The policy modules are pure and fail closed. The prestige interlock is layered and I found **no path to a prestige that bypasses it**. Journals and tests are extensive, and the bomb, Chain, drone, activity, prestige and buy decisions each have a home under `features/policy/`.

The **shape the proposal promised is only half there**:

1. **There are still two notions of "the activity".** The floor actuator uses `features/policy/activities.claims()`. The bomb, Chain and drone tables use `features/policy/facts._claims()`, which rebuilds the activity from the legacy flags (`star_floor_active`, `_parked_final`, `target_floor`, `delve_live`), in a **different priority order** (target_farm above star_park). The floor actuator then writes those same flags back as "views" (`actuators/floor._sync_legacy`). The result is a one-tick-lagged feedback loop instead of "one Activity owns the miner". A probe shows the two disagreeing on the same beliefs.
2. **The floor modes were not dissolved.** `floor_mode` (the old `FLOOR_PRIORITY`) is still branched on by name in `activities.py` (11 literal-mode branches), `floors.py` (7), `workflows.py` (2) and `strategy.py`. `active_priority()`, `vein_yield()` (delve_stars only), `exp_gate_open()` (happybot only) and `_buff_only()` are mode checks in general code: the smell the proposal set out to remove. Plan phase 4a item 3 ("floor_mode ... is then removed from presets") is not done.
3. **Overrides after the table are back.** `arbiter.decide` patches the table's answer after the guards: a second Exp-floor block, and an inverted-hold Chain pause. The first of these contradicts guard 1/guard 7 on an unknown floor, and that is actuated (B1). `autofire.judge` also applies the transmute hold and the 3x buff row after the rows rather than as rows.
4. **Decisions are computed twice with two fact builders.** `arbiter.decide` uses `facts.build` and journals. `floors.manage_autofire` uses `facts.live` and actuates Chain, drones and suits. The two have different fields, so the journal can show a Chain/drone/suit answer the bot did not act on. The suit actuator (`drone_suits.settle`) is called **twice per auto-fire step** with different facts. The second call passes no floor, which bypasses the guessed-floor guard once `SUIT_PROTOCOL_ACTUATE` is switched on (B2, latent).
5. **The cleanup has no date.** Every reverse shadow waits for "one prestige run", but the owner has deferred prestige indefinitely (plan 11.1). Meanwhile some shadows **cannot agree by design**: the legacy Chain predates decision f, and `drones_wanted` reads a retired key that no longer exists, so it always answers "running". Others compare nothing meaningful any more: the arbiter's legacy floor owner and `star_move`. About 260 lines of the legacy star step (`floors.manage_star_floor` and helpers) have **no production caller** and are kept alive only by tests. `floors.py` grew from 2068 to 2936 lines instead of splitting along its three verbs (reads, rules, taps).
6. **Hidden actuators.** The action-lock acquire hook and the `core.tapper` leave-mine hook both tap: they open the bomb panel and switch drones/Chain, in whatever thread took the lock or tapped. That is outside the arbiter and outside the "reconcile, do not react" rule. They are owner-requested mechanisms, but they make lock latency and tap side effects non-local.

Correctness bugs found are mostly **medium/low and conditional**. One is actuated today: B1, Exp switched to a resource bomb on an unknown floor. One is latent and will bite on the next planned step: B2, double suit actuation once `SUIT_PROTOCOL_ACTUATE` is on.

---

## 1. Bugs

### B1. `arbiter.decide` re-applies EXP_MIN_FLOOR after the guards and blocks Exp on an *unknown* floor, against guard 1 and guard 7 (medium) [C]

- **Where:** `features/arbiter.py:325-340` (`preset_min = max(st["exp_min_floor"], cfg["exp_min_floor"])`, then `bp.exp_floor_block(..., unknown_blocks=True)`). Compare `features/policy/guards.py:126-152` (guard 7: `if floor is None ... return bomb`) and guard 1 (`guards.py:84-99`: an uncertain floor keeps the applied bomb; the 3x buff exception fires Exp on a guessed floor).
- **Evidence:** The comment says the block is for "a preset floor minimum (platinize) ... not the user's EXP_MIN_FLOOR", but the code takes the max with `cfg["exp_min_floor"]` (EXP_MIN_FLOOR, 60 live). `probe1.py`, with floor unknown, Exp applied, 3x buff on and EXP_MIN_FLOOR 60:
  ```
  P1 table:   ('exp', 'guard 1 (uncertain floor): kept exp (3x Experience buff: ...)')
  P1 arbiter: early | Exp Bomb held below floor 60 (floor unknown): early
  ```
  `floors._decide_bomb` actuates `decision.bomb`, so the slot switches Exp to the larger resource stock on an unknown floor. Guard 1 says that only "keep" is allowed there. The same rule now has two implementations with opposite semantics for an unknown floor.
- **Failure scenario:** After a restart (floor not yet read, `current_floor()` without a guess), or any time `floor_guess` is None, an Exp Bomb on the slot is switched off Exp by the arbiter tail although the table and the guards kept it.
- **Fix:** Move the preset minimum into guard 7 (`guards._exp_floor`): take `max(cfg limit, strategy bombs.exp.min_floor)` there, with `unknown_blocks` only for the preset part. Then delete the arbiter tail. Add a test that pins the unknown-floor answer, and ask the owner which semantics are intended.

### B2. The suit actuator runs twice per auto-fire step; the second call bypasses the guessed-floor guard (medium, latent until `SUIT_PROTOCOL_ACTUATE` is on) [H]

- **Where:** `features/floors.py:1987-2012` (inside `manage_autofire`: `facts.live(floor=floor, exact=..., hold_mode=...)`, then `drone_suits.settle(...)`) and `features/workflows.py:1416-1427` (`_step_exp_autofire`: `protocol_decision()` builds `facts.live(applied=..., hunting=..., paused=...)` with **no floor**, then a second `drone_suits.settle(...)`).
- **Evidence:** `drones.suit()` applies guard 1 only when `f.floor is not None and not f.floor_exact`. On a guessed floor the first call gets `None` and skips `settle`. The second call has `floor=None` ("unknown, not a guess"), so the rows answer and `settle` acts. Both calls also write `drone_suits._state["want"/"since"]`, so two different wants restart the hold clock. Today `settle` returns "shadow" (`SUIT_PROTOCOL_ACTUATE` off), so nothing taps.
- **Failure scenario:** After the owner resumes suits (plan 11.6 "Open: flip SUIT_PROTOCOL_ACTUATE after suits resume"), a check on a guessed floor opens the Drones menu and swaps suits. Two calls with different facts per step can also flip-flop `want`.
- **Fix:** One suit decision per step. Keep the call in `manage_autofire`, which has the floor and the hold fact, and delete `protocol_decision()`/`settle` from `_step_exp_autofire`. Or pass the decision out of `manage_autofire` in `last_trace`.

### B3. A delve claim is remembered even when nothing acted on it; a phantom contract hold is then promoted above higher claims for up to 45 s (medium-low) [H]

- **Where:** `features/workflows.py:1753-1755` (`floor_actuator.reconcile(...)`, then unconditional `activities.remember(claim, now)`), `features/arbiter.py:451` (`shadow_star` remembers again), `features/policy/activities.py:425-445` (`_active_contract_hold` falls back to memory), `activities.py:525-545` (`claims()` promotes an active hold above everything but prestige), `features/actuators/floor.py:215-236` (`reconcile` returns early on "paused after current", on "pause resume: floor not read yet" and on a refused or failed queue).
- **Failure scenario:** The owner presses "Pause after current" while Deep Delve would claim. The star step runs, `reconcile` returns "paused after current", and `remember` still stores `delve` with `expires = now + 45`. After the resume, `delve()` returns "contract hold remembered" regardless of `vein_excess` or the C1 waiters, and `claims()` puts it above `star_park`, `target_farm` and `vein_spend`. The floor actuator holds Auto off and queues `contracts_delve`. The workflow's `delve_active`/`floor_waiter` gate may refuse the jump, but the floor is still held against a star buff for up to 45 s.
- **Fix:** Remember only what was applied. Return an "applied" flag from `reconcile` and call `remember` only on success, or have `_queue_delve` own the memory write. Drop the second `remember` in `shadow_star`.

### B4. Guard 7's substitute bypasses the transmute hold rows and the hand (low) [C]

- **Where:** `features/policy/autofire.py:540-555` (`judge`: rows, then `_transmute_hold`, then `_buff_row`, then `guards.apply`, which ends in guard 7's substitution), and `autofire.hand()`, which is computed on the final bomb in `arbiter.py:316`.
- **Evidence:** `probe2.py`, floor 50, EXP_MIN_FLOOR 60, `TRANSMUTE_HOLD_BANDS=1:inverted`:
  ```
  direct resource pick: transmuter {'bomb': 'plenty', 'style': 'press'}
  guard-7 substitute:   early None
  ```
  A resource pick on an inverted floor gets the Transmuter plus a pressed Plenty. The same floor reached through guard 7's substitution gets `early` and no hand, so the inverted hold silently does not run.
- **Failure scenario:** A prestiging strategy (Exp first in the order) on an inverted or long band below EXP_MIN_FLOOR. The deep order drops Exp below the limit, so deep runs are not affected.
- **Fix:** Guard 7 should return "Exp not allowed here" and let the rows pick again without Exp (re-run `_lower_rows` with Exp entries removed, then the hold rows), rather than naming a substitute after the hold.

### B5. The actuated suit facts ignore the farm pulse (low; shadow today) [H]

- **Where:** `features/floors.py:1987-1993` (`suit_facts = facts.live(...)` without `plenty_firing`); `facts.live` then defaults to `applied == "plenty"`. During a farm pulse `_applied == "pulse"`.
- **Evidence:** Plan 11.2 defines `plenty_in_use` as "the slot read plus the farm pulse". `facts.build` implements it (`facts.py:428-430`); the actuated path does not. The step-level path in `workflows.py:1418` passes `cfg={"farm_pulse": ...}` but `facts.live` never reads it.
- **Fix:** Have `facts.live` compute `plenty_firing` from `cfg["farm_pulse"]` and `target_floor` the same way `build` does, or pass it explicitly. This is better fixed by A5 (one fact builder).

### B6. Reverse shadows that can never agree produce permanent "differs" noise (low) [C]

- **Where:**
  - `features/floors.py:1108-1135` (`drones_wanted`) reads `s.DRONE_PAUSE_BELOW_FLOOR`, which phase 6 retired. `hasattr(config.settings, "DRONE_PAUSE_BELOW_FLOOR")` is False (checked), so `legacy_right` is always "running" while the table pauses below 55.
  - `floors.py:1900-1906` and `arbiter.py:243-250`: the legacy Chain (`floor >= run_floor/destruct`) predates owner decision f (Chain running by default). On every shallow floor it says "paused" against the table's "running", and `arbiter.compare` adds `chain legacy=paused arbiter=running` to `differs` on every check.
- **Fix:** Delete the 4c reverse shadows: `legacy_chain`, `legacy_drone`, `legacy_right`, `drones_wanted`, `chain_wanted`, the arbiter's `legacy_chain`/`legacy_drone` fields and the matching `compare` branches. They do not need prestige data, because the behaviour change was an owner decision.

### B7. `floor_auto._blocked()` has side effects and runs from two non-owner threads (low) [M]

- **Where:** `features/floor_auto.py:64-90` calls `targets.restore_after_restart()`, which writes `state.target_hold`, `target_floor`, `floor_claim`, `floor_claim_activity` and `floor_claim_hold` (`targets.py:310-340`). `_blocked()` is called by the floor_auto worker thread without the action lock (and three times per `check_once`), and by `arbiter.shadow_check` (`arbiter.py:404`), a journal function.
- **Failure scenario:** The actuator publishes a free claim (climb, `floor_claim_hold=False`) while a target is armed with a saved farm floor, for example a delve_stars `vein_yield` tick before `targets.tick` has yielded. The floor_auto thread's `_blocked()` then re-publishes a `target_farm` claim with `floor_claim_hold=True` between floor ticks, and the guard and the dashboard briefly show a target hold the policy did not choose. `targets.tick` resolves this on its next run, so it is transient.
- **Fix:** Make `_blocked()` a pure read. Restore the saved target once, at start-up or in the first floor tick, not inside a predicate.

### B8. Smaller defects (low)

- `features/actuators/floor.py:195,210` hard-code `45.0` for the delve hold and the landing window, ignoring `Params.delve_hold_s`. `beliefs.py:288` also hard-codes `cfg["delve_hold_s"] = 45.0`. There are four sources for one number. [C]
- `features/policy/facts.py:409` builds `value_order(prestige=rule != "never")`, while `Facts.prestige` is `rule in ("level", "xp")`. These differ for an unknown rule string. Validation normalises the rule today, so this is a latent inconsistency only. [C]
- `features/policy/autofire.py:84-92` (`_exp_gate`): an unknown Exp Gain state opens the gate ("unknown: do not block"). That is the opposite default to the rest of the table (unknown keeps what is applied). Deliberate per its comment, but it is the one "unknown means yes" in the table. [C]
- `features/arbiter.py:300` rebinds `f` (floor-if-exact) to the facts object returned by `judge`. Correct today but easy to break. [C]

---

## 2. Architectural issues

### A1. Two activity derivations with different priority orders; the bomb table reads flags the floor actuator writes (high) [C]

- **Where:** `features/policy/facts.py:39` (`ACTIVITY_ORDER`: prestige, **target_farm, rainbow, star_park**, ...) and `facts.py:355-392` (`_claims` from `star_floor_active`, `parked_final`, `parked_floor`, `target_floor`, `delve_live`, `vein_excess`), against `features/policy/activities.py:519-520` (`ACTIVITIES`: prestige, **star_park, target_farm**, rainbow, ...; owner 2026-12-12 moved star_park above target_farm). The facts docstring admits it: "activity ... from today's flags (phase 4 replaces this with the Activity objects)". Phase 4 did not.
- **Loop:** `actuators/floor._sync_legacy` (`floor.py:84-140`) writes `state.star_floor_active`, `floors._parked_final`, `_buff_parked`, `_parked_floor` and clears `state.target_floor` from the claim. The next `manage_autofire` turns those flags back into an activity through `facts._claims`. `activities.py` also reads the previous tick's `star_floor_active`/`parked_floor` (`_star_active`, `_on_park`) to decide whether to keep a park.
- **Probe (`probe1.py` P2):** with the same beliefs (star buff, target floor set, parked):
  ```
  facts.activity: target_farm ('target_farm', 'star_park') | activities: ['star_park', 'climb']
  ```
  The bomb table fires the farm bomb while the floor actuator parks for the star buff, until the flags catch up.
- **Fix:** Compute `activities.claims()` once per tick (in `arbiter.decide`, with the claim memory), and pass `activity = claims[0].activity` and `claims` into `facts.build`. Delete `facts._claims`, `facts.ACTIVITY_ORDER` and `arbiter.intents_from`. The flags then become write-only dashboard views until they are deleted.

### A2. `floor_mode` is still a mode switch read across general code (high) [C]

- **Count at 732372e** (production code, excluding comments): `floor_mode`/`active_priority()`/`floor_priority()` references are strategy.py 26, activities.py 13, floors.py 11, config/strategies.py 9, transmute_hold.py 4 (its own `floor_mode()` means the hold band; a name collision), web/config_api.py 2, workflows.py 1, arbiter.py 1. Branches on literal mode names: activities.py 11, strategy.py 9, floors.py 7, workflows.py 2.
- **Examples:**
  - `activities._buff_only` (`activities.py:240-250`).
  - `star_park`'s progression/pets/happybot climb exception (`:298`).
  - `star_follow`'s five mode branches (`:399-418`).
  - `delve` only in contracts/delve_stars/veinmorph (`:470`).
  - `hold`'s progression/pets/happybot gate (`:494`).
  - `floors.active_priority` (`floors.py:255-279`).
  - `vein_yield` delve_stars-only (`:315-323`).
  - `exp_gate_open` happybot branch (`:219-252`).
  - `vein_prefer` happybot (`:665-672`).
  - `star_prefer` (`:2369+`).
  - `workflows._star_following_now` (`workflows.py:1651-1667`).
  - Web `/api/floor_priority` still sets `floor_mode` (`web/config_api.py:530-545`).
- **Deviation:** Proposal section 5 says the floor modes "dissolve into the `activities` field". Plan 4a item 3 says floor_mode maps to activities "and is then removed from presets". The mapping exists (`config/strategies.FLOOR_MODE_ACTIVITIES`), but the activities still branch on the mode, so the activity switches are not the whole truth. The 2026-12-13 08:49 incident (the hold switch on, stars mode still climbing) was exactly this.
- **Fix:** For each remaining mode branch, name the parameter it stands for and make it a strategy field or a fact: `star_park.buff_only`, `star_follow.after_climb`, `delve.requires_vein_not_excess`, `exp.rule = tiers_happybot` (already exists), `veins.zone`. Then delete `floor_mode`, `FLOOR_PRIORITY_MODES`, `active_priority` and the API.

### A3. The legacy flags are still decision inputs and have several writers (medium-high) [C]

- **Plan 4b item 2** says: remove `star_floor_active`, `_parked_final`, `_buff_parked`, `floor_hold_until`, `target_floor` "as decision inputs", plus the `floor_free`/`delve_active` conditions.
- **Status:**
  - `floor_free` now reads `floor_claim_hold`, which is good.
  - `delve_active` still decides (see A9).
  - `star_floor_active` is still read by `facts._claims`, `facts.build` (`parked`), `activities._star_active`, `floor_auto.check_once` (`floor_auto.py:106`), `floors.manage_autofire` (`floors.py:1857`, `2035`), `floors.legacy_obs`, `floors.star_exp`, `floors.buff_parked` and the workflow condition `star_floor_active` (`workflows.py:2509`).
  - Writers of `star_floor_active`: the actuator (`floor.py:94`, `104`), `floors.release_buff_park` from the **star stream watcher thread** (`floors.py:2723`, via `star_buff_end_detect`), `floors.reset_after_prestige` (`:434`), and the dead legacy star step (`:2798-2931`).
- **Fix:** Follows from A1. Once the facts read the claim, turn the flags into derived read-only properties of `state.floor_claim`. Make the watcher request a tick only; it already triggers `floor_manager`, so the flag write in `release_buff_park` is redundant.

### A4. More than one owner of the floor and the floor Auto toggle (medium) [C]

- **Claim writers:** `actuators/floor._remember`, `targets.publish_claim`/`clear_claim` (`targets.py:121-149`), `targets.restore_after_restart` (`:330-336`), and `floors.reset_after_prestige` (`floors.py:437-439`).
- **Floor Auto tappers:** the actuator's `_auto` (`floor.py:146-175`), the independent `floor_auto` worker thread (`floor_auto.py:96-143`, which now defers to `floor_claim_hold`), and the prestige workflow's `floor_auto` step (`workflows.py:1343`).
- **Deviation:** Plan 4b item 1 says "the floor Auto guard become[s] calls from [the one actuator]". Proposal section 8 says "a workflow never sets the floor". The cooperation works through `floor_claim_hold` and a 180 s boot wait (`d56af7b`), which is itself a workaround for two owners. The cold-start rollback of #8 also came from this split.
- **Fix:** Make the floor_auto worker a *trigger* (it saw Auto off, so it asks for a floor tick) and let the actuator do the tap. Replace `publish_claim` with a tick request.

### A5. Decisions computed in two places with two fact builders (medium) [C]

- **Where:** `arbiter.decide` (`arbiter.py:252-268`) builds `facts.build(beliefs, ...)` and journals `chain`, `drone_mode`, `suit`, `toggles`, `right_toggle` and `mine_holds`. `floors.manage_autofire` (`floors.py:1913-1935`, `1987-1993`) builds `facts.live(...)` and **actuates** those same tables.
- **The two builders differ:**
  - `build` has no `hold_mode`, `away` or `golden_clear`.
  - `live` has no `activity` (always "climb"), counts, levels or claims.
  - Because `build` lacks `hold_mode`, `arbiter.decide` re-creates the inverted Chain pause as a post-table patch from `d.hand` (`arbiter.py:342-350`), while the actuated path uses `hold_fact()`, which also requires the worker to be pressing. The journaled `chain_table` can therefore say "paused" while the bot keeps Chain running.
  - Strategy rows "by activity" (proposal 7.3 row 3) cannot work in the actuated path.
- **Load:** `arbiter.decide` also runs twice per star step (`workflows.py:1729`/`1749` and again in `shadow_star`), once per `_decide_bomb`, and once per `shadow_check` when there is no cutover record.
- **Fix:** One `facts.build` per tick with all fields: the hold fact and `away` as inputs, activity from A1. `arbiter.decide` returns the whole Decision, and `manage_autofire` actuates `decision.chain`, `.drone_mode`, `.toggles`, `.right_toggle` and `.suit` instead of re-deciding.

### A6. Overrides after the table persist (medium) [C]

- **Where:**
  - `arbiter.decide` tail: the preset Exp floor (B1) and the inverted Chain pause (A5).
  - `autofire.judge` (`autofire.py:540-555`) applies `_transmute_hold`, then `_buff_row`, after `_lower_rows`. The 3x buff is design row 4, above contract and star floors, but it is implemented as a last-applied override that receives the previous pick. Guard 7 substitutes (B4).
  - The autofire docstring's numbering (`autofire.py:13-33`) no longer matches design 7.1: it adds a row 6 "Veinmorpher's own answer", and the star floor becomes row 7.
- **Deviation:** Proposal rule 3 ("an owner rule becomes one row or one parameter, never an override appended after the others") and 7.1 ("Then the guards. ... Guard 7 is the one guard that substitutes").
- **Fix:** Order `judge` as one explicit list of row functions, each `f -> (bomb, why) | None`, with the transmute hold as a final *shaping* step documented as such. Move the buff row into the list at its design position. Delete the arbiter tail (B1, A5).

### A7. Hooks that tap, and shared flags across threads (medium) [H]

- **Acquire hook:** `config/app_state.ActionLock` runs `floors._acquire_hook`, which calls `restore_for_hold` and then `resume_drones_for_leaving`. That opens the bomb panel, toggles the drones and restores the Chain, with screenshots and sleeps, **in the thread that just took the lock**: floor_auto, Lootbug, mine holds or any workflow. A time-critical lock taker (Lootbug) pays the latency and the hidden taps.
- **Leave-mine hook:** `core.tapper._before_tap` runs the same function before any tap in `LEAVE_MINE_BOXES`. That evaluates a policy table (`drones.right_toggle` with `away=True`) inside the tap layer.
- **Shared flags:** module globals `floors._drones_paused`, `_chain_held` and `_repause_pending` are read and written from the workflow thread, the hold worker, the tap hook and the release hook without a lock. They are single assignments under the GIL, but the check-then-act sequences in `_release_hook` and `resume_drones_for_leaving` can interleave.
- **Smaller issue:** `_run_acquire_hook` resets `_hook_local.depth = 0` instead of restoring the previous value (`app_state.py:65-74`). It is harmless today only because it returns early when depth is set.
- **Fix (not urgent; owner-sanctioned behaviour):** Make the "leaving the mine: drones running" row a decision the workflow engine applies once before a workflow that leaves the mine starts (a pre-step), not a tap hook. Keep the acquire hook to *stopping* the hold worker (no taps) and let the next actuator tick restore. Put the three flags behind one small lock-protected object.

### A8. Suits: two actuators, three switches, two sources of truth (medium) [C]

- **Where:** the interim `drone_suits.manage_pair` with the hard-coded `drone_suits.PAIRS` (`drone_suits.py:248`: plenty -> chain+midas, veinmorph -> void+elixir) duplicates `config/strategies.SUIT_PROTOCOLS["stars_gold"]` (`strategies.py:110-116`). It is gated by `SUIT_SWITCH` (setting), `SUIT_PROTOCOL_ACTUATE` (setting) and `drones.switching` (strategy). `settle` is called from three places: `floors.py:901` (Grainbow golden clear), `floors.py:2006` and `workflows.py:1425/1447`.
- **Fix:** Once suits resume and the protocol has been checked live, delete `manage_pair`, `PAIRS`, `queue_when_due` and `SUIT_SWITCH`, and keep one `settle` call (B2).

### A9. Workflows still decide (medium) [C]

- **Where:**
  - The `delve_active` condition (`workflows.py:2626-2651`) re-runs `floors.delve_on()` (its own hysteresis, against the `delve_live` belief the claim used) and `floors.floor_waiter()`, which duplicates `activities._higher_claim_waiting` (`activities.py:448-457`). `floor_waiter()` also **moves the Veinmorpher latch** (`_vein_excess()`, not the peek).
  - `_star_signs_due`/`_star_following_now` (`workflows.py:1651-1710`) re-implement "does this mode follow stars" from `active_priority()`, which also moves the latch.
  - Nine of the 25 condition kinds read strategy or floors state.
- **Deviation:** Proposal rule 5 and section 8: "Workflows tap, they do not decide".
- **Fix:** The `contracts_delve` run should check only that it holds the claim token (it already gets `delve_claim_run`), and let the claim's waiters decide. Replace predicate calls that mutate with `vein_excess_peek()`.

---

## 3. Negative deviations from the proposal and the plan

| # | Deviation | Severity | Where / evidence | Suggested fix |
|---|---|---|---|---|
| D1 | One Activity owns the miner: not met (A1, A3, A4) | high | `facts._claims` vs `activities.claims`; flag feedback; four claim writers | A1/A4 fixes |
| D2 | Floor modes not dissolved; `floor_mode` still the input of the activities (plan 4a item 3) | high | A2 counts | A2 fix |
| D3 | Plan 4b item 2 (flags removed as inputs) incomplete | medium-high | A3 | A1, then delete the flags |
| D4 | Code layout (proposal 11): `floors.py` was to split into beliefs, policy and actuators. It grew 2068 -> 2936 lines. Only `features/actuators/floor.py` exists; there is no `autofire_slot.py`, `chain.py` or `drones.py` actuator. `manage_autofire` (`floors.py:1821-2155`, about 335 lines) actuates six controls (Chain, Cherry, right toggle, pause mode, suits, slot), reads counts and writes metrics. Design 7.1 said it keeps "only its first and last thirds" | medium | `wc -l`; `floors.py:1821-2155` | Extract `actuators/autofire_slot.py` (panel read, then switch and confirm) and `actuators/toggles.py` (Chain, Cherry, right, mode), driven by one Decision (A5) |
| D5 | Dead legacy code not deleted. **Zero production callers**: `floors.manage_star_floor` (`:2807-2935`), `_star_buff_park` (`:2766`), `_hold_floor` (`:2444`), `_move_to_deepest_sign` (`:2566`, called only from those), `pets_mode`, `happybot_mode`, `deep_run`, `chain_kept_running`, `chain_wanted`, `_resource_rest`. About 300 lines, kept alive by tests (`test_autoplay.py:1888`, `test_targets.py:245`, `test_star_parity.py`) | medium | grep of callers at 732372e | Delete them with the tests that only test them (port any owner-rule test to `activities`) |
| D6 | The arbiter's legacy floor-owner model is still computed every decision and journaled as if it were the arbiter's: `intents_from`, `priority()`, `PRIORITY`, `CONTRACT_HOLD_BEATS_STAR`, `GUARD_SUSPENDERS`, `STAR_BLOCKERS`, `Decision.floor_owner/desired_floor/floor_guard/star_move`, `compare_star`, `STAR_HELD`. Nothing reads them outside `arbiter.py` and `report.py`. `compare()` labels are now inverted: "floor guard legacy=" is the *claim* (via `floor_auto._blocked`) and "arbiter=" is the *legacy* intents. "drone legacy=" compares the actuated table answer with the journaled table answer | medium | `arbiter.py:44-63`, `120-145`, `200-240`, `395-420` | Delete; journal `claim` against the previous tick's claim instead |
| D7 | Workflows still read policy (A9) | medium | A9 | A9 fix |
| D8 | Proposal 7.5: rotation, Cherry spend and Chaos Totem "read stock levels from the same place as the tables, not `BOMB_EXCESS` directly". `bomb_count_gt` still reads raw `s.BOMB_EXCESS` (`workflows.py:2678`) | low | | Read `facts.Stocks.from_cfg(...).excess_for(bomb)` |
| D9 | Phase 6 kept the old attribute names (`BOMB_EXCESS`, `BOMB_EXCESS_RANGE`, `BOMB_EXCESS_START`, `BOMB_EXCESS_OVERRIDES`, `STAR_MAX_FLOOR`) as the names every reader uses, "for one release", with no tracking of when that release ends (`config/settings.py:218-225`, `registry.py:200-208`) | low | | Add a dated item in the plan (see section 5) |
| D10 | Proposal 7.3 row 3 (strategy Chain rows by activity) is impossible in the actuated path: `facts.live` defaults to `activity="climb"` | low | `facts.py:447`, `floors.py:1913` | A5 |
| D11 | Docs out of date. In the plan's "Implementation status", phase 5 (#16) has no merge date and phase 6 (#17) says "open, not deployed", although both merged (`0e47967`, `017049d`). Module docstrings still describe shadow phases: `activities.py` ("Phase 4a runs them in shadow only ... nothing actuates"; `MEMORY_KEY` "no live path reads this key", false since 4b), `arbiter.py` ("the floor, the drone pause mode and the Chain toggle are still decided by the legacy if-chains"), `actuators/floor.py` ("legacy flags ... views", though they are inputs, A3), `facts.py` ("phase 4 replaces this") | low | | Update with the cleanup PR |

---

## 4. Inelegant implementation

| # | Issue | Severity | Where | Suggestion |
|---|---|---|---|---|
| I1 | One rule, many implementations. The Exp floor is in `guards._exp_floor`, the `arbiter.decide` tail, `floors.exp_floor_blocked`, `bp.exp_floor_block`, `facts._deep_exp`/`value_order` (Exp dropped below the limit) and `autofire._buff_row` (skip below the limit). The delve hold of 45 s has four copies (B8). `GRAINBOW_HOLD_S` is in `arbiter.py:57` and `activities.py:77`. Bomb slot coordinates are in `floors.AF_BOMBS`/`CHAIN_SLOT`, `transmute_hold.SLOTS`/`CHAIN`/`TRANSMUTER`/`BOMB_ROI`. Suit pairs (A8). Contract waiters (A9) | medium | as listed | One home each: `game/` for coordinates and facts, guards for the Exp floor, `Params` for the hold |
| I2 | A god function and a god module: `manage_autofire` (about 335 lines, three return paths for errors, Chain/drones/suits/slot/metrics/farm pulse/legacy shadow); `floors.py` 2936 lines with about 60 module globals; `workflows.py` 3923 lines | medium | D4 | D4 |
| I3 | Production code shaped by the test harness: `floors._Unset` with `__copy__`/`__deepcopy__` "so a test harness that copies module globals ... must not create a second sentinel" (`floors.py:1050-1064`). Tests reach into private globals: 17 test files reference `floors._*`; the most common are `_max_floor` 50x, `_applied` 35x, `_last_early` 29x, `_chain_held` 25x, `_sign_floors` 24x. Many tests therefore pin implementation state rather than behaviour (`tests/test_floor_actuator.py` asserts `floors._buff_parked`/`_parked_final`, which are the legacy views) | medium | | Give `floors` a small state object with a `reset()`; test the Decision and the actuator's taps, not module variables |
| I4 | Ad-hoc transition flags: `_repause_pending` (`floors.py:1302`), set in `resume_drones_for_leaving`, cleared in `_note_drones` and `_release_hook`; `_vein_stars` latch moved by predicates; `delve_claim_token`/`delve_claim_run`/`delve_claim_landed` on `app_state` | low | | Model them as one small state machine per mechanism (hold worker; delve claim) |
| I5 | Broad `except Exception` that degrades silently: `arbiter.decide` (table errors become journal strings; nothing is logged except the `[DECIDE] no bomb decision` line, rate-limited), `_step_star_floor` (one log line), `_journal_state` (three silent excepts). It is safe, but a policy bug can live for hours as a journal field | low | `arbiter.py:262-268`, `351-353`, `360-363` | Count table errors in `state` and show them on the dashboard |
| I6 | Naming: `Facts.mining` returns `floor_estimate_ok` (`facts.py:241-243`); `transmute_hold.floor_mode()` means the hold band, not the strategy's floor mode; `_lower_rows` is the bulk of the table; `legacy_*` labels inverted (D6) | low | | Rename |
| I7 | `facts._switch_on` returns True when the strategy view has no `activities` (`facts.py:342-350`), a legacy-adapter accommodation that means a malformed record *enables* `vein_spend` | low | | Treat missing as off once the adapter is gone |
| I8 | `targets.publish_claim` and `restore_after_restart` hand-write the claim dict instead of going through `Claim`/the actuator (A4) | low | `targets.py:121-140`, `330-336` | Tick request |

---

## 5. Reverse shadows and transitional keys: still needed or dead weight?

| Item | Introduced | Status at 732372e | Verdict |
|---|---|---|---|
| `features/policy/legacy_autofire.py` + `floors.legacy_obs`/`legacy_bomb` (journal `legacy_bomb`) | 3c | Runs on every auto-fire check | **Still needed for the prestige rows only** (owner: no prestige until the upgrade tasks are done). It is also the main thing keeping the legacy flags and floor globals alive. Suggest cutting it to the prestige-specific rows and deleting the rest after a deep-run review that needs no prestige |
| Legacy Chain / pause mode / right toggle (`legacy_chain`, `legacy_drone`, `legacy_right`, `drones_wanted`, `chain_wanted`, the `compare` branches) | 4c | Disagree by design (decision f; retired key) | **Dead weight; delete now** (B6) |
| Arbiter legacy floor owner (`intents_from`, `floor_owner`, `floor_guard`, `star_move`, `compare_star`, `CONTRACT_HOLD_BEATS_STAR`) | 4a/4b | No consumer outside the journal; labels inverted | **Dead weight; delete now** (D6). The plan's "legacy floor owner until one prestige run" is now `legacy_owner(floor_auto._blocked())`, i.e. the claim itself, so it compares the claim with itself |
| Legacy star step `manage_star_floor` and helpers | pre-4b | No production caller | **Dead; delete** (D5) |
| `buy.legacy_buy` (journal `legacy_buy`) | 5a | Runs per buy decision | Needed until a prestige run covers `before_prestige`/pets buys; otherwise deletable |
| Prestige table shadow (`[PRESTIGE] shadow`) | 5a | Shadow | **Needed** (5b gate) |
| `floor_mode` + `FLOOR_MODE_ACTIVITIES` + the `/api/floor_priority` endpoint | 2/4a | Live input | Should have gone in 4a/4b (A2) |
| Old settings keys kept in `user_settings.json` (`keep_legacy=True`) and old attribute names | 6 | "one release" | Needed for rollback today. **Gap:** nothing defines the end of "one release". A WebUI save writes only the new names, so the old keys go stale and a rollback reads stale values; the plan notes this. A value edited during a rollback is lost on re-upgrade ("a present new key wins"). Add a dated phase 6b: drop `MOVED`/`RETIRED` keys from the file once the release is accepted |
| `config_belief["chain_kept_running"]`, `arbiter._strategy_modes` fallback to `wf.*` beliefs | 1 | Only the legacy/test fallback reads them | Dead in production; delete with the adapter |

**The cleanup plan's gap:** every deletion is gated on "one prestige run's journal" (plan 3c, 4b; 11.1 "never induce a prestige"). The owner has deferred prestige with no date, so **no reverse shadow has an end condition that can be met**, including those whose comparison has nothing to do with prestige. Suggested amendment: split each shadow into (a) prestige-specific rows, kept as a small pure function until a prestige run, and (b) everything else, deleted after a deep-run journal review now. Add a calendar backstop, for example review on 2027-01-15 whether or not a prestige has happened.

---

## 6. Prestige safety

No bypass found.

- **The interlock** `prestige_gate.prestige_allowed()` fails closed (any exception means refused). It is checked at:
  - `_run_workflow` for the `prestige` slug, "Run now" included (`workflows.py:3002`);
  - `_step_call_workflow` (`:913`);
  - `_step_trigger_workflow` for `prestige` and `auto_prestige` (`:964`);
  - `queue_run("auto_prestige")` (`:3846`);
  - `_step_click_template` before either prestige template (`:416-433`, name-normalised);
  - the `prestige_level` watcher (`detect_level.py:239-241`).
- **Missing means never** holds:
  - `strategy._record`: a malformed section gives never; an unknown preset gives deep with the arming marker dropped; an unknown rule string gives never (`strategy.py:640-680`).
  - `current()` gives `Strategy()` (never) on any error and after the store disappears.
  - `beliefs.workflow_beliefs` reads `enabled` as off unless it is exactly True (`beliefs.py:217-226`).
  - `policy/prestige` row 1.
  - `test_prestige_safety` passed.
- **Residual notes** (low; by design, not defects):
  1. The tap interlock keys on template names. A user-edited workflow with a raw coordinate tap on the prestige button would not be caught. No such raw step type exists in the step table I saw (`tap_lit_buttons` targets lit red buttons on a page, which the prestige workflow uses on the Prestige page for PP upgrades). Worth a test that no step type other than `click_template` can tap inside the prestige button ROI.
  2. `prestige.rule == "level"` with `at_level <= 0` becomes `xp` (`strategy.py:676-677`), which still prestiges. It requires an explicit arming by the owner, so it is not a missing-means-never violation, but a corrupted level silently changes the rule.
  3. Phase 5b is correctly INCOMPLETE: the shadow never decides.

---

## 7. Settings tiers and LIVE_KEYS

- The tier split holds. Every registered section carries a tier, and `test_settings_patch_api` enforces the LIVE_KEYS reading pattern. I found no module-level copies of live settings in `features/` or `features/policy/` (the only module-level `getattr(s, ...)` is `items._RECORD_FILE`, a System path).
- **Duplicate sources of truth:**
  - Suit pairs (A8).
  - `config_belief` hard-codes `delve_hold_s` (B8).
  - The Exp floor (I1).
  - Old attribute names behind new keys (D9).
  - `floor_mode` (strategy) still has its own API next to the strategy card (`web/config_api.py:530-545`).
- **Migration:** `settings_migration.migrate_sections` is careful (new key wins, backup, re-read under `document_lock`, idempotent). Rollback gap as in section 5.

---

## 8. Ranked top 10 to fix first

1. **A1: one activity.** Compute `activities.claims()` once per tick, feed it to `facts.build`, and delete `facts._claims`/`ACTIVITY_ORDER`/`intents_from`. This removes the order mismatch and the flag feedback loop, and unblocks A3 and D6.
2. **B1: delete the `arbiter.decide` Exp-floor tail** and fold the preset minimum into guard 7. This is actuated today and contradicts guard 1 on an unknown floor. Pin the intended semantics with the owner.
3. **B2: one suit decision per step.** Remove the second `settle` in `_step_exp_autofire` **before** `SUIT_PROTOCOL_ACTUATE` is flipped.
4. **A5: one fact builder and one Decision.** `manage_autofire` actuates the Decision's Chain, toggles, mode and suit instead of re-deciding. This also removes the inverted-Chain patch in the arbiter and fixes B5.
5. **B3: remember only applied claims.** This stops the phantom contract hold after a pause or a refused queue.
6. **Delete the shadows that need no prestige data** (B6, D5, D6): the 4c legacy Chain/drone/right, the arbiter legacy floor owner and `star_move`, `manage_star_floor` and the helpers with zero callers, and the tests that only test them. Amend the plan with the split rule and a calendar backstop (section 5).
7. **A2: dissolve `floor_mode`.** Turn each remaining mode branch into a named strategy parameter, then remove the field and `/api/floor_priority`.
8. **A9 and A4: workflows and threads stop deciding.** `delve_active` checks only the claim token; replace mutating predicates with `peek`; `floor_auto._blocked()` becomes pure (B7); the floor_auto worker requests a tick instead of tapping.
9. **B4 and A6: guard 7 re-picks without Exp**, and `judge` becomes one explicit row list (buff row at design row 4), with the hold as a documented shaping step.
10. **D11 and D4 housekeeping:** fix the stale status table and docstrings; set a dated end for the phase 6 "one release" keys; then start extracting `actuators/autofire_slot.py` and `actuators/toggles.py` out of `floors.py`.

---

## Status after PR #22 (2026-12-13, PR head `5201801e4765bb214e74a2d9db1afa4390967058`)

PR #22 "Audit fixes: B1-B8" (DeepSeek), base `saturn-autoplay` `fa1fe92`. Since the audit, `fa1fe92` added PRs #19-#21 (screenshot cache, phase trace); none touches the findings below.

**Method.**
- Diff against `fa1fe92`.
- The head's tests run against an export of `fa1fe92` (`~/scratch/obelisk-audit/base-fa1fe92`): every new test fails there, 17 failures and 6 errors over 9 modules.
- 914 tests over 22 named modules pass on the head (`OBELISK_NO_DEVICE=1`, MemoryMax=3G). CI is green on 3.10, 3.13 and 3.14.
- Probes `probe3.py` (B4 semantics), `probe4.py` (B3 residue) and `probe5.py` (B7 restore) run against base and head.

**Verdict posted on PR #22: `Verdict: ITERATE 5201801e4765bb214e74a2d9db1afa4390967058`**, with findings N1-N3 (https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/22#issuecomment-7663565958).

### Per finding

| Finding | Status after #22 | Evidence |
|---|---|---|
| B1 Exp-floor tail after the guards | **fixed** (the owner-delegated rule: on an unknown floor follow guard 1) | Tail deleted (`arbiter.py`); `guards.exp_floor_limit` = max(EXP_MIN_FLOOR, preset `bombs.exp.min_floor`) is used by guard 7 and the buff row; `ExpFloorAfterGuardsTest` fails on base and passes on the head |
| B2 two suit decisions per step | **fixed** | `_step_exp_autofire` runs only the interim `manage_pair` while `SUIT_PROTOCOL_ACTUATE` is off; the single `settle` is in `manage_autofire` (floor and hold facts); `SuitActuatorExclusivityTest` fails on base |
| B3 phantom delve memory | **partly fixed (N1)** | The star step and `shadow_star` no longer remember, and the actuator remembers only an applied delve. `arbiter.shadow_check` (`arbiter.py:661`) still remembers after every `exp_autofire` step, which runs after `star_floor` in `floor_manager`. `probe4.py` on the head: a paused tick leaves `{'delve': {... expires now+45}}` |
| B4 guard 7 after the hold | **fixed as found, but changes the owner's substitute (N3)** | The inverted press now follows the substitute. `probe3.py`: prestige preset at floor 50 gives `early` -> `off` (resources available), and the star park `early` -> `off` |
| B5 suit facts without the farm pulse | **fixed** | `facts.plenty_in_use` is shared by `build` and `live`; `manage_autofire` passes `target_veins`; `PlentyInUseTest` and `test_the_suit_facts_carry_the_farm_pulse` fail on base |
| B6 reverse shadows that cannot agree | **open** (deliberately left to `chore/audit-cleanup`, not yet ready) | `drones_wanted`, `legacy_chain` unchanged at `5201801` |
| B7 `_blocked()` side effect | **fixed as found, but regresses the restart restore (N2)** | `_blocked()` is pure. `_restore_target_once()` sits behind the first `_blocked()` read, which is truthy during the 180 s boot wait. `probe5.py` (`_started_ts = now-5`): base restore called **True**, head **False** |
| B8 smaller defects | **mostly fixed** | Delve hold: `Claim.hold_s` and `DEFAULT_DELVE_HOLD_S` are the one source (actuator, beliefs). Prestige rule: `facts.is_prestige`. `_exp_gate` "unknown opens" unchanged (deliberate); the `f` rebinding in `arbiter.decide` remains (nit) |
| A1 two activity derivations | open | `facts._claims`/`ACTIVITY_ORDER` unchanged |
| A2 floor_mode | open | unchanged |
| A3 legacy flags as inputs | open | unchanged |
| A4 several floor/Auto owners | open; **slightly better** | the restore is now out of the predicate (B7); writers unchanged |
| A5 two fact builders and two decides | open; **slightly better** | `plenty_in_use` is shared (B5); the builders still differ in `hold_mode`, `away`, `golden_clear` and `activity` |
| A6 overrides after the table | open; **partly better** | arbiter Exp tail gone (B1); guard 7's re-pick now runs before the hold; the inverted-Chain patch in `arbiter.decide` and the late buff row remain |
| A7 hooks that tap | open | unchanged |
| A8 suits | open; **slightly better** | one protocol `settle` per step (B2); interim and protocol still both exist |
| A9 workflows decide | open | unchanged |
| D1-D3 | open | as A1-A3 |
| D4 floors.py split | open | 2936 -> 2944 lines |
| D5, D6 dead code / legacy floor owner | open (cleanup PR) | |
| D8-D10 | open | |
| D11 docs | **partly** | PR #22 updates plan 11.6/11.7, CHANGELOG and DEVELOPMENT_NOTES; the stale module docstrings remain |
| I1 duplicated rules | **partly** | delve hold and prestige rule single-sourced; the Exp-floor rule now has one limit (`exp_floor_limit`) but still several appliers (guard 7, `_below_the_exp_floor`, `floors.exp_floor_blocked`, `bp.exp_floor_block`, `facts._deep_exp`) |
| I2-I8 | open | |

### New findings (from the PR #22 review)

**N1. B3 residue: `arbiter.shadow_check` still writes the claim memory (medium) [C].** `features/arbiter.py:661`.
- `shadow_check` runs after every `exp_autofire` step: in `floor_manager` (after `star_floor`, `config_workflows.py:671-675`), in `contracts_delve` (`:426`) and in `prestige` (`:539`).
- Its decision is `_decide_bomb`'s, which recomputes the claims without the memory. On a paused tick or a resume before the floor read, the star step remembers nothing, but `shadow_check` stores the delve claim.
- `probe4.py` confirms it.
- Fix: delete the call and test `shadow_check` in both cutover and shadow mode.

**N2. B7 regression: the saved target is not restored before the first floor claim after a restart (medium) [C mechanism, M window].** `features/floor_auto.py:119-125` with `:110-112`.
- In production `_started_ts` is set, so during `BOOT_CLAIM_WAIT_S` the first `_blocked()` returns "waiting for the first floor claim after the start". After that it returns the claim hold. `_restore_target_once()` is therefore reached only after a *free* claim.
- The base restored at the first check (about 5 s) and in every `shadow_check`.
- The first `star_floor` claim after a restart then lacks `target_hold`/`target_floor` and may climb with Auto on (the 2026-12-03 21:25 symptom) until the target step's first tick.
- The PR's test leaves `_started_ts` at None and so misses it.
- Fix: one-time restore at the start of `_step_star_floor` (before the snapshot), or before the boot-wait test in `check_once`; test with `_started_ts` set. Also, the `_target_restored` latch is set even when the restore was skipped (minor).

**N3. B4 fix changes guard 7's owner-rule substitute in the prestige presets (medium, dormant) [C].** `features/policy/autofire.py:552-568`, `:492-499`.
- The owner's guard 7 is "Veinmorpher if its row qualifies, else the resource bomb if the resource rule fires one, else off". The fix re-runs the strategy's rows without Exp, which gives `off` where the order has no available-level resource row (the prestige value order; the park order ends in `off`).
- There is no live effect in deep or platinize.
- The cause is the audit's own suggested fix (the B4 "Fix" line above). The corrected recommendation: compute guard 7's substitute (`guards._exp_floor_pick`) *before* the hold rows and pass it through `_transmute_hold`, or get an explicit owner decision for "re-pick from the order".

**N4. The PR body overstates three points (low).**
- B3 says "the two unconditional writers are removed"; there were three.
- B4 and the cold-start section say the chosen bomb and the restart behaviour are unchanged; N2 and N3 show otherwise.
- The cold-start review the plan requires (11.7) would have caught N2.

### Corrected recommendation for B4

Replace the B4 fix suggestion in section 1 with: "Guard 7 keeps its substitute rule (Veinmorpher, else the resource fallback when the resource rule fires, else off). Compute that substitute before the transmute hold rows and pass it through them, so the hold reshapes and the hand follows the substitute." The original text is kept above for the record.

### Re-check at PR #22 head `1948199184ee4db54129fa4a70d7192a0c2d5429` (round 2, 2026-12-13)

Delta `5201801..1948199`: `22efca6` (N1), `602a628` (N2), `5167dc6` (N3), `1948199` (docs, N4, D11 docstrings).

**Verdict posted with cq-review-post (attested as `cq-review[bot]`): PASS `1948199184ee4db54129fa4a70d7192a0c2d5429`.** https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/22#issuecomment-7663820133

**Method.**
- Probes 3-5 plus a new `probe6.py` (Happy-Bot guessed floor; inverted band below the limit), run against base `fa1fe92` and the head.
- The head's tests run against an export of the previous head `5201801`: the three new behaviour tests fail there (N1 `test_shadow_check_does_not_remember_in_either_mode`, N2 `test_a_fresh_start_holds_the_target_before_the_first_claim`, N3 `PresetGuard7ParityTest.test_every_preset_gives_the_base_answer`), plus four errors from the renamed API.
- 1079 tests over 23 named modules pass on the head. CI is green on 3.10, 3.13 and 3.14.

**Updated status (supersedes the round-1 rows for these findings):**

| Finding | Status at `1948199` | Evidence |
|---|---|---|
| B3 / N1 | **fixed** | `shadow_check` no longer remembers; the floor actuator is the only writer. `probe4.py`: head `{}` (base `{'delve': ...}`) |
| B4 / N3 | **fixed, owner rule preserved** | Guard 7's own substitute (`guards.exp_floor_substitute`) now runs before the hold rows. `probe3.py` head = base (`early` in all three cases). `probe6.py`: inverted band gives Transmuter + Plenty press (B4 holds); Happy-Bot on a guessed floor is identical to base for applied plenty, transmuter, exp and veinmorph |
| B7 / N2 | **fixed** | `floor_auto.restore_target_once()` runs at the top of `workflows._step_star_floor`, before the snapshot; a trip or pause defers it without latching. The new test sets `_started_ts` and drives the real step: the first claim is `target_farm`. (`probe5.py` still shows no restore from `floor_auto.check_once` during the boot wait. That is expected: that call is now only a fallback, and the star step owns the cold start) |
| N4 | **fixed** | The PR body names all four claim-memory writers, labels the first B4 version as wrong, and states the cold start |
| B8 | **fixed** (the `f` rebinding is now `table_facts`; `_exp_gate` "unknown opens" kept by design) | `arbiter.py` decide |
| D11 docs | **partly fixed, further** | Module docstrings of `activities.py`, `arbiter.py`, `actuators/floor.py` and `facts.py` now describe the post-4b state and name A1/A3 as open; plan 11.6/11.7 and CHANGELOG updated. Remaining: the plan's "Implementation status" table (phases 5/6) as of this check |
| B1, B2, B5 | fixed (unchanged since round 1) | |
| B6, A1-A9, D1-D10, I2-I8 | unchanged (open; B6 is in the cleanup PR #23) | |
| I1 | partly (unchanged since round 1); the Exp-floor substitute now has one implementation (`exp_floor_substitute`) used both before the hold and as the post-guard net | |

**New nits (round 2, non-blocking):**
- `floor_auto.restore_target_once` is check-then-set on `_target_restored` without a lock, and is callable from the floor_auto thread and the workflow thread. `restore_after_restart` is idempotent, so the worst case is a duplicate publish.
- The `check_once` call is unreachable during the boot wait (harmless).
- `activities.py:79`: the comment says `claims_delve`; it should say `contracts_delve`.

**Still unverified in game:**
- B1's unknown-floor case;
- B5 during a real farm pulse;
- N2 on a real restart with an armed target (needs the next live restart).

**Effect on the remaining-work plan** (`~/scratch/obelisk-arch-remaining-plan-20261213.md`): R0 is done once PR #22 merges. R1 is PR #23 (`chore/audit-cleanup`).
